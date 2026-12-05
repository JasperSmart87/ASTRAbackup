"""action_outbox.py -- durable action lifecycle and ownership reconciliation (W05).

A request is saved before anything is sent. Dispatch checks the preconditions
fresh (body live, same publisher, same ownership epoch, not expired) and
refuses with the actual reason. The send is bracketed: `dispatching` before,
`dispatched` with the delivery id after. If the process dies between the two,
the row is `unconfirmed` and is never replayed blindly; receipts are queried
by delivery id, and candidates are listed, not chosen. Outcomes come only from
the renderer's own receipts (world_state.body_actions); nothing here invents
completion. A stop request has its own path that never touches the model.

Authority for receipts stays in world_state. This file holds the request side
of the lifecycle and mirrors each transition into the continuity ledger.

Rollback: stop calling dispatch(); reconcile() the pending ids; never feed
this queue back through the legacy route.
"""
from __future__ import annotations

import json
import sqlite3
import sqlite_conn  # sqlitewal_pkg
import threading
import time
import uuid
from contextlib import closing
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

PATH = Path(__file__).with_name('action_outbox.sqlite3')
_LOCK = threading.RLock()

STATUSES = ('proposed', 'authorised', 'queued', 'dispatching', 'dispatched', 'admitted', 'running',
            'completed', 'rejected', 'cancelled', 'superseded', 'expired', 'unconfirmed')
TERMINAL = ('completed', 'rejected', 'cancelled', 'superseded', 'expired')
SOURCES = ('astra_choice', 'body_automatic', 'external_command', 'user', 'delegated', 'safety_controller', 'unknown')
MOTOR_ACTIONS = frozenset(('attend', 'approach', 'take', 'sit', 'lie', 'sleep', 'switch', 'read', 'open', 'close',
                           'use', 'pick', 'write', 'pose', 'interact',
                           'hand_contact', 'touch_self'))   # object_touch_pkg: same commissioning and rest rules as take
SPEECH_ACTIONS = frozenset(('say',))
# What a renderer receipt's outcome means for the request that caused it.
RECEIPT_STATUS = {'requested': 'admitted', 'dispatched': 'admitted', 'unseen': 'running',
                  'started': 'running',
                  'looked': 'completed', 'arrived': 'completed', 'reached': 'completed', 'done': 'completed',
                  'refused': 'rejected', 'missed': 'rejected', 'failed': 'rejected',
                  'cancelled_by_rest': 'cancelled', 'cancelled_by_stop': 'cancelled',
                  # object_touch_pkg: hand_contact / touch_self receipts (only sent when their switches are on)
                  'touched': 'completed', 'short': 'rejected', 'short-of-part': 'rejected', 'impossible': 'rejected'}


class OutboxError(ValueError):
    pass


def _init_schema(db):   # sqlitewal_pkg: once per process (ASTRA_SQLITE_WAL); every open when off
    db.execute('CREATE TABLE IF NOT EXISTS requests (request_id TEXT PRIMARY KEY, created_at REAL NOT NULL, '
               'status TEXT NOT NULL, command_id TEXT, data TEXT NOT NULL)')
    db.execute('CREATE INDEX IF NOT EXISTS requests_status ON requests(status)')


def _connect():
    PATH.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite_conn.connect(PATH, timeout=10, isolation_level=None, init=_init_schema)   # sqlitewal_pkg
    db.row_factory = sqlite3.Row
    return db


def _row(db, request_id) -> Dict[str, Any]:
    r = db.execute('SELECT data FROM requests WHERE request_id=?', (request_id,)).fetchone()
    if not r:
        raise OutboxError('no such request')
    return json.loads(r['data'])


def _save(db, row: Dict[str, Any]) -> None:
    db.execute('UPDATE requests SET status=?, command_id=?, data=? WHERE request_id=?',
               (row['status'], row.get('command_id'), json.dumps(row, default=str), row['request_id']))


def _ledger(kind: str, payload: Dict[str, Any], producer: str = 'action_outbox') -> None:
    try:
        import continuity_ledger, evidence_contract as ec
        continuity_ledger.append(ec.envelope(kind, payload, producer_id=producer, source_category='system',
                                             dedup_key=f"{kind}:{payload.get('action_id')}:{payload.get('status')}:{payload.get('at')}"))
    except Exception:  # noqa: BLE001
        pass


def _transition(row: Dict[str, Any], status: str, *, reason: Optional[str] = None, now: float, **extra) -> Dict[str, Any]:
    if status not in STATUSES:
        raise OutboxError(f'unknown status {status!r}')
    row['status'] = status
    row.setdefault('lifecycle_events', []).append({'status': status, 'at': now, 'reason': reason, **extra})
    if reason:
        row['reason_last'] = reason
    row.update(extra)
    _ledger('action_status', {'action_id': row['request_id'], 'status': status, 'reason': reason, 'at': now,
                              'command_id': row.get('command_id')})
    return row


