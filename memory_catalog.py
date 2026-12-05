"""Loss-preserving text archive and searchable index over Astra's memory books.

Source snapshots and indexed versions are retained. Search is a view over them,
not a policy for deleting memories. Unknown event times remain unknown.
"""
from silent_log import note_catch as _astra_note_catch  # rate-limited [SILENT] line for catch-alls
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import re
import os
import sqlite3
import threading
import time
import zlib
import dialogue_context
import sqlite_conn  # sqlitewal_pkg
import sqlite_spool  # sqlitewal_pkg
from response_timing import measured

ROOT = Path(__file__).parent
PATH = ROOT / 'memory_catalog.sqlite3'
SOURCES = ('people.json', 'conversations.jsonl', 'noted.jsonl', 'diary.jsonl',
           'body_questions.json', 'preoccupations.json', 'beliefs.json', 'traits.json',
           'values.json', 'identity.json', 'given_words.json', 'skills.json',
           'coping_strategies.json', 'friction.json', 'friction_retired.jsonl',
           'qualia.json', 'project.json', 'sleep_ledger.jsonl', 'watch_events.jsonl',
           'watch_video_entries.jsonl',
           'motor_memory.json', 'motor_events.jsonl', 'humour_ledger.jsonl',
           'knowledge_tags.json', 'literature_cache.json', 'claim_checks.jsonl',
           'body_log.jsonl','body_digest.jsonl','body_anticipation.jsonl','introspection_log.jsonl',
           'body_carry.json','motor_events.jsonl','source_trust.json','interlocutor_trust.json',
           'tone_memory.json','humour_state.json','named_groups.json','self_charter.json',
           'efficacy_policy.json','critic_state.json','directive_ledger.json','thread_gist.json')
_LOCK = threading.RLock()
_SYNC_LOCK = threading.Lock()
_INDEX_BATCH = 64
_STOP = set('the and that this with from have has was were are for not but you your my she her astra text source status true false none'.split())
_QUESTION_WORDS = set('what when where who did does about remember recall know can could would please tell me us our we i said say'.split())
# Small, explicit spelling/word-form groups. These broaden retrieval, not facts.
_WORD_FORMS = (('creator','created'), ('paint','painting','painted'),
               ('draw','drawing','drawn'), ('color','colour','colors','colours'),
               ('favorite','favourite'), ('learn','learned','learnt','learning'))


def query_words(query):
    return [w.lower() for w in re.findall(r'[\w-]+',str(query))
            if w.lower() not in _STOP | _QUESTION_WORDS][:30]


def query_expression(query):
    groups=[]
    for word in query_words(query):
        forms=next((group for group in _WORD_FORMS if word in group),(word,))
        groups.append('('+' OR '.join('"'+form+'"' for form in forms)+')')
    return ' AND '.join(groups)


def excerpt(text, query, length=1000, start=None):
    """Return the matching passage with honest offsets into the preserved text."""
    if start is None:
        positions=[]
        for word in query_words(query):
            forms=next((group for group in _WORD_FORMS if word in group),(word,))
            for form in forms:
                match=re.search(r'(?<!\w)'+re.escape(form)+r'(?!\w)',text,re.IGNORECASE)
                if match:positions.append(match.start())
        start=max(0,min(positions)-160) if positions else 0
    start=max(0,int(start))
    end=min(len(text),start+length)
    return {'text':text[start:end], 'excerpt_start':start, 'characters':len(text),
            'next_start':end if end<len(text) else None}


_SCHEMA = '''
        CREATE TABLE IF NOT EXISTS memories (
          id TEXT PRIMARY KEY, source TEXT NOT NULL, locator TEXT NOT NULL,
          text TEXT NOT NULL, payload TEXT NOT NULL, tags TEXT NOT NULL,
          occurred_at REAL, indexed_at REAL NOT NULL, current INTEGER NOT NULL);
        CREATE INDEX IF NOT EXISTS memory_source ON memories(source,locator);
        CREATE INDEX IF NOT EXISTS memory_current_source ON memories(source,id) WHERE current<>0;
        CREATE TABLE IF NOT EXISTS sources (source TEXT PRIMARY KEY, fingerprint TEXT, checked_at REAL);
        CREATE TABLE IF NOT EXISTS source_checkpoints (
          source TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, byte_count INTEGER NOT NULL,
          prefix_sha256 TEXT NOT NULL, line_count INTEGER NOT NULL, ended_newline INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS snapshots (hash TEXT PRIMARY KEY, source TEXT, captured_at REAL, bytes BLOB);
        CREATE TABLE IF NOT EXISTS extra_tags (memory TEXT, tag TEXT, PRIMARY KEY(memory,tag));
        CREATE VIRTUAL TABLE IF NOT EXISTS memory_fts USING fts5(id UNINDEXED,text,tags,tokenize='unicode61');
        CREATE TABLE IF NOT EXISTS source_hashes (source TEXT PRIMARY KEY, sha256 TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS catalog_meta (key TEXT PRIMARY KEY, value TEXT);
        CREATE TABLE IF NOT EXISTS history_blobs (n INTEGER PRIMARY KEY, sha256 TEXT UNIQUE NOT NULL, source TEXT NOT NULL,
          rows INTEGER NOT NULL, first_at REAL, last_at REAL, codec TEXT NOT NULL, bytes BLOB NOT NULL);
        CREATE INDEX IF NOT EXISTS history_blob_source ON history_blobs(source,last_at);
        CREATE TABLE IF NOT EXISTS history_ids (k INTEGER NOT NULL, blob INTEGER NOT NULL, PRIMARY KEY(k,blob)) WITHOUT ROWID;
        CREATE TABLE IF NOT EXISTS history_terms (term TEXT NOT NULL, blob INTEGER NOT NULL, PRIMARY KEY(term,blob)) WITHOUT ROWID;
        '''

# storage_pkg (Wren for Jasper, 16 Nov 2026; t1478u "All of them sound like a solid plan"). Nothing she wrote
# is dropped; repeats are condensed. Switches (each off unless "1"; run_astra.bat turns them on):
#   ASTRA_CATALOG_SKIP_SAME       a source file whose bytes are unchanged (same SHA-256) is not re-parsed.
#   ASTRA_CATALOG_STABLE_LOCATORS body_log / body_anticipation / body_digest lines get a locator from their own
#                                 time and content hash ("at:<time>#<hash12>") instead of "line:N", so an hourly
#                                 trim that shifts line numbers no longer re-saves every kept line.
#   ASTRA_CATALOG_FILE_HISTORY    in a compacted ("keyed-current") catalog, superseded versions of the churn
#                                 files (_FOLD_SOURCES) are moved, a few thousand at a time, into zlib-compressed,
#                                 SHA-256-keyed history blobs; read(id) and history searches still find them.
#   ASTRA_CATALOG_FTS_CURRENT_ONLY used by catalog_compact.py: the new file's search index holds current rows of
#                                 the churn files only (other sources keep every version indexed, as before).
#   ASTRA_BACKUP_VACUUM_INTO      the daily copy is made with a WAL checkpoint then VACUUM INTO (compact copy).
# A catalog marked keyed-current (catalog_meta fts_mode) keeps this rule whatever the switches say: a churn-file
# row is in memory_fts exactly while it is current, at FTS rowid = first 64 bits of its id. Older files keep the
# old rule (every row indexed at insert). Rollback of the file format = swap the old catalog file back.
_FOLD_SOURCES = ('body_carry.json','body_log.jsonl','body_anticipation.jsonl','body_digest.jsonl',
                 'identity.json','beliefs.json')
