"""Current-request and tool result identity regressions; no live model or state."""
import json

import pytest

import odysseus_evidence as evidence


def exchange(identifier='one'):
    return [
        {'role': 'assistant', 'content': '', 'tool_calls': [
            {'id': identifier, 'type': 'function', 'function': {'name': 'read', 'arguments': '{}'}}]},
        {'role': 'tool', 'tool_call_id': identifier, 'content': 'read result'},
    ]


def test_repeated_request_attaches_current_evidence_to_latest_turn():
    history = [{'role': 'user', 'content': 'continue'},
               {'role': 'assistant', 'content': 'old answer'},
               {'role': 'user', 'content': 'continue'}]
    system = 'Identity. Application context (data): ' + json.dumps({'observation': 'new reading'})
    result = evidence.fit_tool_input('continue', system, [], history, working=8192)
    assert result['history'][0]['content'] == 'continue'
    assert result['history'][-1]['content'].endswith('CURRENT DIRECT USER REQUEST:\ncontinue')
    assert 'new reading' in result['history'][-1]['content']


def test_missing_current_request_is_appended_after_completed_history():
    history = [{'role': 'user', 'content': 'old question'},
               {'role': 'assistant', 'content': 'old answer'}]
    result = evidence.fit_tool_input('current question', 'identity', [], history, working=8192)
    assert result['history'][-1] == {'role': 'user', 'content': 'current question'}


@pytest.mark.parametrize('identifier', [None, '', 1, True, '   '])
def test_invalid_tool_call_ids_are_refused(identifier):
    with pytest.raises(evidence.ContextBudgetError):
        evidence.fit_tool_input('q', 'identity', [], exchange(identifier), working=8192)


def test_duplicate_calls_cannot_share_one_result():
    history = exchange()
    history[0]['tool_calls'] *= 2
    with pytest.raises(evidence.ContextBudgetError):
        evidence.fit_tool_input('q', 'identity', [], history, working=8192)


def test_duplicate_results_cannot_satisfy_one_call():
    history = exchange()
    history.append(dict(history[-1]))
    with pytest.raises(evidence.ContextBudgetError):
        evidence.fit_tool_input('q', 'identity', [], history, working=8192)


@pytest.mark.parametrize('history', [[None], [{'role': 'assistant', 'tool_calls': {'id': 'one'}}]])
def test_malformed_history_has_explicit_context_error(history):
    with pytest.raises(evidence.ContextBudgetError):
        evidence.fit_tool_input('q', 'identity', [], history, working=8192)
