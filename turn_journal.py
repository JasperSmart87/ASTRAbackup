"""Durable evidence for actual model turns, actions, and outcomes."""
import json
import hashlib
from pathlib import Path
import sqlite3
import time
import uuid
import os
import re
import math
import dialogue_context as _dialogue
from contextlib import closing, contextmanager
from contextvars import ContextVar
import sqlite_conn  # sqlitewal_pkg
import sqlite_spool  # sqlitewal_pkg

PATH = Path(__file__).with_name('turn_journal.sqlite3')


# sqlitewal_pkg (Wren for Jasper, 16 Nov 2026). ASTRA_SQLITE_WAL: WAL + busy timeout, tables created once per process,
# reads open mode=ro. ASTRA_SQLITE_SPOOL: record/checkpoint/present/record_delivery that stay locked are spooled
# (turn_journal.sqlite3.spool.jsonl) and applied in order, never dropped. Off: the old connect, word for word.
def _init_tables(db):
    db.execute('CREATE TABLE IF NOT EXISTS turns (id TEXT PRIMARY KEY, at REAL NOT NULL, data TEXT NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS conversation_index (turn_id TEXT PRIMARY KEY, stamp REAL NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS replayed (turn_id TEXT PRIMARY KEY, memory_id TEXT, at REAL)')


def _connect(read_only=False):
    return sqlite_conn.connect(PATH, timeout=10, init=_init_tables if sqlite_conn.wal_on() else None,
                               read_only=read_only)


def _begin(db):
    # A read-modify-write of one turn's JSON takes the write lock first, so checkpoint and present cannot overwrite
    # each other's fields.
    if sqlite_conn.wal_on():
        db.execute('BEGIN IMMEDIATE')
_SHA256 = re.compile(r'^[0-9a-f]{64}$')
_VOICE = ContextVar('astra_voice_journal_capture', default=None)
_VOICE_ID = re.compile(r'[A-Za-z0-9:_-]{1,96}\Z')


@contextmanager
def voice_input(*, session_id, turn_id, context, speaker, request, fingerprint):
    """Bind the next exact human journal write to trusted voice admission.

    This context is request/thread local. A missing or mismatched journal write
    never grants an audio delivery; the API cannot select a journal id itself.
    """
    context = _dialogue.normalize(context)
    if (context['kind'] != 'discord' or context['private']
            or any(not isinstance(value, str) or not _VOICE_ID.fullmatch(value)
                   for value in (session_id, turn_id))
            or not isinstance(fingerprint, str) or not _SHA256.fullmatch(fingerprint)
            or not isinstance(request, str) or not isinstance(speaker, str) or not speaker
            or _VOICE.get() is not None):
        raise ValueError('Invalid voice journal admission.')
    capture = dict(session_id=session_id, external_turn_id=turn_id,
                   context=context, speaker=speaker, request=request,
                   fingerprint=fingerprint, journal_id=None)
    token = _VOICE.set(capture)
    try:
        yield capture
    finally:
        _VOICE.reset(token)


def captured_voice_id():
    capture = _VOICE.get()
    return capture.get('journal_id') if capture else None


def current_voice_admission():
    """Read only the admitted epoch and typed room; no transcript or capability."""
    capture = _VOICE.get()
    if not capture:
        return None
    return {'session_id':capture['session_id'],
            'context':_dialogue.normalize(capture['context'])}


def _voice_table(db):
    db.execute('CREATE TABLE IF NOT EXISTS voice_bindings ('
               'session_id TEXT NOT NULL, external_turn_id TEXT NOT NULL, '
               'scope TEXT NOT NULL, journal_id TEXT NOT NULL UNIQUE, '
               'fingerprint TEXT NOT NULL, PRIMARY KEY(session_id,external_turn_id))')


