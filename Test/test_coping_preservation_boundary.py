"""Actual coping methods under explicit temporary-store and outcome fixtures."""
import ast
import builtins
import json
import os
from pathlib import Path
import re
import threading
import types
from typing import Optional, List
import uuid
from unittest.mock import Mock, patch

import pytest

SOURCE=Path(__file__).resolve().parent.parent/'coping.py'


def methods(*names):
    tree=ast.parse(SOURCE.read_text(encoding='utf-8-sig'))
    owner=next(node for node in tree.body if isinstance(node,ast.ClassDef) and node.name=='CopingStrategies')
    chosen=[node for node in owner.body if isinstance(node,ast.FunctionDef) and node.name in names]
    assert len(chosen)==len(names)
    scope={'os':os,'json':json,'re':re,'time':types.SimpleNamespace(time=lambda:1000),
        'uuid':uuid,'Optional':Optional,'List':List,'CopingStrategy':object,'log':Mock(),
        '_seed_core':Mock(return_value=[]),'_durable_replace':Mock()}
    exec(compile(ast.Module(body=chosen,type_ignores=[]),str(SOURCE),'exec'),scope)
    return scope


@pytest.mark.parametrize('failure',[PermissionError('fixture'),ValueError('fixture')])
def test_unreadable_existing_history_is_preserved_and_learning_suspended(tmp_path,failure):
    target=tmp_path/'coping.json'
    original=b'{"historical": "keep exact bytes"}'
    target.write_bytes(original)
    scope=methods('_load_or_seed','_save','record_success_after_failure')
    writer=Mock()
    fixture=types.SimpleNamespace(path=str(target),_strategies={},_store_available=True,
        _save=writer,_last_learn_ts=0,_learn_cooldown_s=30)
    with patch.object(builtins,'open',side_effect=failure):
        scope['_load_or_seed'](fixture)
    assert target.read_bytes()==original
    assert fixture._store_available is False
    scope['_seed_core'].assert_not_called()
    writer.assert_not_called()
    assert scope['record_success_after_failure'](fixture) is None
    with patch.object(builtins,'open') as opened:
        scope['_save'](fixture)
    opened.assert_not_called()


def test_new_store_still_seeds(tmp_path):
    scope=methods('_load_or_seed')
    seed=types.SimpleNamespace(id='seed-one')
    scope['_seed_core'].return_value=[seed]
    fixture=types.SimpleNamespace(path=str(tmp_path/'new.json'),_strategies={},_store_available=True,_save=Mock())
    scope['_load_or_seed'](fixture)
    assert fixture._strategies=={'seed-one':seed}
    fixture._save.assert_called_once()


@pytest.mark.parametrize('tail',[
    'Step 3 [PATCH]: PATCH: fixture -> SUCCESS: earlier\n[OUTCOME]: COMMAND_FAILED (not-success; step unchanged): failed',
    'Step 3 [PATCH]: PATCH: fixture -> UNSUCCESSFUL\n[OUTCOME]: COMMAND_FAILED (not-success; step unchanged): rejected',
    'Step 3 [PATCH]: PATCH: fixture -> SUCCESS: missing receipt',
    'Step 3 [PATCH]: PATCH: fixture -> SUCCESS\n[OUTCOME]: malformed success',
    'Step 3 [PATCH]: PATCH: fixture -> SUCCESS\n[OUTCOME]: FILE_PATCHED (success; step unchanged): prior\n[OUTCOME]: COMMAND_FAILED (not-success; step unchanged): final',
])
def test_positive_advantage_cannot_credit_a_failed_or_unconfirmed_action(tail):
    scope=methods('record_success_after_failure')
    fixture=types.SimpleNamespace(_store_available=True,_last_learn_ts=0,_learn_cooldown_s=30,
        advantage_provider=lambda:0.9,state=types.SimpleNamespace(load_project=lambda:{'history':[
            'Step 1 [RUN]: RUN: fixture -> ERROR: invalid syntax',
            'Step 2 [RUN]: RUN: fixture -> ERROR: invalid syntax',tail]}),_save=Mock())
    assert scope['record_success_after_failure'](fixture) is None
    fixture._save.assert_not_called()


def test_confirmed_positive_receipt_still_creates_a_contextual_strategy():
    scope=methods('record_success_after_failure')
    class Strategy:
        def __init__(self,**kw):self.__dict__.update(kw)
        def context_summary(self):return ''
    scope['CopingStrategy']=Strategy
    fixture=types.SimpleNamespace(_store_available=True,_last_learn_ts=0,_learn_cooldown_s=30,
        advantage_provider=lambda:0.9,state=types.SimpleNamespace(load_project=lambda:{'history':[
            'Step 1 [RUN]: RUN: fixture -> ERROR: invalid syntax',
            'Step 2 [RUN]: RUN: fixture -> ERROR: invalid syntax',
            'Step 3 [PATCH]: PATCH: fixture -> SUCCESS: patched\n[OUTCOME]: FILE_PATCHED (success; step unchanged): patched']}),
        _lock=threading.RLock(),_strategies={},_extract_failure_signature=lambda _: 'invalid syntax',
        _snapshot_environment=lambda **kw:{'fixture_context':True},_save=Mock())
    strategy=scope['record_success_after_failure'](fixture)
    assert strategy is not None and strategy.successes==1
    assert strategy.context_at_birth=={'fixture_context':True}
    assert fixture._strategies[strategy.id] is strategy
    fixture._save.assert_called_once()
