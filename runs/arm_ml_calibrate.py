#!/usr/bin/env python3
"""ML evolutionary calibration of Astra arm recipes + sklearn surrogate.

1. Launch Chrome lab (static/arm_ml_lab.html) for evolutionary search in-rig.
2. Load trial history; fit RandomForest surrogate (params → handY, |handX|).
3. Optimize surrogate (random search) for extra candidates.
4. Write best recipe into static/js/astra_arm_ml_recipes.json (runtime override).
5. Optionally patch handsHips block notes; re-run arm_gate.

Usage:
  python runs/arm_ml_calibrate.py --pose handsHips --gens 15 --pop 12
  python runs/arm_ml_calibrate.py --pose handsHips --skip-lab  # reprocess last result
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "runs" / "arm_video" / "_raw"
OUT = ROOT / "runs" / "arm_video" / "ml"
ML_JSON = ROOT / "static" / "js" / "astra_arm_ml_recipes.json"
CHROME = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
PROFILE = ROOT / "runs" / "arm_chrome_profile"
PORT = 8099

# Reuse gate helpers
sys.path.insert(0, str(ROOT / "runs"))
from arm_gate import ensure_vessel, kill_chrome, clear_chrome_cache  # type: ignore


def kill_chrome_tree() -> None:
    kill_chrome()


def run_lab(pose: str, gens: int, pop: int, timeout: int, port: int) -> Path:
    RAW.mkdir(parents=True, exist_ok=True)
    for name in ("_ml_done.json", "ml_calibrate_result.json"):
        try:
            (RAW / name).unlink()
        except OSError:
            pass
    kill_chrome_tree()
    clear_chrome_cache()
    url = (
        f"http://127.0.0.1:{port}/static/arm_ml_lab.html"
        f"?lab=1&auto=1&pose={pose}&gens={gens}&pop={pop}"
    )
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
    print("launch", url)
    proc = subprocess.Popen(cmd, cwd=str(ROOT))
    marker = RAW / "_ml_done.json"
    result = RAW / "ml_calibrate_result.json"
    t0 = time.time()
    try:
        while time.time() - t0 < timeout:
            if marker.is_file() and result.is_file():
                print(f"ML lab done in {time.time()-t0:.1f}s")
                break
            if int(time.time() - t0) % 15 == 0:
                print(f"  … waiting ml lab elapsed={int(time.time()-t0)}s")
            time.sleep(1)
        else:
            print("TIMEOUT waiting for ML lab")
    finally:
        kill_chrome_tree()
        try:
            proc.terminate()
        except Exception:
            pass
    if not result.is_file():
        raise FileNotFoundError("ml_calibrate_result.json missing")
    return result


def load_result(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def surrogate_search(history: list[dict], bounds: list, n_extra: int = 80) -> dict | None:
    """Fit RF on (genome → fitness) and propose lower-loss candidates offline."""
    if len(history) < 12:
        print("surrogate: need ≥12 trials, skip")
        return None
    try:
        from sklearn.ensemble import RandomForestRegressor
    except ImportError:
        print("surrogate: sklearn missing")
        return None

    X, y = [], []
    for h in history:
        g = h.get("genome")
        if not g:
            continue
        X.append(g)
        y.append(h.get("fitness", 99))
    X = np.asarray(X, dtype=float)
    y = np.asarray(y, dtype=float)
    if len(X) < 12:
        return None

    model = RandomForestRegressor(
        n_estimators=80,
        max_depth=8,
        random_state=42,
        n_jobs=-1,
    )
    model.fit(X, y)
    pred_train = model.predict(X)
    mae = float(np.mean(np.abs(pred_train - y)))
    print(f"surrogate RF MAE={mae:.4f} on {len(X)} trials")

    # random candidates in bounds
    rng = np.random.default_rng(7)
    best_g = None
    best_p = 1e9
    for _ in range(n_extra):
        cand = []
        for lo, hi in bounds:
            cand.append(float(rng.uniform(lo, hi)))
        p = float(model.predict([cand])[0])
        if p < best_p:
            best_p = p
            best_g = cand

    # also try perturbations of best real trial
    best_real = history[int(np.argmin(y))]
    br = list(best_real["genome"])
    for _ in range(40):
        cand = []
        for i, (lo, hi) in enumerate(bounds):
            span = hi - lo
            v = br[i] + float(rng.normal(0, 0.08 * span))
            cand.append(float(np.clip(v, lo, hi)))
        p = float(model.predict([cand])[0])
        if p < best_p:
            best_p = p
            best_g = cand

    # feature importance
    imp = model.feature_importances_.tolist()
    return {
        "mae": mae,
        "n": len(X),
        "importances": imp,
        "surrogateBestGenome": best_g,
        "surrogateBestPredFitness": best_p,
    }


def genome_to_recipe_py(pose: str, g: list[float]) -> dict:
    """Mirror browser genomeToRecipe for handsHips (primary)."""
    swing, roll_abs, twist_abs, elbow, ax, ay, az, fax, fay, faz = g[:10]
    use_aim = pose == "handsHips" and abs(ax) > 0.05
    left = {
        "upper": {
            "swing": swing,
            "roll": abs(roll_abs),
            "twist": abs(twist_abs),
            "rollSigned": True,
        },
        "elbow": elbow,
        "wrist": {"swing": 0.15, "roll": 0.1, "twist": 0.1},
    }
    right = {
        "upper": {
            "swing": swing,
            "roll": -abs(roll_abs),
            "twist": -abs(twist_abs),
            "rollSigned": True,
        },
        "elbow": elbow,
        "wrist": {"swing": 0.15, "roll": -0.1, "twist": -0.1},
    }
    if use_aim:
        left["aim"] = {"x": abs(ax), "y": ay, "z": az}
        left["aimForearm"] = {"x": abs(fax), "y": fay, "z": faz}
        right["aim"] = {"x": -abs(ax), "y": ay, "z": az}
        right["aimForearm"] = {"x": -abs(fax), "y": fay, "z": faz}
    if pose != "handsHips":
        is_fist = pose == "fistBump"
        is_point = pose == "point"
        return {
            "left": {
                "upper": {"swing": 0.02, "roll": 0.05, "twist": 0.03, "rollSigned": True},
                "elbow": 0.25,
                "wrist": {"swing": 0.06},
            },
            "right": {
                "shoulder": {"swing": 0.1, "roll": 0.15, "twist": 0, "rollSigned": True},
                "upper": {
                    "swing": swing,
                    "roll": abs(roll_abs) * 0.35,
                    "twist": -abs(twist_abs),
                    "rollSigned": True,
                },
                "elbow": elbow,
                # fistBump: genes 4–7 = wrist + forearmTwist (palm-up control)
                "forearmTwist": (
                    float(fax) if is_fist else (-0.35 if is_point else 0.3)
                ),
                "wrist": (
                    {"swing": float(ax), "roll": float(ay), "twist": float(az)}
                    if is_fist
                    else {
                        "swing": -0.45 if is_point else -0.25,
                        "roll": -0.15 if is_point else 0,
                        "twist": -0.2 if is_point else 0.1,
                    }
                ),
            },
        }
    return {"left": left, "right": right}


def write_ml_recipes(pose: str, recipe: dict, meta: dict) -> None:
    data = {}
    if ML_JSON.is_file():
        try:
            data = json.loads(ML_JSON.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            data = {}
    data[pose] = {
        "recipe": recipe,
        "meta": meta,
        "updated": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    ML_JSON.parent.mkdir(parents=True, exist_ok=True)
    ML_JSON.write_text(json.dumps(data, indent=2), encoding="utf-8")
    print("wrote", ML_JSON)


def _side_js(s: dict, name: str) -> str:
    u = s.get("upper") or {"swing": 0, "roll": 0, "twist": 0}
    lines = [
        f"  {name}: {{",
    ]
    if s.get("shoulder"):
        sh = s["shoulder"]
        lines.append(
            f"    shoulder: {{ swing: {sh.get('swing', 0):.4f}, roll: {sh.get('roll', 0):.4f}, "
            f"twist: {sh.get('twist', 0):.4f}, rollSigned: true }},"
        )
    lines.append(
        f"    upper: {{ swing: {u.get('swing', 0):.4f}, roll: {u.get('roll', 0):.4f}, "
        f"twist: {u.get('twist', 0):.4f}, rollSigned: true }},"
    )
    if "aim" in s:
        a = s["aim"]
        lines.append(
            f"    aim: {{ x: {a['x']:.4f}, y: {a['y']:.4f}, z: {a['z']:.4f} }},"
        )
    lines.append(f"    elbow: {float(s.get('elbow', 0.3)):.4f},")
    if s.get("forearmTwist") is not None:
        lines.append(f"    forearmTwist: {float(s['forearmTwist']):.4f},")
    if "aimForearm" in s:
        a = s["aimForearm"]
        lines.append(
            f"    aimForearm: {{ x: {a['x']:.4f}, y: {a['y']:.4f}, z: {a['z']:.4f} }},"
        )
    w = s.get("wrist") or {}
    lines.append(
        f"    wrist: {{ swing: {w.get('swing', 0.15):.4f}, roll: {w.get('roll', 0):.4f}, "
        f"twist: {w.get('twist', 0):.4f} }},"
    )
    lines.append("  },")
    return "\n".join(lines)


def patch_kinematics_pose(pose: str, recipe: dict) -> None:
    """Replace GESTURE_ARM_RECIPES.<pose> = { ... }; with ML-calibrated recipe."""
    path = ROOT / "static" / "js" / "astra_arm_kinematics.mjs"
    text = path.read_text(encoding="utf-8")
    needle = f"GESTURE_ARM_RECIPES.{pose} = {{"
    start = text.find(needle)
    if start < 0:
        # append before GESTURE_POSE_IDS
        marker = "export const GESTURE_POSE_IDS"
        idx = text.find(marker)
        if idx < 0:
            print(f"WARN: cannot patch {pose}")
            return
        block = (
            f"GESTURE_ARM_RECIPES.{pose} = {{\n"
            f"  // ML-calibrated multi-objective ES\n"
            + _side_js(recipe["left"], "left")
            + "\n"
            + _side_js(recipe["right"], "right")
            + "\n};\n\n"
        )
        text = text[:idx] + block + text[idx:]
        path.write_text(text, encoding="utf-8")
        print(f"appended {pose} recipe")
        return
    i = start + len(needle)
    depth = 1
    while i < len(text) and depth:
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
        i += 1
    end = i
    if end < len(text) and text[end] == ";":
        end += 1
    block = (
        f"GESTURE_ARM_RECIPES.{pose} = {{\n"
        f"  // ML-calibrated multi-objective ES + sklearn surrogate\n"
        + _side_js(recipe["left"], "left")
        + "\n"
        + _side_js(recipe["right"], "right")
        + "\n};\n"
    )
    path.write_text(text[:start] + block + text[end:], encoding="utf-8")
    print(f"patched {pose} in", path.name)


def patch_kinematics_hands_hips(recipe: dict) -> None:
    patch_kinematics_pose("handsHips", recipe)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pose", default="handsHips", help="single pose, or comma list")
    ap.add_argument("--gens", type=int, default=18)
    ap.add_argument("--pop", type=int, default=14)
    ap.add_argument("--timeout", type=int, default=400)
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--skip-lab", action="store_true")
    ap.add_argument("--skip-gate", action="store_true")
    ap.add_argument("--no-patch", action="store_true", help="only write ml_recipes.json")
    args = ap.parse_args()

    if not ensure_vessel(args.port):
        return 1

    poses = [p.strip() for p in args.pose.split(",") if p.strip()]
    OUT.mkdir(parents=True, exist_ok=True)
    summaries = []
    worst_fit = 0.0

    for pose in poses:
        print("=" * 60, pose)
        if args.skip_lab:
            result_path = RAW / "ml_calibrate_result.json"
            # prefer pose-specific archive
            arch = OUT / f"ml_calibrate_result_{pose}.json"
            if arch.is_file():
                result_path = arch
            elif not result_path.is_file():
                print("no ml_calibrate_result.json for", pose)
                return 1
        else:
            # scale timeout per pose
            t_pose = max(120, args.timeout // max(1, len(poses)))
            result_path = run_lab(pose, args.gens, args.pop, t_pose, args.port)

        data = load_result(result_path)
        shutil.copy2(result_path, OUT / f"ml_calibrate_result_{pose}.json")
        shutil.copy2(result_path, OUT / "ml_calibrate_result.json")
        for name in (f"ml_{pose}_best_front.png", f"ml_{pose}_best_sideRight.png"):
            src = RAW / name
            if src.is_file():
                shutil.copy2(src, OUT / name)

        best_fit = float(data.get("bestFitness", 99))
        worst_fit = max(worst_fit, best_fit)
        best_g = data.get("bestGenome")
        best_recipe = data.get("bestRecipe")
        history = data.get("history") or []
        bounds = data.get("bounds") or []
        print(f"lab best fitness={best_fit:.4f} trials={len(history)}")
        print("objectives", data.get("bestObjectives"))
        print("lab best metrics", data.get("bestMetrics"))

        surr = surrogate_search(history, bounds) if bounds else None
        if surr:
            print(
                "surrogate MAE",
                surr["mae"],
                "pred",
                surr["surrogateBestPredFitness"],
                "imp",
                [round(x, 3) for x in surr["importances"]],
            )
            (OUT / f"ml_surrogate_{pose}.json").write_text(
                json.dumps(surr, indent=2), encoding="utf-8"
            )

        if not best_recipe and best_g:
            best_recipe = genome_to_recipe_py(pose, best_g)

        meta = {
            "fitness": best_fit,
            "objectives": data.get("bestObjectives"),
            "metrics": data.get("bestMetrics"),
            "gens": data.get("gens"),
            "pop": data.get("pop"),
            "nTrials": data.get("nTrials"),
            "surrogateMae": (surr or {}).get("mae"),
            "multiObjective": data.get("multiObjective", True),
        }
        # Read previous handsHips |x| BEFORE overwrite (no-regress)
        prev_hands_x = None
        if pose == "handsHips" and ML_JSON.is_file():
            try:
                prev = json.loads(ML_JSON.read_text(encoding="utf-8"))
                pm = ((prev.get("handsHips") or {}).get("meta") or {}).get("metrics") or {}
                prev_hands_x = abs(float((pm.get("rightHand") or {}).get("x") or 0))
            except Exception:
                prev_hands_x = None

        write_ml_recipes(pose, best_recipe, meta)

        if not args.no_patch and best_recipe:
            # Always patch recipe poses; highFive stays library path.
            # handsHips: never regress past gate lateral floor |x| >= 0.16
            do_patch = pose != "highFive"
            if pose == "handsHips":
                m = data.get("bestMetrics") or {}
                rh = m.get("rightHand") or {}
                xa = abs(float(rh.get("x") or 0))
                if xa < 0.16:
                    print(f"SKIP patch handsHips: |x|={xa:.3f} < 0.16 gate floor")
                    do_patch = False
                elif prev_hands_x is not None and prev_hands_x >= 0.16 and xa + 0.01 < prev_hands_x:
                    print(
                        f"SKIP patch handsHips: regress |x| {prev_hands_x:.3f} → {xa:.3f}"
                    )
                    do_patch = False
            if do_patch:
                patch_kinematics_pose(pose, best_recipe)

        summaries.append(
            {
                "pose": pose,
                "bestFitness": best_fit,
                "bestObjectives": data.get("bestObjectives"),
                "bestMetrics": data.get("bestMetrics"),
                "surrogateMae": (surr or {}).get("mae"),
            }
        )

    report = {"poses": summaries, "updated": time.strftime("%Y-%m-%dT%H:%M:%S")}
    (OUT / "ML_REPORT.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    md = ["# ML multi-objective arm calibration", ""]
    for s in summaries:
        md += [
            f"## {s['pose']}",
            f"- fitness: `{s['bestFitness']:.4f}`",
            f"- objectives: `{json.dumps(s.get('bestObjectives'))}`",
            f"- metrics: `{json.dumps(s.get('bestMetrics'))}`",
            f"- surrogate MAE: `{s.get('surrogateMae')}`",
            f"![front](ml_{s['pose']}_best_front.png)",
            f"![side](ml_{s['pose']}_best_sideRight.png)",
            "",
        ]
    (OUT / "ML_REPORT.md").write_text("\n".join(md), encoding="utf-8")
    print("REPORT", OUT / "ML_REPORT.md")

    if not args.skip_gate:
        only = ",".join(["highFive", "fistBump", "wave", "point", "handsHips"])
        gate = [
            sys.executable,
            str(ROOT / "runs" / "arm_gate.py"),
            "--only",
            only,
            "--timeout",
            "150",
        ]
        print("RUN gate", " ".join(gate))
        rc = subprocess.call(gate, cwd=str(ROOT))
        print("gate rc", rc)
        return 0 if worst_fit < 0.8 and rc == 0 else (rc if rc else 2)

    return 0 if worst_fit < 0.8 else 2


if __name__ == "__main__":
    raise SystemExit(main())
