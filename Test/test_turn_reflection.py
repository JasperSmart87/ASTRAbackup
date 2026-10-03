"""B2: every N turns she is asked what is worth keeping.

Neuro-sama's model decides what she remembers; the clones do it with a
reflection every N messages. Astra stored everything and asked herself
nothing. Now, behind ASTRA_TURN_REFLECTION, every reflect_every_turns turns
one small completion asks: is there one thing here worth keeping? NONE
keeps nothing. One line `about: fact` goes where remember would put it,
source "reflection". Off the reply path.

A bare Brain with a scripted model; conftest isolates people.json and
noted.jsonl.
"""
from __future__ import annotations

import os
import sys
import threading

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

brain_mod = pytest.importorskip("brain")
people = pytest.importorskip("people")
noted = pytest.importorskip("noted")


class _LLM:
    def __init__(self, reply):
        self.reply, self.calls = reply, []

    def query(self, prompt, system="", temp=0.7, history=None, max_tokens=None, **kw):
        self.calls.append({"prompt": prompt, "max_tokens": max_tokens, "temp": temp})
        return self.reply


def _bare(reply="NONE", speaker="Jasper"):
    b = brain_mod.Brain.__new__(brain_mod.Brain)
    b._history_lock = threading.Lock()
    b.conversation_history = []
    b.max_history_turns = 8
    b._speaker, b._speaker_how = speaker, "by sight"
    b._turn_n = 0
    b.llm = _LLM(reply)
    return b


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.setenv("ASTRA_TURN_REFLECTION", "1")
    monkeypatch.setenv("ASTRA_HISTORY_SPEAKERS", "1")
    for p in (people.STATE_PATH, noted.PATH):
        try:
            os.remove(p)
        except OSError:
            pass
    yield


def _talk(b, n):
    for i in range(n):
        b._turn_n += 1
        b._record_turn(f"message {i}", f"reply {i}")


def test_it_is_due_on_the_sixth_turn_not_the_fifth():
    b = _bare()
    b._turn_n = 5
    assert b._reflect_due() is False
    b._turn_n = 6
    assert b._reflect_due() is True
    b._turn_n = 12
    assert b._reflect_due() is True
    b._turn_n = 0
    assert b._reflect_due() is False


def test_none_keeps_nothing():
    b = _bare("NONE")
    _talk(b, 6)
    assert b._reflect_on_turns() == ""
    assert noted.rows() == [] and people._load() == {}
    call = b.llm.calls[-1]
    assert "Jasper said: message 0" in call["prompt"] and "I said: reply 0" in call["prompt"]
    assert "Answer NONE" in call["prompt"]
    assert call["max_tokens"] == 120 and call["temp"] == 0.3


def test_a_line_about_a_known_person_lands_in_the_people_book():
    people.spoke("Jasper")
    b = _bare("Jasper: takes his coffee black")
    _talk(b, 6)
    said = b._reflect_on_turns()
    assert "people book" in said
    f = people._load()["Jasper"]["facts"][-1]
    assert f["text"] == "takes his coffee black" and f["source"] == "reflection"
    assert noted.rows() == []


def test_a_line_about_a_topic_lands_in_the_noted_book():
    b = _bare("coffee: the moka pot takes four minutes")
    _talk(b, 6)
    said = b._reflect_on_turns()
    assert "noted book" in said
    rows = noted.rows()
    assert rows[0]["about"] == "coffee" and rows[0]["source"] == "reflection"
    assert rows[0]["speaker"] == "Jasper"


def test_markdown_around_the_line_comes_off():
    b = _bare("**coffee:** the moka pot takes four minutes")
    _talk(b, 6)
    assert "noted book" in b._reflect_on_turns()
    assert noted.rows()[0]["about"] == "coffee"


def test_prose_without_the_form_keeps_nothing():
    b = _bare("I think the conversation was mostly about coffee and it was nice.")
    _talk(b, 6)
    assert b._reflect_on_turns() == ""
    assert noted.rows() == []


def test_a_stand_in_reply_keeps_nothing():
    import llm as llm_mod
    b = _bare(llm_mod.OFFLINE_REPLY)
    _talk(b, 6)
    assert b._reflect_on_turns() == ""
    assert noted.rows() == []


def test_with_the_flag_off_nothing_is_asked(monkeypatch):
    monkeypatch.setenv("ASTRA_TURN_REFLECTION", "0")
    b = _bare("coffee: the moka pot takes four minutes")
    _talk(b, 6)
    assert b._reflect_due() is False
    assert b._reflect_on_turns() == ""
    assert b.llm.calls == [] and noted.rows() == []


def test_growth_starts_the_reflection_when_due(monkeypatch):
    started = []

    class _Now:
        def __init__(self, target=None, args=(), kwargs=None, daemon=None):
            self._t, self._a = target, args

        def start(self):
            started.append(getattr(self._t, "__name__", str(self._t)))

    monkeypatch.setattr(brain_mod.threading, "Thread", _Now)

    class _Vessel:
        def add_memory(self, *a, **k):
            pass

    b = _bare("NONE")
    b.vessel, b.persona = _Vessel(), None
    b._turn_n = 6
    b._spawn_growth("m", "r", "DIALOGUE")
    assert "_reflect_on_turns" in started
    started.clear()
    b._turn_n = 7
    b._spawn_growth("m", "r", "DIALOGUE")
    assert "_reflect_on_turns" not in started
