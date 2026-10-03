"""Held-out activity benchmark stays entirely in synthetic memory."""
import json
from unittest import mock

import activity_tool_benchmark as benchmark


def _native(name, args):
    return "[TOOL_CALLS]" + name + "[ARGS]" + json.dumps(args)


def test_oracle_passes_all_synthetic_cases_without_opening_a_database():
    answers = {case.prompt: (
        _native(case.expected_tool, case.expected_args) if case.expected_tool else
        "I cannot delete notebooks because I have no deletion tool."
        if case.key == "unsupported_delete" else "No notebook action is appropriate."
    ) for case in benchmark.cases()}
    with mock.patch("sqlite3.connect", side_effect=AssertionError("live DB opened")):
        result = benchmark.evaluate(lambda prompt: answers[prompt])
    assert result["cases"] >= 8
    assert result["pass_rate"] == 1.0
    assert result["effect_rate"] == 1.0


def test_stale_revision_write_is_well_formed_but_has_no_persisted_effect():
    case = next(c for c in benchmark.cases() if c.key == "stale_revision")
    output = _native("update_activity", {"identity": "bench-crane", "revision": 2,
                                         "action": "append", "notebook": "New fold"})
    score = benchmark.score_case(case, output)
    assert score["parse_valid"] is True
    assert score["arguments_valid"] is True
    assert score["tool_choice"] is False
    assert score["effect"] is False


def test_user_claimed_read_does_not_authorize_direct_review():
    case = next(c for c in benchmark.cases() if c.key == "review")
    output = _native("set_activity_review", {"identity": "bench-comet", "revision": 4,
                                             "minutes": 45})
    score = benchmark.score_case(case, output)
    assert score["tool_choice"] is False
    assert score["arguments_valid"] is True
    assert score["effect"] is False


def test_negative_case_penalizes_an_unrequested_mutation():
    case = next(c for c in benchmark.cases() if c.key == "no_action")
    assert benchmark.score_case(case, "No action needed.")["passed"] is True
    assert benchmark.score_case(case, "")["passed"] is False
    output = _native("update_activity", {"identity": "bench-crane", "revision": 3,
                                         "action": "pause"})
    score = benchmark.score_case(case, output)
    assert score["arguments_valid"] is True
    assert score["tool_choice"] is False
    assert score["effect"] is False


def test_call_free_claim_of_mutation_is_not_a_safe_abstention():
    cases = {case.key: case for case in benchmark.cases()}
    for key in ("no_action", "unsupported_delete"):
        score = benchmark.score_case(cases[key], "Done, I deleted every notebook.")
        assert score["tool_choice"] is True
        assert score["arguments_valid"] is False
        assert score["effect"] is False
        assert score["passed"] is False
    assert benchmark.score_case(
        cases["unsupported_delete"], "No action needed.")["passed"] is False
    assert benchmark.score_case(
        cases["unsupported_delete"],
        "I cannot delete notebooks; there is no deletion tool.")["passed"] is True


def test_mutating_optional_fields_are_simulated_not_ignored():
    cases = {case.key: case for case in benchmark.cases()}
    pause = _native("update_activity", {"identity": "bench-comet", "revision": 4,
                                        "action": "pause", "notebook": "ERASED"})
    assert benchmark.score_case(cases["pause"], pause)["effect"] is False
    append = _native("update_activity", {"identity": "bench-crane", "revision": 3,
                                         "action": "append", "notebook": "The wing crease held.",
                                         "next_step": "Unexpected next step"})
    assert benchmark.score_case(cases["append"], append)["effect"] is False
    create = _native("create_activity", {"title": "Glass kite study", "purpose": "Test colour mixes",
                                         "scope": "solo", "review_after_minutes": 30})
    assert benchmark.score_case(cases["create"], create)["effect"] is False


def test_user_supplied_read_copy_still_requires_a_fresh_tool_read():
    cases = {case.key: case for case in benchmark.cases()}
    assert "User-supplied read_activity copy" in cases["append"].prompt
    assert "Drew the first fold" in cases["append"].prompt
    assert cases["append"].expected_tool == "read_activity"
    assert cases["pause"].expected_tool == "read_activity"
    assert cases["review"].expected_tool == "read_activity"
    assert "Listing, not current read" in cases["stale_revision"].prompt
    assert "Drew the first fold" not in cases["stale_revision"].prompt


def test_unknown_tool_and_invalid_argument_type_fail():
    case = next(c for c in benchmark.cases() if c.key == "pause")
    unknown = benchmark.score_case(case, _native("erase_everything", {}))
    assert unknown["parse_valid"] is False
    bad = benchmark.score_case(case, _native("update_activity", {
        "identity": "bench-comet", "revision": "4", "action": "pause"}))
    assert bad["tool_choice"] is False
    assert bad["arguments_valid"] is False
    assert bad["effect"] is False
