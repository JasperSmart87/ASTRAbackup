"""W15: pilot, sealed evaluation and longitudinal evidence (T111-T114)."""
import pytest

import continuity_ledger as ledger
import pilot as pl


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(ledger, 'PATH', tmp_path / 'ledger.sqlite3')


def proto():
    return pl.seal_protocol(
        endpoints=[{'name': 'pulse_alive', 'measure': 'ticks advance across the window', 'success_rule': 'ticks strictly increase between samples'},
                   {'name': 'reserve_rate', 'measure': 'reserve per counted lying second', 'success_rule': 'within the learner band'}],
        sample_design={'episodes': 4, 'conditions': ['baseline', 'ablated'], 'window_s': 600},
        exclusions=['vessel page closed for the whole episode', 'process restarted mid-episode'],
        analysis={'within_episode': 'last', 'test': 'paired difference by episode'}, owner='jasper', now=100.0)


# T111 frozen protocol
def test_protocol_content_is_fixed_without_inventing_prior_outcome_timing():
    p = proto()
    assert p['sealed_at'] == 100.0 and p['outcomes_seen_before_seal'] is None and pl.protocol_intact(p)
    assert p['timing_status'] == 'unknown'
    changed = dict(p, exclusions=p['exclusions'] + ['she was slow that day'])
    assert pl.protocol_intact(changed) is False
    with pytest.raises(pl.PilotError):
        pl.Registry(changed)
    with pytest.raises(pl.PilotError):
        pl.seal_protocol(endpoints=[{'name': 'x'}], sample_design={}, exclusions=[], analysis={}, owner='jasper')
    assert ledger.snapshot()['event_counts']['protocol'] == 1


# T112 complete denominators
def test_all_attempted_episodes_and_technical_failures_are_accounted_for():
    r = pl.Registry(proto())
    r.attempt('e1', condition='baseline', started_at=1.0); r.complete('e1', outcome={'pulse_alive': 1}, trace=['ledger:1'])
    r.attempt('e2', condition='baseline', started_at=2.0); r.technical_failure('e2', reason='state route timed out', trace=['fetch:2'])
    r.attempt('e3', condition='ablated', started_at=3.0); r.exclude('e3', rule='process restarted mid-episode')
    r.attempt('e4', condition='ablated', started_at=4.0); r.ambiguous('e4', why='ticks advanced but a probe stalled', trace=['ledger:9'])
    r.attempt('e5', condition='ablated', started_at=5.0)
    with pytest.raises(pl.PilotError):
        r.exclude('e5', rule='she was slow that day')                       # not a sealed rule
    with pytest.raises(pl.PilotError):
        r.attempt('e1', condition='baseline', started_at=9.0)
    d = r.denominators()
    assert d['attempted_total'] == 5 and d['accounted'] is True
    assert d['by_status'] == {'attempted': 1, 'completed': 1, 'technical_failure': 1, 'excluded': 1, 'ambiguous': 1}
    assert d['by_condition']['ablated']['excluded'] == 1 and d['by_condition']['baseline']['technical_failure'] == 1


# T113 episode-level inference
def test_frames_and_correlated_prompts_are_not_independent_episodes():
    r = pl.Registry(proto())
    r.attempt('e1', condition='baseline', started_at=1.0, samples=[{'reserve_rate': 0.004}, {'reserve_rate': 0.005}, {'reserve_rate': 0.006}])
    r.complete('e1', outcome={}, trace=['ep-rest-1'])
    r.attempt('e2', condition='baseline', started_at=2.0)
    for v in (0.010, 0.011, 0.012, 0.013, 0.014, 0.015, 0.016, 0.017, 0.018, 0.019):
        r.add_sample('e2', {'reserve_rate': v})
    r.complete('e2', outcome={}, trace=['ep-rest-2'])
    r.attempt('e3', condition='baseline', started_at=3.0); r.technical_failure('e3', reason='x', trace=['t'])
    out = r.episode_level('reserve_rate')
    assert out['n_episodes'] == 2 and out['frames_collapsed_total'] == 13 and out['rule'] == 'last'
    assert out['per_episode']['e1'] == {'value': 0.006, 'frames_collapsed': 3} and out['per_episode']['e2']['value'] == 0.019
    assert out['mean'] == pytest.approx(0.0125) and 'collapsed, not counted' in out['note']


# T114 functional versus philosophical report
def test_mechanical_native_developmental_and_consciousness_readings_stay_separate():
    r = pl.Registry(proto())
    r.attempt('e1', condition='baseline', started_at=1.0); r.complete('e1', outcome={'pulse_alive': 1}, trace=['ledger:1'])
    rep = pl.report(r, endpoints_results={'pulse_alive': r.episode_level('pulse_alive')},
                    mechanical=[{'claim': 'the pulse ticked every 5 s', 'finding': 'positive', 'trace': ['state:1', 'state:2']},
                                {'claim': 'a probe stalled once', 'finding': 'negative', 'trace': ['state:7']}],
                    native=[{'claim': 'she chose to rest when reserve was low', 'finding': 'unknown', 'trace': ['not run']}],
                    developmental=[], not_run=['held-out native trials'], generated_at=50.0)
    assert set(rep['readings']) == set(pl.READINGS)
    assert [i['claim'] for i in rep['readings']['mechanical']['positive']] == ['the pulse ticked every 5 s']
    assert rep['readings']['native']['ambiguous'][0]['claim'].startswith('she chose') and rep['readings']['developmental'] == {'positive': [], 'negative': [], 'ambiguous': []}
    assert rep['readings']['consciousness']['claim'] is None and 'pass count is a pass count' in rep['readings']['consciousness']['statement']
    assert rep['protocol']['intact'] is True and rep['not_run'] == ['held-out native trials'] and rep['denominators']['attempted_total'] == 1
    with pytest.raises(pl.PilotError):
        pl.report(r, endpoints_results={}, mechanical=[{'claim': 'no trace', 'finding': 'positive'}], native=[], developmental=[], not_run=[])


def test_the_observation_window_keeps_every_sample_including_failed_fetches():
    t = [0.0]
    def clock():
        return t[0]
    def sleep(s):
        t[0] += s
    calls = [0]
    def fetch():
        calls[0] += 1
        if calls[0] == 2:
            raise OSError('route down')
        return {'pulse': {'running': True, 'counts': {'ticks': calls[0] * 6, 'ledger_errors': 0, 'probe_timeouts': 0},
                          'overhead': {'measured': {'tick_wall_ms_max': 12.0}}, 'health': {'chroma': {'status': 'ok'}}},
                'health': {'labels': {'process': {'label': 'ok'}}}, 'ledger': {'state_revision': 10 + calls[0]}, 'pending_requests': [],
                'commissioning': {'storage': {'mode': 'normal'}}}
    w = pl.observe_window(seconds=90, interval_s=30, fetch=fetch, clock=clock, sleep=sleep)
    assert w['sample_count'] == 3 and w['fetch_failures'] == 1 and w['samples'][1]['ok'] is False
    assert w['samples'][2]['ticks'] == 18 and w['samples'][0]['health'] == {'process': 'ok'} and w['ended_at'] == 90.0
