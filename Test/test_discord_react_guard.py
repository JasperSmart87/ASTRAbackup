"""ASTRA_DISCORD_REACT_GUARD and ASTRA_DISCORD_NEUTRAL_EXAMPLES (Wren, 21 Oct 2026; package 20261021-discord-react-guard).

Scratch mirror only (tmp_path); nothing here touches her live outbox or Discord."""
import json
import os
import re
import time

import pytest

import discord_state as ds


@pytest.fixture(autouse=True)
def mirror(tmp_path, monkeypatch):
    monkeypatch.setattr(ds, 'DIR', str(tmp_path / 'discord'))
    monkeypatch.setenv('ASTRA_DISCORD', '1')
    monkeypatch.setattr(ds, '_cfg', lambda key, default: default)
    monkeypatch.delenv('ASTRA_DISCORD_REACT_MAX_PER_HOUR', raising=False)
    monkeypatch.setenv('ASTRA_DISCORD_REACT_GUARD', '1')
    return tmp_path / 'discord'


def message(i=1, **extra):
    row = dict(id=str(i), channel='general', channel_id='777', author='Fixture',
               author_id='42', text='hello', ts=time.time(), is_dm=False, guild_id='555')
    row.update(extra)
    ds.append_inbox(row)
    return row


def reacts():
    return [r for r in ds.outbox() if r.get('kind') == 'react']


VALID = ['👍', '❤️', '❤', '👍🏽', '👩‍💻', '👨‍👩‍👧‍👦', '🏳️‍🌈', '🧑🏿‍🚀', '🇬🇧', '🇺🇸', '1️⃣', '#⃣', '*️⃣',
         '🏴\U000E0067\U000E0062\U000E0065\U000E006E\U000E0067\U000E007F', '☀️', '✅', '©️',
         '<:placeholder_name:123456789012345678>', '<a:placeholder_name:123456789012345678>']
INVALID = ['hello', 'ok', 'a', '1', '👍👍', '👍 ', ':thumbsup:', '<:x:1>', '<:name:abc>', '🇬', '🏽',
           'thumbs up', '👍x', '<b:name:123456789012345678>', '\u200d', '😀\u200d', '‍👍']


@pytest.mark.parametrize('e', VALID)
def test_valid_emoji(e):
    assert ds.is_one_emoji(e), repr(e)


@pytest.mark.parametrize('e', INVALID)
def test_invalid_emoji(e):
    assert not ds.is_one_emoji(e), repr(e)


def test_valid_reaction_queues_and_invalid_text_refuses_plainly():
    message(1)
    out = ds.react('1', 'hello')
    assert out.startswith("ERROR: 'hello' is not a single emoji or a custom emoji like <:name:id>")
    assert 'Nothing was queued' in out and reacts() == []
    assert 'queued' in ds.react('1', '👩‍💻') and len(reacts()) == 1
    assert 'queued' in ds.react('1', '<:placeholder_name:123456789012345678>') and len(reacts()) == 2


def test_no_repeat_same_emoji_same_message_variation_selector_and_custom_id():
    message(1); message(2)
    assert 'queued' in ds.react('1', '❤️')
    assert 'already queued or sent' in ds.react('1', '❤')          # FE0F ignored when comparing
    assert 'queued' in ds.react('2', '❤')                          # another message is fine
    assert 'queued' in ds.react('1', '👍')                          # another emoji is fine
    assert 'queued' in ds.react('1', '<:placeholder_name:123456789012345678>')
    assert 'already' in ds.react('1', '<a:other_name:123456789012345678>')   # same custom id
    assert len(reacts()) == 4


def test_sent_counts_failed_does_not_for_repeat():
    message(1)
    ds.react('1', '👍')
    oid = reacts()[0]['oid']
    ds.mark(oid, 'sent', sent_id='')
    assert 'already' in ds.react('1', '👍')
    message(2)
    ds.react('2', '🎉')
    ds.mark([r for r in reacts() if r['target'] == '2'][0]['oid'], 'failed', reason='Unknown Emoji')
    assert 'queued' in ds.react('2', '🎉')                          # a failed one may be tried again


def test_hourly_cap_counts_only_reactions_and_is_tunable(monkeypatch):
    monkeypatch.setenv('ASTRA_DISCORD_REACT_MAX_PER_HOUR', '3')
    for i in range(1, 6):
        message(i)
    ds.reply('1', 'a reply of mine')                                # posts are not counted here
    for i in range(1, 4):
        assert 'queued' in ds.react(str(i), '👍')
    out = ds.react('4', '👍')
    assert out == 'I have reacted 3 times in the last hour; my reaction cap is 3 an hour. Nothing was queued.'
    assert len(reacts()) == 3
    assert ds._posts_last_hour() == 1                              # the posts count is unchanged


def test_cap_default_12_and_old_reactions_age_out(mirror, monkeypatch):
    for i in range(1, 15):
        message(i)
    for i in range(1, 13):
        assert 'queued' in ds.react(str(i), '👍')
    assert 'cap is 12' in ds.react('13', '👍')
    # rewrite the outbox as if those 12 were 2 hours ago
    p = mirror / 'outbox.jsonl'
    rows = [json.loads(x) for x in p.read_text(encoding='utf-8').splitlines() if x.strip()]
    for r in rows:
        r['ts'] = r['ts'] - 7200
    p.write_text(''.join(json.dumps(r) + '\n' for r in rows), encoding='utf-8')
    assert 'queued' in ds.react('13', '👍')


def test_switch_off_is_the_old_behaviour(monkeypatch):
    monkeypatch.setenv('ASTRA_DISCORD_REACT_GUARD', '0')
    monkeypatch.setenv('ASTRA_DISCORD_REACT_MAX_PER_HOUR', '1')
    message(1)
    assert 'queued' in ds.react('1', 'hello')                       # no validity check
    assert 'queued' in ds.react('1', 'hello')                       # no repeat check, no cap
    assert 'queued' in ds.react('1', '👍')
    assert len(reacts()) == 3
    assert ds.react('1', '  ') == 'I need the emoji.'
    monkeypatch.delenv('ASTRA_DISCORD_REACT_GUARD')
    assert not ds.react_guard_on()                                 # unset = off


def test_unknown_message_still_answered_first():
    assert ds.react('999', 'hello').startswith("I do not have a message '999'")


# ---- brain.py schema: length and placeholder (source-level; brain needs her whole runtime to build) ----
SRC = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'brain.py'),
           encoding='utf-8-sig').read()


def test_brain_react_schema_length_follows_switch():
    block = SRC[SRC.index('_add("discord_react"'):]
    block = block[:block.index('_add(', 10) if '_add(' in block[10:] else 800]
    assert '"max_chars": 64 if _dsr.react_guard_on() else 8' in block
    assert len('<a:' + 'n' * 32 + ':' + '1' * 21 + '>') <= 64


def test_brain_reply_example_placeholders_behind_switch():
    i = SRC.index('_add("discord_reply"')
    block = SRC[i:i + 900]
    assert '"id": "<message_id>", "text": "<my reply>"' in block
    assert 'ASTRA_DISCORD_NEUTRAL_EXAMPLES' in block
    on = block[block.index('example=('):block.index('if os.environ.get("ASTRA_DISCORD_NEUTRAL_EXAMPLES"')]
    assert 'Liam' not in on and 'm7f3' not in on
