"""Execute app route/visit functions without importing or starting the app."""
import ast
import contextlib
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

ROOT = Path(__file__).resolve().parents[1]


def extract(name, scope):
    path = ROOT / 'app.py'
    node = next(n for n in ast.parse(path.read_text(encoding='utf-8-sig')).body
                if isinstance(n, ast.FunctionDef) and n.name == name)
    node.decorator_list = []
    tree = ast.Module(body=[ast.ImportFrom(module='__future__', names=[ast.alias(name='annotations')], level=0), node], type_ignores=[])
    exec(compile(ast.fix_missing_locations(tree), str(path), 'exec'), scope)
    return scope[name]


@pytest.mark.parametrize('answer', ['[OFFLINE]', '[CACHED] old words', ''])
def test_unusable_discord_answer_does_not_mark_shown_messages(monkeypatch, answer):
    run_visit(monkeypatch, answer)


def run_visit(monkeypatch, answer='DONE', query_error=False):
    import sys
    mark = Mock()
    state = SimpleNamespace(names_in=lambda _: [], dm_on=lambda: False, mark_read_ids=mark,
                            outbox=lambda: [], settled=lambda *a, **kw: {})
    monkeypatch.setitem(sys.modules, 'discord_state', state)
    monkeypatch.setitem(sys.modules, 'people', SimpleNamespace())
    def converse(ask, *a, **kw):
        first = ask('rules', 'shown messages')
        ask('rules', 'second round')
        return first, []
    monkeypatch.setitem(sys.modules, 'calling', SimpleNamespace(MAX_ROUNDS_CAP=5, converse=converse))
    brain = SimpleNamespace(_registry=None, _build_registry=lambda: object(), _identity_prompt=lambda: 'rules',
                            query_lm=Mock(side_effect=RuntimeError('fixture') if query_error else None, return_value=answer))
    scope = {'brain': brain, 'cognitive_lock': contextlib.nullcontext(), 'time': SimpleNamespace(time=lambda: 100),
             '_discord_cfg': lambda key, default: default, '_reply_is_hers': lambda a: bool(a) and not a.startswith('['),
             '_discord_keep_once': lambda *a: None, '_impulse_done': lambda *a: None,
             '_discord_last_visit': {}, 'push_event': Mock(), 'log': Mock()}
    class Report(str):
        shown_ids = ('message-one', 'message-two')
    api = extract('_discord_visit', scope)
    if query_error:
        with pytest.raises(RuntimeError):
            api(Report('exact rendered messages'))
    else:
        api(Report('exact rendered messages'))
    if answer == 'DONE' and not query_error:
        mark.assert_called_once_with(('message-one', 'message-two'))
    else:
        mark.assert_not_called()


def test_valid_discord_reply_marks_exact_ids_once(monkeypatch):
    run_visit(monkeypatch)


def test_failed_discord_generation_preserves_unread(monkeypatch):
    run_visit(monkeypatch, query_error=True)


def test_corrupt_discord_route_reports_unavailable(monkeypatch):
    import sys
    monkeypatch.setitem(sys.modules, 'discord_state', SimpleNamespace(summary=Mock(side_effect=ValueError('unreadable mirror'))))
    api = extract('api_discord_state', {'jsonify': lambda x: x, '_discord_on': lambda: True})
    data, code = api()
    assert code == 503 and data['on'] is True and data['counts'] is None and data['available'] is False


def test_trust_dashboard_calls_the_actual_snapshot_interface():
    def snapshot(*, iid, mirror):
        assert iid == 'jasper' and mirror == 'fixture-mirror'
        return {'gate': 0.5}
    scope = {'_ensure_astra': lambda: None, 'jsonify': lambda x: x,
             'brain': SimpleNamespace(interlocutor_trust=SimpleNamespace(snapshot=lambda iid: {}),
                                      trust_gate=SimpleNamespace(snapshot=snapshot), mirror='fixture-mirror'),
             'omega': None, 'log': Mock()}
    result = extract('api_trust_snapshot', scope)()
    assert result['gate']['gate'] == 0.5


