"""Package 20261020-2000-temp-autosave-tests (Wren; Jasper 19:55 BST). CPU only, temp stores, no model.

ASTRA_SOLO_TEMP, ASTRA_PAINT_AUTOSAVE_ON_SHUTDOWN, ASTRA_DRAFT_NOTEBOOK_LINK, ASTRA_ASK_COUNT_OPEN_ONLY,
ASTRA_PAINT_FINITE_GUARD, ASTRA_WATCH_PLATFORM_NOT_TITLE, ASTRA_INTERESTS_EVIDENCE_WORDING."""
import json
import sqlite3
import time

import pytest

pytest.importorskip("PIL")

import activities
import draft_link
import paint_autosave
import solo_choice
import solo_variety
from astra_tools import brush


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    d = tmp_path / "brush"
    d.mkdir()
    monkeypatch.setattr(brush, "_DIR", str(d))
    monkeypatch.setattr(brush, "_STATE", str(d / "canvas.json"))
    monkeypatch.setattr(brush, "_PNG", str(d / "canvas.png"))
    monkeypatch.setattr(brush, "_SAVED", str(d / "paintings"))
    monkeypatch.setattr(brush, "_look", lambda st, img=None: "(eyes are not used in tests)")
    try:
        import canvas_state as cs
        monkeypatch.setattr(cs, "_DIR", str(d))
        monkeypatch.setattr(cs, "_STATE", str(d / "canvas_state.json"))
    except Exception:  # noqa: BLE001
        pass
    try:
        import brush_predictor as bp
        monkeypatch.setattr(bp, "_DIR", str(d))
        monkeypatch.setattr(bp, "_MODEL", str(d / "predictor.joblib"))
        monkeypatch.setattr(bp, "_LOCK", str(d / "predictor.lock"))
        monkeypatch.setattr(bp, "_LOG", str(d / "sensorimotor.jsonl"))
    except Exception:  # noqa: BLE001
        pass
    monkeypatch.setattr(paint_autosave, "STATE", str(tmp_path / "paint_drafts.json"))
    monkeypatch.setattr(draft_link, "LINKS", str(tmp_path / "draft_links.json"))
    monkeypatch.setattr(activities, "PATH", tmp_path / "activities.sqlite3")
    monkeypatch.setattr(activities, "PARK_PATH", tmp_path / "activity_park.json")
    for k in ("ASTRA_PAINT_AUTOSAVE_ON_SHUTDOWN", "ASTRA_DRAFT_NOTEBOOK_LINK", "ASTRA_ACTIVITY_CHECK"):
        monkeypatch.delenv(k, raising=False)
    return d


def _canvas(title="evening study"):
    brush.cmd_open(["96", "96", title])
    brush.cmd_stroke(["dot", "48", "48", "10", "navy"])
    return brush._load()


# ---- ASTRA_SOLO_TEMP ----
def test_solo_temp_wrapper_sets_point_three_only_where_temp_was_zero(monkeypatch):
    seen = []

    class Fake:
        cfg = "cfg"

        def query_tools(self, *a, **k):
            seen.append(k.get("temp"))
            return "", []
    monkeypatch.setenv("ASTRA_SOLO_TEMP", "0.3")
    assert solo_variety.on("ASTRA_SOLO_TEMP") and solo_variety.solo_temp() == 0.3
    w = solo_variety.with_temp(Fake())
    w.query_tools("x", temp=0)
    w.query_tools("x", temp=0.7)
    assert seen == [0.3, 0.7] and w.cfg == "cfg"
    assert solo_variety.with_temp(w) is w
    monkeypatch.setenv("ASTRA_SOLO_TEMP", "0")
    assert not solo_variety.on("ASTRA_SOLO_TEMP")


# ---- ASTRA_PAINT_AUTOSAVE_ON_SHUTDOWN ----
def test_shutdown_draft_is_off_by_default_and_on_keeps_the_canvas(sandbox, monkeypatch):
    monkeypatch.setenv('ASTRA_PAINT_AUTOSAVE_FACTS', '0')   # P4 (22 Oct 2026): this test pins the wording before P4
    st = _canvas()
    assert paint_autosave.on_shutdown() == ""
    monkeypatch.setenv("ASTRA_PAINT_AUTOSAVE_ON_SHUTDOWN", "1")
    before = (sandbox / "canvas.json").read_bytes()
    path = paint_autosave.on_shutdown()
    assert path and path.startswith(str(sandbox / "drafts")) and path.endswith(".png")
    assert (sandbox / "canvas.json").read_bytes() == before            # canvas untouched, still open
    assert not (sandbox / "paintings").exists() or not list((sandbox / "paintings").iterdir())
    fact = paint_autosave.next_fact()
    assert "shut down" in fact and "not saved by me as a finished piece" in fact and path in fact
    assert fact.count("\n") == 1                                       # one line
    assert paint_autosave.next_fact() == ""                            # shown once
    assert st["open"]


