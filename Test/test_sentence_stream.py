from types import SimpleNamespace
from unittest.mock import Mock
import conversation_reply as reply
from local_runtime import FinalTextStream
import pytest


@pytest.fixture(autouse=True)
def _status_repair_on(monkeypatch):
    # The controller default is now to stop at complete_without_done (ASTRA_REPLY_STATUS_REPAIR=0); these tests are about the continuation path, which the repair switch enables.
    monkeypatch.setenv('ASTRA_REPLY_STATUS_REPAIR', '1')


def test_leaked_control_clauses_are_silent_in_stream_and_final_text():
    spoken=[]
    delivery=reply.SentenceDelivery(spoken.append)
    raw='Finish_task. The rest timer is saved. Finish your answer. I will wait.\nDONE'
    for char in raw:
        delivery.feed(char)
    text,status=reply.finish(Mock(),'Rest','Test',raw,emit=delivery.emit)
    assert status=='done'
    assert text=='The rest timer is saved. I will wait.'
    assert spoken==['The rest timer is saved.', 'I will wait.']


def test_control_mentions_remain_answers_and_leak_alone_is_not_done():
    raw='The tool is named finish_task. "Finish your answer." is an instruction.\nDONE'
    text,status=reply.finish(Mock(),'Explain the protocol','Test',raw)
    assert status=='done' and text==raw.removesuffix('\nDONE')
    text,status=reply.finish(Mock(),'Rest','Test','Finish_task.')
    assert text=='' and status=='empty_output'


def test_native_stream_hides_thoughts_tools_and_end_tokens():
    pieces=[]
    tokenizer=SimpleNamespace(decode=lambda ids,**kw:''.join(map(chr,ids)),eos_token='</s>')
    stream=FinalTextStream(tokenizer,0,pieces.append)
    raw='[THINK]Private reasoning.[/THINK]I will check the record. [TOOL_CALLS]READ[ARGS]{"path":"private.txt"}</s>'
    for index in range(1,len(raw)+1):
        assert stream([list(map(ord,raw[:index]))]) is False
    assert ''.join(pieces).strip() == 'I will check the record.'


def test_stream_queues_complete_sentences_before_model_returns_without_repeating():
    spoken=[]
    delivery=reply.SentenceDelivery(spoken.append)
    delivery.feed('Dr. Smith measured 3.')
    assert spoken == []
    delivery.feed('5 units. He said "That is enough." Then')
    assert spoken == ['Dr. Smith measured 3.5 units.', 'He said "That is enough."']
    full='Dr. Smith measured 3.5 units. He said "That is enough." Then he left.\nDONE'
    text,status=reply.finish(Mock(), 'Describe', 'Test', full, emit=delivery.emit)
    assert status == 'done' and 'DONE' not in text
    assert spoken == ['Dr. Smith measured 3.5 units.', 'He said "That is enough."', 'Then he left.']


def test_continuation_streams_and_still_waits_for_model_done():
    spoken=[];model=Mock()
    def query(*args,**kwargs):
        kwargs['on_delta']('Second sentence. Third')
        assert spoken == ['First sentence.', 'Second sentence.']
        return 'Second sentence. Third sentence.\nDONE'
    model.query.side_effect=query
    text,status=reply.finish(model,'Explain','Test','First sentence.',emit=spoken.append)
    assert status == 'done' and text == 'First sentence. Second sentence. Third sentence.'
    assert spoken == ['First sentence.', 'Second sentence.', 'Third sentence.']


def test_cancelled_and_structured_output_stay_silent():
    spoken=[]
    delivery=reply.SentenceDelivery(spoken.append)
    delivery.feed('{"path":"one.txt", "note":"Sentence. More text."}')
    assert spoken == []
    delivery=reply.SentenceDelivery(spoken.append,lambda:True)
    delivery.feed('A complete sentence. Another')
    assert spoken == []


def test_intended_repetition_is_preserved_without_stream_replay():
    spoken=[];delivery=reply.SentenceDelivery(spoken.append)
    delivery.feed('Yes. Yes. Yes.\nDONE')
    assert spoken == ['Yes.','Yes.','Yes.']
    _,status=reply.finish(Mock(),'Say yes three times','Test','Yes. Yes. Yes.\nDONE',emit=delivery.emit)
    assert spoken == ['Yes.','Yes.','Yes.'] and status == 'done'


def test_native_conversation_streams_initial_answer_without_reexecuting_tools(monkeypatch):
    import memory_agent
    import watch_memory
    monkeypatch.setattr(watch_memory,'live_evidence',lambda:{'active':False})
    spoken=[];model=Mock()
    def query_tools(*args,**kwargs):
        kwargs['on_delta']('I can see a blue square. It')
        assert spoken == ['I can see a blue square.']
        return 'I can see a blue square. It is beside a red circle.\nDONE',[]
    model.query_tools.side_effect=query_tools
    answer,receipts=memory_agent.run(model,'Describe it',conversation={'emit':spoken.append})
    assert spoken == ['I can see a blue square.', 'It is beside a red circle.']
    assert answer == ' '.join(spoken) and not receipts
    model.query.assert_not_called()


def test_repeated_continuation_is_held_before_it_reaches_speech():
    spoken=[]; model=Mock()
    first='A man is speaking at a desk. The wall is stone.'
    def query(*args, **kwargs):
        for char in first+'\nDONE':
            kwargs['on_delta'](char)
        assert spoken == ['A man is speaking at a desk.', 'The wall is stone.']
        return first+'\nDONE'
    model.query.side_effect=query
    answer,status=reply.finish(model,'Describe','Test',first,emit=spoken.append)
    assert answer == first and status == 'repeated_output'
    assert len(spoken) == 2


