"""Safeguards and evidence helpers for an isolated daily-loop run.

This module does not start Astra or mutate production state.  A runner may
only use paths explicitly supplied inside a disposable workspace.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict


def assert_isolated(root: str, *targets: str) -> Path:
    base = Path(root).resolve()
    if not base.exists() or not base.is_dir():
        raise ValueError("isolated workspace must already exist")
    for target in targets:
        path = Path(target).resolve()
        try:
            path.relative_to(base)
        except ValueError as exc:
            raise ValueError(f"target is outside isolated workspace: {path}") from exc
    return base


def classify_action(*, tool_calls: int, receipt_count: int, artifact_changed: bool) -> str:
    if not tool_calls:
        return "not_reached"
    if not receipt_count:
        return "failed"
    return "observed" if artifact_changed else "unverified"


def build_report(*, run_id: str, identity: str, stages: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    return {
        "run_id": run_id,
        "identity": {"status": identity, "biometric_accessed": False},
        "stages": stages,
        "native_evidence": all(s.get("native", False) and s.get("status") == "observed"
                                for s in stages.values()),
        "verdict": "unverified",
    }


def native_preflight(*, isolated_root: str, model_path: str, output_path: str) -> Dict[str, Any]:
    """Check prerequisites without importing Astra or starting model/services."""
    root = assert_isolated(isolated_root, output_path)
    model = Path(model_path).resolve()
    return {
        "isolated_root": str(root),
        "model_path": str(model),
        "model_present": model.is_dir(),
        "native_execution": "ready" if model.is_dir() else "blocked",
        "reason": "model path unavailable" if not model.is_dir() else "preflight only; native run not started",
    }
