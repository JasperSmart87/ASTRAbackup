"""W07: workspace, cognitive gate and native decisions (T061-T068)."""
from unittest.mock import Mock

import pytest

import workspace as ws


def cand(ref, *, producer='activities', policy='review_due', event='ev-1', at=1000.0, priority=0.0, commitment=False, ttl=3600.0):
    return ws.Candidate('activity' if not commitment else 'commitment', ref, producer=producer, policy=policy, event_id=event,
                        eligible_at=at, priority=priority, ttl_s=ttl, is_commitment=commitment, title=ref)


# T061 candidate provenance
def test_the_policy_and_event_that_made_an_item_eligible_are_retained():
    w = ws.Workspace(clock=lambda: 1000.0)
    w.offer(cand('a1', policy='review_due', event='review-at-900'))
    w.offer(cand('a1', policy='active_activity', event='ev-2', at=1001.0))
    focal = w.select(now=1002.0)
    assert focal['ref'] == 'a1' and focal['offered_times'] == 2
    assert [p['policy'] for p in focal['provenance']] == ['review_due', 'active_activity']
    assert focal['provenance'][0]['event_id'] == 'review-at-900'
    assert w.last_selection['focal']['candidate_id'] == focal['candidate_id']


# T062 fairness and expiry
def test_stale_candidates_expire_while_waiting_commitments_do_not_disappear():
    w = ws.Workspace()
    w.offer(cand('old', at=0.0, ttl=100.0))
    w.offer(cand('commit-1', commitment=True, at=0.0, producer='intentions', policy='trigger_met', event='time:5'))
    w.offer(cand('fresh', at=1000.0))
    focal = w.select(now=1001.0)
    assert focal['ref'] == 'commit-1'                                       # a commitment outranks an equal ordinary item
    assert w.last_selection['expired'][0]['ref'] == 'old' and 'stale' in w.last_selection['expired'][0]['reason']
    assert [o['ref'] for o in w.last_selection['others']] == ['fresh']
    # fairness: a producer that was just served yields to the other on equal footing
    w.offer(cand('b', producer='activities', at=1000.0))
    w.offer(cand('c', producer='intentions', at=1000.0, commitment=False, policy='trigger_met'))
    assert w.select(now=1002.0)['producer'] == 'activities'
    # age promotes an old ordinary item over a new one from the same producer
    w.offer(cand('aged', producer='activities', at=1000.0 - 5 * 3600, ttl=None))
    w.offer(cand('new', producer='activities', at=1000.0))
    assert w.select(now=1003.0)['ref'] == 'aged'
    # the bound evicts with a reason and never touches a commitment
    w2 = ws.Workspace(max_candidates=2)
    w2.offer(cand('k', commitment=True, producer='intentions'))
    for i in range(4):
        w2.offer(cand(f'o{i}', at=1000.0 + i, priority=i))
    assert len(w2.candidates) == 3 and any(c['is_commitment'] for c in w2.candidates.values())
    assert w2.last_selection['evicted'][0]['reason'].startswith('bound reached')


# T063 measured broadcast
def test_several_consumers_show_state_effects_from_focal_evidence():
    w = ws.Workspace()
    seen = {}
    w.subscribe('intentions', lambda m: seen.setdefault('intentions', m['evidence']['energy']) or {'evaluated': 1})
    w.subscribe('ledger', lambda m: {'appended': m['focal']['ref']})
    w.subscribe('silent', lambda m: None)
    w.subscribe('broken', Mock(side_effect=RuntimeError('down')))
    out = w.broadcast(cand('a1'), {'energy': 0.4})
    assert set(out['consumers_with_effect']) == {'intentions', 'ledger'}
    assert out['effects']['ledger'] == {'changed': {'appended': 'a1'}}
    assert 'RuntimeError' in out['effects']['broken']['error'] and seen['intentions'] == 0.4


# T064 native no-action
def test_finish_with_no_action_is_a_valid_outcome_and_not_retried():
    out = ws.outcome_from_receipts([{'call': {'name': 'read_activity'}, 'success': True}, {'arguments': {'action': 'finish_task'}, 'success': True}])
    assert out['outcome'] == 'no_action' and 'not retried' in out['reason']
    acted = ws.outcome_from_receipts([{'call': {'name': 'update_activity'}, 'success': True}, {'arguments': {'action': 'finish_task'}, 'success': True}])
    assert acted == {'outcome': 'action', 'actions': ['update_activity']}


