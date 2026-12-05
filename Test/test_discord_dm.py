"""F: she can message one person, privately.

A DM is an act like a reply, a post or a reaction: she queues it (discord_state
.message), the bridge sends it (astra_discord.deliver) and marks it sent or
failed, and the visit counts what went out. It lands in someone's own space and
nobody asked for it, so it has the most rules: whom she may write to, how often,
and a plain sentence for every refusal.

This file is the state side and the bridge side: it needs discord_state,
astra_discord and people only. The half that needs her brain and her app (the
tool in her registry, the visit, the route their answer takes) is in
test_discord_dm_app.py; the consent and safety rules are in test_discord_dm_safety.py.

Everything here runs against fakes and no network: a people book written to a
temporary file, a clock the test moves, a client whose users record what they are
sent. conftest points discord_state.DIR at a temporary directory; these tests
point it (and the people book) at their own, per test.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import os
import sys
import time
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

ds = pytest.importorskip("discord_state")
bridge = pytest.importorskip("astra_discord")
people = pytest.importorskip("people")

ME = 999
MORGAN_ID = "657299049392635905"      # the account Morgan came in by (mesx7235)
JASPIE_ID = "760197816001364008"


# ------------------------------------------------------------------ fixtures
@pytest.fixture(autouse=True)
def _clean(monkeypatch, tmp_path):
    monkeypatch.setenv("ASTRA_DISCORD", "1")
    monkeypatch.delenv("ASTRA_DISCORD_DM", raising=False)
    monkeypatch.setattr(ds, "DIR", str(tmp_path / "discord"))
    monkeypatch.setattr(people, "STATE_PATH", str(tmp_path / "people.json"))
    yield


@pytest.fixture
def book():
    """Her people book, built through people.py itself: Morgan is the primary
    with no Discord account of her own, mesx7235 is the account she came in by
    (the shape of the real book)."""
    people.register_discord(MORGAN_ID, "mesx7235")
    people.set_kind("Morgan", "person")
    assert people.link("mesx7235", "Morgan")
    people.register_discord(JASPIE_ID, "Jaspie")
    people.register_discord("43", "Sam")
    people.register_discord("99", "Botty")
    people.set_kind("Jasper", "person")           # a person with no Discord account on file
    people.set_kind("Codex", "agent")
    people.set_kind("the easel", "system")
    people.set_kind("Astra", "self")
    people.set_kind("Herself", "self")            # her own entry, under whatever name the book has for her
    people.register_discord("71", "Twin A")       # one person, two accounts
    people.register_discord("72", "Twin B")
    people.set_kind("Twin", "person")
    assert people.link("Twin A", "Twin") and people.link("Twin B", "Twin")
    for i in range(6):                            # enough people for the hourly cap
        people.register_discord(str(500 + i), f"P{i}")
    # Consent: a private message answers someone who came to her. Everyone here
    # has spoken to her (an @mention) an hour before the test starts; a test
    # that needs them to answer a private message of hers calls _answers().
    for uid, name in ((MORGAN_ID, "mesx7235"), (JASPIE_ID, "Jaspie"), ("43", "Sam"), ("71", "Twin A"),
                      ("72", "Twin B")) + tuple((str(500 + i), f"P{i}") for i in range(6)):
        _answers(uid, name, back=3600)
    ds.mark_seen("lobby", ds.time.time())          # read already: they are not "new" in what a test shows her
    return people._load()


_ANSWER_N = [0]


def _answers(uid, name, back=0.0, **kw):
    """`name` speaks to her (an @mention) `back` seconds before the clock's now."""
    _ANSWER_N[0] += 1
    row = {"id": f"28{_ANSWER_N[0]:016d}", "channel": "lobby", "channel_id": "778", "thread": "",
           "author_id": str(uid), "author": name, "text": f"hello there {_ANSWER_N[0]}",
           "ts": ds.time.time() - back, "reply_to": "", "mentions_me": True, "is_dm": False, "is_bot": False}
    row.update(kw)
    ds.append_inbox(row)
    return row


