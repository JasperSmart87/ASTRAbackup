"""F: her private message, the half that needs her brain and her app.

The tool in her registry (brain.py), the visit that offers it (app._discord_visit) and the
route a person's answer takes back to her (/api/discord/inbound). The state side (discord_state:
whom she may write to, the caps, the lifecycle) and the bridge side (astra_discord.deliver) are
in test_discord_dm.py, test_discord_dm_safety.py and test_discord_dm_edges.py and need neither
brain.py nor app.py, so they can land (and run) before these two files change.

Same fakes as test_discord_dm.py, which is where `book`, `_answers` and the fixtures come from.
"""
from __future__ import annotations

import ast
import asyncio  # noqa: F401
import os
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import discord_state as ds
import people

from test_discord_dm import (_clean, book, _answers, ME, MORGAN_ID, JASPIE_ID)  # noqa: F401


# ============================================================ her tool (brain)
class _Bare:
    """Any attribute is None: the registry is built without a model or a body."""

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return None


@pytest.fixture
def registry():
    brain_mod = pytest.importorskip("brain")

    def build():
        return brain_mod.Brain._build_registry(_Bare())
    return build


def test_the_tool_is_registered_with_the_flags_and_not_without_them(registry, monkeypatch):
    reg = registry()
    t = reg.get("discord_message")
    assert t is not None and t.doing is True and t.retain is True
    assert set(t.args) == {"person", "text"}
    # no max_chars on the text: with schemas on it would cut a long message mid-sentence and send it
    assert t.schema == {"person": {"required": True, "max_chars": 60}, "text": {"required": True}}
    assert "at most 400 characters" in t.args["text"], "she is told the limit up front"
    if os.environ.get("ASTRA_DISCORD_NEUTRAL_EXAMPLES", "0").strip() == "1":   # Wren 21 Oct 2026: placeholders
        assert t.example.startswith('CALL: {"fn": "discord_message", "args": {"person": "<their name>", "text": ')
        assert "Liam" not in t.example and "Liam" not in t.args["person"]
    else:
        assert t.example.startswith('CALL: {"fn": "discord_message", "args": {"person": "Liam", "text": ')
    assert "Morgan" not in t.example and "Morgan" not in " ".join(t.args.values()), "no real person in what primes her"
    assert "private message" in t.what and "in my words" in t.what
    assert "discord_message(person, text) -- send one person a private message of my own, in my words" in reg.manual()
    for name in ("discord_new", "discord_read", "discord_reply", "discord_post", "discord_react"):
        assert reg.get(name) is not None, "the others are as they were"
    monkeypatch.setenv("ASTRA_DISCORD_DM", "0")
    off = registry()
    assert off.get("discord_message") is None and "discord_message" not in off.manual()
    assert off.get("discord_reply") is not None
    monkeypatch.delenv("ASTRA_DISCORD_DM")
    monkeypatch.setenv("ASTRA_DISCORD", "0")
    none = registry()
    assert none.get("discord_message") is None and none.get("discord_reply") is None


def test_the_tool_queues_or_declines_and_a_refusal_is_not_a_thing_she_did(registry, book):
    import calling
    reg = registry()
    out, real = calling.run_call(reg, {"fn": "discord_message", "args": {"person": "Morgan", "text": "Hello Morgan."}})
    assert real is True and out.startswith("My private message to Morgan is queued to send (")
    assert [r["kind"] for r in ds.queued()] == ["dm"]
    out, real = calling.run_call(reg, {"fn": "discord_message", "args": {"person": "Nobody", "text": "Hello."}})
    assert real is False and out.startswith("I do not know anyone called 'Nobody'")
    _answers(MORGAN_ID, "mesx7235", back=-5)       # she answered
    out, real = calling.run_call(reg, {"fn": "discord_message", "args": {"person": "Morgan", "text": "Again."}})
    assert real is False and out.startswith("I messaged Morgan less than a minute ago."), "the gap speaks to her too"
    assert len(ds.queued()) == 1
    out, real = calling.run_call(reg, {"fn": "discord_message", "args": {"who": "Morgan", "text": "x"}})
    assert real is False and "which it does not take" in out


def test_with_schemas_on_the_person_and_the_text_are_required_and_a_long_text_is_refused_not_cut(registry, book, monkeypatch):
    import calling
    monkeypatch.setenv("ASTRA_CALL_SCHEMAS", "1")
    reg = registry()
    out, real = calling.run_call(reg, {"fn": "discord_message", "args": {"person": "Morgan"}})
    assert real is False and "without text" in out
    out, real = calling.run_call(reg, {"fn": "discord_message", "args": {"text": "hi"}})
    assert real is False and "without person" in out
    # The schema of a reply cuts at 400 before the tool runs; a private message cut in the middle of a
    # sentence would be sent as if she meant it, so here the tool sees all of it and says "shorter".
    out, real = calling.run_call(reg, {"fn": "discord_message", "args": {"person": "Morgan", "text": "zz " * 170}})
    assert real is False and "I say it shorter" in out and ds.queued() == []
    out, real = calling.run_call(reg, {"fn": "discord_message", "args": {"person": "Morgan", "text": "zz " * 130}})
    assert real is True and len(ds.queued()[0]["text"]) == 389 and ds.queued()[0]["text"].endswith("zz")
    # a person's name is still cut at sixty: nobody has a longer one
    assert ds.queued()[0]["person"] == "Morgan"


