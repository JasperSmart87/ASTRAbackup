#!/usr/bin/env python3
"""Parse CMU .amc motion capture (MoCap suit data) into training targets.

CMU Graphics Lab format: degrees, joint channels per frame.
We extract right-arm features for gesture training:

  rhumerus  → 3 DOF (rx, ry, rz) — upper arm
  rradius   → 1 DOF — elbow flex
  rwrist    → 1 DOF — wrist
  rhand     → 2 DOF

Outputs runs/anim_video/refs/mocap_targets.json for mocap_train / ML lab.

Usage:
  python runs/mocap_amc.py
  python runs/mocap_amc.py --amc runs/anim_video/refs/cmu_wave_13_26.amc
"""
from __future__ import annotations

import argparse
import json
import math
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REFS = ROOT / "runs" / "anim_video" / "refs"
OUT = REFS / "mocap_targets.json"

# Gesture → preferred AMC files (already fetched)
POSE_AMC = {
    "walk": ["cmu_walk_02_01.amc", "cmu_walk_07_01.amc", "walk_side_ref_cmu.amc"],
    "highFive": [
        "cmu_highfive_20_11.amc",
        "cmu_highfive_21_11.amc",
        "highfive_ref_cmu.amc",
    ],
    "wave": ["cmu_wave_13_26.amc", "cmu_wave_13_27.amc", "cmu_wave_13_28.amc"],
    "point": ["cmu_point_05_12.amc", "cmu_point_13_27.amc"],
    "fistBump": [
        "cmu_punch_like_fist_02_05.amc",
        "cmu_punch_like_fist_56_03.amc",
        "cmu_punch_like_fist_56_04.amc",
    ],
}


def parse_amc(path: Path) -> list[dict[str, list[float]]]:
    """Return list of frames: joint name → channel values (degrees)."""
    text = path.read_text(encoding="utf-8", errors="replace")
    frames: list[dict[str, list[float]]] = []
    cur: dict[str, list[float]] | None = None
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or line.startswith(":"):
            continue
        if re.match(r"^\d+$", line):
            if cur is not None:
                frames.append(cur)
            cur = {}
            continue
        if cur is None:
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        name = parts[0]
        try:
            vals = [float(x) for x in parts[1:]]
        except ValueError:
            continue
        cur[name] = vals
    if cur is not None:
        frames.append(cur)
    return frames


def arm_features(frame: dict[str, list[float]]) -> dict:
    """Scalar features from one frame (right arm). Degrees → approx metrics."""
    hum = frame.get("rhumerus") or [0, 0, 0]
    rad = frame.get("rradius") or [0]
    wrist = frame.get("rwrist") or [0]
    hand = frame.get("rhand") or [0, 0]
    # CMU rhumerus: roughly (rx, ry, rz). |rz| often large when arm out.
    # Elbow flex ≈ rradius[0] (0 straight-ish, larger = more flexed for many subjects).
    elev = abs(hum[0]) if len(hum) > 0 else 0.0  # crude elevation proxy deg
    abduce = abs(hum[2]) if len(hum) > 2 else abs(hum[1] if len(hum) > 1 else 0.0)
    elbow_deg = abs(rad[0]) if rad else 0.0
    wrist_deg = abs(wrist[0]) if wrist else 0.0
    # Combined "raise score" for picking peak highFive / wave frames
    raise_score = elev * 0.45 + abduce * 0.55
    return {
        "hum": hum,
        "elbowDeg": elbow_deg,
        "wristDeg": wrist_deg,
        "hand": hand,
        "raiseScore": raise_score,
        "abduce": abduce,
        "elev": elev,
    }


def pick_key_frame(frames: list[dict], mode: str) -> tuple[int, dict]:
    feats = [arm_features(f) for f in frames]
    if not feats:
        return 0, {}
    if mode in ("highFive", "wave"):
        i = max(range(len(feats)), key=lambda k: feats[k]["raiseScore"])
    elif mode == "fistBump":
        # prefer mid elevation + elbow flexed ~45–90°
        def score(k: int) -> float:
            f = feats[k]
            el = f["elbowDeg"]
            elbow_ok = 1.0 - abs(el - 55.0) / 90.0
            return f["raiseScore"] * 0.4 + max(0.0, elbow_ok) * 40.0

        i = max(range(len(feats)), key=score)
    elif mode == "point":
        # forward reach: moderate raise, lower elbow flex
        def score(k: int) -> float:
            f = feats[k]
            return f["raiseScore"] * 0.5 - abs(f["elbowDeg"] - 25.0) * 0.2

        i = max(range(len(feats)), key=score)
    else:
        i = len(feats) // 2
    return i, feats[i]


