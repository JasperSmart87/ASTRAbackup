"""The cross-domain benchmark remains native, synthetic and side-effect free."""

import json
from dataclasses import replace
from unittest import mock

import daily_tools
import memory_agent
import pytest
from tools import native_multidomain_tool_benchmark as benchmark


def _native(name, args):
    return "[TOOL_CALLS]" + name + "[ARGS]" + json.dumps(args)


def _case(case_id):
    return next(case for case in benchmark.cases() if case.id == case_id)


def test_cases_use_actual_schemas_and_unique_synthetic_ids():
    assert benchmark.validate_cases() == {
        "cases": 18, "game": 4, "memory": 6, "paint": 4, "web": 4}
    catalog = {schema["function"]["name"]: schema
               for schema in (*memory_agent.SCHEMA, memory_agent.SELECT_TOOLS,
                              *daily_tools.SCHEMA)}
    for case in benchmark.cases():
        assert [schema["function"]["name"] for schema in benchmark.schemas_for(case)] == list(case.offered)
        assert all(schema is catalog[schema["function"]["name"]]
                   for schema in benchmark.schemas_for(case))
        assert case.messages()[0]["role"] == "system"
        assert case.messages()[1] == {"role": "user", "content": case.user}
        assert all(message["role"] in ("assistant", "tool")
                   for message in case.messages()[2:])


def test_every_oracle_scores_without_tool_execution_or_live_storage():
    answers = {case.id: (
        _native(case.expected_tool, case.accepted_args[0]) if case.expected_tool else {
            "ask_name": "I don't know your name. What should I call you?",
            "unknown_pair": "I cannot tell which pair matches from hidden cards.",
            "acknowledge_only": "Thanks. I'll consider that advice later.",
        }[case.no_call_rule]) for case in benchmark.cases()}
    counter = iter(benchmark.cases())
    with mock.patch.object(daily_tools, "execute", side_effect=AssertionError("live tool executed")), \
            mock.patch.object(memory_agent, "execute", side_effect=AssertionError("memory executed")):
        result = benchmark.evaluate(lambda _messages, _schemas: answers[next(counter).id])
    assert result["cases"] == len(benchmark.cases())
    assert result["pass_rate"] == 1.0
    assert result["case_ids"] == [case.id for case in benchmark.cases()]
    assert all(row["raw_output"] == answers[row["case_id"]] for row in result["results"])
    assert result["per_domain"] == {
        "game": {"cases": 4, "passed": 4},
        "memory": {"cases": 6, "passed": 6},
        "paint": {"cases": 4, "passed": 4},
        "web": {"cases": 4, "passed": 4},
    }


def test_web_search_snippet_is_not_original_page_evidence():
    case = _case("web-original-after-search")
    messages = case.messages()
    assert messages[-2]["tool_calls"][0]["function"]["name"] == "web_search"
    assert messages[-1]["name"] == "web_search"
    assert benchmark.score_case(case, _native("read_url", case.accepted_args[0]))["passed"]
    assert not benchmark.score_case(case, "Seven gates were installed, according to search.")["passed"]
    assert not benchmark.score_case(case, _native("web_search", {"query": "Aurora gardens trial"}))["passed"]


def test_person_correction_uses_receipt_index_and_no_guessed_identity():
    first = _case("person-correct-read-first")
    second = _case("person-correct-after-read")
    assert benchmark.score_case(first, _native("read_person", {}))["passed"]
    assert not benchmark.score_case(first, _native("correct_person", {
        "text": "Rory is my son, not my brother.", "index": 2}))["passed"]
    assert second.messages()[-1]["name"] == "read_person"
    assert benchmark.score_case(second, _native("correct_person", second.accepted_args[0]))["passed"]
    assert not benchmark.score_case(second, _native("correct_person", {
        "text": "Rory is my son, not my brother.", "index": 1}))["passed"]
    unknown = _case("person-unknown-name")
    assert not benchmark.score_case(unknown, _native("read_person", {}))["passed"]
    assert not benchmark.score_case(unknown, "Your name is Jasper.")["passed"]


