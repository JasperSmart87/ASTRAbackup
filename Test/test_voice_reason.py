"""ASTRA_VOICE_REASON (default 1; 0 = earlier prompt/schema, no empty-reason note).

Disposable stores only; no Discord SDK, model or transport.
"""
import json
import logging

import pytest

import daily_agenda
import daily_tools
import discord_voice_choice as voice
from test_native_voice_choice_integration import room, decision_model  # noqa: F401
import turn_journal

OWNER = {'id': '4008', 'display_name': 'Jaspie'}
OTHER = {'id': '33', 'display_name': 'Other person'}


@pytest.fixture
def owner_book(monkeypatch):
    import people
    book = {'Jasper': {}, 'Jaspie': {'kind': 'discord', 'platform_ids': {'discord': '4008'}},
            'Jaspie (5905)': {'kind': 'discord', 'platform_ids': {'discord': '5905'}},
            'Morgan': {}, 'mesx7235': {'kind': 'discord', 'platform_ids': {'discord': '7235'}, 'same_as': 'Morgan'}}
    monkeypatch.setattr(people, '_load', lambda: json.loads(json.dumps(book)))
    monkeypatch.delenv('ASTRA_OWNER_DISCORD_IDS', raising=False)
    monkeypatch.delenv('ASTRA_OWNER_NAMES', raising=False)
    return book


@pytest.mark.parametrize('switch', ['1', '0'])
def test_prompt_asks_for_a_reason(room, owner_book, monkeypatch, switch):
    monkeypatch.setenv('ASTRA_VOICE_OWNER_INVITE', '1')
    monkeypatch.setenv('ASTRA_VOICE_REASON', switch)
    room.publish(humans=[OWNER, OTHER])
    brain = decision_model('later', seconds=120)
    daily_agenda.step(brain, allow_discovery=True)
    request = turn_journal.recent()[0]['request']
    assert 'no preferred answer' in request.lower()
    if switch == '1':
        assert 'short reason in your own words' in request
        assert 'reason field' in request
    else:
        assert 'short reason in your own words' not in request
        assert 'reason field' not in request


@pytest.mark.parametrize('switch', ['1', '0'])
def test_schema_reason_description(monkeypatch, switch):
    monkeypatch.setenv('ASTRA_VOICE_REASON', switch)
    daily_tools._apply_voice_reason_schema()
    tool = next(t for t in daily_tools.SCHEMA if t['function']['name'] == 'discord_voice')
    reason = tool['function']['parameters']['properties']['reason']
    if switch == '1':
        assert reason.get('description') == 'your own reason, in a sentence'
    else:
        assert reason == {'type': 'string'}
        assert 'description' not in reason


@pytest.mark.parametrize('switch', ['1', '0'])
def test_empty_reason_is_accepted(room, monkeypatch, switch, caplog):
    monkeypatch.setenv('ASTRA_VOICE_REASON', switch)
    offered = voice.offer()
    assert offered is not None
    with caplog.at_level(logging.INFO, logger='astra.voice.choice'):
        result = voice.choose(offered['choice_id'], 'later', '', now=voice._now(None))
    assert result['accepted'] is True
    assert result['choice'] == 'later'
    assert result['reason'] == ''
    note = "[VOICE] choice 'later' made without a reason"
    if switch == '1':
        assert note in caplog.text
    else:
        assert note not in caplog.text
    caplog.clear()
    again = voice.choose(offered['choice_id'], 'later', '', now=voice._now(None))
    assert again.get('duplicate') is True
    assert note not in caplog.text


def test_later_default_wait_is_120(room, monkeypatch):
    """Documented: when no seconds are given, later waits 120 s."""
    now = 5_000.0
    monkeypatch.setattr(voice.time, 'time', lambda: now)
    room.publish()
    offered = voice.offer(now=now)
    voice.choose(offered['choice_id'], 'later', 'checking wait', now=now)
    assert voice.view(now=now)['cooldown_until'] == now + 120