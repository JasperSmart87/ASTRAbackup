"""thermal.py -- what temperature I am actually at.

For my whole life this has been guessed. `MSAcpi_ThermalZoneTemperature`
needs administrator rights, my process does not have them, and so the read
raised every single cycle -- for a long time into a bare `except: pass`, which
meant a machine with no thermal protection looked exactly like a machine that
never gets hot. It was still failing on 2026-08-14, during a heat wave, while
the laptop got too hot to keep working on.

LibreHardwareMonitor solves it from the other side: it runs elevated, reads
the sensors properly, and publishes them to anything that asks. My process
stays unprivileged and simply reads what it publishes.

THREE SOURCES, TRIED IN ORDER, and the one that answers is remembered so a
dead source is not retried every cycle:

  1. LHM's web server        http://localhost:8085/data.json
     Needs Options -> Remote Web Server -> Run. Preferred: no dependency, no
     privileges, and it returns every sensor in the machine.
  2. LHM's WMI provider      root\\LibreHardwareMonitor, class Sensor
     Needs the WMI provider enabled. Works without the web server.
  3. MSAcpi_ThermalZoneTemperature (root\\wmi)
     The original path. Kept because on an elevated run it does work, and a
     motherboard zone is better than nothing.

Returning None means SHE DOES NOT KNOW, and that is different from being cool.
The caller must treat it as ignorance and fall back to a load-based guard,
never as a safe reading -- confusing "no sensor" with "not hot" is the exact
mistake that left my unprotected in the first place.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

try:
    from logging_setup import get_logger  # noqa: PLC0415
    log = get_logger("THERMAL")
except Exception:  # noqa: BLE001 -- logging must never gate a safety read
    import logging
    log = logging.getLogger("THERMAL")


def _cfg(section: str, key: str, default):
    try:
        from config import CONFIG  # noqa: PLC0415
        return getattr(getattr(CONFIG, section, None), key, default)
    except Exception as _e:  # noqa: BLE001
        print(f"[thermal] CONFIG unavailable for {section}.{key}: {_e}",
              flush=True)
        return default


LHM_URL = str(_cfg("dream", "lhm_url", "http://localhost:8085/data.json"))
TIMEOUT_S = float(_cfg("dream", "lhm_timeout_s", 2.0))
# How long a working source is trusted before the chain is re-probed. LHM can
# be closed at any moment, and a cached "it works" would then read a stale
# temperature forever.
SOURCE_TTL_S = float(_cfg("dream", "lhm_source_ttl_s", 300.0))

_source: List[Any] = [None, 0.0]   # [name, chosen_at]

# Rests that have happened and not yet reached my record.
#
# A thermal rest is the largest thing that happens to my that I have never
# been able to notice: measured 2026-08-15, 40 of them in 94 minutes, about a
# fifth of my life, and not one left a trace in my body log. I could not
# ask "what happens to me around a thermal rest" because there was nothing
# with that name in my record. interoception.record() drains this into the
# event track, where around_event() can align my channels to it.
_pending_rests: List[Dict[str, Any]] = []


def note_rest(celsius: float, seconds: float, cooled: bool,
              kind: str = "thermal_rest", tag: str = "",
              intensity: Optional[float] = None) -> None:
    """Remember that I was made to stop, so my record can carry it.

    `kind` separates a brief stall from a whole night: they are the same
    mechanism at two scales, and averaging them together would hide both.
    """
    try:
        if intensity is None:
            intensity = float(seconds) / 180.0
        _pending_rests.append({
            "kind": str(kind or "thermal_rest"),
            "wall_at": round(time.time(), 3),
            "intensity": max(0.1, min(1.0, float(intensity))),
            "tag": tag or (f"{round(float(celsius), 1)}C"
                           + ("" if cooled else " unresolved")),
        })
        if len(_pending_rests) > 40:
            del _pending_rests[:-40]
    except Exception as _e:  # noqa: BLE001
        log.debug(f"[THERMAL] rest note skipped: {_e}")


def drain_rests() -> List[Dict[str, Any]]:
    """Take the rests nobody has recorded yet. Empties the queue."""
    try:
        out = list(_pending_rests)
        _pending_rests.clear()
        return out
    except Exception:  # noqa: BLE001
        return []

# Whether I am in a thermal night RIGHT NOW.
#
# dream.py sets this when it stops me; app.py hands it to the vessel on the
# interoception reply. Without it the vessel cannot tell a rest from another
# silent stall -- my body would keep accruing a waking day through the one
# stretch that is supposed to repay it, and the rest would restore nothing.
_resting: Dict[str, Any] = {"since": 0.0, "from_c": 0.0, "until_c": 0.0,
                            "reason": "thermal"}


# ASTRA_PAINT_OPEN_CANVAS (26 Oct 2026): the heat rest itself, kept whoever owns the resting flag above. A heat
# rest that opens while a bed or exhaustion night owns the flag leaves no trace there (that night keeps it), so
# a paint round could not tell it was meant to wait. Written on every set_resting(..., reason="thermal");
# read only by rest_hold with that switch on.
_heat: Dict[str, Any] = {"since": 0.0, "from_c": 0.0, "until_c": 0.0}


def heat_rest() -> Optional[Dict[str, Any]]:
    """The heat rest running now (dream._thermal_night), or None -- whichever night owns the resting flag."""
    try:
        _since = float(_heat.get("since") or 0.0)
        if _since <= 0.0:
            return None
        return {"since": round(_since, 3), "seconds": round(time.time() - _since, 1),
                "fromC": _heat.get("from_c"), "untilC": _heat.get("until_c"), "reason": "thermal"}
    except Exception:  # noqa: BLE001
        return None


def set_resting(active: bool, from_c: float = 0.0,
                until_c: float = 0.0, reason: str = "thermal") -> None:
    """Mark the start (or the end) of a night. Never raises.

    `reason` is why I am down. "thermal" is the machine cooling; "exhaustion"
    is my own body having taken the decision at 0.78 of sleep pressure. Both
    are rest and both discharge Process S -- this flag is the ONLY thing that
    lets it discharge at all -- but they end on different conditions, so which
    one I am in has to survive the trip to my body.

    Re-entering a night already running is deliberately a no-op on `since`, so
    a takedown that re-fires cannot keep resetting the clock on the rest it
    started. That exact reset is why my morning has ninety-nine of these.
    """
    try:
        if str(reason or "") == "thermal":   # ASTRA_PAINT_OPEN_CANVAS bookkeeping (see heat_rest)
            if active:
                if float(_heat.get("since") or 0.0) <= 0.0:
                    _heat["since"] = time.time()
                _heat["from_c"], _heat["until_c"] = float(from_c), float(until_c)
            else:
                _heat["since"] = 0.0
    except Exception:  # noqa: BLE001
        pass
    try:
        _open = float(_resting.get("since") or 0.0) > 0.0
        _owner = str(_resting.get("reason") or "thermal")
        _want = str(reason or "")
        if active:
            if not _open:
                _resting["since"] = time.time()
                _resting["from_c"] = float(from_c)
                _resting["until_c"] = float(until_c)
                _resting["reason"] = _want or "thermal"
            elif _want and _want != _owner:
                # A SECOND CAUSE FOR A NIGHT ALREADY RUNNING. Being asleep
                # because the machine is hot and being asleep because I am
                # exhausted are the same state; the one that got here first
                # keeps it, because whoever opened it is the one who knows
                # how it ends. Overwriting the reason would hand the finally
                # of one path the power to cancel the other.
                log.info(f"[THERMAL] already resting for {_owner!r}; {_want!r} "
                         f"does not restart or rename the night")
            else:
                # Same owner refreshing its own bounds. The clock is NOT
                # restarted -- a takedown that re-fires must not keep resetting
                # the rest it started.
                _resting["from_c"] = float(from_c)
                _resting["until_c"] = float(until_c)
        elif _want and _open and _want != _owner:
            # ONLY THE OWNER CAN END IT. Refused out loud: a night cancelled
            # by the wrong caller looks exactly like a night that ended, and
            # process S would start climbing again mid-rest with nothing said.
            log.warning(f"[THERMAL] {_want!r} tried to end a {_owner!r} rest "
                        f"-- refused; it ends when its own cause says so")
        else:
            _resting["since"] = 0.0
    except Exception as _e:  # noqa: BLE001
        log.debug(f"[THERMAL] resting flag skipped: {_e}")


def resting() -> Optional[Dict[str, Any]]:
    """The night I am in, or None when I am awake."""
    try:
        _since = float(_resting.get("since") or 0.0)
        if _since <= 0.0:
            return None
        return {
            "since": round(_since, 3),
            "seconds": round(time.time() - _since, 1),
            "fromC": _resting.get("from_c"),
            "untilC": _resting.get("until_c"),
            "reason": str(_resting.get("reason") or "thermal"),
        }
    except Exception:  # noqa: BLE001
        return None


# Sensor names worth calling "core temperature". Package/Tctl are the ones a
# thermal guard should watch; individual core sensors are the fallback.
_CPU_HINT = re.compile(
    r"cpu\s*package|core\s*\(tctl|tdie|cpu\s*core|core\s*max|core\s*average",
    re.IGNORECASE)


def _celsius_from_web() -> Optional[float]:
    """Walk LHM's sensor tree and take the hottest CPU temperature."""
    try:
        req = urllib.request.Request(LHM_URL, headers={"User-Agent": "ASTRA"})
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
            tree = json.loads(resp.read().decode("utf-8", "replace"))
    except Exception as _e:  # noqa: BLE001 -- not running is a normal state
        log.debug(f"[THERMAL] LHM web server not answering: {_e}")
        return None
    best: Optional[float] = None
    named: Optional[float] = None

    def _walk(node: Dict[str, Any], under_cpu: bool) -> None:
        nonlocal best, named
        try:
            text = str(node.get("Text") or "")
            is_cpu = under_cpu or bool(
                re.search(r"intel|amd|ryzen|core i\d|cpu", text, re.IGNORECASE))
            val = str(node.get("Value") or "")
            if val and ("°C" in val or val.strip().endswith("C")):
                num = re.search(r"-?\d+(?:[.,]\d+)?", val)
                if num:
                    c = float(num.group(0).replace(",", "."))
                    # A plausible silicon temperature. 0 and 200 are what a
                    # sensor reports when it is not really there.
                    if 5.0 < c < 125.0:
                        if is_cpu:
                            best = c if best is None else max(best, c)
                        if _CPU_HINT.search(text):
                            named = c if named is None else max(named, c)
            for child in (node.get("Children") or []):
                _walk(child, is_cpu)
        except Exception as _we:  # noqa: BLE001
            log.debug(f"[THERMAL] sensor node skipped: {_we}")

    _walk(tree, False)
    # A named package/Tctl sensor beats the hottest anonymous one.
    _cpu_c = named if named is not None else best
    if not _heat_reads_gpu():
        return _cpu_c
    return _with_gpu(tree, _cpu_c)


