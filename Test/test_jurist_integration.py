import ast
import copy
import json
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
from vessel import Vessel
from jurist import apply_trial, Jurist
import jurist_evidence as evidence
import daily_tools, memory_agent, url_tools

class Collection:
    def __init__(self, status='CORE', kind='FACT'):
        self.row={'id':'saved','document':'A test factual claim.', 'metadata':{'status':status,'sacred':True,'type':kind,'version':1,'source':'Original'}}
    def get(self, ids=None, **kwargs):
        if ids and ids!=['saved']:return {'ids':[],'documents':[],'metadatas':[]}
        return {'ids':['saved'],'documents':[self.row['document']],'metadatas':[copy.deepcopy(self.row['metadata'])]}
    def update(self, ids, metadatas):self.row['metadata']=copy.deepcopy(metadatas[0])


def vessel(status='CORE',kind='FACT'):
    v=object.__new__(Vessel);v.collection=Collection(status,kind);v._lock=threading.RLock()
    v._working_records=[copy.deepcopy(v.collection.row)]
    return v


def test_core_correction_retains_original_and_audit_and_updates_cache():
    v=vessel();j=Mock();j.adjudicate.return_value=('FALSE','Source contradicts claim.')
    assert apply_trial(j,v,'saved','A test factual claim.','evidence')[0]=='FALSE'
    row=v.collection.row
    assert row['document']=='A test factual claim.'
    assert row['metadata']['sacred'] and row['metadata']['continuity_protected']
    assert row['metadata']['status']=='FALSE' and row['metadata']['source']=='Original'
    assert json.loads(row['metadata']['jurist_history'])[0]['previous_status']=='CORE'
    assert v._working_records[0]['metadata']['status']=='FALSE'
    assert v.update_metadata('saved','NOT TRUE','Malformed verdict')
    assert row['metadata']['status']=='INCONCLUSIVE'


def extract(file,name,namespace):
    tree=ast.parse(Path(file).read_text(encoding='utf-8'))
    node=next(n for n in ast.walk(tree) if isinstance(n,ast.FunctionDef) and n.name==name)
    node.decorator_list=[]
    exec(compile(ast.Module(body=[node],type_ignores=[]),file,'exec'),namespace)
    return namespace[name]


def test_dream_reflection_records_occurrence_without_verifying_claim():
    v=vessel('INCONCLUSIVE','INTERNAL_REFLECTION')
    v.get_by_status=lambda status:v.collection.get()
    brain=SimpleNamespace(vessel=v,jurist=Mock(),artificer=Mock())
    # Behavioural (Stage E0): drive the real method on a bare Subconscious so the
    # check survives the method being split into helpers; no source text read.
    import dream
    sub=object.__new__(dream.Subconscious);sub.brain=brain
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(dream,'log',Mock())
        result=dream.Subconscious._dream_batch(sub)
    assert 'without verifying' in result
    assert v.collection.row['metadata']['status']=='RECORDED'
    assert v.collection.row['metadata']['claim_truth']=='UNVERIFIED'
    brain.jurist.adjudicate.assert_not_called()


def test_conflict_worker_persists_returned_verdict():
    v=vessel('TRUE');j=Mock();j.adjudicate.return_value=('FALSE','Fetched contradiction')
    class ImmediateThread:
        def __init__(self,target,**kwargs):self.target=target
        def start(self):self.target()
    run=extract('brain.py','_handle_conflict',{'threading':SimpleNamespace(Thread=ImmediateThread),'log':Mock()})
    brain=SimpleNamespace(vessel=v,jurist=j,artificer=Mock())
    result=run(brain,'This is wrong.','[ASTRA] [memory_id: saved] A test factual claim.')
    assert 'review' in result and v.collection.row['metadata']['status']=='FALSE'
    assert len(json.loads(v.collection.row['metadata']['jurist_history']))==1


