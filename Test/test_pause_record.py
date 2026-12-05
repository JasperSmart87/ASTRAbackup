"""Test/test_pause_record.py -- run from the staging files\ folder: python -m pytest Test/test_pause_record.py -q"""
import json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pause_record as pr


def _setup(tmp_path, monkeypatch, on):
    monkeypatch.setenv("ASTRA_PAUSE_PATH", str(tmp_path / "p.jsonl"))
    if on: monkeypatch.setenv("ASTRA_PAUSE_RECORD", "1")
    else: monkeypatch.delenv("ASTRA_PAUSE_RECORD", raising=False)
    calls = []
    monkeypatch.setattr(pr, "_timeline_write", lambda kind, what, **kw: calls.append((kind, what, kw)))
    pr._last_tl[0] = 0.0
    return calls


def test_switch_off_identical(tmp_path, monkeypatch):
    calls = _setup(tmp_path, monkeypatch, False)
    assert pr.ingest([{"kind": "breath_hold", "at": time.time() * 1000, "dur": 0.5}]) == 0
    assert not (tmp_path / "p.jsonl").exists() and calls == [] and pr.body_line() == ""


def test_on_keeps_valid_only(tmp_path, monkeypatch):
    calls = _setup(tmp_path, monkeypatch, True); now = time.time()
    good = {"kind": "breath_hold", "at": now * 1000, "dur": 0.5}
    bad = [{"kind": "x", "at": now * 1000, "dur": 1}, {"kind": "stillness", "at": "no", "dur": 1}, {"kind": "stillness", "at": now * 1000, "dur": -3}, {"kind": "stillness", "at": now * 1000, "dur": 99999}, "str", None]
    assert pr.ingest(bad + [good], now) == 1
    rows = [json.loads(l) for l in open(tmp_path / "p.jsonl")]
    assert len(rows) == 1 and rows[0]["kind"] == "breath_hold" and rows[0]["dur"] == 0.5
    assert len(calls) == 1 and calls[0][0] == "note" and "breath held 0.5 s" in calls[0][1]


def test_timeline_rate_limited_but_record_kept(tmp_path, monkeypatch):
    calls = _setup(tmp_path, monkeypatch, True); now = time.time()
    for i in range(4): pr.ingest([{"kind": "stillness", "at": (now + i) * 1000, "dur": 2.0}], now + i)
    assert len(calls) == 1 and len(open(tmp_path / "p.jsonl").readlines()) == 4
    pr.ingest([{"kind": "stillness", "at": (now + 70) * 1000, "dur": 2.0}], now + 70)
    assert len(calls) == 2


def test_24h_window(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch, True); now = time.time()
    pr.ingest([{"kind": "breath_hold", "at": (now - 90000) * 1000, "dur": 0.5}], now - 90000 + 1)
    pr.ingest([{"kind": "stillness", "at": (now - 10) * 1000, "dur": 3.0}], now)
    rows = [json.loads(l) for l in open(tmp_path / "p.jsonl")]
    assert [r["kind"] for r in rows] == ["stillness"]
    line = pr.body_line(now)
    assert "PAUSES" in line and "1 still moment" in line and "0 breath holds" in line and "still for 3 s" in line


def test_body_line_empty_without_events(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch, True)
    assert pr.body_line() == ""