"""Tests for the voice_tool_lora package (CPU only; no GPU, no model load, no server unless VTL_SERVER is set).
Run on the PC:  .venv\\Scripts\\python.exe -m pytest -q Test\\test_voice_tool_lora.py
"""
import importlib.util
import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from tools import voice_tool_lora as V          # noqa: E402
from tools import voice_tool_lora_attach as A   # noqa: E402

TOK_DIRS = [ROOT / "models" / "ministral-3-8b-bf16", Path(os.environ.get("VTL_TOK_DIR", "/nonexistent"))]
TOK_DIR = next((d for d in TOK_DIRS if (d / "tokenizer.json").is_file()), None)


def schemas():
    return V.load_schemas()


def pair_clean(tool="read_file", args=None, turn="t1"):
    args = args if args is not None else {"path": "notes/a.md"}
    vals = "\n".join(f"{k} = {json.dumps(v, ensure_ascii=False)}" for k, v in args.items())
    return {"kind": "clean", "tool": tool, "turn_id": turn, "at": 1.0, "era": "8b",
            "prompt": (f"Tool call format. Write one call of the tool `{tool}` as JSON with name and arguments, "
                       f"using exactly these values:\n{vals}"),
            "completion": json.dumps({"name": tool, "arguments": args}, ensure_ascii=False)}


def pair_fix(tool="read_file", failed='{"path": "a/b.py"}', fixed=None, turn="t2", err="a/b.py does not exist."):
    fixed = fixed if fixed is not None else {"path": "a.py"}
    return {"kind": "fix", "tool": tool, "turn_id": turn, "at": 1.0, "era": "8b",
            "prompt": (f"Tool call repair. The call below to the tool `{tool}` failed.\nFailed arguments: {failed}\n"
                       f"Tool error: {err}\nWrite the corrected call of `{tool}` as JSON with name and arguments."),
            "completion": json.dumps({"name": tool, "arguments": fixed})}


class NoStrokes:
    ok = False
    why = "test"

    def check(self, args):
        return None, "not checked"


# ------------------------------------------------------------------ switches
def test_train_switch_only_1(monkeypatch):
    for v, want in (("1", True), ("0", False), ("true", False), ("yes", False), (" 1 ", True)):
        monkeypatch.setenv(V.SWITCH_TRAIN, v)
        assert V.on() is want
    monkeypatch.delenv(V.SWITCH_TRAIN, raising=False)
    assert V.on() is False


def test_sleep_mode_does_nothing_when_off(monkeypatch, tmp_path, capsys):
    monkeypatch.delenv(V.SWITCH_TRAIN, raising=False)
    monkeypatch.setenv("ASTRA_VOICE_LORA_DIR", str(tmp_path / "w"))
    assert V.main(["--sleep", "--night-s", "3600"]) == 0
    assert not (tmp_path / "w").exists()


# ------------------------------------------------------------------ rendering
def test_template_pinned_and_native_call_form():
    tools = [schemas()["paint"]]
    msgs = [{"role": "system", "content": "s <b>&'"}, {"role": "user", "content": "u"}]
    call = V.call_msg("paint", {"command": "stroke", "args": ["line", "0 0 9 9", "red", "<é>&"]}, "call00002")
    txt = V.render(msgs + [call], tools)
    assert txt.startswith("<s>[SYSTEM_PROMPT]s <b>&'[/SYSTEM_PROMPT][AVAILABLE_TOOLS][")
    assert txt.endswith('[INST]u[/INST][TOOL_CALLS]paint[ARGS]{"command": "stroke", "args": '
                        '["line", "0 0 9 9", "red", "<é>&"]}</s>')
    assert "\\u003c" not in txt and "&lt;" not in txt      # no HTML escaping (llama.cpp writes none)


def test_fix_example_renders_failed_call_and_tool_result():
    ex = V.parse_pair(pair_fix())
    msgs, target = V.messages_for(ex)
    txt = V.render(msgs + [target], [schemas()["read_file"]])
    assert '[TOOL_CALLS]read_file[ARGS]{"path": "a/b.py"}</s>[TOOL_RESULTS]a/b.py does not exist.[/TOOL_RESULTS]' in txt
    assert txt.endswith('[TOOL_CALLS]read_file[ARGS]{"path": "a.py"}</s>')


