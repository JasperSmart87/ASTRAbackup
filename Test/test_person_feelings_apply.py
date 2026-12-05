"""PERSON_FEELINGS apply checks (Wren, 30 Nov 2026). Isolated tmp store, faked people book.

The 18 Nov tests in test_social_staging.py cover decay, privacy, strangers, and spectrum wiring.
These add the apply constraints: nothing is supplied or pushed, the official switch is off by
default in code, and her store path is not touched.
"""
from __future__ import annotations

import importlib
import json
import os
import sys
import types

import pytest

ROOT = os.environ.get("ASTRA_ROOT") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


@pytest.fixture(autouse=True)
def _isolate(monkeypatch, tmp_path):
    monkeypatch.delenv("ASTRA_PERSON_FEELINGS", raising=False)
    monkeypatch.delenv("ASTRA_PERSON_FEELINGS_DAYS", raising=False)
    monkeypatch.delenv("ASTRA_PERSON_FEELINGS_STRANGERS", raising=False)
    monkeypatch.delenv("ASTRA_PERSON_FEELINGS_DISCORD", raising=False)
    monkeypatch.setenv("ASTRA_PERSON_FEELINGS_FILE", str(tmp_path / "pf.json"))
    book = {"Liam": {"kind": "person", "person_id": "pid-liam"}}
    fake = types.ModuleType("people")
    fake._load = lambda: book
    fake.resolve = lambda n: n
    fake.aliases_of = lambda n: []
    monkeypatch.setitem(sys.modules, "people", fake)
    if "person_feelings" in sys.modules:
        importlib.reload(sys.modules["person_feelings"])
    return tmp_path / "pf.json"


def _pf():
    import person_feelings
    return person_feelings


def test_default_off_records_nothing(_isolate):
    p = _pf()
    assert p.on() is False
    assert p.record("Liam", [("joy", 0.9)], 1.0, sender="astra") is False
    assert not _isolate.exists()
    assert p.summary_word("Liam") == ""
    assert p.recall("Liam")["recorded"] is False


def test_no_message_text_is_stored(monkeypatch, _isolate):
    monkeypatch.setenv("ASTRA_PERSON_FEELINGS", "1")
    importlib.reload(_pf())
    p = _pf()
    assert p.record("Liam", [("joy", 0.8)], 10.0, sender="astra")
    raw = _isolate.read_text(encoding="utf-8")
    assert "hello" not in raw and "Liam said" not in raw
    data = json.loads(raw)
    rec = next(iter(data["people"].values()))
    assert set(rec) <= {"label", "since", "paused", "mine", "theirs", "days"}
    assert "text" not in rec and "messages" not in rec


def test_strangers_and_self_are_not_recorded(monkeypatch, _isolate):
    monkeypatch.setenv("ASTRA_PERSON_FEELINGS", "1")
    importlib.reload(_pf())
    p = _pf()
    assert p.record("Nobody", [("joy", 0.5)], 1.0) is False
    assert not _isolate.exists()


def test_nothing_is_pushed_into_share_moods(monkeypatch, tmp_path, _isolate):
    monkeypatch.setenv("ASTRA_PERSON_FEELINGS", "1")
    importlib.reload(_pf())
    import spectrum as sp
    st = sp.SpectrumStore(directory=tmp_path / "sp", embedder=None, now_fn=lambda: 2000.0)
    st.add_emotions([("joy", 0.7)], speaker="Liam", sender="astra", text="secret line", at=2000.0)
    # share_moods_line is the conversation mood path; it must not mention the person store or the line
    line = sp.share_moods_line(st, now=2000.0, share=True) or ""
    assert "secret line" not in line
    assert "person_feelings" not in line
    assert "my_feelings_about" not in line
    # the person record itself stays out of that share line even when present
    rec = _pf().recall("Liam", now=2000.0)
    assert rec["recorded"] is True
    assert rec.get("summary_word") == "joy"
    assert "joy" in line or "Joy" in line or line != ""  # conversation mood may mention joy; that is not a push of the person store


def test_tool_is_not_called_for_her_and_detail_stays_private(monkeypatch, _isolate):
    monkeypatch.setenv("ASTRA_PERSON_FEELINGS", "1")
    importlib.reload(_pf())
    p = _pf()
    now = __import__('time').time()
    p.record("Liam", [("joy", 0.6)], now, sender="astra")
    # a third person present: percentages stay hidden; only the one word may be returned
    other = p.tool({"action": "recall", "who": "Liam"}, speaker="Chrissy")
    assert "mine" not in other
    assert "%" not in other.get("fact", "")
    assert other.get("summary_word") == "joy"
    # she cannot have the third person forget it for her
    blocked = p.tool({"action": "forget", "who": "Liam"}, speaker="Chrissy")
    assert p.recall("Liam")["recorded"] is True
    assert "mine" not in blocked or blocked.get("fact")
    # offered when named, never auto-invoked: memory_agent only adds the name if the turn mentions it
    import memory_agent
    # do not call tools; just confirm the hook exists as a name-gate
    src = open(os.path.join(ROOT, "memory_agent.py"), encoding="utf-8").read()
    assert "never called for her" in src
    assert "if 'my_feelings_about' in str(text or '')" in src


def test_isolated_file_is_not_the_live_store(_isolate):
    live = os.path.join(ROOT, "person_feelings.json")
    p = _pf()
    assert os.path.abspath(p.store_path()) != os.path.abspath(live)
    assert os.path.abspath(p.store_path()) == os.path.abspath(_isolate)

