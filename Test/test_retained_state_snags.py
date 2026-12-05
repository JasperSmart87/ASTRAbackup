"""Temporary books and stub predictors only; no native state, model or training."""
import copy
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import retained_state as rs
import reflexes
import reasoner
import qualia
import interlocutor_trust as trust
import proprioception as proprio
import brush_predictor as brush
import threshold_audit as audit
import organs


BAD_BOOKS = ('{', '[]', '{"x": []}', '{"places": []}', '{"history": 1}')


def cfg(path):
    return SimpleNamespace(project=SimpleNamespace(reasoner_memory_path=str(path)),
                           temp=SimpleNamespace(reasoner=0.1))


def trust_row():
    return {'alpha':1.0,'beta':1.0,'vouched':False,'hits':[],'last_seen':1000.0}


def place(visits=8, occasions=4):
    return {'visits':visits,'occasions':occasions,'first':1.0,'last':999.0,'words':{},'name':None}


@pytest.mark.parametrize('payload',BAD_BOOKS)
def test_phrasebook_never_replaces_invalid_existing_bytes(tmp_path,monkeypatch,payload):
    p=tmp_path/'book.json'; p.write_text(payload)
    monkeypatch.setattr(reflexes,'PATH',str(p))
    assert not reflexes.revise('goodbye','See you later.')
    assert p.read_text()==payload


def test_phrase_placeholder_survives_the_actual_saved_length(tmp_path,monkeypatch):
    p=tmp_path/'book.json'; monkeypatch.setattr(reflexes,'PATH',str(p))
    assert not reflexes.revise('heard_sound','x'*201+'{kind}')
    assert not p.exists()
    assert reflexes.revise('heard_sound','That was {kind}.')
    assert reflexes.get('heard_sound',kind='laughter')=='That was laughter.'
    assert json.loads(p.read_text())['heard_sound']['seed']=='I heard {kind}.'


@pytest.mark.parametrize('payload',('{','{}','[1]','[{"step":1}]','{"history":1}'))
def test_reasoner_refuses_corrupt_memory_without_model_call(tmp_path,payload):
    p=tmp_path/'trajectory.json'; p.write_text(payload)
    model=Mock(); r=reasoner.BackgroundReasoner(model,cfg(p))
    assert 'could not be retained' in r.get_meta_directive('fixture',1,[],'')
    model.query.assert_not_called(); assert p.read_text()==payload


def test_reasoner_write_failure_preserves_last_valid_cache(tmp_path,monkeypatch):
    p=tmp_path/'trajectory.json'
    rows=[{'ts':1,'date':'fixture','project':'p','step':1,'history':'real fixture'}]
    p.write_text(json.dumps(rows)); r=reasoner.BackgroundReasoner(Mock(),cfg(p))
    monkeypatch.setattr(rs,'replace_with_retry',Mock(side_effect=OSError('refused')))
    assert 'could not be retained' in r.get_meta_directive('p',2,[],'')
    assert r.memory==rows and json.loads(p.read_text())==rows


def test_reasoner_empty_trajectory_is_valid_and_none_response_is_safe(tmp_path):
    p=tmp_path/'trajectory.json';p.write_text('[]');model=Mock();model.query.return_value=None
    r=reasoner.BackgroundReasoner(model,cfg(p))
    assert 'Keep iterating' in r.get_meta_directive('fixture',1,[],'')
    assert len(json.loads(p.read_text()))==1


@pytest.mark.parametrize('payload',BAD_BOOKS)
def test_qualia_corrupt_books_do_not_name_or_overwrite(tmp_path,monkeypatch,payload):
    p=tmp_path/'qualia.json';p.write_text(payload)
    monkeypatch.setattr(qualia,'STATE_PATH',str(p));monkeypatch.setattr(qualia,'region',lambda _: 'r')
    monkeypatch.setattr(qualia,'_last_note',[0]);monkeypatch.setattr(qualia.time,'time',lambda:1000)
    assert not qualia.name_it('r','fixture')
    assert qualia.note({}) is None
    assert qualia._last_note[0]==0 and p.read_text()==payload


