from types import SimpleNamespace
from unittest.mock import Mock
import json
import pytest
import watch_memory as wm


@pytest.fixture
def live(tmp_path, monkeypatch):
    now = [100.0]
    monkeypatch.setattr(wm, 'time', SimpleNamespace(time=lambda:now[0]))
    monkeypatch.setattr(wm, 'LIVE_PATH', str(tmp_path/'watch.json'))
    monkeypatch.setattr(wm, '_session', None)
    wm.start('First video', hwnd=42)
    return now, wm.session_id()


def test_old_picture_is_history_not_current_evidence(live):
    now, sid = live
    wm.note('A boat on the water.', captured_at=100, expected_session=sid)
    wm.set_picture('A boat on the water.', captured_at=100, expected_session=sid)
    now[0] = 126
    packet = wm.live_evidence()
    assert packet['image_observation']['description'] == ''
    assert packet['image_observation']['status'] == 'unavailable'
    assert packet['recent_visual_sequence'][0]['description'] == 'A boat on the water.'
    assert wm.snapshot()['picture'] == 'A boat on the water.'


def test_source_change_updates_exact_title_before_caption_and_excludes_crossing_audio(live):
    now, sid = live
    wm.set_picture('First scene.', captured_at=100, title='First video')
    wm.note_heard('Old speaker.', {'captured_at':104, 'duration_s':4})
    now[0] = 110
    title = 'Second video ' + 'x'*170
    assert wm.set_current_source(title, 42, expected_session=sid, observed_at=108)
    wm.note_heard('Mixed old and new.', {'captured_at':110, 'duration_s':4})
    packet = wm.live_evidence()
    assert wm.read_source()['window_title'] == title
    assert packet['image_observation']['description'] == ''
    assert packet['audio_transcripts'] == []
    now[0] = 114
    wm.note_heard('New speaker.', {'captured_at':114, 'duration_s':4})
    wm.set_picture('Second scene.', captured_at=112, title=title)
    packet = wm.live_evidence()
    assert packet['image_observation']['description'] == 'Second scene.'
    assert [h['text'] for h in packet['audio_transcripts']] == ['New speaker.']
    assert wm.snapshot()['title'] == 'First video'
    assert len(wm.snapshot()['heard']) == 3


def test_old_session_wrong_window_and_out_of_order_source_updates_cannot_overwrite(live):
    now, sid = live
    now[0] = 115
    assert wm.set_current_source('Second video', 42, expected_session=sid, observed_at=110)
    assert not wm.set_current_source('Wrong window', 43, expected_session=sid, observed_at=114)
    assert not wm.set_current_source('Missing window', None, expected_session=sid, observed_at=114)
    assert not wm.set_current_source('Invalid window', 'bad', expected_session=sid, observed_at=114)
    assert not wm.set_current_source('Old result', 42, expected_session=sid, observed_at=109)
    assert not wm.set_current_source('Old session', 42, expected_session='old', observed_at=114)
    assert not wm.set_current_source('Second video', 42, expected_session=sid, observed_at=115)
    assert wm.read_source()['window_title'] == 'Second video'
    assert wm.snapshot()['source_changed_at'] == 110


def test_audio_from_old_process_and_future_timestamps_are_not_current(live):
    now, sid = live
    wm.set_audio_source({'pid':3,'created':2}, expected_session=sid)
    wm.note_heard('Old process.', {'captured_at':100,'source':{'pid':3,'created':1}})
    wm.note_heard('Future clip.', {'captured_at':101})
    wm.set_picture('Future picture.', captured_at=101)
    assert wm.live_evidence()['audio_transcripts'] == []
    assert wm.live_evidence()['image_observation']['description'] == ''


def test_legacy_prompt_uses_current_source_and_freshness_rules(live):
    now, sid = live
    wm.set_picture('An old boat.', captured_at=100, title='First video')
    wm.note_heard('Words from the old video.', {'captured_at':100})
    now[0] = 105
    wm.set_current_source('Unverified publisher claim', 42, expected_session=sid)
    prompt = wm.live_now()
    assert 'old boat' not in prompt and 'Words from the old video' not in prompt
    assert 'Unverified publisher claim' not in prompt
    assert 'No fresh image' in prompt and 'No recent speech' in prompt
    wm.set_picture('A new plane.', captured_at=105, title='Unverified publisher claim')
    wm.note_heard('Words from the new video.', {'captured_at':105})
    prompt = wm.live_now()
    assert 'new plane' in prompt and 'Words from the new video' in prompt


def test_anonymous_watch_source_read_works_and_reply_keeps_initial_evidence(live, monkeypatch):
    monkeypatch.setenv("ASTRA_REPLY_STATUS_REPAIR", "1")
    import memory_agent
    packet = Mock(side_effect=[{'active':True,'image_observation':{'description':'Initial boat.'}},
                               {'active':True,'image_observation':{'description':'Later plane.'}}])
    monkeypatch.setattr(wm, 'conversation_evidence', packet)
    model = Mock()
    call = {'type':'function','function':{'name':'read_watch_source','arguments':'{}'}}
    model.query_tools.side_effect = [('',[call]), ('I have read it.',[])]
    model.query.side_effect = ['The initial image shows a boat.', 'That is the recorded scene.\nDONE']
    answer, receipts = memory_agent.run(model, 'Read the source and describe the view.',
                                        conversation={'cancelled':lambda:False})
    assert receipts[0]['success'] and receipts[0]['result']['window_title'] == 'First video'
    assert packet.call_count == 1
    for query in model.query.call_args_list:
        assert 'Initial boat.' in query.kwargs['system']
        assert 'Later plane.' not in query.kwargs['system']
    assert 'boat' in answer
