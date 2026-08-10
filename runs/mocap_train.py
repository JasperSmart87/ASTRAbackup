#!/usr/bin/env python3
"""Train social arm poses using CMU MoCap suit targets + orientation gate.

Pipeline:
  1) Parse CMU .amc → mocap_targets.json
  2) ML calibrate poses with orient-aware fitness (browser lab)
  3) Arm gate with palmY / 3/4 views

Usage:
  python runs/mocap_train.py
  python runs/mocap_train.py --poses fistBump,wave,point --gens 14 --pop 12
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REFS = ROOT / "runs" / "anim_video" / "refs"
TARGETS = REFS / "mocap_targets.json"


def run(cmd: list[str], timeout: int | None = None) -> int:
    print("RUN", " ".join(cmd), flush=True)
    return subprocess.call(cmd, cwd=str(ROOT), timeout=timeout)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--poses",
        default="fistBump,wave,point,highFive",
        help="comma list (handsHips has no CMU suit clip)",
    )
    ap.add_argument("--gens", type=int, default=14)
    ap.add_argument("--pop", type=int, default=12)
    ap.add_argument("--skip-ml", action="store_true")
    ap.add_argument("--skip-gate", action="store_true")
    args = ap.parse_args()
    poses = [p.strip() for p in args.poses.split(",") if p.strip()]

    # 1) Build mocap targets from suit AMC
    rc = run([sys.executable, str(ROOT / "runs" / "mocap_amc.py")])
    if rc != 0:
        return rc
    if TARGETS.is_file():
        data = json.loads(TARGETS.read_text(encoding="utf-8"))
        print("MOCAP TARGETS")
        for p in poses:
            info = (data.get("poses") or {}).get(p) or {}
            print(f"  {p}: {json.dumps(info.get('ml') or info.get('error'))}")

    # 2) ML train (lab uses orient; targets inform defaults in skill/gate)
    if not args.skip_ml:
        # train fists first — palm-up is the critical suit-aligned fix
        ordered = [p for p in ("fistBump", "wave", "point", "highFive") if p in poses]
        ordered += [p for p in poses if p not in ordered]
        rc = run(
            [
                sys.executable,
                str(ROOT / "runs" / "arm_ml_calibrate.py"),
                "--pose",
                ",".join(ordered),
                "--gens",
                str(args.gens),
                "--pop",
                str(args.pop),
                "--timeout",
                str(220 * max(1, len(ordered))),
                "--skip-gate",
            ],
            timeout=3600,
        )
        print("ml rc", rc)

    # 3) Gate with orientation + 3/4 views
    if not args.skip_gate:
        gate_poses = ",".join(poses + (["handsHips"] if "handsHips" not in poses else []))
        # keep social set consistent
        if "handsHips" not in gate_poses:
            gate_poses = gate_poses + ",handsHips"
        rc = run(
            [
                sys.executable,
                str(ROOT / "runs" / "arm_gate.py"),
                "--only",
                gate_poses,
                "--probe3d",
                "--timeout",
                "300",
            ],
            timeout=500,
        )
        print("gate rc", rc)
        print("targets", TARGETS)
        print("report", ROOT / "runs" / "ARM_GATE_REPORT.md")
        return rc

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
