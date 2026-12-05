"""calllog.py -- what was said in a call, who said it, and to whom (a guess).

One append-only JSONL file per call under a directory (the plan puts it at
astra_workspace/discord/voice/calls/, git-ignored, human-readable, deletable).
This is "register what was said and to whom" of the owner's wish, in the one
form the later stages can read back: Stage 2 answers questions about a call
from these rows, so a row is a fact about what the microphone path heard, not
an opinion -- except `said_to`, which is a labelled guess.

    log = CallLog(dir, clock=time.time)
    log.open_call(guild="Jaspie's server", channel="astra-voice-test", owner="Jaspie")
    log.participant(123456789012345678, "Morgan")
    log.add(transcript)                  # a stt.Transcript, or a dict
    log.her_line("I liked the ending best.", t0, t1, to=123456789012345678)
    log.set_gist("Morgan and Jaspie talked about the film.")     # Stage 2
    log.close_call("owner_stop")
    log.read_last(20)

ROWS (one JSON object per line, ASCII, LF; user ids are STRINGS because a
Discord snowflake is above 2**53 and a JavaScript reader would round it):
  {"k":"call", "call", "t", "guild", "channel", "owner", "v":1}
  {"k":"join"|"leave", "call", "t", "user_id", "name"}
  {"k":"utt",  "call", "seq", "t", "user_id", "name", "text", "t0", "t1",
                "said_to":{"who","name","confidence","reason"},
                "overlapped", "dropped_before", "avg_logprob", "no_speech_prob"}
  {"k":"her",  "call", "seq", "t", "text", "t0", "t1", "said_to":{...}}
  {"k":"echo", "call", "seq", "t", "user_id", "name", "text", "t0", "t1", "score", "zone"}
  {"k":"ev",   "call", "t", "what", ...counters and ids, never text}
  {"k":"gist", "call", "t", "text", "source"}
  {"k":"end",  "call", "t", "why", "utts"}
`t` is the WALL clock (the injected clock) when the row was written; `t0` and
`t1` are the segment's own times in the caller's time base (the Segmenter's
monotonic clock), good for ordering and for gaps inside one process, not for a
calendar. `said_to.who` is a user id string, "astra", or null.

RULES THAT CAME FROM THE THINGS THAT GO WRONG:
- It NEVER RAISES into a caller. The audio and STT threads call this, and a
  full disk or a locked file must not take the call down. The price of that is
  silence, so a failure is counted (`errors`, `last_error`) and handed to the
  optional `on_error` callback, which the bot logs -- the exception text only,
  never a transcript.
- A row is ONE os.write of one whole line on a file opened O_APPEND|O_BINARY,
  so a crash leaves at most a torn last line, which every reader skips, and
  Windows does not turn the newline into CRLF.
- `add` with no call open opens one on its own (marked auto): a transcript is
  never dropped because the open-call message was missed.
- Her own voice heard back through a person's microphone is filed as k="echo"
  and not as that person's utterance, when an EchoGuard is given (see echo.py).
- Nothing here purges. The owner decided (2026-10-05) that transcripts are
  kept and that there is no purge machinery; a call is a file, and deleting the
  file deletes the call.
"""
from __future__ import annotations

import copy
import functools
import json
import math
import logging
import os
import re
import threading
import time
from collections import deque
from typing import Any, Callable, Deque, Dict, Iterable, List, Optional, Sequence

from . import HER_NAME
from .addressing import DEFAULT_ALIASES, HER, guess_addressee

# \Z, not $: `$` also matches before a trailing newline, so "c-abcd\n" passed as a call id and then read as an empty call
CALL_ID_RE = re.compile(r"^c-[0-9A-Za-z-]{4,40}\Z")
TEXT_MAX = 4000
_TAIL_BYTES = 2 * 1024 * 1024       # read_last looks at most this far back from the end of a call
READ_MAX_ROWS = 10000
# A transcript is ready 1-3 s after its speech ends, so the last line of a call
# arrives AFTER `!voice stop` closed it. Such a straggler is appended to the
# call it belongs to (marked "late") for this long, instead of opening a stray
# auto call that holds one sentence.
LATE_S = 15.0
_O_BINARY = getattr(os, "O_BINARY", 0)


