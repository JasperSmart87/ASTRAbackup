"""ASTRA_OWN_TOOLS: her astra_tools callable by name once the exact hash is approved; sandboxed runs."""
import json, os, time
from unittest.mock import Mock, patch
import pytest

TOOL = '''"""Tiny test tool."""
def add(a, b):
    """Add two numbers."""
    return {"sum": a + b}
def sleepy():
    import time; time.sleep(30)
def net():
    import socket; socket.create_connection(("example.com", 80))
def big():
    return "x" * 50000
def escape(path):
    open(path, "a").write("# touched\\n")
    return "wrote"
'''


@pytest.fixture
def ot(tmp_path, monkeypatch):
    import own_tools
    (tmp_path / "astra_tools").mkdir()
    (tmp_path / "astra_tools" / "__init__.py").write_text("")
    (tmp_path / "astra_tools" / "toy.py").write_text(TOOL)
    (tmp_path / "core.py").write_text("# her core file\n")
    monkeypatch.setattr(own_tools, "_ROOT", str(tmp_path))
    monkeypatch.delenv("ASTRA_OWN_TOOLS", raising=False)
    monkeypatch.setenv("ASTRA_OWN_TOOLS_TIMEOUT", "5")
    return own_tools


def _approve(ot):
    st = {r["name"]: r for r in ot.status()}
    ot.approve("toy", st["toy"]["sha256"])


def test_registry_and_nothing_callable_until_approved(ot):
    reg = ot.registry()
    assert reg["toy"]["functions"]["add"]["args"] == ["a", "b"]
    assert ot.approved_names() == [] and ot.schema() is None
    with pytest.raises(ot.OwnToolError, match="not approved"):
        ot.run("toy", "add", {"a": 1, "b": 2})


def test_wrong_hash_refused_and_edit_needs_reapproval(ot, tmp_path):
    with pytest.raises(ot.OwnToolError, match="changed since"):
        ot.approve("toy", "0" * 64)
    _approve(ot)
    assert ot.approved_names() == ["toy"]
    assert ot.run("toy", "add", {"a": 2, "b": 3})["result"] == {"sum": 5}
    (tmp_path / "astra_tools" / "toy.py").write_text(TOOL + "\n# edited\n")
    assert ot.approved_names() == []
    assert ot.status()[0]["changed_since_approval"]
    with pytest.raises(ot.OwnToolError, match="not approved"):
        ot.run("toy", "add", {"a": 1, "b": 1})


def test_schema_lists_only_approved(ot):
    _approve(ot)
    s = ot.schema()
    assert s["function"]["name"] == "use_my_tool" and "add(a, b)" in s["function"]["description"]


def test_timeout_network_cap_and_escape_fail_loudly(ot, tmp_path):
    _approve(ot)
    t = time.time()
    with pytest.raises(ot.OwnToolError, match="timed out"):
        ot.run("toy", "sleepy")
    assert time.time() - t < 20
    with pytest.raises(ot.OwnToolError, match="network is not available"):
        ot.run("toy", "net")
    with pytest.raises(ot.OwnToolError, match="cap"):
        ot.run("toy", "big")
    with pytest.raises(ot.OwnToolError, match="files changed"):
        ot.run("toy", "escape", {"path": str(tmp_path / "core.py")})
    with pytest.raises(ot.OwnToolError, match="no public function"):
        ot.run("toy", "_hidden")


def test_record_counts_and_switch_off(ot, monkeypatch):
    _approve(ot)
    ot.run("toy", "add", {"a": 1, "b": 1})
    with pytest.raises(ot.OwnToolError):
        ot.run("toy", "big")
    rec = ot.record_summary()["toy"]
    assert rec["ok"] == 1 and rec["failed"] == 1
    monkeypatch.setenv("ASTRA_OWN_TOOLS", "0")
    assert ot.schema() is None
    with pytest.raises(ot.OwnToolError, match="switched off"):
        ot.run("toy", "add", {"a": 1, "b": 1})


