"""Voice batch 2026-10-13: coalesce, lean prompt, no-repeat, low-confidence confirm, bridge log."""
import asyncio, io, logging, sys, types
from collections import Counter
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

ROOT = Path(__file__).resolve().parents[1]
import voice_lean


# ---------------------------------------------------------------- voice_lean
def test_clean_lines():
    assert voice_lean.clean_lines(None) is None
    ok = voice_lean.clean_lines([{"who": "him", "name": "Jaspie", "text": " hi  there "}])
    assert ok == [{"who": "him", "name": "Jaspie", "text": "hi there"}]
    for bad in ([{"who": "x", "name": "a", "text": "b"}], [{"who": "him", "name": "a", "text": "b" * 401}],
                [{"who": "him", "name": "a", "text": "b"}] * 7, "nope"):
        with pytest.raises(ValueError):
            voice_lean.clean_lines(bad)


def test_near_repeat_only_near_verbatim(monkeypatch):
    monkeypatch.delenv("ASTRA_VOICE_NO_REPEAT_RATIO", raising=False)
    a = "Jaspie's voice cuts through Discord's static like a tuning fork settling into resonance, though I'm not thinking much right now."
    assert voice_lean.near_repeat(a, ["something else", a]) == a
    assert voice_lean.near_repeat(a.replace("much", "a lot"), [a]) == a
    # Same topic, built on, is never blocked.
    same_topic = "Thinking about resonance again: I keep coming back to how a tuning fork only sings when struck."
    assert voice_lean.near_repeat(same_topic, [a]) == ""
    assert voice_lean.near_repeat("", [a]) == ""


def test_remember_keeps_last_three():
    for i in range(5):
        voice_lean.remember("s-test", "reply %d" % i)
    assert voice_lean.recent("s-test") == ["reply 2", "reply 3", "reply 4"]


def test_own_side_bounded_and_meaningful(monkeypatch):
    monkeypatch.setattr("self_state.mental", lambda: {"latest_preoccupation": "why colour has temperature",
                                                       "newest_open_question": "Can a painting be finished?"})
    monkeypatch.setattr("activities.listing", lambda participant='': [{"state": "active", "title": "Blue study"}])
    monkeypatch.setattr("record.for_chat", lambda: "BOOKS " + "x" * 2000)
    s = voice_lean.own_side()
    assert "colour has temperature" in s and "Blue study" in s and "From my books, briefly: BOOKS" in s
    assert len(s) <= voice_lean.OWN_MAX
    assert s.count("x") <= voice_lean.BOOKS_SLICE


def test_payload_switch(monkeypatch):
    monkeypatch.setattr(voice_lean, "own_side", lambda: "MINE")
    monkeypatch.delenv("ASTRA_VOICE_LEAN_PROMPT", raising=False)
    assert voice_lean.payload([])["lean"] is True and voice_lean.payload([])["own"] == "MINE"
    monkeypatch.setenv("ASTRA_VOICE_LEAN_PROMPT", "0")
    p = voice_lean.payload([])
    assert p["lean"] is False and p["own"] == ""
    with voice_lean.use(p):
        assert not voice_lean.lean_active()


# ------------------------------------------------- memory_agent end to end
def _reply(monkeypatch, tmp_path, text, record_evidence=None):
    import activities, life_record, threads, turn_journal, daily_tools, memory_agent
    monkeypatch.setattr(activities, 'PATH', tmp_path / 'a.sqlite3')
    monkeypatch.setattr(turn_journal, 'PATH', tmp_path / 't.sqlite3')
    monkeypatch.setattr(life_record, '_ROOT', str(tmp_path))
    monkeypatch.setattr(threads, '_ROOT', str(tmp_path))
    llm = Mock()
    llm.query_tools.return_value = ('I think I am something new. ', [])
    llm.query.return_value = 'I think I am something new.'
    with patch('body_sense.read', return_value={'skeletal': {'available': False}, 'internal': {'available': False}}), \
         patch('watch_memory.conversation_evidence', return_value={"active": False}), \
         patch('person_memory.profile', side_effect=KeyError('none')), \
         patch.object(memory_agent, 'finish', lambda *a, **k: ('spoken', 'done')):
        out, _ = memory_agent.run(llm, text, 'Jaspie', how_known='discord voice', max_rounds=2,
                                  daily={'schema': daily_tools.SCHEMA, 'execute': lambda n, a, brain=None: {}, 'selective_tools': True},
                                  conversation={'emit': lambda s: None}, record_evidence=record_evidence)
    systems = [c.kwargs.get('system', '') for c in llm.query.call_args_list] + \
              [str(c) for c in llm.query.call_args_list] + [c.kwargs.get('system', '') for c in llm.query_tools.call_args_list]
    return out, " ".join(systems)


LINES = [{"who": "her", "name": "Astra", "text": "Hello Jaspie."},
         {"who": "him", "name": "Jaspie", "text": "CALL-MARKER Are you sentient?"}]


