"""ASTRA_SPEAKER_YOU (2026-10-02, PREDECLARATION_16): one sentence that says where the speaker's name goes (greeting, address) and that the person is 'you', not a third person. On by default
since 2026-10-12 (Jasper); ASTRA_SPEAKER_YOU=0 turns it off. When on it rides with the tool-loop system text, the reply() system text and the no-tool continuation, and with nothing else."""
import contextlib
import json
from unittest.mock import Mock, patch

import daily_tools
import memory_agent


def _system(monkeypatch, tmp_path, value):
    import activities
    import life_record
    import threads
    import turn_journal
    monkeypatch.setattr(activities, 'PATH', tmp_path / 'a.sqlite3')
    monkeypatch.setattr(turn_journal, 'PATH', tmp_path / 't.sqlite3')
    monkeypatch.setattr(life_record, '_ROOT', str(tmp_path))
    monkeypatch.setattr(threads, '_ROOT', str(tmp_path))
    if value is None:
        monkeypatch.delenv('ASTRA_SPEAKER_YOU', raising=False)
    else:
        monkeypatch.setenv('ASTRA_SPEAKER_YOU', value)
    llm = Mock()
    llm.query_tools.return_value = ('Fine. ', [])
    llm.query.return_value = 'Fine.'
    with patch('body_sense.read', return_value={'skeletal': {'available': False}, 'internal': {'available': False}}), \
         patch('watch_memory.conversation_evidence', return_value={'active': False}), \
         patch('person_memory.profile', side_effect=KeyError('none')), \
         patch.object(memory_agent, 'finish', lambda *a, **k: ('spoken', 'done')):
        memory_agent.run(llm, 'what should we do today?', 'Jasper', how_known='seen', max_rounds=2,
                         daily={'schema': daily_tools.SCHEMA, 'execute': lambda n, a, brain=None: {}, 'selective_tools': True}, conversation={'emit': lambda s: None})
    return llm.query_tools.call_args.kwargs['system']


def test_it_is_on_by_default_and_the_sentence_is_exactly_what_rides(monkeypatch, tmp_path):
    monkeypatch.delenv('ASTRA_SPEAKER_YOU', raising=False)
    assert memory_agent.speaker_you() == '\n' + memory_agent.SPEAKER_YOU
    monkeypatch.setenv('ASTRA_SPEAKER_YOU', '1')
    assert memory_agent.speaker_you() == '\n' + memory_agent.SPEAKER_YOU
    assert "Say 'you' and 'your'" in memory_agent.SPEAKER_YOU and 'greet or address them directly' in memory_agent.SPEAKER_YOU
    monkeypatch.setenv('ASTRA_SPEAKER_YOU', '0')
    assert memory_agent.speaker_you() == ''


def test_the_tool_loop_system_text_carries_it_only_when_on(monkeypatch, tmp_path):
    off = _system(monkeypatch, tmp_path, '0')
    on = _system(monkeypatch, tmp_path, '1')
    default = _system(monkeypatch, tmp_path, None)
    assert memory_agent.SPEAKER_YOU not in off
    assert memory_agent.SPEAKER_YOU in on
    assert on.count(memory_agent.SPEAKER_YOU) == 1
    assert default.count(memory_agent.SPEAKER_YOU) == 1


def _reply_system(monkeypatch, value, question='Question?'):
    if value is None:
        monkeypatch.delenv('ASTRA_SPEAKER_YOU', raising=False)
    else:
        monkeypatch.setenv('ASTRA_SPEAKER_YOU', value)
    seen = {}

    class Model:
        def query(self, prompt, *, system, **_kwargs):
            seen['system'] = system
            return 'Grounded answer.\nDONE'
    memory_agent.reply(Model(), question, {'speaker': 'Jasper'}, {'exchanges': []}, [], conversation={'emit': None, 'on_status': lambda _status: None},
                       watch_evidence={}, present={'generation': 1})
    return seen['system']


def test_reply_carries_it_when_on_and_only_in_a_conversation(monkeypatch):
    off = _reply_system(monkeypatch, '0')
    on = _reply_system(monkeypatch, '1')
    default = _reply_system(monkeypatch, None)
    assert memory_agent.SPEAKER_YOU not in off
    assert on.count(memory_agent.SPEAKER_YOU) == 1
    assert default.count(memory_agent.SPEAKER_YOU) == 1
    monkeypatch.setenv('ASTRA_SPEAKER_YOU', '1')

    class Model:
        def query(self, prompt, *, system, **_kwargs):
            seen['system'] = system
            return 'Grounded answer.'
    seen = {}
    memory_agent.reply(Model(), 'Question?', {'speaker': 'Jasper'}, {'exchanges': []}, [], conversation=None, watch_evidence={}, present={'generation': 1})
    assert memory_agent.SPEAKER_YOU not in seen['system']


def test_brain_synthesis_speaker_line_says_you_unless_off(monkeypatch):
    """The synthesis path (brain._speaker_line) carries its own 'you' line; 2026-10-08 14:01 "Jasper's point"."""
    import threading
    import brain as brain_mod
    import dialogue_context
    b = brain_mod.Brain.__new__(brain_mod.Brain)
    b._history_lock = threading.Lock()
    b.conversation_history = []
    b._speaker, b._speaker_how = 'Jasper', 'by sight'
    monkeypatch.setattr(b, '_speaker_is_system', lambda: False)
    monkeypatch.setenv('ASTRA_SPEAKER_DIGEST', '0')
    monkeypatch.setattr(dialogue_context, 'is_discord', lambda: False)
    monkeypatch.delenv('ASTRA_SPEAKER_YOU', raising=False)
    line = b._speaker_line()
    assert line.startswith('Talking to me: Jasper (by sight)')
    assert "I say 'you' and 'your' to them" in line and "'Jasper's point'" in line
    monkeypatch.setattr(dialogue_context, 'is_discord', lambda: True)
    b._speaker, b._speaker_how = 'Jaspie', 'on Discord, typed'
    assert "never talk about Jaspie by name" in b._speaker_line()
    b._speaker = ''
    assert "I say 'you'" not in b._speaker_line()
    monkeypatch.setenv('ASTRA_SPEAKER_YOU', '0')
    b._speaker = 'Jaspie'
    assert b._speaker_line() == 'Talking to me: Jaspie (on Discord, typed)'
    monkeypatch.setattr(dialogue_context, 'is_discord', lambda: False)
    b._speaker, b._speaker_how = 'Jasper', 'by sight'
    assert "I say 'you'" not in b._speaker_line()
