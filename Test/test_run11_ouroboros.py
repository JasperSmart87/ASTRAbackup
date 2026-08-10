# -*- coding: utf-8 -*-
"""ADVICE_FOR_GROK_RUN11: no poisoned RECORD fallback; label-vs-call; scrub."""
from __future__ import annotations

from continuity import (
    record_handoff_allowed,
    take_committed_next_step,
    _unrecorded_experiment,
    _result_hint_unrecordable,
)
from dream_prompts import is_system_status_evidence
from dream_exec import ChainExecutorMixin
from types import SimpleNamespace
from pathlib import Path


def test_checkpoint_hint_unrecordable_and_handoff_blocked():
    h = "[checkpoint] autonomy=0.4987 require_contract=False blast=0.5"
    assert is_system_status_evidence(h)
    assert _result_hint_unrecordable(h)
    assert not record_handoff_allowed(h)
    led = {
        "active_obligation": {
            "mode": "record_experiment",
            "claim_id": "C1",
            "result_hint": h,
            "required_next_move": f"RECORD: C1 | {h} | experiment",
        }
    }
    assert take_committed_next_step(
        "EXPERIMENT: x | print(1)", workspace="", ledger_data=led
    ) is None


def test_unrecorded_scrubs_checkpoint_from_history():
    """Poisoned EXPERIMENT history line must not yield RECORD obligation."""
    hist = [
        "Step 1 [EXPERIMENT]: EXPERIMENT: box | code -> "
        "SUCCESS: EXPERIMENT 'box' ran.\n"
        "[checkpoint] autonomy=0.4987 require_contract=False blast=0.5 "
        "[OUTCOME]: EXPERIMENT_RAN"
    ]
    claims = [{"id": "C1", "status": "hypothesis", "evidence": []}]
    unrec = _unrecorded_experiment(hist, claims)
    # Either None (no clean measurement) or result_hint without checkpoint
    if unrec is not None:
        assert "[checkpoint]" not in str(unrec.get("result_hint") or "").lower()
        assert "autonomy=" not in str(unrec.get("result_hint") or "").lower()
        assert "autonomy=" not in str(unrec.get("required_next_move") or "").lower()


def test_label_call_mismatch_refused():
    t = ChainExecutorMixin.__new__(ChainExecutorMixin)
    t.brain = SimpleNamespace(
        artificer=SimpleNamespace(workspace=".", tools_dir="astra_tools"),
        coder=SimpleNamespace(),
    )
    t._root = str(Path(".").resolve())
    body = (
        "from astra_tools.fractals import sierpinski, box_count_dimension\n"
        "pts = sierpinski(40000)\n"
        "dim = box_count_dimension(pts)\n"
        "print(f'mandelbrot_box_dimension={dim:.4f}')\n"
    )
    msg = t._experiment_label_call_mismatch(body)
    assert msg is not None
    assert "mandelbrot" in msg.lower()
    assert "sierpinski" in msg.lower()


def test_label_matches_call_ok():
    t = ChainExecutorMixin.__new__(ChainExecutorMixin)
    body = (
        "from astra_tools.fractals import sierpinski, box_count_dimension\n"
        "pts = sierpinski(40000)\n"
        "dim = box_count_dimension(pts)\n"
        "print(f'sierpinski_box_dimension={dim:.4f}')\n"
    )
    assert t._experiment_label_call_mismatch(body) is None


def test_fallback_validate_helper_in_activate():
    src = Path("activate.py").read_text(encoding="utf-8")
    assert "RECORD evidence fails system-status" in src
    assert "record_handoff_allowed" in src