class _Clock:
    """The clock discord_state reads (it asks `time` for time.time() and for
    formatting); the test moves it. Whatever else is asked goes to the real one."""

    def __init__(self, t=None):
        self.t = float(round(time.time()) if t is None else t)   # starts at the real now, so rows made before it are before it

    def time(self) -> float:
        return self.t

    def __getattr__(self, name):
        return getattr(time, name)

    def advance(self, seconds: float) -> None:
        self.t += float(seconds)


@pytest.fixture
def clock(monkeypatch):
    c = _Clock()
    monkeypatch.setattr(ds, "time", c)
    return c


def _msg(i, author="Sam", author_id="43", channel="general", **kw):
    row = {"id": f"3000000000000{i:05d}", "channel": channel, "channel_id": "777",
           "thread": "", "author_id": author_id, "author": author, "text": f"message {i}",
           "ts": 1_700_000_000.0 + i, "reply_to": "", "mentions_me": False, "is_dm": False}
    row.update(kw)
    ds.append_inbox(row)
    return row


# ============================================================ the state side
def test_the_tool_follows_both_flags(monkeypatch):
    assert ds.dm_on() is True                      # her Discord on, nothing said about DMs: on
    for off in ("0", "off", "No", "false", " 0 "):
        monkeypatch.setenv("ASTRA_DISCORD_DM", off)
        assert ds.dm_on() is False, off
    monkeypatch.setenv("ASTRA_DISCORD_DM", "1")
    assert ds.dm_on() is True
    monkeypatch.setenv("ASTRA_DISCORD", "0")
    assert ds.dm_on() is False, "no Discord, no private messages, whatever the second flag says"


def test_a_name_reaches_the_account_through_its_alias(book):
    """Morgan has no Discord account on her own entry; mesx7235 holds it."""
    assert "platform_ids" not in book["Morgan"] and book["mesx7235"]["platform_ids"]["discord"] == MORGAN_ID
    for typed in ("Morgan", "morgan", " @Morgan ", "mesx7235", "MESX7235"):
        assert ds._address(typed) == ("Morgan", MORGAN_ID, ""), typed
    assert ds._address("Jaspie") == ("Jaspie", JASPIE_ID, "")
    # one person with two accounts: the one she names is the one it goes to
    assert ds._address("Twin A") == ("Twin", "71", "") and ds._address("twin b") == ("Twin", "72", "")
    # the link is found from the alias's side too (same_as), should the primary's list of aliases be missing
    d = people._load()
    del d["Morgan"]["aliases"]
    people._save(d)
    assert ds._address("Morgan") == ("Morgan", MORGAN_ID, "")
    d["Morgan"]["aliases"] = ["mesx7235"]
    people._save(d)
    said = ds.message("Morgan", "  I kept   thinking about what you asked me. ")
    assert said == "My private message to Morgan is queued to send (" + ds.queued()[0]["oid"] + ")."
    assert "thinking" not in said, "the words are not echoed: they ride along in a retained line otherwise"
    q = ds.queued()
    assert len(q) == 1
    assert q[0]["kind"] == "dm" and q[0]["target"] == MORGAN_ID and q[0]["person"] == "Morgan"
    assert q[0]["text"] == "I kept thinking about what you asked me."
    assert q[0]["channel"] == "DM" and q[0]["channel_id"] == "" and q[0]["status"] == "queued"


