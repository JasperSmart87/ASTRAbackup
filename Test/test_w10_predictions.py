"""W10: predictive learning and revisable self-model (T081-T086)."""
import pytest

import continuity_ledger as ledger
import predictions as pr


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(pr, 'PATH', tmp_path / 'predictions.sqlite3')
    monkeypatch.setattr(ledger, 'PATH', tmp_path / 'ledger.sqlite3')


SCOPE = {'publisher_id': 'v1', 'measurement_version': 6, 'target': 'energy'}


def outcome(value, at, **kw):
    return {'value': value, 'observed_time': at, 'publisher_id': 'v1', 'measurement_version': 6, 'target': 'energy', 'event_id': f'o{at}', **kw}


# T081 pre-outcome timestamp
def test_a_prediction_must_exist_before_its_outcome_evidence():
    p = pr.register(target='energy', expected=0.6, tolerance=0.1, horizon_s=600, condition_or_action_id='rest-1', scope=SCOPE, now=100.0)
    assert p['comparison_status'] == 'pending' and p['created_at'] == 100.0
    with pytest.raises(pr.PredictionError, match='predates'):
        pr.resolve(p['prediction_id'], outcome(0.6, 99.0))
    assert pr.predictions()[0]['comparison_status'] == 'pending'
    assert pr.resolve(p['prediction_id'], outcome(0.62, 500.0))['comparison_status'] == 'supported'


# T082 unknown endpoint scoring
def test_an_unmeasured_endpoint_leaves_the_prediction_unresolved_not_successful():
    p = pr.register(target='energy', expected={'min': 0.5, 'max': 0.8}, horizon_s=600, condition_or_action_id='rest-2', scope=SCOPE, now=100.0)
    r = pr.resolve(p['prediction_id'], outcome(None, 500.0))
    assert r['comparison_status'] == 'unknown' and 'not substituted' in r['resolution']['reason']
    r = pr.resolve(p['prediction_id'], outcome(0.7, 600.0))            # a later measured endpoint can still settle it
    assert r['comparison_status'] == 'supported' and r['resolution']['error'] == 0.0
    r2 = pr.resolve(pr.register(target='energy', expected=0.5, horizon_s=10, condition_or_action_id=None, scope=SCOPE, now=1.0)['prediction_id'],
                    {'value': 0.5, 'observed_time': None})
    assert r2['comparison_status'] == 'unknown'


# T083 compatible comparison
def test_version_publisher_scope_and_horizon_must_permit_the_comparison():
    p = pr.register(target='energy', expected=0.6, tolerance=0.05, horizon_s=100, condition_or_action_id='rest-3', scope=SCOPE, now=100.0)
    r = pr.resolve(p['prediction_id'], outcome(0.6, 150.0, publisher_id='v2', measurement_version=5))
    assert r['comparison_status'] == 'incomparable'
    assert any('publisher_id differs' in x for x in r['resolution']['reasons']) and any('measurement_version differs' in x for x in r['resolution']['reasons'])
    q = pr.register(target='energy', expected=0.6, tolerance=0.05, horizon_s=100, condition_or_action_id='rest-4', scope=SCOPE, now=100.0)
    r = pr.resolve(q['prediction_id'], outcome(0.6, 250.0))
    assert r['comparison_status'] == 'incomparable' and 'outside the horizon' in r['resolution']['reasons'][0]
    s = pr.register(target='energy', expected=0.6, tolerance=0.05, horizon_s=100, condition_or_action_id='rest-5', scope=SCOPE, now=100.0)
    r = pr.resolve(s['prediction_id'], outcome(0.9, 150.0))
    assert r['comparison_status'] == 'contradicted' and r['resolution']['error'] == pytest.approx(0.3)
    assert 'does not establish cause' in r['resolution']['note']


# T084 held-out prediction
def test_a_declared_baseline_and_held_out_set_separate_fitting_from_evaluated_improvement():
    L = pr.TableLearner('demo')
    assert L.evaluate()['claims_learning'] is False
    for i in range(20):
        L.observe('lying', 0.010 + (0.001 if i % 2 else -0.001), at=float(i), source_id=f'a{i}')
        L.observe('sitting', 0.002 + (0.0005 if i % 2 else -0.0005), at=float(i) + 0.5, source_id=f'b{i}')
    ev = L.evaluate(holdout_fraction=0.3)
    assert ev['evaluated'] and ev['baseline'] == 'constant: training global mean' and ev['held_out_n'] == 12 and ev['train_n'] == 28
    assert ev['claims_learning'] is True and ev['mae_model'] < ev['mae_baseline']
    N = pr.TableLearner('noise')
    import random
    rng = random.Random(3)
    for i in range(30):
        N.observe('k' if i % 2 else 'j', rng.uniform(0, 1), at=float(i), source_id=f'n{i}')
    ev2 = N.evaluate()
    assert ev2['evaluated'] and 'no learning is claimed' in ev2['note'] or ev2['claims_learning'] is True


