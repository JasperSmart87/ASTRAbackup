"""Actual budget functions and LLM methods, with generation and state isolated."""
import ast
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import token_account as ta

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize('value', [True, -1, 1.2, float('nan'), float('inf'), 10 ** 1000])
def test_invalid_budget_rejected(value):
    with pytest.raises(ta.TokenBudgetError):
        ta.cap_output(50, value, working=500)


def test_no_room_cannot_be_replaced_by_minimum_output():
    with pytest.raises(ta.TokenBudgetError):
        ta.cap_output(490, 512, working=500)
    assert ta.cap_output(480, 512, working=500) == 4


def test_oversize_current_request_not_clipped():
    messages = [{'role': 'system', 'content': 'rules'},
                {'role': 'user', 'content': 'current request ' * 1000}]
    before = deepcopy(messages)
    with pytest.raises(ta.TokenBudgetError):
        ta.fit_messages(messages, reserve=100, working=500)
    assert messages == before


def test_latest_tool_arguments_and_all_results_are_immutable():
    messages = [{'role': 'system', 'content': 'rules'}, {'role': 'user', 'content': 'request'},
                {'role': 'assistant', 'content': '', 'tool_calls': [
                    {'id': 'call', 'function': {'name': 'read', 'arguments': 'x' * 5000}}]},
                {'role': 'tool', 'tool_call_id': 'call', 'content': 'receipt'}]
    with pytest.raises(ta.TokenBudgetError):
        ta.fit_messages(messages, reserve=100, working=500)


def test_bad_exchange_refused_even_if_under_budget():
    with pytest.raises(ta.TokenBudgetError):
        ta.fit_messages([{'role': 'user', 'content': 'request'},
                         {'role': 'tool', 'tool_call_id': 'orphan', 'content': 'x'}], 100, 500)


def test_explicit_current_request_appended_after_old_same_words():
    messages = [{'role': 'system', 'content': 'rules'}, {'role': 'user', 'content': 'continue'},
                {'role': 'assistant', 'content': 'old answer'}, {'role': 'user', 'content': 'different topic'}]
    fitted, _ = ta.fit_messages(messages, 100, 500, current_request='continue')
    assert fitted[-1] == {'role': 'user', 'content': 'continue'}


def test_session_snapshot_is_detached_and_write_failure_truthful(monkeypatch, tmp_path):
    monkeypatch.setattr(ta, 'LEDGER', str(tmp_path / 'ledger.jsonl'))
    receipt = ta.record('fixture', prompt=2, completion=3)
    assert receipt['ledger_saved'] is True
    snapshot = ta.session()
    snapshot['by_kind']['fixture']['calls'] = -999
    assert ta.session()['by_kind']['fixture']['calls'] > 0
    monkeypatch.setattr(ta, 'LEDGER', str(tmp_path / 'missing' / 'ledger.jsonl'))
    assert ta.record('fixture', prompt=1, completion=1)['ledger_saved'] is False
    with pytest.raises(ta.TokenBudgetError):
        ta.record('fixture', prompt=-1, completion=1)


def llm_fixture(monkeypatch):
    import sys
    path = ROOT / 'llm.py'
    tree = ast.parse(path.read_text(encoding='utf-8-sig'))
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef)
               and any(isinstance(m, ast.FunctionDef) and m.name == 'query_tools' for m in n.body))
    cls.body = [n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name in {'query', 'query_tools'}]
    isolated = ast.Module(body=[ast.ImportFrom(module='__future__', names=[ast.alias(name='annotations')], level=0), cls], type_ignores=[])
    calls = []
    capture = SimpleNamespace(note_text_attempt=lambda: None, note_attempt=lambda: None, active=lambda: False)
    local = SimpleNamespace(should_route_local=lambda _: True, architect_local_enabled=lambda: True,
                            generate=lambda messages, **kw: calls.append((deepcopy(messages), kw)) or 'fixture answer',
                            last_budget=lambda: {})
    monkeypatch.setitem(sys.modules, 'persona_context_capture', capture)
    monkeypatch.setitem(sys.modules, 'local_architect', local)
    monkeypatch.setattr(ta, 'record', Mock())
    scope = {'log': Mock(), '_prompt_type': lambda _: 'conversation', '_model_for': lambda _: 'fixture',
             '_cache_key': lambda *a: 'fixture', 'THINK_HEADROOM_TOKENS': 0,
             'local_only': lambda: True, 'OFFLINE_REPLY': '[OFFLINE]',
             '_cache_put': lambda *a: None, '_save_cache': lambda *a: None}
    exec(compile(ast.fix_missing_locations(isolated), str(path), 'exec'), scope)
    api = scope[cls.name]()
    api.cfg = SimpleNamespace(system_prompt='rules', llm=SimpleNamespace(max_tokens=300, base_url='unused'))
    api._online = True
    api._cache = {}
    api._cache_size = 8
    return api, calls


