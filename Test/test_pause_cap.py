r"""Test/test_pause_cap.py -- ASTRA_PAUSE_MAX_S: only short stillness before a move is noted; held breath always.
run from the staging files\ folder: python -m pytest Test/test_pause_cap.py -q"""
import json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pause_record as pr


def _setup(tmp_path, monkeypatch, cap=None, on=True):
    monkeypatch.setenv("ASTRA_PAUSE_PATH", str(tmp_path / "p.jsonl"))
    if on: monkeypatch.setenv("ASTRA_PAUSE_RECORD", "1")
    else: monkeypatch.delenv("ASTRA_PAUSE_RECORD", raising=False)
    if cap is None: monkeypatch.delenv("ASTRA_PAUSE_MAX_S", raising=False)
    else: monkeypatch.setenv("ASTRA_PAUSE_MAX_S", cap)
    calls = []
    monkeypatch.setattr(pr, "_timeline_write", lambda kind, what, **kw: calls.append((kind, what, kw)))
    pr._last_tl[0] = 0.0
    return calls


def _p(kind, dur, now): return {"kind": kind, "at": now * 1000, "dur": dur}


def test_default_cap_is_five(monkeypatch, tmp_path):
    _setup(tmp_path, monkeypatch)
    assert pr.max_still_s() == 5.0


def test_long_idle_dropped_short_kept_breath_kept(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch); now = time.time()
    rows = [_p("stillness", 2.0, now), _p("stillness", 5.0, now), _p("stillness", 5.1, now), _p("stillness", 600, now),
            _p("breath_hold", 0.5, now), _p("breath_hold", 40, now)]
    assert pr.ingest(rows, now) == 4
    got = [json.loads(l) for l in open(tmp_path / "p.jsonl")]
    assert [(g["kind"], g["dur"]) for g in got] == [("stillness", 2.0), ("stillness", 5.0), ("breath_hold", 0.5), ("breath_hold", 40.0)]


def test_cap_from_env_and_bad_values(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch, cap="8"); assert pr.max_still_s() == 8.0
    monkeypatch.setenv("ASTRA_PAUSE_MAX_S", "abc"); assert pr.max_still_s() == 5.0
    monkeypatch.setenv("ASTRA_PAUSE_MAX_S", "nan"); assert pr.max_still_s() == 5.0
    monkeypatch.setenv("ASTRA_PAUSE_MAX_S", "0"); assert pr.max_still_s() == 1.0
    monkeypatch.setenv("ASTRA_PAUSE_MAX_S", "99999"); assert pr.max_still_s() == 3600.0
    monkeypatch.setenv("ASTRA_PAUSE_MAX_S", ""); assert pr.max_still_s() == 5.0


def test_old_long_rows_hidden_from_her_line(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch); now = time.time()
    with open(tmp_path / "p.jsonl", "w") as fh:
        for r in (_p("stillness", 300, now - 60), _p("stillness", 3, now - 50), _p("breath_hold", 0.6, now - 40)):
            fh.write(json.dumps({"kind": r["kind"], "at": r["at"] / 1000, "dur": r["dur"]}) + "\n")
    line = pr.body_line(now)
    assert "1 still moment" in line and "1 breath hold" in line and "300" not in line, line
    assert pr._load(now) and all(e["dur"] <= 5 or e["kind"] == "breath_hold" for e in pr._load(now)) and len(pr._load(now)) == 2


def test_switch_off_identical(tmp_path, monkeypatch):
    calls = _setup(tmp_path, monkeypatch, on=False); now = time.time()
    assert pr.ingest([_p("stillness", 2.0, now), _p("stillness", 99, now)], now) == 0
    assert not (tmp_path / "p.jsonl").exists() and calls == [] and pr.body_line(now) == ""