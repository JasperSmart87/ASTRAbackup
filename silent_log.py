"""silent_log.py -- make a silently swallowed exception say one line.

A handler that only did `pass`/`continue` now first calls
`note("<module>.<function>", <line>)`. That writes ONE line to the module's
existing logger at WARN (the level that reaches logs/astra.log at the default
ASTRA_LOG_LEVEL=INFO):

    [SILENT] dream._dream_batch:3561 KeyError: 'ids'

and then the handler does exactly what it did before. The exception is read
from sys.exc_info(), so the handler itself is untouched.

Rate limit: one line per site per `every` seconds (default 60); the next line
for that site carries how many repeats were held back. ASTRA_SILENT_LOG=0
turns every line off. note() never raises: whatever goes wrong in here is
dropped, so the caller's control flow is exactly what it was.
"""
import os
import sys
import time

_SEEN = {}            # site -> [last_emit_monotonic, suppressed_count]
_FALLBACK = {}        # module name -> logger, for modules with no `log`


def _logger_for(frame_globals):
    lg = frame_globals.get("log")
    if lg is not None and callable(getattr(lg, "warn", None)):
        return lg
    name = str(frame_globals.get("__name__") or "SILENT")
    lg = _FALLBACK.get(name)
    if lg is None:
        from log import get_logger  # noqa: PLC0415 -- lazy: never at import time
        lg = get_logger(name.rsplit(".", 1)[-1].upper())
        _FALLBACK[name] = lg
    return lg


def note(site, line, every=60.0, tb=False, _depth=1):
    """Log the exception being handled right now, rate-limited per site. Never raises."""
    try:
        if os.environ.get("ASTRA_SILENT_LOG", "1").strip().lower() in ("0", "off", "no", "false"):
            return
        key = f"{site}:{line}"
        now = time.monotonic()
        rec = _SEEN.get(key)
        if rec is not None and now - rec[0] < float(every):
            rec[1] += 1
            return
        held = rec[1] if rec is not None else 0
        _SEEN[key] = [now, 0]
        etype, evalue, _tb = sys.exc_info()
        tname = getattr(etype, "__name__", "NoException")
        try:
            msg = str(evalue)
        except Exception:  # noqa: BLE001
            msg = "<unprintable>"
        msg = " ".join(msg.split())
        if len(msg) > 200:
            msg = msg[:200] + "..."
        extra = f" (+{held} repeats in the last {int(float(every))}s)" if held else ""
        if tb and _tb is not None:
            # Short traceback: the innermost three frames, file:line in function.
            import traceback  # noqa: PLC0415
            fr = traceback.extract_tb(_tb)[-3:]
            extra += " at " + " <- ".join(
                f"{os.path.basename(f.filename)}:{f.lineno} in {f.name}" for f in reversed(fr))
        lg = _logger_for(sys._getframe(_depth).f_globals)
        lg.warn(f"[SILENT] {key} {tname}: {msg}{extra}")
    except BaseException:  # noqa: BLE001 -- this helper must never change the caller's flow
        return


def note_catch(site, line, every=60.0):
    """ASTRA_CATCH_REPAIR_LOG (default 1): a catch-all that used to be a bare `pass` says one rate-limited
    [SILENT] line (through note, in the caller's own logger). 0 = it stays silent, exactly as before. Never raises."""
    if os.environ.get("ASTRA_CATCH_REPAIR_LOG", "1") == "0":
        return
    note(site, line, every=every, _depth=2)
