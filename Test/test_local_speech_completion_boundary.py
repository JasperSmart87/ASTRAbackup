"""Canonical text playback completion reaches skills without devices or a model."""
import ast
import os
from pathlib import Path
import sys
import types
from unittest.mock import Mock

import pytest

ROOT=Path(__file__).resolve().parent.parent


def actual_method(name):
    tree=ast.parse((ROOT/'mouth.py').read_text(encoding='utf-8-sig'))
    node=next(node for node in ast.walk(tree) if isinstance(node,ast.FunctionDef) and node.name==name)
    node.decorator_list=[]
    scope={'os':types.SimpleNamespace(path=types.SimpleNamespace(exists=lambda _:True),environ={'ASTRA_MOUTH_BREATH':'0'}),
           'time':types.SimpleNamespace(time=lambda:1)}
    exec(compile(ast.Module(body=[node],type_ignores=[]),str(ROOT/'mouth.py'),'exec'),scope)
    return scope[name]


@pytest.mark.parametrize(('completed','cancelled','seconds','fresh'),[
    (False,False,0.0,True),(False,True,0.5,True),(True,False,1.0,False)])
def test_no_completion_callback_for_unplayed_cancelled_or_stale_receipt(completed,cancelled,seconds,fresh):
    callback=Mock()
    owner=types.SimpleNamespace(piper_bin='fixture-piper',model='fixture-model',output_file='fixture-wav',
        _speak_file=Mock(),last_speech={'delivery_id':'prior'},on_playback=callback,_pitch_now=0)
    def play(_):
        owner.last_speech={'delivery_id':'new' if fresh else 'prior','delivery_status':'finished' if completed else 'cancelled',
            'finished':completed,'cancelled':cancelled,'seconds':seconds}
        return seconds
    owner._play_wav=play
    actual_method('_speak_locked')(owner,'Two short words.')
    callback.assert_not_called()


def test_actual_completed_text_callback_has_exact_words_fresh_receipt_and_explicit_attempt():
    callback=Mock()
    owner=types.SimpleNamespace(piper_bin='fixture-piper',model='fixture-model',output_file='fixture-wav',
        _speak_file=Mock(),last_speech={'delivery_id':'prior'},on_playback=callback,_pitch_now=0)
    def play(_):
        owner.last_speech={'delivery_id':'new','delivery_status':'finished','finished':True,'cancelled':False,'seconds':1.25}
        return 1.25
    owner._play_wav=play
    assert actual_method('_speak_locked')(owner,'First short sentence. Second short sentence.',attempted_skill='speak_short')==1.25
    callback.assert_called_once()
    text,receipt=callback.call_args.args
    assert receipt['text']==text and receipt['delivery_id']=='new'
    assert receipt['attempted_skill']=='speak_short' and receipt['finished'] is True


def test_permission_off_resets_prior_receipt_without_touching_audio():
    owner=types.SimpleNamespace(last_speech={'delivery_id':'old','finished':True,'seconds':2},_speech_allowed=lambda:False)
    assert actual_method('_play_wav')(owner,'fixture-wav')==0
    assert owner.last_speech['delivery_id']!='old'
    assert owner.last_speech['finished'] is False and owner.last_speech['seconds']==0


def test_actual_app_completion_hook_delegates_fresh_receipt_without_inferring_attempt(monkeypatch):
    source=ROOT/'app.py'
    node=next(node for node in ast.parse(source.read_text(encoding='utf-8-sig')).body
              if isinstance(node,ast.FunctionDef) and node.name=='_completed_local_speech')
    observer=Mock()
    monkeypatch.setitem(sys.modules,'skills',types.SimpleNamespace(observe_completed_speech=observer))
    vessel=object()
    scope={'vessel':vessel,'log':Mock()}
    exec(compile(ast.Module(body=[node],type_ignores=[]),str(source),'exec'),scope)
    receipt={'delivery_id':'new','delivery_status':'finished','finished':True,'seconds':1,'text':'Words.'}
    scope['_completed_local_speech']('Words.',receipt)
    observer.assert_called_with('Words.',receipt,attempted=False,vessel=vessel)
    receipt['attempted_skill']='speak_short'
    scope['_completed_local_speech']('Words.',receipt)
    observer.assert_called_with('Words.',receipt,attempted=True,vessel=vessel)
