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

Every append returns a dict-compatible receipt with saved/error attributes.
The row is durable only after flush and fsync; a failed append stays visible
to the caller so a chosen sleep can refuse to stop without a saved ledger.

Wake-time self-diagnosis: if the previous session ended WITHOUT a chosen
sleep (crash or manual kill) and no continuity note is pending, wake() leaves
one telling her to verify any freshly adopted self-modification and pointing
at SELF_IMPROVE: --rollback. This is what makes "adopt the change by
restarting; roll back if it misbehaves" safe end-to-end.
"""
from __future__ import annotations

from silent_log import note_catch as _astra_note_catch  # rate-limited [SILENT] line for catch-alls
import json
import math
import os
import threading
import time

LEDGER_NAME = "sleep_ledger.jsonl"
_APPEND_LOCK = threading.RLock()

_CRASH_WAKE_NOTE = (
    "My previous waking ended without a chosen sleep -- a crash or a manual "
    "stop, not my decision. Check that my saved work is intact. If my "
    "recent work adopted a self-modification (check SELF_IMPROVE: --status "
    "and the tail of sleep_ledger.jsonl), verify the change is behaving as "
    "intended; if it is not, SELF_IMPROVE: --rollback restores the last "
    "checkpoint. Restarts are sleep, not endings.\n"
)


def _path(root: str) -> str:
    return os.path.join(root, LEDGER_NAME)


def _row_key(row, *, time_field='ts', pid_field='pid'):
    if not isinstance(row, dict):
        return None
    stamp, pid = row.get(time_field), row.get(pid_field)
    try:
        valid = (isinstance(stamp, (int, float)) and not isinstance(stamp, bool)
                 and math.isfinite(stamp) and isinstance(pid, int)
                 and not isinstance(pid, bool) and pid > 0)
    except OverflowError:
        valid = False
    if not valid:
        return None
    return round(stamp, 3), pid


def _read_rows(root):
    rows = []
    try:
        with _APPEND_LOCK, open(_path(root), encoding='utf-8-sig') as stream:
            for line in stream:
                try:
                    row = json.loads(line)
                    if isinstance(row, dict):
                        rows.append(row)
                except (ValueError, TypeError):
                    continue
    except (OSError, UnicodeError):
        pass
    return rows


def _effective_rows(rows):
    corrected = {_row_key(row, time_field='corrects_ts', pid_field='corrects_pid')
                 for row in rows if row.get('event') == 'correction'}
    corrected.discard(None)
    return [row for row in rows if row.get('event') not in ('correction', 'qualification')
            and _row_key(row) not in corrected]


def median_run_min(root=None) -> float:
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
        rows = [row for row in _effective_rows(_read_rows(root or os.path.dirname(os.path.abspath(__file__))))
                if _row_key(row) is not None]
        rows.sort(key=lambda row: row['ts'])
        runs, opened = [], {}
        for r in rows:
            ev = str(r.get("event") or "")
            ts, pid = r['ts'], r['pid']
            if ev == "wake":
                opened[pid] = ts
            elif ev == "sleep" and pid in opened:
                start = opened.pop(pid)
                if ts > start:
                    runs.append(ts - start)
        if not runs:
            return 0.0
        return round(_st.median(runs) / 60.0, 1)
    except Exception as _e:  # noqa: BLE001
        print(f"[sleep_ledger] median_run_min suppressed: {_e}", flush=True)
        return 0.0


class AppendReceipt(dict):
    """Record fields serialize unchanged; persistence status describes this append."""
    saved = False
    error = None


def append_event(root: str, event: str, **fields) -> AppendReceipt:
    """Append one event to the ledger. Never raises."""
    entry = AppendReceipt({
        **fields,
        "event": event,
        "ts": time.time(),
        "iso": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "pid": os.getpid(),
    })
    try:
        encoded = json.dumps(entry, ensure_ascii=False, allow_nan=False) + '\n'
        with _APPEND_LOCK, open(_path(root), "a", encoding="utf-8") as fh:
            fh.write(encoded)
            fh.flush()
            os.fsync(fh.fileno())
        entry.saved = True
    except Exception as exc:  # noqa: BLE001 -- keep cognition running with truthful failure
        entry.error = f'{type(exc).__name__}: {exc}'[:240]
    return entry


def read_tail(root: str, n: int = 10) -> list:
    """Return the last n parsed entries (oldest first). Never raises."""
    if isinstance(n, bool) or not isinstance(n, int) or n <= 0:
        return []
    return _read_rows(root)[-n:]


def correct(root: str, *, corrects_ts: float, corrects_pid: int, reason: str, evidence: str) -> dict:
    """Append-only correction (2026-09-15, Jasper's rule): the original row
    stays exactly as recorded; this row says it was not hers and why, with the
    evidence. Readers that classify her sleep skip corrected rows."""
    if not reason or not evidence:
        raise ValueError("a correction needs a reason and an evidence reference")
    if _row_key({'ts': corrects_ts, 'pid': corrects_pid}) is None:
        raise ValueError('a correction needs a finite timestamp and positive integer process ID')
    return append_event(root, "correction", corrects_ts=float(corrects_ts), corrects_pid=int(corrects_pid),
                        reason=str(reason)[:300], evidence=str(evidence)[:300])


def qualify(root: str, *, qualifies_ts: float, qualifies_pid: int, field: str, recorded, supported: str,
            reason: str, evidence: str, by: str) -> dict:
    """Append-only qualification (2026-09-16, Jasper): the row stays exactly as recorded AND stays hers and in
    effect (unlike a correction, which marks a row as not hers). It says that one field's recorded value should
    not be read the way it reads, and what the evidence supports instead. Readers list it beside the row."""
    if not (field and reason and evidence and by):
        raise ValueError("a qualification needs a field, a reason, an evidence reference and an author")
    if _row_key({'ts': qualifies_ts, 'pid': qualifies_pid}) is None:
        raise ValueError('a qualification needs a finite timestamp and positive integer process ID')
    return append_event(root, "qualification", qualifies_ts=float(qualifies_ts), qualifies_pid=int(qualifies_pid),
                        field=str(field)[:40], recorded=recorded, supported=str(supported)[:400],
                        reason=str(reason)[:400], evidence=str(evidence)[:400], by=str(by)[:80])


def qualifications_for(rows: list, ts: float, pid: int) -> list:
    target = _row_key({'ts': ts, 'pid': pid})
    return [r for r in rows if isinstance(r, dict) and r.get("event") == "qualification" and target is not None
            and _row_key(r, time_field='qualifies_ts', pid_field='qualifies_pid') == target]


def effective_tail(root: str, n: int = 10) -> list:
    """The last n entries with corrected rows removed and corrections themselves
    not counted as events. read_tail() still returns everything, as recorded."""
    if isinstance(n, bool) or not isinstance(n, int) or n <= 0:
        return []
    return _effective_rows(_read_rows(root))[-n:]


# ASTRA_CLEANSTOP_ORDER (2026-10-15, Wren, Jasper approved staging): a clean
# stop during a thermal rest wrote the sleep row at 20:26:09 and the rest's own
# "thermal_night" row one second later (ended="shutdown"), so wake() read the
# rest row as the last word and called a deliberate stop "unclean". With the
# switch on, a thermal_night row written by the SAME process within a short
# grace after that process's own sleep row is read as part of its shutdown, not
# as a later life. The row itself stays in the ledger exactly as written.
# 0/unset: exactly the old reading (last effective row alone).
_SHUTDOWN_TRAILER_EVENTS = ("thermal_night",)


def _cleanstop_order_on() -> bool:
    return str(os.environ.get("ASTRA_CLEANSTOP_ORDER", "0")).strip().lower() in ("1", "true", "yes", "on")


def _cleanstop_grace_s() -> float:
    try:
        g = float(os.environ.get("ASTRA_CLEANSTOP_GRACE_S", "30"))
    except (TypeError, ValueError):
        g = 30.0
    if not math.isfinite(g):
        g = 30.0
    return max(0.0, min(g, 300.0))


def without_shutdown_trailers(rows: list) -> list:
    """Rows minus thermal_night rows that the same pid wrote within the grace
    after its own sleep row (with only such trailers in between). Returns the
    list unchanged when ASTRA_CLEANSTOP_ORDER is off. Never raises."""
    if not _cleanstop_order_on():
        return rows
    try:
        grace = _cleanstop_grace_s()
        out, anchor = [], None
        for row in rows:
            ev = row.get("event") if isinstance(row, dict) else None
            if ev in _SHUTDOWN_TRAILER_EVENTS and anchor is not None:
                key = _row_key(row)
                if key is not None and key[1] == anchor[1] and 0.0 <= row["ts"] - anchor[0] <= grace:
                    continue
            if ev == "sleep" and _row_key(row) is not None:
                anchor = (row["ts"], row["pid"])
            elif ev not in _SHUTDOWN_TRAILER_EVENTS:
                anchor = None
            out.append(row)
        return out
    except Exception:  # noqa: BLE001
        _astra_note_catch('sleep_ledger.without_shutdown_trailers', 0)   # ASTRA_CATCH_REPAIR_LOG
        return rows


def last_sleep_ts(root: str):
    """Timestamp of the most recent self-initiated sleep, or None."""
    for e in reversed(_effective_rows(_read_rows(root))):
        if e.get("event") == "sleep" and e.get("initiated_by") == "self" and _row_key(e) is not None:
            return e.get("ts")
    return None


def wake(root: str) -> dict:
    """Record a wake event, classifying how the previous session ended.

    Called once per boot from app.py. If the previous end was unchosen
    (crash / manual kill) and no continuity note is pending, a short
    self-diagnosis note is left so the first thing I read on waking
    explains what happened and how to roll back a misbehaving self-mod.
    """
    tail = effective_tail(root, 1)
    if _cleanstop_order_on():
        tail = without_shutdown_trailers(_effective_rows(_read_rows(root)))[-1:]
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
            _astra_note_catch('sleep_ledger.wake.dev_restart', 246)   # ASTRA_CATCH_REPAIR_LOG
    entry = append_event(root, "wake", prev_end=prev_end)
    if prev_end == "unclean":
        try:
            note_path = os.environ.get("ASTRA_CONTINUITY_NOTE_PATH") or os.path.join(
                root, "continuity_note.txt")
            if not os.path.exists(note_path):
                with open(note_path, "w", encoding="utf-8") as fh:
                    fh.write(_CRASH_WAKE_NOTE)
        except Exception:  # noqa: BLE001
            _astra_note_catch('sleep_ledger.wake.continuity_note', 256)   # ASTRA_CATCH_REPAIR_LOG
    return entry


# ---------------------------------------------------------------------------
# Gradient C1 — process-exit handlers (SIGINT / SIGTERM / atexit)
# ---------------------------------------------------------------------------

_HANDLERS_INSTALLED = False
_EXIT_RECORDED = False
_HANDLER_ROOT = ""
_CYCLE_GETTER = None  # optional callable → int cycle count


def _record_clean_exit(reason: str, *, initiated_by: str = "atexit") -> bool:
    """Return whether this process has durably recorded its clean ending."""
    with _APPEND_LOCK:
        return _record_clean_exit_locked(reason, initiated_by=initiated_by)


def _record_clean_exit_locked(reason: str, *, initiated_by: str) -> bool:
    global _EXIT_RECORDED
    if _EXIT_RECORDED:
        return True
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
        receipt = append_event(root, "sleep", **fields)
        _EXIT_RECORDED = receipt.saved
    except Exception:
        _astra_note_catch('sleep_ledger._record_clean_exit_locked', 297)   # ASTRA_CATCH_REPAIR_LOG
    return _EXIT_RECORDED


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
            tail = effective_tail(_HANDLER_ROOT, 1)
            if tail and tail[-1].get("event") == "sleep" and tail[-1].get('pid') == os.getpid():
                return
        except Exception:
            _astra_note_catch('sleep_ledger._atexit_hook.tail', 329)   # ASTRA_CATCH_REPAIR_LOG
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

    installed = False
    try:
        atexit.register(_atexit_hook)
        installed = True
    except Exception:
        _astra_note_catch('sleep_ledger.install_clean_exit_handlers.atexit', 350)   # ASTRA_CATCH_REPAIR_LOG
    for sig_name in ("SIGINT", "SIGTERM", "SIGBREAK"):
        sig = getattr(signal, sig_name, None)
        if sig is None:
            continue
        try:
            signal.signal(sig, _signal_handler)
            installed = True
        except Exception:
            # Some platforms disallow setting certain signals
            continue
    _HANDLERS_INSTALLED = installed
    return installed


def mark_exit_already_recorded() -> None:
    """Call from SLEEP verb so atexit does not double-write."""
    global _EXIT_RECORDED
    _EXIT_RECORDED = True
