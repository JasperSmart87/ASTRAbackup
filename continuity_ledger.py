"""continuity_ledger.py -- durable ledger, deterministic reducer, checkpoints and
read-only snapshots (W03).

One SQLite file, serialized appends, one committed sequence. Events are the
envelopes from evidence_contract. The projection is rebuilt by a pure reducer,
so replaying the same accepted events gives the same versioned state, and a
replay can never dispatch anything: the reducer has no hooks and no I/O.

Authority stays where it is. The turn journal, the recovery record, the world
store and the memory catalog keep their own rows; this ledger points at them
by id (`bridge_ref`) and tracks cross-store writes as explicit pending bridges
that are retried idempotently. It never claims two stores committed together.

Rollback: stop appending; readers go back to the original stores; the file
stays for inspection.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import time
from contextlib import closing
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import evidence_contract as ec

PATH = Path(__file__).with_name('continuity_ledger.sqlite3')
REDUCER_VERSION = 1
_LOCK = threading.RLock()


class LedgerError(ValueError):
    pass


def _connect():
    PATH.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(PATH, timeout=10, isolation_level=None)
    db.execute('PRAGMA journal_mode=WAL')
    db.execute('CREATE TABLE IF NOT EXISTS events (seq INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT UNIQUE NOT NULL, '
               'dedup_key TEXT UNIQUE NOT NULL, payload_hash TEXT NOT NULL, committed_at REAL NOT NULL, data TEXT NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS checkpoints (seq INTEGER PRIMARY KEY, reducer_version INTEGER NOT NULL, '
               'taken_at REAL NOT NULL, state TEXT NOT NULL)')
    if 'chain_hash' not in {r[1] for r in db.execute('PRAGMA table_info(events)')}:
        try:                                    # older files gain the column; their rows stay unanchored
            db.execute('ALTER TABLE events ADD COLUMN chain_hash TEXT')
        except sqlite3.OperationalError:        # another connection added it first
            pass
    return db


# ---------------------------------------------------------------- hash chain
#
# Each row commits to the one before it, so a row cannot be deleted, reordered or
# altered without every later link breaking. The link covers the identity and the
# payload HASH, never the payload text, so a privacy tombstone (which blanks the
# text in place) leaves the chain valid. Rows written before the column existed
# have no link; they are reported as unanchored, never silently trusted.

GENESIS = '0' * 64


def _link(prev: str, seq: int, event_id: str, dedup_key: str, payload_hash: str, committed_at: float) -> str:
    material = '\x1f'.join([prev, str(seq), event_id, dedup_key, payload_hash, repr(float(committed_at))])
    return hashlib.sha256(material.encode('utf-8')).hexdigest()


def head() -> Dict[str, Any]:
    """The newest link. Record it somewhere the ledger's own writer cannot reach:
    verify_chain(anchor=...) then catches a truncated tail or a rewritten past,
    which a chain alone cannot (it only proves the rows present agree)."""
    with closing(_connect()) as db:
        row = db.execute('SELECT seq, chain_hash FROM events ORDER BY seq DESC LIMIT 1').fetchone()
    return {'seq': row[0] if row else 0, 'chain_hash': row[1] if row and row[1] else GENESIS}


def verify_chain(anchor: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Walk every row and recompute every link. Read-only. Never raises on a bad
    ledger: the answer is the report."""
    out: Dict[str, Any] = {'ok': True, 'events': 0, 'chained': 0, 'unanchored_legacy': 0,
                           'first_bad_seq': None, 'reason': None, 'head': None, 'anchor_ok': None}

    def bad(seq, reason):
        if out['ok']:
            out.update(ok=False, first_bad_seq=seq, reason=reason)

    prev, prev_seq, started = GENESIS, None, False
    by_seq: Dict[int, str] = {}
    with closing(_connect()) as db:
        for seq, eid, dkey, phash, at, link in db.execute(
                'SELECT seq, event_id, dedup_key, payload_hash, committed_at, chain_hash FROM events ORDER BY seq'):
            out['events'] += 1
            if link is None:
                if started:
                    bad(seq, 'an unlinked row appears after the chain began')
                out['unanchored_legacy'] += 1
                prev_seq = seq
                continue
            if started and prev_seq is not None and seq != prev_seq + 1:
                bad(seq, f'sequence jumps from {prev_seq} to {seq}: rows are missing')
            if _link(prev, seq, eid, dkey, phash, at) != link:
                bad(seq, 'link does not match its row: the row or an earlier one was changed')
            started = True
            out['chained'] += 1
            by_seq[seq] = link
            prev, prev_seq = link, seq
    out['head'] = {'seq': prev_seq or 0, 'chain_hash': prev}
    if anchor is not None:
        a_seq, a_hash = int(anchor.get('seq', 0)), anchor.get('chain_hash')
        if a_seq == 0:
            out['anchor_ok'] = True
        else:
            out['anchor_ok'] = by_seq.get(a_seq) == a_hash
            if not out['anchor_ok']:
                bad(a_seq, 'the anchored link is missing or different: the tail was cut or history was rewritten')
    return out


