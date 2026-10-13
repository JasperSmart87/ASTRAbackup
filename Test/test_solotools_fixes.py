"""2026-10-13 solo-tool repairs: brush number lists + honest count, web spelling both
ways, page-anchored quotes. Each switch at 0 must behave as before."""
import os
import sys
import pathlib

HERE = pathlib.Path(__file__).resolve().parent
for p in (HERE, HERE.parent, HERE.parent / "astra_tools"):
    if (p / "brush.py").exists() and str(p) not in sys.path:
        sys.path.insert(0, str(p))

import pytest
import brush
import web_answer as w

PAGE = ("Nakagaki studied Physarum's \u201cintelligence\u201d, a word that biologists invoke carefully. "
        "After the maze experiment, he said: \u201cI thought we\u2019d have to rewrite the dictionary.\u201d "
        "Others have since justified the use of the word \u201cintelligence\u201d, as well as other fraught "
        "ones such as \u201clearning\u201d and \u201cmemory\u201d, in describing Physarum. Which position is right?")
RETYPED = ("\u2018I thought we\u2019d have to rewrite the dictionary.\u2019 After the maze experiment, Toshiyuki "
           "Nakagaki said: \u2018I thought we\u2019d have to rewrite the dictionary.\u2019 Others have since justified "
           "the use of the word \u2018intelligence,\u2019 as well as other fraught ones such as \u2018learning\u2019.")


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    for k in ("ASTRA_BRUSH_NUMBER_LISTS", "ASTRA_BRUSH_HONEST_COUNT", "ASTRA_WEB_SPELLING_BOTH",
              "ASTRA_WEB_QUOTE_ANCHOR", "ASTRA_WEB_PICKER_LOG"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("ASTRA_WEB_PICKER_LOG", "0")


def test_rect_list_args_parse():
    r = brush._parse_stroke(["rect", "[0, 0], [64, 64]", "#FF5733"])
    assert r["args"] == [0, 0, 64, 64] and r["colour"] == "#FF5733"


def test_semicolon_list_too_long_is_refused_not_trimmed():
    with pytest.raises(ValueError, match="My list gave 8 numbers"):
        brush._parse_stroke(["curve", "[16, 32; 32, 20; 40, 50; 48, 32]", "#33A1FF"])


def test_honest_count():
    with pytest.raises(ValueError, match="I gave 4 numbers and 2 other words"):
        brush._parse_stroke(["curve", "[32, 32, 96, 32]", "#33A1FF", "thin"])


def test_brush_switches_off_old(monkeypatch):
    monkeypatch.setenv("ASTRA_BRUSH_NUMBER_LISTS", "0")
    monkeypatch.setenv("ASTRA_BRUSH_HONEST_COUNT", "0")
    with pytest.raises(ValueError, match=r"I gave 2\."):
        brush._parse_stroke(["rect", "[0, 0], [64, 64]", "#FF5733"])
    with pytest.raises(ValueError, match=r"I gave 6\."):
        brush._parse_stroke(["curve", "[32, 32, 96, 32]", "#33A1FF", "thin"])


def test_plain_numbers_unchanged():
    r = brush._parse_stroke(["line", "10", "20", "30", "40", "red", "2"])
    assert r["args"] == [10, 20, 30, 40] and r["width"] == 2


def test_spelling_both_ways(monkeypatch):
    import re
    assert re.search(w._word_pattern("mold"), "slime moulds")
    assert re.search(w._word_pattern("mould"), "slime molds")
    monkeypatch.setenv("ASTRA_WEB_SPELLING_BOTH", "0")
    assert not re.search(w._word_pattern("mold"), "slime moulds")


class _LLM:
    def __init__(self, quotes):
        self.quotes = quotes

    def query(self, *a, **k):
        import json
        return json.dumps({"excerpts": [{"source": 0, "quote": q} for q in self.quotes]})


def test_anchor_shows_page_text_only():
    pages = [{"final_url": "https://example.org/a", "text": PAGE}]
    out = w.answer(_LLM([RETYPED, "slime moulds dream of electric sheep in every lab at night"]),
                   "what makes slime mould intelligent", pages)
    assert out.startswith("The pages I read say:")
    shown = out.split("\n")[2][2:]
    assert shown in PAGE and "Toshiyuki" not in out and "electric sheep" not in out


def test_anchor_off_is_old(monkeypatch):
    monkeypatch.setenv("ASTRA_WEB_QUOTE_ANCHOR", "0")
    pages = [{"final_url": "https://example.org/a", "text": PAGE}]
    out = w.answer(_LLM([RETYPED]), "what makes slime mould intelligent", pages)
    assert not out.startswith("The pages I read say:")


def test_exact_quote_still_exact():
    pages = [{"final_url": "https://example.org/a", "text": PAGE}]
    out = w.answer(_LLM(["Which position is right?"]), "slime mould", pages)
    assert "> Which position is right?" in out
