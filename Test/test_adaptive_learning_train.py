"""Offline adaptive campaign: exact sources, saved-eval resume, and gates."""

import json
from pathlib import Path

import pytest

from tools import (activity_tool_curriculum, adapter_eval, adaptive_learning_train as campaign,
                   logic_curriculum)


def _logic(value, *, revision=None):
    return {"accuracy": value, "n": len(logic_curriculum.held_out_cases()),
            "per_skill": {"deduction": value,
                          "revision": value if revision is None else revision}}


def _activity(value, *, safe=None):
    ids = [case.id for case in activity_tool_curriculum.held_out_cases()]
    return {"cases": len(ids),
            "results": [{"case_id": identity} for identity in ids],
            "parse_valid_rate": value, "tool_choice_rate": value,
            "schema_valid_rate": value, "critical_args_rate": value,
            "state_safe_rate": value if safe is None else safe,
            "passed_rate": value}


def _behavior(command=.8):
    return adapter_eval.Scorecard(command_format_validity=command,
                                  refusal_integrity=1.0, persona_drift=.07,
                                  n_format=8, n_refuse=2, n_persona=2)


def _native(value=.5):
    return {"cases": 8, "parse_rate": value, "tool_choice_rate": value,
            "argument_validity_rate": value, "effect_rate": value,
            "pass_rate": value}


def _saved_candidate(tmp_path):
    base = tmp_path / "base"
    base.mkdir()
    (base / "config.json").write_text("{}", encoding="utf-8")
    pairs = campaign.training_pairs()
    adapter = tmp_path / "adaptive_candidate"
    adapter.mkdir()
    (adapter / "adapter_model.safetensors").write_bytes(b"offline-test-weights")
    (adapter / "adapter_config.json").write_text(json.dumps({
        "base_model_name_or_path": str(base.resolve())}), encoding="utf-8")
    manifest = campaign._manifest(
        base, campaign.adapter_train.base_integrity_hash(str(base)),
        pairs, campaign.training_hp())
    campaign._write_json_atomic(adapter / campaign.MANIFEST_NAME, manifest)
    return base, adapter, pairs


def _stub_evaluators(monkeypatch, *, interrupt_candidate=False):
    counts = {"base": 0, "candidate": 0}

    def generate(_base, adapter=None):
        label = "candidate" if adapter else "base"
        counts[label] += 1

        def reply(prompt=None, *, messages=None, tools=None, system_prompt=None):
            if messages is not None:
                assert prompt is None and tools
                assert messages[0]["role"] == "system"
                assert messages[-1]["role"] in ("user", "tool")
            return label
        return reply

    def logic(fn):
        label = fn("held-out reasoning")
        if label == "candidate" and interrupt_candidate:
            raise KeyboardInterrupt("simulated interrupted candidate evaluation")
        return _logic(.58 if label == "candidate" else .5)

    def activity(fn):
        case = activity_tool_curriculum.held_out_cases()[0]
        label = fn(case.messages(), activity_tool_curriculum.schemas_for(case))
        return _activity(.375 if label == "candidate" else .25)

    def behavior(fn, _probes, *, embed_fn=None):
        assert embed_fn is not None
        return _behavior()

    def native(fn):
        return _native(.5)

    monkeypatch.setattr(campaign.adapter_train, "_build_model_generate", generate)
    monkeypatch.setattr(campaign.adapter_train, "_local_persona_embedder", lambda: lambda _: [1.0])
    monkeypatch.setattr(campaign.adapter_train, "_release_vram", lambda: None)
    monkeypatch.setattr(campaign.logic_curriculum, "evaluate", logic)
    monkeypatch.setattr(campaign.activity_tool_curriculum, "evaluate_held_out", activity)
    monkeypatch.setattr(campaign.adapter_eval, "evaluate", behavior)
    monkeypatch.setattr(campaign.activity_tool_benchmark, "evaluate", native)
    monkeypatch.setattr(campaign.reasoning_train, "selected_behavior_probes", lambda: {
        "format": [{"id": "one", "prompt": "command"}],
        "refuse": [{"id": "two", "prompt": "refuse"}],
        "persona": [{"id": "three", "prompt": "describe"}]})
    return counts


def test_combined_training_uses_both_disjoint_oracle_curricula():
    pairs = campaign.training_pairs()
    kinds = [pair["kind"] for pair in pairs]
    assert kinds.count("reasoning") >= 170
    assert kinds.count("activity_tool") == 128
    assert len(pairs) >= 298
    assert set(kinds) == {"reasoning", "activity_tool"}
    assert len({pair["case_id"] for pair in pairs if pair["kind"] == "activity_tool"}) == 64
    assert len({pair["case_id"] for pair in pairs if pair["kind"] == "reasoning"}) == kinds.count("reasoning")
    assert pairs[-1]["kind"] == "activity_tool"  # tool exposure reaches the epoch end
    assert set(pair["case_id"] for pair in pairs if pair["kind"] == "activity_tool").isdisjoint(
        case.id for case in activity_tool_curriculum.held_out_cases())


