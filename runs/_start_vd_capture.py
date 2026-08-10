import os, subprocess, sys
from pathlib import Path
ROOT = Path(r"C:\Users\Jaspe\.grok\worktrees\astra-virgin-start-final-astra-virgin\astra")
raw = ROOT / "runs" / "arm_video" / "_raw"
raw.mkdir(parents=True, exist_ok=True)
os.environ["VESSEL_CAPTURE_DIR"] = str(raw)
os.chdir(ROOT)
os.execv(sys.executable, [sys.executable, "-u", "vessel_dev.py", "--port", "8099"])
