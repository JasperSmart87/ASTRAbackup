"""Pilot boundaries exercised only with injected clocks/fetches and ledger calls."""
import copy
import hashlib
import json
import math
from concurrent.futures import ThreadPoolExecutor

import pytest
import pilot as pl


@pytest.fixture(autouse=True)
def no_native_ledger(monkeypatch):
    monkeypatch.setattr(pl, '_ledger', lambda *args: None)


def protocol(**updates):
    args = dict(endpoints=[{'name': 'x', 'measure': 'observed x', 'success_rule': 'x > 0', 'metadata': {'units': 'ms'}}],
                sample_design={'conditions': ['a'], 'episodes': 2}, exclusions=['interrupted'],
                analysis={'within_episode': 'last'}, owner='fixture', now=0)
    args.update(updates)
    return pl.seal_protocol(**args)


def registry():
    r = pl.Registry(protocol())
    r.attempt('e', condition='a', started_at=1)
    return r


def make_report(r, **updates):
    args = dict(endpoints_results={}, mechanical=[], native=[], developmental=[], not_run=[], generated_at=2)
    args.update(updates)
    return pl.report(r, **args)


def test_protocol_copies_nested_input_and_timing_stays_unknown():
    endpoints = [{'name': 'x', 'measure': 'observed', 'success_rule': 'positive', 'metadata': {'units': 'ms'}}]
    design, analysis, exclusions = {'conditions': ['a']}, {'within_episode': 'last', 'rules': ['fixed']}, ['interrupted']
    p = protocol(endpoints=endpoints, sample_design=design, analysis=analysis, exclusions=exclusions, now=100)
    endpoints[0]['metadata']['units'] = 'invented'
    design['conditions'].append('b')
    analysis['rules'].append('changed')
    exclusions.append('post hoc')
    assert pl.protocol_intact(p)
    assert p['endpoints'][0]['metadata']['units'] == 'ms'
    assert p['sample_design']['conditions'] == ['a'] and p['exclusions'] == ['interrupted']
    assert p['outcomes_seen_before_seal'] is None and p['timing_status'] == 'unknown'
    r = pl.Registry(p)
    r.attempt('retrospective', condition='a', started_at=50)
    rep = make_report(r, generated_at=75)
    assert rep['protocol']['timing_status'] == 'unknown' and rep['protocol']['outcomes_seen_before_seal'] is None


def test_valid_legacy_json_protocol_hash_remains_compatible_without_timing_proof():
    p = protocol()
    body = {k: p[k] for k in ('endpoints', 'sample_design', 'exclusions', 'analysis')}
    p['hash'] = hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()
    p['outcomes_seen_before_seal'] = 0
    p.pop('timing_status')
    assert pl.protocol_intact(p)
    assert make_report(pl.Registry(p))['protocol']['outcomes_seen_before_seal'] is None


def test_registry_protocol_input_and_public_snapshots_are_independent():
    p = protocol()
    r = pl.Registry(p)
    p['analysis']['within_episode'] = 'min'
    view = r.protocol
    view['endpoints'][0]['metadata']['units'] = 's'
    row = r.attempt('e', condition='a', started_at=1, samples=[{'x': 1, 'context': {'names': ['original']}}])
    row['samples'][0]['context']['names'].append('injected')
    r.rows[0]['samples'].append({'x': 100})
    assert r.protocol['analysis']['within_episode'] == 'last'
    assert r.protocol['endpoints'][0]['metadata']['units'] == 'ms'
    assert r.rows[0]['samples'] == [{'x': 1, 'context': {'names': ['original']}}]


def test_added_samples_outcomes_and_traces_are_copied_deeply():
    r = registry()
    sample = {'x': 2, 'context': {'source': ['first']}}
    r.add_sample('e', sample)
    sample['context']['source'].append('changed')
    outcome, trace = {'x': 3, 'extra': {'source': ['outcome']}}, ['trace:1']
    returned = r.complete('e', outcome=outcome, trace=trace)
    outcome['extra']['source'].clear()
    trace.clear()
    returned['status_history'][1]['outcome']['extra']['source'].clear()
    assert r.rows[0]['outcome']['extra']['source'] == ['outcome']
    assert r.rows[0]['samples'][0]['context']['source'] == ['first']
    assert r.rows[0]['status_history'][1]['trace'] == ['trace:1']


@pytest.mark.parametrize('operation', ['attempt', 'add_sample', 'complete', 'technical_failure', 'exclude', 'ambiguous',
                                       'denominators', 'episode_level', 'report'])
