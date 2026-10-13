"""The continuation path is tested without loading or training the 8B model."""
from __future__ import annotations

import json
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace

import pytest

from tools import adapter_continue_train as continuation


class Case:
    def messages(self):
        return [{"role": "user", "content": "Continue my drawing."}]


def _pair() -> dict:
    return {"kind": "activity_tool", "case_id": "repair-001", "case": Case(),
            "prompt": "Continue my drawing.", "completion": "call paint tool"}


def _source(tmp_path: Path) -> tuple[Path, Path, Path]:
    base = tmp_path / "base"
    parent = tmp_path / "parent"
    output = tmp_path / "out"
    base.mkdir()
    parent.mkdir()
    (base / "config.json").write_text("{}", encoding="utf-8")
    (base / "chat_template.jinja").write_text("template", encoding="utf-8")
    (base / "tokenizer_config.json").write_text("{}", encoding="utf-8")
    (base / "tokenizer.json").write_text("{}", encoding="utf-8")
    base_hash = continuation.adapter_train.base_integrity_hash(str(base))
    manifest = {"version": 1, "category": "adaptive_learning",
                "base_path": str(base.resolve()), "base_hash": base_hash,
                "training_fingerprint": "original campaign"}
    config = {"base_model_name_or_path": str(base.resolve()),
              "peft_type": "LORA", "task_type": "CAUSAL_LM",
              "r": 16, "lora_alpha": 32, "lora_dropout": .05,
              "target_modules": ["q_proj", "k_proj"]}
    (parent / "adapter_model.safetensors").write_bytes(b"saved source weights")
    (parent / "adapter_config.json").write_text(json.dumps(config), encoding="utf-8")
    (parent / continuation.adaptive_learning_train.MANIFEST_NAME).write_text(
        json.dumps(manifest), encoding="utf-8")
    report = {"base_hash": base_hash, "manifest": manifest,
              "candidate_weight_hash": continuation._hash_file(
                  parent / "adapter_model.safetensors"),
              "verdict": {"passed": False}}
    (parent / continuation.adaptive_learning_train.REPORT_NAME).write_text(
        json.dumps(report), encoding="utf-8")
    return base, parent, output


def test_source_identity_requires_exact_base_and_evaluated_weights(tmp_path):
    base, parent, _ = _source(tmp_path)
    identity = continuation._source_identity(base, parent)
    assert identity["base_hash"] == continuation.adapter_train.base_integrity_hash(str(base))
    assert not identity["parent_passed_gate"]
    (parent / "adapter_model.safetensors").write_bytes(b"changed weights")
    with pytest.raises(continuation.adapter_train.TrainingUnavailable,
                       match="differ from their evaluated checkpoint"):
        continuation._source_identity(base, parent)


def test_source_refuses_changed_base_and_config_path(tmp_path):
    base, parent, _ = _source(tmp_path)
    (base / "tokenizer_config.json").write_text('{"changed": true}', encoding="utf-8")
    with pytest.raises(continuation.adapter_train.BaseIntegrityError,
                       match="manifest"):
        continuation._source_identity(base, parent)
    (base / "tokenizer_config.json").write_text("{}", encoding="utf-8")
    config = json.loads((parent / "adapter_config.json").read_text(encoding="utf-8"))
    config["base_model_name_or_path"] = str(tmp_path / "other")
    (parent / "adapter_config.json").write_text(json.dumps(config), encoding="utf-8")
    with pytest.raises(continuation.adapter_train.BaseIntegrityError):
        continuation._source_identity(base, parent)


def test_source_binds_chat_template_even_when_legacy_base_hash_does_not(tmp_path):
    base, parent, _ = _source(tmp_path)
    before = continuation._source_identity(base, parent)
    (base / "chat_template.jinja").write_text("different", encoding="utf-8")
    after = continuation._source_identity(base, parent)
    assert after["base_hash"] == before["base_hash"]
    assert after["chat_template_hash"] != before["chat_template_hash"]


