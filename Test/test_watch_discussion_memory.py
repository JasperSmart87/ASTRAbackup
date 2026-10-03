import watch_memory
import memory_catalog
import time


def test_discussion_adds_subject_layer_to_working_memory(monkeypatch):
    sessions = [
        {'id': 'a', 'title': 'River Lanterns', 'current_window_title': 'River Lanterns'},
        {'id': 'b', 'title': 'Moon Garden', 'current_window_title': 'Moon Garden'},
        {'id': 'c', 'title': 'Forest Birds', 'current_window_title': 'Forest Birds'},
    ]
    monkeypatch.setattr(watch_memory, 'events', lambda limit=8: sessions)
    monkeypatch.setattr(watch_memory, '_find_session',
                        lambda text: next((s for s in sessions if s['title'].lower() in text.lower()), None))

    class Vessel:
        def __init__(self):
            self.working_memory = []
            self.saved = []

        def add_memory(self, content, **metadata):
            self.working_memory.insert(0, content)
            self.saved.append((content, metadata))
            return str(len(self.saved))

    vessel = Vessel()
    watch_memory.remember_discussion(vessel, 'In the River Lanterns video, why did she leave?',
                                     'I think she left after the storm.', speaker='Jasper')
    watch_memory.remember_discussion(vessel, 'Was that decision fair?',
                                     'We discussed whether it was fair.', speaker='Jasper',
                                     previous='In the River Lanterns video, why did she leave?')
    assert len(vessel.working_memory) == 2
    assert all(meta['watch_session_id'] == 'a' and meta['status'] == 'INCONCLUSIVE'
               and meta['kind'] == 'watch_discussion' for _, meta in vessel.saved)
    assert 'Jasper said:' in vessel.working_memory[0]
    assert 'Astra replied:' in vessel.working_memory[0]
    assert watch_memory.remember_discussion(vessel, 'How is the weather?', 'It is mild.') is None
    assert len(vessel.saved) == 2


def test_discussion_layers_survive_buffer_rotation_and_stay_separate_from_video(monkeypatch, tmp_path):
    import watch_timeline

    monkeypatch.setattr(memory_catalog, 'PATH', tmp_path / 'catalog.sqlite3')
    monkeypatch.setattr(watch_memory, 'EVENTS_PATH', str(tmp_path / 'events.jsonl'))
    monkeypatch.setattr(watch_memory, 'conversation_evidence', lambda: {'active': False})
    sessions = [
        {'id': 'a', 'title': 'River Lanterns', 'current_window_title': 'River Lanterns', 'started': 1},
        {'id': 'b', 'title': 'Moon Garden', 'current_window_title': 'Moon Garden', 'started': 2},
    ]
    monkeypatch.setattr(watch_memory, 'events', lambda limit=8: sessions)
    watch_timeline.append('a', {'kind': 'visual_sequence', 'at': 1,
                                'text': 'A woman walks away after a storm.'})

    class Vessel:
        def __init__(self):
            self._working_records = []

        def add_memory(self, content, **metadata):
            metadata['timestamp'] = time.time()
            identity = str(len(self._working_records) + 1)
            memory_catalog.capture('vessel', identity, metadata, content)
            self._working_records.insert(0, {'id': identity, 'metadata': metadata,
                                             'document': content})
            return identity

    vessel = Vessel()
    first = 'In the River Lanterns video, why did she leave?'
    second = 'Was that decision fair?'
    third = 'What did he say then?'
    assert watch_memory.remember_discussion(vessel, first, 'I think it was because of the storm.',
                                            speaker='Jasper')
    assert watch_memory.remember_discussion(vessel, second, 'We were unsure.',
                                            speaker='Jasper', previous=first)
    assert watch_memory.remember_discussion(vessel, third, 'I could not tell from the footage.',
                                            speaker='Jasper', previous=second)
    vessel._working_records.clear()  # The durable layers must outlive the working buffer.

    result = watch_memory.read_history(session_id='a')
    assert len(result['discussion_layers']) == 3
    assert result['discussion_layers'][-1]['question'] == third
    assert result['discussion_layers'][0]['speaker'] == 'Jasper'
    assert all(layer['source'] == 'recorded conversation' for layer in result['discussion_layers'])
    assert 'walks away' in result['narrative']['timeline'][0]['text']
    assert 'because of the storm' not in result['narrative']['timeline'][0]['text']
    assert watch_memory.discussion_layers('b') == []

    packet = watch_memory.context_for_question('Tell me about the River Lanterns video')
    assert len(packet['requested_record']['discussion_layers']) == 3
    assert 'recorded conversations' in packet['requested_record']['discussion_guidance']
    subject_only = watch_memory.context_for_question('What did we discuss about River Lanterns?')
    assert len(subject_only['requested_record']['discussion_layers']) == 3


def test_single_word_title_can_select_its_discussion_without_video_word(monkeypatch):
    monkeypatch.setattr(watch_memory, 'events', lambda limit=8: [
        {'id': 'one', 'title': 'Coco - YouTube', 'current_window_title': 'Coco - YouTube'},
        {'id': 'two', 'title': 'Other Film', 'current_window_title': 'Other Film'},
    ])
    assert watch_memory.discussion_session('What did we say about Coco?')['id'] == 'one'
    assert watch_memory.discussion_session('What is on YouTube?') is None


def test_latest_watch_language_selects_the_saved_video(monkeypatch):
    sessions = [{'id': 'latest', 'title': 'Ara - YouTube',
                 'current_window_title': 'Ara - YouTube',
                 'started': time.time() - 30, 'ended': time.time() - 5}]
    monkeypatch.setattr(watch_memory, 'events', lambda limit=8: sessions[:limit])
    assert watch_memory._find_session('what did we think about what we just watched?')['id'] == 'latest'
    assert watch_memory.discussion_session('but you saw it, so what do you think?')['id'] == 'latest'
