"""Actual native StateManager with temp books; no config, organ or live-state imports."""
import ast
import builtins
import json
import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest


@pytest.fixture
def native(tmp_path):
    source = Path(__file__).parents[1]/'state.py'
    tree = ast.parse(source.read_text(encoding='utf-8-sig'))
    tree.body = [node for node in tree.body if not (
        isinstance(node, ast.ImportFrom) and node.module in ('config','log','atomic_io'))]
    cfg = SimpleNamespace(persona=SimpleNamespace(traits_path=str(tmp_path/'traits.json')),
                          project=SimpleNamespace(project_path=str(tmp_path/'project.json')))
    ns = {'CONFIG':cfg, 'get_logger':lambda name:Mock(), '_durable_replace':os.replace}
    exec(compile(tree,str(source),'exec'),ns)
    manager = ns['StateManager'](cfg)
    return SimpleNamespace(ns=ns, manager=manager, traits=Path(cfg.persona.traits_path),
                           project=Path(cfg.project.project_path))


@pytest.mark.parametrize('bad',[
    b'{broken',b'[]',b'null',b'\xff',
    b'{"Curious":{"type":"transient","score":"100"}}',
    b'{"Curious":{"type":"transient","score":NaN}}',
    b'{"Curious":{"type":"core","score":true}}',
])
def test_invalid_traits_preserved_and_no_mutator_called(native,bad):
    native.traits.write_bytes(bad)
    mutator = Mock()
    error = native.ns['StateStoreUnavailable']
    for operation in (native.manager.load_traits,
                      lambda:native.manager.save_traits({'Own':{'type':'core','score':80}}),
                      lambda:native.manager.update_traits(mutator)):
        with pytest.raises(error):
            operation()
        assert native.traits.read_bytes()==bad
    mutator.assert_not_called()


@pytest.mark.parametrize('bad',[
    b'{broken',b'[]',b'null',b'\xff',b'{"history":"lost"}',
    b'{"history":[],"step":NaN}',b'{"history":[],"active":"true"}',
])
def test_invalid_project_cannot_be_replaced_by_merge(native,bad):
    native.project.write_bytes(bad)
    error = native.ns['StateStoreUnavailable']
    for operation in (native.manager.load_project,
                      lambda:native.manager.save_project(title='Replacement'),
                      lambda:native.manager.update_project(log_entry='Replacement')):
        with pytest.raises(error):
            operation()
        assert native.project.read_bytes()==bad


@pytest.mark.parametrize('tail',[b'\x00'*80,b'{"half":'])
def test_salvage_observation_retains_original_and_refuses_updates(native,tail):
    prior={'title':'Preserved','step':72,'history':[{'role':'assistant','content':'Actual prior work'}],
           'active':True,'unknown_field':{'kept':True}}
    raw=json.dumps(prior).encode()+tail
    native.project.write_bytes(raw)
    assert native.manager.load_project()==prior
    assert native.project.read_bytes()==raw
    for operation in (lambda:native.manager.save_project(step=73),
                      lambda:native.manager.update_project(log_entry='new')):
        with pytest.raises(native.ns['StateStoreUnavailable']):
            operation()
        assert native.project.read_bytes()==raw


def test_unreadable_existing_files_refuse_writes(native):
    prior={'title':'Own history','history':['Kept'],'step':3,'active':True}
    native.project.write_text(json.dumps(prior))
    traits=native.traits.read_bytes()
    project=native.project.read_bytes()
    def denied(path,*args,**kwargs):
        if str(path) in (str(native.project),str(native.traits)):
            raise PermissionError('fixture denial')
        return builtins.open(path,*args,**kwargs)
    native.ns['open']=denied
    for operation in (native.manager.load_traits, native.manager.load_project,
                      lambda:native.manager.save_traits({}),
                      lambda:native.manager.save_project(title='new')):
        with pytest.raises(native.ns['StateStoreUnavailable']): operation()
    assert native.traits.read_bytes()==traits
    assert native.project.read_bytes()==project


def test_missing_books_and_legacy_unknown_fields_keep_native_contract(native):
    assert native.manager.load_traits()['Loyal']['type']=='core'
    assert native.manager.load_project()['history']==[]
    assert not native.project.exists()
    native.manager.save_project(title='Own project',history=['kept'],origin='directive',extra={'own':1})
    native.manager.save_project(step=2)
    native.manager.update_project(log_entry='second')
    result=native.manager.load_project()
    assert result['history']==['kept','second']
    assert result['extra']=={'own':1} and result['origin']=='directive'
    native.manager.update_traits(lambda traits:traits.update({'Own':{'type':'transient','score':60,'extra':'kept'}}))
    assert native.manager.load_traits()['Own']['extra']=='kept'


def test_bad_outgoing_update_does_not_replace_valid_book(native):
    native.manager.save_project(history=['owned'])
    prior=native.project.read_bytes()
    with pytest.raises(native.ns['StateStoreUnavailable']): native.manager.save_project(history='bad')
    assert native.project.read_bytes()==prior
    prior=native.traits.read_bytes()
    with pytest.raises(native.ns['StateStoreUnavailable']):
        native.manager.update_traits(lambda traits:traits['Loyal'].update(score=float('inf')))
    assert native.traits.read_bytes()==prior


def test_constructor_cannot_reseed_existing_bad_traits(native):
    raw=b'{invalid existing matrix'
    native.traits.write_bytes(raw)
    with pytest.raises(native.ns['StateStoreUnavailable']):
        native.ns['StateManager'](native.manager.cfg)
    assert native.traits.read_bytes()==raw


@pytest.mark.parametrize('case',[
    'WriterFsyncs.test_atomic_write_json_fsyncs_before_replace',
    'WriterFsyncs.test_atomic_write_roundtrip',
    'ProjectSalvage.test_nul_tail_is_salvaged_not_wiped',
    'ProjectSalvage.test_trailing_garbage_is_salvaged',
    'ProjectSalvage.test_unrecoverable_is_unavailable_not_an_empty_project',
    'ProjectSalvage.test_clean_file_loads_normally',
])
def test_existing_resilience_cases_with_isolated_native_module(native,case):
    path=Path(__file__).with_name('test_state_resilience.py')
    tree=ast.parse(path.read_text(encoding='utf-8-sig'))
    tree.body=[node for node in tree.body if not (isinstance(node,ast.Import)
                and any(alias.name=='state' for alias in node.names))]
    ns={'__file__':str(path),'__name__':'isolated_resilience_fixture',
        'state_mod':SimpleNamespace(**native.ns)}
    exec(compile(tree,str(path),'exec'),ns)
    classname,method=case.split('.')
    result=unittest.TestResult()
    ns[classname](method).run(result)
    assert not result.failures and not result.errors,(result.failures,result.errors)
