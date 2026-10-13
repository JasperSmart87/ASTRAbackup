"""Execution completion uses real status boundaries, not favorable payload prose."""
import ast
from pathlib import Path
import sys
import types

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def outcomes(monkeypatch):
    source = ROOT/'outcome.py'
    module = types.ModuleType('_actual_outcome_fixture')
    monkeypatch.setitem(sys.modules, module.__name__, module)
    monkeypatch.setitem(sys.modules, 'command_model', types.SimpleNamespace(
        canonicalize_verb=lambda command: command.split(':', 1)[0].strip().upper()))
    # Full actual module has only stdlib import-time dependencies; no runtime
    # organs, state, model, hardware or background services are constructed.
    exec(compile(ast.parse(source.read_text(encoding='utf-8-sig')), str(source), 'exec'), module.__dict__)
    return module


@pytest.mark.parametrize('verb', ['WRITE', 'PATCH', 'FORGE', 'RUN', 'PYTHON', 'CITE', 'RECORD', 'VERIFY', 'SELF_IMPROVE', 'TEST', 'UNKNOWN'])
@pytest.mark.parametrize('payload', ['UNSUCCESSFUL attempt', 'The word SUCCESS would indicate completion.', 'BYPASS the old test'])
def test_unconfirmed_payload_does_not_manufacture_success(outcomes, verb, payload):
    result = outcomes.classify_outcome(verb+': fixture', payload)
    assert result.success is False
    assert result.label != 'TEST_PASSED'


@pytest.mark.parametrize(('verb', 'payload', 'label'), [
    ('WRITE', 'SUCCESS: Wrote fixture.txt.', 'FILE_WRITTEN'),
    ('PATCH', 'SUCCESS: Patched fixture.py.', 'FILE_PATCHED'),
    ('FORGE', 'SUCCESS: Forged permanent tool.', 'TOOL_FORGED'),
    ('READ', 'SUCCESS. File Contents:\nexample', 'FILE_READ'),
    ('DELETE', 'SUCCESS: Archived fixture.txt instead of deleting it.', 'FILE_ARCHIVED'),
    ('RESTORE', 'SUCCESS: Restored fixture.txt.', 'FILE_RESTORED'),
    ('INSTALL', 'SUCCESS: Installed fixture.', 'PACKAGE_INSTALLED'),
    ('CITE', 'SUCCESS: cited source', 'LITERATURE_CITED'),
    ('RECORD', 'SUCCESS: recorded experiment evidence', 'PAPER_UPDATED'),
    ('SHADOW_MERGE', 'SUCCESS [SHADOW_MERGE]: evaluated and committed.', 'COMMAND_SUCCEEDED'),
    ('RUN', '=== RUN fixture.py → SUCCESS (rc=0, 0.1s) ===\nSTDOUT:\n42', 'CODE_RAN'),
    ('TEST', 'TEST → PASS (rc=0, target=fixture)\nSTDOUT:\n1 passed', 'TEST_PASSED'),
    ('SELF_IMPROVE', '[checkpoint] Pre-modify graded=0.5\n[checkpoint] Snapshot saved. Safe to modify.', 'SELF_MOD_STATUS'),
    ('SELF_IMPROVE', '[checkpoint] SUCCESS. Change committed.', 'SELF_MOD_STATUS'),
])
def test_current_native_success_receipts_remain_usable(outcomes, verb, payload, label):
    result = outcomes.classify_outcome(verb+': fixture', payload)
    assert result.success is True
    assert result.label == label


@pytest.mark.parametrize('payload', [
    'SUCCESS: first\n[CHAIN HALTED on failure]',
    '→ SUCCESS: first\n→ ERROR: second',
    'TEST → FAIL (rc=1, target=fixture)\nSTDOUT:\nPASS was printed by failed test',
    'TEST → PASS (rc=1, target=fixture)',
    '=== RUN fixture.py → SUCCESS (rc=1, 0.1s) ===\nSUCCESS: payload',
    '[checkpoint] Snapshot saved. Safe to modify.\n[checkpoint] UNKNOWN: evaluation incomplete.',
    '[checkpoint] SUCCESS. Change committed.\n[checkpoint] REJECTED: later guard',
    'BLOCKED: no permission; prior SUCCESS is irrelevant',
])
def test_real_failure_and_unknown_receipts_outrank_positive_prose(outcomes, payload):
    assert outcomes.classify_outcome('RUN: fixture', payload).success is False


def test_unknown_execution_does_not_become_a_measurement_or_completion(outcomes):
    result = outcomes.classify_outcome('RUN: fixture.py', 'answer = 42')
    assert result.label == 'OBSERVED' and result.success is False
    assert result.flags['outcome_unknown'] is True
    assert 'not-success' in outcomes.format_outcome_for_prompt(result)


def test_a_success_that_mentions_tracebacks_is_not_a_crash(outcomes):
    """Live 2026-10-10: the empty SI emit says SUCCESS and 'live tracebacks'.

    The grader treated the substring TRACEBACK as a crash, stamped
    COMMAND_FAILED, and the dream retried the same command.
    """
    text = (
        "SUCCESS: GENERATE_SI_CANDIDATES ran but appended 0 "
        "items (no unique old_text from live tracebacks yet). "
        "Queue still empty."
    )
    result = outcomes.classify_outcome("GENERATE_SI_CANDIDATES: 3", text)
    assert result.success is True
    assert result.label == "COMMAND_SUCCEEDED"


def test_a_continuity_report_naming_an_error_pattern_is_not_a_failure(outcomes):
    """The report's field 'Error pattern:' is not an ERROR: status line."""
    text = (
        "SUCCESS: CONTINUITY STATUS\n"
        "ACTIVE OBLIGATION: SELF_IMPROVE\n"
        "Error pattern: QueueStarvation on 'tools/self_improve_queue.json'\n"
        "Required next move: GENERATE_SI_CANDIDATES"
    )
    result = outcomes.classify_outcome("CONTINUITY: status", text)
    assert result.success is True
    assert result.label == "CONTINUITY_REPORTED"


def test_a_real_traceback_header_is_still_a_failure(outcomes):
    text = "SUCCESS: ran\nTraceback (most recent call last):\n  File \"x.py\"\nValueError: bad"
    result = outcomes.classify_outcome("RUN: x.py", text)
    assert result.success is False


def test_successful_execution_is_not_a_claim_verification(outcomes):
    result = outcomes.classify_outcome('VERIFY: claim', 'SUCCESS: verified claim -> inconclusive')
    assert result.label == 'PAPER_UPDATED' and result.success is True
    assert result.summary.endswith('inconclusive')
