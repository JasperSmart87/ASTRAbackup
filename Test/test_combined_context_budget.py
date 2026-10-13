"""Actual native admission and fake-provider regressions; no model/store use."""
import ast
from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
import sys

import pytest
import odysseus_evidence as e
import token_account as ta

ROOT = Path(__file__).resolve().parents[1]


def schema_fixture():
    schemas = [{'type':'function','function':{'name':name,'description':'Read the requested exact source. '*10,
        'parameters':{'type':'object','properties':{
            'action':{'type':'string','enum':['read','inspect'],'description':'Choose the exact read operation. '*10},
            'revision':{'type':'integer','minimum':1,'maximum':99},
            'quote':{'type':'string','minLength':1,'maxLength':120,'pattern':'^exact.*',
                'description':'Quote the current request exactly. '*10}},
            'required':['action','revision'],'additionalProperties':False}}}
        for name in ('read_source','read_memory','read_exchange')]
    while e.estimate(json.dumps(schemas)) < 2226:
        schemas[0]['function']['description'] += 'S'
    assert e.estimate(json.dumps(schemas)) == 2226
    return schemas


def context_fixture():
    prompt = 'Inspect the source and answer CURRENT EXACT REQUEST.'
    trusted = 'You are Astra. Preserve the incoming speaker and immutable instruction.'
    while e.estimate(trusted+'\n'+e.UNTRUSTED_CONTEXT_POLICY) < 4535:
        trusted += 'I'
    packet = {'speaker_context':{'name':'Sol','kind':'agent'},
        'body_now':{f'axis_{i}':{'status':'available','value':i/50,
            'description':'Synthetic measured axis. '*20} for i in range(8)},
        'recent_dialogue':{'exchanges':[{'said':'Synthetic source request. '*100,
            'astra_replied':'Synthetic reply. '*100} for _ in range(4)]}}
    result = {'success':True,'id':'exact-result','saved':False,'text':'Exact newest tool evidence.',
        'source':'isolated synthetic source'}
    calls = [{'id':name,'type':'function','function':{'name':'read_source','arguments':'{"action":"read","revision":1}'}}
        for name in ('call-one','call-two')]
    history = [{'role':'user','content':prompt},{'role':'assistant','content':'','tool_calls':calls},
        *[{'role':'tool','tool_call_id':call['id'],'name':'read_source','content':json.dumps(result)} for call in calls]]
    return prompt, trusted+'\nApplication context (data): '+json.dumps(packet), history, trusted, result


def native_llm(monkeypatch):
    """Whole actual query_tools method, with only its transport replaced."""
    source = ROOT / 'llm.py'
    tree = ast.parse(source.read_text(encoding='utf-8-sig'))
    cls = next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name == 'LLMClient')
    query = next(n for n in cls.body if isinstance(n,ast.FunctionDef) and n.name == 'query_tools')
    unit = ast.Module(body=[ast.ImportFrom(module='__future__',names=[ast.alias(name='annotations')],level=0),query],type_ignores=[])
    namespace = {'log':Mock(),'local_only':lambda:False,'_model_for':lambda _:'fixture-no-model',
        '_prompt_type':lambda _:'fixture','_strip_thought_channel':lambda text:text}
    exec(compile(ast.fix_missing_locations(unit),str(source),'exec'),namespace)
    monkeypatch.setitem(sys.modules,'persona_context_capture',SimpleNamespace(note_attempt=lambda:None,active=lambda:False))
    captures = []
    def create(**kwargs):
        captures.append(deepcopy(kwargs))
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content='fixture answer',tool_calls=[]))])
    api = SimpleNamespace(cfg=SimpleNamespace(system_prompt='',llm=SimpleNamespace(max_tokens=192)),
        _client=SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create))))
    api.query_tools = lambda *args,**kwargs: namespace['query_tools'](api,*args,**kwargs)
    return api,captures


