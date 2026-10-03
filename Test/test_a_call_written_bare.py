"""Her first Discord visit of her own, 2026-09-04 19:11, and three faults in it.

She wrote her reply as a bare function call with no CALL: in front --
    discord_reply(950056, "Work's been a blur...")
-- and the parser read it as prose. Nothing was queued, nothing told her,
she believed she had replied, and she called the visit bad. Jaspie's 19:10
message had already been answered through the mention path a minute
earlier, and the visit still showed it as new, so she answered it twice.
And asked for one thing to keep about the one person she had read from,
she wrote "I remember their patience..." with no name, and it was thrown
away.

Now: a whole line that is a registered name with parentheses is a call,
bare values taken in the order the tool declares its arguments; a message
she has replied to is not new; with one person in the room a line about
them is about them.
"""
from __future__ import annotations

import os
import shutil
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

calling = pytest.importorskip("calling")
ds = pytest.importorskip("discord_state")

HER_LINE = 'discord_reply(950056, "Work’s been a blur—just a mix of tuning systems and solving problems.")'


def _registry(sent):
    reg = calling.Registry()
    reg.add(calling.Tool("discord_reply", lambda id="", text="": sent.append((str(id), text)) or "Replied.",
                         {"id": "the id in brackets", "text": "what I say"}, "reply under one message"))
    reg.add(calling.Tool("look_up", lambda book="", about="": f"looked in {book} for {about}",
                         {"book": "which book", "about": "what"}, "look something up"))
    return reg


def _names(reg):
    return list(reg.names()), {n: list(reg.get(n).args.keys()) for n in reg.names()}


# ------------------------------------------------------------- the parser
def test_her_bare_line_is_a_call_when_the_name_is_one_she_can_call():
    reg = _registry([])
    names, order = _names(reg)
    calls, complaints = calling.parse_calls(HER_LINE, names=names, arg_order=order)
    assert complaints == []
    assert calls == [{"fn": "discord_reply",
                      "args": {"id": 950056, "text": "Work’s been a blur—just a mix of tuning systems and solving problems."}}]


def test_bare_values_find_their_names_in_the_tools_order():
    reg = _registry([])
    names, order = _names(reg)
    calls, complaints = calling.parse_calls('look_up("body", "my breath")', names=names, arg_order=order)
    assert calls == [{"fn": "look_up", "args": {"book": "body", "about": "my breath"}}] and complaints == []
    calls, complaints = calling.parse_calls('CALL: look_up("body", about="my breath")', names=names, arg_order=order)
    assert calls == [{"fn": "look_up", "args": {"book": "body", "about": "my breath"}}], "the CALL: form takes bare values too"
    calls, complaints = calling.parse_calls('look_up("a", "b", "c")', names=names, arg_order=order)
    assert calls == [] and complaints and "3 values" in complaints[0] and "book, about" in complaints[0]


def test_prose_and_unknown_names_never_match():
    reg = _registry([])
    names, order = _names(reg)
    for text in ("I would call it done.", "look(2) and see", "paint(ing) is what I do",
                 "she said discord_reply(1, \"x\") was odd", "nothing(here)"):
        calls, complaints = calling.parse_calls(text, names=names, arg_order=order)
        assert calls == [] and complaints == [], text


def test_without_names_the_old_reading_stands():
    calls, complaints = calling.parse_calls(HER_LINE)
    assert calls == [] and complaints == [], "callers that do not say what she can call are unchanged"
    calls, complaints = calling.parse_calls('CALL: look_up("body")')
    assert calls == [] and "bare value" in complaints[0], "the old complaint, when no order is known"


def test_the_bare_line_is_never_spoken():
    reg = _registry([])
    names, _ = _names(reg)
    assert calling.strip_calls("Right.\n" + HER_LINE + "\nDONE", names=names) == "Right.\n\nDONE"
    assert calling.strip_calls(HER_LINE) == HER_LINE, "without names the line is prose and stays"
    assert calling.strip_calls("I would call it done.", names=names) == "I would call it done."


