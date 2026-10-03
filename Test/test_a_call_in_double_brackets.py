"""Her Discord chat with Jaspie, 2026-09-04 19:37-19:41, and two faults in it.

She wrote, in chat, and it was posted to her Discord as text:
    [[CALL: {"fn": "remember", "args": {"about": "Jaspie", "fact": "argues like this: ..."}}]] And now? ...
The old router's [[ ]] around the new CALL: form, with prose after it on
the same line. The call neither ran nor was stripped: remember() about
Jaspie, the very thing she should do, did nothing, and the raw call went
out under her name. And asked every few turns for one line `about: fact`,
she wrote "about: salt vs. soup seasoning" and it was kept under the
subject "about".
"""
from __future__ import annotations

import os
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

calling = pytest.importorskip("calling")

HER_REPLY = ('[[CALL: {"fn": "remember", "args": {"about": "Jaspie", "fact": "argues like this: '
             "'salt is seasoning, not an ingredient' (2026-09)\"}}]] And now? *Punch* I’ve remembered this. "
             '[[CALL: {"fn": "')
HER_OTHER = ('[[CALL: {"fn": "search_web", "args": {"query": "best games for argumentation over salt in soup"}}]] '
             '*(Watching…)* Oh shit. The answer is *yes*.')


def test_a_call_in_double_brackets_is_a_call():
    calls, complaints = calling.parse_calls(HER_REPLY)
    assert complaints == []
    assert calls == [{"fn": "remember", "args": {"about": "Jaspie", "fact": "argues like this: 'salt is seasoning, not an ingredient' (2026-09)"}}]
    calls, _ = calling.parse_calls(HER_OTHER)
    assert calls == [{"fn": "search_web", "args": {"query": "best games for argumentation over salt in soup"}}]


def test_it_is_never_spoken_nor_is_a_fragment_of_one():
    assert calling.strip_calls(HER_REPLY) == "And now? *Punch* I’ve remembered this."
    assert calling.strip_calls(HER_OTHER) == "*(Watching…)* Oh shit. The answer is *yes*."
    assert calling.strip_calls("Fine.\n[[CALL: {\"fn\": \"look_up\", \"ar") == "Fine."


def test_in_conversation_it_runs_and_the_words_go_on_without_it():
    kept = []
    reg = calling.Registry()
    reg.add(calling.Tool("remember", lambda about="", fact="": kept.append((about, fact)) or "Kept.",
                         {"about": "who or what", "fact": "the one thing"}, "keep one thing"))
    replies = iter([HER_REPLY, "And now? I have remembered this."])
    words, ran = calling.converse(lambda s, u: next(replies), reg, "I am Astra.", "you stole the cookie", max_rounds=2)
    assert kept == [("Jaspie", "argues like this: 'salt is seasoning, not an ingredient' (2026-09)")]
    assert len(ran) == 1 and ran[0]["fn"] == "remember"
    assert "[[" not in words and "CALL" not in words


def test_the_old_shapes_still_read_the_same():
    calls, complaints = calling.parse_calls('CALL: {"fn": "look_up", "args": {"book": "body"}}')
    assert calls == [{"fn": "look_up", "args": {"book": "body"}}] and complaints == []
    assert calling.parse_calls("[[RECALL: book=learned | about=x]]") == ([], []), "the old router's own lines are not calls"


# ---------------------------------------------------------- the reflection
brain = pytest.importorskip("brain")
noted = pytest.importorskip("noted")


@pytest.fixture(autouse=True)
def _book(tmp_path, monkeypatch):
    monkeypatch.setattr(noted, "PATH", str(tmp_path / "noted.jsonl"))
    yield


def _stub(answer):
    return SimpleNamespace(_turn_reflection_on=lambda: True, _web_int=lambda k, d: d,
                           _history_snapshot=lambda: [{"role": "user", "content": "salt is seasoning"},
                                                      {"role": "assistant", "content": "is it?"}],
                           llm=SimpleNamespace(query=lambda *a, **k: answer), _speaker="Jaspie")


def test_a_template_word_is_not_a_subject():
    assert brain.Brain._reflect_on_turns(_stub("about: salt vs. soup seasoning")) == ""
    assert brain.Brain._reflect_on_turns(_stub("topic: salt")) == ""
    assert noted.rows() == []


def test_a_real_subject_is_still_kept():
    out = brain.Brain._reflect_on_turns(_stub("Jaspie: argues that salt is seasoning, not an ingredient"))
    assert out.startswith("Kept, about Jaspie:")
    assert noted.rows()[-1]["about"] == "Jaspie" and noted.rows()[-1]["source"] == "reflection"