# T065 prose-only promise
def test_a_written_promise_is_never_converted_to_a_tool_invocation():
    for text in ("I will read the notebook now.", "Let me pause it for you.", "Would you like me to continue?"):
        c = ws.classify_native_output(text, [])
        assert c['kind'] == 'prose_only_promise' and c['executable'] is False
    assert ws.classify_native_output('I choose to wait.', [])['kind'] == 'statement'
    assert ws.classify_native_output('', [{'function': {'name': 'finish_task'}}])['executable'] is True
    assert ws.classify_native_output('', [])['kind'] == 'empty'


# T066 bounded repair
def test_one_neutral_repair_is_logged_and_unresolved_decisions_end_incomplete():
    out = ws.outcome_from_receipts([{'call': {'name': 'solo_decision'}, 'success': False}])
    assert out['outcome'] == 'incomplete' and out['repairs'] == 1
    b = ws.CycleBudget(clock=lambda: 0.0)
    assert b.spend('repairs')['exhausted'] == ['repairs']
    b.spend('tool_calls'); b.spend('tool_calls'); b.spend('tool_calls'); r = b.spend('tool_calls')
    assert 'tool_calls' in r['exhausted'] and r['generations'] == 6
    out = ws.outcome_from_receipts([{'call': {'name': 'read_activity'}}, {'call': {'name': 'decision_budget'}, 'success': False}])
    assert out['outcome'] == 'incomplete' and out['reads'] == 1


# T067 stale deliberation
def test_essential_dependencies_are_rechecked_after_new_events_arrive():
    focal = cand('a1')
    assert ws.recheck(focal, []) == {'stale': False, 'touching_events': [], 'action': 'proceed'}
    out = ws.recheck(focal, [{'event_id': 'e9', 'ref': 'a1'}, {'event_id': 'e10', 'ref': 'other'}])
    assert out['stale'] is True and out['touching_events'] == ['e9'] and out['action'] == 'reread_before_dispatch'


# T068 cycle continuation
def test_longer_work_keeps_progress_and_open_questions_without_a_false_done():
    c = ws.continuation(progress=['read the plan', 'checked the body'], outstanding=['is the bed free?'], native_finished=True)
    assert c['done'] is False and c['status'] == 'paused_with_questions'
    assert ws.continuation(progress=['x'], outstanding=[], native_finished=True)['status'] == 'done'
    assert ws.continuation(progress=['x'], outstanding=[], native_finished=False)['status'] == 'in_progress'
    assert ws.outcome_from_receipts([{'call': {'name': 'read_activity'}, 'success': True}, {'call': {'name': 'read_body'}, 'success': True}])['outcome'] == 'further_read'


def test_the_free_time_check_puts_one_item_in_focus_and_records_the_cycle(tmp_path, monkeypatch):
    import activities, turn_journal, waking_mind, daily_agenda, intentions, continuity_ledger
    monkeypatch.setattr(activities, 'PATH', tmp_path / 'a.sqlite3')
    monkeypatch.setattr(turn_journal, 'PATH', tmp_path / 't.sqlite3')
    monkeypatch.setattr(intentions, 'PATH', tmp_path / 'i.sqlite3')
    monkeypatch.setattr(continuity_ledger, 'PATH', tmp_path / 'l.sqlite3')
    monkeypatch.setattr(waking_mind, 'is_asleep', lambda: False)
    monkeypatch.setattr(ws, '_DEFAULT', None)
    a = activities.create('Notebook', 'Explore', next_step='Inspect later')
    b = activities.create('Second', 'Later', next_step='Wait')
    brain = Mock()
    brain.llm.query_tools.return_value = ('', [{'function': {'name': 'finish_task', 'arguments': '{}'}}])
    result = daily_agenda.step(brain, now=1000.0)
    prompt = brain.llm.query_tools.call_args.args[0]
    assert 'In focus this cycle:' in prompt
    w = ws.default()
    focal_ref = w.last_selection['focal']['ref']
    assert focal_ref in (a['id'], b['id']) and [o['ref'] for o in w.last_selection['others']] == [x for x in (a['id'], b['id']) if x != focal_ref]
    assert 'ledger' in w.last_broadcast['consumers_with_effect']
    cycle = w.cycles[-1]
    assert cycle['turn_id'] == result['id'] and cycle['outcome']['outcome'] == 'no_action'
    assert cycle['continuation']['done'] is True
    assert continuity_ledger.snapshot()['event_counts']['focus'] == 1