def test_qualia_name_requires_earned_current_place_and_durable_save(tmp_path,monkeypatch):
    p=tmp_path/'qualia.json';monkeypatch.setattr(qualia,'STATE_PATH',str(p))
    p.write_text(json.dumps({'places':{'r':place(1,1)}}));assert not qualia.name_it('r','fixture')
    p.write_text(json.dumps({'places':{'r':place()}}))
    old=p.read_bytes()
    with monkeypatch.context() as m:
        m.setattr(rs,'replace_with_retry',Mock(side_effect=OSError('refused')))
        assert not qualia.name_it('r','fixture')
    assert p.read_bytes()==old
    assert qualia.name_it('r','fixture')
    assert not qualia.name_it('r','overwritten')
    assert json.loads(p.read_text())['places']['r']['name']=='fixture'


@pytest.mark.parametrize('payload',BAD_BOOKS)
def test_trust_existing_unreadable_book_refuses_mutation(tmp_path,payload):
    p=tmp_path/'trust.json';p.write_text(payload);t=trust.InterlocutorTrust(str(p))
    with pytest.raises(rs.StateReadError):t.touch('fixture')
    assert p.read_text()==payload


@pytest.mark.parametrize('weight',(True,False,0,-1,float('nan'),float('inf'),10**1000))
def test_trust_measurement_rejects_invalid_weight(tmp_path,weight):
    p=tmp_path/'trust.json';t=trust.InterlocutorTrust(str(p))
    with pytest.raises(ValueError):t.observe_outcome('fixture',True,weight)
    assert not p.exists()


def test_trust_failed_write_restores_cache_and_snapshot_is_independent(tmp_path,monkeypatch):
    p=tmp_path/'trust.json';entry=trust_row();entry['hits']=[{'ts':1,'type':'fixture'}]
    p.write_text(json.dumps({'fixture':entry}));t=trust.InterlocutorTrust(str(p));old=p.read_bytes()
    t.snapshot('fixture')['hits'][0]['type']='invented'
    assert t._state['fixture']['hits'][0]['type']=='fixture'
    monkeypatch.setattr(rs,'replace_with_retry',Mock(side_effect=OSError('refused')))
    with pytest.raises(OSError):t.vouch('fixture')
    assert t._state=={'fixture':entry} and p.read_bytes()==old


def test_trust_two_instances_do_not_lose_updates(tmp_path):
    p=tmp_path/'trust.json';a=trust.InterlocutorTrust(str(p));b=trust.InterlocutorTrust(str(p))
    with ThreadPoolExecutor(max_workers=2) as workers:
        list(workers.map(lambda n:(a if n%2 else b).observe_outcome('fixture',True),range(12)))
    assert json.loads(p.read_text())['fixture']['alpha']==13


def skeleton():
    return {'present':True,'ts':999,'posture':{'name':'standing'},'history':[],'fatigue':{'arm':0.5}}


@pytest.mark.parametrize('payload',('{','[]','{"present":true,"history":1}',
    '{"present":true,"fatigue":[]}','{"present":true,"history":[1]}'))
def test_skeleton_invalid_book_is_never_replaced(tmp_path,monkeypatch,payload):
    p=tmp_path/'skeleton.json';p.write_text(payload);monkeypatch.setattr(proprio,'STATE_PATH',p)
    result=proprio.record({'proprioception':{'present':True,'effort':0.2}})
    assert result['persisted'] is False and p.read_text()==payload


def test_skeleton_failed_write_returns_previous_state_and_missing_is_not_easing(tmp_path,monkeypatch):
    p=tmp_path/'skeleton.json';p.write_text(json.dumps(skeleton()));old=p.read_bytes()
    monkeypatch.setattr(proprio,'STATE_PATH',p);monkeypatch.setattr(proprio.time,'time',lambda:1000)
    monkeypatch.setitem(sys.modules,'body_telemetry',SimpleNamespace(publisher_id=lambda _:''))
    monkeypatch.setattr(rs,'replace_with_retry',Mock(side_effect=OSError('refused')))
    result=proprio.record({'proprioception':{'present':True,'effort':0.2,'fatigue':{'arm':None}}})
    assert result['persisted'] is False and result['posture']['name']=='standing'
    assert p.read_bytes()==old
    assert proprio._fatigue_events({'arm':0.5},{'arm':None})==[]
    assert proprio._fatigue_events({}, {'arm':0.5})==[]


