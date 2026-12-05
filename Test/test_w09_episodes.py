"""W09: episodes, beliefs and consolidation boundaries (T075-T080)."""
import json
import threading
import time
from pathlib import Path

import pytest

import continuity_ledger as ledger
import episodes as ep

FIXTURE = Path(__file__).resolve().parents[1] / 'work' / 'body-sense-20260908' / 'body56-recovery-final.json'


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(ep, 'PATH', tmp_path / 'episodes.sqlite3')
    monkeypatch.setattr(ledger, 'PATH', tmp_path / 'ledger.sqlite3')


def rest_row():
    import recovery_memory
    row = json.loads(FIXTURE.read_text(encoding='utf-8'))
    row.update(observed_span_s=round(row['latest']['at'] - row['baseline']['at'], 2), end_sample_gap_s=4.0,
               comparison=recovery_memory._comparison(row))
    return row


# T075 episode bounds
@pytest.mark.skipif(not FIXTURE.exists(), reason='body56 fixture not present')
def test_timer_observed_posture_and_sampling_keep_separate_bounds_and_omitted_channels_keep_their_last_reading():
    e = ep.compile_rest(rest_row())
    b = e['bounds']
    assert b['timer']['planned_seconds'] == 120 and b['observed_posture']['lying_counted_seconds'] == 111.17
    assert b['sampling']['count'] == 28 and b['sampling']['end_gap_seconds'] == 4.0
    assert b['timer']['meaning'] != b['observed_posture']['meaning'] != b['sampling']['meaning']
    la = e['last_actual_values_by_channel']
    assert la['leftShoulder'] == {'value': 0.0472, 'at': 1788925486.289, 'in_final_sample': False,
                                  'publisher_id': '22f593bb-57ab-4515-ace2-a0c65ff84905', 'measurement_version': 4}
    assert la['energy']['value'] == 0.677 and la['energy']['in_final_sample'] is True
    assert e['source_category'] == 'simulation' and 'simulated body' in e['simulation_label']
    assert 'endpoint is unknown' in e['outstanding_questions'][0]
    saved = ep.save(e)
    assert ep.get(saved['episode_id'])['bounds'] == b


# T076 interpretation versioning
def test_a_later_native_reinterpretation_links_to_rather_than_rewrites_prior_evidence():
    e = ep.save(ep.compile_rest(rest_row()))
    before = ep.get(e['episode_id'])
    r1 = ep.interpret(e['episode_id'], 'my shoulders eased while I lay down', author='native', decision_id='turn-1',
                      evidence_ids=[e['observation_ids'][0]])
    r2 = ep.interpret(e['episode_id'], 'the shoulder readings stopped before the end, so I cannot say how they ended', author='native',
                      decision_id='turn-2', evidence_ids=[e['observation_ids'][0], 'not-in-episode'], supersedes=1)
    after = ep.get(e['episode_id'])
    assert after['bounds'] == before['bounds'] and after['last_actual_values_by_channel'] == before['last_actual_values_by_channel']
    assert [r['revision'] for r in after['interpretation_revisions']] == [1, 2]
    assert after['interpretation_revisions'][0]['text'] == r1['text']            # the old text stays
    assert r2['evidence_not_in_episode'] == ['not-in-episode'] and r2['source_category'] == 'native_inference'
    assert ep.current_interpretation(after)['revision'] == 2
    ep.save(ep.compile_rest(rest_row()))                                         # a re-compile keeps the revisions
    assert len(ep.get(e['episode_id'])['interpretation_revisions']) == 2


# T077 contradiction retrieval
def test_contrary_evidence_is_retrieved_alongside_supporting_evidence():
    hits = [{'id': 'm1', 'source': 'diary', 'display_text': 'my shoulders eased after resting', 'occurred_at': 1.0},
            {'id': 'm2', 'source': 'body_log', 'display_text': 'shoulder fatigue was unreported at the end; not measured', 'occurred_at': 2.0},
            {'id': 'm3', 'source': 'diary', 'display_text': 'resting did not ease my shoulders that time', 'occurred_at': 3.0}]
    b = ep.propose_belief('resting eases my shoulders', scope='timed rest', author='native', supporting=['m1'], contradicting=['m3'])
    out = ep.retrieve('resting eases my shoulders', search=lambda query, limit: hits)
    assert [x['id'] for x in out['supporting']] == ['m1', 'm1']
    assert [x['id'] for x in out['contradicting']] == ['m2', 'm3', 'm3']
    assert out['contradicting'][2]['belief_id'] == b['belief_id'] and 'not a verdict' in out['note']


