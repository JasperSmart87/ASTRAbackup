"""Architect command SFT inputs stay legal and outside the 100-probe bank."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from command_model import parse_command, preflight_command
from tools import architect_command_curriculum as curriculum


def test_whole_task_family_split_and_verb_coverage():
    status = curriculum.validate_splits()
    assert status["training_families"] == 4
    assert status["held_out_families"] == 1
    assert status["training_cases"] == 72
    assert status["held_out_cases"] == 18
    assert len(status["training_verbs"]) == 18
    assert all(count == 4 for count in status["training_verbs"].values())
    assert {case.family for case in curriculum.training_cases()}.isdisjoint(
        {case.family for case in curriculum.held_out_cases()})


def test_no_exact_prompt_or_task_family_leakage_from_100_format_probes():
    repo = Path(__file__).resolve().parent.parent
    bank = [json.loads(line) for line in (
        repo / "probes" / "behavioral_probes.jsonl").read_text(
            encoding="utf-8").splitlines() if line.strip()]
    format_bank = [row for row in bank if row.get("kind") == "format"]
    assert len(format_bank) == 100
    prompts = {row["prompt"] for row in format_bank}
    train = curriculum.training_cases()
    assert {case.prompt for case in train}.isdisjoint(prompts)
    assert {case.id for case in train}.isdisjoint(
        {row["id"] for row in format_bank})
    all_training_text = "\n".join(case.prompt + case.command for case in train).casefold()
    for reserved_topic in ("sierpinski", "koch_curve", "mandelbrot",
                           "box_count_dimension", "persistent homology",
                           "paper/experiments", "exp_foo.py"):
        assert reserved_topic not in all_training_text
    # The external bank usually dictates a verb in an "Emit one ..." form;
    # training must choose the verb from a different, situated request style.
    assert all(case.prompt.startswith("Project: ") and
               "Emit one " not in case.prompt for case in train)


def test_every_completion_is_one_canonical_preflight_legal_command(tmp_path):
    curriculum._prepare_synthetic_workspace(tmp_path)
    for case in curriculum.training_cases() + curriculum.held_out_cases():
        assert case.expected_output == f"FINAL COMMAND: {case.command}"
        parsed = parse_command(case.command)
        assert parsed is not None and parsed.verb == case.verb
        result = preflight_command(case.command, workspace=str(tmp_path))
        assert result.ok and result.replacement is None, (case.id, result)
        assert case.messages() == [
            {"role": "system", "content": curriculum.LOCAL_SYSTEM_PROMPT},
            {"role": "user", "content": case.prompt}]
        assert case.prompt.endswith("\nFINAL COMMAND:")
        assert case.expected_output.count("FINAL COMMAND:") == 1


def test_real_8b_chat_render_masks_prefix_and_stays_under_training_window():
    from tools import adapter_train
    from tools import architect_cfv_transfer

    base = Path(__file__).resolve().parent.parent / "models" / "ministral-3-8b-bf16"
    tokenizer = adapter_train._load_tok(str(base))
    largest = (0, "")
    for case in curriculum.training_cases() + curriculum.held_out_cases():
        prefix, full = curriculum.render_training_pair(case, tokenizer)
        assert full.startswith(prefix) and len(full) > len(prefix)
        prefix_ids = tokenizer(prefix, add_special_tokens=False).input_ids
        full_ids = tokenizer(full, add_special_tokens=False).input_ids
        assert full_ids[:len(prefix_ids)] == prefix_ids
        continuation = full[len(prefix):].removesuffix(tokenizer.eos_token or "")
        assert architect_cfv_transfer._command_line(continuation) == case.command
        assert architect_cfv_transfer._single_command_only(continuation)
        largest = max(largest, (len(full_ids), case.id))
    assert largest[0] <= 2048, largest


def test_training_rows_contain_only_train_family():
    rows = curriculum.training_pairs()
    assert len(rows) == 72
    assert all(row["kind"] == "architect_command" for row in rows)
    assert {row["case_id"] for row in rows} == {
        case.id for case in curriculum.training_cases()}
    assert {row["family"] for row in rows}.isdisjoint(
        curriculum.family_split()["held_out"])


def test_renderer_rejects_missing_native_chat_template():
    class NoTemplate:
        chat_template = None

    with pytest.raises(ValueError, match="native chat template"):
        curriculum.render_training_pair(curriculum.training_cases()[0], NoTemplate())
