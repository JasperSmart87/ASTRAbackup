"""Temporary-only authored queue acknowledgement and redacted projection checks."""
import builtins
import json
import sqlite3
from pathlib import Path

import pytest

import continuity_ledger as ledger
import evidence_contract as ec
import friction


@pytest.fixture
def inbox(tmp_path, monkeypatch):
    monkeypatch.setenv('ASTRA_FRICTION', '1')
    monkeypatch.setenv('ASTRA_FRICTION_PATH', str(tmp_path / 'friction.json'))
    monkeypatch.setenv('ASTRA_FRICTION_INBOX', str(tmp_path / 'inbox.txt'))
    monkeypatch.setenv('ASTRA_FRICTION_RETIRED', str(tmp_path / 'retired.jsonl'))
    monkeypatch.setenv('ASTRA_FRICTION_DRAWN', str(tmp_path / 'drawn.txt'))
    return tmp_path / 'friction.json', tmp_path / 'inbox.txt'


@pytest.mark.parametrize('contents', ['not json', '[]', '{"items":null}'])
def test_existing_bad_book_is_not_replaced_and_authored_inbox_stays(inbox, contents):
    store, queue = inbox
    store.write_text(contents, encoding='utf-8')
    queue.write_text('I value clear measurement ||| I value imaginative uncertainty', encoding='utf-8')
    before = queue.read_bytes()
    with pytest.raises((OSError, ValueError, RuntimeError)):
        friction.intake_inbox()
    assert store.read_text(encoding='utf-8') == contents
    assert queue.read_bytes() == before


def test_existing_store_read_failure_is_not_a_new_empty_book(inbox, monkeypatch):
    store, queue = inbox
    original = json.dumps(friction._blank())
    store.write_text(original, encoding='utf-8')
    queue.write_text('Authored paradox that must remain queued.', encoding='utf-8')
    real_open = builtins.open

    def denied(path, mode='r', *args, **kwargs):
        if Path(path) == store and mode.startswith('r'):
            raise PermissionError('temporary existing-store refusal')
        return real_open(path, mode, *args, **kwargs)

    monkeypatch.setattr(builtins, 'open', denied)
    with pytest.raises((OSError, ValueError, RuntimeError)):
        friction.intake_inbox()
    assert store.read_text(encoding='utf-8') == original
    assert queue.read_text(encoding='utf-8') == 'Authored paradox that must remain queued.'


def test_failed_commit_does_not_acknowledge_and_retry_persists_once(inbox, monkeypatch):
    store, queue = inbox
    queue.write_text('Precise instruments ||| Imaginative uncertainty', encoding='utf-8')
    original = queue.read_bytes()
    import atomic_io
    real_replace = atomic_io.replace_with_retry

    def unavailable(*args, **kwargs):
        raise PermissionError('temporary commit failure')

    monkeypatch.setattr(atomic_io, 'replace_with_retry', unavailable)
    assert friction.intake_inbox() == 0
    assert queue.read_bytes() == original and not store.exists()
    monkeypatch.setattr(atomic_io, 'replace_with_retry', real_replace)
    assert friction.intake_inbox() == 1
    assert queue.read_text(encoding='utf-8') == ''
    assert len(json.loads(store.read_text(encoding='utf-8'))['items']) == 1
    assert friction.intake_inbox() == 0


def test_missing_book_can_accept_authored_work(inbox):
    store, queue = inbox
    queue.write_text('A quiet body ||| A restless question', encoding='utf-8')
    assert friction.intake_inbox() == 1
    kept = json.loads(store.read_text(encoding='utf-8'))['items']
    assert len(kept) == 1 and kept[0]['source'] == 'jasper'
    assert queue.read_text(encoding='utf-8') == ''


@pytest.fixture
def private_ledger(tmp_path, monkeypatch):
    monkeypatch.setattr(ledger, 'PATH', tmp_path / 'privacy.sqlite3')
    return ledger.PATH


def event(kind, payload, eid):
    return ec.envelope(kind, payload, producer_id='fixture', source_category='system', event_id=eid)


def checkpoints(path):
    with sqlite3.connect(path) as db:
        return db.execute('SELECT seq, state FROM checkpoints ORDER BY seq').fetchall()


def test_privacy_redaction_removes_sensitive_checkpoints_and_keeps_prior_projection(private_ledger):
    ledger.append(event('bridge_ref', {'store': 'public', 'row_id': 'kept', 'note': 'public note'}, 'first'))
    ledger.checkpoint()   # this projection precedes private content and is safe to retain
    ledger.append(event('action_request', {'action_id': 'private-action', 'text': 'PRIVATE-PAYLOAD-9'}, 'private'))
    ledger.checkpoint()
    ledger.append(event('bridge_ref', {'store': 'public', 'row_id': 'later'}, 'last'))
    ledger.checkpoint()
    anchor = ledger.head()
    before = ledger.events()
    ledger.tombstone('private', reason='requested deletion', backup_reference='fixture-backup')
    assert [seq for seq, _ in checkpoints(private_ledger)] == [1]
    assert 'PRIVATE-PAYLOAD-9' not in json.dumps(checkpoints(private_ledger))
    snap, rebuilt = ledger.snapshot(), ledger.replay()
    assert snap['from_checkpoint_seq'] == 1 and snap['state_revision'] == 3
    for key in ('pending_actions', 'bridge_refs', 'tombstones', 'event_counts'):
        assert snap[key] == rebuilt[key]
    assert snap['pending_actions'] == {} and 'PRIVATE-PAYLOAD-9' not in json.dumps(snap)
    assert ledger.verify_chain(anchor=anchor)['ok'] and ledger.head() == anchor
    after = ledger.events()
    assert before[0] == after[0] and before[2] == after[2]
    ledger.checkpoint()
    assert 'PRIVATE-PAYLOAD-9' not in json.dumps(checkpoints(private_ledger))


def test_failed_redaction_rolls_back_payload_and_checkpoints(private_ledger, monkeypatch):
    ledger.append(event('action_request', {'action_id': 'a', 'text': 'private value'}, 'private'))
    ledger.checkpoint()
    before_events, before_cp = ledger.events(), checkpoints(private_ledger)
    real_connect = ledger._connect

    class Connection:
        def __init__(self):
            self.db = real_connect()
        def execute(self, sql, args=()):
            if sql.startswith('DELETE FROM checkpoints'):
                raise sqlite3.OperationalError('fixture checkpoint invalidation failure')
            return self.db.execute(sql, args)
        def close(self):
            self.db.close()

    monkeypatch.setattr(ledger, '_connect', Connection)
    with pytest.raises(sqlite3.OperationalError):
        ledger.tombstone('private', reason='requested', backup_reference='fixture-backup')
    monkeypatch.setattr(ledger, '_connect', real_connect)
    assert ledger.events() == before_events and checkpoints(private_ledger) == before_cp


def test_nonexistent_redaction_does_not_invalidate_other_checkpoints(private_ledger):
    ledger.append(event('bridge_ref', {'store': 'public', 'row_id': 'x'}, 'kept'))
    ledger.checkpoint()
    original = checkpoints(private_ledger)
    with pytest.raises(ledger.LedgerError):
        ledger.tombstone('missing', reason='requested', backup_reference='fixture-backup')
    assert checkpoints(private_ledger) == original
