"""watch_last_cue_pkg: last/latest watched routes under ASTRA_REPLY_FRESH_WATCH."""
from __future__ import annotations

import os
import time

import pytest


@pytest.fixture
def fresh_on(monkeypatch):
    monkeypatch.setenv('ASTRA_REPLY_FRESH_WATCH', '1')
    monkeypatch.setenv('ASTRA_WATCH_STRICT_ROUTE', '1')
    yield


@pytest.fixture
def fresh_off(monkeypatch):
    monkeypatch.setenv('ASTRA_REPLY_FRESH_WATCH', '0')
    monkeypatch.setenv('ASTRA_WATCH_STRICT_ROUTE', '1')
    yield


def test_last_watched_cue_phrases():
    import reply_fresh as rf
    assert rf.last_watched_cue('what did you think of what you last watched?')
    assert rf.last_watched_cue('what you last watched')
    assert rf.last_watched_cue('the last video you watched')
    assert rf.last_watched_cue('latest watched')
    assert rf.last_watched_cue('just watched')
    assert not rf.last_watched_cue('the song i just showed you')
    assert not rf.last_watched_cue('are you watching me')


def test_just_shown_query_last_watched_no_age_cap(fresh_on, monkeypatch):
    import reply_fresh as rf
    import watch_memory

    monkeypatch.setattr(watch_memory, 'conversation_evidence', lambda: {'active': False})

    def fake_recent(max_age=1800):
        # only the no-cap path (>> 1800) sees a sitting
        return {'session_id': '831b4772'} if max_age and max_age > 1800 else {}

    monkeypatch.setattr(watch_memory, 'recent_finished_evidence', fake_recent)
    q = 'what did you think of what you last watched?'
    out = rf.just_shown_query(q)
    assert out != q
    assert 'the video you just watched' in out
    # song / just shown still needs the short window
    song = 'what did you think of the song i just showed you?'
    assert rf.just_shown_query(song) == song


def test_just_shown_query_off(fresh_off, monkeypatch):
    import reply_fresh as rf
    import watch_memory
    monkeypatch.setattr(watch_memory, 'conversation_evidence', lambda: {'active': False})
    monkeypatch.setattr(watch_memory, 'recent_finished_evidence', lambda max_age=1800: {'session_id': 'x'})
    q = 'what did you think of what you last watched?'
    assert rf.just_shown_query(q) == q


def test_strong_watch_cue_last_watched(monkeypatch):
    import watch_memory as wm
    monkeypatch.setenv('ASTRA_REPLY_FRESH_WATCH', '1')
    assert wm.strong_watch_cue('what did you think of what you last watched?')
    monkeypatch.setenv('ASTRA_REPLY_FRESH_WATCH', '0')
    assert not wm.strong_watch_cue('what did you think of what you last watched?')


def test_find_session_last_watched(fresh_on, monkeypatch):
    import watch_memory as wm
    rows = [
        {'id': 'new', 'title': 'Media Player', 'ended': time.time(), 'started': time.time() - 200},
        {'id': 'old', 'title': 'Other', 'ended': time.time() - 9999, 'started': time.time() - 10000},
    ]
    monkeypatch.setattr(wm, 'events', lambda limit=200: rows)
    got = wm._find_session('what did you think of what you last watched?')
    assert got and got['id'] == 'new'


def test_find_session_off_leaves_miss(fresh_off, monkeypatch):
    import watch_memory as wm
    rows = [
        {'id': 'new', 'title': 'Media Player', 'ended': time.time(), 'started': time.time() - 200},
    ]
    monkeypatch.setattr(wm, 'events', lambda limit=200: rows)
    assert wm._find_session('what did you think of what you last watched?') is None
