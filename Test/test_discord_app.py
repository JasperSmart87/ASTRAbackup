"""F: how her Discord reaches her.

A mention or a DM arrives as a turn, with the person registered first and
the reply queued under their message. In her free time, when something is
new and she is free, she is asked whether she wants to look; yes means a
visit through her own calls, bounded; no means nothing. Her calls exist
only with the flag on.
"""
from __future__ import annotations

import inspect
import os
import shutil
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

app = pytest.importorskip("app")
ds = pytest.importorskip("discord_state")
people = pytest.importorskip("people")


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.setenv("ASTRA_DISCORD", "1")
    # These happy paths admit unattended work explicitly; separate tests
    # exercise pause/denial and the dashboard's person-initiated request.
    import commissioning
    allowed = commissioning.allowed
    monkeypatch.setattr(commissioning, "allowed", lambda key: True if key == 'bounded_autonomy' else allowed(key))
    monkeypatch.setattr(app, "_dream_paused", False)
    monkeypatch.setattr(app, "_shutting_down", False)
    shutil.rmtree(ds.DIR, ignore_errors=True)
    try:
        os.remove(people.STATE_PATH)
    except OSError:
        pass
    app._discord_inbound_ts[:] = []
    app._discord_last_ask_ts[0] = 0.0
    monkeypatch.setattr(app, "_BOOT_TS", 0.0)
    yield


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(app, "_ensure_astra", lambda: None)
    app.app.config["TESTING"] = True
    return app.app.test_client()


def _msg(i, author="Liam", channel="general", **kw):
    row = {"id": f"2000000000000{i:05d}", "channel": channel, "channel_id": "777",
           "thread": "", "author_id": "42", "author": author, "text": f"hello {i}",
           "ts": 1_700_000_000.0 + i, "reply_to": "", "mentions_me": True, "is_dm": False}
    row.update(kw)
    ds.append_inbox(row)
    return row


class _Brain:
    def __init__(self, reply="Hello Liam, good to see you."):
        self.reply, self.seen = reply, []

    def think(self, text, speaker="", how_known="", speak_early=True):
        self.seen.append((text, speaker, how_known))
        return self.reply, "DIALOGUE"


def test_a_mention_reaches_her_as_a_turn_from_a_registered_person(client, monkeypatch):
    b = _Brain()
    monkeypatch.setattr(app, "brain", b)
    events = []
    monkeypatch.setattr(app, "push_event", lambda k, d: events.append((k, d)))
    row = _msg(1)
    r = client.post("/api/discord/inbound", json={
        "id": row["id"], "channel": "general", "channel_id": "777",
        "author": "Liam", "author_id": "42", "text": "hello Astra", "is_dm": False})
    assert r.status_code == 200, r.data
    out = r.get_json()
    assert out["answered"] is True and out["queued"] is True
    assert b.seen == [("hello Astra", "Liam", "on Discord, #general, typed")]
    e = people._load()["Liam"]
    assert e["kind"] == "discord" and e["platform_ids"]["discord"] == "42"
    q = ds.queued()
    assert len(q) == 1 and q[0]["kind"] == "reply" and q[0]["target"] == row["id"]
    assert q[0]["text"] == "Hello Liam, good to see you."
    assert any(k == "message" and d["text"].startswith("[Discord #general] Liam:") for k, d in events)


def test_the_same_person_with_a_new_display_name_is_the_same_entry(client, monkeypatch):
    monkeypatch.setattr(app, "brain", _Brain())
    monkeypatch.setattr(app, "push_event", lambda k, d: None)
    row = _msg(1)
    client.post("/api/discord/inbound", json={"id": row["id"], "channel": "general",
                                               "author": "Liam", "author_id": "42", "text": "hi"})
    row2 = _msg(2)
    client.post("/api/discord/inbound", json={"id": row2["id"], "channel": "general",
                                               "author": "Liam (away)", "author_id": "42", "text": "hi again"})
    assert list(people._load().keys()) == ["Liam"]


def test_busy_is_answered_as_busy_not_waited_for(client, monkeypatch):
    monkeypatch.setattr(app, "brain", _Brain())
    monkeypatch.setattr(app, "push_event", lambda k, d: None)
    row = _msg(1)
    assert app.cognitive_lock.acquire(blocking=False)
    try:
        r = client.post("/api/discord/inbound", json={"id": row["id"], "channel": "general",
                                                       "author": "Liam", "author_id": "42", "text": "hi"})
    finally:
        app.cognitive_lock.release()
    assert r.status_code == 202 and r.get_json()["busy"] is True
    assert ds.queued() == []


def test_the_inbound_cap_per_minute(client, monkeypatch):
    monkeypatch.setattr(app, "brain", _Brain())
    monkeypatch.setattr(app, "push_event", lambda k, d: None)
    monkeypatch.setattr(app, "_discord_cfg", lambda key, default: 1 if key == "max_inbound_per_min" else default)
    row = _msg(1)
    r1 = client.post("/api/discord/inbound", json={"id": row["id"], "channel": "general",
                                                    "author": "Liam", "author_id": "42", "text": "hi"})
    row2 = _msg(2)
    r2 = client.post("/api/discord/inbound", json={"id": row2["id"], "channel": "general",
                                                    "author": "Liam", "author_id": "42", "text": "hi"})
    assert r1.status_code == 200 and r2.status_code == 202 and r2.get_json()["reason"] == "cap"


