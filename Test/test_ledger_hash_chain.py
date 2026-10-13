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


# ---------------------------------------------------------------- hardening of head() and verify_chain()

OLD_SCHEMA = ('CREATE TABLE events (seq INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT UNIQUE NOT NULL, '
              'dedup_key TEXT UNIQUE NOT NULL, payload_hash TEXT NOT NULL, committed_at REAL NOT NULL, '
              'data TEXT NOT NULL)')


def old_file(rows=3):
    """A ledger as the code before the chain wrote it: no chain_hash column."""
    with closing(sqlite3.connect(ledger.PATH, isolation_level=None)) as db:
        db.execute(OLD_SCHEMA)
        for i in range(1, rows + 1):
            db.execute('INSERT INTO events (event_id, dedup_key, payload_hash, committed_at, data) VALUES (?,?,?,?,?)',
                       (f'old{i}', f'old-key{i}', f'{i:064x}', 50.0 + i, '{}'))


def columns():
    return [r[1] for r in raw('PRAGMA table_info(events)')]


def test_head_of_a_ledger_with_no_chained_row_is_the_empty_head_not_a_legacy_seq():
    for i in range(1, 4):
        put(i)
    raw('UPDATE events SET chain_hash=NULL')
    assert ledger.head() == {'seq': 0, 'chain_hash': ledger.GENESIS}
    assert ledger.verify_chain()['head'] == {'seq': 0, 'chain_hash': ledger.GENESIS}
    assert ledger.verify_chain(anchor=ledger.head())['ok'], 'the empty head is not a false "tail was cut"'


def test_head_is_the_newest_chained_row_even_when_an_unlinked_row_follows_it():
    for i in range(1, 4):
        put(i)
    good = ledger.head()
    assert good['seq'] == 3
    raw('INSERT INTO events (event_id, dedup_key, payload_hash, committed_at, data) VALUES (?,?,?,?,?)',
        ('stray', 'stray-key', 'a' * 64, 9.0, '{}'))            # a row from an old-code process
    assert ledger.head() == good
    r = ledger.verify_chain(anchor=good)
    assert not r['ok'] and r['first_bad_seq'] == 4 and r['head'] == good and r['anchor_ok'] is True


@pytest.mark.parametrize('anchor', [
    {}, {'seq': 3}, {'chain_hash': 'a' * 64}, {'seq': None, 'chain_hash': 'a' * 64},
    {'seq': '3', 'chain_hash': 'a' * 64}, {'seq': True, 'chain_hash': 'a' * 64}, {'seq': 3.0, 'chain_hash': 'a' * 64},
    {'seq': -1, 'chain_hash': 'a' * 64}, {'seq': 3, 'chain_hash': 'zz'}, {'seq': 3, 'chain_hash': 'A' * 64},
    {'seq': 3, 'chain_hash': 'a' * 63}, {'seq': 3, 'chain_hash': None}, {'seq': 3, 'chain_hash': 7},
    {'seq': 0, 'chain_hash': 'a' * 64}, {'seq': 3, 'chain_hash': '0' * 64}, [], 'anchor', 7,
])
def test_a_malformed_anchor_is_reported_and_never_passes_or_raises(anchor):
    for i in range(1, 4):
        put(i)
    r = ledger.verify_chain(anchor=anchor)
    assert r['ok'] is False and r['anchor_ok'] is False and 'anchor' in r['reason'] and r['first_bad_seq'] is None
    assert r['chained'] == 3, 'the chain is still walked and reported'


def test_an_anchor_that_points_at_an_unlinked_row_is_not_satisfied():
    for i in range(1, 4):
        put(i)
    anchor = ledger.head()
    raw('UPDATE events SET chain_hash=NULL WHERE seq=3')
    r = ledger.verify_chain(anchor=anchor)
    assert r['anchor_ok'] is False and not r['ok']


def test_an_anchor_in_the_middle_of_the_chain_is_found():
    for i in range(1, 4):
        put(i)
    middle = ledger.head()
    for i in range(4, 9):
        put(i)
    assert ledger.verify_chain(anchor=middle)['anchor_ok'] is True
    raw('UPDATE events SET chain_hash=? WHERE seq=3', ('b' * 64,))
    r = ledger.verify_chain(anchor=middle)
    assert r['anchor_ok'] is False and not r['ok']


def test_a_valid_anchor_against_a_missing_ledger_is_a_cut():
    r = ledger.verify_chain(anchor={'seq': 5, 'chain_hash': 'a' * 64})
    assert not r['ok'] and r['anchor_ok'] is False and 'cut' in r['reason']


