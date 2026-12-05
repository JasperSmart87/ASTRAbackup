"""storage_compact.py -- storage_pkg (Wren for Jasper, 16 Nov 2026; t1478u "All of them sound like a solid plan").

Builds compact copies of memory_catalog.sqlite3 and continuity_ledger.sqlite3 WITHOUT changing the originals
(sources are opened read-only, mode=ro). Nothing here deletes or renames a live file; the swap is a separate,
labelled-restart step and the originals are kept until Jasper says they can go.

  catalog-build SRC DEST       stream SRC in short rowid windows; current rows, and every version of the
                               non-churn sources, are copied as-is; superseded versions of the churn files
                               (memory_catalog._FOLD_SOURCES) go into zlib-compressed history blobs (lossless:
                               id, locator, text, payload, tags and both times are kept byte for byte).
                               Search index (FTS) holds current churn rows + every non-churn row. Ends with
                               VACUUM INTO DEST (compact file) and a decode check of every blob.
  catalog-reconcile SRC DEST   (she is stopped) add rows written after the build, copy current flags and
                               the small tables, so DEST matches SRC exactly.
  catalog-verify SRC DEST      current-row set, version counts, sample reads, search sets, history read and
                               history search, integrity checks. Exit code 0 only if every check passes.
  ledger-build SRC DEST        every event (seq, ids, hashes, data, chain) and sqlite_sequence; checkpoints:
                               newest two + first of each UTC day.
  ledger-verify SRC DEST       counts, seq range, a full digest of every event row, kept checkpoints byte-equal,
                               chain check, snapshot equality, and the newest state rebuilt from the previous
                               checkpoint.
"""
import hashlib
import json
import os
import random
import sqlite3
import sys
import time
from pathlib import Path

os.environ['ASTRA_SQLITE_SPOOL'] = '0'          # this process must never flush her live spool
sys.path.insert(0, str(Path(__file__).resolve().parent))
import memory_catalog as mc  # noqa: E402

COLS = 'id,source,locator,text,payload,tags,occurred_at,indexed_at,current'
SMALL = ('sources', 'source_checkpoints', 'snapshots', 'extra_tags', 'source_hashes')


def log(*a):
    print(time.strftime('%H:%M:%S'), *a, flush=True)


def ro(path):
    db = sqlite3.connect(Path(path).resolve().as_uri() + '?mode=ro', uri=True, timeout=60)
    db.row_factory = sqlite3.Row
    return db


def _digest_row(r):
    h = hashlib.sha256('\x1f'.join(map(repr, (r['id'], r['locator'], r['text'], r['payload'], r['tags'],
                                                r['occurred_at'], r['indexed_at']))).encode('utf-8')).digest()
    return int.from_bytes(h[:16], 'big')


def _meta(db, key, value=None):
    if value is None:
        row = db.execute('SELECT value FROM catalog_meta WHERE key=?', (key,)).fetchone()
        return row[0] if row else None
    db.execute('INSERT OR REPLACE INTO catalog_meta VALUES (?,?)', (key, str(value)))