def _safe(default: Any = None):
    """Never raise into the caller: count the failure, return `default`."""
    def deco(fn):
        @functools.wraps(fn)
        def wrapper(self, *a, **k):
            try:
                return fn(self, *a, **k)
            except Exception as e:  # noqa: BLE001 -- the call must not die of its own log
                self._fail(e)
                return copy.copy(default)
        return wrapper
    return deco


def _json_default(o: Any) -> Any:
    item = getattr(o, "item", None)          # numpy scalars
    if callable(item):
        try:
            return item()
        except Exception:  # noqa: BLE001
            pass
    return str(o)


def _num(x: Any) -> Optional[float]:
    try:
        f = float(x)
    except (TypeError, ValueError):
        return None
    return None if (math.isnan(f) or math.isinf(f)) else f


def _r3(x: Any) -> Optional[float]:
    f = _num(x)
    return None if f is None else round(f, 3)


def _sid(x: Any) -> Optional[str]:
    return None if x is None else str(x)


def _field(item: Any, *names: str, default: Any = None) -> Any:
    """First present field of a dict or an object (a Transcript)."""
    for n in names:
        if isinstance(item, dict):
            if n in item and item[n] is not None:
                return item[n]
        else:
            v = getattr(item, n, None)
            if v is not None:
                return v
    return default


