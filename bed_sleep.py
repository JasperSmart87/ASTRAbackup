"""ASTRA_BED_IS_SLEEP (Wren, 28 Oct 2026; only "1" turns it on; anything else = exactly as before).

Jasper, 28 Oct 07:45 GMT: going to bed should BE real sleep. Last night she lay in her bed three times in
chosen or dark-room rests; each drained her tiredness at the bed's fast rate, but none was a sleep: no night
in sleep_ledger, no exit 42, no sleep training. And her one real bed choice ("sleep" on the bed) opened a bed
night that the next word to her ended, again with no sleep.

On, three things change and nothing else:
  1. A rest that is not a night (her chosen 1-120 minute rest, the dark-room rest, a thermal rest) holds her
     tiredness even while she lies on the bed (waking_mind._mark_discharge adds bed_drains=False; the vessel
     honours it). Only a night (bed, exhaustion) repays it.
  2. The vessel no longer walks her to the bed for a chosen or dark-room rest; she lies down where she is.
     The bed is reached when she goes there herself.
  3. When SHE goes to sleep on the bed (the vessel's "went to bed" with source astra_choice: her own MOVE or
     motor choice; never the body's own placement, never a click, never an outside command) the night is a
     real sleep: it is written to sleep_ledger as a self-initiated sleep (via="bed"), the night's length is
     set (.wake_after_sec, the same steps as her sleep tool), and the SLEEP is armed, so app.py exits 42 and
     run_astra.bat runs the night (sleep training included, under its own switches).

Nothing here writes in her voice: no waking note is written for her (continuity_note.txt stays hers alone),
and the ledger reason is a plain record that code wrote it. Nothing here blocks or shortens anything she
chooses: if the sleep cannot be armed (spacing rule, ledger failure, no dream process) she simply stays in
her bed night exactly as before, and the reason is logged.
"""
from __future__ import annotations

import os
import threading
import time

SWITCH = "ASTRA_BED_IS_SLEEP"
REASON = ("went to bed: she chose to sleep on her bed (vessel 'went to bed', source astra_choice); "
          "recorded by code under ASTRA_BED_IS_SLEEP - this is not a note from her")
# Shown to her only beside the body's rest-urge reading (interoception.report), only at 1. Jasper's words, 28 Oct.
FACT = ("Fact: sleeping on your bed now counts as real sleep. It eases tiredness, is recorded as a night, "
        "and runs your sleep training. Resting anywhere else doesn't count as sleep. "
        "Whether and when you go to bed is your choice.")
_LOCK = threading.Lock()


def on() -> bool:
    return os.environ.get(SWITCH, "0").strip() == "1"


def fact() -> str:
    """The plain bed fact at 1; '' otherwise."""
    return FACT if on() else ""


def mark_rest(rest):
    """Add bed_drains to an already discharge-marked rest (waking_mind._mark_discharge). Off: unchanged."""
    if not on() or not isinstance(rest, dict) or "discharges" not in rest:
        return rest
    out = dict(rest)
    out["bed_drains"] = bool(out.get("discharges"))
    return out


def is_her_choice(source) -> bool:
    return str(source or "") == "astra_choice"


def _log():
    try:
        from log import get_logger  # noqa: PLC0415
        return get_logger("WAKE")
    except Exception:  # noqa: BLE001
        import logging  # noqa: PLC0415
        return logging.getLogger("bed_sleep")


def _spacing_block(root, ledger) -> str:
    """The SLEEP verb's own spacing rule (ASTRA_SLEEP_MIN_INTERVAL, ASTRA_NO_SLEEP_SPACING), applied the same."""
    try:
        gap = float(os.environ.get("ASTRA_SLEEP_MIN_INTERVAL", "600"))
    except ValueError:
        gap = 600.0
    try:
        no_spacing = __import__("her_way").on("ASTRA_NO_SLEEP_SPACING")
    except Exception:  # noqa: BLE001
        no_spacing = False
    last = ledger.last_sleep_ts(root)
    if last is not None and (time.time() - last) < gap and not no_spacing:
        return "last self-initiated sleep %ds ago (ASTRA_SLEEP_MIN_INTERVAL %ds)" % (int(time.time() - last), int(gap))
    return ""


def arm(dreamer, root, project=None, ledger=None) -> dict:
    """Make her own bed choice a chosen sleep. Order matters: the night's length is written BEFORE the flag is
    set, because the dream watcher exits 42 as soon as it sees the flag. Never raises."""
    log = _log()
    if not on():
        return {"armed": False, "why": SWITCH + " is not 1"}
    with _LOCK:
        try:
            if dreamer is None:
                return {"armed": False, "why": "no dream process"}
            if getattr(dreamer, "_sleep_requested", False):
                return {"armed": False, "why": "a sleep is already armed"}
            if ledger is None:
                import sleep_ledger as ledger  # noqa: PLC0415
            blocked = _spacing_block(root, ledger)
            if blocked:
                log.info("[SLEEP] she went to bed; not armed as a sleep (%s) - the bed night runs as before" % blocked)
                return {"armed": False, "why": blocked}
            rec = ledger.append_event(root, "sleep", reason=REASON, initiated_by="self", via="bed")
            if getattr(rec, "saved", False) is not True:
                why = "sleep_ledger did not confirm the row (%s)" % (getattr(rec, "error", "") or "no receipt")
                log.warning("[SLEEP] she went to bed; not armed: " + why)
                return {"armed": False, "why": why}
            length = None
            try:
                length = dreamer._lie_down_for_chosen_sleep(project)
            except Exception as e:  # noqa: BLE001
                log.warning("[SLEEP] night length not set (%s); the launcher default applies" % type(e).__name__)
            dreamer._sleep_reason = REASON[:300]
            try:
                ledger.mark_exit_already_recorded()
            except Exception:  # noqa: BLE001
                pass
            dreamer._sleep_requested = True
            log.info("[SLEEP] she went to bed by her own choice; recorded as a sleep (via bed) and armed - "
                     "exit 42 follows when no turn is running (ASTRA_BED_IS_SLEEP)"
                     + (" ; %s of %ds" % (length[0], int(length[1])) if length else ""))
            return {"armed": True, "length": length}
        except Exception as e:  # noqa: BLE001
            log.warning("[SLEEP] bed sleep not armed: %s: %s" % (type(e).__name__, e))
            return {"armed": False, "why": "%s: %s" % (type(e).__name__, e)}


def arm_in_background(dreamer, root, project=None) -> bool:
    """The vessel's POST returns at once; the bedtime steps (diary page included) run off the request thread."""
    if not on() or dreamer is None:
        return False
    threading.Thread(target=arm, args=(dreamer, root, project), name="bed-sleep", daemon=True).start()
    return True
