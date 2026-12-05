"""Read an accepted workflow once per native turn; imports never create state."""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path
import threading
import time

from strategy_workflow import BASELINE, apply_strategy, strategy_digest, validate_strategy

ROOT = Path(__file__).resolve().parent
DEFAULT_ARCHIVE = ROOT / "tools" / "strategy_state" / "archive.sqlite3"
_LOCK = threading.RLock()
_STATUS = {"strategy_digest": None, "last_applied_at": None, "applied_turns": 0,
           "last_error": None, "source": "native memory_agent model-input boundary"}


def _fallback(error=None):
    return {"version": 0, "spec": deepcopy(BASELINE), "strategy_digest": strategy_digest(BASELINE),
            "source_candidate_id": None, "pins": {}, "fallback_reason": error}


def _provider_matches(pin, llm):
    from tools.strategy_evaluation import RuntimeGenerationProvider
    return pin == RuntimeGenerationProvider(llm).provider_pin


def load_snapshot(llm, *, archive_path=None):
    path = Path(archive_path) if archive_path is not None else DEFAULT_ARCHIVE
    if not path.exists():
        return _fallback()
    try:
        from tools.strategy_archive import StrategyArchive
        archive = StrategyArchive(path, create=False)
        baseline = archive.baseline()
        if baseline is None:
            raise ValueError("strategy archive has no baseline")
        spec = validate_strategy(baseline["spec"])
        if baseline["strategy_digest"] != strategy_digest(spec):
            raise ValueError("active strategy digest differs")
        pins = baseline.get("pins", {})
        if spec != BASELINE:
            source_hashes = pins.get("source_hashes", {})
            if not source_hashes:
                raise ValueError("accepted strategy lacks source pins")
            from tools.strategy_evaluation import source_hashes as current_source_hashes
            # The evaluator reads a fixed set of application files. Archive
            # labels never become arbitrary filesystem paths.
            if source_hashes != current_source_hashes():
                raise ValueError("strategy evaluator/runtime source changed; new comparison required")
            if not _provider_matches(pins.get("provider_pin", {}), llm):
                raise ValueError("strategy model/provider changed; new comparison required")
        return {**baseline, "spec": spec, "fallback_reason": None}
    except Exception as error:
        reason = f"{type(error).__name__}: {error}"[:300]
        with _LOCK:
            _STATUS["last_error"] = reason
        return _fallback(reason)


def apply_for_turn(snapshot, *, request, system, tools, history, round_index=0):
    shaped = apply_strategy(snapshot["spec"], request=request, system=system, tools=tools,
                            history=history, round_index=round_index)
    shaped["trace"]["archive_version"] = snapshot["version"]
    shaped["trace"]["fallback_reason"] = snapshot.get("fallback_reason")
    return shaped


def note_turn(trace):
    with _LOCK:
        if _STATUS["strategy_digest"] != trace["strategy_digest"]:
            _STATUS["applied_turns"] = 0
            _STATUS["last_applied_at"] = None
        _STATUS["strategy_digest"] = trace["strategy_digest"]
        if trace["applied"]:
            _STATUS["last_applied_at"] = time.time()
            _STATUS["applied_turns"] += 1
        _STATUS["last_error"] = trace.get("fallback_reason")


def status():
    with _LOCK:
        return deepcopy(_STATUS)
