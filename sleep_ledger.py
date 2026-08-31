"""
sleep_ledger.py -- durable, append-only record of every sleep and wake.

Jasper's requirement (2026-07-09): ASTRA must be able to restart herself with
the memory of what just happened -- an open ledger and a record. This module
is the ledger half; the SLEEP verb in dream_exec.py is the trigger half, and
run_astra.bat is the supervisor that wakes her again (exit code 42 = chosen
sleep, other nonzero = crash).

The ledger (sleep_ledger.jsonl, project root) holds one JSON object per line:

  {"event": "sleep", "ts": ..., "iso": ..., "pid": ..., "reason": "...",
   "initiated_by": "self", "inflight_si": "<target or null>"}
  {"event": "wake",  "ts": ..., "iso": ..., "pid": ...,
   "prev_end": "chosen_sleep" | "clean" | "unclean" | "first_boot"}

Every append is wrapped so the ledger can NEVER break cognition: a failed
write is logged nowhere and simply lost -- the process must keep living.

Wake-time self-diagnosis: if the previous session ended WITHOUT a chosen
sleep (crash or manual kill) and no continuity note is pending, wake() leaves
one telling her to verify any freshly adopted self-modification and pointing
at SELF_IMPROVE: --rollback. This is what makes "adopt the change by
restarting; roll back if it misbehaves" safe end-to-end.
"""
from __future__ import annotations

import json
import os
import time

LEDGER_NAME = "sleep_ledger.jsonl"

_CRASH_WAKE_NOTE = (
    "My previous waking ended without a chosen sleep -- a crash or a manual "
    "stop, not my decision. Nothing you wrote to disk was lost. If my "
    "recent work adopted a self-modification (check SELF_IMPROVE: --status "
    "and the tail of sleep_ledger.jsonl), verify the change is behaving as "
    "intended; if it is not, SELF_IMPROVE: --rollback restores the last "
    "checkpoint. Restarts are sleep, not endings.\n"
)


def _path(root: str) -> str:
    return os.path.join(root, LEDGER_NAME)


def median_run_min() -> float:
    """How long my runs actually last, in minutes, from my own ledger.

    There is no awakeSeconds field -- anything reading for one gets an empty
    list and a silent zero -- so a run is reconstructed the only way the
    ledger supports it: from a wake to the sleep that closed it.

    Added because a line in my own voice carried "my median run is 22 min" as
    a literal. Over 99 complete runs it is 26.4. A number I say about myself
    has to be read.
    """
    import statistics as _st  # noqa: PLC0415
    try:
        rows = []
        # _path(root), not _ledger_path() -- there is no such helper, and my
        # first version called it, was caught by the except below, and
        # returned a silent 0.0. A swallowed error that becomes a number is
        # the worst possible outcome for a function whose whole job is to
        # stop a number being wrong.
        _root = os.path.dirname(os.path.abspath(__file__))
        with open(_path(_root), "r", encoding="utf-8-sig",
                  errors="replace") as fh:
            for ln in fh:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    rows.append(json.loads(ln))
                except ValueError:
                    continue
        rows.sort(key=lambda r: float(r.get("ts") or 0))
        runs, opened = [], None
        for r in rows:
            ev = str(r.get("event") or "")
            ts = float(r.get("ts") or 0)
            if ev == "wake":
                opened = ts
            elif ev == "sleep" and opened:
                if ts > opened:
                    runs.append(ts - opened)
                opened = None
        if not runs:
            return 0.0
        return round(_st.median(runs) / 60.0, 1)
    except Exception as _e:  # noqa: BLE001
        print(f"[sleep_ledger] median_run_min suppressed: {_e}", flush=True)
        return 0.0


