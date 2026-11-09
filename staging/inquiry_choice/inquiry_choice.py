"""A choice when one claim's experiments have stopped moving.

Every switch defaults off. Nothing here resolves a claim, blocks EXPERIMENT,
or invents a ``@C#`` binding. The caller decides whether to show the text.
"""

from __future__ import annotations

import json
import os
import re
from typing import Any

INQUIRY = "ASTRA_INQUIRY_CHOICE"
INQUIRY_K = "ASTRA_INQUIRY_CHOICE_K"
INQUIRY_T = "ASTRA_INQUIRY_CHOICE_T"
INQUIRY_SNOOZE = "ASTRA_INQUIRY_CHOICE_SNOOZE"
FAMILY = "ASTRA_FAMILY_RETUNE"
FAMILY_BLOCK = "ASTRA_FAMILY_RETUNE_BLOCK"
PENDING = "ASTRA_EVIDENCE_PENDING"
BIND_PROMPT = "ASTRA_BIND_PROMPT"
COMPOUND = "ASTRA_JUDGE_COMPOUND"
PER_PROJECT = "ASTRA_INQUIRY_PER_PROJECT"

_DRIFT = re.compile(r"drift_from_1\.59\s*[=:]\s*(-?\d+(?:\.\d+)?)", re.I)
_DRIFT_WORD = re.compile(r"\bdrift\s*[=:]\s*(-?\d+(?:\.\d+)?)", re.I)
_N_POINTS = re.compile(r"\b(?:n_points|n)\s*[=:]\s*(\d+(?:\.\d+)?)", re.I)
_COMPOUND = re.compile(
    r"deviate by less than\s+([0-9.]+)\s+from\s+(?:its\s+theoretical\s+value\s*)?\(?~?\s*([0-9.]+)",
    re.I,
)
_STOP = frozenset({
    "that", "this", "with", "from", "have", "been", "will", "into", "than",
    "less", "more", "under", "when", "what", "which", "their", "there", "these",
    "would", "could", "should", "about", "claim", "value", "same", "only",
})
_PREFER = ("betti", "menger", "helix")
_TWIN = ("koch", "sierpinski", "carpet", "boxcounting", "box")


def on(name: str, default: str = "0") -> bool:
    """True only when the variable is exactly ``1``. The default is off."""
    return os.environ.get(name, default).strip() == "1"


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, str(default)))
    except (TypeError, ValueError):
        return default


def _float_env(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, str(default)))
    except (TypeError, ValueError):
        return default


def thresholds() -> tuple[int, float, int]:
    return (
        _int_env(INQUIRY_K, 3),
        _float_env(INQUIRY_T, 0.05),
        _int_env(INQUIRY_SNOOZE, 20),
    )


def parse_drift(result: Any) -> float | None:
    text = result if isinstance(result, str) else json.dumps(result, ensure_ascii=False)
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        data = None
    if isinstance(data, dict) and "drift_from_1.59" in data:
        try:
            return float(data["drift_from_1.59"])
        except (TypeError, ValueError):
            return None
    match = _DRIFT.search(text) or _DRIFT_WORD.search(text)
    if not match:
        return None
    try:
        return float(match.group(1))
    except ValueError:
        return None


def parse_n_points(result: Any) -> float | None:
    text = result if isinstance(result, str) else json.dumps(result, ensure_ascii=False)
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        data = None
    if isinstance(data, dict):
        for key in ("n_points", "n"):
            if key in data:
                try:
                    return float(data[key])
                except (TypeError, ValueError):
                    return None
    match = _N_POINTS.search(text)
    if not match:
        return None
    try:
        return float(match.group(1))
    except ValueError:
        return None


def experiment_measurements(claim: dict[str, Any]) -> list[dict[str, Any]]:
    """Experiment-kind rows in time order, with a parsed drift when the text has one."""
    rows = []
    for row in claim.get("evidence") or []:
        if not isinstance(row, dict) or row.get("kind") != "experiment":
            continue
        result = row.get("result") if row.get("result") not in (None, "") else row.get("ref")
        item = {
            "ts": row.get("ts"),
            "run_id": row.get("run_id"),
            "result": result if isinstance(result, str) else json.dumps(result or ""),
            "drift": parse_drift(result),
            "n_points": parse_n_points(result),
        }
        rows.append(item)
    rows.sort(key=lambda item: (item["ts"] is None, item["ts"] or 0))
    return rows


def _consistent(rows: list[dict[str, Any]], k: int, tolerance: float) -> list[dict[str, Any]]:
    """The last K experiment rows whose drift is under the tolerance, if there are K."""
    qualified = [row for row in rows if isinstance(row.get("drift"), float) and row["drift"] < tolerance]
    if len(qualified) < k:
        return []
    window = qualified[-k:]
    drifts = [row["drift"] for row in window]
    if max(drifts) - min(drifts) > tolerance:
        return []
    return window


