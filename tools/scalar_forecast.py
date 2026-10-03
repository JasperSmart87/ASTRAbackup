#!/usr/bin/env python3
"""
scalar_forecast.py — U4-2 graded scalar forecasts (PLAN_BEYOND_AASI_2026-07-30).

Retire "which outcome label / verb will fire" as the self-model score.
Forecast three graded scalars (critic-style), score with **Brier**:

  1. p_success          — P(this command succeeds)          ∈ [0,1]
  2. p_patch_survives   — P(this patch survives --post)     ∈ [0,1]
  3. expected_delta     — expected capability/eval delta    (clipped to [-1,1],
                          scored as squared error vs actual)

Brier is proper: confident wrongness is punished harder than uncertain
wrongness — the failure mode oracle.py was built to detect.

State: tools/scalar_forecast_state.json (running means by verb).
Log:   tools/prediction_log.jsonl  (additive fields; old columns kept)

Pure stdlib. Safe to import from dream / tests.
"""
from __future__ import annotations

import json
import math
import os
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_TOOLS = Path(__file__).resolve().parent
PROJECT = _TOOLS.parent
STATE_PATH = _TOOLS / "scalar_forecast_state.json"
LOG_PATH = _TOOLS / "prediction_log.jsonl"

# Defaults when no history exists (slightly optimistic, not 0.5-flat forever).
_DEFAULT_P_SUCCESS = 0.55
_DEFAULT_P_PATCH = 0.50
_DEFAULT_DELTA = 0.0
_MIN_SAMPLES_FOR_SKILL = 20



def extract_json_object(text: str) -> Any:
    """Extract first balanced JSON object/array from prose or LLM output."""
    s = (text or "").strip()
    if not s:
        raise json.JSONDecodeError("empty", s, 0)
    if s.startswith("```"):
        lines = s.splitlines()
        lines = [ln for ln in lines if not ln.strip().startswith("```")]
        s = "\n".join(lines).strip()
    try:
        return json.loads(s)
    except json.JSONDecodeError:
        # The whole string was not itself valid JSON -- the ordinary case for
        # an LLM that wrapped its object in prose. That is exactly what the
        # balanced-brace scan below is for, so fall through to it; a genuinely
        # JSON-free string still raises JSONDecodeError a few lines down.
        pass
    start = -1
    for i, ch in enumerate(s):
        if ch in "{[":
            start = i
            break
    if start < 0:
        raise json.JSONDecodeError("no json start", s[:200], 0)
    open_ch = s[start]
    close_ch = "}" if open_ch == "{" else "]"
    depth = 0
    in_str = False
    esc = False
    for j in range(start, len(s)):
        c = s[j]
        if in_str:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
            continue
        if c == '"':
            in_str = True
            continue
        if c == open_ch:
            depth += 1
        elif c == close_ch:
            depth -= 1
            if depth == 0:
                return json.loads(s[start : j + 1])
    raise json.JSONDecodeError("unbalanced json", s[:200], start)


def loads_lenient(text: str, *, label: str = "json") -> Any:
    """json.loads with balanced extract; log raw prefix on failure."""
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        try:
            return extract_json_object(text)
        except Exception as e:
            raw = (text or "")[:200].replace("\n", " ")
            print(
                f"[scalar_forecast.py] suppressed: {e} "
                f"raw[{label}]={raw!r}",
                flush=True,
            )
            raise


def _clamp01(x: float) -> float:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return 0.5
    return max(0.0, min(1.0, v))


def _clamp_delta(x: float) -> float:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return 0.0
    return max(-1.0, min(1.0, v))


def brier(p: float, y: float) -> float:
    """Classic Brier component: (p - y)^2 for y∈{0,1}, p∈[0,1]."""
    return (_clamp01(p) - _clamp01(y)) ** 2


def squared_error(pred: float, actual: float) -> float:
    """Continuous companion for expected_delta (also proper for squared loss)."""
    return (_clamp_delta(pred) - _clamp_delta(actual)) ** 2