# ---------------------------------------------------------------- reducer (pure)

def initial_state() -> Dict[str, Any]:
    return {'state_revision': 0, 'reducer_version': REDUCER_VERSION, 'as_of_seq': 0, 'as_of_time': None,
            'current_observations': {}, 'last_known_observations': {}, 'pending_actions': {},
            'pending_bridges': {}, 'bridge_refs': {}, 'corrections': {}, 'tombstones': {},
            'event_counts': {}, 'recent_event_ids': []}


def reduce(state: Dict[str, Any], event: Dict[str, Any]) -> Dict[str, Any]:
    """Pure. No clock, no I/O, no randomness. The same events give the same state."""
    s = json.loads(json.dumps(state))          # never mutate the caller's copy
    kind = event.get('event_type')
    payload = event.get('payload') or {}
    eid = event['event_id']
    s['state_revision'] += 1
    s['as_of_seq'] = event.get('committed_sequence')
    s['as_of_time'] = event.get('received_time_utc')
    s['event_counts'][kind] = s['event_counts'].get(kind, 0) + 1
    s['recent_event_ids'] = (s['recent_event_ids'] + [eid])[-32:]
    if event.get('tombstoned'):
        s['tombstones'][eid] = {'reason': event.get('tombstone_reason'), 'at': event.get('tombstoned_at')}
        return s
    if kind == 'observation':
        key = f"{payload.get('source', '?')}:{payload.get('quantity', '?')}"
        current = s['current_observations'].get(key)
        outcome = ec.admit(current, payload)
        s['current_observations'][key] = outcome['current']
        if outcome['history']:
            s['last_known_observations'].setdefault(key, [])
            s['last_known_observations'][key] = (s['last_known_observations'][key] + outcome['history'])[-8:]
    elif kind == 'action_request':
        aid = payload.get('action_id') or eid
        if aid not in s['pending_actions']:            # a re-delivered request is the same commitment
            s['pending_actions'][aid] = {'event_id': eid, 'status': payload.get('status', 'queued'),
                                         'request': payload}
    elif kind == 'action_status':
        aid = payload.get('action_id')
        if aid in s['pending_actions']:
            s['pending_actions'][aid]['status'] = payload.get('status')
            if payload.get('status') in ('completed', 'rejected', 'cancelled', 'superseded', 'expired'):
                s['pending_actions'].pop(aid)
    elif kind == 'bridge_write':
        ref = payload.get('ref') or eid
        s['pending_bridges'].setdefault(ref, {'event_id': eid, 'target_store': payload.get('target_store'),
                                              'op': payload.get('op'), 'attempts': 0, 'status': 'pending',
                                              'atomic_with_target': False})
    elif kind == 'bridge_attempt':
        b = s['pending_bridges'].get(payload.get('ref'))
        if b:
            b['attempts'] += 1
            if payload.get('done'):
                b['status'] = 'done'
                b['target_row'] = payload.get('target_row')
    elif kind == 'bridge_ref':
        s['bridge_refs'][f"{payload.get('store')}:{payload.get('row_id')}"] = {'event_id': eid, 'note': payload.get('note')}
    elif kind == 'correction':
        old = payload.get('corrects_event_id')
        s['corrections'][old] = {'by_event_id': eid, 'field': payload.get('field'), 'new_value': payload.get('new_value'),
                                 'reason': payload.get('reason')}
    return s


# ---------------------------------------------------------------- append (serialized, atomic)

