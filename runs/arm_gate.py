#!/usr/bin/env python3
"""Automated arm gesture gate: ensure vessel → capture → score metrics → report.

Usage:
  python runs/arm_gate.py
  python runs/arm_gate.py --only highFive,fistBump,wave,point
  python runs/arm_gate.py --skip-capture   # score existing arm_metrics.json only

Exit codes:
  0  all metric checks PASS
  1  setup/capture failure
  2  one or more metric FAILs (report still written)
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "runs" / "arm_video" / "_raw"
OUT = ROOT / "runs" / "arm_video"
REPORT = ROOT / "runs" / "ARM_GATE_REPORT.md"
METRICS = RAW / "arm_metrics.json"
PORT = 8099
CHROME_PROFILE = ROOT / "runs" / "arm_chrome_profile"

# Social gesture metric thresholds (from animating-astra skill + axis sweep).
# Visual review still required; these catch regressions.
RULES = {
    "highFive": {
        "handY_min": 1.45,       # must clear head — 1.25 allowed face-hand FAIL
        "armMax_min": 0.35,
        "idx_abs_z_max": 0.35,   # open palm, not fist
        "desc": "overhead open palm (straight up, not face-cover)",
    },
    "celebrate": {
        "handY_min": 1.48,       # both hands above head
        "armMax_min": 0.40,
        "idx_abs_z_max": 0.4,    # open hands
        "desc": "both arms straight up cheer (not hands-on-cheeks)",
    },
    "fistBump": {
        "handY_min": 1.0,
        "handY_max": 1.35,
        "armMax_min": 0.20,
        "idx_abs_z_min": 0.7,    # fist curl on Z
        # Orientation: palm up (not palm-down fist) — was a silent visual FAIL
        "palmY_min": 0.20,
        "fingerZ_min": 0.15,     # knuckles / fist face forward-ish
        "desc": "mid-forward fist palm-up",
    },
    "wave": {
        "handY_min": 1.05,
        "armMax_min": 0.20,
        "idx_abs_z_max": 0.5,    # open hand
        "palmY_min": -0.35,      # not fully palm-down hanging
        "desc": "raised open hand",
    },
    "point": {
        "handY_min": 0.95,
        "handY_max": 1.45,
        "armMax_min": 0.18,
        "idx_abs_z_max": 0.35,   # index straight
        "mid_abs_z_min": 0.6,    # other digits curled
        # 3/4: side-T has |x| large + z small; forward IK should raise z.
        "handZ_min": 0.15,
        "handX_abs_max": 0.35,
        "desc": "forward arm + index (3/4 not side-T)",
    },
    "handsHips": {
        "handY_min": 0.90,
        "handY_max": 1.18,       # waist band, not chest shrug
        "handX_abs_min": 0.16,   # lateral — cupping-center fails visual akimbo
        "armMax_min": 0.12,
        "both_hands": True,
        "desc": "hands on hips (akimbo)",
    },
    # Dual-arm in: sepX = |L.x − R.x|. Dual-open shrug fails high sepX.
    "shy": {
        "handY_min": 1.1,
        "handY_max": 1.45,
        "armMax_min": 0.15,
        "sepX_max": 0.22,
        "both_hands": True,
        "desc": "hands together bashful (sepX)",
    },
    "guard": {
        "handY_min": 1.1,
        "handY_max": 1.45,
        "armMax_min": 0.18,
        "sepX_max": 0.30,
        "both_hands": True,
        "desc": "guard fists mid-front (sepX)",
    },
    "think": {
        "handY_min": 1.25,
        "handY_max": 1.58,
        "armMax_min": 0.18,
        "desc": "hand near chin (use multiview + hand↔head)",
    },
    "rest": {
        "armMax_max": 0.08,
        "desc": "hang near idle",
    },
    "idle": {
        "armMax_max": 0.08,
        "desc": "baseline",
    },
}

DEFAULT_GESTURES = ["highFive", "fistBump", "wave", "point", "handsHips"]


def http_json(url: str, data: dict | None = None, timeout: float = 5.0):
    body = None
    headers = {}
    if data is not None:
        body = json.dumps(data).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def vessel_up(port: int) -> bool:
    try:
        http_json(f"http://127.0.0.1:{port}/dev/health", timeout=2)
        return True
    except Exception:
        return False


def ensure_vessel(port: int, force_restart: bool = False) -> bool:
    """Start (or restart) vessel_dev with VESSEL_CAPTURE_DIR = runs/arm_video/_raw."""
    RAW.mkdir(parents=True, exist_ok=True)
    cap = str(RAW.resolve())
    need_start = force_restart or not vessel_up(port)

    if not need_start:
        # Verify /dev/save actually lands in our RAW dir (wrong CAPTURE_DIR is silent death).
        try:
            r = http_json(
                f"http://127.0.0.1:{port}/dev/save",
                {"name": "_gate_ping.json", "text": '{"ok":1}'},
                timeout=3,
            )
            path = (r.get("path") or "").replace("/", "\\")
            if cap.lower() not in path.lower() and not (RAW / "_gate_ping.json").is_file():
                print("vessel save path wrong:", r.get("path"), "— restarting")
                need_start = True
            else:
                print("vessel ok capture→", cap)
                return True
        except Exception as e:
            print("vessel /dev/save failed:", e, "— restarting")
            need_start = True

    if need_start:
        kill_port(port)
        time.sleep(0.5)
        env = os.environ.copy()
        env["VESSEL_CAPTURE_DIR"] = cap
        log = open(ROOT / "runs" / "vd_gate.log", "w", encoding="utf-8")
        err = open(ROOT / "runs" / "vd_gate.err", "w", encoding="utf-8")
        subprocess.Popen(
            [sys.executable, "vessel_dev.py", "--port", str(port)],
            cwd=str(ROOT),
            env=env,
            stdout=log,
            stderr=err,
        )
        for _ in range(40):
            time.sleep(0.5)
            if vessel_up(port):
                # re-verify save target
                try:
                    http_json(
                        f"http://127.0.0.1:{port}/dev/save",
                        {"name": "_gate_ping.json", "text": '{"ok":1}'},
                        timeout=3,
                    )
                except Exception:
                    continue
                if (RAW / "_gate_ping.json").is_file():
                    print("vessel ready capture→", cap)
                    return True
        print("FAIL vessel did not start with CAPTURE_DIR")
        return False
    return True


def kill_port(port: int) -> None:
    if sys.platform != "win32":
        return
    try:
        out = subprocess.check_output(["netstat", "-ano"], text=True, errors="ignore")
    except Exception:
        return
    for line in out.splitlines():
        if f":{port}" in line and "LISTENING" in line:
            pid = line.split()[-1]
            subprocess.run(["taskkill", "/F", "/PID", pid], capture_output=True)


def clear_chrome_cache() -> None:
    for sub in ("Default/Cache", "Default/Code Cache"):
        p = CHROME_PROFILE / sub.replace("/", os.sep)
        if p.is_dir():
            shutil.rmtree(p, ignore_errors=True)


def kill_chrome() -> None:
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/F", "/IM", "chrome.exe", "/T"],
            capture_output=True,
            check=False,
        )


def run_capture(
    port: int, gestures: list[str], timeout: int, probe3d: bool = False
) -> int:
    kill_chrome()
    clear_chrome_cache()
    # wipe stale metrics so we never score a previous run
    for p in (METRICS, OUT / "arm_metrics.json", RAW / "_done.png"):
        try:
            p.unlink()
        except OSError:
            pass
    cmd = [
        sys.executable,
        str(ROOT / "runs" / "arm_capture_run.py"),
        "--port",
        str(port),
        "--only",
        ",".join(gestures),
        "--timeout",
        str(timeout),
    ]
    if probe3d:
        cmd.append("--probe3d")
    print("RUN", " ".join(cmd))
    rc = subprocess.call(cmd, cwd=str(ROOT))
    kill_chrome()
    # wait briefly for last /dev/save of metrics
    for _ in range(20):
        if METRICS.is_file() or (OUT / "arm_metrics.json").is_file():
            break
        time.sleep(0.25)
    return rc


def score_gesture(g: dict, rules: dict) -> list[dict]:
    """Return list of {check, ok, detail}."""
    out = []
    pose = g.get("pose")
    rh = g.get("rightHand") or {}
    lh = g.get("leftHand") or {}
    y = rh.get("y")
    arm_max = g.get("armMax")
    idx = g.get("rightIdx") or {}
    mid = g.get("rightMid") or {}
    # 2026-08-04: primary curl is X on mocap-suit; keep Z for dual-axis / old VRoid.
    idx_z = max(abs(idx.get("z") or 0), abs(idx.get("x") or 0))
    mid_z = max(abs(mid.get("z") or 0), abs(mid.get("x") or 0))

    if "handY_min" in rules and y is not None:
        ok = y >= rules["handY_min"]
        out.append({
            "check": "handY_min",
            "ok": ok,
            "detail": f"rightHand.y={y} >= {rules['handY_min']}",
        })
    if "handY_max" in rules and y is not None:
        ok = y <= rules["handY_max"]
        out.append({
            "check": "handY_max",
            "ok": ok,
            "detail": f"rightHand.y={y} <= {rules['handY_max']}",
        })
    if "armMax_min" in rules and arm_max is not None:
        ok = arm_max >= rules["armMax_min"]
        out.append({
            "check": "armMax_min",
            "ok": ok,
            "detail": f"armMax={arm_max} >= {rules['armMax_min']}",
        })
    if "armMax_max" in rules and arm_max is not None:
        ok = arm_max <= rules["armMax_max"]
        out.append({
            "check": "armMax_max",
            "ok": ok,
            "detail": f"armMax={arm_max} <= {rules['armMax_max']}",
        })
    if "idx_abs_z_min" in rules:
        ok = idx_z >= rules["idx_abs_z_min"]
        out.append({
            "check": "fist_curl",
            "ok": ok,
            "detail": f"|idx.curl|={idx_z:.3f} >= {rules['idx_abs_z_min']}",
        })
    if "idx_abs_z_max" in rules:
        ok = idx_z <= rules["idx_abs_z_max"]
        out.append({
            "check": "open_or_index",
            "ok": ok,
            "detail": f"|idx.curl|={idx_z:.3f} <= {rules['idx_abs_z_max']}",
        })
    if "mid_abs_z_min" in rules:
        ok = mid_z >= rules["mid_abs_z_min"]
        out.append({
            "check": "other_fingers_curl",
            "ok": ok,
            "detail": f"|mid.curl|={mid_z:.3f} >= {rules['mid_abs_z_min']}",
        })
    if rules.get("both_hands") and lh.get("y") is not None and y is not None:
        # both hands similar height for handsHips
        ok = abs(lh["y"] - y) < 0.25
        out.append({
            "check": "both_hands_height",
            "ok": ok,
            "detail": f"leftY={lh['y']} rightY={y} Δ={abs(lh['y']-y):.3f}",
        })
    if "handX_abs_min" in rules and rh.get("x") is not None:
        ax = abs(rh["x"])
        ok = ax >= rules["handX_abs_min"]
        out.append({
            "check": "hand_lateral",
            "ok": ok,
            "detail": f"|rightHand.x|={ax:.3f} >= {rules['handX_abs_min']}",
        })
    if "handX_abs_max" in rules and rh.get("x") is not None:
        ax = abs(rh["x"])
        ok = ax <= rules["handX_abs_max"]
        out.append({
            "check": "hand_not_side_T",
            "ok": ok,
            "detail": f"|rightHand.x|={ax:.3f} <= {rules['handX_abs_max']}",
        })
    if "sepX_max" in rules and rh.get("x") is not None and lh.get("x") is not None:
        sep_x = abs(float(rh["x"]) - float(lh["x"]))
        ok = sep_x <= rules["sepX_max"]
        out.append({
            "check": "sepX",
            "ok": ok,
            "detail": f"sepX={sep_x:.3f} <= {rules['sepX_max']}",
        })
    # Orientation (world palm / finger axes) — see runs/ANIMATION_VETTING.md
    palm_y = g.get("palmY")
    if palm_y is None and isinstance(g.get("rightOrient"), dict):
        palm_y = g["rightOrient"].get("palmY")
    finger_z = g.get("fingerZ")
    if finger_z is None and isinstance(g.get("rightOrient"), dict):
        finger_z = g["rightOrient"].get("fingerZ")
    if "palmY_min" in rules and palm_y is not None:
        ok = float(palm_y) >= rules["palmY_min"]
        out.append({
            "check": "palm_up",
            "ok": ok,
            "detail": f"palmY={palm_y} >= {rules['palmY_min']}",
        })
    if "palmY_max" in rules and palm_y is not None:
        ok = float(palm_y) <= rules["palmY_max"]
        out.append({
            "check": "palm_not_up",
            "ok": ok,
            "detail": f"palmY={palm_y} <= {rules['palmY_max']}",
        })
    if "fingerZ_min" in rules and finger_z is not None:
        ok = float(finger_z) >= rules["fingerZ_min"]
        out.append({
            "check": "finger_forward",
            "ok": ok,
            "detail": f"fingerZ={finger_z} >= {rules['fingerZ_min']}",
        })
    if "handZ_min" in rules and rh.get("z") is not None:
        ok = float(rh["z"]) >= rules["handZ_min"]
        out.append({
            "check": "hand_forward",
            "ok": ok,
            "detail": f"rightHand.z={rh['z']} >= {rules['handZ_min']}",
        })
    return out


def write_report(metrics: dict, scores: dict, capture_rc: int) -> str:
    lines = [
        "# Arm gate report",
        "",
        f"- generated: `{time.strftime('%Y-%m-%d %H:%M:%S')}`",
        f"- capture_rc: `{capture_rc}`",
        f"- idleHandY: `{metrics.get('idleHandY')}`",
        "",
        "## Metric results",
        "",
        "| pose | result | checks | handY | palmY | fingerZ | armMax | note |",
        "|---|---|---|---:|---:|---:|---:|---|",
    ]
    fails = []
    for pose, info in scores.items():
        checks = info["checks"]
        ok_all = all(c["ok"] for c in checks) if checks else False
        status = "PASS" if ok_all else "FAIL"
        if not ok_all:
            fails.append(pose)
        g = info["raw"]
        rh = g.get("rightHand") or {}
        palm_y = g.get("palmY")
        if palm_y is None and isinstance(g.get("rightOrient"), dict):
            palm_y = g["rightOrient"].get("palmY")
        finger_z = g.get("fingerZ")
        if finger_z is None and isinstance(g.get("rightOrient"), dict):
            finger_z = g["rightOrient"].get("fingerZ")
        fail_bits = "; ".join(c["detail"] for c in checks if not c["ok"]) or "ok"
        lines.append(
            f"| {pose} | **{status}** | {sum(1 for c in checks if c['ok'])}/{len(checks)} "
            f"| {rh.get('y')} | {palm_y} | {finger_z} | {g.get('armMax')} | "
            f"{info['rules'].get('desc','')}: {fail_bits} |"
        )

    def latest_frame(pose: str, view: str) -> Path | None:
        d = OUT / pose / view
        if not d.is_dir():
            return None
        frames = sorted(d.glob("frame_*.png"))
        return frames[-1] if frames else None

    lines += [
        "",
        "## Visual gate (manual) — **3/4 required**",
        "",
        "Open **in this order** for every pose: front → **threeQuarterRight** → sideRight → closeRightHand.",
        "3/4 catches palm roll and depth that front-only and side-only miss.",
        "Also run: `python runs/multiview_gate.py --only <poses>` for coverage.",
        "Refs: `runs/ANIMATION_GESTURE_REFERENCES.md`, `runs/ANIMATION_VETTING.md`",
        "",
    ]
    view_fails = []
    for pose in scores:
        lines.append(f"### {pose}")
        lines.append("")
        for view in (
            "front", "threeQuarterRight", "sideRight", "top",
            "closeRightHand", "closeElbow", "closeShoulder",
        ):
            pick = latest_frame(pose, view)
            if pick is not None:
                try:
                    rel = pick.resolve().relative_to(ROOT)
                    lines.append(f"- **{view}**: `{rel.as_posix()}`")
                except Exception:
                    lines.append(f"- **{view}**: `{pick.as_posix()}`")
            elif view in ("front", "threeQuarterRight", "sideRight"):
                lines.append(f"- **{view}**: **MISSING**")
                view_fails.append(f"{pose}/{view}")
        lines.append("")

    lines += [
        "",
        "## How to re-run",
        "",
        "```bash",
        "python runs/arm_gate.py --probe3d",
        "python runs/arm_gate.py --only highFive,fistBump,wave,point,handsHips,think --probe3d",
        "python runs/multiview_gate.py --only highFive,fistBump,wave,point,think",
        "```",
        "",
        "Metrics catch regressions; **picture still wins** when number and silhouette disagree.",
        "**Never sign off from front-only.**",
        "",
    ]
    if view_fails:
        lines.append(f"## Missing required views: {', '.join(view_fails)}")
        lines.append("")
    if fails:
        lines.append(f"## Failed poses: {', '.join(fails)}")
        lines.append("")
    text = "\n".join(lines)
    REPORT.write_text(text, encoding="utf-8")
    # also copy metrics next to report
    if METRICS.is_file():
        shutil.copy2(METRICS, OUT / "arm_metrics.json")
    return text


def main() -> int:
    ap = argparse.ArgumentParser(description="Automated arm gesture gate")
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--only", default=",".join(DEFAULT_GESTURES))
    ap.add_argument("--timeout", type=int, default=150)
    ap.add_argument("--probe3d", action="store_true",
                    help="capture top + hand/elbow/shoulder close-ups")
    ap.add_argument("--skip-capture", action="store_true")
    args = ap.parse_args()
    gestures = [g.strip() for g in args.only.split(",") if g.strip()]

    if not args.skip_capture:
        if not ensure_vessel(args.port):
            return 1
        # Extra time when 3D probe views are enabled
        to = args.timeout + (90 if args.probe3d else 0)
        rc = run_capture(args.port, gestures, to, probe3d=args.probe3d)
        if rc not in (0, 2):  # 2 = timeout still may have frames
            print("capture rc", rc)
    else:
        rc = 0

    metrics_path = METRICS if METRICS.is_file() else (OUT / "arm_metrics.json")
    if not metrics_path.is_file():
        print("FAIL no arm_metrics.json — capture did not save probes")
        print("  checked", METRICS, "and", OUT / "arm_metrics.json")
        print("  raw files:", list(RAW.glob("*"))[:20])
        return 1
    data = json.loads(metrics_path.read_text(encoding="utf-8"))
    print("metrics from", metrics_path, "gestures=", len(data.get("gestures", [])))

    scores = {}
    any_fail = False
    by_pose = {g["pose"]: g for g in data.get("gestures", [])}
    for pose in gestures:
        g = by_pose.get(pose)
        if not g:
            scores[pose] = {
                "raw": {"pose": pose, "rightHand": {}, "armMax": None, "rightIdx": {}},
                "rules": RULES.get(pose, {}),
                "checks": [{"check": "present", "ok": False, "detail": "missing from metrics"}],
            }
            any_fail = True
            continue
        rules = RULES.get(pose, {"armMax_min": 0.15, "desc": "generic"})
        checks = score_gesture(g, rules)
        if not checks:
            checks = [{"check": "has_data", "ok": True, "detail": "no rules"}]
        if not all(c["ok"] for c in checks):
            any_fail = True
        scores[pose] = {"raw": g, "rules": rules, "checks": checks}

    report = write_report(data, scores, rc)
    print(report)
    print("REPORT", REPORT)

    # Required multi-view coverage (front + threeQuarterRight + side)
    view_fail = False
    for pose in gestures:
        for view in ("front", "threeQuarterRight", "sideRight"):
            d = OUT / pose / view
            if not d.is_dir() or not list(d.glob("frame_*.png")):
                print("FAIL missing view", pose, view)
                view_fail = True

    return 2 if (any_fail or view_fail) else 0


if __name__ == "__main__":
    raise SystemExit(main())