@pytest.mark.parametrize('method', ['query', 'query_tools'])
def test_actual_llm_budget_failure_never_reaches_generation(monkeypatch, method):
    api, calls = llm_fixture(monkeypatch)
    monkeypatch.setattr(ta, 'fit_messages', Mock(side_effect=ta.TokenBudgetError('fixture immutable input')))
    result = getattr(api, method)('request', system='rules')
    assert result == ('[OFFLINE]' if method == 'query' else ('', []))
    assert calls == [] and api._online is True
    if method == 'query_tools':
        with pytest.raises(ta.TokenBudgetError):
            api.query_tools('request', system='rules', raise_errors=True)


def test_actual_text_llm_preserves_request_and_budget(monkeypatch):
    api, calls = llm_fixture(monkeypatch)
    prompt = 'use the exact ending: KEEP THIS'
    assert api.query(prompt, system='rules', max_tokens=10000) == 'fixture answer'
    messages, options = calls[0]
    assert messages[-1]['content'] == prompt and messages[0]['content'] == 'rules'
    assert ta.estimate_messages(messages) + options['max_tokens'] + 16 <= ta.WORKING


@pytest.mark.parametrize('method', ['query', 'query_tools'])
def test_actual_llm_invalid_output_refused(monkeypatch, method):
    api, calls = llm_fixture(monkeypatch)
    getattr(api, method)('request', system='rules', max_tokens=True)
    assert calls == []


@pytest.mark.parametrize('working', [1600, 2400])
def test_odysseus_wrapper_and_actual_llm_keep_same_evidence_request(monkeypatch, working):
    import json
    import sys
    import odysseus_evidence as evidence
    api, _ = llm_fixture(monkeypatch)
    generated = []
    def generate(messages, tools, **options):
        generated.append(deepcopy(messages))
        return 'fixture answer', []
    monkeypatch.setattr(sys.modules['local_architect'], 'generate_tools', generate, raising=False)
    monkeypatch.setattr(ta, 'WORKING', working)
    prompt = 'Inspect CURRENT_SOURCE'
    system = 'Trusted instructions.\nApplication context (data): ' + json.dumps({'path': 'CURRENT_SOURCE', 'text': 'evidence ' * 500})
    history = [{'role': 'user', 'content': 'old topic'}, {'role': 'assistant', 'content': 'old reply'},
               {'role': 'user', 'content': prompt},
               {'role': 'assistant', 'content': '', 'tool_calls': [
                   {'id': 'current-call', 'function': {'name': 'read', 'arguments': '{}'}}]},
               {'role': 'tool', 'tool_call_id': 'current-call', 'content': '{"success":true}'}]
    fitted = evidence.fit_tool_input(prompt, system, [], history, working=working, context_length=working, max_tokens=300)
    answer = evidence.query_tools(api, prompt, system=system, tools=[], history=history, max_tokens=300, raise_errors=True)
    assert answer == ('fixture answer', []) and len(generated) == 1
    expected_user = next(m['content'] for m in reversed(fitted['history']) if m['role'] == 'user')
    users = [m['content'] for m in generated[0] if m['role'] == 'user']
    assert users.count(expected_user) == 1
    assert prompt not in users
    assert expected_user.endswith('\n' + prompt) and 'CURRENT_SOURCE' in expected_user
    assert generated[0] == [{'role': 'system', 'content': fitted['system']}] + fitted['history']