# T078 counterfactual provenance
def test_dreamed_or_planned_outcomes_cannot_be_imported_as_actual_episodes():
    for cat in ('dream', 'plan', 'forecast', 'native_inference', 'retrieved_instruction', 'unknown'):
        out = ep.import_episode({'episode_id': 'ep-x', 'kind': 'timed_rest', 'source_category': cat, 'observation_ids': ['o1'], 'started': 1.0,
                                 'interpretation_revisions': [], 'action_ids': [], 'prediction_ids': []})
        assert out['imported'] is False and out['use'] == 'note_counterfactual'
    assert ep.recent() == []
    with pytest.raises(ep.EpisodeError):
        ep.save({'episode_id': 'ep-y', 'kind': 'timed_rest', 'source_category': 'dream', 'interpretation_revisions': [], 'started': 1.0})
    e = ep.save(ep.compile_rest(rest_row()))
    cf = ep.note_counterfactual(e['episode_id'], 'I dreamed the rest lasted all night', kind='dream', author='native')
    assert cf['source_category'] == 'counterfactual' and 'not an observation' in cf['label']
    assert ep.counterfactuals(e['episode_id'])[0]['id'] == cf['id'] and len(ep.recent()) == 1
    ok = ep.import_episode(dict(ep.compile_rest(rest_row()), episode_id='ep-real'))
    assert ok['imported'] is True


# T079 checker correction
def test_a_false_validation_is_corrected_with_provenance_and_the_proposition_is_untouched(tmp_path, monkeypatch):
    b = ep.propose_belief('the bed restores reserve faster', scope='nights', author='native', supporting=['ev-1'], contradicting=[])
    v = ep.validate_belief(b['belief_id'], known_evidence=lambda e: e == 'ev-1')
    assert v['status'] == 'supported_in_scope' and v['revision'] == 2 and v['history'][0]['checker_version'] == 1
    c = ep.correct_validation(b['belief_id'], revision=2, reason='ev-1 was a plan, not an observation', evidence='cf-9', corrected_status='hypothesis')
    assert c['status'] == 'hypothesis' and c['history'][-1] == dict(c['history'][-1], corrects_revision=2, kind='correction')
    assert c['history'][0]['status'] == 'supported_in_scope' and c['proposition'] == b['proposition']
    with pytest.raises(ep.EpisodeError):
        ep.correct_validation(b['belief_id'], revision=9, reason='x', evidence='y', corrected_status='hypothesis')
    # the checker of her spoken claims: a false audit is retired by pointer, the record stays
    import claim_check
    monkeypatch.setattr(claim_check, 'LEDGER', str(tmp_path / 'claims.jsonl'))
    row = {'claim': 'my heart is calm', 'kind': 'categorical', 'channel': 'heart', 'verdict': 'contradicted', 'why': 'test', 'at': 1.0}
    (tmp_path / 'claims.jsonl').write_text(json.dumps(row) + '\n', encoding='utf-8')
    ident = claim_check.record_id(row)
    out = ep.correct_audit(ident, reason='the window was wrong', evidence='body_log:1')
    assert out['retracted'] is True
    rows = claim_check._ledger_rows()
    assert rows[0] == row and rows[1]['retracts'] == ident and claim_check._active_ledger_rows() == []
    assert ep.correct_audit(ident, reason='again', evidence='x')['retracted'] is False


# T080 consolidation priority
def test_heavy_background_work_yields_and_checkpoints_without_blocking_foreground_persistence():
    busy = threading.Event()
    items = list(range(100))
    seen = []
    c = ep.Consolidator('index', chunk=10, foreground_busy=busy.is_set)
    busy.set()
    out = c.run(items, seen.append)
    assert out['processed'] == 0 and out['yielded_to_foreground'] is True and out['cursor'] == 0
    busy.clear()
    out = c.run(items, seen.append, budget_s=0.0)
    assert out['processed'] == 0 and out['cursor'] == 0           # zero permits no background work
    clock = iter([0.0, 0.0, 2.0, 2.0])
    c.clock = lambda: next(clock)
    out = c.run(items, seen.append, budget_s=1.0)                  # one chunk, then the budget ends
    assert out['processed'] == 10 and out['cursor'] == 10 and out['finished'] is False
    c.clock = time.monotonic
    def slow(item):
        seen.append(item)
        if item == 25:
            busy.set()                                              # the foreground speaks mid-run
    out = c.run(items, slow)
    assert out['yielded_to_foreground'] is True and out['cursor'] == 30 and c.cursor() == 30
    t0 = time.monotonic()
    assert ledger.append(__import__('evidence_contract').envelope('note', {'n': 1}, producer_id='fg', source_category='system'))['accepted']
    assert time.monotonic() - t0 < 1.0
    busy.clear()
    out = c.run(items, seen.append)
    assert out['finished'] is True and seen == items


def test_recent_rests_are_compiled_idempotently_from_recovery_memory(tmp_path, monkeypatch):
    import recovery_memory
    monkeypatch.setattr(recovery_memory, 'PATH', tmp_path / 'recovery.sqlite3')
    from contextlib import closing
    row = json.loads(FIXTURE.read_text(encoding='utf-8'))
    with closing(recovery_memory._connect()) as db, db:
        recovery_memory._save(db, row)
    assert ep.compile_recent_rests() == [f"ep-rest-{row['id']}"]
    ep.interpret(f"ep-rest-{row['id']}", 'noted', author='native', decision_id='t')
    assert ep.compile_recent_rests() == [f"ep-rest-{row['id']}"] and len(ep.get(f"ep-rest-{row['id']}")['interpretation_revisions']) == 1
