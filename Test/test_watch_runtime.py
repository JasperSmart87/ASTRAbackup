"""Watch observations reach chat and cannot cross session boundaries."""
import ast
import queue
import threading
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
import watch_memory as wm
import watch_hear as wh


@pytest.fixture
def sitting(tmp_path, monkeypatch):
    monkeypatch.setattr(wm, 'LIVE_PATH', str(tmp_path / 'live.json'))
    monkeypatch.setattr(wm, 'EVENTS_PATH', str(tmp_path / 'events.jsonl'))
    monkeypatch.setattr(wm, '_session', None)
    wm.start('Test window')
    return wm.session_id()


def extract(file, name, namespace):
    path = Path(__file__).resolve().parents[1] / file
    tree = ast.parse(path.read_text(encoding='utf-8'))
    node = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == name)
    node.decorator_list = []
    exec(compile(ast.Module(body=[node], type_ignores=[]), str(path), 'exec'), namespace)
    return namespace[name]


def test_old_observations_cannot_enter_new_sitting(sitting):
    wm.stop()
    wm.start('Different window')
    assert not wm.note('Old picture', expected_session=sitting)
    wm.set_picture('Old picture', expected_session=sitting)
    assert not wm.note_heard('Old audio transcript', expected_session=sitting)
    assert not wm.picture()
    assert not wm.recent_heard()


def test_chat_prompt_reads_live_evidence_without_sentence_limit(sitting):
    wm.set_picture('A blue square beside a red circle.')
    wm.note_heard('The next stop is London.')
    wm.note_answer('What colour is the square?')
    assert 'Jasper said' not in wm.picture()
    synth = extract('brain.py', '_synthesis_prompt', {'log':Mock(), 'CONFIG':SimpleNamespace()})
    brain = SimpleNamespace(_identity_prompt=lambda:'Test identity', _retained_lines=lambda:'',
                            cfg=SimpleNamespace(llm=SimpleNamespace(max_tokens=512)))
    prompt = synth(brain, '', '', '', '', '', '')
    assert 'blue square' in prompt and 'next stop is London' in prompt
    assert 'One short sentence' not in prompt
    assert 'silent DONE' in prompt
    wm.stop()
    prompt = synth(brain, '', '', '', '', '', '')
    assert 'blue square' not in prompt


def test_native_conversation_receives_live_watch(sitting):
    import memory_agent
    wm.set_picture('A blue square beside a red circle.')
    wm.note_heard('Test audio is present.')
    model = Mock()
    model.query_tools.return_value = ('I see a blue square.\nDONE', [])
    model.query.return_value = 'I see a blue square.\nDONE'
    answer, _ = memory_agent.run(model, 'What is in the video?', conversation={'cancelled':lambda:False})
    system = model.query.call_args.kwargs['system']
    assert 'blue square' in system
    assert 'Test audio is present' in system
    assert '"audio_transcripts_available": true' in system
    assert 'cannot establish a match or mismatch' in system
    assert 'One short sentence' not in system
    assert 'blue square' in answer


def test_conversation_gets_ordered_recent_frames_with_capture_age(sitting, monkeypatch):
    monkeypatch.setattr(wm.time, 'time', lambda: 200.0)
    wm.note('A person stands at the door.', captured_at=170, expected_session=sitting)
    wm.note('The person is seated at a table.', captured_at=185, expected_session=sitting)
    wm.set_picture('The person is seated at a table.', captured_at=185, expected_session=sitting)
    context = wm.live_evidence()
    assert context['image_observation']['age_seconds'] == 15
    assert [item['age_seconds'] for item in context['recent_visual_sequence']] == [30, 15]
    assert 'stands' in context['recent_visual_sequence'][0]['description']
    assert 'seated' in context['recent_visual_sequence'][1]['description']
    assert [item['observation_number'] for item in context['recent_visual_sequence']] == [1, 2]
    assert context['scene_order']['latest_observation_number'] == 2
    monkeypatch.setattr(wm.time, 'time', lambda: 400.0)
    assert wm.live_evidence()['recent_visual_sequence'] == []


