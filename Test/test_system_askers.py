"""A3: the easel and the game table are registered askers, not people.

Neuro-sama's speakers are registered before they speak. Astra's easel asks
her whether she wants to paint through the same path a person uses, and
until 2026-09-02 that made it a person: "Talking to me: the easel", a
sighting, a rhythm, the exchange filed under jasper, trust moved. Now a
part of her is kind "system" in her people book: "Asked by: the easel (a
part of me, not a person)", its turn reads "the easel asked:", and it
moves no persona and no trust.

conftest isolates people.json, so nothing here touches her real book.
"""
from __future__ import annotations

import inspect
import os
import sys
import threading

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

people = pytest.importorskip("people")
noted = pytest.importorskip("noted")
brain_mod = pytest.importorskip("brain")


@pytest.fixture(autouse=True)
def _clean_book():
    for p in (people.STATE_PATH, noted.PATH):
        try:
            os.remove(p)
        except OSError:
            pass
    yield


def _bare(speaker="", how=""):
    b = brain_mod.Brain.__new__(brain_mod.Brain)
    b._history_lock = threading.Lock()
    b.conversation_history = []
    b.max_history_turns = 4
    b._speaker, b._speaker_how = speaker, how
    return b


def test_a_system_asker_is_registered_with_its_kind_and_note():
    assert people.register_system("the easel", "asks whether I want to paint")
    e = people._load()["the easel"]
    assert e["kind"] == "system" and e["note"].startswith("asks whether")
    assert people.is_system("the easel") and not people.is_system("Jasper")
    assert people.known_names(kinds=("system",)) == ["the easel"]
    assert people.set_kind("the game table", "system")
    assert people.set_kind("x", "ghost") is False


def test_a_part_of_me_is_never_sighted_never_rhythmed_never_an_exchange():
    people.register_system("the easel", "asks")
    assert people.saw("the easel") == 0.0
    people.spoke("the easel")
    e = people._load()["the easel"]
    assert int(e.get("sightings") or 0) == 0
    assert float(e.get("last_spoke") or 0.0) == 0.0
    assert people.rhythm("the easel") == ""


def test_the_speaker_line_says_asked_by(monkeypatch):
    people.register_system("the easel", "asks")
    monkeypatch.setenv("ASTRA_SPEAKER_DIGEST", "1")
    b = _bare("the easel", "")
    assert b._speaker_line() == "Asked by: the easel (a part of me, not a person)"
    # a person is still talked to
    people.spoke("Zed")
    b2 = _bare("Zed", "said so")
    assert b2._speaker_line().startswith("Talking to me: Zed (said so)")


def test_its_turn_reads_asked_and_its_row_says_asked(monkeypatch):
    monkeypatch.setenv("ASTRA_HISTORY_SPEAKERS", "1")
    people.register_system("the easel", "asks")
    b = _bare("the easel", "")
    b._record_turn("Do you want to paint?", "Yes.")
    assert b.conversation_history[0]["content"] == "the easel asked: Do you want to paint?"
    assert b._growth_row("Do you want to paint?", "Yes.") == (
        "the easel asked: Do you want to paint? | I replied: Yes.")


def test_no_persona_and_no_trust_for_a_system_asker(monkeypatch):
    people.register_system("the easel", "asks")
    calls = []

    class _Persona:
        def evaluate_interaction(self, *a, **k):
            calls.append(k.get("interlocutor_id"))

    class _Vessel:
        def add_memory(self, *a, **k):
            pass

    class _Now:
        """Runs the thread's target at once, so the test can see it."""
        def __init__(self, target=None, args=(), kwargs=None, daemon=None):
            self._t, self._a, self._k = target, args, kwargs or {}

        def start(self):
            self._t(*self._a, **self._k)

    monkeypatch.setattr(brain_mod.threading, "Thread", _Now)
    b = _bare("the easel", "")
    b.persona, b.vessel = _Persona(), _Vessel()
    b._spawn_growth("Do you want to paint?", "Yes.", "DIALOGUE")
    assert calls == [], "the easel moved persona or trust"
    monkeypatch.setenv("ASTRA_HISTORY_SPEAKERS", "1")
    b2 = _bare("Zed", "said so")
    b2.persona, b2.vessel = _Persona(), _Vessel()
    b2._spawn_growth("hello", "Hello.", "DIALOGUE")
    assert calls == ["zed"]


def test_a_keeping_about_a_system_asker_never_becomes_a_fact_about_a_person():
    people.register_system("the easel", "asks")
    out = noted.keep("the easel", "it asked me twice today")
    assert "noted book" in out
    assert not people._load()["the easel"].get("facts")


def test_the_askers_are_named_in_config_and_registered_at_boot():
    from config import CONFIG
    names = [n for n, _ in CONFIG.web.system_askers]
    assert "the easel" in names and "the game table" in names
    app = pytest.importorskip("app")
    src = inspect.getsource(app._ensure_astra)
    assert "register_system" in src and "system_askers" in src
