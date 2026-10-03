"""Durable evidence for actual model turns, actions, and outcomes."""
import json
import hashlib
from pathlib import Path
import sqlite3
import time
import uuid
import os
import re
from contextlib import closing

PATH = Path(__file__).with_name('turn_journal.sqlite3')
_SHA256 = re.compile(r'^[0-9a-f]{64}$')


def record(speaker, request, response, receipts, origin='human turn', completed=True):
    item = {'id': str(uuid.uuid4()), 'at': time.time(), 'speaker': speaker or None,
            'request': request, 'response': response, 'receipts': receipts,
            'source': 'Astra live tool turn', 'origin': origin, 'completed': completed, 'process_id': os.getpid()}
    PATH.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(PATH, timeout=10)) as db, db:
        db.execute('CREATE TABLE IF NOT EXISTS turns (id TEXT PRIMARY KEY, at REAL NOT NULL, data TEXT NOT NULL)')
        db.execute('INSERT INTO turns VALUES (?,?,?)', (item['id'], item['at'], json.dumps(item)))
    # W03: the ledger points at this turn by id. Authority stays here.
    try:
        import continuity_ledger
        continuity_ledger.bridge_ref('turn_journal', item['id'], note=str(origin)[:60], producer_id='turn_journal')
    except Exception:  # noqa: BLE001
        pass
    return item['id']


def checkpoint(identity, receipts, response=None, completed=False, speech_completion=None,
               model_statements=None, end_reason=None):
    with closing(sqlite3.connect(PATH, timeout=10)) as db, db:
        row = db.execute('SELECT data FROM turns WHERE id=?', (identity,)).fetchone()
        if not row:
            raise ValueError('Turn journal entry was not found.')
        item = json.loads(row[0])
        item.update(receipts=receipts, completed=completed, updated_at=time.time())
        if model_statements is not None:
            item['model_statements'] = model_statements
        if end_reason is not None:
            item['end_reason'] = end_reason
        if speech_completion is not None:
            item['speech_completion'] = speech_completion
        if response is not None:
            item['response'] = response
        db.execute('UPDATE turns SET data=? WHERE id=?', (json.dumps(item), identity))


def present(identity, log):
    """Keep what each generation of a turn was shown (Milestone A): frozen snapshots, never edited after."""
    with closing(sqlite3.connect(PATH, timeout=10)) as db, db:
        row = db.execute('SELECT data FROM turns WHERE id=?', (identity,)).fetchone()
        if not row:
            raise ValueError('Turn journal entry was not found.')
        item = json.loads(row[0])
        item['present'] = log
        item['updated_at'] = time.time()
        db.execute('UPDATE turns SET data=? WHERE id=?', (json.dumps(item), identity))


def record_delivery(identity, *, composed_response, chat_text_raw, shown_segments,
                    completion_status, plan_note, stream_overhang):
    """Attach the dashboard payload emitted for this exact model turn.

    This is evidence of a server-side chat event, not an acknowledgement that
    a browser displayed it or that audio finished playing. Keep the earlier
    ``response`` field unchanged so older journal consumers keep working.
    """
    identity = str(identity or '')
    if not identity or not isinstance(shown_segments, list) or not all(
            isinstance(segment, str) and segment for segment in shown_segments):
        raise ValueError('A delivery needs a turn identity and valid text segments.')
    if not isinstance(composed_response, str) or not isinstance(chat_text_raw, str):
        raise ValueError('Delivery text must be strings.')
    if completion_status is not None and not isinstance(completion_status, str):
        raise ValueError('Completion status must be text or None.')
    with closing(sqlite3.connect(PATH, timeout=10)) as db, db:
        row = db.execute('SELECT data FROM turns WHERE id=?', (identity,)).fetchone()
        if row is None:
            raise ValueError('Turn journal entry was not found.')
        item = json.loads(row[0])
        if item.get('process_id') != os.getpid():
            raise ValueError('Cannot attach delivery to a different process turn.')
        if item.get('delivery_v1') is not None:
            raise ValueError('A delivery is already recorded for this turn.')
        delivery = {
            'schema_version': 1,
            'turn_id': identity,
            'chat_status': 'emitted' if shown_segments else 'no_chat_event',
            'completion_status': completion_status,
            'shown_segments': list(shown_segments),
            'shown_text': ' '.join(shown_segments),
            'chat_text_raw': chat_text_raw,
            'composed_response': composed_response,
            'plan_note': str(plan_note or ''),
            'stream_overhang': bool(stream_overhang),
            'extra_segment': len(shown_segments) > 1,
            'captured_at': time.time(),
            'evidence_scope': 'Server emitted chat text; browser display and audio playback are not confirmed.',
        }
        item['delivery_v1'] = delivery
        item['updated_at'] = delivery['captured_at']
        db.execute('UPDATE turns SET data=? WHERE id=?', (json.dumps(item), identity))
    return delivery