def test_window_title_does_not_come_from_caption_ocr(sitting):
    wm.set_current_source('We Cracked Antigravity - YouTube', 0, expected_session=sitting)
    wm.note('The title says We Cracked Anagram.', title='We Cracked Antigravity - YouTube')
    wm.set_picture('A guest sits at a table.', title='We Cracked Antigravity - YouTube')
    context = wm.live_evidence()
    assert context['current_window_title'] == 'We Cracked Antigravity - YouTube'
    assert context['recent_visual_sequence'][-1]['window_title'] == context['current_window_title']


def test_watch_evidence_survives_sentence_continuation(sitting, monkeypatch):
    monkeypatch.setenv("ASTRA_REPLY_STATUS_REPAIR", "1")
    import memory_agent
    wm.note('A guest raises both hands.')
    wm.set_picture('A guest raises both hands.', title='Exact video title')
    wm.note_heard('We compared the two measurements.')
    model = Mock()
    model.query_tools.return_value = ('The guest raises both hands.', [])
    model.query.return_value = 'They describe comparing two measurements.\nDONE'
    answer, _ = memory_agent.run(model, 'What changed and what did they say?',
                                 conversation={'cancelled':lambda:False})
    continuation = model.query.call_args.kwargs['system']
    assert 'A guest raises both hands.' in continuation
    assert 'We compared the two measurements.' in continuation
    assert 'Exact video title' not in continuation
    assert 'read_watch_source' in continuation
    assert 'observation_number' in continuation
    assert 'two measurements' in answer


def test_live_context_is_recent_without_deleting_session_history(sitting):
    scenes = ['A red car crosses a bridge.', 'Two birds fly over water.',
              'An advert shows a green bottle.', 'A host holds a microphone.',
              'A guest draws a square.']
    for scene in scenes:
        wm.note(scene)
    evidence = wm.live_evidence()
    assert len(wm.snapshot()['looks']) == 5
    assert [item['description'] for item in evidence['recent_visual_sequence']] == scenes[-3:]
    assert evidence['recent_visual_sequence'][-1]['time_reference'].startswith('LATEST')


def test_audio_keeps_all_sentences_in_the_captured_clip(sitting):
    text = 'The force is almost zero. The area is small. That is why it matters.'
    wm.note_heard(text, {'source':{'mode':'selected_application','pid':42}}, expected_session=sitting)
    assert wm.snapshot()['heard'][-1]['text'] == text
    assert wm.snapshot()['heard'][-1]['source']['pid'] == 42


def test_audio_events_are_not_reported_as_speech_transcripts(sitting, monkeypatch):
    monkeypatch.setattr(wm.time, 'time', lambda: 200.0)
    wm.note_heard('[laughter]', {'kind':'sound_event', 'captured_at':180}, expected_session=sitting)
    evidence = wm.live_evidence()
    assert not evidence['audio_transcripts_available']
    assert evidence['sound_events'][0]['age_seconds'] == 20
    wm.note_heard('The train is leaving.', {'captured_at':190, 'duration_s':4}, expected_session=sitting)
    evidence = wm.live_evidence()
    assert evidence['audio_transcripts_available']
    assert evidence['audio_transcripts'][0]['age_seconds'] == 10
    assert evidence['audio_transcripts'][0]['duration_seconds'] == 4
    wm.stop()
    wm.start('Another window')
    assert wm.live_evidence()['recent_visual_sequence'] == []


def test_late_vision_result_cannot_update_new_window(sitting):
    state = {'on':True, 'generation':2, 'desc':'New window', 'vision_at':0}
    ns = {'_WATCH':state, '_watch_lock':threading.Lock(), '_watch_vl_busy':[True],
          'time':time, 'log':Mock()}
    job = extract('app.py', '_watch_vl_job', ns)
    job(SimpleNamespace(look_at_screen=lambda **kw:'PICTURE: Old window image'), {}, 1, sitting)
    assert state['desc'] == 'New window'
    assert not wm.picture()
    assert not ns['_watch_vl_busy'][0]


