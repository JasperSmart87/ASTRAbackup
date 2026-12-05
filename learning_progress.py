"""Per-inquiry learning progress as facts.

Oudeyer, Kaplan, and Hafner, IEEE TAMD 2007, https://doi.org/10.1109/TAMD.2007.901656
(learning progress is the drop in prediction error). Gottlieb, Oudeyer, Lopes,
and Baranes, Trends in Cognitive Sciences 2013, https://doi.org/10.1016/j.tics.2013.09.001.
Schmidhuber, https://arxiv.org/abs/0812.4360. Lehman and Stanley, novelty in
behaviour rather than parameters, https://doi.org/10.1162/EVCO_a_00025.
Wang et al., Voyager, https://arxiv.org/abs/2305.16291. Shinn et al., Reflexion,
https://arxiv.org/abs/2303.11366. Xu et al. 2022, cited in reappraise.py, on
fading repeated facts. Hope / Sleep, https://arxiv.org/abs/2606.03979.

Nothing here settles a claim, archives a project, or writes a sentence she is
expected to copy. Every switch is off unless it is exactly ``1``.
"""

from __future__ import annotations

import json
import os
import re
from typing import Any

PARENT = "ASTRA_LEARNING_PROGRESS"
RECALL = "ASTRA_LEARNING_PROGRESS_RECALL"
PROBE = "ASTRA_LEARNING_PROGRESS_PROBE"
REAPPRAISE = "ASTRA_LEARNING_PROGRESS_REAPPRAISE"
CRITERION = "ASTRA_CLAIM_CRITERION"
MIGRATE = "ASTRA_CLAIM_CRITERION_MIGRATE"
SCOPE = "ASTRA_INQUIRY_SCOPE"
NOVELTY = "ASTRA_NOVELTY_INFORMATION_GAIN"
NOVELTY_BLOCK = "ASTRA_NOVELTY_IG_BLOCK"
META = "ASTRA_INQUIRY_META"

_ALIASES = {
    "dim": "dim",
    "box_dim": "dim",
    "box_count_dimension": "dim",
    "dimension": "dim",
}
_KNOBS = {"n_points", "n", "order", "noise_scale", "seed", "k_max", "k_min"}
_OPEN = {"hypothesis", "uncertain"}
_RELATIONS = {"approx", "eq", "lt", "gt", "between", "abs_delta_lt"}
_CLAUSE = re.compile(
    r"CRITERION:\s*(?P<quantity>[A-Za-z_][\w]*)\s+"
    r"(?P<relation>approx|eq|lt|gt|between|abs_delta_lt)\s+"
    r"(?P<target>-?\d+(?:\.\d+)?)"
    r"(?:\s+tol\s+(?P<tol>\d+(?:\.\d+)?))?"
    r"(?:\s+when\s+(?P<cond>[^|\n]+))?"
    r"(?:\s*\|\s*(?P<words>.+))?$",
    re.I,
)
_PAIR = re.compile(r"\b([A-Za-z_][\w]*)\s*=\s*(-?\d+(?:\.\d+)?)")
_FORBIDDEN = "VERIFY, keep measuring, or switch"


def on(name: str) -> bool:
    return os.environ.get(name, "0").strip() == "1"


def _median(values: list[float]) -> float:
    ordered = sorted(values)
    count = len(ordered)
    mid = count // 2
    if count % 2:
        return float(ordered[mid])
    return (float(ordered[mid - 1]) + float(ordered[mid])) / 2.0


def _mad(values: list[float]) -> float:
    if not values:
        return 0.0
    center = _median(values)
    return _median([abs(value - center) for value in values])


def walk(values: list[float]) -> list[dict[str, Any]]:
    """One step per value. Prediction is the median of the earlier values."""
    rows: list[dict[str, Any]] = []
    residuals: list[float] = []
    progress: list[float] = []
    for index, value in enumerate(values):
        value = float(value)
        if index == 0:
            rows.append({"t": 0, "x": value, "pred": None, "s": None, "p": None, "ratio": None})
            continue
        previous = [float(item) for item in values[:index]]
        prediction = _median(previous)
        residual = value - prediction
        value_scale = 1.4826 * _mad(previous) if len(previous) >= 2 else 0.0
        residual_scale = 1.4826 * _mad(residuals) if len(residuals) >= 3 else 0.0
        floor = 1e-4 * max(abs(prediction), 1.0)
        scale = max(value_scale, residual_scale, floor)
        surprise = abs(residual) / scale if scale else None
        step = None
        if residuals:
            step = abs(residuals[-1]) - abs(residual)
        ratio = None
        if step is not None:
            points = progress + [step]
            if len(points) >= 4:
                half = len(points) // 2
                early = points[:half]
                late = points[half:]
                early_mean = sum(abs(item) for item in early) / len(early)
                late_mean = sum(abs(item) for item in late) / len(late)
                ratio = (late_mean / early_mean) if early_mean else None
        rows.append({
            "t": index,
            "x": value,
            "pred": prediction,
            "s": surprise,
            "p": step,
            "ratio": ratio,
        })
        residuals.append(residual)
        if step is not None:
            progress.append(step)
    return rows