def test_e2e_lean_voice_reply(monkeypatch, tmp_path):
    vt = {"lean": True, "call_lines": LINES, "own": "OWN-MARKER on my mind: colour", "avoid": ""}
    with voice_lean.use(vt):
        out, sysx = _reply(monkeypatch, tmp_path, "Are you sentient?", None)
    assert out
    assert "CALL-MARKER" in sysx and "OWN-MARKER" in sysx
    assert "feel free to add my own thoughts" in sysx
    assert sysx.index('"voice_call"') < sysx.index('"current_speaker"')
    assert "BOOKS-MARKER" not in sysx


def test_e2e_near_verbatim_regenerated_once(monkeypatch, tmp_path):
    first = "Jaspie's voice cuts through Discord's static like a tuning fork settling into resonance."
    vt = {"lean": True, "call_lines": LINES, "own": "", "avoid": "", "previous": [first]}
    import activities, life_record, threads, turn_journal, daily_tools, memory_agent
    monkeypatch.setattr(activities, 'PATH', tmp_path / 'a.sqlite3')
    monkeypatch.setattr(turn_journal, 'PATH', tmp_path / 't.sqlite3')
    monkeypatch.setattr(life_record, '_ROOT', str(tmp_path))
    monkeypatch.setattr(threads, '_ROOT', str(tmp_path))
    llm = Mock()
    llm.query_tools.return_value = (first, [])
    llm.query.side_effect = [first] + ["I honestly don't know if I'm sentient; I notice things and care, which feels like something."] * 3
    seen = {}
    def fin(provider, user_text, system, raw, **k):
        seen['raw'] = raw
        return raw, 'done'
    with voice_lean.use(vt), \
         patch('body_sense.read', return_value={'skeletal': {'available': False}, 'internal': {'available': False}}), \
         patch('watch_memory.conversation_evidence', return_value={"active": False}), \
         patch('person_memory.profile', side_effect=KeyError('none')), \
         patch.object(memory_agent, 'finish', fin):
        memory_agent.run(llm, "Are you sentient?", 'Jaspie', how_known='discord voice', max_rounds=2,
                         daily={'schema': daily_tools.SCHEMA, 'execute': lambda n, a, brain=None: {}, 'selective_tools': True},
                         conversation={'emit': lambda s: None})
    regen = [c for c in llm.query.call_args_list if "NO VERBATIM REPEAT" in c.kwargs.get('system', '')]
    assert len(regen) == 1 and "build on it" in regen[0].kwargs['system']
    if 'raw' in seen:
        assert "static" not in seen['raw']


def test_same_topic_is_not_regenerated():
    old = "I keep thinking about resonance and tuning forks."
    assert voice_lean.near_repeat("Resonance again: a fork only sings when struck, and I think minds are similar.", [old]) == ""


def test_e2e_lean_off_is_old_prompt(monkeypatch, tmp_path):
    ev = {"books": "BOOKS-MARKER 3 paintings", "body_state": "BODY-MARKER lying down"}
    with voice_lean.use({"lean": False, "call_lines": LINES, "own": "", "avoid": ""}):
        _, sysx = _reply(monkeypatch, tmp_path, "Are you sentient?", ev)
    assert "BOOKS-MARKER" in sysx and "BODY-MARKER" in sysx
    assert "voice_call" not in sysx and "VOICE CALL:" not in sysx and "NO VERBATIM" not in sysx


def test_brain_skips_full_reread_only_on_lean_voice_turn():
    import brain
    assert brain._voice_lean_now() is False
    with voice_lean.use({"lean": True}):
        assert brain._voice_lean_now() is True
    with voice_lean.use({"lean": False}):
        assert brain._voice_lean_now() is False
    s = io.open(ROOT / "brain.py", encoding="utf-8").read()
    assert "record_evidence=self._record_evidence_for_chat(locals().get('_body')) if not _voice_lean_now() else None" in s


# ---------------------------------------------------------------- API no-repeat
from Test.test_discord_voice_api import voice, post  # noqa: E402,F401


def test_api_passes_last_spoken_replies(voice, monkeypatch):
    monkeypatch.setattr(voice_lean, "own_side", lambda: "")
    import Test.test_discord_voice_api as tv
    client, body, headers, calls, *_ = voice
    assert post(voice).json["status"] == "answered"
    r = post(voice, turn_id="call:2", text="Astra, again.")
    assert r.json["status"] == "answered" and len(calls) == 2  # one think per turn, never a second journal write
    assert voice_lean.recent(body["session_id"]) == ["I can hear you.", "I can hear you."]


def test_api_no_repeat_off_remembers_nothing(voice, monkeypatch):
    monkeypatch.setenv("ASTRA_VOICE_NO_REPEAT", "0")
    post(voice)
    post(voice, turn_id="call:2", text="Astra, again.")
    assert len(voice[3]) == 2 and voice_lean.recent(voice[1]["session_id"]) == []


def test_api_rejects_malformed_recent_call(voice):
    assert post(voice, recent_call=[{"who": "x"}]).status_code == 400
    assert post(voice, turn_id="call:3", recent_call=[{"who": "him", "name": "J", "text": "hi"}]).json["status"] == "answered"
