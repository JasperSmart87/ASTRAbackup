"""A model of the receive path, so the segmenter can be driven with what it will really get.

WHY a model and not just "decode every packet": between the network and the segmenter a
real receiver (the vendored voice-recv plus dave_guard) puts packets back in order,
conceals losses, refuses frames it cannot decrypt, and holds audio whose SSRC has no
account yet. Each of those changes what the segmenter sees: PLC frames fill holes, a
released hold arrives as a burst, an undecryptable frame is either silence or, if the
guard is missing, loud garbage. This file is the SMALLEST honest version of that path,
driven by an event loop on packet arrival times, with the policy choices made explicit
(they are the choices builder V's guard has to make):

  plaintext   'accept' decode the unencrypted frame | 'drop' treat it as lost (PLC)
  bad         'silence' replace by silence | 'plc' conceal | 'decode' feed the garbage to
              libopus (what happens with NO guard: about 4 in 10 random payloads decode
              as loud noise, measured; this is the mode that proves the guard is needed)
  unmapped    'hold' ciphertext up to `hold_s` until the account is known, then release
              as a burst | 'drop' discard until mapped
  time_mode   'arrival' frame time = when the receiver hands it on (bursts, jitter wait)
              | 'capture' = sender time + nominal delay, what a receiver that reads the
              RTP timestamps can pass to Segmenter.feed(t=...)

It is a rig, not the product: no DAVE, no AEAD, a fixed reorder wait instead of an
adaptive jitter buffer.
"""
from __future__ import annotations

import dataclasses
import heapq
from typing import Dict, Iterator, List, Optional

from .render import FRAME, FRAME_S, Packet, RenderedCall

FRAME_BYTES = FRAME * 4
_ZERO_FRAME = bytes(FRAME_BYTES)


@dataclasses.dataclass
class Frame:
    user_id: int
    pcm: bytes            # 3840 bytes, 48 kHz stereo s16le
    t: float              # the time handed to the segmenter (per time_mode)
    capture_t: float
    emit_t: float
    kind: str             # 'ok' | 'plaintext' | 'silence' | 'plc' | 'bad'


class _U:
    __slots__ = ("uid", "dec", "last_ext", "next_ext", "buf", "gap_key", "prev_capture", "late", "lost", "held")

    def __init__(self, uid: int, dec):
        self.uid = uid
        self.dec = dec
        self.last_ext: Optional[int] = None
        self.next_ext: Optional[int] = None
        self.buf: Dict[int, Packet] = {}
        self.gap_key: Optional[int] = None     # the missing sequence number a reorder timer is running for
        self.prev_capture = 0.0
        self.late = 0
        self.lost = 0
        self.held: List[Packet] = []


