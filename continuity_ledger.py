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
import os
import re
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


_HEX64 = re.compile(r'[0-9a-f]{64}')
_NO_HEAD = {'seq': 0, 'chain_hash': GENESIS}


def _connect_readonly():
    """For head() and verify_chain(): a connection that cannot change a row or the
    schema. Unlike _connect it never creates a table and never adds the chain_hash
    column, and it does not create the file when it is missing (None then). Like any
    SQLite open it can fold a write-ahead log left by a killed writer back into the
    file, so the file's bytes can change even though no row does."""
    if not Path(PATH).exists():
        return None
    db = sqlite3.connect(PATH, timeout=10, isolation_level=None)
    db.execute('PRAGMA query_only=ON')
    return db


def _columns(db) -> set:
    return {r[1] for r in db.execute('PRAGMA table_info(events)')}


def head() -> Dict[str, Any]:
    """The newest CHAINED link, or {'seq': 0, 'chain_hash': GENESIS} while no row is
    chained (a ledger written only by the old code, or an empty one): seq 0 means
    there is nothing to anchor yet, so do not record it. Record a real head somewhere
    the ledger's own writer cannot reach: verify_chain(anchor=...) then catches a
    truncated tail or a rewritten past, which a chain alone cannot (it only proves the
    rows present agree). Changes no row and no schema. Record a head only after
    verify_chain() said ok: head() does not check the link it returns. Raises
    sqlite3.Error if the file cannot be read, because a made-up head could be
    recorded as an anchor. With no chained row it scans the whole table (the column
    has no index), so a boot call belongs off the main thread on a large legacy file."""
    db = _connect_readonly()
    if db is None:
        return dict(_NO_HEAD)
    with closing(db):
        if 'chain_hash' not in _columns(db):                # no events table, or an old file
            return dict(_NO_HEAD)
        row = db.execute('SELECT seq, chain_hash FROM events WHERE chain_hash IS NOT NULL '
                         'ORDER BY seq DESC LIMIT 1').fetchone()
    return {'seq': row[0], 'chain_hash': row[1]} if row else dict(_NO_HEAD)


def _anchor_problem(anchor: Any) -> Optional[str]:
    """Why an anchor cannot be used, or None. An anchor is head() as it was recorded."""
    if not isinstance(anchor, dict):
        return 'the anchor is not a dict'
    seq, link = anchor.get('seq'), anchor.get('chain_hash')
    if isinstance(seq, bool) or not isinstance(seq, int) or seq < 0:
        return 'the anchor has no seq that is a whole number of at least 0'
    if not isinstance(link, str) or not _HEX64.fullmatch(link):
        return 'the anchor has no chain_hash of 64 lowercase hex characters'
    if seq == 0 and link != GENESIS:
        return 'an anchor at seq 0 must carry the genesis hash'
    if seq > 0 and link == GENESIS:
        return 'an anchor at a real seq cannot carry the genesis hash'
    return None