def annotate(values: list[float]) -> dict[str, Any]:
    series = walk(values)
    surprises = [(row["t"], row["s"]) for row in series if row["t"] >= 3 and row["s"] is not None]
    first = next((index for index, surprise in surprises if surprise <= 1), None)
    trailing = 0
    for row in reversed(series):
        if row["t"] < 3 or row["s"] is None or row["s"] > 1:
            break
        trailing += 1
    last = series[-1] if series else {}
    return {
        "n": len(values),
        "values": [float(value) for value in values],
        "series": series,
        "first_index_predicted_after_warmup3": first,
        "trailing_predicted_count": trailing,
        "last_s": last.get("s"),
        "last_ratio": last.get("ratio"),
    }


def canonical_quantity(name: str) -> str | None:
    key = str(name or "").strip().lower()
    if key in _KNOBS:
        return None
    return _ALIASES.get(key, key if key else None)


def measurements_from_text(text: str) -> dict[str, float]:
    found: dict[str, float] = {}
    for name, raw in _PAIR.findall(str(text or "")):
        quantity = canonical_quantity(name)
        if quantity is None:
            continue
        found[quantity] = float(raw)
    return found


def series_from_evidence(rows: list[dict[str, Any]], quantity: str) -> list[dict[str, Any]]:
    """Comparable outcome values. Knobs are not a series. Name-only rows are skipped."""
    points = []
    wanted = canonical_quantity(quantity) or quantity
    for row in rows:
        if not isinstance(row, dict) or row.get("kind") not in (None, "experiment"):
            continue
        measured: dict[str, float] = {}
        provenance = row.get("provenance") if isinstance(row.get("provenance"), dict) else {}
        for source in (provenance.get("measurements"), (provenance.get("execution_receipt") or {}).get("measurements") if isinstance(provenance.get("execution_receipt"), dict) else None):
            if isinstance(source, dict):
                for name, value in source.items():
                    quantity_name = canonical_quantity(str(name))
                    if quantity_name and isinstance(value, (int, float)) and not isinstance(value, bool):
                        measured[quantity_name] = float(value)
        if not measured:
            measured = measurements_from_text(str(row.get("result") or "") + "\n" + str(row.get("ref") or ""))
        if wanted not in measured:
            continue
        points.append({"value": measured[wanted], "ts": row.get("ts"), "run_id": row.get("run_id")})
    points.sort(key=lambda item: (item["ts"] is None, item["ts"] or 0))
    return points


def _fmt(value: float | None, digits: int = 3) -> str:
    if value is None:
        return ""
    return f"{value:.{digits}f}".rstrip("0").rstrip(".")


def fact_line(claim_id: str, quantity: str, values: list[float], when: list[str] | None = None, experiment_rows: int | None = None) -> str:
    """A fact about one series. Not an instruction."""
    if not values:
        if experiment_rows and experiment_rows > 1:
            return f"{claim_id} has {experiment_rows} experiment rows and no comparable {quantity} value."
        return f"{claim_id} has no comparable measurements yet."
    if len(values) == 1:
        if experiment_rows and experiment_rows > 1:
            return f"{claim_id} has {experiment_rows} experiment rows but only one comparable {quantity} value."
        return f"{claim_id} {quantity}: one measurement, {_fmt(values[0], 6)}."
    report = annotate(values)
    last = report["series"][-1]
    span = ""
    if when and len(when) >= 2:
        span = f", {when[0].replace(' GMT', '')}–{when[-1].replace(' GMT', '')}"
    typical = ""
    if report["trailing_predicted_count"]:
        typical = f" last {report['trailing_predicted_count']} were typical given earlier scatter (surprise {_fmt(last.get('s'))})"
    ratio = ""
    if last.get("ratio") is not None:
        ratio = f"; late/early progress ratio {_fmt(last.get('ratio'), 2)}"
    return (
        f"{claim_id} {quantity} ({len(values)} measurements{span}):"
        f"{typical or ' latest surprise ' + _fmt(last.get('s'))}{ratio}."
    )