# ---------------------------------------------------------------- request (durable before any send)

def request(action: str, target: Optional[str], *, source: str, authorisation: str, publisher_id: Optional[str],
            ownership_epoch: Optional[int], expiry_s: float = 60.0, reason: str = '', payload: Optional[Dict[str, Any]] = None,
            now: Optional[float] = None) -> Dict[str, Any]:
    """Save the request. Nothing is sent here. `authorisation` says who allowed
    it (native choice, user, delegation, safety controller); `source` says who
    authored it. Both are kept apart from what later happens to it."""
    now = time.time() if now is None else now
    if source not in SOURCES:
        raise OutboxError(f'unknown source {source!r}')
    row = {'request_id': f'req-{uuid.uuid4().hex[:16]}', 'action': str(action)[:40], 'target': (str(target)[:80] if target else None),
           'source': source, 'authorisation': str(authorisation)[:80], 'publisher_id': publisher_id,
           'ownership_epoch': ownership_epoch, 'issue_time': now, 'expiry': now + float(expiry_s),
           'preconditions': {'body_live': True, 'same_publisher': publisher_id, 'same_epoch': ownership_epoch},
           'reason': str(reason)[:200], 'payload': dict(payload or {}), 'command_id': None,
           'status': 'queued', 'lifecycle_events': [{'status': 'queued', 'at': now, 'reason': None}],
           'created_at': now}
    with _LOCK, closing(_connect()) as db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('INSERT INTO requests VALUES (?,?,?,?,?)', (row['request_id'], now, 'queued', None, json.dumps(row, default=str)))
        db.execute('COMMIT')
    _ledger('action_request', {'action_id': row['request_id'], 'status': 'queued', 'action': row['action'],
                               'target': row['target'], 'source': source, 'authorisation': row['authorisation'], 'at': now})
    return dict(row)


# ---------------------------------------------------------------- dispatch (checked, bracketed, never blind)

def check_preconditions(row: Dict[str, Any], *, live: Dict[str, Any], epoch: Optional[int], now: float) -> List[str]:
    problems = []
    if now >= row['expiry']:
        problems.append(f"expired at {row['expiry']:.3f}; now {now:.3f}")
    if not live.get('body_live'):
        problems.append('body is not live')
    if not live.get('publisher_id'):
        problems.append('no live body publisher')
    if row.get('publisher_id') and live.get('publisher_id') != row['publisher_id']:
        problems.append(f"publisher changed: request was for {row['publisher_id']}, live is {live.get('publisher_id')}")
    if row.get('ownership_epoch') is not None and epoch != row['ownership_epoch']:
        problems.append(f"ownership epoch changed: request was epoch {row['ownership_epoch']}, current is {epoch}")
    return problems


def dispatch(request_id: str, sender: Callable[[Dict[str, Any]], Dict[str, Any]], *, live: Dict[str, Any],
             epoch: Optional[int], now: Optional[float] = None) -> Dict[str, Any]:
    """Send one queued request. Preconditions are rechecked here, at dispatch
    time, not at request time. The sender returns the delivery record with its
    id; if it raises, the request is `unconfirmed` and stays so."""
    now = time.time() if now is None else now
    with _LOCK, closing(_connect()) as db:
        db.execute('BEGIN IMMEDIATE')
        row = _row(db, request_id)
        if row['status'] != 'queued':
            db.execute('COMMIT')
            raise OutboxError(f"request is {row['status']}, not queued; not dispatched")
        problems = check_preconditions(row, live=live, epoch=epoch, now=now)
        try:
            import research
            blocked = research.require_canonical('dispatch')
            if blocked:
                problems.insert(0, blocked)
            import commissioning
            if row['action'] in MOTOR_ACTIONS and not commissioning.allowed('movement'):
                problems.insert(0, 'movement permission revoked; enforced without native agreement')      # W14
        except ImportError:
            pass
        if problems:
            status = 'expired' if problems[0].startswith('expired') else 'rejected'
            _transition(row, status, reason='; '.join(problems), now=now, dispatched=False)
            _save(db, row)
            db.execute('COMMIT')
            return dict(row)
        _transition(row, 'dispatching', now=now, dispatch_started_at=now)
        _save(db, row)
        db.execute('COMMIT')
    # Parameters must not rewrite the operation/identity/authorship that passed
    # the precondition checks, nor sneak in transport routing identities.
    reserved = {'op', 'id', 'source', 'request_id', 'reason', 'recipient_publisher',
                'ownership_epoch', 'publisher_id', 'command_id', 'authorisation'}
    op = {k: v for k, v in row.get('payload', {}).items() if k not in reserved}
    op.update(op=row['action'], id=row['target'], source=row['source'],
              request_id=row['request_id'], reason=row['reason'])
    try:
        delivery = sender(op) or {}
    except Exception as exc:  # noqa: BLE001
        with _LOCK, closing(_connect()) as db:
            db.execute('BEGIN IMMEDIATE')
            row = _row(db, request_id)
            _transition(row, 'unconfirmed', reason=f'send failed or unacknowledged: {type(exc).__name__}: {exc}'[:200] +
                        '; not retried under a new id', now=time.time())
            _save(db, row)
            db.execute('COMMIT')
        return dict(row)
    recip = delivery.get('recipient_publisher')
    with _LOCK, closing(_connect()) as db:
        db.execute('BEGIN IMMEDIATE')
        row = _row(db, request_id)
        if not recip:
            # A delivery with no live publisher is not a claim. Reject now;
            # do not leave a dispatched row that no page will ever run.
            _transition(row, 'rejected', reason='no live body publisher claimed this command',
                        now=time.time(), command_id=delivery.get('id'),
                        recipient_publisher=None, delivery_epoch=delivery.get('ownership_epoch'),
                        dispatched=False)
        else:
            _transition(row, 'dispatched', now=time.time(), command_id=delivery.get('id'),
                        recipient_publisher=recip, delivery_epoch=delivery.get('ownership_epoch'))
        _save(db, row)
        db.execute('COMMIT')
    return dict(row)


