"""ASTRA_VOICE_OWNER_INVITE and ASTRA_VOICE_GATE_LOG, both switch states.

Disposable stores only; no Discord SDK, model or transport."""
import ast
import json
import os
from pathlib import Path
import threading
from unittest.mock import Mock, patch

import pytest

import daily_agenda
import discord_voice_choice as voice
from test_native_voice_choice_integration import room, decision_model, model_brain, call  # noqa: F401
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


def test_owner_is_recognised_by_account_id_not_display_name(owner_book, monkeypatch):
    assert voice.owner_ids() == {'4008'}
    impostor = {'id': '9999', 'display_name': 'Jaspie'}
    assert voice.owner_present([impostor, OTHER]) == []
    assert voice.owner_present([OWNER, OTHER]) == [OWNER]
    owner_book['Jasper'] = {'aliases': ['Jaspie']}
    owner_book['Jaspie']['same_as'] = 'Jasper'
    assert voice.owner_ids() == {'4008'}
    monkeypatch.setenv('ASTRA_OWNER_DISCORD_IDS', '1234')
    assert voice.owner_ids() == {'4008', '1234'}


def test_unreadable_people_book_is_reported_not_hidden(monkeypatch, caplog):
    import people
    monkeypatch.setattr(people, '_load', Mock(side_effect=ValueError('People state is unreadable.')))
    monkeypatch.setenv('ASTRA_OWNER_DISCORD_IDS', '4008')
    with caplog.at_level('WARNING'):
        assert voice.owner_ids() == {'4008'}
    assert 'owner lookup could not read the people book' in caplog.text


@pytest.mark.parametrize('switch', ['1', '0'])
def test_offer_marks_owner_invitation(room, owner_book, monkeypatch, switch):
    monkeypatch.setenv('ASTRA_VOICE_OWNER_INVITE', switch)
    room.publish(humans=[OWNER, OTHER])
    offered = voice.offer()
    if switch == '1':
        assert offered['invited_by_owner'] is True
    else:
        assert 'invited_by_owner' not in offered
    assert offered['choices'] == ['join', 'decline', 'later']


def test_offer_without_owner_is_not_invited(room, owner_book, monkeypatch):
    monkeypatch.setenv('ASTRA_VOICE_OWNER_INVITE', '1')
    assert voice.offer()['invited_by_owner'] is False


def _decline(brain_room):
    offered = voice.offer()
    voice.choose(offered['choice_id'], 'decline', 'fixture decline')
    return offered


@pytest.mark.parametrize('switch', ['1', '0'])
def test_owner_arriving_after_a_decline_is_a_new_invitation(room, owner_book, monkeypatch, switch):
    monkeypatch.setenv('ASTRA_VOICE_OWNER_INVITE', switch)
    _decline(room)
    room.publish(humans=[OTHER])
    assert voice.offer() is None and 'cooldown' in voice.LAST_NONE_REASON
    room.publish(humans=[OWNER, OTHER])
    offered = voice.offer()
    if switch == '1':
        assert offered is not None and offered['invited_by_owner'] is True
    else:
        assert offered is None and 'cooldown' in voice.LAST_NONE_REASON


def test_decline_made_while_owner_was_there_still_stands(room, owner_book, monkeypatch):
    monkeypatch.setenv('ASTRA_VOICE_OWNER_INVITE', '1')
    room.publish(humans=[OWNER, OTHER])
    _decline(room)
    room.publish(humans=[OWNER])
    assert voice.offer() is None
    assert 'he was there when she declined' in voice.LAST_NONE_REASON


def test_presentation_quiet_period_is_kept_for_owner(room, owner_book, monkeypatch):
    monkeypatch.setenv('ASTRA_VOICE_OWNER_INVITE', '1')
    _decline(room)
    room.publish(humans=[OWNER, OTHER])
    offered = voice.offer()
    voice.mark_presented(offered['choice_id'], 'turn-1')
    room.publish(humans=[OWNER])
    assert voice.offer() is None


def test_none_reason_names_the_empty_room(room):
    room.publish(humans=[])
    assert voice.offer() is None and voice.LAST_NONE_REASON == 'no humans in the room'


@pytest.mark.parametrize('plain', ['0', '1'])
@pytest.mark.parametrize('switch', ['1', '0'])
def test_prompt_says_jasper_is_inviting(room, owner_book, monkeypatch, switch, plain):
    monkeypatch.setenv('ASTRA_VOICE_OWNER_INVITE', switch)
    monkeypatch.setenv('ASTRA_VOICE_INVITE_PLAIN', plain)      # ASTRA_VOICE_INVITE_PLAIN, both states
    room.publish(humans=[OWNER, OTHER])
    brain = decision_model('later', seconds=120)
    daily_agenda.step(brain, allow_discovery=True)
    request = turn_journal.recent()[0]['request']
    if switch == '1' and plain == '1':
        assert request.startswith('Jasper is in your Discord voice room now with: Other person. ')
        assert "He'd like you to join him. You can join, say no, or say not now. Any answer is fine." in request
        assert 'no human is speaking or asking you to join' not in request
        assert 'no preferred answer' not in request.lower() and 'eligible activities' not in request
    elif switch == '1':
        assert 'Jasper is in this voice call' in request and 'his invitation' in request
        assert 'no human is speaking or asking you to join' not in request
        assert 'entirely your own choice' in request and 'no preferred answer' in request.lower()
    else:
        # owner invitation off: PLAIN has nothing to change (it is about Jasper's invitation only)
        assert 'Jasper is in this voice call' not in request and 'Jasper is in your Discord' not in request
        assert 'no human is speaking or asking you to join' in request


