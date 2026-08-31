#!/usr/bin/env python3
"""Detach vessel_dev for astra-3 with VESSEL_CAPTURE_DIR (survives job cleanup)."""
import json
import os
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY = r"C:\Users\Jaspe\AppData\Local\Programs\Python\Python310\python.exe"
RAW = ROOT / "runs" / "arm_video" / "_raw"
RAW.mkdir(parents=True, exist_ok=True)
FLAGS = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
env = os.environ.copy()
env["VESSEL_CAPTURE_DIR"] = str(RAW)
fo = open(ROOT / "runs" / "vd_live.log", "a", encoding="utf-8")
fe = open(ROOT / "runs" / "vd_live.err", "a", encoding="utf-8")
p = subprocess.Popen(
    [PY, "-u", "vessel_dev.py", "--port", "8099"],
    cwd=str(ROOT),
    stdout=fo,
    stderr=fe,
    env=env,
    creationflags=FLAGS,
)
meta = {"pid": p.pid, "capture_dir": str(RAW), "t": time.time(), "worktree": str(ROOT)}
(ROOT / "runs" / "detached_vessel.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
print(json.dumps(meta), flush=True)
