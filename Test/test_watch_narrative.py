import base64
import io
import json
from PIL import Image
import watch_narrative as narrative
import watch_memory as wm
from watch_sequence import FrameSequence


def audio(at, text):
    return {'kind':'audio','audio_kind':'transcript','at':at,'text':text}


def test_fragmented_speech_survives_repeated_visual_captions():
    rows=[]
    for i in range(117):
        rows.append(audio(i*4, f'Fragment {i}: this is a connected part of the dialogue.'))
        if i%2==0:
            rows.append({'kind':'visual_observation','at':i*4+.1,'text':'Repeated browser interface. '*10})
    rows.append({'kind':'visual_observation','at':600,'text':'A silent browser window.'})
    packet=narrative.build(rows,'tell me about the video you just watched')
    assert packet['coverage']['all_recorded_dialogue_in_context']
    assert sum(u['channel']=='dialogue' for u in packet['timeline'])==117
    assert packet['coverage']['video_ending_observed'] is None
    assert 'not missing capture' in packet['coverage']['omissions_are']


def test_audio_source_changes_remain_separate_from_context_omissions():
    event={'kind':'audio_source_change','at':9,'current':{'status':'unavailable'}}
    packet=narrative.build([audio(1,'Goodbye.'),event])
    assert packet['capture_events']==[event]


def test_three_saved_videos_can_be_recalled_by_subject_without_mixing(monkeypatch):
    import watch_timeline
    import watch_memory
    sessions=[{'id':'watch-ocean','title':'Ocean documentary','started':1,'ended':2},
              {'id':'watch-cooking','title':'Rice cooking lesson','started':3,'ended':4},
              {'id':'watch-anime','title':'Witch Hat Atelier','started':5,'ended':6}]
    records={'watch-ocean':[audio(1,'The whale dives beneath the reef.')],
             'watch-cooking':[audio(3,'The cook rinses rice and boils it.')],
             'watch-anime':[audio(5,'Coco learns a magic spell.')],}
    monkeypatch.setattr(watch_memory,'events',lambda limit=8:list(reversed(sessions))[:limit])
    monkeypatch.setattr(watch_timeline,'all_events',lambda sid:records[sid])
    monkeypatch.setattr(watch_timeline,'read',lambda sid,offset=0,limit=6:
                        {'session_id':sid,'events':records[sid], 'total_events':len(records[sid]),'next_offset':None})
    for subject,sid in [('whale','watch-ocean'),('rice','watch-cooking'),('Coco','watch-anime')]:
        result=watch_memory.read_history(question='What happened with '+subject+' in the video?')
        assert result['session_id']==sid
        assert result['narrative']['timeline'][0]['text']==records[sid][0]['text']
    assert not watch_memory.read_history(question='Tell me about the video with a person')['found']
    assert watch_memory.read_history(question='the video you just watched')['session_id']=='watch-anime'


def test_short_story_keeps_late_correction_and_channels_in_order():
    rows = [audio(2, 'I will burn the letter.'),
            {'kind':'visual_sequence','at':1,'text':
             'Frame 1 at +0.00s: A sealed letter on a table.\n'
             'Frame 2 at +3.00s: The letter is intact inside a drawer.'},
            audio(5, 'I changed my mind. I kept it.')]
    packet = narrative.build(rows, 'Did she burn the letter in the video?')
    assert [x['seconds'] for x in packet['timeline']] == [0, 1, 3, 4]
    assert [x['channel'] for x in packet['timeline']] == ['visual','dialogue','visual','dialogue']
    assert packet['coverage']['complete_record_in_context']
    assert packet['timeline'][-1]['text'].endswith('I kept it.')


def test_long_story_retrieves_middle_event_and_ending_after_old_cutoff():
    rows = [audio(i, f'They pass milestone {i}. '+'The group walks along the road and talks about the weather. '*7) for i in range(90)]
    rows[44] = audio(44, 'The brass key was hidden inside the flour jar, not stolen by the visitor.')
    rows[-1] = audio(89, 'Finally they returned the key and cancelled the accusation.')
    packet = narrative.build(rows, 'Where was the brass key in the video?', budget=6500)
    text = ' '.join(x['text'] for x in packet['timeline'])
    assert 'flour jar' in text and 'cancelled the accusation' in text
    assert not packet['coverage']['complete_record_in_context']
    assert packet['coverage']['omitted_range_count'] > 0
    assert packet['timeline'][-1]['seconds'] == 89