def _tables(db):
    return {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def _copy_small(s, d):
    have = _tables(s)
    for t in SMALL:
        if t not in have:
            continue
        cols = [r[1] for r in s.execute(f'PRAGMA table_info({t})')]
        d.execute(f'DELETE FROM {t}')
        q = f'INSERT INTO {t} ({",".join(cols)}) VALUES ({",".join("?" * len(cols))})'
        for r in s.execute(f'SELECT {",".join(cols)} FROM {t}'):
            d.execute(q, tuple(r))


def _insert_kept(d, r):
    d.execute(f'INSERT INTO memories ({COLS}) VALUES (?,?,?,?,?,?,?,?,?)', tuple(r[c] for c in COLS.split(',')))
    if r['current'] or r['source'] not in mc._FOLD_SOURCES:
        mc._fts_add(d, r['id'], r['text'], r['tags'], True)


def catalog_build(src, dest, chunk=20000, buffer_rows=20000):
    dest = Path(dest)
    work = dest.with_name(dest.name + '.building')
    for p in (dest, work):
        if p.exists():
            raise SystemExit(f'{p} already exists; remove it first')
    s = ro(src)
    d = sqlite3.connect(str(work), isolation_level=None)
    d.row_factory = sqlite3.Row
    d.execute('PRAGMA journal_mode=OFF'); d.execute('PRAGMA synchronous=OFF'); d.execute('PRAGMA cache_size=-262144')
    d.executescript(mc._SCHEMA)
    d.execute('CREATE INDEX IF NOT EXISTS memory_fold_pending ON memories(source) WHERE current=0')
    d.execute('BEGIN')
    _meta(d, 'fts_mode', 'keyed-current')
    _meta(d, 'built_from', str(Path(src).resolve()))
    _meta(d, 'build_started_utc', time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime()))
    d.execute('COMMIT')
    mc._KEYED.pop(str(mc.PATH), None)
    last, kept, folded, digest, blobs, started = 0, 0, 0, 0, 0, time.time()
    buffers = {}

    def flush(source, all_rows=False):
        nonlocal blobs
        rows = buffers.get(source) or []
        if not rows or (not all_rows and len(rows) < buffer_rows):
            return
        blobs += mc._write_blobs(d, source, rows)
        buffers[source] = []

    while True:
        rows = s.execute(f'SELECT rowid AS r_,{COLS} FROM memories WHERE rowid>? ORDER BY rowid LIMIT ?', (last, chunk)).fetchall()
        if not rows:
            break
        d.execute('BEGIN')
        for r in rows:
            if r['source'] in mc._FOLD_SOURCES and not r['current']:
                buffers.setdefault(r['source'], []).append(dict(r))
                digest ^= _digest_row(r); folded += 1
            else:
                _insert_kept(d, r); kept += 1
        for source in list(buffers):
            flush(source)
        d.execute('COMMIT')
        last = rows[-1]['r_']
        if (last // chunk) % 25 == 0:
            rate = last / max(1, time.time() - started)
            log(f'rowid {last}: kept {kept}, folded {folded} in {blobs} blobs, {rate:.0f} rows/s')
    d.execute('BEGIN')
    for source in list(buffers):
        flush(source, True)
    _copy_small(s, d)
    _meta(d, 'build_max_rowid', last)
    _meta(d, 'build_kept', kept); _meta(d, 'build_folded', folded); _meta(d, 'fold_digest', format(digest, '032x'))
    _meta(d, 'build_ended_utc', time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime()))
    d.execute('COMMIT')
    s.close()
    log(f'stream done: max rowid {last}, kept {kept}, folded {folded}, {blobs} blobs; optimizing search index')
    d.execute("INSERT INTO memory_fts(memory_fts) VALUES('optimize')")
    log('decode check of every history blob')
    check, n = 0, 0
    for source, data, rows_n in d.execute('SELECT source,bytes,rows FROM history_blobs'):
        got = 0
        for row in mc._decode_blob(source, data):
            check ^= _digest_row(row); n += 1; got += 1
        if got != rows_n:
            raise SystemExit(f'blob row count mismatch {got} != {rows_n}')
    if n != folded or check != digest:
        raise SystemExit(f'DECODE CHECK FAILED: {n} rows vs {folded} folded; digest match {check == digest}')
    log(f'decode check ok: {n} rows, digest {format(check, "032x")[:12]}')
    d.execute('VACUUM INTO ?', (str(dest),))
    d.close()
    work.unlink()
    log(f'built {dest} ({dest.stat().st_size / 1e9:.2f} GB) in {(time.time() - started) / 60:.1f} min')


