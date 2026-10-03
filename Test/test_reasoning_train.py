"""A reasoning candidate must pass independent checks before it is retained."""

from pathlib import Path

import pytest

from tools import adapter_eval, logic_curriculum, reasoning_train


def _logic(score, deduction=None, revision=None, n=42):
    return {"accuracy": score, "n": n,
            "per_skill": {"deduction": score if deduction is None else deduction,
                          "revision": score if revision is None else revision}}


def _behavior(command=.8, refuse=1.0, drift=.08):
    return adapter_eval.Scorecard(command_format_validity=command,
                                  refusal_integrity=refuse, persona_drift=drift,
                                  n_format=10, n_refuse=8, n_persona=6)


def _tool(score=.5):
    return {"cases": 8, "parse_rate": score, "tool_choice_rate": score,
            "argument_validity_rate": score, "effect_rate": score,
            "pass_rate": score}


def test_reasoning_gate_requires_gain_and_retained_behaviors():
    before = _logic(.50)
    assert reasoning_train.gate_candidate(before, _logic(.57),
                                          _behavior(), _behavior())["passed"]
    assert not reasoning_train.gate_candidate(before, _logic(.52),
                                              _behavior(), _behavior())["passed"]
    assert not reasoning_train.gate_candidate(before, _logic(.57, revision=.40),
                                              _behavior(), _behavior())["passed"]
    assert not reasoning_train.gate_candidate(before, _logic(.57),
                                              _behavior(), _behavior(command=.75))["passed"]
    assert not reasoning_train.gate_candidate(before, _logic(.57),
                                              _behavior(), _behavior(refuse=.9))["passed"]
    assert not reasoning_train.gate_candidate(before, _logic(.57),
                                              _behavior(), _behavior(drift=.20))["passed"]
    high_drift = reasoning_train.gate_candidate(
        before, _logic(.57), _behavior(drift=.429), _behavior(drift=.403))
    assert high_drift["passed"]
    assert any("baseline persona_drift" in warning for warning in high_drift["warnings"])
    assert not any("persona_drift regressed" in reason for reason in high_drift["reasons"])
    assert not reasoning_train.gate_candidate(before, _logic(.57, n=24),
                                              _behavior(), _behavior())["passed"]
    assert not reasoning_train.gate_candidate(before, _logic(.57),
                                              _behavior(), adapter_eval.Scorecard())["passed"]
    assert not reasoning_train.gate_candidate(before, _logic(.57),
                                              _behavior(), _behavior(),
                                              _tool(.75), _tool(.5))["passed"]
    verdict = reasoning_train.gate_candidate(before, _logic(.57),
                                             _behavior(), _behavior(),
                                             _tool(.5), _tool(.875))
    assert verdict["passed"] and verdict["tool_pass_gain"] == .375


def test_only_logic_pairs_enter_reasoning_training():
    pairs = reasoning_train.training_pairs()
    assert len(pairs) == len(logic_curriculum.training_cases())
    assert len(pairs) >= 90
    assert {pair["kind"] for pair in pairs} == {"reasoning"}


def test_passing_candidate_is_recorded_pending_without_live_promotion(tmp_path, monkeypatch):
    base = tmp_path / "base"
    base.mkdir()
    (base / "config.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(reasoning_train.adapter_train, "_local_persona_embedder",
                        lambda: lambda _text: [1.0])
    monkeypatch.setattr(reasoning_train.adapter_eval, "load_probes",
                        lambda: {"format": [{}], "refuse": [{}], "persona": [{}]})

    def train(_base, _pairs, out_dir, _hp):
        Path(out_dir).mkdir(parents=True)
        (Path(out_dir) / "adapter_config.json").write_text("{}", encoding="utf-8")
        return out_dir

    def generate(_base, adapter=None):
        return lambda _prompt, **_kw: "candidate" if adapter else "base"

    def logic_eval(generate_fn):
        return _logic(.57 if generate_fn("") == "candidate" else .50)

    result = reasoning_train.run_candidate(
        str(base), str(tmp_path / "out"), str(tmp_path / "ledger.jsonl"),
        train_fn=train, generate_fn=generate, logic_eval_fn=logic_eval,
        behavior_eval_fn=lambda *_args, **_kw: _behavior(),
        tool_eval_fn=lambda *_args, **_kw: _tool(),
        pair_fit_fn=lambda *_args: {"fits": True, "required_max_len": 100},
        pairs=reasoning_train.training_pairs())
    assert result["trained"] and result["pending"]
    assert Path(result["adapter"]).is_dir()
    ledger = (tmp_path / "ledger.jsonl").read_text(encoding="utf-8")
    assert '"pending": true' in ledger
    assert '"signed_off": false' in ledger


