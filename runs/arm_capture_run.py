#!/usr/bin/env python3
"""Drive Chrome against /static/arm_capture.html, organise frames, EXIT cleanly.

Completion (any one is enough):
  1) runs/arm_video/_raw/_done.png exists
  2) expected PNG count reached (gestures × 3 views × 15 frames)
  3) hard timeout

Always kills Chrome (tree) before return so the agent is not stalled.
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHROME = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
FFMPEG = Path(r"C:\ffmpeg\bin\ffmpeg.exe")
VIEWS_FAST = ("front", "threeQuarterRight", "sideRight")
VIEWS_FULL = (
    "front", "threeQuarterRight", "sideRight", "back", "top",
    "closeRightHand", "closeElbow", "closeShoulder",
)
FRAMES = 15
FRAMES_CLOSE = 3


def kill_chrome_tree(proc: subprocess.Popen | None) -> None:
    if proc is not None:
        try:
            proc.terminate()
        except Exception:
            pass
    # Windows: kill profile-bound chrome leftovers
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/F", "/IM", "chrome.exe", "/T"],
            capture_output=True,
            check=False,
        )
    else:
        if proc is not None:
            try:
                proc.kill()
            except Exception:
                pass


def organise(raw: Path, out: Path) -> int:
    n = 0
    for png in sorted(raw.glob("*.png")):
        if png.name.startswith("_"):
            continue
        parts = png.stem.rsplit("_", 2)
        if len(parts) != 3:
            continue
        g, view, num = parts
        dest_dir = out / g / view
        dest_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(png, dest_dir / f"frame_{num}.png")
        n += 1
    return n


def make_mp4s(out: Path, views: tuple[str, ...]) -> None:
    if not FFMPEG.is_file():
        print("ffmpeg missing — frames only")
        return
    for gdir in sorted(out.iterdir()):
        if not gdir.is_dir() or gdir.name.startswith("_"):
            continue
        for view in views:
            view_dir = gdir / view
            if not view_dir.is_dir():
                continue
            frames = sorted(view_dir.glob("frame_*.png"))
            if len(frames) < 2:
                continue
            mp4 = gdir / f"{view}.mp4"
            cmdf = [
                str(FFMPEG), "-y",
                "-framerate", "5",
                "-i", str(view_dir / "frame_%02d.png"),
                "-c:v", "libx264", "-pix_fmt", "yuv420p",
                "-movflags", "+faststart",
                str(mp4),
            ]
            r = subprocess.run(cmdf, cwd=str(ROOT), capture_output=True)
            print(f"ffmpeg {gdir.name}/{view}.mp4 rc={r.returncode} frames={len(frames)}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8099)
    ap.add_argument("--only", default="", help="comma gestures e.g. wave,point")
    ap.add_argument("--timeout", type=int, default=180)
    ap.add_argument("--probe3d", action="store_true",
                    help="top-down + closeHand/Elbow/Shoulder views")
    ap.add_argument("--frames", type=int, default=FRAMES, help="frames per body view")
    ap.add_argument("--settle", type=int, default=90, help="settle steps before capture")
    ap.add_argument("--no-clean", action="store_true", help="do not wipe _raw first")
    args = ap.parse_args()

    raw = ROOT / "runs" / "arm_video" / "_raw"
    out = ROOT / "runs" / "arm_video"
    raw.mkdir(parents=True, exist_ok=True)
    if not args.no_clean:
        for p in raw.glob("*.png"):
            try:
                p.unlink()
            except OSError:
                pass

    gestures = [g.strip() for g in args.only.split(",") if g.strip()]
    if not gestures:
        gestures = [
            "rest", "idle", "wave", "point", "fistBump", "offer",
            "think", "speak", "highFive", "bow", "kneel",
        ]
    views = VIEWS_FULL if args.probe3d else VIEWS_FAST
    body_frames = max(3, min(20, args.frames))
    # body views use frames; close/top use fewer (match arm_capture.html)
    expected = 0
    for v in views:
        n = FRAMES_CLOSE if (v.startswith("close") or v.startswith("top")) else body_frames
        expected += len(gestures) * n

    q = "lab=1&auto=1&only=" + ",".join(gestures)
    q += f"&frames={body_frames}&settle={max(20, min(150, args.settle))}"
    if args.probe3d:
        q += "&probe3d=1"
    url = f"http://127.0.0.1:{args.port}/static/arm_capture.html?{q}"

    if not CHROME.is_file():
        print("Chrome not found", CHROME)
        return 1

    user_data = ROOT / "runs" / "arm_chrome_profile"
    user_data.mkdir(parents=True, exist_ok=True)
    cmd = [
        str(CHROME),
        f"--user-data-dir={user_data}",
        "--disable-web-security",
        "--autoplay-policy=no-user-gesture-required",
        "--enable-webgl",
        "--ignore-gpu-blocklist",
        "--window-size=900,1000",
        "--no-first-run",
        "--no-default-browser-check",
        url,
    ]
    print("launch chrome", url)
    print(f"expect ~{expected} pngs, timeout={args.timeout}s")
    proc = subprocess.Popen(cmd, cwd=str(ROOT))

    marker = raw / "_done.png"
    t0 = time.time()
    last_n = -1
    stagnant = 0
    rc = 0
    try:
        while time.time() - t0 < args.timeout:
            pngs = [p for p in raw.glob("*.png") if not p.name.startswith("_")]
            n = len(pngs)
            if marker.exists():
                print(f"DONE marker after {n} frames ({time.time()-t0:.1f}s)")
                break
            if n >= expected:
                print(f"DONE expected count {n}>={expected} ({time.time()-t0:.1f}s)")
                break
            if n == last_n:
                stagnant += 1
            else:
                stagnant = 0
                last_n = n
            # If we have most frames and stalled 20s, finish (marker missed)
            if n >= max(15, expected - 5) and stagnant >= 10:
                print(f"DONE stagnant n={n} expected={expected} (marker miss)")
                break
            if int(time.time() - t0) % 10 == 0:
                print(f"  … pngs={n}/{expected} elapsed={int(time.time()-t0)}s")
            time.sleep(1)
        else:
            print(f"TIMEOUT n={len(list(raw.glob('*.png')))} expected={expected}")
            rc = 2
    finally:
        kill_chrome_tree(proc)
        print("chrome killed")

    moved = organise(raw, out)
    print(f"organised {moved} frames")
    # Keep metrics next to videos for arm_gate.py
    metrics = raw / "arm_metrics.json"
    if metrics.is_file():
        try:
            shutil.copy2(metrics, out / "arm_metrics.json")
            print("copied arm_metrics.json")
        except OSError as e:
            print("metrics copy failed", e)
    make_mp4s(out, views)
    print("EXIT", rc)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