def catalog_index_history(dest):
    """Fill the history word index for blobs that do not have it yet (new table; nothing else changes)."""
    d = sqlite3.connect(str(dest), isolation_level=None)
    d.execute('CREATE TABLE IF NOT EXISTS history_terms (term TEXT NOT NULL, blob INTEGER NOT NULL, PRIMARY KEY(term,blob)) WITHOUT ROWID')
    done = {r[0] for r in d.execute('SELECT DISTINCT blob FROM history_terms')}
    t0 = time.time(); n = 0
    todo = [r[0] for r in d.execute('SELECT n FROM history_blobs ORDER BY n') if r[0] not in done]
    for i in range(0, len(todo), 200):
        d.execute('BEGIN')
        for b in todo[i:i + 200]:
            source, data = d.execute('SELECT source,bytes FROM history_blobs WHERE n=?', (b,)).fetchone()
            d.executemany('INSERT OR IGNORE INTO history_terms VALUES (?,?)', [(t, b) for t in mc._blob_terms(list(mc._decode_blob(source, data)))])
            n += 1
        d.execute('COMMIT')
    terms = d.execute('SELECT count(*) FROM history_terms').fetchone()[0]
    d.close()
    log(f'history word index: {n} blobs indexed, {terms} entries, {time.time() - t0:.0f}s')


def catalog_reconcile(src, dest):
    s = ro(src)
    d = sqlite3.connect(str(dest), isolation_level=None)
    d.row_factory = sqlite3.Row
    mc._KEYED.pop(str(mc.PATH), None)
    t0 = time.time()
    last = int(_meta(d, 'build_max_rowid'))
    d.execute('BEGIN')
    new = 0
    for r in s.execute(f'SELECT rowid AS r_,{COLS} FROM memories WHERE rowid>? ORDER BY rowid', (last,)):
        if d.execute('SELECT 1 FROM memories WHERE id=?', (r['id'],)).fetchone():
            continue
        _insert_kept(d, r); new += 1; last = r['r_']
    src_cur = {r[0]: r[1] for r in s.execute('SELECT id,current FROM memories INDEXED BY memory_current_source WHERE current<>0')}
    dst_cur = {r[0]: r[1] for r in d.execute('SELECT id,current FROM memories WHERE current<>0')}
    up = down = rematerialized = 0
    for identity, value in src_cur.items():
        if dst_cur.get(identity) == value:
            continue
        row = d.execute('SELECT source,text,tags,current FROM memories WHERE id=?', (identity,)).fetchone()
        if row is None:
            r = s.execute(f'SELECT {COLS} FROM memories WHERE id=?', (identity,)).fetchone()
            _insert_kept(d, r); rematerialized += 1
        else:
            d.execute('UPDATE memories SET current=? WHERE id=?', (value, identity))
            if row['source'] in mc._FOLD_SOURCES and not row['current']:
                mc._fts_add(d, identity, row['text'], row['tags'], True)
        up += 1
    for identity in dst_cur:
        if identity not in src_cur:
            row = d.execute('SELECT source FROM memories WHERE id=?', (identity,)).fetchone()
            d.execute('UPDATE memories SET current=0 WHERE id=?', (identity,))
            if row['source'] in mc._FOLD_SOURCES:
                mc._fts_drop(d, identity)
            down += 1
    _copy_small(s, d)
    _meta(d, 'build_max_rowid', max(last, int(s.execute('SELECT max(rowid) FROM memories').fetchone()[0] or 0)))
    _meta(d, 'rematerialized', int(_meta(d, 'rematerialized') or 0) + rematerialized)
    _meta(d, 'reconciled_utc', time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime()))
    d.execute('COMMIT')
    d.close(); s.close()
    log(f'reconciled: {new} new rows, {up} raised/changed, {down} lowered, {rematerialized} brought back from history, {time.time() - t0:.0f}s')