def saturated(rows: list[dict[str, Any]], k: int | None = None, tolerance: float | None = None) -> bool:
    default_k, default_t, _snooze = thresholds()
    return bool(_consistent(rows, default_k if k is None else k, default_t if tolerance is None else tolerance))


def _words(text: str) -> set[str]:
    return {
        token for token in re.findall(r"[a-z]{4,}", str(text or "").lower())
        if token not in _STOP
    }


def _jaccard(left: set[str], right: set[str]) -> float:
    if not left and not right:
        return 0.0
    return len(left & right) / float(len(left | right))


def parked_ids(stuck: dict[str, Any] | None) -> set[str]:
    parked = (stuck or {}).get("parked") or {}
    if not isinstance(parked, dict):
        return set()
    return {str(claim_id) for claim_id in parked}


def choose_alternative(
    claims: list[dict[str, Any]],
    current_text: str,
    stuck: dict[str, Any] | None = None,
    tool_words: set[str] | None = None,
    current_id: str = "",
) -> dict[str, Any] | None:
    """Oldest open claim that is not a near-copy and not parked.

    Betti, Menger, and helix questions come before another Koch or Sierpinski
    dimension twin when one of them is available.
    """
    banned = parked_ids(stuck)
    current_words = _words(current_text)
    ranked: list[tuple[int, int, dict[str, Any]]] = []
    order = 0
    for claim in claims:
        order += 1
        claim_id = str(claim.get("id") or "")
        if not claim_id or claim_id == current_id or claim_id in banned:
            continue
        words = _words(str(claim.get("text") or ""))
        if not words or _jaccard(words, current_words) >= 0.6:
            continue
        if tool_words is not None and not (words & {word.lower() for word in tool_words}):
            continue
        prefer = 0 if any(word in words for word in _PREFER) else 1
        if prefer == 1 and any(word in words for word in _TWIN):
            prefer = 2
        ranked.append((prefer, order, claim))
    if not ranked:
        return None
    ranked.sort(key=lambda item: (item[0], item[1]))
    return ranked[0][2]


def choice_text(
    claim: dict[str, Any],
    window: list[dict[str, Any]],
    alternative: dict[str, Any] | None,
    tolerance: float,
) -> str:
    claim_id = str(claim.get("id") or "this claim")
    bits = []
    for row in window:
        drift = row.get("drift")
        n_points = row.get("n_points")
        if isinstance(n_points, float):
            shown = str(int(n_points)) if n_points.is_integer() else str(n_points)
            bits.append(f"n_points={shown} drift {drift}")
        else:
            bits.append(f"drift {drift}")
    latest = window[-1].get("drift")
    other = str((alternative or {}).get("id") or "another open claim a tool can test")
    confidence = claim.get("confidence")
    return (
        f"{claim_id} has {len(window)} consistent experiment results: "
        f"{'; '.join(bits)}. The measured drift from 1.59 stayed under {tolerance} "
        f"(latest: {latest}). Confidence is already {confidence}. "
        f"The automatic judge cannot parse this claim because it states three numbers, "
        f"so RECORD has not been able to settle it; VERIFY would settle from that confidence. "
        f"Resolve it (VERIFY {claim_id}), keep measuring, or switch to {other} "
        f"(the oldest open claim a real tool can test that is not a near-duplicate of {claim_id} "
        f"and is not parked in claim_stuck)?"
    )


def consider(
    claim: dict[str, Any],
    rows: list[dict[str, Any]] | None = None,
    *,
    cycle: int = 0,
    state: dict[str, Any] | None = None,
    open_claims: list[dict[str, Any]] | None = None,
    stuck: dict[str, Any] | None = None,
    tool_words: set[str] | None = None,
) -> dict[str, Any]:
    """Whether to show the choice on this cycle. Does not settle or archive."""
    k, tolerance, snooze = thresholds()
    measured = list(rows if rows is not None else experiment_measurements(claim))
    current = dict(state or {})
    window = _consistent(measured, k, tolerance)
    if not on(INQUIRY) or not window:
        return {"show": False, "text": "", "state": current, "window": window}
    answer = current.get("answer")
    if answer in {"verify", "switch"}:
        return {"show": False, "text": "", "state": current, "window": window}
    if cycle < int(current.get("snooze_until") or 0):
        return {"show": False, "text": "", "state": current, "window": window}
    alternative = choose_alternative(
        list(open_claims or []),
        str(claim.get("text") or ""),
        stuck,
        tool_words,
        str(claim.get("id") or ""),
    )
    text = choice_text(claim, window, alternative, tolerance)
    current["last_shown_cycle"] = cycle
    current["snooze_until"] = cycle + snooze
    current["shows"] = int(current.get("shows") or 0) + 1
    return {"show": True, "text": text, "state": current, "window": window, "alternative": alternative}