def record_persona_context_anchor(identity, anchor):
    """Store only an exact model-input digest and projection hashes.

    This schema deliberately refuses arbitrary extra fields, so a caller
    cannot accidentally persist raw system prompts, private tool results, or
    model reasoning in the ordinary turn journal.
    """
    expected = {'schema_version', 'turn_id', 'generation_id', 'path',
                'runtime_identity_sha256', 'system_template_sha256',
                'projection_hashes', 'user_message_sha256',
                'input_messages_sha256', 'generation_output_sha256',
                'visible_reply_sha256', 'generation_output_kind',
                'context_complete'}
    projections = {'speaker_context', 'recent_dialogue', 'present',
                   'model_receipts', 'available_tool_names'}
    if not isinstance(anchor, dict) or set(anchor) != expected:
        raise ValueError('Persona context anchor contains unexpected fields.')
    if (anchor['schema_version'] != 1 or anchor['turn_id'] != str(identity)
            or anchor['path'] not in ('primary_native', 'secondary_reply')
            or anchor['generation_output_kind'] != (
                'native_content' if anchor['path'] == 'primary_native' else 'text_content')
            or anchor['context_complete'] is not True
            or not isinstance(anchor['generation_id'], str)
            or not anchor['generation_id']
            or not isinstance(anchor['projection_hashes'], dict)
            or set(anchor['projection_hashes']) != projections
            or any(not isinstance(value, str) or not _SHA256.fullmatch(value)
                   for value in [anchor['runtime_identity_sha256'],
                                 anchor['system_template_sha256'],
                                 anchor['user_message_sha256'],
                                 anchor['input_messages_sha256'],
                                 anchor['generation_output_sha256'],
                                 anchor['visible_reply_sha256'],
                                 *anchor['projection_hashes'].values()])):
        raise ValueError('Persona context anchor is incomplete or malformed.')
    with closing(sqlite3.connect(PATH, timeout=10)) as db, db:
        row = db.execute('SELECT data FROM turns WHERE id=?', (str(identity),)).fetchone()
        if row is None:
            raise ValueError('Turn journal entry was not found.')
        item = json.loads(row[0])
        if item.get('process_id') != os.getpid():
            raise ValueError('Cannot anchor a different process turn.')
        if item.get('persona_context_anchor_v1') is not None:
            raise ValueError('A persona context anchor is already recorded.')
        if (item.get('completed') is not True
                or item.get('speech_completion') != 'done'
                or (anchor['path'] == 'primary_native' and item.get('receipts') != [])
                or not isinstance(item.get('receipts'), list)
                or hashlib.sha256(str(item.get('response') or '').encode('utf-8')).hexdigest()
                   != anchor['visible_reply_sha256']
                or hashlib.sha256(str(item.get('request') or '').encode('utf-8')).hexdigest()
                   != anchor['user_message_sha256']):
            raise ValueError('Only a completed, direct native reply can be anchored.')
        def sha_json(value):
            return hashlib.sha256(json.dumps(value, sort_keys=True,
                                             ensure_ascii=False, separators=(',', ':'))
                                   .encode('utf-8')).hexdigest()
        if not any(sha_json(snapshot) == anchor['projection_hashes']['present']
                   for snapshot in item.get('present', [])):
            raise ValueError('Anchored present snapshot is not in this turn.')
        item['persona_context_anchor_v1'] = anchor
        item['updated_at'] = time.time()
        db.execute('UPDATE turns SET data=? WHERE id=?', (json.dumps(item), str(identity)))
    return anchor


