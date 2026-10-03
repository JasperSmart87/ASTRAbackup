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
    return "GPU n/a"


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
