"""ASTRA_WEB_FACTS_NEWPATH (Wren, 21 Oct 2026): my browser-chat facts (his reactions, images he asked for) reach
my ordinary conversation path (memory_agent), and his reactions are filed into his people folder there.
Drives brain.Brain._think up to the memory_agent.run call with everything around it stubbed.
Scratch dirs only (tmp_path), via the web_reactions test fixture."""
import os
import sys
import types

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_web_reactions import env, wr, pf, HEART, LAUGH, JASPER_ID, _jdir, _src  # noqa: F401,E402


class _Stop(Exception):
    pass


@pytest.fixture()
def drive(env, monkeypatch):
    try:
        import brain
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"brain not importable here: {exc}")
    import memory_agent, turn_journal, persona_context_capture, people_graph  # noqa: E401
    import wren_image_button as wib
    for k in ("ASTRA_WEB_FACTS_NEWPATH", "ASTRA_WEB_IMAGE_BUTTON", "ASTRA_REFLEX_MODEL"):
        monkeypatch.delenv(k, raising=False)
    wib._S["pending"].clear()
    seen = {}

    def fake_run(llm, user_text, speaker, **kw):
        seen["conversation"] = dict(kw.get("conversation") or {})
        seen["carry_during_run"] = me._web_facts_carry
        if seen.get("answer", True):
            return "an answer", []
        raise _Stop()

    monkeypatch.setattr(memory_agent, "run", fake_run)
    monkeypatch.setattr(turn_journal, "record", lambda *a, **k: "tid")
    monkeypatch.setattr(turn_journal, "checkpoint", lambda *a, **k: None)
    monkeypatch.setattr(persona_context_capture, "begin", lambda *a, **k: None)
    monkeypatch.setattr(persona_context_capture, "finish_bundle", lambda *a, **k: (None, None))
    monkeypatch.setattr(people_graph, "recall_on", lambda: False)
    monkeypatch.setattr(brain, "_voice_lean_now", lambda: False)
    monkeypatch.setattr(brain, "_voice_turn_active", lambda: False)
    me = object.__new__(brain.Brain)
    me.llm, me.affect = None, None
    monkeypatch.setattr(me, "_maybe_handle_override", lambda t: None, raising=False)
    monkeypatch.setattr(me, "_record_evidence_for_chat", lambda *a: None, raising=False)
    monkeypatch.setattr(me, "_history_snapshot", lambda: [], raising=False)
    monkeypatch.setattr(me, "_own_tool_schema", lambda: [], raising=False)

    def turn(text="hi", speaker="", answer=False):
        seen.clear()
        seen["answer"] = answer
        try:
            brain.Brain._think(me, text, speaker, "", False, None)
        except _Stop:
            pass
        except Exception as exc:  # noqa: BLE001  after run(): the rest of a real turn needs her models
            if "conversation" not in seen:
                raise
            seen["after"] = repr(exc)
        return seen

    return types.SimpleNamespace(brain=brain, me=me, turn=turn, wib=wib, env=env, mp=monkeypatch)


def _his_heart(text="Hello! I'm doing alright."):
    mid = wr.register("astra", text, None)
    assert wr.react_his(mid, HEART)[1] == 200
    return mid


def test_new_path_gets_the_reaction_fact_and_files_it(drive, monkeypatch):
    monkeypatch.setenv("ASTRA_WEB_REACTIONS", "1")
    monkeypatch.setenv("ASTRA_PEOPLE_FOLDERS", "1")
    pf.build_all(pf.load_store())
    calls = []
    real = pf.ingest_reactions
    monkeypatch.setattr(pf, "ingest_reactions", lambda *a, **k: calls.append(1) or real(*a, **k))
    _his_heart()
    s = drive.turn("hey")
    facts = s["conversation"]["browser_facts"]
    assert facts == ('In my browser chat (facts; nothing to answer): Jasper reacted ' + HEART
                     + ' to my message "Hello! I\'m doing alright.".')
    assert calls == [1]                                                  # ingest ran on this path
    assert "doing alright" in (_jdir(drive.env) / "loves.md").read_text(encoding="utf-8")
    assert drive.turn("again")["conversation"]["browser_facts"] == ""    # once each
    assert wr.fresh_line() == ""                                         # the older section gets nothing twice