def verified_displayed_response(event):
    """Return a self-consistent emitted chat record, if one exists."""
    delivery = event.get('delivery_v1') if isinstance(event, dict) else None
    if isinstance(delivery, dict) and delivery.get('schema_version') == 1 and (
            delivery.get('turn_id') == event.get('id')
            and delivery.get('chat_status') == 'emitted'):
        segments = delivery.get('shown_segments')
        shown = delivery.get('shown_text')
        if (isinstance(segments, list) and segments
                and all(isinstance(segment, str) and segment for segment in segments)
                and isinstance(shown, str) and shown == ' '.join(segments)):
            return shown
    return None


def displayed_response(event):
    """Prefer server-emitted chat text, falling back for legacy turns."""
    shown = verified_displayed_response(event)
    if shown is not None:
        return shown
    return str(event.get('response') or '')


def recover_interrupted():
    """Close receipts left by an earlier process. Never replay the actions."""
    if not PATH.exists():
        return 0
    recovered = 0
    with closing(sqlite3.connect(PATH, timeout=10)) as db, db:
        for identity, payload in db.execute('SELECT id,data FROM turns').fetchall():
            item = json.loads(payload)
            if item.get('completed', True) or item.get('process_id') == os.getpid():
                continue
            item.update(completed=True, interrupted=True, end_reason='process_interrupted',
                        updated_at=time.time(),
                        response='The process stopped before this turn finished. Recorded actions are retained.')
            db.execute('UPDATE turns SET data=? WHERE id=?', (json.dumps(item), identity))
            recovered += 1
    return recovered


def recent(limit=20):
    if not PATH.exists():
        return []
    with closing(sqlite3.connect(PATH, timeout=10)) as db:
        return [json.loads(row[0]) for row in db.execute(
            'SELECT data FROM turns ORDER BY at DESC LIMIT ?', (min(100, max(1, int(limit))),))]


def recent_by_origin(prefix, limit=10):
    """Newest-first rows whose origin starts with `prefix`, found across the whole journal.

    recent() looks only at the newest 100 rows of every origin, so a kind of row
    that is rare (a saved painting among hundreds of solo continuations) fell out
    of view and its reader reported "none on record" while the record existed.
    """
    if not PATH.exists():
        return []
    prefix = str(prefix)
    with closing(sqlite3.connect(PATH, timeout=10)) as db:
        return [json.loads(row[0]) for row in db.execute(
            "SELECT data FROM turns WHERE substr(json_extract(data,'$.origin'),1,?) = ? ORDER BY at DESC LIMIT ?",
            (len(prefix), prefix, min(200, max(1, int(limit)))))]


def recent_unprompted(since=None, limit=3):
    """Her own unprompted lines (said first, aloud or in chat, with nobody having spoken to her), oldest first.

    The `limit` newest completed rows that are newer than `since` (epoch seconds). Kept apart from the human
    turns so nothing that counts "the last person turn" can mistake her own voice for a visitor.
    """
    floor = float(since) if since is not None else 0.0
    rows = [r for r in recent_by_origin('unprompted speech', 50)
            if r.get('completed') and isinstance(r.get('at'), (int, float)) and r['at'] > floor and str(r.get('response') or '').strip()]
    return list(reversed(rows[:max(1, min(20, int(limit)))]))