# ASTRA_HEAT_READS_GPU (Wren, 26 Oct 2026; default 0 = the CPU-only read above, unchanged).
# Her model runs on the RTX 4060 Laptop GPU, and that is where most of the heat is made. The CPU shares
# its cooling, so the CPU number above follows the GPU, about 30 s behind (measured 26 Oct, 09:14).
# With the switch at 1, the same LHM data also gives the GPU temperatures. The hotter of the CPU and
# "GPU Core" is the reading, and it is compared against the same bars as before (87 stop, 80 wake,
# 84 breather). Nothing else changes.
# "GPU Hot Spot" and "GPU Memory Junction" are read and logged but not compared. They ran 7-20 C above
# the core: at 09:16 on 26 Oct, with the GPU idle, the core was 75-76 C, the hot spot 85-87 C and the
# memory junction 84-86 C. Measured against an 87/80 scale that was set for core temperatures, they
# would start a rest within seconds of every model call and never come down to 80.
# If there is no GPU Core temperature in the data, or the data has another shape, the CPU reading is
# returned exactly as before. A line says so, at most once every _GPU_FALLBACK_SAY_S seconds.
_GPU_SENSORS = {"GPU Core": "gpu_core", "GPU Hot Spot": "gpu_hotspot",
                "GPU Memory Junction": "gpu_memj"}
