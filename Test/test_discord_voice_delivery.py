"""Authenticated playback evidence, using the actual skill book in a temporary root."""
import json
import time

import pytest

from Test.test_discord_voice_api import voice, post


@pytest.fixture
def delivery(voice, monkeypatch):
    import skills
    monkeypatch.setattr(skills, '_ROOT', str(voice[5]))
    monkeypatch.setattr(skills, 'PATH', str(voice[5] / 'skills.json'))
    result = post(voice)
    assert result.status_code == 200
    assert skills.get('speak_short').get('n_observed', 0) == 0
    body = {'session_id': voice[1]['session_id'], 'turn_id': voice[1]['turn_id'],
            'text': result.json['spoken_reply'], 'delivery_status': 'finished',
            'finished': True, 'audio_frames': 50, 'seconds': 1.0}
    return voice, body


def deliver(fixture, **over):
    voice, body = fixture
    return voice[0].post('/api/discord/voice/delivery', json={**body, **over}, headers=voice[2])


def test_generation_is_not_practice_and_real_completion_is_once_only(delivery):
    import skills
    first = deliver(delivery)
    assert first.status_code == 200 and first.json['accepted']
    assert first.json['learning']['executed_attempt'] is False
    assert deliver(delivery).json == first.json
    learned = skills.get('speak_short')
    assert learned['n_observed'] == 1
    assert learned['n_ok'] == learned['n_try'] == 0
    assert len(learned['speech_receipt_ids']) == 1
    assert learned['stage'] == 'cognitive'


@pytest.mark.parametrize('over', [
    {'finished': False}, {'finished': 1}, {'delivery_status': 'pending'},
    {'audio_frames': 0}, {'audio_frames': True}, {'audio_frames': 1501},
    {'seconds': 0}, {'seconds': True}, {'seconds': float('nan')},
    {'seconds': float('inf')}, {'seconds': 31},
])
def test_missing_failed_or_nonfinite_playback_does_not_change_skills(delivery, over):
    import skills
    assert deliver(delivery, **over).status_code == 400
    assert skills.get('speak_short').get('n_observed', 0) == 0


@pytest.mark.parametrize('over', [{'text': 'I made this up.'}, {'turn_id': 'never_generated'}])
def test_receipt_must_match_the_approved_turn(delivery, over):
    import skills
    assert deliver(delivery, **over).status_code == 409
    assert skills.get('speak_short').get('n_observed', 0) == 0


def test_expired_call_and_cross_origin_cannot_claim_learning(delivery):
    from discord_voice_state import write
    import skills
    voice, body = delivery
    assert voice[0].post('/api/discord/voice/delivery', json=body,
                         headers={**voice[2], 'Origin': 'https://example.org'}).status_code == 403
    write({**voice[6], 'session_id': 'ended', 'ts': time.time()}, root=voice[5])
    assert deliver(delivery).status_code == 403
    assert skills.get('speak_short').get('n_observed', 0) == 0


def test_accepted_receipt_cannot_change_afterward(delivery):
    assert deliver(delivery).status_code == 200
    assert deliver(delivery, audio_frames=51).status_code == 409


def test_persistence_failure_is_retryable_without_false_credit(delivery, monkeypatch):
    import skills
    original = skills._save
    def unavailable(*args, **kw):
        raise OSError('fixture only')
    monkeypatch.setattr(skills, '_save', unavailable)
    assert deliver(delivery).status_code == 503
    assert skills.get('speak_short').get('n_observed', 0) == 0
    monkeypatch.setattr(skills, '_save', original)
    assert deliver(delivery).status_code == 200
    assert skills.get('speak_short')['n_observed'] == 1


def test_canonical_speech_cleanup_is_shared_without_audio_dependencies():
    from discord_voice_text import cap_reply
    from astra_voice.tts_source import cap_reply as audio_cap
    text = '**Dr. Smith** said hello. Read https://example.org next. A third sentence.'
    assert cap_reply is audio_cap
    assert cap_reply(text) == 'Dr. Smith said hello. Read a link next.'