def test_a_stand_in_reply_is_not_posted(client, monkeypatch):
    import llm as llm_mod
    monkeypatch.setattr(app, "brain", _Brain(reply=llm_mod.OFFLINE_REPLY))
    monkeypatch.setattr(app, "push_event", lambda k, d: None)
    row = _msg(1)
    r = client.post("/api/discord/inbound", json={"id": row["id"], "channel": "general",
                                                   "author": "Liam", "author_id": "42", "text": "hi"})
    assert r.get_json() == {"answered": False, "queued": False}
    assert ds.queued() == []


def test_with_the_flag_off_the_endpoint_refuses(client, monkeypatch):
    monkeypatch.setenv("ASTRA_DISCORD", "0")
    r = client.post("/api/discord/inbound", json={"id": "1", "text": "hi"})
    assert r.status_code == 403


# ------------------------------------------------------------ free time
def test_in_her_free_time_she_is_asked_and_yes_means_a_visit(monkeypatch):
    _msg(1, mentions_me=False)
    asked, visited = [], []
    monkeypatch.setattr(app, "_ask_her", lambda q, speaker="": (asked.append((q, speaker)) or ("yes", False)))
    monkeypatch.setattr(app, "_discord_visit", lambda new, rows=None: visited.append(new) or {})
    monkeypatch.setattr(app, "push_event", lambda k, d: None)
    monkeypatch.setattr(app, "watch_status", lambda: {"on": False})
    assert app._discord_free_time_step() == "visited"
    q, who = asked[0]
    assert q.startswith("MY DISCORD HAS 1 NEW MESSAGE(S)") and "Do you want to look at your Discord now?" in q
    assert who == "my Discord"
    assert visited and "hello 1" in visited[0]
    # asked recently: not again straight away
    _msg(2, mentions_me=False)
    assert app._discord_free_time_step() == "asked recently"


def test_no_means_nothing_and_nothing_new_means_no_question(monkeypatch):
    asked = []
    monkeypatch.setattr(app, "_ask_her", lambda q, speaker="": (asked.append(q) or ("no", False)))
    monkeypatch.setattr(app, "push_event", lambda k, d: None)
    monkeypatch.setattr(app, "watch_status", lambda: {"on": False})
    assert app._discord_free_time_step() == "nothing new"
    _msg(1, mentions_me=False)
    assert app._discord_free_time_step() == "no"
    assert len(asked) == 1
    assert len(ds.new_messages()) == 1, "declining does not mark anything read"


def test_busy_or_occupied_means_no_question(monkeypatch):
    _msg(1, mentions_me=False)
    monkeypatch.setattr(app, "push_event", lambda k, d: None)
    monkeypatch.setattr(app, "watch_status", lambda: {"on": True})
    assert app._discord_free_time_step() == "occupied"
    monkeypatch.setattr(app, "watch_status", lambda: {"on": False})
    assert app.cognitive_lock.acquire(blocking=False)
    try:
        assert app._discord_free_time_step() == "busy"
    finally:
        app.cognitive_lock.release()


def _tool_that_really_queues(sent=True):
    """A discord_reply that puts a row in the outbox, and a bridge that then
    either sends it or does not. The visit counts what went out, so a fake
    that queues nothing has done nothing."""
    def _fn(id="", text=""):
        said = ds.reply(str(id), str(text))
        for row in ds.queued():          # the bridge, taking what she queued
            ds.mark(str(row["oid"]), "sent" if sent else "failed",
                    "" if sent else "NotFound: 404 Unknown Message",
                    sent_id="9001" if sent else "")
        return said
    return _fn


def test_a_visit_runs_her_calls_and_counts_what_she_did(monkeypatch):
    import calling
    reg = calling.Registry()
    reg.add(calling.Tool("discord_reply", _tool_that_really_queues(sent=True),
                         {"id": "i", "text": "t"}, "reply", retain=True))
    replies = ['CALL: {"fn": "discord_reply", "args": {"id": "00001", "text": "Hello Liam."}}',
               "DONE"]
    asks = []

    class _B:
        _registry = reg

        def _identity_prompt(self):
            return "I am Astra."

        def query_lm(self, prompt, system=None, temp=0.7, history=None, max_tokens=None):
            asks.append(prompt)
            return replies[len(asks) - 1] if len(asks) <= len(replies) else "DONE"

    monkeypatch.setattr(app, "brain", _B())
    monkeypatch.setattr(app, "push_event", lambda k, d: None)
    reg.get("discord_reply").doing = True
    ds.append_inbox(_msg(1))
    out = app._discord_visit("1 new message(s)\n  [08:30 · 00001] #general Liam: hello")
    assert out["replies"] == 1 and out["words"] == "DONE"
    assert out["not_sent"] == 0
    assert "This is my own Discord" in asks[0] and "do nothing" in asks[0]
    assert app._discord_last_visit["replies"] == 1