class CallLog:
    def __init__(self, path_dir: Any, clock: Callable[[], float] = time.time, *,
                 aliases: Iterable[str] = DEFAULT_ALIASES, weak_aliases: Iterable[str] = (),
                 her_id: Any = None, her_name: str = HER_NAME,
                 echo_guard: Any = None, guesser: Optional[Callable[..., Any]] = guess_addressee,
                 on_error: Optional[Callable[[str], None]] = None, recent: int = 24):
        self._dir = str(path_dir)
        self._clock = clock
        self._aliases = tuple(aliases)
        self._weak = tuple(weak_aliases)
        self._her_id = _sid(her_id)
        self._her_name = str(her_name)
        self._echo = echo_guard
        self._guess = guesser
        self._on_error = on_error
        self._lock = threading.RLock()
        self._call: Optional[str] = None
        self._path: Optional[str] = None
        self._closed_at: Optional[float] = None    # set once close_call has ended `_call`; see LATE_S
        self._tail_ok: set = set()                 # files whose last byte was checked this process
        self._seq = 0
        self._utts = 0
        self._people: Dict[str, str] = {}
        self._recent: Deque[Dict[str, Any]] = deque(maxlen=max(4, int(recent)))
        self.errors = 0
        self.last_error = ""
        self.rows_written = 0

    # ------------------------------------------------------------ plumbing
    def _fail(self, e: BaseException) -> None:
        self.errors += 1
        self.last_error = "{}: {}".format(type(e).__name__, str(e)[:120])
        cb = self._on_error
        if cb is not None:
            try:
                cb(self.last_error)
            except Exception:  # noqa: BLE001
                pass

    @property
    def call_id(self) -> Optional[str]:
        """The open call, or None; after close_call it is the call just ended
        until the next open (what read_last reads by default)."""
        return self._call

    @property
    def is_open(self) -> bool:
        return self._call is not None and self._closed_at is None

    @property
    def path(self) -> Optional[str]:
        return self._path

    def _file(self, call_id: str) -> str:
        return os.path.join(self._dir, call_id + ".jsonl")

    @staticmethod
    def _append(path: str, row: Dict[str, Any], lead: bytes = b"") -> None:
        line = json.dumps(row, ensure_ascii=True, separators=(",", ":"), default=_json_default) + "\n"
        data = lead + line.encode("ascii")
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | _O_BINARY, 0o666)
        try:
            view = memoryview(data)
            while view:
                n = os.write(fd, view)
                view = view[n:]
        finally:
            os.close(fd)

    @staticmethod
    def _lead_for(path: str) -> bytes:
        """b"\\n" if the file does not end in a newline (a write that was cut off
        by a full disk or a crash), else b"". Without it the next row would be
        glued onto the torn one and BOTH would be lost to the reader."""
        try:
            with open(path, "rb") as fh:
                fh.seek(0, os.SEEK_END)
                if fh.tell() == 0:
                    return b""
                fh.seek(-1, os.SEEK_END)
                return b"" if fh.read(1) == b"\n" else b"\n"
        except OSError:
            return b""

    def _write(self, row: Dict[str, Any], path: Optional[str] = None) -> bool:
        p = path or self._path
        if not p:
            return False
        # The tail is checked the first time this process writes a file, and again
        # after any failed write (which may have left half a line).
        lead = b"" if p in self._tail_ok else self._lead_for(p)
        try:
            self._append(p, row, lead)
        except Exception:
            self._tail_ok.discard(p)
            raise
        self._tail_ok.add(p)
        self.rows_written += 1
        return True

    def _base(self, kind: str) -> Dict[str, Any]:
        row = {"k": kind, "call": self._call, "t": _r3(self._clock())}
        if self._closed_at is not None:
            row["late"] = True                       # a straggler after the end row
        return row

    def _name_of(self, who: Any) -> Optional[str]:
        if who is None:
            return None
        s = str(who)
        if s == HER or (self._her_id and s == self._her_id):
            return self._her_name
        return self._people.get(s)

    def _said_to(self, who: Any, conf: Any, reason: Any) -> Dict[str, Any]:
        w = None if who is None else (HER if str(who).lower() == HER else str(who))
        return {"who": w, "name": self._name_of(w), "confidence": round(float(conf or 0.0), 2),
                "reason": str(reason or "")}

    # ------------------------------------------------------------ a call
    @_safe(None)
    def open_call(self, guild: Any = None, channel: Any = None, owner: Any = None, *,
                  auto: bool = False) -> Optional[str]:
        """Start a call file and return its id ('c-2026-10-14-2012'), or None
        if the file could not be made. A call already open is closed first."""
        with self._lock:
            if self._call is not None and self._closed_at is None:
                self.close_call("superseded")
            os.makedirs(self._dir, exist_ok=True)
            stamp = time.strftime("c-%Y-%m-%d-%H%M", time.localtime(self._clock()))
            cid, n = stamp, 1
            while True:
                path = self._file(cid)
                try:
                    os.close(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _O_BINARY, 0o666))
                    break
                except FileExistsError:
                    n += 1
                    cid = "{}-{}".format(stamp, n)
                    if n > 99:
                        raise
            self._call, self._path = cid, path
            self._closed_at = None
            self._seq = self._utts = 0
            self._people = {}
            self._recent.clear()
            row = self._base("call")
            row.update(guild=None if guild is None else str(guild), channel=None if channel is None else str(channel),
                       owner=None if owner is None else str(owner), v=1)
            if auto:
                row["auto"] = True
            self._write(row)
            return cid

    @_safe(None)
    def close_call(self, why: str = "", gist: Optional[str] = None) -> None:
        """End the call (idempotent). `gist`, if given, is registered first."""
        with self._lock:
            if self._call is None or self._closed_at is not None:
                return
            if gist:
                self.set_gist(gist, source="close")
            row = self._base("end")
            row.update(why=str(why or ""), utts=self._utts)
            try:
                self._write(row)
            finally:
                # keep _call/_path: stragglers (LATE_S) and read_last's default
                self._closed_at = _num(self._clock())
                if self._closed_at is None:
                    self._closed_at = 0.0
                self._recent.clear()

    def _ensure_open(self) -> bool:
        """A call to write into: the open one; the one that ended a moment ago
        (the row is marked late); else a new auto call."""
        if self._call is not None and self._closed_at is None:
            return True
        if self._call is not None and self._closed_at is not None:
            now = _num(self._clock())
            if now is not None and 0.0 <= now - self._closed_at <= LATE_S:
                return True
        self.open_call(None, None, None, auto=True)
        return self._call is not None and self._closed_at is None

    # ------------------------------------------------------------ people
    @_safe(None)
    def participant(self, user_id: Any, name: Any, joined: bool = True) -> None:
        """Somebody is in the call (or left). Names feed the addressee guess."""
        with self._lock:
            if not self._ensure_open():
                return
            uid, nm = str(user_id), str(name if name is not None else "")
            if joined:
                if self._people.get(uid) == nm:
                    return
                self._people[uid] = nm
                row = self._base("join")
            else:
                row = self._base("leave")
                self._people.pop(uid, None)
            row.update(user_id=uid, name=nm)
            self._write(row)

    @_safe(None)
    def leave(self, user_id: Any) -> None:
        uid = str(user_id)
        name = self._people.get(uid, "")
        self.participant(uid, name, joined=False)

    @property
    def participants(self) -> Dict[str, str]:
        with self._lock:
            return dict(self._people)

    # ------------------------------------------------------------ rows
    @_safe(None)
    def add(self, item: Any) -> Optional[Dict[str, Any]]:
        """File one transcript (a stt.Transcript, a dict with the same fields,
        or anything with user_id/text/start/end) and return the row written,
        or None. A dict may carry `name`, `overlapped` and a ready-made
        `said_to`; without one the guess is made here (addressing.py)."""
        with self._lock:
            text = str(_field(item, "text", default="")).strip()
            uid = _sid(_field(item, "user_id", "who"))
            if uid is None or not text:
                return None
            if not self._ensure_open():
                return None
            name = _field(item, "name")
            if name is not None:
                self._people[uid] = str(name)
            t0 = _r3(_field(item, "start", "t0"))
            t1 = _r3(_field(item, "end", "t1"))
            if t1 is None:
                t1 = t0
            if t0 is None:
                t0 = t1
            self._seq += 1
            row = self._base("utt")
            row.update(seq=self._seq, user_id=uid, name=self._people.get(uid), text=text[:TEXT_MAX],
                       t0=t0, t1=t1)

            if self._echo is not None and t0 is not None:
                try:
                    ex = self._echo.explain(text, t0, t1) if hasattr(self._echo, "explain") else \
                        {"echo": bool(self._echo.is_echo(text, t0, t1))}
                except Exception as e:  # noqa: BLE001
                    self._fail(e)
                    ex = {"echo": False}
                if ex.get("echo"):
                    row["k"] = "echo"
                    row["score"] = ex.get("score")
                    row["zone"] = ex.get("zone")
                    self._write(row)
                    return row

            said = _field(item, "said_to")
            if isinstance(said, dict):
                st = self._said_to(said.get("who"), said.get("confidence", said.get("conf")), said.get("reason"))
            elif isinstance(said, (tuple, list)) and len(said) >= 3:
                st = self._said_to(said[0], said[1], said[2])
            else:
                heard_as = _field(item, "heard_as")
                st = self._guess_for(text, uid, t0, heard_as=heard_as)
            row["said_to"] = st
            if _field(item, "heard_as") is not None:
                row["heard_as"] = str(_field(item, "heard_as"))[:16]   # WAK-44: "owner" / "other" voice on this mic

            overlapped = bool(_field(item, "overlapped", default=False))
            if not overlapped and t0 is not None and t1 is not None:
                for r in self._recent:
                    if r["who"] != uid and r["t1"] is not None and r["t0"] is not None \
                            and r["t1"] > t0 and r["t0"] < t1:
                        overlapped = True
                        break
            row["overlapped"] = overlapped
            try:
                row["dropped_before"] = int(_field(item, "dropped_before", default=0) or 0)
            except (TypeError, ValueError):
                row["dropped_before"] = 0
            for src, dst in (("avg_logprob", "avg_logprob"), ("no_speech_prob", "no_speech_prob")):
                v = _r3(_field(item, src))
                if v is not None:
                    row[dst] = v
            self._utts += 1
            self._recent.append({"who": uid, "t0": t0, "t1": t1, "to": st["who"]})
            self._write(row)
            return row

    def _guess_for(self, text: str, uid: str, t0: Optional[float], heard_as: Any = None) -> Dict[str, Any]:
        if self._guess is None:
            return self._said_to(None, 0.0, "unclear")
        try:
            opts = _guess_options()
            if heard_as is not None and _address_by_voice_on():
                opts["heard_as"] = str(heard_as)   # WAK-44: only passed when known, so a test's own guesser need not know it
            who, conf, reason = self._guess(text, uid, _named_people(self._people), self._aliases, list(self._recent),
                                            t=t0, her_id=self._her_id, weak_aliases=self._weak, **opts)
        except Exception as e:  # noqa: BLE001 -- a bad guess must not lose the transcript
            self._fail(e)
            who, conf, reason = None, 0.0, "guess_failed"
        return self._said_to(who, conf, reason)

    @_safe(None)
    def her_line(self, text: Any, t0: Optional[float] = None, t1: Optional[float] = None,
                 to: Any = None, *, complete: Optional[bool] = None,
                 audio_frames: Optional[int] = None) -> Optional[Dict[str, Any]]:
        """What SHE said aloud (one clause or one reply), and to whom if known.
        Also tells the echo guard, so her voice coming back is not filed as a
        person."""
        s = str(text or "").strip()
        if not s:
            return None
        with self._lock:
            if not self._ensure_open():
                return None
            if self._echo is not None:
                try:
                    self._echo.she_spoke(s, t0, t1)
                except Exception as e:  # noqa: BLE001
                    self._fail(e)
            self._seq += 1
            a, b = _r3(t0), _r3(t1)
            row = self._base("her")
            row.update(seq=self._seq, text=s[:TEXT_MAX], t0=a, t1=b if b is not None else a,
                       said_to=self._said_to(to, 0.9 if to is not None else 0.0,
                                             "she_chose" if to is not None else "room"))
            if complete is not None:
                row["playback_complete"] = bool(complete)
            if audio_frames is not None:
                row["audio_frames_read"] = max(0, int(audio_frames))
            self._recent.append({"who": HER, "t0": a, "t1": b if b is not None else a, "to": _sid(to)})
            self._write(row)
            return row

    @_safe(None)
    def event(self, what: str, **fields: Any) -> None:
        """A counter row (decrypt statistics, a rejoin, a stop). Ids and
        numbers only: nothing said in the call belongs here."""
        with self._lock:
            if not self._ensure_open():
                return
            row = self._base("ev")
            row["what"] = str(what)
            row.update({k: v for k, v in fields.items() if k not in row})
            self._write(row)

    # ------------------------------------------------------------ gist (Stage 2)
    @_safe(None)
    def set_gist(self, text: Any, call_id: Optional[str] = None, source: str = "") -> Optional[Dict[str, Any]]:
        """Register the call's gist (a short summary) as a row. Works on the
        open call or, by id, on a finished one: Stage 2 writes it AFTER the
        call ends. The latest gist row of a call is its gist."""
        s = str(text or "").strip()
        if not s:
            return None
        with self._lock:
            cid = call_id or self._call
            if not cid or not CALL_ID_RE.match(str(cid)):
                return None
            path = self._path if cid == self._call else self._file(cid)
            if not os.path.isfile(path):
                return None
            row = {"k": "gist", "call": cid, "t": _r3(self._clock()), "text": s[:TEXT_MAX], "source": str(source or "")}
            self._write(row, path)
            return row

    @_safe(None)
    def gist(self, call_id: Optional[str] = None) -> Optional[str]:
        rows = self.read_call(call_id, kinds=("gist",))
        return rows[-1]["text"] if rows else None

    # ------------------------------------------------------------ reading
    def _resolve(self, call_id: Optional[str]) -> Optional[str]:
        if call_id:
            return str(call_id) if CALL_ID_RE.match(str(call_id)) else None
        if self._call:
            return self._call
        calls = self.list_calls()
        return calls[-1] if calls else None

    @_safe([])
    def list_calls(self) -> List[str]:
        """Call ids, oldest first."""
        if not os.path.isdir(self._dir):
            return []
        names = [f[:-6] for f in os.listdir(self._dir) if f.endswith(".jsonl") and CALL_ID_RE.match(f[:-6])]
        return sorted(names)

    @staticmethod
    def _parse(raw: bytes, torn_first: bool) -> List[Dict[str, Any]]:
        lines = raw.split(b"\n")
        if torn_first and lines:
            lines = lines[1:]                        # a tail read starts mid-line
        out = []
        for ln in lines:
            ln = ln.strip()
            if not ln:
                continue
            try:
                obj = json.loads(ln.decode("ascii", "replace"))
            except ValueError:
                continue                             # a torn last line after a crash
            if isinstance(obj, dict):
                out.append(obj)
        return out

    def _rows(self, path: str, tail_bytes: Optional[int] = None) -> List[Dict[str, Any]]:
        size = os.path.getsize(path)
        with open(path, "rb") as fh:
            if tail_bytes is not None and size > tail_bytes:
                fh.seek(size - tail_bytes)
                return self._parse(fh.read(), True)
            return self._parse(fh.read(), False)

    @_safe([])
    def read_call(self, call_id: Optional[str] = None, kinds: Optional[Sequence[str]] = None) -> List[Dict[str, Any]]:
        """Every row of a call (the open one, else the newest), oldest first;
        `kinds` filters by row kind. Capped at READ_MAX_ROWS (the newest)."""
        cid = self._resolve(call_id)
        path = self._file(cid) if cid else None
        if not path or not os.path.isfile(path):
            return []
        rows = self._rows(path)
        if kinds is not None:
            rows = [r for r in rows if r.get("k") in kinds]
        return rows[-READ_MAX_ROWS:]

    @_safe([])
    def read_last(self, n: int = 20, call_id: Optional[str] = None,
                  kinds: Optional[Sequence[str]] = ("utt", "her")) -> List[Dict[str, Any]]:
        """The last n rows of utterances and her own lines (pass kinds=None for
        every kind) of a call -- the open one, else the newest -- oldest first.
        What `!voice log 20` shows."""
        n = max(0, min(int(n), READ_MAX_ROWS))
        cid = self._resolve(call_id)
        path = self._file(cid) if cid else None
        if not n or not path or not os.path.isfile(path):
            return []
        rows = self._rows(path, tail_bytes=_TAIL_BYTES)
        if kinds is not None:
            rows = [r for r in rows if r.get("k") in kinds]
        return rows[-n:]

    @_safe({})
    def stats(self, call_id: Optional[str] = None) -> Dict[str, Any]:
        """Counts for a call, for `!voice status` and Stage 2: rows, utterances
        per person (with names and word counts), her lines, echoes, the gist."""
        cid = self._resolve(call_id)
        rows = self.read_call(cid)
        per: Dict[str, Dict[str, Any]] = {}
        out: Dict[str, Any] = {"call": cid, "rows": len(rows), "utts": 0, "her_lines": 0, "echoes": 0,
                               "per_user": per, "gist": None, "ended": False}
        for r in rows:
            k = r.get("k")
            if k == "utt":
                out["utts"] += 1
                p = per.setdefault(str(r.get("user_id")), {"name": r.get("name"), "utts": 0, "words": 0})
                p["utts"] += 1
                p["words"] += len(str(r.get("text") or "").split())
                if r.get("name"):
                    p["name"] = r["name"]
            elif k == "her":
                out["her_lines"] += 1
            elif k == "echo":
                out["echoes"] += 1
            elif k == "gist":
                out["gist"] = r.get("text")
            elif k == "end":
                out["ended"] = True
        return out


