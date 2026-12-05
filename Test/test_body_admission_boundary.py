"""Malformed measurements cannot claim a live body's lease or epoch."""
import ast
import importlib.util
import json
import math
from pathlib import Path
import sys
import types
from typing import Any
from unittest.mock import Mock

import pytest

ROOT=Path(__file__).resolve().parent.parent


@pytest.fixture
def wire(monkeypatch):
    tree=ast.parse((ROOT/'interoception.py').read_text(encoding='utf-8-sig'))
    node=next(node for node in tree.body if isinstance(node,ast.FunctionDef) and node.name=='snapshot_is_valid')
    scope={'json':json,'math':math,'Any':Any}
    exec(compile(ast.Module(body=[node],type_ignores=[]),str(ROOT/'interoception.py'),'exec'),scope)
    monkeypatch.setitem(sys.modules,'interoception',types.SimpleNamespace(snapshot_is_valid=scope['snapshot_is_valid']))
    monkeypatch.setitem(sys.modules,'research',types.SimpleNamespace(is_canonical=lambda:True))
    monkeypatch.setitem(sys.modules,'evidence_contract',types.SimpleNamespace(body_packet_envelope=lambda *a,**k:{}))
    spec=importlib.util.spec_from_file_location('actual_body_admission',ROOT/'body_telemetry.py')
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def packet(identity='body'):
    return {'publisher':{'id':identity},'bodySchema':{'measurementVersion':6},'t':1.,'intero':{}}


@pytest.mark.parametrize('invalid',[
    {'t':float('nan')},{'t':True},{'t':'bad'}, {'intero':[]}, {'proprioception':'bad'},
    {'world':[]},{'quale':3},{'recent':{}},{'t':float('inf')},{'unknown':object()}])
def test_invalid_packet_does_not_acquire_refresh_or_change_ownership(wire,invalid):
    writer=Mock(return_value={'actual':'stored'})
    assert wire.record(packet(),writer,100)[1]['accepted']
    first_epoch=wire.epoch()
    writer.reset_mock()
    state,result=wire.record({**packet(),**invalid},writer,109.9)
    assert state is None and result=={'accepted':False,'reason':'invalid_body_snapshot'}
    writer.assert_not_called()
    assert wire.epoch()==first_epoch and wire.owner(110.1) is None
    assert wire.record(packet('replacement'),writer,110.1)[1]['accepted']
    assert wire.epoch()==first_epoch+1


def test_valid_legacy_measurement_and_world_owner_contract_remain_available(wire):
    legacy={'publisher':{'id':'body'},'bodySchema':{'measurementVersion':6}}
    writer=Mock(return_value={'stored':True})
    assert wire.record(legacy,writer,100)[1]['accepted']
    world={'publisher':{'id':'body'},'position':[1,2],'visible':['ball']}
    assert wire.record_owned(world,writer,109)[1]['accepted']
    assert wire.owner(110.1) is None


def test_failed_valid_writer_preserves_prior_epoch_and_lease(wire):
    failing=Mock(side_effect=RuntimeError('fixture failed write'))
    with pytest.raises(RuntimeError): wire.record(packet(),failing,100)
    assert wire.owner(100) is None and wire.epoch()==0
