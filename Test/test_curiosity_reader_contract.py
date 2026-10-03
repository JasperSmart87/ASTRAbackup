import ast
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from astra_tools import body


def test_documented_example_runs_on_missing_and_real_samples(monkeypatch):
    rows=[{'ts':1,'want':'left alone','heartInstant':70,'breathHz':0.2},
          {'ts':2,'want':None,'heartInstant':None},
          {'ts':3,'want':'company','heartInstant':80,'breathHz':0.3}]
    monkeypatch.setattr(body,'rows',lambda:rows)
    code=body.computation_help().split('\n',1)[1].split('Neither series()')[0]
    namespace={};exec(code,namespace)
    assert namespace['stats']['hits']==1
    assert namespace['stats']['missing']==1
    assert namespace['selected_values']==[70.0]
    assert namespace['x']==[70.0,80.0]


def test_people_evidence_is_loaded_before_first_answer(monkeypatch):
    import contrast
    monkeypatch.setattr(contrast,'for_question',lambda question:'Codex = agent; Jasper = person')
    source=Path('dream.py').read_text(encoding='utf-8')
    tree=ast.parse(source)
    owner=next(n for n in ast.walk(tree) if isinstance(n,ast.FunctionDef)
               and any(isinstance(c,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='_own_before_answer' for t in c.targets) for c in n.body))
    start=next(i for i,n in enumerate(owner.body) if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='_own_before_answer' for t in n.targets))
    stop=next(i for i,n in enumerate(owner.body) if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='a_prompt' for t in n.targets))
    scope={'question':'Does Codex appear after Jasper leaves?','_life_for_answer':'','log':Mock()}
    exec(compile(ast.Module(body=owner.body[start:stop],type_ignores=[]),'dream.py','exec'),scope)
    assert 'Codex = agent' in scope['_life_for_answer']
    assert 'missing body channels do not' in scope['_life_for_answer']


def test_repair_receives_reader_contract():
    from dream import Subconscious
    query=Mock(return_value='SKIP')
    stub=SimpleNamespace(brain=SimpleNamespace(query_lm=query),
        _curio_fix_tries=lambda:1,_unfence=Subconscious._unfence)
    error='ERROR: EXPERIMENT failed\nTypeError: tuple indices must be integers or slices, not dict'
    result=Subconscious._curio_fix_once(stub,'example',"print(body.series('heartInstant')[body.says('want')])",error)
    assert result==error
    assert 'BODY READER CONTRACT' in query.call_args.args[0]
    assert 'Never index series() with says()' in query.call_args.args[0]