def test_a_reply_that_did_not_send_is_not_a_reply_she_made(monkeypatch):
    """2026-09-05 15:49: three replies failed at the bridge with 404 Unknown
    Message. The visit had already counted three acts, credited her wanting
    and written spoke(Jaspie) three times. Her record said she answered him.
    She had not."""
    import calling
    import people as _ppl
    reg = calling.Registry()
    reg.add(calling.Tool("discord_reply", _tool_that_really_queues(sent=False),
                         {"id": "i", "text": "t"}, "reply", retain=True))
    replies = ['CALL: {"fn": "discord_reply", "args": {"id": "00001", "text": "Hello Liam."}}',
               "DONE"]
    asks = []

    class _B:
        _registry = reg

        def _identity_prompt(self):
            return "I am Astra."

        def query_lm(self, prompt, system=None, temp=0.7, history=None, max_tokens=None):
            asks.append(prompt)
            return replies[len(asks) - 1] if len(asks) <= len(replies) else "DONE"

    monkeypatch.setattr(app, "brain", _B())
    monkeypatch.setattr(app, "push_event", lambda k, d: None)
    reg.get("discord_reply").doing = True
    ds.append_inbox(_msg(1))
    out = app._discord_visit("1 new message(s)\n  [08:30 · 00001] #general Liam: hello")
    assert out["replies"] == 0, "nothing went out, so nothing was said"
    assert out["queued"] == 1 and out["not_sent"] == 1
    assert "Liam" not in (_ppl._load() or {}), "an exchange that did not happen"
    # and she is told, where she reads
    assert "DID NOT GO OUT" in ds.missed_block(since=1.0)


def test_her_calls_exist_only_with_the_flag():
    brain_mod = pytest.importorskip("brain")
    src = inspect.getsource(brain_mod.Brain._build_registry)
    seg = src[src.index('ASTRA_DISCORD'):]
    for name in ("discord_new", "discord_read", "discord_reply", "discord_post", "discord_react"):
        assert f'_add("{name}"' in seg, name
    assert seg.count("doing=True") >= 3, "reply, post and react change the world"
    assert seg.count("retain=True") >= 2
    from config import CONFIG
    assert "my Discord" in [n for n, _ in CONFIG.web.system_askers]
    assert CONFIG.discord.max_posts_per_hour == 20

# ------------------------------------------------------------ the panel
def test_the_state_endpoint_answers(client, monkeypatch):
    _msg(1)
    r = client.get("/api/discord/state")
    s = r.get_json()
    assert s["on"] is True and s["new"] == 1 and s["seen_total"] == 1
    assert "last_visit" in s and "Liam (new to me) -> me: hello 1" in s["recent"][0]


def test_the_ask_button_asks_now_and_reports_what_happened(client, monkeypatch):
    _msg(1, mentions_me=False)
    asked = []
    monkeypatch.setattr(app, "_ask_her", lambda q, speaker="": (asked.append(q) or ("no", False)))
    monkeypatch.setattr(app, "push_event", lambda k, d: None)
    monkeypatch.setattr(app, "watch_status", lambda: {"on": False})
    app._discord_last_ask_ts[0] = 1e12  # "asked recently", set aside by the press
    r = client.post("/api/discord/ask", json={})
    assert r.status_code == 200 and r.get_json()["what"] == "no"
    assert len(asked) == 1
    monkeypatch.setenv("ASTRA_DISCORD", "0")
    assert client.post("/api/discord/ask", json={}).status_code == 403


def test_the_panel_is_on_the_dashboard():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, "templates", "index.html"), encoding="utf-8") as fh:
        html = fh.read()
    for needle in ('id="discord-overlay"', 'id="discord-btn"', "/api/discord/state",
                   "/api/discord/ask", 'id="discord-recent"', 'id="discord-did"',
                   "She reads and answers what she decides"):
        assert needle in html, needle
    assert "function openDiscordPanel" in html and "function closeDiscordPanel" in html


def test_manual_ask_remains_available_when_unattended_work_is_paused(client, monkeypatch):
    import commissioning
    _msg(1, mentions_me=False)
    asked = []
    monkeypatch.setattr(app, '_dream_paused', True)
    monkeypatch.setattr(commissioning, 'allowed', lambda key: False)
    monkeypatch.setattr(app, 'watch_status', lambda: {'on': False})
    monkeypatch.setattr(app, '_ask_her', lambda q, speaker='': (asked.append(q) or ('no', False)))
    monkeypatch.setattr(app, 'push_event', lambda kind, payload: None)
    assert app._discord_free_time_step() == 'off'
    assert asked == []
    response = client.post('/api/discord/ask', json={})
    assert response.status_code == 200
    assert response.get_json()['what'] == 'no'
    assert len(asked) == 1


def test_shutdown_blocks_even_an_explicit_discord_request(client, monkeypatch):
    monkeypatch.setattr(app, '_shutting_down', True)
    monkeypatch.setattr(app, '_ask_her', lambda *args, **kwargs: pytest.fail('question during shutdown'))
    assert client.post('/api/discord/ask', json={}).get_json()['what'] == 'off'
