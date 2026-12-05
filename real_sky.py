"""real_sky.py -- ASTRA_REAL_SKY_FACT (real_sky_fact_pkg, Jasper 28 Oct 2026).

Her room's weather, sun and moon are the real ones for her place (room_weather.py, astra_room.mjs), but nothing in her
regular context said so: the per-turn system prompt carried no weather or moon at all, and world_state.room_view called
the whole room "Her simulated room" (ASTRA_ROOM_ROUTING=0) or "My own space ... my camera shows the real world" (default). With ASTRA_REAL_SKY_FACT=1, line() gives one compact, plain fact line (system
wording, no first person, no feelings) that memory_agent adds to every system prompt (tool phase and reply phase):

  Fact: the weather, sun and moon in your room are the real, live ones for your place (near Oxford); the weather is
  re-read every 15 minutes. Now: overcast, 13 °C, a light breeze; after dark; waning gibbous moon (92% lit), up.

Only what is really drawn from real data is named: the weather needs ASTRA_ROOM_WEATHER=1, the sun needs
ASTRA_ROOM_WEATHER=1 or ASTRA_ROOM_LOCATION=1, the moon needs ASTRA_ROOM_MOON=1. None of them -> ''. The place is
named only when it came from a real lookup. A weather reading older than room_weather.WEATHER_TOO_OLD_S is not given
as "now". The moon words come from her live room report (same words as the vessel page, with up/down) when it is
live, otherwise from the same phase formula as astra_materials.moonPhase (no up/down then).
Off (anything but "1") = '' and nothing is read. Never raises, never waits (a due weather refresh runs on
room_weather's own daemon thread, as /vessel/weather already does).
"""
from __future__ import annotations

import math
import os
import time

SWITCH = "ASTRA_REAL_SKY_FACT"
SYNODIC_DAYS = 29.530588853
NEW_MOON_TS = 947182440.0          # 6 Jan 2000 18:14 UTC, as astra_materials.mjs


def on() -> bool:
    return os.environ.get(SWITCH, "0").strip() == "1"


def _flag(name) -> bool:
    return os.environ.get(name, "0") == "1"


def real_parts() -> list:
    """Which parts of her sky are drawn from real data now: subset of ['weather', 'sun', 'moon']."""
    parts = []
    if _flag("ASTRA_ROOM_WEATHER"):
        parts.append("weather")
    if _flag("ASTRA_ROOM_WEATHER") or _flag("ASTRA_ROOM_LOCATION"):
        parts.append("sun")
    if _flag("ASTRA_ROOM_MOON"):
        parts.append("moon")
    return parts


def _join(words) -> str:
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1]


def moon_phase(ts=None) -> dict:
    """astra_materials.moonPhase, line for line."""
    days = ((time.time() if ts is None else ts) - NEW_MOON_TS) / 86400.0
    age = ((days % SYNODIC_DAYS) + SYNODIC_DAYS) % SYNODIC_DAYS
    phase = age / SYNODIC_DAYS
    illum = (1 - math.cos(2 * math.pi * phase)) / 2
    if phase < 0.0339 or phase > 0.9661:
        name = "new moon"
    elif phase < 0.2161:
        name = "waxing crescent moon"
    elif phase < 0.2839:
        name = "first quarter moon"
    elif phase < 0.4661:
        name = "waxing gibbous moon"
    elif phase < 0.5339:
        name = "full moon"
    elif phase < 0.7161:
        name = "waning gibbous moon"
    elif phase < 0.7839:
        name = "last quarter moon"
    else:
        name = "waning crescent moon"
    return {"phase": round(phase, 4), "illum": round(illum, 3), "name": name}


def _room_moon():
    """The live room report's moon words ('waning gibbous moon (92% lit), up'), or None."""
    try:
        import world_state  # noqa: PLC0415
        rv = world_state.room_view()
        if isinstance(rv, dict) and rv.get("status") == "live" and isinstance(rv.get("moon"), str):
            return rv["moon"]
    except Exception:  # noqa: BLE001
        pass
    return None


_UNSET = object()


def line(now=None, cache=None, room_moon=_UNSET, kick=True) -> str:
    """The one fact line, or ''. Never raises."""
    try:
        if not on():
            return ""
        parts = real_parts()
        if not parts:
            return ""
        now = time.time() if now is None else now
        import room_weather as RW  # noqa: PLC0415
        if "weather" in parts and kick:
            try:
                RW.kick()
            except Exception:  # noqa: BLE001
                pass
        if cache is None:
            cache = RW.load_cache()
        loc = cache.get("location") if isinstance(cache.get("location"), dict) else {}
        place = loc.get("place") if loc.get("source") not in (None, "default") and loc.get("place") else None
        real_place = "weather" in parts or _flag("ASTRA_ROOM_LOCATION")
        where = ("for your place (near %s)" % place) if (place and real_place) else ("for your place" if real_place else "")
        names = ["the " + _join(parts)]
        fact = "Fact: %s in your room %s the real, live %s%s" % (
            names[0], "are" if len(parts) > 1 else "is", "ones" if len(parts) > 1 else "one", (" " + where) if where else "")
        if "weather" in parts:
            fact += "; the weather is re-read every %d minutes" % round(RW.WEATHER_TTL_S / 60)
        now_bits = []
        if "weather" in parts:
            wx = cache.get("weather") if isinstance(cache.get("weather"), dict) else None
            fresh = wx and isinstance(wx.get("temp_c"), (int, float)) and now - (wx.get("at") or 0) <= RW.WEATHER_TOO_OLD_S
            if fresh:
                now_bits.append(RW.describe(wx))
                if isinstance(wx.get("is_day"), bool):
                    now_bits.append("daytime" if wx["is_day"] else "after dark")
            else:
                now_bits.append("no weather reading from the last %d hours" % round(RW.WEATHER_TOO_OLD_S / 3600))
        if "moon" in parts:
            mw = _room_moon() if room_moon is _UNSET else room_moon
            if not mw:
                m = moon_phase(now)
                mw = "%s (%d%% lit)" % (m["name"], round(m["illum"] * 100))
            now_bits.append(mw)
        return fact + "." + (" Now: " + "; ".join(now_bits) + "." if now_bits else "")
    except Exception:  # noqa: BLE001
        return ""


def room_meaning(base: str) -> str:
    """world_state.room_view 'meaning' with the real sky named; base unchanged while off or nothing is real."""
    try:
        if not on():
            return base
        parts = real_parts()
        if not parts:
            return base
        if base.startswith("My own space"):   # ASTRA_ROOM_ROUTING wording: keep hers, add one plain sentence
            return "%s Exception: the %s in it %s the real, live %s for this place." % (
                base, _join(parts), "are" if len(parts) > 1 else "is", "ones" if len(parts) > 1 else "one")
        head, sep, tail = base.partition(". ")
        return "%s; its %s %s the real, live %s for her place%s%s" % (
            head, _join(parts), "are" if len(parts) > 1 else "is", "ones" if len(parts) > 1 else "one", sep or ".", tail)
    except Exception:  # noqa: BLE001
        return base