def parse_choice(text: str, claim_id: str = "C29") -> dict[str, Any] | None:
    raw = str(text or "").strip()
    if not raw:
        return None
    if re.search(rf"\bVERIFY\b\s+{re.escape(claim_id)}\b", raw, re.I):
        return {"answer": "verify", "claim_id": claim_id}
    switch = re.search(r"\bswitch\b[^\n]{0,80}\b(C\d+)\b", raw, re.I)
    if switch:
        return {"answer": "switch", "claim_id": switch.group(1).upper()}
    if re.search(r"\b(keep measuring|keep going|CONTINUITY)\b", raw, re.I):
        return {"answer": "keep", "claim_id": claim_id}
    return None


def choice_for_obligation(obligation: dict[str, Any] | None) -> str:
    """Prompt text when the obligation carries an ``inquiry`` payload. Otherwise empty."""
    if not on(INQUIRY) or not isinstance(obligation, dict):
        return ""
    payload = obligation.get("inquiry")
    if not isinstance(payload, dict):
        return ""
    decision = consider(
        payload.get("claim") or {},
        payload.get("rows"),
        cycle=int(payload.get("cycle") or 0),
        state=payload.get("state") if isinstance(payload.get("state"), dict) else {},
        open_claims=payload.get("open_claims") or [],
        stuck=payload.get("stuck") if isinstance(payload.get("stuck"), dict) else {},
        tool_words=set(payload.get("tool_words") or []) or None,
    )
    return str(decision.get("text") or "")


def family_signature(command: str) -> str:
    """Body signature with sampling-budget numbers removed. Structure kwargs stay."""
    import novelty_reward as nov

    raw = str(command or "")
    body = raw.split("|", 1)[1] if "|" in raw else raw

    def _rewrite(match: re.Match[str]) -> str:
        args = match.group(2) or ""
        kept: list[str] = []

        def _hold(item: re.Match[str]) -> str:
            kept.append(item.group(0))
            return f"__KW{len(kept) - 1}__"

        held = re.sub(
            r"\b(seed|order|max_iter|k_max|k_min|noise)\s*=\s*\d+(?:\.\d+)?",
            _hold, args, flags=re.I,
        )
        seen = 0

        def _blank(item: re.Match[str]) -> str:
            nonlocal seen
            if seen >= 2:
                return item.group(0)
            seen += 1
            return "0"

        held = re.sub(r"\b\d{1,6}\b", _blank, held)
        for index, token in enumerate(kept):
            held = held.replace(f"__KW{index}__", token)
        return f"{match.group(1)}({held})"

    rewritten = nov._CALL_RE.sub(_rewrite, body)
    return nov.experiment_body_signature("EXPERIMENT: family | " + rewritten)


def _history_command(item: str) -> str | None:
    match = re.search(r"EXPERIMENT\s*:\s*(.+?)(?:\s+->|$)", item, re.I | re.S)
    if not match:
        return None
    return "EXPERIMENT: " + match.group(1)


def family_nudge(
    command: str,
    history: list[str] | tuple[str, ...] = (),
    prior_names: dict[str, str] | None = None,
) -> str | None:
    """Honest note when only the sampling budget changed. None when the switches are off.

    The text does not say the earlier run failed. A hard block is a separate switch.
    """
    if not on(FAMILY) and not on(FAMILY_BLOCK):
        return None
    import novelty_reward as nov

    raw = str(command or "")
    if not raw.upper().lstrip().startswith("EXPERIMENT"):
        return None
    family = family_signature(raw)
    exact = nov.experiment_body_signature(raw)
    prior_name = ""
    prior_result = ""
    for item in history or []:
        text = str(item)
        upper = text.upper()
        if "EXPERIMENT" not in upper or ("SUCCESS" not in upper and "EXPERIMENT_RAN" not in upper):
            continue
        earlier = _history_command(text)
        if earlier is None or family_signature(earlier) != family:
            continue
        if nov.experiment_body_signature(earlier) == exact:
            continue
        prior_name = earlier.split("|", 1)[0].split(":", 1)[-1].strip()
        prior_result = text.split("->", 1)[1].strip() if "->" in text else ""
        break
    if not prior_name and isinstance(prior_names, dict):
        for key, name in prior_names.items():
            if str(key) == family and name:
                prior_name = str(name)
                break
    if not prior_name:
        return None
    detail = f" Last measurements: {prior_result[:240]}." if prior_result else ""
    return (
        f"This only changes the sampling budget of `{prior_name}`, which already has a successful result."
        f"{detail} That earlier run stands. RECORD its result, VERIFY the claim, or take the inquiry choice. "
        f"A new point count is not a new experiment."
    )


