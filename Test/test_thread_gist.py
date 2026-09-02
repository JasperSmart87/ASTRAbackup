"""B1: the thread survives compaction.

Neuro-sama's documented lapse is forgetting what she was talking about an
hour earlier. Astra's history cap dropped the oldest turns silently. With
ASTRA_THREAD_GIST on, the dropped turns are folded into a two-sentence gist
(one small completion, off the reply path), kept on disk, restored at boot
inside a TTL, shown as one line after a compaction this sitting, and put
first in the memory probe.

A bare Brain with a scripted model; conftest isolates thread_gist.json,
people.json and noted.jsonl.
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

brain_mod = pytest.importorskip("brain")
people = pytest.importorskip("people")

GIST = "We have talked about the fig tree in the garden. Then Jasper asked about the moka pot."


class _LLM:
    def __init__(self, reply=GIST):
        self.reply, self.calls = reply, []

    def query(self, prompt, system="", temp=0.7, history=None, max_tokens=None, **kw):
        self.calls.append({"prompt": prompt, "system": system, "temp": temp,
                           "max_tokens": max_tokens})
        return self.reply


class _NoVessel:
    def get_context_box(self, *a, **k):
        raise RuntimeError("no vessel in this test")


def _bare(turns=2, llm=None, speaker="Jasper", how="by sight"):
    b = brain_mod.Brain.__new__(brain_mod.Brain)
    b._history_lock = threading.Lock()
    b.conversation_history = []
    b.max_history_turns = turns
    b._speaker, b._speaker_how = speaker, how
    b._thread_gist, b._gist_this_sitting = "", False
    b._retained, b._turn_n = [], 0
    b.llm = llm or _LLM()
    b.vessel = _NoVessel()
    return b


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.setenv("ASTRA_THREAD_GIST", "1")
    monkeypatch.setenv("ASTRA_HISTORY_SPEAKERS", "1")
    for p in (brain_mod.THREAD_GIST_PATH, people.STATE_PATH):
        try:
            os.remove(p)
        except OSError:
            pass
    yield


def test_the_dropped_turns_come_back_from_record_turn():
    b = _bare(turns=2)
    assert b._record_turn("one", "r1") == []
    assert b._record_turn("two", "r2") == []
    dropped = b._record_turn("three", "r3")
    assert [m["content"] for m in dropped] == ["Jasper said: one", "r1"]
    assert len(b.conversation_history) == 4


def test_compaction_folds_the_dropped_turns_into_a_gist_and_keeps_it():
    b = _bare(turns=2)
    people.spoke("Jasper")
    for i in range(3):
        dropped = b._record_turn(f"m{i}", f"r{i}")
    gist = b._compact_history(dropped)
    assert gist == GIST
    assert b._thread_gist == GIST and b._gist_this_sitting is True
    call = b.llm.calls[-1]
    assert "Jasper said: m0" in call["prompt"] and "I said: r0" in call["prompt"]
    assert "Two short sentences" in call["prompt"]
    assert call["max_tokens"] == 96 and call["temp"] == 0.3
    with open(brain_mod.THREAD_GIST_PATH, encoding="utf-8") as fh:
        row = json.load(fh)
    assert row["gist"] == GIST and row["speakers"] == ["Jasper"] and row["turns"] == 2
    assert people._load()["Jasper"]["last_conversation"]["gist"] == GIST


def test_the_gist_line_shows_only_after_a_compaction_this_sitting():
    b = _bare()
    assert b._gist_line() == ""
    b._thread_gist = GIST
    assert b._gist_line() == "", "a restored gist is not announced"
    b._gist_this_sitting = True
    assert b._gist_line() == "We have been talking about: " + GIST


def test_a_stand_in_reply_is_not_a_gist():
    import llm as llm_mod
    b = _bare(turns=2, llm=_LLM(reply=llm_mod.OFFLINE_REPLY))
    for i in range(3):
        dropped = b._record_turn(f"m{i}", f"r{i}")
    assert b._compact_history(dropped) == ""
    assert b._thread_gist == "" and not os.path.exists(brain_mod.THREAD_GIST_PATH)


def test_the_gist_is_restored_inside_the_ttl_and_not_after(monkeypatch):
    with open(brain_mod.THREAD_GIST_PATH, "w", encoding="utf-8") as fh:
        json.dump({"at": time.time() - 600, "gist": GIST, "speakers": [], "turns": 2}, fh)
    b = _bare()
    b._restore_gist()
    assert b._thread_gist == GIST and b._gist_this_sitting is False
    with open(brain_mod.THREAD_GIST_PATH, "w", encoding="utf-8") as fh:
        json.dump({"at": time.time() - 5000, "gist": GIST, "speakers": [], "turns": 2}, fh)
    b2 = _bare()
    b2._restore_gist()
    assert b2._thread_gist == ""


def test_the_probe_recognises_the_lost_thread_and_puts_the_gist_first():
    b = _bare()
    for q in ("what were we talking about before?", "where were we?",
              "you were saying something about the garden"):
        assert b._looks_like_memory_probe(q), q
    b._thread_gist = GIST
    block = b._build_memory_probe_block("what were we talking about?")
    assert "[THE THREAD" in block
    assert block.index("[THE THREAD") < block.index("RULE:")
    assert GIST in block
    assert "Nothing matched" not in block


def test_with_the_flag_off_nothing_is_folded_or_shown(monkeypatch):
    monkeypatch.setenv("ASTRA_THREAD_GIST", "0")
    b = _bare(turns=2)
    for i in range(3):
        dropped = b._record_turn(f"m{i}", f"r{i}")
    assert dropped, "the drop itself is unchanged"
    assert b._compact_history(dropped) == ""
    assert b.llm.calls == []
    b._thread_gist, b._gist_this_sitting = GIST, True
    assert b._gist_line() == ""