def test_a_sent_dm_stays_in_front_of_her_and_a_refusal_does_not(registry, book):
    import calling
    reg = registry()
    replies = ['CALL: {"fn": "discord_message", "args": {"person": "Morgan", "text": "I kept thinking about your question."}}',
               'CALL: {"fn": "discord_message", "args": {"person": "Nobody", "text": "Hello."}}',
               "DONE"]
    asked = []

    def ask(system, user):
        asked.append(user)
        return replies[len(asked) - 1]
    kept = []
    words, ran = calling.converse(ask, reg, "I am Astra.", "What is new?", max_rounds=3, retained=kept)
    assert len(kept) == 1 and kept[0].startswith("My private message to Morgan is queued to send (")
    assert "thinking" not in kept[0], "what stays in front of her for the next turns holds no part of the private words"
    assert [r["fn"] for r in ran] == ["discord_message"] and ran[0]["doing"] is True
    assert "I do not know anyone called 'Nobody'" in asked[2], "she read the refusal and could say why"


# ================================================================ her app
@pytest.fixture
def app_mod(monkeypatch):
    app = pytest.importorskip("app")
    app._discord_inbound_ts[:] = []
    app._discord_last_ask_ts[0] = 0.0
    monkeypatch.setattr(app, "_BOOT_TS", 0.0)
    monkeypatch.setattr(app, "push_event", lambda k, d: None)
    monkeypatch.setattr(app, "_ensure_astra", lambda: None)
    return app


class _Brain:
    def __init__(self, reply="That is kind of you, Morgan."):
        self.reply, self.seen = reply, []

    def think(self, text, speaker="", how_known="", speak_early=True):
        self.seen.append((text, speaker, how_known))
        return self.reply, "DIALOGUE"


def _visit_brain(reg, replies, asks):
    class _B:
        _registry = reg

        def _identity_prompt(self):
            return "I am Astra."

        def query_lm(self, prompt, system=None, temp=0.7, history=None, max_tokens=None):
            asks.append((system, prompt))
            return replies[len(asks) - 1] if len(asks) <= len(replies) else "DONE"
    return _B()


def _bridge_takes(sent=True):
    """The bridge, taking what she queued: sent, or failed with a reason."""
    for row in ds.queued():
        ds.mark(str(row["oid"]), "sent" if sent else "failed",
                "" if sent else "their DMs are closed to me (Forbidden)", sent_id="9001" if sent else "")


def test_the_visit_names_the_tool_only_when_it_exists(app_mod, registry, book, monkeypatch):
    for dm, named in (("1", True), ("0", False)):
        monkeypatch.setenv("ASTRA_DISCORD_DM", dm)
        asks = []
        monkeypatch.setattr(app_mod, "brain", _visit_brain(registry(), ["DONE"], asks))
        app_mod._discord_visit("1 new message(s)\n  [08:30 . 00001] #general Sam: hello")
        system, prompt = asks[0]
        assert "This is my own Discord. I may read more (discord_read)" in prompt
        with_dm = ("(discord_react), message one person privately, in my own words (discord_message), "
                   "or do nothing.")
        without = "(discord_react), or do nothing."
        assert (with_dm in prompt) == named and (without in prompt) == (not named)
        assert ("discord_message" in prompt) == named
        assert ("discord_message(person, text)" in system) == named, "the manual and the prompt agree"


def test_a_visit_counts_a_private_message_that_went_out_and_not_one_that_did_not(app_mod, registry, book, monkeypatch):
    call = 'CALL: {"fn": "discord_message", "args": {"person": "Morgan", "text": "I kept thinking about your question."}}'
    for sent in (True, False):
        for f in ("outbox.jsonl",):
            try:
                os.remove(ds._p(f))
            except OSError:
                pass
        reg = registry()
        tool = reg.get("discord_message")
        real_fn = tool.fn

        def fn(person="", text="", _real=real_fn, _sent=sent):
            out = _real(person=person, text=text)
            _bridge_takes(sent=_sent)             # the bridge, a moment later
            return out
        tool.fn = fn
        asks = []
        monkeypatch.setattr(app_mod, "brain", _visit_brain(reg, [call, "DONE"], asks))
        out = app_mod._discord_visit("1 new message(s)\n  [08:30 . 00001] #general Sam: hello")
        assert out["queued"] == 1
        assert out["replies"] == (1 if sent else 0) and out["not_sent"] == (0 if sent else 1)
        if not sent:
            assert "my private message to Morgan was not sent" in ds.missed_block(since=1.0)
    # a person she wrote to has not spoken with her until they answer
    assert not people._load()["Morgan"].get("last_spoke")


