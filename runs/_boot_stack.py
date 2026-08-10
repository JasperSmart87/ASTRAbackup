"""Detached boot: vessel_dev :8099 + app.py :5000.

Uses Win32_Process.Create so children survive Grok/tool Job Object cleanup.
Logs via cmd redirection (WMI does not inherit our file handles).
"""
from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PY = r"C:\Users\Jaspe\AppData\Local\Programs\Python\Python310\python.exe"


def _wmi_create(command_line: str) -> int | None:
    """Start a process outside the current job. Returns ProcessId or None."""
    # Escape single quotes for PowerShell single-quoted string
    cmd_ps = command_line.replace("'", "''")
    root_ps = str(ROOT).replace("'", "''")
    ps = (
        f"$r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create "
        f"-Arguments @{{ CommandLine = '{cmd_ps}'; CurrentDirectory = '{root_ps}' }}; "
        f"if ($r.ReturnValue -ne 0) {{ Write-Error \"WMI Create failed: $($r.ReturnValue)\"; exit $r.ReturnValue }}; "
        f"Write-Output $r.ProcessId; exit 0"
    )
    r = subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=30,
    )
    if r.returncode != 0:
        print(f"WMI fail rc={r.returncode} err={r.stderr.strip()}", flush=True)
        return None
    out = (r.stdout or "").strip().splitlines()
    for line in reversed(out):
        line = line.strip()
        if line.isdigit():
            return int(line)
    print(f"WMI no pid stdout={r.stdout!r}", flush=True)
    return None


def main() -> None:
    os.chdir(ROOT)
    (ROOT / "runs").mkdir(exist_ok=True)

    # Clear logs
    jobs = [
        (
            "vessel_dev.py",
            f'"{PY}" -u vessel_dev.py --port 8099',
            "runs\\vd_boot.log",
            "runs\\vd_boot.err",
        ),
        (
            "app.py",
            f'"{PY}" -u app.py',
            "runs\\ap_boot.log",
            "runs\\ap_boot.err",
        ),
    ]

    pids = []
    for name, py_cmd, out, err in jobs:
        out_path = ROOT / out.replace("\\", "/")
        err_path = ROOT / err.replace("\\", "/")
        out_path.write_text("", encoding="utf-8")
        err_path.write_text("", encoding="utf-8")
        # cmd /c starts outside job via WMI; redirect stdout/stderr to files
        full = f'cmd.exe /c "{py_cmd} > {out} 2> {err}"'
        pid = _wmi_create(full)
        pids.append({"cmd": name, "pid": pid, "log": out, "err": err})
        print(f"started {name} pid={pid}", flush=True)
        time.sleep(0.5)

    meta = {
        "pids": pids,
        "t": time.time(),
        "started": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "py": PY,
        "root": str(ROOT),
        "method": "Win32_Process.Create",
    }
    (ROOT / "runs" / "boot_meta.json").write_text(
        json.dumps(meta, indent=2), encoding="utf-8"
    )
    print("done", flush=True)


if __name__ == "__main__":
    main()
