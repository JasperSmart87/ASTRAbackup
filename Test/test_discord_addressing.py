"""F: who is spoken to on her Discord, and getting it to her -- against fakes
and a clock the test advances itself. No network, no discord library.

Live 2026-10-05 14:35:37 Morgan (mesx7235) wrote "Hey Astra, nice to meet you,
can I ask what are your dreams ?": her name in the text and no @mention. It was
mirrored and nothing looked at it. Two more defects were found on the way: the
bridge put a mention to her ONCE and, on {"busy": true}, never again, and a bot
author would have started a reply loop the moment more than a mention counted
as being spoken to.

addressed() decides what is spoken to her; Inbound is the one worker that puts
it to her (retries, drops, flood guard) and asks her to look when someone has
written something not meant for her; catchup_rows() finds what a bridge that
was not listening, or did not understand, left behind.
"""
from __future__ import annotations

import ast
import datetime as dt
import http.client
import inspect
import json
import os
import re
import shutil
import socket
import sys
import threading
import time
import types
import urllib.error
import urllib.request

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

ds = pytest.importorskip("discord_state")
bridge = pytest.importorskip("astra_discord")

ME = 999
T0 = 1_791_000_000.0

# Morgan's row as the bridge wrote it (the live inbox.jsonl), the author id made up.
MORGAN_ID = "1556661140480594051"
MORGAN = {"id": MORGAN_ID, "channel": "general", "channel_id": "1544758146139164735",
          "thread": "", "author_id": "657000000000000001", "author": "mesx7235",
          "text": "Hey Astra, nice to meet you, can I ask what are your dreams ?",
          "ts": 1791207337.256, "reply_to": "", "reply_to_author": "", "mentions": [],
          "mentions_me": False, "is_dm": False}
JASPIE_ANSWERED_ID = "1556662150775181393"       # her 14:39:38 line to Jasper; her reply is in the outbox


# ------------------------------------------------------------------ fakes
class _User:
    def __init__(self, uid, name, bot=False):
        self.id, self.display_name, self.name, self.bot = uid, name, name, bot


class _Channel:
    def __init__(self, cid, name, parent=None):
        self.id, self.name, self.parent = cid, name, parent
        self.sent = []

    async def send(self, text, reference=None):
        self.sent.append(text)


class DMChannel:
    def __init__(self, cid):
        self.id = cid


class _Ref:
    def __init__(self, mid, resolved=None):
        self.message_id = mid
        if resolved is not None:
            self.resolved = resolved


class _Message:
    def __init__(self, mid, author, channel, content, mentions=(), reference=None, webhook_id=None):
        self.id, self.author, self.channel, self.content = mid, author, channel, content
        self.mentions, self.reference, self.webhook_id = list(mentions), reference, webhook_id
        self.created_at = dt.datetime.now(dt.timezone.utc)


class Clock:
    """A clock that only moves when the test (or the worker's sleep) says so."""

    def __init__(self, t=T0):
        self.t = float(t)

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += float(s)


class Post:
    """post_inbound, scripted: each call answers the next outcome (the last one
    repeats). An exception instance is raised."""

    def __init__(self, clock, *script):
        self.clock, self.script, self.calls = clock, list(script), []

    def __call__(self, row):
        self.calls.append((self.clock.t, str(row["id"])))
        out = self.script.pop(0) if len(self.script) > 1 else self.script[0]
        if isinstance(out, BaseException):
            raise out
        return out

    @property
    def offsets(self):
        return [round(t - T0, 3) for t, _ in self.calls]


BUSY = {"busy": True, "reason": "thinking"}
CAP = {"busy": True, "reason": "cap"}
DONE = {"answered": True, "queued": True}


class _HttpError(Exception):
    def __init__(self, code):
        super().__init__(f"HTTP Error {code}")
        self.code = code


def row(i, text="hello", author="Liam", **kw):
    r = {"id": f"3000000000000{i:05d}", "channel": "general", "channel_id": "777", "thread": "",
         "author_id": "42" if author == "Liam" else "43", "author": author, "text": text,
         "ts": T0 + i, "reply_to": "", "reply_to_author": "", "mentions": [],
         "mentions_me": False, "is_dm": False, "is_bot": False}
    r.update(kw)
    return r


def make(post=None, ask=None, answered=None, mine=None, settings=None, clock=None, **kw):
    """An Inbound on fakes. The nudge is ON here unless a test says otherwise
    (it is off by default in the product), and her post cap is not spent."""
    clock = clock or Clock()
    lines = []
    kw.setdefault("post_cap", lambda: False)
    ib = bridge.Inbound(settings or bridge.Settings(nudge=True),
                        post=post or Post(clock, DONE),
                        ask=ask or (lambda: {"what": "nothing new"}),
                        answered=answered or (lambda: set()),
                        mine=mine or (lambda: set()),
                        clock=clock, sleep=clock.sleep, log=lines.append, **kw)
    ib.identify(_User(ME, "Astra"))
    return ib, clock, lines


def drive(ib, clock, seconds):
    """Let the worker do everything that comes due in the next `seconds`,
    jumping the clock from one due time to the next."""
    end = clock.t + seconds
    for _ in range(20000):
        wait = ib.step()
        if wait is None:
            return
        if wait > 0:
            if clock.t + wait > end:
                clock.t = end
                return
            clock.t += wait
    raise AssertionError("the worker did not settle")


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.setenv("ASTRA_DISCORD", "1")
    monkeypatch.delenv("ASTRA_DISCORD_LOG", raising=False)
    # The rmtree below is safe only because the root conftest.py points
    # discord_state.DIR at a temp directory. This file lives in the live repo,
    # where the suite is run while she runs: never delete her real mirror.
    assert os.path.abspath(ds.DIR) != os.path.abspath(os.path.join(ds.ROOT, "astra_workspace", "discord")), \
        "the mirror is not isolated: this fixture would delete her real one"
    shutil.rmtree(ds.DIR, ignore_errors=True)
    # Nothing here may reach a network. A test that needs the HTTP layer sets
    # its own urlopen. (socket.socket.connect is left alone: on Windows asyncio's
    # own self-pipe is a connected socket pair.)
    calls = []

    def _boom(*a, **k):
        calls.append(a)
        raise AssertionError("a test reached for the network: " + repr(a)[:80])
    monkeypatch.setattr(urllib.request, "urlopen", _boom)
    monkeypatch.setattr(http.client.HTTPConnection, "connect", _boom)
    monkeypatch.setattr(socket, "create_connection", _boom)
    yield calls
    bridge._LOG_PATH = None
    assert calls == [], "the network was touched"


# ======================================================== who is spoken to
def test_a_mention_a_dm_and_a_reply_to_her_are_spoken_to_her():
    assert bridge.addressed(row(1, "<@999> hey", mentions_me=True)) == (True, "mention")
    assert bridge.addressed(row(2, "psst", is_dm=True, mentions_me=True)) == (True, "dm")
    assert bridge.addressed(row(3, "yes", reply_to="55", reply_to_author="me")) == (True, "reply_to_me")
    # the library had not cached the message she wrote: her outbox knows its id
    assert bridge.addressed(row(4, "yes", reply_to="5001"), mine={"5001"}) == (True, "reply_to_me")
    assert bridge.addressed(row(5, "yes", reply_to="5002"), mine={"5001"}) == (False, "")


def test_her_name_at_the_start_is_speech_to_her():
    assert bridge.addressed(row(1, "Astra, are you there?")) == (True, "name")
    assert bridge.addressed(row(2, "Hey Astra, nice to meet you")) == (True, "name")
    assert bridge.addressed(row(3, "ASTRA hello")) == (True, "name")
    assert bridge.addressed(row(4, "astra hello")) == (True, "name")


def test_morgans_row_is_spoken_to_her_and_the_old_rule_ignored_it():
    assert MORGAN["mentions_me"] is False          # why only the @mention rule let it go by
    assert bridge.addressed(MORGAN) == (True, "name")


def test_her_name_in_the_middle_counts_when_nobody_else_was_spoken_to():
    assert bridge.addressed(row(1, "i was wondering if you could tell me, Astra, what you dream of")) == (True, "name")
    assert bridge.addressed(row(2, "did you all see what Astra painted yesterday")) == (True, "name")


def test_her_name_in_the_middle_does_not_count_beside_someone_elses_mention():
    spoken_to_liam = row(1, "<@42> did you see what Astra painted yesterday", mentions=["Liam"])
    assert bridge.addressed(spoken_to_liam) == (False, "")
    # without the mention markup the row still carries who was mentioned
    assert bridge.addressed(row(2, "Liam did you see what Astra painted yesterday", mentions=["Liam"])) == (False, "")
    # but in the first four words it is speech to her even beside another mention
    assert bridge.addressed(row(3, "Astra, say hi to <@42>", mentions=["Liam"])) == (True, "name")
    assert bridge.addressed(row(4, "<@42> and Astra, hello", mentions=["Liam"])) == (True, "name")
    assert bridge.addressed(row(5, "hey you two, Astra and Liam, hello", mentions=["Liam"])) == (True, "name")
    # the fifth word is out
    assert bridge.addressed(row(6, "one two three four Astra", mentions=["Liam"])) == (False, "")
    assert bridge.addressed(row(7, "one two three Astra", mentions=["Liam"])) == (True, "name")


