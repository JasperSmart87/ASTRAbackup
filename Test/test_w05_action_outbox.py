"""W05: durable action lifecycle and ownership reconciliation (T041-T052)."""
import json
from unittest.mock import Mock

import pytest

import action_outbox as ob
import body_telemetry as wire
import continuity_ledger as ledger


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(ob, 'PATH', tmp_path / 'outbox.sqlite3')
    monkeypatch.setattr(ledger, 'PATH', tmp_path / 'ledger.sqlite3')
    monkeypatch.setattr(wire, '_lease', (None, 0))
    monkeypatch.setattr(wire, '_epoch', 0)
    monkeypatch.setattr(wire, '_epoch_owner', None)


LIVE = {'body_live': True, 'publisher_id': 'v1'}


def ask(action='attend', target='ball', **kw):
    base = dict(source='astra_choice', authorisation='native_choice', publisher_id='v1', ownership_epoch=1, expiry_s=30, now=100.0)
    base.update(kw)
    return ob.request(action, target, **base)


def sender_ok(op):
    return {'id': 'vi-1', 'recipient_publisher': 'v1', 'ownership_epoch': 1}


def receipt(command_id, outcome, at, action='attend', target='ball', source='astra_choice', event_id=None):
    return {'event_id': event_id or f'v1:{at}', 'at': at, 'command_id': command_id, 'action': action, 'target': target,
            'source': source, 'outcome': outcome, 'publisher_id': 'v1'}


def history_of(*rows):
    def history(limit=40, command_id=None, since=0, publisher_id=None):
        return [r for r in rows if (command_id is None or r['command_id'] == command_id) and r['at'] >= since]
    return history


# T041 crash before request commit
def test_nothing_is_sent_without_a_durable_request():
    sent = Mock(side_effect=sender_ok)
    with pytest.raises(ob.OutboxError):
        ob.dispatch('req-never-saved', sent, live=LIVE, epoch=1, now=101.0)
    sent.assert_not_called()
    row = ask()
    assert row['status'] == 'queued' and ob.status(row['request_id'])['status'] == 'queued'
    sent.assert_not_called()                                   # request() alone never sends
    assert ledger.snapshot()['pending_actions'][row['request_id']]['status'] == 'queued'


# T042 crash after commit before send
def test_a_queued_request_survives_a_restart_and_is_delivered_under_its_original_id():
    row = ask()
    sent = Mock(side_effect=sender_ok)
    out = ob.recover(sender=sent, live=LIVE, epoch=1, now=110.0)
    assert out['delivered'] == [row['request_id']]
    assert sent.call_args[0][0]['request_id'] == row['request_id']
    after = ob.status(row['request_id'])
    assert after['status'] == 'dispatched' and after['command_id'] == 'vi-1'
    # an expired queued request is marked so, never sent
    old = ask(now=10.0, expiry_s=5)
    sent.reset_mock()
    out = ob.recover(sender=sent, live=LIVE, epoch=1, now=110.0)
    assert out['expired'] == [old['request_id']] and not sent.called
    # with no sender at boot, a live request simply stays queued
    row2 = ask(now=110.0)
    assert ob.recover(now=111.0)['still_queued'] == [row2['request_id']]


# T043 crash after send before acknowledgement
def test_an_unacknowledged_send_is_queried_not_replayed_under_a_new_id():
    row = ask()
    def dies(op):
        raise ConnectionResetError('link dropped after the write')
    out = ob.dispatch(row['request_id'], dies, live=LIVE, epoch=1, now=101.0)
    assert out['status'] == 'unconfirmed' and 'not retried under a new id' in out['reason_last']
    sent = Mock(side_effect=sender_ok)
    ob.recover(sender=sent, live=LIVE, epoch=1, now=102.0)
    sent.assert_not_called()
    # a row that died between the two brackets: candidates are listed, none chosen
    mid = ask(now=103.0)
    ob._transition  # exists
    import sqlite3
    with sqlite3.connect(ob.PATH) as db:
        data = json.loads(db.execute('SELECT data FROM requests WHERE request_id=?', (mid['request_id'],)).fetchone()[0])
        data.update(status='dispatching', dispatch_started_at=103.5)
        db.execute('UPDATE requests SET status=?, data=? WHERE request_id=?', ('dispatching', json.dumps(data), mid['request_id']))
    rows = ob.reconcile(history=history_of(receipt('vi-7', 'dispatched', 104.0), receipt('vi-8', 'dispatched', 104.5, target='palette')), now=105.0)
    r = next(x for x in rows if x['request_id'] == mid['request_id'])
    assert r['status'] == 'unconfirmed' and r['candidate_command_ids'] == ['vi-7'] and r.get('command_id') is None


