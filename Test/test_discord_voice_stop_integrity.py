"""Actual local IPC/Flask controls and receipt validation in temporary roots."""
import time

import pytest

import discord_voice_state as state
from Test.test_discord_voice_api import voice, post
from Test.test_discord_voice_delivery import delivery, deliver


def test_queued_stop_revokes_turn_before_heartbeat(voice):
    client, body, headers, calls, _, root, runtime = voice
    assert state.authenticated(headers['X-Astra-Voice'], body['session_id'], root=root)
    assert client.post('/api/discord/voice/stop').json['queued']
    assert not state.authenticated(headers['X-Astra-Voice'], body['session_id'], root=root)
    assert post(voice).status_code == 403
    assert calls == []
    assert state.take_stop(body['session_id'], root=root)


@pytest.mark.parametrize('phase', ['preparing', 'stopping', 'failed', 'offline'])
def test_retained_connection_cannot_authorize_inactive_call(voice, phase):
    root, runtime = voice[5], voice[6]
    state.write({**runtime, 'phase': phase}, root=root)
    assert post(voice).status_code == 403
    assert not voice[3]


def test_other_call_or_stale_stop_does_not_revoke_current_call(voice):
    token, session, root = voice[2]['X-Astra-Voice'], voice[1]['session_id'], voice[5]
    state.write({'action': 'stop', 'session_id': 'old', 'ts': time.time()}, 'control.json', root=root)
    assert state.authenticated(token, session, root=root)
    state.write({'action': 'stop', 'session_id': session, 'ts': time.time()-11}, 'control.json', root=root)
    assert state.authenticated(token, session, root=root)


@pytest.mark.parametrize('seconds', [.02, 2.0])
def test_playback_seconds_must_match_real_twenty_ms_frame_count(delivery, seconds):
    import skills
    assert deliver(delivery, seconds=seconds).status_code == 400
    assert skills.get('speak_short').get('n_observed', 0) == 0
