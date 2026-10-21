"""chatfixes 2026-10-13: intro names, strict Watch refusal, books/body evidence on the memory-agent path."""
import io, re, logging
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _src(name):
    return io.open(ROOT / name, encoding="utf-8").read()


def _intro_fn(multiword):
    """Run the exact _intro block from app.chat() on a message (no Flask, no app import)."""
    s = _src("app.py")
    i = s.index("        if os.environ.get(\"ASTRA_INTRO_MULTIWORD\"")
    j = s.index("    _named_kind = _nkind", i)
    import textwrap
    body = textwrap.dedent(s[i:j])
    code = "def f(user_message):\n    _named=''\n    _how_named=''\n" + textwrap.indent(body, "    ") + "\n    return _named, _how_named\n"
    import os as _os
    env = {"re": re, "os": _os, "log": logging.getLogger("t")}
    exec(code, env)
    return env["f"]


@pytest.mark.parametrize("msg,want", [
    ("Hey Astra, I'm Astra Keeper. I help Jasper look after your code.", "Astra Keeper"),
    ("Hi Astra. I'm Liam, Jasper's friend.", "Liam"),
    ("I'm Liam Jasper's friend", "Liam"),
    ("my name is Mary Ann Smith", "Mary Ann Smith"),
    ("I'm tired", ""),
    ("I'm Astra", ""),
    ("Hey Astra, I'm Sorry Too", ""),
    ("I\u2019m Rowan", "Rowan"),
])
def test_intro_multiword_on(monkeypatch, msg, want):
    monkeypatch.delenv("ASTRA_INTRO_MULTIWORD", raising=False)
    assert _intro_fn(True)(msg)[0] == want


@pytest.mark.parametrize("msg,want", [
    ("Hey Astra, I'm Astra Keeper.", ""),
    ("Hi Astra. I'm Liam, Jasper's friend.", "Liam"),
    ("my name is Mary Ann Smith", "Mary"),
])
def test_intro_switch_off_is_old_behaviour(monkeypatch, msg, want):
    monkeypatch.setenv("ASTRA_INTRO_MULTIWORD", "0")
    assert _intro_fn(False)(msg)[0] == want


def test_intro_logs(monkeypatch, caplog):
    monkeypatch.delenv("ASTRA_INTRO_MULTIWORD", raising=False)
    with caplog.at_level(logging.INFO):
        _intro_fn(True)("I'm Astra Keeper")
    assert "[INTRO]" in caplog.text


def test_watch_strict(monkeypatch):
    import memory_agent as ma
    live = {"active": True, "window_title": "The proof is in the hands - YouTube"}
    monkeypatch.delenv("ASTRA_WATCH_DISCUSSION_STRICT", raising=False)
    assert not ma.watch_discussion_applies("what would you like to talk about?", live)
    assert ma.watch_discussion_applies("what did we talk about in that video?", live)
    assert ma.watch_discussion_applies("what we talked about", {"requested_record": True})
    assert ma.watch_discussion_applies("did you like The proof is in the hands - YouTube", live)
    monkeypatch.setenv("ASTRA_WATCH_DISCUSSION_STRICT", "0")
    assert ma.watch_discussion_applies("what would you like to talk about?", live)


def _reply(monkeypatch, tmp_path, text, live, record_evidence=None):
    import activities, life_record, threads, turn_journal, daily_tools, memory_agent
    monkeypatch.setattr(activities, 'PATH', tmp_path / 'a.sqlite3')
    monkeypatch.setattr(turn_journal, 'PATH', tmp_path / 't.sqlite3')
    monkeypatch.setattr(life_record, '_ROOT', str(tmp_path))
    monkeypatch.setattr(threads, '_ROOT', str(tmp_path))
    llm = Mock()
    llm.query_tools.return_value = ('I would like to talk about primes. ', [])
    llm.query.return_value = 'I would like to talk about primes.'
    with patch('body_sense.read', return_value={'skeletal': {'available': False}, 'internal': {'available': False}}), \
         patch('watch_memory.conversation_evidence', return_value=live), \
         patch('person_memory.profile', side_effect=KeyError('none')), \
         patch.object(memory_agent, 'finish', lambda *a, **k: ('spoken', 'done')):
        out, _ = memory_agent.run(llm, text, 'Astra Keeper', how_known='introduced themselves', max_rounds=2,
                                  daily={'schema': daily_tools.SCHEMA, 'execute': lambda n, a, brain=None: {}, 'selective_tools': True},
                                  conversation={'emit': lambda s: None}, record_evidence=record_evidence)
    systems = [c.kwargs.get('system', '') for c in llm.query.call_args_list] + \
              [str(c) for c in llm.query.call_args_list] + [c.kwargs.get('system', '') for c in llm.query_tools.call_args_list]
    return out, " ".join(systems)


def test_e2e_open_question_is_not_refused(monkeypatch, tmp_path, caplog):
    live = {"active": True, "window_title": "Some video"}
    monkeypatch.delenv("ASTRA_WATCH_DISCUSSION_STRICT", raising=False)
    with caplog.at_level(logging.INFO):
        out, _ = _reply(monkeypatch, tmp_path, "Is there anything you'd like to talk about?", live)
    assert "saved Watch record" not in str(out)


def test_e2e_strict_off_restores_old_refusal_path(monkeypatch, tmp_path):
    import memory_agent
    monkeypatch.setenv("ASTRA_WATCH_DISCUSSION_STRICT", "0")
    monkeypatch.setenv("ASTRA_WATCH_REFUSAL_STRICT", "0")   # 20261020-2000: the later refusal filter (her live switch) pinned off too
    live = {"active": True, "window_title": "Some video"}
    out = memory_agent.reply(Mock(), "what would you like to talk about?", {'name': None}, [], [], None, watch_evidence=live)
    assert "saved Watch record" in str(out)


def test_e2e_books_and_body_reach_reply(monkeypatch, tmp_path, capsys):
    ev = {"books": "BOOKS-MARKER 3 paintings", "body_state": "BODY-MARKER lying down"}
    out, sysx = _reply(monkeypatch, tmp_path, "Have you read any good books lately?", {"active": False}, ev)
    logged = capsys.readouterr().out
    assert "BOOKS-MARKER" in sysx and "BODY-MARKER" in sysx
    assert "[BOOKS]" in logged and "[BODY_STATE]" in logged
    import memory_agent
    assert memory_agent._RECORD_EVIDENCE.get() is None  # reset after the turn


def test_brain_passes_record_evidence_under_switches(monkeypatch):
    import brain
    fake = type("F", (), {})()
    monkeypatch.setattr("record.for_chat", lambda: "B")
    monkeypatch.setattr("self_state.for_prompt", lambda body=None: "S")
    monkeypatch.delenv("ASTRA_BOOK_LOOKUP_RECORD", raising=False)
    monkeypatch.delenv("ASTRA_BODY_STATE_RECORD", raising=False)
    assert brain.Brain._record_evidence_for_chat(fake) == {"books": "B", "body_state": "S"}
    monkeypatch.setenv("ASTRA_BOOK_LOOKUP_RECORD", "0")
    monkeypatch.setenv("ASTRA_BODY_STATE_RECORD", "0")
    assert brain.Brain._record_evidence_for_chat(fake) == {}
    s = _src("brain.py")
    assert "record_evidence=self._record_evidence_for_chat(" in s