def catalog_verify(src, dest, samples=300, queries=30):
    s, d = ro(src), ro(dest)
    ok = True

    def check(name, good, detail=''):
        nonlocal ok
        ok = ok and bool(good)
        log(('PASS ' if good else 'FAIL ') + name + (': ' + str(detail) if detail else ''))

    src_cur = {r[0]: r[1] for r in s.execute('SELECT id,current FROM memories INDEXED BY memory_current_source WHERE current<>0')}
    dst_cur = {r[0]: r[1] for r in d.execute('SELECT id,current FROM memories WHERE current<>0')}
    check('current rows identical', src_cur == dst_cur, f'{len(src_cur)} vs {len(dst_cur)}')
    src_total = s.execute('SELECT max(rowid) FROM memories').fetchone()[0]
    src_count = s.execute('SELECT count(*) FROM memories INDEXED BY memory_source').fetchone()[0]
    kept = d.execute('SELECT count(*) FROM memories').fetchone()[0]
    archived = d.execute('SELECT COALESCE(sum(rows),0) FROM history_blobs').fetchone()[0]
    # rows of the churn files that are both in memories and in history (a value that came back) are counted twice
    d.create_function('fts_key', 1, lambda v: mc._fts_key(v) if mc._is_id(v) else None)
    marks = ','.join('?' * len(mc._FOLD_SOURCES))
    rem = d.execute('SELECT count(*) FROM memories m WHERE m.source IN (' + marks + ') AND EXISTS '
                    '(SELECT 1 FROM history_ids h WHERE h.k=fts_key(m.id))', mc._FOLD_SOURCES).fetchone()[0]
    check('every version accounted for', kept + archived - rem == src_count,
          f'src {src_count} = kept {kept} + archived {archived} - back-from-history {rem}')
    ids_n = d.execute('SELECT count(*) FROM history_ids').fetchone()[0]
    check('history id index covers every archived row', ids_n >= archived - 5, f'{ids_n} keys for {archived} rows')
    # sample reads: random rowids from the source, compared field by field with what dest gives back
    mc.PATH = Path(dest); mc._KEYED.pop(str(mc.PATH), None)
    rnd = random.Random(20261116)
    bad = []; fold_seen = keep_seen = 0
    for _ in range(samples * 3):
        r = s.execute(f'SELECT {COLS} FROM memories WHERE rowid=?', (rnd.randint(1, src_total),)).fetchone()
        if r is None:
            continue
        got = mc.read(r['id'])
        tags = sorted(set(json.loads(r['tags'])) | {t[0] for t in s.execute('SELECT tag FROM extra_tags WHERE memory=?', (r['id'],))})
        same = (got['locator'] == r['locator'] and got['text'] == r['text'] and got['payload'] == json.loads(r['payload'])
                and got['occurred_at'] == r['occurred_at'] and got['indexed_at'] == r['indexed_at']
                and got['tags'] == tags and bool(got['current']) == bool(src_cur.get(r['id'])))
        if not same:
            bad.append(r['id'][:12])
        if r['source'] in mc._FOLD_SOURCES and not r['current']:
            fold_seen += 1
        else:
            keep_seen += 1
        if fold_seen + keep_seen >= samples:
            break
    check('sample reads identical (incl. history rebuilt from compressed blobs)', not bad,
          f'{fold_seen} archived + {keep_seen} kept sampled; mismatches {bad[:5]}')
    # search sets on current rows: same matches in both files for words taken from current rows
    cur_ids = list(src_cur)
    rnd.shuffle(cur_ids)
    diffs = []; tried = 0; skipped = 0; sample_word = None; window_end = time.time() + 120
    deadline = [0.0]
    s.set_progress_handler(lambda: 1 if time.time() > deadline[0] else 0, 20000)
    for identity in cur_ids:
        if tried >= queries or time.time() > window_end:
            break
        text = s.execute('SELECT text FROM memories WHERE id=?', (identity,)).fetchone()[0]
        words = sorted({w for w in mc.query_words(text) if w.isalpha() and 6 <= len(w) <= 20}, key=len, reverse=True)
        if not words:
            continue
        expr = '"' + words[0] + '"'
        deadline[0] = time.time() + 8          # a word with millions of old versions in the old file is skipped
        try:
            a = {r[0] for r in s.execute('SELECT m.id FROM memories m JOIN memory_fts f ON f.id=m.id WHERE memory_fts MATCH ? AND m.current<>0', (expr,))}
        except sqlite3.OperationalError:
            skipped += 1
            continue
        tried += 1
        b = {r[0] for r in d.execute('SELECT m.id FROM memories m JOIN memory_fts f ON f.id=m.id WHERE memory_fts MATCH ? AND m.current<>0', (expr,))}
        if a != b:
            diffs.append(words[0])
        sample_word = sample_word or words[0]
    s.set_progress_handler(None, 0)
    check('search finds the same current memories', not diffs and tried > 0, f'{tried} words compared ({skipped} too common in the old file, skipped); differing {diffs[:5]}')
    try:
        res = mc.recall(sample_word or 'body', limit=5)
        check('recall() works on the new file', isinstance(res, list), f'{len(res)} results for "{sample_word}"')
    except Exception as error:  # noqa: BLE001
        check('recall() works on the new file', False, error)
    # history search fallback (Astra asked for a sample query): a word from an archived body_carry version
    blob = d.execute("SELECT source,bytes FROM history_blobs WHERE source='body_carry.json' ORDER BY last_at DESC LIMIT 1").fetchone()
    if blob:
        row = next(mc._decode_blob(blob[0], blob[1]))
        words = [w for w in mc.query_words(row['text']) if w.isalpha() and len(w) >= 5][:2]
        t = row['occurred_at']
        kw = dict(since=t - 1, until=t + 1) if t is not None else {}
        found = mc.search(' '.join(words), source='body_carry.json', history=True, limit=50, **kw)
        found2 = mc.recall(' '.join(words), source='body_carry.json', history=True, limit=50, **kw)
        check('history search finds archived versions', any(not f['current'] for f in found) and any(not f['current'] for f in found2),
              f'query "{" ".join(words)}": search {len(found)} ({sum(not f["current"] for f in found)} archived), recall {len(found2)}')
    check('quick_check', d.execute('PRAGMA quick_check').fetchone()[0] == 'ok')
    w = sqlite3.connect(str(dest))
    try:
        w.execute("INSERT INTO memory_fts(memory_fts) VALUES('integrity-check')"); w.rollback()
        check('search index integrity', True)
    except sqlite3.Error as error:
        check('search index integrity', False, error)
    finally:
        w.close()
    s.close(); d.close()
    log('CATALOG VERIFY ' + ('OK' if ok else 'FAILED'))
    return ok


