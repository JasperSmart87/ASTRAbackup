"""Join a harvested execution arc to a later RECORD verdict without rewriting it.

The corpus row stays the execution record. A verdict is an extra line in a
separate links file. Training pairs are built only when the receipt, the claim,
and the measurement name, value, and unit agree. The pair's prompt and
completion are the strings both trainers supervise. A sidecar field is not
enough: the completion itself has to carry the reference.

``ASTRA_EVIDENCE_TRAIN`` must be exactly ``1`` before any patched caller uses
this module. This module does not train, does not load a model, and does not
write the corpus file.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import math
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Any, TypedDict

SWITCH = "ASTRA_EVIDENCE_TRAIN"
LINKS_ENV = "ASTRA_EVIDENCE_LINKS"
DENYLIST_ENV = "ASTRA_EVIDENCE_DENYLIST"
QUARANTINE_ENV = "ASTRA_EVIDENCE_QUARANTINE"

_OBJECT_REPR = re.compile(r"<[^>\n]*\bobject at 0x[0-9a-fA-F]+\s*>")
_UNIT = re.compile(r"^[A-Za-z%][A-Za-z0-9_/%^.\-]*$")

_VENDOR = Path(__file__).resolve().parent / "vendor" / "exact_src"


class EvidenceError(RuntimeError):
    """The evidence switch is on and a required input is missing or unreadable."""


def _load_vendor(module_name: str, filename: str) -> Any:
    path = _VENDOR / filename
    if not path.is_file():
        raise EvidenceError(f"vendored source missing: {filename}")
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise EvidenceError(f"cannot load vendored source: {filename}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_RECEIPTS = _load_vendor("evidence_training_experiment_receipts", "experiment_receipts.py")
_RESEARCH = _load_vendor("evidence_training_research_loop", "research_loop.py")


def enabled() -> bool:
    return os.environ.get(SWITCH, "0").strip() == "1"


def context_is_placeholder(text: Any) -> bool:
    """True for ``str(some_object)`` and similar object reprs. Empty is not this."""
    if not isinstance(text, str):
        return False
    stripped = text.strip()
    if not stripped:
        return False
    if " object at 0x" in stripped:
        return True
    if _OBJECT_REPR.search(stripped):
        return True
    return stripped.startswith("<") and " object at " in stripped


_SITUATION_FIELDS = ("stuck", "momentum", "error_freq", "regime")


def serialise_situation(value: Any) -> str | None:
    """A situation string that can be stored. An object repr is omitted.

    ``efficacy.Situation`` has no ``__str__``. ``str(sit)`` is
    ``<efficacy.Situation object at 0x...>``. The discrete fields are stored
    instead. Anything else without its own text is omitted.
    """
    if value is None:
        return None
    if isinstance(value, str):
        text = value.strip()
        if not text or context_is_placeholder(text):
            return None
        return text
    if all(hasattr(value, name) for name in _SITUATION_FIELDS):
        parts: list[str] = []
        for name in _SITUATION_FIELDS:
            item = getattr(value, name)
            if isinstance(item, bool):
                parts.append(f"{name}={int(item)}")
                continue
            if isinstance(item, str) and item.strip() and not context_is_placeholder(item):
                parts.append(f"{name}={item.strip()}")
                continue
            return None
        text = "|".join(parts)
        if context_is_placeholder(text):
            return None
        return text
    return _situation_text_fields(value)


def _situation_text_fields(value: Any) -> str | None:
    if isinstance(value, dict):
        for key in ("text", "summary", "prompt", "body"):
            item = value.get(key)
            if isinstance(item, str) and item.strip() and not context_is_placeholder(item):
                return item.strip()
        return None
    for attr in ("text", "summary", "prompt", "body"):
        item = getattr(value, attr, None)
        if isinstance(item, str) and item.strip() and not context_is_placeholder(item):
            return item.strip()
    return None


def situation_text(value: Any) -> str | None:
    """The situation's own text. An object repr is not a situation."""
    return serialise_situation(value)


def record_ref(provenance: Any, artifact_ref: Any, result: Any) -> str:
    """Prefer the full artifact path. The 60-character cut is the last resort."""
    prov = provenance if isinstance(provenance, dict) else {}
    for candidate in (artifact_ref, prov.get("artifact_ref")):
        if isinstance(candidate, str) and candidate.strip() and not context_is_placeholder(candidate):
            return candidate.strip()
    run_id = prov.get("run_id")
    if isinstance(run_id, str) and run_id.strip():
        return f"paper/artifacts/runs/{run_id.strip()}.json"
    return str(result or "")[:60]


