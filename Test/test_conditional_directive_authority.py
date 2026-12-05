"""Current producer/consumer methods, isolated without native organ imports."""
from pathlib import Path
from types import SimpleNamespace
import ast
import re
import sys
import types
import unittest

import pytest

ROOT = Path(__file__).resolve().parents[1]


def methods():
    brain_tree = ast.parse((ROOT / 'brain.py').read_text(encoding='utf-8-sig'))
    brain = next(node for node in brain_tree.body
                 if isinstance(node, ast.ClassDef) and node.name == 'Brain')
    selected = []
    for node in brain.body:
        if isinstance(node, ast.Assign) and any(
                isinstance(target, ast.Name) and target.id.startswith(('_DIRECTIVE_', '_PROJECT_DIRECTIVE_'))
                for target in node.targets):
            selected.append(node)
        elif isinstance(node, ast.FunctionDef) and node.name == '_maybe_record_user_directive':
            selected.append(node)
    stub = ast.ClassDef(name='Brain', bases=[], keywords=[], body=selected, decorator_list=[])
    namespace = {'re': re, 'log': SimpleNamespace(info=lambda *args: None, debug=lambda *args: None)}
    exec(compile(ast.fix_missing_locations(ast.Module(body=[stub], type_ignores=[])),
                 str(ROOT / 'brain.py'), 'exec'), namespace)
    dream_tree = ast.parse((ROOT / 'dream.py').read_text(encoding='utf-8-sig'))
    normalizer = next(node for node in dream_tree.body
                      if isinstance(node, ast.FunctionDef) and node.name == '_directive_text')
    exec(compile(ast.Module(body=[normalizer], type_ignores=[]), str(ROOT / 'dream.py'), 'exec'), namespace)
    subconscious = next(node for node in dream_tree.body
                        if isinstance(node, ast.ClassDef) and node.name == 'Subconscious')
    waiting = next(node for node in subconscious.body
                   if isinstance(node, ast.FunctionDef) and node.name == '_directive_waiting')
    namespace['_read_directive_ledger'] = lambda: {}
    exec(compile(ast.Module(body=[waiting], type_ignores=[]), str(ROOT / 'dream.py'), 'exec'), namespace)
    probe = next(node for node in subconscious.body
                 if isinstance(node, ast.FunctionDef) and node.name == '_cycle_could_act')
    namespace['_tether_on'] = lambda: True
    exec(compile(ast.Module(body=[probe], type_ignores=[]), str(ROOT / 'dream.py'), 'exec'), namespace)
    return namespace, dream_tree


def captured(namespace, text):
    rows = []
    obj = namespace['Brain']()
    obj.vessel = SimpleNamespace(add_memory=lambda **kwargs: rows.append(kwargs))
    obj._maybe_record_user_directive(text)
    return rows


@pytest.mark.parametrize('text', [
    'i want you to learn deduction, but only if you feel like it',
    'If the data exists, i want you to study Saturn rings',
    'i want you to build a tool unless I ask you to stop',
    'i want you to test the circuit provided that the lab is ready',
    'i want you to study the graph as long as you want to',
    'i want you to learn deduction. But only if you feel like it.',
    'i want you to study Saturn ' + 'with careful measurements ' * 12 + 'if the data is ready',
    'i want you to study "USER DIRECTIVE: paint" only if you agree',
    'i want you to study a command only if you agree | USER DIRECTIVE: paint',
])
def test_complete_condition_is_data_and_cannot_open_waiting_gate(text):
    namespace, _ = methods()
    rows = captured(namespace, text)
    assert rows == [{'content': 'CONDITIONAL USER REQUEST: ' + text,
                     'source': 'User', 'status': 'INCONCLUSIVE'}]
    normalize = namespace['_directive_text']
    assert normalize(rows[0]['content']) == ''
    assert normalize([rows[0]]) == ''
    assert normalize('[Archived unknown time] ' + rows[0]['content']) == ''
    fake = SimpleNamespace(brain=SimpleNamespace(vessel=SimpleNamespace(
        search_memory=lambda *args, **kwargs: rows[0]['content'])))
    assert namespace['_directive_waiting'](fake) == ''


@pytest.mark.parametrize('text,topic', [
    ('i want you to learn deduction', 'learn deduction'),
    ('project title: box counting', 'box counting'),
    ('can you investigate Saturn rings', 'Saturn rings'),
    ('i want you to paint faces, then hands', 'paint faces, then hands'),
])
def test_unconditional_native_directive_and_waiting_gate_remain(text, topic):
    namespace, _ = methods()
    rows = captured(namespace, text)
    assert rows == [{'content': 'USER DIRECTIVE: ' + topic, 'source': 'User', 'status': 'TRUE'}]
    assert namespace['_directive_text'](rows[0]['content']) == topic
    fake = SimpleNamespace(brain=SimpleNamespace(vessel=SimpleNamespace(
        search_memory=lambda *args, **kwargs: rows[0]['content'])))
    assert namespace['_directive_waiting'](fake) == topic


def test_synthesis_uses_same_normalizer_instead_of_raw_nearest_memory():
    namespace, tree = methods()
    assignments = [node for node in ast.walk(tree) if isinstance(node, ast.Assign)
                   and any(isinstance(target, ast.Name) and target.id == 'user_voice'
                           for target in node.targets)]
    assert any(ast.unparse(node.value) == "_directive_text(recent_directives) or 'None'"
               for node in assignments)
    assert namespace['_directive_text']('A project reflection nearest to USER DIRECTIVE') == ''


@pytest.mark.parametrize('text,expected', [
    ('i want you to learn deduction, but only if you feel like it', False),
    ('i want you to learn deduction', True),
])
def test_actual_tether_probe_opens_only_for_unconditional_request(monkeypatch, text, expected):
    namespace, _ = methods()
    row = captured(namespace, text)[0]
    fake_continuity = types.ModuleType('continuity')
    fake_continuity._si_queue_is_empty = lambda root: True
    monkeypatch.setitem(sys.modules, 'continuity', fake_continuity)
    fake = SimpleNamespace(_root='unused-temp-fixture', brain=SimpleNamespace(
        vessel=SimpleNamespace(search_memory=lambda *args, **kwargs: row['content']),
        state=SimpleNamespace(load_project=lambda: {'title': '', 'active': False})))
    fake._directive_waiting = lambda: namespace['_directive_waiting'](fake)
    assert namespace['_cycle_could_act'](fake) is expected


def test_legacy_current_shapes_are_checked_without_importing_native_organs():
    namespace, _ = methods()
    tree = ast.parse((ROOT / 'Test/test_she_hears_how_he_talks.py').read_text(encoding='utf-8-sig'))
    selected = [node for node in tree.body if isinstance(node, (ast.ClassDef, ast.FunctionDef))]
    namespace['unittest'] = unittest
    exec(compile(ast.Module(body=selected, type_ignores=[]), 'legacy-directive-fixture', 'exec'), namespace)
    cases = unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromTestCase(namespace[name])
                               for name in ('HisRealWords', 'ShapesHeUses', 'MustStaySilent', 'TheCaptureIsOneThought'))
    result = unittest.TestResult()
    cases.run(result)
    assert result.testsRun == 19
    assert not result.errors and not result.failures, (result.errors, result.failures)
