"""ASTRA_SLOT_PIN (Wren, 27 Oct 2026): off adds nothing; on pins every one of her calls to slot 0."""
import ast
import os
import sys
import types

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import slot_pin  # noqa: E402
import model_server  # noqa: E402

OWN = model_server.base_url()


class _Resp:
    def __init__(self):
        msg = types.SimpleNamespace(content="hello there.", tool_calls=None, reasoning_content=None)
        self.choices = [types.SimpleNamespace(message=msg, finish_reason="stop", delta=None)]
        self.usage = None


class _Fake:
    def __init__(self, base_url=OWN + "/"):
        self.base_url = base_url
        self.api_key = "x"
        self.calls = []
        self.chat = types.SimpleNamespace(completions=types.SimpleNamespace(create=self._create))

    def _create(self, **kw):
        self.calls.append(kw)
        if kw.get("stream"):
            ev = types.SimpleNamespace(choices=[types.SimpleNamespace(delta=types.SimpleNamespace(content="hi."))])
            return iter([ev])
        return _Resp()


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("ASTRA_OWN_MODEL_SERVER", "1")
    monkeypatch.delenv("ASTRA_SLOT_PIN", raising=False)
    return monkeypatch


def _client(fake):
    import llm
    c = llm.LLMClient.__new__(llm.LLMClient)
    c.cfg = llm.CONFIG
    c._client = fake
    c._online = True
    c._cache = {}
    c._cache_size = 10
    return c


@pytest.mark.parametrize("val", [None, "0", "true", "yes", " 1x"])
def test_only_1_enables(env, val):
    if val is not None:
        env.setenv("ASTRA_SLOT_PIN", val)
    assert slot_pin.on() is False
    assert slot_pin.her_body(None, OWN) is None
    d = {"enable_thinking": False}
    assert slot_pin.her_body(d, OWN) is d
    assert slot_pin.her_kw(OWN) == {}


def test_on_pins_own_server_only(env):
    env.setenv("ASTRA_SLOT_PIN", "1")
    assert slot_pin.her_body({"enable_thinking": False}, OWN) == {"enable_thinking": False, "id_slot": 0}
    assert slot_pin.her_kw(OWN + "/") == {"extra_body": {"id_slot": 0}}
    assert slot_pin.her_kw("http://localhost:1234/v1") == {}        # LM Studio: never pinned
    env.setenv("ASTRA_OWN_MODEL_SERVER", "0")
    assert slot_pin.her_kw(OWN) == {}


def test_command_off_is_single_slot(env):
    cmd = model_server.command()
    i = cmd.index("--parallel")
    assert cmd[i + 1] == "1" and "--kv-unified" not in cmd and "--kv-unified-per-slot" not in cmd
    assert cmd[cmd.index("-c") + 1] == str(model_server.ctx())


def test_command_on(env):
    env.setenv("ASTRA_SLOT_PIN", "1")
    cmd = model_server.command()
    j = cmd.index("-c")
    assert cmd[j:j + 7] == ["-c", str(model_server.ctx() + 1024), "--parallel", "2", "--kv-unified",
                            "--kv-unified-per-slot", str(model_server.ctx())]
    assert cmd.count("-c") == 1 and cmd.count("--parallel") == 1
    env.setenv("ASTRA_OWN_MODEL_CTX", "8192")
    cmd = model_server.command()
    j = cmd.index("-c")
    assert cmd[j + 1] == "9216" and cmd[cmd.index("--kv-unified-per-slot") + 1] == "8192"


def test_command_on_keeps_voice_lora(env):
    env.setenv("ASTRA_SLOT_PIN", "1")
    env.setenv("ASTRA_VOICE_LORA_LIVE", "1")
    env.setattr(model_server, "use_8b", lambda: True)
    fake = types.ModuleType("tools.voice_tool_lora_attach")
    fake.server_args = lambda g, log: ["--lora", "C:/x/adapter.gguf"]
    env.setitem(sys.modules, "tools.voice_tool_lora_attach", fake)
    import tools
    env.setattr(tools, "voice_tool_lora_attach", fake, raising=False)
    cmd = model_server.command()
    assert cmd[-2:] == ["--lora", "C:/x/adapter.gguf"]
    assert "--kv-unified-per-slot" in cmd and "-ctk" in cmd


def test_every_create_site_is_pinned():
    """AST: every chat.completions.create in llm.py passes the pin (as **_slot_kw or extra_body=_slot_body)."""
    src = open(os.path.join(ROOT, "llm.py"), encoding="utf-8").read()
    n = 0
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "create":
            if "completions" not in ast.unparse(node.func):
                continue
            n += 1
            kws = {k.arg: k.value for k in node.keywords}
            star = [ast.unparse(k.value) for k in node.keywords if k.arg is None]
            ok = any(s.startswith("_slot_kw(") for s in star) or (
                "extra_body" in kws and ast.unparse(kws["extra_body"]).startswith("_slot_body("))
            assert ok, ast.unparse(node)[:160]
    assert n == 13   # + llm._create_cancellable (ASTRA_VOICE_CANCEL_INFLIGHT, 3 Dec 2026)


@pytest.mark.parametrize("on", [False, True])
def test_runtime_sites(env, on):
    if on:
        env.setenv("ASTRA_SLOT_PIN", "1")
    fake = _Fake()
    c = _client(fake)
    assert c.probe(timeout_s=1.0) is True
    c._create_on(fake, {"model": "m", "messages": [], "max_tokens": 1})
    c._stream_chat([{"role": "user", "content": "x"}], 0.1, 8, lambda d: None, model="m")
    for kw in fake.calls:
        eb = kw.get("extra_body")
        if on:
            assert eb is not None and eb.get("id_slot") == 0, kw
        else:
            assert eb is None or "id_slot" not in eb, kw
    # enable_thinking kept exactly where it was
    assert fake.calls[1]["extra_body"].get("enable_thinking") is False
    assert fake.calls[2]["extra_body"].get("enable_thinking") is False
    assert "extra_body" not in fake.calls[0] or on


def test_not_pinned_for_other_urls(env):
    env.setenv("ASTRA_SLOT_PIN", "1")
    fake = _Fake("http://localhost:1234/v1/")
    c = _client(fake)
    c.probe(timeout_s=1.0)
    c._create_on(fake, {"model": "m", "messages": []})
    assert "extra_body" not in fake.calls[0]
    assert fake.calls[1]["extra_body"] == {"enable_thinking": False}


def test_brush_vision_body(env):
    from astra_tools import brush
    env.setattr(brush, "LLM_URL", OWN)
    d = {"model": "m"}
    assert brush._slot_pinned(d) is d
    env.setenv("ASTRA_SLOT_PIN", "1")
    assert brush._slot_pinned(d) == {"model": "m", "id_slot": 0}
    env.setattr(brush, "LLM_URL", "http://localhost:1234/v1")
    assert brush._slot_pinned(d) is d