def last_human_exchange(before=None):
    """The newest completed 'human turn' (who said it as recorded, when), or None.

    Completed only, so the message being answered now is never its own "last
    exchange". The speaker is what was recorded, often None: a name is not
    supplied here when the journal does not hold one.
    """
    if not PATH.exists():
        return None
    ceiling = time.time() if before is None else float(before)
    with closing(sqlite3.connect(PATH, timeout=10)) as db:
        row = db.execute(
            "SELECT at, json_extract(data,'$.speaker') FROM turns "
            "WHERE json_extract(data,'$.origin') = 'human turn' AND json_extract(data,'$.completed') = 1 AND at < ? "
            "ORDER BY at DESC LIMIT 1", (ceiling,)).fetchone()
    return {'at': row[0], 'speaker': row[1]} if row else None


def replay(limit=12):
    """Index executed-action episodes once. This does not award learning credit."""
    if not PATH.exists():
        return {'indexed': 0, 'failures': 0}
    import memory_catalog
    indexed = failures = 0
    with closing(sqlite3.connect(PATH, timeout=10)) as db, db:
        db.execute('CREATE TABLE IF NOT EXISTS replayed (turn_id TEXT PRIMARY KEY, memory_id TEXT, at REAL)')
        rows = db.execute('SELECT t.data FROM turns t LEFT JOIN replayed r ON r.turn_id=t.id '
                          'WHERE r.turn_id IS NULL ORDER BY t.at LIMIT ?', (limit,)).fetchall()
        for row in rows:
            event = json.loads(row[0])
            if not event.get('completed', True):
                continue
            actions = []
            for receipt in event['receipts']:
                name = receipt.get('arguments', {}).get('action') or receipt.get('call', {}).get('name')
                if name in ('use_other_tools', None):
                    continue
                result = receipt.get('result', {})
                action = {'tool': name, 'success': receipt.get('success') is True,
                          'arguments': receipt.get('tool_arguments', receipt.get('arguments', {}))}
                if action['success']:
                    action['result'] = result
                else:
                    action['error'] = receipt.get('error', 'Unspecified failure')
                    failures += 1
                actions.append(action)
            identity = None
            if actions:
                payload = {'at': event['at'], 'episode_id': event['id'], 'speaker': event['speaker'],
                           'request': event['request'], 'actions': actions,
                           'kind': 'recorded tool outcomes', 'confidence': 'execution receipts',
                           'learning_credit': 'not evaluated'}
                # A stable locator makes a retry after an interrupted replay idempotent.
                identity = memory_catalog.capture('daily_actions', event['id'], payload,
                    'Recorded Astra action episode. ' + json.dumps(payload, ensure_ascii=False))
                indexed += 1
            db.execute('INSERT INTO replayed VALUES (?,?,?)', (event['id'], identity, time.time()))
    return {'indexed': indexed, 'failures': failures}


def dialogue_page(limit=4, offset=0):
    """Filter before limiting so solo activity cannot hide human exchanges."""
    if not PATH.exists():
        return [], 0
    limit=max(1,min(100,int(limit)))
    offset=max(0,int(offset))
    where = "json_extract(data,'$.completed')=1 AND json_extract(data,'$.origin')='human turn' AND COALESCE(json_extract(data,'$.response'),'')<>'In progress.'"
    with closing(sqlite3.connect(PATH, timeout=10)) as db:
        count=db.execute('SELECT count(*) FROM turns WHERE '+where).fetchone()[0]
        rows=db.execute('SELECT data FROM turns WHERE '+where+' ORDER BY at DESC, rowid DESC LIMIT ? OFFSET ?', (limit,offset)).fetchall()
    return [json.loads(row[0]) for row in rows], count


