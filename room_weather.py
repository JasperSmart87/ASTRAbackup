"""room_weather.py -- her real weather and place, for the room (room batch, astra_room_stage).

Used only when ASTRA_ROOM_WEATHER, ASTRA_ROOM_WIND or ASTRA_ROOM_LOCATION is 1 (app.py /vessel/weather,
world_state.room_view). Nothing imports it otherwise.

* Location: auto-detected from the public IP by a free, keyless, HTTPS-only lookup (ipapi.co, then ipwho.is, then geojs.io), on
  start and every LOCATION_TTL_S. Precedence: a fresh detect > the last cached place > London (51.5, -0.13).
  There is no manual override.
* Weather: Open-Meteo "current" (free, keyless) for that place, every WEATHER_TTL_S.
* Cache: one JSON file next to this module (room_weather.json), written atomically. On any failure the last
  cache is kept; nothing here ever blocks a request -- refreshes run on one daemon thread.
* Privacy: the coordinates and the place name are kept in the cache file and handed to the local page; they
  are never printed or logged (errors are logged by type only). lat/lon are rounded to 2 decimals (~1 km).
"""
from __future__ import annotations

import json
import os
import threading
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE_PATH = os.path.join(HERE, "room_weather.json")
WEATHER_TTL_S = 15 * 60
LOCATION_TTL_S = 3 * 3600
WEATHER_TOO_OLD_S = 3 * 3600      # older than this, the words leave the weather out
TIMEOUT_S = 6.0
LONDON = {"lat": 51.5, "lon": -0.13, "place": "London", "timezone": "Europe/London", "source": "default"}
UA = "astra-room/1 (local)"

OPEN_METEO = ("https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}"
              "&current=temperature_2m,relative_humidity_2m,precipitation,rain,showers,snowfall,cloud_cover,"
              "weather_code,wind_speed_10m,wind_direction_10m,wind_gusts_10m,is_day"
              "&wind_speed_unit=ms&timezone=auto")
GEO_PROVIDERS = (
    # HTTPS only (28 Oct 2026): the plain-http ip-api.com fallback is gone -- a location lookup must not
    # cross the network in clear text. All three are free and keyless.
    ("ipapi.co", "https://ipapi.co/json/"),
    ("ipwho.is", "https://ipwho.is/"),
    ("geojs.io", "https://get.geojs.io/v1/ip/geo.json"),
)
assert all(u.startswith("https://") for _, u in GEO_PROVIDERS)

_lock = threading.Lock()
_refreshing = False


# ------------------------------------------------------------------ fetching
def _get_json(url: str, timeout: float = TIMEOUT_S):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read(200_000).decode("utf-8"))


def _num(v):
    try:
        f = float(v)
        return f if f == f and abs(f) != float("inf") else None
    except (TypeError, ValueError):
        return None


def parse_geo(provider: str, j) -> dict | None:
    """One provider's answer -> {lat, lon, place, timezone} or None."""
    if not isinstance(j, dict):
        return None
    if provider == "ipapi.co":
        if j.get("error"):
            return None
        lat, lon, place, tz = _num(j.get("latitude")), _num(j.get("longitude")), j.get("city"), j.get("timezone")
    elif provider == "ipwho.is":
        if j.get("success") is not True:
            return None
        tzv = j.get("timezone")
        lat, lon, place, tz = _num(j.get("latitude")), _num(j.get("longitude")), j.get("city"), (tzv.get("id") if isinstance(tzv, dict) else tzv)
    elif provider == "geojs.io":
        lat, lon, place, tz = _num(j.get("latitude")), _num(j.get("longitude")), j.get("city"), j.get("timezone")
    else:
        return None
    if lat is None or lon is None or not (-90 <= lat <= 90 and -180 <= lon <= 180) or (lat == 0 and lon == 0):
        return None
    place = place.strip()[:40] if isinstance(place, str) and place.strip() else None
    tz = tz.strip()[:40] if isinstance(tz, str) and tz.strip() else None
    return {"lat": round(lat, 2), "lon": round(lon, 2), "place": place, "timezone": tz, "source": provider}


def detect_location(get_json=_get_json) -> dict | None:
    """Ask the providers in order; the first good answer wins. None if all fail."""
    for name, url in GEO_PROVIDERS:
        try:
            loc = parse_geo(name, get_json(url))
        except Exception:
            loc = None
        if loc:
            return loc
    return None