def test_her_name_in_a_reply_to_someone_else_follows_the_same_rule():
    """A reply that does not ping carries no mention, so the reply itself says
    who was spoken to."""
    said = "i really think that Astra would like this one"
    assert bridge.addressed(row(1, said, reply_to="9", reply_to_author="Sam")) == (False, "")
    assert bridge.addressed(row(2, "Astra would like this one", reply_to="9", reply_to_author="Sam")) == (True, "name")
    # a reply the library could not resolve says nothing about whom it was to
    assert bridge.addressed(row(3, said, reply_to="9", reply_to_author="")) == (True, "name")


def test_her_name_inside_another_word_is_not_her_name():
    for text in ("Astraeus was a Titan", "that is so constrastra", "an astral projection",
                 "astra_bot is a thing", "look at ASTRA-main and astra.py", "the Astrazeneca jab",
                 "xastra and astrax"):
        assert bridge.addressed(row(1, text)) == (False, ""), text


def test_her_name_in_a_url_or_markup_is_not_her_name():
    for text in ("see https://astra.example.com/page for it",
                 "look www.astra.com now",
                 "this https://example.com/astra is nice",
                 "astra.example.com is down",
                 "i love <:astra:123456789012345678> so much",
                 "<a:astra:123456789012345678> haha"):
        assert bridge.addressed(row(1, text)) == (False, ""), text
    # a URL is taken out BEFORE the words are split, or its query string would be split into words
    for text in ("see https://example.com/page?Astra for it", "see https://example.com/a,Astra,b ok",
                 "go to www.example.com/x;Astra now"):
        assert bridge.addressed(row(3, text)) == (False, ""), text
    # ... and still counts beside a URL
    assert bridge.addressed(row(2, "Astra, look at https://astra.example.com/page")) == (True, "name")
    # a URL is not a word: it does not push her name out of the first four
    assert bridge.addressed(row(4, "see https://example.com/page Astra, hello", mentions=["Liam"])) == (True, "name")
    assert bridge.addressed(row(5, "see https://a.b/c https://a.b/d one two Astra", mentions=["Liam"])) == (True, "name")


def test_her_name_with_punctuation_a_mention_sign_or_a_possessive_counts():
    smile = chr(0x1F60A)
    for text in ("Astra?", "(Astra) hello", "@Astra hello", "hey Astra!!", "*Astra* hi", "_Astra_ hi",
                 "\u201cAstra\u201d hello", "Astra\u2026 hello", "Astra's room is lovely",
                 "Astra\u2019s room", "hey Astra" + smile, smile + "Astra hello", "'Astra' hello"):
        assert bridge.addressed(row(1, text)) == (True, "name"), text


def test_a_bot_is_never_spoken_to_her_and_a_bot_message_says_so():
    assert bridge.addressed(row(1, "Astra, hello", is_bot=True)) == (False, "")
    assert bridge.addressed(row(2, "<@999>", is_bot=True, mentions_me=True)) == (False, "")
    assert bridge.addressed(row(3, "hi", is_bot=True, is_dm=True)) == (False, "")
    ch = _Channel(777, "general")
    r = bridge.row_from(_Message(1, _User(50, "Helper", bot=True), ch, "Astra, hello"), ME, ["general"])
    assert r["is_bot"] is True
    assert bridge.addressed(r) == (False, "")
    hook = bridge.row_from(_Message(2, _User(51, "Hook"), ch, "Astra, hello", webhook_id=77), ME, ["general"])
    assert hook["is_bot"] is True
    human = bridge.row_from(_Message(3, _User(42, "Liam"), ch, "Astra, hello"), ME, ["general"])
    assert human["is_bot"] is False
    assert bridge.addressed(human) == (True, "name")


def test_her_own_message_and_an_empty_text_are_never_spoken_to_her():
    ch = _Channel(777, "general")
    assert bridge.row_from(_Message(1, _User(ME, "Astra"), ch, "Astra, hello me"), ME, ["general"]) is None
    assert bridge.row_from(_Message(2, _User(42, "Liam"), ch, "   "), ME, ["general"]) is None
    assert bridge.addressed(row(3, "Astra, hello", author_id=str(ME)), me_id=str(ME)) == (False, "")
    assert bridge.addressed(row(4, "", mentions_me=True)) == (False, "")
    assert bridge.addressed(row(5, "   ", is_dm=True)) == (False, "")
    assert bridge.addressed(row(6, "")) == (False, "")


def test_ordinary_talk_is_not_spoken_to_her():
    for text in ("how is everyone today", "what a lovely painting", "<@42> are you coming?"):
        assert bridge.addressed(row(1, text, mentions=["Liam"] if "<@42>" in text else [])) == (False, "")


def test_a_message_built_like_morgans_goes_through_row_from_to_the_same_answer():
    ch = _Channel(1544758146139164735, "general")
    m = _Message(1556661140480594051, _User(657000000000000001, "mesx7235"), ch, MORGAN["text"])
    r = bridge.row_from(m, ME, ["general"])
    assert r["mentions_me"] is False and r["mentions"] == [] and r["is_bot"] is False
    assert bridge.addressed(r) == (True, "name")


# =========================================================== retry schedule
def test_the_retry_delays_grow_to_two_minutes_and_stay():
    assert [bridge.retry_delay(n) for n in range(1, 9)] == [15, 30, 60, 90, 120, 120, 120, 120]
    assert bridge.retry_delay(0) == 15


def test_busy_then_answered_is_tried_again_on_the_schedule():
    clock = Clock()
    post = Post(clock, CAP, BUSY, DONE)
    ib, clock, lines = make(post=post, clock=clock)
    assert ib.put(row(1, "Astra, hi"), "name") == "queued"
    drive(ib, clock, 600)
    assert post.offsets == [0, 15, 45]
    assert ib.pending_ids() == [] and row(1)["id"] in ib.handled_ids()
    assert any("busy (cap)" in l and "again in 15s" in l for l in lines)
    assert any("busy (thinking)" in l and "again in 30s" in l for l in lines)
    assert any("-> answered" in l for l in lines)
    assert not any("gave up" in l for l in lines)


def test_it_gives_up_after_twenty_minutes_and_logs_it():
    clock = Clock()
    post = Post(clock, BUSY)
    ib, clock, lines = make(post=post, clock=clock)
    ib.put(row(1, "Astra, hi"), "name")
    drive(ib, clock, 3 * 3600)
    assert post.offsets[:7] == [0, 15, 45, 105, 195, 315, 435]
    assert all(b - a == 120 for a, b in zip(post.offsets[5:], post.offsets[6:]))
    assert max(post.offsets) <= 20 * 60 and len(post.offsets) == 13
    assert ib.pending_ids() == []
    give_ups = [l for l in lines if "gave up" in l]
    assert len(give_ups) == 1
    assert "no try left inside 20 min" in give_ups[0] and "stays in her mirror" in give_ups[0]
    # given up is not forgotten: it is not accepted a second time
    assert ib.put(row(1, "Astra, hi"), "name") == "dup"


def test_it_is_let_go_when_the_next_try_would_fall_past_the_twenty_minutes():
    """The 13th try (at 1155 s) is busy and the next would be at 1275 s: the
    row is given up THERE, and the log says so inside the 20 minutes. It used
    to be let go only when the 14th try came due, at 21 minutes."""
    clock = Clock()
    post = Post(clock, BUSY)
    ib, clock, lines = make(post=post, clock=clock)
    ib.put(row(1, "Astra, hi"), "name")
    drive(ib, clock, 1160)
    assert post.offsets[-1] == 1155 and len(post.offsets) == 13
    assert ib.pending_ids() == []
    assert any("gave up" in l and "no try left inside 20 min" in l for l in lines)
    assert not any("again in" in l and "(try 13)" in l for l in lines), "no 'again in' for a try that will not come"


def test_a_transport_error_is_tried_again_and_then_succeeds():
    clock = Clock()
    post = Post(clock, urllib.error.URLError("connection refused"), DONE)
    ib, clock, lines = make(post=post, clock=clock)
    ib.put(row(1, "Astra, hi"), "name")
    drive(ib, clock, 300)
    assert post.offsets == [0, 10]
    assert row(1)["id"] in ib.handled_ids() and ib.pending_ids() == []
    assert any("could not reach her app" in l and "URLError" in l for l in lines)


def test_transport_errors_that_do_not_end_stop_after_four_retries():
    clock = Clock()
    post = Post(clock, OSError("down"))
    ib, clock, lines = make(post=post, clock=clock)
    ib.put(row(1, "Astra, hi"), "name")
    drive(ib, clock, 3600)
    assert post.offsets == [0, 10, 40, 100, 220]
    assert any("gave up" in l and "5 transport errors" in l for l in lines)


def test_a_refusal_from_her_app_is_not_retried():
    clock = Clock()
    post = Post(clock, _HttpError(403))
    ib, clock, lines = make(post=post, clock=clock)
    ib.put(row(1, "Astra, hi"), "name")
    drive(ib, clock, 3600)
    assert post.offsets == [0]
    assert any("gave up" in l and "HTTP 403" in l for l in lines)