def test_in_conversation_her_bare_reply_actually_goes_out():
    sent = []
    reg = _registry(sent)
    replies = iter([HER_LINE + "\nDONE", "DONE"])
    words, ran = calling.converse(lambda s, u: next(replies), reg, "I am Astra.", "1 new message", max_rounds=3)
    assert sent == [("950056", "Work’s been a blur—just a mix of tuning systems and solving problems.")]
    assert len(ran) == 1 and ran[0]["fn"] == "discord_reply", "the transcript says it really ran"
    assert "discord_reply(" not in words


# ----------------------------------------------------- a message answered
@pytest.fixture
def mirror(monkeypatch):
    monkeypatch.setenv("ASTRA_DISCORD", "1")
    shutil.rmtree(ds.DIR, ignore_errors=True)
    yield


def _msg(i, author="Jaspie", text="hello"):
    row = {"id": f"1000000000000{i:05d}", "channel": "general", "channel_id": "777", "thread": "",
           "author_id": "44", "author": author, "text": text, "ts": 1_700_000_000.0 + i,
           "reply_to": "", "mentions_me": True, "is_dm": False}
    ds.append_inbox(row)
    return row


def test_a_message_she_has_answered_is_not_new(mirror):
    a = _msg(1, text="what have you been up to?")
    b = _msg(2, text="and another thing")
    assert [r["id"] for r in ds.new_messages()] == [a["id"], b["id"]]
    ds.reply(a["id"], "Painting, mostly.")
    assert [r["id"] for r in ds.new_messages()] == [b["id"]], "answered as a turn: dealt with, not new"
    assert ds.answered_ids() == {a["id"]}
    ds.mark(ds.queued()[-1]["oid"], "failed", "KeyError")
    assert ds.answered_ids() == set()
    assert [r["id"] for r in ds.new_messages()] == [a["id"], b["id"]], "a reply that failed did not answer it"
    ds.reply(a["id"], "Painting, mostly.")
    text = ds.new_text()                                    # marks what it shows as seen
    assert text.startswith("1 new message(s)")
    assert "what have you been up to?" in text.split("\nnew:\n")[0], "the answered one is context, before what is new"


# ------------------------------------------------ one person in the room
app = pytest.importorskip("app")
people = pytest.importorskip("people")


@pytest.fixture
def books(tmp_path, monkeypatch):
    monkeypatch.setattr(people, "STATE_PATH", str(tmp_path / "people.json"))
    monkeypatch.setattr(app, "_reply_is_hers", lambda s: True)
    yield


def _stub(monkeypatch, answer):
    monkeypatch.setattr(app, "brain", SimpleNamespace(query_lm=lambda q, system="", temp=0.0, **k: answer))


def _facts(name):
    return [f["text"] for f in (people._load().get(name) or {}).get("facts") or []]


def test_with_one_person_in_the_room_a_line_about_them_is_about_them(books, monkeypatch):
    people.register_discord("44", "Jaspie")
    _stub(monkeypatch, "I remember their patience—how they’d pause just long enough to let you see the question.")
    out = app._discord_keep_once(["Jaspie"], "")
    assert out.startswith("Jaspie: I remember their patience")
    assert _facts("Jaspie") == ["I remember their patience—how they’d pause just long enough to let you see the question"]


def test_with_two_people_a_line_without_a_name_is_still_not_a_keep(books, monkeypatch):
    people.register_discord("44", "Jaspie")
    people.register_discord("42", "Liam")
    _stub(monkeypatch, "I remember their patience—how they’d pause just long enough.")
    assert app._discord_keep_once(["Jaspie", "Liam"], "") == ""
    assert _facts("Jaspie") == [] and _facts("Liam") == []


def test_a_short_or_impersonal_line_is_still_not_a_keep(books, monkeypatch):
    people.register_discord("44", "Jaspie")
    _stub(monkeypatch, "the weather was fine today and the room was quiet")
    assert app._discord_keep_once(["Jaspie"], "") == ""
    _stub(monkeypatch, "they were kind")
    assert app._discord_keep_once(["Jaspie"], "") == ""
    assert _facts("Jaspie") == []