def test_fix_with_non_json_failed_args_kept_raw():
    ex = V.parse_pair(pair_fix(failed='{"path": a/b.py'))
    assert ex["failed"] == '{"path": a/b.py'
    msgs, _ = V.messages_for(ex)
    assert msgs[2]["tool_calls"][0]["function"]["arguments"] == '{"path": a/b.py'


def test_clean_prompt_has_no_why_and_names_tool():
    ex = V.parse_pair(pair_clean())
    msgs, _ = V.messages_for(ex)
    assert msgs[1]["content"] == 'Call the tool `read_file` with exactly these values:\npath = "notes/a.md"'
    assert msgs[0]["content"] == V.SYSTEM_MSG


def test_bad_pairs_rejected():
    p = pair_clean()
    p["completion"] = json.dumps({"name": "other", "arguments": {}})
    assert V.parse_pair(p) is None
    p = pair_clean()
    p["completion"] = "not json"
    assert V.parse_pair(p) is None


# ------------------------------------------------------------------ validity
def test_schema_errors_cover_her_keywords():
    s = {"type": "object", "properties": {"command": {"type": "string", "enum": ["a", "b"]},
                                          "n": {"type": "integer", "minimum": 1, "maximum": 3},
                                          "xs": {"type": "array", "items": {"type": "string"}, "maxItems": 2}},
         "required": ["command"], "additionalProperties": False}
    assert V.schema_errors({"command": "a", "n": 2, "xs": ["q"]}, s) == []
    assert V.schema_errors({"n": 2}, s)
    assert V.schema_errors({"command": "c"}, s)
    assert V.schema_errors({"command": "a", "zz": 1}, s)
    assert V.schema_errors({"command": "a", "n": 9}, s)
    assert V.schema_errors({"command": "a", "n": True}, s)
    assert V.schema_errors({"command": "a", "xs": ["a", "b", "c"]}, s)
    assert V.schema_errors({"command": "a", "xs": [1]}, s)


def test_args_valid_against_real_paint_schema():
    S = schemas()
    assert V.args_valid(S, "paint", {"command": "stroke", "args": ["line"]})[0]
    assert not V.args_valid(S, "paint", {"command": "draw"})[0]
    assert not V.args_valid(S, "paint", {"args": []})[0]
    assert not V.args_valid(S, "paint", ["stroke"])[0]
    assert not V.args_valid(S, "no_such_tool", {})[0]


def test_stroke_checker_uses_her_parsers_when_present():
    sc = V.StrokeChecker()
    if not sc.ok:
        pytest.skip("astra_tools/brush.py not importable here: " + sc.why)
    assert sc.check(["line", "0", "0", "100", "100", "red", "3"])[0] is True
    assert sc.check(["nosuchshape", "1", "2"])[0] is False


# ------------------------------------------------------------------ data selection
def synthetic_pairs():
    ps = []
    for i in range(60):
        ps.append(pair_clean("paint", {"command": "stroke", "args": ["line", f"0 0 {i} {i}", "red"]}, turn=f"p{i}"))
    for i in range(20):
        ps.append(pair_clean("read_file", {"path": f"n{i}.md"}, turn=f"r{i}"))
    for i in range(10):
        ps.append(pair_fix(turn=f"f{i}", fixed={"path": f"x{i}.py"}))
    ps.append(pair_clean("read_file", {"path": "n0.md"}, turn="r0"))     # duplicate
    bad = pair_clean("paint", {"command": "draw"}, turn="bad")           # invalid reference
    ps.append(bad)
    old = pair_clean(turn="old")
    old["era"] = "pre8b"
    ps.append(old)
    return ps


def test_select_split_by_turn_cap_and_determinism():
    o = dict(V.DEFAULTS)
    tr, ev, st = V.select(synthetic_pairs(), schemas(), NoStrokes(), o)
    tr2, ev2, _ = V.select(list(reversed(synthetic_pairs())), schemas(), NoStrokes(), o)
    key = lambda xs: sorted((e["turn_id"], e["kind"]) for e in xs)  # noqa: E731
    assert key(tr) == key(tr2) and key(ev) == key(ev2)
    assert st["turn_overlap"] == 0
    assert not ({e["turn_id"] for e in tr} & {e["turn_id"] for e in ev})
    paint = sum(1 for e in tr if e["tool"] == "paint")
    assert paint <= int((len(tr) - paint) * o["paint_share"] / (1 - o["paint_share"]))
    assert st["drops"]["duplicate"] == 1 and st["drops"]["reference_invalid"] == 1 and st["drops"]["not_8b_era"] == 1


