"""Only complete, exact local native inputs can anchor persona examples."""

import hashlib
import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import llm
import local_architect
import memory_agent
import persona_context_capture as capture
import turn_journal


def _sha(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(',', ':')).encode('utf-8')).hexdigest()


def _stage():
    capture.stage(
        path='primary_native', runtime_identity_sha256='a' * 64,
        system_template_sha256='b' * 64, speaker_context={'speaker': 'Jasper'},
        recent_dialogue={'exchanges': []}, present={'generation': 1},
        model_receipts=[], available_tool_names=['read_body'],
        user_message='Question?')


def _native_client(monkeypatch, result):
    monkeypatch.setattr(llm, 'local_only', lambda: True)
    monkeypatch.setattr(local_architect, 'generate_tools', lambda *args, **kwargs: result)
    import token_account
    monkeypatch.setattr(token_account, 'fit_messages',
                        lambda messages, reserve, **_kw: ([messages[0],   # 20261020-2000: fit_messages gained current_request=
                                                   {'role': 'assistant', 'content': ''},
                                                   {'role': 'user', 'content': 'Fitted question?'}], 100))
    client = object.__new__(llm.LLMClient)
    client.cfg = SimpleNamespace(llm=SimpleNamespace(max_tokens=256), system_prompt='System')
    client._cache = {}
    client._cache_size = 0
    client._online = True
    return client


def test_exact_post_fit_local_input_is_hashed_without_storing_raw_text(monkeypatch):
    client = _native_client(monkeypatch, ('Answer.\nDONE', []))
    token = capture.begin('turn-1')
    try:
        _stage()
        answer, calls = client.query_tools('Question?', system='Private system secret',
                                           tools=[{'function': {'name': 'read_body'}}],
                                           history=[{'role': 'user', 'content': 'Question?'}],
                                           raise_errors=True)
    finally:
        anchor = capture.finish(token)
    assert (answer, calls) == ('Answer.\nDONE', [])
    expected = {'messages': [{'role': 'system', 'content': 'Private system secret'},
                             {'role': 'user', 'content': 'Fitted question?'}],
                'tools': [{'function': {'name': 'read_body'}}]}
    assert anchor['input_messages_sha256'] == _sha(expected)
    assert anchor['generation_output_sha256'] == hashlib.sha256(
        'Answer.\nDONE'.encode('utf-8')).hexdigest()
    assert anchor['visible_reply_sha256'] == hashlib.sha256('Answer.'.encode('utf-8')).hexdigest()
    assert anchor['generation_output_kind'] == 'native_content'
    assert anchor['projection_hashes']['present'] == _sha({'generation': 1})
    assert 'secret' not in json.dumps(anchor).lower()
    assert 'Fitted question' not in json.dumps(anchor)
    assert anchor['turn_id'] == 'turn-1'


@pytest.mark.parametrize('result', [('', []), ('', [{'function': {'name': 'read_body'}}]),
                                      ('Action', [{'function': {'name': 'read_body'}}])])
def test_empty_or_tool_call_result_never_anchors(monkeypatch, result):
    client = _native_client(monkeypatch, result)
    token = capture.begin('turn-2')
    try:
        _stage()
        try:
            client.query_tools('Question?', system='System', tools=[],
                               history=[{'role': 'user', 'content': 'Question?'}],
                               raise_errors=True)
        except RuntimeError:
            pass
    finally:
        assert capture.finish(token) is None


def test_second_generation_or_text_continuation_invalidates_anchor(monkeypatch):
    client = _native_client(monkeypatch, ('Answer.\nDONE', []))
    token = capture.begin('turn-3')
    try:
        _stage()
        client.query_tools('Question?', system='System', tools=[],
                           history=[{'role': 'user', 'content': 'Question?'}])
        capture.note_text_attempt()
    finally:
        assert capture.finish(token) is None
    token = capture.begin('turn-4')
    try:
        _stage()
        client.query_tools('Question?', system='System', tools=[],
                           history=[{'role': 'user', 'content': 'Question?'}])
        client.query_tools('Question?', system='System', tools=[],
                           history=[{'role': 'user', 'content': 'Question?'}])
    finally:
        assert capture.finish(token) is None