# T044 crash after effect before receipt
def test_outcome_is_unconfirmed_until_independent_evidence_resolves_it():
    row = ask()
    ob.dispatch(row['request_id'], sender_ok, live=LIVE, epoch=1, now=101.0)
    assert ob.reconcile(row['request_id'], history=history_of(), now=102.0)[0]['status'] == 'dispatched'
    r = ob.reconcile(row['request_id'], history=history_of(receipt('vi-1', 'dispatched', 101.5)), now=102.0)[0]
    assert r['status'] == 'admitted'
    r = ob.reconcile(row['request_id'], history=history_of(receipt('vi-1', 'dispatched', 101.5), receipt('vi-1', 'looked', 103.0)), now=104.0)[0]
    assert r['status'] == 'completed' and r['receipt_event_id'] == 'v1:103.0'
    assert [e['status'] for e in r['lifecycle_events']] == ['queued', 'dispatching', 'dispatched', 'admitted', 'completed']


# T045 publisher takeover fencing
def test_old_epoch_commands_and_reports_cannot_become_canonical_under_the_new_owner():
    p = lambda i: {'publisher': {'id': i}, 'bodySchema': {'measurementVersion': wire.MEASUREMENT_VERSION}}
    a = wire.record(p('first'), Mock(return_value={}), now=100)[1]
    assert a['ownership_epoch'] == 1 and wire.epoch() == 1
    b = wire.record(p('second'), Mock(return_value={}), now=120)[1]        # lease lapsed, new owner
    assert b['ownership_epoch'] == 2
    old_op = {'id': 'vi-old', 'recipient_publisher': 'second', 'ownership_epoch': 1}
    new_op = {'id': 'vi-new', 'recipient_publisher': 'second', 'ownership_epoch': 2}
    assert wire.routed_intents([old_op, new_op], 'second', now=121) == [new_op]
    assert not wire.record(p('first'), Mock(return_value={}), now=122)[1]['accepted']   # old owner's report refused
    row = ask(ownership_epoch=1, publisher_id='second')
    out = ob.dispatch(row['request_id'], Mock(side_effect=sender_ok), live={'body_live': True, 'publisher_id': 'second'}, epoch=2, now=123.0)
    assert out['status'] == 'rejected' and 'ownership epoch changed' in out['reason_last']


# T046 expired/stale preconditions
@pytest.mark.parametrize('live, epoch, now, phrase', [
    ({'body_live': False, 'publisher_id': 'v1'}, 1, 101.0, 'body is not live'),
    ({'body_live': True, 'publisher_id': 'v2'}, 1, 101.0, 'publisher changed'),
    ({'body_live': True, 'publisher_id': 'v1'}, 3, 101.0, 'ownership epoch changed'),
    ({'body_live': True, 'publisher_id': 'v1'}, 1, 500.0, 'expired'),
])
def test_invalid_current_dependencies_block_dispatch_with_their_actual_reason(live, epoch, now, phrase):
    row = ask()
    sent = Mock(side_effect=sender_ok)
    out = ob.dispatch(row['request_id'], sent, live=live, epoch=epoch, now=now)
    assert phrase in out['reason_last'] and out['status'] in ('rejected', 'expired')
    sent.assert_not_called()


# T047 exact historical status
def test_intervening_automatic_actions_do_not_overwrite_an_earlier_saved_result():
    row = ask()
    ob.dispatch(row['request_id'], sender_ok, live=LIVE, epoch=1, now=101.0)
    done = ob.reconcile(row['request_id'], history=history_of(receipt('vi-1', 'looked', 103.0)), now=104.0)[0]
    assert done['status'] == 'completed'
    later = history_of(receipt('vi-1', 'looked', 103.0), receipt('auto-9', 'refused', 110.0, source='body_automatic'),
                       receipt('vi-1', 'refused', 111.0))
    again = ob.reconcile(row['request_id'], history=later, now=112.0)[0]
    assert again['status'] == 'completed' and again['receipt_event_id'] == 'v1:103.0'


# T048 read-only purity
def test_reads_never_dispatch_or_change_a_row():
    row = ask()
    before = ob.status(row['request_id'])
    ob.recent(); ob.pending(); ob.status('req-nope')
    assert ob.status(row['request_id']) == before and before['status'] == 'queued'