def test_evidence_references_stay_stable_when_late_audio_arrives():
    row = audio(10, 'The parcel was returned.')
    before = narrative.sources([row])[0]['ref']
    after = narrative.sources([audio(1,'Earlier speech.'),row])[1]['ref']
    assert before == after


def test_rolling_audio_fragments_are_joined_without_duplicate_boundary_words():
    rows = [
        {**audio(1, 'I actually feel lo'), 'watch_session_id': 's'},
        {**audio(3, 'loyalty and sadness.'), 'watch_session_id': 's'},
    ]
    units = narrative.sources(rows)
    assert len(units) == 1
    assert units[0]['text'] == 'I actually feel loyalty and sadness.'
    assert units[0]['fragment_count'] == 2


def test_long_dialogue_excerpt_keeps_opening_and_latest_lines_with_marker():
    rows = [audio(i, f'Line {i}: this is part of the watched conversation.') for i in range(120)]
    excerpt = narrative.dialogue_excerpt(rows, max_chars=900)
    assert len(excerpt) <= 900
    assert 'Line 0:' in excerpt
    assert 'Line 119:' in excerpt
    assert 'middle dialogue omitted' in excerpt


def test_replayed_video_ends_with_latest_viewing_and_compact_timebase():
    rows = [
        {**audio(100, 'Earlier viewing ended halfway.'),
         'watch_session_id': 'old', 'viewing_number': 1, 'viewing_started': 100},
        {**audio(1000, 'Latest viewing ended completely.'),
         'watch_session_id': 'new', 'viewing_number': 2, 'viewing_started': 990},
    ]
    packet = narrative.build(rows, 'tell me how the video ended')
    assert packet['timeline'][-1]['text'] == 'Latest viewing ended completely.'
    assert packet['coverage']['recorded_span_seconds'] < 20
    assert 'viewing order' in packet['coverage']['timebase']


def test_replayed_consensus_can_correct_one_latest_asr_misread():
    rows = [
        {**audio(100, "Here's my last word."),
         'watch_session_id': 'old-a', 'viewing_number': 1,
         'viewing_started': 90, 'viewing_elapsed_seconds': 10},
        {**audio(200, "Here's my last word."),
         'watch_session_id': 'old-b', 'viewing_number': 2,
         'viewing_started': 190, 'viewing_elapsed_seconds': 10},
        {**audio(300, 'years my last word.'),
         'watch_session_id': 'latest', 'viewing_number': 3,
         'viewing_started': 290, 'viewing_elapsed_seconds': 10},
    ]
    packet = narrative.build(rows, 'what was said at the end?')
    latest = packet['timeline'][-1]
    assert latest['text'] == "Here's my last word."
    assert latest['raw_text'] == 'years my last word.'
    assert latest['replay_consensus']


def test_broad_recap_keeps_distinct_middle_event_without_question_keywords():
    rows = [audio(i,'The travellers walk beside fields. The sky is grey. '*12) for i in range(70)]
    rows[35] = audio(35,'A guard accuses a visitor of theft. The courier finds the brass key in a flour jar.')
    packet = narrative.build(rows,'Summarise the video in four sentences.',budget=6000)
    assert any('flour jar' in item['text'] for item in packet['timeline'])


def test_repeated_dialogue_keeps_timing_and_does_not_swallow_intervening_event():
    rows=[audio(1,'The road is quiet.'),audio(2,'The road is quiet.'),
          audio(3,'A guard accuses a visitor.'),audio(4,'The road is quiet.')]
    packet=narrative.build(rows)
    assert len(packet['timeline'])==3
    assert packet['timeline'][0]['repeat_seconds']==[1.0]
    assert packet['timeline'][1]['text']=='A guard accuses a visitor.'
    assert packet['coverage']['represented_source_units']==4
    assert packet['coverage']['complete_record_in_context']
    assert narrative.build([audio(1,'Same.'),audio(50,'Same.')])['coverage']['recorded_span_seconds']==49


