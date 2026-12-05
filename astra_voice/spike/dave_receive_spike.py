# -*- coding: utf-8 -*-
"""THROWAWAY live spike (Stage 0a): does DAVE receive work in Jaspie's server today?

    C:\\Astra\\venv-voice\\Scripts\\python.exe -m astra_voice.spike.dave_receive_spike ^
        --channel astra-voice-test --seconds 60 --out C:\\Astra\\voice_spike_out

What it does, and nothing else: one gateway client (intents: guilds and voice_states ONLY, no
message content, no message handlers: it can never read or answer text) joins ONE voice channel
with the vendored receiver, records every speaker to <out>/user_<id>.wav (16 kHz mono) and writes
<out>/stats.json (per-user decrypt counters from the DAVE guard, time to first mapped frame,
speech-onset loss, any needs_rejoin).  At --speak-at seconds (10) it plays one fixed sentence
through a tiny local Piper -> AudioSource path so the owner hears her, and it leaves cleanly at
--seconds, on the stop file, on a hard timeout or on Ctrl+C.  Exit code: 0 = every automatic
check of the done test passed, 1 = one failed, 6 = not enough speech to judge (or only plaintext
frames arrived, so DAVE was not exercised), 2 = refused to start, 3 = another spike holds the
lock, 4 = hard timeout, Ctrl+C or a low-RAM abort, 5 = could not join.

The token comes from the environment (ASTRA_DISCORD_TOKEN) and is never printed or logged.
It refuses to run under 1.0 GB of free RAM (she and LM Studio live on this machine) and aborts
the run under 0.5 GB, while another spike holds the lock, in a channel named "general" (unless
--allow-public), and with --out inside a git work tree.  Never run it from a session that must
not touch Discord: it IS the live test.  Throwaway: the real receiver is astra_voice/recv, used
by the Stage 1 bot.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import sys
import tempfile
import time
import wave
from typing import Any, Dict, List, Optional, Tuple

TOKEN_ENV = "ASTRA_DISCORD_TOKEN"
PERMISSIONS = 36703232  # View Channel, Connect, Speak, Use Voice Activity, Send Messages
SENTENCE = "Hello Jaspie. This is Astra. I can speak, and now I am listening for you."
# one name for her voice file in every astra_voice entry point (check.py reads the same one); the two older
# spellings the first builders used are still honoured
DEFAULT_VOICE = (os.environ.get("ASTRA_VOICE_PIPER_VOICE") or os.environ.get("ASTRA_PIPER_VOICE")
                 or r"C:\Astra\ASTRA-main\en_GB-alba-medium.onnx")
# Outside every git tree.  A relative default (./spike_out) put every speaker's WAV, stats.json and spike.log
# inside her repo when the spike was started from there (her .gitignore hides *.wav, not the rest).
DEFAULT_OUT_ROOT = os.environ.get("ASTRA_VOICE_SPIKE_OUT") or r"C:\Astra\voice_spike_out"
LOCK_PATH = os.path.join(tempfile.gettempdir(), "astra_dave_receive_spike.lock")
MIN_FREE_RAM_GB = 1.0
# The recorder keeps every speaker's 16 kHz audio in RAM (32 KB/s per user: 58 MB per user at 30 minutes, 230 MB
# at the old 2 h cap, on a machine with about 2 GB free that also runs her and LM Studio).  The runbook's longest
# run is the 30 minute soak, so that is the cap; below ABORT_FREE_RAM_GB the run stops and writes what it has.
MAX_SECONDS = 1800.0
ABORT_FREE_RAM_GB = 0.5
RAM_CHECK_EVERY_S = 5.0
HARD_TIMEOUT_EXTRA_S = 120.0  # beyond --seconds: joining, synthesis, cleanup
# She waits for the MLS handshake (can_encrypt) for up to this long after --speak-at, asking again every 0.25 s;
# discord.py sends the rest of a sentence in PLAINTEXT if the session drops out of ready mid-sentence, so she never
# starts before it is true.  The first version looked once at --speak-at: a slow handshake then failed the run.
SPEAK_WAIT_S = 15.0
# The plan's Stage 0 done test (VOICE_PLAN.md): at least 98% of voiced frames decrypt and decode
# after the first 2 s, speech-onset loss at most 0.5 s, no 10 s window above 20% failures, the
# receiver still delivering after the run.
MIN_SUCCESS_RATE = 0.98
MAX_ONSET_LOSS_S = 0.5
MIN_VOICED_FRAMES = 100  # 2 s of speech; fewer means the owner did not speak and nothing can be judged
MIN_DAVE_FRAMES = 100  # of those, at least 2 s must have gone through davey.decrypt (not the plaintext phase)
STILL_DELIVERING_S = 12.0

# the run loop's clock, sleep and RAM probe are module-level so a test can drive a whole run without waiting
_CLOCK = time.monotonic


async def _SLEEP(seconds: float) -> None:
    await asyncio.sleep(seconds)


def _FREE_GB() -> Optional[float]:
    """Available RAM in GB, None when it cannot be read (then the run is not aborted for it)."""
    try:
        import psutil
        return psutil.virtual_memory().available / 1e9
    except Exception:  # noqa: BLE001
        return None


# ------------------------------------------------------------------ pure helpers (tested offline)

def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="dave_receive_spike", description="Throwaway live DAVE receive spike.")
    ap.add_argument("--channel", help="voice channel id or exact name")
    ap.add_argument("--guild", type=int, default=None, help="guild id, when the channel name exists in several")
    ap.add_argument("--seconds", type=float, default=60.0, help="how long to listen (default 60)")
    ap.add_argument("--out", default=None, help="output folder, outside any git tree (default %s\\<timestamp>)" % DEFAULT_OUT_ROOT)
    ap.add_argument("--speak-at", type=float, default=10.0, help="when she says her sentence (default 10 s)")
    ap.add_argument("--no-speak", action="store_true", help="listen only")
    ap.add_argument("--plaintext", choices=("accept", "davey"), default="accept",
                    help="frames without the DAVE trailer: decode them (accept) or let davey refuse them")
    ap.add_argument("--voice", default=DEFAULT_VOICE, help="Piper .onnx voice (read only)")
    ap.add_argument("--stop-file", default=None, help="create this file to end the run early (default <out>/STOP)")
    ap.add_argument("--min-free-ram-gb", type=float, default=MIN_FREE_RAM_GB)
    ap.add_argument("--allow-public", action="store_true",
                    help="join a channel named 'general' anyway (it may be watched by the text bridge and full of people)")
    ap.add_argument("--above-normal", action="store_true",
                    help="run this process at ABOVE_NORMAL priority (Windows): try it if her sentence stutters "
                         "on a busy machine; it takes CPU from her and LM Studio while it runs")
    ap.add_argument("--check", action="store_true", help="check preconditions and exit; connects to nothing")
    return ap


def raise_priority() -> str:
    """Put this process at ABOVE_NORMAL priority; returns what happened.  Never raises.

    Why it exists: the audio review (2026-10-05) measured the 20 ms player thread's jitter p99 at 0.4-2 ms on this
    machine as it is, but 9-27 ms (and 83 ms worst) once six or more busy processes compete, and raising only the
    player THREAD's priority did nothing while raising the whole PROCESS gave p99 0.43 ms at twelve hogs.  The
    limit is CPU scheduling, not the GIL.  Off by default: a stutter that only appears under load is itself the
    finding the first live run should report, and this is the cheap thing to try next."""
    try:
        import psutil
        p = psutil.Process()
        flag = getattr(psutil, "ABOVE_NORMAL_PRIORITY_CLASS", None)
        if flag is None:
            return "not available on this platform"
        p.nice(flag)
        return "process priority is now above normal"
    except Exception as e:  # noqa: BLE001
        return "could not raise the priority: %s" % type(e).__name__


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    args = build_parser().parse_args(argv)
    if args.out is None:
        args.out = os.path.join(DEFAULT_OUT_ROOT, time.strftime("%Y%m%d-%H%M%S"))
    if args.stop_file is None:
        args.stop_file = os.path.join(args.out, "STOP")
    return args


def in_git_tree(path: str) -> bool:
    """True when `path` or any parent folder holds a .git (a work tree, or a worktree file)."""
    p = os.path.abspath(path)
    while True:
        if os.path.exists(os.path.join(p, ".git")):
            return True
        parent = os.path.dirname(p)
        if parent == p:
            return False
        p = parent


def preconditions(args: argparse.Namespace, *, free_gb: float, token_present: bool, lock_free: bool,
                  out_in_git: bool = False) -> List[str]:
    """Reasons to refuse to start (empty list = go).  Pure so a test can drive every branch."""
    bad: List[str] = []
    if out_in_git and not args.check:
        bad.append("--out %s is inside a git work tree: the recordings and logs would land in a repository; "
                   "use a folder outside it (default %s)" % (args.out, DEFAULT_OUT_ROOT))
    if not token_present:
        bad.append("%s is not set in this shell (it is never printed or logged)" % TOKEN_ENV)
    if not args.check and not args.channel:
        bad.append("--channel is required (a voice channel id or exact name)")
    if free_gb < args.min_free_ram_gb:
        bad.append("only %.2f GB of RAM is free, the spike needs %.1f GB (she and LM Studio share this machine)"
                   % (free_gb, args.min_free_ram_gb))
    if not lock_free:
        bad.append("another spike holds the lock %s" % LOCK_PATH)
    if not (1.0 <= args.seconds <= MAX_SECONDS):
        bad.append("--seconds must be between 1 and %d (the recorder keeps every speaker's audio in RAM)" % MAX_SECONDS)
    if not args.no_speak and args.speak_at >= args.seconds:
        bad.append("--speak-at must be before --seconds (or use --no-speak)")
    return bad


def find_voice_channel(guilds: Any, spec: str, guild_id: Optional[int] = None) -> Tuple[Any, str]:
    """(channel, "") or (None, why).  Voice channels only: stage channels are not E2EE-exempt here."""
    cands = [(g, c) for g in guilds if guild_id in (None, g.id) for c in g.voice_channels]
    if spec.isdigit():
        hit = [c for _g, c in cands if c.id == int(spec)]
    else:
        hit = [c for _g, c in cands if c.name.lower() == spec.lower()]
    if len(hit) == 1:
        return hit[0], ""
    if not hit:
        names = ", ".join(sorted("%s (%s)" % (c.name, c.id) for _g, c in cands)) or "none"
        return None, "no voice channel matches %r; the bot sees: %s" % (spec, names)
    return None, "%d voice channels match %r; pass --guild or the channel id" % (len(hit), spec)


def channel_privacy_note(ch: Any) -> str:
    """A warning line when the channel is not the private room the runbook asks for ("" when nothing to say).

    Only warns: the owner's decision is that consent is implied on this private server.  The spike is still
    meant for the owner alone, and a note costs nothing.  Never raises (a half-cached guild is normal)."""
    notes: List[str] = []
    try:
        if getattr(ch.permissions_for(ch.guild.default_role), "view_channel", False):
            notes.append("#%s is visible to @everyone, so anyone may join it and would be recorded" % ch.name)
    except Exception:  # noqa: BLE001
        pass
    try:
        humans = [m for m in ch.members if not getattr(m, "bot", False)]
        if len(humans) > 1:
            notes.append("%d people are in #%s now and every one of them is recorded" % (len(humans), ch.name))
    except Exception:  # noqa: BLE001
        pass
    return ("NOTE: " + "; ".join(notes) + ".") if notes else ""


class KernelLock:
    """One spike at a time: a kernel lock like the bridge's (dies with the process, no stale file)."""

    def __init__(self, path: Optional[str] = None) -> None:
        self.path, self.fd = path or LOCK_PATH, None

    def try_acquire(self) -> bool:
        fd = os.open(self.path, os.O_RDWR | os.O_CREAT)
        try:
            if os.name == "nt":
                import msvcrt
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            else:  # pragma: no cover - the owner's machine is Windows
                import fcntl
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(fd)
            return False
        self.fd = fd
        return True

    def release(self) -> None:
        if self.fd is None:
            return
        try:
            if os.name == "nt":
                import msvcrt
                os.lseek(self.fd, 0, os.SEEK_SET)
                msvcrt.locking(self.fd, msvcrt.LK_UNLCK, 1)
            os.close(self.fd)
        except OSError:
            pass
        self.fd = None