def test_a_row_her_own_visit_already_answered_is_dropped_before_any_attempt():
    clock = Clock()
    post = Post(clock, DONE)
    r = row(1, "Astra, hi")
    ib, clock, lines = make(post=post, clock=clock, answered=lambda: {r["id"]})
    assert ib.put(r, "name") == "queued"
    drive(ib, clock, 600)
    assert post.calls == []
    assert r["id"] in ib.handled_ids() and ib.pending_ids() == []
    assert any("already answered" in l for l in lines)


def test_a_row_answered_while_it_waited_is_dropped_at_the_next_try():
    clock = Clock()
    post = Post(clock, BUSY)
    answered = set()
    r = row(1, "Astra, hi")
    ib, clock, lines = make(post=post, clock=clock, answered=lambda: set(answered))
    ib.put(r, "name")
    drive(ib, clock, 20)               # one try, busy, next at +15 ... +15
    assert post.offsets == [0, 15]
    answered.add(r["id"])              # her visit replied
    drive(ib, clock, 600)
    assert post.offsets == [0, 15], "no third try once she had answered"
    assert any("already answered" in l for l in lines)


def test_a_row_is_put_to_her_at_most_once():
    clock = Clock()
    post = Post(clock, DONE)
    ib, clock, lines = make(post=post, clock=clock)
    r = row(1, "Astra, hi")
    assert ib.put(r, "name") == "queued"
    assert ib.put(r, "name") == "dup"            # while it waits
    drive(ib, clock, 60)
    assert ib.put(r, "name") == "dup"            # after it was delivered
    assert ib.consider(r) == "dup"
    assert ib.catch_up([r]) == []                # and the catch-up leaves it alone
    drive(ib, clock, 60)
    assert len(post.calls) == 1


def test_she_had_no_answer_of_her_own_is_delivered_once_and_left_to_her_next_look():
    clock = Clock()
    post = Post(clock, {"answered": False, "queued": False})
    ib, clock, lines = make(post=post, clock=clock)
    ib.put(row(1, "Astra, hi"), "name")
    drive(ib, clock, 30)
    assert post.offsets == [0] and any("no answer of hers" in l for l in lines)
    assert ib.nudger.pending, "the row is still unread in her mirror: the nudge hears of it"


def test_a_non_json_answer_counts_as_a_transport_error():
    clock = Clock()
    post = Post(clock, "<html>nope</html>", DONE)
    ib, clock, lines = make(post=post, clock=clock)
    ib.put(row(1, "Astra, hi"), "name")
    drive(ib, clock, 60)
    assert post.offsets == [0, 10]


def test_one_worker_serves_every_row_in_the_order_they_came_due():
    clock = Clock()
    post = Post(clock, DONE)
    ib, clock, lines = make(post=post, clock=clock)
    for i in range(1, 4):
        ib.put(row(i, "Astra, hi", author=f"P{i}", author_id=str(100 + i)), "name")
        clock.t += 1
    drive(ib, clock, 60)
    assert [rid[-5:] for _, rid in post.calls] == ["00001", "00002", "00003"]


def test_the_queue_is_bounded_and_what_does_not_fit_is_left_to_the_nudge():
    clock = Clock()
    ib, clock, lines = make(post=Post(clock, BUSY), clock=clock, max_pending=2)
    got = [ib.put(row(i, "Astra, hi", author=f"P{i}", author_id=str(100 + i)), "name") for i in range(1, 4)]
    assert got == ["queued", "queued", "full"]
    assert any("queue full" in l for l in lines)
    assert ib.nudger.pending


def test_the_worker_loop_runs_to_a_stop_with_nothing_but_a_fake_sleep():
    clock = Clock()
    post = Post(clock, BUSY, DONE)
    ib, clock, lines = make(post=post, clock=clock)
    ib.put(row(1, "Astra, hi"), "name")
    real_sleep = clock.sleep

    def sleep(s):
        real_sleep(s)
        if clock.t - T0 > 100:
            ib.stop()
    ib._sleep = sleep
    ib.run()
    assert len(post.offsets) == 2 and post.offsets[0] == 0 and 15 <= post.offsets[1] < 16
    assert not ib.pending_ids() and ib.handled_ids() == {row(1)["id"]}


# ============================================================= flood guard
def test_the_flood_guard_allows_six_in_ten_minutes_per_author():
    g = bridge.FloodGuard()
    assert [g.allow("liam", T0 + i) for i in range(8)] == [True] * 6 + [False] * 2
    assert g.allow("sam", T0 + 9) is True                      # someone else is not counted
    assert g.allow("liam", T0 + 599) is False
    assert g.allow("liam", T0 + 601) is True                   # the first one has aged out
    # a refused row is not counted: the window frees up when the SIX have aged out
    g2 = bridge.FloodGuard(limit=2, window_s=100)
    assert [g2.allow("a", t) for t in (0, 10, 20, 30)] == [True, True, False, False]
    assert g2.allow("a", 101) is True and g2.allow("a", 111) is True and g2.allow("a", 112) is False


def test_a_flood_of_name_calls_puts_six_to_her_and_leaves_the_rest_in_the_mirror():
    clock = Clock()
    post = Post(clock, DONE)
    ib, clock, lines = make(post=post, clock=clock)
    got = [ib.consider(row(i, "Astra, look at this")) for i in range(1, 9)]
    assert got == ["queued"] * 6 + ["flood"] * 2
    drive(ib, clock, 30)
    assert len(post.calls) == 6
    assert sum("this one is skipped" in l for l in lines) == 2
    # another author is unaffected, and the skipped ones are left to the nudge
    assert ib.consider(row(20, "Astra, hi", author="Sam")) == "queued"
    assert ib.nudger.pending


# ==================================================================== nudge
def _unaddressed(i, author="Liam", **kw):
    return row(i, "what a lovely painting", author=author, **kw)


def test_the_nudge_asks_once_after_the_debounce_and_not_before():
    clock = Clock()
    asked = []
    ib, clock, lines = make(ask=lambda: asked.append(clock.t - T0) or {"what": "nothing new"}, clock=clock)
    assert ib.consider(_unaddressed(1)) == "unaddressed"
    clock.t += 59
    ib.step()
    assert asked == []
    clock.t += 1
    ib.step()
    assert asked == [60.0]
    drive(ib, clock, 3600)
    assert asked == [60.0], "once, not again with nothing new"
    assert any("asked her whether she wants to look: nothing new" in l for l in lines)


def test_each_new_row_moves_the_debounce_to_sixty_seconds_after_the_latest():
    clock = Clock()
    asked = []
    ib, clock, lines = make(ask=lambda: asked.append(clock.t - T0) or {"what": "visited"}, clock=clock)
    ib.consider(_unaddressed(1))
    clock.t += 50
    ib.consider(_unaddressed(2))
    drive(ib, clock, 3600)
    assert asked == [110.0]


def test_the_debounce_is_counted_in_each_channel():
    n = bridge.Nudger()
    n.note("general", 0.0)
    n.note("art", 50.0)
    assert n.due_at() == 60.0                    # general has been quiet for 60 s
    n.note("general", 55.0)
    assert n.due_at() == 110.0                   # art's 50 + 60; general's latest is 55
    assert n.due(109.9) is False and n.due(110.0) is True


def test_after_an_ask_there_is_a_minimum_gap_before_the_next():
    clock = Clock()
    asked = []
    ib, clock, lines = make(ask=lambda: asked.append(clock.t - T0) or {"what": "no"}, clock=clock)
    ib.consider(_unaddressed(1))
    drive(ib, clock, 61)
    assert asked == [60.0]
    clock.t = T0 + 100
    ib.consider(_unaddressed(2))
    drive(ib, clock, 3000)
    # the gap is ten minutes from the end of the last ask, and the row waited for it
    assert asked == [60.0, 660.0]
    ib.consider(_unaddressed(3))
    drive(ib, clock, 3000)
    assert asked == [60.0, 660.0, 1260.0]


def test_the_nudge_can_be_turned_off_and_then_never_asks():
    s = bridge.Settings.from_env({"ASTRA_DISCORD_NUDGE": "0"})
    assert s.nudge is False
    clock = Clock()
    asked = []
    ib, clock, lines = make(ask=lambda: asked.append(1) or {"what": "visited"}, settings=s, clock=clock)
    assert ib.consider(_unaddressed(1)) == "unaddressed"
    drive(ib, clock, 7200)
    assert asked == [] and ib.nudger.pending == {} and ib.nudger.due_at() is None