def test_full_transcript_is_saved_before_live_caption_limit(monkeypatch,tmp_path):
    monkeypatch.setattr(wm,'EVENTS_PATH',str(tmp_path/'events.jsonl'))
    monkeypatch.setattr(wm,'LIVE_PATH',str(tmp_path/'live.json'))
    monkeypatch.setattr(wm,'_session',None)
    wm.start('Story')
    text = 'A long speech with background details. '*30 + 'But the rescue was cancelled.'
    wm.note_heard(text, {'captured_at':10})
    wm.stop()
    history = wm.read_history(question='Was the rescue completed?')
    assert 'rescue was cancelled' in ' '.join(x['text'] for x in history['narrative']['timeline'])


def test_live_questions_can_read_the_beginning_not_only_latest_picture(monkeypatch,tmp_path):
    monkeypatch.setattr(wm,'EVENTS_PATH',str(tmp_path/'events.jsonl'))
    monkeypatch.setattr(wm,'LIVE_PATH',str(tmp_path/'live.json'))
    monkeypatch.setattr(wm,'_session',None)
    wm.start('Story')
    wm.note_heard('At first the courier wanted to return the parcel.',{'captured_at':10})
    packet = wm.context_for_question('Why did the courier leave in the video?')
    assert packet['requested_record']['active']
    assert 'return the parcel' in packet['requested_record']['timeline'][0]['text']


def test_brief_scene_between_temporal_samples_is_kept():
    buffer = FrameSequence()
    for i in range(11):
        out = io.BytesIO()
        Image.new('RGB',(64,64),'red' if i == 2 else 'white').save(out,format='JPEG')
        buffer.add({'ok':True,'b64':base64.b64encode(out.getvalue()).decode(),
                    'captured_at':i,'title':'story'},'session')
    sequence = buffer.take('session','story')
    assert 2 in [frame['at'] for frame in sequence['frames']]
    assert [frame['at'] for frame in sequence['frames']] == sorted(frame['at'] for frame in sequence['frames'])
    assert len(sequence['frames']) <= 5


def test_gaps_are_evidence_not_invented_transitions():
    packet = narrative.build([audio(1,'I will enter the house.'),
            {'kind':'gap','at':2,'reason':'Vision unavailable.'},
            audio(4,'I am outside again.')])
    assert packet['timeline'][1]['channel'] == 'gap'
    assert 'do not prove a cause' in packet['guidance']


def test_audio_gaps_are_explicit_and_not_bridged():
    packet = narrative.build([
        audio(1, 'She says I will leave.'),
        {'kind': 'audio_gap', 'at': 2, 'end': 6, 'duration_s': 4,
         'reason': 'No reliable transcript was captured in this interval.'},
        audio(7, 'The door is closed.'),
    ])
    assert packet['timeline'][1]['channel'] == 'gap'
    assert packet['coverage']['audio_gaps']['count'] == 1
    assert packet['coverage']['audio_gaps']['seconds'] == 4
    assert 'audio-gap entries' in packet['guidance'].lower()


def test_prompt_view_bounds_large_watch_record_but_keeps_endpoints():
    rows = [audio(i, f'Dialogue fragment {i} explains the changing plan.') for i in range(40)]
    packet = narrative.build(rows, budget=12000)
    compact = narrative.prompt_view(packet, max_chars=6000)
    assert len(json.dumps(compact, ensure_ascii=False, separators=(',', ':'))) <= 6000
    assert compact['timeline'][0]['text'].startswith('Dialogue fragment 0')
    assert compact['timeline'][-1]['text'].startswith('Dialogue fragment 39')
    assert compact['prompt_omissions']['omitted_timeline_units'] > 0


def test_followup_uses_same_speakers_topic_and_not_astras_previous_claim():
    dialogue = {'exchanges':[{'from':'Jasper','at':100,'said':'What happened in the video?',
                            'astra_replied':'Invented unsupported cause.'}]}
    query = narrative.followup_query('Why did she do that?',dialogue,'Jasper',110)
    assert 'video' in query and 'Invented' not in query
    assert narrative.followup_query('Why did she do that?',dialogue,'Other',110) == 'Why did she do that?'
    assert narrative.followup_query('Why did she do that?',dialogue,'Jasper',900) == 'Why did she do that?'


