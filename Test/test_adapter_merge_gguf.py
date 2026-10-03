"""D: her trusted identity adapter, merged and exported for LM Studio.

The gates, with the heavy steps stubbed: nothing without the flag; nothing
for a merely pending adapter; the plan on a dry run and nothing written;
a missing converter refused with a clear sentence; a failed conversion
leaves no partial file; a success is recorded in the ledger beside the
puzzle score of the day. The corpus window keeps the gemma-era rule by
default and admits later replies only from corpus_since on.
"""
from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

merge_tool = pytest.importorskip("tools.adapter_merge_gguf")
ledger_io = pytest.importorskip("adapter_ledger_io")
corpus = pytest.importorskip("tools.persona_corpus")


def _ledger(tmp_path, entries):
    path = str(tmp_path / "adapter_ledger.json")
    led = ledger_io.AdapterLedger(path)
    for e in entries:
        led.record(e)
    return path


def _adapter_dir(tmp_path, name="identity_20260902_010203"):
    d = tmp_path / "adapters" / name
    d.mkdir(parents=True)
    (d / "adapter_config.json").write_text("{}", encoding="utf-8")
    return str(d)


def test_nothing_without_the_flag(monkeypatch, tmp_path):
    monkeypatch.setenv("ASTRA_PERSONA_GGUF", "0")
    r = merge_tool.export(ledger_path=str(tmp_path / "none.json"), log=lambda s: None)
    assert r["ok"] is False and "ASTRA_PERSONA_GGUF" in r["why"]


def test_a_pending_adapter_is_refused_with_the_sign_off_command(monkeypatch, tmp_path):
    monkeypatch.setenv("ASTRA_PERSONA_GGUF", "1")
    d = _adapter_dir(tmp_path)
    path = _ledger(tmp_path, [{"kept": False, "pending": True, "signed_off": False,
                               "category": "identity", "adapter": d}])
    adapter, why = merge_tool.find_trusted_identity(path)
    assert adapter is None and "pending" in why and "--approve-latest" in why
    r = merge_tool.export(ledger_path=path, log=lambda s: None)
    assert r["ok"] is False and "pending" in r["why"]


def test_no_ledger_and_no_trusted_adapter_are_said_plainly(tmp_path):
    adapter, why = merge_tool.find_trusted_identity(str(tmp_path / "missing.json"))
    assert adapter is None and "nothing has been trained" in why
    path = _ledger(tmp_path, [{"kept": True, "signed_off": True, "category": "command_emission",
                               "adapter": _adapter_dir(tmp_path, "command_x")}])
    adapter, why = merge_tool.find_trusted_identity(path)
    assert adapter is None and "identity" in why


def test_a_dry_run_shows_the_plan_and_writes_nothing(monkeypatch, tmp_path):
    monkeypatch.setenv("ASTRA_PERSONA_GGUF", "1")
    d = _adapter_dir(tmp_path)
    path = _ledger(tmp_path, [{"kept": True, "signed_off": True, "category": "identity", "adapter": d}])
    llama = tmp_path / "llama.cpp"
    llama.mkdir()
    (llama / "convert_hf_to_gguf.py").write_text("# stub", encoding="utf-8")
    base = tmp_path / "base"
    base.mkdir()
    lines = []
    called = []
    r = merge_tool.export(dry_run=True, ledger_path=path, base_dir=str(base),
                          llama_cpp_dir=str(llama), out_root=str(tmp_path / "models"),
                          merge_fn=lambda *a: called.append("merge"),
                          convert_fn=lambda *a: called.append("convert") or (0, ""),
                          log=lines.append)
    assert r["ok"] is True and r["dry_run"] is True
    assert r["gguf"].endswith(os.path.join("astra", "astra-identity-20260902_010203",
                                           "astra-identity-20260902_010203.q8_0.gguf"))
    assert r["merged_dir"].endswith(os.path.join("adapters", "merged", "astra-identity-20260902_010203"))
    assert called == [] and not (tmp_path / "models").exists()
    assert any("converter" in ln for ln in lines)


