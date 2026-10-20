"""Purpose steps 1 + 2 (Wren, 20 Oct 2026). Isolated stores; model mocked."""
from unittest.mock import Mock

import pytest

import activities
import daily_tools
import memory_agent
import purpose_steps as ps
import turn_journal

SW = ('ASTRA_PURPOSE_SOLO_TOOLS', 'ASTRA_PURPOSE_CHAT_RULES')


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(activities, 'PATH', tmp_path / 'activities.sqlite3')
    monkeypatch.setattr(turn_journal, 'PATH', tmp_path / 'turns.sqlite3')
    for s in SW:
        monkeypatch.delenv(s, raising=False)
    ps._cache.update(at=0.0, names=frozenset())
    return tmp_path


def T(name):
    return {'type': 'function', 'function': {'name': name, 'description': '', 'parameters': {'type': 'object', 'properties': {}}}}


ALL = [T(n) for n in ('search', 'search_actions', 'read_memory', 'read_exchange', 'paint', 'create_activity', 'interests',
                      'wake_state', 'rest', 'read_activity', 'update_activity', 'select_tools', 'finish_task')]


def names(tools):
    return [t['function']['name'] for t in tools]


def test_solo_round_unlists_unused_and_keeps_the_rest():
    s, tools = ps.solo_round('You are Astra executing the current user request. x', ALL, [], 'This is your quiet time', memory_agent.TOOL_GROUPS, recent=set())
    assert names(tools) == ['search', 'paint', 'rest', 'read_activity', 'update_activity', 'select_tools', 'finish_task']
    assert 'current user request' not in s and 'your own chosen step in your solo turn' in s


def test_recent_use_select_group_search_and_free_choice_keep_tools():
    _, t = ps.solo_round('', ALL, [], 'x', memory_agent.TOOL_GROUPS, recent={'interests'})
    assert 'interests' in names(t)
    rec = [{'arguments': {'action': 'select_tools', 'group': 'notebooks'}, 'success': True}]
    _, t = ps.solo_round('', ALL, rec, 'x', memory_agent.TOOL_GROUPS, recent=set())
    assert 'create_activity' in names(t)
    _, t = ps.solo_round('', ALL, [{'arguments': {'action': 'search'}}], 'x', memory_agent.TOOL_GROUPS, recent=set())
    assert {'read_memory', 'read_exchange'} <= set(names(t))
    _, t = ps.solo_round('', ALL, [], 'No saved solo activity is currently eligible.', memory_agent.TOOL_GROUPS, recent=set())
    assert {'create_activity', 'interests'} <= set(names(t)) and 'wake_state' not in names(t)


def test_recent_quiet_tools_reads_journal():
    class J:
        __name__ = 'fake'
        def recent_by_origin(self, o, n):
            return [{'at': 5, 'receipts': [{'arguments': {'action': 'interests'}}, {'call': {'name': 'finish_task'}}]}] if o.startswith('solo') else []
    assert ps.recent_quiet_tools(journal=J()) == {'interests', 'finish_task'}


def test_refund_once():
    d = {}
    rec = [{'arguments': {'action': 'select_tools', 'group': 'paint'}, 'success': True}]
    assert ps.refund_select(3, rec, d) == 2 and ps.refund_select(3, rec, d) == 3
    assert ps.refund_select(3, [{'arguments': {'action': 'paint'}, 'success': True}], {}) == 3


def _solo_daily():
    return {'schema': daily_tools.SCHEMA, 'execute': daily_tools.execute, 'autonomous': True, 'selective_tools': True, 'turn_id': 'ps'}


def _first_tools(prompt, daily):
    model = Mock()
    model.query_tools.side_effect = [('', [{'id': 'f', 'function': {'name': 'finish_task', 'arguments': '{}'}}])]
    memory_agent.run(model, prompt, max_rounds=3, daily=daily)
    return [t['function']['name'] for t in model.query_tools.call_args_list[0].kwargs['tools']]


PROMPT = ('This is your quiet time; no human is speaking. Choose whether to continue one small useful step, or rest. '
          'Keep notebook additions short. You may also explore something different. Use select_tools group interests '
          'to propose or review an interest. Next step: Use `paint` to open a new canvas.')


def test_run_off_unchanged_on_unlisted(monkeypatch):
    off = _first_tools(PROMPT, _solo_daily())
    monkeypatch.setenv('ASTRA_PURPOSE_SOLO_TOOLS', '1')
    monkeypatch.setattr(ps, 'recent_quiet_tools', lambda: set())
    on = _first_tools(PROMPT, _solo_daily())
    assert set(on) == set(off) - set(ps.MOVED)
    assert 'paint' in on and 'select_tools' in on and 'finish_task' in on


def test_unlisted_tool_still_runs(monkeypatch):
    monkeypatch.setenv('ASTRA_PURPOSE_SOLO_TOOLS', '1')
    monkeypatch.setattr(ps, 'recent_quiet_tools', lambda: set())
    model = Mock()
    model.query_tools.side_effect = [('', [{'id': 'a', 'function': {'name': 'interests', 'arguments': '{"action": "list"}'}}]),
                                     ('', [{'id': 'f', 'function': {'name': 'finish_task', 'arguments': '{}'}}])]
    _, receipts = memory_agent.run(model, PROMPT, max_rounds=3, daily=_solo_daily())
    r = [x for x in receipts if ps.tool_name(x) == 'interests']
    assert r and 'Tool unavailable' not in str(r[0].get('error') or '')


def test_chat_rules_scope():
    lines = ps.rule_lines(memory_agent.SYSTEM)
    assert set(lines) == {'watch', 'learning'}
    g = memory_agent.SYSTEM + '\nmore'
    out = ps.chat_rules(g, memory_agent.SYSTEM, {'read_person'})
    assert lines['watch'] not in out and lines['learning'] not in out
    assert len(g) - len(out) == len(lines['watch']) + len(lines['learning']) + 2
    keep = ps.chat_rules(g, memory_agent.SYSTEM, {'read_watch_history', 'read_learning_status'})
    assert keep == g
    other = [l for l in memory_agent.SYSTEM.split('\n') if l not in lines.values()]
    assert all(l in out for l in other)   # no other rule line is touched