def test_the_nudge_is_off_unless_it_is_switched_on_with_a_one():
    """It is a think turn into her dialogue every few minutes: Jasper's choice,
    not something a restart brings with it (inside the observation window of
    ASTRA_SOLO_FACTS nothing behaviour-relevant goes live unlabelled)."""
    assert bridge.Settings().nudge is False                 # the class default, so leaving it out is off
    assert bridge.Settings.from_env({}).nudge is False
    for on in ("1", "true", "YES", " on "):
        assert bridge.Settings.from_env({"ASTRA_DISCORD_NUDGE": on}).nudge is True, on
    for off in ("", "0", "off", "FALSE", "no", " 0 ", "2", "maybe"):
        assert bridge.Settings.from_env({"ASTRA_DISCORD_NUDGE": off}).nudge is False, off
    # an Inbound built with no settings at all never asks, whatever is said near it
    clock = Clock()
    asked = []
    lines = []
    ib = bridge.Inbound(post=Post(clock, DONE), ask=lambda: asked.append(1) or {"what": "visited"},
                        answered=lambda: set(), mine=lambda: set(), clock=clock, sleep=clock.sleep,
                        log=lines.append, post_cap=lambda: False)
    ib.identify(_User(ME, "Astra"))
    assert ib.consider(_unaddressed(1)) == "unaddressed"
    drive(ib, clock, 7200)
    assert asked == [] and ib.nudger.pending == {}


def test_the_environment_switches_are_read_with_their_defaults():
    d = bridge.Settings.from_env({})
    assert (d.nudge, d.nudge_s, d.nudge_gap_s, d.nudge_retry_s) == (False, 60.0, 600.0, 1200.0)
    s = bridge.Settings.from_env({"ASTRA_DISCORD_NUDGE": "1", "ASTRA_DISCORD_NUDGE_S": "5",
                                  "ASTRA_DISCORD_NUDGE_GAP_MIN": "2.5"})
    assert (s.nudge, s.nudge_s, s.nudge_gap_s) == (True, 5.0, 150.0)
    for bad in ("off", "FALSE", "no", " 0 "):
        assert bridge.Settings.from_env({"ASTRA_DISCORD_NUDGE": bad}).nudge is False
    junk = bridge.Settings.from_env({"ASTRA_DISCORD_NUDGE_S": "soon", "ASTRA_DISCORD_NUDGE_GAP_MIN": "-3"})
    assert (junk.nudge_s, junk.nudge_gap_s) == (60.0, 600.0)
    assert bridge.Settings.from_env({"ASTRA_DISCORD_NUDGE_S": ""}).nudge_s == 60.0


def test_a_zero_in_the_environment_cannot_make_the_nudge_ask_on_every_message():
    z = bridge.Settings.from_env({"ASTRA_DISCORD_NUDGE": "1", "ASTRA_DISCORD_NUDGE_S": "0",
                                  "ASTRA_DISCORD_NUDGE_GAP_MIN": "0"})
    assert (z.nudge_s, z.nudge_gap_s) == (5.0, 60.0)
    t = bridge.Settings.from_env({"ASTRA_DISCORD_NUDGE_S": "1", "ASTRA_DISCORD_NUDGE_GAP_MIN": "0.2"})
    assert (t.nudge_s, t.nudge_gap_s) == (5.0, 60.0)
    assert bridge.Settings.from_env({"ASTRA_DISCORD_NUDGE_S": "7", "ASTRA_DISCORD_NUDGE_GAP_MIN": "3"}).nudge_gap_s == 180.0


def test_a_custom_debounce_and_gap_are_used():
    clock = Clock()
    asked = []
    s = bridge.Settings.from_env({"ASTRA_DISCORD_NUDGE": "1", "ASTRA_DISCORD_NUDGE_S": "5",
                                  "ASTRA_DISCORD_NUDGE_GAP_MIN": "1"})
    ib, clock, lines = make(ask=lambda: asked.append(clock.t - T0) or {"what": "no"}, settings=s, clock=clock)
    ib.consider(_unaddressed(1))
    drive(ib, clock, 6)
    ib.consider(_unaddressed(2))
    drive(ib, clock, 200)
    assert asked == [5.0, 65.0]


def test_bots_her_own_rows_and_rows_spoken_to_her_never_nudge():
    clock = Clock()
    asked = []
    ib, clock, lines = make(ask=lambda: asked.append(1) or {"what": "visited"},
                            post=Post(clock, DONE), clock=clock)
    assert ib.consider(_unaddressed(1, is_bot=True)) == "bot"
    assert ib.consider(_unaddressed(2, author_id=str(ME))) == "self"
    assert ib.consider(row(3, "Astra, hi")) == "queued"
    assert ib.consider(row(4, "<@999> hi", mentions_me=True, author="Sam")) == "queued"
    assert ib.nudger.pending == {}
    drive(ib, clock, 7200)
    assert asked == []


def test_a_bot_row_is_never_put_to_her_even_with_her_name_and_a_mention():
    clock = Clock()
    post = Post(clock, DONE)
    ib, clock, lines = make(post=post, clock=clock)
    for i, kw in enumerate(({"mentions_me": True}, {"is_dm": True}, {}), start=1):
        assert ib.consider(row(i, "Astra, answer me", is_bot=True, **kw)) == "bot"
    drive(ib, clock, 600)
    assert post.calls == [] and ib.known_ids() == set()


def test_the_nudge_waits_while_something_addressed_is_waiting_for_her():
    clock = Clock()
    post = Post(clock, BUSY, BUSY, DONE)
    asked = []
    # a short debounce, so the nudge is due (at 10 s) while the mention is still waiting (till 45 s)
    s = bridge.Settings.from_env({"ASTRA_DISCORD_NUDGE": "1", "ASTRA_DISCORD_NUDGE_S": "10"})
    ib, clock, lines = make(post=post, ask=lambda: asked.append(clock.t - T0) or {"what": "visited"},
                            settings=s, clock=clock)
    ib.consider(row(1, "Astra, hi"))
    ib.consider(_unaddressed(2, author="Sam"))
    drive(ib, clock, 3600)
    assert post.offsets == [0, 15, 45]
    # only after the mention was dealt with, and then five quiet minutes after the turn she was given
    assert asked == [45.0 + 300.0]


def test_an_ask_when_she_was_not_free_is_repeated_for_twenty_minutes_then_the_gap_begins():
    """The app refuses 'in conversation' for 5 minutes after Jasper types and
    'still waking' for 10 after every start; three tries two minutes apart
    (6 minutes) dropped a row that came just after a restart."""
    clock = Clock()
    asked = []
    ib, clock, lines = make(ask=lambda: asked.append(clock.t - T0) or {"what": "in conversation"}, clock=clock)
    ib.consider(_unaddressed(1))
    drive(ib, clock, 3000)
    # the first not-free answer at 60 s; asked again every 120 s while less than 1200 s have passed
    # since it; the ask at 1260 s is the one that ends the series
    assert asked == [60.0 + 120.0 * k for k in range(11)] and asked[-1] == 1260.0
    assert sum("again in 120s" in l for l in lines) == 10
    ib.consider(_unaddressed(2))
    drive(ib, clock, 3000)
    assert asked[11] == 1260.0 + 600.0, "the gap runs from the end of the series"


def test_a_row_that_came_just_after_a_restart_is_asked_about_once_she_has_woken():
    """'still waking' is the app's 10-minute clock after every start (its
    settle_min). The nudge used to give up after three tries, at 7 minutes."""
    clock = Clock()
    asked = []

    def ask():
        asked.append(clock.t - T0)
        return {"what": "still waking" if clock.t - T0 < 600.0 else "visited"}
    ib, clock, lines = make(ask=ask, clock=clock)
    clock.t = T0 + 30                       # the app started 30 s ago; someone writes now
    ib.consider(_unaddressed(1, ts=T0 + 30))
    drive(ib, clock, 3000)
    assert asked[:5] == [90.0, 210.0, 330.0, 450.0, 570.0]
    assert asked[5] == 690.0 and len(asked) == 6, "asked once more as soon as she was awake, then it was done"
    assert any("visited" in l for l in lines)
    assert ib.nudger.pending == {}


def test_with_no_retry_time_an_ask_that_found_her_not_free_is_one_ask_then_the_gap():
    s = bridge.Settings.from_env({"ASTRA_DISCORD_NUDGE": "1", "ASTRA_DISCORD_NUDGE_RETRY_MIN": "0"})
    assert s.nudge_retry_s == 0 and bridge.Settings.from_env({}).nudge_retry_s == 1200.0
    assert bridge.Settings.from_env({"ASTRA_DISCORD_NUDGE_RETRY_MIN": "7"}).nudge_retry_s == 420.0
    clock = Clock()
    asked = []
    ib, clock, lines = make(ask=lambda: asked.append(clock.t - T0) or {"what": "busy"}, settings=s, clock=clock)
    ib.consider(_unaddressed(1))
    drive(ib, clock, 3000)
    assert asked == [60.0] and not any("again in" in l for l in lines)


def test_an_ask_that_cannot_reach_her_app_is_tried_again_and_a_refusal_is_not():
    clock = Clock()
    seq = [urllib.error.URLError("refused"), {"what": "visited"}]
    asked = []

    def ask():
        asked.append(clock.t - T0)
        out = seq.pop(0)
        if isinstance(out, BaseException):
            raise out
        return out
    ib, clock, lines = make(ask=ask, clock=clock)
    ib.consider(_unaddressed(1))
    drive(ib, clock, 3000)
    assert asked == [60.0, 180.0]
    assert any("unreachable" in l for l in lines)
    asked.clear()
    clock2 = Clock()
    ib2, clock2, lines2 = make(ask=lambda: (_ for _ in ()).throw(_HttpError(403)), clock=clock2)
    ib2.consider(_unaddressed(1))
    drive(ib2, clock2, 3000)
    assert any("refused, HTTP 403" in l for l in lines2)
    assert sum("asked her whether" in l for l in lines2) == 1


