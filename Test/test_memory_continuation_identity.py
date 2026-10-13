"""Actual native no-tool continuation, with every storage/service dependency inert."""
from pathlib import Path
from types import SimpleNamespace, ModuleType
import importlib.util
import sys

ROOT = Path(__file__).resolve().parents[1]
IDENTITY = 'CANONICAL GENESIS\nCURRENT CHARTER: fixture-only identity.'


def module(monkeypatch, name, **attributes):
    value = ModuleType(name)
    value.__dict__.update(attributes)
    monkeypatch.setitem(sys.modules, name, value)
    return value


def load(monkeypatch, name, filename):
    spec = importlib.util.spec_from_file_location(name, ROOT / filename)
    value = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, name, value)
    spec.loader.exec_module(value)
    return value


def test_native_continuation_keeps_canonical_identity_and_evidence_once(monkeypatch):
    for key, value in {'ASTRA_DELIBERATION': '0', 'ASTRA_SITUATED': '0',
                       'ASTRA_SAID_FIRST': '0', 'ASTRA_INTERESTS_SPOKEN': '1',
                       'ASTRA_REPLY_STATUS_REPAIR': '0'}.items():
        monkeypatch.setenv(key, value)
    def forbidden(*args, **kwargs):
        raise AssertionError('Fixture attempted storage, body, service or external action')
    logger = SimpleNamespace(info=lambda *args: None, warning=lambda *args: None,
                             debug=lambda *args: None)
    module(monkeypatch, 'log', get_logger=lambda name: logger)
    module(monkeypatch, 'response_timing', record=lambda *args, **kwargs: None,
           measured=lambda name: (lambda fn: fn))
    module(monkeypatch, 'reply_polish', plain=lambda text: text,
           charter_hits=lambda text: [], drop_tail_offer=lambda text, **kwargs: text,
           user_asked_for_options=lambda text: False)
    module(monkeypatch, 'speech_early', novel_tail=lambda old, new: new,
           _false_stop=lambda text: False)
    module(monkeypatch, 'llm', is_stand_in=lambda text: False)
    reply = load(monkeypatch, '_identity_test_reply', 'conversation_reply.py')
    monkeypatch.setitem(sys.modules, 'conversation_reply', reply)
    module(monkeypatch, 'person_memory', LAST_ENCOUNTER=None, profile=forbidden)
    module(monkeypatch, 'people', kind_of=lambda name: 'person')
    module(monkeypatch, 'memory_catalog', capture=forbidden)
    module(monkeypatch, 'project_tools', PROJECT_TOOL_NAMES=set(), wants_projects=lambda text: False)
    module(monkeypatch, 'charter', identity_prompt=lambda: IDENTITY)
    dialogue = {'scope': 'fixture', 'partial': False, 'exchanges': [
        {'said': 'RECORDED HUMAN EVIDENCE', 'astra_replied': 'RECORDED ASTRA REPLY'}]}
    module(monkeypatch, 'recent_dialogue', view=lambda **kwargs: dialogue,
           owner_keys_on=lambda: False, said_first=lambda: None, record_behind_last_reply=lambda: None)
    module(monkeypatch, 'watch_narrative', followup_query=lambda text, *args: text)
    module(monkeypatch, 'watch_memory', context_for_question=lambda text: {'active': False})
    module(monkeypatch, 'body_sense', read=forbidden, compact=forbidden)
    module(monkeypatch, 'grounded_present', enabled=lambda: True,
           build=lambda **kwargs: {'fixture_present': 'FROZEN PRESENT EVIDENCE'},
           render=lambda present: str(present))
    module(monkeypatch, 'brush_journal', artworks_block=forbidden)
    module(monkeypatch, 'brush_state', is_open=lambda: False)
    module(monkeypatch, 'life_record', enabled=lambda: False, wants=lambda *args: False)
    module(monkeypatch, 'barks', pick=lambda *args: None)
    module(monkeypatch, 'interests', spoken=lambda: '', listing=lambda: [])
    module(monkeypatch, 'activity_presence', snapshot=lambda: {})
    module(monkeypatch, 'persona_context_capture', active=lambda: False)
    module(monkeypatch, 'odysseus_evidence', query_tools=lambda model, *args, **kwargs:
           model.query_tools(*args, **kwargs))
    agent = load(monkeypatch, '_identity_test_memory_agent', 'memory_agent.py')
    calls = []
    class Model:
        def query_tools(self, prompt, **kwargs):
            calls.append(('native', kwargs))
            return 'We discussed a shared', []
        def query(self, prompt, **kwargs):
            calls.append(('continuation', kwargs))
            return 'We discussed a shared project.\nDONE'
    text, receipts = agent._run(Model(), 'What did we discuss last time?', '', 2, '', None,
        {'schema': [], 'execute': forbidden}, None,
        {'max_rounds': 1, 'cancelled': lambda: False, 'polish': False}, None)
    assert text == 'We discussed a shared project.' and receipts == []
    assert [kind for kind, _ in calls] == ['native', 'continuation']
    for _, call in calls:
        assert call['system'].startswith(IDENTITY + '\n')
        assert call['system'].count(IDENTITY) == 1
    system = calls[-1][1]['system']
    assert system.count('RECORDED HUMAN EVIDENCE') == 1
    assert system.count('RECORDED ASTRA REPLY') == 1
    assert system.count('FROZEN PRESENT EVIDENCE') == 1
    assert calls[-1][1]['history'][0] == {'role': 'user', 'content': 'What did we discuss last time?'}
