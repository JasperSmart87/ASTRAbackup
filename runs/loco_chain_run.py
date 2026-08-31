#!/usr/bin/env python3
"""Capture turnLeft / turnRight / walkStop locomotion chains.

Usage:
  python runs/loco_chain_run.py --port 8099
  python runs/loco_chain_run.py --fps 12 --seconds 2.5 --timeout 200
"""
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
OUT = ROOT / "runs" / "loco_chain"
CHROME = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
FFMPEG = Path(r"C:\ffmpeg\bin\ffmpeg.exe")
PROFILE = ROOT / "runs" / "arm_chrome_profile"

sys.path.insert(0, str(ROOT / "runs"))
from arm_gate import ensure_vessel, kill_chrome, clear_chrome_cache  # type: ignore


def organise(raw: Path, out: Path) -> int:
    n = 0
    out.mkdir(parents=True, exist_ok=True)
    for png in sorted(raw.glob("loco_*.png")):
        # loco_turnLeft_sideRight_001.png
        stem = png.stem[5:]  # turnLeft_sideRight_001
        parts = stem.rsplit("_", 1)
        if len(parts) != 2 or not parts[1].isdigit():
            continue
        body, num = parts
        known = ("front", "sideRight", "threeQuarterRight", "side", "back", "top")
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
    m = raw / "loco_chain_metrics.json"
    if m.is_file():
        shutil.copy2(m, out / "loco_chain_metrics.json")
    return n


def make_mp4s(out: Path, fps: int) -> list[Path]:
    made = []
    if not FFMPEG.is_file():
        return made
    for clip_dir in sorted(out.iterdir()):
        if not clip_dir.is_dir() or clip_dir.name.startswith("_"):
            continue
        for view_dir in sorted(clip_dir.iterdir()):
            if not view_dir.is_dir():
                continue
            frames = sorted(view_dir.glob("frame_*.png"))
            if len(frames) < 4:
                continue
            mp4 = clip_dir / f"{view_dir.name}.mp4"
            cmd = [
                str(FFMPEG), "-y", "-framerate", str(fps),
                "-i", str(view_dir / "frame_%03d.png"),
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18",
                "-movflags", "+faststart", str(mp4),
            ]
            r = subprocess.run(cmd, cwd=str(ROOT), capture_output=True)
            print(f"ffmpeg {clip_dir.name}/{view_dir.name}.mp4 rc={r.returncode} n={len(frames)}")
            if r.returncode == 0:
                made.append(mp4)
    return made


def write_report(out: Path, metrics: dict, made: list[Path]) -> None:
    lines = [
        "# Locomotion chain report (turn L/R → walk → stop)",
        "",
        "Required chain: **turnLeft|turnRight → start → walk → stop → idle**",
        "",
        "## Captured",
        "",
    ]
    for p in made:
        try:
            rel = p.resolve().relative_to(ROOT)
            lines.append(f"- `{rel.as_posix()}`")
        except Exception:
            lines.append(f"- `{p}`")
    lines += ["", "## State samples", ""]
    for seq, data in (metrics.get("sequences") or {}).items():
        lines.append(f"### {seq}")
        for view, samples in (data.get("views") or {}).items():
            bits = ", ".join(
                f"f{s.get('f')}:{s.get('state')}(blend={s.get('blend')},turn={s.get('turnSign')})"
                for s in samples
            )
            lines.append(f"- **{view}**: {bits}")
        lines.append("")
    lines += [
        "## Visual gate",
        "",
        "1. **turnLeft / turnRight threeQuarterRight**: plant + step-around, not frozen T-spin",
        "2. Head/chest lead the root yaw (cranio-caudal)",
        "3. **walkStop**: last step plants both feet before idle",
        "4. No mid-air float; soles near floor",
        "",
        "## Re-run",
        "",
        "```bash",
        "python runs/loco_chain_run.py --port 8099 --fps 12 --seconds 2.5",
        "```",
        "",
    ]
    (out / "LOCO_CHAIN_REPORT.md").write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8099)
    ap.add_argument("--fps", type=int, default=12)
    ap.add_argument("--seconds", type=float, default=2.5)
    ap.add_argument("--timeout", type=int, default=200)
    ap.add_argument("--views", default="front,threeQuarterRight,sideRight")
    args = ap.parse_args()

    if not ensure_vessel(args.port):
        return 1
    try:
        clear_chrome_cache()
    except Exception:
        pass
    kill_chrome()

    if RAW.is_dir():
        for p in RAW.glob("loco_*"):
            p.unlink(missing_ok=True)
        (RAW / "loco_chain_metrics.json").unlink(missing_ok=True)
        (RAW / "_done.png").unlink(missing_ok=True)

    q = (
        f"http://127.0.0.1:{args.port}/static/loco_chain_capture.html"
        f"?lab=1&auto=1&fps={args.fps}&seconds={args.seconds}&views={args.views}"
    )
    cmd = [
        str(CHROME), f"--user-data-dir={PROFILE}",
        "--disable-gpu", "--window-size=900,1000", q,
    ]
    print("launch", q)
    proc = subprocess.Popen(cmd, cwd=str(ROOT))
    t0 = time.time()
    done = RAW / "_done.png"
    while time.time() - t0 < args.timeout:
        if done.is_file():
            print("DONE marker")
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
    made = make_mp4s(OUT, args.fps)
    metrics = {}
    mp = OUT / "loco_chain_metrics.json"
    if mp.is_file():
        metrics = json.loads(mp.read_text(encoding="utf-8"))
    write_report(OUT, metrics, made)
    print("REPORT", OUT / "LOCO_CHAIN_REPORT.md")
    return 0 if n > 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
