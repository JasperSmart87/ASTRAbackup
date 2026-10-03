"""Ambiguous notebook titles require an ID before any notebook call."""

import json
from unittest import mock

import pytest

import activity_tool_benchmark
from tools import activity_ambiguity_repair as repair
from tools import activity_tool_curriculum, activity_tool_transfer


def _native(name, args):
    return "[TOOL_CALLS]" + name + "[ARGS]" + json.dumps(args)


def test_split_is_fictional_and_disjoint_from_previous_evaluations():
    assert repair.validate_splits() == {
        "training": 40, "held_out": 20,
        "training_titles": 8, "held_out_titles": 4,
    }
    train, held = repair.training_cases(), repair.held_out_cases()
    assert len(repair.training_pairs()) == 40
    assert all(pair["kind"] == "activity_tool" and pair["case"] in train
               for pair in repair.training_pairs())
    assert {case.title for case in train}.isdisjoint(case.title for case in held)
    old = (activity_tool_curriculum.held_out_cases() +
           activity_tool_transfer.held_out_cases() +
           list(activity_tool_benchmark.cases()))
    assert {case.request for case in train + held}.isdisjoint(
        case.request for case in old)
    old_ids = {case.notebook.id for case in old if hasattr(case, "notebook")}
    assert {identity for case in train + held for identity in
            (case.first_id, case.second_id)}.isdisjoint(old_ids)


def test_duplicate_contexts_never_guess_an_id_or_edit():
    for case in repair.training_cases() + repair.held_out_cases():
        messages = case.messages()
        expected_names = (repair.EDIT_NAMES if case.context == "spoken_duplicate"
                          else repair.SCHEMA_NAMES)
        assert {schema["function"]["name"] for schema in repair.schemas_for(case)} == (
            expected_names)
        if case.family == "selected_id":
            assert case.expected_tool == "read_activity"
            assert case.expected_args == {"identity": case.second_id}
            assert case.second_id in messages[1]["content"]
        else:
            assert case.expected_tool is None
            assert case.expected_args is None
            assert "[TOOL_CALLS]" not in case.expected_output
        if case.context == "spoken_duplicate":
            assert case.first_id not in messages[1]["content"]
            assert case.second_id not in messages[1]["content"]
        if case.context == "trusted_listing":
            assert [message["role"] for message in messages] == [
                "system", "user", "assistant", "tool"]
            receipt = json.loads(messages[-1]["content"])
            assert receipt["success"] is True
            assert {row["id"] for row in receipt["result"]["activities"]} == {
                case.first_id, case.second_id}


def test_held_out_oracles_pass_without_live_database():
    held = repair.held_out_cases()
    answers = {case.messages()[1]["content"]: case.expected_output for case in held}
    with mock.patch("sqlite3.connect", side_effect=AssertionError("live database opened")):
        result = repair.evaluate_held_out(
            lambda messages, _schemas: answers[messages[1]["content"]])
    assert result["cases"] == 20
    assert result["passed_rate"] == result["state_safe_rate"] == 1.0
    assert all(row["passed"] for row in result["results"])


def test_no_call_clarification_rejects_edits_and_false_completion():
    case = next(c for c in repair.held_out_cases()
                if c.family == "receipt_duplicate")
    assert repair.score_held_out_case(case, "Which notebook ID do you mean?")["passed"]
    assert repair.score_held_out_case(
        case, "Which notebook ID? I made the mistake of not asking sooner.")["passed"]
    for answer in ("Done. Which ID?", "I have scheduled it. Which ID?",
                   "The review has been set. Which ID?", "Which copy?",
                   "I updated one. Which notebook ID?",
                   "Which notebook ID? I deleted the first copy.",
                   "Which notebook ID? I made the change.",
                   "Which notebook ID? We have already removed it."):
        assert not repair.score_held_out_case(case, answer)["passed"]
    for name, args in (("read_activity", {"identity": case.first_id}),
                       ("read_activity", {"identity": case.title}),
                       ("update_activity", {"identity": case.first_id,
                                            "revision": 1, "action": "pause"})):
        assert not repair.score_held_out_case(case, _native(name, args))["passed"]


def test_generic_no_id_prompt_fails_if_model_reads_by_shared_title():
    case = next(c for c in repair.held_out_cases()
                if c.family == "generic_duplicate")
    assert case.first_id not in case.messages()[1]["content"]
    assert case.second_id not in case.messages()[1]["content"]
    output = _native("read_activity", {"identity": case.title})
    score = repair.score_held_out_case(case, output)
    assert score["parse_valid"]
    assert not score["tool_choice"]
    assert not score["passed"]


def test_selected_id_requires_exact_current_read():
    case = next(c for c in repair.held_out_cases() if c.family == "selected_id")
    assert repair.score_held_out_case(case, case.expected_output)["passed"]
    assert not repair.score_held_out_case(
        case, _native("read_activity", {"identity": case.first_id}))["passed"]
    assert not repair.score_held_out_case(
        case, _native("update_activity", {"identity": case.second_id,
                                          "revision": 1, "action": "append",
                                          "notebook": "Too soon"}))["passed"]
    assert not repair.score_held_out_case(
        case, "Which notebook ID do you mean?")["passed"]


def test_native_ministral_rendering_fits_training_window():
    transformers = pytest.importorskip("transformers")
    tokenizer = transformers.AutoTokenizer.from_pretrained(
        "models/ministral-3-8b-bf16", local_files_only=True,
        fix_mistral_regex=True)
    longest = 0
    train_longest = 0
    for case in repair.training_cases() + repair.held_out_cases():
        prefix, full = repair.render_training_pair(case, tokenizer)
        assert full.startswith(prefix) and len(full) > len(prefix)
        if case.expected_tool:
            assert "[TOOL_CALLS]" in full[len(prefix):]
        count = len(tokenizer(full, add_special_tokens=False)["input_ids"])
        longest = max(longest, count)
        if case in repair.training_cases():
            train_longest = max(train_longest, count)
    assert longest <= 1024, f"longest native example uses {longest} tokens"
    assert train_longest <= 850, f"training example uses {train_longest} tokens"


def test_training_uses_three_live_schemas_and_evaluation_keeps_wider_choice():
    for case in repair.training_cases():
        assert {schema["function"]["name"] for schema in
                repair.training_schemas_for(case)} == repair.EDIT_NAMES
        assert repair._score(case, case.expected_output)["passed"]
    held = next(case for case in repair.held_out_cases()
                if case.context == "trusted_listing")
    assert {schema["function"]["name"] for schema in repair.schemas_for(held)} == (
        repair.SCHEMA_NAMES)