@pytest.mark.parametrize('bad',(True,'0.3',float('nan'),float('inf'),10**1000))
def test_skeleton_rejects_invalid_measurement_and_explicit_stale_report(tmp_path,monkeypatch,bad):
    p=tmp_path/'skeleton.json';p.write_text(json.dumps(skeleton()));old=p.read_bytes()
    monkeypatch.setattr(proprio,'STATE_PATH',p);monkeypatch.setattr(proprio.time,'time',lambda:1000)
    monkeypatch.setitem(sys.modules,'body_telemetry',SimpleNamespace(publisher_id=lambda _:''))
    assert proprio.record({'proprioception':{'present':True,'effort':bad}})['persisted'] is False
    assert p.read_bytes()==old
    assert proprio.report({**skeleton(),'ts':1})==''


def observation():return {'mean_rgb':[0.5]*3,'std_rgb':[0.1]*3,'coverage':0.4}
def action():return {'shape':'wash','colour_rgb':[0.1]*3,'alpha':0.2}


@pytest.mark.parametrize('bad',([0.2], [float('nan')]*3, [True]*3))
def test_brush_bad_vectors_do_not_become_small_error(bad):
    with pytest.raises(ValueError):brush.mae(observation(),{**observation(),'mean_rgb':bad})
    assert brush.target_distance(observation(),{'mean_rgb':bad}) is None


def stub_brush(tmp_path,monkeypatch,artifact=None,on_fit=None):
    p=tmp_path/'predictor.joblib';log=tmp_path/'tuples.jsonl'
    monkeypatch.setattr(brush,'_DIR',str(tmp_path));monkeypatch.setattr(brush,'_MODEL',str(p))
    monkeypatch.setattr(brush,'_LOCK',str(tmp_path/'model.lock'));monkeypatch.setattr(brush,'_LOG',str(log))
    fits=[]
    class FakeModel:
        def partial_fit(self,x,y):
            fits.append((x,y))
            if on_fit:on_fit(p,log)
        def predict(self,x):return [[float('nan')]*7]
    def load(path):
        if not Path(path).exists():raise FileNotFoundError(path)
        if isinstance(artifact,Exception):raise artifact
        return copy.deepcopy(artifact)
    def dump(value,path):Path(path).write_bytes(b'fixture model written')
    monkeypatch.setitem(sys.modules,'joblib',SimpleNamespace(load=load,dump=dump))
    monkeypatch.setattr(brush,'_new_model',FakeModel)
    return p,log,fits,FakeModel


@pytest.mark.parametrize('artifact',(ValueError('unreadable'),[],{'feature_version':999},
    {'schema_version':1,'feature_version':1,'model_version':1,'n_samples':True}))
def test_brush_update_never_refits_over_unreadable_existing_model(tmp_path,monkeypatch,artifact):
    p,log,fits,_=stub_brush(tmp_path,monkeypatch,artifact);p.write_bytes(b'old model fixture')
    ok,info=brush.update(observation(),action(),observation(),0)
    assert not ok and info['reason'] and not fits and p.read_bytes()==b'old model fixture'


def test_brush_nonfinite_prediction_is_unknown(tmp_path,monkeypatch):
    p,log,fits,Model=stub_brush(tmp_path,monkeypatch)
    art=brush._blank();art.update(model=Model(),n_samples=12)
    assert brush.predict(art,observation(),action(),0) is None


def test_brush_unreadable_display_does_not_claim_zero_learning(tmp_path,monkeypatch):
    p,log,fits,_=stub_brush(tmp_path,monkeypatch,ValueError('unreadable'));p.write_bytes(b'old fixture')
    assert 'measurements unavailable' in brush.feedback_line()
    assert not fits


def test_brush_failed_save_preserves_model_and_cleans_temporary(tmp_path,monkeypatch):
    p,log,fits,_=stub_brush(tmp_path,monkeypatch,brush._blank());p.write_bytes(b'old fixture')
    monkeypatch.setattr(brush,'replace_with_retry',Mock(side_effect=OSError('refused')))
    ok,info=brush.update(observation(),action(),observation(),0)
    assert not ok and p.read_bytes()==b'old fixture'
    assert not list(tmp_path.glob('*.joblib.tmp'))


