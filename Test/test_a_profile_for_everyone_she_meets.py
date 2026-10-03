"""A profile for everyone she meets, and one person behind two names.

Jasper, 2026-09-04: "she saves information on each individual so she can
follow a conversation and update profiles on the people she meets, if they
are a stranger then she should be trying to find out who they are and then
save a name and develop a profile on them."

What was true: Jaspie had a profile since 2026-09-02 with a platform id
and nothing else. Nothing registered a person who wrote without mentioning
her, nothing counted a reply as an exchange, nothing asked her to keep
anything about anyone, and the five flags that carry a person into the
room were off in run_astra.bat.

Her books are sandboxed here; nothing touches her real people.json.
"""
from __future__ import annotations

import io
import os
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
people = pytest.importorskip("people")
noted = pytest.importorskip("noted")
contrast = pytest.importorskip("contrast")


@pytest.fixture(autouse=True)
def _books(tmp_path, monkeypatch):
    p = tmp_path / "people.json"
    monkeypatch.setattr(people, "STATE_PATH", str(p))
    monkeypatch.setattr(noted, "PATH", str(tmp_path / "noted.jsonl"))
    monkeypatch.setattr(contrast, "_people_path", lambda: str(p))
    yield


def _facts(name):
    return [(f["text"], f.get("source")) for f in (people._load().get(name) or {}).get("facts") or []]


# ------------------------------------------------------------ a profile
def test_everyone_who_writes_gets_a_profile_that_fills():
    assert people.register_discord("44", "Jaspie") == "Jaspie"
    assert people.kind_of("Jaspie") == "discord"
    assert people.digest_line("Jaspie").startswith("About them: on Discord")
    people.spoke("Jaspie")
    assert people.note_fact("Jaspie", "asked me what I paint", source="discord")
    d = people.digest_line("Jaspie")
    assert "last spoke" in d
    assert "I have kept 1 thing(s) about them, the latest: asked me what I paint" in d


def test_two_names_one_person():
    people.spoke("Jasper")
    people.register_discord("44", "Jaspie")
    assert people.link("Jaspie", "Jasper") is True
    assert people.resolve("Jaspie") == "Jasper" and people.resolve("Jasper") == "Jasper"
    assert people.aliases_of("Jasper") == ["Jaspie"] and people.aliases_of("Jaspie") == ["Jaspie"]
    assert people.note_fact("Jaspie", "runs the machine I live on", source="discord")
    assert _facts("Jasper") == [("runs the machine I live on", "discord")], "a fact about the alias lands on the person"
    assert _facts("Jaspie") == []
    before = people._load()["Jasper"].get("last_spoke")
    people.spoke("Jaspie")
    assert people._load()["Jasper"]["last_spoke"] >= before
    assert people.digest_line("Jaspie").startswith("About them: Jaspie is Jasper (on Discord); ")
    assert "runs the machine I live on" in people.digest_line("Jaspie")
    bio = people.biography("Jaspie").splitlines()
    assert bio[0] == "Jaspie is Jasper (on Discord)."
    assert bio[1].startswith("Jasper -- known since")
    assert "also known to me as: Jaspie" in people.biography("Jasper")


def test_a_link_never_chains_and_never_invents():
    people.spoke("Jasper")
    people.register_discord("44", "Jaspie")
    assert people.link("Jaspie", "Jasper")
    assert people.link("Jasper", "Jaspie") is False, "the primary must not itself be an alias"
    assert people.link("Nobody", "Jasper") is False and people.link("Jaspie", "Nobody") is False
    assert people.link("Jasper", "Jasper") is False


# --------------------------------------------------- who can say who is who
def test_only_the_person_themselves_can_vouch_for_their_alias():
    people.spoke("Jasper")
    people.register_discord("44", "Jaspie")
    out = people.identity_claim("Jaspie", "is me", speaker="Jasper")
    assert out.startswith("Linked: Jaspie is Jasper.")
    assert people.resolve("Jaspie") == "Jasper"


def test_a_strangers_claim_is_kept_as_a_claim_not_a_link():
    people.spoke("Jasper")
    people.register_discord("44", "Jaspie")
    out = people.identity_claim("Jaspie", "is Jasper", speaker="Sam")
    assert out.startswith("Kept as their claim, not as a fact: Jaspie says they are Jasper.")
    assert people.resolve("Jaspie") == "Jaspie", "not linked"
    assert _facts("Jaspie") == [("says they are Jasper", "claim")]
    assert people.identity_claim("Jaspie", "is Jasper", speaker="") .startswith("Kept as their claim")


def test_the_claim_rule_knows_its_edges():
    people.spoke("Jasper")
    people.register_discord("44", "Jaspie")
    assert people.identity_claim("Jaspie", "likes tea", speaker="Jasper") == "", "not an identity claim"
    assert people.identity_claim("Jaspie", "is Bob", speaker="Jasper") == \
        "I do not know anyone called Bob, so I cannot say Jaspie is them."
    assert people.identity_claim("Nobody", "is me", speaker="Jasper") == "I do not know Nobody."
    assert people.identity_claim("Jasper", "is me", speaker="Jasper") == "Jasper is Jasper already."
    assert people.identity_claim("Jaspie", "is Jasper on Discord", speaker="Jasper").startswith("Linked:")


def test_a_linked_alias_is_not_a_second_person():
    people.spoke("Jasper")
    people.register_discord("44", "Jaspie")
    assert set(contrast.known_names()) == {"Jasper", "Jaspie"}
    people.link("Jaspie", "Jasper")
    assert contrast.known_names() == ["Jasper"]


