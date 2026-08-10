#!/usr/bin/env python3
"""Master automation: internet refs → vessel video → pairing → optional ML train → gate.

Usage:
  python runs/anim_pipeline.py
  python runs/anim_pipeline.py --skip-train
  python runs/anim_pipeline.py --pexels   # needs PEXELS_API_KEY
  python runs/anim_pipeline.py --rounds 2 --poses handsHips,wave,point,fistBump
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "runs" / "anim_pipeline_runs"


def run(cmd: list[str]) -> int:
    print("\n>>>", " ".join(cmd), flush=True)
    return subprocess.call(cmd, cwd=str(ROOT))


def main() -> int:
    ap = argparse.ArgumentParser(description="Automate ref fetch + video + train + gate")
    ap.add_argument("--skip-fetch", action="store_true")
    ap.add_argument("--skip-video", action="store_true")
    ap.add_argument("--skip-train", action="store_true")
    ap.add_argument("--skip-full-probe", action="store_true", default=True)
    ap.add_argument("--pexels", action="store_true", help="force Pexels fetch (API key or scrape)")
    ap.add_argument("--rounds", type=int, default=1)
    ap.add_argument(
        "--train-first",
        action="store_true",
        help="run ML train before vessel video (default: video then train)",
    )
    ap.add_argument("--gens", type=int, default=10)
    ap.add_argument("--pop", type=int, default=10)
    ap.add_argument(
        "--poses",
        default="handsHips,wave,point,fistBump",
    )
    ap.add_argument(
        "--video-only",
        default="highFive,fistBump,wave,point,handsHips,walk",
    )
    args = ap.parse_args()

    OUT.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    log_path = OUT / f"pipeline_{stamp}.log"
    codes: dict[str, int] = {}

    def step(name: str, cmd: list[str]) -> None:
        rc = run(cmd)
        codes[name] = rc
        with log_path.open("a", encoding="utf-8") as f:
            f.write(f"{name}\trc={rc}\t{' '.join(cmd)}\n")
        print(f"<<< {name} rc={rc}")

    if not args.skip_fetch:
        cmd = [
            sys.executable,
            str(ROOT / "runs" / "anim_video" / "refs" / "fetch_internet_refs.py"),
            "--all",  # CMU + Endless (yt-dlp) + Pexels attempts
        ]
        if args.pexels:
            cmd.append("--pexels")
        step("fetch_internet_refs", cmd)

    if not args.skip_video:
        step(
            "anim_video_run",
            [
                sys.executable,
                str(ROOT / "runs" / "anim_video_run.py"),
                "--only",
                args.video_only,
                "--fps",
                "15",
                "--seconds",
                "2.0",
                "--views",
                "front,threeQuarterRight,sideRight,top,closeRightHand,closeElbow",
                "--timeout",
                "420",
            ],
        )

    step("ref_pair_report", [sys.executable, str(ROOT / "runs" / "ref_pair_report.py")])

    if not args.skip_train:
        train = [
            sys.executable,
            str(ROOT / "runs" / "anim_train_loop.py"),
            "--rounds",
            str(args.rounds),
            "--gens",
            str(args.gens),
            "--pop",
            str(args.pop),
            "--poses",
            args.poses,
            "--timeout-ml",
            "200",
        ]
        if args.skip_full_probe:
            train.append("--skip-full-probe")
        step("anim_train_loop", train)

    step(
        "arm_gate_probe3d",
        [
            sys.executable,
            str(ROOT / "runs" / "arm_gate.py"),
            "--only",
            "highFive,fistBump,wave,point,handsHips",
            "--probe3d",
            "--timeout",
            "220",
        ],
    )

    # final pairing after train
    step("ref_pair_report_final", [sys.executable, str(ROOT / "runs" / "ref_pair_report.py")])

    print("\n=== PIPELINE SUMMARY ===")
    for k, v in codes.items():
        print(f"  {k}: {v}")
    print("log", log_path)
    print("pairing", ROOT / "runs" / "anim_video" / "REF_PAIRING.md")
    print("refs", ROOT / "runs" / "anim_video" / "refs" / "INTERNET_LIBRARIES.md")
    # fail if fetch or gate hard-failed
    if codes.get("fetch_internet_refs", 0) not in (0,):
        return 1
    if codes.get("arm_gate_probe3d", 0) not in (0, 2):
        return codes.get("arm_gate_probe3d", 1)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
