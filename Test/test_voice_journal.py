"""Exact voice drafts/playback boundaries using real journal and Flask, scratch only."""
import ast
import hashlib
import json
from pathlib import Path
import sqlite3
import threading
import time
from types import SimpleNamespace

import pytest
from flask import Flask

import dialogue_context as scope
import turn_journal as journal
import recent_dialogue as recent
from discord_voice_api import create_voice_blueprint
from Test.test_discord_voice_api import voice, post
from Test.test_discord_voice_delivery import delivery, deliver

ROOM = {'kind':'discord','guild_id':'11','channel_id':'22','private':False,'audience_ids':[]}
DRAFT = 'First spoken sentence. Second spoken sentence. The discarded third sentence.'
SPOKEN = 'First spoken sentence. Second spoken sentence.'


def client_with(voice, brain):
    app = Flask(__name__)
    app.register_blueprint(create_voice_blueprint(get_brain=lambda:brain, ensure_ready=lambda:None,
        cognitive_lock=voice[4],root=voice[5],reply_allowed=lambda text:True))
    return app.test_client()


def request_turn(client, voice, **over):
    return client.post('/api/discord/voice/turn',json={**voice[1],**over},headers=voice[2])


def request_delivery(client, voice, **over):
    body = {'session_id':voice[1]['session_id'],'turn_id':voice[1]['turn_id'],
            'text':SPOKEN,'delivery_status':'finished','finished':True,'audio_frames':50,'seconds':1.0}
    return client.post('/api/discord/voice/delivery',json={**body,**over},headers=voice[2])


def journalling_brain(voice, monkeypatch, reply=DRAFT):
    import skills
    monkeypatch.setattr(skills,'PATH',str(voice[5]/'skills.json'))
    monkeypatch.setattr(skills,'_ROOT',str(voice[5]))
    calls = []
    def think(text, **kwargs):
        calls.append(text)
        with scope.use(kwargs['dialogue_context']):
            identity = journal.record(kwargs['speaker'],text,'In progress.',[],completed=False)
            brain._active_turn_journal_id=identity
            journal.checkpoint(identity,[],response=reply,completed=True,speech_completion='done')
        return reply,'TRUE'
    brain=SimpleNamespace(think=think)
    return brain,calls


def read_event():
    with scope.use(ROOM):
        return journal.recent(1)[0]


def test_full_draft_retained_but_all_recall_requires_completed_capped_playback(voice,monkeypatch):
    import memory_catalog as catalog
    monkeypatch.setattr(catalog,'PATH',voice[5]/'catalog.sqlite3')
    monkeypatch.setattr(catalog,'ROOT',voice[5])
    monkeypatch.setattr(catalog,'SOURCES',())
    brain,calls = journalling_brain(voice,monkeypatch)
    client = client_with(voice,brain)
    result = request_turn(client,voice)
    assert brain._active_turn_journal_id is None
    assert result.json['spoken_reply'] == SPOKEN
    event = read_event()
    assert event['response'] == DRAFT
    with scope.use(ROOM):
        assert journal.displayed_response(event) == ''
        assert recent.her_last_words() == ''
        assert recent.speech_about(event['speaker'],now=time.time()+1)['hers'] == []
        entry = recent.view()['exchanges'][0]
        assert entry['astra_replied'] == '' and entry['delivery'] == 'voice_not_completed'
        assert entry['chat_emitted'] is False
        assert 'discarded' not in json.dumps(journal.read_exchange(event['id']))
        assert journal.index_conversations()['indexed'] == 1
    assert request_delivery(client,voice).json['accepted']
    event = read_event()
    assert event['response'] == DRAFT
    with scope.use(ROOM):
        assert journal.displayed_response(event) == SPOKEN
        assert recent.her_last_words() == SPOKEN
        assert recent.speech_about(event['speaker'],now=time.time()+1)['hers'][0][1] == SPOKEN
        entry = recent.view()['exchanges'][0]
        assert entry['astra_replied'] == SPOKEN and entry['delivery'] == 'completed_playback'
        assert entry['chat_emitted'] is False and entry['voice_playback_completed'] is True
        assert journal.index_conversations()['indexed'] == 1  # playback changes index stamp
        assert 'discarded' not in json.dumps(journal.read_exchange(event['id']))
    assert len(calls) == 1