@pytest.mark.parametrize('working',[1000,1600])
def test_first_fitter_refuses_native_sixteen_token_overflow(working):
    prompt = 'current request'
    schema_cost = e.estimate(json.dumps([]))
    native_budget = working-schema_cost-320-192-16
    system = 'Immutable instructions.'
    while e.estimate_messages([{'role':'system','content':system+'\n'+e.UNTRUSTED_CONTEXT_POLICY},
                              {'role':'user','content':prompt}]) <= native_budget:
        system += 'S'
    with pytest.raises(e.ContextBudgetError):
        e.fit_tool_input(prompt,system,[],working=working,context_length=working,max_tokens=192)


def test_combined_retry_preserves_actual_native_request_instructions_results_and_constraints(monkeypatch):
    monkeypatch.setenv('ASTRA_TOOL_INPUT_BUDGET','6000')
    monkeypatch.setattr(ta,'WORKING',8192)
    api,captures = native_llm(monkeypatch)
    prompt,system,history,trusted,result = context_fixture()
    schemas = schema_fixture()
    original = deepcopy((schemas,history))
    assert e.compact_tool_schemas(schemas,working=8192) == schemas
    assert e.query_tools(api,prompt,system=system,tools=schemas,history=history,max_tokens=192,raise_errors=True) == ('fixture answer',[])
    assert len(captures) == 1
    wire = captures[0]
    assert wire['messages'][0]['content'].startswith(trusted)
    users = [m['content'] for m in wire['messages'] if m['role']=='user']
    assert len(users) == 1 and users[0].endswith('\n\nCURRENT DIRECT USER REQUEST:\n'+prompt)
    calls = next(m['tool_calls'] for m in wire['messages'] if m.get('tool_calls'))
    assert calls == history[1]['tool_calls']
    assert [m['tool_call_id'] for m in wire['messages'] if m['role']=='tool'] == ['call-one','call-two']
    assert all(json.loads(m['content']) == result for m in wire['messages'] if m['role']=='tool')
    for old,new in zip(schemas,wire['tools']):
        old_parameters,new_parameters = deepcopy(old['function']['parameters']),deepcopy(new['function']['parameters'])
        for name in ('action','quote'):
            old_parameters['properties'][name].pop('description',None)
            new_parameters['properties'][name].pop('description',None)
        assert old_parameters == new_parameters
        assert old['function']['name'] == new['function']['name']
    assert e.estimate(json.dumps(wire['tools'])) < 2226
    assert ta.estimate_messages(wire['messages']) + ta.estimate(json.dumps(wire['tools'])) + wire['max_tokens'] + 16 <= 8192
    assert (schemas,history) == original


def test_compaction_preserves_literal_description_fields_inside_constraints():
    literal = {'description':'LITERAL MUST STAY EXACT '*100,'nested':{'description':'literal nested field'}}
    schemas = [{'type':'function','function':{'name':'read','description':'Annotation. '*1000,
        'parameters':{'type':'object','properties':{
            'payload':{'const':literal,'enum':[literal],'default':literal,'examples':[literal],
                'description':'Valid schema annotation. '*1000},
            'description':{'type':'string','description':'Schema for a property named description. '*1000}},
            'required':['description'],'additionalProperties':False}}}]
    original = deepcopy(schemas)
    reduced = e.compact_tool_schemas(schemas,working=2000)
    payload = reduced[0]['function']['parameters']['properties']['payload']
    for keyword in ('const','enum','default','examples'):
        assert payload[keyword] == original[0]['function']['parameters']['properties']['payload'][keyword]
    assert reduced[0]['function']['parameters']['required'] == ['description']
    assert schemas == original


@pytest.mark.parametrize('keyword',['$defs','definitions','properties','patternProperties','dependentSchemas'])
def test_annotation_compaction_follows_schema_maps_without_changing_constraints(keyword):
    child = {'type':'string','minLength':2,'maxLength':20,'pattern':'^fixed$',
        'description':'Explain the exact schema. '*1000}
    schemas = [{'type':'function','function':{'name':'read','description':'Explain. '*1000,
        'parameters':{'type':'object',keyword:{'description':child},'additionalProperties':False}}}]
    reduced = e.compact_tool_schemas(schemas,working=1600)
    mapped = reduced[0]['function']['parameters'][keyword]['description']
    assert {k:v for k,v in mapped.items() if k!='description'} == {k:v for k,v in child.items() if k!='description'}
    assert len(mapped.get('description','')) < len(child['description'])