def test_current_view_is_last_frame_not_clipped_first_frame(sitting, monkeypatch):
    import watch_observation
    def describe(art, shot, **kwargs):
        shot['current_caption'] = 'The room is empty.'
        shot['analysed_frames'] = 2
        return 'PICTURE: Frame 1 at +0.00s: A person enters. Frame 2 at +2.00s: The room is empty.'
    monkeypatch.setattr(watch_observation,'describe',describe)
    state={'on':True,'generation':1,'title':'Test window'}
    ns={'_WATCH':state,'_watch_lock':threading.Lock(),'_watch_vl_busy':[True],
        '_last_watch_vl_ts':0,'time':time,'log':Mock()}
    shot={'captured_at':time.time(),'title':'Test window',
          'sequence':{'frames':[{},{}],'captured_frames':20,'discarded_frames':0}}
    extract('app.py','_watch_vl_job',ns)(None,shot,1,sitting)
    assert wm.picture() == 'The room is empty.'
    assert state['desc'] == 'The room is empty.'
    assert state['sequence_coverage']['analysed_frames'] == 2


def test_yielded_caption_retries_without_failure_backoff_or_memory_write(sitting, monkeypatch):
    import watch_observation
    monkeypatch.setattr(watch_observation, 'describe',
                        lambda *a, **k:'VISION UNAVAILABLE: yielded to text generation.')
    state = {'on':True, 'generation':1, 'desc':'Previous complete scene', 'vision_at':50}
    ns = {'_WATCH':state, '_watch_lock':threading.Lock(), '_watch_vl_busy':[True],
          '_last_watch_vl_ts':100, 'time':time, 'log':Mock()}
    extract('app.py', '_watch_vl_job', ns)(None, {}, 1, sitting)
    assert state['pending_change'] and state['error'] == ''
    assert state['desc'] == 'Previous complete scene' and state['vision_at'] == 50
    assert ns['_last_watch_vl_ts'] == 0 and not ns['_watch_vl_busy'][0]
    assert not wm.picture()


def test_stop_watch_saves_event_without_waiting_for_vector_database(sitting, monkeypatch):
    import json
    import skills
    import watch_observation
    wm.note('A person holds a box.')
    monkeypatch.setattr(wh,'stop',Mock())
    monkeypatch.setattr(wh,'set_heard_hook',Mock())
    monkeypatch.setattr(watch_observation,'clear',Mock())
    score=Mock();monkeypatch.setattr(skills,'score',score)
    vector=Mock()
    vector.add_memory.side_effect=AssertionError('Stop must not wait for Chroma')
    state={'on':True,'generation':1}
    ns={'request':SimpleNamespace(method='POST',get_json=lambda **kw:{'on':False}),
        '_WATCH':state,'_watch_lock':threading.Lock(),'log':Mock(),'push_event':Mock(),
        'vessel':vector,'watch_status':lambda:dict(state),'jsonify':lambda result:result}
    result=extract('app.py','api_watch',ns)()
    assert result['ok'] and not result['on']
    vector.add_memory.assert_not_called()
    event=json.loads(Path(wm.EVENTS_PATH).read_text().splitlines()[-1])
    assert event['id']==sitting and event['looks'][0]['text']=='A person holds a box.'
    assert score.call_count==2


def test_cold_observation_is_dropped_and_fresh_capture_requested(sitting, monkeypatch):
    import watch_observation
    monkeypatch.setattr(watch_observation,'describe',lambda *a,**k:'PICTURE: An old scene.')
    state={'on':True,'generation':1,'title':'Test','desc':'','vision_at':0}
    ns={'_WATCH':state,'_watch_lock':threading.Lock(),'_watch_vl_busy':[True],
        'time':SimpleNamespace(time=lambda:100.0),'log':Mock()}
    job=extract('app.py','_watch_vl_job',ns)
    job(object(),{'captured_at':50,'title':'Test'},1,sitting)
    assert state['pending_change']
    assert not state['desc']
    assert not wm.picture()