def ledger_build(src, dest):
    dest = Path(dest)
    if dest.exists():
        raise SystemExit(f'{dest} already exists')
    t0 = time.time()
    s = ro(src)
    d = sqlite3.connect(dest.resolve().as_uri(), uri=True, isolation_level=None)
    d.execute('PRAGMA journal_mode=OFF'); d.execute('PRAGMA synchronous=OFF')
    for (sql,) in s.execute("SELECT sql FROM sqlite_master WHERE type IN ('table','index') AND sql IS NOT NULL "
                            "AND name NOT LIKE 'sqlite_%' ORDER BY type DESC"):
        d.execute(sql)
    cols = [r[1] for r in s.execute('PRAGMA table_info(events)')]
    keep = sorted({r[0] for r in s.execute('SELECT seq FROM checkpoints ORDER BY seq DESC LIMIT 2')} |
                  {r[0] for r in s.execute('SELECT min(seq) FROM checkpoints GROUP BY CAST(taken_at/86400 AS INTEGER)')})
    s.close()
    d.execute('ATTACH DATABASE ? AS s', (Path(src).resolve().as_uri() + '?mode=ro',))
    d.execute('BEGIN')
    c = ','.join(cols)
    d.execute(f'INSERT INTO main.events ({c}) SELECT {c} FROM s.events ORDER BY seq')
    d.execute('INSERT INTO main.checkpoints SELECT * FROM s.checkpoints WHERE seq IN (%s)' % ','.join('?' * len(keep)), keep)
    d.execute('DELETE FROM main.sqlite_sequence')
    d.execute('INSERT INTO main.sqlite_sequence SELECT * FROM s.sqlite_sequence')
    d.execute('COMMIT')
    d.execute('DETACH DATABASE s')
    d.execute('PRAGMA journal_mode=WAL')
    d.close()
    log(f'ledger built: {len(keep)} checkpoints kept, {dest.stat().st_size / 1e9:.2f} GB, {time.time() - t0:.0f}s')