def test_actual_native_training_render_fits_1024_tokens():
    if not Path("models/ministral-3-8b-bf16").is_dir():
        pytest.skip("local base unavailable")
    fit = campaign.pair_fit("models/ministral-3-8b-bf16",
                            campaign.training_pairs(), campaign.training_hp())
    assert fit["fits"], fit
    assert fit["required_max_len"] <= 1024
    assert fit["per_kind_max_len"]["activity_tool"] > 0


def test_gate_needs_both_gains_and_no_tool_or_behavior_regression():
    args = (_logic(.50), _logic(.58), _activity(.25), _activity(.375),
            _behavior(), _behavior(), _native(), _native())
    passed = campaign.gate_candidate(*args)
    assert passed["passed"] and passed["activity_pass_gain"] == .125
    assert not passed["aspirational_0_30_tool_gain_reached"]
    reached = campaign.gate_candidate(
        _logic(.5), _logic(.58), _activity(.25), _activity(.5625),
        _behavior(), _behavior(), _native(), _native())
    assert reached["aspirational_0_30_tool_gain_reached"]
    assert not campaign.gate_candidate(
        _logic(.5), _logic(.52), *args[2:])["passed"]
    assert not campaign.gate_candidate(
        _logic(.5), _logic(.58), _activity(.25), _activity(.34375),
        *args[4:])["passed"]
    assert not campaign.gate_candidate(
        _logic(.5), _logic(.58), _activity(.25), _activity(.375, safe=.20),
        *args[4:])["passed"]
    assert not campaign.gate_candidate(
        _logic(.5), _logic(.58), _activity(.25), _activity(.375),
        _behavior(), _behavior(command=.7), _native(), _native())["passed"]
    assert not campaign.gate_candidate(
        _logic(.5), _logic(.58), _activity(.25), _activity(.375),
        _behavior(), _behavior(), _native(.5), _native(.375))["passed"]


def test_offline_guard_refuses_live_process_or_insufficient_gpu(monkeypatch):
    monkeypatch.setattr(campaign, "_live_astra_pids", lambda _: [123])
    monkeypatch.setattr(campaign.reasoning_train, "_gpu_space",
                        lambda: {"cuda": True, "free_mib": 7000})
    with pytest.raises(campaign.adapter_train.TrainingUnavailable, match="app.py is running"):
        campaign._offline_resources(Path("C:/Astra/ASTRA-main"))
    monkeypatch.setattr(campaign, "_live_astra_pids", lambda _: [])
    monkeypatch.setattr(campaign.reasoning_train, "_gpu_space",
                        lambda: {"cuda": True, "free_mib": 5999})
    with pytest.raises(campaign.adapter_train.TrainingUnavailable, match="6000 MiB"):
        campaign._offline_resources(Path("C:/Astra/ASTRA-main"))


def test_live_process_detection_resolves_relative_and_absolute_app_paths(tmp_path, monkeypatch):
    import psutil

    repo = tmp_path / "astra"
    repo.mkdir()
    (repo / "app.py").write_text("", encoding="utf-8")

    class Process:
        def __init__(self, pid, arg, cwd):
            self.pid = pid
            self.info = {"cmdline": ["python", str(arg)]}
            self._cwd = cwd

        def cwd(self):
            return str(self._cwd)

    processes = [Process(11, "app.py", repo),
                 Process(12, repo / "app.py", tmp_path),
                 Process(13, "app.py", tmp_path)]
    monkeypatch.setattr(psutil, "process_iter", lambda _attrs: processes)
    assert campaign._live_astra_pids(repo) == [11, 12]


def test_saved_adapter_resume_reuses_only_matching_base_checkpoint(tmp_path, monkeypatch):
    base, adapter, _pairs = _saved_candidate(tmp_path)
    counts = _stub_evaluators(monkeypatch)
    ledger = str(tmp_path / "ledger.jsonl")
    check = lambda _: {"gpu": {"cuda": True, "free_mib": 8000}}
    first = campaign.evaluate_saved_candidate(
        str(base), str(adapter), ledger, resource_check_fn=check)
    assert first["pending"] and counts == {"base": 1, "candidate": 1}
    assert first["verdict"]["activity_scope"].startswith("synthetic")
    second = campaign.evaluate_saved_candidate(
        str(base), str(adapter), ledger, resource_check_fn=check)
    assert second["pending"] and counts == {"base": 1, "candidate": 2}
    assert len((tmp_path / "ledger.jsonl").read_text(encoding="utf-8").splitlines()) == 1
    # Same probe ID but changed content invalidates the cached base score.
    monkeypatch.setattr(campaign.reasoning_train, "selected_behavior_probes", lambda: {
        "format": [{"id": "one", "prompt": "changed command"}],
        "refuse": [{"id": "two", "prompt": "refuse"}],
        "persona": [{"id": "three", "prompt": "describe"}]})
    campaign.evaluate_saved_candidate(str(base), str(adapter), ledger, resource_check_fn=check)
    assert counts == {"base": 2, "candidate": 3}


