# -*- coding: utf-8 -*-
"""ASTRA_POST_ERROR_VERDICT (Jasper, 23 Oct 2026 19:36 BST): the post-error gate reads the computed verdict grade
of her last step, not words in the text. Switch 0 = the word scan exactly as before (tested under 0 below and by
Test/test_run8_adaptation.py::test_bare_final_command_after_error_refused, pinned to 0)."""
from __future__ import annotations

import os
import re
import textwrap
from pathlib import Path

import dream as dream_module
import dream_loop_fixes as dlf

HERE = Path(__file__).resolve().parent
NEUTRAL = ("CONTINUITY_REPORTED (neutral; step unchanged): SUCCESS: CONTINUITY STATUS\n"
           "UNCHANGED SINCE THE PREVIOUS STATUS CHECK at 18:37: the obligation and claims read the same as then.")


def _gate_src():
    src = (Path(dream_module.__file__)).read_text(encoding="utf-8")
    a = src.index("            _prev_err = False\n")
    b = src.index('            if command and command != "FAILED_PARSE":', a)
    return textwrap.dedent(src[a:b])


def _gate(lar, pin="", monkeypatch=None, on=True):
    monkeypatch.setenv("ASTRA_POST_ERROR_VERDICT", "1" if on else "0")
    verdict = str(lar).rsplit("[OUTCOME]:", 1)[1].strip() if "[OUTCOME]:" in str(lar) else None

    class _S:
        _loop_pin_error = pin
    ns = {"last_action_result": lar, "_pe_verdict": verdict, "self": _S(), "re": re}
    exec(_gate_src(), ns)
    return ns["_prev_err"]


def _lar(receipt, extra=""):
    return (f"GROUND-TRUTH VERDICT OF YOUR LAST STEP: {receipt}\n(This verdict is computed, not remembered -- trust it "
            f"over my own impression of the step.)\n{extra}COMMAND: CONTINUITY: status\nSTATUS: x\n"
            f"--- MEASURED OUTPUT ---\nSUCCESS: CONTINUITY STATUS\n[OUTCOME]: {receipt}\n")


def test_pev_neutral_is_not_error():
    assert dlf.verdict_is_error(NEUTRAL, "[OUTCOME]: " + NEUTRAL) is False


def test_pev_success_is_not_error():
    assert dlf.verdict_is_error("EXPERIMENT_RAN (success; step advanced): ran", "") is False


def test_pev_failed_grade_is_error():
    v = "OBSERVED (not-success; step unchanged): [SIGNATURE] line 2: would raise TypeError."
    assert dlf.verdict_is_error(v, "[OUTCOME]: " + v) is True
    v = "PREFLIGHT_ABORTED (not-success; step unchanged): ABORTED BY PREFLIGHT"
    assert dlf.verdict_is_error(v, "[OUTCOME]: " + v) is True


def test_pev_ungraded_status_recheck_is_not_error(monkeypatch):
    monkeypatch.delenv("ASTRA_REAPPRAISE_STATUS_GRADE", raising=False)
    v = "CONTINUITY_RECHECKED (not-success; step unchanged): Status checked again with nothing done since the last check."
    assert dlf.verdict_is_error(v, "CONTINUITY: status\n[OUTCOME]: " + v) is False


def test_pev_no_verdict_is_not_error_and_no_word_scan():
    assert dlf.verdict_is_error(None, "ERROR: FAILED BLOCKED PREFLIGHT") is False


def test_pev_words_in_her_notes_do_not_trip_gate(monkeypatch):
    note = "MY EXPERIMENT PROGRESS LOG -- x:\n  step 1 v1 FAIL: | ** The script failed to handle rows; index errors.\n"
    lar = _lar("CONTINUITY_REPORTED (neutral; step unchanged): SUCCESS: CONTINUITY STATUS", note)
    assert _gate(lar, monkeypatch=monkeypatch, on=True) is False
    assert _gate(lar, monkeypatch=monkeypatch, on=False) is True


def test_pev_failed_grade_trips_gate_on(monkeypatch):
    lar = _lar("OBSERVED (not-success; step unchanged): [SIGNATURE] would raise TypeError.")
    assert _gate(lar, monkeypatch=monkeypatch, on=True) is True


def test_pev_pinned_loop_error_unchanged(monkeypatch):
    lar = _lar("CONTINUITY_REPORTED (neutral; step unchanged): SUCCESS: CONTINUITY STATUS")
    assert _gate(lar, pin="ERROR: x", monkeypatch=monkeypatch, on=True) is True
    assert _gate(lar, pin="ERROR: x", monkeypatch=monkeypatch, on=False) is True


def test_pev_live_1855_text(monkeypatch):
    p = HERE / "data_post_error_1855.txt"
    lar = p.read_text(encoding="utf-8")
    assert len(lar) == 4410
    assert _gate(lar, monkeypatch=monkeypatch, on=True) is False
    assert _gate(lar, monkeypatch=monkeypatch, on=False) is True


def _run(tmp_path, monkeypatch, history_entry, mono):
    from Test.test_run8_adaptation import _Brain, _cfg  # noqa: PLC0415
    monkeypatch.setattr(dream_module, "HAS_OMEGA", False)
    brain = _Brain(tmp_path / "ws", tmp_path / "tools", mono)
    brain.state.project["history"] = [history_entry]
    sub = dream_module.Subconscious(brain, cfg=_cfg(tmp_path))
    Path(tmp_path / "ws" / "roadmap.txt").write_text("[ ] Step 1: go\n", encoding="utf-8")
    return sub._advance_project(), brain


def test_pev_flow_failed_grade_refuses_bare_command(tmp_path, monkeypatch):
    monkeypatch.setenv("ASTRA_POST_ERROR_VERDICT", "1")
    entry = ("Step 1 [EXPERIMENT]: EXPERIMENT: box | code -> ERROR: crashed\n"
             "[OUTCOME]: RUNTIME_FAILED (not-success; step unchanged): crashed")
    out, brain = _run(tmp_path, monkeypatch, entry, "FINAL COMMAND: EXPERIMENT: other | print(1")
    assert "POST_ERROR" in str(brain.state.project["history"][-1]), out


def test_pev_flow_neutral_with_failed_word_runs(tmp_path, monkeypatch):
    monkeypatch.setenv("ASTRA_POST_ERROR_VERDICT", "1")
    entry = ("Step 1 [CONTINUITY]: CONTINUITY: status -> SUCCESS: CONTINUITY STATUS\nNote: the script failed to handle rows.\n"
             "[OUTCOME]: " + NEUTRAL)
    out, brain = _run(tmp_path, monkeypatch, entry, "FINAL COMMAND: EXPERIMENT: other | print(1")
    assert "POST_ERROR" not in str(brain.state.project["history"][-1]), out


def test_pev_flow_switch_off_old_word_scan(tmp_path, monkeypatch):
    monkeypatch.setenv("ASTRA_POST_ERROR_VERDICT", "0")
    entry = ("Step 1 [CONTINUITY]: CONTINUITY: status -> SUCCESS: CONTINUITY STATUS\nNote: the script failed to handle rows.\n"
             "[OUTCOME]: " + NEUTRAL)
    out, brain = _run(tmp_path, monkeypatch, entry, "FINAL COMMAND: EXPERIMENT: other | print(1")
    assert "POST_ERROR" in str(brain.state.project["history"][-1]), out