# T049 authorship preserved
def test_native_user_automatic_delegated_and_safety_acts_stay_distinguishable():
    rows = [ask(source=s, authorisation=a) for s, a in (('astra_choice', 'native_choice'), ('user', 'jasper'),
                                                       ('body_automatic', 'reflex'), ('delegated', 'req-parent'),
                                                       ('safety_controller', 'stop_rule'))]
    assert {r['source'] for r in ob.recent()} == {'astra_choice', 'user', 'body_automatic', 'delegated', 'safety_controller'}
    assert {r['authorisation'] for r in rows} == {'native_choice', 'jasper', 'reflex', 'req-parent', 'stop_rule'}
    with pytest.raises(ob.OutboxError):
        ask(source='the_model_said_so')


# T050 stop bypasses model
def test_a_stop_has_its_own_measured_path_and_no_model():
    import ast
    from pathlib import Path
    src = Path(ob.__file__).read_text(encoding='utf-8')
    names = {n.names[0].name.split('.')[0] for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Import)}
    names |= {n.module.split('.')[0] for n in ast.walk(ast.parse(src)) if isinstance(n, ast.ImportFrom) and n.module}
    assert not (names & {'llm', 'brain', 'local_architect', 'dream', 'memory_agent'})
    sent = Mock(return_value={'id': 'vi-stop', 'recipient_publisher': 'v1'})
    row = ob.stop('hands off', source='user', sender=sent)
    assert row['status'] == 'dispatched' and row['model_involved'] is False and row['send_ms'] >= 0
    assert sent.call_args[0][0]['op'] == 'stop' and row['command_id'] == 'vi-stop'
    assert row['action'] == 'stop' and row['preconditions']['same_publisher'] is None


# T051 rest and speech independence
def test_motor_restrictions_during_rest_do_not_erase_authorised_speech():
    assert ob.blocked_by_rest('approach') and ob.blocked_by_rest('pose')
    assert not ob.blocked_by_rest('say')
    from pathlib import Path
    vessel = (Path(ob.__file__).parent / 'static' / 'js' / 'astra_vessel_glb.mjs').read_text(encoding='utf-8')
    assert "cancelWhere(op => op.op !== 'say' && op.op !== 'wait')" in vessel      # rest cancels motor ops only
    assert 'cancelWhere(q => q.op !== "say" && q.op !== "wait")' in vessel        # so does stop


# T052 unknown command lookup
def test_unknown_ids_are_unknown_and_candidates_are_not_selected():
    a = ask(); b = ask(now=101.0)
    out = ob.status('req-')
    assert out['found'] is False and out['status'] == 'unknown'
    assert set(out['candidate_request_ids']) == {a['request_id'], b['request_id']}
    assert 'does not prove' in out['interpretation']
    assert ob.status('zzz')['candidate_request_ids'] == []


def test_world_state_command_goes_through_the_outbox(monkeypatch):
    import world_state
    monkeypatch.setattr(world_state, 'PATH', ob.PATH.with_name('world.sqlite3'))
    monkeypatch.setattr(world_state, 'snapshot', lambda: {'body_live': True, 'publisher_id': 'v1',
                                                          'objects': [{'id': 'ball', 'distance_m': 2}]})
    wire._lease = ('v1', 0); wire._epoch = 1; wire._epoch_owner = 'v1'
    response = Mock()
    response.read.return_value = json.dumps({'intents': [{'id': 'vi-77', 'recipient_publisher': 'v1', 'ownership_epoch': 1}]}).encode()
    response.__enter__ = Mock(return_value=response); response.__exit__ = Mock(return_value=False)
    posted = []
    def urlopen(req, timeout=None):
        posted.append(json.loads(req.data)); return response
    monkeypatch.setattr('urllib.request.urlopen', urlopen)
    monkeypatch.setattr(world_state.time, 'monotonic', Mock(side_effect=[100, 111]))
    result = world_state.command('attend', 'ball')
    assert posted[0]['op'] == 'attend' and posted[0]['request_id'].startswith('req-') and posted[0]['hold'] == 15
    assert result['command']['command_id'] == 'vi-77' and result['command']['request_id'] == posted[0]['request_id']
    row = ob.status(posted[0]['request_id'])
    assert row['status'] == 'dispatched' and row['command_id'] == 'vi-77'
    # a not-live body refuses at dispatch, and the refusal names the reason
    monkeypatch.setattr(world_state, 'snapshot', lambda: {'body_live': False, 'publisher_id': 'v1', 'objects': [{'id': 'ball', 'distance_m': 2}]})
    with pytest.raises(ValueError, match='not live'):
        world_state.command('attend', 'ball')
