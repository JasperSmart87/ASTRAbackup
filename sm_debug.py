"""sm_debug.py -- one tagged line per self-map stage, to self_map/debug.log (selfmap_r26 debug, Wren, 3 Nov 2026).

ASTRA_SELF_MAP_DEBUG: only an exact "1" writes stage lines. Off: line() does nothing.
Errors caught in the self-map code (exc()) are ALWAYS written with their traceback, and one short line is printed to
the console, so nothing in the new code is swallowed silently. They can only happen while one of its switches is on.

Line shape (one line each, GMT):  2026-11-03 10:15:02.123 GMT [SM evidence] rows=12 by=proprio:12 cid=-
Rotation: debug.log -> debug.1.log .. debug.3.log at 4 MB (about 16 MB at most). Never written: environment variables,
runtime.json, keys or tokens (key=/token=/secret=/password=/Bearer values are masked; values are cut to 300 chars).
note() writes a plain fact whatever the switch says (the port-1234 guard uses it). Never raises into a caller.
"""
from __future__ import annotations

import os
import re
import threading
import time
import traceback

SWITCH = "ASTRA_SELF_MAP_DEBUG"
MAX_BYTES = 4_000_000
KEEP_FILES = 3
LINE_MAX = 600
_LOCK = threading.RLock()
_LAST = {}          # (tag, key) -> last time written, for callers that ask for a minimum gap
_SKIP = {}          # (tag, key) -> lines skipped since
_ERR_LAST = {}      # (tag, where) -> last traceback time
ERR_GAP_S = 30.0    # one full traceback per tag+place per 30 s; the rest are counted

_MASK = re.compile(r"(?i)\b(api[_-]?key|access[_-]?token|token|secret|password|passwd|authorization)(\s*[=:]\s*|\s+)(['\"]?)([^\s'\",;&]+)")
_BEARER = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-~+/=]{8,}")
_SKKEY = re.compile(r"\b(sk|hf|gh[pousr]|xox[abp])[-_][A-Za-z0-9_\-]{12,}")


def on() -> bool:
    return os.environ.get(SWITCH, "0") == "1"


def data_dir() -> str:
    return os.environ.get("ASTRA_SELF_MAP_DIR") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "self_map")


def path() -> str:
    return os.path.join(data_dir(), "debug.log")


def clean(text) -> str:
    s = str(text)
    s = _BEARER.sub("Bearer <masked>", s)
    s = _SKKEY.sub("<masked-key>", s)
    s = _MASK.sub(lambda m: m.group(0) if m.group(4) in ("Bearer", "<masked>", "<masked-key>") else
                  m.group(1) + m.group(2) + m.group(3) + "<masked>", s)
    return s.replace("\r", " ").replace("\n", " | ")


def _stamp(t=None) -> str:
    t = time.time() if t is None else float(t)
    return time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(t)) + ".%03d GMT" % int((t % 1) * 1000)


def _rotate(p: str) -> None:
    try:
        if os.path.getsize(p) < MAX_BYTES:
            return
    except OSError:
        return
    base = p[:-4]
    for i in range(KEEP_FILES - 1, 0, -1):
        a, b = "%s.%d.log" % (base, i), "%s.%d.log" % (base, i + 1)
        if os.path.exists(a):
            os.replace(a, b)
    os.replace(p, base + ".1.log")


def _write(text: str) -> bool:
    try:
        with _LOCK:
            os.makedirs(data_dir(), exist_ok=True)
            p = path()
            _rotate(p)
            with open(p, "a", encoding="utf-8") as f:
                f.write(text + "\n")
        return True
    except Exception as e:  # noqa: BLE001
        try:
            print("[selfmap] debug.log not written: %s" % type(e).__name__, flush=True)
        except Exception:  # noqa: BLE001
            pass
        return False


def _fmt(v) -> str:
    if isinstance(v, float):
        return "%.4g" % v
    if isinstance(v, dict):
        return ",".join("%s:%s" % (k, _fmt(x)) for k, x in list(v.items())[:12])
    if isinstance(v, (list, tuple)):
        return ",".join(_fmt(x) for x in list(v)[:12])
    return str(v)


