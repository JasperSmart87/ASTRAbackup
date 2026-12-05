"""The shared test fixture isolates body-owned state without loading organs."""
import ast
import builtins
from pathlib import Path
import types


def test_actual_state_fixture_redirects_and_restores_all_three_body_books(tmp_path):
    source=Path(__file__).resolve().parent.parent/'conftest.py'
    node=next(node for node in ast.parse(source.read_text(encoding='utf-8-sig')).body
              if isinstance(node,ast.FunctionDef) and node.name=='_isolate_her_state')
    node.decorator_list=[]
    modules={
        'qualia':types.SimpleNamespace(STATE_PATH='original/qualia.json'),
        'proprioception':types.SimpleNamespace(STATE_PATH=Path('original/proprioception.json')),
        'body_continuity':types.SimpleNamespace(STATE_PATH=Path('original/body_carry.json'))}
    original={key:module.STATE_PATH for key,module in modules.items()}
    fake_importlib=types.SimpleNamespace(import_module=lambda name:modules.get(name,types.SimpleNamespace()))
    native_import=builtins.__import__
    def imports(name,*args,**kwargs):
        return fake_importlib if name=='importlib' else native_import(name,*args,**kwargs)
    scope={'__builtins__':{**vars(builtins),'__import__':imports}}
    exec(compile(ast.Module(body=[node],type_ignores=[]),str(source),'exec'),scope)
    number=[0]
    def mktemp(_):
        number[0]+=1
        path=tmp_path/str(number[0])
        path.mkdir()
        return path
    fixture=scope['_isolate_her_state'](types.SimpleNamespace(mktemp=mktemp))
    next(fixture)
    for key,module in modules.items():
        assert type(module.STATE_PATH) is type(original[key])
        assert Path(module.STATE_PATH).parent.parent==tmp_path
        assert not Path(module.STATE_PATH).exists()
    try: next(fixture)
    except StopIteration: pass
    assert {key:module.STATE_PATH for key,module in modules.items()}==original
