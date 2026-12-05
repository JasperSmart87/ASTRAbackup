"""Actual Watch flush admission without audio, biometrics or retained state."""
import ast
from pathlib import Path
import queue
import sys
import threading
import types
from unittest.mock import Mock

import pytest

ROOT=Path(__file__).resolve().parent.parent


@pytest.fixture
def flush(monkeypatch):
    node=next(node for node in ast.parse((ROOT/'watch_hear.py').read_text(encoding='utf-8-sig')).body
              if isinstance(node,ast.FunctionDef) and node.name=='_flush')
    stop=threading.Event()
    samples=types.SimpleNamespace(size=16000)
    heard=Mock(return_value=True)
    memory=types.SimpleNamespace(session_id=lambda:'session',is_own_line=lambda *a,**k:False,
        is_weak_heard=lambda _:False,note_heard=heard,note_audio_gap=Mock(),
        snapshot=lambda:{'title':'test clip','heard':[{'text':'Prior measured line'},{'text':'We laughed together.'}]})
    voices=types.SimpleNamespace(embed=Mock(return_value='synthetic embedding'),identify=Mock(return_value=('Known',0.95)))
    people=types.SimpleNamespace(note_fact=Mock())
    permission=types.SimpleNamespace(list_profiles=lambda:[{'canonical_name':'Known','biometric_consent':{'voice':True}},
        {'canonical_name':'Denied','biometric_consent':{'voice':False}},{'canonical_name':'Unknown'}],permitted=Mock(return_value=True))
    tone=types.SimpleNamespace(measure=Mock(return_value={'label':'observed'}),learn=Mock())
    for name,module in {'watch_memory':memory,'voices':voices,'person_memory':permission,'tone':tone,
        'people':people,'sense_voice':types.SimpleNamespace(available=lambda:False),
        'waking_mind':types.SimpleNamespace(note_sound=Mock()),'humour':types.SimpleNamespace(note_theirs=Mock())}.items():
        monkeypatch.setitem(sys.modules,name,module)
    scope={'_stop':stop,'_heard_hook':None,'time':types.SimpleNamespace(time=lambda:100.),
        'MIN_S':0.55,'np':types.SimpleNamespace(concatenate=lambda _:samples),
        '_to_16k':lambda x,rate:(x,16000),'_whisper_tiny':Mock(return_value=''),
        'log':Mock(),'threading':threading}
    exec(compile(ast.Module(body=[node],type_ignores=[]),str(ROOT/'watch_hear.py'),'exec'),scope)
    ears=types.SimpleNamespace(transcribe_pcm=Mock(return_value='We laughed together.'))
    return types.SimpleNamespace(call=scope['_flush'],stop=stop,ears=ears,memory=memory,
        voices=voices,permission=permission,tone=tone,people=people)


def test_current_permission_whitelist_applied_before_named_tone_and_facts(flush):
    flush.call(['synthetic samples'],16000,flush.ears,session_id='session')
    flush.voices.identify.assert_called_once_with('synthetic embedding',allowed_names={'Known'})
    assert flush.tone.learn.call_args.kwargs['speaker']=='Known'
    flush.people.note_fact.assert_called_once()
    assert flush.people.note_fact.call_args.args[0]=='Known'
    flush.memory.note_heard.assert_called_once()


def test_revoked_permission_after_filter_never_attributes_named_tone_or_facts(flush):
    flush.permission.permitted.return_value=False
    flush.call(['synthetic samples'],16000,flush.ears,session_id='session')
    assert flush.tone.learn.call_args.kwargs['speaker']==''
    flush.people.note_fact.assert_not_called()
    flush.memory.note_heard.assert_called_once()


def test_permission_service_unavailable_keeps_speaker_unidentified(flush):
    flush.permission.list_profiles=lambda:(_ for _ in ()).throw(ValueError('fixture unavailable'))
    flush.call(['synthetic samples'],16000,flush.ears,session_id='session')
    flush.voices.identify.assert_not_called()
    assert flush.tone.learn.call_args.kwargs['speaker']==''
    flush.people.note_fact.assert_not_called()


def test_stop_during_decode_prevents_identity_learning_or_publication(flush):
    def decoded(*args,**kwargs):
        flush.stop.set()
        return 'We laughed together.'
    flush.ears.transcribe_pcm=decoded
    flush.call(['synthetic samples'],16000,flush.ears,session_id='session',cancelled=flush.stop.is_set)
    flush.voices.embed.assert_not_called()
    flush.tone.learn.assert_not_called()
    flush.people.note_fact.assert_not_called()
    flush.memory.note_heard.assert_not_called()


def test_session_bound_stop_rejects_old_work_even_with_new_global_run_event(flush):
    old=threading.Event()
    old.set()
    assert not flush.stop.is_set()
    flush.call(['synthetic samples'],16000,flush.ears,session_id='session',cancelled=old.is_set)
    flush.ears.transcribe_pcm.assert_not_called()
    flush.memory.note_heard.assert_not_called()


def test_actual_worker_passes_its_own_stop_signal_to_decode(monkeypatch):
    node=next(node for node in ast.parse((ROOT/'watch_hear.py').read_text(encoding='utf-8-sig')).body
              if isinstance(node,ast.FunctionDef) and node.name=='_stt_worker')
    own=threading.Event()
    foreign=threading.Event()
    target=queue.Queue()
    target.put((['samples'],16000,100.))
    target.put(None)
    call=Mock()
    scope={'_stop':foreign,'_q':None,'queue':queue,'_flush':call,'log':Mock(),
        'os':types.SimpleNamespace(environ={'ASTRA_WATCH_ROLLING_ASR':'0'})}
    exec(compile(ast.Module(body=[node],type_ignores=[]),str(ROOT/'watch_hear.py'),'exec'),scope)
    scope['_stt_worker'](None,own,target,'session')
    callback=call.call_args.kwargs['cancelled']
    foreign.set()
    assert callback() is False
    own.set()
    assert callback() is True