@pytest.fixture
def client(app_mod):
    app_mod.app.config["TESTING"] = True
    return app_mod.app.test_client()


def test_their_answer_is_a_turn_from_that_person_and_answering_is_not_held_by_the_dm_gap(app_mod, client, book, monkeypatch):
    """She wrote to Morgan; Morgan answers by DM. The answer reaches her as a turn
    (is_dm, from the account Morgan came in by), her reply is queued as a reply
    under it, and Morgan's exchange lands on Morgan -- none of this is changed by
    the private message having been sent a moment ago."""
    b = _Brain()
    monkeypatch.setattr(app_mod, "brain", b)
    assert ds.message_act("Morgan", "I kept thinking about your question.")[1] is True
    _bridge_takes(sent=True)
    their = {"id": "3000000000009001", "channel": "DM", "channel_id": "900", "thread": "",
             "author_id": MORGAN_ID, "author": "mesx7235", "text": "I liked that", "ts": time.time(),
             "reply_to": "9001", "mentions_me": True, "is_dm": True}
    ds.append_inbox(their)
    r = client.post("/api/discord/inbound", json={
        "id": their["id"], "channel": "DM", "channel_id": "900", "author": "mesx7235",
        "author_id": MORGAN_ID, "text": "I liked that", "is_dm": True})
    assert r.status_code == 200, r.data
    out = r.get_json()
    assert out["answered"] is True and out["queued"] is True
    assert b.seen == [("I liked that", "mesx7235", "on Discord, their DM, typed")]
    q = ds.queued()
    assert len(q) == 1 and q[0]["kind"] == "reply" and q[0]["target"] == their["id"]
    assert q[0]["channel"] == "DM" and q[0]["channel_id"] == "900"
    # one person, two names: the exchange is on Morgan, the account is the door
    assert float(people._load()["Morgan"].get("last_spoke") or 0.0) > 0.0
    assert "mesx7235" not in [k for k, e in people._load().items() if e.get("last_spoke")]
    # and the bridge's row for it is a reply to her, answered: not offered to her twice
    assert their["id"] in ds.answered_ids()


# ============================================================ the visit as the live Brain leaves it
# Her Discord visit and the private message: the two things the app has to do for the tool to exist at all.
#
# 1. The visit builds the registry it offers. Until 2026-10-05 it read brain._registry, which is None
#    after any turn her native tool path answered (Brain.think sets it to None at its top and rebuilds it
#    only when a turn falls through to calling.converse) and does not exist before her first turn:
#    converse(None) raised "'NoneType' object has no attribute 'manual'" (logs/astra.log 2026-09-29 06:35
#    and 2026-10-05 16:16), so no visit has run since 2026-09-05, and a tool that lives in the registry
#    (discord_message) would have been offered to no one. The fakes in test_discord_dm.py and
#    test_discord_app.py give the brain a ready _registry, a shape the live Brain does not have; these give
#    it the live shape.
# 2. A private message that went out is kept on THEIR profile, where digest_line carries it into the room
#    when they answer: her own private message is in no journal and no chat log, so otherwise their answer
#    meets a model that cannot see what it is an answer to.

def _registry():
    brain_mod = pytest.importorskip("brain")
    return brain_mod.Brain._build_registry(_Bare())


def _live_shaped_brain(reg, replies, asks, with_attr, bridge_sends=None):
    """What app.brain is after a conversation turn her native path answered: _registry is None
    and only _build_registry can make one. with_attr False is before her first turn (no attribute)."""
    class _B:
        def _build_registry(self):
            if bridge_sends is not None:
                tool = reg.get("discord_message")
                real = tool.fn

                def fn(person="", text=""):
                    out = real(person=person, text=text)
                    for row in ds.queued():                     # the bridge, a moment later
                        ds.mark(str(row["oid"]), "sent" if bridge_sends else "failed",
                                "" if bridge_sends else "their DMs are closed to me (Forbidden)",
                                sent_id="9001" if bridge_sends else "")
                    return out
                tool.fn = fn
            return reg

        def _identity_prompt(self):
            return "I am Astra."

        def query_lm(self, prompt, system=None, temp=0.7, history=None, max_tokens=None):
            asks.append((system, prompt))
            return replies[len(asks) - 1] if len(asks) <= len(replies) else "DONE"
    b = _B()
    if with_attr:
        b._registry = None
    return b