def test_a_dm_is_queued_then_sent_or_failed_like_the_other_acts(book, clock):
    r = _msg(1, author="Sam", mentions_me=True)
    assert ds.reply(r["id"][-6:], "Hello Sam.").startswith("My reply to Sam in #general is queued")
    ds.message("Morgan", "First.")
    dm = [x for x in ds.queued() if x["kind"] == "dm"][0]
    clock.advance(3)
    ds.mark(dm["oid"], "sent", sent_id="7001")
    got = ds.status_of([dm["oid"]])[dm["oid"]]
    assert got["status"] == "sent" and got["sent_id"] == "7001"
    assert got["person"] == "Morgan" and got["target"] == MORGAN_ID, "the verdict keeps what was queued"
    assert [x["kind"] for x in ds.queued()] == ["reply"], "a sent DM is no longer queued"
    assert ds.unsent() == []
    # the sent id makes a reply to it read as a reply to ME
    assert "7001" in ds._my_sent_ids()
    # a second one that failed: told where she reads, with who it was for
    clock.advance(1200)
    ds.message("Jaspie", "Second.")
    dm2 = [x for x in ds.queued() if x["kind"] == "dm"][0]
    ds.mark(dm2["oid"], "failed", "their DMs are closed to me (Forbidden)")
    assert [x["person"] for x in ds.unsent()] == ["Jaspie"]
    missed = ds.missed_block()
    assert "DID NOT GO OUT" in missed
    assert "my private message to Jaspie was not sent (their DMs are closed to me (Forbidden)): 'Second.'" in missed
    assert "#DM" not in missed, "a private message has no channel to be named in"


def test_a_dm_does_not_disturb_what_she_has_answered_or_not_read(book):
    r = _msg(1, author="Sam", mentions_me=True)
    ds.reply(r["id"][-6:], "Hello Sam.")
    before = (ds.answered_ids(), [m["id"] for m in ds.new_messages()])
    assert before[0] == {r["id"]}
    ds.message("Morgan", "Hello.")
    dm = [x for x in ds.queued() if x["kind"] == "dm"][0]
    ds.mark(dm["oid"], "sent", sent_id="7001")
    assert (ds.answered_ids(), [m["id"] for m in ds.new_messages()]) == before
    s = ds.summary()
    assert s["queued"] == 1 and s["did"][-1]["kind"] == "dm" and s["did"][-1]["status"] == "sent"


@pytest.mark.parametrize("person,text,fragment", [
    ("Morgan", "   ", "I need the text of my message."),
    ("Morgan", "x" * 401, "My message is 401 characters; a private message is at most 400."),
    ("", "hi", "I need the name of the person this is for."),
    ("   ", "hi", "I need the name of the person this is for."),
    ("Nobody", "hi", "I do not know anyone called 'Nobody'. People I can message:"),
    ("657299049392635905", "hi", "I do not know anyone called"),      # an id is not a name she can use
    ("Jasper", "hi", "I have no Discord account on file for Jasper, so there is nowhere to send it."),
    ("Codex", "hi", "I have no Discord account on file for Codex"),
    ("the easel", "hi", "the easel is a part of me, not a person."),
    ("Astra", "hi", "That is me. A private message is for someone else."),
    ("me", "hi", "That is me. A private message is for someone else."),
    ("herself", "hi", "That is me. A private message is for someone else."),
    ("Twin", "hi", "Twin has more than one Discord account on file (Twin A, Twin B); I say which one I mean."),
])
def test_every_refusal_is_a_plain_sentence_and_queues_nothing(book, person, text, fragment):
    said, queued = ds.message_act(person, text)
    assert queued is False and fragment in said, said
    assert ds.message(person, text) == said
    assert ds.outbox() == [], "a refusal leaves no row, so it is not an act and counts for nothing"


def test_the_refusals_that_name_no_one_say_whom_she_can_write_to(book):
    people.register_discord("600", "Quinn")       # an eleventh person who has spoken to her (Botty never did)
    _answers("600", "Quinn", back=60)
    said = ds.message("Nobody", "hi")
    names = said.split("People I can message: ")[1].rstrip(".")
    assert "Morgan" in names and "Jaspie" in names and "Sam" in names
    assert names.endswith(" and 1 more"), "ten are named, the rest counted"
    assert "mesx7235" not in names, "by the name she knows them by, not the account"
    assert "Jasper" not in names and "the easel" not in names and "Astra" not in names and "Codex" not in names


def test_a_bot_is_refused_by_what_the_bridge_saw_of_it(book):
    assert "Botty" in ds.reachable(), "until the bridge has seen it write as a bot it is an account like any"
    _msg(2, author="Botty", author_id="99", is_bot=True)
    said, queued = ds.message_act("Botty", "hi")
    assert queued is False and said == "Botty is a bot, not a person. I do not message bots."
    assert "Botty" not in ds.reachable()
    assert ds.outbox() == []
    # a person who is not a bot is not caught by it
    _msg(3, author="Sam", author_id="43")
    assert ds.message_act("Sam", "hi")[1] is True