def test_shutdown_draft_without_strokes_writes_nothing(sandbox, monkeypatch):
    monkeypatch.setenv("ASTRA_PAINT_AUTOSAVE_ON_SHUTDOWN", "1")
    brush.cmd_open(["96", "96", "blank"])
    assert paint_autosave.on_shutdown() == ""


# ---- ASTRA_DRAFT_NOTEBOOK_LINK ----
def _paint_turn(aid):
    return [{"arguments": {"action": "paint"}, "success": True},
            {"arguments": {"action": "update_activity"}, "tool_arguments": {"identity": aid}, "success": True}]


def test_link_appends_one_fact_and_keeps_park_and_unchanged_counts(sandbox, monkeypatch):
    monkeypatch.setenv("ASTRA_DRAFT_NOTEBOOK_LINK", "1")
    item = activities.create("Evening study", "Paint", notebook="My first note.\nSecond line.")
    _canvas()
    activities.note_offered([item])
    activities.note_offered([item])
    path = paint_autosave.after_turn(focal=None, receipts=_paint_turn(item["id"]))
    after = activities.get(item["id"])
    assert after["revision"] == item["revision"] + 1
    assert after["notebook"].startswith("My first note.\nSecond line.\n")   # append only
    added = after["notebook"][len("My first note.\nSecond line.\n"):]
    assert path in added and "Not saved by me as a finished piece" in added and "\n" not in added
    book = activities.park_book()[item["id"]]
    assert book["rev"] == after["revision"] and book["offers"] == 2        # the link did not reset the offer count
    assert draft_link.canonical(item["id"], after["revision"]) == item["revision"]
    turns = [{"kind": "cont", "ref": item["id"], "rev": item["revision"]}] * 3
    assert solo_choice.unchanged(after, turns) == 3                         # a link is not progress
    monkeypatch.setenv("ASTRA_DRAFT_NOTEBOOK_LINK", "0")
    assert solo_choice.unchanged(after, turns) == 0                         # switch off: as before
    monkeypatch.setenv("ASTRA_DRAFT_NOTEBOOK_LINK", "1")
    time.sleep(0.01)
    paint_autosave.after_turn(focal=None, receipts=_paint_turn(item["id"]))   # same strokes: no second line
    assert activities.get(item["id"])["revision"] == after["revision"]


def test_a_real_edit_after_a_link_still_counts(sandbox, monkeypatch):
    monkeypatch.setenv("ASTRA_DRAFT_NOTEBOOK_LINK", "1")
    item = activities.create("Study", "Paint", notebook="n")
    _canvas()
    paint_autosave.after_turn(focal=None, receipts=_paint_turn(item["id"]))
    linked = activities.get(item["id"])
    mine = activities.change(item["id"], linked["revision"], "save", notebook=linked["notebook"] + "\nmy own edit")
    turns = [{"kind": "cont", "ref": item["id"], "rev": item["revision"]}]
    assert solo_choice.unchanged(mine, turns) == 0


def test_no_link_for_a_completed_activity_or_a_turn_that_did_not_paint(sandbox, monkeypatch):
    monkeypatch.setenv("ASTRA_DRAFT_NOTEBOOK_LINK", "1")
    done = activities.create("Done one", "Paint", notebook="n")
    done = activities.change(done["id"], 1, "finish", outcome="finished")
    _canvas()
    paint_autosave.after_turn(focal=None, receipts=_paint_turn(done["id"]))
    assert activities.get(done["id"])["revision"] == done["revision"]
    other = activities.create("Other", "Read", notebook="n")
    assert draft_link.activity_for_turn({"kind": "activity", "ref": other["id"]},
                                        [{"arguments": {"action": "read_memory"}, "success": True}]) is None
    assert draft_link.activity_for_turn({"kind": "activity", "ref": other["id"]},
                                        [{"arguments": {"action": "paint"}, "success": True}]) == other["id"]


def test_link_off_writes_no_notebook(sandbox, monkeypatch):
    item = activities.create("Study", "Paint", notebook="n")
    monkeypatch.setenv("ASTRA_PAINT_AUTOSAVE_ON_SHUTDOWN", "1")
    _canvas()
    paint_autosave.after_turn(focal=None, receipts=_paint_turn(item["id"]))
    paint_autosave.on_shutdown()
    assert activities.get(item["id"])["revision"] == item["revision"]