def recall_block(project: dict[str, Any] | None, claims: list[dict[str, Any]] | None = None) -> str:
    """Facts for the research prompt. Empty unless both recall switches are on."""
    if not on(PARENT) or not on(RECALL):
        return ""
    lines = []
    for claim in claims or []:
        if not isinstance(claim, dict):
            continue
        claim_id = str(claim.get("id") or "")
        experiment_n = 0
        bag: dict[str, list[float]] = {}
        for row in claim.get("evidence") or []:
            if isinstance(row, dict) and row.get("kind") == "experiment":
                experiment_n += 1
        for row in claim.get("evidence") or []:
            if not isinstance(row, dict):
                continue
            text = str(row.get("result") or "") + "\n" + str(row.get("ref") or "")
            provenance = row.get("provenance") if isinstance(row.get("provenance"), dict) else {}
            measured = {}
            for source in (provenance.get("measurements"),):
                if isinstance(source, dict):
                    for name, value in source.items():
                        quantity = canonical_quantity(str(name))
                        if quantity and isinstance(value, (int, float)) and not isinstance(value, bool):
                            measured[quantity] = float(value)
            if not measured:
                measured = measurements_from_text(text)
            for quantity, value in measured.items():
                bag.setdefault(quantity, []).append(value)
        if not bag:
            if str(claim.get("status") or "") in _OPEN:
                lines.append(fact_line(claim_id, "measurement", [], experiment_rows=experiment_n))
            continue
        for quantity, values in bag.items():
            lines.append(fact_line(claim_id, quantity, values, experiment_rows=experiment_n))
    if on(SCOPE) and claims is not None:
        native, carried = split_open(claims, project)
        lines.append(f"this inquiry: {len(native)} open claim; scientific record: {len(carried)} other open claims.")
    text = "\n".join(line for line in lines if line)
    if _FORBIDDEN in text:
        raise RuntimeError("recall block contained a scripted choice")
    return text