def test_with_no_book_or_an_unreadable_one_there_is_no_one_to_write_to(tmp_path):
    said = ds.message("Morgan", "hi")
    assert said.startswith("I do not know anyone called 'Morgan'.") and "(no one yet)" in said
    (tmp_path / "people.json").write_text("{not json", encoding="utf-8")
    assert ds.message("Morgan", "hi").startswith("I do not know anyone called")
    assert ds.outbox() == []


def test_the_text_limit_is_four_hundred(book):
    ok = "yy " * 133 + "y"                  # 400 characters, no 40-character run (that is a key)
    assert ds.message("Morgan", ok).startswith("My private message to Morgan is queued")
    assert ds.queued()[0]["text"] == ok
    assert ds.MAX_DM_CHARS == 400


# ---------------------------------------------------------------- the caps
def test_one_to_the_same_person_in_ten_minutes(book, clock):
    assert ds.message("Morgan", "one").startswith("My private message to Morgan is queued")
    clock.advance(300)
    _answers(MORGAN_ID, "mesx7235")            # she answered at once: only the gap holds
    said, queued = ds.message_act("Morgan", "two")
    assert queued is False
    assert said.startswith("I messaged Morgan 5 minutes ago. I leave 10 minutes between private messages "
                           "to one person; in about 5 minute(s) I may.")
    assert "discord_reply" in said, "she is told how to answer what they wrote to her"
    clock.advance(299)                         # 599 s after the first: not yet
    assert ds.message_act("Morgan", "two")[1] is False
    clock.advance(1)                           # 600 s
    assert ds.message_act("Morgan", "two")[1] is True
    assert [r["text"] for r in ds.queued()] == ["one", "two"]
    # someone else was never held by Morgan's gap
    assert ds.message_act("Jaspie", "hello")[1] is True


def test_the_gap_runs_from_when_she_wrote_not_from_when_the_bridge_got_to_it(book, clock):
    """mark() restamps the row with the time of the bridge's verdict; the caps
    are about when she wrote."""
    assert ds.message_act("Morgan", "one")[1] is True
    clock.advance(500)
    _answers(MORGAN_ID, "mesx7235")
    ds.mark(ds.queued()[0]["oid"], "sent", sent_id="7001")       # a slow bridge
    clock.advance(101)                                            # 601 s after she wrote, 101 after the verdict
    assert ds.message_act("Morgan", "two")[1] is True


def test_the_gap_is_about_the_person_whatever_name_or_account_she_used(book, clock):
    assert ds.message_act("Morgan", "one")[1] is True
    clock.advance(10)
    _answers(MORGAN_ID, "mesx7235")
    said, queued = ds.message_act("mesx7235", "two")          # the same account, by its own name
    assert queued is False and said.startswith("I messaged Morgan less than a minute ago.")
    assert ds.message_act("Twin A", "one")[1] is True
    clock.advance(1)
    _answers("71", "Twin A")
    said, queued = ds.message_act("Twin B", "two")            # another account of the same person
    assert queued is False and said.startswith("I messaged Twin less than a minute ago.")
    # the book changes under her: Jaspie is found to be Jasper, after she wrote to Jaspie
    assert ds.message_act("Jaspie", "one")[1] is True
    clock.advance(1)
    _answers(JASPIE_ID, "Jaspie")
    assert people.link("Jaspie", "Jasper")
    said, queued = ds.message_act("Jasper", "two")
    assert queued is False and said.startswith("I messaged Jasper less than a minute ago.")