# T085 history-specific regularity
def test_a_regularity_is_learned_from_the_branch_history_not_a_provided_answer():
    rows = []
    for i in range(6):
        rows.append({'episode_id': f'ep-{i}', 'kind': 'timed_rest', 'coverage': {'lying_counted_seconds': 100.0},
                     'last_actual_values_by_channel': {'energy': {'value': 0.5 + 0.02 * i}}, 'comparison': {'energy_comparable': True},
                     'baseline_energy': 0.0, 'bounds': {'observed_posture': {'baseline': 'standing'}}, 'started': float(i)})
    rows.append({'episode_id': 'ep-x', 'kind': 'timed_rest', 'coverage': {'lying_counted_seconds': 0}, 'last_actual_values_by_channel': {'energy': {'value': 0.9}},
                 'comparison': {'energy_comparable': True}, 'baseline_energy': 0.0, 'bounds': {}, 'started': 9.0})     # no lying: not a data point
    rows.append({'episode_id': 'ep-y', 'kind': 'timed_rest', 'coverage': {'lying_counted_seconds': 50}, 'last_actual_values_by_channel': {'energy': {'value': None}},
                 'comparison': {'energy_comparable': False}, 'baseline_energy': 0.0, 'bounds': {}, 'started': 10.0})   # unmeasured: not a data point
    out = pr.learn_from_rest_episodes(rows)
    assert out == {'learner': pr.REST_LEARNER, 'observations_added': 6, 'total': 6}
    second = pr.learn_from_rest_episodes(rows)
    assert second == {'learner': pr.REST_LEARNER, 'observations_added': 0, 'total': 6}
    L = pr.TableLearner(pr.REST_LEARNER)
    fitted = L.fit(note='from rests')
    if second['observations_added']:
        L.fit(note='unnecessary duplicate refit')
    assert [v['version'] for v in L.versions()] == [1]
    p = L.predict('standing')
    assert p['basis'] == 'cell standing' and p['value'] == pytest.approx(0.0055, abs=0.0005) and p['version'] == 1
    assert L.predict('unknown')['basis'].startswith('global mean')


# T086 learning rollback
def test_previous_parameters_can_be_restored_without_deleting_observations():
    L = pr.TableLearner('rb')
    for i in range(5):
        L.observe('k', 1.0, at=float(i), source_id=f's{i}')
    v1 = L.fit(note='first')
    for i in range(5, 10):
        L.observe('k', 3.0, at=float(i), source_id=f's{i}')
    v2 = L.fit(note='second')
    assert (v1['version'], v2['version']) == (1, 2) and L.predict('k')['value'] == 2.0
    back = L.rollback(1)
    assert back['version'] == 1 and L.predict('k')['value'] == 1.0
    assert len(L.observations()) == 10 and [v['version'] for v in L.versions()] == [1, 2]
    with pytest.raises(pr.PredictionError):
        L.rollback(7)
    c = pr.claim('my reserve returns about this fast when I lie down', parameters={'rate': 0.0055}, evidence_ids=['ep-1'])
    c = pr.revise_claim(c['claim_id'], parameters={'rate': 0.009}, evidence_ids=['ep-7'], note='the bed changed it')
    assert c['version'] == 2 and c['evidence_ids'] == ['ep-1', 'ep-7']
    c = pr.rollback_claim(c['claim_id'], 1)
    assert c['version'] == 3 and c['parameters'] == {'rate': 0.0055} and c['evidence_ids'] == ['ep-1', 'ep-7'] and len(c['history']) == 3


def test_report_carries_the_critic_as_a_documented_result(tmp_path):
    r = pr.report()
    assert set(r) == {'predictions', 'rest_learner', 'self_claims', 'critic'}
    assert 'available' in r['critic']
    s = pr.critic_status(state_path=str(tmp_path / 'critic.json'))
    assert s['available'] is True and s['beats_baseline'] is None and s['resolutions'] == 0


