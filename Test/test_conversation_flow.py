import json
import threading
from unittest.mock import Mock, patch

import conversation_reply
import memory_agent
import response_timing
from speech_queue import SpeechQueue


def test_default_speech_is_bounded_but_a_cut_off_answer_may_still_run_long(monkeypatch):
    # These cases exercise the explicitly enabled legacy status-repair path.
    monkeypatch.setenv("ASTRA_REPLY_STATUS_REPAIR", "1")
    # 2026-09-16 (conversation-integration repair, part 2): this used to assert that fourteen rounds of complete
    # sentences without DONE kept going. That was the greeting's failure mode. Now complete prose without DONE gets
    # one repair round and then stands; an answer whose output is cut mid-sentence may continue within the budget.
    model = Mock()
    model.query.side_effect = [f'Sentence {i}.' for i in range(2, 15)] + ['Final sentence.\nDONE']
    with patch('conversation_reply.time.perf_counter', side_effect=[0, 500]):
        text, status = conversation_reply.finish(model, 'Explain.', 'Astra', 'Sentence 1.')
    assert status == 'complete_without_done' and model.query.call_count == 1 and text == 'Sentence 1. Sentence 2.'
    model = Mock()
    model.query.side_effect = ['Sentence one and the second. Sentence two and the',
                               'Sentence two and the third. Sentence three and the',
                               'Sentence three and the last. Final sentence.\nDONE']
    text, status = conversation_reply.finish(model, 'Explain.', 'Astra', 'Sentence one and the', max_rounds=3)
    assert status == 'done' and model.query.call_count == 3 and text.endswith('Final sentence.')


def test_model_failure_sentinel_is_not_spoken_or_retried_as_prose(monkeypatch):
    # These cases exercise the explicitly enabled legacy status-repair path.
    monkeypatch.setenv("ASTRA_REPLY_STATUS_REPAIR", "1")
    from llm import OFFLINE_REPLY
    model, emit = Mock(), Mock()
    text, status = conversation_reply.finish(model, 'Explain.', 'Astra', OFFLINE_REPLY, emit=emit)
    assert text == '' and status == 'generation_failed'
    emit.assert_not_called()
    model.query.assert_not_called()
    model.query.return_value = OFFLINE_REPLY
    text, status = conversation_reply.finish(model, 'Explain.', 'Astra', 'One valid sentence.', emit=emit)
    assert text == 'One valid sentence.' and status == 'generation_failed'
    assert model.query.call_count == 1


def test_app_delivery_keeps_long_completed_reply_without_a_length_penalty():
    import ast
    from pathlib import Path
    from types import SimpleNamespace
    # Isolate delivery from app startup, which opens real cameras and audio.
    tree = ast.parse((Path(__file__).parents[1]/'app.py').read_text(encoding='utf-8'))
    node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == '_deliver_reply')
    record_utterance, skills_mock, timing = Mock(), Mock(), Mock()
    namespace = {'brain':SimpleNamespace(_early_spoken='', _after_breath='', _speech_completion='done'),
                 'log':Mock(), 'mouth':None, '_record_utterance':record_utterance,
                 '_chat_display':lambda text: text}
    exec(compile(ast.Module(body=[node],type_ignores=[]),'app.py','exec'),namespace)
    reply = 'This is a complete useful sentence. ' * 12
    with patch.dict('sys.modules', {'skills':skills_mock, 'token_account':Mock()}), patch.object(response_timing,'record',timing):
        namespace['_deliver_reply'](reply,vocal=False,lipsync=False)
    record_utterance.assert_called_once_with(reply.strip(),as_chat=True,lipsync=False)
    skills_mock.score.assert_not_called()
    delivery_calls=[call for call in timing.call_args_list if call.args[0]=='speech.delivery']
    assert len(delivery_calls)==1
    assert delivery_calls[0].kwargs=={'characters':len(reply.strip()),'completion':'done'}
    finalized=[call for call in timing.call_args_list if call.args[0]=='speech.finalize']
    assert len(finalized)==1 and finalized[0].kwargs['outcome']=='ok'


