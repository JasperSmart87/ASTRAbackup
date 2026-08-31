#!/usr/bin/env python3
"""Capture Mixamo idle + get-up sequences."""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "runs" / "arm_video" / "_raw"
OUT = ROOT / "runs" / "idle_getup"
CHROME = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
FFMPEG = Path(r"C:\ffmpeg\bin\ffmpeg.exe")
PROFILE = ROOT / "runs" / "arm_chrome_profile"

sys.path.insert(0, str(ROOT / "runs"))
from arm_gate import ensure_vessel, kill_chrome  # type: ignore


def organise(raw: Path, out: Path) -> int:
    n = 0
    out.mkdir(parents=True, exist_ok=True)
    for png in sorted(raw.glob("idlegetup_*.png")):
        # idlegetup_idle_front_001.png  or idlegetup_getUpSit_sideRight_001
        stem = png.stem[len("idlegetup_") :]
        parts = stem.rsplit("_", 1)
        if len(parts) != 2 or not parts[1].isdigit():
            continue
        body, num = parts
        known = ("front", "sideRight", "threeQuarterRight", "side", "top")
        clip, view = None, None
        for v in sorted(known, key=len, reverse=True):
            if body.endswith("_" + v):
                clip = body[: -(len(v) + 1)]
                view = v
                break
        if not clip:
            continue
        dest = out / clip / view / f"frame_{num}.png"
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(png, dest)
        n += 1
    m = raw / "idle_getup_metrics.json"
    if m.is_file():
        shutil.copy2(m, out / "idle_getup_metrics.json")
    return n


def make_mp4s(out: Path, fps: int) -> None:
    if not FFMPEG.is_file():
        return
    for clip_dir in sorted(out.iterdir()):
        if not clip_dir.is_dir():
            continue
        for view_dir in sorted(clip_dir.iterdir()):
            if not view_dir.is_dir():
                continue
            frames = sorted(view_dir.glob("frame_*.png"))
            if len(frames) < 4:
                continue
            mp4 = clip_dir / f"{view_dir.name}.mp4"
            subprocess.run(
                [
                    str(FFMPEG), "-y", "-framerate", str(fps),
                    "-i", str(view_dir / "frame_%03d.png"),
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18",
                    str(mp4),
                ],
                cwd=str(ROOT),
                capture_output=True,
            )
            print("ffmpeg", mp4.name, "n=", len(frames))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8099)
    ap.add_argument("--fps", type=int, default=12)
    ap.add_argument("--seconds", type=float, default=3.0)
    ap.add_argument("--timeout", type=int, default=240)
    args = ap.parse_args()

    if not ensure_vessel(args.port):
        return 1
    kill_chrome()

    if RAW.is_dir():
        for p in RAW.glob("idlegetup_*"):
            p.unlink(missing_ok=True)
        (RAW / "idle_getup_metrics.json").unlink(missing_ok=True)
        (RAW / "_done.png").unlink(missing_ok=True)

    q = (
        f"http://127.0.0.1:{args.port}/static/idle_getup_capture.html"
        f"?lab=1&auto=1&fps={args.fps}&seconds={args.seconds}"
        f"&views=front,threeQuarterRight,sideRight"
    )
    proc = subprocess.Popen(
        [str(CHROME), f"--user-data-dir={PROFILE}", "--disable-gpu",
         "--window-size=900,1000", q],
        cwd=str(ROOT),
    )
    t0 = time.time()
    while time.time() - t0 < args.timeout:
        if (RAW / "_done.png").is_file():
            print("DONE")
            break
        time.sleep(0.4)
    else:
        print("timeout")
    try:
        proc.kill()
    except Exception:
        pass
    kill_chrome()

    n = organise(RAW, OUT)
    print("organised", n)
    make_mp4s(OUT, args.fps)
    metrics = {}
    if (OUT / "idle_getup_metrics.json").is_file():
        metrics = json.loads((OUT / "idle_getup_metrics.json").read_text(encoding="utf-8"))
    lines = [
        "# Idle + get-up Mixamo",
        "",
        "Sequences: **idle** (Idle/Bored), **getUpSit**, **getUpLay** (SitupToIdle)",
        "",
        "## Labels",
        "",
    ]
    for seq, data in (metrics.get("sequences") or {}).items():
        lines.append(f"### {seq}")
        for view, samples in (data.get("views") or {}).items():
            lines.append(f"- **{view}**: {samples}")
        lines.append("")
    lines += [
        "## Videos",
        "",
        "- `runs/idle_getup/idle/threeQuarterRight.mp4`",
        "- `runs/idle_getup/getUpSit/threeQuarterRight.mp4`",
        "- `runs/idle_getup/getUpLay/threeQuarterRight.mp4`",
        "",
    ]
    (OUT / "IDLE_GETUP_REPORT.md").write_text("\n".join(lines), encoding="utf-8")
    print("REPORT", OUT / "IDLE_GETUP_REPORT.md")
    return 0 if n > 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
