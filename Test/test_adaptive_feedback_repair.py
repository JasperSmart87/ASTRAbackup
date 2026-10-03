"""Source-disjoint, two-turn reasoning repair with model-specific feedback."""
from __future__ import annotations

from copy import deepcopy
import json

from tools import adaptive_feedback_repair as repair


def test_bank_is_new_and_includes_unchanged_updates():
    assert repair.validate() == {"cases": 12, "graph": 6, "allocation": 6}
    assert len({case.id for case in repair.cases()}) == 12
    assert sum(not repair.oracle(case)["revised"] for case in repair.cases()) >= 2
    assert len(set(repair.input_fingerprints().values())) == 12


def test_feedback_gives_failed_check_without_oracle_json():
    graph = repair.cases()[0]
    expected = repair.oracle(graph)
    wrong = deepcopy(expected)
    wrong["after"]["sources"] = expected["before"]["sources"]
    notice = repair.feedback(graph, json.dumps(wrong))
    assert "RETRACTed" in notice
    assert json.dumps(expected, separators=(",", ":")) not in notice

    alloc = next(case for case in repair.cases() if case.id == "repair-allocate-shrink")
    wrong = deepcopy(repair.oracle(alloc))
    wrong["after"]["chosen"] = wrong["before"]["chosen"]
    notice = repair.feedback(alloc, json.dumps(wrong))
    assert "exceeds the updated capacity" in notice
    assert json.dumps(repair.oracle(alloc), separators=(",", ":")) not in notice


def test_each_model_gets_own_first_answer_and_feedback_in_second_turn():
    bank = {repair.prompt(case): case for case in repair.cases()}
    seen = []

    def generate(*, messages, max_context_tokens, max_new_tokens):
        assert max_context_tokens == repair.MAX_CONTEXT
        assert max_new_tokens == repair.MAX_NEW
        case = bank[messages[1]["content"]]
        correct = repair.oracle(case)
        if len(messages) == 2:
            wrong = {**correct, "revised": not correct["revised"]}
            return json.dumps(wrong, separators=(",", ":"))
        assert messages[2]["role"] == "assistant"
        assert messages[3]["role"] == "user"
        assert "Validation feedback" in messages[3]["content"]
        seen.append(case.id)
        return json.dumps(correct, separators=(",", ":"))

    result = repair.evaluate(generate)
    assert result["cases"] == 12
    assert result["first_correct"] == 0
    assert result["final_correct"] == 12
    assert result["repaired"] == 12
    assert result["regressed_after_feedback"] == 0
    assert seen == [case.id for case in repair.cases()]
    assert all(row["first_raw"] and row["second_raw"] and row["feedback"]
               and len(row["first_input_sha256"]) == 64
               and len(row["second_input_sha256"]) == 64
               for row in result["results"])


def test_generation_error_is_recorded_as_failed_proposal():
    def generate(*, messages, **_kwargs):
        if len(messages) == 2:
            raise RuntimeError("offline model failed")
        return "{}"

    result = repair.evaluate(generate)
    assert result["first_correct"] == 0
    assert result["final_correct"] == 0
    assert all("RuntimeError" in row["first_error"]
               and row["first_raw"] == "" for row in result["results"])