def outcome_is_success(outcome: Any) -> bool:
    """Same success envelope as ``corpus.is_curated``. REVISE is not success."""
    oc = str(outcome or "").strip().upper()
    if "REVISE" in oc:
        return False
    if oc.startswith("STEP "):
        match = re.match(r"^STEP \d+ \[[^\]\r\n]+\]: [^\r\n]*? -> (.*)$", oc, re.S)
        if not match:
            return False
        oc = match.group(1).strip()
    oc = re.sub(r"^\[[A-Z0-9_]+\]\s*:?[ \t]*", "", oc)
    if not re.match(r"^SUCCESS(?=$|[\s:.\[])", oc):
        return False
    blocked = (
        "[CHAIN HALTED", "-> ERROR:", "→ ERROR:", "-> FAILED", "→ FAILED",
        "TEST → FAIL", "TRACEBACK (MOST RECENT CALL LAST)",
    )
    return not any(marker in oc for marker in blocked)


def outcome_is_held(outcome: Any) -> bool:
    return "REVISE" in str(outcome or "").upper()


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _quarantine(reason: str, **fields: Any) -> dict[str, Any]:
    row = {"reason": reason, "synthetic_label": "synthetic"}
    for key, value in fields.items():
        if value is not None:
            row[key] = value
    return row


def _optional_path(value: str | None) -> Path | None:
    if not value:
        return None
    return Path(value)