def test_a_row_that_comes_while_the_ask_is_running_is_not_forgotten():
    clock = Clock()
    ib, clock, lines = make(clock=clock)
    seen = []

    def ask():
        seen.append(1)
        clock.t += 100                       # a visit takes a while ...
        ib.consider(_unaddressed(2, channel_id="888"))    # ... and someone writes during it
        return {"what": "visited"}
    ib._ask = ask
    ib.consider(_unaddressed(1))
    drive(ib, clock, 60)
    assert seen == [1] and list(ib.nudger.pending) == ["888"]


def test_an_ask_that_returns_something_odd_does_not_stop_the_worker():
    clock = Clock()
    ib, clock, lines = make(ask=lambda: None, clock=clock)
    ib.consider(_unaddressed(1))
    drive(ib, clock, 120)
    assert any("asked her whether she wants to look: ?" in l for l in lines)


# ================================================================ catch-up
NOW = MORGAN["ts"] + 17 * 60            # 14:52, when the bridge would have restarted


def _real_inbox():
    for p in (os.path.join(ds.ROOT, "astra_workspace", "discord", "inbox.jsonl"),
              r"C:\Astra\ASTRA-main\astra_workspace\discord\inbox.jsonl"):
        if os.path.isfile(p):
            with open(p, encoding="utf-8-sig") as fh:
                return [json.loads(ln) for ln in fh if ln.strip()]
    return []


def test_catch_up_selects_morgans_row_from_the_live_mirror_and_not_an_answered_one():
    rows = [r for r in _real_inbox() if float(r.get("ts") or 0.0) <= NOW]
    if not any(r.get("id") == MORGAN_ID for r in rows):
        pytest.skip("her live mirror is not on this machine")
    live = next(r for r in rows if r["id"] == MORGAN_ID)
    assert live["text"] == MORGAN["text"] and live["mentions_me"] is False
    # What she had answered by then: every one of Jaspie's mentions (her outbox said so).
    answered = {r["id"] for r in rows if r.get("author") == "Jaspie" and r.get("mentions_me")}
    assert JASPIE_ANSWERED_ID in answered
    got = bridge.catchup_rows(rows, answered, NOW)
    assert [r["id"] for r in got] == [MORGAN_ID]
    # it is the answered filter that leaves Jaspie's rows out: without it they are spoken to her
    everything = bridge.catchup_rows(rows, set(), NOW, limit=None)
    assert {MORGAN_ID, JASPIE_ANSWERED_ID} <= {r["id"] for r in everything}
    # a row that is old is not chased (September): only the 14:33-14:39 stretch is in the window
    assert all(NOW - float(r["ts"]) <= bridge.CATCHUP_WINDOW_S for r in everything)
    assert len(bridge.catchup_rows(rows, set(), NOW)) == bridge.CATCHUP_MAX < len(everything)


def test_catch_up_on_the_embedded_copy_of_morgans_row():
    ib, clock, lines = make(clock=Clock(NOW))
    jaspie = row(1, "I'll need to debug why <@999> didn't respond", author="Jaspie",
                 mentions_me=True, ts=NOW - 600, id=JASPIE_ANSWERED_ID)
    got = ib.catch_up([jaspie, MORGAN])
    assert got == ["queued", "queued"]
    ib2, clock2, _ = make(clock=Clock(NOW), answered=lambda: {JASPIE_ANSWERED_ID})
    assert ib2.catch_up([jaspie, MORGAN]) == ["queued"]
    assert ib2.pending_ids() == [MORGAN_ID]
    drive(ib2, clock2, 60)
    assert ib2.handled_ids() == {MORGAN_ID}


def test_catch_up_window_hers_bots_known_and_the_cap():
    now = T0 + 10 * 3600

    def mk(i, age, **kw):
        base = dict(text="Astra, hello", ts=now - age, author=f"P{i}", author_id=str(100 + i))
        base.update(kw)
        return row(i, base.pop("text"), **base)
    rows = [mk(1, 3 * 3600 + 1),                       # a second too old
            mk(2, 3 * 3600),                           # just inside
            mk(3, 60, is_bot=True),                    # a bot
            mk(4, 60, author_id=str(ME)),              # hers
            mk(5, 60, text="no name here"),            # not spoken to her
            mk(6, 120), mk(7, 90),
            mk(8, 100, id="known-one")]
    got = bridge.catchup_rows(rows, set(), now, me_id=str(ME), known={"known-one"})
    assert [r["author"] for r in got] == ["P2", "P6", "P7"]            # oldest first
    seven = [mk(i, 1000 - i) for i in range(10, 17)]            # i = 10 is the oldest
    got5 = bridge.catchup_rows(seven, set(), now)
    # the NEWEST five, still in the order they were written
    assert len(got5) == 5 and [r["id"] for r in got5] == [r["id"] for r in seven[-5:]]
    assert len(bridge.catchup_rows(seven, set(), now, limit=None)) == 7
    assert bridge.catchup_rows(seven, set(), now, limit=0) == []


def test_catch_up_puts_the_newest_five_oldest_first_and_leaves_the_rest_to_her_next_look():
    """After a long outage the person still waiting is the one who wrote last:
    the five newest are answered (in the order they wrote), the two older ones
    stay in the mirror."""
    clock = Clock(T0 + 5 * 3600)
    post = Post(clock, DONE)
    ib, clock, lines = make(post=post, clock=clock)
    rows = [row(i, "Astra, hello", ts=clock.t - 100 + i, author=f"P{i}", author_id=str(100 + i))
            for i in range(1, 8)]
    got = ib.catch_up(rows)
    assert got == ["queued"] * 5
    assert any("7 unanswered" in l and "2 older than the newest 5" in l for l in lines)
    drive(ib, clock, 30)
    assert [rid[-5:] for _, rid in post.calls] == ["00003", "00004", "00005", "00006", "00007"]
    assert ib.nudger.pending, "the two it did not take are left to her next look"
    # the same rows again: the five are not handled twice, only the two left over come up
    assert ib.catch_up(rows) == ["queued", "queued"]
    drive(ib, clock, 30)
    assert len(post.calls) == 7 and len({rid for _, rid in post.calls}) == 7


def test_catch_up_never_re_enqueues_what_was_handled_in_this_process():
    clock = Clock(NOW)
    post = Post(clock, DONE)
    ib, clock, lines = make(post=post, clock=clock)
    assert ib.consider(MORGAN) == "queued"
    drive(ib, clock, 60)
    assert ib.catch_up([MORGAN]) == []
    drive(ib, clock, 60)
    assert len(post.calls) == 1


def test_catch_up_uses_the_ids_of_what_she_sent_to_find_replies_to_her():
    clock = Clock(NOW)
    reply = row(1, "thanks!", reply_to="7777", ts=NOW - 100)
    ib, clock, lines = make(clock=clock, mine=lambda: {"7777"})
    assert ib.catch_up([reply]) == ["queued"]
    assert "reply_to_me" in " ".join(lines)


# ====================================================== the gateway wiring
def test_handle_message_mirrors_everything_and_routes_by_who_was_spoken_to():
    import asyncio
    clock = Clock()
    post = Post(clock, DONE)
    ib, clock, lines = make(post=post, clock=clock)
    ch = _Channel(777, "general")
    me = _User(ME, "Astra")
    liam, sam, bot = _User(42, "Liam"), _User(43, "Sam"), _User(50, "Helper", bot=True)

    async def go():
        out = []
        for m in (_Message(1, liam, ch, "Hey Astra, how are you?"),
                  _Message(2, sam, ch, "lovely day"),
                  _Message(3, bot, ch, "Astra, a bot speaking"),
                  _Message(4, me, ch, "my own words"),
                  _Message(5, liam, _Channel(1, "secret"), "Astra, elsewhere"),
                  _Message(6, sam, ch, "hi", mentions=[me])):
            out.append(await bridge.handle_message(m, me, ["general"], ib))
        return out
    assert asyncio.run(go()) == ["queued", "unaddressed", "bot", None, None, "queued"]
    got = ds.inbox()
    assert [r["id"] for r in got] == ["1", "2", "3", "6"]          # mirrored: all but hers and the unwatched
    assert [r["is_bot"] for r in got] == [False, False, True, False]
    drive(ib, clock, 60)
    assert [rid for _, rid in post.calls] == ["1", "6"]


def _fake_discord(script, results):
    """A stand-in for the discord library: enough of Client for main()."""
    mod = types.ModuleType("discord")

    class Intents:
        message_content = False

        @classmethod
        def default(cls):
            return cls()

    class Client:
        def __init__(self, intents=None):
            self.handlers = {}
            self.user = _User(ME, "Astra")
            self.guilds = [types.SimpleNamespace(name="Jaspie's server", text_channels=[script["channel"]])]

        def event(self, fn):
            self.handlers[fn.__name__] = fn
            return fn

        def run(self, token, log_handler=None):
            import asyncio

            async def go():
                await self.handlers["on_ready"]()
                for m in script["messages"]:
                    await self.handlers["on_message"](m)
                end = time.time() + 5
                while time.time() < end and not script["done"]():
                    await asyncio.sleep(0.02)
            asyncio.run(go())
            results.append("ran")
    mod.Intents, mod.Client = Intents, Client
    return mod