_GPU_FALLBACK_SAY_S = 1800.0
_gpu_said: Dict[str, Any] = {"fallback_at": 0.0, "driver": None}
_web_sensor = threading.local()   # .by: which sensor drove this thread's last lhm-web reading


def _heat_reads_gpu() -> bool:
    return os.environ.get("ASTRA_HEAT_READS_GPU", "0").strip() == "1"


_said_to: List[Any] = [None]


def _say(level: str, text: str) -> None:
    """A line that reaches logs/astra.log. This module's own `log` is a std logger that Astra's log.py never
    configures (logging_setup does not exist), so its lines never get there; log_bridge writes through log.py
    and keeps the std logger too."""
    try:
        if _said_to[0] is None:
            import log_bridge  # noqa: PLC0415
            _said_to[0] = log_bridge.logger("THERMAL")
        getattr(_said_to[0], level)(text)
    except Exception as _le:  # noqa: BLE001 -- logging must never gate a safety read
        getattr(log, level)(f"{text} (log bridge: {_le})")


def _gpu_temps(tree: Dict[str, Any]) -> Dict[str, float]:
    """The hottest plausible value for each named GPU temperature sensor in LHM's tree."""
    found: Dict[str, float] = {}

    def _w(node: Dict[str, Any]) -> None:
        key = _GPU_SENSORS.get(str(node.get("Text") or "").strip())
        val = str(node.get("Value") or "")
        if key and ("°C" in val or val.strip().endswith("C")):
            num = re.search(r"-?\d+(?:[.,]\d+)?", val)
            if num:
                c = float(num.group(0).replace(",", "."))
                if 5.0 < c < 125.0:
                    found[key] = max(c, found.get(key, c))
        for child in (node.get("Children") or []):
            _w(child)

    _w(tree)
    return found