def test_a_message_that_failed_still_counts_for_the_two_dm_caps(book, clock):
    """Their DMs closed: it knocked all the same, and a refusal she cannot see
    the reason for is the one she tries again."""
    ds.message("Morgan", "one")
    ds.mark(ds.queued()[0]["oid"], "failed", "there is no such Discord account any more (NotFound)")
    assert ds.queued() == []
    clock.advance(120)
    said, queued = ds.message_act("Morgan", "again")
    assert queued is False and "I messaged Morgan 2 minutes ago (it did not go out)." in said
    for i in range(4):                         # four more, to four others: five attempts in all
        assert ds.message_act(f"P{i}", "hi")[1] is True
    said, queued = ds.message_act("P4", "hi")
    assert queued is False and said.startswith("I have sent 5 private message(s) this hour")


def test_five_private_messages_an_hour_in_all(book, clock):
    for i in range(5):
        assert ds.message_act(f"P{i}", f"hello {i}")[1] is True
        clock.advance(60)
    said, queued = ds.message_act("P5", "hello 5")
    assert queued is False
    assert said == "I have sent 5 private message(s) this hour, which is my cap for them. Later."
    clock.advance(3600 - 5 * 60 - 1)           # 3599 s after the first: it is still inside the hour
    assert ds.message_act("P5", "hello 5")[1] is False
    clock.advance(2)                           # the first has left the hour, the other four have not
    assert ds.message_act("P5", "hello 5")[1] is True
    assert ds.message_act("Jaspie", "hello")[1] is False, "the four that are left and P5 make five again"


def test_the_hourly_post_cap_counts_private_messages_too(book, clock, monkeypatch):
    monkeypatch.setattr(ds, "_cfg", lambda key, default: 2 if key == "max_posts_per_hour" else default)
    r = _msg(1, author="Sam", mentions_me=True)
    ds.set_channels([{"id": "777", "name": "general"}])
    assert ds._posts_last_hour() == 0
    assert ds.message_act("Morgan", "one")[1] is True
    assert ds._posts_last_hour() == 1, "a private message is one of her posts for the cap"
    assert ds.reply(r["id"][-6:], "two").startswith("My reply to Sam")
    cap = "I have posted 2 times this hour, which is my cap. Later."
    assert ds.message_act("Jaspie", "three") == (cap, False)
    assert ds.reply(r["id"][-6:], "four") == cap
    assert ds.post("general", "five") == cap
    # failed ones are not posts: the cap counts what went out or is going to
    for q in ds.queued():
        ds.mark(q["oid"], "failed", "x")
    assert ds._posts_last_hour() == 0
    # the bridge reads the same number before it puts her a row
    assert bridge._post_cap_used() is False


def test_the_caps_are_set_by_discord_states_own_settings(book, clock, monkeypatch):
    monkeypatch.setattr(ds, "_cfg", lambda key, default: {"dm_gap_min": 1.0, "max_dms_per_hour": 2}.get(key, default))
    assert ds.message_act("Morgan", "one")[1] is True
    clock.advance(30)
    assert ds.message_act("Morgan", "two")[1] is False
    clock.advance(31)
    _answers(MORGAN_ID, "mesx7235")
    assert ds.message_act("Morgan", "two")[1] is True
    assert ds.message_act("Jaspie", "three")[0].startswith("I have sent 2 private message(s) this hour")


# ------------------------------------------------------ reading it back
def test_her_private_messages_are_in_the_dm_thread_and_their_answer_reads_as_to_her(book, clock):
    _msg(1, author="Jaspie", author_id=JASPIE_ID, channel="DM", channel_id="901", is_dm=True,
         mentions_me=True, ts=clock.t - 30)               # an older DM, so the stretch begins before hers
    ds.message("Morgan", "I kept thinking about what you asked me.")
    dm = ds.queued()[0]
    clock.advance(5)
    ds.mark(dm["oid"], "sent", sent_id="7001")
    clock.advance(60)
    their = {"id": "3000000000000777", "channel": "DM", "channel_id": "900", "thread": "",
             "author_id": MORGAN_ID, "author": "mesx7235", "text": "I liked that", "ts": clock.t,
             "reply_to": "7001", "mentions_me": True, "is_dm": True}
    ds.append_inbox(their)
    page = ds.page("DM")
    assert "me -> Morgan: I kept thinking about what you asked me." in page
    assert "DM mesx7235 -> me: I liked that" in page, "a reply to what she sent reads as to her"
    assert page.index("me -> Morgan") < page.index("I liked that"), "in the order they happened"
    out = ds.new_text()
    assert "earlier, so I can follow" in out and "me -> Morgan: I kept thinking" in out
    # a failed one is not in the thread, a queued one says so
    clock.advance(700)
    ds.message("Jaspie", "later")
    assert "DM me -> Jaspie: later (queued)" in "\n".join(ln for _, ln in ds.own_lines("DM"))


