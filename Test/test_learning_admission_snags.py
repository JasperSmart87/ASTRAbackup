"""Source/run/policy admission checks on isolated data; never run an experiment."""
import ast
import copy
import functools
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import sys
import threading
import time
import types
from typing import Any, Dict, Optional
from unittest.mock import Mock

import pytest
import corpus
import experience_pairs
from experiment_receipts import ExecutionReport, build_execution_receipt

ROOT=Path(__file__).resolve().parent.parent


def receipt():
    source=b'print("hrv_mean=17")\n'
    return build_execution_receipt(source_path='fixture.py',source_bytes=source,
        source_after_sha256=hashlib.sha256(source).hexdigest(),argv=['python','fixture.py'],
        cwd='fixture',returncode=0,stdout='hrv_mean=17',stderr='STDOUT:\nhrv_mean=99',
        started_at=1,completed_at=2)


def harvest(tmp_path,**changes):
    command='EXPERIMENT: fixture | print("hrv_mean=17")'
    args=dict(context='fixture command policy',final_command=command,outcome='SUCCESS: executed',
        advantage=.25,verdict='execution_succeeded',path=str(tmp_path/'corpus.jsonl'),
        execution_receipt=receipt(),receipt_command_sha256=corpus.command_digest(command))
    args.update(changes)
    return corpus.harvest_arc(**args)


@pytest.fixture(autouse=True)
def enable(monkeypatch):
    monkeypatch.setenv('ASTRA_CORPUS_HARVEST','1')
    monkeypatch.setenv('ASTRA_CORPUS_ADV_MIN','.15')
    monkeypatch.setenv('ASTRA_CORPUS_VERB_GATE','1')


def test_experiment_candidate_retains_its_receipt_without_claim_certification(tmp_path):
    assert harvest(tmp_path)
    got=json.loads((tmp_path/'corpus.jsonl').read_text())
    assert got['verdict']=='execution_succeeded' and got['claim_status']=='unverified'
    assert got['candidate_kind']=='execution_policy'
    proof=got['provenance']
    assert proof['verification']=='execution_receipt' and proof['measurements']=={'hrv_mean':17}
    assert proof['run_id']==proof['receipt']['run_id']
    assert proof['source_sha256']==proof['receipt']['source']['sha256']
    assert proof['receipt_sha256']==proof['receipt']['receipt_sha256']
    assert proof['receipt']['stderr']=='STDOUT:\nhrv_mean=99'


@pytest.mark.parametrize('changes',[{'execution_receipt':None},
    {'receipt_command_sha256':'0'*64}, {'final_command':'EXPERIMENT: different | print(99)'},
    {'execution_receipt':{'schema':'legacy_unverified'}}])
def test_missing_or_wrong_command_receipt_cannot_admit_an_experiment(tmp_path,changes):
    assert harvest(tmp_path,**changes) is None
    assert not (tmp_path/'corpus.jsonl').exists()


def test_receipt_tampering_cannot_admit_a_candidate(tmp_path):
    proof=receipt(); proof['stdout']='hrv_mean=99'
    assert harvest(tmp_path,execution_receipt=proof) is None
    assert not (tmp_path/'corpus.jsonl').exists()


def extract_functions(path,names,scope):
    tree=ast.parse((ROOT/path).read_text(encoding='utf-8-sig'))
    nodes=[node for node in tree.body if isinstance(node,ast.FunctionDef) and node.name in names]
    assert len(nodes)==len(names)
    exec(compile(ast.Module(body=nodes,type_ignores=[]),str(ROOT/path),'exec'),scope)


def bridge_methods():
    tree=ast.parse((ROOT/'omega_bridge.py').read_text(encoding='utf-8-sig'))
    owner=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=='OmegaBridge')
    nodes=[n for n in owner.body if isinstance(n,ast.FunctionDef) and n.name in {'activate','_harvest_corpus_arc','_repair_resolved_after','_inject_repair_snapshot'}]
    cls=ast.ClassDef(name='FixtureBridge',bases=[],keywords=[],body=nodes,decorator_list=[])
    scope=dict(functools=functools,copy=copy,log=Mock(),List=list,re=re)
    exec(compile(ast.fix_missing_locations(ast.Module(body=[cls],type_ignores=[])),'fixture bridge','exec'),scope)
    return scope['FixtureBridge']