def tuple_row(i):return {'before':observation(),'observed':observation(),'action':action(),
                        'meta':{'timestamp':i+1,'n_washes_before':i,'valid_observation':True}}


def test_brush_bad_log_line_does_not_erase_other_rows(tmp_path,monkeypatch):
    p,log,fits,_=stub_brush(tmp_path,monkeypatch)
    log.write_text(json.dumps(tuple_row(0))+'\n{\n'+json.dumps(tuple_row(1))+'\n')
    assert len(brush.wash_rows())==2


def test_brush_replay_refuses_a_log_missing_retained_model_observations(tmp_path,monkeypatch):
    class RetainedFixtureModel:pass
    artifact=brush._blank();artifact.update(model=RetainedFixtureModel(),n_samples=13)
    p,log,fits,_=stub_brush(tmp_path,monkeypatch,artifact);p.write_bytes(b'old retained fixture')
    log.write_text(''.join(json.dumps(tuple_row(i))+'\n' for i in range(12)))
    ok,info=brush.consolidate(epochs=1)
    assert not ok and 'refusing evidence loss' in info['reason'] and not fits
    assert p.read_bytes()==b'old retained fixture'


@pytest.mark.parametrize('change',('model','log'))
def test_brush_replay_cannot_overwrite_a_concurrent_update(tmp_path,monkeypatch,change):
    changed=[]
    def on_fit(p,log):
        if not changed:
            changed.append(True)
            if change=='model':p.write_bytes(b'new online fixture model')
            else:log.write_text(log.read_text()+json.dumps(tuple_row(13))+'\n')
    p,log,fits,_=stub_brush(tmp_path,monkeypatch,brush._blank(),on_fit)
    p.write_bytes(b'old fixture model')
    log.write_text(''.join(json.dumps(tuple_row(i))+'\n' for i in range(12)))
    ok,info=brush.consolidate(epochs=1)
    assert not ok and 'changed during replay' in info['reason']
    assert fits
    assert p.read_bytes()==(b'new online fixture model' if change=='model' else b'old fixture model')


@pytest.mark.parametrize('payload',('{','[]','{"history":1}','{"proposed":[]}',
    '{"history":[1]}','{"proposed":{"x":true}}'))
def test_threshold_invalid_book_blocks_record_and_proposal(tmp_path,monkeypatch,payload):
    p=tmp_path/'audit.json';p.write_text(payload);(tmp_path/'tools').mkdir()
    monkeypatch.setattr(audit,'STATE_PATH',str(p));monkeypatch.setattr(audit,'BASE',str(tmp_path))
    findings=[{'name':'fixture','verdict':'TOO STRICT','current':0.5}]
    assert not audit.record(findings) and audit.propose(findings)==0
    assert p.read_text()==payload and not (tmp_path/'tools/whitelist_requests.txt').exists()


def test_threshold_record_preserves_cooldowns_and_extra_state(tmp_path,monkeypatch):
    p=tmp_path/'audit.json';p.write_text(json.dumps({'proposed':{'x':1},'future':{'retained':True}}))
    monkeypatch.setattr(audit,'STATE_PATH',str(p));assert audit.record([{'name':'fixture','verdict':'holds'}])
    out=json.loads(p.read_text());assert out['proposed']=={'x':1} and out['future']=={'retained':True}


def test_threshold_finite_samples_and_same_sample_label(monkeypatch):
    monkeypatch.setattr(audit,'MIN_SAMPLES',2)
    r=audit.separation('fixture',0.5,[0.9,0.8,True,float('nan')],[0.1,0.2,'0.3',float('inf')])
    assert r['n_same']==2 and r['n_diff']==2 and r['excluded_same']==2
    assert 'no held-out' in r['evaluation_basis']
    assert audit.separation('fixture',float('nan'),[1,1],[0,0])['verdict']=='could not measure'