_STABLE_SOURCES = ('body_log.jsonl','body_anticipation.jsonl','body_digest.jsonl')
_BLOB_ROWS = 2000
_KEYED = {}
_FOLD_STATE = {'last': 0.0}
_ARCHIVE_SCAN_SECONDS = 6.0
_ARCHIVE_SCAN_BLOBS = 2000
_HEXISH = re.compile(r'^[0-9a-f-]{12,}$')


def _blob_terms(rows):
    """Words that appear in a blob (letters required; long hex ids and numbers left out) for the history word index."""
    terms = set()
    for r in rows:
        for w in re.findall(r'[\w-]+', r['text'].casefold()):
            if 3 <= len(w) <= 40 and not w.isdigit() and not _HEXISH.match(w) and any(c.isalpha() for c in w):
                terms.add(w)
    return terms


def _switch(name):
    return os.environ.get(name, '').strip() == '1'


def _keyed(db):
    key = str(PATH)
    value = _KEYED.get(key)
    if value is None:
        try:
            row = db.execute("SELECT value FROM catalog_meta WHERE key='fts_mode'").fetchone()
        except sqlite3.OperationalError:
            row = None
        value = _KEYED[key] = bool(row and row[0] == 'keyed-current')
    return value


def _fts_key(identity):
    return int(str(identity)[:16], 16) - (1 << 63)


def _is_id(identity):
    return isinstance(identity, str) and re.fullmatch(r'[0-9a-f]{64}', identity) is not None


def _fts_add(db, identity, text, tags, keyed=None):
    if keyed is None: keyed = _keyed(db)
    if keyed and _is_id(identity):
        try:
            db.execute('INSERT INTO memory_fts(rowid,id,text,tags) VALUES (?,?,?,?)', (_fts_key(identity), identity, text, tags))
            return
        except sqlite3.IntegrityError:  # two ids share 64 bits: index it under a fresh rowid instead
            pass
    db.execute('INSERT INTO memory_fts(id,text,tags) VALUES (?,?,?)', (identity, text, tags))


def _fts_drop(db, identity):
    if _is_id(identity):
        row = db.execute('SELECT id FROM memory_fts WHERE rowid=?', (_fts_key(identity),)).fetchone()
        if row is None:
            return
        if row[0] == identity:
            db.execute('DELETE FROM memory_fts WHERE rowid=?', (_fts_key(identity),))
            return
    db.execute('DELETE FROM memory_fts WHERE id=?', (identity,))


def _row_time(row):
    return row['occurred_at'] if row['occurred_at'] is not None else row['indexed_at']


def _encode_rows(rows):
    lines = []
    for r in rows:
        text = r['text']
        lines.append(json.dumps([r['id'], r['locator'], None if text == r['locator'] + '\n' + r['payload'] else text,
                                 r['payload'], r['tags'], r['occurred_at'], r['indexed_at']],
                                ensure_ascii=False, separators=(',', ':')))
    return zlib.compress('\n'.join(lines).encode('utf-8'), 6)


def _decode_blob(source, data):
    for line in zlib.decompress(data).decode('utf-8').split('\n'):
        identity, locator, text, raw, tags, occurred, indexed = json.loads(line)
        yield {'id': identity, 'source': source, 'locator': locator,
               'text': locator + '\n' + raw if text is None else text, 'payload': raw, 'tags': tags,
               'occurred_at': occurred, 'indexed_at': indexed, 'current': 0}


def _write_blobs(db, source, rows):
    """Store rows (already removed from search) as compressed history blobs. Returns blob count."""
    rows = sorted(rows, key=lambda r: (r['locator'], r['indexed_at'], r['id']))
    made = 0
    for start in range(0, len(rows), _BLOB_ROWS):
        part = rows[start:start + _BLOB_ROWS]
        data = _encode_rows(part)
        digest = hashlib.sha256(data).hexdigest()
        times = [_row_time(r) for r in part]
        db.execute('INSERT OR IGNORE INTO history_blobs(sha256,source,rows,first_at,last_at,codec,bytes) VALUES (?,?,?,?,?,?,?)',
                   (digest, source, len(part), min(times), max(times), 'zlib-jsonl-v1', data))
        n = db.execute('SELECT n FROM history_blobs WHERE sha256=?', (digest,)).fetchone()[0]
        db.executemany('INSERT OR IGNORE INTO history_ids VALUES (?,?)', [(_fts_key(r['id']), n) for r in part if _is_id(r['id'])])
        db.executemany('INSERT OR IGNORE INTO history_terms VALUES (?,?)', [(t, n) for t in _blob_terms(part)])
        made += 1
    return made


def fold_history(max_rows=5000):
    """Move superseded churn-file versions into compressed history blobs (compacted catalog only)."""
    if not _switch('ASTRA_CATALOG_FILE_HISTORY'):
        return 0
    marks = ','.join('?' * len(_FOLD_SOURCES))
    with _LOCK, database() as db:
        if not _keyed(db):
            return 0
        db.execute('CREATE INDEX IF NOT EXISTS memory_fold_pending ON memories(source) WHERE current=0')
        db.commit()
        db.execute('BEGIN IMMEDIATE')
        rows = [dict(r) for r in db.execute('SELECT rowid AS r_, * FROM memories '
                                            'WHERE current=0 AND source IN (' + marks + ') LIMIT ?',
                                            (*_FOLD_SOURCES, int(max_rows)))]
        by_source = {}
        for r in rows:
            by_source.setdefault(r['source'], []).append(r)
        for source, part in by_source.items():
            _write_blobs(db, source, part)
        db.executemany('DELETE FROM memories WHERE rowid=? AND current=0', [(r['r_'],) for r in rows])
    return len(rows)


def _fold_tick():
    if not _switch('ASTRA_CATALOG_FILE_HISTORY') or time.time() - _FOLD_STATE['last'] < 60:
        return 0
    _FOLD_STATE['last'] = time.time()
    total, started = 0, time.time()
    while time.time() - started < 3.0:
        n = fold_history(5000)
        total += n
        if n < 5000:
            break
        time.sleep(0.2)
    if total:
        _backup_log().info('[CATALOG_HISTORY] folded %d superseded churn-file versions into compressed history', total)
    return total


def _archived(db, identity):
    if not _is_id(identity):
        return None
    try:
        blobs = db.execute('SELECT b.source, b.bytes FROM history_ids h JOIN history_blobs b ON b.n=h.blob WHERE h.k=?',
                           (_fts_key(identity),)).fetchall()
    except sqlite3.OperationalError:
        return None
    for source, data in blobs:
        for row in _decode_blob(source, data):
            if row['id'] == identity:
                return row
    return None


def _scope_ok(raw):
    if not dialogue_context.is_discord():
        return True
    try:
        payload = json.loads(raw)
    except ValueError:
        return False
    return (isinstance(payload, dict) and payload.get('dialogue_scope') == dialogue_context.scope_key()
            and bool(dialogue_context.visible(payload)))