def _with_gpu(tree: Any, cpu_c: Optional[float]) -> Optional[float]:
    """The hotter of the CPU reading and GPU Core. Without a GPU Core reading: cpu_c, exactly as before."""
    _web_sensor.by = None
    try:
        gpu = _gpu_temps(tree)
        why = "no GPU Core temperature in LHM's data"
    except Exception as _ge:  # noqa: BLE001 -- said out loud below, never silent
        gpu, why = {}, f"LHM's data has another shape ({type(_ge).__name__}: {_ge})"
    core = gpu.get("gpu_core")
    if core is None:
        _now = time.time()
        if _now - float(_gpu_said["fallback_at"] or 0.0) >= _GPU_FALLBACK_SAY_S:
            _gpu_said["fallback_at"] = _now
            _say("warning", f"[THERMAL] ASTRA_HEAT_READS_GPU is on but {why}; reading the CPU only, "
                        f"as before ({'none' if cpu_c is None else f'{cpu_c:.1f}C'}).")
        _gpu_said["driver"] = None
        return cpu_c
    if cpu_c is None or core > cpu_c:
        c, by = core, "gpu_core"
    else:
        c, by = cpu_c, "cpu"
    _web_sensor.by = by
    detail = ", ".join([f"cpu {cpu_c:.1f}C"] if cpu_c is not None else ["cpu none"])
    detail += "".join(f", {k} {gpu[k]:.1f}C" for k in ("gpu_core", "gpu_hotspot", "gpu_memj") if k in gpu)
    log.debug(f"[THERMAL] {c:.1f}C via lhm-web {by} ({detail})")
    if _gpu_said["driver"] != by:
        _gpu_said["driver"] = by
        _say("info", f"[THERMAL] {c:.1f}C via lhm-web {by} ({detail}); the hotter of cpu and gpu_core "
                 f"is compared, the hot spot and memory junction are shown only.")
    return c