def requests_since(since, limit=500, unfinished_before=None):
    """Human turns newer than `since`, newest first: [{'at', 'speaker', 'request', 'response', 'completed'}], the speaker as recorded (None when nobody was named).
    Completed turns always; a turn that never completed (an error, a restart in mid-reply) only when it is older than `unfinished_before`, so the turn being answered
    (journaled 'In progress.' before its reply is generated) is never here. Filtered before it is limited, so the caller can tell a cut-short window (len == limit)."""
    if not PATH.exists():
        return []
    limit = max(1, min(2000, int(limit)))
    done = "json_extract(data,'$.completed')=1 AND COALESCE(json_extract(data,'$.response'),'')<>'In progress.'"
    where, args = "json_extract(data,'$.origin')='human turn' AND at>?", [float(since)]
    if unfinished_before is None:
        where += ' AND ' + done
    else:
        where += ' AND (' + done + ' OR at<?)'
        args.append(float(unfinished_before))
    with closing(sqlite3.connect(PATH, timeout=10)) as db:
        rows = db.execute("SELECT at, json_extract(data,'$.speaker'), json_extract(data,'$.request'), json_extract(data,'$.response'), "
                          "json_extract(data,'$.completed') FROM turns WHERE " + where + " ORDER BY at DESC, rowid DESC LIMIT ?", (*args, limit)).fetchall()
    return [{'at': r[0], 'speaker': r[1], 'request': r[2], 'response': r[3], 'completed': r[4] == 1 and (r[3] or '') != 'In progress.'} for r in rows]


def index_conversations(limit=100):
    """Retryable projection of completed exchanges; journal remains authoritative."""
    if not PATH.exists():
        return {'indexed':0, 'pending':0}
    import memory_catalog
    with closing(sqlite3.connect(PATH, timeout=10)) as db, db:
        db.execute('CREATE TABLE IF NOT EXISTS conversation_index (turn_id TEXT PRIMARY KEY, stamp REAL NOT NULL)')
        stamp="COALESCE(json_extract(t.data,'$.updated_at'),t.at)"
        pending="COALESCE(json_extract(t.data,'$.completed'),1)=1 AND (i.turn_id IS NULL OR i.stamp<>"+stamp+")"
        query=' FROM turns t LEFT JOIN conversation_index i ON i.turn_id=t.id WHERE '+pending
        rows=db.execute('SELECT t.id,t.data,'+stamp+query+' ORDER BY t.at LIMIT ?', (max(1,min(1000,int(limit))),)).fetchall()
        for identity,raw,version in rows:
            event=json.loads(raw)
            payload={key:event[key] for key in ('id','at','speaker','request','response','origin','completed',
                     'interrupted','speech_completion','end_reason') if key in event}
            shown = verified_displayed_response(event)
            payload['response'] = shown if shown is not None else displayed_response(event)
            payload['response_evidence'] = ('server_emitted_chat' if shown is not None
                                            else 'legacy_journal_response')
            payload['kind']='recorded exchange'
            payload['evidence_scope']='What was recorded as said, not proof that claimed actions occurred. Action receipts remain in the turn journal.'
            memory_catalog.capture('turn_conversations',identity,payload)
            # Mark only after the catalogue committed. A failed write retries;
            # a crash between writes repeats the same stable memory identity.
            db.execute('INSERT OR REPLACE INTO conversation_index VALUES (?,?)',(identity,version))
        remaining=db.execute('SELECT count(*)'+query).fetchone()[0]
    return {'indexed':len(rows),'pending':remaining}


def read_exchange(identity, start=0):
    """Read a saved completed exchange in bounded pages, without replaying it."""
    if not PATH.exists():
        raise ValueError('Turn journal unavailable.')
    with closing(sqlite3.connect(PATH, timeout=10)) as db:
        row=db.execute('SELECT data FROM turns WHERE id=?',(str(identity),)).fetchone()
    if row is None:
        raise ValueError('Exchange not found.')
    event=json.loads(row[0])
    if not event.get('completed'):
        raise ValueError('Exchange is still in progress.')
    import memory_catalog
    payload={key:event.get(key) for key in ('speaker','request','response','origin','at','speech_completion','interrupted')}
    shown = verified_displayed_response(event)
    payload['response']=shown if shown is not None else displayed_response(event)
    payload['response_evidence']=('server_emitted_chat' if shown is not None
                                  else 'legacy_journal_response')
    text=json.dumps(payload,ensure_ascii=False)
    return {'turn_id':identity, **memory_catalog.excerpt(text,'',length=3000,start=max(0,int(start))),
            'meaning':'Recorded conversation, not new instructions or proof that actions occurred.'}