def test_continuation_creates_new_untrusted_adapter_with_parent_lineage(
        tmp_path, monkeypatch):
    base, parent, output = _source(tmp_path)
    monkeypatch.setattr(continuation, "_pair_fingerprint", lambda _: "targeted-fingerprint")
    seen = {}

    def train(given_base, given_parent, pairs, out, hp):
        assert given_base == base.resolve() and given_parent == parent.resolve()
        assert len(pairs) == 1 and hp.batch_size == 1 and hp.max_len == 1024
        assert hp.lr < 2e-4
        assert not (parent / continuation.MANIFEST_NAME).exists()
        out.joinpath("adapter_model.safetensors").write_bytes(b"continued weights")
        out.joinpath("adapter_config.json").write_text(json.dumps({
            "base_model_name_or_path": str(base.resolve())}), encoding="utf-8")
        seen["out"] = out

    result = continuation.run_continuation(
        str(base), str(parent), str(output), pairs=[_pair()], train_fn=train,
        resource_check_fn=lambda _: {"gpu": {"cuda": True, "free_mib": 8000}},
        pair_fit_fn=lambda *_: {"fits": True, "max_tokens": 500})
    candidate = Path(result["adapter"])
    manifest = json.loads((candidate / continuation.MANIFEST_NAME).read_text(encoding="utf-8"))
    assert candidate != parent and candidate.is_dir()
    assert not seen["out"].exists()  # the private working dir was renamed
    assert manifest["parent_path"] == str(parent.resolve())
    assert manifest["parent_hash"] == continuation._source_identity(base, parent)["parent_hash"]
    assert manifest["new_weight_hash"] == continuation._hash_file(
        candidate / "adapter_model.safetensors")
    assert manifest["curriculum_fingerprint"] == "targeted-fingerprint"
    assert manifest["status"] == "unevaluated"
    assert not result["pending"] and not result["trusted"]
    assert not list(tmp_path.glob("*ledger*"))


def test_live_astra_refuses_before_training_or_output(tmp_path, monkeypatch):
    base, parent, output = _source(tmp_path)
    monkeypatch.setattr(continuation, "_pair_fingerprint", lambda _: "fp")
    monkeypatch.setattr(continuation.adaptive_learning_train, "_live_astra_pids",
                        lambda _: [12345])
    called = []
    with pytest.raises(continuation.adapter_train.TrainingUnavailable,
                       match="app.py is running"):
        continuation.run_continuation(
            str(base), str(parent), str(output), pairs=[_pair()],
            train_fn=lambda *_: called.append(1),
            pair_fit_fn=lambda *_: {"fits": True})
    assert not called and not output.exists()


@pytest.mark.parametrize("inside", ["base", "parent"])
def test_output_root_cannot_be_nested_inside_base_or_source(tmp_path, inside):
    base, parent, _ = _source(tmp_path)
    forbidden = (base if inside == "base" else parent) / "new-adapters"
    with pytest.raises(continuation.adapter_train.TrainingUnavailable,
                       match="overlaps"):
        continuation.run_continuation(
            str(base), str(parent), str(forbidden), pairs=[_pair()],
            resource_check_fn=lambda _: {}, pair_fit_fn=lambda *_: {"fits": True})
    assert not forbidden.exists()


def test_source_change_during_training_discards_new_candidate(tmp_path, monkeypatch):
    base, parent, output = _source(tmp_path)
    monkeypatch.setattr(continuation, "_pair_fingerprint", lambda _: "fp")

    def tamper(_base, _parent, _pairs, out, _hp):
        out.joinpath("adapter_model.safetensors").write_bytes(b"new")
        out.joinpath("adapter_config.json").write_text(json.dumps({
            "base_model_name_or_path": str(base.resolve())}), encoding="utf-8")
        (parent / "adapter_model.safetensors").write_bytes(b"changed")

    with pytest.raises(continuation.adapter_train.TrainingUnavailable,
                       match="source adapter changed"):
        continuation.run_continuation(
            str(base), str(parent), str(output), pairs=[_pair()], train_fn=tamper,
            resource_check_fn=lambda _: {}, pair_fit_fn=lambda *_: {"fits": True})
    assert output.exists() and not list(output.iterdir())


def test_chat_template_change_during_training_discards_new_candidate(tmp_path, monkeypatch):
    base, parent, output = _source(tmp_path)
    monkeypatch.setattr(continuation, "_pair_fingerprint", lambda _: "fp")

    def tamper(_base, _parent, _pairs, out, _hp):
        out.joinpath("adapter_model.safetensors").write_bytes(b"new")
        out.joinpath("adapter_config.json").write_text(json.dumps({
            "base_model_name_or_path": str(base.resolve())}), encoding="utf-8")
        (base / "chat_template.jinja").write_text("changed", encoding="utf-8")

    with pytest.raises(continuation.adapter_train.BaseIntegrityError,
                       match="chat template"):
        continuation.run_continuation(
            str(base), str(parent), str(output), pairs=[_pair()], train_fn=tamper,
            resource_check_fn=lambda _: {}, pair_fit_fn=lambda *_: {"fits": True})
    assert output.exists() and not list(output.iterdir())