def test_unjournalled_brain_cannot_grant_voice_or_caller_selected_journal_id(voice):
    client = client_with(voice,SimpleNamespace(think=lambda *a,**k:(DRAFT,'TRUE')))
    result = request_turn(client,voice,journal_id='invented')
    assert result.json['status'] == 'failed' and result.json['spoken_reply'] == ''
    assert request_delivery(client,voice,journal_id='invented').status_code == 409
    assert journal.captured_voice_id() is None


def test_restarted_api_uses_exact_binding_and_never_rethinks_or_replays_completed_turn(voice,monkeypatch):
    import skills
    brain,calls = journalling_brain(voice,monkeypatch)
    client = client_with(voice,brain)
    assert request_turn(client,voice).json['status'] == 'answered'
    restarted = client_with(voice,brain)
    assert request_turn(restarted,voice).json['spoken_reply'] == SPOKEN
    assert len(calls) == 1
    first = request_delivery(restarted,voice)
    assert first.json['accepted']
    restarted = client_with(voice,brain)
    assert request_turn(restarted,voice).json == {'status':'already_delivered','reply':'','spoken_reply':'','turn_id':voice[1]['turn_id']}
    assert request_delivery(restarted,voice).json == first.json
    assert len(calls) == 1 and skills.get('speak_short')['n_observed'] == 1
    assert request_turn(restarted,voice,text='Changed input').status_code == 409
    assert request_delivery(restarted,voice,audio_frames=51,seconds=1.02).status_code == 409


@pytest.mark.parametrize('reply',['','[CACHED unavailable]'])
def test_empty_and_refused_speech_remain_unplayed(voice,monkeypatch,reply):
    brain,_ = journalling_brain(voice,monkeypatch,reply=reply)
    app = Flask(__name__)
    app.register_blueprint(create_voice_blueprint(get_brain=lambda:brain,ensure_ready=lambda:None,
        cognitive_lock=voice[4],root=voice[5],reply_allowed=lambda text:not text.startswith('[CACHED')))
    client = app.test_client()
    assert request_turn(client,voice).json['spoken_reply'] == ''
    assert journal.displayed_response(read_event()) == ''
    assert request_delivery(client,voice).status_code == 409


def test_cancelled_generation_cannot_be_recalled_as_spoken(voice,monkeypatch):
    import discord_voice_state as state
    brain,_ = journalling_brain(voice,monkeypatch)
    original = brain.think
    def stopped(*args,**kwargs):
        answer = original(*args,**kwargs)
        state.write({**voice[6],'listening':False},root=voice[5])
        return answer
    brain.think = stopped
    client = client_with(voice,brain)
    assert request_turn(client,voice).json['status'] == 'expired'
    assert journal.displayed_response(read_event()) == ''
    assert request_delivery(client,voice).status_code == 403


def test_captured_error_is_durable_unplayed_and_context_resets(voice,monkeypatch):
    calls = []
    def failed(text,**kwargs):
        calls.append(text)
        with scope.use(kwargs['dialogue_context']):
            journal.record(kwargs['speaker'],text,'In progress.',[],completed=False)
        raise RuntimeError('Fixture failure')
    brain = SimpleNamespace(think=failed)
    client = client_with(voice,brain)
    assert request_turn(client,voice).json['status'] == 'failed'
    assert journal.captured_voice_id() is None
    assert request_turn(client_with(voice,brain),voice).json['status'] == 'failed'
    assert len(calls) == 1 and journal.displayed_response(read_event()) == ''