def test_low_motion_still_gets_periodic_observation(sitting, monkeypatch):
    class Finished(BaseException): pass
    def sleep(_): raise Finished()
    state={'on':True,'generation':1,'vision_at':80,'pending_change':False}
    eyes=SimpleNamespace(title='Test',snap_view=lambda **kw:{'ok':True,'changed':False,'b64':'frame'})
    worker=Mock()
    monkeypatch.setitem(sys.modules,'interoception',SimpleNamespace(note_watch=lambda _:None))
    ns={'_WATCH':state,'_watch_lock':threading.Lock(),'_watch_vl_busy':[False],
        '_shutting_down':False,'_last_watch_vl_ts':80,'_screen':lambda:eyes,
        'time':SimpleNamespace(time=lambda:100.0,sleep=sleep),'CONFIG':SimpleNamespace(),
        'brain':SimpleNamespace(artificer=object()),'cognitive_lock':SimpleNamespace(locked=lambda:False),
        'threading':SimpleNamespace(Thread=worker),'_watch_vl_job':Mock(),'log':Mock()}
    with pytest.raises(Finished):extract('app.py','watch_watcher',ns)()
    worker.return_value.start.assert_called_once()


def test_native_title_reaches_memory_while_chat_delays_vision(sitting, monkeypatch):
    class Finished(BaseException): pass
    def sleep(_): raise Finished()
    state = {'on':True, 'generation':1, 'hwnd':0, 'vision_at':0}
    eyes = SimpleNamespace(title='New video title', snap_view=lambda **kw:
                           {'ok':True, 'changed':True, 'captured_at':time.time()})
    worker = Mock()
    monkeypatch.setitem(sys.modules, 'interoception', SimpleNamespace(note_watch=lambda _:None))
    ns = {'_WATCH':state, '_watch_lock':threading.Lock(), '_watch_vl_busy':[False],
          '_shutting_down':False, '_last_watch_vl_ts':0, '_screen':lambda:eyes,
          'time':SimpleNamespace(time=time.time, sleep=sleep), 'CONFIG':SimpleNamespace(),
          'brain':SimpleNamespace(artificer=object()), 'cognitive_lock':SimpleNamespace(locked=lambda:True),
          'threading':SimpleNamespace(Thread=worker), '_watch_vl_job':Mock(), 'log':Mock()}
    with pytest.raises(Finished): extract('app.py', 'watch_watcher', ns)()
    assert wm.read_source()['window_title'] == 'New video title'
    assert wm.snapshot()['title'] == 'Test window'
    worker.assert_not_called()


def test_old_audio_worker_does_not_consume_new_queue(monkeypatch):
    old_stop = threading.Event()
    old_stop.set()
    old_queue = queue.Queue()
    new_queue = queue.Queue()
    old_queue.put((['old'], 16000))
    new_queue.put((['new'], 16000))
    monkeypatch.setattr(wh, '_stop', threading.Event())
    monkeypatch.setattr(wh, '_q', new_queue)
    flush = Mock()
    monkeypatch.setattr(wh, '_flush', flush)
    wh._stt_worker(None, old_stop, old_queue, 'old-session')
    flush.assert_not_called()
    assert new_queue.qsize() == 1


def test_changed_frame_is_not_lost_while_chat_is_busy(sitting, monkeypatch):
    class Finished(BaseException):
        pass
    tick = [0]
    def sleep(_seconds):
        tick[0] += 1
        if tick[0] == 2:
            raise Finished()
    state = {'on':True, 'generation':1, 'vision_at':90, 'pending_change':False}
    eyes = SimpleNamespace(title='Test window', snap_view=lambda **kw:
                           {'ok':True,'changed':tick[0] == 0,'b64':'test'})
    worker = Mock()
    monkeypatch.setitem(sys.modules, 'interoception', SimpleNamespace(note_watch=lambda _:None))
    ns = {'_WATCH':state, '_watch_lock':threading.Lock(), '_watch_vl_busy':[False],
          '_shutting_down':False, '_last_watch_vl_ts':0, '_screen':lambda:eyes,
          'time':SimpleNamespace(time=lambda:100.0, sleep=sleep),
          'CONFIG':SimpleNamespace(), 'brain':SimpleNamespace(artificer=object()),
          'cognitive_lock':SimpleNamespace(locked=lambda:tick[0] == 0),
          'threading':SimpleNamespace(Thread=worker), '_watch_vl_job':Mock(), 'log':Mock()}
    watcher = extract('app.py', 'watch_watcher', ns)
    with pytest.raises(Finished):
        watcher()
    worker.assert_called_once()
    worker.return_value.start.assert_called_once()