def test_main_wires_the_catch_up_the_messages_the_worker_and_the_log_file(monkeypatch, tmp_path):
    assert os.path.abspath(ds.DIR) != os.path.join(ds.ROOT, "astra_workspace", "discord"), \
        "the mirror is not isolated: this test would write to her real one"
    logfile = tmp_path / "discord_bridge.log"
    monkeypatch.setenv("ASTRA_DISCORD_LOG", str(logfile))
    monkeypatch.setenv("ASTRA_DISCORD_TOKEN", "a-stand-in-not-a-token")
    monkeypatch.setattr(bridge, "_channels", lambda: ["general"])
    monkeypatch.setattr(bridge, "_beat_forever", lambda every_s=2.0: None)
    ch = _Channel(777, "general")
    # in the mirror at start: Morgan's row, unanswered
    morgan = dict(MORGAN, ts=time.time() - 17 * 60, channel_id="777")
    ds.append_inbox(morgan)
    posted, asked = [], []
    built = []

    def build(settings):
        ib = bridge.Inbound(bridge.Settings(nudge=True, nudge_s=0.05, nudge_gap_s=0.2),
                            post=lambda r: posted.append(r["id"]) or dict(DONE),
                            ask=lambda: asked.append(1) or {"what": "nothing new"},
                            sleep=lambda s: time.sleep(min(s, 0.01)))
        ib.nudger.idle_s = 0.0               # real time here: no five quiet minutes after a turn
        built.append(ib)
        return ib
    monkeypatch.setattr(bridge, "_build_inbound", build)
    liam, sam, bot = _User(42, "Liam"), _User(43, "Sam"), _User(50, "Helper", bot=True)
    script = {"channel": ch,
              "messages": [_Message(101, bot, ch, "Astra, a bot speaking"),
                           _Message(102, sam, ch, "what a lovely painting"),
                           _Message(103, liam, ch, "Astra, what do you dream of?")],
              "done": lambda: len(posted) >= 2 and len(asked) >= 1}
    results = []
    monkeypatch.setitem(sys.modules, "discord", _fake_discord(script, results))
    assert bridge.main() == 0 and results == ["ran"]
    assert sorted(posted) == sorted([MORGAN_ID, "103"]), "Morgan's old row by catch-up, Liam's live; not the bot's"
    assert len(asked) == 1
    assert [r["id"] for r in ds.inbox() if r["id"] in ("101", "102", "103")] == ["101", "102", "103"]
    assert next(r for r in ds.inbox() if r["id"] == "101")["is_bot"] is True
    for t in threading.enumerate():
        if t.name == "bridge-inbound":
            t.join(2)
    assert not [t for t in threading.enumerate() if t.name == "bridge-inbound"], "the worker stopped with the bridge"
    text = logfile.read_text(encoding="ascii")
    assert "[DISCORD] bridge starting" in text and "catch-up: 1 unanswered" in text
    assert "addressed to her (catch-up, name)" in text and "addressed to her (name): Liam in #general" in text
    assert "asked her whether she wants to look: nothing new" in text
    assert "a-stand-in-not-a-token" not in text


# ================================================================ the log
def test_every_line_is_appended_to_the_log_file_as_plain_ascii(tmp_path, capsys):
    p = tmp_path / "logs" / "discord_bridge.log"
    assert bridge.open_log(str(p)) == str(p)
    bridge._log("first \u00e9\u2603 line\nwith a break")
    bridge._log("second")
    out = capsys.readouterr().out
    assert "[DISCORD] first" in out and "[DISCORD] second" in out        # stdout still gets them
    raw = p.read_bytes()
    assert all(b < 128 for b in raw)
    lines = raw.decode("ascii").splitlines()
    assert len(lines) == 2
    assert lines[0].endswith("[DISCORD] first ?? line with a break") and lines[1].endswith("[DISCORD] second")
    assert lines[0].startswith("[20") and lines[0][5] == "-" and lines[0][11] == " "


def test_the_log_is_off_until_it_is_opened_and_never_raises(tmp_path, monkeypatch):
    bridge._LOG_PATH = None
    bridge._log("not written anywhere")                       # no file, no error
    bridge.open_log(str(tmp_path))                            # a DIRECTORY: cannot be appended to
    bridge._log("still fine")
    monkeypatch.setenv("ASTRA_DISCORD_LOG", "0")
    assert bridge.open_log() == "" and bridge._LOG_PATH is None
    monkeypatch.delenv("ASTRA_DISCORD_LOG")
    assert bridge.default_log_path().replace("\\", "/").endswith("/logs/discord_bridge.log")
    monkeypatch.setenv("ASTRA_DISCORD_LOG", str(tmp_path / "x.log"))
    assert bridge.default_log_path() == str(tmp_path / "x.log")


def test_a_big_log_is_moved_aside(tmp_path, monkeypatch):
    p = tmp_path / "d.log"
    monkeypatch.setattr(bridge, "_LOG_MAX_BYTES", 50)
    bridge.open_log(str(p))
    bridge._log("x" * 80)
    bridge._log("after")
    assert (tmp_path / "d.log.1").exists()
    assert p.read_text(encoding="ascii").strip().endswith("[DISCORD] after")


def test_check_says_what_will_be_put_to_her_the_nudge_and_the_log_and_never_the_token(monkeypatch, capsys):
    monkeypatch.setenv("ASTRA_DISCORD_TOKEN", "a-stand-in-not-a-token")
    monkeypatch.setenv("ASTRA_DISCORD_NUDGE_S", "30")
    monkeypatch.setenv("ASTRA_DISCORD_LOG", "0")
    monkeypatch.delenv("ASTRA_DISCORD_NUDGE", raising=False)
    monkeypatch.setattr(bridge, "_channels", lambda: ["general"])
    bridge.check()
    out = capsys.readouterr().out
    assert "put to her as a turn: an @mention, a DM, a reply to her, or her name" in out
    assert "nudge: off (ASTRA_DISCORD_NUDGE=1 turns it on)" in out        # the default
    assert "log file: (off)" in out
    assert "a-stand-in-not-a-token" not in out
    monkeypatch.setenv("ASTRA_DISCORD_NUDGE", "1")
    bridge.check()
    assert "nudge: on -- she is asked once, 30s after the last message not meant for her" in capsys.readouterr().out
    monkeypatch.setenv("ASTRA_DISCORD_NUDGE", "0")
    bridge.check()
    assert "nudge: off (ASTRA_DISCORD_NUDGE=1 turns it on)" in capsys.readouterr().out


# ============================================================== the network
def test_the_two_calls_to_her_app_have_the_right_shape_and_are_the_only_network_use(monkeypatch):
    seen = []

    class _R:
        def __init__(self, body):
            self._b = body

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return self._b

    def fake_urlopen(req, timeout=None):
        seen.append((req.full_url, req.get_method(), json.loads(req.data.decode("utf-8")), timeout))
        return _R(json.dumps({"busy": True, "reason": "cap"} if req.full_url.endswith("/inbound")
                             else {"what": "nothing new"}).encode("utf-8"))
    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    out = bridge.post_inbound(row(1, "Astra, hi"), url="http://127.0.0.1:5000/")
    assert out == {"busy": True, "reason": "cap"}
    assert bridge.ask_app(url="http://127.0.0.1:5000") == {"what": "nothing new"}
    (u1, m1, b1, t1), (u2, m2, b2, t2) = seen
    assert u1 == "http://127.0.0.1:5000/api/discord/inbound" and m1 == "POST"
    assert set(b1) == {"id", "channel", "channel_id", "author", "author_id", "text", "is_dm"}
    assert u2 == "http://127.0.0.1:5000/api/discord/ask" and b2 == {} and t2 >= 300


def test_only_the_two_calls_to_her_app_use_the_network():
    src = inspect.getsource(bridge)
    tree = ast.parse(src)
    users = set()
    for fn in ast.walk(tree):
        if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for node in ast.walk(fn):
                if isinstance(node, ast.Attribute) and node.attr in ("urlopen", "create_connection", "socket"):
                    users.add(fn.name)
    assert users == {"post_inbound", "ask_app"}, users
    assert "ASTRA_DISCORD_TOKEN" not in inspect.getsource(bridge.Inbound)
    # the decision functions never touch the token or the library
    for name in ("addressed", "catchup_rows", "retry_delay"):
        s = inspect.getsource(getattr(bridge, name))
        assert "TOKEN" not in s and "import discord" not in s


def test_the_decisions_run_with_the_network_trapped(_clean):
    """The autouse trap raises on any attempt; run a whole story through it."""
    clock = Clock()
    ib, clock, lines = make(post=Post(clock, BUSY, DONE), clock=clock)
    ib.consider(row(1, "Astra, hi"))
    ib.consider(_unaddressed(2, author="Sam"))
    ib.catch_up([MORGAN])
    drive(ib, clock, 3600)
    assert _clean == []


