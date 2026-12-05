"""ASTRA_VOICE_INVITE_PLAIN and ASTRA_VOICE_INVITE_SELF_STATE (2026-10-19), every switch state.

Disposable stores only (the room fixture's tmp_path); no Discord SDK, model or transport; her people book,
timeline, impulse and body are replaced with fixtures. Nothing here writes her live data.
"""
import ast
import copy
import json
import logging
import os
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import daily_agenda
import daily_tools
import discord_voice_choice as voice
import turn_journal
import voice_invite
from test_native_voice_choice_integration import room, model_brain, call  # noqa: F401
from test_voice_owner_invite import owner_book, OWNER, OTHER  # noqa: F401

NEW = {'id': '44', 'display_name': 'Newcomer'}
BANNED = ('nobody is speaking', 'no human is speaking', 'no action is required', 'no preferred',
          'eligible activities', 'quiet time', 'solo', 'private activity choice', 'nobody is asking')
GB = 1024 ** 3


@pytest.fixture
def sw(monkeypatch):
    def set_(plain='0', state='0'):
        monkeypatch.setenv('ASTRA_VOICE_OWNER_INVITE', '1')
        monkeypatch.setenv('ASTRA_VOICE_INVITE_PREEMPT', '1')
        monkeypatch.setenv('ASTRA_VOICE_INVITE_PLAIN', plain)
        monkeypatch.setenv('ASTRA_VOICE_INVITE_SELF_STATE', state)
        voice_invite._HOLD.update(at=0.0, value=('', ''))
        voice_invite._HOLD_LOG.update(at=0.0, kind='')
    return set_


@pytest.fixture
def plenty(monkeypatch):
    """Enough RAM and GPU, and a quiet, known body (no reads of her real files)."""
    monkeypatch.setattr(voice_invite, 'free_ram_bytes', lambda: 8 * GB)
    monkeypatch.setattr(voice_invite, 'gpu_ready', lambda: True)
    monkeypatch.setattr(voice_invite, '_wants_line', lambda: 'wants discord 0.65, play 0.61, paint 0.09 (acts at 0.70)')
    monkeypatch.setattr(voice_invite, '_body_line', lambda: 'energy 0.40, sleep pressure 0.30, awake 6.0 h, resting: no')
    monkeypatch.setattr(voice_invite, '_last_with_jasper', lambda now: '2.0 h ago')
    monkeypatch.setattr(voice_invite, '_people_lines', lambda opp, limit=6: ['- Jaspie: nothing from this room yet'])


def recorder(decision='later', seconds=None):
    seen = []
    def choose(request, **kwargs):
        seen.append({'request': request, 'system': kwargs.get('system') or '',
                     'tools': [t['function']['name'] for t in (kwargs.get('tools') or [])],
                     'tool_desc': {t['function']['name']: t['function'].get('description') for t in (kwargs.get('tools') or [])}})
        pending = voice.view()['pending']
        if pending:
            args = {'action': decision, 'choice_id': pending['choice_id'], 'reason': 'fixture'}
            if seconds is not None:
                args['seconds'] = seconds
            return call('discord_voice', **args)
        return call('finish_task')
    brain = model_brain(choose)
    return brain, seen


def _request():
    return turn_journal.recent()[0]['request']


# ------------------------------------------------------------------ prompts

