"""ASTRA_SLEEP_GYM_DROP_CONSOLIDATION (trial 9 ablation; default off = unchanged)."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tools import sleep_gym as G


def _rows():
    other = [{"prompt": "s%d" % i, "completion": "EXPERIMENT: x%d | print(%d)" % (i, i), "kind": "experiment"} for i in range(4)]
    other += [{"prompt": "r%d" % i, "completion": "RECORD: C%d | a=1 | experiment | RESULT_REF: p" % i, "kind": "record"} for i in range(2)]
    gym = [{"prompt": "g%d" % i, "completion": "WHY: w\nDO: COMPUTE: print(%d)" % i, "kind": "consolidate", "rule": "chain:%d" % i,
            "source": "step_chain"} for i in range(4)]
    return other, gym


def test_default_off_keeps_consolidation(monkeypatch):
    monkeypatch.delenv("ASTRA_SLEEP_GYM_DROP_CONSOLIDATION", raising=False)
    o, g = _rows()
    out = G.mix(o, g, 0.5, skill_repeat=2, record_repeat=3, max_label_frac=0.9)
    assert any(r["kind"] == "consolidate" for r in out)


def test_on_drops_consolidation_keeps_repeats(monkeypatch):
    o, g = _rows()
    monkeypatch.delenv("ASTRA_SLEEP_GYM_DROP_CONSOLIDATION", raising=False)
    before = [r for r in G.mix(o, g, 0.5, skill_repeat=2, record_repeat=3, max_label_frac=0.9) if r["kind"] != "consolidate"]
    monkeypatch.setenv("ASTRA_SLEEP_GYM_DROP_CONSOLIDATION", "1")
    out = G.mix(o, g, 0.5, skill_repeat=2, record_repeat=3, max_label_frac=0.9)
    assert not any(r["kind"] == "consolidate" for r in out)
    assert out == before
    assert sum(1 for r in out if r["kind"] == "record") == 6 and sum(1 for r in out if r["kind"] == "experiment") == 8


def test_record_repeat_one(monkeypatch):
    monkeypatch.delenv("ASTRA_SLEEP_GYM_DROP_CONSOLIDATION", raising=False)
    o, g = _rows()
    out = G.mix(o, g, 0.5, skill_repeat=2, record_repeat=1, max_label_frac=0.9)
    assert sum(1 for r in out if r["kind"] == "record") == 2 and sum(1 for r in out if r["kind"] == "experiment") == 8
