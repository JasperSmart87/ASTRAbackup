"""Who is talking to whom on her Discord.

Jasper, 2026-09-04: "its super important that she can understand whos
talking to who on discord". Until then a reply showed only a message id, a
mention of anyone but her was not shown at all, her own replies were not in
the thread she read, and nothing marked a stranger as one.

Now a line reads "Jaspie (new to me) -> me: ...", "Sam -> Liam: ...", a
reply to what she sent reads "-> me", her own lines sit in the thread, and
what is new comes with the two messages before it so she can follow.
conftest points discord_state.DIR at a temporary directory.
"""
from __future__ import annotations

import os
import shutil
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

ds = pytest.importorskip("discord_state")


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.setenv("ASTRA_DISCORD", "1")
    shutil.rmtree(ds.DIR, ignore_errors=True)
    yield


IDS = {"Liam": "42", "Sam": "43", "Jaspie": "44"}


def _msg(i, author="Liam", text=None, **kw):
    row = {"id": f"1000000000000{i:05d}", "channel": "general", "channel_id": "777",
           "thread": "", "author_id": IDS.get(author, "99"), "author": author,
           "text": text or f"message {i}", "ts": 1_700_000_000.0 + i, "reply_to": "",
           "mentions_me": False, "is_dm": False}
    row.update(kw)
    ds.append_inbox(row)
    return row


def _lines(text):
    return [ln.strip() for ln in text.splitlines() if ln.strip()]


def _sent_reply(mid, text, sent_id=""):
    ds.reply(mid, text)
    oid = ds.queued()[-1]["oid"]
    ds.mark(oid, "sent", sent_id=sent_id)
    return oid


# ------------------------------------------------------------- who -> whom
def test_a_mention_of_me_reads_as_talking_to_me():
    _msg(1, "Jaspie", "hey Astra, what are you painting?", mentions_me=True)
    line = ds.render(ds.inbox())
    assert "#general Jaspie (new to me) -> me: hey Astra, what are you painting?" in line


def test_a_reply_names_who_was_replied_to():
    _msg(1, "Liam", "are you coming?")
    _msg(2, "Sam", "yes", reply_to="100000000000000001")
    _msg(3, "Sam", "what?", reply_to="555")                     # not in my inbox
    _msg(4, "Liam", "ok", reply_to="777", reply_to_author="Sam")  # the bridge resolved it
    lines = _lines(ds.render(ds.inbox()))
    assert "Sam (new to me) -> Liam: yes" in lines[1]
    assert "(a reply to 555)" in lines[2] and "->" not in lines[2], "a reply I cannot place keeps its id"
    assert "Liam -> Sam: ok" in lines[3]


def test_a_reply_to_what_i_sent_reads_as_a_reply_to_me():
    _msg(1, "Liam", "hi")
    _sent_reply("100000000000000001", "hello Liam", sent_id="2000")
    _msg(2, "Liam", "thanks", reply_to="2000")
    assert "Liam -> me: thanks" in _lines(ds.render(ds.inbox()))[-1]


def test_a_mention_of_someone_else_is_shown():
    _msg(1, "Sam", "Liam, are you coming?", mentions=["Liam"])
    _msg(2, "Sam", "and Astra too", mentions=["Liam"], mentions_me=True)
    lines = _lines(ds.render(ds.inbox()))
    assert "Sam (new to me) -> Liam: Liam, are you coming?" in lines[0]
    assert "Sam -> me, Liam: and Astra too" in lines[1]


def test_a_stranger_is_marked_once():
    _msg(1, "Sam")
    _msg(2, "Sam")
    lines = _lines(ds.render(ds.inbox()))
    assert "(new to me)" in lines[0] and "(new to me)" not in lines[1]
    rows = ds.inbox()
    assert ds.names_in(rows) == [("Sam", True)]
    assert ds.names_in([rows[1]]) == [("Sam", False)], "their first message is what makes them new"


# ------------------------------------------------------------ the thread
def test_what_is_new_comes_with_the_thread_before_it_and_my_own_lines():
    _msg(1, "Liam", "are you coming?")
    _msg(2, "Sam", "not sure")
    ds.new_text()                                     # seen
    _sent_reply("100000000000000001", "I am here.", sent_id="3000")
    _msg(3, "Liam", "great", reply_to="3000")
    text = ds.new_text()
    assert text.startswith("1 new message(s) on my Discord, from Liam.")
    i_earlier, i_new = text.index("earlier, so I can follow:"), text.index("\nnew:\n")
    assert i_earlier < i_new
    earlier = text[i_earlier:i_new]
    assert "Liam (new to me): are you coming?" in earlier and "Sam (new to me): not sure" in earlier
    assert "#general me -> Liam: I am here." in earlier
    assert "Liam -> me: great" in text[i_new:]


def test_new_names_who_is_here_and_who_is_a_stranger():
    _msg(1, "Liam", "hi")
    ds.new_text()
    _msg(2, "Liam", "again")
    _msg(3, "Jaspie", "hello", mentions_me=True)
    text = ds.new_text()
    assert text.startswith("2 new message(s) on my Discord, from Liam, Jaspie (new to me).")


def test_a_page_shows_my_lines_in_their_place():
    _msg(1, "Liam", "hi")
    _sent_reply("100000000000000001", "hello Liam", sent_id="4000")
    ds.reply("100000000000000001", "and one more")      # queued, not yet sent
    lines = _lines(ds.page("general"))
    assert "#general Liam (new to me): hi" in lines[1]
    assert "#general me -> Liam: hello Liam" in lines[2]
    assert "#general me -> Liam: and one more (queued)" in lines[3]


def test_a_failed_act_is_not_in_the_thread():
    _msg(1, "Liam", "hi")
    ds.reply("100000000000000001", "hello")
    ds.mark(ds.queued()[-1]["oid"], "failed", "KeyError")
    assert ds.own_lines("general") == []
