#!/usr/bin/env python3
"""Multi-round animation training loop: ML calibrate → 3D probe → score → repeat.

Trains social arm gestures against multi-objective fitness, then runs full
pose+gait fine-detail probe for visual comparison to reference criteria.

Usage:
  python runs/anim_train_loop.py --rounds 3 --gens 12 --pop 10
  python runs/anim_train_loop.py --rounds 2 --poses handsHips,wave,point,fistBump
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
OUT = ROOT / "runs" / "anim_train"
ML_OUT = ROOT / "runs" / "arm_video" / "ml"
PROBE_OUT = ROOT / "runs" / "anim_probe"
sys.path.insert(0, str(ROOT / "runs"))


def run(cmd: list[str], timeout: int | None = None) -> int:
    print("RUN", " ".join(cmd))
    return subprocess.call(cmd, cwd=str(ROOT), timeout=timeout)


def load_json(path: Path) -> dict:
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def score_round(round_id: int, poses: list[str]) -> dict:
    """Aggregate ML fitness + gate metrics for this round."""
    row = {"round": round_id, "poses": {}, "ts": time.strftime("%Y-%m-%dT%H:%M:%S")}
    for pose in poses:
        p = ML_OUT / f"ml_calibrate_result_{pose}.json"
        if not p.is_file():
            p = ML_OUT / "ml_calibrate_result.json"
        data = load_json(p)
        if data.get("pose") and data.get("pose") != pose and p.name == "ml_calibrate_result.json":
            # may be last pose only
            pass
        row["poses"][pose] = {
            "fitness": data.get("bestFitness"),
            "objectives": data.get("bestObjectives"),
            "metrics": data.get("bestMetrics"),
        }
        # copy best detail shots into train folder
        dest = OUT / f"round{round_id}" / pose
        dest.mkdir(parents=True, exist_ok=True)
        for view in (
            "front", "sideRight", "top",
            "closeRightHand", "closeElbow", "closeShoulder",
        ):
            src = ML_OUT / f"ml_{pose}_best_{view}.png"
            if src.is_file():
                shutil.copy2(src, dest / f"{view}.png")
    # gate report if present
    gate = ROOT / "runs" / "ARM_GATE_REPORT.md"
    if gate.is_file():
        shutil.copy2(gate, OUT / f"round{round_id}" / "ARM_GATE_REPORT.md")
    return row


def write_progress(history: list[dict]) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "TRAIN_HISTORY.json").write_text(json.dumps(history, indent=2), encoding="utf-8")
    lines = [
        "# Animation train loop history",
        "",
        "Compare each round’s `closeRightHand` / `top` / `sideRight` to",
        "`runs/ANIMATION_GESTURE_REFERENCES.md` (small details).",
        "",
    ]
    for h in history:
        lines.append(f"## Round {h['round']} — {h['ts']}")
        for pose, info in (h.get("poses") or {}).items():
            fit = info.get("fitness")
            obj = info.get("objectives")
            m = info.get("metrics") or {}
            rh = m.get("rightHand") or {}
            ang = m.get("elbowAngleDeg")
            lines.append(
                f"- **{pose}**: fitness=`{fit}` ∠=`{ang}` "
                f"handY=`{rh.get('y')}` |x|=`{abs(rh.get('x') or 0):.3f}` "
                f"obj=`{json.dumps(obj)}`"
            )
            lines.append(f"  - frames: `runs/anim_train/round{h['round']}/{pose}/`")
        lines.append("")
    (OUT / "TRAIN_HISTORY.md").write_text("\n".join(lines), encoding="utf-8")
    print("wrote", OUT / "TRAIN_HISTORY.md")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rounds", type=int, default=3)
    ap.add_argument("--gens", type=int, default=12)
    ap.add_argument("--pop", type=int, default=10)
    ap.add_argument(
        "--poses",
        default="handsHips,wave,point,fistBump",
        help="comma list for ML training",
    )
    ap.add_argument("--skip-full-probe", action="store_true")
    ap.add_argument("--timeout-ml", type=int, default=240)
    args = ap.parse_args()
    poses = [p.strip() for p in args.poses.split(",") if p.strip()]
    OUT.mkdir(parents=True, exist_ok=True)
    history: list[dict] = []

    for r in range(1, args.rounds + 1):
        print("=" * 70)
        print(f"TRAIN ROUND {r}/{args.rounds} poses={poses}")
        # 1) Multi-objective ML calibrate each pose (sequential in one process)
        pose_arg = ",".join(poses)
        rc = run(
            [
                sys.executable,
                str(ROOT / "runs" / "arm_ml_calibrate.py"),
                "--pose",
                pose_arg,
                "--gens",
                str(args.gens + r),  # slightly longer each round
                "--pop",
                str(args.pop),
                "--timeout",
                str(args.timeout_ml * max(1, len(poses))),
                # gate inside ml calibrator on last pose set
            ]
        )
        print("ml round rc", rc)
        # 2) 3D probe social set for visual detail
        run(
            [
                sys.executable,
                str(ROOT / "runs" / "arm_gate.py"),
                "--only",
                ",".join(poses + ["highFive"] if "highFive" not in poses else poses),
                "--probe3d",
                "--timeout",
                "220",
            ]
        )
        row = score_round(r, poses)
        history.append(row)
        write_progress(history)

    if not args.skip_full_probe:
        print("=" * 70)
        print("FULL ANIMATION PROBE (all poses + gait)")
        run(
            [
                sys.executable,
                str(ROOT / "runs" / "anim_probe_run.py"),
                "--mode",
                "all",
                "--timeout",
                "500",
            ]
        )
        if (PROBE_OUT / "anim_probe_metrics.json").is_file():
            shutil.copy2(
                PROBE_OUT / "anim_probe_metrics.json",
                OUT / "final_anim_probe_metrics.json",
            )

    print("DONE training →", OUT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