def test_wrong_record_scope_request_and_duplicate_are_refused(voice):
    with journal.voice_input(session_id='session',turn_id='turn',context=ROOM,
            speaker='Fixture',request='Expected',fingerprint='a'*64) as capture:
        with pytest.raises(ValueError):
            journal.record('Fixture','Expected','draft',[])  # local scope cannot bind a remote call
        with scope.use(ROOM):
            with pytest.raises(ValueError):
                journal.record('Fixture','Changed request','draft',[])
            identity = journal.record('Fixture','Expected','draft',[])
            assert capture['journal_id'] == identity
            with pytest.raises(ValueError):
                journal.record('Fixture','Expected','draft',[])
    assert journal.captured_voice_id() is None


def test_thread_local_capture_never_stamps_other_thread_or_room(voice):
    ids = []
    with journal.voice_input(session_id='session',turn_id='turn',context=ROOM,
            speaker='Fixture',request='Expected',fingerprint='a'*64) as capture:
        worker = threading.Thread(target=lambda:ids.append(journal.record('Other','Other','Local draft',[])))
        worker.start(); worker.join()
        assert capture['journal_id'] is None
        with scope.use(ROOM):
            journal.record('Fixture','Expected','Remote draft',[])
    with scope.use({'kind':'local'}):
        assert 'voice_delivery_v1' not in journal.recent(1)[0]


def test_scope_binding_and_foreign_sessions_fail_closed_after_restart(voice,monkeypatch):
    import discord_voice_state as state
    brain,calls = journalling_brain(voice,monkeypatch)
    assert request_turn(client_with(voice,brain),voice).json['status'] == 'answered'
    state.write({**voice[6],'channel_id':'33'},root=voice[5])
    assert request_turn(client_with(voice,brain),voice,channel_id='33').status_code == 503
    assert request_delivery(client_with(voice,brain),voice).status_code == 503
    assert len(calls) == 1
    assert journal.delivered_voice_text(read_event()['id'],context=dict(ROOM,channel_id='33')) is None


def test_malformed_voice_marker_never_falls_back_to_full_draft():
    for marker in (None,{}, {'schema_version':1,'status':'completed'}):
        event = {'id':'turn','response':DRAFT,'voice_delivery_v1':marker}
        assert journal.displayed_response(event) == ''
        assert journal.response_evidence(event) == 'discord_voice_not_completed'


def test_existing_prior_reply_survives_newer_unplayed_draft(voice,monkeypatch):
    with scope.use(ROOM):
        journal.record('Fixture','Old question','Earlier delivered reply',[])
    brain,_ = journalling_brain(voice,monkeypatch)
    request_turn(client_with(voice,brain),voice)
    with scope.use(ROOM):
        assert recent.her_last_words() == 'Earlier delivered reply'


def test_durable_familiarity_claim_never_repeats_after_uncertain_crash(voice,monkeypatch):
    brain,_ = journalling_brain(voice,monkeypatch)
    client = client_with(voice,brain)
    request_turn(client,voice)
    complete = journal.complete_voice(session_id=voice[1]['session_id'],turn_id=voice[1]['turn_id'],
        context=ROOM,text=SPOKEN,frames=50,seconds=1.0,authenticated=lambda:True)
    assert journal.voice_learning(complete['journal_id'],context=ROOM,claim=True)['claimed']
    result = request_delivery(client_with(voice,brain),voice)
    assert result.json['accepted'] and result.json['learning']['status'] == 'observation_uncertain'
    assert journal.displayed_response(read_event()) == SPOKEN


def test_session_revoked_inside_completion_guard_cannot_persist_success(voice,monkeypatch):
    brain,_ = journalling_brain(voice,monkeypatch)
    client = client_with(voice,brain)
    request_turn(client,voice)
    with pytest.raises(PermissionError):
        journal.complete_voice(session_id=voice[1]['session_id'],turn_id=voice[1]['turn_id'],
            context=ROOM,text=SPOKEN,frames=50,seconds=1.0,authenticated=lambda:False)
    assert journal.displayed_response(read_event()) == ''


