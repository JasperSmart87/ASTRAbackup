"""Her private messages: edges the main file and the safety file do not reach.

Two kinds. The first four were real defects found by review before the first
send: a Discord display name is typed by whoever owns the account, so a second
account called Morgan, Jaspie, Jasper or "the easel" took over an entry of her
people book (and with it the account a private message goes to). The rest pin
rules that mutation checking showed nothing else held: the check and the
queueing are one step, a part of herself is never in the list of people she can
message, the hour window closes at exactly an hour, a 403 that is not "closed"
is not reported as closed, the reason she reads is not cut, and the person's own
name does not silently win over a second account filed under them.

No network, no real state: the same fakes as test_discord_dm.py.
"""
from __future__ import annotations

import asyncio
import os
import sys
import threading
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import discord_state as ds
import astra_discord as bridge
import people

from test_discord_dm import (_clean, book, clock, lines, _DMUser, _DMClient, _queue_dm,  # noqa: F401
                             MORGAN_ID, JASPIE_ID)


# ===================================================== a display name is not an identity
def test_a_second_account_with_the_same_display_name_is_never_her_door_to_the_person_she_knows(book):
    """Display names are not unique. app._discord_register files every account that writes in #general
    through people.register_discord, which used to reuse an existing entry of the same name and rewrite its door."""
    people.register_discord("900000000000000001", "Morgan")
    said, queued = ds.message_act("Morgan", "something meant for Morgan only")
    assert queued and ds.queued()[-1]["target"] == MORGAN_ID, "it went to the stranger's account"


def test_a_second_account_called_jaspie_does_not_replace_jaspies_door(book):
    people.register_discord("900000000000000002", "Jaspie")
    assert people._load()["Jaspie"]["platform_ids"]["discord"] == JASPIE_ID


def test_a_stranger_called_jasper_does_not_get_a_door_on_the_person_the_camera_knows(book):
    people.register_discord("900000000000000003", "Jasper")
    said, queued = ds.message_act("Jasper", "for Jasper")
    assert queued is False, said


def test_a_stranger_called_the_easel_does_not_turn_a_part_of_me_into_someone_she_can_message(book):
    people.register_discord("900000000000000004", "the easel")
    said, queued = ds.message_act("the easel", "hi")
    assert queued is False and "part of me" in said, said


# ===================================================== a person's own name does not silently win
def test_a_primary_with_its_own_door_and_an_alias_with_another_is_refused_not_preferred(book):
    """A second account on the primary's own entry (hand-edited, or filed before register_discord stopped
    adopting names) used to win without a word: the person's own door beat every alias's."""
    d = people._load()
    d["Morgan"]["platform_ids"] = {"discord": "11"}
    people._save(d)
    got = ds._address("Morgan")
    assert got[0] == "" and got[1] == "" and "more than one Discord account on file" in got[2], got
    said, queued = ds.message_act("Morgan", "hi")
    assert queued is False and ds.outbox() == []
    # an account she names exactly is still that account, whichever entry it is on
    assert ds._address("mesx7235") == ("Morgan", MORGAN_ID, "")


def test_a_primary_with_its_own_door_alone_is_reached(book):
    assert ds._address("Jaspie") == ("Jaspie", JASPIE_ID, "")


