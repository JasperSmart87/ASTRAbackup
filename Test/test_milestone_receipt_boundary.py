"""Exercise the actual architect milestone block with isolated organs."""
import ast
from pathlib import Path
import sys
import types
from unittest.mock import Mock

import pytest

ROOT = Path(__file__).resolve().parent.parent


def actual_milestone_block():
    tree = ast.parse((ROOT/'dream.py').read_text(encoding='utf-8-sig'))
    function = next(node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)
                    and node.name == '_advance_project')
    assign = next(node for node in function.body if isinstance(node, ast.Assign)
                  and any(isinstance(target, ast.Name) and target.id == 'milestone_outcome' for target in node.targets))
    position = function.body.index(assign)
    gate = function.body[position+1]
    assert isinstance(gate, ast.If)
    return compile(ast.Module(body=[assign, gate], type_ignores=[]), str(ROOT/'dream.py'), 'exec')


@pytest.fixture
def outcomes(monkeypatch):
    module = types.ModuleType('_actual_milestone_outcome')
    monkeypatch.setitem(sys.modules, module.__name__, module)
    monkeypatch.setitem(sys.modules, 'command_model', types.SimpleNamespace(
        canonicalize_verb=lambda command: command.split(':', 1)[0].strip().upper()))
    exec(compile((ROOT/'outcome.py').read_text(encoding='utf-8-sig'), str(ROOT/'outcome.py'), 'exec'), module.__dict__)
    return module


@pytest.mark.parametrize(('command', 'result', 'advance'), [
    ('WRITE: fixture.txt', 'UNSUCCESSFUL write', False),
    ('RUN: fixture.py', 'The output mentions SUCCESS: but has no receipt', False),
    ('WRITE: fixture.txt', 'SUCCESS: Wrote fixture.txt.', True),
    ('RUN: fixture.py', '=== RUN fixture.py → SUCCESS (rc=0, 0.1s) ===\n42', True),
    ('RUN: fixture.py', 'SUCCESS: first\n[CHAIN HALTED on failure]', False),
    ('RUN: fixture.py', 'answer = 42', False),
    ('RESEARCH: fixture', 'BLOCKED: was not requested', False),
    ('RESEARCH: fixture', 'NO RELEVANT DATA', False),
    ('SEARCH: fixture', '[Source]: literature observation; truth remains unsettled', True),
])
def test_actual_milestone_admission_uses_completed_receipts(outcomes, command, result, advance):
    vessel = types.SimpleNamespace(add_memory=Mock(return_value='memory-id'), reinforce_by=Mock())
    owner = types.SimpleNamespace(brain=types.SimpleNamespace(vessel=vessel), _update_roadmap_on_milestone=Mock())
    scope = {'classify_outcome': outcomes.classify_outcome, 'command': command, 'action_log': result,
        'action_failed': False, 'is_stuck': False, 'new_step': 3, 'project': {'step': 3}, 'self': owner, 'log': Mock()}
    exec(actual_milestone_block(), scope)
    assert scope['new_step'] == (4 if advance else 3)
    assert vessel.add_memory.call_count == int(advance)
    assert owner._update_roadmap_on_milestone.call_count == int(advance)
    if command.startswith('SEARCH:') and advance:
        assert scope['milestone_outcome'].label == 'LITERATURE_FOUND'


@pytest.mark.parametrize(('failed', 'stuck'), [(True, False), (False, True)])
def test_actual_existing_failure_and_loop_guards_are_preserved(outcomes, failed, stuck):
    vessel = types.SimpleNamespace(add_memory=Mock(), reinforce_by=Mock())
    owner = types.SimpleNamespace(brain=types.SimpleNamespace(vessel=vessel), _update_roadmap_on_milestone=Mock())
    scope = {'classify_outcome': outcomes.classify_outcome, 'command': 'WRITE: fixture.txt',
        'action_log': 'SUCCESS: wrote fixture.txt', 'action_failed': failed, 'is_stuck': stuck,
        'new_step': 3, 'project': {'step': 3}, 'self': owner, 'log': Mock()}
    exec(actual_milestone_block(), scope)
    assert scope['new_step'] == 3
    vessel.add_memory.assert_not_called()
