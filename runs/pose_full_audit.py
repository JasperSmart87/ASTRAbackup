#!/usr/bin/env python3
"""Full pose audit: capture all user poses → score → report.

Usage:
  python runs/pose_full_audit.py
  python runs/pose_full_audit.py --skip-capture
  python runs/pose_full_audit.py --only celebrate,wave,fistBump
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "runs" / "arm_video" / "_raw"
OUT = ROOT / "runs" / "pose_audit"
REPORT = OUT / "POSE_FULL_AUDIT.md"
METRICS = RAW / "arm_metrics.json"

# User list (handships → handsHips, fistbump → fistBump)
USER_POSES = [
    "walk", "stroll", "sit", "lay", "sleep",
    "think", "speak", "wave", "bow", "listen", "celebrate",
    "slump", "kneel", "handsHips", "reach", "point", "shy",
    "curious", "nod", "guard", "offer", "fistBump",
]

# Heuristic visual/metric expectations (idle handY ~0.91–0.93)
RULES = {
    # Locomotion: armMax spikes mid-stride — do not hard-cap low.
    "walk": {"handY_min": 0.65, "handY_max": 1.35, "desc": "locomotion arms"},
    "stroll": {"handY_min": 0.65, "handY_max": 1.3, "desc": "slow walk arms"},
    # Sit hands can rest on thighs (y ~0.4).
    "sit": {"handY_min": 0.35, "handY_max": 1.2, "desc": "seated"},
    "lay": {"handY_max": 0.85, "desc": "supine low hands"},
    "sleep": {"handY_max": 0.9, "desc": "sleep low"},
    "think": {
        "handY_min": 1.25,
        "handY_max": 1.58,
        "armMax_min": 0.18,
        "handX_abs_max": 0.22,
        # Hand-to-head distance (IK chin): real-world think ~ hand at chin
        "handHeadDist_max": 0.22,
        "desc": "hand near chin (IK-to-chin)",
    },
    "speak": {"armMax_min": 0.08, "desc": "light gesture"},
    "wave": {"handY_min": 1.15, "armMax_min": 0.22, "desc": "raised open hand"},
    "bow": {"handY_max": 1.2, "desc": "forward fold"},
    "listen": {"armMax_min": 0.05, "desc": "lean/attend"},
    "celebrate": {"handY_min": 1.48, "armMax_min": 0.40, "desc": "both arms up"},
    "slump": {"handY_max": 1.1, "desc": "heavy hang"},
    "kneel": {"handY_max": 1.25, "desc": "kneel"},
    "handsHips": {"handY_min": 0.90, "handY_max": 1.18, "handX_abs_min": 0.16, "desc": "akimbo"},
    # Forward on this rig is +swing/+Z; world z sign varies with root yaw.
    # Use armMax + handY, not world-z (was false FAIL when z negative).
    "reach": {
        "handY_min": 0.95, "handY_max": 1.5, "armMax_min": 0.20,
        "handZ_min": 0.15, "handX_abs_max": 0.35,
        "desc": "reach forward (3/4 not side-T)",
    },
    "point": {
        "handY_min": 0.95, "handY_max": 1.5, "armMax_min": 0.20,
        "handZ_min": 0.15, "handX_abs_max": 0.35,
        "desc": "point forward (3/4 not side-T)",
    },
    # sepX = |leftHand.x − rightHand.x| — dual-open shrug fails high sepX
    "shy": {
        "armMax_min": 0.15,
        "sepX_max": 0.22,
        "handY_min": 1.1,
        "handY_max": 1.45,
        "desc": "hands together bashful (sepX)",
    },
    "curious": {"armMax_min": 0.02, "desc": "head tilt"},
    # Nod is head-only; armMax is residual vs idle bones (not a fail gate).
    "nod": {"handY_min": 0.7, "handY_max": 1.2, "desc": "head nod"},
    "guard": {
        "armMax_min": 0.18,
        "sepX_max": 0.30,
        "handY_min": 1.1,
        "handY_max": 1.45,
        "desc": "guard fists mid (sepX)",
    },
    "offer": {"handY_min": 0.9, "armMax_min": 0.15, "desc": "open palms"},
    "fistBump": {
        "handY_min": 1.0, "handY_max": 1.35, "armMax_min": 0.20,
        "palmY_min": 0.20, "idx_abs_z_min": 0.7, "desc": "fist mid palm-up",
    },
    "highFive": {"handY_min": 1.45, "armMax_min": 0.35, "desc": "overhead"},
    "rest": {"armMax_max": 0.10, "desc": "hang"},
    "idle": {"armMax_max": 0.12, "desc": "idle"},
}


def run(cmd: list[str], timeout: int | None = None) -> int:
    print("RUN", " ".join(cmd), flush=True)
    return subprocess.call(cmd, cwd=str(ROOT), timeout=timeout)


def score_pose(g: dict) -> list[dict]:
    pose = g.get("pose") or ""
    rules = RULES.get(pose, {"desc": "no rule"})
    rh = g.get("rightHand") or {}
    lh = g.get("leftHand") or {}
    y = rh.get("y")
    x = rh.get("x")
    z = rh.get("z")
    arm = g.get("armMax")
    palm_y = g.get("palmY")
    if palm_y is None and isinstance(g.get("rightOrient"), dict):
        palm_y = g["rightOrient"].get("palmY")
    idx = g.get("rightIdx") or {}
    idx_z = abs(idx.get("z") or 0)
    sep_x = None
    if rh.get("x") is not None and lh.get("x") is not None:
        sep_x = abs(float(rh["x"]) - float(lh["x"]))
    out = []

    def add(check, ok, detail):
        out.append({"check": check, "ok": ok, "detail": detail})

    if "handY_min" in rules and y is not None:
        add("handY_min", y >= rules["handY_min"], f"y={y} >= {rules['handY_min']}")
    if "handY_max" in rules and y is not None:
        add("handY_max", y <= rules["handY_max"], f"y={y} <= {rules['handY_max']}")
    if "armMax_min" in rules and arm is not None:
        add("armMax_min", arm >= rules["armMax_min"], f"armMax={arm} >= {rules['armMax_min']}")
    if "armMax_max" in rules and arm is not None:
        add("armMax_max", arm <= rules["armMax_max"], f"armMax={arm} <= {rules['armMax_max']}")
    if "handX_abs_min" in rules and x is not None:
        add("handX", abs(x) >= rules["handX_abs_min"], f"|x|={abs(x):.3f}")
    if "handX_abs_max" in rules and x is not None:
        add(
            "handX_max",
            abs(x) <= rules["handX_abs_max"],
            f"|x|={abs(x):.3f} <= {rules['handX_abs_max']}",
        )
    if "handZ_min" in rules and z is not None:
        add("handZ", z >= rules["handZ_min"], f"z={z} >= {rules['handZ_min']}")
    if "sepX_max" in rules and sep_x is not None:
        add(
            "sepX",
            sep_x <= rules["sepX_max"],
            f"sepX={sep_x:.3f} <= {rules['sepX_max']}",
        )
    head = g.get("head") or {}
    if "handHeadDist_max" in rules and y is not None and head.get("y") is not None:
        hx = float(x or 0)
        hy = float(y)
        hz = float(z or 0)
        dx = hx - float(head.get("x") or 0)
        dy = hy - float(head.get("y") or 0)
        dz = hz - float(head.get("z") or 0)
        dist = (dx * dx + dy * dy + dz * dz) ** 0.5
        add(
            "handHeadDist",
            dist <= rules["handHeadDist_max"],
            f"hand↔head={dist:.3f}m <= {rules['handHeadDist_max']}",
        )
    if "palmY_min" in rules and palm_y is not None:
        add("palmY", float(palm_y) >= rules["palmY_min"], f"palmY={palm_y}")
    if "idx_abs_z_min" in rules:
        # Dual-axis curl: primary X on mocap-suit, Z secondary
        idx_curl = max(idx_z, abs(idx.get("x") or 0))
        add("fist", idx_curl >= rules["idx_abs_z_min"], f"|idx.curl|={idx_curl:.2f}")
    if not out:
        add("present", y is not None, "has metrics" if y is not None else "missing metrics")
    return out


def write_report(metrics: dict, scores: dict, capture_rc: int) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    lines = [
        "# Full pose audit",
        "",
        f"- generated: `{time.strftime('%Y-%m-%d %H:%M:%S')}`",
        f"- capture_rc: `{capture_rc}`",
        f"- idleHandY: `{metrics.get('idleHandY')}`",
        "",
        "## Summary",
        "",
        "| pose | result | checks | handY | |x| | z | armMax | palmY | note |",
        "|------|--------|--------|------:|----:|----:|-------:|------:|------|",
    ]
    fails = []
    for pose in USER_POSES:
        info = scores.get(pose)
        if not info:
            lines.append(f"| {pose} | **MISSING** | 0/0 | — | — | — | — | — | no metrics |")
            fails.append(pose)
            continue
        checks = info["checks"]
        ok = all(c["ok"] for c in checks) if checks else False
        status = "PASS" if ok else "FAIL"
        if not ok:
            fails.append(pose)
        g = info["raw"]
        rh = g.get("rightHand") or {}
        fail_bits = "; ".join(c["detail"] for c in checks if not c["ok"]) or "ok"
        lines.append(
            f"| {pose} | **{status}** | {sum(1 for c in checks if c['ok'])}/{len(checks)} "
            f"| {rh.get('y')} | {abs(rh.get('x') or 0):.3f} | {rh.get('z')} "
            f"| {g.get('armMax')} | {g.get('palmY')} | {RULES.get(pose, {}).get('desc', '')}: {fail_bits} |"
        )

    lines += [
        "",
        f"**PASS:** {len(USER_POSES) - len(fails)}/{len(USER_POSES)}",
        f"**FAIL/MISSING:** {', '.join(fails) if fails else 'none'}",
        "",
        "## Visual review paths",
        "",
        "Open front + threeQuarterRight + sideRight for each FAIL:",
        "",
        "```",
        "runs/arm_video/<pose>/front/frame_08.png",
        "runs/arm_video/<pose>/threeQuarterRight/frame_08.png",
        "runs/arm_video/<pose>/sideRight/frame_08.png",
        "```",
        "",
        "## Re-run",
        "",
        "```bash",
        "python runs/pose_full_audit.py",
        "python runs/pose_full_audit.py --only celebrate,wave,fistBump",
        "```",
        "",
    ]
    REPORT.write_text("\n".join(lines), encoding="utf-8")
    print("REPORT", REPORT)
    (OUT / "POSE_FULL_AUDIT.json").write_text(
        json.dumps({"scores": {k: {"ok": all(c["ok"] for c in v["checks"]), "checks": v["checks"]} for k, v in scores.items()}, "fails": fails}, indent=2),
        encoding="utf-8",
    )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-capture", action="store_true")
    ap.add_argument("--only", default="")
    ap.add_argument("--timeout", type=int, default=600)
    args = ap.parse_args()
    poses = [p.strip() for p in args.only.split(",") if p.strip()] or list(USER_POSES)
    # normalize aliases
    alias = {"handships": "handsHips", "fistbump": "fistBump", "highfive": "highFive"}
    poses = [alias.get(p, p) for p in poses]

    capture_rc = 0
    if not args.skip_capture:
        only = ",".join(poses)
        # expected frames grow with pose count; give long timeout
        t = max(args.timeout, 45 * len(poses))
        capture_rc = run(
            [
                sys.executable,
                str(ROOT / "runs" / "arm_capture_run.py"),
                "--port",
                "8099",
                "--only",
                only,
                "--timeout",
                str(t),
                "--frames",
                "5",
                "--settle",
                "45",
            ],
            timeout=t + 60,
        )

    if not METRICS.is_file():
        print("FAIL no arm_metrics.json")
        return 1
    metrics = json.loads(METRICS.read_text(encoding="utf-8"))
    by_pose = {g["pose"]: g for g in metrics.get("gestures") or [] if g.get("pose")}
    scores = {}
    for p in poses:
        g = by_pose.get(p)
        if not g:
            continue
        scores[p] = {"raw": g, "checks": score_pose(g), "rules": RULES.get(p, {})}
    write_report(metrics, scores, capture_rc)
    fails = [p for p, s in scores.items() if not all(c["ok"] for c in s["checks"])]
    missing = [p for p in poses if p not in scores]
    print("FAIL", fails, "MISSING", missing)
    return 0 if not fails and not missing and capture_rc in (0, 2) else 2


if __name__ == "__main__":
    raise SystemExit(main())
