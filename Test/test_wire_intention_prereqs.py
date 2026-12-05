"""Wire: daily_agenda checks intention prerequisites against fresh evidence (ASTRA_INTENTION_PREREQS)."""
import pytest

import continuity_ledger as ledger
import daily_agenda
import evidence_contract
import intentions as it


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(it, 'PATH', tmp_path / 'intentions.sqlite3')
    monkeypatch.setattr(ledger, 'PATH', tmp_path / 'ledger.sqlite3')
    monkeypatch.setattr(evidence_contract, 'BOOT_AT', 1000.0)
    monkeypatch.setattr(evidence_contract, 'BOOT_ID', 'boot-test')
    monkeypatch.setattr(daily_agenda, '_PREREQ_BOOT_SEEN', [None])
    monkeypatch.setattr(daily_agenda.waking_mind, 'is_asleep', lambda *a, **k: False)
    import body_sense
    monkeypatch.setattr(body_sense, 'read', lambda *a, **k: {'internal': {'available': True, 'sampled_at': 1010.0}})


def plan(prereqs):
    g = it.propose('read the mirror when rested', origin='native', now=100.0)
    it.adopt(g['goal_id'], decision_id='turn-1', by='native', now=100.0)
    return it.commit(g['goal_id'], trigger={'kind': 'event', 'event_type': 'rested'},
                     prerequisites=prereqs, decision_id='turn-1', now=100.0)


def checks(intention_id):
    item = next(i for i in it.intentions('active') if i['intention_id'] == intention_id)
    return {p['check']: (p['verified'], p.get('reason')) for p in item['prerequisites']}


def test_fresh_evidence_verifies_and_unknown_checks_stay_unverified():
    i = plan(['body_live', 'awake', 'same_publisher'])
    assert daily_agenda._verify_intention_prerequisites(it, 1020.0) == 1
    got = checks(i['intention_id'])
    assert got['body_live'] == (True, None) and got['awake'] == (True, None)
    assert got['same_publisher'] == (False, 'no fresh evidence since boot')
    # once fired, the plan raises a decision rather than a prerequisite review only if all are verified
    raised = it.evaluate(now=1021.0, events=[{'event_id': 'e1', 'event_type': 'rested'}])
    assert raised[0]['kind'] == 'prerequisite_review' and raised[0]['unverified_prerequisites'] == ['same_publisher']


def test_evidence_from_before_this_boot_does_not_count(monkeypatch):
    import body_sense
    monkeypatch.setattr(body_sense, 'read', lambda *a, **k: {'internal': {'available': True, 'sampled_at': 900.0}})
    i = plan(['body_live'])
    daily_agenda._verify_intention_prerequisites(it, 1020.0)
    assert checks(i['intention_id'])['body_live'] == (False, 'no fresh evidence since boot')


def test_a_new_boot_resets_premises_verified_in_an_earlier_process():
    i = plan(['awake'])
    daily_agenda._verify_intention_prerequisites(it, 1020.0)
    assert checks(i['intention_id'])['awake'][0] is True
    raised = it.evaluate(now=1021.0, events=[{'event_id': 'e1', 'event_type': 'rested'}])
    assert raised and raised[0]['kind'] == 'native_decision'
    j = plan(['awake'])
    daily_agenda._verify_intention_prerequisites(it, 1030.0)
    assert checks(j['intention_id'])['awake'][0] is True
    evidence_contract.BOOT_ID, evidence_contract.BOOT_AT = 'boot-2', 1500.0
    daily_agenda._verify_intention_prerequisites(it, 1400.0)   # observed before the new boot
    assert checks(j['intention_id'])['awake'] == (False, 'no fresh evidence since boot')


def test_step_runs_the_check_and_the_switch_turns_it_off(monkeypatch):
    calls = []
    monkeypatch.setattr(daily_agenda, '_verify_intention_prerequisites', lambda mod, now: calls.append(now))
    monkeypatch.setattr(daily_agenda.waking_mind, 'is_asleep', lambda *a, **k: True)
    # asleep: step returns before the free-time check
    assert daily_agenda.step(None, now=1020.0) is None and calls == []
    monkeypatch.setattr(daily_agenda.waking_mind, 'is_asleep', lambda *a, **k: False)
    monkeypatch.setattr(daily_agenda, '_voice_opportunity', lambda now: None)
    monkeypatch.setattr(daily_agenda, '_voice_busy', lambda now: False)
    monkeypatch.setattr(daily_agenda.activities, 'listing', lambda: [])
    daily_agenda.step(None, now=1020.0)
    assert calls == [1020.0]
    monkeypatch.setenv('ASTRA_INTENTION_PREREQS', '0')
    daily_agenda.step(None, now=1030.0)
    assert calls == [1020.0]