def test_question_rechecks_saved_pixels_without_overwriting_observation(monkeypatch,tmp_path):
    from unittest.mock import Mock
    import watch_timeline
    monkeypatch.setattr(wm,'EVENTS_PATH',str(tmp_path/'events.jsonl'))
    out=io.BytesIO(); Image.new('RGB',(32,32),'red').save(out,format='JPEG')
    frame={'at':10,'b64':base64.b64encode(out.getvalue()).decode()}
    row=watch_timeline.append('story',{'kind':'visual_sequence','at':10,
                             'text':'Frame 1 at +0.00s: A vague shape.'},[frame])
    evidence={**narrative.build([row]),'session_id':'story'}
    model=Mock();model.vision.return_value='A red square.'
    result=narrative.reinspect(model,evidence,'What is visible?')
    assert result['frame_rechecks'][0]['description']=='A red square.'
    assert result['timeline'][0]['text']=='A vague shape.'
    assert model.vision.call_args.args[1]['images']==[frame['b64']]
    assert watch_timeline.all_events('story')[0]['text'].endswith('A vague shape.')


def test_frame_recheck_cannot_read_a_path_outside_record(monkeypatch,tmp_path):
    from unittest.mock import Mock
    monkeypatch.setattr(wm,'EVENTS_PATH',str(tmp_path/'events.jsonl'))
    model=Mock()
    evidence={'session_id':'story','timeline':[{'frame_file':'../private.jpg','ref':'x','seconds':0}]}
    result=narrative.reinspect(model,evidence,'Who is visible?')
    model.vision.assert_not_called()
    assert result['frame_rechecks']==[]


def test_speech_about_an_image_is_not_visual_evidence():
    evidence=narrative.build([audio(1,'In the image the door is open.')])
    assert 'ONLY recorded speech' in narrative.modality_hint(evidence)


def test_find_inside_a_story_question_does_not_turn_it_into_an_action(monkeypatch):
    from unittest.mock import Mock
    import memory_agent
    monkeypatch.setattr(wm,'context_for_question',lambda q:{'requested_record':{
        'timeline':[{'channel':'dialogue','text':'The key was in a jar.'}]}})
    model=Mock();model.query.return_value='The key was in a jar.'
    answer,_=memory_agent.run(model,'Where did they find the key in the video?')
    model.query_tools.assert_not_called()
    assert 'jar' in answer


def test_review_failure_does_not_erase_completed_source_answer():
    from unittest.mock import Mock
    from llm import OFFLINE_REPLY
    model=Mock(); model.query.return_value=OFFLINE_REPLY
    original='The letter stayed in the drawer.\nDONE'
    assert narrative.review_answer(model,'What happened?','Recorded evidence',original)==original


def test_stop_saves_buffered_ending_before_background_description(monkeypatch,tmp_path):
    from types import SimpleNamespace
    from unittest.mock import Mock
    import watch_sequence
    import watch_timeline
    monkeypatch.setattr(wm,'EVENTS_PATH',str(tmp_path/'events.jsonl'))
    monkeypatch.setattr(wm,'LIVE_PATH',str(tmp_path/'live.json'))
    monkeypatch.setattr(wm,'_session',None)
    monkeypatch.setattr(watch_sequence,'buffer',FrameSequence())
    queued=[]
    monkeypatch.setattr(watch_sequence.threading,'Thread',lambda **kw:SimpleNamespace(start=lambda:queued.append(kw['target'])))
    wm.start('Ending');sid=wm.session_id()
    out=io.BytesIO();Image.new('RGB',(32,32),'blue').save(out,format='JPEG')
    frame={'ok':True,'title':'Ending','captured_at':10,'b64':base64.b64encode(out.getvalue()).decode()}
    watch_sequence.buffer.add(frame,sid)
    wm.stop()
    art=SimpleNamespace(llm=SimpleNamespace(vision=Mock(return_value='The door is closed.')))
    assert watch_sequence.finish(sid,'Ending',art)
    pending=narrative.build(watch_timeline.all_events(sid))
    assert pending['timeline'][0]['channel']=='gap'
    assert pending['timeline'][0]['frame_file']
    wm.start('Different video')
    queued[0]()
    complete=narrative.build(watch_timeline.all_events(sid))
    assert complete['timeline'][0]['text']=='The door is closed.'
    assert complete['timeline'][0]['channel']=='visual'
    assert wm.snapshot()['looks']==[]
    assert not watch_sequence.finish(sid,'Ending',art)

