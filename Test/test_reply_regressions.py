from unittest.mock import Mock
import conversation_reply as cr
import memory_agent


def test_complete_followup_does_not_start_repetitive_status_repair(monkeypatch):
    monkeypatch.delenv('ASTRA_REPLY_STATUS_REPAIR',raising=False)
    llm=Mock()
    spoken=[]
    text,status=cr.finish(llm,'Who wore red?','', 'B wore the red hat.',emit=spoken.append)
    assert text=='B wore the red hat.'
    assert status=='complete_without_done'
    assert spoken==['B wore the red hat.']
    llm.query.assert_not_called()


def test_cut_off_sentence_can_still_finish(monkeypatch):
    monkeypatch.delenv('ASTRA_REPLY_STATUS_REPAIR',raising=False)
    llm=Mock();llm.query.return_value='B wore the red hat. DONE'
    text,status=cr.finish(llm,'Who wore red?','', 'B wore the',max_rounds=1)
    assert text=='B wore the red hat.' and status=='done'
    assert llm.query.call_count==1


def test_silent_more_marker_is_not_spoken():
    assert cr._visible_reply('First sentence.\nMORE\nSecond sentence.').split()==['First','sentence.','Second','sentence.']


def test_both_answer_paths_keep_identity_separate_from_recall():
    for system in (memory_agent.SYSTEM,memory_agent.REPLY_SYSTEM):
        assert 'Conversation recall never requires the speaker name' in system
        assert 'astra_replied is your own earlier reply' in system


def test_truncated_last_round_gets_one_bounded_retry(monkeypatch):
    import daily_tools
    error = ValueError('Local model emitted incomplete tool arguments')
    error.raw_response = '[TOOL_CALLS]update_activity[ARGS]{"notebook":"unfinished'
    model = Mock()
    model.query_tools.side_effect = [error, ('', [{'id':'retry', 'function': {
        'name':'update_activity', 'arguments':'{"identity":"note","revision":1,"action":"save","notebook":"Observed result."}'}}])]
    execute = Mock(return_value={'id':'note','revision':2,'notebook':'Observed result.'})
    monkeypatch.setattr(memory_agent, 'reply', lambda *a, **k:'Saved.')
    _, receipts = memory_agent.run(model, 'Save the observed result.', max_rounds=1,
        daily={'schema':daily_tools.SCHEMA,'execute':execute})
    assert model.query_tools.call_count == 2
    assert model.query_tools.call_args_list[1].kwargs['max_tokens'] > model.query_tools.call_args_list[0].kwargs['max_tokens']
    execute.assert_called_once_with('update_activity', {'identity':'note','revision':1,'action':'save','notebook':'Observed result.'})
    assert receipts[0]['raw_response'] == error.raw_response
    assert any(r.get('success') for r in receipts)


def test_repeated_malformed_output_stops_without_executing():
    import daily_tools
    error = ValueError('Local model emitted incomplete tool arguments')
    error.raw_response = '[TOOL_CALLS]update_activity[ARGS]{'
    model = Mock()
    model.query_tools.side_effect = error
    execute = Mock()
    _, receipts = memory_agent.run(model, 'Save my note.', max_rounds=1,
        daily={'schema':daily_tools.SCHEMA,'execute':execute})
    assert model.query_tools.call_count == 2
    execute.assert_not_called()
    assert all(not r.get('success') for r in receipts)


def test_reply_scope_survives_specialized_tool_prompt(monkeypatch):
    import daily_tools
    model = Mock()
    model.query_tools.side_effect = [('', [{'id':'read', 'function': {
        'name':'world','arguments':'{"action":"inspect"}'}}]), ('The ball is red. DONE', []), ('The ball is red. DONE', [])]
    execute = Mock(return_value={'colour':'red'})
    memory_agent.run(model, 'What colour is the ball?',
        daily={'schema':daily_tools.SCHEMA,'execute':execute}, conversation={'cancelled':lambda:False})
    for call in model.query_tools.call_args_list:
        assert 'Do not append an invitation to another puzzle or activity' in call.kwargs['system']
