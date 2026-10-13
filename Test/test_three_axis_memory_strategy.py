"""CPU checks for full-context, answer-only low-memory training semantics."""
from __future__ import annotations

import pytest
import torch
import torch.nn.functional as F
from types import SimpleNamespace

from tools import three_axis_training as training


def _pair(prefix: int = 1840, answer: int = 47):
    n = prefix + answer
    ids = torch.randint(0, 31, (1, n), dtype=torch.long)
    labels = ids.clone()
    labels[:, :prefix] = -100
    return {"input_ids": ids, "attention_mask": torch.ones_like(ids),
            "labels": labels}


def test_answer_suffix_keeps_all_1887_input_tokens_and_exact_loss():
    inputs = _pair()
    forward = training.answer_suffix_forward_inputs(inputs)
    assert forward["input_ids"] is inputs["input_ids"]
    assert forward["attention_mask"] is inputs["attention_mask"]
    assert forward["input_ids"].shape == (1, 1887)
    assert forward["logits_to_keep"] == 48
    assert forward["labels"].shape == (1, 48)
    assert forward["labels"][0, 0].item() == -100
    assert torch.equal(forward["labels"][0, 1:], inputs["labels"][0, 1840:])

    # Mistral3's logits_to_keep selects these same suffix positions. The
    # shifted causal loss and gradients must match the original masked loss.
    original = torch.randn(1, 1887, 31, requires_grad=True)
    compact = original.detach().clone().requires_grad_(True)
    full_loss = F.cross_entropy(original[:, :-1].reshape(-1, 31),
                                inputs["labels"][:, 1:].reshape(-1), ignore_index=-100)
    suffix_logits = compact[:, -forward["logits_to_keep"]:, :]
    suffix_loss = F.cross_entropy(suffix_logits[:, :-1].reshape(-1, 31),
                                  forward["labels"][:, 1:].reshape(-1), ignore_index=-100)
    assert torch.allclose(full_loss, suffix_loss, rtol=0, atol=1e-6)
    full_loss.backward()
    suffix_loss.backward()
    assert torch.allclose(original.grad, compact.grad, rtol=0, atol=1e-6)


@pytest.mark.parametrize("damage", ("empty", "hole", "wrong_token", "batch_two"))
def test_answer_suffix_refuses_incomplete_or_mutated_labels(damage):
    inputs = _pair(prefix=8, answer=4)
    if damage == "empty":
        inputs["labels"].fill_(-100)
    elif damage == "hole":
        inputs["labels"][0, -2] = -100
    elif damage == "wrong_token":
        inputs["labels"][0, -1] = (inputs["labels"][0, -1] + 1) % 31
    else:
        inputs = {key: value.repeat(2, 1) for key, value in inputs.items()}
    with pytest.raises(training.PreparationRefused):
        training.answer_suffix_forward_inputs(inputs)


def test_previous_oversubscribed_probe_remains_blocked():
    assessment = training.assess_vram_probe({
        "probe_passed": True, "peak_allocated_mib": 12953.0,
        "peak_reserved_mib": 13318.0, "total_mib": 8187.5})
    assert assessment["dedicated_vram_budget_fit"] is False
    assert assessment["full_training_memory_gate"] == "blocked"
    assert training.MEMORY_STRATEGY["answer_suffix_logits"] is True
    assert training.MEMORY_STRATEGY["saved_forward_tensors_on_cpu"] is True


