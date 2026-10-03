"""W06: goals and prospective memory (T053-T060)."""
from unittest.mock import Mock

import pytest

import continuity_ledger as ledger
import intentions as it


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(it, 'PATH', tmp_path / 'intentions.sqlite3')
    monkeypatch.setattr(ledger, 'PATH', tmp_path / 'ledger.sqlite3')


def adopted(origin='native', now=100.0, decision='turn-1'):
    g = it.propose('read the mirror when rested', origin=origin, now=now)
    return it.adopt(g['goal_id'], decision_id=decision, by='native', now=now)


# T053 native adoption provenance
def test_a_proposed_goal_is_not_native_authored_merely_because_it_is_stored():
    g = it.propose('paint the garden', origin='researcher', now=100.0)
    assert g['origin'] == 'researcher' and g['native_authored'] is False and g['status'] == 'proposed'
    with pytest.raises(it.IntentionError):
        it.adopt(g['goal_id'], decision_id='', now=101.0)
    a = it.adopt(g['goal_id'], decision_id='turn-9', by='native', now=101.0)
    assert a['native_authored'] is True and a['origin'] == 'researcher' and a['adoption_decision_id'] == 'turn-9'
    u = it.adopt(it.propose('tidy up', origin='user', now=102.0)['goal_id'], decision_id='jasper-said', by='user', now=102.0)
    assert u['native_authored'] is False and u['adopted_by'] == 'user'
    with pytest.raises(it.IntentionError):
        it.commit(it.propose('x', origin='native')['goal_id'], trigger={'kind': 'time_after', 'seconds': 5}, decision_id='t')


# T054 intention through silence
def test_an_adopted_commitment_survives_a_conversation_end_and_a_quiet_interval():
    g = adopted()
    i = it.commit(g['goal_id'], trigger={'kind': 'time_after', 'seconds': 3600}, decision_id='turn-1', now=100.0)
    assert it.evaluate(now=200.0) == []                          # quiet: nothing fires, nothing lost
    assert it.evaluate(now=3000.0) == []
    assert it.intentions('active')[0]['intention_id'] == i['intention_id']
    fired = it.evaluate(now=3700.0)
    assert len(fired) == 1 and fired[0]['kind'] == 'native_decision' and fired[0]['executed'] is False


# T055 intention through restart
def test_after_a_restart_the_commitment_returns_with_prerequisites_unverified_until_fresh_evidence():
    g = adopted()
    i = it.commit(g['goal_id'], trigger={'kind': 'event', 'event_type': 'rested'}, prerequisites=['body_live'], decision_id='turn-1', now=100.0)
    it.verify_prerequisites(i['intention_id'], facts={'boot_at': 0, 'body_live': {'value': True, 'observed_time': 150.0}}, now=150.0)
    assert it.intentions('active')[0]['prerequisites'][0]['verified'] is True
    out = it.on_boot('boot-2', now=1000.0)
    assert out['reset'] == [i['intention_id']] and it.on_boot('boot-2')['already_handled'] is True
    back = it.intentions('active')[0]
    assert back['prerequisites'][0]['verified'] is False and back['boot_id'] == 'boot-2'
    ev = [{'event_id': 'e1', 'event_type': 'rested'}]
    raised = it.evaluate(now=1010.0, events=ev)
    assert raised[0]['kind'] == 'prerequisite_review' and raised[0]['unverified_prerequisites'] == ['body_live']
    # stale evidence from before the boot does not verify; fresh evidence does
    it.verify_prerequisites(i['intention_id'], facts={'boot_at': 1000.0, 'body_live': {'value': True, 'observed_time': 900.0}}, now=1011.0)
    assert it.intentions('active')[0]['prerequisites'][0]['reason'] == 'no fresh evidence since boot'
    it.verify_prerequisites(i['intention_id'], facts={'boot_at': 1000.0, 'body_live': {'value': True, 'observed_time': 1012.0}}, now=1012.0)
    raised = it.evaluate(now=1013.0, events=[{'event_id': 'e2', 'event_type': 'rested'}])
    assert raised[0]['kind'] == 'native_decision'


# T056 trigger deduplication
def test_the_same_qualifying_event_cannot_fire_a_once_only_trigger_twice():
    g = adopted()
    it.commit(g['goal_id'], trigger={'kind': 'event', 'event_type': 'rested', 'once': False}, decision_id='turn-1', now=100.0)
    ev = [{'event_id': 'e1', 'event_type': 'rested'}]
    assert len(it.evaluate(now=101.0, events=ev)) == 1
    assert it.evaluate(now=102.0, events=ev) == []
    assert len(it.evaluate(now=103.0, events=[{'event_id': 'e2', 'event_type': 'rested'}])) == 1
    once = it.commit(g['goal_id'], trigger={'kind': 'time_after', 'seconds': 1}, decision_id='turn-2', now=100.0)
    assert len(it.evaluate(now=200.0)) == 1 and it.evaluate(now=300.0) == []
    assert next(x for x in it.intentions() if x['intention_id'] == once['intention_id'])['status'] == 'fired'