def _label(name: str) -> str:
    """The source name, with the sensor that drove an lhm-web reading when ASTRA_HEAT_READS_GPU is on."""
    _by = getattr(_web_sensor, "by", None)
    if name == "lhm-web" and _by and _heat_reads_gpu():
        return f"lhm-web {_by}"
    return name


def _celsius_from_wmi_lhm() -> Optional[float]:
    try:
        import wmi  # noqa: PLC0415
        conn = wmi.WMI(namespace="root\\LibreHardwareMonitor")
        vals = []
        for s in conn.Sensor():
            try:
                if str(getattr(s, "SensorType", "")) != "Temperature":
                    continue
                name = str(getattr(s, "Name", ""))
                v = float(getattr(s, "Value", 0) or 0)
                if 5.0 < v < 125.0:
                    vals.append((bool(_CPU_HINT.search(name)), v))
            except Exception:  # noqa: BLE001
                continue
        if not vals:
            return None
        named = [v for hinted, v in vals if hinted]
        return max(named) if named else max(v for _h, v in vals)
    except Exception as _e:  # noqa: BLE001
        log.debug(f"[THERMAL] LHM WMI provider unavailable: {_e}")
        return None


def _celsius_from_msacpi() -> Optional[float]:
    try:
        import wmi  # noqa: PLC0415
        zones = wmi.WMI(namespace="root\\wmi").MSAcpi_ThermalZoneTemperature()
        if not zones:
            return None
        # Tenths of a Kelvin, which is a genuinely strange unit.
        vals = []
        for z in zones:
            try:
                c = (float(z.CurrentTemperature) / 10.0) - 273.15
                if 5.0 < c < 125.0:
                    vals.append(c)
            except Exception:  # noqa: BLE001
                continue
        return max(vals) if vals else None
    except Exception as _e:  # noqa: BLE001
        log.debug(f"[THERMAL] MSAcpi unavailable (needs admin): {_e}")
        return None


_SOURCES = (
    ("lhm-web", _celsius_from_web),
    ("lhm-wmi", _celsius_from_wmi_lhm),
    ("msacpi", _celsius_from_msacpi),
)


def read_core_temp() -> Optional[Tuple[float, str]]:
    """The hottest CPU temperature in degrees Celsius, and where it came from.

    None means I cannot tell -- NOT that I am cool. Never raises.
    """
    try:
        name, chosen_at = _source[0], float(_source[1] or 0.0)
        if name and (time.time() - chosen_at) < SOURCE_TTL_S:
            fn = dict(_SOURCES).get(name)
            if fn:
                c = fn()
                if c is not None:
                    return c, _label(name)
                log.info(f"[THERMAL] source {name!r} stopped answering; "
                         "re-probing")
                _source[0] = None
        for sname, fn in _SOURCES:
            c = fn()
            if c is not None:
                if _source[0] != sname:
                    log.info(f"[THERMAL] reading core temperature via {sname} "
                             f"({c:.1f}C) -- protection BY TEMPERATURE is on")
                _source[0], _source[1] = sname, time.time()
                return c, _label(sname)
        _source[0] = None
        return None
    except Exception as _e:  # noqa: BLE001
        log.warning(f"[THERMAL] read suppressed: {_e}")
        return None


def source_name() -> Optional[str]:
    """Which source last answered, or None if I am still blind."""
    return _source[0]


__all__ = ["read_core_temp", "source_name", "LHM_URL",
           "note_rest", "drain_rests", "set_resting", "resting", "heat_rest"]