def test_the_hints_name_the_tool_only_when_it_exists(monkeypatch):
    _msg(1, author="Sam", mentions_me=True)
    assert "message one person privately with discord_message(person, text), or do nothing." in ds.new_text(mark=False)
    monkeypatch.setenv("ASTRA_DISCORD_DM", "0")
    off = ds.new_text(mark=False)
    assert "discord_message" not in off
    assert "using the id in brackets; I may also do nothing." in off, "the old wording, as it was"
    # the free-time question is not widened: it still names no tool
    assert ds.block().endswith("Nobody has asked me for anything.") and "discord_message" not in ds.block()


# =========================================================== the bridge side
class _Forbidden(Exception):
    """discord.Forbidden, without the library: HTTP 403, code 50007."""
    status = 403
    code = 50007


_Forbidden.__name__ = "Forbidden"


class _NotFound(Exception):
    status = 404
    code = 10013


_NotFound.__name__ = "NotFound"


class _DMUser:
    def __init__(self, uid, bot=False, send_error=None):
        self.id, self.bot, self.send_error = int(uid), bot, send_error
        self.sent = []

    async def send(self, text, **kw):
        if self.send_error is not None:
            raise self.send_error
        self.sent.append(text)
        return SimpleNamespace(id=7000 + len(self.sent))


class _DMClient:
    """A client that knows some users from its cache and can fetch others. A
    private message never asks for a channel."""

    def __init__(self, cached=(), fetchable=(), me=ME):
        self._cached = {u.id: u for u in cached}
        self._fetchable = {u.id: u for u in fetchable}
        self.user = SimpleNamespace(id=me)
        self.fetched = []

    def get_user(self, uid):
        return self._cached.get(int(uid))

    async def fetch_user(self, uid):
        self.fetched.append(int(uid))
        if int(uid) not in self._fetchable:
            raise _NotFound("Unknown User")
        return self._fetchable[int(uid)]

    def get_channel(self, cid):
        raise AssertionError("a private message has no channel to look up")

    async def fetch_channel(self, cid):
        raise AssertionError("a private message has no channel to fetch")


@pytest.fixture
def lines(monkeypatch):
    out = []
    monkeypatch.setattr(bridge, "_log", out.append)
    return out


def _queue_dm(person="Morgan", text="I kept thinking about what you asked me."):
    assert ds.message_act(person, text)[1] is True
    return ds.queued()[-1]


def test_deliver_sends_a_dm_to_the_user_and_marks_it_sent_with_the_id(book, lines):
    user = _DMUser(MORGAN_ID)
    row = _queue_dm()
    asyncio.run(bridge.deliver(_DMClient(cached=[user]), row))
    assert user.sent == ["I kept thinking about what you asked me."]
    last = ds.outbox()[-1]
    assert last["status"] == "sent" and last["sent_id"] == "7001" and last["person"] == "Morgan"
    assert ds.queued() == []
    # what the log keeps is that it went and to whom, not her private words
    assert lines == ["sent dm to Morgan (40 characters)"]


def test_a_user_who_is_not_cached_is_fetched_once(book, lines):
    user = _DMUser(MORGAN_ID)
    client = _DMClient(fetchable=[user])
    asyncio.run(bridge.deliver(client, _queue_dm()))
    assert client.fetched == [int(MORGAN_ID)] and user.sent and ds.outbox()[-1]["status"] == "sent"