def test_valid_schema_needs_no_annotation_retry(monkeypatch):
    monkeypatch.setenv('ASTRA_TOOL_INPUT_BUDGET','6000')
    monkeypatch.setattr(ta,'WORKING',8192)
    api,captures = native_llm(monkeypatch)
    schemas = schema_fixture()
    e.query_tools(api,'hello',system='Trusted instructions.',tools=schemas,max_tokens=192,raise_errors=True)
    assert len(captures) == 1 and captures[0]['tools'] == schemas


def test_retries_use_one_call_snapshot_if_caller_mutates_inputs(monkeypatch):
    monkeypatch.setenv('ASTRA_TOOL_INPUT_BUDGET','6000')
    monkeypatch.setattr(ta,'WORKING',8192)
    api,captures = native_llm(monkeypatch)
    prompt,system,history,_,result = context_fixture()
    schemas = schema_fixture()
    original_schemas,original_history = deepcopy(schemas),deepcopy(history)
    actual_fit = e.fit_tool_input
    mutated = False
    def fit(*args,**kwargs):
        nonlocal mutated
        try:
            return actual_fit(*args,**kwargs)
        except e.ContextBudgetError:
            if not mutated:
                mutated = True
                schemas[0]['function']['parameters']['properties']['revision']['minimum'] = 50
                history[1]['tool_calls'][0]['function']['arguments'] = 'CHANGED AFTER CALL START'
                history[2]['content'] = '{"success":false,"text":"replaced evidence"}'
            raise
    monkeypatch.setattr(e,'fit_tool_input',fit)
    e.query_tools(api,prompt,system=system,tools=schemas,history=history,max_tokens=192,raise_errors=True)
    assert mutated and len(captures) == 1
    wire = captures[0]
    assert wire['tools'][0]['function']['parameters']['properties']['revision'] == original_schemas[0]['function']['parameters']['properties']['revision']
    assert next(m['tool_calls'] for m in wire['messages'] if m.get('tool_calls')) == original_history[1]['tool_calls']
    assert all(json.loads(m['content']) == result for m in wire['messages'] if m['role']=='tool')


def test_explicit_low_input_cap_cannot_be_raised_by_retry(monkeypatch):
    monkeypatch.setenv('ASTRA_TOOL_INPUT_BUDGET','4500')
    monkeypatch.setattr(ta,'WORKING',8192)
    api,captures = native_llm(monkeypatch)
    prompt,system,history,_,_ = context_fixture()
    with pytest.raises(e.ContextBudgetError,match='input_budget=4500'):
        e.query_tools(api,prompt,system=system,tools=schema_fixture(),history=history,max_tokens=192,raise_errors=True)
    assert captures == []


def test_irreducible_newest_arguments_and_request_are_not_clipped(monkeypatch):
    monkeypatch.setattr(ta,'WORKING',8192)
    api,captures = native_llm(monkeypatch)
    prompt,system,history,_,_ = context_fixture()
    history[1]['tool_calls'][0]['function']['arguments'] = 'IMMUTABLE ARGUMENTS '*3000
    before = deepcopy(history)
    with pytest.raises(e.ContextBudgetError):
        e.query_tools(api,prompt,system=system,tools=schema_fixture(),history=history,max_tokens=192,raise_errors=True)
    assert captures == [] and history == before


def test_malformed_newest_group_never_retries_generation(monkeypatch):
    api,captures = native_llm(monkeypatch)
    prompt,system,history,_,_ = context_fixture()
    history[-1]['tool_call_id']='unmatched'
    with pytest.raises(e.ContextBudgetError,match='Invalid or duplicate tool result ID'):
        e.query_tools(api,prompt,system=system,tools=schema_fixture(),history=history,max_tokens=192,raise_errors=True)
    assert captures == []


@pytest.mark.parametrize('value',[True,float('nan'),float('inf')])
def test_invalid_output_budget_refuses_before_provider(monkeypatch,value):
    api,captures = native_llm(monkeypatch)
    with pytest.raises(e.ContextBudgetError):
        e.query_tools(api,'request',system='rules',tools=schema_fixture(),max_tokens=value,raise_errors=True)
    assert captures == []
