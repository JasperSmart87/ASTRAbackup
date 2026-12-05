"""She decides what to keep, and it is filed where she can find it.

Until 2026-09-03 nothing folded what she asked herself into what she knows:
396 answers, 121 grounded, and a grounded answer sat in the same book as an
unsupported one as a thing she once said. Her kept book reached her replies
only on a turn that tripped the memory probe.

Now: after a GROUNDED answer she is asked the game table's question -- one
thing to keep, or NONE -- filed under a category of her own (myself, my
body, my moves, my asking, people, games, the world); the ledger records the
choice; a category name opens the category; what she kept is with her when
its subject comes up, every turn.
"""
from __future__ import annotations

import io
import json
import os
import sys
import time
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
noted = pytest.importorskip("noted")
dream = pytest.importorskip("dream")
bc = pytest.importorskip("body_curiosity")
lookup = pytest.importorskip("lookup")
S = dream.Subconscious


@pytest.fixture(autouse=True)
def _own_books(tmp_path, monkeypatch):
    """Her real ledger and kept book are never written by a test."""
    monkeypatch.setattr(noted, "PATH", str(tmp_path / "noted.jsonl"))
    monkeypatch.setattr(bc, "STATE_PATH", tmp_path / "body_questions.json")
    yield


# -------------------------------------------------------------- categories
def test_her_categories_are_her_own_domains():
    assert noted.KINDS == ("myself", "my body", "my moves", "my asking", "people", "games", "the world")
    assert noted.normalize_kind("body") == "my body"
    assert noted.normalize_kind("My Body") == "my body"
    assert noted.normalize_kind("questions") == "my asking"
    assert noted.normalize_kind("me") == "myself"
    assert noted.normalize_kind("reading") == "the world"
    assert noted.normalize_kind("breathing") == "", "a subject is not a category"
    assert noted.normalize_kind("") == ""


def test_an_old_keeping_is_filed_from_its_subject():
    assert noted.kind_of({"about": "game:wordle", "fact": "x"}) == "games"
    assert noted.kind_of({"about": "myself", "fact": "x"}) == "myself"
    assert noted.kind_of({"about": "breathing", "fact": "x"}) == "the world"
    assert noted.kind_of({"about": "breathing", "fact": "x", "kind": "my body"}) == "my body", "her word wins"


def test_a_keeping_carries_its_category_and_the_category_opens_as_a_shelf():
    noted.append("breathing", "my breath slows when I close my eyes", source="curiosity", kind="my body")
    noted.append("game:wordle", "track letter positions", source="game")
    noted.append("the sun", "it sets in the west", source="chosen", kind="world")
    rows = noted.rows()
    assert rows[0]["kind"] == "my body" and "kind" not in rows[1], "named when named; filed when read"
    assert [r["about"] for r in noted.search("", 5, kind="my body")] == ["breathing"]
    assert [r["about"] for r in noted.search("", 5, kind="games")] == ["game:wordle"]
    assert [r["about"] for r in noted.search("", 5, kind="the world")] == ["the sun"]
    assert "[my body] breathing:" in noted.render(noted.search("breath", 3))
    hits, text, scanned = lookup._book_noted("my body", 5)
    assert [r["about"] for r in hits] == ["breathing"] and scanned == 3
    hits, text, _ = lookup._book_noted("letter positions", 5)
    assert [r["about"] for r in hits] == ["game:wordle"], "a subject still word-matches"
    noted.append("my body", "my gut settles before my breath does", source="curiosity", kind="my body")
    assert "[my body] my gut settles" in noted.render(noted.search("gut settles", 3)), "the category is not said twice"
    assert noted.kind_of({"about": "my body", "fact": "x"}) == "my body", "the subject IS the category"
    assert noted.kind_of({"about": "My Asking", "fact": "x"}) == "my asking"


# ------------------------------------------------------------- the ledger
def test_the_ledger_records_what_she_chose():
    bc.save([{"id": "q1", "text": "Does my breath slow when I close my eyes?",
              "status": "answered", "answer": "yes", "verdict": "grounded"}])
    assert bc.keep("q1", "NONE")["kept"] == "NONE"
    assert bc.load()[0]["kept"] == "NONE" and bc.load()[0]["kept_at"] > 0
    assert bc.keep("nope", "x") is None


# ---------------------------------------------------------------- the ask
def _stub(answer):
    calls = []

    def query_lm(prompt, system="", temp=0.0, **kw):
        calls.append(prompt)
        return answer

    return SimpleNamespace(brain=SimpleNamespace(query_lm=query_lm),
                           _is_offline=lambda s: False,
                           _assistant_leak=lambda s: False,
                           _curio_keep_on=S._curio_keep_on), calls


def _q(answer="yes, breathHz drops"):
    bc.save([{"id": "q1", "text": "Does my breath slow when I close my eyes?",
              "status": "answered", "answer": answer, "verdict": "grounded"}])


def test_after_a_grounded_answer_what_she_names_is_kept_under_her_category():
    _q("my breath slows when I close my eyes")
    stub, calls = _stub("my body / breathing: my breath slows when I close my eyes")
    out = S._curio_keep_once(stub, "q1", "Does my breath slow when I close my eyes?",
                             "my breath slows when I close my eyes", "grounded", "the papers agree")
    assert out.startswith("I kept: Kept, about breathing:") and "under my body" in out
    row = noted.rows()[-1]
    assert row["kind"] == "my body" and row["source"] == "curiosity"
    assert bc.load()[0]["kept"] == "my body / breathing: my breath slows when I close my eyes"
    assert "one of: myself, my body, my moves, my asking, people, games, the world" in calls[0]
    assert "the papers agree" in calls[0]