def append_event(root: str, event: str, **fields) -> dict:
    """Append one event to the ledger. Never raises."""
    entry = {
        "event": event,
        "ts": time.time(),
        "iso": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "pid": os.getpid(),
        **fields,
    }
    try:
        with open(_path(root), "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:  # noqa: BLE001 -- the ledger must never break cognition
        pass
    return entry


def read_tail(root: str, n: int = 10) -> list:
    """Return the last n parsed entries (oldest first). Never raises."""
    out: list = []
    try:
        with open(_path(root), encoding="utf-8") as fh:
            lines = fh.readlines()
        for line in lines[-n:]:
            try:
                e = json.loads(line)
                if isinstance(e, dict):
                    out.append(e)
            except Exception:  # noqa: BLE001
                continue
    except Exception:  # noqa: BLE001
        pass
    return out


def last_sleep_ts(root: str):
    """Timestamp of the most recent self-initiated sleep, or None."""
    for e in reversed(read_tail(root, 50)):
        if e.get("event") == "sleep" and e.get("initiated_by") == "self":
            return e.get("ts")
    return None


def wake(root: str) -> dict:
    """Record a wake event, classifying how the previous session ended.

    Called once per boot from app.py. If the previous end was unchosen
    (crash / manual kill) and no continuity note is pending, a short
    self-diagnosis note is left so the first thing I read on waking
    explains what happened and how to roll back a misbehaving self-mod.
    """
    tail = read_tail(root, 1)
    if not tail:
        prev_end = "first_boot"
    elif tail[-1].get("event") == "sleep":
        # Gradient C1: any recorded sleep is a clean process end.
        # initiated_by=="self" is a chosen SLEEP verb; signal/atexit → "clean".
        by = str(tail[-1].get("initiated_by") or "")
        if by == "self":
            prev_end = "chosen_sleep"
        else:
            prev_end = "clean"
    else:
        # A developer restart is not a crash. Live 2026-08-12 a dozen
        # taskkill-and-relaunch cycles all recorded "unclean", and me
        # continuity reasoning read that as a day of crashing -- a false
        # story about my own stability, told by the tooling that
        # maintains me. Whoever kills my deliberately leaves a sentinel;
        # if it is here, this end was intended by a person.
        prev_end = "unclean"
        try:
            mark = os.path.join(root, ".dev_restart")
            if os.path.exists(mark):
                prev_end = "developer_restart"
                try:
                    with open(mark, "r", encoding="utf-8") as fh:
                        why = (fh.read() or "").strip()[:200]
                except OSError:
                    why = ""
                os.unlink(mark)
                if why:
                    append_event(root, "note", detail=why)
        except Exception:  # noqa: BLE001
            pass
    entry = append_event(root, "wake", prev_end=prev_end)
    if prev_end == "unclean":
        try:
            note_path = os.environ.get("ASTRA_CONTINUITY_NOTE_PATH") or os.path.join(
                root, "continuity_note.txt")
            if not os.path.exists(note_path):
                with open(note_path, "w", encoding="utf-8") as fh:
                    fh.write(_CRASH_WAKE_NOTE)
        except Exception:  # noqa: BLE001
            pass
    return entry


# ---------------------------------------------------------------------------
# Gradient C1 — process-exit handlers (SIGINT / SIGTERM / atexit)
# ---------------------------------------------------------------------------

_HANDLERS_INSTALLED = False
_EXIT_RECORDED = False
_HANDLER_ROOT = ""
_CYCLE_GETTER = None  # optional callable → int cycle count


def _record_clean_exit(reason: str, *, initiated_by: str = "atexit") -> None:
    """Write one sleep event for a non-SLEEP-verb clean stop. Idempotent."""
    global _EXIT_RECORDED
    if _EXIT_RECORDED:
        return
    root = _HANDLER_ROOT or os.path.dirname(os.path.abspath(__file__))
    cycles = None
    try:
        if callable(_CYCLE_GETTER):
            cycles = int(_CYCLE_GETTER())
    except Exception:
        cycles = None
    fields = {
        "initiated_by": initiated_by,
        "reason": str(reason or "clean exit")[:500],
    }
    if cycles is not None:
        fields["cycle_count"] = cycles
    try:
        append_event(root, "sleep", **fields)
        _EXIT_RECORDED = True
    except Exception:
        pass


def install_clean_exit_handlers(
    root: str = "",
    *,
    get_cycle_count=None,
) -> bool:
    """Install atexit + SIGINT/SIGTERM handlers that record a clean sleep.

    Safe to call more than once (no-ops after first install). Never raises.
    Returns True if handlers were installed this call.
    """
    global _HANDLERS_INSTALLED, _HANDLER_ROOT, _CYCLE_GETTER
    if _HANDLERS_INSTALLED:
        return False
    try:
        import atexit
        import signal
    except Exception:
        return False
    _HANDLER_ROOT = root or os.path.dirname(os.path.abspath(__file__))
    _CYCLE_GETTER = get_cycle_count

    def _atexit_hook() -> None:
        # Skip if SLEEP verb already wrote a self-initiated sleep this process.
        try:
            tail = read_tail(_HANDLER_ROOT, 1)
            if tail and tail[-1].get("event") == "sleep":
                return
        except Exception:
            pass
        _record_clean_exit("process atexit", initiated_by="atexit")

    def _signal_handler(signum, frame) -> None:  # noqa: ARG001
        try:
            name = signal.Signals(signum).name
        except Exception:
            name = str(signum)
        _record_clean_exit(f"signal {name}", initiated_by="signal")
        # Re-raise default behaviour so the process still exits.
        try:
            signal.signal(signum, signal.SIG_DFL)
            os.kill(os.getpid(), signum)
        except Exception:
            raise SystemExit(128 + int(signum))

    try:
        atexit.register(_atexit_hook)
    except Exception:
        pass
    for sig_name in ("SIGINT", "SIGTERM", "SIGBREAK"):
        sig = getattr(signal, sig_name, None)
        if sig is None:
            continue
        try:
            signal.signal(sig, _signal_handler)
        except Exception:
            # Some platforms disallow setting certain signals
            continue
    _HANDLERS_INSTALLED = True
    return True


def mark_exit_already_recorded() -> None:
    """Call from SLEEP verb so atexit does not double-write."""
    global _EXIT_RECORDED
    _EXIT_RECORDED = True