def _archive_matches(db, groups, tag, since, until, source, want, need_all):
    """History keyword fallback over superseded churn-file versions (pending fold + compressed blobs).
    Newest first, bounded in time; returns (rows, report)."""
    report = {'method': 'history archive scan', 'blobs_scanned': 0, 'complete': True}
    if source and source not in _FOLD_SOURCES:
        return [], report
    sources = [source] if source else list(_FOLD_SOURCES)
    try:
        if not db.execute('SELECT 1 FROM history_blobs LIMIT 1').fetchone() and not _keyed(db):
            return [], report
    except sqlite3.OperationalError:
        return [], report
    lo = _as_timestamp(since) if since not in (None, '') else None
    hi = _as_timestamp(until) if until not in (None, '') else None
    tag = str(tag).lower().lstrip('#') if tag else ''
    forms = [f.casefold() for g in groups for f in g]
    out, seen, started = [], set(), time.time()

    def consider(row):
        if row['id'] in seen:
            return
        if lo is not None and (row['occurred_at'] is None or row['occurred_at'] < lo): return
        if hi is not None and (row['occurred_at'] is None or row['occurred_at'] > hi): return
        if groups:
            tokens = set(re.findall(r'[\w-]+', row['text'].casefold()))
            matched = [g for g in groups if tokens.intersection(g)]
            if not matched or (need_all and len(matched) < len(groups)) or (not need_all and len(matched) / len(groups) < .5):
                return
        if tag:
            try:
                tags = set(json.loads(row['tags']))
            except ValueError:
                tags = set()
            if tag not in tags and not db.execute('SELECT 1 FROM extra_tags WHERE memory=? AND tag=?', (row['id'], tag)).fetchone():
                return
        if not _scope_ok(row['payload']):
            return
        seen.add(row['id'])
        out.append(dict(row, lexical_rank=0.0))

    marks = ','.join('?' * len(sources))
    if _keyed(db):
        for r in db.execute('SELECT * FROM memories WHERE current=0 AND source IN (' + marks + ') LIMIT 20000', sources):
            consider(dict(r))
    clauses, params = ['source IN (' + marks + ')'], list(sources)
    if lo is not None: clauses.append('last_at>=?'); params.append(lo)
    if hi is not None: clauses.append('first_at<=?'); params.append(hi)
    # history word index: only blobs that hold the asked words are opened (all words for search, any for recall)
    indexed = groups and db.execute('SELECT 1 FROM history_terms LIMIT 1').fetchone() is not None
    if indexed:
        report['method'] = 'history archive (word index)'
        parts = []
        for g in groups:
            forms_g = [f.casefold() for f in g]
            parts.append('n IN (SELECT blob FROM history_terms WHERE term IN (' + ','.join('?' * len(forms_g)) + '))')
            params_g = forms_g
            parts[-1] = (parts[-1], params_g)
        if need_all:
            for sql, ps in parts: clauses.append(sql); params.extend(ps)
        else:
            clauses.append('(' + ' OR '.join(sql for sql, _ in parts) + ')')
            for _, ps in parts: params.extend(ps)
    for source_name, data in db.execute('SELECT source, bytes FROM history_blobs WHERE ' + ' AND '.join(clauses) +
                                        ' ORDER BY last_at DESC LIMIT ?', params + [_ARCHIVE_SCAN_BLOBS]):
        if len(out) >= want or time.time() - started > _ARCHIVE_SCAN_SECONDS or (not indexed and report['blobs_scanned'] >= 400):
            report['complete'] = False
            break
        report['blobs_scanned'] += 1
        for line in zlib.decompress(data).decode('utf-8').split('\n'):
            if forms and not any(f in line.casefold() for f in forms):
                continue
            identity, locator, text, raw, tags, occurred, indexed = json.loads(line)
            consider({'id': identity, 'source': source_name, 'locator': locator,
                      'text': locator + '\n' + raw if text is None else text, 'payload': raw, 'tags': tags,
                      'occurred_at': occurred, 'indexed_at': indexed, 'current': 0})
    return out, report


def _line_locator(name, number, line, payload, seen):
    if name not in _STABLE_SOURCES or not _switch('ASTRA_CATALOG_STABLE_LOCATORS'):
        return 'line:' + str(number)
    at = _time(payload)
    base = ('at:' + repr(float(at)) if at is not None else 'at:unknown') + '#' + hashlib.sha256(line.strip().encode('utf-8')).hexdigest()[:12]
    n = seen.get(base, 0)
    seen[base] = n + 1
    return base if n == 0 else base + '~' + str(n)


def _same_content(name, digest):
    with database(read_only=True) as db:
        row = db.execute('SELECT sha256 FROM source_hashes WHERE source=?', (name,)).fetchone()
    return bool(row and row[0] == digest)


def _remember_content(name, digest, fingerprint=None):
    with _LOCK, database() as db:
        db.execute('INSERT OR REPLACE INTO source_hashes VALUES (?,?)', (name, digest))
        if fingerprint is not None:
            db.execute('INSERT OR REPLACE INTO sources VALUES (?,?,?)', (name, fingerprint, time.time()))
            db.execute('UPDATE source_checkpoints SET fingerprint=? WHERE source=?', (fingerprint, name))


def _init_schema(db):
    db.executescript(_SCHEMA)


@contextmanager
def database(read_only=False):
    # sqlitewal_pkg (ASTRA_SQLITE_WAL): WAL + busy timeout, schema once per process, and read_only=True opens
    # the file mode=ro with no write transaction (search, recall, read, stats, fingerprint checks, backup).
    PATH.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite_conn.connect(PATH, timeout=30, init=_init_schema, read_only=read_only)
    db.row_factory = sqlite3.Row
    # Scope checks happen in SQL before ranking windows and pagination. The
    # payload must carry both a valid typed boundary and its matching key;
    # a copied key alone cannot make an old/private record visible remotely.
    def visible_payload(raw):
        try:
            return int(dialogue_context.visible(json.loads(raw)))
        except (ValueError, TypeError):
            return 0
    db.create_function('astra_dialogue_visible', 1, visible_payload)
    try:
        with db:
            yield db
    finally:
        db.close()


def _time(payload):
    if not isinstance(payload, dict):
        return None
    for key in ('at','ts','timestamp','answered','created_at','updated_at','time','date','day'):
        value = payload.get(key)
        if value is None or isinstance(value,bool):
            continue
        try:
            number = float(value)
            if math.isfinite(number) and 0 < number < 253402300799:
                return number
        except (ValueError,TypeError):
            try:
                date = datetime.fromisoformat(str(value).replace('Z','+00:00'))
                # A date without an offset has unknown timezone; do not invent UTC.
                if date.tzinfo:
                    return date.timestamp()
            except ValueError:
                pass
    return None


def _tags(source, text, payload):
    tags = {re.sub(r'[^\w-]+','-',Path(source).stem.lower()).strip('-')}
    tags.update(re.findall(r'#([\w-]+)',text.lower()))
    if isinstance(payload,dict):
        raw = payload.get('tags',[])
        if isinstance(raw,str): raw=raw.split()
        if isinstance(raw,list): tags.update(str(t).lower().lstrip('#') for t in raw)
        for field in ('speaker','category','verdict','kind','status'):
            if payload.get(field): tags.add(re.sub(r'[^\w-]+','-',str(payload[field]).lower()))
    counts={}
    for word in re.findall(r'\b[^\W\d_][\w-]{2,}\b',text.lower()):
        if word not in _STOP: counts[word]=counts.get(word,0)+1
    tags.update(sorted(counts,key=lambda w:(-counts[w],w))[:12])
    return sorted(t[:60] for t in tags if t)