def voice_binding(session_id, turn_id, *, context):
    """Exact durable lookup; never infer a binding from the latest record."""
    if not PATH.exists():
        return None
    with closing(_connect(read_only=True)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='voice_bindings'").fetchone():
            return None
        row = db.execute('SELECT v.scope,v.journal_id,v.fingerprint,t.data FROM voice_bindings v '
                         'JOIN turns t ON t.id=v.journal_id WHERE v.session_id=? AND v.external_turn_id=?',
                         (session_id, turn_id)).fetchone()
    if row is None:
        return None
    event = json.loads(row[3])
    delivery = event.get('voice_delivery_v1')
    if (row[0] != _dialogue.scope_key(context) or not _dialogue.visible(event, context)
            or not isinstance(delivery, dict)
            or event.get('id') != row[1] or event.get('origin') != 'human turn'
            or delivery.get('schema_version') != 1
            or delivery.get('status') not in ('pending','approved','completed','not_spoken','cancelled','failed')
            or delivery.get('session_id') != session_id or delivery.get('external_turn_id') != turn_id
            or delivery.get('turn_id') != row[1] or delivery.get('request_fingerprint') != row[2]):
        raise ValueError('Voice binding is inconsistent or belongs to another room.')
    if delivery['status'] in ('approved','completed') and (
            event.get('completed') is not True or not isinstance(event.get('response'),str)
            or not isinstance(delivery.get('approved_text'),str)
            or not delivery['approved_text'].strip() or len(delivery['approved_text']) > 1000
            or (delivery['status'] == 'completed' and verified_voice_response(event) is None)):
        raise ValueError('Voice binding does not hold a valid approved or completed reply.')
    return {'journal_id':row[1], 'fingerprint':row[2], 'event':event}


def approve_voice(capture, *, composed_response, spoken_text, status, verdict='', authenticated):
    identity = capture.get('journal_id')
    if (not identity or not isinstance(composed_response, str) or not isinstance(spoken_text, str)
            or len(spoken_text) > 1000 or status not in ('approved','not_spoken','cancelled','failed')
            or (status == 'approved') != bool(spoken_text.strip())):
        raise ValueError('No exact voice journal turn can be approved.')
    with closing(_connect()) as db, db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT data FROM turns WHERE id=?', (identity,)).fetchone()
        if not row:
            raise ValueError('Voice turn was not found.')
        item = json.loads(row[0])
        delivery = item.get('voice_delivery_v1') or {}
        if (item.get('process_id') != os.getpid() or not _dialogue.visible(item, capture['context'])
                or delivery.get('session_id') != capture['session_id']
                or delivery.get('external_turn_id') != capture['external_turn_id']
                or delivery.get('request_fingerprint') != capture['fingerprint']
                or delivery.get('status') != 'pending'
                or (status != 'failed' and (item.get('completed') is not True
                                            or item.get('response') != composed_response))):
            raise ValueError('Voice approval does not match its journal write.')
        if not authenticated():
            status, spoken_text = 'cancelled', ''
        delivery.update(status=status, approved_text=spoken_text, verdict=str(verdict or '')[:32],
                        approved_at=time.time())
        item['voice_delivery_v1'] = delivery
        item['updated_at'] = time.time()
        db.execute('UPDATE turns SET data=? WHERE id=?', (json.dumps(item), identity))
    return delivery


def complete_voice(*, session_id, turn_id, context, text, frames, seconds, authenticated):
    """Persist exact completed local PCM playback, not a listener hearing it."""
    if (not isinstance(text, str) or not text.strip() or len(text) > 1000
            or type(frames) is not int or not 0 < frames <= 1500
            or isinstance(seconds, bool) or not isinstance(seconds, (int,float))
            or not math.isfinite(seconds) or not 0 < seconds <= 30):
        raise ValueError('Invalid completed voice playback.')
    with closing(_connect()) as db, db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT v.scope,v.journal_id,v.fingerprint,t.data FROM voice_bindings v '
                         'JOIN turns t ON t.id=v.journal_id WHERE v.session_id=? AND v.external_turn_id=?',
                         (session_id, turn_id)).fetchone()
        if not row:
            raise ValueError('Playback has no exact journal binding.')
        item = json.loads(row[3])
        delivery = item.get('voice_delivery_v1') or {}
        if (row[0] != _dialogue.scope_key(context) or not _dialogue.visible(item, context)
                or delivery.get('turn_id') != row[1]
                or delivery.get('session_id') != session_id or delivery.get('external_turn_id') != turn_id
                or delivery.get('request_fingerprint') != row[2]
                or delivery.get('status') not in ('approved','completed')
                or delivery.get('approved_text') != text):
            raise ValueError('Playback does not match approved voice journal.')
        playback = {'text':text, 'audio_frames':frames, 'seconds':float(seconds),
                    'finished':True, 'delivery_status':'finished'}
        previous = delivery.get('playback')
        if previous is not None and previous != playback:
            raise ValueError('Playback receipt changed.')
        if not math.isclose(float(seconds), frames*.02, rel_tol=0, abs_tol=1e-6):
            raise ValueError('Playback duration does not match audio frames.')
        if not authenticated():
            raise PermissionError('Voice session expired before journal completion.')
        duplicate = delivery.get('status') == 'completed'
        if not duplicate:
            delivery.update(status='completed', playback=playback, completed_at=time.time(),
                            evidence_scope='Local PCM source finished; listener hearing is not confirmed.')
            item['voice_delivery_v1'] = delivery
            item['updated_at'] = time.time()
            db.execute('UPDATE turns SET data=? WHERE id=?', (json.dumps(item), row[1]))
    return {'journal_id':row[1], 'duplicate':duplicate}