def test_new_path_gets_the_image_fact(drive, monkeypatch):
    monkeypatch.setenv("ASTRA_WEB_IMAGE_BUTTON", "1")
    drive.wib._S["pending"].append({"who": "Jasper", "prompt": "A perfect night sky", "path": "C:\\x\\j.png"})
    s = drive.turn("hey")
    assert s["conversation"]["browser_facts"] == ('In my browser chat (facts; nothing to answer): Jasper asked for '
                                                  'an image, "A perfect night sky", and it was made: C:\\x\\j.png.')
    assert drive.wib.fresh_line() == ""


def test_both_facts_one_turn(drive, monkeypatch):
    monkeypatch.setenv("ASTRA_WEB_REACTIONS", "1")
    monkeypatch.setenv("ASTRA_WEB_IMAGE_BUTTON", "1")
    _his_heart()
    drive.wib._S["pending"].append({"who": "Jasper", "prompt": "p", "path": "q"})
    lines = drive.turn("hey")["conversation"]["browser_facts"].split("\n")
    assert len(lines) == 2 and "reacted" in lines[0] and "asked for an image" in lines[1]


def test_switch_off_is_the_old_behaviour(drive, monkeypatch):
    monkeypatch.setenv("ASTRA_WEB_FACTS_NEWPATH", "0")
    monkeypatch.setenv("ASTRA_WEB_REACTIONS", "1")
    monkeypatch.setenv("ASTRA_PEOPLE_FOLDERS", "1")
    calls = []
    monkeypatch.setattr(pf, "ingest_reactions", lambda *a, **k: calls.append(1) or 0)
    _his_heart()
    s = drive.turn("hey")
    assert s["conversation"]["browser_facts"] == "" and calls == []
    assert "Jasper reacted" in wr.fresh_line()                           # still waiting for the older section


def test_default_is_on_without_any_env(drive, monkeypatch):
    monkeypatch.delenv("ASTRA_WEB_FACTS_NEWPATH", raising=False)
    assert drive.brain.Brain._web_facts_newpath_on() is True


def test_discord_turn_gets_nothing(drive, monkeypatch):
    monkeypatch.setenv("ASTRA_WEB_REACTIONS", "1")
    _his_heart()
    monkeypatch.setattr(drive.brain._dialogue, "is_discord", lambda: True)
    monkeypatch.setattr(drive.me, "_discord_room_context", "", raising=False)
    s = drive.turn("hey")
    assert s["conversation"]["browser_facts"] == ""
    monkeypatch.setattr(drive.brain._dialogue, "is_discord", lambda: False)
    assert "Jasper reacted" in wr.fresh_line()                           # kept for a browser turn


def test_carry_cleared_when_new_path_answers_and_kept_when_not(drive, monkeypatch):
    monkeypatch.setenv("ASTRA_WEB_REACTIONS", "1")
    _his_heart()
    s = drive.turn("hey", answer=True)
    assert s["carry_during_run"].startswith("In my browser chat")
    assert drive.me._web_facts_carry == ""                               # delivered on the new path


def test_older_section_uses_the_carry_once_source():
    s = _src("brain.py")
    i = s.index("# ASTRA_WEB_FACTS_NEWPATH: taken before the conversation path")
    j = s.index("_wl = self._web_reaction_line()", i)
    block = s[i:j]
    assert 'self._web_facts_carry = ""' in block and "mood_line" in block
    assert s.index("self._web_facts_carry = _web_facts") < s.index("memory_agent.run(self.llm")
    assert "'browser_facts': _web_facts" in s
    k = s.index("        if memory_reply is not None:\n")
    assert 'self._web_facts_carry = ""' in s[k:k + 200]


def test_memory_agent_puts_it_in_front_of_her_source():
    m = _src("memory_agent.py")
    assert "context['browser_chat_facts'] = str(conversation['browser_facts'])[:1200]" in m
    assert "if conversation.get('browser_facts'):" in m
    assert "evidence['browser_chat_facts'] = _browser_facts" in m
    # inside the `if conversation:` block beside people_here (no conversation -> nothing)
    i = m.index("context['people_here'] = _pg_ctx.current()")
    assert 0 < m.index("if conversation.get('browser_facts'):") - i < 200