# ===================================================== gaps the first tests left (found by mutation)
def test_the_check_and_the_queueing_are_one_step(book, monkeypatch):
    """Two threads write to the same person at once (a visit and an inbound turn): exactly one goes."""
    real = ds._posts_last_hour

    def slow():
        time.sleep(0.2)
        return real()
    monkeypatch.setattr(ds, "_posts_last_hour", slow)
    out = []
    ts = [threading.Thread(target=lambda: out.append(ds.message_act("Morgan", "hi"))) for _ in range(2)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sorted(q for _, q in out) == [False, True] and len(ds.queued()) == 1


def test_an_account_filed_as_a_part_of_me_or_herself_is_not_in_the_list_of_people_she_can_message(book):
    people.register_discord("81", "Relay")
    people.set_kind("Relay", "system")
    people.register_discord("82", "Mirror")
    people.set_kind("Mirror", "self")
    assert "Relay" not in ds.reachable() and "Mirror" not in ds.reachable()


def test_an_alias_filed_as_a_part_of_me_is_refused_though_its_primary_is_a_person(book):
    people.register_discord("92", "Relay2")
    people.register_discord("93", "Human2")
    assert people.link("Relay2", "Human2")
    people.set_kind("Relay2", "system")
    said, queued = ds.message_act("Relay2", "hi")
    assert queued is False and "part of me" in said


def test_a_primary_that_lists_the_alias_reaches_it_even_when_the_alias_does_not_point_back(book):
    d = people._load()
    del d["mesx7235"]["same_as"]
    people._save(d)
    assert ds._address("Morgan") == ("Morgan", MORGAN_ID, "")


def test_a_dangling_same_as_still_reaches_the_account(book):
    people.register_discord("94", "Orphan")
    d = people._load()
    d["Orphan"]["same_as"] = "Nobody At All"
    people._save(d)
    assert ds._address("Orphan") == ("Orphan", "94", "")


def test_the_hour_window_is_closed_at_exactly_one_hour(book, clock):
    assert ds.message_act("P0", "x")[1]
    for i in range(1, 5):
        clock.advance(10)
        assert ds.message_act(f"P{i}", "x")[1]
    clock.advance(3600 - 40)                   # exactly 3600 s after the first
    assert ds.message_act("P5", "x")[1] is True, "the first has just left the hour"


# ===================================================== what she reads when it did not go
def test_a_403_that_is_not_closed_dms_is_not_reported_as_closed_dms(book, lines):
    class Forbidden(Exception):
        status, code = 403, 40002              # 'You need to verify your account', not 50007
    user = _DMUser(MORGAN_ID, send_error=Forbidden("You need to verify your account"))
    asyncio.run(bridge.deliver(_DMClient(cached=[user]), _queue_dm()))
    assert "closed" not in ds.outbox()[-1]["reason"]
    assert "too fast or restricted" in ds.outbox()[-1]["reason"]


def test_a_403_with_another_code_is_not_their_dms_being_closed(book, lines):
    """Missing access / permissions (50013) is a 403 too; it is not the person's door."""
    class Forbidden(Exception):
        status, code = 403, 50013
    user = _DMUser(MORGAN_ID, send_error=Forbidden("Missing Permissions"))
    asyncio.run(bridge.deliver(_DMClient(cached=[user]), _queue_dm()))
    reason = ds.outbox()[-1]["reason"]
    assert "closed" not in reason and reason == "Forbidden: Missing Permissions", reason


def test_the_reason_she_reads_is_not_cut_in_the_middle_of_a_sentence(book, lines):
    class Forbidden(Exception):
        status, code = 403, 50007
    user = _DMUser(MORGAN_ID, send_error=Forbidden("Cannot send messages to this user"))
    asyncio.run(bridge.deliver(_DMClient(cached=[user]), _queue_dm()))
    shown = ds.missed_block().splitlines()[2]
    assert ds.outbox()[-1]["reason"] == "their DMs are closed to me (Forbidden)"
    assert "(their DMs are closed to me (Forbidden)):" in shown, shown


def test_a_long_reason_is_not_cut_at_sixty_either(book, lines):
    """The brakes sentence and the 'waited too long' sentence are longer than the sixty characters a
    channel act's reason is cut to; she reads them whole, because they are how she learns the rule."""
    class Slow(Exception):
        status, code = 429, 0
    asyncio.run(bridge.deliver(_DMClient(cached=[_DMUser(MORGAN_ID, send_error=Slow("slow down"))]), _queue_dm()))
    reason = ds.outbox()[-1]["reason"]
    assert len(reason) > 60 and "too fast or restricted" in reason
    assert reason in ds.missed_block(), "the whole sentence is in what she reads"


class _ByStatus(Exception):                    # not named Forbidden, no code: an HTTP 403 and nothing else
    status = 403


class Forbidden(Exception):                    # named Forbidden, no status, no code
    pass


@pytest.mark.parametrize("err", [_ByStatus("x"), Forbidden("x")], ids=["by_status_alone", "by_name_alone"])
def test_closed_dms_are_read_from_the_status_alone_and_from_the_name_alone(book, lines, err):
    """Each disjunct of _dm_failure on its own: the fakes elsewhere carry name, status and code at once."""
    user = _DMUser(MORGAN_ID, send_error=err)
    asyncio.run(bridge.deliver(_DMClient(cached=[user]), _queue_dm()))
    assert "DMs are closed to me" in ds.outbox()[-1]["reason"]


def test_closed_dms_are_read_from_the_code_alone(book, lines):
    class Odd(Exception):
        code = 50007
    asyncio.run(bridge.deliver(_DMClient(cached=[_DMUser(MORGAN_ID, send_error=Odd("x"))]), _queue_dm()))
    assert "DMs are closed to me" in ds.outbox()[-1]["reason"]


def test_utf8_text_round_trips_through_the_outbox_and_the_send(book, lines):
    text = "caf" + chr(0xE9) + " " + chr(0x1F319) + " " + chr(0x65E5) + chr(0x672C) + chr(0x8A9E) + " " + chr(0x2014) + " done"
    user = _DMUser(MORGAN_ID)
    assert ds.message_act("Morgan", text)[1] is True
    asyncio.run(bridge.deliver(_DMClient(cached=[user]), ds.queued()[0]))
    assert user.sent == [text] and ds.outbox()[-1]["status"] == "sent"


# ===================================================== what the dashboard and the check say
def test_the_dashboard_row_of_a_private_message_names_who_it_was_for(book):
    assert ds.message_act("Morgan", "hello there")[1] is True
    did = ds.summary()["did"]
    assert did[-1]["kind"] == "dm" and did[-1]["person"] == "Morgan" and did[-1]["channel"] == "DM"
    r = ds.queued()[0]
    ds.mark(r["oid"], "sent", sent_id="7001")
    assert [d["person"] for d in ds.summary()["did"] if d["kind"] == "dm"] == ["Morgan", "Morgan"]


def test_the_dashboard_rows_of_a_reply_are_as_they_were(book):
    row = {"id": "3000000000000001", "channel": "general", "channel_id": "777", "thread": "",
           "author_id": "43", "author": "Sam", "text": "hello", "ts": time.time(), "reply_to": "",
           "mentions_me": True, "is_dm": False}
    ds.append_inbox(row)
    ds.reply(row["id"][-6:], "Hello Sam.")
    assert set(ds.summary()["did"][-1]) == {"kind", "channel", "text", "status", "ts"}, "no person on a channel act"


def test_check_says_what_this_shell_will_send(lines, monkeypatch):
    monkeypatch.setenv("ASTRA_DISCORD_TOKEN", "x")
    bridge.check()
    assert any("private messages (dm) she queued" in l for l in lines), lines
    lines.clear()
    monkeypatch.setenv("ASTRA_DISCORD_DM", "0")
    bridge.check()
    sent = [l for l in lines if "sent for her" in l]
    assert sent and "OFF in this shell" in sent[0] and "ASTRA_DISCORD_DM" in sent[0], lines