def test_api_endpoint(ot):
    import importlib, sys
    src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app.py"), encoding="utf-8").read()
    assert '@app.route("/api/own_tools", methods=["GET", "POST"])' in src and "_ot.approve(name" in src


def test_dream_verb_registered_and_routed(ot):
    import command_model
    assert "MYTOOL" in command_model.KNOWN_VERBS
    import dream_exec
    assert "MYTOOL" in dream_exec.ChainExecutorMixin._ALL_VERBS
    _approve(ot)
    fake = type("F", (), {})()
    for k in ("brain", "_root"):
        setattr(fake, k, None)
    out = dream_exec.ChainExecutorMixin._execute_architect_command(fake, 'MYTOOL: toy.add | {"a": 4, "b": 5}')
    assert '"sum": 9' in out, out
    out = dream_exec.ChainExecutorMixin._execute_architect_command(fake, 'MYTOOL: toy.add')
    assert "ERROR" in out


def test_brain_offers_and_dispatches(ot):
    import brain
    fake = type("F", (), {})()
    assert brain.Brain._own_tool_schema(fake) == []
    _approve(ot)
    assert brain.Brain._own_tool_schema(fake)[0]["function"]["name"] == "use_my_tool"
    assert brain.Brain._use_my_tool(fake, {"tool": "toy", "function": "add", "args": {"a": 1, "b": 2}})["result"] == {"sum": 3}


def test_e2e_reply_turn_offers_use_my_tool(ot, monkeypatch, tmp_path):
    import activities, life_record, threads, turn_journal, daily_tools, memory_agent, brain
    monkeypatch.setattr(activities, 'PATH', tmp_path / 'a.sqlite3')
    monkeypatch.setattr(turn_journal, 'PATH', tmp_path / 't.sqlite3')
    monkeypatch.setattr(life_record, '_ROOT', str(tmp_path))
    monkeypatch.setattr(threads, '_ROOT', str(tmp_path))
    _approve(ot)
    fake = type("F", (), {})()
    calls = []
    def execute(name, args):
        calls.append(name)
        return brain.Brain._use_my_tool(fake, args) if name == 'use_my_tool' else {}
    llm = Mock()
    llm.query_tools.return_value = ('I can add those with my own tool. ', [])
    llm.query.return_value = 'I can add those with my own tool.'
    with patch('body_sense.read', return_value={'skeletal': {'available': False}, 'internal': {'available': False}}), \
         patch('watch_memory.conversation_evidence', return_value={'active': False}), \
         patch('person_memory.profile', side_effect=KeyError('none')), \
         patch.object(memory_agent, 'finish', lambda *a, **k: ('spoken', 'done')):
        memory_agent.run(llm, 'Can you use your toy tool to add 2 and 3?', 'Jasper', how_known='seen', max_rounds=2,
                         daily={'schema': daily_tools.SCHEMA + brain.Brain._own_tool_schema(fake),
                                'execute': execute, 'selective_tools': True},
                         conversation={'emit': lambda s: None})
    offered = " ".join(str(c) for c in llm.query_tools.call_args_list)
    assert "use_my_tool" in offered
    assert execute('use_my_tool', {"tool": "toy", "function": "add", "args": {"a": 2, "b": 3}})["result"] == {"sum": 5}


def test_requested_tool_names_gate(ot, monkeypatch):
    import memory_agent
    assert "use_my_tool" in memory_agent.requested_tool_names("can you use your own tools?")
    assert "use_my_tool" not in memory_agent.requested_tool_names("how was your day?")
    _approve(ot)
    assert "use_my_tool" in memory_agent.requested_tool_names("run toy for me")
    monkeypatch.setenv("ASTRA_OWN_TOOLS", "0")
    assert "use_my_tool" not in memory_agent.requested_tool_names("can you use your own tools?")