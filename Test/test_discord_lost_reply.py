"""Tests for D1-D4 (astra_discord.py, app.py reply, unanswered.py). Wren, 18 Nov 2026. Fakes only, no network."""
from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
bridge = pytest.importorskip("astra_discord")
un = pytest.importorskip("unanswered")
ds = pytest.importorskip("discord_state")

SW = ("ASTRA_DISCORD_WHY_LOG", "ASTRA_DISCORD_UNANSWERED_MARK", "ASTRA_DISCORD_RETRY_EMPTY", "ASTRA_DISCORD_TELL_UNANSWERED")
EMPTY = {"answered": False, "queued": False, "why": "empty"}
OK = {"answered": True, "queued": True}


class Clock:
    def __init__(self, t=1_800_000_000.0): self.t = t
    def __call__(self): return self.t
    def advance(self, s): self.t += s


def _row(i, text, author="Jasper", aid="42"):
    return {"id": str(i), "channel": "dm", "channel_id": "7", "guild_id": "", "audience_ids": [], "author": author,
            "author_id": aid, "text": text, "is_dm": True, "ts": 1_800_000_000.0}


def _rig(tmp_path, monkeypatch, posts, on=SW):
    for s in SW:
        monkeypatch.delenv(s, raising=False)
    for s in on:
        monkeypatch.setenv(s, "1")
    monkeypatch.setenv("ASTRA_DISCORD_UNANSWERED_PATH", str(tmp_path / "unanswered.json"))
    clock, log, seen = Clock(), [], []
    replies = []
    monkeypatch.setattr(ds, "reply", lambda mid, text, context=None: replies.append((mid, text)) or f"My reply is queued to send (x): {text}")
    monkeypatch.setattr(ds, "row_context", lambda row, context=None: {})

    def post(row):
        seen.append(dict(row))
        return posts.pop(0) if posts else dict(OK)
    ib = bridge.Inbound(post=post, answered=lambda: set(), mine=lambda: set(), clock=clock, sleep=lambda s: None,
                        log=log.append, post_cap=lambda: False)
    return ib, clock, log, seen, replies


def _drain(ib, clock, limit=40):
    for _ in range(limit):
        nxt = ib.step()
        if nxt is None:
            return
        if nxt > 0:
            clock.advance(nxt + 0.01)


def test_all_off_is_as_before(tmp_path, monkeypatch):
    ib, clock, log, seen, replies = _rig(tmp_path, monkeypatch, [dict(EMPTY)], on=())
    assert ib.put(_row(1, "hello")) == "queued"
    _drain(ib, clock)
    assert len(seen) == 1 and seen[0]["text"] == "hello"            # no retry, text untouched
    assert not (tmp_path / "unanswered.json").exists() and replies == []
    assert any("no answer of hers, nothing queued" in l for l in log)


def test_d3_retry_on_empty_then_good(tmp_path, monkeypatch):
    ib, clock, log, seen, replies = _rig(tmp_path, monkeypatch, [dict(EMPTY), dict(OK)])
    ib.put(_row(1, "hello"))
    _drain(ib, clock)
    assert len(seen) == 2 and ib.handled_ids() == {"1"}
    assert any("retry 1 of 2" in l for l in log)
    assert not un.pending()                                          # answered on the retry: nothing is lost


def test_d3_empty_three_times_is_dropped_and_marked(tmp_path, monkeypatch):
    ib, clock, log, seen, replies = _rig(tmp_path, monkeypatch, [dict(EMPTY), dict(EMPTY), dict(EMPTY), dict(OK)])
    ib.put(_row(1, "did you get this?"))
    _drain(ib, clock)
    assert len(seen) == 3                                            # the first try plus at most 2 retries
    rows = un.pending()
    assert len(rows) == 1 and rows[0]["text"] == "did you get this?" and rows[0]["why"] == "empty" and rows[0]["author_id"] == "42"
    assert json.loads((tmp_path / "unanswered.json").read_text(encoding="utf-8"))["rows"][0]["id"] == "1"   # durable file


def test_d3_retry_stays_inside_the_budget(tmp_path, monkeypatch):
    ib, clock, log, seen, replies = _rig(tmp_path, monkeypatch, [dict(EMPTY), dict(EMPTY), dict(EMPTY)])
    ib.put(_row(1, "late"))
    clock.advance(bridge.RETRY_BUDGET_S - 5)                         # only 5 s of the 20 minutes left
    _drain(ib, clock)
    assert len(seen) == 1                                            # no try fits: given up now, and marked
    assert any("no try left" in l for l in log)
    assert un.pending() and un.pending()[0]["why"].startswith("given up")