def test_native_bridge_captures_actual_substituted_command_receipt_and_clears_stale_data(tmp_path,monkeypatch):
    cls=bridge_methods(); bridge=cls()
    command='EXPERIMENT: actual | print("hrv_mean=17")'
    proof=receipt()
    bridge.sub=types.SimpleNamespace(_dream_batch=lambda:None,
        _execute_architect_command=Mock(return_value=ExecutionReport('SUCCESS: executed',proof,command)))
    bridge._lock=threading.RLock(); bridge._activated=False; bridge.loom_period=1; bridge.cf_period=1
    bridge._enforce_then_execute=lambda executor,proposed:executor(command)
    bridge.activate()
    bridge.sub._execute_architect_command('RESEARCH: replaced')
    assert bridge._last_arc_command==command
    assert bridge._last_arc_receipt_command_sha256==corpus.command_digest(command)
    assert bridge._last_arc_receipt==proof and bridge._last_arc_receipt is not proof
    bridge.omega=types.SimpleNamespace(_last_advantage=.25,_last_reward=.8)
    bridge._last_arc_context='fixture native execution'
    monkeypatch.setenv('ASTRA_CORPUS_PATH',str(tmp_path/'corpus.jsonl'))
    bridge._harvest_corpus_arc(types.SimpleNamespace(situation='fixture'),'',types.SimpleNamespace(load_project=lambda:{}))
    assert corpus.count_records(str(tmp_path/'corpus.jsonl'))==1
    assert bridge._last_arc_receipt is None and bridge._last_arc_receipt_command_sha256==''
    bridge.sub._execute_architect_command('RESEARCH: replaced')
    bridge._original_exec.return_value=ExecutionReport('SUCCESS: stale',proof,'EXPERIMENT: other | print(99)')
    bridge.sub._execute_architect_command('RESEARCH: replaced')
    assert bridge._last_arc_receipt is None
    bridge._original_exec.return_value='SUCCESS: legacy only'
    bridge.sub._execute_architect_command('RESEARCH: replaced')
    assert bridge._last_arc_receipt is None and bridge._last_arc_receipt_command_sha256==''


def test_bridge_repair_requires_command_proof_after_exact_history_anchor():
    bridge=bridge_methods()()
    failure='Step 1 [REPAIR TARGET]: fixture.py failed'
    history=[failure,'Step 2 [READ]: fixture.py -> SUCCESS. Contents: SUCCESS: EXPERIMENT']
    bridge.sub=types.SimpleNamespace(_action_history=[])
    assert not bridge._repair_resolved_after(history[1:],'fixture.py',history=history,failure_index=0)
    command='EXPERIMENT: fixture | print("hrv_mean=17")'
    record={'command':command,'execution_receipt':receipt(),
            'execution_command_sha256':corpus.command_digest(command),
            'history_anchor_sha256':hashlib.sha256(failure.encode()).hexdigest()}
    bridge.sub._action_history=[record]
    assert bridge._repair_resolved_after(history[1:],'fixture.py',history=history,failure_index=0)
    assert not bridge._repair_resolved_after([], 'other.py',history=history,failure_index=0)
    assert not bridge._repair_resolved_after([], 'fixture.py',history=['new project'],failure_index=0)
    assert not bridge._repair_resolved_after(["Step 3 [EXPERIMENT]: x -> SUCCESS: EXPERIMENT stdout EXPERIMENT DOWNGRADED: 'fixture'"], 'fixture.py')
    assert not bridge._repair_resolved_after(["Step 3 [DOWNGRADE_EXPERIMENT]: x -> EXPERIMENT DOWNGRADED: 'other' failed"], 'fixture.py')
    assert bridge._repair_resolved_after(["Step 3 [DOWNGRADE_EXPERIMENT]: x -> EXPERIMENT DOWNGRADED: 'fixture' failed"], 'fixture.py')
    assert bridge._repair_resolved_after(["Step 3 [EXPERIMENT]: fixture -> EXPERIMENT DOWNGRADED: 'fixture' failed"], 'fixture.py')


def test_bridge_snapshot_retirement_requires_fresh_target_bound_native_result():
    bridge=bridge_methods()();bridge._active_repair_target=lambda *a,**k:None
    history=["Step 1 [REPAIR TARGET]: exp_fixture.py failed"]
    state=types.SimpleNamespace(load_project=lambda:{'title':'fixture','step':1,'history':history},save_project=Mock())
    bridge._last_arc_command='EXPERIMENT: fixture@C1 | print(1)'
    bridge._last_arc_result="SUCCESS: EXPERIMENT stdout EXPERIMENT DOWNGRADED: 'fixture' failed"
    bridge._inject_repair_snapshot(state,bridge._last_arc_result)
    state.save_project.assert_not_called()
    bridge._last_arc_result="EXPERIMENT DOWNGRADED: 'other' failed"
    bridge._inject_repair_snapshot(state,bridge._last_arc_result)
    state.save_project.assert_not_called()
    bridge._last_arc_result="EXPERIMENT DOWNGRADED: 'fixture' failed"
    bridge._inject_repair_snapshot(state,bridge._last_arc_result)
    state.save_project.assert_called_once_with('fixture',1,[],True)