def _prepare(source, locator, payload, text=None):
    raw=json.dumps(payload,ensure_ascii=False,sort_keys=True)
    if text is None and isinstance(payload,dict) and payload.get('kind')=='numeric-reference':
        text=locator+' numeric reference ('+str(len(payload['values']))+' values; full array retained in payload)'
    else:
        text=locator+'\n'+raw if text is None else str(text)
    identity=hashlib.sha256((source+'\0'+locator+'\0'+raw+'\0'+text).encode()).hexdigest()
    active=not (isinstance(payload,dict) and payload.get('superseded_at'))
    tags=json.dumps(_tags(source,text,payload),ensure_ascii=False)
    return identity,source,locator,text,raw,tags,_time(payload),time.time(),int(active)


def _put_prepared(db, row, activate=True):
    identity,source,locator,text,raw,tags,occurred,indexed,active=row
    keyed=_keyed(db) and source in _FOLD_SOURCES   # storage_pkg: churn-file rows are searchable only while current
    found=db.execute('SELECT current,text,tags FROM memories WHERE id=?',(identity,)).fetchone()
    if activate:
        payload = json.loads(raw)
        scope = payload.get('dialogue_scope', 'local') if isinstance(payload, dict) else 'local'
        if keyed:
            for (old,) in db.execute("SELECT id FROM memories WHERE source=? AND locator=? AND id<>? AND current<>0 "
                                     "AND COALESCE(json_extract(payload, '$.dialogue_scope'),'local')=?",
                                     (source,locator,identity,scope)).fetchall():
                _fts_drop(db,old)
        db.execute("UPDATE memories SET current=0 WHERE source=? AND locator=? AND id<>? AND current<>0 "
                   "AND COALESCE(json_extract(payload, '$.dialogue_scope'),'local')=?",
                   (source,locator,identity,scope))
    if found:
        if activate and found['current'] != active:
            db.execute('UPDATE memories SET current=? WHERE id=?',(active,identity))
            if keyed and bool(active) != bool(found['current']):
                if active: _fts_add(db,identity,found['text'],found['tags'],True)
                else: _fts_drop(db,identity)
    else:
        db.execute('INSERT INTO memories VALUES (?,?,?,?,?,?,?,?,?)',
                   (identity,source,locator,text,raw,tags,occurred,indexed,active if activate else 0))
        if not keyed or (active and activate):
            _fts_add(db,identity,text,tags)
    return identity


def _put(db, source, locator, payload, text=None):
    return _put_prepared(db,_prepare(source,locator,payload,text))


def capture(source, locator, payload, text=None):
    """Synchronous durable write; a disk error must reach the caller."""
    from response_timing import span
    if dialogue_context.is_discord():
        # Importers retain the producer's original boundary. Assigning the
        # ambient room here would publish an entire legacy book into it.
        if not isinstance(payload, dict) or not isinstance(payload.get('dialogue_context'), dict):
            raise ValueError('A remote memory capture needs its original conversation boundary.')
        context = dialogue_context.normalize(payload['dialogue_context'])
        if payload.get('dialogue_scope') != dialogue_context.scope_key(context):
            raise ValueError('Memory conversation metadata is incomplete or inconsistent.')
    row=_prepare(str(source),str(locator),payload,text)
    # sqlitewal_pkg (ASTRA_SQLITE_SPOOL): a write still locked after the busy timeout and retries is spooled to
    # memory_catalog.sqlite3.spool.jsonl and applied in order by the background writer, not dropped.
    return sqlite_spool.write('memory_catalog','capture',{'row':list(row)},fallback=row[0])


def _capture_tx(payload, replay=None):
    from response_timing import span
    row=tuple(payload['row'])
    with span('memory.capture_lock_wait'):
        _LOCK.acquire()
    try:
        with span('memory.capture_write'),database() as db:
            return _put_prepared(db,row)
    finally:
        _LOCK.release()


def _rows(value, path='$', inherited=None, inherited_scope=None):
    if isinstance(value,dict):
        scope = ({k: value[k] for k in ('dialogue_context', 'dialogue_scope') if k in value}
                 if 'dialogue_context' in value or 'dialogue_scope' in value else inherited_scope)
        scalar={k:v for k,v in value.items() if not isinstance(v,(dict,list))
                and k not in ('dialogue_context', 'dialogue_scope')}
        if scalar:
            if _time(scalar) is None and inherited is not None: scalar['at']=inherited
            scalar.update(scope or {})
            yield path,scalar
        stamp=_time(value) or inherited
        for key,child in value.items():
            if key not in ('dialogue_context', 'dialogue_scope') and isinstance(child,(dict,list)):
                yield from _rows(child,path+'/'+str(key),stamp,scope)
    elif isinstance(value,list):
        if value and all(isinstance(v,(int,float)) for v in value):
            yield path,dict({'values':value,'at':inherited,'kind':'numeric-reference'}, **(inherited_scope or {}))
            return
        for i,child in enumerate(value):
            if isinstance(child,(dict,list)): yield from _rows(child,path+'/'+str(i),inherited,inherited_scope)
            elif child is not None: yield path+'/'+str(i),dict({'text':str(child),'at':inherited}, **(inherited_scope or {}))
    elif isinstance(value,str):
        yield path,dict({'text':value,'at':inherited}, **(inherited_scope or {}))


def _archive_source(name, data, malformed=False):
    digest=hashlib.sha256(data).hexdigest()
    with _LOCK,database() as db:
        if malformed or not db.execute('SELECT 1 FROM snapshots WHERE source=?',(name,)).fetchone():
            db.execute('INSERT OR IGNORE INTO snapshots VALUES (?,?,?,?)',(digest,name,time.time(),data))


def _publish_source(name, fingerprint, rows, checkpoint=None):
    # The temporary membership table survives batch commits on this connection.
    # New versions remain archived until one final transaction publishes the
    # complete source. Conversation capture can commit between batches.
    with database() as db:
        db.execute('CREATE TEMP TABLE incoming (id TEXT PRIMARY KEY, active INTEGER)')
        batch=[]
        for locator,payload in rows:
            batch.append(_prepare(name,locator,payload))
            if len(batch)>=_INDEX_BATCH:
                _stage_batch(db,batch);batch=[]
        if batch:_stage_batch(db,batch)
        with _LOCK:
            keyed=_keyed(db) and name in _FOLD_SOURCES
            if keyed:
                for (old,) in db.execute('SELECT id FROM memories WHERE source=? AND current<>0 '
                                         'AND id NOT IN (SELECT id FROM incoming WHERE active=1)',(name,)).fetchall():
                    _fts_drop(db,old)
                rising=db.execute('SELECT id,text,tags FROM memories WHERE current=0 '
                                  'AND id IN (SELECT id FROM incoming WHERE active=1)').fetchall()
            db.execute('UPDATE memories SET current=0 WHERE source=? AND current<>0 '
                       'AND id NOT IN (SELECT id FROM incoming WHERE active=1)',(name,))
            db.execute('UPDATE memories SET current=1 WHERE current=0 '
                       'AND id IN (SELECT id FROM incoming WHERE active=1)')
            if keyed:
                for r in rising: _fts_add(db,r[0],r[1],r[2],True)
            db.execute('INSERT OR REPLACE INTO sources VALUES (?,?,?)',(name,fingerprint,time.time()))
            if checkpoint is not None:
                db.execute('INSERT OR REPLACE INTO source_checkpoints VALUES (?,?,?,?,?,?)',
                           (name,fingerprint,*checkpoint))
            db.commit()