def test_looking_at_a_ledger_that_does_not_exist_creates_nothing():
    assert ledger.head() == {'seq': 0, 'chain_hash': ledger.GENESIS}
    r = ledger.verify_chain()
    assert r['ok'] and r['events'] == 0 and r['head'] == {'seq': 0, 'chain_hash': ledger.GENESIS}
    assert not ledger.PATH.exists(), 'head() and verify_chain() must not create the file'


def test_looking_at_an_old_file_does_not_upgrade_or_change_it():
    old_file(3)
    before = raw('SELECT * FROM events ORDER BY seq')
    assert ledger.head() == {'seq': 0, 'chain_hash': ledger.GENESIS}
    r = ledger.verify_chain()
    assert r['ok'] and r['events'] == 3 and r['unanchored_legacy'] == 3 and r['chained'] == 0
    assert 'chain_hash' not in columns(), 'a read-only look must not add the column'
    assert raw('SELECT * FROM events ORDER BY seq') == before
    put(4)                                           # only an append upgrades the file and starts the chain
    assert 'chain_hash' in columns() and ledger.verify_chain()['chained'] == 1


def test_a_file_with_no_events_table_reads_as_empty_and_stays_empty():
    with closing(sqlite3.connect(ledger.PATH, isolation_level=None)) as db:
        db.execute('CREATE TABLE unrelated (x)')
    assert ledger.head() == {'seq': 0, 'chain_hash': ledger.GENESIS}
    assert ledger.verify_chain()['ok']
    assert raw("SELECT name FROM sqlite_master WHERE type='table'") == [('unrelated',)]


def test_verify_chain_cannot_write_even_by_accident():
    put(1)
    db = ledger._connect_readonly()
    try:
        with pytest.raises(sqlite3.OperationalError):
            db.execute("UPDATE events SET payload_hash='x'")
    finally:
        db.close()


def test_an_unreadable_file_is_a_report_for_verify_chain_and_an_error_for_head():
    ledger.PATH.write_bytes(b'this is not a sqlite database' * 50)
    r = ledger.verify_chain(anchor={'seq': 2, 'chain_hash': 'a' * 64})
    assert r['ok'] is False and r['head'] is None and r['anchor_ok'] is False and 'could not be read' in r['reason']
    with pytest.raises(sqlite3.Error):
        ledger.head()


def test_verifying_while_appends_run_never_reports_a_break():
    stop = threading.Event()
    errs = []

    def writer():
        try:
            n = 1000
            while not stop.is_set():
                put(n)
                n += 1
        except Exception as exc:  # noqa: BLE001
            errs.append(exc)

    put(1)
    t = threading.Thread(target=writer)
    t.start()
    try:
        for _ in range(25):
            r = ledger.verify_chain()
            assert r['ok'], r
    finally:
        stop.set()
        t.join()
    assert not errs
    assert ledger.verify_chain()['ok']


# ---------------------------------------------------------------- review amendment: what the first tests left open

def links():
    return {s: h for s, h in raw('SELECT seq, chain_hash FROM events')}


@pytest.mark.parametrize('sql', [
    "UPDATE events SET payload_hash=x'00ff' WHERE seq=2",
    "UPDATE events SET event_id=x'00' WHERE seq=2",
    "UPDATE events SET dedup_key=x'00' WHERE seq=2",
    "UPDATE events SET committed_at='abc' WHERE seq=2",
    "UPDATE events SET committed_at=x'01' WHERE seq=2",
    "UPDATE events SET chain_hash=x'00' WHERE seq=2",
])
def test_a_row_holding_the_wrong_kind_of_value_is_a_break_not_an_exception(sql):
    for i in range(1, 5):
        put(i)
    anchor = ledger.head()
    raw(sql)                                            # what a hand edit in a database editor can leave behind
    for a in (None, anchor):
        r = ledger.verify_chain(anchor=a)
        assert r['ok'] is False and r['first_bad_seq'] == 2 and 'does not match' in r['reason']


def test_a_blob_in_the_newest_link_is_a_break_and_is_not_an_anchor():
    for i in range(1, 4):
        put(i)
    raw("UPDATE events SET chain_hash=x'00' WHERE seq=3")
    r = ledger.verify_chain()
    assert r['ok'] is False and r['first_bad_seq'] == 3
    assert ledger.verify_chain(anchor=ledger.head())['anchor_ok'] is False


def test_an_events_table_without_the_expected_columns_is_unreadable_not_healthy():
    with closing(sqlite3.connect(ledger.PATH, isolation_level=None)) as db:
        db.execute('CREATE TABLE events (x, y)')
    r = ledger.verify_chain()
    assert r['ok'] is False and 'could not be read' in r['reason'] and r['head'] is None
    assert raw("SELECT name FROM sqlite_master WHERE type='table'") == [('events',)]


