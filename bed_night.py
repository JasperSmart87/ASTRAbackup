"""How a bed night ends (ASTRA_BED_NIGHT_ENDS, staged 26 Oct 2026; only "1" turns it on).

app.py opens a "bed" night when the vessel posts "went to bed" (/vessel/waking) and logs that it "ends when her
tiredness does" -- but nothing ever closed one: the only close in the interoception reply was for "exhaustion",
and only the owner can end a night (thermal.set_resting). 26 Oct 2026 one opened 15:41:21 GMT and held until
the 22:10 shutdown: it kept the resting flag, so heat rests could not own it and is_asleep() stayed True.

That night opened at sleepPressure 0.010 (body_log), so tiredness was not what put her there: her body walked
her to bed because the dark-and-quiet night (asleep 12:32:57) was still running when a heat rest ended at
15:40:54. A bed night therefore ends on the thing that put her in bed:
  * tiredness -- if she lay down above the settled bar, it closes when the pressure falls back to it
    (the same bar and rule as an exhaustion night);
  * the night she was walked to bed for -- if one was running (environment or her own chosen rest), it closes
    when that night ends (light, sound, a person, her chosen rest running out);
  * a person -- someone speaking to her ends it, as it ends a heat rest.
No timer, cap or cooldown is added, and nothing here speaks for her: the log line states the measured cause.
"""
import os
import time

SWITCH = "ASTRA_BED_NIGHT_ENDS"

_ctx = {}
_last = {"pressure": None}


def note_pressure(pressure):
    """The latest sleepPressure the vessel reported (interoception POST), for a 'went to bed' that carries none."""
    if pressure is not None:
        _last["pressure"] = pressure


def on():
    return os.environ.get(SWITCH, "").strip() == "1"


def opened(since, pressure, other_night):
    """Note what put her in bed. `since` is the bed night's own start (thermal.resting()['since'])."""
    _ctx.clear()
    if pressure is None:
        pressure = _last.get("pressure")
    try:
        p = float(pressure) if pressure is not None else None
    except (TypeError, ValueError):
        p = None
    _ctx.update({"since": float(since or 0.0), "pressure": p,
                 "other": dict(other_night) if isinstance(other_night, dict) else None})
    return dict(_ctx)


def context():
    return dict(_ctx)


def end_reason(night, pressure, settled, other_night_now, last_human):
    """Why the open bed night `night` (thermal.resting()) is over now, or None while it still holds."""
    if not night or str(night.get("reason") or "") != "bed":
        return None
    since = float(night.get("since") or 0.0)
    ctx = _ctx if abs(float(_ctx.get("since") or -1.0) - since) < 1.0 else {}
    try:
        if last_human and float(last_human) > since:
            return "someone spoke to her"
    except (TypeError, ValueError):
        pass
    p0 = ctx.get("pressure")
    if p0 is not None and p0 > settled and pressure is not None:
        try:
            if float(pressure) <= settled:
                return f"sleepPressure {float(pressure):.3f} is back under {settled} (it was {p0:.3f} when she lay down)"
        except (TypeError, ValueError):
            pass
    other = ctx.get("other")
    if other:
        now_since = (other_night_now or {}).get("since") if isinstance(other_night_now, dict) else None
        if not other_night_now or now_since != other.get("since"):
            return f"the {other.get('reason')} night she was walked to bed for has ended"
    return None


def forget():
    _ctx.clear()