def verified_voice_response(event):
    delivery = event.get('voice_delivery_v1') if isinstance(event,dict) else None
    if not isinstance(delivery,dict) or delivery.get('schema_version') != 1:
        return None
    playback = delivery.get('playback')
    if (delivery.get('turn_id') != event.get('id') or delivery.get('status') != 'completed'
            or event.get('completed') is not True
            or any(not isinstance(delivery.get(field),str) or not _VOICE_ID.fullmatch(delivery[field])
                   for field in ('session_id','external_turn_id'))
            or not isinstance(delivery.get('request_fingerprint'),str)
            or not _SHA256.fullmatch(delivery['request_fingerprint'])
            or not isinstance(playback,dict) or playback.get('finished') is not True
            or playback.get('delivery_status') != 'finished'):
        return None
    try:
        original = _dialogue.origin_metadata(event)
        if original['dialogue_context']['kind'] != 'discord' or original['dialogue_context']['private']:
            return None
    except (ValueError,TypeError):
        return None
    text, frames, seconds = playback.get('text'), playback.get('audio_frames'), playback.get('seconds')
    if (not isinstance(text,str) or not text.strip() or text != delivery.get('approved_text')
            or type(frames) is not int or not 0 < frames <= 1500
            or isinstance(seconds,bool) or not isinstance(seconds,(int,float))
            or not math.isfinite(seconds) or not 0 < seconds <= 30
            or not math.isclose(seconds,frames*.02,rel_tol=0,abs_tol=1e-6)):
        return None
    return text


def delivered_voice_text(identity, *, context=None):
    if not PATH.exists():
        return None
    with closing(_connect(read_only=True)) as db:
        row = db.execute('SELECT data FROM turns WHERE id=?', (identity,)).fetchone()
    if not row:
        return None
    item = json.loads(row[0])
    return verified_voice_response(item) if _dialogue.visible(item,context) else None


def voice_learning(identity, *, context, claim=False, result=None):
    """Durable once-only familiarity admission, separate from playback truth.

    A process stopping after the claim leaves familiarity uncertain. It does
    not award the same observation again after an API cache eviction/restart.
    Explicit failed persistence can safely release the claim for a retry.
    """
    with closing(_connect()) as db, db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT data FROM turns WHERE id=?',(identity,)).fetchone()
        if not row:
            raise ValueError('Voice turn was not found.')
        item = json.loads(row[0])
        if not _dialogue.visible(item,context) or verified_voice_response(item) is None:
            raise ValueError('Only completed scoped voice playback can be observed.')
        delivery = item['voice_delivery_v1']
        previous = delivery.get('learning')
        if claim and (previous is None or previous.get('status') == 'failed'):
            previous = {'status':'pending','claimed_at':time.time()}
            delivery['learning'] = previous
            db.execute('UPDATE turns SET data=? WHERE id=?',(json.dumps(item),identity))
            return {'claimed':True, **previous}
        if result is not None:
            if not isinstance(result,dict) or not previous or previous.get('status') != 'pending':
                raise ValueError('No pending familiarity claim matches this turn.')
            json.dumps(result,allow_nan=False)
            previous = {'status':'completed' if result.get('accepted') or result.get('duplicate') else 'failed',
                        'result':result}
            delivery['learning'] = previous
            db.execute('UPDATE turns SET data=? WHERE id=?',(json.dumps(item),identity))
        return {'claimed':False, **(previous or {})}


