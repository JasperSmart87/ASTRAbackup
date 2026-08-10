#!/usr/bin/env python3
"""Capture continuous multi-view animation VIDEO packs (not sparse stills).

Fidelity for animation is motion: wave flutter, walk rollover, gesture settle.
This runner:
  1) Opens static/anim_video_capture.html (many frames @ fps)
  2) Organises into runs/anim_video/<id>/<view>/frame_###.png
  3) Builds mp4 at true capture fps with ffmpeg
  4) Writes INDEX.md for comparison against video references

Usage:
  python runs/anim_video_run.py --only highFive,fistBump,wave,point,handsHips,walk
  python runs/anim_video_run.py --fps 15 --seconds 2.5 --timeout 400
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
OUT = ROOT / "runs" / "anim_video"
CHROME = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
FFMPEG = Path(r"C:\ffmpeg\bin\ffmpeg.exe")
PROFILE = ROOT / "runs" / "arm_chrome_profile"

sys.path.insert(0, str(ROOT / "runs"))
from arm_gate import ensure_vessel, kill_chrome, clear_chrome_cache  # type: ignore


def organise(raw: Path, out: Path) -> int:
    """vid_<clip>_<view>_###.png → out/<clip>/<view>/frame_###.png"""
    n = 0
    out.mkdir(parents=True, exist_ok=True)
    for png in sorted(raw.glob("vid_*.png")):
        # vid_wave_front_001.png  OR vid_wave_closeRightHand_001.png
        stem = png.stem  # no .png
        if not stem.startswith("vid_"):
            continue
        rest = stem[4:]  # wave_front_001
        # last token is frame number
        parts = rest.rsplit("_", 1)
        if len(parts) != 2 or not parts[1].isdigit():
            continue
        body, num = parts
        # body = wave_front or wave_closeRightHand
        # split clipId from view: view may contain no underscores from known set
        known_views = (
            "front", "sideRight", "side", "back", "top", "topClose",
            "closeRightHand", "closeLeftHand", "closeElbow", "closeShoulder",
            "closeFeet", "closeHips", "closeHand", "threeQuarter", "threeQuarterRight",
        )
        clip, view = None, None
        for v in sorted(known_views, key=len, reverse=True):
            if body.endswith("_" + v):
                clip = body[: -(len(v) + 1)]
                view = v
                break
        if not clip:
            # fallback: first segment clip, rest view
            bits = body.split("_", 1)
            if len(bits) != 2:
                continue
            clip, view = bits
        dest = out / clip / view / f"frame_{num}.png"
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(png, dest)
        n += 1
    return n


def make_mp4s(out: Path, fps: int) -> list[Path]:
    made: list[Path] = []
    if not FFMPEG.is_file():
        print("ffmpeg missing — frames only")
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
            # pad to 3 digits in pattern
            cmd = [
                str(FFMPEG), "-y",
                "-framerate", str(fps),
                "-i", str(view_dir / "frame_%03d.png"),
                "-c:v", "libx264", "-pix_fmt", "yuv420p",
                "-crf", "18",
                "-movflags", "+faststart",
                str(mp4),
            ]
            r = subprocess.run(cmd, cwd=str(ROOT), capture_output=True)
            print(f"ffmpeg {clip_dir.name}/{view_dir.name}.mp4 rc={r.returncode} n={len(frames)}")
            if r.returncode == 0:
                made.append(mp4)
    return made