def test_local_record_requires_quote_and_is_not_three_witnesses():
    quote='The sampled measurement was 0.4 at the recorded time.'
    pack=evidence.record_pack('The reading was 0.4',quote,'test-record')
    model=Mock();model.query.side_effect=['Argument','Counterargument','VERDICT: TRUE\nHISTORY: Measurement recorded.\nSOURCE: E1\nQUOTE: '+quote]
    verdict,history=Jurist(model).adjudicate('The reading was 0.4',pack)
    assert verdict=='TRUE' and 'record:test-record' in history
    assert all('not independent corroboration' in call.kwargs['system'] for call in model.query.call_args_list)


def test_url_read_is_selected_returns_provenance_and_never_calls_it_verified(monkeypatch):
    monkeypatch.setattr(evidence,'fetch_page',lambda url,timeout:{'status':'read','final_url':url,'text':'page text '*900,'retrieved_at':'test'})
    assert 'read_url' in memory_agent.requested_tool_names('Read https://example.org/article')
    result=daily_tools.execute('read_url',{'url':'https://example.org/article'})
    assert result['next_offset']==6000 and len(result['text_sha256'])==64
    assert 'not a screenshot or verified truth' in result['meaning']


def test_unreadable_url_and_wrong_memory_target_cannot_claim_success(monkeypatch):
    monkeypatch.setattr(evidence,'fetch_page',lambda *a,**k:{'status':'fetch_failed','error':'unavailable'})
    with pytest.raises(ValueError,match='not read'):daily_tools.execute('read_url',{'url':'https://example.org'})
    v=vessel();brain=SimpleNamespace(vessel=v,jurist=Mock())
    with pytest.raises(ValueError,match='exact claim'):
        url_tools.verify_claim('A different claim.',['https://example.org'],brain,memory_id='saved')
    assert v.collection.row['metadata']['status']=='CORE'
    brain.jurist.adjudicate.assert_not_called()


def test_image_inspection_uses_downloaded_bytes_and_keeps_provenance(monkeypatch):
    import io
    from PIL import Image
    image=io.BytesIO();Image.new('RGB',(32,32),'red').save(image,format='PNG')
    monkeypatch.setattr(url_tools,'image_bytes',lambda url:{'bytes':image.getvalue(),'final_url':url})
    brain=SimpleNamespace(llm=Mock());brain.llm.vision.return_value='A red square.'
    result=daily_tools.execute('inspect_url_image',{'url':'https://example.org/image.png','question':'What is visible?'},brain=brain)
    assert result['description']=='A red square.' and len(result['image_sha256'])==64
    brain.llm.vision.assert_called_once()


def test_startup_repairs_legacy_reflection_truth_without_losing_record(monkeypatch):
    import memory_catalog
    capture=Mock();monkeypatch.setattr(memory_catalog,'capture',capture)
    v=vessel('TRUE','INTERNAL_REFLECTION');v.max_working_capacity=10
    v.collection.row['metadata']['summary']='Subjective internal reflection.'
    v._hydrate_working_memory()
    meta=v.collection.row['metadata']
    assert meta['status']=='RECORDED' and meta['claim_truth']=='UNVERIFIED'
    assert meta['reflection_prior_status']=='TRUE'
    assert v._working_records[0]['metadata']['status']=='RECORDED'
    assert v.working_memory==['A test factual claim.']
    capture.assert_called_once()


def test_url_verdict_persists_to_exact_memory_and_catalog(monkeypatch):
    import memory_catalog
    capture=Mock();monkeypatch.setattr(memory_catalog,'capture',capture)
    pack=evidence.record_pack('A test factual claim.','This source supplies recorded evidence for the test claim.','test')
    monkeypatch.setattr(evidence,'build_pack',lambda *args:pack)
    v=vessel();j=Mock();j.adjudicate.return_value=('FALSE','Contradicted by the source.')
    result=url_tools.verify_claim('A test factual claim.',['https://example.org'],SimpleNamespace(vessel=v,jurist=j),'saved')
    assert result['saved_memory_updated'] and result['verdict']=='FALSE'
    assert v.collection.row['metadata']['status']=='FALSE'
    assert capture.call_args.args[2]['status']=='FALSE'