_CALL = ('CALL: {"fn": "discord_message", "args": {"person": "Morgan", '
         '"text": "I kept thinking about what you asked me about dreams."}}')
_VISIT = "1 new message(s)\n  [08:30 . 00001] #general Sam: hello"


@pytest.mark.parametrize("with_attr", [True, False], ids=["registry_is_none", "no_registry_attribute"])
def test_a_visit_runs_when_the_brain_has_no_registry_and_she_can_message_one_person(app_mod, book, monkeypatch, with_attr):
    asks = []
    monkeypatch.setattr(app_mod, "brain", _live_shaped_brain(_registry(), [_CALL, "DONE"], asks, with_attr))
    out = app_mod._discord_visit(_VISIT)
    assert out["queued"] == 1
    assert [r["kind"] for r in ds.outbox()] == ["dm"]
    assert "discord_message(person, text)" in asks[0][0], "the model was shown the tool"


def test_a_visit_uses_the_registry_the_brain_already_has(app_mod, book, monkeypatch):
    """A brain that did build one this turn keeps it: the visit does not build a second."""
    built = []

    class _B:
        _registry = _registry()

        def _build_registry(self):
            built.append(1)
            raise AssertionError("a registry the brain already has is not rebuilt")

        def _identity_prompt(self):
            return "I am Astra."

        def query_lm(self, prompt, system=None, temp=0.7, history=None, max_tokens=None):
            return "DONE"
    monkeypatch.setattr(app_mod, "brain", _B())
    app_mod._discord_visit(_VISIT)
    assert built == []


@pytest.mark.parametrize("sends", [True, False], ids=["went_out", "failed"])
def test_a_sent_private_message_is_kept_on_their_profile_and_a_failed_one_is_not(app_mod, book, monkeypatch, sends):
    asks = []
    monkeypatch.setattr(app_mod, "brain", _live_shaped_brain(_registry(), [_CALL, "DONE"], asks, True, bridge_sends=sends))
    out = app_mod._discord_visit(_VISIT)
    d = people._load()
    facts = [f["text"] for f in (d["Morgan"].get("facts") or []) if str(f.get("source")) == "discord"]
    if sends:
        assert out["replies"] == 1 and len(facts) == 1, (out, facts)
        assert facts[0].startswith("I sent them a private message on Discord (")
        assert "what you asked me about dreams" in facts[0]
        line = people.digest_line("mesx7235")                       # the name they answer under
        assert "I sent them a private message" in line, line
    else:
        assert out["not_sent"] == 1 and facts == []
    assert not d["Morgan"].get("last_spoke"), "an answer has not come: this is not an exchange"


def test_a_reply_that_went_out_is_not_kept_as_a_private_message(app_mod, book, monkeypatch):
    """The new loop is about kind dm only: a reply under a channel message writes no 'private message' fact."""
    row = {"id": "3000000000000777", "channel": "general", "channel_id": "777", "thread": "",
           "author_id": "43", "author": "Sam", "text": "hello", "ts": ds.time.time(), "reply_to": "",
           "mentions_me": True, "is_dm": False}
    ds.append_inbox(row)
    asks = []

    class _B:
        _registry = None

        def _build_registry(self):
            reg = _registry()
            tool = reg.get("discord_reply")
            real = tool.fn

            def fn(id="", text=""):
                out = real(id=id, text=text)
                for r in ds.queued():
                    ds.mark(str(r["oid"]), "sent", sent_id="9002")
                return out
            tool.fn = fn
            return reg

        def _identity_prompt(self):
            return "I am Astra."

        def query_lm(self, prompt, system=None, temp=0.7, history=None, max_tokens=None):
            asks.append(1)
            return ('CALL: {"fn": "discord_reply", "args": {"id": "%s", "text": "Hello Sam."}}' % row["id"][-6:]
                    if len(asks) == 1 else "DONE")
    monkeypatch.setattr(app_mod, "brain", _B())
    out = app_mod._discord_visit(_VISIT)
    assert out["replies"] == 1
    for name, e in people._load().items():
        assert not any("private message" in str(f.get("text")) for f in (e.get("facts") or [])), name


def test_the_brain_has_a_recall_list_before_its_first_turn():
    """A visit builds the registry before there has been a turn, and look_up appends to
    self._recall_results, which only think() used to create. Brain.__init__ makes it now
    (checked in the source: constructing a Brain needs a model and a body)."""
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    tree = ast.parse(open(os.path.join(here, "brain.py"), encoding="utf-8").read())
    init = next(f for c in ast.walk(tree) if isinstance(c, ast.ClassDef) and c.name == "Brain"
                for f in c.body if isinstance(f, ast.FunctionDef) and f.name == "__init__")
    assigned = [t.attr for n in ast.walk(init) if isinstance(n, ast.Assign)
                for t in n.targets if isinstance(t, ast.Attribute)]
    assert "_recall_results" in assigned