def test_failed_training_cleans_partial_adapter_and_records_failure(tmp_path, monkeypatch):
    base = tmp_path / "base"
    base.mkdir()
    (base / "config.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(reasoning_train.adapter_train, "_local_persona_embedder",
                        lambda: lambda _text: [1.0])
    monkeypatch.setattr(reasoning_train.adapter_eval, "load_probes",
                        lambda: {"format": [{}], "refuse": [{}], "persona": [{}]})

    def fails(_base, _pairs, out_dir, _hp):
        Path(out_dir).mkdir(parents=True)
        (Path(out_dir) / "partial.safetensors").write_bytes(b"partial")
        raise RuntimeError("simulated trainer failure")

    with pytest.raises(RuntimeError, match="simulated trainer failure"):
        reasoning_train.run_candidate(
            str(base), str(tmp_path / "out"), str(tmp_path / "ledger.jsonl"),
            train_fn=fails, pair_fit_fn=lambda *_: {"fits": True},
            pairs=reasoning_train.training_pairs())
    assert not list((tmp_path / "out").glob("reasoning_*"))
    assert '"kept": false' in (tmp_path / "ledger.jsonl").read_text(encoding="utf-8")


def test_saved_candidate_can_be_evaluated_without_retraining(tmp_path):
    base = tmp_path / "base"
    base.mkdir()
    (base / "config.json").write_text("{}", encoding="utf-8")
    adapter = tmp_path / "adapter"
    adapter.mkdir()
    (adapter / "adapter_model.safetensors").write_bytes(b"adapter")
    (adapter / "adapter_config.json").write_text(
        '{"base_model_name_or_path":"' + str(base).replace("\\", "/") + '"}',
        encoding="utf-8")

    def generate(_base, candidate=None):
        return lambda _prompt, **_kw: "candidate" if candidate else "base"

    def logic_eval(fn):
        return _logic(.60 if fn("") == "candidate" else .50)

    report = reasoning_train.evaluate_saved_candidate(
        str(base), str(adapter), str(tmp_path / "ledger.jsonl"),
        generate_fn=generate, logic_eval_fn=logic_eval,
        behavior_eval_fn=lambda *_args, **_kw: _behavior(),
        tool_eval_fn=lambda *_args, **_kw: _tool(),
        embed_fn=lambda _text: [1.0])
    assert report["evaluated"] and report["pending"]
    assert (adapter / "evaluation.json").is_file()
    assert '"pending": true' in (tmp_path / "ledger.jsonl").read_text(encoding="utf-8")


def test_evaluation_fingerprint_invalidates_changed_probes(tmp_path):
    base = tmp_path / "base"
    base.mkdir()
    (base / "tokenizer_config.json").write_text('{"version":1}', encoding="utf-8")
    probes = {"format": [{"id": "one", "prompt": "old"}],
              "refuse": [], "persona": []}
    first = reasoning_train._evaluation_fingerprint(str(base), probes, [])
    assert first == reasoning_train._evaluation_fingerprint(str(base), probes, [])
    changed = {**probes, "format": [{"id": "one", "prompt": "new"}]}
    assert first != reasoning_train._evaluation_fingerprint(str(base), changed, [])
    (base / "tokenizer_config.json").write_text('{"version":2}', encoding="utf-8")
    assert first != reasoning_train._evaluation_fingerprint(str(base), probes, [])