def test_cpu_text_boundary_uses_real_mistral3_loss_and_trains_language_lora(monkeypatch):
    from peft import LoraConfig, get_peft_model
    from transformers import (Mistral3Config, Mistral3ForConditionalGeneration,
                              Ministral3Config, PixtralVisionConfig)

    torch.manual_seed(11)
    config = Mistral3Config(
        text_config=Ministral3Config(
            hidden_size=64, intermediate_size=128, num_hidden_layers=1,
            num_attention_heads=4, num_key_value_heads=2, head_dim=16,
            vocab_size=128, max_position_embeddings=256),
        vision_config=PixtralVisionConfig(
            hidden_size=32, intermediate_size=64, num_hidden_layers=1,
            num_attention_heads=4, head_dim=8, image_size=28, patch_size=14),
        tie_word_embeddings=False)
    base = Mistral3ForConditionalGeneration(config)
    base.config.use_cache = False
    for param in base.parameters():
        param.requires_grad = False
    lora = LoraConfig(r=2, lora_alpha=4, lora_dropout=0.0,
                      target_modules=["q_proj", "k_proj", "v_proj", "o_proj"],
                      task_type="CAUSAL_LM")
    model = get_peft_model(base, training.adapter_train._scope_lora(lora, base, True))
    assert training.selected_memory_strategy() == training.MEMORY_STRATEGY
    assert training.selected_memory_strategy(True) == training.CPU_TEXT_BOUNDARY_STRATEGY
    projector = model.get_base_model().model.multi_modal_projector

    def unsupported_cpu_transfer(*_args):
        raise RuntimeError("unsupported")

    monkeypatch.setattr(projector, "to", unsupported_cpu_transfer)
    offload = training._offload_frozen_text_boundaries(model.get_base_model())
    assert offload["cpu_weight_mib"] > 0
    assert offload["skipped_optional_modules"] == {"model.multi_modal_projector": "RuntimeError"}
    assert "lm_head" in offload["offloaded_modules_actual"]
    assert model.get_base_model().get_output_embeddings().weight.dtype == torch.float32

    inputs = _pair(prefix=25, answer=7)
    inputs["input_ids"] = inputs["input_ids"] + 11  # avoid image token 10
    inputs["labels"] = inputs["input_ids"].clone()
    inputs["labels"][:, :25] = -100
    forward = training.answer_suffix_forward_inputs(inputs)
    ordinary = model(**forward).loss
    seen_dtype = []
    head = model.get_base_model().get_output_embeddings()
    hook = head.register_forward_pre_hook(
        lambda _module, args: seen_dtype.append(args[0].dtype))
    boundary = training.cpu_text_boundary_forward(model, forward)["loss"]
    hook.remove()
    assert seen_dtype == [torch.float32]
    assert torch.allclose(ordinary, boundary, atol=1e-5, rtol=1e-5)
    ordinary.backward()
    ordinary_grads = {name: param.grad.detach().clone()
                      for name, param in model.named_parameters()
                      if "lora_" in name and param.grad is not None}
    model.zero_grad(set_to_none=True)
    boundary.backward()
    boundary_grads = {name: param.grad for name, param in model.named_parameters()
                      if "lora_" in name and param.grad is not None}
    assert ordinary_grads and ordinary_grads.keys() == boundary_grads.keys()
    assert any(grad.abs().sum().item() > 0 for grad in boundary_grads.values())
    assert all(torch.allclose(ordinary_grads[name], grad, atol=1e-5, rtol=1e-5)
               for name, grad in boundary_grads.items())
    assert all("vision_tower" not in name and "multi_modal_projector" not in name
               for name in ordinary_grads)
    assert head.weight.grad is None

    seen_mixed_dtype = []
    hook = head.register_forward_pre_hook(
        lambda _module, args: seen_mixed_dtype.append(args[0].dtype))
    with torch.autocast("cpu", dtype=torch.bfloat16):
        mixed = training.cpu_text_boundary_forward(model, forward)["loss"]
    hook.remove()
    assert seen_mixed_dtype == [torch.float32]
    assert torch.isfinite(mixed)
    forward["input_ids"][0, 1] = config.image_token_index
    with pytest.raises(training.PreparationRefused, match="image tokens"):
        training.cpu_text_boundary_forward(model, forward)


def test_v2_probe_is_explicit_and_cannot_reuse_v1_evidence(tmp_path, monkeypatch):
    class FakeTokenizer:
        chat_template = "native"

        def apply_chat_template(self, messages, *, tokenize, add_generation_prompt):
            text = "".join(f"<{m['role']}>{m['content']}" for m in messages)
            return text + ("<assistant>" if add_generation_prompt else "")

        def __call__(self, text, **kwargs):
            return SimpleNamespace(input_ids=list(text.encode()))

    base = tmp_path / "base"
    base.mkdir()
    (base / "config.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(training, "ACTIVE_BASE", base)
    monkeypatch.setattr(training.adapter_train, "base_integrity_hash", lambda *_: "base")
    monkeypatch.setattr(training, "nonpersona_probe_rows", lambda: [
        {"kind": "reasoning", "case_id": "sample", "prompt": "reason", "completion": "answer"}])
    observed = []

    def fake_probe(_base, rows, _out, _hp, *, probe, text_cpu_offload):
        observed.append((rows[0]["case_id"], probe, text_cpu_offload))
        return {"probe_passed": True, "peak_allocated_mib": 7000.0,
                "peak_reserved_mib": 7200.0, "total_mib": 8187.5}

    report = training.probe_vram(
        base, resource_check=lambda *_: None, tokenizer=FakeTokenizer(),
        probe_train_fn=fake_probe, text_cpu_offload=True)
    assert observed == [("sample", True, True)]
    assert report["memory_strategy"]["version"] == 2
    assert report["dedicated_vram_budget_fit"] is True

    monkeypatch.setattr(training, "prepare", lambda *args, **kwargs: (
        [], {"training_fingerprint": "fp", "base_sha256": "base",
             "memory_strategy": training.CPU_TEXT_BOUNDARY_STRATEGY.copy()}))
    monkeypatch.setattr(training, "_inputs_unchanged", lambda *args: None)
    v1_report = {**report, "training_fingerprint": "fp",
                 "memory_strategy": training.MEMORY_STRATEGY.copy()}
    with pytest.raises(training.PreparationRefused, match="matching one-step VRAM probe"):
        training.run_training(base, "corpus", "approval", tmp_path / "out",
                              resource_check=lambda *_: None,
                              vram_probe_fn=lambda *args: v1_report,
                              train_fn=lambda *args: pytest.fail("must not train"),
                              text_cpu_offload=True)