def split_open(claims: list[dict[str, Any]], project: dict[str, Any] | None = None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Claims of this inquiry, then carried historical opens."""
    live = str((project or {}).get("claim_id") or "")
    native, carried = [], []
    for claim in claims:
        if str(claim.get("status") or "") not in _OPEN:
            continue
        meta = claim.get("meta") if isinstance(claim.get("meta"), dict) else {}
        if str(claim.get("id") or "") == live or not meta.get("carried_across_rotation"):
            native.append(claim)
        else:
            carried.append(claim)
    return native, carried


def scoped_open_count(claims: list[dict[str, Any]], project: dict[str, Any] | None = None) -> int:
    if not on(SCOPE):
        return sum(1 for claim in claims if str(claim.get("status") or "") in _OPEN)
    return len(split_open(claims, project)[0])


def parse_criterion(command: str) -> dict[str, Any]:
    """Her structured clause, or unknown. Absent fields are not filled in."""
    if os.environ.get("ASTRA_CLAIM_CRITERION_DEVIATE", "0").strip() == "1":
        import live_gaps
        found = live_gaps.deviate_criterion(command)
        if found:
            return found
    match = _CLAUSE.search(str(command or "").strip())
    if not match:
        return {"status": "unknown"}
    quantity = canonical_quantity(match.group("quantity")) or match.group("quantity")
    relation = match.group("relation").lower()
    if relation not in _RELATIONS:
        return {"status": "unknown"}
    criterion: dict[str, Any] = {
        "status": "stated",
        "quantity": quantity,
        "relation": relation,
        "target": float(match.group("target")),
    }
    if match.group("tol"):
        criterion["tolerance"] = float(match.group("tol"))
    if match.group("cond"):
        conditions = {}
        for name, raw in _PAIR.findall(match.group("cond")):
            conditions[name] = float(raw)
        if conditions:
            criterion["conditions"] = conditions
    if match.group("words") and match.group("words").strip():
        criterion["her_words"] = match.group("words").strip()
    return criterion


def migrate_claim(claim: dict[str, Any]) -> dict[str, Any]:
    """Mark an existing claim unknown. Never invent a target or her words."""
    if not on(CRITERION) or not on(MIGRATE):
        return claim
    current = claim.get("criterion") if isinstance(claim.get("criterion"), dict) else {}
    if current.get("status") == "stated":
        return claim
    claim["criterion"] = {"status": "unknown"}
    return claim


def criterion_fact(claim: dict[str, Any]) -> str:
    criterion = claim.get("criterion") if isinstance(claim.get("criterion"), dict) else {}
    if criterion.get("status") == "stated":
        return ""
    claim_id = str(claim.get("id") or "this claim")
    return f"{claim_id} has no settle criterion of hers yet."


def _quantity_value(measurements: dict[str, Any], quantity: str) -> float | None:
    wanted = canonical_quantity(quantity) or quantity
    for name, value in measurements.items():
        if canonical_quantity(str(name)) == wanted and isinstance(value, (int, float)) and not isinstance(value, bool):
            return float(value)
    return None


def judge_criterion(claim_text: str, measurements: dict[str, Any], criterion: dict[str, Any] | None) -> str | None:
    """Her stated criterion only. Unknown and off both return None."""
    if not on(CRITERION) or not isinstance(criterion, dict) or criterion.get("status") != "stated":
        return None
    if not isinstance(measurements, dict):
        return None
    value = _quantity_value(measurements, str(criterion.get("quantity") or ""))
    if value is None:
        return None
    relation = str(criterion.get("relation") or "")
    target = criterion.get("target")
    tolerance = criterion.get("tolerance")
    if not isinstance(target, (int, float)):
        return None
    target = float(target)
    if relation == "eq":
        ok = value == target
    elif relation == "approx":
        span = float(tolerance) if isinstance(tolerance, (int, float)) else abs(target) * 0.02
        ok = abs(value - target) <= span
    elif relation == "lt":
        ok = value < target
    elif relation == "gt":
        ok = value > target
    elif relation == "abs_delta_lt":
        span = float(tolerance) if isinstance(tolerance, (int, float)) else None
        if span is None:
            return None
        ok = abs(value - target) < span
    elif relation == "between":
        span = float(tolerance) if isinstance(tolerance, (int, float)) else None
        if span is None:
            return None
        ok = abs(value - target) <= span
    else:
        return None
    del claim_text
    return "supported" if ok else "refuted"


def outcome_novel(prior: list[float], new_value: float) -> bool:
    """After three earlier points, a typical result (surprise at most 1) is not a new outcome."""
    if not on(NOVELTY):
        return True
    if len(prior) < 3:
        return True
    surprise = walk(list(prior) + [float(new_value)])[-1]["s"]
    if surprise is None:
        return True
    return surprise > 1


def information_gain_fact(prior: list[float], new_value: float) -> str:
    if not on(NOVELTY) or len(prior) < 3:
        return ""
    surprise = walk(list(prior) + [float(new_value)])[-1]["s"]
    earlier = ", ".join(_fmt(value, 6) for value in prior[-4:])
    return f"prior values {earlier}; this value {_fmt(float(new_value), 6)}; surprise {_fmt(surprise)}."


def moment_payload(claim_id: str, quantity: str, values: list[float], when: list[str] | None = None) -> dict[str, Any]:
    report = annotate(values) if values else {"n": 0, "last_s": None, "last_ratio": None, "series": []}
    last = report["series"][-1] if report["series"] else {}
    return {
        "kind": "learning_progress",
        "dedup_key": f"tl-lp:{claim_id}:{quantity}:{len(values)}",
        "claim_id": claim_id,
        "quantity": quantity,
        "n": len(values),
        "last_values": [float(value) for value in values[-4:]],
        "last_surprise": last.get("s"),
        "progress_ratio": last.get("ratio"),
        "when": list(when or []),
    }


def inquiry_outcome(
    *,
    title: str,
    claim_ids: list[str],
    reason: str = "",
    scoped_open: int | None = None,
    scoped_resolved: int | None = None,
    progress: list[dict[str, Any]] | None = None,
    next_command: str = "",
) -> dict[str, Any]:
    """What happened. Her next command is recorded only if she issued one."""
    return {
        "kind": "inquiry_outcome",
        "dedup_key": "tl-inquiry:" + str(title),
        "title": title,
        "claim_ids": list(claim_ids),
        "reason": reason,
        "scoped_open": scoped_open,
        "scoped_resolved": scoped_resolved,
        "progress": list(progress or []),
        "next_command": next_command,
    }


def sleep_line(claims: list[dict[str, Any]] | None = None) -> str:
    """One factual line. Does not replace 'learning not evaluated'."""
    if not on(PARENT) or not on(META):
        return ""
    if not claims:
        return ""
    return recall_block({}, claims).split("\n", 1)[0]


def reappraise_fact(claim_id: str, quantity: str, values: list[float]) -> str:
    """A rare third-person fact. Empty unless a surprise exists. Includes nothing as an option."""
    if not on(PARENT) or not on(REAPPRAISE) or len(values) < 2:
        return ""
    last = walk(values)[-1]
    if last.get("s") is None:
        return ""
    return (
        f"{claim_id} {quantity}: surprise {_fmt(last.get('s'))}, "
        f"progress ratio {_fmt(last.get('ratio'), 2) or 'not defined'}. "
        f"options: record it, leave it, nothing."
    )