# ---- ASTRA_ASK_COUNT_OPEN_ONLY ----
def _ledger(path, asks):
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE events (seq INTEGER PRIMARY KEY, dedup_key TEXT UNIQUE, data TEXT)")
    for i, (eid, payload) in enumerate(asks):
        db.execute("INSERT INTO events (dedup_key, data) VALUES (?, ?)",
                   (f"tl-moment:ask:{i}", json.dumps({"event_type": "moment", "event_id": eid, "payload": payload})))
    db.commit()
    db.close()


def test_ask_count_open_only(tmp_path, monkeypatch):
    import continuity_ledger
    now = time.time()
    (tmp_path / "notes_to_jasper.txt").write_text(
        "[2026-10-16 10:00] [ASK q:aaaa1111] first?\n[2026-10-17 10:00] [ASK q:bbbb2222] second?\n", encoding="utf-8")
    monkeypatch.setattr(solo_variety, "ROOT", tmp_path)
    led = tmp_path / "ledger.sqlite3"
    _ledger(led, [("a1", {"kind": "ask", "outcome": "pending", "at": now - 100, "refs": {"question": "first?"}}),
                  ("b2", {"kind": "ask", "outcome": "pending", "at": now - 50, "refs": {"question": "second?"}}),
                  ("r1", {"kind": "ask", "outcome": "resolved", "at": now - 10, "refs": {"target": "a1"}})])
    monkeypatch.setattr(continuity_ledger, "PATH", led)
    monkeypatch.delenv("ASTRA_ASK_COUNT_OPEN_ONLY", raising=False)
    assert "notes_to_jasper: 2;" in solo_variety._questions()               # off: the old count
    monkeypatch.setenv("ASTRA_ASK_COUNT_OPEN_ONLY", "1")
    line = solo_variety._questions()
    assert "My open questions to Jasper: 1 of 2" in line and '"second?"' in line
    before = led.read_bytes()
    assert [m["id"] for m in solo_variety._open_asks(led)] == ["b2"]
    assert led.read_bytes() == before                                       # read-only
    _ledger(tmp_path / "all.sqlite3", [("a1", {"kind": "ask", "outcome": "pending", "at": now, "refs": {}}),
                                       ("r1", {"kind": "ask", "outcome": "resolved", "at": now, "refs": {"target": "a1"}})])
    monkeypatch.setattr(continuity_ledger, "PATH", tmp_path / "all.sqlite3")
    assert "none open (2 in notes_to_jasper" in solo_variety._questions()
    monkeypatch.setattr(continuity_ledger, "PATH", tmp_path / "missing.sqlite3")
    assert "notes_to_jasper: 2;" in solo_variety._questions()               # unreadable ledger: the old count
    (tmp_path / "bad.sqlite3").write_bytes(b"not a database")
    monkeypatch.setattr(continuity_ledger, "PATH", tmp_path / "bad.sqlite3")
    assert "notes_to_jasper: 2;" in solo_variety._questions()


# ---- ASTRA_PAINT_FINITE_GUARD ----
def test_finite_guard_refuses_nan_before_the_second_look(monkeypatch):
    import brush_plus
    monkeypatch.setenv("ASTRA_PAINT_FINITE_GUARD", "1")
    for bad in ("nan", "inf", "-inf", "NaN"):
        with pytest.raises(ValueError, match="finite numbers"):
            brush_plus.parse(["dot", bad, "30", "6", "teal"], 96, 96)
    brush_plus.parse(["dot", "30", "30", "6", "teal"], 96, 96)               # a normal stroke still parses
    monkeypatch.setenv("ASTRA_PAINT_FINITE_GUARD", "0")
    brush_plus._finite_guard(["dot", "nan"])                                 # off: no refusal from the guard


# ---- ASTRA_WATCH_PLATFORM_NOT_TITLE ----
def test_platform_suffix_is_not_a_subject(monkeypatch):
    import watch_memory
    monkeypatch.setattr(watch_memory, "events", lambda limit=8: [
        {"id": "one", "title": "Coco - YouTube", "current_window_title": "Coco - YouTube"},
        {"id": "two", "title": "Other Film", "current_window_title": "Other Film"}])
    monkeypatch.setenv("ASTRA_WATCH_STRICT_ROUTE", "1")
    monkeypatch.setenv("ASTRA_WATCH_PLATFORM_NOT_TITLE", "1")
    assert watch_memory.discussion_session("What is on YouTube?") is None
    assert watch_memory.discussion_session("What did we say about Coco?")["id"] == "one"
