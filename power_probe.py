"""
power_probe.py -- crash forensics for the instant-shutdown problem.

The machine powers off before Windows can write any log, so this script
writes one line per second to power_probe.log and FLUSHES it to disk
immediately. After the reboot, the last few lines show what the CPU/GPU
were doing at the moment of death (temps, clocks, power draw, load).

Usage:
    1. Open a SEPARATE terminal (not the one running Astra).
    2. python power_probe.py
    3. Start Astra as usual (run_astra.bat).
    4. After the machine dies and reboots, open power_probe.log and
       look at the final lines.

Interpreting the last line before the gap:
    - GPU power near/above its rated TDP, temps fine (<80C)  -> PSU trip
    - GPU or CPU temp climbing past 95-105C                  -> thermal trip
    - Everything calm/idle at the moment of death             -> RAM/mobo/PSU fault
    - Death exactly when "GPU mem jumps" (model loading)      -> PSU transient trip

Requires: pip install psutil   (nvidia-smi is used if present)
"""

import datetime
import os
import subprocess
import time

try:
    import psutil
except ImportError:
    raise SystemExit("Run:  pip install psutil")

LOG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "power_probe.log")

NVSMI_FIELDS = (
    "temperature.gpu,power.draw,power.limit,utilization.gpu,"
    "memory.used,memory.total,clocks.sm"
)


def gpu_line() -> str:
    try:
        out = subprocess.run(
            ["nvidia-smi", f"--query-gpu={NVSMI_FIELDS}",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=5,
        )
        if out.returncode == 0 and out.stdout.strip():
            t, pw, pl, util, mu, mt, clk = [
                x.strip() for x in out.stdout.strip().splitlines()[0].split(",")
            ]
            return (f"GPU {t}C {pw}/{pl}W util={util}% "
                    f"vram={mu}/{mt}MB sm={clk}MHz")
    except Exception:
        pass
    return _lhm_gpu_line() or "GPU n/a"


def _lhm_number(text):
    import re
    found = re.search(r"-?\d+(?:[.,]\d+)?", str(text or ""))
    if not found:
        return None
    value = float(found.group(0).replace(",", "."))
    unit = str(text).lower()
    if "gb" in unit:
        value *= 1024.0
    return value


def _lhm_gpu_line(data=None) -> str:
    """GPU line from LibreHardwareMonitor's web data (any vendor); '' when it has no GPU or is not running."""
    import json
    import urllib.request
    if data is None:
        try:
            url = os.environ.get("ASTRA_LHM_URL", "http://localhost:8085/data.json")
            with urllib.request.urlopen(url, timeout=2) as reply:
                data = json.loads(reply.read().decode("utf-8", "replace"))
        except Exception:
            return ""
    found = {}

    def walk(node, hardware, group):
        if not isinstance(node, dict):
            return
        text = str(node.get("Text") or "")
        kids = node.get("Children") or []
        low = text.lower()
        if kids and any(k in low for k in ("radeon", "geforce", "nvidia", "gpu", "intel arc")):
            hardware = text
        elif kids and hardware:
            group = text
        elif hardware and not kids and node.get("Value") not in (None, ""):
            found[(group.lower(), text.lower())] = _lhm_number(node.get("Value"))
        for kid in kids:
            walk(kid, hardware, group)

    try:
        walk(data, "", "")
    except Exception:
        return ""
    if not found:
        return ""

    def pick(group, *names):
        for (g, n), v in found.items():
            if group in g and n in names and v is not None:
                return v
        return None

    def fmt(value, spec):
        return "n/a" if value is None else format(value, spec)

    temp = pick("temperature", "gpu core", "gpu hot spot")
    power = pick("power", "gpu package", "gpu core", "gpu total board power")
    load = pick("load", "gpu core")
    used = pick("data", "gpu memory used", "d3d dedicated memory used")
    total = pick("data", "gpu memory total", "d3d dedicated memory total")
    clock = pick("clock", "gpu core")
    return (f"GPU {fmt(temp, '.0f')}C {fmt(power, '.0f')}W util={fmt(load, '.0f')}% "
            f"vram={fmt(used, '.0f')}/{fmt(total, '.0f')}MB sm={fmt(clock, '.0f')}MHz (LHM)")


def cpu_temp() -> str:
    # Windows rarely exposes CPU temp to psutil; report if available.
    try:
        temps = psutil.sensors_temperatures()
        for entries in temps.values():
            if entries:
                return f"{entries[0].current:.0f}C"
    except Exception:
        pass
    return "n/a"


def main() -> None:
    print(f"Logging to {LOG} every 1s. Ctrl+C to stop.")
    with open(LOG, "a", buffering=1, encoding="utf-8") as f:
        f.write(f"\n===== probe start {datetime.datetime.now().isoformat()} =====\n")
        f.flush()
        os.fsync(f.fileno())
        while True:
            cpu = psutil.cpu_percent(interval=None)
            freq = psutil.cpu_freq()
            mem = psutil.virtual_memory()
            line = (
                f"{datetime.datetime.now().strftime('%H:%M:%S')} "
                f"CPU {cpu:5.1f}% {freq.current:.0f}MHz temp={cpu_temp()} "
                f"RAM {mem.percent:.0f}% | {gpu_line()}"
            )
            f.write(line + "\n")
            f.flush()
            os.fsync(f.fileno())  # force to disk -- survives hard power loss
            time.sleep(1)


if __name__ == "__main__":
    main()
