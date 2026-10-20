"""Voice-addressing batch 2026-10-13 (app side): ASTRA_VOICE_VOICE_UNCERTAINTY, isolated reply test."""
from unittest.mock import Mock, patch

import voice_lean


def _reply(monkeypatch, tmp_path, vt):
    import activities, life_record, threads, turn_journal, daily_tools, memory_agent
    monkeypatch.setattr(activities, 'PATH', tmp_path / 'a.sqlite3')
    monkeypatch.setattr(turn_journal, 'PATH', tmp_path / 't.sqlite3')
    monkeypatch.setattr(life_record, '_ROOT', str(tmp_path))
    monkeypatch.setattr(threads, '_ROOT', str(tmp_path))
    llm = Mock()
    llm.query_tools.return_value = ('I am not sure, honestly. What made you ask? ', [])
    llm.query.return_value = 'I am not sure, honestly. What made you ask?'
    with voice_lean.use(vt), \
         patch('body_sense.read', return_value={'skeletal': {'available': False}, 'internal': {'available': False}}), \
         patch('watch_memory.conversation_evidence', return_value={"active": False}), \
         patch('person_memory.profile', side_effect=KeyError('none')), \
         patch.object(memory_agent, 'finish', lambda *a, **k: ('spoken', 'done')):
        out, _ = memory_agent.run(llm, "Do you know who you're talking to?", 'Morgan', how_known='discord voice', max_rounds=2,
                                  daily={'schema': daily_tools.SCHEMA, 'execute': lambda n, a, brain=None: {}, 'selective_tools': True},
                                  conversation={'emit': lambda s: None})
    return out, " ".join([c.kwargs.get('system', '') for c in llm.query.call_args_list] +
                         [c.kwargs.get('system', '') for c in llm.query_tools.call_args_list])


VT = {"lean": True, "call_lines": [{"who": "him", "name": "Morgan", "text": "Do you know who you're talking to?"}],
      "own": "On my mind lately: colour.", "avoid": "", "previous": []}


def test_uncertainty_line_reaches_voice_reply(monkeypatch, tmp_path):
    monkeypatch.delenv("ASTRA_VOICE_VOICE_UNCERTAINTY", raising=False)
    out, sysx = _reply(monkeypatch, tmp_path, dict(VT))
    assert out
    assert "SPEAKING HONESTLY" in sysx and "ask it back" in sysx and "never instead of giving my own view" in sysx
    assert "feel free to add my own thoughts" in sysx  # her own insight invitation is kept
    assert "Voice call evidence" in sysx and "Do you know who" in sysx  # primary generation now sees the call


def test_uncertainty_off_is_old_prompt(monkeypatch, tmp_path):
    monkeypatch.setenv("ASTRA_VOICE_VOICE_UNCERTAINTY", "0")
    _, sysx = _reply(monkeypatch, tmp_path, dict(VT))
    assert "SPEAKING HONESTLY" not in sysx and "feel free to add my own thoughts" in sysx


def test_not_on_non_voice_turns(monkeypatch, tmp_path):
    monkeypatch.delenv("ASTRA_VOICE_VOICE_UNCERTAINTY", raising=False)
    assert voice_lean.current() is None
    assert voice_lean.uncertainty_line().startswith("\nSPEAKING HONESTLY")

def test_lean_off_and_uncertainty_off_add_nothing_to_primary(monkeypatch, tmp_path):
    monkeypatch.setenv("ASTRA_VOICE_VOICE_UNCERTAINTY", "0")
    vt = dict(VT, lean=False)
    _, sysx = _reply(monkeypatch, tmp_path, vt)
    assert "Voice call evidence" not in sysx and "SPEAKING HONESTLY" not in sysx and "VOICE CALL:" not in sysx