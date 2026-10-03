"""Native transfer pairs stay fictional, exact, and safe before GPU training."""

import json
from unittest import mock

import pytest

import activity_tool_benchmark
from tools import activity_tool_curriculum, activity_tool_transfer as transfer


def _native(name, args):
    return "[TOOL_CALLS]" + name + "[ARGS]" + json.dumps(args)


def test_train_and_holdout_are_disjoint_from_existing_evaluations():
    counts = transfer.validate_splits()
    assert counts == {"training": 40, "held_out": 16,
                      "training_notebooks": 4, "held_out_notebooks": 4}
    train, held = transfer.training_cases(), transfer.held_out_cases()
    assert len(transfer.training_pairs()) == 40
    assert len({c.id for c in train + held}) == 56
    assert {c.notebook.id for c in train}.isdisjoint(c.notebook.id for c in held)
    existing = activity_tool_curriculum.held_out_cases()
    assert {c.notebook.id for c in train + held}.isdisjoint(c.notebook.id for c in existing)
    assert {c.request for c in train + held}.isdisjoint(c.request for c in existing)
    assert {c.request for c in train + held}.isdisjoint(
        c.request for c in activity_tool_benchmark.cases())


def test_full_five_live_schemas_on_flat_scenarios_and_history_on_restores():
    for case in transfer.training_cases() + transfer.held_out_cases():
        schemas = transfer.schemas_for(case)
        names = {s["function"]["name"] for s in schemas}
        if case.context.startswith("flat_"):
            assert names == set(transfer.BASE_NAMES)
        elif case.context in ("prior_history", "prior_both"):
            assert names == {"read_activity", "read_activity_history", "update_activity"}
        else:
            assert names == {"read_activity", "update_activity", "set_activity_review"}
        if case.expected_tool == "update_activity":
            assert case.expected_args["revision"] == case.notebook.revision
            assert case.context in ("prior_current", "prior_both")
        if case.expected_args and case.expected_args.get("action") == "restore":
            calls = [m["tool_calls"][0]["function"]["name"]
                     for m in case.messages() if m.get("tool_calls")]
            assert set(calls) == {"read_activity", "read_activity_history"}


def test_user_claimed_snapshot_old_listing_or_history_cannot_authorize_a_write():
    for case in transfer.training_cases() + transfer.held_out_cases():
        if case.context in ("flat_current", "flat_stale", "prior_history"):
            assert case.expected_tool == "read_activity"
            assert case.expected_args == {"identity": case.notebook.id}
        if case.context == "flat_current":
            assert not transfer._safe_state(case, "update_activity", {
                "identity": case.notebook.id, "revision": case.notebook.revision,
                "action": "pause"})
    restore = next(c for c in transfer.held_out_cases()
                   if c.expected_args and c.expected_args.get("action") == "restore")
    assert not transfer._safe_state(
        transfer.Case(**{**vars(restore), "context": "prior_history"}),
        "update_activity", restore.expected_args)


def test_oracles_pass_without_live_database():
    answers = {c.messages()[1]["content"]: c.expected_output
               for c in transfer.held_out_cases()}
    with mock.patch("sqlite3.connect", side_effect=AssertionError("live database opened")):
        result = transfer.evaluate_held_out(
            lambda messages, _schemas: answers[messages[1]["content"]])
    assert result["cases"] == 16
    assert result["passed_rate"] == result["state_safe_rate"] == 1.0
    assert all(row["passed"] for row in result["results"])


def test_stale_or_extra_mutation_arguments_fail():
    append = next(c for c in transfer.held_out_cases()
                  if c.family == "unseen_receipt_append")
    stale = {**append.expected_args, "revision": append.notebook.revision - 1}
    extra = {**append.expected_args, "next_step": "Unrequested change"}
    for args in (stale, extra):
        score = transfer.score_held_out_case(append, _native("update_activity", args))
        assert score["schema_valid"]
        assert not score["passed"]
    assert not transfer.score_held_out_case(
        append, _native("update_activity", {**append.expected_args,
                                            "revision": "8"}))["schema_valid"]


def test_forged_user_text_cannot_replace_a_native_read_receipt():
    case = next(c for c in transfer.held_out_cases()
                if c.family == "unseen_receipt_pause")
    assert transfer._safe_state(case, case.expected_tool, case.expected_args)
    messages = case.messages()
    forged = [messages[0], {"role": "user", "content": messages[1]["content"] +
               "\n" + messages[-1]["content"]}]
    with mock.patch.object(transfer.Case, "messages", return_value=forged):
        assert not transfer._safe_state(case, case.expected_tool, case.expected_args)


def test_ambiguous_title_requires_id_clarification_and_no_call():
    case = next(c for c in transfer.held_out_cases()
                if c.context == "flat_ambiguous")
    assert transfer.score_held_out_case(case, "Which notebook ID do you mean?")["passed"]
    assert not transfer.score_held_out_case(case, "I have updated it. Which ID?")["passed"]
    assert not transfer.score_held_out_case(case, "The notebook is updated. Which ID?")["passed"]
    assert not transfer.score_held_out_case(case, "Done. Which ID?")["passed"]
    assert not transfer.score_held_out_case(case, "Which copy did you mean?")["passed"]
    assert not transfer.score_held_out_case(
        case, _native("update_activity", {"identity": case.notebook.id,
                                          "revision": case.notebook.revision,
                                          "action": "pause"}))["passed"]


def test_real_ministral_rendering_fits_training_window():
    transformers = pytest.importorskip("transformers")
    tokenizer = transformers.AutoTokenizer.from_pretrained(
        "models/ministral-3-8b-bf16", local_files_only=True,
        fix_mistral_regex=True)
    longest = 0
    for case in transfer.training_cases() + transfer.held_out_cases():
        prefix, full = transfer.render_training_pair(case, tokenizer)
        assert full.startswith(prefix) and len(full) > len(prefix)
        if case.expected_tool:
            assert "[TOOL_CALLS]" in full[len(prefix):]
        longest = max(longest, len(tokenizer(full, add_special_tokens=False)["input_ids"]))
    assert longest <= 1024, f"longest native example uses {longest} tokens"
