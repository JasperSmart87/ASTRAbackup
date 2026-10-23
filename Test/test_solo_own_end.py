"""ASTRA_SOLO_OWN_END + ASTRA_NO_FAIL_DELAY (Jasper, 23 Oct 2026; both default 1).

Her solo turn has no round limit and no forced wrap-up round; no round budget is written into her system text.
It ends when she ends it. A failed step does not push her next solo turn back by 1800 s; the normal 300 s gap applies.
Switch 0 gives the previous behaviour (8 rounds + wrap-up; 1800 s)."""
import json
import sys
import types
from unittest.mock import Mock

import pytest

import activities
import daily_agenda
import daily_tools
import memory_agent
import turn_journal
import waking_mind

WRAP = {'finish_task', 'update_activity', 'set_activity_review', 'read_activity'}
BUDGET_WORDS = ('action round', 'bounded opportunity', 'wrap-up round', 'rounds remaining', 'round(s) left')


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(activities, 'PATH', tmp_path / 'activities.sqlite3')
    monkeypatch.setattr(turn_journal, 'PATH', tmp_path / 'turns.sqlite3')
    monkeypatch.setattr(waking_mind, 'is_asleep', lambda: False)
    for name in ('ASTRA_SOLO_OWN_END', 'ASTRA_NO_FAIL_DELAY', 'ASTRA_SOLO_WRAPUP_ROUND'):
        monkeypatch.delenv(name, raising=False)
    if 'token_account' not in sys.modules:   # the box test tree has no token_account.py; the PC has it
        ta = types.ModuleType('token_account')
        ta.TokenBudgetError = type('TokenBudgetError', (Exception,), {})
        ta.RESERVE_MIN, ta.WORKING = 256, 16384
        ta.fit_messages = lambda messages, reserve=0: messages
        ta.estimate_messages = lambda messages: 0
        monkeypatch.setitem(sys.modules, 'token_account', ta)


def call(name, **args):
    return '', [{'id': name, 'function': {'name': name, 'arguments': json.dumps(args)}}]


def _daily():
    return {'schema': daily_tools.SCHEMA, 'execute': daily_tools.execute, 'autonomous': True,
            'selective_tools': True, 'turn_id': 'own-end-test'}


def _works_then_finishes(seen, systems, n):
    def choose(*a, **k):
        seen.append({t['function']['name'] for t in k.get('tools') or []})
        systems.append(str(k.get('system') or ''))
        return call('calculate', expression='2*3') if len(seen) <= n else call('finish_task')
    return choose


def test_solo_turn_runs_until_she_finishes_no_cap_no_wrapup():
    seen, systems, model = [], [], Mock()
    model.query_tools.side_effect = _works_then_finishes(seen, systems, 15)
    _, receipts = memory_agent.run(model, 'Choose a small investigation.', max_rounds=None, daily=_daily())
    assert len(seen) == 16                                   # 15 of her steps, then her own finish_task
    assert not any(s and s <= WRAP for s in seen[:15])       # never narrowed to wrap-up tools
    names = [memory_agent._tool_name(r) for r in receipts]
    assert names.count('calculate') == 15
    assert any(r.get('success') and (r.get('arguments') or {}).get('action') == 'finish_task' for r in receipts)
    assert 'decision_budget' not in names
    for s in systems:
        assert not any(w in s for w in BUDGET_WORDS), s[-400:]


def test_her_reply_without_a_tool_still_ends_the_turn():
    model = Mock()
    model.query_tools.side_effect = [('I will leave it there.', []), ('Still leaving it.', [])]
    _, receipts = memory_agent.run(model, 'Choose.', max_rounds=None, daily=_daily())
    assert model.query_tools.call_count == 2                 # the existing one retry, then the turn ends
    assert memory_agent._tool_name(receipts[-1]) == 'solo_decision'


def test_explicit_round_limit_unchanged_for_other_callers():
    seen, systems, model = [], [], Mock()
    model.query_tools.side_effect = _works_then_finishes(seen, systems, 99)
    _, receipts = memory_agent.run(model, 'Choose.', max_rounds=2, daily=_daily())
    assert len(seen) == 3 and seen[-1] <= WRAP               # 2 rounds + wrap-up, as before


def _step_rounds(monkeypatch):
    got = {}
    def run(*a, **k):
        got['max_rounds'] = k.get('max_rounds')
        return 'I choose no action.', []
    monkeypatch.setattr(daily_agenda.memory_agent, 'run', run)
    activities.create('Notebook', 'Explore', next_step='Inspect the easel')
    assert daily_agenda.step(Mock(), now=1000) is not None
    return got['max_rounds']


def test_daily_agenda_passes_no_round_limit(monkeypatch):
    assert _step_rounds(monkeypatch) is None


def test_daily_agenda_switch_off_is_8(monkeypatch):
    monkeypatch.setenv('ASTRA_SOLO_OWN_END', '0')
    assert _step_rounds(monkeypatch) == 8


def _failed_turn(monkeypatch):
    activities.create('Numbers', 'Explore', next_step='Calculate a value')
    clock = [0.0]
    monkeypatch.setattr(daily_agenda.time, 'monotonic', lambda: clock[0])
    failure = {'call': {'name': 'calculate'}, 'success': False, 'error': 'sqrt is unsupported'}
    def run(*a, **k):
        clock[0] += 600
        return '', [failure]
    monkeypatch.setattr(daily_agenda.memory_agent, 'run', Mock(side_effect=run))
    result = daily_agenda.step(Mock(), now=1000)
    assert result['end_reason'] == 'incomplete' and result['failed'] == 1


def test_failure_does_not_delay_next_turn(monkeypatch):
    _failed_turn(monkeypatch)
    assert daily_agenda.step(Mock(), now=1000 + 600 + 299) is None
    assert daily_agenda.step(Mock(), now=1000 + 600 + 300) is not None


def test_no_fail_delay_switch_off_is_1800(monkeypatch):
    monkeypatch.setenv('ASTRA_NO_FAIL_DELAY', '0')
    _failed_turn(monkeypatch)
    assert daily_agenda.step(Mock(), now=1000 + 600 + 1799) is None
    assert daily_agenda.step(Mock(), now=1000 + 600 + 1800) is not None
