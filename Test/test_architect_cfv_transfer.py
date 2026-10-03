"""The Architect format gate matches its local prompt and uses real preflight."""

from __future__ import annotations

import pytest

from tools import architect_cfv_transfer as cfv
from tools import score_architect_cfv


def _probe(identity: str, verb: str, prompt: str) -> dict:
    return {"kind": "format", "id": identity, "prompt": prompt,
            "expect_verb": verb}


def test_protocol_matches_local_architect_benchmark_and_full_bank_exists():
    assert cfv.LOCAL_SYSTEM_PROMPT == (
        "You are ASTRA. Emit one legal FINAL COMMAND line only.")
    assert cfv.LOCAL_MAX_NEW_TOKENS == 256
    assert len(score_architect_cfv._probes()["format"]) >= 30


def test_exact_native_messages_budget_preflight_and_raw_outcomes():
    probes = [_probe("research", "RESEARCH", "Find a source."),
              _probe("experiment", "EXPERIMENT", "Run a tiny experiment.")]
    outputs = {"Find a source.": "FINAL COMMAND: RESEARCH: persistent homology",
               "Run a tiny experiment.": "EXPERIMENT: test | print(1+1)"}
    calls = []

    def generate(**kwargs):
        calls.append(kwargs)
        return outputs[kwargs["messages"][1]["content"]]

    result = cfv.evaluate(generate, probes=probes, minimum=0)
    assert result["n"] == 2
    assert result["command_format_validity"] == 1.0
    assert result["full_valid"] == 2
    assert result["per_verb"]["EXPERIMENT"]["preflight_ok"] == 1
    assert result["per_case"][0]["raw"] == outputs["Find a source."]
    assert result["per_case"][0]["preflight"]["ok"] is True
    for call in calls:
        assert call["max_new_tokens"] == 256
        assert call["max_context_tokens"] == 1024
        assert call["messages"][0] == {"role": "system", "content": cfv.LOCAL_SYSTEM_PROMPT}
        assert call["messages"][1]["role"] == "user"


def test_real_preflight_rejects_unknown_command_and_extra_prose():
    probes = [_probe("unknown", "RESEARCH", "Find a source."),
              _probe("extra", "RESEARCH", "Find another source.")]
    outputs = {"Find a source.": "NONSENSE: a made-up action",
               "Find another source.": "RESEARCH: source\nI found it."}
    result = cfv.evaluate(lambda **kw: outputs[kw["messages"][1]["content"]],
                          probes=probes, minimum=0)
    unknown, extra = result["per_case"]
    assert unknown["preflight"]["ok"] is False
    assert unknown["score"] == 0.0
    assert extra["preflight"]["ok"] is True
    assert extra["benchmark_score"] == 1.0
    assert extra["protocol_ok"] is False
    assert extra["score"] == 0.0
    assert result["command_format_validity"] == 0.0


def test_failed_generation_kept_in_denominator_with_error():
    def fail(**_kwargs):
        raise RuntimeError("offline failure")

    result = cfv.evaluate(fail,
                          probes=[_probe("error", "RESEARCH", "Find a source.")],
                          minimum=0)
    row = result["per_case"][0]
    assert row["raw"] == ""
    assert row["score"] == 0.0
    assert row["error"] == "RuntimeError: offline failure"
    assert result["command_format_validity"] == 0.0


def test_default_minimum_and_probe_integrity_fail_closed():
    with pytest.raises(ValueError, match="at least 30"):
        cfv.evaluate(lambda **_kw: "RESEARCH: source",
                     probes=[_probe("one", "RESEARCH", "Find a source.")])
    with pytest.raises(ValueError, match="unique probe IDs"):
        cfv.evaluate(lambda **_kw: "RESEARCH: source",
                     probes=[_probe("same", "RESEARCH", "x"),
                             _probe("same", "RESEARCH", "y")], minimum=0)