@pytest.mark.parametrize('field', ['body', 'metadata', 'boolean_timestamp'])
def test_each_mutation_and_report_revalidates_protocol(operation, field):
    r = registry()
    if field == 'body':
        r._protocol['analysis']['within_episode'] = 'min'
    elif field == 'metadata':
        r._protocol['owner'] = 'changed'
    else:
        r._protocol['sealed_at'] = False  # Python equality alone equates this with 0.0.
    calls = {'attempt': lambda: r.attempt('e2', condition='a', started_at=2),
             'add_sample': lambda: r.add_sample('e', {'x': 2}),
             'complete': lambda: r.complete('e', outcome={'x': 2}, trace=['t']),
             'technical_failure': lambda: r.technical_failure('e', reason='failed', trace=['t']),
             'exclude': lambda: r.exclude('e', rule='interrupted'),
             'ambiguous': lambda: r.ambiguous('e', why='unknown', trace=['t']),
             'denominators': r.denominators, 'episode_level': lambda: r.episode_level('x'),
             'report': lambda: make_report(r)}
    with pytest.raises(pl.PilotError):
        calls[operation]()
    assert r.rows[0]['status'] == 'attempted' and r.rows[0]['samples'] == []


def test_reclassification_preserves_all_previous_outcomes_and_traces():
    r = registry()
    r.add_sample('e', {'x': 2})
    r.complete('e', outcome={'x': 2}, trace=['observed:1'])
    r.ambiguous('e', why='confounded', trace=['analysis:2'])
    r.technical_failure('e', reason='later classification', trace=['failure:3'])
    r.exclude('e', rule='interrupted')
    r.complete('e', outcome={'x': 3}, trace=['correction:4'])
    row = r.rows[0]
    assert row['status'] == 'completed' and row['outcome'] == {'x': 3}
    assert [e['status'] for e in row['status_history']] == ['attempted', 'completed', 'ambiguous', 'technical_failure', 'excluded', 'completed']
    assert row['status_history'][1]['outcome'] == {'x': 2} and row['status_history'][1]['trace'] == ['observed:1']
    assert row['samples'] == [{'x': 2}]
    assert r.denominators()['attempted_total'] == 1
    rep = make_report(r)
    assert rep['episodes'][0]['status_history'] == row['status_history']
    rep['episodes'][0]['status_history'].clear()
    assert len(r.rows[0]['status_history']) == 6
    with pytest.raises(pl.PilotError):
        r.add_sample('e', {'x': 99})


@pytest.mark.parametrize('bad', [float('nan'), float('inf'), -float('inf'), 10 ** 400])
def test_nonfinite_evidence_is_rejected_without_partial_mutation(bad):
    r = registry()
    with pytest.raises(pl.PilotError):
        r.add_sample('e', {'nested': {'x': bad}})
    with pytest.raises(pl.PilotError):
        r.complete('e', outcome={'x': bad}, trace=['t'])
    assert r.rows[0]['samples'] == [] and r.rows[0]['status'] == 'attempted'
    with pytest.raises(pl.PilotError):
        make_report(r, endpoints_results={'x': bad})


def test_boolean_and_missing_endpoint_values_are_not_measurements_or_zeros():
    r = registry()
    r.add_sample('e', {'x': True})
    r.add_sample('e', {})
    r.complete('e', outcome={'x': False}, trace=['t'])
    out = r.episode_level('x')
    assert out['n_episodes'] == 0 and out['mean'] is None and out['sd'] is None
    assert out['completed_episodes'] == 1 and out['episodes_without_measurement'] == 1
    assert out['missing_or_invalid_samples'] == 2


def test_extreme_finite_values_produce_no_infinite_summary():
    r = pl.Registry(protocol(analysis={'within_episode': 'mean'}))
    for i, value in enumerate((1.7e308, -1.7e308)):
        r.attempt(str(i), condition='a', started_at=i, samples=[{'x': value}, {'x': value}])
        r.complete(str(i), outcome={}, trace=['t'])
    out = r.episode_level('x')
    assert out['n_episodes'] == 2 and out['mean'] == 0
    assert out['sd'] is None  # The mathematical SD exceeds the finite float range.
    json.dumps(out, allow_nan=False)


def test_report_has_independent_nested_results_and_readings():
    r = registry()
    results = {'x': {'values': [2]}}
    mechanical = [{'claim': 'observed', 'finding': 'positive', 'trace': ['source:1'], 'detail': {'a': [1]}}]
    rep = make_report(r, endpoints_results=results, mechanical=mechanical)
    results['x']['values'].clear()
    mechanical[0]['detail']['a'].clear()
    assert rep['endpoints']['x']['values'] == [2]
    assert rep['readings']['mechanical']['positive'][0]['detail']['a'] == [1]