def test_closed_dms_are_marked_failed_in_plain_words_and_the_pump_goes_on(book, lines):
    user = _DMUser(MORGAN_ID, send_error=_Forbidden("Cannot send messages to this user"))
    asyncio.run(bridge.deliver(_DMClient(cached=[user]), _queue_dm()))
    last = ds.outbox()[-1]
    assert last["status"] == "failed"
    assert last["reason"] == "their DMs are closed to me (Forbidden)"
    assert ds.queued() == [] and len(ds.unsent()) == 1
    assert ("my private message to Morgan was not sent (their DMs are closed to me (Forbidden)): "
            "'I kept thinking about what you asked me.'") in ds.missed_block(), "the whole reason, not cut"
    assert any(l.startswith("failed dm to Morgan") and "Forbidden" in l for l in lines)


def test_the_real_discord_forbidden_is_read_the_same_way(book, lines):
    discord = pytest.importorskip("discord")
    err = discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"), "Cannot send messages to this user")
    user = _DMUser(MORGAN_ID, send_error=err)
    asyncio.run(bridge.deliver(_DMClient(cached=[user]), _queue_dm()))
    assert ds.outbox()[-1]["status"] == "failed" and "DMs are closed to me" in ds.outbox()[-1]["reason"]


def test_any_other_error_is_marked_with_its_name_and_a_missing_account_says_so(book, lines):
    user = _DMUser(MORGAN_ID, send_error=RuntimeError("the gateway fell over"))
    asyncio.run(bridge.deliver(_DMClient(cached=[user]), _queue_dm()))
    assert ds.outbox()[-1]["reason"] == "RuntimeError: the gateway fell over"
    # an account Discord no longer knows: nothing cached, nothing to fetch
    row = {"oid": "abc123abc123", "kind": "dm", "target": "8080", "person": "Gone", "text": "hi",
           "channel": "DM", "channel_id": "", "ts": time.time(), "status": "queued"}
    ds._append_jsonl(ds._p("outbox.jsonl"), row)
    asyncio.run(bridge.deliver(_DMClient(), row))
    assert ds.outbox()[-1]["status"] == "failed"
    assert ds.outbox()[-1]["reason"] == "there is no such Discord account any more (NotFound)"


def test_never_to_her_own_account_a_bot_nobody_or_nothing(book, lines):
    me_user = _DMUser(ME)
    for target, extra, why in ((str(ME), {}, "that account is my own; a private message is for someone else"),
                               ("", {}, "no Discord user id on this private message"),
                               ("12ab", {}, "no Discord user id on this private message"),
                               (MORGAN_ID, {"text": "   "}, "nothing to say: the private message was empty")):
        row = {"oid": "r" + target[:6].ljust(6, "0") + "xxxxx", "kind": "dm", "target": target, "person": "Morgan",
               "text": "hello", "channel": "DM", "channel_id": "", "ts": time.time(), "status": "queued"}
        row.update(extra)
        ds._append_jsonl(ds._p("outbox.jsonl"), row)
        asyncio.run(bridge.deliver(_DMClient(cached=[me_user, _DMUser(MORGAN_ID)]), row))
        last = ds.outbox()[-1]
        assert last["status"] == "failed" and last["reason"] == why, (target, last)
    assert me_user.sent == []
    bot = _DMUser(JASPIE_ID, bot=True)         # Jaspie: the rows above counted against Morgan's gap
    asyncio.run(bridge.deliver(_DMClient(cached=[bot]), _queue_dm("Jaspie", "hello")))
    assert bot.sent == [] and ds.outbox()[-1]["reason"] == "that account is a bot; I do not message bots"


def test_the_pump_sends_a_dm_among_the_other_acts(book, lines):
    """What pump() does with each queued row, with a channel and a user at hand."""

    class _Chan:
        id = 777
        name = "general"

        def __init__(self):
            self.sent = []

        async def send(self, text, reference=None):
            self.sent.append(text)
            return SimpleNamespace(id=5001)

    class _Both(_DMClient):
        def __init__(self, chan, user):
            super().__init__(cached=[user])
            self._chan = chan

        def get_channel(self, cid):
            return self._chan if int(cid) == 777 else super().get_channel(cid)

    chan, user = _Chan(), _DMUser(MORGAN_ID)
    ds.set_channels([{"id": "777", "name": "general"}])
    ds.post("general", "Good morning.")
    _queue_dm("Morgan", "A private word.")
    client = _Both(chan, user)
    for row in list(ds.queued()):
        asyncio.run(bridge.deliver(client, row))
    assert chan.sent == ["Good morning."] and user.sent == ["A private word."]
    assert ds.queued() == [] and [r["status"] for r in ds.outbox() if r["status"] != "queued"] == ["sent", "sent"]