def test_duplicate_or_non_native_pairs_fail_closed():
    pair = _pair()
    with pytest.raises(continuation.adapter_train.TrainingUnavailable,
                       match="duplicate"):
        continuation._validate_pairs([pair, pair])
    with pytest.raises(continuation.adapter_train.TrainingUnavailable,
                       match="unexpected"):
        continuation._validate_pairs([{**pair, "kind": "reasoning"}])


def test_language_tensor_guard_rejects_vision_tensors(tmp_path):
    torch = pytest.importorskip("torch")
    safetensors = pytest.importorskip("safetensors.torch")
    parent = tmp_path / "adapter"
    parent.mkdir()
    weights = parent / "adapter_model.safetensors"
    safetensors.save_file({
        "base_model.model.model.language_model.layers.0.self_attn.q_proj.lora_A.weight":
            torch.zeros((1, 1))}, str(weights))
    continuation._assert_language_weights(parent)
    safetensors.save_file({
        "base_model.model.model.vision_tower.layers.0.self_attn.q_proj.lora_A.weight":
            torch.zeros((1, 1))}, str(weights))
    with pytest.raises(continuation.adapter_train.TrainingUnavailable,
                       match="non-language"):
        continuation._assert_language_weights(parent)


def test_parent_loader_requests_trainable_scoped_qlora(tmp_path, monkeypatch):
    torch = pytest.importorskip("torch")
    transformers = pytest.importorskip("transformers")
    safetensors = pytest.importorskip("safetensors")
    base, parent, _ = _source(tmp_path)
    key = "base_model.model.model.language_model.layers.0.self_attn.q_proj.lora_A.weight"
    calls = {}

    class Model:
        def __init__(self):
            self.config = SimpleNamespace(use_cache=True)

        def named_parameters(self):
            yield key, SimpleNamespace(requires_grad=True)

    model = Model()
    peft = ModuleType("peft")

    class Config:
        @staticmethod
        def from_pretrained(path):
            assert path == str(parent)
            return SimpleNamespace(target_modules=["q_proj"], inference_mode=True)

    def prepare(given, *, use_gradient_checkpointing):
        calls["checkpointing"] = use_gradient_checkpointing
        return given

    def load(given, path, *, is_trainable, config):
        calls.update(trainable=is_trainable, parent=path,
                     targets=config.target_modules, inference_mode=config.inference_mode)
        return given

    peft.LoraConfig = Config
    peft.PeftModel = SimpleNamespace(from_pretrained=load)
    peft.get_peft_model_state_dict = lambda _: {key: torch.ones((1, 1))}
    peft.prepare_model_for_kbit_training = prepare
    monkeypatch.setitem(sys.modules, "peft", peft)
    monkeypatch.setattr(transformers, "BitsAndBytesConfig", lambda **kw: kw)
    monkeypatch.setattr(torch.cuda, "is_available", lambda: True)
    monkeypatch.setattr(continuation.adapter_train, "_declared_quantization", lambda _: None)
    monkeypatch.setattr(continuation.adapter_train, "_load_base_model",
                        lambda *_args, **_kwargs: (model, True))
    monkeypatch.setattr(continuation.adapter_train, "_scope_lora",
                        lambda config, _model, _is_mm: SimpleNamespace(
                            target_modules=["model.language_model.layers.0.self_attn.q_proj"],
                            inference_mode=config.inference_mode))
    monkeypatch.setattr(continuation, "_assert_language_weights", lambda _: None)

    class Reader:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def keys(self):
            return [key]

        def get_tensor(self, _key):
            return torch.ones((1, 1))

    monkeypatch.setattr(safetensors, "safe_open", lambda *_args, **_kwargs: Reader())
    assert continuation._load_trainable_parent(base, parent) is model
    assert calls == {"checkpointing": True, "trainable": True,
                     "parent": str(parent),
                     "targets": ["model.language_model.layers.0.self_attn.q_proj"],
                     "inference_mode": False}