def write_index(out: Path, manifest: dict, made: list[Path]) -> None:
    lines = [
        "# Animation video pack",
        "",
        f"- fps: `{manifest.get('fps')}`",
        f"- seconds/clip: `{manifest.get('seconds')}`",
        f"- frames/view: `{manifest.get('nFrames')}`",
        f"- finished: `{manifest.get('finished')}`",
        "",
        "## How to judge (video, not stills)",
        "",
        "1. Play each mp4 at 1× speed, then 0.25×.",
        "2. Compare motion to **video references** in `runs/VIDEO_ANIMATION_REFERENCES.md`.",
        "3. Check small details: finger curl over time, elbow hinge, foot plant, wave flutter.",
        "4. Top view: lateral plan; closeRightHand: digit fidelity.",
        "",
        "## Clips",
        "",
    ]
    by_clip: dict[str, list[str]] = {}
    for p in made:
        by_clip.setdefault(p.parent.name, []).append(p.name)
    for clip, files in sorted(by_clip.items()):
        lines.append(f"### {clip}")
        for f in sorted(files):
            lines.append(f"- `{out.as_posix()}/{clip}/{f}`")
        lines.append("")
    (out / "INDEX.md").write_text("\n".join(lines), encoding="utf-8")
    print("INDEX", out / "INDEX.md")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8099)
    ap.add_argument(
        "--only",
        default="highFive,fistBump,wave,point,handsHips,walk",
    )
    ap.add_argument("--fps", type=int, default=15)
    ap.add_argument("--seconds", type=float, default=2.2)
    ap.add_argument(
        "--views",
        default="front,sideRight,top,closeRightHand,closeElbow",
    )
    ap.add_argument("--timeout", type=int, default=400)
    args = ap.parse_args()

    if not ensure_vessel(args.port):
        return 1

    RAW.mkdir(parents=True, exist_ok=True)
    for p in RAW.glob("vid_*.png"):
        try:
            p.unlink()
        except OSError:
            pass
    for p in ("_done.png", "video_manifest.json"):
        try:
            (RAW / p).unlink()
        except OSError:
            pass

    kill_chrome()
    clear_chrome_cache()
    q = (
        f"lab=1&auto=1&only={args.only}"
        f"&fps={args.fps}&seconds={args.seconds}"
        f"&views={args.views}"
    )
    url = f"http://127.0.0.1:{args.port}/static/anim_video_capture.html?{q}"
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
    # expected frames rough: clips * views * nFrames (walk skips some views)
    n_frames = int(round(args.seconds * args.fps))
    n_clips = len([x for x in args.only.split(",") if x.strip()])
    n_views = len([x for x in args.views.split(",") if x.strip()])
    expect = max(30, int(n_clips * n_views * n_frames * 0.6))
    print("launch", url)
    print(f"expect ~{expect}+ pngs, timeout={args.timeout}s")
    proc = subprocess.Popen(cmd, cwd=str(ROOT))
    marker = RAW / "_done.png"
    t0 = time.time()
    last = -1
    stagnant = 0
    rc = 0
    try:
        while time.time() - t0 < args.timeout:
            pngs = list(RAW.glob("vid_*.png"))
            n = len(pngs)
            if marker.exists():
                print(f"DONE n={n} in {time.time()-t0:.1f}s")
                break
            if n == last:
                stagnant += 1
            else:
                stagnant = 0
                last = n
            if n >= expect and stagnant >= 20:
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

    # clean previous pack for these clips — never delete refs/ or _* archives
    keep = {"refs", "refs".lower()}
    if OUT.exists():
        for child in OUT.iterdir():
            if not child.is_dir():
                continue
            if child.name.startswith("_") or child.name in keep or child.name == "refs":
                continue
            # only wipe clip folders we are re-capturing
            only_names = {x.strip() for x in args.only.split(",") if x.strip()}
            if only_names and child.name not in only_names:
                continue
            shutil.rmtree(child, ignore_errors=True)
            print("cleared clip", child.name)
    moved = organise(RAW, OUT)
    print(f"organised {moved} frames → {OUT}")
    manifest = {}
    mpath = RAW / "video_manifest.json"
    if mpath.is_file():
        shutil.copy2(mpath, OUT / "video_manifest.json")
        manifest = json.loads(mpath.read_text(encoding="utf-8"))
    fps = int(manifest.get("fps") or args.fps)
    made = make_mp4s(OUT, fps)
    write_index(OUT, manifest or {"fps": fps, "seconds": args.seconds, "nFrames": n_frames}, made)
    print("EXIT", rc)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
