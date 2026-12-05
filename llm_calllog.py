"""llm_calllog.py -- one short line per model call, so latency cannot hide (Wren for Jasper, 3 Dec 2026).

logs/llm_calls.log: `HH:MM:SS.mmm caller=<module.function> kind=<tag> prompt=<tokens> out=<tokens> ms=<n>`.
Never any prompt or reply text. Always on (ASTRA_LLM_CALLLOG=0 turns it off); a failed write is ignored and the call
is never delayed by it. The file is capped at about 8 MB: past that it is truncated to its newest half.
"""
import os
import sys
import threading
import time

_LOCK = threading.Lock()
_CAP = 8 * 1024 * 1024
_SKIP = ("llm_calllog", "llm", "chat_priority", "threading", "chat_fresh", "contextlib", "functools")


def on():
    return os.environ.get("ASTRA_LLM_CALLLOG", "1").strip() != "0"


def _path():
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(here, "logs", "llm_calls.log")


_HANDED = threading.local()


def hand_caller(name):
    """A worker thread making a call for someone else names that caller (set on the worker; None clears)."""
    _HANDED.name = name


def caller_name(depth=2):
    """First calling frame outside this module, llm.py and the wrappers: 'module.function'."""
    handed = getattr(_HANDED, "name", None)
    if handed:
        return handed
    try:
        f = sys._getframe(depth)
        for _ in range(14):
            mod = str(f.f_globals.get("__name__", "")).split(".")[-1]
            if mod not in _SKIP:
                return "%s.%s" % (mod, f.f_code.co_name)
            f = f.f_back
            if f is None:
                break
    except Exception:  # noqa: BLE001
        pass
    try:   # a call made on a worker thread has lost its caller's stack: name the thread instead
        return "thread:" + threading.current_thread().name
    except Exception:  # noqa: BLE001
        return "unknown"


def usage_of(response):
    """(prompt_tokens, completion_tokens) from an OpenAI-style response or a dict, else (0, 0)."""
    try:
        u = response.get("usage") if isinstance(response, dict) else getattr(response, "usage", None)
        if isinstance(u, dict):
            return int(u.get("prompt_tokens") or 0), int(u.get("completion_tokens") or 0)
        return int(getattr(u, "prompt_tokens", 0) or 0), int(getattr(u, "completion_tokens", 0) or 0)
    except Exception:  # noqa: BLE001
        return 0, 0


def record(caller, prompt, out, started, kind=""):
    """Append one line. `started` is a time.perf_counter() value taken before the request."""
    if not on():
        return
    try:
        ms = int((time.perf_counter() - started) * 1000)
        t = time.time()
        line = "%s.%03d caller=%s kind=%s prompt=%d out=%d ms=%d\n" % (
            time.strftime("%H:%M:%S", time.localtime(t)), int((t % 1) * 1000), caller, kind or "-",
            int(prompt or 0), int(out or 0), ms)
        path = _path()
        with _LOCK:
            try:
                if os.path.getsize(path) > _CAP:
                    with open(path, "rb") as fh:
                        fh.seek(-_CAP // 2, os.SEEK_END)
                        fh.readline()
                        keep = fh.read()
                    with open(path, "wb") as fh:
                        fh.write(keep)
            except OSError:
                pass
            with open(path, "a", encoding="utf-8") as fh:
                fh.write(line)
    except Exception:  # noqa: BLE001
        pass


def wrap_client(client):
    """Make client.chat.completions.create log one line per call. Idempotent; returns the client; never raises."""
    try:
        comps = client.chat.completions
        orig = comps.create
        if getattr(orig, "_calllog", False):
            return client

        def create(*args, **kwargs):
            if not on():
                return orig(*args, **kwargs)
            t0, who = time.perf_counter(), caller_name(2)
            try:
                resp = orig(*args, **kwargs)
            except BaseException:
                record(who, 0, 0, t0, kind="error")
                raise
            pt, ct = usage_of(resp)
            record(who, pt, ct, t0, kind="stream" if kwargs.get("stream") else "chat")
            return resp
        create._calllog = True
        comps.create = create
    except Exception:  # noqa: BLE001
        pass
    return client