def test_threshold_used_name_cache_refreshes_same_size_same_mtime(tmp_path,monkeypatch):
    p=tmp_path/'fixture.py';p.write_text('old_name()\n');stamp=p.stat().st_mtime_ns
    monkeypatch.setattr(audit,'BASE',str(tmp_path));monkeypatch.setattr(audit,'_SOURCE_CACHE',{'sig':None,'used':None,'trees':None})
    assert 'old_name' in audit._used_names()
    p.write_text('new_name()\n');os.utime(p,ns=(stamp,stamp))
    assert 'new_name' in audit._used_names() and 'old_name' not in audit._used_names()


def test_thermal_sparse_durations_do_not_become_a_duty_cycle(monkeypatch):
    rows=[{'event':'thermal_night','ts':100+i,'seconds':600,'to_c':float('nan')} for i in range(3)]
    monkeypatch.setitem(sys.modules,'sleep_ledger',SimpleNamespace(read_tail=lambda *a:rows))
    monkeypatch.setitem(sys.modules,'config',SimpleNamespace(CONFIG=SimpleNamespace(dream=SimpleNamespace(thermal_wake_c=60))))
    r=audit.check_thermal_night_reachable()
    assert r['missing_temperatures']==3 and 'rest_duty' not in r
    assert 'RESTING TOO MUCH' not in r['verdict']


def test_unsettled_answers_are_not_graded_failures(monkeypatch):
    rows=[{'answer':'cannot tell; sample claim','verdict':'unchecked'} for _ in range(40)]
    monkeypatch.setitem(sys.modules,'body_curiosity',SimpleNamespace(load=lambda:rows))
    monkeypatch.setitem(sys.modules,'body_jurist',SimpleNamespace(abstains=lambda _:False))
    r=audit.check_interoceptive_awareness()
    assert r['set_aside_unsettled']==40 and r['hedged_n']==0
    assert r['verdict']=='NOT ENOUGH GRADEABLE ANSWERS'


def test_organs_inventory_tracks_nested_tools_vessel_and_same_size_edits(tmp_path,monkeypatch):
    (tmp_path/'tools/nested').mkdir(parents=True);(tmp_path/'static/js').mkdir(parents=True)
    root=tmp_path/'root.py';tool=tmp_path/'tools/nested/thing.py';js=tmp_path/'static/js/body.mjs'
    root.write_text('"""I keep old."""\n');tool.write_text('"""I keep tool."""\n');js.write_text('/** body -- I keep old. */\n')
    cache=tmp_path/'inventory.json';monkeypatch.setattr(organs,'_ROOT',str(tmp_path))
    monkeypatch.setenv('ASTRA_ORGANS_PATH',str(cache))
    first=organs.catalogue();assert 'tools/nested/thing' in first and 'body' in first
    sig=organs._signature();stamp=js.stat().st_mtime_ns
    js.write_text('/** body -- I keep new. */\n');os.utime(js,ns=(stamp,stamp))
    assert organs._signature()!=sig
    assert 'new' in organs.catalogue()['body']
    assert 'does not prove runtime reachability' in organs.describe()


def test_organs_unavailable_source_preserves_last_cache(tmp_path,monkeypatch):
    (tmp_path/'module.py').write_text('"""I keep something."""')
    cache=tmp_path/'cache.json';monkeypatch.setattr(organs,'_ROOT',str(tmp_path));monkeypatch.setenv('ASTRA_ORGANS_PATH',str(cache))
    before=organs.catalogue();raw=cache.read_bytes()
    monkeypatch.setattr(organs,'_source_paths',Mock(side_effect=OSError('source refused')))
    assert organs.catalogue()==before and cache.read_bytes()==raw


def test_organs_unreadable_nested_directory_cannot_replace_complete_cache(tmp_path,monkeypatch):
    (tmp_path/'module.py').write_text('"""I keep something."""');(tmp_path/'tools').mkdir()
    cache=tmp_path/'cache.json';monkeypatch.setattr(organs,'_ROOT',str(tmp_path));monkeypatch.setenv('ASTRA_ORGANS_PATH',str(cache))
    before=organs.catalogue();raw=cache.read_bytes()
    def walk(path, *, onerror):
        onerror(PermissionError('fixture directory refused'))
    monkeypatch.setattr(organs.os,'walk',walk)
    assert organs.catalogue()==before and cache.read_bytes()==raw
