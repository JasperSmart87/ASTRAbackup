"""The conversation record follows the server-emitted reply, not a draft."""

import ast
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

import recent_dialogue
import turn_journal


def _delivery(turn_id, *, response, shown, completion='done', overhang=False):
    return turn_journal.record_delivery(
        turn_id, composed_response=response, chat_text_raw=shown,
        shown_segments=[shown], completion_status=completion,
        plan_note='stream overran' if overhang else 'no-stream',
        stream_overhang=overhang)


def test_emitted_overhang_is_tied_to_the_right_turn_and_recalled(tmp_path, monkeypatch):
    monkeypatch.setattr(turn_journal, 'PATH', tmp_path / 'turns.sqlite3')
    old = turn_journal.record('Jasper', 'Earlier?', 'Earlier answer.', [])
    current = turn_journal.record('Jasper', 'What next?', 'In progress.', [], completed=False)
    turn_journal.checkpoint(current, [], 'First sentence.', completed=True,
                            speech_completion='done')
    _delivery(current, response='First sentence.',
              shown='First sentence. Fresh streamed sentence.', overhang=True)
    rows = {row['id']: row for row in turn_journal.recent()}
    assert 'delivery_v1' not in rows[old]
    assert rows[current]['response'] == 'First sentence.'
    assert turn_journal.displayed_response(rows[current]) == 'First sentence. Fresh streamed sentence.'
    latest = recent_dialogue.view(limit=2)['exchanges'][-1]
    assert latest['turn_id'] == current
    assert latest['astra_replied'] == 'First sentence. Fresh streamed sentence.'
    assert latest['chat_emitted'] is True
    with pytest.raises(ValueError, match='already recorded'):
        _delivery(current, response='First sentence.', shown='A replacement.')


def test_partial_and_fallback_delivery_are_recalled_without_certifying_completion(tmp_path, monkeypatch):
    monkeypatch.setattr(turn_journal, 'PATH', tmp_path / 'turns.sqlite3')
    partial = turn_journal.record('Jasper', 'Interrupted?', 'In progress.', [], completed=False)
    turn_journal.checkpoint(partial, [], 'Composed words.', completed=True,
                            speech_completion='interrupted')
    _delivery(partial, response='Composed words.', shown='Words already emitted.',
              completion='interrupted')
    fallback = turn_journal.record('Jasper', 'Other path?', 'Delegated to other tools.', [])
    _delivery(fallback, response='Fallback answer.', shown='Fallback answer.', completion=None)
    exchanges = recent_dialogue.view(limit=2)['exchanges']
    assert exchanges[0]['astra_replied'] == 'Words already emitted.'
    assert exchanges[0]['delivery'] == 'interrupted'
    assert exchanges[1]['astra_replied'] == 'Fallback answer.'
    assert exchanges[1]['delivery'] == 'completed'
    assert turn_journal.recent(1)[0]['response'] == 'Delegated to other tools.'


def test_conversation_index_and_read_exchange_use_emitted_text(tmp_path, monkeypatch):
    monkeypatch.setattr(turn_journal, 'PATH', tmp_path / 'turns.sqlite3')
    identity = turn_journal.record('Jasper', 'Prompt', 'Composed answer.', [])
    _delivery(identity, response='Composed answer.', shown='Displayed answer.')
    captured = []
    import memory_catalog
    monkeypatch.setattr(memory_catalog, 'capture',
                        lambda kind, key, payload: captured.append(payload) or 'memory-id')
    monkeypatch.setattr(memory_catalog, 'excerpt',
                        lambda text, *_args, **_kwargs: {'text': text})
    assert turn_journal.index_conversations()['indexed'] == 1
    assert captured[0]['response'] == 'Displayed answer.'
    assert captured[0]['response_evidence'] == 'server_emitted_chat'
    assert 'Displayed answer.' in turn_journal.read_exchange(identity)['text']


def test_malformed_or_foreign_delivery_never_overwrites_a_turn(tmp_path, monkeypatch):
    monkeypatch.setattr(turn_journal, 'PATH', tmp_path / 'turns.sqlite3')
    identity = turn_journal.record('Jasper', 'Prompt', 'Journal answer.', [])
    with patch.object(turn_journal.os, 'getpid', return_value=-1):
        with pytest.raises(ValueError, match='different process'):
            _delivery(identity, response='Journal answer.', shown='Wrong process.')
    event = turn_journal.recent(1)[0]
    event['delivery_v1'] = {'schema_version': 1, 'turn_id': identity,
                            'chat_status': 'emitted', 'shown_segments': ['One'],
                            'shown_text': 'Different'}
    assert turn_journal.displayed_response(event) == 'Journal answer.'


def test_app_finalizer_captures_stream_overhang_and_clears_turn_link(monkeypatch):
    # Isolate delivery without importing app.py's camera/audio startup.
    import response_timing
    tree = ast.parse((Path(__file__).parents[1] / 'app.py').read_text(encoding='utf-8'))
    node = next(n for n in tree.body if isinstance(n, ast.FunctionDef)
                and n.name == '_deliver_reply')
    brain = SimpleNamespace(_active_turn_journal_id='turn-42',
                            _early_spoken='Hello. Fresh detail.',
                            _after_breath='', _stream_speech=True,
                            _speech_completion='done')
    namespace = {'brain': brain, 'log': Mock(), 'mouth': None,
                 '_record_utterance': Mock(), '_chat_display': lambda text: text,
                 'append_chat': Mock()}
    exec(compile(ast.Module(body=[node], type_ignores=[]), 'app.py', 'exec'), namespace)
    recorded = Mock()
    monkeypatch.setattr(turn_journal, 'record_delivery', recorded)
    with patch.object(response_timing, 'record', Mock()):
        namespace['_deliver_reply']('Hello.', vocal=False, lipsync=False)
    recorded.assert_called_once()
    args, kwargs = recorded.call_args
    assert args == ('turn-42',)
    assert kwargs['shown_segments'] == ['Hello. Fresh detail.']
    assert kwargs['stream_overhang'] is True
    assert kwargs['completion_status'] == 'done'
    assert brain._active_turn_journal_id is None
