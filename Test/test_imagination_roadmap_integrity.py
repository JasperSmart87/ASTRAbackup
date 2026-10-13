"""Imagined estimates never become measured trials; plan failures preserve bytes."""
import builtins
import copy
import json
import random
from types import SimpleNamespace
import pytest
from counterfactual import CounterfactualDreamer, CounterfactualConfig
from efficacy import EfficacyPolicy, EfficacyConfig, Situation, INTERVENTIONS
from dream_roadmap import RoadmapMixin

SIT=Situation(False,'steady','low','nominal')

def policy(tmp_path):
    return EfficacyPolicy(EfficacyConfig(state_path=str(tmp_path/'policy.json')),rng=random.Random(1))

def test_repeated_imagination_preserves_measured_policy_bytes_parameters_and_rng(tmp_path):
    p=policy(tmp_path)
    p.update(SIT,'PUSH_FORWARD',.0)
    before=copy.deepcopy(p.arms); original=(tmp_path/'policy.json').read_bytes(); rng=p.rng.getstate()
    dreamer=CounterfactualDreamer(lambda *a,**k:'{"success":1.0,"outcome":"imagined only"}',p)
    for _ in range(200):
        assert dreamer.imagine_from({'title':'fixture','step':0},[])  # same steady context
    assert p.arms==before and p.rng.getstate()==rng
    assert (tmp_path/'policy.json').read_bytes()==original
    rows=p.imagined_report(SIT)
    assert len(rows)<=len(INTERVENTIONS)
    assert all(r['kind']=='imagined' and r['executed'] is False and r['measured_evidence_weight']==0 for r in rows.values())
    assert all(r['planning_estimate']==.625 for r in rows.values())
    assert p.report(SIT)['PUSH_FORWARD']==pytest.approx(1/3,abs=.0001)

def test_imagination_does_not_create_measured_context_or_state_file(tmp_path):
    p=policy(tmp_path)
    dreamer=CounterfactualDreamer(lambda *a,**k:'{"success":.8}',p)
    # JSON decimal syntax must be real; parsing failure carries no estimate.
    assert dreamer.imagine_from({},[])==[]
    dreamer.query_lm=lambda *a,**k:'{"success":0.8}'
    assert len(dreamer.imagine_from({},[]))==2
    assert p.arms=={} and p._pending=={}
    assert not list(tmp_path.iterdir())
    copied=p.posterior_pairs(SIT); copied['EXPLORE'][0]=999
    assert p.posterior_pairs(SIT)['EXPLORE']==[1.,1.]
    copied=p.imagined_report(SIT); first=next(iter(copied)); copied[first]['reward']=999
    assert p.imagined_report(SIT)[first]['reward']==.8

@pytest.mark.parametrize('value', [float('nan'),float('inf'),-1.,1.1,True,'0.8'])
def test_invalid_imagined_values_refuse_without_credit(tmp_path,value):
    p=policy(tmp_path)
    with pytest.raises(ValueError):p.note_imagined(SIT,'EXPLORE',value)
    with pytest.raises(ValueError):p.note_imagined(SIT,'EXPLORE',.5,weight=value)
    assert p.arms=={} and p.imagined_report(SIT)=={}
    assert not list(tmp_path.iterdir())

def test_planning_cache_is_bounded_and_latest_not_accumulated(tmp_path):
    p=policy(tmp_path)
    for n in range(100):
        sit=Situation(False,'steady','low','fixture'+str(n))
        p.note_imagined(sit,'EXPLORE',.8)
        p.note_imagined(sit,'EXPLORE',.2)
    assert len(p._imagined)==64
    assert p.imagined_report(sit)['EXPLORE']['reward']==.2
    assert p.arms=={}

def test_measured_update_after_rehearsal_still_uses_native_schema_and_choices(tmp_path):
    p=policy(tmp_path)
    p.note_imagined(SIT,'EXPLORE',1.)
    p.update(SIT,'EXPLORE',0.)
    stored=json.loads((tmp_path/'policy.json').read_text('utf-8'))
    assert stored[SIT.key()]['EXPLORE']==[1.,2.]
    assert p.best_known(SIT)[0]!='EXPLORE'
    assert p._pending=={}
    assert not any('imagined' in key for key in stored)

@pytest.mark.parametrize('raw',['{"success":NaN}','{"success":true}','{"success":"1"}','{"outcome":"no score"}'])
def test_non_numeric_simulation_is_not_an_estimate(tmp_path,raw):
    p=policy(tmp_path)
    assert CounterfactualDreamer(lambda *a,**k:raw,p).imagine_from({},[])==[]
    assert p.imagined_report(SIT)=={} and p.arms=={}

def test_legacy_provider_without_separate_surface_never_receives_fake_update():
    calls=[]
    old=SimpleNamespace(update=lambda *a,**k:calls.append((a,k)))
    assert CounterfactualDreamer(lambda *a,**k:'{"success":1}',old).imagine_from({},[])==[]
    assert calls==[]

def roadmap_owner(tmp_path, reply):
    owner=RoadmapMixin()
    owner.brain=SimpleNamespace(artificer=SimpleNamespace(workspace=str(tmp_path)),query_lm=reply)
    return owner

@pytest.mark.parametrize('title',['Existing project: goal',''])
@pytest.mark.parametrize('mode',['ioerror','invalid_utf8'])
def test_unavailable_existing_roadmap_is_never_replaced(tmp_path,monkeypatch,title,mode):
    folder=tmp_path/'paper';folder.mkdir();path=folder/'roadmap.txt'
    payload=b'old plan\xff' if mode=='invalid_utf8' else b'[ ] Step 1: preserve my old plan\n'
    path.write_bytes(payload)
    original=builtins.open
    def unavailable(filename,mode_='r',*a,**k):
        if str(filename)==str(path) and 'r' in mode_ and mode=='ioerror':raise OSError('fixture read failure')
        return original(filename,mode_,*a,**k)
    monkeypatch.setattr(builtins,'open',unavailable)
    owner=roadmap_owner(tmp_path,lambda *a,**k:pytest.fail('No model on unavailable plan'))
    owner._initialize_roadmap(title)
    assert path.read_bytes()==payload

def test_new_roadmap_and_same_title_preserve_native_behavior(tmp_path):
    calls=[]
    owner=roadmap_owner(tmp_path,lambda *a,**k:calls.append(a) or '[ ] Step 1: run a real experiment')
    owner._initialize_roadmap('Fixture project: bounded goal')
    path=tmp_path/'paper/roadmap.txt';original=path.read_bytes()
    assert b'run a real experiment' in original and len(calls)==1
    owner._initialize_roadmap('Fixture project: cosmetic new goal')
    assert path.read_bytes()==original and len(calls)==1


def test_invalid_legacy_plan_is_not_migrated_or_replaced(tmp_path):
    path=tmp_path/'roadmap.txt';payload=b'old legacy plan\xff';path.write_bytes(payload)
    owner=roadmap_owner(tmp_path,lambda *a,**k:pytest.fail('No model on unavailable legacy plan'))
    owner._initialize_roadmap('New title: new goal')
    assert path.read_bytes()==payload
    assert not (tmp_path/'paper').exists()
