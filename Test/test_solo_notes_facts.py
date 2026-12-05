"""ASTRA_SOLO_NOTES_FACTS (Wren, 20 Oct 2026): the blocked-step note and the wrap-up round text say what happened,
not what to do. Real receipts and notes from 20 Oct (Test/fixtures/solo_notes_20261020.json); memory_agent.run with a
mock model and isolated stores (as Test/test_solo_wrapup.py). No network, nothing of hers read or written."""
import json
import re
from pathlib import Path
from unittest.mock import Mock

import pytest

import solo_blocked
import solo_notes_facts as nf

FIX = json.loads((Path(__file__).parent / "fixtures" / "solo_notes_20261020.json").read_text(encoding="utf-8"))
TOOLS = ('finish_task', 'update_activity', 'set_activity_review', 'read_activity')
IMPERATIVE = re.compile(r"\b(rewrite|do not|don't|keep working|rather than|should|must|try|instead|end my own work|"
                        r"save a short|then call|look first)\b", re.I)


@pytest.fixture(autouse=True)
def _clean(monkeypatch, tmp_path):
    for k in ("ASTRA_SOLO_NOTES_FACTS", "ASTRA_SOLO_WRAPUP_SAVE", "ASTRA_SOLO_WRAPUP_ROUND", "ASTRA_SOLO_BLOCKED_NOTE",
              "ASTRA_SOLO_WRAPUP_REV", "ASTRA_SOLO_SELF_VIEW"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(solo_blocked, "PATH", tmp_path / "activity_blocked.json")
    canvas = tmp_path / "canvas.json"
    canvas.write_text(json.dumps({"open": True, "title": "Gradient_Threshold_Test_v5", "strokes": [{}] * 13}), encoding="utf-8")
    monkeypatch.setattr(nf, "_CANVAS", str(canvas))


def _book(tmp_path_note):
    solo_blocked.PATH.write_text(json.dumps(tmp_path_note), encoding="utf-8")


NOTE = FIX["notes"]["ea061d43-8924-4146-a3b9-1bb4bbc4d5a6"]


def test_off_annotate_is_the_old_note():
    _book({"a1": NOTE})
    choices = [{"id": "a1", "revision": NOTE["rev"]}]
    assert solo_blocked.annotate(choices) == 1
    assert choices[0]["blocked"] == solo_blocked._text(NOTE)
    assert choices[0]["blocked"]["ask"].startswith("This next step looks blocked. Rewrite next_step")


def test_on_annotate_is_facts(monkeypatch):
    monkeypatch.setenv("ASTRA_SOLO_NOTES_FACTS", "1")
    _book({"a1": NOTE})
    choices = [{"id": "a1", "revision": NOTE["rev"]}]
    assert solo_blocked.annotate(choices) == 1
    b = choices[0]["blocked"]
    assert set(b) == {"why", "facts"} and b["why"] == solo_blocked._text(NOTE)["why"]
    assert "gradient needs two or more colours" in b["why"]
    assert 'the form the tool gave: "gradient 0 0 400 100 green blue"' in b["facts"]
    assert 'a canvas is open now: "Gradient_Threshold_Test_v5" with 13 strokes, not saved' in b["facts"]
    assert not IMPERATIVE.search(b["facts"])


@pytest.mark.parametrize("error,form", [
    ("That stroke did not parse: gradient needs two or more colours, e.g. gradient 0 0 400 100 green blue [vertical", "gradient 0 0 400 100 green blue"),
    ("open needs the size first, then the title: open 256 256 Evening field (a size written 256x256, 256,256 or '256 256' also works).", "open 256 256 Evening field"),
    ("That stroke did not parse: fill needs a point x y inside the area, e.g. fill 50 50 skyblue", "fill 50 50 skyblue"),
    ("That stroke did not parse: 'clear' is a paint command of its own, not a stroke shape: use it as the command, not inside stroke", ""),
    ("That stroke did not parse: unknown shape 'shape=line'", ""),
])
def test_tool_form(error, form):
    assert nf.tool_form(error) == form


def test_no_canvas_said_plainly(monkeypatch):
    Path(nf._CANVAS).write_text(json.dumps({"open": False}), encoding="utf-8")
    assert "no canvas is open now" in nf.blocked(NOTE, "why")["facts"]


@pytest.mark.parametrize("i", [0, 1, 2])
def test_wrapup_text_is_facts(i):
    rec = [r for r in FIX["turns"][i]["receipts"] if not (isinstance(r.get("result"), dict) and r["result"].get("wrapup_round"))]
    for save in (False, True):
        t = nf.wrapup_text(rec, 8, TOOLS, save)
        assert "This is my last round of this turn: my 8 action rounds are used up." in t
        assert "only finish_task, update_activity, set_activity_review, read_activity run" in t
        assert not IMPERATIVE.search(t)
    assert 'canvas "Gradient Threshold Test v5" is open and not saved' in nf.wrapup_text(
        [r for r in FIX["turns"][2]["receipts"] if not (isinstance(r.get("result"), dict) and r["result"].get("wrapup_round"))], 8, TOOLS)
    assert 'painting "Gradient Threshold Test v4" saved' in nf.wrapup_text(FIX["turns"][2]["receipts"], 8, TOOLS)


# ---- memory_agent.run end to end (mock model), as test_solo_wrapup.py
WRAP = set(TOOLS)


def _run(monkeypatch, tmp_path):
    import activities, daily_tools, memory_agent  # noqa: E401,PLC0415
    monkeypatch.setattr(activities, "PATH", tmp_path / "activities.sqlite3")
    seen, systems, model = [], [], Mock()

    def choose(*a, **k):
        names = {t["function"]["name"] for t in k.get("tools") or []}
        seen.append(names)
        systems.append(json.dumps([a, {kk: vv for kk, vv in k.items() if kk != "tools"}], default=str))
        if names and names <= WRAP:
            return "", [{"id": "f", "function": {"name": "finish_task", "arguments": "{}"}}]
        return "", [{"id": "c", "function": {"name": "calculate", "arguments": json.dumps({"expression": "2*3"})}}]
    model.query_tools.side_effect = choose
    daily = {"schema": daily_tools.SCHEMA, "execute": daily_tools.execute, "autonomous": True, "selective_tools": True, "turn_id": "nf-test"}
    _, receipts = memory_agent.run(model, "Choose a small investigation.", max_rounds=2, daily=daily)
    return seen, systems, receipts


def test_memory_agent_off_old_text(monkeypatch, tmp_path):
    seen, systems, receipts = _run(monkeypatch, tmp_path)
    assert len(seen) == 3 and seen[-1] <= WRAP
    assert "I end my own work now" in systems[-1] and "This is my last round of this turn" not in systems[-1]


def test_memory_agent_on_facts_same_mechanics(monkeypatch, tmp_path):
    monkeypatch.setenv("ASTRA_SOLO_NOTES_FACTS", "1")
    seen, systems, receipts = _run(monkeypatch, tmp_path)
    assert len(seen) == 3 and seen[-1] <= WRAP and "finish_task" in seen[-1]       # same rounds, same wrap-up tools
    assert "This is my last round of this turn: my 2 action rounds are used up." in systems[-1]
    assert "I end my own work now" not in systems[-1]
    assert any(r.get("success") and (r.get("arguments") or {}).get("action") == "finish_task" for r in receipts)