def _canon_verb(command_or_verb: str) -> str:
    try:
        import sys
        root = str(PROJECT)
        if root not in sys.path:
            sys.path.insert(0, root)
        from command_model import canonicalize_verb
        v = canonicalize_verb(command_or_verb)
        if v:
            return v
    except Exception as _e:
        print(f"[scalar_forecast.py] suppressed: {_e}", flush=True)
    s = str(command_or_verb or "").strip()
    head = s.split(":", 1)[0].strip().upper()
    return head.split()[0] if head else "UNKNOWN"


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(str(path) + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(str(tmp), str(path))


def load_state(path: Optional[Path] = None) -> Dict[str, Any]:
    p = path or STATE_PATH
    if not p.is_file():
        return {"verbs": {}, "global": _empty_cell(), "n_graded": 0}
    try:
        data = loads_lenient(p.read_text(encoding="utf-8"), label="state")
        if not isinstance(data, dict):
            return {"verbs": {}, "global": _empty_cell(), "n_graded": 0}
        data.setdefault("verbs", {})
        data.setdefault("global", _empty_cell())
        data.setdefault("n_graded", 0)
        return data
    except Exception:
        return {"verbs": {}, "global": _empty_cell(), "n_graded": 0}


def save_state(state: Dict[str, Any], path: Optional[Path] = None) -> None:
    try:
        _atomic_write(path or STATE_PATH, json.dumps(state, indent=2))
    except Exception as _e:
        print(f"[scalar_forecast.py] suppressed: {_e}", flush=True)


def _empty_cell() -> Dict[str, float]:
    return {
        "n": 0.0,
        "success_sum": 0.0,
        "patch_n": 0.0,
        "patch_sum": 0.0,
        "delta_n": 0.0,
        "delta_sum": 0.0,
        "brier_success_sum": 0.0,
        "brier_patch_sum": 0.0,
        "se_delta_sum": 0.0,
        "base_brier_success_sum": 0.0,
        "base_brier_patch_sum": 0.0,
        "base_se_delta_sum": 0.0,
    }


def _cell_for(state: Dict[str, Any], verb: str) -> Dict[str, float]:
    verbs = state.setdefault("verbs", {})
    if verb not in verbs or not isinstance(verbs[verb], dict):
        verbs[verb] = _empty_cell()
    return verbs[verb]


def _rate(sum_v: float, n: float, default: float) -> float:
    if n <= 0:
        return default
    return _clamp01(sum_v / n)


def predict(
    command: str,
    *,
    recent_outcomes: Optional[List[Dict[str, Any]]] = None,
    state: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Forecast the three scalars for this command (no LLM)."""
    st = state if state is not None else load_state()
    verb = _canon_verb(command)
    cell = _cell_for(st, verb)
    g = st.get("global") or _empty_cell()

    p_success = _rate(
        cell.get("success_sum", 0.0) + 0.25 * g.get("success_sum", 0.0),
        cell.get("n", 0.0) + 0.25 * g.get("n", 0.0),
        _DEFAULT_P_SUCCESS,
    )
    # Recent local evidence: last outcomes for this verb
    recent = list(recent_outcomes or [])[-8:]
    if recent:
        hits = 0
        tot = 0
        for r in recent:
            if not isinstance(r, dict):
                continue
            rv = str(r.get("command_verb") or r.get("verb") or "").upper()
            try:
                from command_model import canonicalize_verb
                rv = canonicalize_verb(rv) or rv
            except Exception as _e:
                print(f"[scalar_forecast.py] suppressed: {_e}", flush=True)
            if rv and rv != verb and verb not in rv:
                continue
            tot += 1
            if r.get("success"):
                hits += 1
        if tot >= 2:
            local = hits / float(tot)
            p_success = _clamp01(0.6 * p_success + 0.4 * local)
        # Consecutive failures → lower confidence
        if verb in {"RUN", "PYTHON", "TEST", "EXPERIMENT", "DEBUG", "PATCH"}:
            last2 = [r for r in recent if isinstance(r, dict)][-2:]
            if len(last2) == 2 and all(not r.get("success", True) for r in last2):
                p_success = _clamp01(p_success * 0.45)

    p_patch = _rate(
        cell.get("patch_sum", 0.0) + 0.25 * g.get("patch_sum", 0.0),
        cell.get("patch_n", 0.0) + 0.25 * g.get("patch_n", 0.0),
        _DEFAULT_P_PATCH,
    )
    # Non-patch verbs: forecast "survives" as N/A using prior; still emit a number
    # so the log schema is stable (graded only when applicable).
    is_patchish = verb in {
        "PATCH", "SELF_IMPROVE", "WRITE", "FORGE", "SHADOW_MERGE",
    }
    if not is_patchish:
        p_patch = _DEFAULT_P_PATCH

    exp_delta = _DEFAULT_DELTA
    dn = cell.get("delta_n", 0.0) + 0.25 * g.get("delta_n", 0.0)
    if dn > 0:
        exp_delta = _clamp_delta(
            (cell.get("delta_sum", 0.0) + 0.25 * g.get("delta_sum", 0.0)) / dn
        )

    # Confidence: more samples → more confident (for reporting / weighting).
    n = cell.get("n", 0.0)
    confidence = _clamp01(0.35 + 0.55 * (1.0 - math.exp(-n / 12.0)))

    return {
        "verb": verb,
        "p_success": round(p_success, 4),
        "p_patch_survives": round(p_patch, 4),
        "expected_delta": round(exp_delta, 4),
        "confidence": round(confidence, 4),
        "is_patchish": is_patchish,
        "n_verb": int(n),
    }


def grade(
    forecast: Dict[str, Any],
    *,
    success: bool,
    patch_survived: Optional[bool] = None,
    actual_delta: Optional[float] = None,
    base_rate_success: float = _DEFAULT_P_SUCCESS,
    base_rate_patch: float = _DEFAULT_P_PATCH,
) -> Dict[str, Any]:
    """Score one forecast against realised outcomes. Returns Brier components."""
    y_s = 1.0 if success else 0.0
    p_s = float(forecast.get("p_success", _DEFAULT_P_SUCCESS))
    b_s = brier(p_s, y_s)
    base_s = brier(base_rate_success, y_s)

    out: Dict[str, Any] = {
        "y_success": y_s,
        "brier_success": round(b_s, 6),
        "base_brier_success": round(base_s, 6),
        "brier_patch": None,
        "base_brier_patch": None,
        "se_delta": None,
        "base_se_delta": None,
        "y_patch": None,
        "y_delta": None,
    }

    if patch_survived is not None:
        y_p = 1.0 if patch_survived else 0.0
        p_p = float(forecast.get("p_patch_survives", _DEFAULT_P_PATCH))
        out["y_patch"] = y_p
        out["brier_patch"] = round(brier(p_p, y_p), 6)
        out["base_brier_patch"] = round(brier(base_rate_patch, y_p), 6)

    if actual_delta is not None:
        y_d = _clamp_delta(actual_delta)
        p_d = _clamp_delta(forecast.get("expected_delta", 0.0))
        out["y_delta"] = y_d
        out["se_delta"] = round(squared_error(p_d, y_d), 6)
        out["base_se_delta"] = round(squared_error(0.0, y_d), 6)  # predict-zero baseline

    # Aggregate proper score (mean of available components)
    parts = [out["brier_success"]]
    if out["brier_patch"] is not None:
        parts.append(out["brier_patch"])
    if out["se_delta"] is not None:
        parts.append(out["se_delta"])
    base_parts = [out["base_brier_success"]]
    if out["base_brier_patch"] is not None:
        base_parts.append(out["base_brier_patch"])
    if out["base_se_delta"] is not None:
        base_parts.append(out["base_se_delta"])
    out["brier"] = round(sum(parts) / len(parts), 6)
    out["base_brier"] = round(sum(base_parts) / len(base_parts), 6)
    return out


def update_state(
    state: Dict[str, Any],
    forecast: Dict[str, Any],
    graded: Dict[str, Any],
    *,
    success: bool,
    patch_survived: Optional[bool] = None,
    actual_delta: Optional[float] = None,
) -> Dict[str, Any]:
    """Update running means / Brier sums after one graded cycle."""
    verb = str(forecast.get("verb") or "UNKNOWN")
    cell = _cell_for(state, verb)
    g = state.setdefault("global", _empty_cell())

    for c in (cell, g):
        c["n"] = float(c.get("n", 0.0)) + 1.0
        c["success_sum"] = float(c.get("success_sum", 0.0)) + (1.0 if success else 0.0)
        c["brier_success_sum"] = float(c.get("brier_success_sum", 0.0)) + float(
            graded.get("brier_success") or 0.0
        )
        c["base_brier_success_sum"] = float(c.get("base_brier_success_sum", 0.0)) + float(
            graded.get("base_brier_success") or 0.0
        )
        if patch_survived is not None:
            c["patch_n"] = float(c.get("patch_n", 0.0)) + 1.0
            c["patch_sum"] = float(c.get("patch_sum", 0.0)) + (
                1.0 if patch_survived else 0.0
            )
            c["brier_patch_sum"] = float(c.get("brier_patch_sum", 0.0)) + float(
                graded.get("brier_patch") or 0.0
            )
            c["base_brier_patch_sum"] = float(c.get("base_brier_patch_sum", 0.0)) + float(
                graded.get("base_brier_patch") or 0.0
            )
        if actual_delta is not None:
            c["delta_n"] = float(c.get("delta_n", 0.0)) + 1.0
            c["delta_sum"] = float(c.get("delta_sum", 0.0)) + _clamp_delta(actual_delta)
            c["se_delta_sum"] = float(c.get("se_delta_sum", 0.0)) + float(
                graded.get("se_delta") or 0.0
            )
            c["base_se_delta_sum"] = float(c.get("base_se_delta_sum", 0.0)) + float(
                graded.get("base_se_delta") or 0.0
            )

    state["n_graded"] = int(state.get("n_graded", 0) or 0) + 1
    state["verbs"][verb] = cell
    state["global"] = g
    return state


def skill_summary(state: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Brier skill vs base-rate baseline. Positive = better than predicting the mean."""
    st = state if state is not None else load_state()
    g = st.get("global") or _empty_cell()
    n = float(g.get("n", 0.0) or 0.0)
    if n <= 0:
        return {
            "n": 0,
            "mean_brier_success": None,
            "mean_base_brier_success": None,
            "skill_success": None,
            "ready": False,
        }
    mean_b = float(g.get("brier_success_sum", 0.0)) / n
    mean_base = float(g.get("base_brier_success_sum", 0.0)) / n
    skill = None
    if mean_base > 1e-12:
        skill = round(1.0 - (mean_b / mean_base), 4)
    out = {
        "n": int(n),
        "mean_brier_success": round(mean_b, 6),
        "mean_base_brier_success": round(mean_base, 6),
        "skill_success": skill,
        "ready": n >= _MIN_SAMPLES_FOR_SKILL,
    }
    pn = float(g.get("patch_n", 0.0) or 0.0)
    if pn > 0:
        mb = float(g.get("brier_patch_sum", 0.0)) / pn
        mbb = float(g.get("base_brier_patch_sum", 0.0)) / pn
        out["mean_brier_patch"] = round(mb, 6)
        out["skill_patch"] = (
            round(1.0 - mb / mbb, 4) if mbb > 1e-12 else None
        )
    dn = float(g.get("delta_n", 0.0) or 0.0)
    if dn > 0:
        mse = float(g.get("se_delta_sum", 0.0)) / dn
        base_mse = float(g.get("base_se_delta_sum", 0.0)) / dn
        out["mean_se_delta"] = round(mse, 6)
        out["skill_delta"] = (
            round(1.0 - mse / base_mse, 4) if base_mse > 1e-12 else None
        )
    return out


def log_cycle(
    command: str,
    *,
    predicted_label: str = "",
    actual_label: str = "",
    success: bool,
    recent_outcomes: Optional[List[Dict[str, Any]]] = None,
    patch_survived: Optional[bool] = None,
    actual_delta: Optional[float] = None,
    log_path: Optional[Path] = None,
    state_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Predict → grade → update state → append prediction_log row. Never raises."""
    try:
        st = load_state(state_path)
        # Base rates for baseline Brier (global)
        g = st.get("global") or _empty_cell()
        br_s = _rate(g.get("success_sum", 0.0), g.get("n", 0.0), _DEFAULT_P_SUCCESS)
        br_p = _rate(g.get("patch_sum", 0.0), g.get("patch_n", 0.0), _DEFAULT_P_PATCH)

        fc = predict(command, recent_outcomes=recent_outcomes, state=st)
        # Only grade patch channel when applicable
        ps = patch_survived
        if not fc.get("is_patchish"):
            ps = None
        gr = grade(
            fc,
            success=success,
            patch_survived=ps,
            actual_delta=actual_delta,
            base_rate_success=br_s,
            base_rate_patch=br_p,
        )
        st = update_state(
            st, fc, gr,
            success=success,
            patch_survived=ps,
            actual_delta=actual_delta,
        )
        save_state(st, state_path)

        try:
            from command_model import canonicalize_verb as _cv
            verb = _cv(command) or fc.get("verb")
        except Exception:
            verb = fc.get("verb")

        record = {
            "ts": time.time(),
            "verb": verb,
            # Legacy category channel (kept for back-compat readers)
            "predicted": predicted_label,
            "actual": actual_label,
            "correct": bool(predicted_label) and predicted_label == actual_label,
            # U4-2 scalar channel
            "schema": "u4_2_scalars",
            "p_success": fc["p_success"],
            "p_patch_survives": fc["p_patch_survives"],
            "expected_delta": fc["expected_delta"],
            "confidence": fc["confidence"],
            "y_success": gr["y_success"],
            "y_patch": gr.get("y_patch"),
            "y_delta": gr.get("y_delta"),
            "brier_success": gr["brier_success"],
            "brier_patch": gr.get("brier_patch"),
            "se_delta": gr.get("se_delta"),
            "brier": gr["brier"],
            "base_brier": gr["base_brier"],
            "success": bool(success),
        }
        path = log_path or LOG_PATH
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        return {"forecast": fc, "graded": gr, "record": record, "skill": skill_summary(st)}
    except Exception as e:
        return {"error": f"{type(e).__name__}: {e}"}


def accuracy_block(log_path: Optional[Path] = None, state_path: Optional[Path] = None) -> str:
    """Prompt block: Brier skill + recent trajectory (replaces pure label accuracy)."""
    try:
        skill = skill_summary(load_state(state_path))
        path = log_path or LOG_PATH
        recent_bits = []
        if path.is_file():
            # tail last ~8KB; drop partial first line after seek (mid-JSON)
            with open(path, "rb") as fh:
                fh.seek(0, 2)
                size = fh.tell()
                fh.seek(max(0, size - 8192))
                raw = fh.read().decode("utf-8", errors="replace")
            if size > 8192:
                _nl = raw.find(chr(10))
                if _nl >= 0:
                    raw = raw[_nl + 1 :]
            rows = []
            for line in raw.splitlines():
                line = line.strip()
                if not line or line[0] not in "{[":
                    continue
                try:
                    rows.append(loads_lenient(line, label="log_line"))
                except Exception as _e:
                    print(f"[scalar_forecast.py] suppressed: {_e}", flush=True)
            last = rows[-8:]
            for r in last:
                if r.get("schema") == "u4_2_scalars" and r.get("brier") is not None:
                    ok = "✓" if float(r.get("brier", 1)) < float(r.get("base_brier", 1)) else "·"
                    recent_bits.append(ok)
                elif "correct" in r:
                    recent_bits.append("✓" if r.get("correct") else "✗")

        n = skill.get("n") or 0
        if n <= 0 and not recent_bits:
            return ""
        parts = [f"SCALAR FORECAST (U4-2): n={n}"]
        if skill.get("mean_brier_success") is not None:
            parts.append(
                f"mean_brier_success={skill['mean_brier_success']:.4f}"
                f" base={skill['mean_base_brier_success']:.4f}"
            )
        if skill.get("skill_success") is not None:
            sk = skill["skill_success"]
            flag = "skill>0" if sk > 0 else "skill≤0"
            parts.append(f"Brier_skill={sk:+.3f} ({flag})")
        if skill.get("ready"):
            parts.append("ready")
        else:
            parts.append(f"warm-up ({_MIN_SAMPLES_FOR_SKILL - n} to skill gate)" if n < _MIN_SAMPLES_FOR_SKILL else "")
        if recent_bits:
            parts.append("last: " + "".join(recent_bits))
        return "PREDICTION ACCURACY: " + " — ".join(p for p in parts if p)
    except Exception:
        return ""


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv: Optional[List[str]] = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="ASTRA U4-2 scalar forecasts")
    ap.add_argument("--summary", action="store_true")
    ap.add_argument("--json", dest="json_out", action="store_true")
    args = ap.parse_args(argv)
    sk = skill_summary()
    if args.json_out:
        print(json.dumps(sk, indent=2))
    else:
        print(
            f"scalar_forecast n={sk.get('n')} "
            f"brier_success={sk.get('mean_brier_success')} "
            f"skill={sk.get('skill_success')} ready={sk.get('ready')}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