# ======================================================================= review additions
# From the three reviews of the first build (safety, correctness, fit with the app).
# The mutation-survivor tests are named for the mutant each one kills.
def test_an_answer_with_nothing_queued_is_not_an_answer():
    """Her hourly cap is 20 posts. Past it discord_state.reply queues nothing,
    but her app still returns {"answered": true, "queued": false}: the row was
    logged as answered and marked handled while the person got no reply."""
    clock = Clock()
    post = Post(clock, {"answered": True, "queued": False})
    ib, clock, lines = make(post=post, clock=clock)
    r = row(1, "Astra, hi")
    ib.put(r, "name")
    drive(ib, clock, 30)
    assert post.offsets == [0] and ib.pending_ids() == []
    assert r["id"] not in ib.handled_ids(), "not handled: she did not get an answer out"
    assert not any("-> answered" in l for l in lines)
    assert any("she answered but nothing was queued" in l and "stays in her mirror" in l for l in lines)
    assert ib.nudger.pending, "left to her next look, and the nudge hears of it"
    assert ib.put(r, "name") == "dup", "and it is not put to her a second time"
    # an app that does not say whether it queued (an older one) is taken at its word: answered
    clock2 = Clock()
    ib2, clock2, lines2 = make(post=Post(clock2, {"answered": True}), clock=clock2)
    ib2.put(r, "name")
    drive(ib2, clock2, 30)
    assert r["id"] in ib2.handled_ids() and any("-> answered" in l for l in lines2)


def test_while_her_hourly_post_cap_is_spent_a_row_is_held_and_not_put_to_her():
    clock = Clock()
    post = Post(clock, DONE)
    spent = {"v": True}
    ib, clock, lines = make(post=post, clock=clock, post_cap=lambda: spent["v"])
    ib.put(row(1, "Astra, hi"), "name")
    drive(ib, clock, 500)
    assert post.calls == [] and ib.pending_ids() == [row(1)["id"]]
    assert sum("hourly post cap is used" in l for l in lines) == 1, "said once, not every two minutes"
    spent["v"] = False                       # the hour freed up
    drive(ib, clock, 200)
    assert post.offsets == [600.0] and ib.pending_ids() == []
    assert row(1)["id"] in ib.handled_ids()


def test_a_row_answered_by_her_own_visit_while_held_for_the_cap_is_dropped():
    clock = Clock()
    post = Post(clock, DONE)
    answered = set()
    r = row(1, "Astra, hi")
    ib, clock, lines = make(post=post, clock=clock, post_cap=lambda: True, answered=lambda: set(answered))
    ib.put(r, "name")
    drive(ib, clock, 300)
    answered.add(r["id"])
    drive(ib, clock, 300)
    assert post.calls == [] and ib.pending_ids() == [] and r["id"] in ib.handled_ids()


def test_a_row_held_for_the_cap_is_let_go_inside_twenty_minutes_with_no_turn_spent():
    clock = Clock()
    post = Post(clock, DONE)
    asked = []
    ib, clock, lines = make(post=post, clock=clock, post_cap=lambda: True,
                            ask=lambda: asked.append(clock.t - T0) or {"what": "nothing new"})
    ib.put(row(1, "Astra, hi"), "name")
    drive(ib, clock, 3600)
    assert post.calls == [] and ib.pending_ids() == []
    assert any("gave up" in l and "stays in her mirror" in l for l in lines)
    # the looks come at 0, 120 ... 1200 s; at 1200 the next would be past the 20 minutes, so it is let
    # go there, and the nudge (when on) hears of it one debounce later
    assert asked == [1200.0 + 60.0], "the nudge hears of the row once the worker lets go"


def test_the_cap_check_is_discord_states_own_count_and_cap(monkeypatch):
    monkeypatch.setattr(ds, "_cfg", lambda k, d: 3 if k == "max_posts_per_hour" else d)
    assert bridge._post_cap_used() is False
    ds._queue("reply", "1", "a")
    ds._queue("post", "", "b", channel="general", channel_id="777")
    assert bridge._post_cap_used() is False
    ds._queue("reply", "2", "c")
    assert bridge._post_cap_used() is True
    ds._queue("react", "3", "x")                     # a reaction is not a post and is not counted
    # a broken read never stops her being spoken to
    monkeypatch.setattr(ds, "_posts_last_hour", lambda: (_ for _ in ()).throw(OSError("locked")))
    assert bridge._post_cap_used() is False


def test_a_cap_check_that_raises_does_not_stop_a_row_being_put_to_her():
    clock = Clock()
    post = Post(clock, DONE)

    def boom():
        raise RuntimeError("cannot count")
    ib, clock, lines = make(post=post, clock=clock, post_cap=boom)
    ib.put(row(1, "Astra, hi"), "name")
    drive(ib, clock, 60)
    assert post.offsets == [0] and row(1)["id"] in ib.handled_ids()


def test_a_transport_error_near_the_end_of_the_twenty_minutes_is_let_go_not_promised_another_try():
    clock = Clock()
    post = Post(clock, OSError("down"))
    ib, clock, lines = make(post=post, clock=clock)
    ib.put(row(1, "Astra, hi"), "name")
    clock.t += 1195.0                       # held behind a slow call: this attempt is at 1195 s, its next at 1205
    ib.step()
    assert post.offsets == [1195.0] and ib.pending_ids() == []
    assert any("gave up" in l and "no try left inside 20 min" in l for l in lines)
    assert not any("again in" in l for l in lines)


def test_the_default_post_cap_check_is_the_one_an_inbound_uses():
    ib = bridge.Inbound()
    assert ib._cap_used is bridge._post_cap_used


def test_a_server_error_from_her_app_is_tried_once_more_not_four_times():
    """Her app answers 500 for anything that failed, also AFTER she thought the
    turn through: every further try may think it all again."""
    for code in (500, 503):
        clock = Clock()
        post = Post(clock, _HttpError(code))
        ib, clock, lines = make(post=post, clock=clock)
        ib.put(row(1, "Astra, hi"), "name")
        drive(ib, clock, 3600)
        assert post.offsets == [0, 10], code
        assert any("gave up" in l and f"HTTP {code}" in l and "failed 2 times" in l for l in lines)


def test_the_nudge_keeps_five_quiet_minutes_after_a_turn_the_worker_gave_her():
    """Her app cannot see a Discord exchange as a conversation (_in_conversation
    is only stamped by Jasper typing or speaking), so the bridge keeps the quiet."""
    n = bridge.Nudger()
    n.note("g", 0.0)
    assert n.due_at() == 60.0
    n.note_turn(100.0)
    assert n.due_at() == 400.0
    clock = Clock()
    asked = []
    ib, clock, lines = make(post=Post(clock, DONE), ask=lambda: asked.append(clock.t - T0) or {"what": "no"},
                            clock=clock)
    ib.consider(row(1, "Astra, hi"))
    ib.consider(_unaddressed(2, author="Sam"))
    drive(ib, clock, 3600)
    assert asked == [300.0]


def test_a_system_notice_is_not_speech():
    """discord.py puts the thread's NAME in the content of a thread_created
    message: a thread called 'Astra chat' read as someone saying her name."""
    class _Type:                         # stands in for a discord.MessageType member
        def __init__(self, name):
            self.name = name
    ch = _Channel(777, "general")
    for kind in ("thread_created", "pins_add", "new_member", "thread_starter_message",
                 "channel_name_change", "guild_incident_alert_mode_enabled"):
        m = _Message(1, _User(42, "Liam"), ch, "Astra chat")
        m.type = _Type(kind)
        assert bridge.row_from(m, ME, ["general"]) is None, kind
    for kind in ("default", "reply"):
        m = _Message(2, _User(42, "Liam"), ch, "Astra chat")
        m.type = _Type(kind)
        assert bridge.row_from(m, ME, ["general"]) is not None, kind
    m = _Message(3, _User(42, "Liam"), ch, "Astra chat")
    m.type = "thread_created"            # a bare string works too
    assert bridge.row_from(m, ME, ["general"]) is None
    assert bridge.row_from(_Message(4, _User(42, "Liam"), ch, "Astra chat"), ME, ["general"]) is not None


def test_a_failure_in_the_routing_never_loses_the_mirror_write_and_says_error():
    import asyncio
    ib, clock, lines = make()

    def boom(row):
        raise RuntimeError("a bug in the routing")
    ib.consider = boom
    ch = _Channel(777, "general")
    got = asyncio.run(bridge.handle_message(_Message(7, _User(42, "Liam"), ch, "Astra, hi"),
                                            _User(ME, "Astra"), ["general"], ib))
    assert got == "error"
    assert [r["id"] for r in ds.inbox()] == ["7"], "mirrored first: her visit can still read it"


def test_a_system_notice_is_not_mirrored_and_not_put_to_her():
    import asyncio

    class _Type:
        name = "thread_created"
    ib, clock, lines = make()
    ch = _Channel(777, "general")
    m = _Message(1, _User(42, "Liam"), ch, "Astra chat")
    m.type = _Type()
    assert asyncio.run(bridge.handle_message(m, _User(ME, "Astra"), ["general"], ib)) is None
    assert ds.inbox() == [] and ib.known_ids() == set()


