"""Exercise the actual boot wrapper and steering class without booting Astra."""
import ast
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace as NS
from unittest.mock import Mock

import pytest

ROOT = Path(__file__).resolve().parents[1]


def actual_definition(filename, name, namespace):
    tree = ast.parse((ROOT / filename).read_text(encoding='utf-8-sig'))
    node = next(n for n in tree.body if isinstance(n, (ast.ClassDef, ast.FunctionDef)) and n.name == name)
    future = ast.ImportFrom(module='__future__', names=[ast.alias(name='annotations')], level=0)
    exec(compile(ast.fix_missing_locations(ast.Module(body=[future, node], type_ignores=[])),
                 str(ROOT / filename), 'exec'), namespace)
    return namespace[name]


@pytest.fixture
def caller(monkeypatch):
    namespace = {'log': NS(info=Mock(), debug=Mock()), '_load_steering_enabled': lambda: True,
                 '__file__': str(ROOT / 'activate.py')}
    engine = actual_definition('steering_engine.py', 'SteeringEngine', namespace)
    module = ModuleType('steering_engine')
    module.SteeringEngine = engine
    monkeypatch.setitem(sys.modules, 'steering_engine', module)
    wrap = actual_definition('activate.py', '_wrap_steering', namespace)
    return engine, wrap


@pytest.mark.parametrize('reuse', [False, True])
def test_boot_connection_tracks_live_arbiter_without_replacing_engine(caller, reuse):
    engine, wrap = caller
    old_engine = engine() if reuse else None
    current = NS(mode='repair')
    core = NS(bridge=NS(steering_engine=old_engine), arbiter=NS(current=lambda: current))
    wrap(core)
    connected = core.bridge.steering_engine
    assert connected.current_mode() == 'repair'
    current.mode = 'verify'
    assert connected.current_mode() == 'verify'
    current.mode = None
    assert connected.current_mode() == 'default'
    if reuse:
        assert connected is old_engine
    assert connected._repeng is None and connected._repeng_attempted is False


def test_arbiter_exception_falls_back_without_model_load(caller):
    engine, wrap = caller
    original = engine()
    def fail():
        raise RuntimeError('synthetic unavailable arbiter')
    wrap(NS(bridge=NS(steering_engine=original), arbiter=NS(current=fail)))
    assert original.current_mode() == 'default'
    assert original._repeng is None and original._repeng_attempted is False
