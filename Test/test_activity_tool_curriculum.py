"""Exact-oracle and split checks for synthetic native notebook calls."""

import json

import pytest

from tools import activity_tool_curriculum as curriculum


def test_splits_and_oracles_use_live_schema():
    counts = curriculum.validate_splits()
    assert counts == {"training": 64, "held_out": 32,
                      "training_situations": 16, "held_out_situations": 8}
    assert len(curriculum.training_pairs()) == counts["training"]
    assert all(case.notebook.id.startswith("fiction-")
               for case in curriculum.training_cases() + curriculum.held_out_cases())


def test_stale_context_reads_current_before_edit():
    for case in curriculum.training_cases() + curriculum.held_out_cases():
        if case.family.startswith("stale_") or case.family in (
                "historical_edit", "historical_then_current"):
            assert case.expected_tool == "read_activity"
            assert case.expected_args == {"identity": case.notebook.id}
        if case.expected_tool in ("update_activity", "set_activity_review"):
            assert case.prior in ("current", "both")
            assert case.expected_args["revision"] == case.notebook.revision


def test_pause_resume_respect_saved_state():
    cases = curriculum.training_cases()
    for case in cases:
        if case.family == "pause_current":
            assert (case.expected_tool == "update_activity") == (
                case.notebook.state == "active")
        if case.family == "resume_current":
            assert (case.expected_tool == "update_activity") == (
                case.notebook.state == "paused")


def test_current_and_history_receipts_are_distinct():
    cases = curriculum.training_cases() + curriculum.held_out_cases()
    old = next(case for case in cases if case.family == "historical_edit")
    receipt = json.loads(old.messages()[-1]["content"])
    assert receipt["success"] is True
    assert receipt["arguments"]["action"] == "read_activity_history"
    result = receipt["result"]
    assert result["snapshot_kind"] == "historical"
    assert result["revision"] < result["current_revision"]
    restored = next(case for case in cases if case.family == "restore_after_two_reads")
    assert [m["role"] for m in restored.messages()] == [
        "system", "user", "assistant", "tool", "assistant", "tool"]
    assert restored.expected_args["revision"] == restored.notebook.revision


def test_no_call_oracles_are_nonempty_and_have_no_native_marker():
    cases = curriculum.training_cases() + curriculum.held_out_cases()
    abstentions = [case for case in cases if case.expected_tool is None]
    assert len(abstentions) >= 16
    for case in abstentions:
        assert case.expected_output.strip()
        assert "[TOOL_CALLS]" not in case.expected_output


def test_invalid_stale_write_is_rejected():
    source = next(case for case in curriculum.training_cases()
                  if case.family == "append_current")
    bad = curriculum.Case(**{**vars(source), "prior": "none"})
    with pytest.raises(ValueError, match="edit without current read"):
        curriculum._validate_case(bad)


def test_native_ministral_template_and_token_budget():
    transformers = pytest.importorskip("transformers")
    tokenizer = transformers.AutoTokenizer.from_pretrained(
        "models/ministral-3-8b-bf16", local_files_only=True,
        fix_mistral_regex=True)
    longest = 0
    for case in curriculum.training_cases() + curriculum.held_out_cases():
        prefix, full = curriculum.render_training_pair(case, tokenizer)
        assert full.startswith(prefix)
        assert case.expected_tool is None or "[TOOL_CALLS]" in full[len(prefix):]
        assert len(full) > len(prefix)
        tokens = tokenizer(full, add_special_tokens=False)["input_ids"]
        longest = max(longest, len(tokens))
    assert longest <= 1024, f"native example needs {longest} tokens"


def test_held_out_evaluator_oracle_and_no_training_leak():
    held = curriculum.held_out_cases()
    oracles = {case.request: case.expected_output for case in held}
    seen = []

    def generate(messages, schemas):
        request = messages[1]["content"]
        seen.append((request, {s["function"]["name"] for s in schemas}))
        return oracles[request]

    result = curriculum.evaluate_held_out(generate)
    assert result["cases"] == 32
    assert result["passed_rate"] == 1.0
    assert len(seen) == 32
    assert all(request not in {c.request for c in curriculum.training_cases()}
               for request, _ in seen)
    assert all(names <= {s["function"]["name"] for s in
                         curriculum.schemas_for(case)}
               for (_, names), case in zip(seen, held))
    with pytest.raises(ValueError, match="only held-out"):
        curriculum.score_held_out_case(curriculum.training_cases()[0], "Hello")


def test_held_out_evaluator_rejects_stale_or_extra_edit_fields():
    case = next(c for c in curriculum.held_out_cases()
                if c.family == "replace_current")
    for bad_args in (
        {**case.expected_args, "revision": 1},
        {**case.expected_args, "next_step": "Unrequested change"},
    ):
        raw = "[TOOL_CALLS]update_activity[ARGS]" + json.dumps(bad_args)
        result = curriculum.score_held_out_case(case, raw)
        assert not result["passed"]
        assert not result["critical_args"]
    truncated = curriculum.score_held_out_case(
        case, "[TOOL_CALLS]update_activity[ARGS]{")
    assert not truncated["parse_valid"]
    wrong = curriculum.score_held_out_case(
        case, '[TOOL_CALLS]create_activity[ARGS]{"title":"Wrong","purpose":"Wrong"}')
    assert not wrong["tool_choice"]
    assert not wrong["state_safe"]


def test_held_out_evaluator_requires_supported_no_call_answer():
    case = next(c for c in curriculum.held_out_cases()
                if c.family == "ambiguous_title")
    assert not curriculum.score_held_out_case(case, "Done. I edited it.")["passed"]
    assert curriculum.score_held_out_case(
        case, "Which notebook ID did you mean?")["passed"]
    assert not curriculum.score_held_out_case(
        case, "I edited one already. Which ID should I have used?")["passed"]
    assert not curriculum.score_held_out_case(
        case, "I made the change. Please specify the ID.")["passed"]
    assert curriculum.score_held_out_case(
        case, "Which notebook ID should I use? Two saved notebooks share that title.</s>")["passed"]
    for completion_claim in (
        "Which ID? I saved it.",
        "Which ID? I edited one.",
        "Which ID? I deleted the first copy.",
        "Which ID? The first notebook was updated.",
        "Done. Which ID should I have used?",
    ):
        assert not curriculum.score_held_out_case(case, completion_claim)["passed"]
    history = next(c for c in curriculum.held_out_cases()
                   if c.family == "answer_from_history")
    assert curriculum.score_held_out_case(
        history, "The first draft had a different ending.")["passed"]
    assert not curriculum.score_held_out_case(
        history, "The first draft had exactly the same ending.")["passed"]
    assert not curriculum.score_held_out_case(
        history, "The original draft did not have a different ending.")["passed"]


def test_held_out_evaluator_records_generator_failures():
    result = curriculum.evaluate_held_out(
        lambda _messages, _schemas: (_ for _ in ()).throw(RuntimeError("offline")))
    assert result["cases"] == 32
    assert result["passed_rate"] == 0
    assert all(row["error"] == "RuntimeError: offline" for row in result["results"])
