"""ASTRA_SOLO_LEAKED_CALL through memory_agent.run (2 Dec 2026): a solo reply that carries its tool call as text runs that call.
Live case 12:34:40 GMT: 'I will pause this turn for now and rest briefly.[/THINK]rest[ARGS]{"minutes": 30}' ended the turn with no receipt."""
import json
from unittest.mock import Mock

import memory_agent
from test_solo_own_end import isolated, call, _daily   # noqa: F401  (isolated is an autouse fixture)

LEAK = 'I will check a sum first.[/THINK]calculate[ARGS]{"expression": "2*3"}'


def _names(receipts):
    return [memory_agent._tool_name(r) for r in receipts]


def test_leaked_call_runs_and_the_turn_goes_on(monkeypatch):
    monkeypatch.delenv('ASTRA_SOLO_LEAKED_CALL', raising=False)
    model = Mock()
    model.query_tools.side_effect = [(LEAK, []), call('finish_task')]
    _, receipts = memory_agent.run(model, 'Choose.', max_rounds=None, daily=_daily())
    assert 'calculate' in _names(receipts)
    ran = [r for r in receipts if memory_agent._tool_name(r) == 'calculate'][0]
    assert ran.get('success'), ran
    assert model.query_tools.call_count == 2
    sent = json.dumps(model.query_tools.call_args_list[1].kwargs.get('history') or model.query_tools.call_args_list[1].args, default=str)
    assert '[ARGS]' not in sent and '[/THINK]' not in sent   # the replayed history carries a real call, not the leaked text


def test_switch_off_is_the_old_path(monkeypatch):
    monkeypatch.setenv('ASTRA_SOLO_LEAKED_CALL', '0')
    model = Mock()
    model.query_tools.side_effect = [(LEAK, []), (LEAK, [])]
    _, receipts = memory_agent.run(model, 'Choose.', max_rounds=None, daily=_daily())
    assert 'calculate' not in _names(receipts)


def test_unknown_name_is_not_run(monkeypatch):
    monkeypatch.delenv('ASTRA_SOLO_LEAKED_CALL', raising=False)
    model = Mock()
    text = 'ok[/THINK]format_disk[ARGS]{"drive": "C"}'
    model.query_tools.side_effect = [(text, []), (text, [])]
    _, receipts = memory_agent.run(model, 'Choose.', max_rounds=None, daily=_daily())
    assert 'format_disk' not in _names(receipts)