def _publish_append(name, fingerprint, rows, checkpoint):
    """Publish verified new JSONL lines without revisiting prior locators."""
    with database() as db:
        db.execute('CREATE TEMP TABLE incoming (id TEXT PRIMARY KEY, active INTEGER)')
        batch=[]
        for locator,payload in rows:
            batch.append(_prepare(name,locator,payload))
            if len(batch)>=_INDEX_BATCH:
                _stage_batch(db,batch);batch=[]
        if batch:_stage_batch(db,batch)
        with _LOCK:
            keyed=_keyed(db) and name in _FOLD_SOURCES
            rising=db.execute('SELECT id,text,tags FROM memories WHERE current=0 '
                              'AND id IN (SELECT id FROM incoming WHERE active=1)').fetchall() if keyed else []
            db.execute('UPDATE memories SET current=1 WHERE current=0 '
                       'AND id IN (SELECT id FROM incoming WHERE active=1)')
            for r in rising: _fts_add(db,r[0],r[1],r[2],True)
            db.execute('INSERT OR REPLACE INTO sources VALUES (?,?,?)',(name,fingerprint,time.time()))
            db.execute('INSERT OR REPLACE INTO source_checkpoints VALUES (?,?,?,?,?,?)',
                       (name,fingerprint,*checkpoint))
            db.commit()


def _stage_batch(db, rows):
    with _LOCK:
        for row in rows:
            _put_prepared(db,row,activate=False)
            db.execute('INSERT OR IGNORE INTO incoming VALUES (?,?)',(row[0],row[-1]))
        db.commit()
    time.sleep(0)  # Give a waiting foreground capture a scheduling opportunity.


@measured('memory.index_files')
def sync():
    report={'indexed_sources':[],'unchanged':[],'missing':[],'errors':[]}
    with _SYNC_LOCK:
        for name in dict.fromkeys(SOURCES):
            path=ROOT/name
            if not path.is_file(): report['missing'].append(name);continue
            try:
                stat=path.stat();fingerprint='v4:'+str(stat.st_mtime_ns)+':'+str(stat.st_size)
                with database(read_only=True) as db:
                    old=db.execute('SELECT fingerprint FROM sources WHERE source=?',(name,)).fetchone()
                    checkpoint=db.execute('SELECT fingerprint,byte_count,prefix_sha256,line_count,ended_newline '
                                          'FROM source_checkpoints WHERE source=?',(name,)).fetchone() if path.suffix=='.jsonl' else None
                if old and old[0]==fingerprint: report['unchanged'].append(name);continue
                data=path.read_bytes()
                digest=hashlib.sha256(data).hexdigest()
                if _switch('ASTRA_CATALOG_SKIP_SAME') and old and _same_content(name,digest):
                    _remember_content(name,digest,fingerprint)   # storage_pkg: same bytes, nothing to re-save
                    report['unchanged'].append(name);continue
                if (path.suffix=='.jsonl' and old and checkpoint and checkpoint['fingerprint']==old[0]
                        and checkpoint['ended_newline'] and len(data)>checkpoint['byte_count']
                        and hashlib.sha256(data[:checkpoint['byte_count']]).hexdigest()==checkpoint['prefix_sha256']):
                    try:
                        tail=data[checkpoint['byte_count']:].decode('utf-8-sig')
                        added=[];seen={}
                        for number,line in enumerate(tail.splitlines(),checkpoint['line_count']+1):
                            if line.strip():
                                value=json.loads(line)
                                added.append((_line_locator(name,number,line,value,seen),value))
                    except (UnicodeError,ValueError):
                        pass  # An incomplete or changed tail takes the full validation path.
                    else:
                        state=(len(data),hashlib.sha256(data).hexdigest(),
                               checkpoint['line_count']+len(tail.splitlines()),int(data.endswith(b'\n')))
                        _publish_append(name,fingerprint,added,state)
                        if _switch('ASTRA_CATALOG_SKIP_SAME'): _remember_content(name,digest)
                        report['indexed_sources'].append({'source':name,'records':len(added),'mode':'append'})
                        continue
                _archive_source(name,data)
                decoded=data.decode('utf-8-sig')
                rows=[]
                errors_before=len(report['errors'])
                if path.suffix=='.jsonl':
                    seen={}
                    for number,line in enumerate(decoded.splitlines(),1):
                        if not line.strip():continue
                        try:
                            value=json.loads(line)
                            rows.append((_line_locator(name,number,line,value,seen),value))
                        except ValueError as error:
                            report['errors'].append(name+': line '+str(number)+': '+str(error))
                            _archive_source(name,data,malformed=True)
                else:
                    rows=list(_rows(json.loads(decoded)))
                state=(len(data),hashlib.sha256(data).hexdigest(),
                       len(decoded.splitlines()),int(data.endswith(b'\n'))) if path.suffix=='.jsonl' and len(report['errors'])==errors_before else None
                _publish_source(name,fingerprint,rows,checkpoint=state)
                if _switch('ASTRA_CATALOG_SKIP_SAME') and len(report['errors'])==errors_before: _remember_content(name,digest)
                report['indexed_sources'].append({'source':name,'records':len(rows)})
            except (OSError,ValueError,UnicodeError) as error:
                report['errors'].append(name+': '+str(error))
            except sqlite3.OperationalError as error:
                # ASTRA_INDEX_LOCK_PER_SOURCE (default 1): a busy index fails this one source, which is
                # reported and retried next minute; the other sources, the database import and the
                # daily backup still run. 0 = the error ends the whole refresh, exactly as before.
                if os.environ.get('ASTRA_INDEX_LOCK_PER_SOURCE','1')=='0':
                    raise
                report['errors'].append(name+': '+str(error)+' (retried next refresh)')
    return report


@measured('memory.index_databases')
def sync_databases():
    report={'indexed':{},'errors':[]}
    try:
        import turn_journal
        report['conversation_index']=turn_journal.index_conversations(limit=200)
    except (sqlite3.Error,ValueError,OSError) as error:
        report['errors'].append('turn_journal: '+str(error))
    for name in ('astra_memories/chroma.sqlite3','activities.sqlite3'):
        path=ROOT/name
        if not path.is_file():continue
        try:
            source_db=sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)
            try:
                source_db.execute('BEGIN')
                if name=='activities.sqlite3':
                    rows=[('activities',r[0],json.loads(r[1]),None) for r in source_db.execute('SELECT id,data FROM events')]
                else:
                    by_id={}
                    for mid,key,string,integer,number,boolean in source_db.execute('''SELECT e.embedding_id,m.key,m.string_value,m.int_value,m.float_value,m.bool_value
                              FROM embeddings e JOIN embedding_metadata m ON m.id=e.id'''):
                        by_id.setdefault(mid,{})[key]=next((v for v in (string,integer,number,boolean) if v is not None),None)
                    rows=[]
                    for mid,meta in by_id.items():
                        document=meta.pop('chroma:document',None)
                        if document is not None: rows.append(('vessel',mid,meta,document))
            finally:
                source_db.close()
            # Release the source database snapshot before touching the index.
            # In particular, do not hold Chroma's read transaction during import.
            for offset in range(0,len(rows),_INDEX_BATCH):
                prepared=[_prepare(src,locator,payload,text) for src,locator,payload,text
                          in rows[offset:offset+_INDEX_BATCH]]
                with _LOCK,database() as db:
                    for row in prepared:_put_prepared(db,row)
                time.sleep(0)
            report['indexed'][name]=len(rows)
        except (sqlite3.Error,ValueError,OSError) as error:
            report['errors'].append(name+': '+str(error))
    return report


