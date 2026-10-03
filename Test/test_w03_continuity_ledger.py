"""W03: durable ledger and consistent snapshots (T025-T034)."""
import copy
import json
import threading
from unittest.mock import Mock

import pytest

import continuity_ledger as ledger
import evidence_contract as ec


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(ledger, 'PATH', tmp_path / 'ledger.sqlite3')


def obs_event(quantity='energy', value=0.5, at=100.0, source='renderer', event_id=None, dedup=None):
    row = ec.observation(quantity, value, units='ratio', source=source, source_category='simulation',
                         observed_time=at, received_time=at + .1, lower=0, upper=1)
    return ec.envelope('observation', row, producer_id=source, source_category='simulation',
                       observed_time=at, received_time=at + .1, event_id=event_id, dedup_key=dedup)


# T025 duplicate event
def test_repeated_delivery_has_one_effect_and_returns_the_original_receipt():
    e = obs_event()
    first = ledger.append(e)
    again = ledger.append(copy.deepcopy(e))
    assert first['accepted'] and first['committed_sequence'] == 1
    assert again == {'accepted': False, 'duplicate': True, 'conflict': False, 'committed_sequence': 1,
                     'committed_at': first['committed_at'], 'reason': 'already delivered; original receipt returned'}
    assert ledger.snapshot()['state_revision'] == 1
    # same producer dedup key under a fresh id is the same delivery too
    third = ledger.append(obs_event(dedup=e['producer_dedup_key']))
    assert third['duplicate'] is True


# T026 conflicting event identifier
def test_reusing_an_id_with_a_different_payload_is_rejected_without_overwrite():
    e = ledger.append(obs_event(event_id='fixed', at=100.0))
    clash = obs_event(event_id='fixed', value=0.9, at=100.0)
    out = ledger.append(clash)
    assert out['conflict'] is True and out['accepted'] is False and out['committed_sequence'] == 1
    stored = ledger.events()[0]
    assert stored['payload']['value_or_null'] == 0.5 and len(ledger.events()) == 1


# T027 atomic transition failure
def test_an_interruption_before_commit_leaves_no_partial_row():
    def boom():
        raise RuntimeError('power cut')
    with pytest.raises(RuntimeError):
        ledger.append(obs_event(), _fail_before_commit=boom)
    assert ledger.events() == [] and ledger.snapshot()['state_revision'] == 0
    assert ledger.append(obs_event())['committed_sequence'] == 1     # the ledger is still usable


# T028 consistent snapshot
def test_readers_see_a_single_committed_revision_not_mixed_fields():
    for i in range(5):
        ledger.append(obs_event(value=i / 10, at=100.0 + i))
    snap = ledger.snapshot()
    assert snap['state_revision'] == 5 and snap['as_of_seq'] == 5
    assert snap['current_observations']['renderer:energy']['value_or_null'] == 0.4
    # a snapshot is a copy: mutating it changes nothing behind it
    snap['current_observations'].clear()
    assert ledger.snapshot()['current_observations']['renderer:energy']['value_or_null'] == 0.4
    # concurrent appends never leave a reader with a revision that lacks its own events
    stop, seen = threading.Event(), []
    def writer():
        i = 10
        while not stop.is_set():
            ledger.append(obs_event(value=0.5, at=200.0 + i)); i += 1
    def reader():
        for _ in range(30):
            s = ledger.snapshot(); seen.append((s['state_revision'], s['as_of_seq']))
    t = threading.Thread(target=writer); t.start()
    reader(); stop.set(); t.join()
    assert all(rev == seq for rev, seq in seen)


# T029 deterministic replay
def test_the_same_accepted_events_rebuild_the_same_versioned_projection():
    ledger.append(obs_event(value=0.2, at=100.0))
    ledger.append(obs_event(value=0.1, at=90.0))          # late: history, not current
    ledger.append(obs_event(quantity='fatigue', value=1.0, at=101.0))
    ledger.bridge_ref('recovery_memory', 'ep-1', note='rest episode')
    live = ledger.snapshot()
    rebuilt = ledger.replay()
    for key in ('state_revision', 'current_observations', 'last_known_observations', 'bridge_refs', 'event_counts'):
        assert live[key] == rebuilt[key]
    assert live['current_observations']['renderer:energy']['value_or_null'] == 0.2
    assert live['last_known_observations']['renderer:energy'][0]['value_or_null'] == 0.1
    assert live['reducer_version'] == ledger.REDUCER_VERSION


# T030 replay has no effects
def test_replay_cannot_dispatch_anything():
    spy = Mock()
    ledger.append(ec.envelope('action_request', {'action_id': 'a1', 'status': 'queued', 'verb': 'sit'},
                              producer_id='architect', source_category='native_inference'), effects=spy)
    assert spy.call_count == 1                                  # live append: effects after commit
    spy.reset_mock()
    state = ledger.replay()
    assert spy.call_count == 0 and 'a1' in state['pending_actions']
    import inspect
    assert 'effects' not in inspect.signature(ledger.replay).parameters
    assert 'effects' not in inspect.signature(ledger.reduce).parameters


