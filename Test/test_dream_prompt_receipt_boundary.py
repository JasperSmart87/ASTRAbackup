"""Review actual formatter outputs without importing any living runtime."""
import ast
from pathlib import Path
import re

import pytest

SOURCE = Path(__file__).resolve().parent.parent/'dream_prompts.py'


def formatter():
    tree = ast.parse(SOURCE.read_text(encoding='utf-8-sig'))
    names = {'format_last_action_ground_truth', 'split_measured_vs_system_output'}
    selected = [node for node in tree.body if
                (isinstance(node, ast.FunctionDef) and node.name in names) or
                (isinstance(node, ast.Assign) and any(isinstance(target, ast.Name)
                 and target.id == '_SYSTEM_STATUS_MARKERS' for target in node.targets))]
    assert len(selected) == 3
    scope = {'re': re}
    exec(compile(ast.Module(body=selected, type_ignores=[]), str(SOURCE), 'exec'), scope)
    return scope['format_last_action_ground_truth']


@pytest.mark.parametrize(('result', 'status'), [
    ('UNSUCCESSFUL attempt', 'observed'),
    ('The experiment would print SUCCESS: if it worked.', 'observed'),
    ('SUCCESS: wrote artifact', 'ok'),
    ('PASS. real checks completed', 'ok'),
    ('EXPERIMENT_RAN (success; step unchanged): values saved', 'ok'),
    ('ERROR: rejected', 'failed'),
    ('BLOCKED: permission unavailable', 'failed'),
    ('TIMEOUT: no final result', 'failed/timeout'),
    ('SUCCESS: earlier\n[OUTCOME]: COMMAND_FAILED (not-success; step unchanged): rejected', 'failed'),
    ('ERROR: earlier\n[OUTCOME]: COMMAND_SUCCEEDED (success; step advanced): later receipt', 'ok'),
    ('[OUTCOME]: COMMAND_SUCCEEDED (success; step advanced): prior\n[OUTCOME]: COMMAND_FAILED (not-success; step unchanged): final', 'failed'),
    ('[OUTCOME]: malformed SUCCESS', 'observed'),
    ('→ SUCCESS: first\n→ ERROR: second', 'failed'),
    ('→ SUCCESS: first\n→ SUCCESS: second', 'ok'),
    ('SUCCESS: first\n[CHAIN HALTED on failure]', 'failed'),
])
def test_actual_receipt_precedence_and_anchored_legacy_status(result, status):
    rendered = formatter()(f'Step 3 [RUN]: RUN: fixture.py -> {result}')
    assert f'\nSTATUS: {status}\n' in rendered
    assert 'COMMAND: RUN: fixture.py\n' in rendered


def test_explicit_caller_status_and_original_measurements_are_preserved():
    rendered = formatter()(command='RUN: fixture.py', status='unknown', stdout='STDOUT:\nmean=1.25\nSUCCESS: recorded')
    assert '\nSTATUS: unknown\n' in rendered
    measured, system = rendered.split('--- SYSTEM STATUS')
    assert 'mean=1.25' in measured
    assert 'SUCCESS: recorded' not in measured
    assert 'SUCCESS: recorded' in system