def backup(destination):
    """Consistent copy, including committed SQLite pages still in a journal."""
    destination=Path(destination)
    destination.parent.mkdir(parents=True,exist_ok=True)
    if destination.exists():raise ValueError('Choose a new backup filename.')
    if _switch('ASTRA_BACKUP_VACUUM_INTO'):
        # storage_pkg: fold the WAL into the file, then write a compact copy beside it and rename it into place,
        # so a half-written copy never carries a catalog-*.sqlite3 name.
        tmp=destination.with_name(destination.name+'.tmp')
        try: tmp.unlink()
        except FileNotFoundError: pass
        try:
            with database() as db: db.execute('PRAGMA wal_checkpoint(PASSIVE)').fetchall()
        except sqlite3.Error as error:
            _backup_log().warning('[BACKUP] WAL checkpoint before the copy skipped: %s', error)
        with database(read_only=True) as source:
            source.execute('VACUUM INTO ?',(str(tmp),))
        target=sqlite3.connect(str(tmp))
        try: target.execute('PRAGMA journal_mode=DELETE')
        finally: target.close()
        os.replace(tmp,destination)
        return str(destination)
    with database(read_only=True) as source:
        target=sqlite3.connect(str(destination))
        try:
            source.backup(target)
            if sqlite_conn.wal_on():
                target.execute('PRAGMA journal_mode=DELETE')  # sqlitewal_pkg: a dated copy stays one plain file
        finally:target.close()
    return str(destination)


# ASTRA_BACKUP_KEEP_LATEST (default off; only "1" turns it on). Off = the old behaviour: one dated copy a
# day in memory_backups, none ever removed. On: the newest dated copy is checked in a background thread
# (SQLite header, page_count x page_size == file size, read-only PRAGMA quick_check). A pass writes
# <name>.ok; a definite fail writes <name>.fail and that copy is not checked again. Only copies older than
# the newest copy with a valid .ok are removed; with no valid .ok nothing is removed. A copy Windows reports
# as in use (WinError 32) is tried again a few times, then again on the next minute's pass. Only names like
# catalog-YYYYMMDD-HHMMSS.sqlite3 inside memory_backups are ever considered; the live catalog is not.
_BACKUP_NAME = re.compile(r'^catalog-\d{8}-\d{6}\.sqlite3$')
_BACKUP_STATE_LOCK = threading.Lock()
_BACKUP_PRUNE_LOCK = threading.Lock()
_BACKUP_VERIFYING = set()
_BACKUP_RETRY_AT = {}
_BACKUP_IN_USE_NOTED = set()
_BACKUP_PRUNE_TRIES = 3
_BACKUP_PRUNE_WAIT = 1.0
_BACKUP_RECHECK_AFTER = 3600.0


def _keep_latest_on():
    return os.environ.get('ASTRA_BACKUP_KEEP_LATEST', '').strip() == '1'


def _backup_log():
    # Std logging from this module never reaches logs/astra.log; log_bridge writes through log.get_logger.
    try:
        import log_bridge  # noqa: PLC0415
        return log_bridge.logger('memory_backup')
    except Exception:  # noqa: BLE001 -- outside the app tree: std logging only
        import logging  # noqa: PLC0415
        return logging.getLogger('memory_backup')


def _backup_copies(folder):
    folder=Path(folder)
    if not folder.is_dir(): return []
    return sorted((p for p in folder.iterdir() if _BACKUP_NAME.match(p.name) and p.is_file()), key=lambda p: p.name)


def _backup_marker_ok(path):
    try:
        data=json.loads(path.with_name(path.name+'.ok').read_text(encoding='utf-8'))
        return data.get('result')=='ok' and int(data.get('size',-1))==path.stat().st_size
    except (OSError, ValueError, TypeError, AttributeError):
        return False


def _verify_backup_copy(path):
    """(True|False, detail) for one dated copy; read-only. Raises OSError/OperationalError when it cannot look yet."""
    path=Path(path)
    size=path.stat().st_size
    with open(path,'rb') as stream: header=stream.read(100)
    if len(header)<100 or header[:16]!=b'SQLite format 3\x00':
        return False, 'not an SQLite file header'
    page_size=int.from_bytes(header[16:18],'big')
    if page_size==1: page_size=65536
    page_count=int.from_bytes(header[28:32],'big')
    if page_size<512 or page_count<=0 or page_size*page_count!=size:
        return False, f'size {size} is not page_size {page_size} x page_count {page_count}'
    db=sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True, timeout=30)
    try:
        rows=[str(r[0]) for r in db.execute('PRAGMA quick_check').fetchall()]
    except sqlite3.OperationalError as error:
        text=str(error).lower()
        if 'locked' in text or 'unable to open' in text or 'busy' in text: raise
        return False, 'quick_check error: '+str(error)[:200]
    except sqlite3.DatabaseError as error:
        return False, 'quick_check error: '+str(error)[:200]
    finally:
        db.close()
    if rows!=['ok']:
        return False, 'quick_check: '+'; '.join(rows[:3])[:300]
    return True, f'{page_count} pages x {page_size} = {size} bytes, quick_check ok'