def bind_prompt_line(command: str, open_claim_ids: list[str]) -> str:
    """One line when several claims are open and she did not name one. Never binds."""
    if not on(BIND_PROMPT):
        return ""
    if re.search(r"@C\d+\b", str(command or ""), re.I):
        return ""
    ids = [str(item) for item in open_claim_ids if str(item).strip()]
    if len(ids) < 2:
        return ""
    return "If this run is about a claim, name it with @C#. I will not invent one."


def pending_record(
    *,
    run_id: str,
    claim_id: str,
    name: str,
    artifact_ref: str,
) -> dict[str, Any] | None:
    """A visible unrecorded run. Not a training pair, and only for a claim she already bound."""
    if not on(PENDING):
        return None
    if not run_id or not claim_id:
        return None
    return {
        "type": "pending_record",
        "run_id": run_id,
        "claim_id": claim_id,
        "name": name,
        "artifact_ref": artifact_ref,
        "train": False,
    }


def append_pending(path: str, row: dict[str, Any]) -> bool:
    """Append one pending row. A repeat of the same run and claim is left as it was."""
    if row.get("type") != "pending_record":
        return False
    from pathlib import Path

    target = Path(path)
    prior = []
    if target.is_file():
        for line in target.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                prior.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    for old in prior:
        if (isinstance(old, dict) and old.get("type") == "pending_record"
                and old.get("run_id") == row.get("run_id") and old.get("claim_id") == row.get("claim_id")):
            return False
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    return True


def compound_judge(claim_text: str, measurements: dict[str, Any]) -> str | None:
    """One relation of the form 'deviate by less than X from ~Y'. None for a single relation."""
    if not on(COMPOUND) or not isinstance(measurements, dict):
        return None
    match = _COMPOUND.search(str(claim_text or ""))
    if not match:
        return None
    tolerance = float(match.group(1))
    target = float(match.group(2))
    drift = None
    for name, value in measurements.items():
        if "drift" in str(name).lower() and isinstance(value, (int, float)) and not isinstance(value, bool):
            drift = float(value)
            break
    if drift is None:
        for name, value in measurements.items():
            key = str(name).lower()
            if key in {"dim", "box_dim", "dimension", "box_count_dimension"} and isinstance(value, (int, float)):
                drift = abs(float(value) - target)
                break
    if drift is None:
        return None
    if drift < tolerance:
        return "supported"
    return "refuted"


def per_project_exhausted(project: dict[str, Any] | None, *, open_count: int = 0) -> bool:
    """True only after she chooses to switch. A snooze or a keep is not exhaustion.

    ``open_count`` is accepted so the bridge can pass the paper figure. It does
    not by itself rotate the project.
    """
    del open_count
    if not on(PER_PROJECT):
        return False
    state = {}
    if isinstance(project, dict):
        raw = project.get("inquiry_choice")
        if isinstance(raw, dict):
            state = raw
    return state.get("answer") == "switch"


def replay(
    claim: dict[str, Any],
    history: list[dict[str, Any]],
    *,
    open_claims: list[dict[str, Any]] | None = None,
    stuck: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Walk her history. A cycle is one row of the history extract."""
    rows = experiment_measurements(claim)
    by_run: dict[str, dict[str, Any]] = {}
    for row in rows:
        run_id = str(row.get("run_id") or "")
        if run_id:
            by_run[run_id] = row
    visible: list[dict[str, Any]] = []
    state: dict[str, Any] = {}
    offers: list[dict[str, Any]] = []
    ordered = sorted(history, key=lambda item: int(item.get("i") or 0))
    for cycle, event in enumerate(ordered):
        blob = json.dumps(event, ensure_ascii=False)
        for run_id, row in by_run.items():
            if run_id in blob and row not in visible:
                visible.append(row)
        visible.sort(key=lambda item: (item["ts"] is None, item["ts"] or 0))
        decision = consider(
            claim, visible, cycle=cycle, state=state,
            open_claims=open_claims, stuck=stuck,
        )
        state = decision["state"]
        if decision["show"]:
            offers.append({
                "cycle": cycle,
                "history_index": event.get("i"),
                "text": decision["text"],
                "rows": [
                    {"ts": row.get("ts"), "run_id": row.get("run_id"), "drift": row.get("drift")}
                    for row in decision["window"]
                ],
            })
    return {"offers": offers, "measurements": rows, "state": state}