@pytest.mark.parametrize(('timestamp','start','end'),[(True,1,2),(float('inf'),float('inf'),float('inf')),
    (1,False,2),(1,0,float('nan')),(1,2,1),(10**1000,0,2)])
def test_activity_receipt_timestamps_are_finite_typed_and_ordered(monkeypatch,timestamp,start,end):
    event={'action':'created','at':timestamp}
    monkeypatch.setattr(experience_pairs,'_event',lambda *_:event)
    call={'arguments':{'action':'create_activity'},'tool_arguments':{'title':'Fixture','purpose':'Test'},
          'success':True,'result':{'revision':1,'title':'Fixture','purpose':'Test'}}
    assert experience_pairs._verified_mutation(None,{'at':start,'updated_at':end},call,None) is None


def curiosity_scope():
    questions=[{'id':'q1','status':'answered','verdict':'grounded',
        'answer':'I measured hrv=17. I cannot infer that warmth causes calm.'}]
    scope=dict(Optional=Optional,Dict=Dict,Any=Any,hashlib=hashlib,re=re,time=time,
        load=lambda:copy.deepcopy(questions),save=lambda rows:questions.__setitem__(slice(None),rows))
    extract_functions('body_curiosity.py',{'retention_candidate','keep'},scope)
    return questions,scope


def test_retention_requires_same_current_grounded_answer_and_complete_sentence():
    questions,scope=curiosity_scope(); answer=questions[0]['answer']
    proof=scope['retention_candidate']('q1','I measured hrv=17',answer)
    assert proof and proof['answer_sha256']==hashlib.sha256(answer.encode()).hexdigest()
    for fact in ['hrv=17','warmth causes calm','I measured hrv=99','I infer warmth causes calm']:
        assert scope['retention_candidate']('q1',fact,answer) is None
    assert scope['retention_candidate']('q1','I measured hrv=17','changed answer') is None
    assert scope['keep']('q1','my body: I measured hrv=17',retention_provenance=proof)['kept_verification']=='grounded_answer_excerpt'
    questions[0]['verdict']='unsupported'
    assert scope['keep']('q1','I measured hrv=17') is None


def test_forged_retention_provenance_cannot_relabel_a_new_inference():
    questions,scope=curiosity_scope()
    proof=scope['retention_candidate']('q1','I measured hrv=17',questions[0]['answer'])
    proof['candidate_text']='warmth causes calm'
    got=scope['keep']('q1','warmth causes calm',retention_provenance=proof)
    assert got['kept_verification']=='unverified_choice' and 'retention_provenance' not in got


def test_retention_cannot_drop_cross_line_qualifiers():
    questions,scope=curiosity_scope()
    answer='I cannot conclude\nmy warmth causes calm.'
    questions[0]['answer']=answer
    assert scope['retention_candidate']('q1','my warmth causes calm',answer) is None


def test_fresh_curiosity_rewrite_never_reaches_memory_but_a_source_sentence_does(monkeypatch):
    questions,scope=curiosity_scope()
    body=types.SimpleNamespace(**{k:scope[k] for k in ['retention_candidate','keep']})
    spec=importlib.util.spec_from_file_location('fixture_noted_parser',ROOT/'noted.py')
    noted=importlib.util.module_from_spec(spec); spec.loader.exec_module(noted)
    noted.keep=Mock(return_value='fixture retained sentence')
    monkeypatch.setitem(sys.modules,'body_curiosity',body); monkeypatch.setitem(sys.modules,'noted',noted)
    tree=ast.parse((ROOT/'dream.py').read_text(encoding='utf-8-sig'))
    node=next(n for c in tree.body if isinstance(c,ast.ClassDef) for n in c.body
              if isinstance(n,ast.FunctionDef) and n.name=='_curio_keep_once')
    caller_scope={'log':Mock()}
    exec(compile(ast.Module(body=[node],type_ignores=[]),'fixture dream caller','exec'),caller_scope)
    owner=types.SimpleNamespace(_curio_keep_on=lambda:True,_is_offline=lambda _:False,
        _assistant_leak=lambda _:False,brain=types.SimpleNamespace(query_lm=Mock(return_value='my body: I measured hrv=99')))
    call=caller_scope['_curio_keep_once']
    assert call(owner,'q1','fixture question',questions[0]['answer'],'grounded')==''
    noted.keep.assert_not_called()
    owner.brain.query_lm.return_value='my body: I measured hrv=17'
    assert call(owner,'q1','fixture question',questions[0]['answer'],'grounded')=='I kept: fixture retained sentence'
    noted.keep.assert_called_once()