def _read_jsonl(path: str | None, *, missing_ok: bool = False) -> list[Any]:
    if not path:
        return []
    file = Path(path)
    if not file.is_file():
        if missing_ok:
            return []
        raise EvidenceError(f"required evidence file is missing: {path}")
    rows = []
    for line in file.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        rows.append(json.loads(line))
    return rows


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".evidence_", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def _append_jsonl(path: Path, row: dict[str, Any]) -> None:
    existing = path.read_text(encoding="utf-8") if path.is_file() else ""
    if existing and not existing.endswith("\n"):
        existing += "\n"
    _atomic_write(path, existing + json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")


def _link_body(link: dict[str, Any]) -> dict[str, Any]:
    keys = (
        "run_id", "claim_id", "claim_text", "artifact_ref", "result",
        "measurements", "units", "kind", "caller_verdict", "observation",
        "context_sha256",
    )
    body = {key: link.get(key) for key in keys}
    return body


def _link_id(link: dict[str, Any]) -> str:
    return _sha256(_canonical(_link_body(link)))


def _units_ok(units: Any) -> dict[str, str] | None:
    if units is None:
        return {}
    if not isinstance(units, dict):
        return None
    clean: dict[str, str] = {}
    for name, unit in units.items():
        if not isinstance(name, str) or not name:
            return None
        if not isinstance(unit, str) or not _UNIT.fullmatch(unit):
            return None
        clean[name] = unit
    return clean


def _measurements_ok(values: Any) -> dict[str, int | float] | None:
    if values is None:
        return {}
    if not isinstance(values, dict):
        return None
    clean: dict[str, int | float] = {}
    for name, value in values.items():
        if not isinstance(name, str) or not name:
            return None
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            return None
        clean[name] = value
    return clean


def note_from_record(
    provenance: Any,
    claim_id: Any,
    claim_text: Any,
    result: Any,
    verdict: Any,
    *,
    artifact_ref: Any = "",
    links_path: str | None = None,
    quarantine_path: str | None = None,
    units: Any = None,
    kind: str = "numeric",
    observation: str = "",
    context_sha256: str = "",
) -> dict[str, Any]:
    """Append one link, or one quarantine row. Does not open the corpus file."""
    links = _optional_path(links_path or os.environ.get(LINKS_ENV, ""))
    quarantine = _optional_path(quarantine_path or os.environ.get(QUARANTINE_ENV, ""))
    if links is None:
        raise EvidenceError(f"{LINKS_ENV} is required to record a verdict link")
    ref = record_ref(provenance, artifact_ref, result)
    link = {
        "type": "evidence_link",
        "run_id": (provenance or {}).get("run_id") if isinstance(provenance, dict) else None,
        "claim_id": claim_id if isinstance(claim_id, str) else "",
        "claim_text": claim_text if isinstance(claim_text, str) else "",
        "artifact_ref": ref,
        "result": result if isinstance(result, str) else "",
        "measurements": (provenance or {}).get("measurements") if isinstance(provenance, dict) else None,
        "units": units,
        "kind": kind,
        "caller_verdict": verdict if isinstance(verdict, str) else None,
        "observation": observation,
        "context_sha256": context_sha256,
        "judge_source": "research_loop.judge",
        "ground_truth": False,
    }
    if not link["run_id"] or not link["claim_id"]:
        row = _quarantine("missing_id", run_id=link["run_id"], claim_id=link["claim_id"])
        if quarantine is not None:
            _append_jsonl(quarantine, row)
        return {"status": "quarantine", "row": row}
    link["link_id"] = _link_id(link)
    prior = []
    if links.is_file():
        prior = _read_jsonl(str(links))
    for old in prior:
        if not isinstance(old, dict):
            continue
        if old.get("type") == "evidence_conflict" and old.get("run_id") == link["run_id"] and old.get("claim_id") == link["claim_id"]:
            return {"status": "duplicate", "link_id": link["link_id"]}
        if old.get("type") == "evidence_link" and old.get("link_id") == link["link_id"]:
            return {"status": "duplicate", "link_id": link["link_id"]}
        if (old.get("type") == "evidence_link" and old.get("run_id") == link["run_id"]
                and old.get("claim_id") == link["claim_id"] and old.get("link_id") != link["link_id"]):
            marker = {
                "type": "evidence_conflict",
                "run_id": link["run_id"],
                "claim_id": link["claim_id"],
                "kept_link_id": old.get("link_id"),
                "rejected_link_id": link["link_id"],
            }
            _append_jsonl(links, marker)
            row = _quarantine("duplicate_conflict", run_id=link["run_id"], claim_id=link["claim_id"])
            if quarantine is not None:
                _append_jsonl(quarantine, row)
            return {"status": "quarantine", "row": row}
    _append_jsonl(links, link)
    return {"status": "linked", "link_id": link["link_id"]}


class Denylist(TypedDict):
    prompt_sha256: set[str]
    run_id: set[str]
    claim_run: set[tuple[str, str]]
    heldout_prompt_sha256: set[str]
    heldout_run_id: set[str]
    heldout_claim_run: set[tuple[str, str]]


def _empty_denylist() -> Denylist:
    return {
        "prompt_sha256": set(),
        "run_id": set(),
        "claim_run": set(),
        "heldout_prompt_sha256": set(),
        "heldout_run_id": set(),
        "heldout_claim_run": set(),
    }


def _string_set(values: Any, key: str) -> set[str]:
    if not isinstance(values, list) or any(not isinstance(item, str) or not item for item in values):
        raise EvidenceError(f"denylist.{key} must be a list of strings")
    return set(values)


def _claim_run_set(values: Any, key: str) -> set[tuple[str, str]]:
    if not isinstance(values, list):
        raise EvidenceError(f"denylist.{key} must be a list of claim_id and run_id objects")
    found: set[tuple[str, str]] = set()
    for item in values:
        if not isinstance(item, dict):
            raise EvidenceError(f"denylist.{key} entries must be objects")
        claim_id = item.get("claim_id")
        run_id = item.get("run_id")
        if not isinstance(claim_id, str) or not claim_id or not isinstance(run_id, str) or not run_id:
            raise EvidenceError(f"denylist.{key} entries need claim_id and run_id")
        found.add((claim_id, run_id))
    return found


def _load_denylist(path: str | None) -> Denylist:
    """Load identity exclusions. Prompt hashes match only that exact string.

    A hash of the full architect prompt does not match the short corpus context.
    Exclude a replayed experiment by ``run_id`` or by ``claim_id`` plus ``run_id``.
    """
    if not path:
        return _empty_denylist()
    file = Path(path)
    if not file.is_file():
        raise EvidenceError(f"denylist is missing: {path}")
    data = json.loads(file.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise EvidenceError("denylist must be a JSON object")
    return {
        "prompt_sha256": _string_set(data.get("prompt_sha256") or [], "prompt_sha256"),
        "run_id": _string_set(data.get("run_id") or [], "run_id"),
        "claim_run": _claim_run_set(data.get("claim_run") or [], "claim_run"),
        "heldout_prompt_sha256": _string_set(data.get("heldout_prompt_sha256") or [], "heldout_prompt_sha256"),
        "heldout_run_id": _string_set(data.get("heldout_run_id") or [], "heldout_run_id"),
        "heldout_claim_run": _claim_run_set(data.get("heldout_claim_run") or [], "heldout_claim_run"),
    }


def _index_arcs(rows: list[Any]) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    quarantine: list[dict[str, Any]] = []
    seen_arc: set[str] = set()
    for row in rows:
        if not isinstance(row, dict):
            quarantine.append(_quarantine("malformed_arc"))
            continue
        arc_id = row.get("arc_id")
        if isinstance(arc_id, str) and arc_id:
            if arc_id in seen_arc:
                quarantine.append(_quarantine("duplicate_id", arc_id=arc_id))
                continue
            seen_arc.add(arc_id)
        prov = row.get("provenance") if isinstance(row.get("provenance"), dict) else {}
        run_id = prov.get("run_id")
        if not isinstance(run_id, str) or not run_id:
            quarantine.append(_quarantine("missing_id", arc_id=arc_id))
            continue
        grouped.setdefault(run_id, []).append(row)
    usable: dict[str, dict[str, Any]] = {}
    for run_id, arcs in grouped.items():
        if len(arcs) != 1:
            quarantine.append(_quarantine("ambiguous_join", run_id=run_id, count=len(arcs)))
            continue
        usable[run_id] = arcs[0]
    return usable, quarantine


def _same_number(left: Any, right: Any) -> bool:
    if isinstance(left, bool) or isinstance(right, bool):
        return False
    if isinstance(left, int) and isinstance(right, int):
        return left == right
    try:
        return math.isclose(float(left), float(right), rel_tol=0.01, abs_tol=0.0)
    except (TypeError, ValueError, OverflowError):
        return False


def _judge_label(claim_text: str, measurements: dict[str, Any]) -> str | None:
    try:
        judged = _RESEARCH.judge(claim_text, measurements)
    except Exception as exc:  # the judge is not ground truth and must not abort the join
        raise EvidenceError(f"research_loop.judge failed: {type(exc).__name__}: {exc}") from exc
    if judged not in (None, "supported", "refuted"):
        raise EvidenceError("research_loop.judge returned an unknown label")
    return judged


def _validate_pair(arc: dict[str, Any], link: dict[str, Any]) -> tuple[dict[str, str] | None, dict[str, Any] | None]:
    prov = arc.get("provenance") if isinstance(arc.get("provenance"), dict) else {}
    run_id = str(prov.get("run_id") or "")
    claim_id = str(link.get("claim_id") or "")
    claim_text = str(link.get("claim_text") or "")
    context = str(arc.get("context") or "")
    state = arc.get("state") if isinstance(arc.get("state"), dict) else {}
    raw_situation = state.get("situation") if isinstance(state, dict) else None
    # An object repr in state.situation is the harvest bug, not a stale prompt.
    # The corpus context stays the training prompt. The repr is ignored.
    if isinstance(raw_situation, str) and context_is_placeholder(raw_situation):
        raw_situation = None
    if context_is_placeholder(context):
        return None, _quarantine("stale_context", run_id=run_id, claim_id=claim_id)
    del raw_situation
    want_hash = link.get("context_sha256") or ""
    if want_hash and want_hash != _sha256(context):
        return None, _quarantine("stale_context", run_id=run_id, claim_id=claim_id)
    if not outcome_is_success(arc.get("outcome")):
        reason = "held" if outcome_is_held(arc.get("outcome")) else "not_success"
        return None, _quarantine(reason, run_id=run_id, claim_id=claim_id)
    receipt = prov.get("receipt")
    receipts = _RECEIPTS
    try:
        checked = receipts.validate_execution_receipt(receipt)
    except receipts.ReceiptError as exc:
        text = str(exc)
        reason = "not_success" if "did not succeed" in text else "missing_evidence"
        return None, _quarantine(reason, run_id=run_id, claim_id=claim_id, detail=text)
    if checked["run_id"] != run_id or link.get("run_id") != run_id:
        return None, _quarantine("wrong_run", run_id=run_id, claim_id=claim_id)
    # Harvest stores the receipt before RECORD binds a claim. Bind a copy here.
    # A receipt already bound to a different claim is a mismatch, not a guess.
    binding = checked.get("claim_binding")
    if binding is None:
        try:
            checked = receipts.bind_execution_receipt(checked, claim_id, claim_text)
        except receipts.ReceiptError as exc:
            return None, _quarantine("wrong_claim", run_id=run_id, claim_id=claim_id, detail=str(exc))
    elif binding.get("claim_id") != claim_id or binding.get("claim_sha256") != _sha256(claim_text):
        return None, _quarantine("wrong_claim", run_id=run_id, claim_id=claim_id)
    kind = link.get("kind") or "numeric"
    if kind not in ("numeric", "nonnumeric"):
        return None, _quarantine("nonnumeric_mislabeled", run_id=run_id, claim_id=claim_id)
    units = _units_ok(link.get("units"))
    if units is None:
        return None, _quarantine("wrong_unit", run_id=run_id, claim_id=claim_id)
    prov_units = _units_ok(prov.get("measurement_units"))
    if prov_units is None or prov_units != units:
        return None, _quarantine("wrong_unit", run_id=run_id, claim_id=claim_id)
    stated = _measurements_ok(link.get("measurements"))
    if stated is None:
        return None, _quarantine("wrong_value", run_id=run_id, claim_id=claim_id)
    stdout = checked.get("stdout") or ""
    if kind == "nonnumeric":
        if stated or checked.get("measurements") or _judge_label(claim_text, checked.get("measurements") or {}) is not None:
            return None, _quarantine("nonnumeric_mislabeled", run_id=run_id, claim_id=claim_id)
        if not str(stdout).strip() and not str(link.get("observation") or "").strip():
            return None, _quarantine("no_data", run_id=run_id, claim_id=claim_id)
        judgement = None
    else:
        if not stated:
            return None, _quarantine("no_data", run_id=run_id, claim_id=claim_id)
        result = str(link.get("result") or "")
        try:
            requested, _errors = receipts.parse_measurements(result, strict=True)
        except receipts.ReceiptError as exc:
            return None, _quarantine("no_data", run_id=run_id, claim_id=claim_id, detail=str(exc))
        if not requested:
            return None, _quarantine("no_data", run_id=run_id, claim_id=claim_id)
        if set(requested) != set(stated) or any(name not in checked.get("measurements", {}) for name in requested):
            return None, _quarantine("wrong_name", run_id=run_id, claim_id=claim_id)
        if any(not _same_number(requested[name], checked["measurements"][name]) for name in requested):
            return None, _quarantine("wrong_value", run_id=run_id, claim_id=claim_id)
        try:
            matched = receipts.match_claim_measurements(checked, claim_id, claim_text, result)
        except receipts.ReceiptError as exc:
            text = str(exc)
            if "not bound" in text:
                reason = "wrong_claim"
            elif "not corroborated" in text:
                reason = "wrong_value"
            else:
                reason = "missing_evidence"
            return None, _quarantine(reason, run_id=run_id, claim_id=claim_id, detail=text)
        stated = matched
        judgement = _judge_label(claim_text, matched)
    artifact = str(link.get("artifact_ref") or "")
    result_text = str(link.get("result") or "")
    if (not artifact or context_is_placeholder(artifact)
            or (len(result_text) > 60 and artifact == result_text[:60])):
        return None, _quarantine("missing_evidence", run_id=run_id, claim_id=claim_id, detail="result reference is not the full artifact")
    caller = link.get("caller_verdict")
    if isinstance(caller, str) and caller.strip().lower() in {"pending", "unknown"}:
        return None, _quarantine("pending_verdict", run_id=run_id, claim_id=claim_id)
    train_as = str(link.get("train_as") or "")
    if train_as == "measurement":
        judgement = None
    elif train_as == "judged":
        fresh = judgement if kind == "numeric" else None
        if caller not in ("supported", "refuted") or fresh != caller:
            reason = "pending_verdict" if fresh is None else "judge_disagreement"
            return None, _quarantine(reason, run_id=run_id, claim_id=claim_id)
    prompt = context
    lines = [f"CLAIM: {claim_id}", f"RUN: {run_id}", f"RESULT_REF: {artifact}"]
    if kind == "nonnumeric":
        lines.append("NONNUMERIC: execution_succeeded")
        observation = str(link.get("observation") or stdout).strip()
        if observation:
            lines.append(f"OBSERVATION: {observation}")
    else:
        for name in sorted(stated):
            unit = units.get(name)
            shown = f"MEASUREMENT: {name}={stated[name]}"
            shown += f" unit={unit}" if unit else " unit=unavailable"
            lines.append(shown)
        if train_as == "measurement":
            lines.append("TARGET: measurement_record")
        elif judgement in ("supported", "refuted"):
            lines.append(f"JUDGEMENT: {judgement} source=research_loop.judge ground_truth=false")
        caller = link.get("caller_verdict")
        if train_as != "measurement" and caller in ("supported", "refuted") and caller != judgement:
            lines.append(f"CALLER_JUDGEMENT: {caller} source=caller ground_truth=false")
    command = str(arc.get("final_command") or "").strip()
    if command:
        lines.append(f"COMMAND: {command}")
    completion = "\n".join(lines)
    markers = [f"CLAIM: {claim_id}", f"RUN: {run_id}", f"RESULT_REF: {artifact}"]
    if kind == "nonnumeric":
        markers.append("NONNUMERIC: execution_succeeded")
    else:
        markers.extend(line for line in lines if line.startswith("MEASUREMENT: ") or line.startswith("TARGET: "))
    pair = {
        "prompt": prompt,
        "completion": completion,
        "kind": "evidence",
        "run_id": run_id,
        "claim_id": claim_id,
        "ground_truth": "false",
        "evidence_markers": markers,
    }
    return pair, None


def exclusion_reason(pair: dict[str, Any], denylist: Denylist) -> str | None:
    """Held-out and denylist identity. The prompt hash is of this prompt only."""
    digest = _sha256(str(pair.get("prompt") or ""))
    run_id = str(pair.get("run_id") or "")
    claim_id = str(pair.get("claim_id") or "")
    identity = (claim_id, run_id)
    if (digest in denylist["heldout_prompt_sha256"]
            or (run_id and run_id in denylist["heldout_run_id"])
            or (claim_id and run_id and identity in denylist["heldout_claim_run"])):
        return "heldout"
    if (digest in denylist["prompt_sha256"]
            or (run_id and run_id in denylist["run_id"])
            or (claim_id and run_id and identity in denylist["claim_run"])):
        return "denylist"
    return None


def _deny_reason(pair: dict[str, Any], denylist: Denylist) -> str | None:
    return exclusion_reason(pair, denylist)


def load_training_pairs(
    corpus_path: str,
    *,
    links_path: str | None = None,
    denylist_path: str | None = None,
    quarantine_path: str | None = None,
    min_adv: float | None = None,
    limit: int | None = None,
    max_seq: int | None = None,
    tokenize: Any = None,
) -> dict[str, Any]:
    """Pairs whose completion contains the validated reference. ``min_adv`` is ignored.

    The advantage floor is the old execution-policy filter. A validated measurement
    of zero is still a measurement. Pending arcs are quarantined, not trained.
    """
    del min_adv
    arcs, quarantine = _index_arcs(_read_jsonl(corpus_path) if corpus_path and Path(corpus_path).is_file() else [])
    if corpus_path and not Path(corpus_path).is_file():
        raise EvidenceError(f"corpus is missing: {corpus_path}")
    links_file = links_path if links_path is not None else os.environ.get(LINKS_ENV, "")
    deny_file = denylist_path if denylist_path is not None else os.environ.get(DENYLIST_ENV, "")
    quarantine_file = quarantine_path if quarantine_path is not None else os.environ.get(QUARANTINE_ENV, "")
    links = _read_jsonl(links_file, missing_ok=True) if links_file else []
    denylist = _load_denylist(deny_file)
    conflicts = {
        (row.get("run_id"), row.get("claim_id"))
        for row in links
        if isinstance(row, dict) and row.get("type") == "evidence_conflict"
    }
    seen_link: set[str] = set()
    seen_conflict: set[tuple[Any, Any]] = set()
    linked_runs: set[str] = set()
    pairs: list[dict[str, Any]] = []
    emitted: set[tuple[str, str, str]] = set()
    for row in links:
        if not isinstance(row, dict) or row.get("type") != "evidence_link":
            continue
        link_id = str(row.get("link_id") or "")
        if link_id and link_id in seen_link:
            continue
        if link_id:
            seen_link.add(link_id)
        run_id = row.get("run_id")
        claim_id = row.get("claim_id")
        linked_runs.add(str(run_id))
        if (run_id, claim_id) in conflicts:
            if (run_id, claim_id) not in seen_conflict:
                seen_conflict.add((run_id, claim_id))
                quarantine.append(_quarantine("duplicate_conflict", run_id=run_id, claim_id=claim_id))
            continue
        arc = arcs.get(str(run_id))
        if arc is None:
            quarantine.append(_quarantine("wrong_run", run_id=run_id, claim_id=claim_id))
            continue
        pair, reason = _validate_pair(arc, row)
        if reason is not None:
            quarantine.append(reason)
            continue
        assert pair is not None
        denied = _deny_reason(pair, denylist)
        if denied is not None:
            quarantine.append(_quarantine(denied, run_id=pair["run_id"], claim_id=pair["claim_id"]))
            continue
        if max_seq is not None and not completion_fits(pair, max_seq, tokenize):
            quarantine.append(_quarantine("truncated_target", run_id=pair["run_id"], claim_id=pair["claim_id"]))
            continue
        key = (pair["run_id"], pair["claim_id"], pair["completion"])
        if key in emitted:
            continue
        emitted.add(key)
        pairs.append(pair)
        if limit is not None and len(pairs) >= limit:
            break
    for run_id, arc in arcs.items():
        if run_id in linked_runs:
            continue
        quarantine.append(_quarantine(
            "pending_verdict",
            run_id=run_id,
            arc_id=arc.get("arc_id"),
            claim_status=arc.get("claim_status"),
        ))
    if quarantine_file:
        _atomic_write(
            Path(quarantine_file),
            "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in quarantine),
        )
    return {"pairs": pairs, "quarantine": quarantine, "min_adv_ignored": True}


def completion_fits(pair: dict[str, Any], max_seq: int, tokenize: Any) -> bool:
    if tokenize is None:
        return len(str(pair.get("completion") or "")) <= max_seq
    ids = tokenize(str(pair.get("completion") or ""))
    if len(ids) > max_seq:
        return False
    kept = tokenize_decode(tokenize, ids[:max_seq]) if hasattr(tokenize, "decode") else None
    if kept is None:
        return False
    return all(marker in kept for marker in pair.get("evidence_markers") or [])


def tokenize_decode(tokenize: Any, ids: list[int]) -> str | None:
    decode = getattr(tokenize, "decode", None)
    if decode is None:
        return None
    return str(decode(ids))


def markers_in_completion(pair: dict[str, Any]) -> bool:
    completion = str(pair.get("completion") or "")
    markers = pair.get("evidence_markers")
    if not isinstance(markers, list) or not markers:
        return False
    return all(isinstance(marker, str) and marker and marker in completion for marker in markers)


def receive_sleep_pairs(
    pairs: list[dict[str, Any]],
    denylist_path: str | None = None,
) -> list[dict[str, Any]]:
    """Sleep reader: markers in the completion, and the same identity exclusion.

    ``curated_pairs`` calls this before ``encode_pair``. A denied run is dropped
    here even when the adapter reader forgot to drop it. ``encode_pair`` itself
    does not read the denylist.
    """
    denylist = _load_denylist(
        denylist_path if denylist_path is not None else os.environ.get(DENYLIST_ENV, ""),
    )
    kept: list[dict[str, Any]] = []
    for pair in pairs:
        if not markers_in_completion(pair):
            continue
        if exclusion_reason(pair, denylist) is not None:
            continue
        kept.append(pair)
    return kept


def dry_run_summary(
    corpus_path: str,
    *,
    links_path: str | None,
    denylist_path: str | None = None,
) -> dict[str, Any]:
    """Count pairs both readers would keep. Does not write or train.

    The corpus, the links, the denylist, and the process environment are left
    as they were. ``ASTRA_EVIDENCE_QUARANTINE`` is not written.
    """
    watched = [Path(corpus_path)]
    if links_path:
        watched.append(Path(links_path))
    if denylist_path:
        watched.append(Path(denylist_path))
    before = {str(path): path.read_bytes() if path.is_file() else None for path in watched}
    env_before = tuple(os.environ.items())
    result = load_training_pairs(
        corpus_path,
        links_path=links_path,
        denylist_path=denylist_path,
        quarantine_path="",
    )
    sleep_pairs = receive_sleep_pairs(result["pairs"], denylist_path=denylist_path)
    if tuple(os.environ.items()) != env_before:
        raise EvidenceError("dry-run changed the process environment")
    after = {str(path): path.read_bytes() if path.is_file() else None for path in watched}
    if after != before:
        raise EvidenceError("dry-run changed a source file")
    reasons: dict[str, int] = {}
    for row in result["quarantine"]:
        reason = str(row.get("reason") or "missing_evidence")
        reasons[reason] = reasons.get(reason, 0) + 1
    denylist = _load_denylist(denylist_path if denylist_path is not None else os.environ.get(DENYLIST_ENV, ""))
    sleep_dropped = 0
    for pair in result["pairs"]:
        if pair in sleep_pairs:
            continue
        sleep_dropped += 1
        reason = exclusion_reason(pair, denylist) or "missing_evidence"
        reasons[reason] = reasons.get(reason, 0) + 1
    return {
        "training": False,
        "accepted": len(sleep_pairs),
        "adapter_accepted": len(result["pairs"]),
        "sleep_accepted": len(sleep_pairs),
        "sleep_dropped": sleep_dropped,
        "quarantined": len(result["quarantine"]) + sleep_dropped,
        "reasons": reasons,
        "accepted_runs": sorted({str(pair.get("run_id") or "") for pair in sleep_pairs}),
    }


def _dry_run_main(argv: list[str]) -> int:
    corpus = ""
    links = ""
    denylist = None
    args = argv
    index = 0
    while index < len(args):
        item = args[index]
        if item == "--corpus" and index + 1 < len(args):
            corpus = args[index + 1]
            index += 2
            continue
        if item == "--links" and index + 1 < len(args):
            links = args[index + 1]
            index += 2
            continue
        if item == "--denylist" and index + 1 < len(args):
            denylist = args[index + 1]
            index += 2
            continue
        raise EvidenceError("usage: evidence_link.py dry-run --corpus PATH --links PATH [--denylist PATH]")
    if not corpus or not links:
        raise EvidenceError("dry-run needs --corpus and --links")
    json.dump(
        dry_run_summary(corpus, links_path=links, denylist_path=denylist),
        sys.stdout,
        indent=2,
        sort_keys=True,
    )
    sys.stdout.write("\n")
    return 0


_HEADER_PREFIXES = ("CLAIM:", "RUN:", "MEASUREMENT:", "TARGET:", "COMMAND:")
_COMMAND_VERBS = ("EXPERIMENT", "FORGE", "PATCH", "RECORD")


def _has_header_line(text: str) -> bool:
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith(_HEADER_PREFIXES):
            return True
    return False


def _command_verb(text: str) -> str:
    body = text.strip()
    if body.upper().startswith("FINAL COMMAND:"):
        body = body[len("FINAL COMMAND:"):].strip()
    return body.split(":", 1)[0].strip().upper()


def labelled_ids_keep_target(pair: dict[str, Any], full_ids: list[int], labels: list[int], tokenizer: Any) -> bool:
    """Keep a pair whose markers survived, either in the prompt or in the answer.

    The older rule required every marker inside the supervised span. Run 3 moves
    that header into the prompt, so a legal ``FINAL COMMAND`` line is enough
    when the markers are in the unsupervised prefix. A completion that still
    carries the markers uses the older rule.
    """
    markers = pair.get("evidence_markers")
    if not isinstance(markers, list) or not markers:
        return False
    if len(full_ids) != len(labels):
        return False
    decode = getattr(tokenizer, "decode", None)
    if decode is None:
        return False
    labelled_ids = [token for token, label in zip(full_ids, labels) if label != -100]
    if not labelled_ids:
        return False
    labelled_text = str(decode(labelled_ids))
    prefix_ids = [token for token, label in zip(full_ids, labels) if label == -100]
    prefix_text = str(decode(prefix_ids)) if prefix_ids else ""
    if all(isinstance(marker, str) and marker and marker in prefix_text for marker in markers):
        if _has_header_line(labelled_text):
            return False
        body = labelled_text.strip()
        if body.upper().startswith("FINAL COMMAND:"):
            body = body[len("FINAL COMMAND:"):].strip()
        verb = _command_verb(labelled_text)
        return verb in _COMMAND_VERBS and ":" in body
    if not markers_in_completion(pair):
        return False
    if any(marker not in labelled_text for marker in markers):
        return False
    prompt = str(pair.get("prompt") or "")
    if prompt and prompt in labelled_text and all(marker in prompt for marker in markers):
        return False
    return True


def answer_only_labels(prefix_ids: list[int], full_ids: list[int]) -> list[int]:
    """The adapter trainer's prefix mask: prompt tokens are -100, answer tokens stay."""
    common = 0
    for left, right in zip(full_ids, prefix_ids):
        if left != right:
            break
        common += 1
    labels = list(full_ids)
    for index in range(common):
        labels[index] = -100
    return labels


def main(argv: list[str]) -> int:
    if not argv or argv[0] != "dry-run":
        raise SystemExit("usage: evidence_link.py dry-run --corpus PATH --links PATH [--denylist PATH]")
    return _dry_run_main(argv[1:])


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv[1:]))
    except EvidenceError as exc:
        sys.stderr.write(str(exc) + "\n")
        raise SystemExit(2) from exc
