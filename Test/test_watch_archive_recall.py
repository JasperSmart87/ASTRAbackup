import watch_memory as wm


def test_stopped_session_remains_recallable_without_live_evidence(monkeypatch,tmp_path):
    monkeypatch.setattr(wm,'EVENTS_PATH',str(tmp_path/'events.jsonl'))
    monkeypatch.setattr(wm,'LIVE_PATH',str(tmp_path/'live.json'))
    monkeypatch.setattr(wm,'_session',None)
    wm.start('A publisher video title')
    wm.note('A person points to a diagram.')
    wm.stop()
    packet=wm.conversation_evidence()
    assert not packet['active']
    prior=packet['previous_session']
    assert prior['status']=='archived_session'
    assert prior['n_looks']==1
    assert prior['observations'][0]['text']=='A person points to a diagram.'
    assert wm.read_source()['previous_session']['window_title']=='A publisher video title'
    wm.start('A different video')
    assert 'previous_session' not in wm.conversation_evidence()


def test_old_and_unfinished_sessions_are_not_recent_recall(monkeypatch):
    monkeypatch.setattr(wm,'events',lambda limit:[{'started':1,'ended':2},{'started':3}])
    monkeypatch.setattr(wm.time,'time',lambda:100000)
    assert wm.recent_finished_evidence()=={}


def test_video_question_loads_record_before_model_can_repeat_old_reply(monkeypatch):
    monkeypatch.setattr(wm,'conversation_evidence',lambda:{'active':False})
    monkeypatch.setattr(wm,'read_history',lambda **kw:{'found':True,'session_id':'test','recorded_dialogue':'A rival arrives, then the group plans a response.','total_events':50})
    packet=wm.context_for_question('Tell me about the video you watched')
    assert 'rival arrives' in packet['requested_record']['recorded_dialogue']
    assert 'Earlier assistant recaps may be wrong' in packet['record_priority']
    assert 'requested_record' not in wm.context_for_question('How is your painting?')


def test_recap_uses_source_reply_without_tool_guessing_or_old_assistant_text(monkeypatch):
    from unittest.mock import Mock
    import memory_agent
    monkeypatch.setattr(wm,'context_for_question',lambda q:{'active':False,'requested_record':{
        'recorded_dialogue':'A competitor offers a free machine. The group plans to exclude competitors.',
        'session_id':'test'}})
    model=Mock();model.query.return_value='The group planned to exclude competitors.'
    text,receipts=memory_agent.run(model,'Tell me about the video you watched')
    model.query_tools.assert_not_called()
    assert 'competitor offers a free machine' in model.query.call_args.kwargs['system']
    assert 'exclude competitors' in text
