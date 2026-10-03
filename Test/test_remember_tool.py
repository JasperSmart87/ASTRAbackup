"""A2: what she knows of a person reaches her, and she can keep one thing.

Neuro-sama's long-term memory is selective: the model decides what to keep,
and what is kept lasts. Astra recorded everything and asked herself
nothing; people.biography() held a rich profile that no prompt ever read;
the people book answered with counts. Now: the people book returns the
biography for a known name; `remember(about, fact)` keeps one thing where
it belongs (a known person -> the people book, source "chosen"; anything
else -> the noted book); the noted book is on the shelf; a one-line digest
about who is talking can ride under the speaker line.

conftest isolates people.json and noted.jsonl, so nothing here touches
what she knows about anyone real.
"""
from __future__ import annotations

import inspect
import os
import sys
import threading

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

noted = pytest.importorskip("noted")
people = pytest.importorskip("people")
lookup = pytest.importorskip("lookup")


@pytest.fixture(autouse=True)
def _clean_books():
    """Each test starts with an empty people book and an empty noted book
    (the isolated ones)."""
    for p in (people.STATE_PATH, noted.PATH):
        try:
            os.remove(p)
        except OSError:
            pass
    yield


def test_a_keeping_about_a_known_person_goes_to_the_people_book():
    people.spoke("Jasper")
    out = noted.keep("Jasper", "takes his coffee black", speaker="Jasper")
    assert out.startswith("Kept, about Jasper:") and "people book" in out
    facts = people._load()["Jasper"]["facts"]
    assert facts[-1]["text"] == "takes his coffee black"
    assert facts[-1]["source"] == "chosen"
    assert noted.rows() == [], "not duplicated into the noted book"


def test_a_keeping_about_a_topic_goes_to_the_noted_book():
    out = noted.keep("coffee", "the moka pot takes four minutes", speaker="Jasper")
    assert out.startswith("Kept, about coffee:") and "noted book" in out
    rows = noted.rows()
    assert len(rows) == 1
    assert rows[0]["about"] == "coffee" and rows[0]["speaker"] == "Jasper"
    assert rows[0]["source"] == "chosen"


def test_the_same_keeping_twice_is_kept_once():
    noted.keep("coffee", "the moka pot takes four minutes")
    out = noted.keep("Coffee", "the moka pot takes four minutes")
    assert out.startswith("I already had that")
    assert len(noted.rows()) == 1


def test_a_first_word_that_is_a_name_still_reaches_the_person():
    people.spoke("Jasper")
    out = noted.keep("Jasper coffee", "black, no sugar")
    assert "people book" in out
    assert people._load()["Jasper"]["facts"][-1]["text"] == "black, no sugar"


def test_nothing_to_keep_is_said_plainly():
    out = noted.keep("", "something")
    assert out.startswith("I need both")
    assert noted.rows() == []


def test_the_noted_book_is_on_the_shelf():
    noted.keep("coffee", "the moka pot takes four minutes")
    noted.keep("the garden", "the fig has fruited")
    assert "noted" in lookup.BOOKS
    res = lookup.look("book=noted | about=coffee | limit=3")
    assert res.outcome == "HIT", str(res)
    assert "coffee: the moka pot takes four minutes" in str(res)
    assert "fig" not in str(res)
    miss = lookup.look("book=noted | about=violins | limit=3")
    assert miss.outcome == "MISS"


def test_the_people_book_returns_the_biography_for_a_known_name():
    people.spoke("Jasper")
    people.note_fact("Jasper", "takes his coffee black", source="chosen")
    people.set_conversation_gist("Jasper", "the fig tree and the moka pot")
    res = lookup.look("book=people | about=Jasper | limit=3")
    assert res.outcome == "HIT", str(res)
    s = str(res)
    assert "Jasper -- known since" in s
    assert "takes his coffee black" in s
    assert "last conversation" in s and "moka pot" in s
    assert "thing(s) noted" not in s, "the counts line is for no subject"


def test_the_people_book_narrows_the_facts_by_the_rest_of_the_subject():
    people.spoke("Jasper")
    people.note_fact("Jasper", "takes his coffee black", source="chosen")
    people.note_fact("Jasper", "walks the dog at seven", source="chosen")
    s = str(lookup.look("book=people | about=Jasper coffee | limit=3"))
    assert "coffee black" in s and "walks the dog" not in s


def test_with_no_subject_the_people_book_still_counts():
    people.spoke("Jasper")
    s = str(lookup.look("book=people | limit=3"))
    assert "known since" not in s


def test_the_digest_line_is_one_capped_line():
    people.spoke("Jasper")
    people.set_conversation_gist("Jasper", "the fig tree and the moka pot")
    line = people.digest_line("Jasper", cap=240)
    assert line.startswith("About them: known since ")
    assert "last spoke just now" in line
    assert "last we talked about: the fig tree and the moka pot" in line
    assert "\n" not in line and len(line) <= 240
    assert people.digest_line("Nobody") == ""


def test_known_names_by_kind():
    people.spoke("Jasper")
    people.set_kind("Claude", "agent")
    assert people.known_names() == ["Claude", "Jasper"]
    assert people.known_names(kinds=("agent",)) == ["Claude"]
    assert people.known_names(kinds=("person",)) == ["Jasper"]


def test_the_speaker_line_carries_the_digest_only_with_the_flag(monkeypatch):
    brain_mod = pytest.importorskip("brain")
    people.spoke("Zed")
    people.set_conversation_gist("Zed", "the moka pot")
    b = brain_mod.Brain.__new__(brain_mod.Brain)
    b._history_lock = threading.Lock()
    b.conversation_history = []
    b._speaker, b._speaker_how = "Zed", "said so"
    monkeypatch.setenv("ASTRA_SPEAKER_DIGEST", "1")
    on = b._speaker_line()
    assert on.splitlines()[0] == "Talking to me: Zed (said so)"
    assert "About them: known since" in on and "the moka pot" in on
    monkeypatch.setenv("ASTRA_SPEAKER_DIGEST", "0")
    assert "About them" not in b._speaker_line()


def test_the_registry_offers_remember_behind_the_flag_and_it_changes_things():
    """Source-checked the way test_brush_ask checks paint."""
    brain_mod = pytest.importorskip("brain")
    src = inspect.getsource(brain_mod.Brain._build_registry)
    assert '_add("remember"' in src
    assert 'ASTRA_REMEMBER_TOOL' in src
    # the window opens at the flag check, where _remember is defined
    seg = src[src.index('ASTRA_REMEMBER_TOOL'):][:2000]   # the identity-claim gate sits before the schema
    assert "doing=True" in seg, "[DID] must say CHANGED, not read"
    assert '"about": {"required": True' in seg and '"fact": {"required": True' in seg
    assert "_nt.keep(" in seg or "noted.keep(" in seg


def test_the_probe_block_reads_the_noted_book():
    brain_mod = pytest.importorskip("brain")
    src = inspect.getsource(brain_mod.Brain._build_memory_probe_block)
    assert "noted" in src and "THINGS I CHOSE TO KEEP" in src
    hints = dict(brain_mod.Brain._BOOK_HINTS)
    assert "noted" in hints and "you remembered" in hints["noted"]