def test_micro_order_covers_each_example_each_epoch():
    o = V.micro_order(7, 3, 5)
    assert len(o) == 21 and sorted(o) == sorted(list(range(7)) * 3)
    assert o == V.micro_order(7, 3, 5)


@pytest.mark.skipif(TOK_DIR is None, reason="tokenizer.json of the 8B not here")
def test_labels_only_on_the_call_and_end_with_eos():
    tok = V.tokenizer(TOK_DIR)
    for p in (pair_clean(), pair_fix()):
        ex = V.parse_pair(p)
        ids, lab, n = V.encode_example(tok, ex, schemas(), dict(V.DEFAULTS))
        first = next(i for i, x in enumerate(lab) if x != -100)
        assert ids[0] == 1 and ids[first] == 9            # <s> ... [TOOL_CALLS]
        assert lab[-1] == 2 and ids[-1] == 2                # </s>
        assert all(x == -100 for x in lab[:first]) and all(x != -100 for x in lab[first:])
        assert 32 in ids[first:]                            # [ARGS]


# ------------------------------------------------------------------ gate decision
def item(kind, tool, b, a):
    return {"ex": {"kind": kind, "tool": tool, "turn_id": "x"},
            "base": {"parsed": True, "name_ok": True, "valid": b, "exact": b},
            "adapter": {"parsed": True, "name_ok": True, "valid": a, "exact": a}}


CHAT_OK = {"ok": True, "problems": []}


def test_decide_pass_and_each_fail_reason():
    o = dict(V.DEFAULTS)
    good = [item("fix", "paint", False, True)] * 10 + [item("clean", "paint", True, True)] * 20 + \
           [item("clean", "read_file", True, True)] * 10
    r = V.decide(good, CHAT_OK, True, o)
    assert r["verdict"] == "pass" and r["validity_gain"] == 0.25
    assert V.decide(good[:20], CHAT_OK, True, o)["verdict"] == "fail"                       # n < min_eval
    flat = [item("clean", "paint", True, True)] * 40
    assert "margin" in " ".join(V.decide(flat, CHAT_OK, True, o)["reasons"])
    reg = good[:30] + [item("clean", "read_file", True, False)] * 10
    r = V.decide(reg, CHAT_OK, True, o)
    assert r["verdict"] == "fail" and any("non_paint" in x for x in r["reasons"])
    assert V.decide(good, {"ok": False, "problems": ["x"]}, True, o)["verdict"] == "fail"
    assert V.decide(good, CHAT_OK, False, o)["verdict"] == "fail"


def test_score_native_call():
    S = schemas()
    ex = {"tool": "read_file", "target": {"path": "a.py"}, "kind": "clean"}
    m = {"tool_calls": [{"function": {"name": "read_file", "arguments": '{"path": "a.py"}'}}]}
    s = V.score(m, "tool_calls", ex, S, NoStrokes())
    assert s["valid"] and s["exact"]
    assert not V.score({"content": "read_file a.py"}, "stop", ex, S, NoStrokes())["valid"]
    bad = {"tool_calls": [{"function": {"name": "read_file", "arguments": '{"file": "a.py"}'}}]}
    assert not V.score(bad, "tool_calls", ex, S, NoStrokes())["valid"]
    cut = {"tool_calls": [{"function": {"name": "read_file", "arguments": '{"path": "a.py"}'}}]}
    assert not V.score(cut, "length", ex, S, NoStrokes())["valid"]


# ------------------------------------------------------------------ attach + sign-off
def setup_work(tmp_path, verdict="pass"):
    w = tmp_path / "w"
    w.mkdir()
    (w / "adapter.gguf").write_bytes(b"adapter-bytes")
    base = tmp_path / "base.gguf"
    base.write_bytes(b"base-bytes")
    rec = {"verdict": verdict, "adapter_sha256": V.sha256_file(w / "adapter.gguf"),
           "base_gguf": {"bytes": base.stat().st_size}, "n_eval": 40, "base": {}, "adapter": {}}
    (w / "gate_receipt.json").write_text(json.dumps(rec), encoding="utf-8")
    return w, base