@pytest.mark.parametrize('plain', ['0', '1'])
def test_prompt_without_owner_is_unchanged(room, owner_book, monkeypatch, plain):
    monkeypatch.setenv('ASTRA_VOICE_OWNER_INVITE', '1')
    monkeypatch.setenv('ASTRA_VOICE_INVITE_PLAIN', plain)
    brain = decision_model('later', seconds=120)
    daily_agenda.step(brain, allow_discovery=True)
    request = turn_journal.recent()[0]['request']
    assert 'no human is speaking or asking you to join' in request and 'Jasper is in this' not in request


# ---- app.py gates, executed from source the way test_activity_review does
APP = Path(daily_agenda.__file__).with_name('app.py')
TREE = ast.parse(APP.read_text(encoding='utf-8'))


def _fns(*names):
    return [n for n in TREE.body if isinstance(n, (ast.FunctionDef, ast.Assign)) and (
        getattr(n, 'name', None) in names or any(isinstance(t, ast.Name) and t.id in names for t in getattr(n, 'targets', [])))]


def _scope(in_conv_minutes, log, mic=False):
    import time
    scope = {'os': os, 'time': time, 'log': log, 'brain': Mock(), 'cognitive_lock': threading.Lock(),
             '_shutting_down': False, '_bounded_autonomy_allowed': lambda: True,
             '_discord_voice_busy': lambda: False, '_sitting_in_progress': lambda: False,
             'watch_status': lambda: {}, '_MIC_OPEN': [mic],
             '_in_conversation': lambda minutes: minutes > in_conv_minutes,
             '_impulse_cfg': lambda key, default: default, 'push_event': Mock(),
             '_astra_silent_note': Mock()}
    body = _fns('_activity_review_step', '_voice_gate_log_on', '_voice_owner_idle_min',
                '_VOICE_GATE_LOG_AT', '_VOICE_NONE_LOG_AT', '_voice_offer_none_note')
    exec(compile(ast.Module(body=body, type_ignores=[]), 'app.py', 'exec'), scope)
    return scope


def _available(scope, pending):
    seen = {}
    def run(lock, available, brain):
        seen['ok'] = available()
        return None
    with patch('commissioning.allowed', return_value=True), patch('waking_mind.is_asleep', return_value=False), \
            patch('activity_review.run', side_effect=run), \
            patch('discord_voice_choice.view', return_value={'pending': pending}):
        scope['_activity_review_step']()
    return seen['ok']


@pytest.mark.parametrize('invite,expected', [('1', True), ('0', False)])
def test_owner_invite_relaxes_only_the_conversation_gate(monkeypatch, invite, expected):
    monkeypatch.setenv('ASTRA_VOICE_OWNER_INVITE', invite)
    pending = {'choice_id': 'c', 'role': 'join', 'invited_by_owner': True}
    # talked 2 minutes ago: inside idle_min 5, outside the 60 s floor
    assert _available(_scope(2.0, Mock()), pending) is expected
    # talked 30 s ago: inside the floor too, so she is not interrupted mid-sentence
    assert _available(_scope(0.5, Mock()), pending) is False
    # mic open is never relaxed
    assert _available(_scope(10.0, Mock(), mic=True), pending) is False
    # not invited: the old 5 minute gate
    assert _available(_scope(2.0, Mock()), {**pending, 'invited_by_owner': False}) is False


@pytest.mark.parametrize('switch', ['1', '0'])
def test_refused_offer_is_logged_with_every_failing_gate(monkeypatch, switch):
    monkeypatch.setenv('ASTRA_VOICE_GATE_LOG', switch)
    monkeypatch.setenv('ASTRA_VOICE_OWNER_INVITE', '1')
    log = Mock()
    scope = _scope(0.5, log, mic=True)
    pending = {'choice_id': 'c', 'role': 'join', 'invited_by_owner': True}
    assert _available(scope, pending) is False
    lines = [c.args[0] for c in log.info.call_args_list if 'not presented' in c.args[0]]
    if switch == '1':
        assert len(lines) == 1 and 'mic is open' in lines[0] and 'in conversation within the last 60 s' in lines[0]
        assert _available(scope, pending) is False
        assert len([c for c in log.info.call_args_list if 'not presented' in c.args[0]]) == 1  # once per 60 s
    else:
        assert lines == []


def test_gate_log_silent_without_a_pending_offer(monkeypatch):
    monkeypatch.setenv('ASTRA_VOICE_GATE_LOG', '1')
    log = Mock()
    assert _available(_scope(0.5, log, mic=True), None) is False
    assert not any('not presented' in c.args[0] for c in log.info.call_args_list)


@pytest.mark.parametrize('humans,logged', [([OWNER], True), ([], False)])
def test_offer_none_with_people_present_says_why(humans, logged):
    log = Mock()
    scope = _scope(10.0, log)
    dvc = Mock(LAST_NONE_REASON='cooldown for this room, 300 s left', ChoiceStateError=ValueError)
    dvc.view.return_value = {'snapshot': {'humans': humans}}
    scope['_voice_offer_none_note'](dvc)
    text = ' '.join(c.args[0] for c in log.info.call_args_list)
    assert ('people in the call (Jaspie) but no offer made: cooldown' in text) is logged


def test_watcher_calls_the_none_note_only_behind_its_switch():
    fn = next(n for n in TREE.body if isinstance(n, ast.FunctionDef) and n.name == 'discord_watcher')
    src = ast.unparse(fn)
    assert 'elif _voice_gate_log_on():' in src and '_voice_offer_none_note(discord_voice_choice)' in src
    assert 'if discord_voice_choice.offer() is not None:\n                    _activity_review_step()' in src
