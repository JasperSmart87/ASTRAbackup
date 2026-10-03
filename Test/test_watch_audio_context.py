from watch_audio_context import recent_clips, context_description


def clip(text, at, **kwargs):
    return dict(text=text, at=at, **kwargs)


def test_subject_survives_many_short_clips_without_using_old_audio():
    rows = [clip('Stale discussion.', 30), clip('I would like to talk to those engineers.', 45)]
    rows += [clip(f'Following phrase {i}.', 50+i*4) for i in range(12)]
    result = recent_clips({'heard':rows}, 100)
    assert result[0]['text'] == 'I would like to talk to those engineers.'
    assert result == rows[1:]
    assert rows[0]['text'] == 'Stale discussion.'  # archive not changed


def test_budget_drops_whole_old_clips_and_keeps_exact_words():
    rows = [clip('Old words.', 80), clip('not 3.5, but', 85), clip('perhaps 4', 90)]
    assert recent_clips({'heard':rows}, 100, max_chars=21) == rows[-2:]
    assert recent_clips({'heard':rows}, 100, max_clips=1) == rows[-1:]


def test_new_process_cannot_use_previous_process_audio():
    old = {'pid':4, 'created':1, 'root_pid':2, 'mode':'selected_application'}
    new = {**old, 'created':2}
    rows = [clip('Earlier source.', 90, source=old), clip('Current source.', 95, source=new)]
    assert recent_clips({'heard':rows, 'audio_source':new}, 100) == rows[-1:]


def test_missing_source_metadata_is_not_guessed_and_events_stay_typed():
    rows = [clip('[laughter]', 91, kind='sound_event'), clip('QEC', 95)]
    assert recent_clips({'heard':rows}, 100) == rows
    assert 'source' not in rows[-1]
    assert context_description(rows, 100)['oldest_clip_age_seconds'] == 9


def test_empty_old_and_future_clips_do_not_become_current_evidence():
    assert recent_clips({'heard':[clip('old', 1), clip('future', 101), clip('', 95)]}, 100) == []