def features_to_ml_targets(pose: str, feat: dict) -> dict:
    """
    Map mocap arm features → ML TARGET-like bands used by arm_ml_lab / gate.

    These are *soft* bands from real suit data, not exact bone degrees on Astra's rig.
    """
    elev = float(feat.get("elev") or 0)
    abduce = float(feat.get("abduce") or 0)
    elbow = float(feat.get("elbowDeg") or 0)
    raise_s = float(feat.get("raiseScore") or 0)

    # Map raise score → handY band (rough stature ~1.58 m, idle hand ~0.93)
    # high raise → handY 1.3–1.45; mid → 1.1–1.25
    if pose == "highFive":
        hand_y = [1.28, 1.42]
        elbow_band = [10, 45]  # nearly straight
        palm_y_min = -0.5  # open overhead — not palm-up fist
    elif pose == "wave":
        hand_y = [1.20, 1.40]
        elbow_band = [50, 120]
        palm_y_min = -0.2
    elif pose == "fistBump":
        hand_y = [1.08, 1.28]
        # mocap punch elbow often ~40–70° flex in CMU; gate wants ~75–105 for Rig
        elbow_band = [70, 110]
        palm_y_min = 0.25  # suit intent: palm up for fist bump
    elif pose == "point":
        hand_y = [1.05, 1.25]
        elbow_band = [15, 55]
        palm_y_min = -0.3
    else:
        hand_y = [0.95, 1.15]
        elbow_band = [60, 120]
        palm_y_min = -0.5

    # Scale handY slightly with raise score when available
    if raise_s > 80 and pose in ("highFive", "wave"):
        hand_y = [hand_y[0] + 0.02, hand_y[1] + 0.03]

    return {
        "source": "cmu_amc",
        "pose": pose,
        "mocap": {
            "elevDeg": round(elev, 2),
            "abduceDeg": round(abduce, 2),
            "elbowDeg": round(elbow, 2),
            "raiseScore": round(raise_s, 2),
            "wristDeg": round(float(feat.get("wristDeg") or 0), 2),
        },
        "ml": {
            "handY": hand_y,
            "elbowAngleDeg": elbow_band,
            "palmYMin": palm_y_min,
            "armMaxMin": 0.22 if pose != "handsHips" else 0.12,
        },
    }


def build_targets() -> dict:
    out: dict = {"updated": __import__("time").strftime("%Y-%m-%dT%H:%M:%S"), "poses": {}}
    for pose, files in POSE_AMC.items():
        best = None
        best_path = None
        best_i = 0
        for fn in files:
            p = REFS / fn
            if not p.is_file():
                continue
            frames = parse_amc(p)
            if len(frames) < 5:
                continue
            i, feat = pick_key_frame(frames, pose)
            if best is None or feat.get("raiseScore", 0) >= best.get("raiseScore", 0) - 1e-6:
                # for fist prefer better elbow score already baked into pick
                best = feat
                best_path = fn
                best_i = i
        if best is None:
            out["poses"][pose] = {"ok": False, "error": "no amc files"}
            continue
        tgt = features_to_ml_targets(pose, best)
        tgt["ok"] = True
        tgt["amc"] = best_path
        tgt["frameIndex"] = best_i
        tgt["nFrames"] = None
        p = REFS / (best_path or "")
        if p.is_file():
            tgt["nFrames"] = len(parse_amc(p))
        out["poses"][pose] = tgt
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--amc", type=str, default="", help="single AMC to dump")
    ap.add_argument("--pose", type=str, default="wave")
    args = ap.parse_args()
    if args.amc:
        frames = parse_amc(Path(args.amc))
        i, feat = pick_key_frame(frames, args.pose)
        print(json.dumps({"n": len(frames), "i": i, "feat": {
            k: v for k, v in feat.items() if k != "hum"
        }, "hum": feat.get("hum")}, indent=2))
        return 0
    data = build_targets()
    OUT.write_text(json.dumps(data, indent=2), encoding="utf-8")
    print("wrote", OUT)
    for pose, info in data["poses"].items():
        if not info.get("ok"):
            print(f"  {pose}: FAIL {info.get('error')}")
            continue
        m = info["mocap"]
        print(
            f"  {pose}: {info['amc']} frame={info['frameIndex']} "
            f"raise={m['raiseScore']} elbow={m['elbowDeg']}° "
            f"→ handY={info['ml']['handY']} palmYMin={info['ml']['palmYMin']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