class ReceiverModel:
    def __init__(self, *, plaintext: str = "accept", bad: str = "silence", unmapped: str = "hold",
                 time_mode: str = "arrival", reorder_wait_s: float = 0.06, hold_s: float = 1.0,
                 drop_bots: bool = True):
        if plaintext not in ("accept", "drop") or bad not in ("silence", "plc", "decode") \
                or unmapped not in ("hold", "drop") or time_mode not in ("arrival", "capture"):
            raise ValueError("bad receiver policy")
        self.plaintext, self.bad, self.unmapped = plaintext, bad, unmapped
        self.time_mode = time_mode
        self.reorder_wait_s = float(reorder_wait_s)
        self.hold_s = float(hold_s)
        self.drop_bots = bool(drop_bots)
        self.stats = dict(frames=0, plc=0, late_dropped=0, held_expired=0, bad_replaced=0, plaintext_dropped=0,
                          garbage_decoded=0, bots_dropped=0, unmapped_dropped=0)

    # -- event loop

    def run(self, call: RenderedCall) -> Iterator[Frame]:
        self._call = call
        self._base = call.base_delay_s
        self._users: Dict[int, _U] = {}
        self._new_timers: list = []
        heap: list = []
        n = 0
        for ssrc, ready in call.map_ready.items():
            if ready > 0.0:
                heapq.heappush(heap, (ready, n, "map", call.user_of[ssrc], None))
                n += 1
        out: List[Frame] = []

        def arm() -> None:
            nonlocal n
            for item in self._new_timers:
                heapq.heappush(heap, (item[0], n) + item[1:])
                n += 1
            self._new_timers.clear()

        def run_timers(until: float) -> None:
            while heap and heap[0][0] <= until:
                when, _, what, uid, key = heapq.heappop(heap)
                u = self._user(uid)
                if what == "map":
                    self._release_held(u, when, out)
                else:
                    self._expire(u, when, key, out)
                arm()

        for q in call.packets:
            run_timers(q.arrival_t)
            self._on_packet(q, q.arrival_t, out)
            arm()
            yield from out
            out.clear()
        run_timers(float("inf"))
        yield from out

    def _user(self, uid: int) -> _U:
        u = self._users.get(uid)
        if u is None:
            dec = None
            if self._call.codec:
                import discord.opus as opus
                dec = opus.Decoder()
            u = self._users[uid] = _U(uid, dec)
        return u

    # -- packets

    def _on_packet(self, q: Packet, now: float, out: List[Frame]) -> None:
        uid = self._call.user_of[q.ssrc]
        if self.drop_bots and uid in self._call.bot_ids:
            self.stats["bots_dropped"] += 1
            return
        u = self._user(uid)
        if now < self._call.map_ready[q.ssrc]:
            if self.unmapped == "hold":
                u.held.append(q)
            else:
                self.stats["unmapped_dropped"] += 1
            return
        self._ingest(u, q, now, out)

    def _release_held(self, u: _U, now: float, out: List[Frame]) -> None:
        held, u.held = u.held, []
        keep = [q for q in held if q.arrival_t >= now - self.hold_s]
        self.stats["held_expired"] += len(held) - len(keep)
        for q in keep:
            self._ingest(u, q, now, out)

    @staticmethod
    def _extend(u: _U, raw: int) -> int:
        if u.last_ext is None:
            return raw
        delta = (raw - (u.last_ext & 0xFFFF)) & 0xFFFF
        return u.last_ext + delta if delta < 0x8000 else u.last_ext + delta - 0x10000

    def _ingest(self, u: _U, q: Packet, now: float, out: List[Frame]) -> None:
        ext = self._extend(u, q.seq)
        if u.last_ext is None or ext > u.last_ext:
            u.last_ext = ext
        if u.next_ext is None:
            u.next_ext = ext
        if ext < u.next_ext:
            u.late += 1
            self.stats["late_dropped"] += 1
            return
        u.buf[ext] = q
        self._drain(u, now, out)

    def _drain(self, u: _U, now: float, out: List[Frame]) -> None:
        while u.next_ext in u.buf:
            q = u.buf.pop(u.next_ext)
            u.next_ext += 1
            out.append(self._frame(u, q, now))
        if u.buf and u.gap_key != u.next_ext:
            # A hole at the head: wait `reorder_wait_s` for it, one timer per hole (a timer armed for an
            # earlier, already filled hole must not give up on this new one early).
            u.gap_key = u.next_ext
            self._new_timers.append((now + self.reorder_wait_s, "expire", u.uid, u.next_ext))

    def _expire(self, u: _U, now: float, key: Optional[int], out: List[Frame]) -> None:
        if key != u.gap_key or not u.buf or u.next_ext in u.buf:
            return                                   # stale: that hole was filled in time
        first = min(u.buf)
        while u.next_ext < first:          # the packets that never came
            u.next_ext += 1
            out.append(self._plc(u, now))
            u.lost += 1
        self._drain(u, now, out)

    # -- frames

    def _t(self, now: float, capture: float) -> float:
        return now if self.time_mode == "arrival" else capture

    def _plc(self, u: _U, now: float) -> Frame:
        pcm = u.dec.decode(None, fec=False) if u.dec is not None else _ZERO_FRAME
        cap = u.prev_capture + FRAME_S
        u.prev_capture = cap
        self.stats["plc"] += 1
        self.stats["frames"] += 1
        return Frame(u.uid, pcm, self._t(now, cap), cap, now, "plc")

    def _frame(self, u: _U, q: Packet, now: float) -> Frame:
        cap = q.send_t + self._base
        u.prev_capture = cap
        kind = q.kind
        if kind == "plaintext" and self.plaintext == "drop":
            self.stats["plaintext_dropped"] += 1
            return self._plc_for(u, now, cap, "plaintext")
        if kind == "bad":
            if self.bad == "silence":
                self.stats["bad_replaced"] += 1
                self.stats["frames"] += 1
                return Frame(u.uid, _ZERO_FRAME, self._t(now, cap), cap, now, "bad")
            if self.bad == "plc":
                self.stats["bad_replaced"] += 1
                return self._plc_for(u, now, cap, "bad")
            self.stats["garbage_decoded"] += 1
        self.stats["frames"] += 1
        return Frame(u.uid, self._decode(u, q.payload), self._t(now, cap), cap, now, kind)

    def _plc_for(self, u: _U, now: float, cap: float, kind: str) -> Frame:
        pcm = u.dec.decode(None, fec=False) if u.dec is not None else _ZERO_FRAME
        self.stats["frames"] += 1
        return Frame(u.uid, pcm, self._t(now, cap), cap, now, kind)

    @staticmethod
    def _decode(u: _U, payload: bytes) -> bytes:
        if u.dec is None:
            return payload if len(payload) == FRAME_BYTES else _ZERO_FRAME
        try:
            pcm = u.dec.decode(payload, fec=False)
        except Exception:
            return _ZERO_FRAME
        return pcm if len(pcm) == FRAME_BYTES else (pcm + _ZERO_FRAME)[:FRAME_BYTES]