def record(speaker, request, response, receipts, origin='human turn', completed=True, *, context=None):
    item = {'id': str(uuid.uuid4()), 'at': time.time(), 'speaker': speaker or None,
            'request': request, 'response': response, 'receipts': receipts,
            'source': 'Astra live tool turn', 'origin': origin, 'completed': completed, 'process_id': os.getpid()}
    item.update(_dialogue.metadata(context))
    capture = _VOICE.get() if origin == 'human turn' else None
    if capture:
        if (capture.get('journal_id') is not None or speaker != capture['speaker']
                or request != capture['request'] or not _dialogue.visible(item,capture['context'])):
            raise ValueError('Human journal write does not match voice admission.')
        item['voice_delivery_v1'] = {'schema_version':1, 'turn_id':item['id'],
            'session_id':capture['session_id'], 'external_turn_id':capture['external_turn_id'],
            'request_fingerprint':capture['fingerprint'], 'status':'pending', 'approved_text':''}
    PATH.parent.mkdir(parents=True, exist_ok=True)
    binding = ([capture['session_id'],capture['external_turn_id'],item['dialogue_scope'],
                item['id'],capture['fingerprint']] if capture else None)
    sqlite_spool.write('turn_journal', 'record', {'item': item, 'binding': binding})   # sqlitewal_pkg
    if capture:
        capture['journal_id'] = item['id']
    # W03: the ledger points at this turn by id. Authority stays here.
    try:
        import continuity_ledger
        continuity_ledger.bridge_ref('turn_journal', item['id'], note=str(origin)[:60], producer_id='turn_journal')
    except Exception:  # noqa: BLE001
        pass
    return item['id']


def _record_tx(payload, replay=None):
    item, binding = payload['item'], payload.get('binding')
    verb = 'INSERT OR IGNORE' if replay else 'INSERT'   # a replay after a crash mid-flush is not a duplicate
    with closing(_connect()) as db, db:
        db.execute('CREATE TABLE IF NOT EXISTS turns (id TEXT PRIMARY KEY, at REAL NOT NULL, data TEXT NOT NULL)')
        db.execute(verb + ' INTO turns VALUES (?,?,?)', (item['id'], item['at'], json.dumps(item)))
        if binding:
            _voice_table(db)
            db.execute(verb + ' INTO voice_bindings VALUES (?,?,?,?,?)', tuple(binding))


def checkpoint(identity, receipts, response=None, completed=False, speech_completion=None,
               model_statements=None, end_reason=None):
    sqlite_spool.write('turn_journal', 'checkpoint', {   # sqlitewal_pkg
        'identity': identity, 'receipts': receipts, 'response': response, 'completed': completed,
        'speech_completion': speech_completion, 'model_statements': model_statements, 'end_reason': end_reason})


def _checkpoint_tx(p, replay=None):
    identity = p['identity']
    with closing(_connect()) as db, db:
        _begin(db)
        row = db.execute('SELECT data FROM turns WHERE id=?', (identity,)).fetchone()
        if not row:
            raise ValueError('Turn journal entry was not found.')
        item = json.loads(row[0])
        item.update(receipts=p['receipts'], completed=p['completed'], updated_at=time.time())
        if p['model_statements'] is not None:
            item['model_statements'] = p['model_statements']
        if p['end_reason'] is not None:
            item['end_reason'] = p['end_reason']
        if p['speech_completion'] is not None:
            item['speech_completion'] = p['speech_completion']
        if p['response'] is not None:
            item['response'] = p['response']
        db.execute('UPDATE turns SET data=? WHERE id=?', (json.dumps(item), identity))