@pytest.mark.parametrize('plain,state', [('0', '0'), ('1', '0'), ('0', '1'), ('1', '1')])
def test_prompt_by_switch(room, owner_book, sw, plenty, plain, state, tmp_path):
    sw(plain, state)
    room.publish(humans=[OWNER, OTHER])
    brain, seen = recorder()
    assert daily_agenda.step(brain, allow_discovery=True)['end_reason'] == 'voice_choice_recorded'
    req, system = _request(), seen[0]['system']
    out = os.environ.get('WREN_VI_SNAPSHOTS')
    if out:
        Path(out).mkdir(parents=True, exist_ok=True)
        (Path(out) / f'prompt_plain{plain}_state{state}.txt').write_text(
            'SYSTEM (per round):\n' + system + '\n\nUSER:\n' + req + '\n', encoding='utf-8')
    if plain == '1':
        assert req.startswith('Jasper is in your Discord voice room now with: Other person. ')
        assert "He'd like you to join him. You can join, say no, or say not now. Any answer is fine." in req
        assert 'If you want to say why' in req
        assert voice_invite.PLAIN_SYSTEM in system
        for b in BANNED:
            assert b not in req.lower() and b not in system.lower(), b
        assert 'Your currently eligible activities' not in req
    else:
        assert 'Jasper is in this voice call' in req and 'no preferred answer' in req.lower()
        assert 'private voice-chat choice' in system and voice_invite.PLAIN_SYSTEM not in system
    if state == '1':
        block = req[req.index('About you right now (data):'):]
        assert len(block) <= voice_invite.SELF_STATE_CHARS
        assert 'wants discord 0.65' in block and 'last talked with Jasper: 2.0 h ago' in block
        assert '- Jaspie: nothing from this room yet' in block
    else:
        assert 'About you right now' not in req
    assert seen[0]['tools'] == ['discord_voice', 'finish_task']


@pytest.mark.parametrize('plain', ['0', '1'])
def test_prompt_without_owner_is_never_changed(room, owner_book, sw, plenty, plain):
    sw(plain, plain)
    brain, seen = recorder()
    daily_agenda.step(brain, allow_discovery=True)
    req = _request()
    assert 'no human is speaking or asking you to join' in req
    assert 'About you right now' not in req and voice_invite.PLAIN_SYSTEM not in seen[0]['system']


def test_self_state_block_is_capped(owner_book, sw, monkeypatch):
    sw('0', '1')
    monkeypatch.setattr(voice_invite, '_wants_line', lambda: 'w' * 150)
    monkeypatch.setattr(voice_invite, '_body_line', lambda: 'b' * 150)
    monkeypatch.setattr(voice_invite, '_last_with_jasper', lambda now: '1 min ago')
    monkeypatch.setattr(voice_invite, '_people_lines', lambda opp, limit=6: ['- P%d: ' % i + 'x' * 80 for i in range(6)])
    block = voice_invite.self_state_block({'humans': []})
    assert len(block) <= 400 and block.startswith('About you right now (data):')
    sw('0', '0')
    assert voice_invite.self_state_block({'humans': []}) == ''


# ------------------------------------------------------------------ no pre-emption with PLAIN

@pytest.mark.parametrize('plain', ['0', '1'])
def test_plain_never_preempts(room, owner_book, sw, plenty, plain):
    sw(plain)
    room.publish(humans=[OWNER])
    assert voice.offer() is not None
    assert daily_agenda.owner_invite_waiting() is (plain == '0')


# ------------------------------------------------------------------ re-offer timing

def _decide(room, humans, decision='later', seconds=None):
    room.publish(humans=humans)
    brain, _ = recorder(decision, seconds)
    assert daily_agenda.step(brain, allow_discovery=True)['end_reason'] == 'voice_choice_recorded'


def _quiet_period_over():
    with voice._transaction(None) as (db, state):
        for (raw,) in db.execute('SELECT data FROM presentations').fetchall():
            item = json.loads(raw); item['suppress_until'] = time.time() - 1
            db.execute('UPDATE presentations SET data=? WHERE id=?', (json.dumps(item), item['choice_id']))


@pytest.mark.parametrize('plain', ['0', '1'])
def test_later_without_seconds_cooldown(room, owner_book, sw, plenty, plain):
    sw(plain)
    _decide(room, [OWNER])
    left = voice.view()['cooldown_until'] - time.time()
    if plain == '1':
        assert 895 <= left <= 900
    else:
        assert 115 <= left <= 120


@pytest.mark.parametrize('plain', ['0', '1'])
def test_her_seconds_are_honoured_exactly(room, owner_book, sw, plenty, plain):
    sw(plain)
    _decide(room, [OWNER], seconds=300)
    assert 295 <= voice.view()['cooldown_until'] - time.time() <= 300


