"""Stage-two lineage and safety tests run without occupying Astra's GPU."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tools import adapter_stage2_train as stage2


class Case:
    def messages(self):
        return [{"role": "user", "content": "Which notebook?"}]


def _pair(source: str = "ambiguity_repair") -> dict:
    return {"kind": "activity_tool", "case_id": "repair-test",
            "case": Case(), "prompt": "Which notebook?",
            "completion": "Which notebook ID?", "source": source}


def _source(tmp_path: Path) -> tuple[Path, Path, Path]:
    base = tmp_path / "base"
    original = tmp_path / "original"
    parent = tmp_path / "stage1"
    for path in (base, original, parent):
        path.mkdir()
    for name, content in (("config.json", "{}"),
                          ("chat_template.jinja", "template"),
                          ("tokenizer_config.json", "{}"),
                          ("tokenizer.json", "{}")):
        (base / name).write_text(content, encoding="utf-8")
    base_hash = stage2.adapter_train.base_integrity_hash(str(base))
    original_manifest = {"version": 1, "category": "adaptive_learning",
                         "base_path": str(base.resolve()), "base_hash": base_hash}
    config = {"base_model_name_or_path": str(base.resolve()),
              "peft_type": "LORA", "task_type": "CAUSAL_LM",
              "r": 16, "lora_alpha": 32, "lora_dropout": .05,
              "target_modules": ["q_proj", "k_proj"]}
    (original / "adapter_model.safetensors").write_bytes(b"original weights")
    (original / "adapter_config.json").write_text(json.dumps(config), encoding="utf-8")
    (original / stage2.adaptive_learning_train.MANIFEST_NAME).write_text(
        json.dumps(original_manifest), encoding="utf-8")
    (original / stage2.adaptive_learning_train.REPORT_NAME).write_text(
        json.dumps({"base_hash": base_hash, "manifest": original_manifest,
                    "candidate_weight_hash": stage2._hash_file(
                        original / "adapter_model.safetensors"),
                    "verdict": {"passed": False}}), encoding="utf-8")
    lineage = stage2.adapter_continue_train._source_identity(base, original)
    token_hashes = stage2.adapter_continue_train._base_tokenizer_hashes(base)
    (parent / "adapter_model.safetensors").write_bytes(b"stage one weights")
    (parent / "adapter_config.json").write_text(json.dumps(config), encoding="utf-8")
    manifest = {"version": 1, "category": "adaptive_continuation",
                "status": "unevaluated", **lineage,
                "curriculum_fingerprint": "stage one curriculum",
                "n_training_pairs": 40,
                "new_weight_hash": stage2._hash_file(parent / "adapter_model.safetensors"),
                "base_tokenizer_files": token_hashes,
                "chat_template_hash": token_hashes["chat_template.jinja"]}
    (parent / stage2.adapter_continue_train.MANIFEST_NAME).write_text(
        json.dumps(manifest), encoding="utf-8")
    scores = {name: {} for name in ("logic", "activity", "transfer", "behavior",
                                    "native", "roundtrip")}
    report = {"version": 1, "evaluation_fingerprint": "stage-one-eval",
              "identity": {"manifest": manifest, "lineage": lineage},
              "base": scores, "parent": scores, "candidate": scores,
              "verdict": {"passed": False,
                          "reasons": ["unrepaired ambiguity"],
                          "evaluation_fingerprint": "stage-one-eval"},
              "finalized_from_complete_checkpoint_at": 12345.0}
    (parent / "continuation_evaluation.json").write_text(
        json.dumps(report), encoding="utf-8")
    return base, parent, tmp_path / "out"


def test_source_binds_failed_but_complete_stage_one_report(tmp_path):
    base, parent, _ = _source(tmp_path)
    identity = stage2._source_identity(base, parent)
    assert identity["stage1_verdict_passed"] is False
    assert identity["stage1_evaluation_fingerprint"] == "stage-one-eval"
    assert identity["parent_files"]["continuation_evaluation.json"] == stage2._hash_file(
        parent / "continuation_evaluation.json")


def test_source_refuses_changed_weights_report_and_template(tmp_path):
    base, parent, _ = _source(tmp_path)
    weight = parent / "adapter_model.safetensors"
    weight.write_bytes(b"tampered")
    with pytest.raises(stage2.adapter_train.BaseIntegrityError, match="weights"):
        stage2._source_identity(base, parent)
    weight.write_bytes(b"stage one weights")
    report_path = parent / "continuation_evaluation.json"
    report = json.loads(report_path.read_text(encoding="utf-8"))
    report.pop("verdict")
    report_path.write_text(json.dumps(report), encoding="utf-8")
    with pytest.raises(stage2.adapter_train.TrainingUnavailable, match="incomplete"):
        stage2._source_identity(base, parent)
    report["verdict"] = {"passed": False, "reasons": ["unrepaired ambiguity"],
                         "evaluation_fingerprint": "stage-one-eval"}
    report_path.write_text(json.dumps(report), encoding="utf-8")
    (base / "chat_template.jinja").write_text("changed", encoding="utf-8")
    with pytest.raises(stage2.adapter_train.BaseIntegrityError, match="tokenizer"):
        stage2._source_identity(base, parent)


def test_source_refuses_changed_grandparent_lineage(tmp_path):
    base, parent, _ = _source(tmp_path)
    original = tmp_path / "original"
    (original / "adapter_model.safetensors").write_bytes(b"changed")
    with pytest.raises(stage2.adapter_train.TrainingUnavailable,
                       match="evaluated checkpoint"):
        stage2._source_identity(base, parent)


def test_new_checkpoint_is_separate_unevaluated_and_counts_sources(tmp_path, monkeypatch):
    base, parent, output = _source(tmp_path)
    pairs = [_pair(), {**_pair("stage1_replay"), "case_id": "replay-test"}]
    monkeypatch.setattr(stage2, "_pair_fingerprint", lambda _: "both-sources-fingerprint")
    seen = {}

    def train(given_base, given_parent, given_pairs, out, hp):
        assert given_base == base.resolve() and given_parent == parent.resolve()
        assert len(given_pairs) == 2 and hp.batch_size == 1 and hp.max_len == 1024
        assert hp.lr < stage2.adapter_continue_train.LR
        out.joinpath("adapter_model.safetensors").write_bytes(b"new weights")
        out.joinpath("adapter_config.json").write_text(
            (parent / "adapter_config.json").read_text(encoding="utf-8"),
            encoding="utf-8")
        seen["out"] = out

    result = stage2.run_continuation(
        str(base), str(parent), str(output), pairs=pairs, train_fn=train,
        resource_check_fn=lambda _: {"gpu_free_mib": 8000},
        pair_fit_fn=lambda *_: {"fits": True, "n_pairs": 2})
    candidate = Path(result["adapter"])
    manifest = json.loads((candidate / stage2.MANIFEST_NAME).read_text(encoding="utf-8"))
    assert candidate != parent and candidate.is_dir() and not seen["out"].exists()
    assert manifest["category"] == "adaptive_stage2"
    assert manifest["status"] == "unevaluated"
    assert manifest["n_training_pairs"] == 2
    assert manifest["n_ambiguity_repair_pairs"] == 1
    assert manifest["n_stage1_replay_pairs"] == 1
    assert manifest["curriculum_fingerprint"] == "both-sources-fingerprint"
    assert manifest["parent_files"]["continuation_evaluation.json"] == stage2._hash_file(
        parent / "continuation_evaluation.json")
    assert manifest["new_weight_hash"] == stage2._hash_file(
        candidate / "adapter_model.safetensors")
    assert not result["pending"] and not result["trusted"]


def test_live_astra_refuses_before_training_or_output(tmp_path, monkeypatch):
    base, parent, output = _source(tmp_path)
    monkeypatch.setattr(stage2.adaptive_learning_train, "_live_astra_pids",
                        lambda _: [12345])
    called = []
    with pytest.raises(stage2.adapter_train.TrainingUnavailable,
                       match="app.py is running"):
        stage2.run_continuation(
            str(base), str(parent), str(output), pairs=[_pair()],
            train_fn=lambda *_: called.append(1),
            pair_fit_fn=lambda *_: {"fits": True})
    assert not called and not output.exists()


def test_new_adapter_must_keep_stage_one_lora_shape(tmp_path, monkeypatch):
    base, parent, output = _source(tmp_path)
    monkeypatch.setattr(stage2, "_pair_fingerprint", lambda _: "fp")

    def train(_base, _parent, _pairs, out, _hp):
        out.joinpath("adapter_model.safetensors").write_bytes(b"new")
        config = json.loads((parent / "adapter_config.json").read_text(encoding="utf-8"))
        config["r"] = 32
        out.joinpath("adapter_config.json").write_text(json.dumps(config), encoding="utf-8")

    with pytest.raises(stage2.adapter_train.TrainingUnavailable, match="LoRA r differs"):
        stage2.run_continuation(
            str(base), str(parent), str(output), pairs=[_pair()], train_fn=train,
            resource_check_fn=lambda _: {}, pair_fit_fn=lambda *_: {"fits": True})
    assert output.exists() and not list(output.iterdir())


def test_output_root_cannot_overlap_any_lineage_directory(tmp_path):
    base, parent, _ = _source(tmp_path)
    for forbidden in (base / "new", parent / "new", tmp_path / "original" / "new"):
        with pytest.raises(stage2.adapter_train.TrainingUnavailable, match="overlaps"):
            stage2.run_continuation(
                str(base), str(parent), str(forbidden), pairs=[_pair()],
                resource_check_fn=lambda _: {}, pair_fit_fn=lambda *_: {"fits": True})
        assert not forbidden.exists()


def test_changed_parent_during_training_discards_candidate(tmp_path, monkeypatch):
    base, parent, output = _source(tmp_path)
    monkeypatch.setattr(stage2, "_pair_fingerprint", lambda _: "fp")

    def train(_base, _parent, _pairs, out, _hp):
        out.joinpath("adapter_model.safetensors").write_bytes(b"new")
        out.joinpath("adapter_config.json").write_text(
            (parent / "adapter_config.json").read_text(encoding="utf-8"),
            encoding="utf-8")
        (parent / "continuation_evaluation.json").write_text("{}", encoding="utf-8")

    with pytest.raises(stage2.adapter_train.TrainingUnavailable,
                       match="report is incomplete|source or lineage changed"):
        stage2.run_continuation(
            str(base), str(parent), str(output), pairs=[_pair()], train_fn=train,
            resource_check_fn=lambda _: {}, pair_fit_fn=lambda *_: {"fits": True})
    assert output.exists() and not list(output.iterdir())


def test_real_curriculum_has_positive_replay_and_no_holdout_leakage():
    from tools import activity_ambiguity_repair, activity_tool_transfer

    pairs = stage2.training_pairs()
    stage2._validate_pairs(pairs)
    assert len(pairs) == len(activity_ambiguity_repair.training_pairs()) + len(stage2.REPLAY_CASE_IDS)
    assert sum(p["source"] == "ambiguity_repair" for p in pairs) == len(
        activity_ambiguity_repair.training_pairs())
    assert sum(p["source"] == "stage1_replay" for p in pairs) == 8
    assert "transfer-train-0-flat-append" not in stage2.REPLAY_CASE_IDS
    assert "transfer-train-1-history-needs-current" in stage2.REPLAY_CASE_IDS
    assert all(p["completion"] for p in pairs)
    assert not ({p["case_id"] for p in pairs} &
                {c.id for c in activity_ambiguity_repair.held_out_cases()})
    assert not ({p["case_id"] for p in pairs} &
                {c.id for c in activity_tool_transfer.held_out_cases()})


def test_training_arguments_clear_cuda_cache_each_step(tmp_path):
    pytest.importorskip("transformers")
    hp = stage2.adapter_train.LoRAConfig(lr=stage2.LR)
    args = stage2._training_arguments(tmp_path, hp)
    assert args.torch_empty_cache_steps == 1
    assert args.per_device_train_batch_size == 1
    assert args.gradient_checkpointing is True


def test_answer_only_masking_preserves_native_answer(monkeypatch):
    torch = pytest.importorskip("torch")
    monkeypatch.setattr(stage2, "_render_pair", lambda _pair, _tok: (
        "<s>prompt", "<s>prompt[TOOL_CALLS]read_activity[ARGS]{}"))

    class Tokenizer:
        def __call__(self, value, **_kwargs):
            return {"input_ids": torch.tensor([[ord(ch) for ch in value]]),
                    "attention_mask": torch.ones((1, len(value)), dtype=torch.long)}

    row = stage2._encode_pair(_pair(), Tokenizer(), 1024)
    assert row["labels"][:len("<s>prompt")].tolist() == [-100] * len("<s>prompt")
    assert row["labels"][len("<s>prompt"):].tolist() == [
        ord(ch) for ch in "[TOOL_CALLS]read_activity[ARGS]{}"]
    with pytest.raises(stage2.adapter_train.TrainingUnavailable, match="truncated"):
        stage2._encode_pair(_pair(), Tokenizer(), 10)