def test_a_dash_after_her_name_does_not_glue_the_next_word_to_it():
    for text in ("Astra" + chr(0x2014) + "are you there?", "Astra" + chr(0x2013) + "are you there?", "hey Astra" + chr(0x2014) + "hello",
                 "Astra" + chr(0x2026) + "are you there?"):
        assert bridge.addressed(row(1, text)) == (True, "name"), text
    # a hyphen still joins words: these stay one word each
    assert bridge.addressed(row(2, "astra-main is a folder")) == (False, "")
    # a comma, semicolon or colon typed straight after her name splits it off too
    for text in ("Astra,are you there?", "Astra;hello", "Astra:hello"):
        assert bridge.addressed(row(3, text)) == (True, "name"), text
    # the names asked for are matched whatever case they were given in
    assert bridge.addressed(row(4, "hey astra"), names=("Astra",)) == (True, "name")
    assert bridge.addressed(row(5, "hey astra"), names=("  ASTRA ", "")) == (True, "name")


def test_a_row_that_waited_behind_a_slow_call_is_let_go_at_its_attempt_not_put_to_her_late():
    """The worker is one thread: a 240 s timeout or a 900 s ask holds every
    other row. At its attempt a row older than 20 minutes is let go -- and one
    exactly on the budget is still put to her."""
    clock = Clock()
    post = Post(clock, DONE)
    ib, clock, lines = make(post=post, clock=clock)
    ib.put(row(1, "Astra, hi"), "name")
    ib.put(row(2, "Astra, hi", author="Sam"), "name")
    clock.t += 1200.001
    ib.step()
    ib.step()
    assert post.calls == [] and ib.pending_ids() == []
    assert sum("gave up" in l and "older than 20 min" in l for l in lines) == 2
    clock2 = Clock()
    post2 = Post(clock2, DONE)
    ib2, clock2, lines2 = make(post=post2, clock=clock2)
    ib2.put(row(1, "Astra, hi"), "name")
    clock2.t += 1200.0
    ib2.step()
    assert post2.offsets == [1200.0] and not any("gave up" in l for l in lines2)


def test_main_says_the_nudge_is_off_by_default(monkeypatch, tmp_path):
    monkeypatch.delenv("ASTRA_DISCORD_NUDGE", raising=False)
    logfile = tmp_path / "b.log"
    monkeypatch.setenv("ASTRA_DISCORD_LOG", str(logfile))
    monkeypatch.setenv("ASTRA_DISCORD_TOKEN", "a-stand-in-not-a-token")
    monkeypatch.setattr(bridge, "_channels", lambda: ["general"])
    monkeypatch.setattr(bridge, "_beat_forever", lambda every_s=2.0: None)
    built = []
    monkeypatch.setattr(bridge, "_build_inbound",
                        lambda settings: built.append(settings) or bridge.Inbound(
                            settings, post=lambda r: dict(DONE), ask=lambda: {"what": "no"},
                            sleep=lambda s: time.sleep(0.01), post_cap=lambda: False))
    script = {"channel": _Channel(777, "general"), "messages": [], "done": lambda: True}
    monkeypatch.setitem(sys.modules, "discord", _fake_discord(script, []))
    assert bridge.main() == 0
    assert built and built[0].nudge is False
    assert "bridge starting" in logfile.read_text(encoding="ascii") and "nudge off" in logfile.read_text(encoding="ascii")


def test_the_worker_loop_survives_an_exception_in_a_step_and_logs_it():          # W6
    clock = Clock()
    post = Post(clock, DONE)
    ib, clock, lines = make(post=post, clock=clock)
    ib.put(row(1, "Astra, hi"), "name")
    real_step, calls = ib.step, []

    def step():
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("a bug in a step")
        return real_step()
    ib.step = step
    real_sleep = clock.sleep

    def sleep(s):
        real_sleep(s)
        if clock.t - T0 > 30:
            ib.stop()
    ib._sleep = sleep
    ib.run()
    assert any(l.startswith("worker: RuntimeError") for l in lines)
    assert len(post.calls) == 1, "the row was still put to her after the step that raised"


def test_a_failing_read_of_what_she_answered_does_not_stop_a_row_being_put():      # A4
    clock = Clock()
    post = Post(clock, DONE)

    def boom():
        raise OSError("outbox locked")
    ib, clock, lines = make(post=post, clock=clock, answered=boom)
    ib.put(row(1, "Astra, hi"), "name")
    drive(ib, clock, 60)
    assert post.offsets == [0] and any("could not read what she has answered" in l for l in lines)


def test_a_failing_read_of_her_sent_ids_does_not_stop_a_row_being_judged():        # W12 (error path)
    def boom():
        raise OSError("outbox locked")
    ib, clock, lines = make(mine=boom)
    assert ib.consider(row(1, "Astra, hi")) == "queued"


def test_a_reply_to_something_she_sent_is_put_to_her_live_through_consider():       # W12
    ib, clock, lines = make(mine=lambda: {"7777"})
    assert ib.consider(row(1, "thanks!", reply_to="7777")) == "queued"
    assert any("reply_to_me" in l for l in lines)
    assert ib.consider(row(2, "thanks!", reply_to="8888")) == "unaddressed"


def test_a_server_error_from_her_app_is_tried_again_and_then_succeeds():            # R11
    clock = Clock()
    post = Post(clock, _HttpError(500), DONE)
    ib, clock, lines = make(post=post, clock=clock)
    ib.put(row(1, "Astra, hi"), "name")
    drive(ib, clock, 300)
    assert post.offsets == [0, 10] and row(1)["id"] in ib.handled_ids()


def test_every_not_free_answer_is_asked_again_and_a_free_one_is_not():               # U9 U10 U11
    for what, again in (("busy", True), ("occupied", True), ("in conversation", True),
                        ("still waking", True), ("no", False), ("visited", False),
                        ("nothing new", False), ("could not read her answer: 'x'", False)):
        clock = Clock()
        asked = []
        ib, clock, lines = make(ask=lambda: asked.append(clock.t - T0) or {"what": what}, clock=clock)
        ib.consider(_unaddressed(1))
        drive(ib, clock, 200)
        assert (len(asked) == 2) is again, what


def test_the_series_of_repeated_asks_starts_again_after_the_gap():                   # U12
    clock = Clock()
    asked = []
    ib, clock, lines = make(ask=lambda: asked.append(clock.t - T0) or {"what": "busy"}, clock=clock)
    ib.consider(_unaddressed(1))
    drive(ib, clock, 1300)
    assert asked == [60.0 + 120.0 * k for k in range(11)]
    ib.consider(_unaddressed(2))                  # at 1300; the gap from 1260 runs to 1860
    drive(ib, clock, 3000)
    # a whole new series of the same length: the 20 minutes were counted again from its first answer
    assert asked[11:] == [1860.0 + 120.0 * k for k in range(11)], asked


def test_flood_guard_counts_a_person_by_id_not_by_display_name():                    # F3
    clock = Clock()
    ib, clock, lines = make(post=Post(clock, DONE), clock=clock)
    # two different people with the same display name get six each
    a = [ib.consider(row(i, "Astra, hi", author="Sam", author_id="1")) for i in range(1, 7)]
    b = [ib.consider(row(i, "Astra, hi", author="Sam", author_id="2")) for i in range(11, 17)]
    assert a == ["queued"] * 6 and b == ["queued"] * 6
    # one person who changes display name is still one person
    c = [ib.consider(row(i, "Astra, hi", author=f"Name{i}", author_id="3")) for i in range(21, 29)]
    assert c == ["queued"] * 6 + ["flood"] * 2


def test_a_row_she_was_not_given_after_all_is_left_to_the_nudge():                   # R17
    clock = Clock()
    asked = []
    ib, clock, lines = make(post=Post(clock, BUSY), clock=clock,
                            ask=lambda: asked.append(clock.t - T0) or {"what": "nothing new"})
    ib.put(row(1, "Astra, hi"), "name")
    drive(ib, clock, 2000)
    gave_up = [l for l in lines if "gave up" in l]
    assert gave_up and ib.pending_ids() == []
    # given up (at 1155 s, the 13th try): it waits in her mirror, and the nudge hears of it,
    # one debounce later
    assert asked == [1155.0 + 60.0]


def test_the_worker_thread_does_not_hold_the_process_open():                         # W5
    src = inspect.getsource(bridge.main)
    assert re.search(r"Thread\(target=inbound\.run,\s*daemon=True", src)


def test_the_names_may_be_any_iterable_for_every_row():                              # generator names
    rows = [row(i, "Astra, hi", ts=T0 + i) for i in range(1, 4)]
    got = bridge.catchup_rows(rows, set(), T0 + 100, names=(n for n in ("astra",)))
    assert len(got) == 3


def test_an_unusable_number_in_the_environment_does_not_stop_the_bridge_starting():  # inf
    for bad in ("inf", "1e999", "nan", "-1", "x"):
        s = bridge.Settings.from_env({"ASTRA_DISCORD_NUDGE": "1", "ASTRA_DISCORD_NUDGE_RETRY_MIN": bad,
                                      "ASTRA_DISCORD_NUDGE_S": bad, "ASTRA_DISCORD_NUDGE_GAP_MIN": bad})
        assert (s.nudge_retry_s, s.nudge_s, s.nudge_gap_s) == (1200.0, 60.0, 600.0), bad
