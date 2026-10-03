import base64
import io
from types import SimpleNamespace
from unittest.mock import Mock
from PIL import Image
import watch_memory as wm
import watch_timeline as timeline
from watch_sequence import FrameSequence


def test_buffer_orders_frames_and_exposes_dropped_capture():
    buffer=FrameSequence(capacity=4)
    for t in range(6):buffer.add({'ok':True,'b64':str(t),'captured_at':t,'title':'A'},'session')
    clip=buffer.take('session','A')
    assert [f['at'] for f in clip['frames']]==[2,4,5]
    assert clip['discarded_frames']==2 and clip['captured_frames']==4
    buffer.add({'ok':True,'b64':'x','captured_at':7,'title':'B'},'session')
    assert not buffer.take('session','A')
    assert buffer.take('session','B')['frames'][0]['at']==7


def test_sequence_is_saved_with_images_and_recalled_after_stop(monkeypatch,tmp_path):
    import watch_observation as observation
    import memory_agent
    monkeypatch.setattr(wm,'EVENTS_PATH',str(tmp_path/'events.jsonl'))
    monkeypatch.setattr(wm,'LIVE_PATH',str(tmp_path/'live.json'))
    monkeypatch.setattr(wm,'_session',None)
    wm.start('Video');sid=wm.session_id()
    frames=[]
    for t,color in enumerate(['red','green','blue']):
        out=io.BytesIO();Image.new('RGB',(32,32),color).save(out,format='JPEG')
        frames.append({'at':100+t,'b64':base64.b64encode(out.getvalue()).decode()})
    model=Mock(side_effect=['Red fills the view.', 'Green fills the view.', 'Blue fills the view.'])
    shot={'ok':True,'b64':frames[-1]['b64'],'title':'Video','captured_at':102,
          'sequence':{'frames':frames,'start':100,'end':102,'captured_frames':30,'discarded_frames':0}}
    result=observation.describe(SimpleNamespace(llm=SimpleNamespace(vision=model)),shot,sid)
    assert 'Blue fills the view.' in result
    assert [call.args[1]['captured_at'][0] for call in model.call_args_list]==[100,101,102]
    assert len(wm.snapshot()['looks'])==3
    wm.note_heard('A spoken line',{'captured_at':101},expected_session=sid)
    wm.stop()
    recalled=memory_agent.execute({'action':'read_watch_history'},'What happened?')
    assert recalled['found'] and not recalled['active']
    assert [r['kind'] for r in recalled['events']]==['visual_sequence','audio']
    assert timeline.read(sid)['events'][0]['analysed_frames']==3
    assert wm.events(1)[0]['n_looks']==1
    assert recalled['session_overview']['total_visual_sequences']==1
    for frame in timeline.read(sid)['events'][0]['frames']:
        assert (timeline.folder(sid)/frame['file']).exists()


def test_timeline_middle_survives_and_pages(monkeypatch,tmp_path):
    monkeypatch.setattr(wm,'EVENTS_PATH',str(tmp_path/'events.jsonl'))
    for n in range(80):timeline.append('session',{'at':n,'text':str(n),'kind':'visual_sequence'})
    page=timeline.read('session',offset=36)
    assert page['events'][0]['text']=='36'
    assert page['total_events']==80 and page['next_offset']==48


def test_recall_overview_contains_story_dialogue_beyond_first_page(monkeypatch,tmp_path):
    monkeypatch.setattr(wm,'EVENTS_PATH',str(tmp_path/'events.jsonl'))
    monkeypatch.setattr(wm,'LIVE_PATH',str(tmp_path/'live.json'))
    monkeypatch.setattr(wm,'_session',None)
    wm.start('Story');sid=wm.session_id()
    for n in range(20):
        timeline.append(sid,{'kind':'audio','audio_kind':'transcript','at':n,'text':'later event '+str(n)})
    wm.stop()
    result=wm.read_history()
    assert 'later event 19' in result['recorded_dialogue']
    assert result['dialogue_excerpt_complete']
    assert result['next_offset']==6


def test_long_saved_dialogue_is_not_reported_as_empty(monkeypatch,tmp_path):
    monkeypatch.setattr(wm,'EVENTS_PATH',str(tmp_path/'events.jsonl'))
    monkeypatch.setattr(wm,'LIVE_PATH',str(tmp_path/'live.json'))
    monkeypatch.setattr(wm,'_session',None)
    wm.start('Long Story')
    for n in range(300):
        timeline.append(wm.session_id(), {'kind':'audio','audio_kind':'transcript',
                                          'at':n,'text':f'Line {n}: the conversation continues.'})
    wm.stop()
    result = wm.read_history()
    assert result['recorded_dialogue']
    assert result['recorded_dialogue_chars'] > 10000
    assert not result['dialogue_excerpt_complete']
    assert 'Line 0:' in result['recorded_dialogue']
    assert 'Line 299:' in result['recorded_dialogue']


def test_sequence_frames_preserve_vertical_alignment():
    from watch_observation import frame_payload
    import numpy as np
    frames=[]
    for i,x in enumerate([80,256,432]):
        image=Image.new('RGB',(512,288),'white')
        from PIL import ImageDraw
        ImageDraw.Draw(image).ellipse((x-35,109,x+35,179),fill='red')
        out=io.BytesIO();image.save(out,format='JPEG')
        frames.append({'b64':base64.b64encode(out.getvalue()).decode(),'at':i})
    payload=frame_payload({'sequence':{'frames':frames}})
    centres=[]
    for image in payload['images']:
        panel=np.array(Image.open(io.BytesIO(base64.b64decode(image)))).astype(float)
        y,x=np.where((panel[:,:,0]>180)&(panel[:,:,1]<80)&(panel[:,:,2]<80))
        centres.append((x.mean(),y.mean()))
    assert centres[0][0]<centres[1][0]<centres[2][0]
    assert max(y for x,y in centres)-min(y for x,y in centres)<1
