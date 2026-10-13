"""ASTRA_SOLO_WRAPUP_ROUND (2026-10-13): a solo turn that uses its budget without stopping gets one
wrap-up round (finish/save/note only). Real memory_agent.run + real daily_tools, isolated stores.
The LIVE test talks to LM Studio at localhost:1234 when ASTRA_E2E_LIVE=1."""
import json
import os
from unittest.mock import Mock

import pytest

import activities
import daily_tools
import memory_agent

WRAP = {'finish_task', 'update_activity', 'set_activity_review', 'read_activity'}


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(activities, 'PATH', tmp_path / 'activities.sqlite3')
    monkeypatch.delenv('ASTRA_SOLO_WRAPUP_ROUND', raising=False)


def call(name, **args):
    return '', [{'id': name, 'function': {'name': name, 'arguments': json.dumps(args)}}]


def _daily():
    return {'schema': daily_tools.SCHEMA, 'execute': daily_tools.execute, 'autonomous': True,
            'selective_tools': True, 'turn_id': 'wrapup-test'}


def _never_stops(seen, wrap_action='finish_task'):
    def choose(*a, **k):
        names = {t['function']['name'] for t in k.get('tools') or []}
        seen.append(names)
        if names and names <= WRAP:
            return call(wrap_action) if wrap_action != 'calculate' else call('calculate', expression='1+1')
        return call('calculate', expression='2*3')
    return choose


def test_wrapup_round_lets_her_finish():
    seen, model = [], Mock()
    model.query_tools.side_effect = _never_stops(seen)
    _, receipts = memory_agent.run(model, 'Choose a small investigation.', max_rounds=2, daily=_daily())
    assert len(seen) == 3 and seen[-1] <= WRAP and 'finish_task' in seen[-1]
    assert any(r.get('success') and (r.get('arguments') or {}).get('action') == 'finish_task' for r in receipts)
    assert not any(memory_agent._tool_name(r) == 'decision_budget' for r in receipts)


def test_wrapup_refuses_other_tools_and_records_budget():
    seen, model = [], Mock()
    model.query_tools.side_effect = _never_stops(seen, wrap_action='calculate')
    _, receipts = memory_agent.run(model, 'Choose a small investigation.', max_rounds=2, daily=_daily())
    assert any('Wrap-up round' in str(r.get('error', '')) for r in receipts)
    assert any(memory_agent._tool_name(r) == 'decision_budget' for r in receipts)


def test_switch_off_is_previous_behaviour(monkeypatch):
    monkeypatch.setenv('ASTRA_SOLO_WRAPUP_ROUND', '0')
    seen, model = [], Mock()
    model.query_tools.side_effect = _never_stops(seen)
    _, receipts = memory_agent.run(model, 'Choose a small investigation.', max_rounds=2, daily=_daily())
    assert len(seen) == 2
    assert any(memory_agent._tool_name(r) == 'decision_budget' for r in receipts)


def test_conversation_turns_unchanged():
    seen, model = [], Mock()
    model.query_tools.side_effect = lambda *a, **k: (seen.append(1), ('Hello Jasper.', []))[1]
    memory_agent.run(model, 'hello', max_rounds=2)
    assert len(seen) <= 2


@pytest.mark.skipif(os.environ.get('ASTRA_E2E_LIVE') != '1', reason='live LM Studio e2e only when ASTRA_E2E_LIVE=1')
def test_live_lmstudio_solo_turn_reaches_a_stop():
    from llm import LLMClient
    llm = LLMClient()
    activities.create('Colour loop', 'Explore an iterative colour loop', notebook='Started.', next_step='Try one calculation.')
    _, receipts = memory_agent.run(llm, 'Choose one small step on an open project, then save a note and finish.',
                                   max_rounds=1, daily=_daily())
    names = [memory_agent._tool_name(r) for r in receipts]
    print('LIVE receipts:', names, [str(r.get('error', ''))[:120] for r in receipts if r.get('success') is False])
    assert receipts, 'no receipts from a live turn'
    assert not any('roles must alternate' in str(r.get('error', '')) for r in receipts)