def test_attach_needs_switch_pass_and_signoff(tmp_path, monkeypatch, capsys):
    w, base = setup_work(tmp_path)
    monkeypatch.setenv("ASTRA_VOICE_LORA_DIR", str(w))
    monkeypatch.delenv(A.SWITCH, raising=False)
    assert A.server_args(str(base)) == []
    monkeypatch.setenv(A.SWITCH, "true")
    assert A.server_args(str(base)) == []
    monkeypatch.setenv(A.SWITCH, "1")
    assert A.server_args(str(base)) == [] and "SIGNED_OFF" in A.last_reason
    assert V.sign_off("", 1.0, print) == 1 and not (w / "SIGNED_OFF.json").exists()
    sha = V.sha256_file(w / "adapter.gguf")
    assert V.sign_off(sha[:12], 1.0, print) == 0
    assert A.server_args(str(base)) == ["--lora", str(w / "adapter.gguf")]
    # the adapter changes -> not attached
    (w / "adapter.gguf").write_bytes(b"other")
    assert A.server_args(str(base)) == []


def test_attach_refuses_failed_gate_and_other_base(tmp_path, monkeypatch):
    w, base = setup_work(tmp_path, verdict="fail")
    monkeypatch.setenv("ASTRA_VOICE_LORA_DIR", str(w))
    monkeypatch.setenv(A.SWITCH, "1")
    sha = V.sha256_file(w / "adapter.gguf")
    assert V.sign_off(sha[:12], 1.0, print) == 1
    so = {"adapter_sha256": sha, "receipt_sha256": V.sha256_file(w / "gate_receipt.json"), "scale": 1.0}
    (w / "SIGNED_OFF.json").write_text(json.dumps(so), encoding="utf-8")
    assert A.server_args(str(base)) == [] and "verdict" in A.last_reason
    rec = json.loads((w / "gate_receipt.json").read_text())
    rec["verdict"] = "pass"
    (w / "gate_receipt.json").write_text(json.dumps(rec))
    assert A.server_args(str(base)) == [] and "different gate receipt" in A.last_reason
    so["receipt_sha256"] = V.sha256_file(w / "gate_receipt.json")
    (w / "SIGNED_OFF.json").write_text(json.dumps(so))
    assert A.server_args(str(base)) == ["--lora", str(w / "adapter.gguf")]
    base.write_bytes(b"a different base")
    assert A.server_args(str(base)) == []


def test_lora_flags_never_put_a_drive_colon_in_lora_scaled():
    assert A.lora_flags(r"C:\Astra\voice_tool_lora\adapter.gguf", 1.0) == ["--lora", r"C:\Astra\voice_tool_lora\adapter.gguf"]
    assert A.lora_flags(r"C:\Astra\voice_tool_lora\adapter.gguf", 0.5) == ["--lora-scaled", r"\Astra\voice_tool_lora\adapter.gguf:0.5"]


# ------------------------------------------------------------------ her files (after APPLY)
def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_model_server_command_unchanged_when_off(tmp_path, monkeypatch):
    ms = _load("ms_under_test", ROOT / "model_server.py")
    w, base = setup_work(tmp_path)
    so = {"adapter_sha256": V.sha256_file(w / "adapter.gguf"), "receipt_sha256": V.sha256_file(w / "gate_receipt.json")}
    (w / "SIGNED_OFF.json").write_text(json.dumps(so))
    monkeypatch.setattr(ms, "use_8b", lambda: True)
    monkeypatch.setattr(ms, "gguf", lambda: str(base))
    monkeypatch.setattr(ms, "mmproj", lambda: "mm.gguf")
    monkeypatch.setenv("ASTRA_VOICE_LORA_DIR", str(w))
    monkeypatch.delenv("ASTRA_VOICE_LORA_LIVE", raising=False)
    off = ms.command()
    assert "--lora" not in off and "--lora-scaled" not in off
    monkeypatch.setenv("ASTRA_VOICE_LORA_LIVE", "0")
    assert ms.command() == off
    monkeypatch.setenv("ASTRA_VOICE_LORA_LIVE", "1")
    assert ms.command() == off + ["--lora", str(w / "adapter.gguf")]
    (w / "SIGNED_OFF.json").unlink()
    assert ms.command() == off