def _dm_channel_class():
    class DMChannel:                       # the type's NAME is what the bridge reads
        def __init__(self, cid):
            self.id = cid
    return DMChannel


class _User:
    def __init__(self, uid, name):
        self.id, self.display_name, self.name = uid, name, name


class _Message:
    def __init__(self, mid, author, channel, content, reference=None):
        self.id, self.author, self.channel, self.content = mid, author, channel, content
        self.mentions, self.reference = [], reference
        self.created_at = dt.datetime(2026, 10, 5, 18, 0, tzinfo=dt.timezone.utc)


def test_her_own_dm_coming_back_from_the_gateway_is_never_put_to_her(book, lines):
    """discord.py raises on_message for the bot's own messages too, in a DM
    channel as anywhere: the bridge drops it before the mirror."""
    DMChannel = _dm_channel_class()
    echo = _Message(7001, _User(ME, "Astra"), DMChannel(900), "I kept thinking about what you asked me.")
    assert bridge.row_from(echo, ME, ["general"]) is None
    posted = []
    ib = bridge.Inbound(post=lambda r: posted.append(r) or {"answered": True, "queued": True},
                        ask=lambda: {"what": "nothing new"}, answered=lambda: set(), mine=lambda: set(),
                        post_cap=lambda: False, sleep=lambda s: None, log=lines.append)
    assert asyncio.run(bridge.handle_message(echo, _User(ME, "Astra"), ["general"], ib)) is None
    assert all(r["id"] != "7001" for r in ds.inbox()) and ib.pending_ids() == [] and posted == []
    # and the second guard: a row that carries her id is 'self' even if one got into the mirror
    ib.identify(_User(ME, "Astra"))
    assert ib.consider({"id": "1", "author_id": str(ME), "author": "Astra", "text": "hi", "is_dm": True}) == "self"
    # nothing she sent is ever a catch-up row either: her messages are not in the inbox
    assert [r for r in bridge.catchup_rows(ds.inbox(), set(), time.time(), me_id=str(ME))
            if r.get("author_id") == str(ME)] == []


def test_their_answer_arrives_as_a_dm_and_is_put_to_her_as_a_turn(book, lines):
    """The path of 'she writes, they answer': row_from sees a DM channel, the row
    is addressed to her ('dm') and the worker puts it to her app as a turn."""
    DMChannel = _dm_channel_class()
    answer = _Message(8001, _User(int(MORGAN_ID), "mesx7235"), DMChannel(900), "I liked that")
    row = bridge.row_from(answer, ME, ["general"])
    assert row["is_dm"] is True and row["channel"] == "DM" and row["mentions_me"] is True
    assert row["author_id"] == MORGAN_ID and row["is_bot"] is False
    assert bridge.addressed(row, me_id=str(ME)) == (True, "dm")
    posted = []
    ib = bridge.Inbound(post=lambda r: posted.append(r) or {"answered": True, "queued": True},
                        ask=lambda: {"what": "nothing new"}, answered=lambda: set(), mine=lambda: set(),
                        post_cap=lambda: False, sleep=lambda s: None, log=lines.append)
    ib.identify(_User(ME, "Astra"))
    assert asyncio.run(bridge.handle_message(answer, _User(ME, "Astra"), ["general"], ib)) == "queued"
    assert any(r["id"] == "8001" for r in ds.inbox()), "mirrored first, as always"
    assert ib.step() == 0.0
    assert [(r["id"], r["is_dm"], r["author_id"], r["text"]) for r in posted] == [("8001", True, MORGAN_ID, "I liked that")]
    assert "8001" in ib.handled_ids()