def append(event: Dict[str, Any], *, effects: Optional[Callable[[Dict[str, Any]], None]] = None,
           _fail_before_commit: Optional[Callable[[], None]] = None) -> Dict[str, Any]:
    """Accept one envelope. Repeated delivery returns the original receipt with
    one state effect; the same id with a different payload is refused. The row
    and its sequence commit together or not at all. Effects, if any, run only
    AFTER commit and only on a live append, never on replay."""
    try:
        import commissioning
        if commissioning.mutations_paused():
            raise LedgerError('storage is unsafe; new mutations are paused until space is freed')   # W14
    except ImportError:
        pass
    check = ec.validate_event(event)
    if not check['valid']:
        raise LedgerError('invalid event: ' + '; '.join(check['problems']))
    digest = event.get('payload_hash') or ec.envelope('x', event.get('payload') or {}, producer_id='x',
                                                       source_category='system')['payload_hash']
    with _LOCK, closing(_connect()) as db:
        db.execute('BEGIN IMMEDIATE')
        try:
            row = db.execute('SELECT seq, payload_hash, committed_at FROM events WHERE event_id=? OR dedup_key=?',
                             (event['event_id'], event['producer_dedup_key'])).fetchone()
            if row:
                seq, old_hash, at = row
                db.execute('ROLLBACK')
                if old_hash == digest:
                    return {'accepted': False, 'duplicate': True, 'conflict': False, 'committed_sequence': seq,
                            'committed_at': at, 'reason': 'already delivered; original receipt returned'}
                return {'accepted': False, 'duplicate': False, 'conflict': True, 'committed_sequence': seq,
                        'reason': 'event id or dedup key reused with a different payload; nothing overwritten'}
            if _fail_before_commit:
                _fail_before_commit()
            at = time.time()
            stored = dict(event, payload_hash=digest)
            last = db.execute('SELECT chain_hash FROM events ORDER BY seq DESC LIMIT 1').fetchone()
            prev = last[0] if last and last[0] else GENESIS
            cur = db.execute('INSERT INTO events (event_id, dedup_key, payload_hash, committed_at, data) VALUES (?,?,?,?,?)',
                             (event['event_id'], event['producer_dedup_key'], digest, at, json.dumps(stored, default=str)))
            seq = cur.lastrowid
            stored['committed_sequence'] = seq
            db.execute('UPDATE events SET data=?, chain_hash=? WHERE seq=?',
                       (json.dumps(stored, default=str),
                        _link(prev, seq, event['event_id'], event['producer_dedup_key'], digest, at), seq))
            db.execute('COMMIT')
        except Exception:
            try:
                db.execute('ROLLBACK')
            except sqlite3.OperationalError:
                pass
            raise
    if effects is not None:
        effects(stored)
    return {'accepted': True, 'duplicate': False, 'conflict': False, 'committed_sequence': seq, 'committed_at': at}


def _events_after(db, seq: int) -> List[Dict[str, Any]]:
    return [json.loads(r[0]) for r in db.execute('SELECT data FROM events WHERE seq>? ORDER BY seq', (seq,))]


# ---------------------------------------------------------------- snapshot, replay, checkpoint

def snapshot() -> Dict[str, Any]:
    """One committed revision, read inside a single transaction. Immutable to
    the caller (a fresh dict). Historical and current stay in their namespaces."""
    with closing(_connect()) as db:
        db.execute('BEGIN')
        try:
            cp = db.execute('SELECT seq, reducer_version, state FROM checkpoints ORDER BY seq DESC LIMIT 1').fetchone()
            if cp and cp[1] == REDUCER_VERSION:
                state, since = json.loads(cp[2]), cp[0]
            else:
                state, since = initial_state(), 0
            events = _events_after(db, since)
        finally:
            db.execute('COMMIT')
    for e in events:
        state = reduce(state, e)
    state['identity'] = ec.identity()
    state['read_at'] = time.time()
    state['from_checkpoint_seq'] = since
    return state


def replay(upto_seq: Optional[int] = None) -> Dict[str, Any]:
    """Rebuild from the first event. Cannot dispatch: there is no effects path here."""
    with closing(_connect()) as db:
        events = _events_after(db, 0)
    state = initial_state()
    for e in events:
        if upto_seq is not None and e.get('committed_sequence', 0) > upto_seq:
            break
        state = reduce(state, e)
    return state


def checkpoint() -> Dict[str, Any]:
    with _LOCK, closing(_connect()) as db:
        db.execute('BEGIN IMMEDIATE')
        try:
            cp = db.execute('SELECT seq, reducer_version, state FROM checkpoints ORDER BY seq DESC LIMIT 1').fetchone()
            state, since = (json.loads(cp[2]), cp[0]) if cp and cp[1] == REDUCER_VERSION else (initial_state(), 0)
            events = _events_after(db, since)
            for e in events:
                state = reduce(state, e)
            last = events[-1]['committed_sequence'] if events else since
            db.execute('INSERT OR REPLACE INTO checkpoints VALUES (?,?,?,?)',
                       (last, REDUCER_VERSION, time.time(), json.dumps(state)))
            db.execute('COMMIT')
        except Exception:
            db.execute('ROLLBACK')
            raise
    return {'checkpoint_seq': last, 'state_revision': state['state_revision']}