@pytest.mark.parametrize('plain', ['0', '1'])
def test_new_person_joining_reoffers(room, owner_book, sw, plenty, plain, caplog):
    sw(plain)
    _decide(room, [OWNER])
    _quiet_period_over()
    room.publish(humans=[OWNER])
    assert voice.offer() is None and 'cooldown' in voice.LAST_NONE_REASON      # nothing changed: no repeat
    room.publish(humans=[OWNER, NEW])
    offered = voice.offer()
    if plain == '1':
        assert offered is not None and offered['invited_by_owner'] is True
    else:
        assert offered is None and 'cooldown' in voice.LAST_NONE_REASON


def test_new_person_does_not_cut_the_presentation_quiet_period(room, owner_book, sw, plenty):
    sw('1')
    _decide(room, [OWNER])
    room.publish(humans=[OWNER, NEW])                       # within 180 s of being shown it
    assert voice.offer() is None


def test_someone_leaving_is_not_a_reason_to_ask_again(room, owner_book, sw, plenty):
    sw('1')
    _decide(room, [OWNER, OTHER])
    _quiet_period_over()
    room.publish(humans=[OWNER])
    assert voice.offer() is None and 'cooldown' in voice.LAST_NONE_REASON


def test_decline_stands_when_someone_joins(room, owner_book, sw, plenty):
    sw('1')
    _decide(room, [OWNER], decision='decline')
    _quiet_period_over()
    room.publish(humans=[OWNER, NEW])
    assert voice.offer() is None


def test_new_person_also_ends_a_busy_wait(room, owner_book, sw, plenty, monkeypatch):
    import activities
    sw('1')
    monkeypatch.setattr(activities, 'listing', lambda participant='': [{'id': 'act-1', 'title': 't', 'state': 'active', 'participants': []}])
    _decide(room, [OWNER])
    assert voice.later_wait() is not None                   # she is busy: waits for her activity
    _quiet_period_over()
    room.publish(humans=[OWNER])
    with voice._transaction(None) as (db, state):
        state['cooldown_until'] = time.time() - 1
    assert voice.offer() is None and 'she said later while busy' in voice.LAST_NONE_REASON
    room.publish(humans=[OWNER, NEW])
    assert voice.offer() is not None and voice.later_wait() is None


def test_activity_end_still_reoffers_with_plain(room, owner_book, sw, plenty, monkeypatch):
    import activities
    sw('1')
    work = [{'id': 'act-1', 'title': 't', 'state': 'active', 'participants': []}]
    monkeypatch.setattr(activities, 'listing', lambda participant='': [dict(w) for w in work])
    _decide(room, [OWNER])
    work.clear()
    daily_agenda._busy_later(None, [], 'native_stop', time.time(), 'x')
    room.publish(humans=[OWNER])
    assert voice.later_wait() is None and voice.offer() is not None


# ------------------------------------------------------------------ hard limits (SELF_STATE)

@pytest.mark.parametrize('state', ['0', '1'])
def test_low_ram_holds_the_offer(room, owner_book, sw, monkeypatch, state, caplog):
    sw('1', state)
    monkeypatch.setattr(voice_invite, 'free_ram_bytes', lambda: int(1.2 * GB))
    monkeypatch.setattr(voice_invite, 'gpu_ready', lambda: True)
    lines = []
    monkeypatch.setattr(voice_invite, '_log', lambda: SimpleNamespace(info=lines.append, debug=lambda *a: None))
    room.publish(humans=[OWNER])
    offered = voice.offer()
    if state == '1':
        assert offered is None
        assert voice.LAST_NONE_REASON.startswith('voice held: not enough free memory (1.20 GB free, 1.50 GB needed)')
        assert lines == ['[VOICE] offer held: not enough free memory (1.20 GB free, 1.50 GB needed)']
        assert voice.offer() is None and len(lines) == 1                # once a minute, not every check
        assert voice_invite.hold_fact() == "Voice can't start right now: not enough free memory."
        assert daily_agenda.owner_invite_waiting() is False
        brain, seen = recorder()
        r = daily_agenda.step(brain, allow_discovery=True)
        assert not seen or 'Jasper is in your Discord voice room' not in seen[0]['request']
    else:
        assert offered is not None and lines == [] and voice_invite.hold_fact(('', '')) == ''