def test_the_right_hash_claimed_at_the_wrong_seq_is_not_satisfied():
    for i in range(1, 6):
        put(i)
    h = links()
    r = ledger.verify_chain(anchor={'seq': 6, 'chain_hash': h[5]})      # the newest hash, claimed one past the head
    assert r['anchor_ok'] is False and not r['ok'] and r['first_bad_seq'] == 6
    for wrong in (2, 4):                                                # row 3's hash claimed at its neighbours
        r = ledger.verify_chain(anchor={'seq': wrong, 'chain_hash': h[3]})
        assert r['anchor_ok'] is False and not r['ok'] and r['first_bad_seq'] == wrong
    raw('DELETE FROM events WHERE seq=5')                               # a deleted row, claimed with the row before's hash
    assert ledger.verify_chain(anchor={'seq': 5, 'chain_hash': h[4]})['anchor_ok'] is False


@pytest.mark.parametrize('how', ['newline_after', 'newline_before', 'space_after', 'hex_after', 'hex_before',
                                 'nul_after', 'uppercased', 'arabic_digit_after', 'sixty_five'])
def test_a_real_head_hash_altered_in_shape_is_not_a_valid_anchor(how):
    for i in range(1, 4):
        put(i)
    good = ledger.head()
    h = good['chain_hash']
    bad = {'newline_after': h + chr(10), 'newline_before': chr(10) + h, 'space_after': h + ' ', 'hex_after': h + 'a',
           'hex_before': 'a' + h, 'nul_after': h + chr(0), 'uppercased': h.upper(), 'arabic_digit_after': h + chr(0x663),
           'sixty_five': h + '0'}[how]
    assert bad != h
    r = ledger.verify_chain(anchor={'seq': good['seq'], 'chain_hash': bad})
    assert r['ok'] is False and r['anchor_ok'] is False and r['first_bad_seq'] is None and 'cannot be used' in r['reason']
    assert ledger.verify_chain(anchor=good)['anchor_ok'] is True, 'the unaltered head is still accepted'


def test_the_genesis_anchor_is_satisfied_on_every_kind_of_ledger():
    empty = {'seq': 0, 'chain_hash': ledger.GENESIS}
    r = ledger.verify_chain(anchor=empty)                               # no file at all
    assert r['ok'] is True and r['anchor_ok'] is True
    old_file(3)                                                         # an old file, no column
    r = ledger.verify_chain(anchor=empty)
    assert r['ok'] is True and r['anchor_ok'] is True
    put(4)                                                              # the chain begins
    assert ledger.verify_chain(anchor=empty)['anchor_ok'] is True
    raw('UPDATE events SET payload_hash=? WHERE seq=4', ('f' * 64,))
    r = ledger.verify_chain(anchor=empty)                               # vacuous for the anchor, not for the chain
    assert r['ok'] is False and r['anchor_ok'] is True and r['first_bad_seq'] == 4


def test_head_hands_out_a_fresh_dict_every_time():
    empty = {'seq': 0, 'chain_hash': ledger.GENESIS}
    a = ledger.head()                                                   # no file
    a['seq'], a['chain_hash'] = 99, 'x'
    assert ledger.head() == empty
    old_file(2)                                                         # an old file
    b = ledger.head()
    b['seq'] = 99
    assert ledger.head() == empty
    put(3)
    raw('UPDATE events SET chain_hash=NULL')                            # nothing chained
    c = ledger.head()
    c['seq'] = 99
    assert ledger.head() == empty


def test_a_cut_tail_names_the_anchored_seq_as_the_first_bad_row():
    for i in range(1, 6):
        put(i)
    anchor = ledger.head()
    raw('DELETE FROM events WHERE seq>3')
    r = ledger.verify_chain(anchor=anchor)
    assert r['first_bad_seq'] == 5 and r['head']['seq'] == 3


def test_verify_chain_holds_no_per_row_state():
    import tracemalloc
    n = 20_000
    with closing(ledger._connect()) as db:
        db.execute('BEGIN')
        prev = ledger.GENESIS
        for seq in range(1, n + 1):
            ph = f'{seq:064x}'
            prev = ledger._link(prev, seq, f'e{seq}', f'k{seq}', ph, 100.0 + seq)
            db.execute('INSERT INTO events (seq, event_id, dedup_key, payload_hash, committed_at, data, chain_hash) '
                       'VALUES (?,?,?,?,?,?,?)', (seq, f'e{seq}', f'k{seq}', ph, 100.0 + seq, '{}', prev))
        db.execute('COMMIT')
    anchor = ledger.head()
    tracemalloc.start()
    try:
        r = ledger.verify_chain(anchor=anchor)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert r['ok'] and r['chained'] == n and r['anchor_ok'] is True
    assert peak < 1_000_000, f'verify_chain kept {peak} bytes for {n} rows'     # a per-row dict costs about 4 MB here