# ---------------------------------------------------------------- reconcile (receipts only, never invented)

def reconcile(request_id: Optional[str] = None, *, history: Optional[Callable[..., List[Dict[str, Any]]]] = None,
              now: Optional[float] = None) -> List[Dict[str, Any]]:
    """Bring rows up to date from renderer receipts. `history(command_id=,
    since=, publisher_id=, limit=)` is world_state.body_history by default.
    A row with no receipt stays where it is. A row that was mid-send when the
    process died gets candidate receipts listed and stays unconfirmed."""
    now = time.time() if now is None else now
    if history is None:
        import world_state
        history = world_state.body_history
    out = []
    with _LOCK, closing(_connect()) as db:
        db.execute('BEGIN IMMEDIATE')
        rows = ([_row(db, request_id)] if request_id else
                [json.loads(r['data']) for r in db.execute("SELECT data FROM requests WHERE status IN "
                                                            "('dispatching','dispatched','admitted','running','unconfirmed') ORDER BY created_at")])
        for row in rows:
            before = row['status']
            if row['status'] in ('dispatched', 'admitted', 'running') and row.get('command_id'):
                receipts = history(limit=40, command_id=row['command_id'], since=row['issue_time'], publisher_id=row.get('recipient_publisher'))
                mine = [r for r in receipts if r.get('action') == row['action'] and (row['target'] is None or r.get('target') == row['target'])]
                mine.sort(key=lambda r: r.get('at', 0))
                for r in mine:
                    mapped = RECEIPT_STATUS.get(r.get('outcome'))
                    if mapped and mapped != row['status'] and row['status'] not in TERMINAL:
                        _transition(row, mapped, reason=f"receipt {r.get('event_id')} outcome {r.get('outcome')}", now=now,
                                    receipt_event_id=r.get('event_id'), receipt_at=r.get('at'))
                row['receipts_seen'] = len(mine)
            elif row['status'] == 'dispatching':
                # Died between send and acknowledgement. The delivery id is unknown.
                since = row.get('dispatch_started_at', row['issue_time'])
                receipts = history(limit=40, since=since, publisher_id=row.get('publisher_id'))
                claimed = {r['command_id'] for r in db.execute('SELECT command_id FROM requests WHERE command_id IS NOT NULL')}
                candidates = sorted({r.get('command_id') for r in receipts if r.get('action') == row['action']
                                     and r.get('target') == row['target'] and r.get('source') == row['source']
                                     and r.get('command_id') and r.get('command_id') not in claimed})
                _transition(row, 'unconfirmed', reason='process ended between send and acknowledgement; candidates listed, none selected',
                            now=now, candidate_command_ids=candidates)
            elif row['status'] == 'unconfirmed' and row.get('command_id'):
                receipts = history(limit=40, command_id=row['command_id'], since=row['issue_time'])
                mine = sorted([r for r in receipts if r.get('action') == row['action']], key=lambda r: r.get('at', 0))
                for r in mine:
                    mapped = RECEIPT_STATUS.get(r.get('outcome'))
                    if mapped:
                        _transition(row, mapped, reason=f"late receipt {r.get('event_id')} outcome {r.get('outcome')}", now=now,
                                    receipt_event_id=r.get('event_id'))
            if row['status'] != before or request_id:
                _save(db, row)
            out.append(dict(row))
        db.execute('COMMIT')
    return out