def events(limit: int = 50, since_seq: int = 0) -> List[Dict[str, Any]]:
    with closing(_connect()) as db:
        return [json.loads(r[0]) for r in db.execute('SELECT data FROM events WHERE seq>? ORDER BY seq LIMIT ?',
                                                     (since_seq, max(1, min(1000, int(limit)))))]


# ---------------------------------------------------------------- corrections and deletion

def correct(old_event_id: str, *, field: str, new_value, reason: str, producer_id: str = 'operator') -> Dict[str, Any]:
    """A correction is a new event pointing at the exact old one. The old row is
    never edited."""
    with closing(_connect()) as db:
        if not db.execute('SELECT 1 FROM events WHERE event_id=?', (old_event_id,)).fetchone():
            raise LedgerError('cannot correct an event that is not in the ledger')
    env = ec.envelope('correction', {'corrects_event_id': old_event_id, 'field': field, 'new_value': new_value,
                                     'reason': reason}, producer_id=producer_id, source_category='system')
    return append(env)


def tombstone(event_id: str, *, reason: str, backup_reference: str) -> Dict[str, Any]:
    """Privacy deletion: the payload is replaced by a tombstone in place, the
    sequence and id stay so replay remains consistent, and the caller must name
    the backup that still holds it (so the process is on record, not implied)."""
    if not backup_reference:
        raise LedgerError('a tombstone must name the backup reference that covers the removed content')
    with _LOCK, closing(_connect()) as db:
        db.execute('BEGIN IMMEDIATE')
        try:
            row = db.execute('SELECT data FROM events WHERE event_id=?', (event_id,)).fetchone()
            if not row:
                raise LedgerError('no such event')
            stored = json.loads(row[0])
            stored.update(payload={'tombstoned': True}, tombstoned=True, tombstone_reason=reason,
                          tombstoned_at=time.time(), backup_reference=backup_reference)
            db.execute('UPDATE events SET data=? WHERE event_id=?', (json.dumps(stored, default=str), event_id))
            db.execute('COMMIT')
        except Exception:
            db.execute('ROLLBACK')
            raise
    return {'tombstoned': event_id, 'backup_reference': backup_reference}


# ---------------------------------------------------------------- bridges to the other stores

def bridge_ref(store: str, row_id: str, *, note: str = '', producer_id: str = 'ledger') -> Dict[str, Any]:
    """Point at a row that lives in another store. No copy of its content."""
    env = ec.envelope('bridge_ref', {'store': store, 'row_id': str(row_id), 'note': note[:200]},
                      producer_id=producer_id, source_category='system',
                      dedup_key=f'bridge_ref:{store}:{row_id}')
    return append(env)


def bridge_write(ref: str, *, target_store: str, op: Dict[str, Any], producer_id: str = 'ledger') -> Dict[str, Any]:
    """Declare a pending write to another store. It is explicit, retried by
    reference, and never claimed atomic with this ledger."""
    env = ec.envelope('bridge_write', {'ref': ref, 'target_store': target_store, 'op': op},
                      producer_id=producer_id, source_category='system', dedup_key=f'bridge_write:{ref}')
    return append(env)


def bridge_attempt(ref: str, writer: Callable[[Dict[str, Any]], Any]) -> Dict[str, Any]:
    """Try the pending write once. The writer must be idempotent by ref; the
    result is recorded whatever happens, and a second call after success is a
    no-op (the attempt event dedups on ref + done)."""
    state = snapshot()
    b = state['pending_bridges'].get(ref)
    if not b:
        raise LedgerError('no pending bridge with that ref')
    if b['status'] == 'done':
        return {'ref': ref, 'done': True, 'already': True}
    try:
        target_row = writer(b['op'])
        done, error = True, None
    except Exception as exc:  # noqa: BLE001
        target_row, done, error = None, False, f'{type(exc).__name__}: {exc}'[:200]
    env = ec.envelope('bridge_attempt', {'ref': ref, 'done': done, 'target_row': target_row, 'error': error},
                      producer_id='ledger', source_category='system',
                      dedup_key=f'bridge_attempt:{ref}:{"done" if done else time.time()}')
    append(env)
    return {'ref': ref, 'done': done, 'error': error, 'target_row': target_row}