def resolve_location(cache: dict, detect, now: float) -> dict:
    """Fresh auto-detect > last cached > London. `detect` is called only when the cached place is older than
    LOCATION_TTL_S (or missing); a failed detect keeps the cached place, and with nothing cached, London."""
    cached = cache.get("location") if isinstance(cache, dict) else None
    if isinstance(cached, dict) and _num(cached.get("lat")) is not None and now - (cached.get("at") or 0) < LOCATION_TTL_S:
        return cached
    fresh = None
    try:
        fresh = detect()
    except Exception:
        fresh = None
    if fresh:
        return dict(fresh, at=now)
    if isinstance(cached, dict) and _num(cached.get("lat")) is not None:
        return cached          # keep the last known place (its `at` stays old, so it is retried next time)
    return dict(LONDON, at=0)


def parse_open_meteo(j) -> dict | None:
    """Open-Meteo `current` -> the room's weather dict, or None if it is not a usable answer."""
    if not isinstance(j, dict) or not isinstance(j.get("current"), dict):
        return None
    c = j["current"]
    t = _num(c.get("temperature_2m"))
    if t is None:
        return None
    def n(k, d=0.0):
        v = _num(c.get(k))
        return d if v is None else v
    code = _num(c.get("weather_code"))
    return {
        "temp_c": round(t, 1),
        "humidity_pct": round(n("relative_humidity_2m", 0)),
        "precip_mm": round(max(0.0, n("precipitation")), 2),
        "rain_mm": round(max(0.0, n("rain")), 2),
        "showers_mm": round(max(0.0, n("showers")), 2),
        "snow_cm": round(max(0.0, n("snowfall")), 2),
        "cloud_pct": round(min(100.0, max(0.0, n("cloud_cover")))),
        "code": int(code) if code is not None else None,
        "wind_ms": round(max(0.0, n("wind_speed_10m")), 1),
        "wind_from_deg": round(n("wind_direction_10m")) % 360,
        "gust_ms": round(max(0.0, n("wind_gusts_10m")), 1),
        "is_day": bool(n("is_day", 1)),
        "time": c.get("time") if isinstance(c.get("time"), str) else None,
    }


def fetch_weather(lat: float, lon: float, get_json=_get_json) -> dict | None:
    try:
        return parse_open_meteo(get_json(OPEN_METEO.format(lat=lat, lon=lon)))
    except Exception:
        return None


# --------------------------------------------------------------------- words
_WMO = {45: "fog", 48: "freezing fog", 51: "light drizzle", 53: "drizzle", 55: "heavy drizzle",
        56: "freezing drizzle", 57: "freezing drizzle", 61: "light rain", 63: "rain", 65: "heavy rain",
        66: "freezing rain", 67: "freezing rain", 71: "light snow", 73: "snow", 75: "heavy snow", 77: "snow grains",
        80: "light showers", 81: "showers", 82: "heavy showers", 85: "snow showers", 86: "heavy snow showers",
        95: "a thunderstorm", 96: "a thunderstorm with hail", 99: "a thunderstorm with hail"}


def sky_words(w: dict) -> str:
    c = w.get("cloud_pct")
    if c is None:
        c = {0: 0, 1: 20, 2: 50, 3: 100}.get(w.get("code"), 50)
    if c < 15:
        return "clear" if w.get("is_day", True) else "a clear night"
    if c < 45:
        return "a few clouds"
    if c < 80:
        return "partly cloudy"
    return "overcast"


def wind_words(ms: float) -> str:
    if ms < 0.5:
        return "still"
    if ms < 3.4:
        return "a light breeze"
    if ms < 8.0:
        return "breezy"
    if ms < 13.9:
        return "windy"
    return "very windy"


def describe(w: dict, wind: bool = True) -> str:
    """'overcast, light rain, 9 °C, breezy'."""
    parts = [sky_words(w)]
    code = w.get("code")
    if code in _WMO:
        parts.append(_WMO[code])
    elif (w.get("rain_mm") or 0) + (w.get("showers_mm") or 0) > 0.05:
        parts.append("light rain")
    parts.append(f"{round(w['temp_c'])} °C")
    if wind:
        parts.append(wind_words(w.get("wind_ms") or 0))
    return ", ".join(parts)


# --------------------------------------------------------------------- cache
def load_cache(path: str = CACHE_PATH) -> dict:
    try:
        with open(path, "r", encoding="utf-8") as f:
            j = json.load(f)
        return j if isinstance(j, dict) else {}
    except Exception:
        return {}


def save_cache(cache: dict, path: str = CACHE_PATH) -> bool:
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cache, f)
        os.replace(tmp, path)
        return True
    except Exception:
        try:
            os.remove(tmp)
        except Exception:
            pass
        return False