def present(identity, log):
    """Keep what each generation of a turn was shown (Milestone A): frozen snapshots, never edited after."""
    sqlite_spool.write('turn_journal', 'present', {'identity': identity, 'log': log})   # sqlitewal_pkg


def _present_tx(p, replay=None):
    identity = p['identity']
    with closing(_connect()) as db, db:
        _begin(db)
        row = db.execute('SELECT data FROM turns WHERE id=?', (identity,)).fetchone()
        if not row:
            raise ValueError('Turn journal entry was not found.')
        item = json.loads(row[0])
        item['present'] = p['log']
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
    sqlite_spool.write('turn_journal', 'record_delivery',   # sqlitewal_pkg
                       {'identity': identity, 'delivery': delivery, 'pid': os.getpid()})
    return delivery


def _delivery_tx(p, replay=None):
    identity, delivery = p['identity'], p['delivery']
    with closing(_connect()) as db, db:
        _begin(db)
        row = db.execute('SELECT data FROM turns WHERE id=?', (identity,)).fetchone()
        if row is None:
            raise ValueError('Turn journal entry was not found.')
        item = json.loads(row[0])
        if item.get('process_id') != p.get('pid', os.getpid()):
            raise ValueError('Cannot attach delivery to a different process turn.')
        if item.get('delivery_v1') is not None:
            raise ValueError('A delivery is already recorded for this turn.')
        item['delivery_v1'] = delivery
        item['updated_at'] = delivery['captured_at']
        db.execute('UPDATE turns SET data=? WHERE id=?', (json.dumps(item), identity))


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
    with closing(_connect()) as db, db:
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


def verified_chat_response(event):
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


def verified_displayed_response(event):
    if isinstance(event,dict) and 'voice_delivery_v1' in event:
        return verified_voice_response(event)
    return verified_chat_response(event)


def response_evidence(event):
    if 'voice_delivery_v1' in event:
        return ('discord_voice_completed_playback' if verified_voice_response(event) is not None
                else 'discord_voice_not_completed')
    return 'server_emitted_chat' if verified_chat_response(event) is not None else 'legacy_journal_response'


def displayed_response(event):
    """Completed voice or emitted chat text; unplayed voice drafts stay private."""
    shown = verified_displayed_response(event)
    if shown is not None:
        return shown
    if 'voice_delivery_v1' in event:
        return ''
    return str(event.get('response') or '')


def recover_interrupted():
    """Close receipts left by an earlier process. Never replay the actions."""
    if not PATH.exists():
        return 0
    recovered = 0
    with closing(_connect()) as db, db:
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
    clause, params = _dialogue.sql_filter()
    with closing(_connect(read_only=True)) as db:
        return [json.loads(row[0]) for row in db.execute(
            'SELECT data FROM turns WHERE ' + clause + ' ORDER BY at DESC LIMIT ?', (*params, min(100, max(1, int(limit)))))]


def recent_by_origin(prefix, limit=10):
    """Newest-first rows whose origin starts with `prefix`, found across the whole journal.

    recent() looks only at the newest 100 rows of every origin, so a kind of row
    that is rare (a saved painting among hundreds of solo continuations) fell out
    of view and its reader reported "none on record" while the record existed.
    """
    if not PATH.exists():
        return []
    prefix = str(prefix)
    clause, params = _dialogue.sql_filter()
    with closing(_connect(read_only=True)) as db:
        return [json.loads(row[0]) for row in db.execute(
            "SELECT data FROM turns WHERE " + clause + " AND substr(json_extract(data,'$.origin'),1,?) = ? ORDER BY at DESC LIMIT ?",
            (*params, len(prefix), prefix, min(200, max(1, int(limit)))))]