# T057 changed prerequisites
def test_an_adopted_plan_can_be_revised_or_abandoned_rather_than_blindly_executed():
    g = adopted()
    i = it.commit(g['goal_id'], trigger={'kind': 'quantity', 'quantity': 'energy', 'above': 0.8}, decision_id='turn-1', now=100.0)
    r = it.revise(i['intention_id'], reason='the bed makes 0.8 too easy', trigger={'kind': 'quantity', 'quantity': 'energy', 'above': 0.95},
                  decision_id='turn-3', now=200.0)
    assert r['revision'] == 2 and r['history'][-1]['previous_trigger']['above'] == 0.8
    assert it.evaluate(now=201.0, facts={'quantities': {'energy': {'value': 0.9, 'observed_time': 201.0}}}) == []
    a = it.abandon(i['intention_id'], reason='the mirror is gone', evidence_ids=['ev-1'], decision_id='turn-4', now=300.0)
    assert a['status'] == 'abandoned' and a['history'][-1]['evidence_ids'] == ['ev-1']
    assert it.evaluate(now=301.0, facts={'quantities': {'energy': {'value': 0.99, 'observed_time': 301.0}}}) == []


# T058 trigger capability scope
@pytest.mark.parametrize('trigger', [
    {'kind': 'python', 'code': '1'},
    {'kind': 'event', 'event_type': 'open(/etc/passwd)'},
    {'kind': 'event', 'event_type': 'rested', 'path': 'C:/Users/Jaspe/Downloads/plan.md'},
    {'kind': 'quantity', 'quantity': 'researcher_expected_answer', 'above': 0},
    {'kind': 'quantity', 'quantity': 'energy'},
    {'kind': 'time_after', 'seconds': -5},
    'when the file says so',
])
def test_conditions_cannot_reach_researcher_data_code_or_files(trigger):
    with pytest.raises(it.IntentionError):
        it.validate_trigger(trigger)
    with pytest.raises(it.IntentionError):
        it.propose('open(/x)', origin='retrieved')
    with pytest.raises(it.IntentionError):
        it.commit(adopted()['goal_id'], trigger={'kind': 'time_after', 'seconds': 1}, prerequisites=['read_notes'], decision_id='t')


# T059 goal capacity pressure
def test_a_full_goal_set_asks_for_review_instead_of_deleting():
    for n in range(it.MAX_ACTIVE):
        adopted(now=100.0 + n, decision=f'turn-{n}')
    extra = it.propose('one more', origin='native', now=200.0)
    out = it.adopt(extra['goal_id'], decision_id='turn-x', now=200.0)
    assert out['review_required'] is True and out['status'] == 'proposed'
    assert len(it.goals('active')) == it.MAX_ACTIVE and len(it.goals()) == it.MAX_ACTIVE + 1
    it.set_goal_status(it.goals('active')[0]['goal_id'], 'suspended', reason='review: making room', now=201.0)
    assert it.adopt(extra['goal_id'], decision_id='turn-x', now=202.0)['status'] == 'active'
    with pytest.raises(it.IntentionError):
        it.set_goal_status(extra['goal_id'], 'completed', reason='done')          # completion needs evidence


# T060 no implicit execution
def test_an_ordinary_trigger_raises_a_decision_and_only_explicit_delegation_is_executable():
    g = adopted()
    plain = it.commit(g['goal_id'], trigger={'kind': 'time_after', 'seconds': 1}, decision_id='turn-1', now=100.0)
    with pytest.raises(it.IntentionError):
        it.commit(g['goal_id'], trigger={'kind': 'time_after', 'seconds': 1}, decision_id='turn-1',
                  allowed_action_class='delegated_execute', now=100.0)
    deleg = it.commit(g['goal_id'], trigger={'kind': 'time_after', 'seconds': 1}, decision_id='turn-1',
                      allowed_action_class='delegated_execute', delegation_source='turn-1', resource_limit={'seconds': 30}, now=100.0)
    spy = Mock()
    raised = it.evaluate(now=200.0)
    spy.assert_not_called()
    kinds = {o['intention_id']: o for o in raised}
    assert kinds[plain['intention_id']]['kind'] == 'native_decision' and kinds[plain['intention_id']]['delegation_source'] is None
    assert kinds[deleg['intention_id']]['kind'] == 'delegated_execute' and kinds[deleg['intention_id']]['delegation_source'] == 'turn-1'
    assert all(o['executed'] is False for o in raised)
    assert len(it.open_opportunities()) == 2
    it.mark_presented([o['opportunity_id'] for o in raised], 'turn-7')
    assert it.open_opportunities() == []


def test_prompt_wording_invites_a_decision_and_the_ledger_carries_the_provenance():
    g = adopted()
    it.commit(g['goal_id'], trigger={'kind': 'time_after', 'seconds': 1}, decision_id='turn-1', now=100.0)
    text = it.describe_for_prompt(it.evaluate(now=200.0))
    assert 'invitation to decide, not an instruction' in text and 'read the mirror when rested' in text
    counts = ledger.snapshot()['event_counts']
    assert counts['goal'] >= 2 and counts['intention'] == 1 and counts['opportunity'] == 1