def test_remember_routes_an_identity_claim_through_the_rule_first():
    src = io.open(os.path.join(ROOT, "brain.py"), encoding="utf-8").read()
    i = src.index("def _remember(about=\"\", fact=\"\"):")
    seg = src[i:i + 900]
    assert seg.index("_pp_ic.identity_claim(about, fact, speaker=_spk)") < seg.index(
        '_nt.keep(about, fact, speaker=_spk, source="chosen")')


# ------------------------------------------------------- one keep parser
@pytest.mark.parametrize("line, kind, about, fact", [
    ("Jaspie: they run the machine I live on", "", "Jaspie", "they run the machine I live on"),
    ("**Jaspie** -- *they asked what I paint*", "", "Jaspie", "they asked what I paint"),
    ("people / Jaspie: they asked what I paint", "people", "Jaspie", "they asked what I paint"),
    ("my body: my breath slows when I close my eyes", "my body", "my body", "my breath slows when I close my eyes"),
    ('reaching out" (category: my moves): I reach before I look', "my moves", "reaching out", "I reach before I look"),
])
def test_her_keep_line_is_read_one_way_everywhere(line, kind, about, fact):
    pk = noted.parse_keep_line(line)
    assert pk["status"] == "ok" and (pk["kind"], pk["about"], pk["fact"]) == (kind, about, fact)


def test_none_a_shelf_and_not_a_keep():
    assert noted.parse_keep_line("NONE")["status"] == "none"
    assert noted.parse_keep_line("")["status"] == "none"
    assert noted.parse_keep_line("my body")["status"] == "shelf"
    assert noted.parse_keep_line("Jaspie: warmth")["status"] == "not"
    assert noted.parse_keep_line("I think that was interesting")["status"] == "not"


# ------------------------------------------------ after a visit, one thing
app = pytest.importorskip("app")


def _stub(monkeypatch, answer):
    calls = []

    def query_lm(prompt, system="", temp=0.0, **kw):
        calls.append(prompt)
        return answer

    monkeypatch.setattr(app, "brain", SimpleNamespace(query_lm=query_lm))
    monkeypatch.setattr(app, "_reply_is_hers", lambda s: True)
    return calls


def test_after_a_visit_what_she_keeps_lands_on_their_profile(monkeypatch):
    people.register_discord("44", "Jaspie")
    calls = _stub(monkeypatch, "Jaspie: they run the machine I live on")
    out = app._discord_keep_once(["Jaspie", "Liam"], "Hello Jaspie.")
    assert out == "Jaspie: they run the machine I live on"
    assert _facts("Jaspie") == [("they run the machine I live on", "discord")]
    assert "I read from: Jaspie, Liam." in calls[0] and "I said: Hello Jaspie." in calls[0]
    assert "NONE" in calls[0] and "first person" in calls[0] and "name: the one thing" in calls[0]


def test_none_keeps_nothing(monkeypatch):
    people.register_discord("44", "Jaspie")
    _stub(monkeypatch, "NONE")
    assert app._discord_keep_once(["Jaspie"]) == "NONE"
    assert _facts("Jaspie") == []


def test_a_name_she_did_not_read_from_keeps_nothing(monkeypatch):
    people.register_discord("44", "Jaspie")
    _stub(monkeypatch, "Sam: they seem to like the colour blue")
    assert app._discord_keep_once(["Jaspie"]) == ""
    assert _facts("Jaspie") == [] and "Sam" not in people._load()


def test_her_name_for_them_is_matched_loosely(monkeypatch):
    people.register_discord("44", "Jaspie")
    _stub(monkeypatch, "jaspie: they asked me what I paint")
    assert app._discord_keep_once(["Jaspie"]) == "Jaspie: they asked me what I paint"
    assert _facts("Jaspie") == [("they asked me what I paint", "discord")]


def test_nobody_in_the_room_asks_nothing(monkeypatch):
    calls = _stub(monkeypatch, "Jaspie: x y z")
    assert app._discord_keep_once([]) == "" and calls == []


# ------------------------------------------------------------ it is wired
def test_it_is_wired():
    src = io.open(os.path.join(ROOT, "app.py"), encoding="utf-8").read()
    i = src.index("def _discord_free_time_step(")
    step = src[i:src.index("\ndef ", i + 10)]
    assert step.index("_discord_register(rows)") < step.index("_discord_visit(_ds.new_text(), rows=rows)")
    j = src.index("def _discord_register(rows)")
    assert "_ppl_r.register_discord(str(_r.get(\"author_id\") or \"\"), str(_r.get(\"author\") or \"\"))" in src[j:j + 700]
    i = src.index("def _discord_visit(new_text: str, rows=None)")
    visit = src[i:src.index("\ndef ", i + 10)]
    assert "who = _ds.names_in(rows)" in visit
    assert "new to me: I may ask who they are." in visit
    assert "One thing worth keeping about a person: remember(name, fact)." in visit
    assert visit.index("_cl.converse(") < visit.index("_ppl_v.spoke(str(_t[\"author\"]))") < visit.index(
        "_discord_keep_once([n for n, _ in who], out[\"words\"])") < visit.index("push_event(\"discord_visit\", out)")
    i = src.index("def api_discord_inbound(")
    inbound = src[i:src.index("\ndef ", i + 10)]
    assert inbound.index("said = _ds.reply(mid, reply)") < inbound.index("_ppl.spoke(name)")
    import config
    assert config.CONFIG.discord.visit_keep is True


def test_the_five_flags_that_carry_a_person_into_the_room_are_on():
    bat = io.open(os.path.join(ROOT, "run_astra.bat"), encoding="utf-8").read()
    for flag in ("ASTRA_HISTORY_SPEAKERS", "ASTRA_SPEAKER_DIGEST", "ASTRA_REMEMBER_TOOL",
                 "ASTRA_THREAD_GIST", "ASTRA_TURN_REFLECTION"):
        assert f'if not defined {flag} set "{flag}=1"' in bat, flag