@pytest.mark.parametrize('bad', ['text', [None], [{'claim': 'x', 'trace': 'fabricated string'}]])
def test_malformed_finding_roots_or_trace_shapes_fail(bad):
    with pytest.raises(pl.PilotError):
        make_report(registry(), mechanical=bad)


@pytest.mark.parametrize('bad', [None, [], {'analysis': {}}, {'endpoints': float('nan')}])
def test_protocol_intact_is_a_safe_predicate_for_malformed_roots(bad):
    assert pl.protocol_intact(bad) is False


@pytest.mark.parametrize('bad', ['unsupported', '', False, 0, []])
def test_analysis_rule_is_validated_at_seal(bad):
    with pytest.raises(pl.PilotError):
        protocol(analysis={'within_episode': bad})


def test_concurrent_attempts_keep_every_row_and_duplicate_identity_is_atomic():
    r = pl.Registry(protocol())
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda i: r.attempt(str(i), condition='a', started_at=i), range(30)))
    assert r.denominators()['attempted_total'] == 30
    def duplicate(_):
        try:
            r.attempt('same', condition='a', started_at=1)
            return True
        except pl.PilotError:
            return False
    with ThreadPoolExecutor(max_workers=4) as pool:
        assert sum(pool.map(duplicate, range(10))) == 1


@pytest.mark.parametrize('seconds,interval', [(-1, 1), (True, 1), (math.nan, 1), (math.inf, 1),
                                             (1, 0), (1, -1), (1, True), (1, math.nan), (1, math.inf)])
def test_invalid_duration_interval_never_fetches_or_sleeps(seconds, interval):
    def forbidden(*args):
        pytest.fail('invalid window activated fetch/clock/sleep')
    with pytest.raises(pl.PilotError):
        pl.observe_window(seconds=seconds, interval_s=interval, fetch=forbidden, clock=forbidden, sleep=forbidden)


def test_stationary_clock_exits_after_one_sample_with_incomplete_window():
    w = pl.observe_window(seconds=5, interval_s=1, fetch=lambda: {}, clock=lambda: 0, sleep=lambda _: None)
    assert w['sample_count'] == 1 and w['termination_reason'] == 'clock_not_advancing'
    assert w['window_completed'] is False and w['observed_seconds'] == 0


@pytest.mark.parametrize('bad,reason', [(-1, 'clock_regressed'), (math.nan, 'clock_invalid'), (True, 'clock_invalid')])
def test_bad_clock_after_sample_keeps_evidence_and_last_valid_time(bad, reason):
    readings = iter([0, bad])
    w = pl.observe_window(seconds=5, fetch=lambda: {}, clock=lambda: next(readings), sleep=lambda _: None)
    assert w['sample_count'] == 1 and w['termination_reason'] == reason
    assert w['ended_at'] == 0 and w['window_completed'] is False


def test_sleep_failure_keeps_sample_and_reports_incomplete_window():
    def fail(_):
        raise OSError('sleep interrupted')
    w = pl.observe_window(seconds=5, fetch=lambda: {}, clock=lambda: 0, sleep=fail)
    assert w['termination_reason'] == 'sleep_failed' and w['sample_count'] == 1 and not w['window_completed']


@pytest.mark.parametrize('payload', [None, [], {'pulse': []}, {'pulse': {'counts': {'ticks': True}}},
                                    {'pulse': {'counts': {'ticks': math.nan}}}, {'pulse': {'counts': {'ticks': -1}}},
                                    {'pending_requests': {}}, {'health': {'labels': {'process': 'ok'}}}])
def test_malformed_fetch_is_retained_as_failed_sample(payload):
    t = [0]
    w = pl.observe_window(seconds=1, interval_s=1, fetch=lambda: payload, clock=lambda: t[0], sleep=lambda s: t.__setitem__(0, t[0] + s))
    assert w['sample_count'] == 1 and w['fetch_failures'] == 1 and w['samples'][0]['ok'] is False
    assert w['window_completed'] is True


def test_missing_measurements_remain_unknown_and_zero_window_does_not_fetch():
    t = [0]
    w = pl.observe_window(seconds=1, interval_s=1, fetch=lambda: {}, clock=lambda: t[0], sleep=lambda s: t.__setitem__(0, t[0] + s))
    assert w['samples'][0]['ticks'] is None and w['samples'][0]['pending_requests'] is None
    w = pl.observe_window(seconds=0, fetch=lambda: pytest.fail('zero duration fetched'), clock=lambda: 3, sleep=lambda _: pytest.fail('zero duration slept'))
    assert w['sample_count'] == 0 and w['window_completed'] is True and w['observed_seconds'] == 0