def refresh(path: str = CACHE_PATH, now: float | None = None, get_json=_get_json) -> dict:
    """One refresh, synchronous: place if due, weather if due. Keeps the old cache on any failure."""
    now = time.time() if now is None else now
    cache = load_cache(path)
    loc = resolve_location(cache, lambda: detect_location(get_json), now)
    cache["location"] = loc
    wx = cache.get("weather")
    moved = isinstance(wx, dict) and (wx.get("lat"), wx.get("lon")) != (loc["lat"], loc["lon"])
    if not isinstance(wx, dict) or moved or now - (wx.get("at") or 0) >= WEATHER_TTL_S:
        fresh = fetch_weather(loc["lat"], loc["lon"], get_json)
        if fresh:
            _history(wx, fresh, now, path)       # ASTRA_REAL_SKY_FACT only: one line when the weather changed
            cache["weather"] = dict(fresh, at=now, lat=loc["lat"], lon=loc["lon"])
        else:
            cache["weather_error_at"] = now      # keep the old weather, note the miss (no detail)
    save_cache(cache, path)
    return cache


HISTORY_MAX_BYTES = 2_000_000


def _history(old, new, now, path=CACHE_PATH) -> bool:
    """ASTRA_REAL_SKY_FACT=1: append one line to room_weather_history.jsonl (next to the cache) when the worded
    weather or day/night changed. No coordinates, no place. Stops at HISTORY_MAX_BYTES. Off: nothing. Never raises."""
    try:
        if os.environ.get("ASTRA_REAL_SKY_FACT", "0").strip() != "1" or _num(new.get("temp_c")) is None:
            return False
        words = describe(new)
        if (isinstance(old, dict) and _num(old.get("temp_c")) is not None and describe(old) == words
                and old.get("is_day") == new.get("is_day")):
            return False
        hp = os.path.join(os.path.dirname(os.path.abspath(path)), "room_weather_history.jsonl")
        if os.path.exists(hp) and os.path.getsize(hp) >= HISTORY_MAX_BYTES:
            return False
        rec = {"ts": round(now, 1), "time": new.get("time"), "words": words, "is_day": new.get("is_day"),
               **{k: new.get(k) for k in ("temp_c", "cloud_pct", "code", "rain_mm", "wind_ms")}}
        with open(hp, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec) + "\n")
        return True
    except Exception:
        return False


def _due(cache: dict, now: float) -> bool:
    loc, wx = cache.get("location"), cache.get("weather")
    if not isinstance(loc, dict) or now - (loc.get("at") or 0) >= LOCATION_TTL_S:
        return True
    if not isinstance(wx, dict) or now - (wx.get("at") or 0) >= WEATHER_TTL_S:
        # after a failure, wait a few minutes before the next try
        return now - (cache.get("weather_error_at") or 0) >= 300
    return False


def kick(path: str = CACHE_PATH) -> bool:
    """Start one background refresh if one is due and none is running. Never blocks."""
    global _refreshing
    if not _due(load_cache(path), time.time()):
        return False
    with _lock:
        if _refreshing:
            return False
        _refreshing = True

    def run():
        global _refreshing
        try:
            refresh(path)
        except Exception as e:
            try:
                from log import get_logger
                get_logger("room_weather").warning("[ROOM_WEATHER] refresh failed: %s", type(e).__name__)
            except Exception:
                pass
        finally:
            with _lock:
                _refreshing = False
    threading.Thread(target=run, name="room_weather", daemon=True).start()
    return True


def snapshot(kick: bool = True, path: str = CACHE_PATH, now: float | None = None) -> dict:
    """What the page reads (GET /vessel/weather). From the cache only; may start a refresh."""
    now = time.time() if now is None else now
    if kick:
        globals()["kick"](path)
    cache = load_cache(path)
    loc = cache.get("location") if isinstance(cache.get("location"), dict) else dict(LONDON, at=0)
    wx = cache.get("weather") if isinstance(cache.get("weather"), dict) else None
    out = {"ok": True, "location": {k: loc.get(k) for k in ("lat", "lon", "place", "timezone", "source")}}
    if wx:
        age = now - (wx.get("at") or 0)
        out["weather"] = {k: v for k, v in wx.items() if k not in ("lat", "lon")}
        out["weather_age_s"] = round(age)
        out["stale"] = age > WEATHER_TOO_OLD_S
    else:
        out["weather"] = None
        out["stale"] = True
    return out


def outside_words(path: str = CACHE_PATH, now: float | None = None, wind: bool = True, cache: dict | None = None) -> str | None:
    """'near Leeds: overcast, light rain, 9 °C, breezy' from the cache, or None if there is no weather young
    enough to be true. The place is named only when it came from a real lookup."""
    now = time.time() if now is None else now
    cache = load_cache(path) if cache is None else cache
    wx = cache.get("weather")
    if not isinstance(wx, dict) or _num(wx.get("temp_c")) is None or now - (wx.get("at") or 0) > WEATHER_TOO_OLD_S:
        return None
    text = describe(wx, wind=wind)
    loc = cache.get("location") if isinstance(cache.get("location"), dict) else {}
    place = loc.get("place") if loc.get("source") not in (None, "default") else None
    return f"near {place}: {text}" if place else text