def test_continuation_shared_prefix_can_diverge_without_losing_new_sentence():
    spoken=[]; model=Mock()
    first='A man is wearing a white shirt.'
    next_text='A man is wearing a blue shirt in the next image.\nDONE'
    def query(*args, **kwargs):
        for char in next_text:
            kwargs['on_delta'](char)
        return next_text
    model.query.side_effect=query
    answer,status=reply.finish(model,'Compare','Test',first,emit=spoken.append)
    assert spoken == [first,next_text.split('\n')[0]]
    assert status == 'done' and answer == ' '.join(spoken)


def test_repeated_prefix_does_not_drop_first_word_of_new_sentence():
    spoken=[]; model=Mock()
    first='A man is seated at the desk.'
    next_text=first+' He raises his hand.\nDONE'
    def query(*args, **kwargs):
        for char in next_text:
            kwargs['on_delta'](char)
        return next_text
    model.query.side_effect=query
    answer,status=reply.finish(model,'Describe','Test',first,emit=spoken.append)
    assert status == 'done'
    assert spoken == [first,'He raises his hand.']
    assert answer == ' '.join(spoken)


def test_tool_rounds_keep_spoken_prose_and_intended_repeats(monkeypatch):
    import memory_agent
    import watch_memory
    monkeypatch.setattr(watch_memory, 'conversation_evidence', lambda: {'active': False})
    monkeypatch.setattr(memory_agent, 'execute', lambda *args: {'observed': True})
    # which memory tools a conversation turn is offered now depends on the wording of the request; this test is about the spoken prose, so offer 'search' whatever the wording
    monkeypatch.setattr(memory_agent, '_conversation_memory_tools', lambda *a, **k: [t for t in memory_agent.SCHEMA if t['function']['name'] == 'search'])
    spoken = []
    model = Mock()
    rounds = iter([
        ('I will read it. Yes. Yes.', [{'function': {'name': 'search', 'arguments': '{"text":"body"}'}}]),
        ('I will check again.', [{'function': {'name': 'search', 'arguments': '{"text":"records"}'}}]),    # a different query: an identical repeat is now refused (tool_hygiene)
        ('The record is present.', []),
    ])
    def choose(*args, **kwargs):
        content, calls = next(rounds)
        for char in content:
            kwargs['on_delta'](char)
        return content, calls
    def continue_reply(*args, **kwargs):
        content = 'Its cause is unknown.\nDONE'
        kwargs['on_delta'](content)
        return content
    model.query_tools.side_effect = choose
    model.query.side_effect = continue_reply
    answer, receipts = memory_agent.run(model, 'Check the body records', conversation={'emit': spoken.append})
    assert answer == ' '.join(spoken)
    assert spoken == ['I will read it.', 'Yes.', 'Yes.', 'I will check again.',
                      'The record is present.', 'Its cause is unknown.']
    assert len(receipts) == 2 and all(r['success'] for r in receipts)


def test_delegation_preserves_none_control_value():
    import memory_agent
    model = Mock()
    model.query_tools.return_value = ('', [{'function': {'name': 'use_other_tools', 'arguments': '{}'}}])
    answer, receipts = memory_agent.run(model, 'Delegate', conversation={'emit': Mock()})
    assert answer is None
    assert receipts == [{'action': 'use_other_tools', 'success': True}]


def test_generation_failure_keeps_completed_speech_but_not_draft():
    import memory_agent
    model = Mock()
    spoken = []
    def fail(*args, **kwargs):
        kwargs['on_delta']('I will check. This unfinished')
        raise RuntimeError('test generation failure')
    model.query_tools.side_effect = fail
    answer, receipts = memory_agent.run(model, 'Check', conversation={'emit': spoken.append})
    assert spoken == ['I will check.']
    assert answer.startswith('I will check. ')
    assert 'unfinished' not in answer and not receipts[-1]['success']


def test_continuation_failure_keeps_already_spoken_sentence():
    model = Mock()
    spoken = []
    def fail(*args, **kwargs):
        kwargs['on_delta']('The record is old. This unfinished')
        raise RuntimeError('test continuation failure')
    model.query.side_effect = fail
    answer, status = reply.finish(model, 'Check', 'Test', 'I found the record.', emit=spoken.append)
    assert status == 'generation_failed'
    assert answer == ' '.join(spoken) == 'I found the record. The record is old.'


def test_cancelled_tool_round_does_not_invent_spoken_preamble():
    spoken = []
    delivery = reply.SentenceDelivery(spoken.append, lambda: True)
    delivery.feed('I will check. Another')
    delivery.commit_tool_round('I will check. Another draft')
    assert spoken == [] and delivery.transcript('Interrupted.') == 'Interrupted.'


def test_interruption_keeps_speech_emitted_before_cancel():
    model = Mock()
    spoken = []
    stopped = False
    def stop(*args, **kwargs):
        nonlocal stopped
        kwargs['on_delta']('A later sentence. An unfinished')
        stopped = True
        return 'A later sentence. An unfinished'
    model.query.side_effect = stop
    answer, status = reply.finish(model, 'Check', 'Test', 'The first sentence.',
                                 emit=spoken.append, cancelled=lambda: stopped)
    assert status == 'interrupted'
    assert answer == ' '.join(spoken) == 'The first sentence. A later sentence.'
