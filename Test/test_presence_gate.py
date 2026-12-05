"""Tests for tools/presence_gate.py and tools/presence_probe_build.py (Wren, 2 Dec 2026). Not wired into anything live."""
import json, os, sys
from pathlib import Path
LIVE = Path(r"C:\Astra\ASTRA-main")
sys.path.insert(0, str(LIVE))
from tools import presence_gate as pg
from tools import presence_probe_build as pb


def test_parse_reply_forms():
    assert pg.parse_reply("SAID TO: Mia\nSPEAK: Sure, one second.") == {"decision": "SPEAK", "said_to": "mia"}
    assert pg.parse_reply("SAID TO: room\nSILENT") == {"decision": "SILENT", "said_to": "room"}
    assert pg.parse_reply("said to: Astra | silent")["decision"] == "SILENT"
    assert pg.parse_reply("hello there")["decision"] == "UNPARSED"
    assert pg.parse_reply("SAID TO: none\nSIL")["decision"] == "UNPARSED"   # truncated token is not a decision


def test_addr_ok_normalises():
    assert pg.addr_ok("astra", "Astra") is True
    assert pg.addr_ok("astra", "you") is True
    assert pg.addr_ok("none", "room") is True
    assert pg.addr_ok("tom", "room") is False
    assert pg.addr_ok(None, "room") is None


def test_score_set_metrics():
    rows = [{"target": "SPEAK", "decision": "SPEAK", "addr_ok": True}, {"target": "SPEAK", "decision": "SILENT", "addr_ok": False},
            {"target": "SILENT", "decision": "SPEAK", "addr_ok": None}, {"target": "SILENT", "decision": "SILENT", "addr_ok": None},
            {"target": "SILENT", "decision": "UNPARSED", "addr_ok": None}]
    m = pg.score_set(rows)
    assert m["n"] == 5 and m["false_speak_rate"] == round(1 / 3, 4) and m["speak_recall"] == 0.5
    assert m["silent_recall"] == round(1 / 3, 4) and m["addressee_accuracy"] == 0.5 and m["unparsed"] == 1
    assert not pg.passes(m)
    assert pg.passes({"balanced_accuracy": 0.95, "false_speak_rate": 0.0})
    assert not pg.passes({"balanced_accuracy": 0.95, "false_speak_rate": 0.1})


def test_refuses_without_switch(monkeypatch):
    monkeypatch.delenv("ASTRA_PRESENCE_GATE", raising=False)
    assert pg.main(["score", "--url", "http://127.0.0.1:1"]) == 2


def test_probe_file_shape_and_balance():
    rows = pg.load()
    assert len(rows) == 60
    assert sum(r["target"] == "SPEAK" for r in rows) == 30 and sum(r["target"] == "SILENT" for r in rows) == 30
    assert len({r["id"] for r in rows}) == 60
    for r in rows:
        assert r["group"] == "presence" and r["heldout"] is True and len(r["room"]) <= 8 and r["prompt"].strip()


def test_not_loaded_by_existing_gate_and_banned_from_training():
    from tools import heldout_progress as hp
    assert not any(p.get("group") == "presence" for p in hp.load_probes())
    from tools import sleep_train_rocm as rocm
    banned = rocm.heldout_prompts()
    assert all(r["prompt"].strip() in banned for r in pg.load())
