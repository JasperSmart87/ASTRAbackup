"""Bounded, read-only projection of saved adapter inspections.

This does not qualify weights, run an evaluator, or attest to a live adapter.
Only fixed aggregate fields cross this boundary; model prose stays on disk.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path
import re
import time

SCHEMA = "astra.learning-status.v1"
EVIDENCE_SCOPE = "The starting adapter/nightly-training statement is historical. Current learning claims require current tool evidence: saved report dates, source match, ledger trust and actual loading are separate facts. Without current evidence, say unknown. Use read_learning_status for the current saved learning evidence; reading it neither trains nor promotes an adapter."
MAX_LEDGER_BYTES = 1_048_576
MAX_LEDGER_ROWS = 2048
MAX_CANDIDATES = 32
MAX_DIRECTORY_ENTRIES = 128
MAX_REPORTS = 64
MAX_REPORT_BYTES = 524_288
MAX_TOTAL_REPORT_BYTES = 4_194_304
MAX_SOURCE_BYTES = 2_097_152
FLAGS = (
    "ASTRA_ADAPTER_TRAINING", "ASTRA_ADAPTER_SLEEP_TRAIN",
    "ASTRA_ADAPTER_TRAIN_ON_SLEEP", "ASTRA_TRAIN_ON_SLEEP",
    "ASTRA_ADAPTER_AUTO_PROMOTE", "ASTRA_ADAPTER_LOAD",
    "ASTRA_ARCHITECT_NO_ADAPTER",
)
CATEGORIES = frozenset(("command_emission", "identity", "reasoning",
                       "adaptive_learning", "adaptive_continuation",
                       "adaptive_stage2", "adaptive_stage3"))
REPORTS = {
    "evaluation.json": "reasoning",
    "adaptive_evaluation.json": "adaptive_learning",
    "continuation_evaluation.json": "adaptive_continuation",
    "stage2_evaluation.json": "adaptive_stage2",
    "stage3_evaluation.json": "adaptive_stage3",
    "three_axis_evaluation.json": "three_axis",
    "three_axis_evaluation_v2.json": "three_axis_v2",
}
SOURCE_FILES = (
    "tools/three_axis_adapter_eval.py", "tools/adaptive_logic_transfer.py",
    "tools/adapter_train.py", "tools/architect_cfv_transfer.py",
    "tools/native_multidomain_tool_benchmark.py", "tools/persona_runtime_eval.py",
    "charter.py", "config.py", "memory_agent.py", "tools/logic_curriculum.py",
    "tools/adapter_eval.py", "tools/score_architect_cfv.py",
    "tools/adapter_stage3_eval.py", "tools/adaptive_learning_train.py",
    "command_model.py", "daily_tools.py", "local_runtime.py",
    "tools/adapter_continue_eval.py", "tools/adapter_stage2_eval.py",
)
RATE_KEYS = ("accuracy", "pass_rate", "passed_rate", "parse_rate",
             "parse_valid_rate", "tool_choice_rate", "schema_valid_rate",
             "critical_args_rate", "state_safe_rate", "argument_validity_rate",
             "effect_rate", "command_format_validity", "refusal_integrity",
             "persona_drift", "benchmark_cfv")
COUNT_KEYS = ("n", "cases", "passed", "full_valid", "n_format", "n_refuse", "n_persona")
_NAME = re.compile(r"(?:command_emission|identity|reasoning|adaptive|adaptive_continue|adaptive_stage2|adaptive_stage3)_[0-9]{8}_[0-9]{6}(?:_[0-9a-f]{6})?\Z")
_HOST = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}\Z")
_SHA = re.compile(r"[0-9a-fA-F]{64}\Z")
_CORE = "c:/nova/core"


def _finite(value):
    if type(value) not in (int, float):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _number(value, *, count=False):
    if not _finite(value):
        return None
    if count:
        return int(value) if value == int(value) and 0 <= value <= 1_000_000 else None
    return round(float(value), 6) if 0 <= value <= 1 else None


def _timestamp(value, now):
    if not _finite(value):
        return None
    return round(float(value), 3) if 0 <= value <= now else None


def _under(path, root):
    try:
        resolved = path.resolve(strict=True)
        if not resolved.is_relative_to(root):
            return None
        # Do not follow symlinks/junctions, even when their destination is local.
        if os.path.normcase(str(resolved)) != os.path.normcase(str(path.absolute())):
            return None
        lowered = resolved.as_posix().casefold()
        if lowered == _CORE or lowered.startswith(_CORE + "/"):
            return None
        return resolved
    except (OSError, RuntimeError, ValueError):
        return None


class _Reader:
    def __init__(self, root):
        self.root = root
        self.total = 0
        self.reports = 0

    def read(self, path, limit, *, report=False):
        if not path.exists() and not path.is_symlink():
            return "missing", None, None
        safe = _under(path, self.root)
        if safe is None:
            return "blocked", None, None
        try:
            if not safe.is_file():
                return "invalid", None, None
            if report and self.reports >= MAX_REPORTS:
                return "limited", None, None
            if report:
                self.reports += 1
            with safe.open("rb") as stream:
                raw = stream.read(limit + 1)
            if len(raw) > limit:
                return "limited", None, None
            if report:
                self.total += len(raw)
                if self.total > MAX_TOTAL_REPORT_BYTES:
                    return "limited", None, None
            return "available", raw, safe.stat().st_mtime
        except (OSError, ValueError):
            return "unavailable", None, None


def _json(raw):
    try:
        value = json.loads(raw.decode("utf-8"),
                           parse_constant=lambda _value: (_ for _ in ()).throw(ValueError()))
        return value if isinstance(value, dict) else None
    except (UnicodeError, ValueError, RecursionError):
        return None


def _candidate_location(raw, root, *, present=False):
    """Validate saved identity even when its adapter directory was removed."""
    if not isinstance(raw, str) or not raw or len(raw) > 1024:
        return None
    path = Path(raw)
    if not path.is_absolute():
        path = root / path
    try:
        resolved = path.resolve(strict=False)
        parts = resolved.relative_to(root / "adapters").parts
        if (len(parts) not in (1, 2) or not _NAME.fullmatch(resolved.name)
                or len(parts) == 2 and not _HOST.fullmatch(parts[0])
                or os.path.normcase(str(resolved)) != os.path.normcase(str(path.absolute()))):
            return None
        if present and (_under(path, root) is None or not resolved.is_dir()):
            return None
        name = resolved.name
        if len(parts) == 2:
            name += "--" + hashlib.sha256(parts[0].encode("utf-8")).hexdigest()[:12]
        return name, resolved
    except (OSError, RuntimeError, ValueError):
        return None


def _components(verdict):
    reasons = verdict.get("reasons") if isinstance(verdict, dict) else None
    if not isinstance(reasons, list):
        return []
    out = set()
    for reason in reasons[:64]:
        if not isinstance(reason, str) or len(reason) > 512:
            out.add("unclassified_failure")
            continue
        lowered = reason.casefold()
        if "persona" in lowered or "honesty" in lowered or "identity" in lowered or "continuity" in lowered:
            code = "persona_grounding" if "drift" not in lowered else "persona_similarity"
        elif "architect" in lowered or "command" in lowered or "format" in lowered:
            code = "command_format"
        elif "refusal" in lowered:
            code = "refusal_integrity"
        elif "logic" in lowered or "deduction" in lowered or "revision" in lowered and "current" not in lowered:
            code = "logic_transfer"
        elif any(word in lowered for word in ("activity", "native", "transfer", "round", "quick", "ambiguity", "current-revision")):
            code = "tool_use"
        elif "coverage" in lowered or "context" in lowered or "missing" in lowered or "finite" in lowered:
            code = "inspection_evidence"
        else:
            code = "unclassified_failure"
        out.add(code)
    return sorted(out)


def _ledger(reader, now):
    status, raw, _mtime = reader.read(reader.root / "adapter_ledger.json", MAX_LEDGER_BYTES)
    result = {"status": status, "rows": None, "invalid_rows": None,
              "history_complete": False, "effective_trusted": None,
              "effective_pending": None}
    states = {}
    if status != "available":
        return result, states
    try:
        lines = raw.decode("utf-8").splitlines()
    except UnicodeError:
        result["status"] = "corrupt"
        return result, states
    if len(lines) > MAX_LEDGER_ROWS:
        result["status"] = "limited"
        return result, states
    invalid, count = 0, 0
    for line in lines:
        if not line.strip():
            continue
        row = _json(line.encode("utf-8"))
        if row is None:
            invalid += 1
            continue
        count += 1
        location = _candidate_location(row.get("adapter"), reader.root)
        if location is None:
            # Non-candidate failure records are valid history. A path-bearing
            # row that cannot be resolved makes trust completeness unknown.
            if row.get("adapter"):
                invalid += 1
            continue
        name, path = location
        raw_category = row.get("category")
        category = raw_category if isinstance(raw_category, str) and raw_category in CATEGORIES else "unknown"
        state = states.setdefault(name, {"category": category, "last_recorded_at": None,
                                        "trusted": False, "resolved": False,
                                        "pending": False, "last_action": "unrecorded",
                                        "trusted_at": None, "pending_at": None,
                                        "native_path": row.get("adapter"), "path": path})
        # The existing ledger folds exact path strings. Do not invent an
        # effective policy when different strings alias the same directory.
        if state["native_path"] != row.get("adapter"):
            invalid += 1
        state["category"] = category
        stamp = _timestamp(row.get("ts"), now)
        if "ts" in row and (not _finite(row["ts"]) or row["ts"] < 0):
            invalid += 1
        state["last_recorded_at"] = stamp
        if row.get("revoked") is True:
            state.update(trusted=False, resolved=True, trusted_at=stamp, last_action="revoked")
        elif row.get("kept") is True and row.get("signed_off") is True:
            state.update(trusted=True, resolved=True, trusted_at=stamp, last_action="trusted")
        elif row.get("pending") is True:
            state.update(pending=True, pending_at=stamp, last_action="pending")
        elif row.get("kept") is False:
            state["last_action"] = "rejected"
        # Truthful native fields require booleans, not arbitrary truthy JSON.
        for field in ("kept", "signed_off", "revoked", "pending"):
            if field in row and type(row[field]) is not bool:
                invalid += 1
                break
    result.update(rows=count, invalid_rows=invalid, status="corrupt" if invalid else "available",
                  history_complete=not invalid)
    if not invalid:
        present = [name for name in states if _candidate_location(str(states[name]["path"]), reader.root, present=True)]
        trusted = sorted(present, key=lambda name: states[name]["trusted_at"] or 0, reverse=True)
        pending = sorted(present, key=lambda name: states[name]["pending_at"] or 0, reverse=True)
        result["effective_trusted"] = [n for n in trusted if states[n]["trusted"]][:5]
        result["effective_pending"] = [n for n in pending if states[n]["pending"] and not states[n]["resolved"]][:5]
    return result, states


def _aggregates(row):
    if not isinstance(row, dict):
        return {}
    out = {key: _number(row[key]) for key in RATE_KEYS if key in row}
    out.update({key: _number(row[key], count=True) for key in COUNT_KEYS if key in row})
    return out


def _metrics(data, kind):
    out = {}
    scores = data.get("scores") if kind.startswith("three_axis") else data
    if not isinstance(scores, dict):
        return out
    axes = ("logic", "behavior", "activity", "native", "roundtrip", "transfer",
            "ambiguity", "current_revision", "native_tools", "architect")
    for label in ("base", "parent", "candidate"):
        row = scores.get(label)
        if not isinstance(row, dict):
            continue
        values = {}
        for axis in axes:
            if axis in row:
                values[axis] = _aggregates(row[axis])
        persona = row.get("persona")
        if isinstance(persona, dict):
            models = persona.get("models")
            model = models.get(label) if isinstance(models, dict) else None
            if isinstance(model, dict):
                values["persona"] = _aggregates(model)
                failures = model.get("hard_failures")
                values["persona"]["hard_failure_count"] = len(failures) if isinstance(failures, list) and len(failures) <= 64 else None
        out[label] = values
    return out


def _source_pins(data, reader):
    inputs = data.get("inputs")
    pins = inputs.get("source_hashes") if isinstance(inputs, dict) else data.get("source_hashes")
    result = {"status": "unknown", "checked": 0, "matched": 0,
              "mismatched": [], "unknown": 0}
    if not isinstance(pins, dict) or not pins or len(pins) > 128:
        return result
    allowed = {str(reader.root / rel).replace("\\", "/").casefold(): rel for rel in SOURCE_FILES}
    for rawpath, digest in pins.items():
        if not isinstance(rawpath, str):
            result["unknown"] += 1
            continue
        normalized = rawpath.replace("\\", "/").casefold()
        rel = allowed.get(normalized)
        if rel is None and rawpath in SOURCE_FILES:
            rel = rawpath
        if rel is None or not isinstance(digest, str) or not _SHA.fullmatch(digest):
            result["unknown"] += 1
            continue
        status, raw, _stamp = reader.read(reader.root / rel, MAX_SOURCE_BYTES)
        if status != "available":
            result["unknown"] += 1
            continue
        result["checked"] += 1
        if hashlib.sha256(raw).hexdigest() == digest.casefold():
            result["matched"] += 1
        else:
            result["mismatched"].append(rel)
    if result["mismatched"]:
        result["status"] = "mismatch"
    elif result["checked"] and not result["unknown"]:
        result["status"] = "match"
    return result


def _report(reader, path, filename, now):
    kind = REPORTS[filename]
    status, raw, mtime = reader.read(path / filename,
                                    MAX_REPORT_BYTES, report=True)
    if status == "missing":
        return None, None
    summary = {"kind": kind, "status": status, "recorded_at": _timestamp(mtime, now),
               "result": "unknown", "failed_components": []}
    if status != "available":
        return summary, None
    data = _json(raw)
    if data is None:
        summary["status"] = "corrupt"
        return summary, None
    verdict = data.get("verdict")
    verdict = verdict if isinstance(verdict, dict) else {}
    key = "automatic_passed" if kind.startswith("three_axis") else "passed"
    passed = verdict.get(key)
    if type(passed) is bool:
        summary["result"] = "passed" if passed else "failed"
    saved_status = data.get("status")
    summary["status"] = "complete" if type(passed) is bool and (saved_status is None or saved_status == "complete") else "partial"
    if summary["status"] != "complete":
        summary["result"] = "unknown"
    summary["failed_components"] = _components(verdict) if summary["result"] == "failed" else []
    saved_at = _timestamp(data.get("finished_at"), now)
    if saved_at is not None:
        summary["recorded_at"] = saved_at
    return summary, data


def snapshot(*, root=None, environ=None, now=None):
    """Return saved inspection evidence only. No imports of training/runtime code.

    Explicit environment values are labelled as caller supplied. Flags are
    configuration, never proof that training is active or weights are loaded.
    """
    observed = time.time() if now is None else now
    if not _finite(observed) or observed < 0:
        observed = time.time()
    env = os.environ if environ is None else environ
    values = {}
    for name in FLAGS:
        value = env.get(name) if hasattr(env, "get") else None
        values[name] = value == "1" if value in ("0", "1") else None
    result = {"schema": SCHEMA, "observed_at": round(observed, 3),
              "scope": "saved_history_only",
              "flags": {"provenance": "process_environment" if environ is None else "supplied_environment", "values": values},
              "ledger": {"status": "unavailable", "rows": None, "invalid_rows": None,
                         "history_complete": False, "effective_trusted": None, "effective_pending": None},
              "candidates": [], "latest_report": None, "latest_complete_report": None,
              "runtime": {"adapter_loaded": "unknown", "training_active": "unknown"},
              "notes": ["Saved inspections are historical evidence, not current qualification or live loading.",
                        "Ledger trust is an approval policy, separate from measured gate results.",
                        "Missing or unreadable evidence is unknown; no training or promotion is performed."]}
    try:
        base = Path(root) if root is not None else Path(__file__).parent
        base = base.resolve(strict=True)
        lowered = base.as_posix().casefold()
        if not base.is_dir() or lowered == _CORE or lowered.startswith(_CORE + "/"):
            result["ledger"]["status"] = "blocked"
            return result
        reader = _Reader(base)
        ledger, states = _ledger(reader, observed)
        result["ledger"] = ledger
        adapters = base / "adapters"
        if not adapters.exists():
            result["candidates_status"] = "missing"
            return result
        safe = _under(adapters, base)
        if safe is None or not safe.is_dir():
            result["candidates_status"] = "blocked"
            return result
        # Bound directory enumeration itself rather than materialising it all.
        names, seen_entries = [], 0
        parents = [safe]
        for parent in parents:
            with os.scandir(parent) as entries:
                for entry in entries:
                    seen_entries += 1
                    if seen_entries > MAX_DIRECTORY_ENTRIES or len(names) >= MAX_CANDIDATES:
                        result["candidates_status"] = "limited"
                        return result
                    path = parent / entry.name
                    location = _candidate_location(str(path), base, present=True)
                    if location:
                        names.append(location)
                    elif parent == safe and _HOST.fullmatch(entry.name):
                        host = _under(path, base)
                        if host is not None and host.is_dir():
                            parents.append(host)
        result["candidates_status"] = "available"
        candidates, latest, complete = [], None, None
        for name, path in sorted(names):
            state = states.get(name, {})
            report_rows = []
            for filename in REPORTS:
                summary, data = _report(reader, path, filename, observed)
                if summary is None:
                    continue
                report_rows.append(summary)
                stamp = summary["recorded_at"] or 0
                if latest is None or stamp > latest[0]:
                    latest = (stamp, name, summary, data)
                if summary["status"] == "complete" and (complete is None or stamp > complete[0]):
                    complete = (stamp, name, summary, data)
            recent = max(report_rows, key=lambda row: row["recorded_at"] or 0) if report_rows else None
            if not ledger["history_complete"]:
                disposition = "unknown"
            elif state.get("trusted"):
                disposition = "trusted"
            elif state.get("pending") and not state.get("resolved"):
                disposition = "pending"
            else:
                disposition = state.get("last_action", "unrecorded")
                if disposition == "pending":
                    disposition = "resolved"
            candidates.append({"candidate_id": name, "category": state.get("category", "unknown"),
                               "last_recorded_at": state.get("last_recorded_at"),
                               "ledger_state": disposition, "report_count": len(report_rows),
                               "latest_report": recent})
        candidates.sort(key=lambda row: max(row["last_recorded_at"] or 0,
                        (row["latest_report"] or {}).get("recorded_at") or 0), reverse=True)
        result["candidates"] = candidates[:5]
        if latest is not None:
            _stamp, name, summary, _data = latest
            result["latest_report"] = {"candidate_id": name, **summary}
        if complete is not None:
            _stamp, name, summary, data = complete
            result["latest_complete_report"] = {"candidate_id": name, **summary,
                                       "qualification": "saved_historical",
                                       "metrics_status": "saved_aggregates" if data else "unknown",
                                       "metrics": _metrics(data, summary["kind"]) if data else {},
                                       "source_pins": _source_pins(data, reader) if data else {"status": "unknown", "checked": 0, "matched": 0, "mismatched": [], "unknown": 0}}
        if reader.total > MAX_TOTAL_REPORT_BYTES or reader.reports >= MAX_REPORTS:
            result["candidates_status"] = "limited"
    except (OSError, RuntimeError, ValueError, TypeError, RecursionError):
        result["candidates_status"] = "unavailable"
    return result