def recent_unprompted(since=None, limit=3):
    """Her own unprompted lines (said first, aloud or in chat, with nobody having spoken to her), oldest first.

    The `limit` newest completed rows that are newer than `since` (epoch seconds). Kept apart from the human
    turns so nothing that counts "the last person turn" can mistake her own voice for a visitor.
    """
    floor = float(since) if since is not None else 0.0
    rows = [r for r in recent_by_origin('unprompted speech', 50)
            if r.get('completed') and isinstance(r.get('at'), (int, float)) and r['at'] > floor and displayed_response(r).strip()]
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
    clause, params = _dialogue.sql_filter()
    with closing(_connect(read_only=True)) as db:
        row = db.execute(
            "SELECT at, json_extract(data,'$.speaker') FROM turns "
            "WHERE " + clause + " AND json_extract(data,'$.origin') = 'human turn' AND json_extract(data,'$.completed') = 1 AND at < ? "
            "ORDER BY at DESC LIMIT 1", (*params, ceiling)).fetchone()
    return {'at': row[0], 'speaker': row[1]} if row else None


def replay(limit=12):
    """Index executed-action episodes once. This does not award learning credit."""
    if not PATH.exists():
        return {'indexed': 0, 'failures': 0}
    import memory_catalog
    indexed = failures = 0
    # sqlitewal_pkg stage 2: read first, capture to the catalogue with no journal transaction open, then mark each
    # turn in its own short write (the old version held a journal write while the catalogue waited).
    with closing(_connect()) as db, db:
        db.execute('CREATE TABLE IF NOT EXISTS replayed (turn_id TEXT PRIMARY KEY, memory_id TEXT, at REAL)')
    with closing(_connect(read_only=True)) as db:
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
            payload.update(_dialogue.origin_metadata(event))
            # A stable locator makes a retry after an interrupted replay idempotent.
            identity = memory_catalog.capture('daily_actions', event['id'], payload,
                'Recorded Astra action episode. ' + json.dumps(payload, ensure_ascii=False))
            indexed += 1
        with closing(_connect()) as db, db:
            db.execute('INSERT OR IGNORE INTO replayed VALUES (?,?,?)', (event['id'], identity, time.time()))
    return {'indexed': indexed, 'failures': failures}


def dialogue_page(limit=4, offset=0, *, context=None):
    """Filter before limiting so solo activity cannot hide human exchanges."""
    if not PATH.exists():
        return [], 0
    limit=max(1,min(100,int(limit)))
    offset=max(0,int(offset))
    where = "json_extract(data,'$.completed')=1 AND json_extract(data,'$.origin')='human turn' AND COALESCE(json_extract(data,'$.response'),'')<>'In progress.'"
    clause, params = _dialogue.sql_filter(context=context)
    where += ' AND ' + clause
    with closing(_connect(read_only=True)) as db:
        count=db.execute('SELECT count(*) FROM turns WHERE '+where, params).fetchone()[0]
        rows=db.execute('SELECT data FROM turns WHERE '+where+' ORDER BY at DESC, rowid DESC LIMIT ? OFFSET ?', (*params,limit,offset)).fetchall()
    return [json.loads(row[0]) for row in rows], count


def requests_since(since, limit=500, unfinished_before=None):
    """Human turns newer than `since`, newest first: [{'at', 'speaker', 'request', 'response', 'completed'}], the speaker as recorded (None when nobody was named).
    Completed turns always; a turn that never completed (an error, a restart in mid-reply) only when it is older than `unfinished_before`, so the turn being answered
    (journaled 'In progress.' before its reply is generated) is never here. Filtered before it is limited, so the caller can tell a cut-short window (len == limit)."""
    if not PATH.exists():
        return []
    limit = max(1, min(2000, int(limit)))
    done = "json_extract(data,'$.completed')=1 AND COALESCE(json_extract(data,'$.response'),'')<>'In progress.'"
    clause, params = _dialogue.sql_filter()
    where, args = clause + " AND json_extract(data,'$.origin')='human turn' AND at>?", [*params, float(since)]
    if unfinished_before is None:
        where += ' AND ' + done
    else:
        where += ' AND (' + done + ' OR at<?)'
        args.append(float(unfinished_before))
    with closing(_connect(read_only=True)) as db:
        rows = db.execute("SELECT data FROM turns WHERE " + where + " ORDER BY at DESC, rowid DESC LIMIT ?", (*args, limit)).fetchall()
    events = [json.loads(row[0]) for row in rows]
    return [{**{key:event.get(key) for key in ('at','speaker','request')},
             'response':displayed_response(event),
             'completed':event.get('completed') is True and event.get('response') != 'In progress.'}
            for event in events]


