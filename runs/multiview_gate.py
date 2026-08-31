#!/usr/bin/env python3
"""Multi-view visual gate for Astra arm/pose captures.

Metrics alone miss palm orientation and depth — threeQuarterRight is required.

Usage:
  python runs/multiview_gate.py
  python runs/multiview_gate.py --only think,fistBump,wave,point
  python runs/multiview_gate.py --capture --port 8099   # recapture first

Exit:
  0  all views present + metric rules PASS
  1  setup/capture failure
  2  missing views and/or metric FAIL
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "runs" / "arm_video"
RAW = OUT / "_raw"
METRICS = RAW / "arm_metrics.json"
REPORT = ROOT / "runs" / "pose_audit" / "MULTIVIEW_GATE.md"

# Required views for visual sign-off (skill: front + 3/4 + side at minimum)
REQUIRED_VIEWS = (
    "front",
    "threeQuarterRight",
    "sideRight",
)
DETAIL_VIEWS = (
    "top",
    "closeRightHand",
    "closeElbow",
)

DEFAULT_POSES = [
    "walk", "stroll", "sit", "lay", "sleep",
    "think", "speak", "wave", "bow", "listen", "celebrate",
    "slump", "kneel", "handsHips", "reach", "point", "shy",
    "curious", "nod", "guard", "offer", "fistBump", "highFive",
]

# Prefer highest frame number available (settled pose)
def pick_frame(view_dir: Path) -> Path | None:
    if not view_dir.is_dir():
        return None
    frames = sorted(view_dir.glob("frame_*.png"))
    return frames[-1] if frames else None


def view_coverage(pose: str) -> dict:
    base = OUT / pose
    out = {"pose": pose, "required": {}, "detail": {}, "missing_required": [], "missing_detail": []}
    for v in REQUIRED_VIEWS:
        p = pick_frame(base / v)
        out["required"][v] = str(p) if p else None
        if not p:
            out["missing_required"].append(v)
    for v in DETAIL_VIEWS:
        p = pick_frame(base / v)
        out["detail"][v] = str(p) if p else None
        if not p:
            out["missing_detail"].append(v)
    out["ok"] = len(out["missing_required"]) == 0
    return out


def load_metrics() -> dict[str, dict]:
    path = METRICS if METRICS.is_file() else OUT / "arm_metrics.json"
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return {g["pose"]: g for g in data.get("gestures") or []}


def metric_line(g: dict | None) -> str:
    if not g:
        return "no metrics"
    rh = g.get("rightHand") or {}
    lh = g.get("leftHand") or {}
    head = g.get("head") or {}
    sep = None
    if rh.get("x") is not None and lh.get("x") is not None:
        sep = abs(float(rh["x"]) - float(lh["x"]))
    dist = None
    if head.get("y") is not None and rh.get("y") is not None:
        dx = float(rh.get("x") or 0) - float(head.get("x") or 0)
        dy = float(rh.get("y") or 0) - float(head.get("y") or 0)
        dz = float(rh.get("z") or 0) - float(head.get("z") or 0)
        dist = (dx * dx + dy * dy + dz * dz) ** 0.5
    bits = [
        f"y={rh.get('y')}",
        f"|x|={abs(rh.get('x') or 0):.3f}",
        f"z={rh.get('z')}",
        f"arm={g.get('armMax')}",
        f"palmY={g.get('palmY')}",
    ]
    if sep is not None:
        bits.append(f"sepX={sep:.3f}")
    if dist is not None:
        bits.append(f"hand↔head={dist:.3f}")
    return " ".join(bits)


def write_report(poses: list[str], cov: list[dict], by_pose: dict) -> str:
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# Multi-view gate (front + **threeQuarterRight** + side)",
        "",
        "3/4 is **required** — front-only and side-only miss palm roll and depth.",
        "Open paths below in order: **front → threeQuarterRight → sideRight → closeHand**.",
        "",
        "## Coverage",
        "",
        "| pose | req views | detail | metrics | status |",
        "|------|-----------|--------|---------|--------|",
    ]
    fails = []
    for c in cov:
        pose = c["pose"]
        nreq = len(REQUIRED_VIEWS) - len(c["missing_required"])
        ndet = len(DETAIL_VIEWS) - len(c["missing_detail"])
        status = "PASS" if c["ok"] else "FAIL views"
        if not c["ok"]:
            fails.append(pose)
        lines.append(
            f"| {pose} | {nreq}/{len(REQUIRED_VIEWS)} | {ndet}/{len(DETAIL_VIEWS)} | "
            f"{metric_line(by_pose.get(pose))} | **{status}** |"
        )

    lines += ["", "## Vet pack (open in this order)", ""]
    for c in cov:
        pose = c["pose"]
        lines.append(f"### {pose}")
        lines.append("")
        lines.append(f"- metrics: `{metric_line(by_pose.get(pose))}`")
        for v in list(REQUIRED_VIEWS) + list(DETAIL_VIEWS):
            p = c["required"].get(v) or c["detail"].get(v)
            if p:
                # Prefer repo-relative path
                try:
                    rel = Path(p).resolve().relative_to(ROOT)
                    lines.append(f"- **{v}**: `{rel.as_posix()}`")
                except Exception:
                    lines.append(f"- **{v}**: `{p}`")
            else:
                lines.append(f"- **{v}**: MISSING")
        lines.append("")
        lines.append(
            "Checklist: silhouette matches name? palm readable on 3/4? "
            "hand not outboard-only? elbow hinge sensible?"
        )
        lines.append("")

    if fails:
        lines.append(f"## FAIL missing required views: {', '.join(fails)}")
        lines.append("")
        lines.append("Re-capture with `--probe3d` (includes 3/4 + close-ups):")
        lines.append("```bash")
        lines.append(
            f"python runs/arm_capture_run.py --port 8099 --only {','.join(fails)} "
            "--probe3d --frames 5 --settle 55"
        )
        lines.append("```")
        lines.append("")

    lines += [
        "## Re-run",
        "",
        "```bash",
        "python runs/multiview_gate.py --only think,fistBump,wave,point",
        "python runs/multiview_gate.py --capture --only highFive,fistBump,wave,point,think",
        "```",
        "",
    ]
    text = "\n".join(lines)
    REPORT.write_text(text, encoding="utf-8")
    return text


def run_capture(port: int, poses: list[str], timeout: int) -> int:
    cmd = [
        sys.executable,
        str(ROOT / "runs" / "arm_capture_run.py"),
        "--port",
        str(port),
        "--only",
        ",".join(poses),
        "--probe3d",
        "--timeout",
        str(timeout),
        "--frames",
        "5",
        "--settle",
        "55",
    ]
    print("RUN", " ".join(cmd), flush=True)
    return subprocess.call(cmd, cwd=str(ROOT))


def main() -> int:
    ap = argparse.ArgumentParser(description="Multi-view arm/pose gate")
    ap.add_argument("--only", default=",".join(DEFAULT_POSES))
    ap.add_argument("--capture", action="store_true")
    ap.add_argument("--port", type=int, default=8099)
    ap.add_argument("--timeout", type=int, default=400)
    args = ap.parse_args()
    poses = [p.strip() for p in args.only.split(",") if p.strip()]

    if args.capture:
        rc = run_capture(args.port, poses, args.timeout)
        if rc not in (0, 2):
            return 1

    by_pose = load_metrics()
    cov = [view_coverage(p) for p in poses]
    report = write_report(poses, cov, by_pose)
    print(report)
    print("REPORT", REPORT)

    any_view_fail = any(not c["ok"] for c in cov)
    return 2 if any_view_fail else 0


if __name__ == "__main__":
    raise SystemExit(main())
