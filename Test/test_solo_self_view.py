"""ASTRA_SOLO_SELF_VIEW (Wren, 20 Oct 2026): my recent solo activity as facts, from the real night of 19-20 Oct
(Test/fixtures/solo_night_20261020.json). No model, no network, nothing of hers read or written."""
import json
import re
from pathlib import Path

import pytest

import solo_self_view as v

FIX = json.loads((Path(__file__).parent / "fixtures" / "solo_night_20261020.json").read_text(encoding="utf-8"))
TURNS = FIX["turns"]
SW = ("ASTRA_SOLO_SELF_VIEW", "ASTRA_SOLO_SELF_VIEW_HOURS", "ASTRA_SOLO_SELF_VIEW_TURNS", "ASTRA_SOLO_SELF_VIEW_CHARS")
NIGHT = [t for t in TURNS if t["at"] >= 1792469700]          # 20 Oct 05:15 BST on: the 27 turns after the restart


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    for k in SW:
        monkeypatch.delenv(k, raising=False)


@pytest.fixture
def project(tmp_path):
    p = tmp_path / "project.json"
    p.write_text(json.dumps(FIX["project"]), encoding="utf-8")
    import os
    os.utime(p, (FIX["project_mtime"], FIX["project_mtime"]))
    return str(p)


def before(k):
    """What the journal held when the k-th night turn (1-based) began, newest first."""
    now = NIGHT[k - 1]["at"] - 1
    return [t for t in sorted(TURNS, key=lambda t: -t["at"]) if t["at"] < now], now


def test_fixture_is_the_night():
    assert len(NIGHT) == 27


def test_off_is_nothing(monkeypatch):
    assert v.on() is False
    assert v.for_prompt() == ""


def test_off_daily_agenda_reads_nothing(monkeypatch):
    src = (Path(v.__file__).parent / "daily_agenda.py").read_text(encoding="utf-8")
    i = src.index("ASTRA_SOLO_SELF_VIEW', '0').strip() == '1'")
    assert "import solo_self_view" in src[i:i + 900] and src.count("solo_self_view") == 3


@pytest.mark.parametrize("a,b", [("Gradient_Threshold_Test_v4", "Gradient Threshold Test v5"),
                                 ("Green_to_Blue_Gradient_Test", "Green_to_Blue_Gradient_Test_v2"),
                                 ("Testing Subtle Green→Blue Gradient Thresholds", "Gradient_Threshold_Test_v3")])
def test_versions_group(a, b):
    assert v.similar(a, b)


def test_unrelated_titles_do_not_group():
    assert not v.similar("Gradient_Threshold_Test_v4", "Menger sponge depth 3")
    assert not v.similar("Koch curve safeguards", "Green to Blue Gradient Test")


def test_turn_27_facts(project):
    turns, now = before(27)
    f = v.facts(turns, now)
    assert f["turns"] == 30 and f["same"]["turns"] == 27
    assert len(f["saved"]) == 8 and f["open_now"][0] == "Gradient Threshold Test v5"
    assert f["ran_out"] == 30
    assert f["failed"] == 17
    b = v.block(turns, now, project)
    assert "27 of 30 turns" in b and "8 painting(s) saved" in b and "30 of 30 turns reached the 8-action-round limit" in b
    assert "'clear' is a paint command of its own" in b and "AttributeError: 'list' object has no attribute 'reshape'" in b
    assert "last result 19 Oct 21:30" in b


@pytest.mark.parametrize("k", [5, 10, 27])
def test_block_is_facts_and_short(k, project):
    turns, now = before(k)
    b = v.block(turns, now, project)
    assert b.startswith("\nMY RECENT SOLO ACTIVITY") and len(b) <= 1000
    assert len(b.strip().splitlines()) <= 7
    own = re.sub(r'"[^"]*"|`[^`]*`', "", b)              # my own wording only: titles and the tools' error text are quoted
    assert not re.search(r"\b(you|your|should|must|need to|try|consider|instead|better|avoid|don't|do not)\b", own, re.I)


def test_cap(monkeypatch, project):
    monkeypatch.setenv("ASTRA_SOLO_SELF_VIEW_CHARS", "400")
    turns, now = before(27)
    assert len(v.block(turns, now, project)) <= 400


def test_nothing_notable_is_empty(project):
    turns, now = before(27)
    calm = [dict(t, receipts=[{"success": True, "tool_arguments": {"command": "open", "args": ["256", "256", f"Piece {name}"]},
                               "call": {"name": "paint"}, "result": {"text": f"Canvas open: 256x256, white, titled 'Piece {name}'."}}])
            for t, name in zip(turns[:3], ("Harbour", "Menger sponge", "Koch curve"))]
    assert v.block(calm, now, project) == ""


def test_window_hours(monkeypatch, project):
    monkeypatch.setenv("ASTRA_SOLO_SELF_VIEW_HOURS", "1")
    turns, now = before(27)
    assert v.facts(turns, now)["turns"] <= 11


def test_for_prompt_reads_journal(monkeypatch, project):
    import sys, types
    rows = sorted(TURNS, key=lambda t: -t["at"])
    monkeypatch.setitem(sys.modules, "turn_journal", types.SimpleNamespace(
        recent_by_origin=lambda origin, limit: [r for r in rows if r["origin"] == origin][:limit]))
    monkeypatch.setenv("ASTRA_SOLO_SELF_VIEW", "1")
    out = v.for_prompt(NIGHT[-1]["at"] + 60)
    assert "MY RECENT SOLO ACTIVITY" in out
