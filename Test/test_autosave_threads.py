"""Paint autosave, open threads, comma gradient forms (Wren, 20 Oct 2026). Isolated files; nothing live."""
import json
import os
import threading
import time
import types

import pytest

import open_threads as ot
import paint_autosave as pa


@pytest.fixture(autouse=True)
def iso(tmp_path, monkeypatch):
    monkeypatch.setattr(ot, 'STORE', str(tmp_path / 'threads.json'))
    monkeypatch.setattr(ot, 'WS', str(tmp_path / 'ws'))
    monkeypatch.setattr(ot, '_last_scan', [0.0])
    monkeypatch.setattr(pa, 'STATE', str(tmp_path / 'drafts.json'))
    monkeypatch.delenv('ASTRA_OPEN_THREADS_DAYS', raising=False)
    return tmp_path


def _artifact(tmp_path, name, status, ts):
    d = tmp_path / 'ws' / 'paper_archive' / 'p1' / 'artifacts'
    d.mkdir(parents=True, exist_ok=True)
    err = ('Traceback (most recent call last):\n  File "<string>", line 1, in <module>\n  File "C:\\x\\exp_%s.py", line 7, in <module>\n'
           "    points = gen_points.reshape(-1, 3)\nAttributeError: 'list' object has no attribute 'reshape'" % name)
    (d / (name + '.json')).write_text(json.dumps({'name': name, 'timestamp': ts, 'status': status, 'attempts': 1,
                                                  'script_path': 'paper/experiments/exp_%s.py' % name, 'run_output': err}), encoding='utf-8')


def test_experiment_failure_opens_a_thread_and_a_clean_run_closes_it(tmp_path):
    _artifact(tmp_path, 'betti', 'failed', '2026-10-19T21:30:25')
    ot.scan(force=True)
    t = ot.open_list()[0]
    assert t['where'] == 'exp_betti.py:7' and "no attribute 'reshape'" in t['error'] and t['attempts'] == 1
    line = ot.facts_line()
    assert 'Open threads in my own work' in line and t['id'] in line
    for bad in ('You ', 'Do not', 'must', 'should'):
        assert bad not in line
    _artifact(tmp_path, 'betti', 'passed', '2026-10-20T10:00:00')
    ot.scan(force=True)
    assert ot.open_list() == [] and ot.load()['experiment:betti']['closed_by'] == 'ran clean'


def test_drop_needs_her_reason():
    t = ot.record('code:x.py', 'my workspace code x.py', 'ValueError: no', 'run_python', 100.0)
    with pytest.raises(ValueError):
        ot.drop(t['id'], '')
    assert ot.tool({'action': 'drop', 'id': t['id'], 'reason': 'superseded by a better test'})['dropped'] == t['id']
    assert ot.open_list() == []


def test_code_runs_open_and_close():
    fail = {'arguments': {'action': 'run_python', 'path': 'tests/test_spiral.py'}, 'success': True,
            'result': {'returncode': 1, 'stderr': 'Traceback (most recent call last):\n  File "tests/test_spiral.py", line 3\nAssertionError'}}
    ot.after_turn([fail], now=200.0)
    t = ot.open_list()[0]
    assert t['what'].startswith('my test') and t['where'] == 'test_spiral.py:3'
    ot.after_turn([dict(fail, result={'returncode': 0, 'stdout': 'ok'})], now=300.0)
    assert ot.open_list() == []


def _fake_brush(tmp_path, st):
    b = types.SimpleNamespace(_DIR=str(tmp_path / 'brush'), TOOL_LOCK=threading.RLock(), state=st)
    b._load = lambda: b.state
    def render(s, path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        open(path, 'wb').write(b'png')
    b._render = render
    return b


def test_autosave_draft_keeps_canvas_and_fact_once(tmp_path, monkeypatch):
    monkeypatch.setenv('ASTRA_PAINT_AUTOSAVE_FACTS', '0')   # P4 (22 Oct 2026): this test pins the wording before P4
    st = {'open': True, 'title': 'Fibonacci Spiral', 'strokes': [{}, {}, {}], 'opened_ts': 1.0}
    b = _fake_brush(tmp_path, st)
    monkeypatch.setattr(pa, '_brush', lambda: b)
    p = pa.after_turn(now=time.time())
    assert p and os.path.exists(p) and '_draft_' in p and os.sep + 'drafts' + os.sep in p and b.state is st and st['open']
    assert 'is open with 3 strokes and is not saved' in pa.wrapup_fact()
    f = pa.next_fact()
    assert 'My canvas "Fibonacci Spiral" from' in f and 'was not saved by me; a draft copy is at' in f
    assert pa.next_fact() == ''
    b.state = {'open': False, 'strokes': []}
    assert pa.after_turn() == '' and pa.wrapup_fact() == ''


def test_comma_gradient_forms_become_tokens(monkeypatch):
    monkeypatch.setenv('ASTRA_PAINT_COMMA_FORMS', '1')
    import daily_tools
    from astra_tools import brush
    seen = []
    monkeypatch.setattr(brush, '_load', lambda: {'open': True, 'strokes': [], 'width': 800, 'height': 600})
    monkeypatch.setattr(brush, 'main', lambda argv: seen.append(argv) or 'x')
    try:
        daily_tools._creative('paint', {'command': 'stroke', 'args': ['gradient,0,0,240,600,#00FF00,#0000FF']}, '', types.SimpleNamespace(llm=None))
    except Exception:  # noqa: BLE001 - before == after in this fake raises; the tokens are what is checked
        pass
    assert seen and seen[0] == ['stroke', 'gradient', '0', '0', '240', '600', '#00FF00', '#0000FF']
