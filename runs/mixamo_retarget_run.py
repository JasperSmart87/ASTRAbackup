#!/usr/bin/env python3
"""Run Mixamo → VRM retarget capture and organise multiview frames + mp4.

Usage:
  python runs/mixamo_retarget_run.py --port 8099 --clip samba
  python runs/mixamo_retarget_run.py --seconds 2.5 --fps 12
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
OUT = ROOT / "runs" / "mixamo_retarget"
CHROME = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
FFMPEG = Path(r"C:\ffmpeg\bin\ffmpeg.exe")
PROFILE = ROOT / "runs" / "arm_chrome_profile"

sys.path.insert(0, str(ROOT / "runs"))
from arm_gate import ensure_vessel, kill_chrome, clear_chrome_cache  # type: ignore


def organise(raw: Path, out: Path, clip_id: str) -> int:
    n = 0
    out.mkdir(parents=True, exist_ok=True)
    prefix = f"mixamo_{clip_id}_"
    for png in sorted(raw.glob(prefix + "*.png")):
        # mixamo_samba_front_001.png
        stem = png.stem
        rest = stem[len(prefix) :]
        parts = rest.rsplit("_", 1)
        if len(parts) != 2 or not parts[1].isdigit():
            continue
        view, num = parts
        dest = out / clip_id / view / f"frame_{num}.png"
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(png, dest)
        n += 1
    metrics = raw / "mixamo_retarget_metrics.json"
    if metrics.is_file():
        shutil.copy2(metrics, out / "mixamo_retarget_metrics.json")
    return n


def make_mp4s(out: Path, clip_id: str, fps: int) -> list[Path]:
    made: list[Path] = []
    if not FFMPEG.is_file():
        print("ffmpeg missing")
        return made
    base = out / clip_id
    if not base.is_dir():
        return made
    for view_dir in sorted(base.iterdir()):
        if not view_dir.is_dir():
            continue
        frames = sorted(view_dir.glob("frame_*.png"))
        if len(frames) < 4:
            continue
        mp4 = base / f"{view_dir.name}.mp4"
        cmd = [
            str(FFMPEG), "-y",
            "-framerate", str(fps),
            "-i", str(view_dir / "frame_%03d.png"),
            "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-crf", "18", "-movflags", "+faststart",
            str(mp4),
        ]
        r = subprocess.run(cmd, cwd=str(ROOT), capture_output=True)
        print(f"ffmpeg {clip_id}/{view_dir.name}.mp4 rc={r.returncode} n={len(frames)}")
        if r.returncode == 0:
            made.append(mp4)
    return made


def write_report(out: Path, metrics: dict, made: list[Path]) -> None:
    lines = [
        "# Mixamo → VRM retarget capture",
        "",
        f"- ok: `{metrics.get('ok')}`",
        f"- clip: `{metrics.get('clipId')}`",
        f"- duration: `{metrics.get('duration')}` s",
        f"- tracks: `{metrics.get('trackCount')}`",
        f"- coreCoverage: `{metrics.get('coreCoverage')}`",
        f"- hipsScale: `{metrics.get('hipsScale')}`",
        f"- frames: `{metrics.get('frames')}`",
        "",
        "## Notes",
        "",
    ]
    for n in metrics.get("notes") or []:
        lines.append(f"- {n}")
    lines += ["", "## Mapped bones", ""]
    for b in metrics.get("mappedBones") or []:
        lines.append(f"- `{b}`")
    lines += ["", "## Videos", ""]
    for p in made:
        try:
            rel = p.resolve().relative_to(ROOT)
            lines.append(f"- `{rel.as_posix()}`")
        except Exception:
            lines.append(f"- `{p}`")
    lines += [
        "",
        "## How to judge",
        "",
        "1. Play **threeQuarterRight.mp4** first, then sideRight, front.",
        "2. Compare limb swing to Mixamo samba intent (not a still).",
        "3. If coreCoverage < 0.7 or retarget fails, check bone map / FBX path.",
        "",
        "## Re-run",
        "",
        "```bash",
        "python runs/mixamo_retarget_run.py --port 8099 --clip samba --seconds 2.5",
        "```",
        "",
    ]
    (out / "MIXAMO_RETARGET_REPORT.md").write_text("\n".join(lines), encoding="utf-8")


def discover_present_clips() -> list[str]:
    """Clip ids with FBX present on disk (via mixamo_fetch_clips EXPECTED)."""
    try:
        from mixamo_fetch_clips import EXPECTED, find_clip_file  # type: ignore
    except Exception:
        EXPECTED = {"samba": ["SambaDancing.fbx"], "mixamoChar": ["mixamo_character.fbx"]}
        def find_clip_file(cid: str):
            anim = ROOT / "static" / "animations"
            for n in EXPECTED.get(cid, []):
                p = anim / n
                if p.is_file():
                    return p
            return None
    out = []
    for cid in EXPECTED:
        if find_clip_file(cid):
            out.append(cid)
    return out


def run_one(port: int, clip: str, fps: int, seconds: float, timeout: int, views: str) -> dict:
    if RAW.is_dir():
        for p in RAW.glob("mixamo_*"):
            p.unlink(missing_ok=True)
        (RAW / "mixamo_retarget_metrics.json").unlink(missing_ok=True)
        (RAW / "_done.png").unlink(missing_ok=True)

    q = (
        f"http://127.0.0.1:{port}/static/mixamo_retarget_capture.html"
        f"?lab=1&auto=1&clip={clip}&fps={fps}&seconds={seconds}"
        f"&views={views}"
    )
    cmd = [
        str(CHROME),
        f"--user-data-dir={PROFILE}",
        "--disable-gpu",
        "--window-size=900,1000",
        q,
    ]
    print("launch", q)
    proc = subprocess.Popen(cmd, cwd=str(ROOT))
    t0 = time.time()
    done = RAW / "_done.png"
    while time.time() - t0 < timeout:
        if done.is_file():
            print("DONE marker", clip)
            break
        time.sleep(0.5)
    else:
        print("timeout waiting _done.png for", clip)
    try:
        proc.kill()
    except Exception:
        pass
    kill_chrome()

    n = organise(RAW, OUT, clip)
    print("organised", n, "frames for", clip)
    made = make_mp4s(OUT, clip, fps)

    metrics_path = OUT / "mixamo_retarget_metrics.json"
    metrics = {}
    if metrics_path.is_file():
        metrics = json.loads(metrics_path.read_text(encoding="utf-8"))
        # also keep per-clip metrics
        shutil.copy2(metrics_path, OUT / clip / "metrics.json") if (OUT / clip).is_dir() else None
    write_report(OUT, metrics, made)
    # rename report per clip
    rep = OUT / "MIXAMO_RETARGET_REPORT.md"
    if rep.is_file() and (OUT / clip).is_dir():
        shutil.copy2(rep, OUT / clip / "REPORT.md")
    return {"clip": clip, "frames": n, "ok": bool(metrics.get("ok")), "metrics": metrics}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8099)
    ap.add_argument("--clip", default="samba", help="clip id or comma list")
    ap.add_argument("--all", action="store_true", help="all present FBX clips")
    ap.add_argument("--fps", type=int, default=12)
    ap.add_argument("--seconds", type=float, default=2.5)
    ap.add_argument("--timeout", type=int, default=180)
    ap.add_argument("--views", default="front,threeQuarterRight,sideRight,top")
    args = ap.parse_args()

    if not ensure_vessel(args.port):
        return 1
    try:
        clear_chrome_cache()
    except Exception:
        pass
    kill_chrome()

    if not CHROME.is_file():
        print("Chrome missing")
        return 1

    if args.all:
        clips = discover_present_clips()
    else:
        clips = [c.strip() for c in args.clip.split(",") if c.strip()]

    if not clips:
        print("no clips — run: python runs/mixamo_fetch_clips.py --download-public")
        print("and drop Mixamo FBX into static/animations/ (see README)")
        return 1

    print("clips:", clips)
    results = []
    for clip in clips:
        print("===", clip)
        results.append(
            run_one(args.port, clip, args.fps, args.seconds, args.timeout, args.views)
        )

    summary = OUT / "MULTI_CLIP_SUMMARY.json"
    summary.write_text(json.dumps(results, indent=2, default=str), encoding="utf-8")
    print("SUMMARY", summary)
    # seed recipes from whatever we captured
    try:
        subprocess.call([sys.executable, str(ROOT / "runs" / "mixamo_seed_recipes.py")], cwd=str(ROOT))
    except Exception as e:
        print("seed skip", e)

    ok_n = sum(1 for r in results if r.get("ok"))
    print(f"ok {ok_n}/{len(results)}")
    return 0 if ok_n else 2


if __name__ == "__main__":
    raise SystemExit(main())