def test_a_missing_converter_is_refused_before_anything_is_written(monkeypatch, tmp_path):
    monkeypatch.setenv("ASTRA_PERSONA_GGUF", "1")
    d = _adapter_dir(tmp_path)
    path = _ledger(tmp_path, [{"kept": True, "signed_off": True, "category": "identity", "adapter": d}])
    called = []
    r = merge_tool.export(ledger_path=path, base_dir=str(tmp_path), llama_cpp_dir=str(tmp_path / "nowhere"),
                          out_root=str(tmp_path / "models"),
                          merge_fn=lambda *a: called.append("merge"), log=lambda s: None)
    assert r["ok"] is False and "convert_hf_to_gguf.py was not found" in r["why"]
    assert called == [] and not (tmp_path / "models").exists()


def test_a_failed_conversion_leaves_no_partial_file(monkeypatch, tmp_path):
    monkeypatch.setenv("ASTRA_PERSONA_GGUF", "1")
    d = _adapter_dir(tmp_path)
    path = _ledger(tmp_path, [{"kept": True, "signed_off": True, "category": "identity", "adapter": d}])
    llama = tmp_path / "llama.cpp"
    llama.mkdir()
    (llama / "convert_hf_to_gguf.py").write_text("# stub", encoding="utf-8")

    def bad_convert(converter, merged_dir, gguf_path, outtype):
        os.makedirs(os.path.dirname(gguf_path), exist_ok=True)
        with open(gguf_path + ".part", "w") as fh:
            fh.write("x")
        return 1, "Model Mistral3ForConditionalGeneration is not supported"

    r = merge_tool.export(ledger_path=path, base_dir=str(tmp_path), llama_cpp_dir=str(llama),
                          out_root=str(tmp_path / "models"), merge_fn=lambda *a: None,
                          convert_fn=bad_convert, log=lambda s: None)
    assert r["ok"] is False and "not supported" in r["why"]
    assert not os.path.exists(r["gguf"] + ".part") and not os.path.exists(r["gguf"])


def test_a_success_is_verified_and_recorded_beside_the_puzzle_score(monkeypatch, tmp_path):
    monkeypatch.setenv("ASTRA_PERSONA_GGUF", "1")
    d = _adapter_dir(tmp_path)
    path = _ledger(tmp_path, [{"kept": True, "signed_off": True, "category": "identity", "adapter": d}])
    llama = tmp_path / "llama.cpp"
    llama.mkdir()
    (llama / "convert_hf_to_gguf.py").write_text("# stub", encoding="utf-8")
    monkeypatch.setattr(merge_tool, "puzzle_score", lambda: 0.4)

    def ok_convert(converter, merged_dir, gguf_path, outtype):
        os.makedirs(os.path.dirname(gguf_path), exist_ok=True)
        with open(gguf_path, "wb") as fh:
            fh.write(b"GGUF" + b"\0" * 64)
        return 0, "done"

    lines = []
    r = merge_tool.export(ledger_path=path, base_dir=str(tmp_path), llama_cpp_dir=str(llama),
                          out_root=str(tmp_path / "models"), merge_fn=lambda *a: None,
                          convert_fn=ok_convert,
                          verify_fn=lambda p: {"architecture": "llama", "has_chat_template": True},
                          log=lines.append)
    assert r["ok"] is True and r["meta"]["has_chat_template"] is True
    assert r["puzzle_score_before"] == 0.4
    with open(path, encoding="utf-8") as fh:
        rows = [json.loads(ln) for ln in fh if ln.strip()]  # the ledger is JSONL
    exp = [e for e in rows if e.get("kind") == "gguf_export"]
    assert len(exp) == 1 and exp[0]["puzzle_score_before"] == 0.4 and exp[0]["gguf"] == r["gguf"]
    assert any("LM Studio" in ln for ln in lines), "the next steps by hand are said"
    assert merge_tool.find_trusted_identity(path)[0] == d, "the export record does not disturb trust"


def test_the_corpus_window_keeps_the_gemma_rule_unless_widened(monkeypatch):
    before = corpus.LLAMA_MOUTH_TS - 10
    after = corpus.LLAMA_MOUTH_TS + 10
    later = corpus.LLAMA_MOUTH_TS + 10 * 86400
    monkeypatch.setattr(corpus, "_corpus_since", lambda: 0.0)
    assert corpus._era_ok(before) and not corpus._era_ok(after) and not corpus._era_ok(later)
    monkeypatch.setattr(corpus, "_corpus_since", lambda: corpus.LLAMA_MOUTH_TS + 6 * 86400)
    assert corpus._era_ok(before) and not corpus._era_ok(after) and corpus._era_ok(later)