def test_brain_working_history_resolves_only_its_exact_completed_voice_turn(voice,monkeypatch):
    source = Path(journal.__file__).with_name('brain.py')
    tree = ast.parse(source.read_text(encoding='utf-8'))
    original = next(node for node in tree.body if isinstance(node,ast.ClassDef) and node.name == 'Brain')
    names = {'_record_turn','_room_history','_history_snapshot','_history_speakers_on'}
    methods = [node for node in original.body if isinstance(node,ast.FunctionDef) and node.name in names]
    subject = ast.ClassDef(name='Subject',bases=[],keywords=[],body=methods,decorator_list=[])
    namespace = {'_dialogue':scope,'os':__import__('os')}
    module = ast.fix_missing_locations(ast.Module(body=[ast.parse('from __future__ import annotations').body[0],subject],type_ignores=[]))
    exec(compile(module,str(source),'exec'),namespace)
    brain = namespace['Subject']()
    brain._speaker='Fixture'; brain._speaker_how='Fixture'; brain._speaker_is_system=lambda:False
    brain._history_lock=threading.Lock(); brain.max_history_turns=10; brain.conversation_history=[]
    with journal.voice_input(session_id='session',turn_id='turn',context=ROOM,
            speaker='Fixture',request='Expected',fingerprint='a'*64) as capture, scope.use(ROOM):
        journal.record('Fixture','Expected',DRAFT,[])
        brain._record_turn('Expected',DRAFT)
        assert all(item['role'] != 'assistant' for item in brain._history_snapshot())
    journal.approve_voice(capture,composed_response=DRAFT,spoken_text=SPOKEN,status='approved',authenticated=lambda:True)
    journal.complete_voice(session_id='session',turn_id='turn',context=ROOM,text=SPOKEN,
        frames=50,seconds=1.0,authenticated=lambda:True)
    with scope.use(ROOM):
        assert brain._history_snapshot()[-1]['content'] == SPOKEN
    with scope.use(dict(ROOM,channel_id='33')):
        assert brain._history_snapshot() == []


def test_old_schema_migration_preserves_rows_and_restart_replay_is_sql_unique(voice,monkeypatch):
    import importlib
    old = {'id':'old-local-row','at':1.0,'speaker':'Fixture','request':'Old local question',
           'response':'Old local answer','origin':'human turn','completed':True,'receipts':[]}
    raw = json.dumps(old)
    with sqlite3.connect(journal.PATH) as db:
        db.execute('CREATE TABLE turns(id TEXT PRIMARY KEY, at REAL NOT NULL, data TEXT NOT NULL)')
        db.execute('INSERT INTO turns VALUES(?,?,?)',(old['id'],old['at'],raw))
    brain,calls = journalling_brain(voice,monkeypatch)
    client = client_with(voice,brain)
    assert request_turn(client,voice).json['spoken_reply'] == SPOKEN
    assert request_delivery(client,voice).json['accepted']
    path = journal.PATH
    with sqlite3.connect(path) as db:
        assert db.execute('SELECT data FROM turns WHERE id=?',(old['id'],)).fetchone()[0] == raw
        assert db.execute('SELECT count(*) FROM voice_bindings').fetchone()[0] == 1
        assert db.execute('SELECT count(*) FROM turns').fetchone()[0] == 2
    importlib.reload(journal)  # real module globals/cache reset, restore only scratch path
    monkeypatch.setattr(journal,'PATH',path)
    restarted = client_with(voice,brain)
    assert request_turn(restarted,voice).json['status'] == 'already_delivered'
    assert request_delivery(restarted,voice).json['accepted']
    assert len(calls) == 1
    with scope.use(ROOM):
        assert recent.her_last_words() == SPOKEN
        assert recent.view()['exchanges'][0]['astra_replied'] == SPOKEN
    with sqlite3.connect(path) as db:
        counts = {'turns':db.execute('SELECT count(*) FROM turns').fetchone()[0],
                  'voice_bindings':db.execute('SELECT count(*) FROM voice_bindings').fetchone()[0]}
        assert counts == {'turns':2,'voice_bindings':1}
        event = json.loads(db.execute('SELECT data FROM turns WHERE id != ?',(old['id'],)).fetchone()[0])
        assert event['response'] == DRAFT and journal.displayed_response(event) == SPOKEN
    (voice[5]/'migration-proof.json').write_text(json.dumps({'old_schema_row_preserved':True,
        'counts_after_reload_replay':counts,'model_fixture_calls':len(calls),
        'draft_retained':event['response'],'recalled_completed_text':journal.displayed_response(event),
        'playback':event['voice_delivery_v1']['playback']},indent=2),encoding='utf-8')