def line(tag: str, msg: str = "", every: float = 0.0, key=None, t=None, **kv) -> bool:
    """One stage line when ASTRA_SELF_MAP_DEBUG is "1". every>0: at most one line per (tag, key) per that many
    seconds; the skipped ones are counted on the next line."""
    if not on():
        return False
    try:
        now = time.time() if t is None else float(t)
        k = (tag, key)
        with _LOCK:
            if every > 0 and k in _LAST and now - _LAST[k] < every:
                _SKIP[k] = _SKIP.get(k, 0) + 1
                return False
            _LAST[k] = now
            skipped = _SKIP.pop(k, 0)
        bits = [str(msg)] if msg else []
        bits += ["%s=%s" % (a, _fmt(b)) for a, b in kv.items()]
        if skipped:
            bits.append("(+%d similar skipped)" % skipped)
        return _write(clean("%s [SM %s] %s" % (_stamp(now), tag, " ".join(bits)))[:LINE_MAX])
    except Exception:  # noqa: BLE001
        return False


def note(tag: str, msg: str = "", every: float = 0.0, key=None, **kv) -> bool:
    """A plain fact written whatever ASTRA_SELF_MAP_DEBUG says (used by the port-1234 guard): same shape as line()."""
    try:
        now = time.time()
        k = ("note", tag, key)
        with _LOCK:
            if every > 0 and k in _LAST and now - _LAST[k] < every:
                _SKIP[k] = _SKIP.get(k, 0) + 1
                return False
            _LAST[k] = now
            skipped = _SKIP.pop(k, 0)
        bits = [str(msg)] if msg else []
        bits += ["%s=%s" % (a, _fmt(b)) for a, b in kv.items()]
        if skipped:
            bits.append("(+%d similar skipped)" % skipped)
        return _write(clean("%s [SM %s] %s" % (_stamp(now), tag, " ".join(bits)))[:LINE_MAX])
    except Exception:  # noqa: BLE001
        return False


def page_lines(lines, t=None) -> int:
    """The page's own tagged lines, carried in the body report (snap['selfMapDebug']); written as they came, marked
    'page'. Only lines that start with "[SM " are kept; at most 100 per report."""
    if not on() or not isinstance(lines, (list, tuple)):
        return 0
    n = 0
    stamp = _stamp(t)
    for ln in list(lines)[:100]:
        s = str(ln)
        if not s.startswith("[SM "):
            continue
        if _write(clean("%s page %s" % (stamp, s[:300]))[:LINE_MAX]):
            n += 1
    return n


def exc(tag: str, where: str, e: BaseException = None) -> None:
    """An error caught in the self-map code: always written (with its traceback) and printed in one line."""
    try:
        now = time.time()
        k = (tag, where)
        tb = traceback.format_exc() if e is None or e.__traceback__ is None else "".join(
            traceback.format_exception(type(e), e, e.__traceback__))
        name = type(e).__name__ if e is not None else (tb.strip().splitlines() or ["?"])[-1].split(":")[0]
        with _LOCK:
            full = k not in _ERR_LAST or now - _ERR_LAST[k] >= ERR_GAP_S
            if full:
                _ERR_LAST[k] = now
            skipped = _SKIP.pop(("err",) + k, 0) if full else 0
            if not full:
                _SKIP[("err",) + k] = _SKIP.get(("err",) + k, 0) + 1
        if not full:
            return
        head = "%s [SM error] stage=%s where=%s %s: %s" % (_stamp(now), tag, where, name, str(e)[:200] if e is not None else "")
        if skipped:
            head += " (+%d same errors skipped)" % skipped
        _write(clean(head)[:LINE_MAX])
        for tl in tb.rstrip().splitlines()[-14:]:
            _write(clean("%s [SM error]   %s" % (_stamp(now), tl))[:LINE_MAX])
        print(clean("[selfmap] error in %s (%s): %s -- see self_map/debug.log" % (tag, where, name))[:300], flush=True)
    except Exception:  # noqa: BLE001
        pass
