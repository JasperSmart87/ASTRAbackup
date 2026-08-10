#!/usr/bin/env python3
"""Sample peak frames from Mixamo retarget captures and draft arm recipe seeds.

Reads runs/mixamo_retarget/<clip>/{front,threeQuarterRight}/frame_*.png
and mixamo_retarget_metrics.json (if present) to write a seed JSON the author
can paste into GESTURE_ARM_RECIPES after visual pick.

Does NOT auto-patch live recipes (visual gate still required).

Usage:
  python runs/mixamo_seed_recipes.py
  python runs/mixamo_seed_recipes.py --clip wave,point
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MX = ROOT / "runs" / "mixamo_retarget"
OUT = MX / "recipe_seeds.json"

# Heuristic peak frame: mid clip for gestures, 30% for punches
PEAK_FRAC = {
    "wave": 0.45,
    "point": 0.55,
    "highFive": 0.5,
    "fistBump": 0.4,
    "samba": 0.35,
    "default": 0.5,
}

# Starting seeds (our working recipes) — Mixamo peaks refine after visual pick
BASE_SEEDS = {
    "wave": {
        "path": "recipe",
        "note": "From multiview gate PASS; verify against Mixamo Waving 3/4",
        "right": {
            "shoulder": {"swing": 0.4, "roll": 0.5, "twist": 0, "rollSigned": True},
            "upper": {"swing": 1.85, "roll": 0.5, "twist": -0.35, "rollSigned": True},
            "elbow": 1.6,
            "forearmTwist": 0.35,
            "wrist": {"swing": -0.25, "roll": 0.4, "twist": 0.15},
        },
        "hand": "wave",
    },
    "point": {
        "path": "recipe+aimHand:forward",
        "note": "IK-forward PASS; Mixamo Pointing can refine swing/elbow",
        "right": {
            "upper": {"swing": 1.2, "roll": 0.1, "twist": -0.35, "rollSigned": True},
            "elbow": 0.55,
            "aimHand": "forward",
            "wrist": {"swing": -0.2, "roll": 0.05, "twist": -0.1},
        },
        "hand": "point",
    },
    "highFive": {
        "path": "recipe or library high",
        "note": "Overhead swing≥3.1 elbowNoCorrection; Mixamo Standing Greeting for timing",
        "right": {
            "upper": {"swing": 3.15, "roll": -0.15, "twist": -0.08, "rollSigned": True},
            "elbow": 0.05,
            "elbowNoCorrection": True,
        },
        "hand": "open",
    },
    "fistBump": {
        "path": "recipe",
        "note": "Palm-up wrist; Mixamo Punching is proxy — do not copy full punch",
        "right": {
            "upper": {"swing": 1.38, "roll": 0.18, "twist": -0.3, "rollSigned": True},
            "elbow": 1.32,
            "forearmTwist": 0.65,
            "wrist": {"swing": -0.05, "roll": 1.15, "twist": 0.45},
        },
        "hand": "fist",
    },
}


def pick_peak(clip_dir: Path, clip_id: str) -> dict:
    views = {}
    frac = PEAK_FRAC.get(clip_id, PEAK_FRAC["default"])
    for view in ("front", "threeQuarterRight", "sideRight", "top"):
        d = clip_dir / view
        if not d.is_dir():
            continue
        frames = sorted(d.glob("frame_*.png"))
        if not frames:
            continue
        idx = min(len(frames) - 1, max(0, int(len(frames) * frac)))
        views[view] = str(frames[idx].relative_to(ROOT)).replace("\\", "/")
    return views


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--clip", default="")
    args = ap.parse_args()
    want = [c.strip() for c in args.clip.split(",") if c.strip()] if args.clip else None

    seeds = {}
    if not MX.is_dir():
        print("no mixamo_retarget dir — run mixamo_retarget_run.py first")
        return 1

    for clip_dir in sorted(MX.iterdir()):
        if not clip_dir.is_dir() or clip_dir.name.startswith("_"):
            continue
        cid = clip_dir.name
        if want and cid not in want:
            continue
        peaks = pick_peak(clip_dir, cid)
        entry = {
            "clipId": cid,
            "peakFrames": peaks,
            "recipeSeed": BASE_SEEDS.get(cid),
            "status": "has_frames" if peaks else "no_frames",
            "next": "Open threeQuarterRight peak; if better than vessel, retune GESTURE_ARM_RECIPES." + cid,
        }
        seeds[cid] = entry
        print(f"{cid}: peaks={list(peaks.keys())} seed={'yes' if entry['recipeSeed'] else 'n/a'}")

    OUT.write_text(json.dumps(seeds, indent=2), encoding="utf-8")
    print("wrote", OUT)

    # Markdown companion
    md = ["# Mixamo recipe seeds", ""]
    for cid, e in seeds.items():
        md.append(f"## {cid}")
        md.append("")
        md.append(f"- status: `{e['status']}`")
        for v, p in (e.get("peakFrames") or {}).items():
            md.append(f"- **{v} peak**: `{p}`")
        if e.get("recipeSeed"):
            md.append("")
            md.append("```json")
            md.append(json.dumps(e["recipeSeed"], indent=2))
            md.append("```")
        md.append("")
        md.append(e.get("next", ""))
        md.append("")
    (MX / "RECIPE_SEEDS.md").write_text("\n".join(md), encoding="utf-8")
    print("wrote", MX / "RECIPE_SEEDS.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