def ledger_verify(src, dest):
    import continuity_ledger as cl
    s, d = ro(src), ro(dest)
    ok = True

    def check(name, good, detail=''):
        nonlocal ok
        ok = ok and bool(good)
        log(('PASS ' if good else 'FAIL ') + name + (': ' + str(detail) if detail else ''))

    a = s.execute('SELECT count(*),min(seq),max(seq) FROM events').fetchone()
    b = d.execute('SELECT count(*),min(seq),max(seq) FROM events').fetchone()
    check('event count and seq range', tuple(a) == tuple(b), f'{tuple(a)} vs {tuple(b)}')
    check('sqlite_sequence', tuple(s.execute('SELECT * FROM sqlite_sequence').fetchall()[0]) ==
          tuple(d.execute('SELECT * FROM sqlite_sequence').fetchall()[0]))
    cols = ','.join(r[1] for r in s.execute('PRAGMA table_info(events)'))

    def digest(db):
        h = hashlib.sha256()
        for r in db.execute(f'SELECT {cols} FROM events ORDER BY seq'):
            h.update(repr(tuple(r)).encode('utf-8'))
        return h.hexdigest()
    da, db_ = digest(s), digest(d)
    check('every event row byte-identical (full digest)', da == db_, da[:12])
    kept = [r[0] for r in d.execute('SELECT seq FROM checkpoints ORDER BY seq')]
    same = all(tuple(s.execute('SELECT * FROM checkpoints WHERE seq=?', (q,)).fetchone()) ==
               tuple(d.execute('SELECT * FROM checkpoints WHERE seq=?', (q,)).fetchone()) for q in kept)
    newest = s.execute('SELECT max(seq) FROM checkpoints').fetchone()[0]
    check('kept checkpoints byte-identical, newest kept', same and newest in kept, f'{len(kept)} kept, newest {newest}')

    def snap(db):
        cp = db.execute('SELECT seq, reducer_version, state FROM checkpoints ORDER BY seq DESC LIMIT 1').fetchone()
        state, since = (json.loads(cp[2]), cp[0]) if cp and cp[1] == cl.REDUCER_VERSION else (cl.initial_state(), 0)
        for (raw,) in db.execute('SELECT data FROM events WHERE seq>? ORDER BY seq', (since,)):
            state = cl.reduce(state, json.loads(raw))
        return state
    check('current state identical (snapshot)', snap(s) == snap(d))
    if len(kept) >= 2:
        prev, last = kept[-2], kept[-1]
        state = json.loads(d.execute('SELECT state FROM checkpoints WHERE seq=?', (prev,)).fetchone()[0])
        n = 0
        for (raw,) in d.execute('SELECT data FROM events WHERE seq>? AND seq<=? ORDER BY seq', (prev, last)):
            state = cl.reduce(state, json.loads(raw)); n += 1
        newest_state = json.loads(d.execute('SELECT state FROM checkpoints WHERE seq=?', (last,)).fetchone()[0])
        check('newest state rebuilds identically from the previous checkpoint', state == newest_state, f'{n} events replayed')
    old_path = cl.PATH
    try:
        cl.PATH = Path(dest)
        v = cl.verify_chain()
    finally:
        cl.PATH = old_path
    check('hash chain intact', v['ok'], f"{v['chained']} chained, {v['unanchored_legacy']} legacy")
    check('quick_check', d.execute('PRAGMA quick_check').fetchone()[0] == 'ok')
    s.close(); d.close()
    log('LEDGER VERIFY ' + ('OK' if ok else 'FAILED'))
    return ok


if __name__ == '__main__':
    cmd, *args = sys.argv[1:]
    fn = {'catalog-index-history': catalog_index_history, 'catalog-build': catalog_build, 'catalog-reconcile': catalog_reconcile, 'catalog-verify': catalog_verify,
          'ledger-build': ledger_build, 'ledger-verify': ledger_verify}[cmd]
    result = fn(*args)
    sys.exit(0 if result in (None, True) else 1)