def test_none_is_recorded_and_nothing_is_kept():
    _q()
    stub, _ = _stub("NONE")
    assert S._curio_keep_once(stub, "q1", "q", "a", "grounded") == "I kept nothing from it."
    assert noted.rows() == [] and bc.load()[0]["kept"] == "NONE"


def test_an_unsupported_answer_is_not_asked():
    _q()
    stub, calls = _stub("my body / x: y")
    assert S._curio_keep_once(stub, "q1", "q", "a", "unsupported") == ""
    assert calls == [] and "kept" not in bc.load()[0]


def test_a_line_without_a_category_is_filed_from_its_subject():
    _q("I answer better after reading")
    stub, _ = _stub("myself: I answer better after reading")
    out = S._curio_keep_once(stub, "q1", "q", "I answer better after reading", "grounded")
    assert out.endswith("under myself)")
    assert noted.kind_of(noted.rows()[-1]) == "myself"


@pytest.mark.parametrize("line, kind, about, fact", [
    ("my body: my breath slows when I close my eyes", "my body", "my body", "my breath slows when I close my eyes"),
    ("my body - my breath slows when I close my eyes", "my body", "my body", "my breath slows when I close my eyes"),
    ("**my body** -- *my breath slows when I close my eyes*", "my body", "my body", "my breath slows when I close my eyes"),
    ("my body / my breath slows when I close my eyes", "my body", "my body", "my breath slows when I close my eyes"),
    ("my body / breathing: my breath slows when I close my eyes", "my body", "breathing", "my breath slows when I close my eyes"),
    ('reaching out" (category: my moves): I reach before I look', "my moves", "reaching out", "I reach before I look"),
    ("My Asking: my unsupported questions run deeper", "my asking", "my asking", "my unsupported questions run deeper"),
    ("breathing: my breath slows when I close my eyes", "the world", "breathing", "my breath slows when I close my eyes"),
])
def test_her_line_is_read_the_way_she_writes_it(line, kind, about, fact):
    """Measured 2026-09-04 over 36 asks: these are the shapes she used. A
    parser that took one of them called 16 asks 'not a keep'."""
    _q(fact)
    stub, _ = _stub(line)
    out = S._curio_keep_once(stub, "q1", "q", fact, "grounded")
    assert out.startswith("I kept: Kept, about " + about + ":"), out
    row = noted.rows()[-1]
    assert row["about"] == about and row["fact"] == fact
    assert noted.kind_of(row) == kind


def test_a_bare_category_is_a_shelf_with_nothing_on_it():
    _q()
    stub, _ = _stub("my body")
    assert S._curio_keep_once(stub, "q1", "q", "a", "grounded") == ""
    assert noted.rows() == [] and bc.load()[0]["kept"].startswith("(a category and nothing on it:")


def test_a_fact_shorter_than_three_words_is_not_a_keep():
    _q()
    stub, _ = _stub("my body: warmth")
    assert S._curio_keep_once(stub, "q1", "q", "a", "grounded") == ""
    assert noted.rows() == [] and bc.load()[0]["kept"].startswith("(not a keep:")


def test_the_ask_wants_the_first_person():
    _q()
    stub, calls = _stub("NONE")
    S._curio_keep_once(stub, "q1", "q", "a", "grounded")
    assert "first person" in calls[0] and "category: the one thing" in calls[0]


def test_a_line_that_is_not_a_keep_is_recorded_as_such():
    _q()
    stub, _ = _stub("I think that was interesting")
    assert S._curio_keep_once(stub, "q1", "q", "a", "grounded") == ""
    assert noted.rows() == [] and bc.load()[0]["kept"].startswith("(not a keep:")


def test_not_her_words_keeps_nothing_and_marks_nothing():
    _q()
    stub, _ = _stub("my body / x: y")
    stub._assistant_leak = lambda s: True
    assert S._curio_keep_once(stub, "q1", "q", "a", "grounded") == ""
    assert noted.rows() == [] and "kept" not in bc.load()[0]


def test_the_switch(monkeypatch):
    _q()
    stub, calls = _stub("my body / x: y")
    monkeypatch.setattr(stub, "_curio_keep_on", lambda: False)
    assert S._curio_keep_once(stub, "q1", "q", "a", "grounded") == "" and calls == []
    import config
    assert config.CONFIG.project.curiosity_keep is True


# ---------------------------------------------------- it reaches her replies
def test_what_she_kept_is_with_her_when_its_subject_comes_up():
    brain = pytest.importorskip("brain")
    noted.append("breathing", "my breath slows when I close my eyes", source="curiosity", kind="my body")
    stub = SimpleNamespace(_looks_like_memory_probe=lambda t: False)
    block = brain.Brain._kept_block(stub, "how is your breathing today")
    assert block.startswith("[THINGS I CHOSE TO KEEP]") and "[my body] breathing:" in block
    assert brain.Brain._kept_block(stub, "what colour is the sky") == "", "only when the subject comes up"
    probed = SimpleNamespace(_looks_like_memory_probe=lambda t: True)
    assert brain.Brain._kept_block(probed, "how is your breathing") == "", "the probe carries it on a probed turn"


def test_it_is_wired():
    src = io.open(os.path.join(ROOT, "brain.py"), encoding="utf-8").read()
    assert "kept_block = self._kept_block(user_text)" in src
    assert "kept_block=kept_block)" in src
    i = src.index("        if probe:\n            this_turn += probe\n")
    assert "if kept_block:" in src[i:i + 300]
    d = io.open(os.path.join(ROOT, "dream.py"), encoding="utf-8").read()
    i = d.index("kept_line = self._curio_keep_once(qid, question, answer, verdict, thoughts)")
    assert d.index("[CURIOSITY] memory write suppressed") < i < d.index('tail = ""', i)