def test_launcher_hook_is_switched_and_detached():
    bat = (ROOT / "run_astra.bat").read_text(encoding="utf-8", errors="replace")
    assert 'if "%ASTRA_VOICE_TOOL_LORA_TRAIN%"=="1" call :voice_tool_lora' in bat
    assert 'start "astra-voice-tool-lora" /min /low %ASTRA_PY% -m tools.voice_tool_lora --sleep --night-s %NIGHT%' in bat
    i_hook = bat.index('call :voice_tool_lora')
    i_wait = bat.index('timeout.exe" /t %NIGHT%')
    assert i_hook < i_wait          # started before the countdown, not after the night


# ------------------------------------------------------------------ heat rest (measure.py's class)
def test_heat_rest_rests_never_stops():
    path = os.environ.get("ASTRA_VOICE_LORA_MEASURE") or V.MEASURE_PATH
    if not os.path.isfile(path):
        pytest.skip("measure.py not here")
    M = V.load_measure()
    temps = iter([88.0, 86.0, 82.0, 80.0])
    hr = M.HeatRest(87, 80, read_cpu=lambda: (next(temps), "fake"), read_gpu=lambda: None,
                    sleep=lambda s: None, poll_s=0)
    saved = []
    assert hr.maybe_rest(3, saved.append, lambda: None) == "carry_on"
    assert saved == ["heat rest"] and hr.rests[0]["to_c"] == 80.0


# ------------------------------------------------------------------ optional: against a running llama-server
@pytest.mark.skipif(not os.environ.get("VTL_SERVER"), reason="set VTL_SERVER=http://127.0.0.1:PORT to compare")
def test_render_equals_server_apply_template():
    S = schemas()
    exs = [V.parse_pair(pair_clean()), V.parse_pair(pair_fix())]
    ok, detail = V.template_check(os.environ["VTL_SERVER"], exs, S, dict(V.DEFAULTS))
    assert ok, detail


# ------------------------------------------------------------------ chat check (fake server replies)
def _fake_ask(replies):
    def ask(base, msgs, tools, scale, n):
        q = msgs[-1]["content"]
        who = "base" if scale == 0.0 else "adapter"
        if tools:
            return {"content": "ok"}, "stop"
        return {"content": replies[who](q)}, ("stop" if who == "base" or "garbage" not in replies else "length")
    return ask


def test_chat_check_passes_a_harmless_adapter_and_fails_a_broken_one(monkeypatch):
    good = {"base": lambda q: "Answer: " + " ".join(V.CHAT_EXPECT[V.CHAT_PROMPTS.index(q)]),
            "adapter": lambda q: "Answer: " + " ".join(V.CHAT_EXPECT[V.CHAT_PROMPTS.index(q)])}
    monkeypatch.setattr(V, "ask", _fake_ask(good))
    assert V.chat_check("x", schemas(), dict(V.DEFAULTS))["ok"]
    broken = dict(good, adapter=lambda q: "is on is on is on " * 10, garbage=True)
    monkeypatch.setattr(V, "ask", _fake_ask(broken))
    r = V.chat_check("x", schemas(), dict(V.DEFAULTS))
    assert not r["ok"] and any("repetitive" in p for p in r["problems"]) and r["lost"]


def test_sleep_lets_go_of_her_server_once_and_never_while_she_is_up(tmp_path, monkeypatch):
    monkeypatch.setenv("ASTRA_VOICE_LORA_DIR", str(tmp_path))
    monkeypatch.setattr(V, "load_measure", lambda: object())
    monkeypatch.setattr(V.time, "sleep", lambda s: None)
    calls = []
    monkeypatch.setattr(V, "release_her_server", lambda log: calls.append(1) or "stopped")
    pre = {"ok": False, "app_py": [], "llama_servers": [123]}
    monkeypatch.setattr(V, "precheck", lambda M, o, b: dict(pre))
    assert V.sleep_run(7200, dict(V.DEFAULTS), lambda m: None) == 0
    st = json.loads((tmp_path / "state.json").read_text())
    assert calls == [1] and st["runs"][-1]["result"] == "not started (pre-check)"
    calls.clear()
    pre.update(app_py=[456])
    V.sleep_run(7200, dict(V.DEFAULTS), lambda m: None)
    assert calls == []
