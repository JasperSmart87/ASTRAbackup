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
import dialogue_context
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


@contextmanager
def database():
    PATH.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(str(PATH), timeout=30)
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
        db.executescript('''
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
        ''')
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
    found=db.execute('SELECT current FROM memories WHERE id=?',(identity,)).fetchone()
    if activate:
        payload = json.loads(raw)
        scope = payload.get('dialogue_scope', 'local') if isinstance(payload, dict) else 'local'
        db.execute("UPDATE memories SET current=0 WHERE source=? AND locator=? AND id<>? AND current<>0 "
                   "AND COALESCE(json_extract(payload, '$.dialogue_scope'),'local')=?",
                   (source,locator,identity,scope))
    if found:
        if activate and found['current'] != active:
            db.execute('UPDATE memories SET current=? WHERE id=?',(active,identity))
    else:
        db.execute('INSERT INTO memories VALUES (?,?,?,?,?,?,?,?,?)',
                   (identity,source,locator,text,raw,tags,occurred,indexed,active if activate else 0))
        db.execute('INSERT INTO memory_fts VALUES (?,?,?)',(identity,text,tags))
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
            db.execute('UPDATE memories SET current=0 WHERE source=? AND current<>0 '
                       'AND id NOT IN (SELECT id FROM incoming WHERE active=1)',(name,))
            db.execute('UPDATE memories SET current=1 WHERE current=0 '
                       'AND id IN (SELECT id FROM incoming WHERE active=1)')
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
            db.execute('UPDATE memories SET current=1 WHERE current=0 '
                       'AND id IN (SELECT id FROM incoming WHERE active=1)')
            db.execute('INSERT OR REPLACE INTO sources VALUES (?,?,?)',(name,fingerprint,time.time()))
            db.execute('INSERT OR REPLACE INTO source_checkpoints VALUES (?,?,?,?,?,?)',
                       (name,fingerprint,*checkpoint))
            db.commit()


def _stage_batch(db, rows):
    with _LOCK:
        for row in rows:
            _put_prepared(db,row,activate=False)
            db.execute('INSERT INTO incoming VALUES (?,?)',(row[0],row[-1]))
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
                with database() as db:
                    old=db.execute('SELECT fingerprint FROM sources WHERE source=?',(name,)).fetchone()
                    checkpoint=db.execute('SELECT fingerprint,byte_count,prefix_sha256,line_count,ended_newline '
                                          'FROM source_checkpoints WHERE source=?',(name,)).fetchone() if path.suffix=='.jsonl' else None
                if old and old[0]==fingerprint: report['unchanged'].append(name);continue
                data=path.read_bytes()
                if (path.suffix=='.jsonl' and old and checkpoint and checkpoint['fingerprint']==old[0]
                        and checkpoint['ended_newline'] and len(data)>checkpoint['byte_count']
                        and hashlib.sha256(data[:checkpoint['byte_count']]).hexdigest()==checkpoint['prefix_sha256']):
                    try:
                        tail=data[checkpoint['byte_count']:].decode('utf-8-sig')
                        added=[]
                        for number,line in enumerate(tail.splitlines(),checkpoint['line_count']+1):
                            if line.strip():added.append(('line:'+str(number),json.loads(line)))
                    except (UnicodeError,ValueError):
                        pass  # An incomplete or changed tail takes the full validation path.
                    else:
                        state=(len(data),hashlib.sha256(data).hexdigest(),
                               checkpoint['line_count']+len(tail.splitlines()),int(data.endswith(b'\n')))
                        _publish_append(name,fingerprint,added,state)
                        report['indexed_sources'].append({'source':name,'records':len(added),'mode':'append'})
                        continue
                _archive_source(name,data)
                decoded=data.decode('utf-8-sig')
                rows=[]
                errors_before=len(report['errors'])
                if path.suffix=='.jsonl':
                    for number,line in enumerate(decoded.splitlines(),1):
                        if not line.strip():continue
                        try: rows.append(('line:'+str(number),json.loads(line)))
                        except ValueError as error:
                            report['errors'].append(name+': line '+str(number)+': '+str(error))
                            _archive_source(name,data,malformed=True)
                else:
                    rows=list(_rows(json.loads(decoded)))
                state=(len(data),hashlib.sha256(data).hexdigest(),
                       len(decoded.splitlines()),int(data.endswith(b'\n'))) if path.suffix=='.jsonl' and len(report['errors'])==errors_before else None
                _publish_source(name,fingerprint,rows,checkpoint=state)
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
    with database() as source:
        target=sqlite3.connect(str(destination))
        try:source.backup(target)
        finally:target.close()
    return str(destination)


def backup_if_due():
    folder=ROOT/'memory_backups'
    existing=list(folder.glob('catalog-*.sqlite3')) if folder.exists() else []
    if existing and time.time()-max(p.stat().st_mtime for p in existing)<86400:
        return None
    return backup(folder/('catalog-'+time.strftime('%Y%m%d-%H%M%S')+'.sqlite3'))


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
    with database() as db:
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
    with database() as db:
        rows=db.execute('SELECT m.*, bm25(memory_fts) AS lexical_rank FROM memories m '
                        'JOIN memory_fts f ON f.id=m.id WHERE '+' AND '.join(clauses)+
                        ' ORDER BY lexical_rank,m.indexed_at DESC,m.id LIMIT ?', params+[candidates]).fetchall()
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
    with database() as db:
        clauses=['m.id=?'];params=[identity]
        _scope_clauses(clauses, params)
        row=db.execute('SELECT m.* FROM memories m WHERE '+' AND '.join(clauses),params).fetchone()
        if row is None:raise ValueError('Memory not found.')
        return _result(db,row)


def tag_memory(identity,tags):
    read(identity)
    values=re.findall(r'[\w-]+',str(tags).lower())
    with database() as db:
        db.executemany('INSERT OR IGNORE INTO extra_tags VALUES (?,?)',[(identity,t[:60]) for t in values])
    return read(identity)


def stats():
    with database() as db:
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
                'sources':{r[0]:r[1] for r in db.execute('SELECT source,count(*) FROM memories GROUP BY source')}}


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