def test_gpu_gate_holds_the_offer(room, owner_book, sw, monkeypatch):
    sw('0', '1')
    monkeypatch.setattr(voice_invite, 'free_ram_bytes', lambda: 8 * GB)
    monkeypatch.setattr(voice_invite, 'gpu_ready', lambda: False)
    room.publish(humans=[OWNER])
    assert voice.offer() is None and voice.LAST_NONE_REASON.startswith('voice held: not enough free GPU memory')
    assert voice_invite.hold_fact() == "Voice can't start right now: not enough free GPU memory."


def test_unknown_readings_never_hold(room, owner_book, sw, monkeypatch):
    sw('1', '1')
    monkeypatch.setattr(voice_invite, 'free_ram_bytes', lambda: None)
    monkeypatch.setattr(voice_invite, 'gpu_ready', lambda: None)
    room.publish(humans=[OWNER])
    assert voice.offer() is not None


def test_ram_threshold_follows_the_bridge_rule(monkeypatch):
    monkeypatch.delenv('ASTRA_VOICE_MIN_FREE_GB', raising=False)
    assert voice_invite.min_free_bytes() == int(1.5 * GB)
    monkeypatch.setenv('ASTRA_VOICE_MIN_FREE_GB', '2')
    assert voice_invite.min_free_bytes() == 2 * GB
    monkeypatch.setenv('ASTRA_VOICE_MIN_FREE_GB', 'x')
    assert voice_invite.min_free_bytes() == int(1.5 * GB)


def test_leave_is_never_held(room, owner_book, sw, monkeypatch):
    sw('1', '1')
    monkeypatch.setattr(voice_invite, 'free_ram_bytes', lambda: 1)
    room.publish(humans=[OWNER], connected_channel_id='22', connection_source='astra', connected_session_id='s1')
    offered = voice.offer(role='leave')
    assert offered is not None and offered['role'] == 'leave'


# ------------------------------------------------------------------ privacy of the people lines

def test_people_lines_only_from_this_call_room(owner_book, sw, monkeypatch):
    import dialogue_context as dc
    import people
    import people_graph as pg
    import discord_state as ds
    import timeline
    sw('0', '1')
    here = dc.normalize({'kind': 'discord', 'guild_id': '11', 'channel_id': '22', 'private': False, 'audience_ids': []})
    other = dc.normalize({'kind': 'discord', 'guild_id': '11', 'channel_id': '99', 'private': False, 'audience_ids': []})
    dm = dc.normalize({'kind': 'discord', 'guild_id': '', 'channel_id': '77', 'private': True, 'audience_ids': ['4008']})
    stamp = lambda c: {'dialogue_context': c, 'dialogue_scope': dc.scope_key(c)}
    book = json.loads(json.dumps(owner_book))
    book['Jaspie']['facts'] = [{'text': 'HERE-FACT likes kites', 'at': 3, **stamp(here)},
                               {'text': 'OTHER-ROOM secret', 'at': 4, **stamp(other)},
                               {'text': 'DM secret', 'at': 5, **stamp(dm)},
                               {'text': 'LOCAL secret', 'at': 6}]
    monkeypatch.setattr(people, '_load', lambda: json.loads(json.dumps(book)))
    monkeypatch.setattr(pg, '_MAP', {'t': 0.0, 'words': {}})
    monkeypatch.setattr(timeline, 'moments', lambda *a, **k: [
        {'kind': 'chat', 'at': 10, 'what': 'Jaspie said: "OTHER-ROOM line" -- I answered: x', 'refs': {'who': 'Jaspie', **stamp(other)}},
        {'kind': 'chat', 'at': 11, 'what': 'Jaspie said: "LOCAL line" -- I answered: x', 'refs': {'who': 'Jaspie'}},
        {'kind': 'chat', 'at': 12, 'what': 'Jaspie said: "HERE line" -- I answered: x', 'refs': {'who': 'Jaspie', **stamp(here)}}])
    monkeypatch.setattr(ds, 'inbox', lambda: [{'id': 'm1', 'ts': 13, 'text': 'DM inbox secret', 'author_id': '4008', 'is_dm': True, 'channel': '77'}])
    monkeypatch.setattr(ds, 'in_context', lambda r, c: str(r.get('channel')) == c['channel_id'])
    monkeypatch.setattr(ds, '_my_sent_ids', lambda: set()); monkeypatch.setattr(ds, '_author_by_id', lambda: {})
    monkeypatch.setattr(ds, 'person_name', lambda r: 'Jaspie')
    lines = voice_invite._people_lines({'guild_id': '11', 'channel_id': '22', 'humans': [OWNER]})
    text = '\n'.join(lines)
    assert 'HERE line' in text and 'HERE-FACT' in text
    for secret in ('OTHER-ROOM', 'LOCAL', 'DM'):
        assert secret not in text, secret
    assert dc.current() == {'kind': 'local'}                  # the room scope did not leak out
    # last talked with Jasper: a time only, never the words
    monkeypatch.setattr(voice_invite, '_num', voice_invite._num)
    j = voice_invite._last_with_jasper(12 + 7200)
    assert j == '2.0 h ago'


