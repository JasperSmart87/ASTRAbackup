"""F: the bridge, against fakes and no network.

row_from decides what a Discord message is to her; deliver sends what she
queued and marks it. The discord library is imported only in main(), which
these tests never call.
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
import datetime as dt
import os
import shutil
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

ds = pytest.importorskip("discord_state")
bridge = pytest.importorskip("astra_discord")

ME = 999


class _User:
    def __init__(self, uid, name):
        self.id, self.display_name, self.name = uid, name, name


class _Channel:
    def __init__(self, cid, name, parent=None, send_error=None):
        self.id, self.name, self.parent = cid, name, parent
        self.sent = []
        self.messages = {}
        self.send_error = send_error
        self.fetched = []

    async def fetch_message(self, mid):
        self.fetched.append(int(mid))
        return self.messages[int(mid)]

    async def send(self, text, reference=None):
        if self.send_error is not None:
            raise self.send_error
        target = getattr(reference, "message_id", None)
        self.sent.append((text, int(target) if target is not None else None))


class DMChannel:
    def __init__(self, cid):
        self.id = cid
        self.sent = []
        self.messages = {}

    async def fetch_message(self, mid):
        return self.messages[int(mid)]

    async def send(self, text, reference=None):
        target = getattr(reference, "message_id", None)
        self.sent.append((text, int(target) if target is not None else None))


class _Ref:
    def __init__(self, mid):
        self.message_id = mid


class _Message:
    def __init__(self, mid, author, channel, content, mentions=(), reference=None):
        self.id, self.author, self.channel, self.content = mid, author, channel, content
        self.mentions, self.reference = list(mentions), reference
        self.created_at = dt.datetime(2026, 9, 2, 8, 30, tzinfo=dt.timezone.utc)
        self.reactions = []

    async def add_reaction(self, emoji):
        self.reactions.append(emoji)


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.setenv("ASTRA_DISCORD", "1")
    shutil.rmtree(ds.DIR, ignore_errors=True)
    yield


def test_a_message_in_a_watched_channel_becomes_an_inbox_row():
    liam = _User(42, "Liam")
    ch = _Channel(777, "general")
    m = _Message(123456789012, liam, ch, "  hello   there ", mentions=[_User(ME, "Astra")])
    row = bridge.row_from(m, ME, ["general"])
    assert row["id"] == "123456789012" and row["channel"] == "general"
    assert row["channel_id"] == "777" and row["author"] == "Liam" and row["author_id"] == "42"
    assert row["text"] == "hello there" and row["mentions_me"] is True and row["is_dm"] is False
    assert row["ts"] == m.created_at.timestamp()


def test_her_own_messages_unwatched_channels_and_empty_text_are_not_hers_to_see():
    ch = _Channel(777, "general")
    assert bridge.row_from(_Message(1, _User(ME, "Astra"), ch, "me"), ME, ["general"]) is None
    assert bridge.row_from(_Message(2, _User(42, "Liam"), _Channel(1, "secret"), "x"), ME, ["general"]) is None
    assert bridge.row_from(_Message(3, _User(42, "Liam"), ch, "   "), ME, ["general"]) is None


def test_a_thread_under_a_watched_channel_and_a_dm_are_seen():
    parent = _Channel(777, "general")
    thread = _Channel(778, "a post about figs", parent=parent)
    row = bridge.row_from(_Message(4, _User(42, "Liam"), thread, "figs!"), ME, ["general"])
    assert row["channel"] == "general" and row["thread"] == "a post about figs"
    dm = bridge.row_from(_Message(5, _User(43, "Sam"), DMChannel(900), "psst"), ME, ["general"])
    assert dm["is_dm"] is True and dm["channel"] == "DM" and dm["mentions_me"] is True


def test_a_reply_reference_is_kept():
    ch = _Channel(777, "general")
    row = bridge.row_from(_Message(6, _User(42, "Liam"), ch, "yes", reference=_Ref(5)), ME, ["general"])
    assert row["reply_to"] == "5"


class _Client:
    def __init__(self, *channels):
        self._c = {c.id: c for c in channels}

    def get_channel(self, cid):
        return self._c.get(int(cid))

    async def fetch_channel(self, cid):
        return self._c[int(cid)]


def test_deliver_sends_a_reply_under_the_message_and_marks_it_sent():
    ch = _Channel(777, "general")
    m = _Message(123, _User(42, "Liam"), ch, "hello")
    ch.messages[123] = m
    ds.append_inbox(bridge.row_from(m, ME, ["general"]))
    ds.reply("123", "Hello Liam.")
    row = ds.queued()[0]
    asyncio.run(bridge.deliver(_Client(ch), row))
    assert ch.sent == [("Hello Liam.", 123)]
    assert ds.queued() == [] and ds.outbox()[-1]["status"] == "sent"
    # nothing was fetched: the reference is the two ids off the row
    assert ch.fetched == []


def test_a_reply_to_a_message_that_is_gone_still_lands():
    """2026-09-05 15:49: three replies died fetching a deleted message,
    after she had already been told she had answered."""
    ch = _Channel(777, "general")
    m = _Message(123, _User(42, "Liam"), ch, "hello")
    ds.append_inbox(bridge.row_from(m, ME, ["general"]))
    ds.reply("123", "Hello Liam.")          # ch.messages is empty: it is gone
    asyncio.run(bridge.deliver(_Client(ch), ds.queued()[0]))
    assert ch.sent == [("Hello Liam.", 123)]
    assert ds.outbox()[-1]["status"] == "sent"


def test_the_reply_reference_does_not_fail_when_the_message_is_gone():
    ref = bridge._reply_reference({"target": "123", "channel_id": "777"})
    assert ref.message_id == 123 and ref.channel_id == 777
    assert ref.fail_if_not_exists is False
    assert ref.to_dict()["fail_if_not_exists"] is False


def test_deliver_posts_and_reacts():
    ch = _Channel(777, "general")
    m = _Message(5, _User(42, "Liam"), ch, "hi")
    ch.messages[5] = m
    ds.append_inbox(bridge.row_from(m, ME, ["general"]))
    ds.set_channels([{"id": "777", "name": "general"}])
    ds.post("general", "Good morning.")
    ds.react("5", "👍")
    client = _Client(ch)
    for row in list(ds.queued()):
        asyncio.run(bridge.deliver(client, row))
    assert ch.sent == [("Good morning.", None)]
    assert m.reactions == ["👍"]
    assert ds.queued() == []


def test_a_failure_is_marked_with_its_reason_and_the_pump_goes_on():
    ch = _Channel(777, "general", send_error=KeyError(9))
    m = _Message(9, _User(42, "Liam"), ch, "hi")
    ds.append_inbox(bridge.row_from(m, ME, ["general"]))
    ds.reply("9", "hello")  # the send itself raises: KeyError
    row = ds.queued()[0]
    asyncio.run(bridge.deliver(_Client(ch), row))
    last = ds.outbox()[-1]
    assert last["status"] == "failed" and "KeyError" in last["reason"]
    assert ds.queued() == []


def test_the_bridge_refuses_to_start_without_the_flag_or_the_token(monkeypatch):
    monkeypatch.setenv("ASTRA_DISCORD", "0")
    assert bridge.main() == 2
    monkeypatch.setenv("ASTRA_DISCORD", "1")
    monkeypatch.delenv("ASTRA_DISCORD_TOKEN", raising=False)
    assert bridge.main() == 2


# ---------------------------------------------- who else, and what I sent
def test_a_row_keeps_who_else_was_addressed_and_who_was_replied_to():
    """2026-09-04: only "mentions me" was kept, so Sam answering Liam read
    as Sam talking to no one; and a reply carried an id, never a name."""
    ch = _Channel(777, "general")
    liam, sam = _User(42, "Liam"), _User(43, "Sam")
    first = _Message(1, liam, ch, "are you coming?")
    ref = _Ref(1)
    ref.resolved = first
    row = bridge.row_from(_Message(2, sam, ch, "yes, and Astra too", mentions=[liam, _User(ME, "Astra")],
                                   reference=ref), ME, ["general"])
    assert row["mentions"] == ["Liam"] and row["mentions_me"] is True
    assert row["reply_to"] == "1" and row["reply_to_author"] == "Liam"
    mine = _Message(3, _User(ME, "Astra"), ch, "hello")
    ref_me = _Ref(3)
    ref_me.resolved = mine
    assert bridge.row_from(_Message(4, liam, ch, "hi Astra", reference=ref_me), ME, ["general"])["reply_to_author"] == "me"
    assert bridge.row_from(_Message(5, liam, ch, "hi", reference=_Ref(9)), ME, ["general"])["reply_to_author"] == ""


class _ChannelThatReturns(_Channel):
    async def send(self, text, reference=None):
        await super().send(text, reference)
        return SimpleNamespace(id=5000 + len(self.sent))


def test_deliver_keeps_the_id_of_what_it_sent_so_a_reply_to_me_reads_as_one():
    ch = _ChannelThatReturns(777, "general")
    m = _Message(123, _User(42, "Liam"), ch, "hello")
    ch.messages[123] = m
    ds.append_inbox(bridge.row_from(m, ME, ["general"]))
    ds.reply("123", "Hello Liam.")
    asyncio.run(bridge.deliver(_Client(ch), ds.queued()[0]))
    last = ds.outbox()[-1]
    assert last["status"] == "sent" and last["sent_id"] == "5001"
    ds.append_inbox(bridge.row_from(_Message(124, _User(42, "Liam"), ch, "thanks", reference=_Ref(5001)), ME, ["general"]))
    assert "Liam -> me: thanks" in ds.render(ds.inbox()[-1:])