def test_effects_run_only_after_commit_and_not_for_duplicates():
    spy = Mock()
    e = obs_event()
    ledger.append(e, effects=spy)
    ledger.append(copy.deepcopy(e), effects=spy)
    assert spy.call_count == 1
    def boom():
        raise RuntimeError('cut')
    with pytest.raises(RuntimeError):
        ledger.append(obs_event(at=300.0), effects=spy, _fail_before_commit=boom)
    assert spy.call_count == 1


# T031 cross-store bridge reconciliation
def test_pending_bridge_writes_are_explicit_retried_idempotently_and_never_claimed_atomic():
    ledger.bridge_write('rest-1', target_store='recovery_memory', op={'insert': {'id': 'rest-1'}})
    b = ledger.snapshot()['pending_bridges']['rest-1']
    assert b['status'] == 'pending' and b['atomic_with_target'] is False
    target = {}
    calls = []
    def flaky(op):
        calls.append(op)
        if len(calls) == 1:
            raise OSError('disk busy')
        target.setdefault(op['insert']['id'], op['insert'])          # idempotent by id
        return op['insert']['id']
    first = ledger.bridge_attempt('rest-1', flaky)
    assert first['done'] is False and 'OSError' in first['error']
    second = ledger.bridge_attempt('rest-1', flaky)
    assert second['done'] is True and second['target_row'] == 'rest-1'
    third = ledger.bridge_attempt('rest-1', flaky)
    assert third == {'ref': 'rest-1', 'done': True, 'already': True} and len(calls) == 2
    b = ledger.snapshot()['pending_bridges']['rest-1']
    assert b['status'] == 'done' and b['attempts'] == 2 and b['atomic_with_target'] is False
    assert ledger.bridge_write('rest-1', target_store='recovery_memory', op={'insert': {'id': 'rest-1'}})['duplicate'] is True


# T032 checkpoint recovery
def test_recovery_includes_events_after_the_latest_checkpoint_without_duplicating_commitments():
    ledger.append(ec.envelope('action_request', {'action_id': 'a1', 'status': 'queued'}, producer_id='architect',
                              source_category='native_inference'))
    ledger.append(obs_event(value=0.3, at=100.0))
    cp = ledger.checkpoint()
    assert cp == {'checkpoint_seq': 2, 'state_revision': 2}
    ledger.append(obs_event(value=0.6, at=101.0))
    ledger.append(ec.envelope('action_request', {'action_id': 'a1', 'status': 'queued'}, producer_id='architect',
                              source_category='native_inference', dedup_key='again'))     # redelivered commitment
    snap = ledger.snapshot()
    assert snap['from_checkpoint_seq'] == 2 and snap['state_revision'] == 4
    assert snap['current_observations']['renderer:energy']['value_or_null'] == 0.6
    assert list(snap['pending_actions']) == ['a1'] and snap['pending_actions']['a1']['event_id'] == ledger.events()[0]['event_id']
    assert snap['pending_actions'] == ledger.replay()['pending_actions']
    # an older reducer's checkpoint is not trusted: rebuild from the start instead
    import sqlite3
    with sqlite3.connect(ledger.PATH) as db:
        db.execute('UPDATE checkpoints SET reducer_version=0')
    assert ledger.snapshot()['from_checkpoint_seq'] == 0 and ledger.snapshot()['state_revision'] == 4


# T033 correction provenance
def test_a_correction_points_at_the_exact_old_item_and_the_original_stays():
    r = ledger.append(obs_event(value=0.5, at=100.0))
    old_id = ledger.events()[0]['event_id']
    ledger.correct(old_id, field='value_or_null', new_value=0.45, reason='unit slip in the sender')
    snap = ledger.snapshot()
    assert snap['corrections'][old_id]['new_value'] == 0.45 and snap['corrections'][old_id]['reason'] == 'unit slip in the sender'
    assert ledger.events()[0]['payload']['value_or_null'] == 0.5          # original untouched
    with pytest.raises(ledger.LedgerError):
        ledger.correct('nope', field='x', new_value=1, reason='?')


# T034 privacy deletion
def test_sensitive_removal_leaves_a_tombstone_and_names_its_backup():
    ledger.append(ec.envelope('native_claim', {'text': 'a private thing'}, producer_id='architect',
                              source_category='native_inference', event_id='priv'))
    ledger.append(obs_event(at=100.0))
    with pytest.raises(ledger.LedgerError):
        ledger.tombstone('priv', reason='requested', backup_reference='')
    ledger.tombstone('priv', reason='requested by Jasper', backup_reference='memory_backups/w00-20260914-181437')
    rows = ledger.events()
    assert rows[0]['payload'] == {'tombstoned': True} and rows[0]['backup_reference'].startswith('memory_backups/')
    assert 'private' not in json.dumps(rows)
    snap = ledger.snapshot()
    assert snap['tombstones']['priv']['reason'] == 'requested by Jasper'
    assert snap['state_revision'] == 2 and snap['current_observations']['renderer:energy']['value_or_null'] == 0.5
    assert ledger.replay()['tombstones'] == snap['tombstones']


def test_invalid_envelopes_are_refused_before_any_write():
    with pytest.raises(ledger.LedgerError):
        ledger.append({'event_id': 'x'})
    assert ledger.events() == []
