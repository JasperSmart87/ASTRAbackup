#!/usr/bin/env python3
"""Drive full animation probe (all poses + gait strips) with multi-view detail.

Usage:
  python runs/anim_probe_run.py --mode all --timeout 400
  python runs/anim_probe_run.py --mode social --timeout 200
  python runs/anim_probe_run.py --mode gait --timeout 180
  python runs/anim_probe_run.py --only highFive,walk --timeout 120
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "runs" / "arm_video" / "_raw"
OUT = ROOT / "runs" / "anim_probe"
CHROME = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
PROFILE = ROOT / "runs" / "arm_chrome_profile"
sys.path.insert(0, str(ROOT / "runs"))
from arm_gate import ensure_vessel, kill_chrome, clear_chrome_cache  # type: ignore


def organise(raw: Path, out: Path) -> int:
    n = 0
    out.mkdir(parents=True, exist_ok=True)
    for png in sorted(raw.glob("*.png")):
        if png.name.startswith("_"):
            continue
        # gait_walk_mid_sideRight_01.png or pose_view_NN.png
        name = png.stem
        if name.startswith("gait_"):
            dest = out / "gait" / f"{name}.png"
        else:
            parts = name.rsplit("_", 2)
            if len(parts) != 3:
                dest = out / "_misc" / png.name
            else:
                pose, view, num = parts
                dest = out / pose / view / f"frame_{num}.png"
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(png, dest)
        n += 1
    return n


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8099)
    ap.add_argument("--mode", default="all", choices=["all", "poses", "gait", "social"])
    ap.add_argument("--only", default="")
    ap.add_argument("--timeout", type=int, default=400)
    ap.add_argument("--no-detail", action="store_true")
    args = ap.parse_args()

    if not ensure_vessel(args.port):
        return 1

    RAW.mkdir(parents=True, exist_ok=True)
    for p in RAW.glob("*.png"):
        try:
            p.unlink()
        except OSError:
            pass
    for p in ("_done.png", "anim_probe_metrics.json"):
        try:
            (RAW / p).unlink()
        except OSError:
            pass

    kill_chrome()
    clear_chrome_cache()
    q = f"lab=1&auto=1&mode={args.mode}"
    if args.only:
        q += "&only=" + args.only
    if args.no_detail:
        q += "&detail=0"
    url = f"http://127.0.0.1:{args.port}/static/anim_probe.html?{q}"
    cmd = [
        str(CHROME),
        f"--user-data-dir={PROFILE}",
        "--disable-web-security",
        "--autoplay-policy=no-user-gesture-required",
        "--enable-webgl",
        "--ignore-gpu-blocklist",
        "--window-size=900,1000",
        "--no-first-run",
        "--no-default-browser-check",
        url,
    ]
    print("launch", url)
    proc = subprocess.Popen(cmd, cwd=str(ROOT))
    marker = RAW / "_done.png"
    t0 = time.time()
    last = -1
    stagnant = 0
    rc = 0
    try:
        while time.time() - t0 < args.timeout:
            pngs = [p for p in RAW.glob("*.png") if not p.name.startswith("_")]
            n = len(pngs)
            if marker.exists():
                print(f"DONE n={n} in {time.time()-t0:.1f}s")
                break
            if n == last:
                stagnant += 1
            else:
                stagnant = 0
                last = n
            if n > 50 and stagnant >= 25:
                print(f"DONE stagnant n={n}")
                break
            if int(time.time() - t0) % 15 == 0:
                print(f"  … pngs={n} elapsed={int(time.time()-t0)}s")
            time.sleep(1)
        else:
            print("TIMEOUT")
            rc = 2
    finally:
        kill_chrome()
        try:
            proc.terminate()
        except Exception:
            pass

    moved = organise(RAW, OUT)
    print(f"organised {moved} → {OUT}")
    metrics = RAW / "anim_probe_metrics.json"
    if metrics.is_file():
        shutil.copy2(metrics, OUT / "anim_probe_metrics.json")
        print("metrics copied")
    print("EXIT", rc)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
