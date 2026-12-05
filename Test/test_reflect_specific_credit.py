"""ASTRA_REFLECT_SPECIFIC_CREDIT: helped counts only rule-specific evidence (folded from synthetic ledger rows)."""
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import reflection as rf  # noqa: E402


def rows():
    out = [
        {"kind": "rule", "id": "m1", "seq": 1, "what": "astra: Hi Astra, it's Wren. A tidy-up note",
         "refs": {"item_id": "rquote01", "topic": "astra", "type": "lesson", "source": "correction", "evidence": ["a"]}},
        {"kind": "rule", "id": "m2", "seq": 2, "what": "koch: keep koch runs at order 5 or below",
         "refs": {"item_id": "rkoch001", "topic": "koch", "type": "rule", "limit": 5, "markers": [], "evidence": ["b", "c"]}},
        {"kind": "rule", "id": "m3", "seq": 3, "what": "file: 9 run(s) failed (patch_file); keep file runs small",
         "refs": {"item_id": "rfile001", "topic": "file", "type": "rule", "markers": ["patch"], "evidence": ["d", "e"]}},
    ]
    s = 10
    def ev(item, reason):
        nonlocal s
        s += 1
        out.append({"kind": "rule_event", "id": f"e{s}", "seq": s,
                    "refs": {"item_id": item, "event": "helped", "reason": reason}})
    for i in range(50):
        ev("rquote01", f"debug_circle_{i} failure as the rule says")          # generic topic match: not specific
    ev("rkoch001", "koch_order7 timeout as the rule says")                    # order 7 > 5: specific
    ev("rkoch001", "koch_order3 kept within the rule and finished")           # states order within limit: specific
    ev("rkoch001", "koch_plot kept within the rule and finished")             # no order stated: not specific
    ev("rfile001", "patch_notes failure as the rule says")                    # marker 'patch' in name: specific
    ev("rfile001", "read_file failure as the rule says")                      # unrelated: not specific
    ev("rfile001", "fractal_plot kept within the rule and finished")          # marker-only rule: not specific
    ev("rfile001", "task_x passed its check (task from this rule)")           # explicit link: specific
    return out


@pytest.fixture
def patched(monkeypatch):
    monkeypatch.setattr(rf, "_own_rows", rows)
    rf._invalidate()
    yield
    rf._invalidate()


def counts():
    st = rf.state(fresh=True)["items"]
    return {k: (v["helped"], v.get("helped_unspecific", 0)) for k, v in st.items()}


def test_off_counts_as_before(patched, monkeypatch):
    monkeypatch.setenv("ASTRA_REFLECT_SPECIFIC_CREDIT", "0")
    c = counts()
    assert c["rquote01"] == (50, 0) and c["rkoch001"] == (3, 0) and c["rfile001"] == (4, 0)


def test_on_counts_only_specific(patched, monkeypatch):
    monkeypatch.setenv("ASTRA_REFLECT_SPECIFIC_CREDIT", "1")
    c = counts()
    assert c["rquote01"] == (0, 50)
    assert c["rkoch001"] == (2, 1)
    assert c["rfile001"] == (2, 2)
    st = rf.state(fresh=True)["items"]
    assert st["rquote01"]["score"] == rf.score({**st["rquote01"], "helped": 0})


def test_score_new_needs_specific_evidence(monkeypatch):
    monkeypatch.setenv("ASTRA_REFLECT_SPECIFIC_CREDIT", "1")
    got = []
    monkeypatch.setattr(rf, "_event", lambda iid, event, **kw: got.append((iid, event, kw.get("reason"))) or True)
    items = {"rq": {"item_id": "rq", "status": "active", "experience": "research", "predicts": "failure",
                    "topic": "astra", "at": 0, "evidence": [], "limit": None, "markers": []}}
    exps = [{"exp": "research", "at": 10, "id": "x1", "name": "astra_debug", "text": "astra run",
             "kind": "trial", "surprise": "failure"}]
    assert rf._score_new(items, exps) == (0, 0) and got == []
    monkeypatch.setenv("ASTRA_REFLECT_SPECIFIC_CREDIT", "0")
    assert rf._score_new(items, exps) == (1, 0)