def test_more_than_cache_capacity_cannot_forget_completed_binding(voice,monkeypatch):
    import discord_voice_state as state
    brain,calls = journalling_brain(voice,monkeypatch)
    client = client_with(voice,brain)
    request_turn(client,voice)
    assert request_delivery(client,voice).json['accepted']
    for number in range(257):
        state.write({**voice[6],'ts':time.time()},root=voice[5])
        assert request_turn(client,voice,turn_id='turn:'+str(number)).json['status'] == 'answered'
    assert request_turn(client,voice).json['status'] == 'already_delivered'
    assert len(calls) == 258
    with sqlite3.connect(journal.PATH) as db:
        assert db.execute('SELECT count(*) FROM voice_bindings').fetchone()[0] == 258


def test_lost_durable_binding_never_reuses_cached_speech_grant(voice,monkeypatch):
    brain,_ = journalling_brain(voice,monkeypatch)
    client=client_with(voice,brain)
    assert request_turn(client,voice).json['status'] == 'answered'
    with sqlite3.connect(journal.PATH) as db:
        db.execute('DELETE FROM voice_bindings')
    result = request_turn(client,voice)
    assert result.status_code == 503 and result.json['spoken_reply'] == ''
    assert request_delivery(client,voice).status_code == 409


def test_room_change_inside_think_revokes_approval_even_when_session_is_fresh(voice,monkeypatch):
    import discord_voice_state as state
    brain,_=journalling_brain(voice,monkeypatch)
    original=brain.think
    def moved(*args,**kwargs):
        answer=original(*args,**kwargs)
        state.write({**voice[6],'channel_id':'33','ts':time.time()},root=voice[5])
        return answer
    brain.think=moved
    assert request_turn(client_with(voice,brain),voice).json['status'] == 'expired'
    assert journal.displayed_response(read_event()) == ''


@pytest.mark.parametrize('mutation',[{'schema_version':0},{'turn_id':'different'},{'status':'made_up'},
                                     {'status':'completed','playback':None},{'approved_text':''}])
def test_malformed_durable_approval_cannot_grant_speech_after_restart(voice,monkeypatch,mutation):
    brain,calls=journalling_brain(voice,monkeypatch)
    assert request_turn(client_with(voice,brain),voice).json['status'] == 'answered'
    event=read_event()
    event['voice_delivery_v1'].update(mutation)
    with sqlite3.connect(journal.PATH) as db:
        db.execute('UPDATE turns SET data=? WHERE id=?',(json.dumps(event),event['id']))
    result=request_turn(client_with(voice,brain),voice)
    assert result.status_code == 503 and not result.json.get('spoken_reply')
    assert len(calls)==1


def test_binding_completed_while_waiting_on_cognition_never_enters_brain_again(voice,monkeypatch):
    brain,calls=journalling_brain(voice,monkeypatch)
    first=client_with(voice,brain)
    class SequencedLock:
        def acquire(self,**kwargs):
            assert request_turn(first,voice).json['status'] == 'answered'
            return True
        def release(self):
            pass
    app=Flask(__name__)
    app.register_blueprint(create_voice_blueprint(get_brain=lambda:brain,ensure_ready=lambda:None,
        cognitive_lock=SequencedLock(),root=voice[5],reply_allowed=lambda text:True))
    result=request_turn(app.test_client(),voice)
    assert result.json['status']=='answered' and result.json['spoken_reply']==SPOKEN
    assert len(calls)==1
