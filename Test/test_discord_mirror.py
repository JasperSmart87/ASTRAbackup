"""F: her Discord mirror, and what she can do with it.

The bridge writes the inbox; she reads pages and what is new, and queues
replies, posts and reactions, which the bridge sends. Everything is capped.
conftest points discord_state.DIR at a temporary directory.
"""
from __future__ import annotations

import os
import shutil
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

ds = pytest.importorskip("discord_state")


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.setenv("ASTRA_DISCORD", "1")
    shutil.rmtree(ds.DIR, ignore_errors=True)
    yield


def _msg(i, author="Liam", channel="general", text=None, **kw):
    row = {"id": f"1000000000000{i:05d}", "channel": channel, "channel_id": "777",
           "thread": "", "author_id": "42" if author == "Liam" else "43", "author": author,
           "text": text or f"message {i}", "ts": 1_700_000_000.0 + i, "reply_to": "",
           "mentions_me": False, "is_dm": False}
    row.update(kw)
    ds.append_inbox(row)
    return row


def test_the_inbox_is_one_row_per_id_oldest_first():
    _msg(2)
    _msg(1)
    _msg(2, text="edited")
    rows = ds.inbox()
    assert [r["id"][-1] for r in rows] == ["1", "2"]
    assert rows[1]["text"] == "edited"


def test_new_is_what_she_has_not_read_and_reading_marks_it():
    for i in range(3):
        _msg(i)
    assert len(ds.new_messages()) == 3
    out = ds.new_text(limit=2)
    assert out.startswith("3 new message(s) on my Discord, from Liam (new to me); the oldest 2 are here, 1 more")
    assert "#general Liam (new to me): message 0" in out and "message 1" in out and "message 2" not in out
    assert len(ds.new_messages()) == 1
    out2 = ds.new_text()
    assert "message 2" in out2
    assert ds.new_text() == "Nothing new on my Discord since I last looked."


def test_the_block_states_facts_and_nothing_when_nothing_is_new():
    assert ds.block() == ""
    _msg(0)
    _msg(1, author="Sam", channel="art")
    _msg(2, author="Sam", channel="art", is_dm=True)
    b = ds.block()
    assert b.startswith("MY DISCORD HAS 3 NEW MESSAGE(S) since I last looked")
    assert "#general 1" in b and "#art 1" in b and "DM 1" in b
    assert "from Liam, Sam" in b
    assert b.endswith("Nobody has asked me for anything.")


def test_the_block_is_empty_with_the_flag_off(monkeypatch):
    _msg(0)
    monkeypatch.setenv("ASTRA_DISCORD", "0")
    assert ds.block() == ""


def test_a_page_of_a_channel_newest_last_with_offset():
    for i in range(12):
        _msg(i)
    _msg(99, channel="art", text="a painting")
    p = ds.page("general", limit=5)
    assert p.startswith("#general, 12 message(s) I have seen; showing 8-12 (7 older), newest last:")
    assert "message 11" in p and "message 6" not in p
    p2 = ds.page("#General", limit=5, offset=5)
    assert "showing 3-7" in p2 and "message 4" in p2
    assert ds.page("art").count("a painting") == 1
    ds.set_channels([{"id": "777", "name": "general"}, {"id": "778", "name": "art"}])
    assert ds.page("music").startswith("Nothing in #music")
    assert "#general, #art" in ds.page("")


def test_each_line_carries_a_short_id_she_can_answer():
    r = _msg(5, text="hello there")
    line = ds.render([r])
    assert "· " + r["id"][-6:] + "]" in line
    assert ds.resolve_id(r["id"][-6:])["id"] == r["id"]
    assert ds.resolve_id("nope") is None


def test_a_reply_is_queued_under_the_message_and_an_unknown_id_is_refused():
    r = _msg(7, author="Liam")
    said = ds.reply(r["id"][-6:], "Hello Liam, good to see you.")
    assert said.startswith("My reply to Liam in #general is queued to send (")
    q = ds.queued()
    assert len(q) == 1 and q[0]["kind"] == "reply" and q[0]["target"] == r["id"]
    assert q[0]["channel_id"] == "777" and q[0]["status"] == "queued"
    bad = ds.reply("zzzzzz", "hi")
    assert bad.startswith("I do not have a message") and "Recent ids:" in bad
    assert ds.reply(r["id"][-6:], "   ") == "I need the text of my reply."


def test_a_post_needs_one_of_her_channels():
    ds.set_channels([{"id": "777", "name": "general"}])
    assert ds.post("general", "Good morning.").startswith("Posted in #general (queued,")
    out = ds.post("secret", "psst")
    assert out.startswith("I have no channel #secret") and "#general" in out
    assert len(ds.queued()) == 1


def test_a_reaction_is_queued():
    r = _msg(3)
    assert ds.react(r["id"][-6:], "👍").startswith("Reacted 👍 to Liam's message (queued,")
    assert ds.queued()[0]["kind"] == "react"


def test_the_hourly_cap_holds(monkeypatch):
    monkeypatch.setattr(ds, "_cfg", lambda key, default: 2 if key == "max_posts_per_hour" else default)
    r = _msg(1)
    ds.set_channels([{"id": "777", "name": "general"}])
    assert ds.reply(r["id"][-6:], "one").startswith("My reply to")
    assert ds.post("general", "two").startswith("Posted")
    assert ds.reply(r["id"][-6:], "three") == "I have posted 2 times this hour, which is my cap. Later."


def test_the_bridge_marks_what_it_sent_or_could_not():
    r = _msg(1)
    ds.reply(r["id"][-6:], "hello")
    oid = ds.queued()[0]["oid"]
    ds.mark(oid, "sent")
    assert ds.queued() == []
    assert ds.outbox()[-1]["status"] == "sent" and ds.outbox()[-1]["text"] == "hello"
    ds.post("general", "x") if ds.set_channels([{"id": "777", "name": "general"}]) is None else None
    oid2 = ds.queued()[0]["oid"]
    ds.mark(oid2, "failed", "Forbidden")
    assert ds.queued() == [] and ds.outbox()[-1]["reason"] == "Forbidden"


def test_the_summary_for_the_dashboard():
    _msg(1)
    s = ds.summary()
    assert s["on"] is True and s["new"] == 1 and s["seen_total"] == 1
    assert s["recent"] and "Liam (new to me): message 1" in s["recent"][0]