def test_bold_answer_and_json_data_are_not_silently_dropped():
    model = Mock()
    for raw, expected in [('**E, B, D, A, F, C.**', 'E, B, D, A, F, C.'),
                          ('```json\n{"answer":56}\n```', '{"answer":56}'),
                          ('The result is 126.', 'The result is 126.'), ('126.', '126.')]:
        answer, status = conversation_reply.finish(model,'Answer','Astra',raw+'\nDONE')
        assert answer == expected
        assert status == 'done'
    model.query.assert_not_called()
    assert conversation_reply._visible_reply('```json\n{"fn":"move","args":{}}\n```') == ''
    assert conversation_reply._visible_reply('**My analysis of the user\'s request is complete.**') == ''


def test_sentences_continue_until_explicit_done_without_repeating(monkeypatch):
    # These cases exercise the explicitly enabled legacy status-repair path.
    monkeypatch.setenv("ASTRA_REPLY_STATUS_REPAIR", "1")
    # one repair round is offered to a complete answer without DONE; the model may use it to finish (with DONE)
    model = Mock()
    model.query.side_effect = ['Here is the second part. The final part is here.\nDONE']
    heard, states = [], []
    text, status = conversation_reply.finish(model, 'Explain it', 'Astra', 'Here is the first part.',
                                             emit=heard.append, on_status=states.append)
    assert status == 'done'
    assert states == ['done']
    assert heard == ['Here is the first part.', 'Here is the second part.', 'The final part is here.']
    assert text == ' '.join(heard)
    assert model.query.call_count == 1
    # LLMClient appends the prompt after history. Repeating the original
    # question here used to ask for a new answer on every continuation.
    assert model.query.call_args.args[0] != 'Explain it'
    assert model.query.call_args.kwargs['history'][-1]['role'] == 'assistant'


def test_no_extra_generation_after_done_and_no_character_clip():
    model = Mock()
    long = 'This sentence contains useful information. ' * 30
    text, status = conversation_reply.finish(model, 'Explain', 'Astra', long + '\nDONE')
    assert text == long.strip()
    assert status == 'done'
    model.query.assert_not_called()


def test_done_inside_a_sentence_is_not_a_control_signal(monkeypatch):
    # These cases exercise the explicitly enabled legacy status-repair path.
    monkeypatch.setenv("ASTRA_REPLY_STATUS_REPAIR", "1")
    model = Mock()
    model.query.return_value = 'DONE'
    text, status = conversation_reply.finish(model, 'Explain', 'Astra', 'The button says DONE on its face.')
    assert text == 'The button says DONE on its face.'
    assert status == 'done'
    model.query.assert_called_once()


def test_inline_done_after_a_sentence_is_not_spoken():
    model, heard = Mock(), []
    text, status = conversation_reply.finish(model, 'Explain', 'Astra',
        'That is my answer. DONE This text must not be spoken.', emit=heard.append)
    assert text == 'That is my answer.'
    assert heard == ['That is my answer.']
    assert status == 'done'
    model.query.assert_not_called()


def test_guard_empty_and_failure_are_not_completion(monkeypatch):
    # These cases exercise the explicitly enabled legacy status-repair path.
    monkeypatch.setenv("ASTRA_REPLY_STATUS_REPAIR", "1")
    for output, expected in [('', 'empty_output'), (RuntimeError('offline'), 'generation_failed')]:
        model = Mock()
        if isinstance(output, Exception):
            model.query.side_effect = output
        else:
            model.query.return_value = output
        text, status = conversation_reply.finish(model, 'Explain', 'Astra', 'I began my answer.')
        assert text == 'I began my answer.'
        assert status == expected
    text, status = conversation_reply.finish(Mock(), 'Explain', 'Astra', 'I began my answer.', max_rounds=0)
    assert status == 'limit' and text == 'I began my answer.'   # no continuation budget: the controller ends it, the text stands


def test_interrupt_prevents_more_speech_and_generation():
    model, heard = Mock(), []
    text, status = conversation_reply.finish(model, 'Explain', 'Astra', 'Do not speak this.',
                                             cancelled=lambda: True, emit=heard.append)
    assert (text, status, heard) == ('', 'interrupted', [])
    model.query.assert_not_called()


def test_sentence_can_cross_a_generation_boundary():
    model, heard = Mock(), []
    model.query.return_value = 'I think that the picture changes.\nDONE'
    text, status = conversation_reply.finish(model, 'Explain', 'Astra', 'I think that', emit=heard.append)
    assert heard == ['I think that the picture changes.']
    assert status == 'done'
    assert 'Unfinished draft (not spoken): "I think that"' in model.query.call_args.args[0]