def test_capture_failure_does_not_discard_a_successful_model_reply(monkeypatch):
    client = _native_client(monkeypatch, ('Answer.\nDONE', []))
    monkeypatch.setattr(capture, '_output_hashes',
                        Mock(side_effect=RuntimeError('capture unavailable')))
    token = capture.begin('safe-failure')
    try:
        _stage()
        assert client.query_tools('Question?', system='System', tools=[],
                                  history=[{'role': 'user', 'content': 'Question?'}],
                                  raise_errors=True) == ('Answer.\nDONE', [])
    finally:
        assert capture.finish(token) is None


def test_journal_anchor_is_hash_only_tied_to_completed_turn_and_present(tmp_path, monkeypatch):
    monkeypatch.setattr(turn_journal, 'PATH', tmp_path / 'turns.sqlite3')
    turn_id = turn_journal.record('Jasper', 'Question?', 'In progress.', [], completed=False)
    turn_journal.present(turn_id, [{'generation': 1}])
    turn_journal.checkpoint(turn_id, [], 'Answer.', completed=True,
                            speech_completion='done')
    token = capture.begin(turn_id)
    try:
        _stage()
        capture.note_attempt()
        capture.note_native_result([{'role': 'user', 'content': 'Private key zzz'}], [],
                                   'Answer.\nDONE', [])
    finally:
        anchor = capture.finish(token)
    with pytest.raises(ValueError, match='unexpected fields'):
        turn_journal.record_persona_context_anchor(turn_id, {**anchor, 'raw_prompt': 'Private key zzz'})
    with pytest.raises(ValueError, match='different process'):
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(turn_journal.os, 'getpid', lambda: -1)
            turn_journal.record_persona_context_anchor(turn_id, anchor)
    turn_journal.record_persona_context_anchor(turn_id, anchor)
    row = turn_journal.recent(1)[0]
    assert row['persona_context_anchor_v1'] == anchor
    assert 'Private key zzz' not in json.dumps(row['persona_context_anchor_v1'])
    with pytest.raises(ValueError, match='already recorded'):
        turn_journal.record_persona_context_anchor(turn_id, anchor)


def test_terminal_local_reply_anchors_actual_fitted_input(monkeypatch):
    client = _native_client(monkeypatch, ('ignored', []))
    monkeypatch.setattr(local_architect, 'should_route_local', lambda _kind: True)
    monkeypatch.setattr(local_architect, 'architect_local_enabled', lambda: True)
    monkeypatch.setattr(local_architect, 'generate',
                        lambda messages, **kwargs: 'Final reply.\nDONE')
    monkeypatch.setattr(llm, '_cache_put', lambda *args, **kwargs: None)
    monkeypatch.setattr(llm, '_save_cache', lambda *args, **kwargs: None)
    token = capture.begin('terminal-turn')
    try:
        capture.stage(path='secondary_reply', runtime_identity_sha256='a' * 64,
                      system_template_sha256='b' * 64,
                      speaker_context={'speaker': 'Jasper'},
                      recent_dialogue={'exchanges': []}, present={'generation': 1},
                      model_receipts=[], available_tool_names=[],
                      user_message='Question?')
        answer = client.query('Question?', system='Private system secret',
                              allow_type_fallback=False)
    finally:
        anchor = capture.finish(token)
    assert answer == 'Final reply.\nDONE'
    assert anchor['path'] == 'secondary_reply'
    assert anchor['generation_output_kind'] == 'text_content'
    assert anchor['input_messages_sha256'] == _sha({
        'messages': [{'role': 'system', 'content': 'Private system secret'},
                     {'role': 'user', 'content': 'Fitted question?'}],
        'tools': []})
    assert 'secret' not in json.dumps(anchor).lower()


def test_grounded_secondary_reply_stages_present_and_raw_output():
    class Model:
        def query(self, prompt, *, system, **_kwargs):
            capture.note_text_attempt()
            capture.note_text_result([{'role': 'system', 'content': system},
                                      {'role': 'user', 'content': prompt}],
                                     'Grounded answer.\nDONE')
            return 'Grounded answer.\nDONE'

    token = capture.begin('reply-turn')
    try:
        reply = memory_agent.reply(
            Model(), 'Question?', {'speaker': 'Jasper'}, {'exchanges': []}, [],
            conversation={'emit': None, 'on_status': lambda _status: None},
            watch_evidence={}, present={'generation': 1})
    finally:
        anchor = capture.finish(token)
    assert reply == 'Grounded answer.'
    assert anchor['path'] == 'secondary_reply'
    assert anchor['projection_hashes']['present'] == _sha({'generation': 1})