def _flag(name):
    """Group-presence switches (2026-10-17): default 0 = off, the old behaviour exactly."""
    return os.environ.get(name, "0").strip().lower() in ("1", "on", "yes", "true")


def _address_by_voice_on():
    """WAK-44 ASTRA_VOICE_ADDRESS_BY_VOICE (default 1): the voice check feeds the addressing guess. 0 = text only."""
    return os.environ.get("ASTRA_VOICE_ADDRESS_BY_VOICE", "1").strip().lower() not in ("0", "off", "no", "false")


def _guess_options():
    """Extra addressing options, only when their switch is on, so with both off the guesser is
    called exactly as before (a test's own guesser need not know them).
    ASTRA_ALIAS_ADDRESS: a participant mention right after her line can be a reply to her.
    ASTRA_ATTENTION_YIELD: a he/she remark right after her line is not a reply to her."""
    out = {}
    if _flag("ASTRA_ALIAS_ADDRESS"):
        out["mention_follow_up"] = True
    if _flag("ASTRA_ATTENTION_YIELD"):
        out["third_person_guard"] = True
    if _flag("ASTRA_VOICE_ADDRESS_SENTENCES"):
        # Wren 19 Oct 2026: a name at the start/end of any sentence is spoken to; alone with her, a
        # mention of her is said to her (addressing.guess_addressee sentence_vocative / solo_mention)
        out["sentence_vocative"] = True
        out["solo_mention"] = True
    return out


def _named_people(people):
    """ASTRA_VOICE_NAME_PREFIX_NOT_HERS (default 1): each participant with every name they answer to
    (registry aliases, linked primary, a name they gave), so "Jasper, on a different note..." from
    Morgan is aimed at Jaspie, not at her. 0 = display names only, exactly as before."""
    plain = dict(people)
    if os.environ.get("ASTRA_VOICE_NAME_PREFIX_NOT_HERS", "1").strip().lower() in ("0", "off", "no", "false"):
        return plain
    try:
        import given_names  # noqa: PLC0415
    except Exception as exc:  # noqa: BLE001
        logging.getLogger("CALLLOG").warning("[VOICE] participant names unavailable, display names only: %s: %s",
                                             type(exc).__name__, exc)
        return plain
    return {uid: (given_names.name_forms(nm) or nm) for uid, nm in plain.items()}
