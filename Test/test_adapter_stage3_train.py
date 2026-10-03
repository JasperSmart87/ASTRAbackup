"""Stage-three lineage, replay, and safety tests without GPU training."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from Test.test_adapter_stage2_train import _source as _stage1_source
from tools import adapter_stage3_train as stage3


class _Case:
    def messages(self):
        return [{"role": "user", "content": "Read the current notebook."}]


def _pair(source: str = "current_revision_repair") -> dict:
    return {"kind": "activity_tool", "case_id": "repair-test",
            "case": _Case(), "prompt": "Read the current notebook.",
            "completion": "[TOOL_CALLS]read_activity[ARGS]{}", "source": source}


def _source(tmp_path: Path) -> tuple[Path, Path, Path]:
    base, stage1, _ = _stage1_source(tmp_path)
    stage2 = tmp_path / "stage2"
    stage2.mkdir()
    config = (stage1 / "adapter_config.json").read_text(encoding="utf-8")
    (stage2 / "adapter_config.json").write_text(config, encoding="utf-8")
    (stage2 / "adapter_model.safetensors").write_bytes(b"stage two weights")
    lineage = stage3.adapter_stage2_train._source_identity(base, stage1)
    manifest = {"version": 1, "category": "adaptive_stage2", "status": "unevaluated",
                **lineage, "n_training_pairs": 48,
                "curriculum_fingerprint": "stage-two-curriculum",
                "new_weight_hash": stage3._hash_file(stage2 / "adapter_model.safetensors")}
    (stage2 / stage3.adapter_stage2_train.MANIFEST_NAME).write_text(
        json.dumps(manifest), encoding="utf-8")
    scores = {name: {} for name in ("logic", "activity", "transfer", "ambiguity",
                                    "behavior", "native", "roundtrip")}
    report = {"version": 1, "evaluation_fingerprint": "stage-two-eval",
              "identity": {"manifest": manifest, "lineage": lineage},
              "base": scores, "parent": scores, "candidate": scores,
              "verdict": {"passed": False, "reasons": ["answer from history"],
                          "evaluation_fingerprint": "stage-two-eval"},
              "finalized_from_complete_checkpoint_at": 12345.0}
    (stage2 / "stage2_evaluation.json").write_text(json.dumps(report), encoding="utf-8")
    return base, stage2, tmp_path / "out"


def test_source_binds_finalized_stage2_report_and_rejects_tampering(tmp_path):
    base, parent, _ = _source(tmp_path)
    identity = stage3._source_identity(base, parent)
    assert identity["stage2_verdict_passed"] is False
    assert identity["stage2_evaluation_fingerprint"] == "stage-two-eval"
    assert identity["parent_files"]["stage2_evaluation.json"] == stage3._hash_file(
        parent / "stage2_evaluation.json")
    weights = parent / "adapter_model.safetensors"
    weights.write_bytes(b"tampered")
    with pytest.raises(stage3.adapter_train.BaseIntegrityError, match="weights"):
        stage3._source_identity(base, parent)
    weights.write_bytes(b"stage two weights")
    report_path = parent / "stage2_evaluation.json"
    report = json.loads(report_path.read_text(encoding="utf-8"))
    report.pop("verdict")
    report_path.write_text(json.dumps(report), encoding="utf-8")
    with pytest.raises(stage3.adapter_train.TrainingUnavailable, match="incomplete"):
        stage3._source_identity(base, parent)


def test_new_output_is_separate_unevaluated_and_counts_replay(tmp_path, monkeypatch):
    base, parent, output = _source(tmp_path)
    pairs = [_pair(), {**_pair("ambiguity_replay"), "case_id": "amb"},
             {**_pair("stage1_replay"), "case_id": "old"}]
    monkeypatch.setattr(stage3, "_pair_fingerprint", lambda _: "source-bound")

    def train(_base, _parent, _pairs, out, hp):
        assert hp.batch_size == 1 and hp.lr == stage3.LR
        out.joinpath("adapter_model.safetensors").write_bytes(b"stage three weights")
        out.joinpath("adapter_config.json").write_text(
            (parent / "adapter_config.json").read_text(encoding="utf-8"),
            encoding="utf-8")

    result = stage3.run_continuation(
        str(base), str(parent), str(output), pairs=pairs, train_fn=train,
        resource_check_fn=lambda _: {"gpu_free_mib": 8000},
        pair_fit_fn=lambda *_: {"fits": True, "max_tokens": 800})
    candidate = Path(result["adapter"])
    manifest = json.loads((candidate / stage3.MANIFEST_NAME).read_text(encoding="utf-8"))
    assert candidate != parent and candidate.is_dir()
    assert manifest["category"] == "adaptive_stage3"
    assert manifest["status"] == "unevaluated"
    assert manifest["n_training_pairs"] == 3
    assert manifest["n_current_revision_repair_pairs"] == 1
    assert manifest["n_ambiguity_replay_pairs"] == 1
    assert manifest["n_stage1_replay_pairs"] == 1
    assert manifest["parent_files"]["stage2_evaluation.json"] == stage3._hash_file(
        parent / "stage2_evaluation.json")
    assert not result["pending"] and not result["trusted"]


def test_live_astra_refuses_before_output(tmp_path, monkeypatch):
    base, parent, output = _source(tmp_path)
    monkeypatch.setattr(stage3.adaptive_learning_train, "_live_astra_pids",
                        lambda _: [12345])
    calls = []
    with pytest.raises(stage3.adapter_train.TrainingUnavailable,
                       match="app.py is running"):
        stage3.run_continuation(
            str(base), str(parent), str(output), pairs=[_pair()],
            train_fn=lambda *_: calls.append(1),
            pair_fit_fn=lambda *_: {"fits": True})
    assert not calls and not output.exists()


def test_real_curriculum_contains_positive_controls_and_no_holdout_leakage():
    from tools import activity_current_revision_repair as current
    from tools import activity_ambiguity_repair as ambiguity
    from tools import activity_tool_transfer as transfer

    pairs = stage3.training_pairs()
    stage3._validate_pairs(pairs)
    assert len(pairs) == 36
    assert sum(p["source"] == "current_revision_repair" for p in pairs) == 24
    assert sum(p["source"] == "ambiguity_replay" for p in pairs) == 6
    assert sum(p["source"] == "stage1_replay" for p in pairs) == 6
    assert any(p["case_id"].endswith("selected") for p in pairs)
    assert any(p["case_id"].endswith("receipt-append") for p in pairs)
    assert any(p["case_id"].endswith("receipt-pause") for p in pairs)
    assert not ({p["case_id"] for p in pairs} &
                {c.id for c in current.held_out_cases() +
                 ambiguity.held_out_cases() + transfer.held_out_cases()})


def test_training_arguments_and_answer_masking(tmp_path, monkeypatch):
    torch = pytest.importorskip("torch")
    pytest.importorskip("transformers")
    hp = stage3.adapter_train.LoRAConfig(lr=stage3.LR)
    args = stage3._training_arguments(tmp_path, hp)
    assert args.torch_empty_cache_steps == 1
    assert args.per_device_train_batch_size == 1
    assert args.gradient_checkpointing is True
    monkeypatch.setattr(stage3, "_render_pair", lambda _pair, _tok: (
        "<s>prompt", "<s>prompt[TOOL_CALLS]read_activity[ARGS]{}"))

    class Tokenizer:
        def __call__(self, value, **_kwargs):
            return {"input_ids": torch.tensor([[ord(ch) for ch in value]]),
                    "attention_mask": torch.ones((1, len(value)), dtype=torch.long)}

    row = stage3._encode_pair(_pair(), Tokenizer(), stage3.MAX_NATIVE_TOKENS)
    assert row["labels"][:len("<s>prompt")].tolist() == [-100] * len("<s>prompt")
    assert row["labels"][len("<s>prompt"):].tolist() == [
        ord(ch) for ch in "[TOOL_CALLS]read_activity[ARGS]{}"]
