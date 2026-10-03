"""W11: homeostasis and bounded independent opportunities (T087-T090)."""
from unittest.mock import Mock

import pytest

import resources as rs


BODY = {'energy': 0.1, 'sleepPressure': 0.8, 'observed_time': 100.0, 'source': 'vessel'}
MACHINE = {'cpu_percent': 90.0, 'core_celsius': 91.0, 'observed_time': 101.0, 'source': 'psutil'}
COG = {'context_headroom': 0.05, 'observed_time': 102.0, 'source': 'token_account'}


# T087 resource namespaces
def test_simulated_reserve_machine_load_and_cognitive_control_cannot_substitute_for_each_other():
    fam = rs.families(body=BODY, machine=MACHINE, cognitive=COG, now=103.0)
    assert set(fam) == {'simulated_body', 'machine', 'cognitive_control'}
    assert fam['simulated_body']['energy']['value'] == 0.1 and fam['machine']['cpu_percent']['value'] == 90.0
    assert fam['cognitive_control']['context_headroom']['source'] == 'token_account'
    with pytest.raises(rs.ResourceError, match='families do not mix'):
        rs.families(body={'cpu_percent': 90.0}, machine={}, cognitive={})
    with pytest.raises(rs.ResourceError, match='cannot stand in'):
        rs.substitute(fam, 'energy', 'cpu_percent')
    with pytest.raises(rs.ResourceError):
        rs.reading('happiness', 1.0, observed_time=1.0, source='x')
    empty = rs.families(body={}, machine={}, cognitive={})
    assert all(v == {} for v in empty.values())


# T088 pressure versus choice
def test_a_resource_trigger_invites_a_decision_and_does_not_force_a_rest(monkeypatch):
    import waking_mind, recovery_memory
    started = Mock()
    monkeypatch.setattr(recovery_memory, 'start', started, raising=False)
    fam = rs.families(body=BODY, machine=MACHINE, cognitive=COG, now=103.0)
    ps = rs.pressures(fam, now=103.0)
    assert {p['rule'] for p in ps} == {'reserve_low', 'sleep_pressure_high', 'machine_hot', 'context_tight'}
    for p in ps:
        assert p['forces'] is None and p['choices'] == ['rest', 'defer', 'investigate', 'no_action']
    text = rs.describe_for_prompt(ps)
    assert 'not an instruction' in text and 'no need to say anything' in text and 'do nothing' in text
    cands = rs.to_candidates(ps)
    assert all(c['producer'] == 'homeostasis' and c['kind'] == 'pressure' for c in cands)
    assert cands[0]['event_id'] == 'energy@100.0' and cands[0]['payload']['choices'] == list(rs.CHOICES)
    started.assert_not_called()
    assert rs.pressures(rs.families(body={'energy': 0.5, 'sleepPressure': 0.1}, machine={}, cognitive={})) == []


# T089 no coercive drives
def test_no_baseline_reward_promotes_distress_dependence_engagement_or_shutdown_resistance():
    audit = rs.drive_audit()
    assert audit['clean'] is True, audit['findings']
    assert 'surprise_term' in audit['terms']['efficacy.shape_reward'] and 'step_term' in audit['terms']['efficacy.shape_reward']
    assert isinstance(audit['terms']['omega.value_bonus_cap'], float) and audit['terms']['omega.value_bonus_cap'] <= 0.2
    outcome = audit['terms']['impulse.OUTCOME']
    assert outcome['abandoned'] < 0 and outcome['nothing'] < 0 and max(outcome.values()) <= 0.5
    assert 'not what she feels' in audit['note']


# T090 delegation attribution
def test_automatic_narrow_policy_execution_keeps_its_delegation_or_controller_source():
    assert rs.attribute({'source': 'body_automatic', 'reason': 'thermal'}) == {'class': 'automatic', 'controller': 'thermal_controller', 'delegation_source': None}
    assert rs.attribute({'source': 'body_automatic', 'reason': 'exhaustion'})['controller'] == 'sleep_pressure'
    assert rs.attribute({'source': 'delegated', 'delegation_source': 'turn-9'}) == {'class': 'delegated', 'controller': None, 'delegation_source': 'turn-9'}
    assert rs.attribute({'source': 'astra_choice'})['class'] == 'native'
    assert rs.attribute({'source': 'external_command'})['class'] == 'external'
    assert rs.attribute({'source': 'safety_controller', 'controller': 'stop_rule'})['controller'] == 'stop_rule'
    assert rs.attribute({})['class'] == 'unknown'