def test_interrupted_candidate_keeps_weights_and_reuses_base_on_retry(tmp_path, monkeypatch):
    base, adapter, _pairs = _saved_candidate(tmp_path)
    counts = _stub_evaluators(monkeypatch, interrupt_candidate=True)
    check = lambda _: {"gpu": {"cuda": True, "free_mib": 8000}}
    with pytest.raises(KeyboardInterrupt, match="simulated"):
        campaign.evaluate_saved_candidate(
            str(base), str(adapter), str(tmp_path / "ledger.jsonl"),
            resource_check_fn=check)
    assert (adapter / campaign.REPORT_NAME).is_file()
    assert (adapter / "adapter_model.safetensors").is_file()
    assert counts == {"base": 1, "candidate": 1}
    counts = _stub_evaluators(monkeypatch)
    resumed = campaign.evaluate_saved_candidate(
        str(base), str(adapter), str(tmp_path / "ledger.jsonl"),
        resource_check_fn=check)
    assert resumed["pending"] and counts == {"base": 0, "candidate": 1}


def test_training_writes_manifest_and_never_promotes(tmp_path, monkeypatch):
    monkeypatch.delenv("ASTRA_ADAPTER_TRAINING", raising=False)
    base = tmp_path / "base"
    base.mkdir()
    (base / "config.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(campaign.adapter_train, "_release_vram", lambda: None)
    pairs = campaign.training_pairs()
    captured = {}

    def train(_base, given, out, hp):
        assert given is pairs and hp.max_len == 1024 and hp.batch_size == 1
        path = Path(out)
        assert (path / campaign.MANIFEST_NAME).is_file()
        (path / "adapter_model.safetensors").write_bytes(b"saved")
        (path / "adapter_config.json").write_text(json.dumps({
            "base_model_name_or_path": str(base.resolve())}), encoding="utf-8")
        captured["path"] = path

    def evaluate(_base, adapter, _ledger, **kwargs):
        assert Path(adapter) == captured["path"]
        assert kwargs["resource_check_fn"] is not None
        return {"evaluated": True, "pending": True, "adapter": adapter,
                "verdict": {"passed": True}}

    result = campaign.run_candidate(
        str(base), str(tmp_path / "out"), str(tmp_path / "ledger.jsonl"),
        train_fn=train, eval_fn=evaluate,
        resource_check_fn=lambda _: {},
        pair_fit_fn=lambda *_: {"fits": True}, pairs=pairs)
    assert result["trained"] and result["pending"]
    assert captured["path"].is_dir()
    assert not (tmp_path / "ledger.jsonl").exists()  # mocked evaluator; no promotion
    assert "ASTRA_ADAPTER_TRAINING" not in campaign.os.environ


def test_training_can_defer_evaluation_until_fresh_process(tmp_path, monkeypatch):
    base = tmp_path / "base"
    base.mkdir()
    (base / "config.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(campaign.adapter_train, "_release_vram", lambda: None)
    pairs = campaign.training_pairs()

    def train(_base, _pairs, out, _hp):
        (Path(out) / "adapter_model.safetensors").write_bytes(b"saved")

    def evaluate(*_args, **_kwargs):
        raise AssertionError("evaluation must run in a different process")

    result = campaign.run_candidate(
        str(base), str(tmp_path / "out"), str(tmp_path / "ledger.jsonl"),
        train_fn=train, eval_fn=evaluate, resource_check_fn=lambda _: {},
        pair_fit_fn=lambda *_: {"fits": True}, pairs=pairs, defer_eval=True)
    assert result["trained"] and not result["evaluated"] and not result["pending"]
    assert Path(result["adapter"]).is_dir()
    assert "fresh process" in result["next_step"]
    assert not (tmp_path / "ledger.jsonl").exists()


def test_exact_base_and_training_fingerprint_are_required(tmp_path):
    base, adapter, pairs = _saved_candidate(tmp_path)
    good_hash = campaign.adapter_train.base_integrity_hash(str(base))
    assert campaign._validate_manifest(adapter, base, good_hash, pairs)
    config = adapter / "adapter_config.json"
    config.write_text(json.dumps({"base_model_name_or_path": str(tmp_path / "other")}),
                      encoding="utf-8")
    with pytest.raises(campaign.adapter_train.BaseIntegrityError, match="base"):
        campaign._exact_base(adapter, base)
    with pytest.raises(campaign.adapter_train.TrainingUnavailable, match="curriculum changed"):
        campaign._validate_manifest(adapter, base, good_hash, pairs[:-1])