def verify_chain(anchor: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Walk every row and recompute every link. It changes no row and no schema, never
    creates the file and never upgrades an old file. Never raises on a bad ledger (an
    unreadable file, or a row holding the wrong kind of value) or a bad anchor: the
    answer is the report. 'ok' is the verdict; 'first_bad_seq' can be None while 'ok'
    is False (the file could not be read, or the anchor could not be used). 'ok' alone
    says nothing about coverage: read 'chained' and 'unanchored_legacy' with it, and an
    anchor_ok of True for a seq 0 anchor is vacuous. 'head' is the newest chained link
    (seq 0 when none is chained). With an anchor (a head() recorded earlier, outside
    this file) the same call also fails when that link is missing or different."""
    out: Dict[str, Any] = {'ok': True, 'events': 0, 'chained': 0, 'unanchored_legacy': 0,
                           'first_bad_seq': None, 'reason': None, 'head': None, 'anchor_ok': None}

    def bad(seq, reason):
        if out['ok']:
            out.update(ok=False, first_bad_seq=seq, reason=reason)

    problem = _anchor_problem(anchor) if anchor is not None else None
    a_seq = anchor['seq'] if anchor is not None and problem is None else 0
    anchor_link = None
    prev, prev_seq, last_chained, started = GENESIS, None, 0, False
    try:
        db = _connect_readonly()
        if db is not None:
            with closing(db):
                cols = _columns(db)
                if not cols:                                        # a file with no events table: empty
                    rows = iter(())
                else:
                    rows = db.execute('SELECT seq, event_id, dedup_key, payload_hash, committed_at, '
                                      + ('chain_hash' if 'chain_hash' in cols else 'NULL') + ' FROM events ORDER BY seq')
                for seq, eid, dkey, phash, at, link in rows:
                    out['events'] += 1
                    if link is None:
                        if started:
                            bad(seq, 'an unlinked row appears after the chain began')
                        out['unanchored_legacy'] += 1
                        prev_seq = seq
                        continue
                    if started and prev_seq is not None and seq != prev_seq + 1:
                        bad(seq, f'sequence jumps from {prev_seq} to {seq}: rows are missing')
                    try:
                        intact = _link(prev, seq, eid, dkey, phash, at) == link
                    except (TypeError, ValueError):                 # a BLOB or text where the row holds none: a change too
                        intact = False
                    if not intact:
                        bad(seq, 'link does not match its row: the row or an earlier one was changed')
                    started = True
                    out['chained'] += 1
                    if seq == a_seq:
                        anchor_link = link
                    prev, prev_seq, last_chained = link, seq, seq
    except sqlite3.Error as exc:
        out['head'] = None
        bad(None, f'the ledger could not be read: {exc}')
        if anchor is not None:
            out['anchor_ok'] = False
        return out
    out['head'] = {'seq': last_chained, 'chain_hash': prev}
    if anchor is not None:
        if problem is not None:
            out['anchor_ok'] = False
            bad(None, f'the anchor cannot be used: {problem}')
        elif a_seq == 0:
            out['anchor_ok'] = True                                 # recorded before any row was chained
        else:
            out['anchor_ok'] = anchor_link == anchor['chain_hash']
            if not out['anchor_ok']:
                bad(a_seq, 'the anchored link is missing or different: the tail was cut or history was rewritten')
    return out


# ---------------------------------------------------------------- reducer (pure)

def initial_state() -> Dict[str, Any]:
    return {'state_revision': 0, 'reducer_version': REDUCER_VERSION, 'as_of_seq': 0, 'as_of_time': None,
            'current_observations': {}, 'last_known_observations': {}, 'pending_actions': {},
            'pending_bridges': {}, 'bridge_refs': {}, 'corrections': {}, 'tombstones': {},
            'event_counts': {}, 'recent_event_ids': []}


def _inplace_on() -> bool:
    """ASTRA_LEDGER_REDUCE_INPLACE (2 Dec 2026, default on, '0' = the old copy on every event)."""
    return os.environ.get('ASTRA_LEDGER_REDUCE_INPLACE', '1').strip() != '0'


def reduce(state: Dict[str, Any], event: Dict[str, Any], *, own: bool = False) -> Dict[str, Any]:
    """Pure. No clock, no I/O, no randomness. The same events give the same state.

    The caller's state is never mutated unless it says the state is its own (own=True) and ASTRA_LEDGER_REDUCE_INPLACE
    is on. Every event used to copy the whole state through json.dumps/json.loads (3.7 MB since 2 Dec 2026, about 35 ms
    per event, holding the GIL): the 24th-tick checkpoint of the shadow pulse replayed about 88 events that way, so
    every ~125 s the whole process stalled 1.2-4.6 s (py-spy 14:03:29-14:03:33 GMT, 2 Dec 2026), and snapshot() paid the
    same for each event since the last checkpoint."""
    s = state if (own and _inplace_on()) else json.loads(json.dumps(state))          # never mutate the caller's copy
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
        state = reduce(state, e, own=True)      # state came from json.loads or initial_state(): it is ours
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
        state = reduce(state, e, own=True)
    return state


# storage_pkg (Wren for Jasper, 16 Nov 2026; t1478u). ASTRA_LEDGER_CHECKPOINT_KEEP ("1" or "daily" = on; off by
# default). Every event is kept. Checkpoints are only a cache of the reduced state: with it on, each checkpoint()
# keeps the newest two plus the first checkpoint of every UTC day and removes up to _CP_PRUNE_MAX of the others,
# in the same transaction. snapshot() reads the newest one, so its answer does not change.
_CP_PRUNE_MAX = 200


def _checkpoint_keep_on() -> bool:
    return os.environ.get('ASTRA_LEDGER_CHECKPOINT_KEEP', '').strip().lower() in ('1', 'daily')


def _prune_checkpoints(db, newest: int) -> int:
    cur = db.execute('DELETE FROM checkpoints WHERE seq IN (SELECT seq FROM checkpoints WHERE seq<? '
                     'AND seq NOT IN (SELECT min(seq) FROM checkpoints GROUP BY CAST(taken_at/86400 AS INTEGER)) '
                     'AND seq NOT IN (SELECT seq FROM checkpoints ORDER BY seq DESC LIMIT 2) '
                     'ORDER BY seq LIMIT ?)', (newest, _CP_PRUNE_MAX))
    return cur.rowcount or 0


def checkpoint() -> Dict[str, Any]:
    with _LOCK, closing(_connect()) as db:
        db.execute('BEGIN IMMEDIATE')
        try:
            cp = db.execute('SELECT seq, reducer_version, state FROM checkpoints ORDER BY seq DESC LIMIT 1').fetchone()
            state, since = (json.loads(cp[2]), cp[0]) if cp and cp[1] == REDUCER_VERSION else (initial_state(), 0)
            events = _events_after(db, since)
            for e in events:
                state = reduce(state, e, own=True)
            last = events[-1]['committed_sequence'] if events else since
            db.execute('INSERT OR REPLACE INTO checkpoints VALUES (?,?,?,?)',
                       (last, REDUCER_VERSION, time.time(), json.dumps(state)))
            if _checkpoint_keep_on():
                _prune_checkpoints(db, last)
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
    the backup that still holds it (so the process is on record, not implied).
    Projections at or after the event are invalidated in the same transaction:
    subsequent snapshot/checkpoint reads rebuild from the redacted event stream.
    This does not erase external backups, already returned copies or SQLite's
    unused physical pages; it removes content from this ledger's live projections."""
    if not backup_reference:
        raise LedgerError('a tombstone must name the backup reference that covers the removed content')
    with _LOCK, closing(_connect()) as db:
        db.execute('BEGIN IMMEDIATE')
        try:
            row = db.execute('SELECT data, seq FROM events WHERE event_id=?', (event_id,)).fetchone()
            if not row:
                raise LedgerError('no such event')
            stored = json.loads(row[0])
            stored.update(payload={'tombstoned': True}, tombstoned=True, tombstone_reason=reason,
                          tombstoned_at=time.time(), backup_reference=backup_reference)
            db.execute('UPDATE events SET data=? WHERE event_id=?', (json.dumps(stored, default=str), event_id))
            db.execute('DELETE FROM checkpoints WHERE seq>=?', (row[1],))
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