# ------------------------------------------------------------------ wording elsewhere

@pytest.mark.parametrize('plain', ['0', '1'])
def test_tool_description(monkeypatch, plain):
    monkeypatch.setenv('ASTRA_VOICE_INVITE_PLAIN', plain)
    schema = copy.deepcopy(daily_tools.SCHEMA)
    before = copy.deepcopy(schema)
    changed = voice_invite.apply_tool_schema(schema)
    fn = next(t['function'] for t in schema if t['function']['name'] == 'discord_voice')
    if plain == '1':
        assert changed and fn['description'] == voice_invite.TOOL_DESCRIPTION
        assert 'quiet time' not in fn['description'] and 'no action is required' not in fn['description']
        assert '120' not in fn['parameters']['properties']['seconds']['description']
        assert fn['parameters']['properties']['reason']['description'].startswith('optional')
    else:
        assert not changed and schema == before
    src = Path(daily_tools.__file__).read_text(encoding='utf-8')
    assert "__import__('voice_invite').apply_tool_schema(SCHEMA)" in src


APP = Path(daily_agenda.__file__).with_name('app.py')


def _fact_fn():
    tree = ast.parse(APP.read_text(encoding='utf-8'))
    fn = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == '_discord_voice_fact']
    scope = {'_os': os, 'log': Mock()}
    exec(compile(ast.Module(body=fn, type_ignores=[]), 'app.py', 'exec'), scope)
    return scope['_discord_voice_fact']


@pytest.mark.parametrize('plain,state,ram', [('0', '0', 8), ('1', '0', 8), ('0', '1', 1), ('1', '1', 1), ('1', '1', 8)])
def test_chat_fact(room, owner_book, sw, monkeypatch, plain, state, ram):
    sw(plain, state)
    monkeypatch.setattr(voice_invite, 'free_ram_bytes', lambda: ram * GB)
    monkeypatch.setattr(voice_invite, 'gpu_ready', lambda: True)
    room.publish(humans=[OWNER, OTHER])
    fact = _fact_fn()()
    head = "My Discord voice room 'voice chat' (observed just now) has Other person, Jaspie in it. "
    if plain == '0' and state == '0' or (plain == '0' and ram == 8):
        assert fact == head + 'Joining voice is my own choice, made in my quiet time; I cannot join from this conversation.'
    elif ram == 1:
        assert fact == head + "Voice can't start right now: not enough free memory."
    else:
        assert fact == head + "Jasper is in the voice room; you'll get a moment to answer."


def test_chat_fact_without_owner_plain(room, owner_book, sw, monkeypatch):
    sw('1', '0')
    room.publish(humans=[OTHER])
    assert _fact_fn()().endswith('Joining happens in its own moment, not from this conversation.')


@pytest.mark.parametrize('plain', ['0', '1'])
def test_abilities_line(room, monkeypatch, plain):
    import abilities
    monkeypatch.setenv('ASTRA_VOICE_INVITE_PLAIN', plain)
    monkeypatch.setattr(abilities.os.path, 'isfile', lambda p: True)
    line = abilities._voice()['line']
    if plain == '1':
        assert 'quiet time' not in line and 'I get a moment to answer his invitation' in line
    else:
        assert 'joining is my own choice when the offer comes in quiet time' in line


def test_running_from_staged_copy():
    assert 'ASTRA-main' not in voice_invite.__file__ and 'ASTRA-main' not in daily_agenda.__file__
