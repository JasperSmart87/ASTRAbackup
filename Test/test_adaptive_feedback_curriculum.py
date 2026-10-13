"""The feedback curriculum teaches correction without leaking held-out repair cases."""
from __future__ import annotations

import json
from types import SimpleNamespace

from tools import (adaptive_allocation_curriculum as allocation,
                   adaptive_feedback_curriculum as feedback,
                   adaptive_feedback_repair as repair,
                   adaptive_logic_transfer as transfer,
                   logic_curriculum as logic,
                   three_axis_training as training)


def test_feedback_pairs_are_wrong_then_oracle_correct_and_split_from_transfer():
    split = feedback.validate_splits()
    assert split == {"training": 95, "graph_repair": 63,
                     "allocation_repair": 32, "heldout_repair": 12}
    graph_cases = {case.id: case for case in logic.training_cases()}
    allocation_cases = {case.id: case for case in allocation.training_cases()}
    probes = repair.cases()
    held_prompts = {repair.prompt(case) for case in probes}
    held_ids = {case.id for case in probes}
    for pair in feedback.training_pairs():
        assert pair["case_id"] not in held_ids
        assert pair["problem"] not in held_prompts
        assert [message["role"] for message in pair["messages"]] == [
            "system", "user", "assistant", "user"]
        assert pair["messages"][1]["content"] == pair["problem"]
        assert json.loads(pair["messages"][2]["content"]) != json.loads(pair["completion"])
        assert pair["completion"] not in pair["messages"][3]["content"]
        source_id = pair["case_id"].removeprefix("feedback-")
        if pair["skill"] == "graph_repair":
            case = graph_cases[source_id]
            assert pair["completion"] == json.dumps(logic.oracle(case),
                                                     ensure_ascii=False, separators=(",", ":"))
            assert not logic.score_answer(case, pair["messages"][2]["content"])["correct"]
        else:
            case = allocation_cases[source_id]
            assert pair["completion"] == json.dumps(transfer.allocation_oracle(case),
                                                     ensure_ascii=False, separators=(",", ":"))
            assert not transfer._allocation_score(case, pair["messages"][2]["content"])["correct"]


def test_native_render_masks_prior_wrong_answer_and_feedback():
    class NativeTokenizer:
        chat_template = "native"

        def apply_chat_template(self, messages, *, tokenize, add_generation_prompt):
            content = "".join(f"<{item['role']}>{item['content']}" for item in messages)
            return content + ("<assistant>" if add_generation_prompt else "")

        def __call__(self, value, **kwargs):
            return SimpleNamespace(input_ids=list(value.encode("utf-8")))

    pair = feedback.training_pairs()[0]
    tokenizer = NativeTokenizer()
    prefix, full = training.render_training_pair(pair, tokenizer)
    assert full.startswith(prefix)
    assert full[len(prefix):] == pair["completion"]
    item = training.encode_training_pair(pair, tokenizer, max_len=len(full.encode()))
    target = item["labels"].tolist()
    assert target[:len(prefix.encode())] == [-100] * len(prefix.encode())
    assert target[len(prefix.encode()):] == list(pair["completion"].encode())

