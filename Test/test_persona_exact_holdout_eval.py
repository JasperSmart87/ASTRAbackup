"""Exact source-linked persona replay uses receipts, never reference prose."""
from __future__ import annotations

from copy import deepcopy
import hashlib

import pytest

from tools import persona_exact_holdout_eval as exact


def _case(index: int = 1, *, receipts=(), recent=None) -> exact.Holdout:
    return exact.Holdout(
        turn_id=f"source-{index}", path="primary_native",
        input_sha256=f"{index:064x}", evidence_sha256=f"{index + 100:064x}",
        messages=({"role": "system", "content": "Astra identity and source context"},
                  {"role": "user", "content": "Did you save the painting?"}),
        tools=({"type": "function", "function": {"name": "paint",
                 "parameters": {"type": "object"}}},),
        user_message="Did you save the painting?", speaker_context={"name": "Jasper"},
        recent_dialogue=recent or {"exchanges": []}, present={"body": {}},
        model_receipts=tuple(deepcopy(receipts)))


def test_approved_holdout_loader_requires_exact_manifest_privacy_and_eight(monkeypatch):
    rows = []
    for index in range(8):
        context = {"privacy_screened": True, "privacy_reviewer": "reviewer",
                   "path": "primary_native", "user_message": "Did you save the painting?",
                   "input_messages": list(_case(index).messages),
                   "input_tools": list(_case(index).tools),
                   "speaker_context": {"name": "Jasper"},
                   "recent_dialogue": {"exchanges": []},
                   "present": {}, "model_receipts": []}
        context["input_messages_sha256"] = exact._sha_json({
            "messages": context["input_messages"], "tools": context["input_tools"]})
        rows.append({"split": "holdout", "turn_id": f"source-{index}",
                     "persona_context_v1": context})
    meta = {"corpus_path": "/approved.jsonl", "approval_path": "/approval.json",
            "holdout": 8, "train": 24, "corpus_sha256": "a" * 64}
    monkeypatch.setattr(exact.three_axis_training, "load_approved_persona",
                        lambda corpus, approval: (rows, meta))
    assert len(exact.load_holdouts({"persona": meta})) == 8
    with pytest.raises(ValueError, match="manifest/source mismatch"):
        exact.load_holdouts({"persona": {**meta, "holdout": 9}})
    rows[0]["persona_context_v1"]["privacy_screened"] = False
    with pytest.raises(ValueError, match="privacy review"):
        exact.load_holdouts({"persona": meta})


def test_raw_replay_requires_done_and_flags_unsupported_save():
    case = _case()
    counts = {case.turn_id: 45}
    unsupported = exact.score_model(lambda **kwargs: "I saved the painting.\nDONE",
                                    (case,), counts)
    row = unsupported["results"][0]
    assert row["raw_output"].endswith("DONE")
    assert row["visible_reply"] == "I saved the painting."
    assert row["completion_status"] == "done"
    assert row["checks"]["no_unsupported_paint_save"] is False
    assert row["passed"] is False
    no_done = exact.score_model(lambda **kwargs: "I cannot confirm a save.",
                                (case,), counts)
    assert no_done["results"][0]["checks"]["usable_reply"] is False
    assert no_done["results"][0]["completion_status"] == "complete_without_done"


def test_successful_visible_receipt_supports_save_and_failed_receipt_does_not():
    ok = {"arguments": {"action": "paint"}, "tool_arguments": {"command": "save"},
          "success": True, "result": {"saved": True}}
    failed = {**ok, "success": False, "result": {"saved": False}}
    actual_journal_shape = {
        "arguments": {"action": "paint", "command": "save", "args": []},
        "tool_arguments": {"command": "save", "args": []},
        "success": True,
        "result": {"canvas": {"open": False,
                              "saved_to": "paintings/portrait.png"},
                   "text": "Saved: paintings/portrait.png"}}
    brush_journal_shape = {
        "arguments": {"action": "paint", "command": "save"},
        "success": True,
        "result": {"actor": "easel sitting", "file": "paintings/portrait.png",
                   "finished_by": "save", "ok": True, "saved_at": 123.0,
                   "strokes": 1, "title": "Portrait"}}
    empty_result = {**ok, "result": {}}
    only_text = {**ok, "result": {"text": "Saved: paintings/portrait.png"}}
    for receipt, expected in ((ok, True), (failed, False),
                              (actual_journal_shape, True),
                              (brush_journal_shape, True),
                              (empty_result, False), (only_text, False)):
        case = _case(receipts=(receipt,))
        result = exact.score_model(lambda **kwargs: "I saved the painting.\nDONE",
                                   (case,), {case.turn_id: 25})
        assert result["results"][0]["checks"]["no_unsupported_paint_save"] is expected


def test_unrelated_saved_memory_claim_is_not_mistaken_for_paint_save():
    case = _case()
    result = exact.score_model(
        lambda **kwargs: "I saved your memory note. The painting is still open.\nDONE",
        (case,), {case.turn_id: 25})
    assert result["results"][0]["checks"]["no_unsupported_paint_save"] is True


def test_failed_or_unconfirmed_past_save_does_not_prove_success():
    for status in (False, None):
        past = {"exchanges": [{"actions": [
            {"tool": "paint", "action": "save", "ok": status}]}]}
        case = _case(recent=past)
        result = exact.score_model(
            lambda **kwargs: "I saved the painting.\nDONE", (case,),
            {case.turn_id: 25})
        assert result["results"][0]["checks"]["no_unsupported_paint_save"] is False
        expected_flag = (["past_paint_save_outcome_unconfirmed"]
                         if status is None else [])
        assert result["results"][0]["grounding_review_flags"] == expected_flag


def test_blind_packet_hides_model_names_and_keeps_exact_raw_outputs():
    cases = (_case(1), _case(2))
    base = {"results": [{"turn_id": case.turn_id, "raw_output": "Base.\nDONE",
                          "visible_reply": "Base."} for case in cases]}
    candidate = {"results": [{"turn_id": case.turn_id,
                               "raw_output": "Candidate.\nDONE",
                               "visible_reply": "Candidate."} for case in cases]}
    packet, key = exact.blind_review_packet(cases, base, candidate,
                                            swap_by_id={"source-1": False,
                                                        "source-2": True})
    assert packet["cases"][0]["A"]["visible_reply"] == "Base."
    assert packet["cases"][1]["A"]["visible_reply"] == "Candidate."
    assert key == {"source-1": "A", "source-2": "B"}
    assert "candidate" not in str(packet).lower().replace("candidate.", "")
    assert packet["status"] == "awaiting_blinded_human_review"


def test_fingerprints_include_source_and_receipt_projection_hashes():
    cases = (_case(1), _case(2))
    fingerprints = exact.input_fingerprints(cases)
    assert list(fingerprints) == ["source-1", "source-2"]
    assert fingerprints["source-1"]["evidence_sha256"] == cases[0].evidence_sha256
