import memory_agent
from unittest.mock import Mock

import daily_tools


def test_more_followup_refers_to_immediately_previous_answer():
    dialogue={'exchanges':[{'said':'Tell me what is needed to complete your structure.',
                            'astra_replied':'First, sensing and feedback. Second, plasticity.'}]}
    hint=memory_agent._more_followup_hint('was there any more?',dialogue)
    assert 'immediately preceding answer' in hint
    assert 'Do not ask what "more" refers to' in hint
    assert not memory_agent._more_followup_hint('Was there any more coffee?',dialogue)
    assert not memory_agent._more_followup_hint('was there any more?',{'exchanges':[]})


def test_broad_answer_gets_room_and_short_more_uses_previous_exchange(monkeypatch):
    import recent_dialogue
    import watch_memory
    monkeypatch.setattr(watch_memory, 'context_for_question', lambda _question: {'active': False})
    monkeypatch.setattr(recent_dialogue, 'view', lambda **_kw: {'exchanges': [
        {'said': 'What do we need to complete your structure?',
         'astra_replied': 'First, sensors. Second, plasticity.'}]})
    model=Mock()
    model.query_tools.return_value=('There is more to build.\nDONE', [])
    memory_agent.run(model, 'was there any more?', daily={'schema':daily_tools.SCHEMA,
                     'interrupted':lambda:False}, conversation={'cancelled':lambda:False})
    call=model.query_tools.call_args.kwargs
    assert call['max_tokens'] >= 384
    assert 'Do not ask what "more" refers to' in call['system']
    model.query_tools.reset_mock()
    memory_agent.run(model, 'Tell me what we need to complete your structure.',
                     daily={'schema':daily_tools.SCHEMA, 'interrupted':lambda:False},
                     conversation={'cancelled':lambda:False})
    assert model.query_tools.call_args.kwargs['max_tokens'] >= 384


def test_watch_discussion_reply_uses_conversation_as_statements():
    model=Mock()
    model.query.return_value='We discussed whether Ara sounded aware.'
    record={'timeline':[{'channel':'dialogue','text':'Ara spoke.'}],
            'discussion_layers':[{'speaker':'Jasper','question':'Did Ara sound aware?',
                                  'answer':'I could not establish that from speech alone.'}]}
    text=memory_agent.reply(model,'What did we discuss about Ara?',{},[],[],None,
                            watch_evidence=record)
    assert 'We discussed' in text
    system=model.query.call_args.kwargs['system']
    assert 'recorded conversations linked to this Watch subject' in system
    assert 'not verified events in the video' in system
    assert model.query.call_args.kwargs['max_tokens'] == 384
    missing=memory_agent.reply(model,'What did we discuss about Ara?',{},[],[],None,
                               watch_evidence={'timeline':record['timeline'], 'discussion_layers':[]})
    assert 'cannot infer what we discussed from the video alone' in missing