def index_conversations(limit=100):
    """Retryable projection of completed exchanges; journal remains authoritative."""
    if not PATH.exists():
        return {'indexed':0, 'pending':0}
    import memory_catalog
    # sqlitewal_pkg stage 2: no journal write transaction is held while the catalogue is written (that hold made
    # checkpoint/present/delivery writes give up on "database is locked"). Read, capture, then mark in a short write.
    with closing(_connect()) as db, db:
        db.execute('CREATE TABLE IF NOT EXISTS conversation_index (turn_id TEXT PRIMARY KEY, stamp REAL NOT NULL)')
    stamp="COALESCE(json_extract(t.data,'$.updated_at'),t.at)"
    pending="COALESCE(json_extract(t.data,'$.completed'),1)=1 AND (i.turn_id IS NULL OR i.stamp<>"+stamp+")"
    query=' FROM turns t LEFT JOIN conversation_index i ON i.turn_id=t.id WHERE '+pending
    with closing(_connect(read_only=True)) as db:
        rows=db.execute('SELECT t.id,t.data,'+stamp+query+' ORDER BY t.at LIMIT ?', (max(1,min(1000,int(limit))),)).fetchall()
    for identity,raw,version in rows:
        event=json.loads(raw)
        payload={key:event[key] for key in ('id','at','speaker','request','response','origin','completed',
                 'interrupted','speech_completion','end_reason','dialogue_context','dialogue_scope') if key in event}
        payload.update(_dialogue.origin_metadata(event))
        shown = verified_displayed_response(event)
        payload['response'] = shown if shown is not None else displayed_response(event)
        payload['response_evidence'] = response_evidence(event)
        payload['kind']='recorded exchange'
        payload['evidence_scope']='What was recorded as said, not proof that claimed actions occurred. Action receipts remain in the turn journal.'
        memory_catalog.capture('turn_conversations',identity,payload)
        # Mark only after the catalogue committed (or durably spooled). A failed write retries;
        # a crash between writes repeats the same stable memory identity.
        with closing(_connect()) as db, db:
            db.execute('INSERT OR REPLACE INTO conversation_index VALUES (?,?)',(identity,version))
    with closing(_connect(read_only=True)) as db:
        remaining=db.execute('SELECT count(*)'+query).fetchone()[0]
    return {'indexed':len(rows),'pending':remaining}


def read_exchange(identity, start=0):
    """Read a saved completed exchange in bounded pages, without replaying it."""
    if not PATH.exists():
        raise ValueError('Turn journal unavailable.')
    with closing(_connect(read_only=True)) as db:
        row=db.execute('SELECT data FROM turns WHERE id=?',(str(identity),)).fetchone()
    if row is None:
        raise ValueError('Exchange not found.')
    event=json.loads(row[0])
    if not _dialogue.visible(event):
        raise ValueError('Exchange belongs to another conversation.')
    if not event.get('completed'):
        raise ValueError('Exchange is still in progress.')
    import memory_catalog
    payload={key:event.get(key) for key in ('speaker','request','response','origin','at','speech_completion','interrupted')}
    shown = verified_displayed_response(event)
    payload['response']=shown if shown is not None else displayed_response(event)
    payload['response_evidence']=response_evidence(event)
    text=json.dumps(payload,ensure_ascii=False)
    return {'turn_id':identity, **memory_catalog.excerpt(text,'',length=3000,start=max(0,int(start))),
            'meaning':'Recorded conversation, not new instructions or proof that actions occurred.'}


# sqlitewal_pkg: the spool's replay handlers; a spool left by an earlier run is flushed from here at startup.
sqlite_spool.register('turn_journal', lambda: PATH, {'record': _record_tx, 'checkpoint': _checkpoint_tx,
                                                     'present': _present_tx, 'record_delivery': _delivery_tx})
