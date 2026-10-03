from types import SimpleNamespace
from unittest.mock import Mock
from watch_observation import describe
from watch_hear import find_loopback


def test_observation_uses_selected_frame_and_local_vision():
    vision = Mock(return_value='PICTURE: A purple bird beside a window.')
    assert describe(SimpleNamespace(llm=SimpleNamespace(vision=vision)),
                    {'ok':True,'b64':'selected-frame'}).startswith('PICTURE:')
    args, kwargs = vision.call_args
    assert args[1]['images'] == ['selected-frame']
    assert 'Report clearly visible subjects' in args[0]
    assert kwargs['max_tokens'] == 100


def test_current_observation_excludes_earlier_frames_even_with_same_window():
    import watch_observation as observation
    observation.clear()
    def shot(name, at, title='Window A'):
        return {'ok':True,'b64':name,'captured_at':at,'title':title}
    assert observation.frame_payload(shot('first',100),'a')['images'] == ['first']
    assert observation.frame_payload(shot('second',108),'a')['images'] == ['second']
    assert observation.frame_payload(shot('third',116),'a')['images'] == ['third']
    assert observation.frame_payload(shot('fourth',124),'a')['images'] == ['fourth']
    assert observation.frame_payload(shot('late',160),'a')['images'] == ['late']
    assert observation.frame_payload(shot('new video',168,'Window B'),'a')['images'] == ['new video']
    assert observation.frame_payload(shot('new session',172,'Window B'),'b')['images'] == ['new session']
    observation.clear()
    assert observation.frame_payload(shot('restart',180,'Window B'),'b')['images'] == ['restart']


def test_plain_caption_is_kept_without_forcing_model_format():
    art=SimpleNamespace(llm=SimpleNamespace(vision=Mock(return_value='A person holds a guitar. The camera moves closer.')))
    result=describe(art,{'ok':True,'b64':'frame'})
    import watch_memory
    assert 'camera moves closer' in watch_memory.parse_watch_out(result)['picture']


def test_motion_detail_keeps_full_window_and_capture_time():
    import watch_observation as observation
    observation.clear()
    for n in range(3):
        payload=observation.frame_payload({'b64':f'full-{n}', 'detail_b64':f'detail-{n}',
            'captured_at':100+n, 'title':'Test'},'test-session')
    assert payload['images'] == ['full-2','detail-2']
    assert payload['captured_at'] == [102,102]
    assert payload['detail_index'] == 1


def test_identical_frames_do_not_create_fake_changes_or_repeat_inference():
    import watch_observation as observation
    observation.clear()
    model=Mock(return_value='A menu page is visible.')
    art=SimpleNamespace(llm=SimpleNamespace(vision=model))
    shot={'ok':True,'b64':'identical pixels','title':'Test','captured_at':100}
    first=describe(art,shot,'session')
    assert describe(art,{**shot,'captured_at':108},'session') == first
    model.assert_called_once()
    assert observation.frame_payload({**shot,'captured_at':116},'session')['images'] == ['identical pixels']
    describe(art,{**shot,'captured_at':117},'new-session')
    assert model.call_count == 2


def test_menu_class_cannot_supply_contradictory_video_actions():
    from watch_observation import classified_caption
    kind,text=classified_caption('MENU/PAGE The video is currently playing and a man is running.')
    assert kind == 'menu'
    assert 'currently playing' not in text and 'running' not in text
    kind,text=classified_caption('SCENE: A man is seated. The camera moves closer.')
    assert kind == 'scene' and 'camera moves closer' in text
    assert classified_caption('END_SCREEN')[0] == 'end_screen'


def test_missing_frame_does_not_call_model():
    art = Mock()
    assert describe(art, {'ok':False}).startswith('VISION UNAVAILABLE')
    art.llm.vision.assert_not_called()


def test_active_output_precedes_other_headphones(monkeypatch):
    monkeypatch.delenv('ASTRA_WATCH_LOOPBACK_INDEX', raising=False)
    devices = [{'name':'Headphones [Loopback]', 'isLoopbackDevice':True, 'maxInputChannels':2},
               {'name':'Speakers [Loopback]', 'isLoopbackDevice':True, 'maxInputChannels':2}]
    pa = SimpleNamespace(get_default_wasapi_loopback=lambda:{'index':1},
                         get_device_count=lambda:2, get_device_info_by_index=lambda i:devices[i])
    assert find_loopback(pa) == [1,0]
