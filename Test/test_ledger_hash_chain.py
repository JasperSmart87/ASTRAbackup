"""The ledger's rows commit to each other, so deletion, reordering and edits show.

A chain proves the rows present agree with each other. It cannot prove nothing
was cut from the end, so those tests use an anchor kept outside the file.
"""
import sqlite3
import threading
from contextlib import closing

import pytest

import continuity_ledger as ledger
import evidence_contract as ec


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(ledger, 'PATH', tmp_path / 'ledger.sqlite3')


def put(n, value=0.5):
    row = ec.observation('energy', value, units='ratio', source=f's{n}', source_category='simulation',
                         observed_time=100.0 + n, received_time=100.1 + n, lower=0, upper=1)
    return ledger.append(ec.envelope('observation', row, producer_id=f's{n}', source_category='simulation',
                                     observed_time=100.0 + n, received_time=100.1 + n, event_id=f'e{n}'))


def raw(sql, args=()):
    with closing(sqlite3.connect(ledger.PATH, isolation_level=None)) as db:
        return db.execute(sql, args).fetchall()


def test_an_empty_ledger_verifies_and_anchors_at_genesis():
    r = ledger.verify_chain()
    assert r['ok'] and r['events'] == 0 and ledger.head() == {'seq': 0, 'chain_hash': ledger.GENESIS}


def test_every_appended_row_carries_a_link_and_the_chain_verifies():
    for i in range(1, 6):
        put(i)
    r = ledger.verify_chain()
    assert r['ok'] and r['events'] == r['chained'] == 5 and r['unanchored_legacy'] == 0
    assert r['head'] == ledger.head() and r['head']['seq'] == 5
    links = [x[0] for x in raw('SELECT chain_hash FROM events ORDER BY seq')]
    assert len(set(links)) == 5 and all(len(h) == 64 for h in links)


def test_changing_a_row_breaks_the_chain_at_that_row():
    for i in range(1, 5):
        put(i)
    raw('UPDATE events SET payload_hash=? WHERE seq=3', ('f' * 64,))
    r = ledger.verify_chain()
    assert not r['ok'] and r['first_bad_seq'] == 3


def test_deleting_a_middle_row_is_caught_by_the_gap():
    for i in range(1, 6):
        put(i)
    raw('DELETE FROM events WHERE seq=3')
    r = ledger.verify_chain()
    assert not r['ok'] and r['first_bad_seq'] == 4 and 'missing' in r['reason']


def test_swapping_two_rows_is_caught():
    for i in range(1, 5):
        put(i)
    a, b = (raw('SELECT chain_hash FROM events WHERE seq=?', (s,))[0][0] for s in (2, 3))
    raw('UPDATE events SET chain_hash=? WHERE seq=2', (b,))
    raw('UPDATE events SET chain_hash=? WHERE seq=3', (a,))
    r = ledger.verify_chain()
    assert not r['ok'] and r['first_bad_seq'] == 2


def test_a_cut_tail_passes_the_chain_alone_but_fails_against_an_anchor():
    for i in range(1, 6):
        put(i)
    anchor = ledger.head()
    raw('DELETE FROM events WHERE seq>3')
    assert ledger.verify_chain()['ok'], 'a chain alone cannot see a cut tail'
    r = ledger.verify_chain(anchor=anchor)
    assert not r['ok'] and r['anchor_ok'] is False and 'cut' in r['reason']


def test_a_rewritten_past_fails_against_an_anchor():
    for i in range(1, 4):
        put(i)
    anchor = ledger.head()
    raw('UPDATE events SET chain_hash=? WHERE seq=3', ('a' * 64,))
    assert not ledger.verify_chain(anchor=anchor)['ok']


def test_a_matching_anchor_is_accepted_after_the_ledger_grows():
    for i in range(1, 4):
        put(i)
    anchor = ledger.head()
    for i in range(4, 7):
        put(i)
    r = ledger.verify_chain(anchor=anchor)
    assert r['ok'] and r['anchor_ok'] is True


def test_a_privacy_tombstone_leaves_the_chain_valid():
    put(1)
    put(2)
    ledger.tombstone('e1', reason='requested', backup_reference='memory_backups/x')
    assert ledger.verify_chain()['ok']
    assert ledger.events()[0].get('tombstoned') is True


def test_rows_from_before_the_column_are_reported_unanchored_not_trusted():
    for i in range(1, 4):
        put(i)
    raw('UPDATE events SET chain_hash=NULL')            # a ledger written by the old code
    r = ledger.verify_chain()
    assert r['ok'] and r['unanchored_legacy'] == 3 and r['chained'] == 0
    put(4)                                              # the chain begins on top of the legacy rows
    r = ledger.verify_chain()
    assert r['ok'] and r['unanchored_legacy'] == 3 and r['chained'] == 1
    raw('UPDATE events SET payload_hash=? WHERE seq=4', ('0' * 64,))
    assert ledger.verify_chain()['first_bad_seq'] == 4


def test_an_unlinked_row_after_the_chain_began_is_a_break():
    for i in range(1, 4):
        put(i)
    raw('UPDATE events SET chain_hash=NULL WHERE seq=2')
    r = ledger.verify_chain()
    assert not r['ok'] and r['first_bad_seq'] == 2


def test_an_old_file_without_the_column_is_upgraded_in_place():
    with closing(sqlite3.connect(ledger.PATH, isolation_level=None)) as db:
        db.execute('CREATE TABLE events (seq INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT UNIQUE NOT NULL, '
                   'dedup_key TEXT UNIQUE NOT NULL, payload_hash TEXT NOT NULL, committed_at REAL NOT NULL, '
                   'data TEXT NOT NULL)')
    put(1)
    r = ledger.verify_chain()
    assert r['ok'] and r['chained'] == 1


def test_a_duplicate_delivery_adds_no_link():
    put(1)
    before = ledger.head()
    again = put(1)
    assert again['duplicate'] is True and ledger.head() == before


def test_concurrent_appends_still_form_one_unbroken_chain():
    errs = []

    def work(base):
        try:
            for i in range(15):
                put(base + i)
        except Exception as exc:  # noqa: BLE001
            errs.append(exc)

    threads = [threading.Thread(target=work, args=(b * 100,)) for b in range(1, 5)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errs
    r = ledger.verify_chain()
    assert r['ok'] and r['chained'] == 60


def test_replay_state_is_unchanged_by_the_chain():
    for i in range(1, 5):
        put(i)
    s = ledger.replay()
    assert s['state_revision'] == 4 and ledger.snapshot()['state_revision'] == 4