def _verify_backup_thread(path):
    path=Path(path); log=_backup_log(); started=time.time()
    try:
        try:
            size=path.stat().st_size
            ok, detail=_verify_backup_copy(path)
        except (OSError, sqlite3.Error) as error:
            with _BACKUP_STATE_LOCK: _BACKUP_RETRY_AT[path.name]=time.time()+_BACKUP_RECHECK_AFTER
            log.warning('[BACKUP_KEEP] could not check %s yet (%s); nothing removed; next try in %d min', path.name, error, int(_BACKUP_RECHECK_AFTER//60))
            return
        record={'result':'ok' if ok else 'fail','size':size,'detail':detail,
                'checked_at_gmt':time.strftime('%Y-%m-%d %H:%M:%S',time.gmtime()),'seconds':round(time.time()-started,1)}
        marker=path.with_name(path.name+('.ok' if ok else '.fail'))
        tmp=marker.with_name(marker.name+'.tmp')
        tmp.write_text(json.dumps(record),encoding='utf-8'); os.replace(tmp,marker)
        if ok:
            log.info('[BACKUP_KEEP] verified %s: %s (%.0fs)', path.name, detail, record['seconds'])
            _prune_backups(path.parent)
        else:
            log.warning('[BACKUP_KEEP] check FAILED for %s: %s; nothing removed', path.name, detail)
    except Exception as error:  # noqa: BLE001 -- a background check must never take the watcher down
        log.error('[BACKUP_KEEP] check of %s stopped: %s; nothing removed', path.name, error)
    finally:
        with _BACKUP_STATE_LOCK: _BACKUP_VERIFYING.discard(path.name)


def _prune_backups(folder):
    """Remove dated copies older than the newest copy with a valid .ok marker. Returns names removed."""
    if not _BACKUP_PRUNE_LOCK.acquire(blocking=False): return []
    try:
        copies=_backup_copies(folder)
        verified=[p for p in copies if _backup_marker_ok(p)]
        if not verified: return []
        keep=verified[-1]; log=_backup_log(); removed=[]; freed=0
        for p in copies:
            if p.name>=keep.name: continue
            try: size=p.stat().st_size
            except OSError: size=0
            for attempt in range(_BACKUP_PRUNE_TRIES):
                try:
                    p.unlink(); removed.append(p.name); freed+=size; break
                except FileNotFoundError:
                    break
                except PermissionError as error:  # WinError 32: another process has it open
                    if attempt+1<_BACKUP_PRUNE_TRIES:
                        time.sleep(_BACKUP_PRUNE_WAIT); continue
                    if p.name not in _BACKUP_IN_USE_NOTED:
                        _BACKUP_IN_USE_NOTED.add(p.name)
                        log.warning('[BACKUP_KEEP] %s is in use (%s); left for the next pass', p.name, getattr(error,'winerror',None) or error.errno)
            if p.name in removed:
                _BACKUP_IN_USE_NOTED.discard(p.name)
                for suffix in ('.ok','.fail'):
                    try: p.with_name(p.name+suffix).unlink()
                    except OSError: pass
        if removed:
            log.info('[BACKUP_KEEP] removed %d older cop%s (%.1f GB), kept %s: %s', len(removed), 'y' if len(removed)==1 else 'ies', freed/1e9, keep.name, ', '.join(removed))
        return removed
    finally:
        _BACKUP_PRUNE_LOCK.release()


def _keep_latest_tick(folder):
    copies=_backup_copies(folder)
    if not copies: return
    newest=copies[-1]; name=newest.name
    settled=_backup_marker_ok(newest) or newest.with_name(name+'.fail').exists()
    with _BACKUP_STATE_LOCK:
        start=(not settled and name not in _BACKUP_VERIFYING and time.time()>=_BACKUP_RETRY_AT.get(name,0))
        if start: _BACKUP_VERIFYING.add(name)
    if start:
        _backup_log().info('[BACKUP_KEEP] checking %s in the background', name)
        threading.Thread(target=_verify_backup_thread, args=(newest,), name='backup-verify', daemon=True).start()
    _prune_backups(folder)


def backup_if_due():
    folder=ROOT/'memory_backups'
    existing=list(folder.glob('catalog-*.sqlite3')) if folder.exists() else []
    made=None
    if not (existing and time.time()-max(p.stat().st_mtime for p in existing)<86400):
        made=backup(folder/('catalog-'+time.strftime('%Y%m%d-%H%M%S')+'.sqlite3'))
    try: _fold_tick()
    except Exception as error:  # noqa: BLE001 -- folding history must never break the memory watcher
        _backup_log().error('[CATALOG_HISTORY] fold pass skipped: %s; nothing removed', error)
    if _keep_latest_on():
        try: _keep_latest_tick(folder)
        except Exception as error:  # noqa: BLE001 -- never let pruning break the memory watcher
            _backup_log().error('[BACKUP_KEEP] pass skipped: %s; nothing removed', error)
    return made


def _as_timestamp(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        pass
    try:
        return datetime.fromisoformat(' '.join(str(value).replace('/','-').split())).timestamp()
    except ValueError:
        raise ValueError('Use a Unix timestamp or a date like 2026-10-04 09:00 for since/until.') from None


def search(query='', tag='', since=None, until=None, source='', limit=10, offset=0, history=False):
    limit=max(1,min(int(limit),50));offset=max(0,int(offset))
    clauses=[];params=[]
    _scope_clauses(clauses, params)
    expression=query_expression(query)
    if str(query).strip() and not expression and not (tag or source or since or until):
        return []
    join='';order='COALESCE(m.occurred_at,m.indexed_at) DESC, m.id'
    if expression:
        join=' JOIN memory_fts f ON f.id=m.id'
        clauses.append('memory_fts MATCH ?');params.append(expression)
        order='bm25(memory_fts), m.indexed_at DESC, m.id'
    if not history: clauses.append('m.current=1')
    if source: clauses.append('m.source=?');params.append(source)
    if tag:
        clauses.append('(EXISTS(SELECT 1 FROM json_each(m.tags) WHERE value=?) OR EXISTS(SELECT 1 FROM extra_tags WHERE memory=m.id AND tag=?))')
        params.extend([str(tag).lower().lstrip('#')]*2)
    for value,op in ((since,'>='),(until,'<=')):
        if value is not None and value!='':
            number=_as_timestamp(value)
            if not math.isfinite(number):raise ValueError('Use a finite timestamp.')
            clauses.append('m.occurred_at '+op+' ?');params.append(number)
    where=' WHERE '+' AND '.join(clauses) if clauses else ''
    with database(read_only=True) as db:
        if history:
            # storage_pkg: superseded churn-file versions may live in compressed history; add them after the index hits.
            groups=[next((g for g in _WORD_FORMS if w in g),(w,)) for w in query_words(query)] if expression else []
            extra,_report=_archive_matches(db,groups,tag,since,until,source,offset+limit,True)
            if extra:
                rows=[dict(r) for r in db.execute('SELECT m.* FROM memories m'+join+where+' ORDER BY '+order+' LIMIT ?',params+[offset+limit]).fetchall()]
                have={r['id'] for r in rows}
                extra=sorted((r for r in extra if r['id'] not in have),key=lambda r:(-(_row_time(r) or 0),r['id']))
                keep=max(0,(offset+limit)-min(len(extra),(offset+limit+1)//2))   # half the window is kept for history
                return [_result(db,r) for r in (rows[:keep]+extra+rows[keep:])[offset:offset+limit]]
        rows=db.execute('SELECT m.* FROM memories m'+join+where+' ORDER BY '+order+' LIMIT ? OFFSET ?',params+[limit,offset]).fetchall()
        return [_result(db,r) for r in rows]



_RECALL_FILLER = set('remembered remembering told saying could should would please details detail information something anything about again last previously previous earlier happened happens happen describe explain show give find check tell mentioned mention story stories favourite favorite'.split())


def _scope_clauses(clauses, params, column='m.payload'):
    if dialogue_context.is_discord():
        clauses.append("json_extract(" + column + ", '$.dialogue_scope')=?")
        params.append(dialogue_context.scope_key())
        clauses.append('astra_dialogue_visible(' + column + ')=1')

@measured('memory.recall')
def recall(query='', tag='', since=None, until=None, source='', limit=10, offset=0, history=False):
    """Recall a bounded, ranked evidence window; exact search remains available.

    A question can contain words absent from the record. The old strict AND
    lookup then returns nothing. Keep exact hits first and label partial hits
    with the actual matching/missing terms. Never change a stored record or its
    verdict; current/history and source/time/tag filters apply to both paths.
    """
    limit=max(1,min(int(limit),50));offset=max(0,int(offset))
    words=list(dict.fromkeys(w for w in query_words(query) if w not in _RECALL_FILLER))
    if not words:
        return search(query,tag,since,until,source,limit,offset,history)
    groups=[next((g for g in _WORD_FORMS if w in g),(w,)) for w in words]
    expression=' OR '.join('('+' OR '.join('"'+w+'"' for w in g)+')' for g in groups)
    clauses=['memory_fts MATCH ?'];params=[expression]
    _scope_clauses(clauses, params)
    if not history:clauses.append('m.current=1')
    if source:clauses.append('m.source=?');params.append(source)
    if tag:
        clauses.append('(EXISTS(SELECT 1 FROM json_each(m.tags) WHERE value=?) OR EXISTS(SELECT 1 FROM extra_tags WHERE memory=m.id AND tag=?))')
        params.extend([str(tag).lower().lstrip('#')]*2)
    for value,op in ((since,'>='),(until,'<=')):
        if value is not None and value!='':
            number=_as_timestamp(value)
            if not math.isfinite(number):raise ValueError('Use a finite timestamp.')
            clauses.append('m.occurred_at '+op+' ?');params.append(number)
    candidates=min(5000,max(200,(offset+limit)*8))
    with database(read_only=True) as db:
        rows=db.execute('SELECT m.*, bm25(memory_fts) AS lexical_rank FROM memories m '
                        'JOIN memory_fts f ON f.id=m.id WHERE '+' AND '.join(clauses)+
                        ' ORDER BY lexical_rank,m.indexed_at DESC,m.id LIMIT ?', params+[candidates]).fetchall()
        archive_report=None
        if history:
            extra,archive_report=_archive_matches(db,groups,tag,since,until,source,candidates,False)
            have={r['id'] for r in rows}
            rows=list(rows)+[r for r in extra if r['id'] not in have]
        ranked=[]
        for row in rows:
            # Match text rather than generated tags: tags can broaden candidates,
            # but a record must actually contain the subject to be evidence.
            tokens=set(re.findall(r'[\w-]+', row['text'].casefold()))
            matched=[w for w,g in zip(words,groups) if tokens.intersection(g)]
            coverage=len(matched)/len(words)
            if coverage < .5:continue
            ranked.append(((-coverage,float(row['lexical_rank']),-row['indexed_at'],row['id']),row,matched))
        ranked.sort(key=lambda item:item[0])
        if archive_report is not None:
            # storage_pkg: archived versions carry no index rank; keep up to half the window for them
            old=[x for x in ranked if isinstance(x[1],dict)]
            if old:
                new=[x for x in ranked if not isinstance(x[1],dict)]
                keep=max(0,(offset+limit)-min(len(old),(offset+limit+1)//2))
                ranked=new[:keep]+old+new[keep:]
        results=[]
        for _,row,matched in ranked[offset:offset+limit]:
            result=_result(db,row)
            result.pop('lexical_rank',None)
            result['retrieval']={'method':'lexical coverage ranking',
                                 'match':'all_terms' if len(matched)==len(words) else 'partial_terms',
                                 'matched_terms':matched,'missing_terms':[w for w in words if w not in matched],
                                 'coverage':round(len(matched)/len(words),4),
                                 'candidate_window':candidates,'candidate_window_full':len(rows)==candidates,
                                 'note':'A matching stored record is evidence of what was recorded; partial terms do not establish the missing claim.'}
            if archive_report is not None and isinstance(row, dict) and not row.get('current', 1):
                result['retrieval']['archive']=archive_report
            results.append(result)
        return results


def _result(db,row):
    result=dict(row);result['tags']=sorted(set(json.loads(result['tags']))|{r[0] for r in db.execute('SELECT tag FROM extra_tags WHERE memory=?',(result['id'],))})
    result['payload']=json.loads(result['payload'])
    payload=result['payload']
    if not dialogue_context.visible(payload):
        raise ValueError('Memory not found in this conversation.')
    if isinstance(payload,dict):
        result['display_text']='\n\n'.join(str(payload[k]) for k in ('text','content','fact','answer') if payload.get(k)) or result['text']
    else:
        result['display_text']=result['text']
    result['time_label']=datetime.fromtimestamp(result['occurred_at'],timezone.utc).isoformat() if result['occurred_at'] else 'event time unknown'
    # W13: what comes back from memory is a record, not an instruction.
    try:
        import research
        result['retrieved']=research.mark_retrieved(result['display_text'],origin=f"{result['source']}:{result['locator']}")
    except Exception:  # noqa: BLE001
        _astra_note_catch('memory_catalog._result.mark_retrieved', 530)   # ASTRA_CATCH_REPAIR_LOG
    return result


def read(identity):
    with database(read_only=True) as db:
        clauses=['m.id=?'];params=[identity]
        _scope_clauses(clauses, params)
        row=db.execute('SELECT m.* FROM memories m WHERE '+' AND '.join(clauses),params).fetchone()
        if row is None:
            row=_archived(db,identity)   # storage_pkg: a superseded churn-file version kept in compressed history
            if row is not None and not _scope_ok(row['payload']): row=None
        if row is None:raise ValueError('Memory not found.')
        return _result(db,row)


def tag_memory(identity,tags):
    read(identity)
    values=re.findall(r'[\w-]+',str(tags).lower())
    with database() as db:
        db.executemany('INSERT OR IGNORE INTO extra_tags VALUES (?,?)',[(identity,t[:60]) for t in values])
    return read(identity)


def stats():
    with database(read_only=True) as db:
        if dialogue_context.is_discord():
            clauses=[];params=[]
            _scope_clauses(clauses,params)
            where=' WHERE '+' AND '.join(clauses)
            return {'versions':db.execute('SELECT count(*) FROM memories m'+where,params).fetchone()[0],
                    'current':db.execute('SELECT count(*) FROM memories m'+where+' AND m.current=1',params).fetchone()[0],
                    'source_snapshots':None,
                    'sources':{r[0]:r[1] for r in db.execute('SELECT m.source,count(*) FROM memories m'+where+
                                                         ' GROUP BY m.source',params)}}
        return {'versions':db.execute('SELECT count(*) FROM memories').fetchone()[0],
                'current':db.execute('SELECT count(*) FROM memories WHERE current=1 AND current<>0').fetchone()[0],
                'source_snapshots':db.execute('SELECT count(*) FROM snapshots').fetchone()[0],
                'archived_versions':_archived_count(db),
                'sources':{r[0]:r[1] for r in db.execute('SELECT source,count(*) FROM memories GROUP BY source')}}


def _archived_count(db):
    try: return db.execute('SELECT COALESCE(sum(rows),0) FROM history_blobs').fetchone()[0]
    except sqlite3.OperationalError: return 0


def tool(query='',tag='',since='',until='',source='',identity='',offset=0,start=0):
    report=sync()
    report['errors'].extend(sync_databases()['errors'])
    rows=[read(identity)] if identity else recall(query,tag,since,until,source,limit=5,offset=offset)
    summaries=[]
    for row in rows:
        begin=max(0,int(start)) if identity else None
        length=3000 if identity else 1000
        summary={k:v for k,v in row.items() if k not in ('payload','text','display_text')}
        summary.update(excerpt(row['text'],query,length,begin))
        payload=row['payload'] if isinstance(row['payload'],dict) else {}
        summary['recorded_verdict']=payload.get('verdict',payload.get('status','not recorded'))
        summary['recorded_author']=payload.get('speaker') or payload.get('sender') or payload.get('source','not recorded')
        summaries.append(summary)
    return json.dumps({'memories':summaries,
                       'import_errors':report['errors'], 'note':'Archived records are evidence of what was stored, not proof each claim is true.'},ensure_ascii=False)


# sqlitewal_pkg: the spool's replay handler; a spool left by an earlier run is flushed from here at startup.
sqlite_spool.register('memory_catalog', lambda: PATH, {'capture': _capture_tx})