class Decimator:
    """Streaming 48 kHz stereo s16le -> 16 kHz mono s16le (FIR low-pass, state kept between 20 ms frames).

    Not her np.interp and not a per-frame resample_poly (which rings at every frame edge).
    """

    def __init__(self) -> None:
        import numpy as np
        from scipy import signal
        self._np, self._signal = np, signal
        self._h = signal.firwin(121, 7000.0, fs=48000.0)
        self._zi = np.zeros(len(self._h) - 1)

    def push(self, pcm48k_stereo: bytes) -> bytes:
        np = self._np
        x = np.frombuffer(pcm48k_stereo, dtype=np.int16).astype(np.float64)
        if len(x) % 2:
            x = x[:-1]
        mono = x.reshape(-1, 2).mean(axis=1)
        y, self._zi = self._signal.lfilter(self._h, [1.0], mono, zi=self._zi)
        return np.clip(y[::3], -32768, 32767).astype(np.int16).tobytes()


class UserRecorder:
    """The sink callback: 16 kHz audio per user in memory, plus the delivery bookkeeping."""

    def __init__(self, clock=time.monotonic) -> None:
        self._clock = clock
        self.audio: Dict[int, bytearray] = {}
        self._dec: Dict[int, Decimator] = {}
        self.frames: Dict[int, int] = {}
        self.voiced: Dict[int, int] = {}
        self.substituted: Dict[int, int] = {}
        self.last_voiced_t: Optional[float] = None

    def on_pcm(self, user_id: int, data: Any) -> None:
        if user_id not in self._dec:
            self._dec[user_id] = Decimator()
            self.audio[user_id] = bytearray()
        self.audio[user_id] += self._dec[user_id].push(data.pcm)
        self.frames[user_id] = self.frames.get(user_id, 0) + 1
        if data.substituted:
            self.substituted[user_id] = self.substituted.get(user_id, 0) + 1
        elif not data.silence:
            self.voiced[user_id] = self.voiced.get(user_id, 0) + 1
            self.last_voiced_t = self._clock()

    def write_wavs(self, out_dir: str) -> Dict[str, str]:
        paths: Dict[str, str] = {}
        for uid, pcm in self.audio.items():
            p = os.path.join(out_dir, "user_%s.wav" % uid)
            with wave.open(p, "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(16000)
                w.writeframes(bytes(pcm))
            paths[str(uid)] = p
        return paths


def verdict(stats: Dict[str, Any]) -> Tuple[str, List[Tuple[str, str, str]]]:
    """(overall, [(check, PASS|FAIL|INCONCLUSIVE|MANUAL, detail)]) from the guard snapshot plus spike facts."""
    g = stats["guard"]
    rows: List[Tuple[str, str, str]] = []
    pw = g["post_warmup"]
    voiced = pw["ok"] + pw["plain"] + pw["fail"] + pw["not_ready"]
    rate = g["voiced_success_rate"]
    if voiced < MIN_VOICED_FRAMES or rate is None:
        rows.append(("voiced frames decrypt and decode (>= 98% after 2 s)", "INCONCLUSIVE",
                     "only %d voiced frames after the warm-up (need %d): did you speak?" % (voiced, MIN_VOICED_FRAMES)))
    else:
        rows.append(("voiced frames decrypt and decode (>= 98% after 2 s)", "PASS" if rate >= MIN_SUCCESS_RATE else "FAIL",
                     "%.1f%% of %d (ok %d, plain %d, failed %d, not ready %d, decode errors %d)"
                     % (rate * 100, voiced, pw["ok"], pw["plain"], pw["fail"], pw["not_ready"], pw["decode_fail"])))
    # The spike's one question is "does DAVE receive work", and plain frames count as successes above (a call
    # still in its passthrough phase would pass the 98% row with davey never touched).  So the run only PASSes
    # when davey itself decrypted a real amount of speech; otherwise it is INCONCLUSIVE, not a pass.
    dave_ok = pw["ok"]
    ver = stats.get("dave_protocol_version")
    if dave_ok >= MIN_DAVE_FRAMES:
        rows.append(("davey decrypted real speech (>= %d frames)" % MIN_DAVE_FRAMES, "PASS", "%d frames decrypted by davey" % dave_ok))
    else:
        rows.append(("davey decrypted real speech (>= %d frames)" % MIN_DAVE_FRAMES, "INCONCLUSIVE",
                     "only %d frames were decrypted by davey after the warm-up (plain %d, dave protocol version %s): "
                     "DAVE receive was not proven; run again and keep talking" % (dave_ok, pw["plain"], ver)))
    onset = g["max_onset_loss_after_warmup_s"]
    if onset is None:
        rows.append(("speech-onset loss <= 0.5 s", "INCONCLUSIVE", "no utterance after the warm-up was measured"))
    else:
        rows.append(("speech-onset loss <= 0.5 s", "PASS" if onset <= MAX_ONSET_LOSS_S else "FAIL",
                     "worst %.2f s (including the first utterance: %s s)" % (onset, g["max_onset_loss_s"])))
    w = g["window10"]
    rows.append(("no 10 s window above 20% failures", "INCONCLUSIVE" if w["evaluated"] == 0 else ("PASS" if w["over"] == 0 else "FAIL"),
                 "%d windows judged, %d over 20%%, worst %.0f%%" % (w["evaluated"], w["over"], w["max_ratio"] * 100)))
    alive = stats["receiver_alive_at_end"]
    age = stats["last_voiced_age_s"]
    ok_deliver = alive and (age is None or age <= STILL_DELIVERING_S)
    rows.append(("receiver still delivering at the end", "PASS" if ok_deliver else "FAIL",
                 "receiver alive=%s, last voiced frame %s s before the end" % (alive, "never" if age is None else "%.1f" % age)))
    rows.append(("no rejoin needed", "FAIL" if g["needs_rejoin"] else "PASS", str(g["rejoin_reason"] or "watchdog quiet")))
    sp = stats["spoke"]
    rows.append(("she was encrypted before her first frame", "PASS" if sp["can_encrypt_before"] else ("MANUAL" if not sp["attempted"] else "FAIL"),
                 "can_encrypt=%s, spoke=%s %s" % (sp["can_encrypt_before"], sp["played"], sp.get("note", ""))))
    rows.append(("you heard her sentence without stutter", "MANUAL", "answer by ear"))
    rows.append(("user WAV is intelligible", "MANUAL", "listen to the WAV files in the output folder"))
    states = [r[1] for r in rows if r[1] != "MANUAL"]
    overall = "FAIL" if "FAIL" in states else ("INCONCLUSIVE" if "INCONCLUSIVE" in states else "PASS")
    return overall, rows


def summary_text(stats: Dict[str, Any], overall: str, rows: List[Tuple[str, str, str]]) -> str:
    g = stats["guard"]
    lines = ["", "=" * 72, "DAVE receive spike: %s  (%.0f s, channel %s)" % (overall, stats["elapsed_s"], stats["channel"]), "=" * 72]
    for name, state, detail in rows:
        lines.append("  %-13s %s -- %s" % (state, name, detail))
    lines.append("  first mapped+decrypted frame %s s after listen(); first frame of any kind %s s"
                 % (g["time_to_first_ok_s"], g["time_to_first_frame_s"]))
    for uid, u in g["users"].items():
        lines.append("  user %s: ok %d silence %d plain %d fail %d (%s) held-then-released %d not_ready %d decode_fail %d"
                     % (uid, u["ok"], u["silence"], u["plain"], u["fail"], u["fail_reasons"], u["unmapped"], u["not_ready"], u["decode_fail"]))
        if u["plain"]:
            lines.append("    plain frames (size:first byte = count): %s" % u["plain_sizes"])
    lines.append("  unmapped frames dropped by ssrc: %s, keepalive %s, transport %s" % (g["unmapped_expired_by_ssrc"], g["keepalive"], g["transport"]))
    if stats.get("aborted"):
        lines.append("  ABORTED: %s (the run was cut short, so it proves nothing)" % stats["aborted"])
    if stats.get("receiver_died_why"):
        lines.append("  RECEIVER DIED at %s s: %s" % (stats.get("receiver_died_at_s"), stats["receiver_died_why"]))
    lines.append("  files: %s" % stats["out"])
    return "\n".join(lines)


# ------------------------------------------------------------------ the live part

def synth_sentence(text: str, voice_path: str) -> bytes:
    """Piper (CPU) -> 48 kHz stereo s16le bytes, a multiple of 3840 (one 20 ms frame)."""
    import numpy as np
    from math import gcd
    from piper import PiperVoice
    from scipy.signal import resample_poly
    voice = PiperVoice.load(voice_path)
    chunks = list(voice.synthesize(text))
    rate = chunks[0].sample_rate
    x = np.concatenate([c.audio_int16_array for c in chunks]).astype(np.float32)
    g = gcd(48000, rate)
    y = resample_poly(x, 48000 // g, rate // g) * 0.8  # Piper's peaks reach full scale; headroom for the resampler and Opus
    stereo = np.repeat(np.clip(y, -32768, 32767).astype(np.int16)[:, None], 2, axis=1).tobytes()
    pad = (-len(stereo)) % 3840
    return stereo + b"\0" * pad


def once_source(data: bytes) -> Any:
    """48 kHz stereo s16le bytes as a discord.AudioSource: exact 3840-byte frames, then b"" (the end).

    A real AudioSource subclass, built on demand: VoiceClient.play() type-checks isinstance(source,
    AudioSource) and raises TypeError for a duck-typed object, and importing discord.py at module level
    would make the pure helpers above unimportable without the voice venv."""
    from discord import AudioSource

    class OnceSource(AudioSource):
        def __init__(self, pcm: bytes) -> None:
            self.data, self.i = pcm, 0

        def read(self) -> bytes:
            chunk = self.data[self.i:self.i + 3840]
            self.i += 3840
            return chunk

        def is_opus(self) -> bool:
            return False

    return OnceSource(data)


def _log_setup(out_dir: str) -> Tuple[logging.Logger, logging.Handler]:
    h = logging.FileHandler(os.path.join(out_dir, "spike.log"), encoding="ascii", errors="replace")
    h.setFormatter(logging.Formatter("[%(asctime)s] %(name)s %(levelname)s %(message)s"))
    root = logging.getLogger()
    root.addHandler(h)
    root.setLevel(logging.INFO)  # NEVER DEBUG: discord.py's debug level dumps voice-ws payloads (session secrets)
    return logging.getLogger("spike"), h


async def run(args: argparse.Namespace, token: str) -> int:
    os.makedirs(args.out, exist_ok=True)
    log, handler = _log_setup(args.out)
    try:
        return await _run(args, token, log)
    finally:
        logging.getLogger().removeHandler(handler)
        handler.close()


async def _run(args: argparse.Namespace, token: str, log: logging.Logger) -> int:
    import discord
    from astra_voice.recv import CallbackSink, DaveGuard, GuardConfig, VoiceRecvClient, check_private_apis

    api = check_private_apis()
    if not api["ok"]:
        print("private API drift detected, refusing to connect: %s" % api["failed"])
        return 2
    pcm_out = None
    if not args.no_speak:
        loop0 = asyncio.get_running_loop()
        print("synthesising her sentence (CPU, a few seconds) ...", flush=True)
        pcm_out = await loop0.run_in_executor(None, synth_sentence, SENTENCE, args.voice)

    # the Intents object is the proof of "never reads text": no message_content, no messages at all
    intents = discord.Intents(guilds=True, voice_states=True)
    assert not intents.message_content and not intents.messages and not intents.members and not intents.presences
    client = discord.Client(intents=intents)
    try:
        await client.login(token)
    except discord.LoginFailure:
        print("Discord refused the login (check the token in %s)" % TOKEN_ENV)
        await client.close()
        return 5
    connector = asyncio.create_task(client.connect(reconnect=False))
    stats: Dict[str, Any] = {"channel": args.channel, "out": args.out, "args": {k: v for k, v in vars(args).items()},
                             "versions": api["versions"], "private_api_checks": api["ok"],
                             "spoke": {"attempted": not args.no_speak, "can_encrypt_before": False, "played": False}}
    vc = None
    exit_code = 0
    try:
        ready = asyncio.ensure_future(client.wait_until_ready())
        await asyncio.wait({ready, connector}, timeout=45, return_when=asyncio.FIRST_COMPLETED)
        if not ready.done():
            ready.cancel()
            # type and message only: aiohttp's ClientResponseError.__repr__ carries the request headers, and
            # with them the Authorization header (verified with a fake token in the 2026-10-05 review)
            exc = connector.exception() if connector.done() and not connector.cancelled() else None
            why_not = "%s: %s" % (type(exc).__name__, exc) if exc is not None else "no READY within 45 s"
            print("the gateway did not become ready: %s" % why_not)
            return 5
        ch, why = find_voice_channel(client.guilds, args.channel, args.guild)
        if ch is None:
            print(why)
            return 5
        if ch.name.lower() == "general" and not args.allow_public:
            # The text bridge watches channels by NAME for every channel type, and Discord's default voice
            # channel is called General: the spike would record and speak to whoever is in the main room.
            print("refusing to join #%s: a channel named 'general' is the public room (and may be watched by the "
                  "text bridge). Use a private test channel, or pass --allow-public if you really mean it." % ch.name)
            return 5
        perms = ch.permissions_for(ch.guild.me)
        if not (perms.connect and perms.speak):
            print("the bot lacks Connect/Speak in #%s; give it permissions integer %d" % (ch.name, PERMISSIONS))
            return 5
        stats["channel"] = "%s (%s)" % (ch.name, ch.id)
        note = channel_privacy_note(ch)
        if note:
            print(note, flush=True)
        rec = UserRecorder(clock=lambda: _CLOCK())
        vc = await asyncio.wait_for(ch.connect(cls=VoiceRecvClient, timeout=30.0, reconnect=True), 45)
        guard = DaveGuard.for_voice_client(
            vc, config=GuardConfig(plaintext=args.plaintext),
            allow_user=lambda uid: not getattr(ch.guild.get_member(uid), "bot", False))
        vc.listen(CallbackSink(rec.on_pcm), guard=guard, after=lambda e: log.info("listen ended: %r", e))
        t0 = _CLOCK()
        print("listening in #%s for %.0f s.  SPEAK NOW: count one to ten slowly." % (ch.name, args.seconds), flush=True)
        cues = {args.seconds - 12.0: "SPEAK AGAIN NOW (this checks the receiver is still alive)"}
        spoken = False
        waiting_said = False
        dead_said = False
        next_ram_check = t0 + RAM_CHECK_EVERY_S
        # she waits for the E2EE session up to SPEAK_WAIT_S after --speak-at, but never past 6 s before the end
        # of the run (a sentence is about 5 s) and never before --speak-at itself
        speak_deadline = max(args.speak_at, min(args.seconds - 6.0, args.speak_at + SPEAK_WAIT_S))
        while True:
            el = _CLOCK() - t0
            if el >= args.seconds or os.path.exists(args.stop_file):
                break
            if not vc.is_connected():
                stats["disconnected_at_s"] = round(el, 2)
                log.warning("voice client disconnected at %.1f s", el)
                break
            if _CLOCK() >= next_ram_check:
                next_ram_check += RAM_CHECK_EVERY_S
                free = _FREE_GB()
                if free is not None and free < ABORT_FREE_RAM_GB:
                    stats["aborted"] = "low_ram: %.2f GB free at %.1f s" % (free, el)
                    print("ABORTING: only %.2f GB of RAM is free (limit %.1f GB); leaving and writing what was recorded"
                          % (free, ABORT_FREE_RAM_GB), flush=True)
                    log.warning("aborting: %s", stats["aborted"])
                    break
            if not dead_said:
                # A dead receiver is not only a thread: discord.py's own voice-ws poller can end while the state
                # stays 'connected'.  Say so the moment it happens instead of at the final summary.
                try:
                    why_dead = vc._reader._liveness() if (vc._reader and vc._reader.active) else None
                except Exception:  # noqa: BLE001
                    why_dead = None
                if why_dead:
                    dead_said = True
                    stats["receiver_died_at_s"] = round(el, 2)
                    stats["receiver_died_why"] = why_dead
                    log.warning("receiver dead at %.1f s: %s", el, why_dead)
                    print("RECEIVER DEAD at %.0f s: %s (the run goes on to the end so the summary is complete)" % (el, why_dead), flush=True)
            if pcm_out is not None and not spoken and el >= args.speak_at:
                sp = stats["spoke"]
                can_enc = bool(vc._connection.can_encrypt)  # discord.py sends PLAINTEXT when this is false
                if can_enc or el >= speak_deadline:
                    spoken = True
                    sp["can_encrypt_before"] = can_enc
                    if can_enc:
                        vc.play(once_source(pcm_out), application="voip", bitrate=64)
                        sp["played"] = True
                        print("she is speaking now ...", flush=True)
                    else:
                        sp["note"] = "E2EE session not ready: she stayed silent instead of sending plaintext"
                        print(sp["note"], flush=True)
                elif not waiting_said:
                    # The MLS handshake can take longer than --speak-at.  One look at can_encrypt made a slow
                    # handshake a FAIL for the run; she asks again every 0.25 s until the deadline instead.
                    waiting_said = True
                    print("waiting for the E2EE session before she speaks ...", flush=True)
            for at in list(cues):
                if el >= at:
                    print(cues.pop(at), flush=True)
            await _SLEEP(0.25)
        stats["elapsed_s"] = round(_CLOCK() - t0, 2)
        stats["receiver_alive_at_end"] = bool(vc._reader and vc._reader.active and vc._reader._liveness() is None)
        stats["last_voiced_age_s"] = None if rec.last_voiced_t is None else round(_CLOCK() - rec.last_voiced_t, 2)
        guard.tick()
        stats["guard"] = guard.snapshot()
        stats["audio_seconds"] = {str(u): round(len(b) / 32000.0, 2) for u, b in rec.audio.items()}
        stats["voiced_frames"], stats["substituted_frames"] = rec.voiced, rec.substituted
        stats["dave_protocol_version"] = int(vc._connection.dave_protocol_version)
        stats["wavs"] = rec.write_wavs(args.out)
        overall, rows = verdict(stats)
        stats["verdict"] = {"overall": overall, "rows": rows}
        exit_code = {"PASS": 0, "FAIL": 1, "INCONCLUSIVE": 6}[overall]
        if stats.get("aborted"):
            exit_code = 4  # a run the safety rails cut short proves nothing, whatever the partial rows say
        print(summary_text(stats, overall, rows), flush=True)
    except asyncio.TimeoutError:
        print("timed out joining or connecting; leaving")
        exit_code = 5
    except Exception as e:  # noqa: BLE001 - a throwaway script: say what broke, still leave cleanly
        print("the spike failed: %s: %s" % (type(e).__name__, e))
        log.exception("spike failed")
        exit_code = 5
    finally:
        # always leave, always close: a stuck voice connection would keep her "in the call"
        if vc is not None:
            try:
                vc.stop_listening()
            except Exception:  # noqa: BLE001
                pass
            try:
                await asyncio.wait_for(vc.disconnect(force=True), 10)
            except Exception:  # noqa: BLE001
                log.exception("disconnect failed")
        try:
            await asyncio.wait_for(client.close(), 10)
        except Exception:  # noqa: BLE001
            pass
        connector.cancel()
        try:
            with open(os.path.join(args.out, "stats.json"), "w", encoding="ascii") as fh:
                json.dump(stats, fh, indent=1, sort_keys=True, default=str)
        except Exception:  # noqa: BLE001
            log.exception("could not write stats.json")
    return exit_code


def main(argv: Optional[List[str]] = None) -> int:
    try:
        sys.stdout.reconfigure(errors="replace")
    except Exception:  # noqa: BLE001 - a captured or odd stream: print as it is
        pass
    args = parse_args(argv)
    lock = KernelLock()
    lock_free = lock.try_acquire()
    try:
        try:
            import psutil
            free_gb = psutil.virtual_memory().available / 1e9
        except Exception:  # noqa: BLE001
            free_gb = 0.0
        token = os.environ.get(TOKEN_ENV, "").strip()
        bad = preconditions(args, free_gb=free_gb, token_present=bool(token), lock_free=lock_free,
                            out_in_git=in_git_tree(args.out))
        if args.check:
            from astra_voice.recv import check_private_apis
            api = check_private_apis()
            print("preconditions: %s" % ("READY" if not bad else "NOT READY"))
            for b in bad:
                print("  NO  " + b)
            print("private API check: %s %s" % ("ok" if api["ok"] else "FAILED " + str(api["failed"]), api["versions"]))
            print("free RAM %.2f GB; voice file %s: %s" % (free_gb, args.voice, "found" if os.path.exists(args.voice) else "MISSING"))
            return 0 if (not bad and api["ok"]) else 2
        if bad:
            for b in bad:
                print("refusing to run: " + b)
            return 3 if not lock_free else 2
        if args.above_normal:
            print(raise_priority(), flush=True)
        try:
            return asyncio.run(asyncio.wait_for(run(args, token), timeout=args.seconds + HARD_TIMEOUT_EXTRA_S))
        except asyncio.TimeoutError:
            print("hard timeout: gave up after %.0f s" % (args.seconds + HARD_TIMEOUT_EXTRA_S))
            return 4
        except KeyboardInterrupt:
            print("interrupted")
            return 4
    finally:
        lock.release()


if __name__ == "__main__":
    sys.exit(main())
