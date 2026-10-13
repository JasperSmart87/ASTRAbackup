"""Source attribution and held commitments; no live queue or records."""
import json
from pathlib import Path

import pytest


@pytest.fixture
def intentions_fixture(tmp_path, monkeypatch):
    import intentions as it
    import continuity_ledger as ledger
    monkeypatch.setattr(it, 'PATH', tmp_path / 'intentions.sqlite3')
    monkeypatch.setattr(ledger, 'PATH', tmp_path / 'ledger.sqlite3')
    goal = it.propose('Review measured evidence', origin='native', now=100.)
    it.adopt(goal['goal_id'], decision_id='fixture-decision', now=100.)
    return it, goal['goal_id']


@pytest.mark.parametrize('trigger,event', [
    ({'kind': 'time_after', 'seconds': 1}, []),
    ({'kind': 'event', 'event_type': 'rested'}, [{'event_type': 'rested', 'event_id': 'real-fixture-event'}]),
])
def test_review_holds_one_shot_until_fresh_prerequisite( intentions_fixture, trigger, event):
    it, goal_id = intentions_fixture
    intention = it.commit(goal_id, trigger=trigger, decision_id='fixture-plan', prerequisites=['body_live'], now=100.)
    review = it.evaluate(now=102., events=event)
    assert len(review) == 1 and review[0]['kind'] == 'prerequisite_review'
    assert it.evaluate(now=103., events=event) == []
    it.verify_prerequisites(intention['intention_id'], facts={'boot_at':100., 'body_live':{'value':True,'observed_time':104.}}, now=104.)
    # Event need not be redelivered: its exact observed id remains held.
    decision = it.evaluate(now=105.)
    assert len(decision) == 1 and decision[0]['kind'] == 'native_decision'
    assert decision[0]['trigger_id'] == review[0]['trigger_id']
    assert it.evaluate(now=106.) == []


def test_revised_trigger_drops_old_held_condition(intentions_fixture):
    it, goal_id = intentions_fixture
    plan = it.commit(goal_id, trigger={'kind':'time_after','seconds':1}, decision_id='fixture-plan', prerequisites=['body_live'], now=100.)
    it.evaluate(now=102.)
    it.revise(plan['intention_id'], reason='New condition', trigger={'kind':'time_at','at':200.}, decision_id='revision', now=103.)
    it.verify_prerequisites(plan['intention_id'], facts={'boot_at':100.,'body_live':{'value':True,'observed_time':104.}}, now=104.)
    assert it.evaluate(now=105.) == []
    assert it.evaluate(now=201.)[0]['trigger_id'] == 'time:200'


def test_historical_directive_has_unknown_authorship(tmp_path):
    import directives as d
    folder = Path(d._directives_dir(str(tmp_path)))
    folder.mkdir(parents=True)
    (folder / 'old.txt').write_text('Investigate the fixture claim.', encoding='utf-8')
    prompt = d.format_for_prompt(str(tmp_path))
    assert 'JASPER DIRECTIVE' not in prompt
    assert 'unknown' in prompt.lower()


def test_capability_gap_is_not_a_user_instruction(tmp_path, monkeypatch):
    import directives as d
    # Do not import optional scientific packages to decide this fixture.
    monkeypatch.setattr(d.importlib, 'import_module', lambda name: (_ for _ in ()).throw(ImportError(name)))
    path = d.write_capability_gap(str(tmp_path), 'fixture.py', 'trivial', ['No measured output'])
    text = Path(path).read_text()
    assert 'SOURCE: system' in text
    prompt = d.format_for_prompt(str(tmp_path))
    assert 'JASPER DIRECTIVE' not in prompt
    assert 'SYSTEM CAPABILITY GUIDANCE' in prompt and 'trivial-experiment' in prompt.lower()


def test_explicit_user_directive_retains_named_creator(tmp_path):
    import directives as d
    d.write_directive(str(tmp_path), 'human', 'Read the fixture.', source='user', creator='Jasper')
    assert 'JASPER DIRECTIVE' in d.format_for_prompt(str(tmp_path))


def test_payload_cannot_override_checked_request_envelope(tmp_path, monkeypatch):
    import action_outbox as ob
    import continuity_ledger as ledger
    monkeypatch.setattr(ob, 'PATH', tmp_path / 'outbox.sqlite3')
    monkeypatch.setattr(ledger, 'PATH', tmp_path / 'ledger.sqlite3')
    request = ob.request('attend', 'ball', source='astra_choice', authorisation='native_choice',
        publisher_id='fixture-publisher', ownership_epoch=1, now=100., payload={
            'op':'say','id':'another-target','source':'user','request_id':'spoofed',
            'reason':'spoofed reason','recipient_publisher':'another-publisher','ownership_epoch':999,
            'hold':3})
    operations = []
    def sender(operation):
        operations.append(operation)
        return {'id':'fixture-delivery','recipient_publisher':'fixture-publisher','ownership_epoch':1}
    result = ob.dispatch(request['request_id'], sender, live={'body_live':True,'publisher_id':'fixture-publisher'}, epoch=1, now=101.)
    assert result['status'] == 'dispatched'
    assert operations == [{'op':'attend','id':'ball','source':'astra_choice','request_id':request['request_id'], 'reason':'','hold':3}]