def test_silence_she_chose_is_not_lost(tmp_path, monkeypatch):
    ib, clock, log, seen, replies = _rig(tmp_path, monkeypatch, [{"answered": False, "queued": False, "why": "silence"}])
    ib.put(_row(1, "anyone know?"))
    _drain(ib, clock)
    assert len(seen) == 1 and not un.pending()


def test_app_without_why_is_never_retried(tmp_path, monkeypatch):
    ib, clock, log, seen, replies = _rig(tmp_path, monkeypatch, [{"answered": False, "queued": False}])
    ib.put(_row(1, "hello"))
    _drain(ib, clock)
    assert len(seen) == 1 and not un.pending()


def test_d2_marker_shown_once_to_someone_else(tmp_path, monkeypatch):
    ib, clock, log, seen, replies = _rig(tmp_path, monkeypatch, [dict(EMPTY)] * 3 + [dict(OK), dict(OK)], on=("ASTRA_DISCORD_UNANSWERED_MARK", "ASTRA_DISCORD_RETRY_EMPTY"))
    ib.put(_row(1, "first question"))
    _drain(ib, clock)
    ib.put(_row(2, "hi from someone else", author="Sam", aid="77"))
    _drain(ib, clock)
    assert "Earlier, Jasper wrote to me" in seen[-1]["text"] and "first question" in seen[-1]["text"]
    ib.put(_row(3, "and another", author="Sam", aid="77"))
    _drain(ib, clock)
    assert "Earlier, Jasper" not in seen[-1]["text"]                  # shown once
    assert replies == []                                              # D4 is off: nothing sent


def test_d4_line_and_re_presentation_for_the_same_person(tmp_path, monkeypatch):
    ib, clock, log, seen, replies = _rig(tmp_path, monkeypatch, [dict(EMPTY)] * 3 + [dict(OK)])
    ib.put(_row(1, "please remember my number is 5"))
    _drain(ib, clock)
    assert un.pending() and replies == []                             # lost, and nothing is sent unprompted
    ib.put(_row(2, "hello?"))                                         # the same person writes again
    _drain(ib, clock)
    assert replies == [("2", "Your last message did not reach me; I'll try again now.")]
    last = seen[-1]["text"]
    assert last.startswith("hello?") and "please remember my number is 5" in last and "I answer it as well as the new message" in last
    assert not un.pending()                                           # answered together: cleared
    ib.put(_row(3, "thanks"))
    _drain(ib, clock)
    assert len(replies) == 1                                          # once per lost message


def test_d4_not_sent_when_the_new_message_is_also_busy_then_only_once(tmp_path, monkeypatch):
    posts = [dict(EMPTY)] * 3 + [{"busy": True, "reason": "x"}, dict(OK)]
    ib, clock, log, seen, replies = _rig(tmp_path, monkeypatch, posts)
    ib.put(_row(1, "one"))
    _drain(ib, clock)
    ib.put(_row(2, "two"))
    _drain(ib, clock)
    assert len(replies) == 1 and not un.pending()


def test_d4_off_still_re_presents_nothing_extra(tmp_path, monkeypatch):
    ib, clock, log, seen, replies = _rig(tmp_path, monkeypatch, [dict(EMPTY)] * 3 + [dict(OK)], on=("ASTRA_DISCORD_UNANSWERED_MARK", "ASTRA_DISCORD_RETRY_EMPTY"))
    ib.put(_row(1, "one"))
    _drain(ib, clock)
    ib.put(_row(2, "two"))
    _drain(ib, clock)
    assert replies == [] and "I answer it as well as the new message" in seen[-1]["text"]


def test_d4_line_is_her_exact_words():
    assert un.LINE == "Your last message did not reach me; I'll try again now."


def test_d1_app_reply_codes():
    import re
    src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app.py"), encoding="utf-8-sig").read()
    assert "'why':_why_code" in src and "[DISCORD_WHY]" in src
    assert un.lost({"answered": False, "queued": False, "why": "stand_in"}) and not un.lost({"answered": True, "why": "empty"})