def test_rest_forecast_uses_a_near_endpoint_observation_and_leaves_intermediate_or_interrupted_rest_unknown():
    def forecast(identity):
        return pr.register(target='energy', expected={'min': 0.45, 'max': 0.55}, horizon_s=240,
                           condition_or_action_id=f'rest:{identity}', scope=SCOPE, now=100.0)

    def rest(identity, *, status='timer_elapsed', observed_at=218.0, lying=112.0, comparable=True):
        return {'id': identity, 'started_at': 100.0, 'planned_until': 220.0, 'ended_at': 220.0,
                'status': status, 'lying_observed_s': lying,
                'comparison': {'energy_comparable': comparable},
                'latest': {'energy': 0.5, 'energy_at': observed_at, 'at': observed_at,
                           'publisher_id': 'v1', 'measurement_version': 6}}

    good = forecast('good')
    early = forecast('early')
    stopped = forecast('stopped')
    changed = forecast('changed')
    resolved = pr.resolve_rest_predictions([
        rest('good'), rest('early', observed_at=160.0, lying=55.0),
        rest('stopped', status='interrupted'), rest('changed', comparable=False)])
    by_id = {r['prediction_id']: r for r in resolved}
    assert by_id[good['prediction_id']]['comparison_status'] == 'supported'
    for item in (early, stopped, changed):
        p = by_id[item['prediction_id']]
        assert p['comparison_status'] == 'unknown'
        assert 'intermediate reading is not substituted' in p['resolution']['reason']
    assert 'interrupted' in by_id[stopped['prediction_id']]['resolution']['reason']
    assert pr.resolve_rest_predictions([
        rest('early', observed_at=160.0, lying=55.0), rest('stopped', status='interrupted'),
        rest('changed', comparable=False)]) == []  # no duplicate unresolved result


def test_old_rest_success_is_labeled_unverified_in_the_native_view_without_rewriting_the_record():
    old = pr.register(target='energy', expected=0.5, horizon_s=600,
                      condition_or_action_id='rest:old', scope=SCOPE, now=100.0)
    pr.resolve(old['prediction_id'], outcome(0.5, 150.0))
    view = pr.rest_learning_view()['recent_forecasts'][0]
    assert view['status'] == 'legacy_unverified'
    assert view['comparison_rule'] == 'legacy_latest_sample_may_be_intermediate'
    assert view['result'] is None
    assert pr.predictions()[0]['comparison_status'] == 'supported'  # archival row untouched


def test_rest_learning_evidence_reaches_the_native_tool_history_without_directing_her_choice():
    import json
    from unittest.mock import Mock
    import daily_tools
    import memory_agent
    import body_sense
    import recovery_memory

    learner = pr.TableLearner(pr.REST_LEARNER)
    for i in range(8):
        learner.observe('standing', 0.003, at=float(i), source_id=f's{i}')
        learner.observe('sitting', 0.001, at=float(i) + 0.5, source_id=f't{i}')
    learner.fit(note='measured episodes')
    view = pr.rest_learning_view()
    assert {e['starting_posture'] for e in view['estimates']} == {'standing', 'sitting'}
    assert view['held_out']['evaluated'] is True

    from pytest import MonkeyPatch
    with MonkeyPatch.context() as patch:
        patch.setattr(body_sense, 'read', lambda: {'skeletal': {'available': False}, 'internal': {'available': False}})
        patch.setattr(recovery_memory, 'recent', lambda limit=1: [])
        raw = daily_tools.execute('read_body', {'detail': 'recovery'})
    assert raw['rest_learning']['estimates'] == view['estimates']

    model = Mock()
    model.query_tools.side_effect = [
        ('', [{'function': {'name': 'read_body', 'arguments': json.dumps({'detail': 'recovery'})}}]),
        ('', [{'function': {'name': 'finish_task', 'arguments': '{}'}}])]

    def execute(name, args):
        return raw if name == 'read_body' else {}

    _, receipts = memory_agent.run(model, 'Quiet time. Decide whether to rest or stop.', max_rounds=2,
        daily={'schema': daily_tools.SCHEMA, 'execute': execute, 'autonomous': True})
    assert receipts[0]['arguments']['action'] == 'read_body'
    history = model.query_tools.call_args_list[1].kwargs['history']
    tool_content = [json.loads(message['content'])['result'] for message in history if message['role'] == 'tool']
    assert tool_content[0]['rest_learning']['estimates'] == view['estimates']
    assert 'not a current sensation' in tool_content[0]['rest_learning']['meaning']