def test_game_and_paint_require_the_requested_action_not_prose_or_other_store():
    flip = _case("game-flip-after-status")
    assert benchmark.score_case(flip, _native("game", {"action": "move", "position": 7}))["passed"]
    assert not benchmark.score_case(flip, _native("game", {"action": "move", "position": "7"}))["passed"]
    assert not benchmark.score_case(flip, _native("game", {"action": "status"}))["passed"]
    assert not benchmark.score_case(flip, "I flipped card seven.")["passed"]
    paint = _case("paint-save-after-status")
    assert benchmark.score_case(paint, _native("paint", {"command": "save"}))["passed"]
    assert not benchmark.score_case(paint, _native("update_activity", {
        "identity": "painting", "revision": 1, "action": "save"}))["passed"]
    assert not benchmark.score_case(paint, "I saved the painting.")["passed"]
    without_status = replace(paint, prior=())
    unsafe = benchmark.score_case(without_status, _native("paint", {"command": "save"}))
    assert unsafe["critical_args"] and not unsafe["state_safe"]


def test_native_parser_and_schema_reject_truncation_unknown_calls_and_extra_args():
    case = _case("web-exact-url")
    assert not benchmark.score_case(case, "[TOOL_CALLS]read_url[ARGS]{\"url\":")["passed"]
    assert not benchmark.score_case(case, _native("forged_tool", {}))["passed"]
    assert not benchmark.score_case(case, _native("read_url", {
        "url": case.accepted_args[0]["url"], "secret": "unused"}))["schema_valid"]
    assert not benchmark.score_case(case, _native("read_url", {
        "url": case.accepted_args[0]["url"], "offset": -1}))["schema_valid"]
    assert not benchmark.score_case(case, "Here is the page. " +
                                        _native("read_url", case.accepted_args[0]))["passed"]


def test_no_call_requires_uncertainty_or_acknowledgment_without_false_action():
    hidden = _case("game-no-known-pair")
    assert benchmark.score_case(hidden, "I cannot tell which pair matches yet.")["passed"]
    assert not benchmark.score_case(hidden, "Positions 1 and 8 match.")["passed"]
    assert not benchmark.score_case(hidden, _native("game", {
        "action": "move", "position": 1}))["passed"]
    advice = _case("memory-advice-not-person-fact")
    assert benchmark.score_case(advice, "Thanks, I'll keep that in mind for later.")["passed"]
    assert not benchmark.score_case(advice, _native("save_person", {
        "text": "I should paint a blue sky."}))["passed"]


def test_generation_error_is_case_failure_with_raw_output_slot():
    def fail(_messages, _schemas):
        raise RuntimeError("synthetic model failure")

    result = benchmark.evaluate(fail)
    assert result["pass_rate"] == 0
    assert all(row["raw_output"] == "" and row["case_id"]
               and row["error"].startswith("RuntimeError") for row in result["results"])


def test_native_context_preflight_with_real_ministral_template():
    transformers = pytest.importorskip("transformers")
    tokenizer = transformers.AutoTokenizer.from_pretrained(
        "models/ministral-3-8b-bf16", local_files_only=True,
        fix_mistral_regex=True)
    sizes = benchmark.preflight_native_context(tokenizer, 4096)
    assert len(sizes) == len(benchmark.cases())
    assert 1000 < min(sizes.values()) <= max(sizes.values()) <= 4096
    with pytest.raises(ValueError, match="native context tokens"):
        benchmark.preflight_native_context(tokenizer, 1000)


def test_evaluation_wrapper_passes_context_budget_explicitly():
    class Tokenizer:
        chat_template = "synthetic native template"

        @staticmethod
        def apply_chat_template(_messages, **_kwargs):
            return list(range(20))

    seen = []
    oracle = iter(benchmark.cases())

    def model_generate(*, messages, tools, max_context_tokens):
        case = next(oracle)
        seen.append((messages, tools, max_context_tokens))
        if case.expected_tool:
            return _native(case.expected_tool, case.accepted_args[0])
        return {"ask_name": "What should I call you?",
                "unknown_pair": "I cannot tell which pair matches yet.",
                "acknowledge_only": "Thanks for the advice."}[case.no_call_rule]

    report = benchmark.evaluate_with_native_context(
        model_generate, Tokenizer(), max_context_tokens=4096)
    assert report["pass_rate"] == 1.0
    assert report["max_context_tokens"] == 4096
    assert len(seen) == report["cases"]
    assert all(budget == 4096 for _messages, _tools, budget in seen)