def recover(*, sender: Optional[Callable[[Dict[str, Any]], Dict[str, Any]]] = None, live: Optional[Dict[str, Any]] = None,
            epoch: Optional[int] = None, now: Optional[float] = None) -> Dict[str, Any]:
    """After a restart. Queued rows never sent: expired ones are marked so;
    live ones are delivered under their ORIGINAL request id if a sender is
    given and the preconditions still hold, else left queued. Rows that were
    mid-send or sent are reconciled from receipts; none is re-sent."""
    now = time.time() if now is None else now
    summary = {'expired': [], 'delivered': [], 'still_queued': [], 'reconciled': []}
    with _LOCK, closing(_connect()) as db:
        queued = [json.loads(r['data']) for r in db.execute("SELECT data FROM requests WHERE status='queued' ORDER BY created_at")]
    for row in queued:
        if now >= row['expiry']:
            with _LOCK, closing(_connect()) as db:
                db.execute('BEGIN IMMEDIATE')
                fresh = _row(db, row['request_id'])
                _transition(fresh, 'expired', reason='expired before it could be sent (process restarted)', now=now)
                _save(db, fresh)
                db.execute('COMMIT')
            summary['expired'].append(row['request_id'])
        elif sender is not None and live is not None:
            r = dispatch(row['request_id'], sender, live=live, epoch=epoch, now=now)
            (summary['delivered'] if r['status'] == 'dispatched' else summary['still_queued']).append(row['request_id'])
        else:
            summary['still_queued'].append(row['request_id'])
    summary['reconciled'] = [r['request_id'] for r in reconcile(now=now)]
    return summary


# ---------------------------------------------------------------- reads (no dispatch, ever)

def status(request_id: str) -> Dict[str, Any]:
    """Read-only. Unknown ids are unknown: not failed, not never-happened."""
    with closing(_connect()) as db:
        r = db.execute('SELECT data FROM requests WHERE request_id=?', (request_id,)).fetchone()
        if r:
            return {'found': True, 'read_only': True, **json.loads(r['data'])}
        like = [x['request_id'] for x in db.execute('SELECT request_id FROM requests WHERE instr(request_id, ?)=1 LIMIT 4', (request_id,))]
    return {'found': False, 'read_only': True, 'request_id': request_id, 'status': 'unknown',
            'candidate_request_ids': like,
            'interpretation': 'No such request is recorded. That does not prove it failed or never happened; candidates are not selected.'}


def recent(limit: int = 20) -> List[Dict[str, Any]]:
    with closing(_connect()) as db:
        return [json.loads(r['data']) for r in db.execute('SELECT data FROM requests ORDER BY created_at DESC LIMIT ?',
                                                          (max(1, min(200, int(limit))),))]


def pending() -> List[Dict[str, Any]]:
    with closing(_connect()) as db:
        return [json.loads(r['data']) for r in db.execute("SELECT data FROM requests WHERE status NOT IN "
                                                          "('completed','rejected','cancelled','superseded','expired') ORDER BY created_at")]


# ---------------------------------------------------------------- rest and speech

def blocked_by_rest(action: str) -> bool:
    """Rest restricts motor actions. Speech is never a motor action and is
    never erased by a rest restriction."""
    return action in MOTOR_ACTIONS


# ---------------------------------------------------------------- stop: its own path, no model

def stop(reason: str, *, source: str, sender: Callable[[Dict[str, Any]], Dict[str, Any]], now: Optional[float] = None) -> Dict[str, Any]:
    """Send a stop straight to the vessel. No preconditions, no queue wait, no
    model. The row records the measured send time so the path can be shown."""
    now = time.time() if now is None else now
    if source not in SOURCES:
        raise OutboxError(f'unknown source {source!r}')
    row = request('stop', None, source=source, authorisation=source, publisher_id=None, ownership_epoch=None,
                  expiry_s=5, reason=reason, now=now)
    t0 = time.perf_counter()
    try:
        import research
        blocked = research.require_canonical('stop')
        if blocked:
            raise PermissionError(blocked)
        delivery = sender({'op': 'stop', 'source': source, 'reason': str(reason)[:200], 'request_id': row['request_id']}) or {}
        status_, why = 'dispatched', None
    except Exception as exc:  # noqa: BLE001
        delivery, status_, why = {}, 'unconfirmed', f'{type(exc).__name__}: {exc}'[:200]
    took_ms = round((time.perf_counter() - t0) * 1000, 2)
    with _LOCK, closing(_connect()) as db:
        db.execute('BEGIN IMMEDIATE')
        fresh = _row(db, row['request_id'])
        _transition(fresh, status_, reason=why, now=time.time(), command_id=delivery.get('id'), send_ms=took_ms, model_involved=False)
        _save(db, fresh)
        db.execute('COMMIT')
    return dict(fresh)
