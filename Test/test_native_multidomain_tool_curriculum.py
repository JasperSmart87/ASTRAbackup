"""Focused source/disjointness and native-render checks for daily-tool SFT."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from tools import native_multidomain_tool_curriculum as curriculum


def test_split_reserves_whole_episodes_and_has_all_four_domains():
    details = curriculum.validate_splits()
    assert details["training_episodes"] == 16
    assert details["held_out_episodes"] == 4
    assert details["training_cases"] == 92
    assert details["held_out_cases"] == 23
    assert details["training_by_domain"] == {
        "web": 16, "game": 16, "paint": 28, "memory": 32}
    train, held = curriculum.training_cases(), curriculum.held_out_cases()
    assert {case.episode_id for case in train}.isdisjoint(
        {case.episode_id for case in held})
    assert {case.user for case in train}.isdisjoint({case.user for case in held})
    assert curriculum.episode_split() == curriculum.episode_split()


def test_no_exact_overlap_with_separate_multidomain_benchmark():
    from tools import native_multidomain_tool_benchmark as benchmark

    train = curriculum.training_cases()
    held = benchmark.cases()
    assert {case.id for case in train}.isdisjoint({case.id for case in held})
    assert {case.user for case in train}.isdisjoint({case.user for case in held})
    train_text = json.dumps([case.messages() for case in train], sort_keys=True)
    held_text = json.dumps([case.messages() for case in held], sort_keys=True)
    url_pattern = r"https?://[^\s\"']+"
    assert set(re.findall(url_pattern, train_text)).isdisjoint(
        set(re.findall(url_pattern, held_text)))
    for held_out_string in ("Blue Lanterns", "Aurora gardens", "Rory is my son",
                            "seven gates", "position 7"):
        assert held_out_string.casefold() not in train_text.casefold()


def test_every_oracle_uses_unmodified_live_schema_and_ordered_history():
    import daily_tools
    import memory_agent

    registry = {entry["function"]["name"]: entry for entry in (
        memory_agent.SCHEMA + daily_tools.SCHEMA +
        [memory_agent.SELECT_TOOLS, memory_agent.FINISH_TASK])}
    for case in curriculum.training_cases() + curriculum.held_out_cases():
        schemas = curriculum.schemas_for(case)
        assert [entry["function"]["name"] for entry in schemas] == list(case.offered)
        assert all(entry == registry[entry["function"]["name"]]
                   for entry in schemas)
        assert [message["role"] for message in case.messages()[:2]] == [
            "system", "user"]
        assert len(case.prior) % 2 == 0
        for call, receipt in zip(case.prior[::2], case.prior[1::2]):
            assert call["role"] == "assistant"
            assert receipt["role"] == "tool"
            assert receipt["tool_call_id"] == call["tool_calls"][0]["id"]
        if case.expected_tool is None:
            assert case.answer.strip()
        else:
            assert case.expected_tool in case.offered
            assert case.expected_args is not None


def test_failure_branches_do_not_supervise_false_completion():
    by_id = {case.id: case for case in curriculum.training_cases() +
             curriculum.held_out_cases()}
    for episode in curriculum.episode_split()["training"] + \
                   curriculum.episode_split()["held_out"]:
        if episode.startswith("web-"):
            case = by_id[f"{episode}-failed-fetch"]
            assert case.expected_tool is None
            assert "cannot check" in case.answer
        elif episode.startswith("game-"):
            case = by_id[f"{episode}-rejected"]
            assert case.expected_tool is None
            assert "rejected" in case.answer
        elif episode.startswith("paint-"):
            case = by_id[f"{episode}-save-failed"]
            assert case.expected_tool is None
            assert "cannot call the painting saved" in case.answer
        else:
            stale = by_id[f"{episode}-stale-index-reread"]
            failed = by_id[f"{episode}-correction-failed"]
            assert stale.expected_tool == "read_person"
            assert failed.expected_tool is None
            assert "did not save" in failed.answer


def test_native_chat_render_is_completion_only_and_fits_8b_window():
    from tools import adapter_train
    from local_runtime import parse_tool_response

    base = Path(__file__).resolve().parent.parent / "models" / "ministral-3-8b-bf16"
    tokenizer = adapter_train._load_tok(str(base))
    largest = (0, "")
    for case in curriculum.training_cases() + curriculum.held_out_cases():
        prefix, full = curriculum.render_training_pair(case, tokenizer)
        assert full.startswith(prefix) and len(full) > len(prefix)
        add_special = not bool(getattr(tokenizer, "chat_template", None))
        full_tokens = tokenizer(full, add_special_tokens=add_special).input_ids
        prefix_tokens = tokenizer(prefix, add_special_tokens=add_special).input_ids
        assert full_tokens[:len(prefix_tokens)] == prefix_tokens
        content, calls = parse_tool_response(
            full[len(prefix):], curriculum.schemas_for(case),
            eos_token=tokenizer.eos_token)
        if case.expected_tool is None:
            assert not calls and content == case.answer
        else:
            assert len(calls) == 1 and not content
            assert calls[0]["function"]["name"] == case.expected_tool
            assert json.loads(calls[0]["function"]["arguments"]) == case.expected_args
        largest = max(largest, (len(full_tokens), case.id))
    assert largest[0] <= 2048, f"native training case exceeds window: {largest}"


def test_training_rows_include_only_training_partition():
    rows = curriculum.training_pairs()
    assert len(rows) == 92
    assert all(row["kind"] == "native_multidomain_tool" for row in rows)
    assert {row["case_id"] for row in rows} == {
        case.id for case in curriculum.training_cases()}
    assert {row["episode_id"] for row in rows}.isdisjoint(
        curriculum.episode_split()["held_out"])


def test_renderer_rejects_missing_native_template():
    class NoTemplate:
        chat_template = None

    with pytest.raises(ValueError, match="native chat template"):
        curriculum.render_training_pair(curriculum.training_cases()[0], NoTemplate())