def test_abandoned_fragment_is_rewritten_without_being_spoken_or_joined():
    model,heard=Mock(),[]
    def generate(*args,**kwargs):
        answer='The read_body result shows a posture change.\nDONE'
        for character in answer:
            kwargs['on_delta'](character)
        return answer
    model.query.side_effect=generate
    text,status=conversation_reply.finish(model,'Report the reading.','Astra',
        'The timer is saved. The body is',emit=heard.append)
    assert text=='The timer is saved. The read_body result shows a posture change.'
    assert heard==['The timer is saved.','The read_body result shows a posture change.']
    assert status=='done'
    assert 'The body is' not in model.query.call_args.kwargs['history'][-1]['content']


def test_done_can_finalize_an_unpunctuated_short_answer():
    model,heard=Mock(),[]
    model.query.return_value='DONE'
    text,status=conversation_reply.finish(model,'Name the colour.','Astra','Blue',emit=heard.append)
    assert (text,status,heard)==('Blue','done',['Blue'])


def test_failed_continuation_does_not_publish_an_unfinished_draft():
    model,heard=Mock(),[]
    model.query.side_effect=RuntimeError('stopped')
    text,status=conversation_reply.finish(model,'Explain.','Astra','One point is confirmed. Another is',emit=heard.append)
    assert text=='One point is confirmed.'
    assert heard==['One point is confirmed.']
    assert status=='generation_failed'


def test_ordinary_native_answer_is_used_without_second_answer_call():
    model = Mock()
    model.query_tools.return_value = ('I would like to draw a tree.\nDONE', [])
    text, receipts = memory_agent.run(model, 'What would you like to draw?', conversation={'emit': None})
    assert text == 'I would like to draw a tree.'
    assert receipts == []
    model.query.assert_not_called()


def test_done_only_is_silent_not_a_failure_message():
    model = Mock()
    model.query_tools.return_value = ('DONE', [])
    text, receipts = memory_agent.run(model, 'You may finish.', conversation={'emit': None})
    assert text == ''
    model.query.assert_not_called()


def test_tool_discovery_loads_tools_before_action():
    import daily_tools
    model = Mock()
    model.query_tools.side_effect = [
        ('', [{'function': {'name': 'select_tools', 'arguments': '{"group":"rest"}'}}]),
        ('', [{'function': {'name': 'wake_state', 'arguments': '{}'}}]),
        ('Awake.\nDONE', []),
    ]
    execute = Mock(return_value={'asleep': False})
    text, receipts = memory_agent.run(model, 'Are you resting?', daily={
        'schema': daily_tools.SCHEMA, 'execute': execute}, conversation={'emit': None})
    first = {t['function']['name'] for t in model.query_tools.call_args_list[0].kwargs['tools']}
    second = {t['function']['name'] for t in model.query_tools.call_args_list[1].kwargs['tools']}
    assert 'wake_state' not in first
    assert 'wake_state' in second
    execute.assert_called_once_with('wake_state', {})
    assert receipts[0]['result']['state_changed'] is False


def test_sentence_playback_is_fifo_and_skips_cancelled_queue():
    started, release = threading.Event(), threading.Event()
    heard = []
    def play(sentence):
        heard.append(sentence)
        if sentence == 'first':
            started.set()
            assert release.wait(2)
    flow = SpeechQueue(play)
    flow.submit('first')
    assert started.wait(2)
    flow.submit('obsolete', lambda: True)
    flow.submit('second')
    release.set()
    flow.pending.join()
    assert heard == ['first', 'second']


def test_timing_traces_are_distinct_and_never_log_text(tmp_path):
    with patch.object(response_timing, 'PATH', tmp_path / 'timing.jsonl'):
        @response_timing.measured('test.turn', root=True)
        def run():
            response_timing.record('test.stage')
        threads = [threading.Thread(target=run) for _ in range(2)]
        for thread in threads: thread.start()
        for thread in threads: thread.join()
        rows = [json.loads(line) for line in response_timing.PATH.read_text().splitlines()]
    assert len({r['trace'] for r in rows}) == 2
    assert len(rows) == 4
    assert all(r['elapsed_ms'] >= 0 for r in rows)


def test_first_token_observer_marks_once_without_stopping():
    with patch.object(response_timing, 'record') as record:
        observer = response_timing.FirstToken(0)
        assert observer([[1]]) is False
        assert observer([[1, 2]]) is False
        record.assert_called_once()