@pytest.mark.parametrize('fail_archive,fail_projection', [(True, False), (False, True), (False, False)])
def test_watch_route_distinguishes_archive_and_projection(monkeypatch, fail_archive, fail_projection):
    import sys
    monkeypatch.setitem(sys.modules, 'watch_observation', SimpleNamespace(clear=lambda: None))
    monkeypatch.setitem(sys.modules, 'watch_hear', SimpleNamespace(set_heard_hook=lambda _: None, stop=lambda: None))
    event = {'id': 'fixture', 'n_looks': 2}
    monkeypatch.setitem(sys.modules, 'watch_memory', SimpleNamespace(stop=Mock(side_effect=OSError('disk full') if fail_archive else None, return_value=event)))
    monkeypatch.setitem(sys.modules, 'watch_sequence', SimpleNamespace(finish=Mock(side_effect=RuntimeError('projection failed') if fail_projection else None)))
    monkeypatch.setitem(sys.modules, 'skills', SimpleNamespace(score=Mock()))
    watch = {'on': True, 'generation': 0, 'title': 'fixture'}
    scope = {'request': SimpleNamespace(method='POST', get_json=lambda **kw: {'on': False}),
             '_watch_lock': contextlib.nullcontext(), '_WATCH': watch, 'jsonify': lambda x: x,
             'watch_status': lambda: {'on': watch['on']}, 'log': Mock(), 'push_event': Mock()}
    result = extract('api_watch', scope)()
    if fail_archive:
        data, code = result
        assert code == 500 and not data['ok'] and not data['memory_saved'] and data['memory_pending']
    else:
        assert result['ok'] and result['memory_saved'] and not result['memory_pending']
        assert result['memory_indexed'] is not fail_projection
    assert watch['on'] is False


@pytest.mark.parametrize('saved', [False, True])
def test_shutdown_marks_and_reports_only_durable_exit(monkeypatch, saved):
    import sys
    mark = Mock()
    ledger = SimpleNamespace(_record_clean_exit=Mock(return_value=saved), mark_exit_already_recorded=mark)
    monkeypatch.setitem(sys.modules, 'sleep_ledger', ledger)
    monkeypatch.setitem(sys.modules, 'body_continuity', SimpleNamespace())
    monkeypatch.setitem(sys.modules, 'interoception', SimpleNamespace(read=lambda: {'present': False}))
    logger = Mock()
    scope = {'_shutting_down': False, 'console_print': Mock(), 'log': logger,
             'push_event': Mock(), 'dreamer': SimpleNamespace(is_dreaming=False),
             'cognitive_lock': SimpleNamespace(locked=lambda: False),
             'time': SimpleNamespace(sleep=lambda _: None), 'vessel': SimpleNamespace(),
             'state': SimpleNamespace(), 'os': SimpleNamespace(_exit=Mock())}
    extract('_clean_shutdown', scope)('fixture stop', 'fixture')
    assert mark.call_count == int(saved)
    claimed = any('clean end written' in c.args[0] for c in logger.info.call_args_list)
    assert claimed is saved
    if not saved:
        assert any('ledger' in c.args[0] for c in logger.warning.call_args_list)


def test_clean_exit_returns_durable_success_and_retries_failed_append(monkeypatch):
    import sleep_ledger as ledger
    monkeypatch.setattr(ledger, '_EXIT_RECORDED', False)
    monkeypatch.setattr(ledger, '_CYCLE_GETTER', None)
    append = Mock(side_effect=[SimpleNamespace(saved=False), SimpleNamespace(saved=True)])
    monkeypatch.setattr(ledger, 'append_event', append)
    assert ledger._record_clean_exit('fixture') is False
    assert ledger._EXIT_RECORDED is False
    assert ledger._record_clean_exit('fixture') is True
    assert ledger._record_clean_exit('fixture') is True
    assert append.call_count == 2
