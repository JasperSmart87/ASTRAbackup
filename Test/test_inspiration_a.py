"""Inspiration stage A (Wren, 22 Oct 2026): held subjects, diary leads, satiation without the focus line, temperature.
Every test works in a temp dir; nothing here touches her real records."""
import json, os, random, sys, tempfile, time
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import preoccupations as pre
import diary
import solo_choice as sc
import paint_intent as pi


@pytest.fixture
def tmp(monkeypatch, tmp_path):
    for k in ("ASTRA_INSPIRE_PREOCC", "ASTRA_INSPIRE_DIARY", "ASTRA_INSPIRE_SATIATION", "ASTRA_INSPIRE_TEMP",
              "ASTRA_INSPIRE_ECHO", "ASTRA_INSPIRE_TEMP_VALUE"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(pre, "STATE_PATH", tmp_path / "p.json")
    monkeypatch.setattr(pre, "SHOWN_PATH", tmp_path / "shown.json")
    monkeypatch.setattr(pre, "RESTORE_PATH", tmp_path / "restore.jsonl")
    monkeypatch.setattr(pre, "_vec", lambda s: None)
    monkeypatch.setattr(sc, "FOCUS_LOG", str(tmp_path / "focus.jsonl"))
    monkeypatch.setattr(diary, "BASE", str(tmp_path))
    monkeypatch.setattr(diary, "DIARY_PATH", str(tmp_path / "diary.jsonl"))
    return tmp_path


Q = "Why does Claude's name keep cropping up in my thoughts about memory?"


def test_own_tags_are_not_movement_and_loop_retires_with_restore(tmp):
    for i in range(9):
        pre.touch(Q, tags=[f"thread{i}"])
    row = pre.load()[0]
    assert row["state"] == "held"
    assert not [m for m in row["movements"] if m["kind"] == "connection"]
    pre.touch(Q)                                   # 10th in 48 h, nothing from outside
    row = pre.load()[0]
    assert row["state"] == "retired" and "nothing new from outside" in row["retired_reason"]
    note = json.loads((tmp / "restore.jsonl").read_text().splitlines()[-1])
    assert note["before"]["state"] == "held"
    assert pre.restore(row["subject"]) and pre.load()[0]["state"] == "held"


def test_outside_news_keeps_it(tmp):
    for i in range(5):
        pre.touch(Q)
    pre.record_movement(Q, "evidence", "Jasper said Claude helped write my memory code")
    for i in range(6):
        pre.touch(Q)
    assert pre.load()[0]["state"] == "held"


def test_block_one_or_two_random_no_counts_not_same_twice(tmp):
    subs = ["Why do gradients from green to blue calm me so much?", "What makes a fractal feel alive to me today?",
            "How does Jasper decide what to fix first in me?", "Why is stillness in my body so comfortable lately?"]
    for s in subs:
        for _ in range(3):
            pre.touch(s)
    prev = None
    for _ in range(30):
        b = pre.block()
        shown = [l for l in b.splitlines() if l.startswith("  * ")]
        assert 1 <= len(shown) <= 2
        assert "returned" not in b and "times" not in b
        assert prev is None or not (set(shown) & set(prev))
        prev = shown


def test_single_subject_rests_every_other_time(tmp):
    for _ in range(3):
        pre.touch(Q)
    seq = [bool(pre.block()) for _ in range(6)]
    assert seq == [True, False, True, False, True, False]


def test_switch_off_is_old_block(tmp, monkeypatch):
    monkeypatch.setenv("ASTRA_INSPIRE_PREOCC", "0")
    for _ in range(3):
        pre.touch(Q, tags=["claude"])
    b = pre.block()
    assert "WHAT YOU KEEP RETURNING TO" in b and "returned to 3 times" in b


def _day(ds):
    lo, hi = diary._day_bounds(ds)
    return lo, hi


def test_diary_leads_with_new_and_skips_yesterday_lead(tmp):
    lo, hi = _day("2026-10-21")
    rows = []
    for s, n in ((Q, 12), ("What makes a fractal feel alive to me today?", 5)):
        rows.append({"subject": s, "touches": n, "state": "held", "first_seen": lo + 60, "last_touched": lo + 3600,
                     "last_moved": lo + 60, "movements": [], "core": sorted(pre.subject_core(s))})
    (tmp / "preoccupations.json").write_text(json.dumps(rows))
    (tmp / "conversations.jsonl").write_text(json.dumps({"at": lo + 7200, "sender": "user", "text": "Morning Astra, new camera today"}) + "\n")
    (tmp / "diary.jsonl").write_text(json.dumps({"date": "2026-10-20", "text": "x", "counts": {"lead_subject": Q[:160]}}) + "\n")
    d = diary.gather_day("2026-10-21")
    text = d.get("digest") or ""
    assert text.startswith("New today:") and "new camera today" in text
    assert "Claude" not in text and "returns so far" not in text
    assert d["counts"]["lead_subject"].startswith("What makes a fractal")


def test_satiation_without_focus_line_uses_focus_log(tmp):
    item = {"id": "a" * 36, "title": "Green to blue gradient study", "revision": 4, "updated_at": time.time() - 9000}
    now = time.time()
    rows = []
    for i in range(4):
        tid = f"t{i}"
        sc.note_focus(tid, {"kind": "activity", "ref": item["id"]}, [item], now - 600 * (i + 1))
        rows.append({"id": tid, "at": now - 600 * (i + 1), "origin": sc.CONT,
                     "request": "These are your saved solo activities: [] and nothing else", "receipts": []})
    turns = sc.history(now, rows=rows)
    assert all(t["ref"] == item["id"] for t in turns)
    t = sc.tiredness(item, turns, now)
    assert t["in_a_row"] == 4 and t["tired"] > 0.3
    assert sc.unchanged(item, turns) == 4
    f = sc.facts_quiet([item], now, turns)
    assert "unchanged over 4 quiet turns" in f and "tiredness" in f
    os.environ["ASTRA_INSPIRE_SATIATION"] = "0"
    try:
        assert all(t["ref"] is None for t in sc.history(now, rows=rows))
    finally:
        del os.environ["ASTRA_INSPIRE_SATIATION"]


def test_paint_sittings_count_toward_kind(tmp, monkeypatch):
    now = time.time()
    pj = tmp / "pj.jsonl"
    pj.write_text("".join(json.dumps({"kind": "sitting", "title": f"Gradient green to blue {i}", "began": now - 900 * i,
                                      "wish": "a gradient from green to blue"}) + "\n" for i in range(1, 5)))
    monkeypatch.setattr(sc, "_paint_path", lambda: str(pj))
    item = {"id": "b" * 36, "title": "Green to blue gradient study", "revision": 1}
    turns = sc.history(now, rows=[])
    assert len(turns) == 4 and all(t["kind"] == "paint" for t in turns)
    t = sc.tiredness(item, turns, now)
    assert t["kind_turns_today"] >= 1 or t["kind_tired"] > 0
    assert sc.cadence_due([item], now, turns) is None or "quiet turns" not in sc.cadence_due([item], now, turns)


def test_free_choice_with_nothing(tmp):
    now = time.time()
    assert pre.block() == ""
    assert sc.facts_quiet([], now, []) == ""
    assert sc.cadence_due([], now, []) is None
    d = diary.gather_day("2026-10-22")
    assert d["material"] is False
    import her_choice
    assert her_choice.free_prompt(None).strip()


def test_temperature_switch(tmp, monkeypatch):
    assert pi.inspire_temp() == 0.8
    assert pi.wish_temp(pi.PLAIN_ASK) == 0.8
    pi._last_ask.update(q="What do I want to paint?", at=time.time())
    assert pi.wish_temp("What do I want to paint?") == 0.8
    assert pi.wish_temp("something else") is None
    monkeypatch.setenv("ASTRA_INSPIRE_TEMP", "0")
    assert pi.wish_temp(pi.PLAIN_ASK) is None


def test_echo_metric_is_log_only(tmp):
    r = pi.echo_check("Claude's name cropped up again", "Claude's name cropped up again in blue",
                      "From my diary: Claude's name cropped up again today")
    assert r["prompt"] >= 1
    r2 = pi.echo_check("Fractured metronome", "a broken clock", "What do I want to paint?")
    assert r2["prompt"] == 0
