import ast
import sys
from pathlib import Path
from types import SimpleNamespace


def test_hot_plateau_and_elapsed_limit_do_not_resume_work(monkeypatch):
    tree=ast.parse((Path(__file__).parents[1]/'dream.py').read_text(encoding='utf-8'))
    method=next(n for n in ast.walk(tree) if isinstance(n,ast.FunctionDef) and n.name=='_thermal_night')
    loop=next(n for n in ast.walk(method) if isinstance(n,ast.While))
    clock=[1000.0]
    readings=iter([(95,'test'),(94,'test'),(74,'test')])
    calls=[]
    def read():
        calls.append(1)
        return next(readings)
    monkeypatch.setitem(sys.modules,'thermal',SimpleNamespace(read_core_temp=read))
    monkeypatch.setitem(sys.modules,'app',SimpleNamespace(_shutting_down=False,last_human_time=0))
    scope={'sys':sys,'time':SimpleNamespace(time=lambda:clock[0],sleep=lambda s:clock.__setitem__(0,clock[0]+s)),
           'k':{'tick_s':20,'plateau_s':1,'plateau_c':5,'max_s':1},'started':0,
           '_wake_c':75,'_human_at':0,'best_c':96,'best_at':0,
           'log':SimpleNamespace(info=lambda *a:None,debug=lambda *a:None)}
    exec(compile(ast.Module(body=[loop],type_ignores=[]),'thermal loop','exec'),scope)
    assert len(calls)==3 and scope['why']=='cool'
