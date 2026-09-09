import json
import watch_memory as wm
import memory_agent


def test_conversation_does_not_use_publisher_title_as_scene_evidence(monkeypatch):
    packet={'active':True,'current_window_title':'Secret NASA breakthrough',
            'title_source':'publisher',
            'recent_visual_sequence':[{'window_title':'Earlier advert','description':'A green bottle.'},
                {'window_title':'Secret NASA breakthrough','description':'A person holds a box.'}],
            'audio_transcripts':[{'text':'We measured a small force.'}]}
    # live_evidence constructs a fresh packet on each real call.
    monkeypatch.setattr(wm,'live_evidence',lambda:json.loads(json.dumps(packet)))
    evidence=wm.conversation_evidence()
    assert 'NASA' not in json.dumps(evidence) and 'Earlier advert' not in json.dumps(evidence)
    assert [s['source_segment'] for s in evidence['recent_visual_sequence']] == [1,2]
    assert evidence['audio_transcripts'] == packet['audio_transcripts']
    assert evidence['recent_visual_sequence'][1]['description'] == 'A person holds a box.'


def test_model_can_read_exact_source_without_write_or_identity_claim(monkeypatch):
    monkeypatch.setattr(wm,'snapshot',lambda:{'title':'Publisher calls this a NASA breakthrough','hwnd':42})
    result=memory_agent.execute({'action':'read_watch_source'},'What video is this?')
    assert result['window_title']=='Publisher calls this a NASA breakthrough'
    assert result['hwnd']==42
    assert not result['verified_speaker_identity'] and not result['verified_claims']
