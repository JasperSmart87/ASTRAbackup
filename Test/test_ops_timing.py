"""Wire: Jasper's timing command (tools/astra_ops.py timing, ASTRA_OPS_TIMING_TRACE)."""
import json

import pytest

from test_ops_revoke import ops


@pytest.fixture
def timing(tmp_path):
    rows = [
        {'at': 10.0, 'trace': None, 'stage': 'stray', 'elapsed_ms': 5.0},
        {'at': 11.0, 'trace': 'a', 'stage': 'model.generate', 'elapsed_ms': 100.0, 'since_start_ms': 100.0},
        {'at': 20.0, 'trace': 'b', 'stage': 'context.build', 'elapsed_ms': 40.0, 'since_start_ms': 40.0},
        {'at': 20.5, 'trace': 'b', 'stage': 'model.generate', 'elapsed_ms': 300.0, 'since_start_ms': 400.0},
        {'at': 20.7, 'trace': 'b', 'stage': 'no.offset', 'elapsed_ms': 3.0},
        {'at': 21.0, 'trace': 'b', 'stage': 'journal.persist', 'elapsed_ms': 20.0, 'since_start_ms': 420.0},
    ]
    path = tmp_path / 'response_timing.jsonl'
    path.write_text(''.join(json.dumps(r) + '\n' for r in rows) + 'not json\n', encoding='utf-8')
    return path


def test_latest_trace_breakdown(timing, capsys):
    assert ops().main(['timing', '--path', str(timing)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert [s['stage'] for s in out['stages']] == ['context.build', 'model.generate', 'journal.persist']
    assert out['queue_gaps'] == [{'after': 'context.build', 'before': 'model.generate', 'queue_ms': 60.0}]
    assert out['persistence_ms'] == 20.0 and out['total_ms'] == 420.0
    assert out['context']['trace'] == 'b' and 'not recorded' in out['context']['note']


def test_named_trace_and_untraced_rows_are_left_out(timing, capsys):
    assert ops().main(['timing', '--path', str(timing), '--trace', 'a']) == 0
    out = json.loads(capsys.readouterr().out)
    assert [s['stage'] for s in out['stages']] == ['model.generate']
    assert ops().main(['timing', '--path', str(timing), '--trace', 'zzz']) == 1


def test_switch_off_refuses(timing, monkeypatch, capsys):
    monkeypatch.setenv('ASTRA_OPS_TIMING_TRACE', '0')
    assert ops().main(['timing', '--path', str(timing)]) == 2
    assert capsys.readouterr().out == ''