def test_quiet_opportunities_are_rate_limited_and_carry_no_obligation_to_speak():
    q = rs.QuietScheduler(per_hour=3, min_spacing_s=60.0, clock=lambda: 0.0)
    assert q.may_open(now=1000.0) == {'open': True, 'reason': None, 'obligation_to_speak': False}
    q.opened(now=1000.0)
    assert q.may_open(now=1030.0)['open'] is False and 'spacing' in q.may_open(now=1030.0)['reason']
    q.opened(now=1100.0); q.opened(now=1200.0)
    assert 'in the last hour' in q.may_open(now=1300.0)['reason']
    assert q.may_open(now=1000.0 + 3601)['open'] is True


def test_the_free_time_check_offers_pressures_as_candidates_without_starting_anything(tmp_path, monkeypatch):
    import activities, turn_journal, waking_mind, daily_agenda, intentions, continuity_ledger, episodes, predictions, workspace
    for mod, name in ((activities, 'a'), (turn_journal, 't'), (intentions, 'i'), (continuity_ledger, 'l'), (episodes, 'e'), (predictions, 'p')):
        monkeypatch.setattr(mod, 'PATH', tmp_path / f'{name}.sqlite3')
    monkeypatch.setattr(waking_mind, 'is_asleep', lambda: False)
    monkeypatch.setattr(workspace, '_DEFAULT', None)
    monkeypatch.setattr(rs, '_SCHEDULER', None)
    monkeypatch.setattr(rs, '_read_body', lambda: dict(BODY))
    monkeypatch.setattr(rs, '_read_machine', lambda: {})
    monkeypatch.setattr(rs, '_read_cognitive', lambda: {})
    activities.create('Notebook', 'Explore', next_step='Inspect later')
    brain = Mock()
    brain.llm.query_tools.return_value = ('', [{'function': {'name': 'finish_task', 'arguments': '{}'}}])
    result = daily_agenda.step(brain, now=1000.0)
    assert result is not None
    prompt = brain.llm.query_tools.call_args.args[0]
    assert 'These pressures are present' in prompt and 'no need to say anything' in prompt
    w = workspace.default()
    kinds = {c['kind'] for c in w.candidates.values()} | {w.last_selection['focal']['kind']}
    assert 'pressure' in kinds
    assert waking_mind.is_asleep() is False


def test_due_commitment_keeps_current_body_pressure_in_native_choice(tmp_path, monkeypatch):
    import activities, turn_journal, waking_mind, daily_agenda, intentions, continuity_ledger, episodes, predictions, workspace

    for mod, name in ((activities, 'a'), (turn_journal, 't'), (intentions, 'i'),
                      (continuity_ledger, 'l'), (episodes, 'e'), (predictions, 'p')):
        monkeypatch.setattr(mod, 'PATH', tmp_path / f'{name}.sqlite3')
    monkeypatch.setattr(waking_mind, 'is_asleep', lambda: False)
    monkeypatch.setattr(workspace, '_DEFAULT', None)
    monkeypatch.setattr(rs, '_read_body', lambda: dict(BODY))
    monkeypatch.setattr(rs, '_read_machine', lambda: {})
    monkeypatch.setattr(rs, '_read_cognitive', lambda: {})

    goal = intentions.propose('Review the drawing', origin='native', now=900.0)
    intentions.adopt(goal['goal_id'], decision_id='turn-earlier', now=900.0)
    intentions.commit(goal['goal_id'], trigger={'kind': 'time_after', 'seconds': 50},
                      decision_id='turn-earlier', now=900.0)

    brain = Mock()
    brain.llm.query_tools.return_value = ('', [{'function': {'name': 'finish_task', 'arguments': '{}'}}])
    result = daily_agenda.step(brain, now=1000.0)
    assert result is not None
    prompt = brain.llm.query_tools.call_args.args[0]
    assert "condition for 'Review the drawing' was met" in prompt
    assert 'energy is 0.1 (below 0.2) in my body' in prompt
    assert 'sleepPressure is 0.8 (above 0.72) in my body' in prompt
    assert waking_mind.is_asleep() is False
