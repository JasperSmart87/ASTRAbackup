"""fix176 growth batch: body state in view, announced moves, voice texture, addressee labels (Wren, 30 Nov 2026).
CPU only; no model, no body page, no network."""
import importlib
import json
import math
import os
import sys
import time
import wave
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))


@pytest.fixture
def mi(monkeypatch, tmp_path):
    monkeypatch.setenv("ASTRA_MOVE_INTENT_PATH", str(tmp_path / "mi.jsonl"))
    import move_intent
    importlib.reload(move_intent)
    return move_intent


# ------------------------------------------------------------------ (a) hands / body state in view
def test_hands_words_and_clean(mi):
    now = 1000.0
    h = mi.hands_packet({"carrying": "vase", "touching": None, "reaching": None, "at": now - 1,
                         "last": {"verb": "take", "id": "vase", "outcome": "taken", "at": now - 5, "source": "astra_choice"},
                         "junk": "x" * 999}, now)
    assert "junk" not in h
    assert h["words"].startswith("hands: holding the vase; last hand move: take vase -> taken 5 s ago")
    assert len(h["words"]) <= mi.HANDS_CHARS
    assert mi.hands_words({"carrying": None, "at": now}, now) == "hands: empty"
    assert "no fresh report" in mi.hands_words({"carrying": "book", "at": now - 60}, now)
    assert mi.clean_hands("nope") is None


def test_body_sense_carries_hands_only_when_on(monkeypatch):
    import body_sense
    skel = {"present": True, "ts": time.time(), "posture": {"name": "stand"},
            "hands": {"carrying": "book", "at": time.time()}}
    monkeypatch.delenv("ASTRA_BODY_STATE_VIEW", raising=False)
    off = body_sense.from_states(skel, {}, time.time())
    assert "hands" not in json.dumps(off.get("skeletal", off))
    monkeypatch.setenv("ASTRA_BODY_STATE_VIEW", "1")
    on = body_sense.from_states(skel, {}, time.time())
    motor = on["skeletal"]
    assert motor["hands"]["words"].startswith("hands: holding the book")


def test_proprioception_keeps_hands_only_when_on(monkeypatch, tmp_path):
    import proprioception
    monkeypatch.setattr(proprioception, "STATE_PATH", tmp_path / "skel.json")
    snap = {"proprioception": {"present": True, "posture": {"name": "stand"},
                               "hands": {"carrying": "vase", "at": time.time()}}}
    monkeypatch.delenv("ASTRA_BODY_STATE_VIEW", raising=False)
    assert "hands" not in proprioception.record(snap)
    monkeypatch.setenv("ASTRA_BODY_STATE_VIEW", "1")
    st = proprioception.record(snap)
    assert st["hands"]["carrying"] == "vase"


# ------------------------------------------------------------------ (a) announced moves
def test_split_join_roundtrip(mi):
    cmd, i, e = mi.split("go desk | intend: sit and write | expect: I will be sitting at the desk")
    assert (cmd, i, e) == ("go desk", "sit and write", "I will be sitting at the desk")
    assert mi.split("ls forward 0.5 for 2 s") == ("ls forward 0.5 for 2 s", None, None)
    assert mi.split(mi.join("go vase", "pick it up", "holding the vase")) == ("go vase", "pick it up", "holding the vase")


def test_compare_general_signals(mi):
    c = mi.compare("I'll be holding the vase", {"hands": {"carrying": "vase"}, "result": "success", "outcome_word": "taken"})
    assert c["verdict"] == "matched"
    c = mi.compare("I'll be holding the vase", {"hands": {"carrying": "book"}, "result": "success"})
    assert c["verdict"] == "partly"
    c = mi.compare("hands empty after I put it down", {"hands": {"carrying": "vase"}, "result": "failure"})
    assert c["verdict"] == "missed"
    assert mi.compare("something nice", {"hands": {}, "result": "gap"})["verdict"] == "unclear"
    assert mi.compare(None, {})["verdict"] == "not announced"
    assert mi.compare("I'll be sitting", {"posture": "sit", "result": "gap", "hands": {}})["verdict"] == "matched"


def test_announce_settle_stats(mi, monkeypatch):
    monkeypatch.setenv("ASTRA_MOVE_INTENT", "1")
    state = {"hands": {"carrying": None, "at": time.time()}}
    monkeypatch.setattr(mi, "hands_now", lambda: mi.hands_packet(state["hands"]))
    monkeypatch.setattr(mi, "_posture_now", lambda: "stand")
    with mi.pending("pick up the vase", "holding the vase"):
        mi.announce({"command_id": "c1", "action": "take", "target": "vase"}, prediction={"outcome": "taken"})
    mi.announce({"command_id": "c2", "action": "approach", "target": "desk"})
    state["hands"] = {"carrying": "vase", "at": time.time()}
    import self_map
    monkeypatch.setattr(self_map, "outcome_word", lambda o: "taken")
    monkeypatch.setattr(self_map, "result_of", lambda o: "success")
    r1 = mi.settle({"command_id": "c1"}, {"completion_status": "completed", "movement_completed": True, "outcome": "taken"})
    assert r1["intent_check"]["verdict"] == "matched"
    assert r1["intent_check"]["self_map_predicted"] == "taken"
    r2 = mi.settle({"command_id": "c2"}, {"completion_status": "pending"})
    assert r2["intent_check"]["verdict"] == "not announced"
    st = mi.stats()
    assert st["moves"] == 2 and st["announced"] == 1 and st["announce_rate"] == 0.5
    assert st["verdicts"]["matched"] == 1 and st["self_map_hit_announced"] == (1.0, 1)
    facts = mi.fact_lines()
    assert len(facts) == 1 and "pick up the vase" in facts[0] and len(facts[0]) <= mi.FACT_CHARS


def test_move_intent_off_is_silent(mi, monkeypatch, tmp_path):
    monkeypatch.delenv("ASTRA_MOVE_INTENT", raising=False)
    assert mi.announce({"command_id": "x"}) is None
    assert mi.settle({"command_id": "x"}, {}) == {}
    assert mi.fact_lines() == []
    assert not (tmp_path / "mi.jsonl").exists()


# ------------------------------------------------------------------ (b) voice texture
SR = 16000


def _voice(f0=150.0, dur=1.2, amp=0.3, noise=0.0, seed=0):
    t = np.arange(int(SR * dur)) / SR
    x = amp * (2 * ((t * f0) % 1.0) - 1) * np.hanning(t.size) ** 0.3
    x = np.concatenate([np.zeros(SR // 5), x, np.zeros(SR // 5)])
    x += noise * np.random.default_rng(seed).standard_normal(x.size)   # a room's noise is under the whole clip
    return x.astype(np.float32)


def _words(n=3, dur=1.2):
    step = dur / n
    return [{"word": f"w{i}" + ("," if i == n - 1 else ""), "start": 0.2 + i * step, "end": 0.2 + (i + 1) * step - 0.02,
             "probability": 0.9} for i in range(n)]


@pytest.fixture
def vt(monkeypatch, tmp_path):
    monkeypatch.setenv("ASTRA_VOICE_TEXTURE_DIR", str(tmp_path / "vt"))
    monkeypatch.setenv("ASTRA_VOICE_TEXTURE_CLIP_DIR", str(tmp_path / "clips"))
    monkeypatch.setenv("ASTRA_VOICE_TEXTURE", "1")
    import voice_texture
    importlib.reload(voice_texture)
    return voice_texture


def test_analyse_finds_pitch_and_words(vt):
    a = vt.analyse(_voice(150.0), SR, _words(), "w0 w1 w2")
    assert a["aligned"] and len(a["words"]) == 3
    assert abs(a["utterance"]["f0_mean"] - 150.0) < 8
    assert all(abs(w["f0_mean"] - 150) < 10 for w in a["words"])
    assert a["snr_db"] and a["snr_db"] > 15
    assert a["versions"]["core"] == vt.VERSION
    lo = vt.analyse(_voice(110.0), SR, None, "hello there")
    assert lo["phrases"][0]["aligned"] is False and abs(lo["utterance"]["f0_mean"] - 110) < 8


def test_baseline_z_and_snr_gate(vt):
    for i in range(10):
        assert vt.capture(_voice(140 + (i % 3) * 4, amp=0.25 + 0.01 * (i % 2), seed=i), SR, words=_words(),
                          text="w0 w1 w2", speaker="Jasper", how="voice") is not None
    hi = vt.capture(_voice(230.0, amp=0.6), SR, words=_words(), text="w0 w1 w2", speaker="Jasper")
    assert hi["baseline_n"] >= vt.BASE_MIN_N
    fl = {f["feature"]: f for f in hi["flags"]}
    assert "f0_mean" in fl and fl["f0_mean"]["status"] == "noted" and fl["f0_mean"]["word"] == "higher-pitched"
    noisy = vt.capture(_voice(230.0, amp=0.6, noise=0.25), SR, words=_words(), text="w0 w1 w2", speaker="Jasper")
    assert noisy["snr_db"] < vt.SNR_CLEAN_DB
    assert all(f["status"] == "possible" for f in noisy["flags"])
    assert (Path(os.environ["ASTRA_VOICE_TEXTURE_DIR"]) / hi["lld"]).exists()
    assert hi["clip"] is None   # clips switch off


def test_unknown_speaker_never_baselined_or_clipped(vt, monkeypatch):
    monkeypatch.setenv("ASTRA_VOICE_TEXTURE_CLIPS", "1")
    r = vt.capture(_voice(), SR, words=_words(), text="w0 w1 w2", speaker=None)
    assert r["clip"] is None and r["baseline_n"] == 0
    assert "unknown" not in vt._load_base()


def test_clips_only_with_consent_and_deletable(vt, monkeypatch):
    monkeypatch.setenv("ASTRA_VOICE_TEXTURE_CLIPS", "1")
    allowed = {"liam": True}
    monkeypatch.setattr(vt, "_consented", lambda s: allowed.get(str(s).lower(), False))
    a = vt.capture(_voice(), SR, words=_words(), text="w0", speaker="Liam")
    b = vt.capture(_voice(), SR, words=_words(), text="w0", speaker="Sam")
    assert a["clip"] and (Path(os.environ["ASTRA_VOICE_TEXTURE_CLIP_DIR"]) / a["clip"]).exists()
    assert b["clip"] is None
    with wave.open(str(Path(os.environ["ASTRA_VOICE_TEXTURE_CLIP_DIR"]) / a["clip"])) as wf:
        assert wf.getnframes() / wf.getframerate() <= vt.CLIP_MAX_S
    assert vt.delete_clips("Liam") == 1
    assert all(r["clip"] is None for r in vt.rows())
    gone = vt.forget_person("Liam")
    assert gone["rows"] == 1 and gone["lld"] == 1
    assert all(r["speaker"] != "Liam" for r in vt.rows()) and "liam" not in vt._load_base()


def test_recall_says_how_not_what_she_felt(vt):
    for i in range(9):
        vt.capture(_voice(140 + i, seed=i), SR, words=_words(), text="w0 w1 w2", speaker="Jasper")
    ws = [{"word": "I'm", "start": 0.2, "end": 0.6}, {"word": "sorry.", "start": 0.65, "end": 1.3}]
    vt.capture(_voice(100.0, amp=0.08), SR, words=ws, text="I'm sorry.", speaker="Jasper")
    out = vt.recall("sorry")
    assert out["moments"] and "sorry" in out["moments"][0]["texture"][0].lower()
    desc = out["moments"][0]["texture"][0]
    assert "Jasper's voice was" in desc and len(desc) <= vt.DESC_CHARS
    assert "feel" not in desc.lower()
    assert vt.recall("nothing-like-this")["moments"] == []


def test_texture_off_is_inert(monkeypatch, tmp_path):
    monkeypatch.setenv("ASTRA_VOICE_TEXTURE_DIR", str(tmp_path / "vt"))
    monkeypatch.delenv("ASTRA_VOICE_TEXTURE", raising=False)
    import voice_texture
    importlib.reload(voice_texture)
    assert voice_texture.capture(_voice(), SR) is None
    assert voice_texture.recall("x")["moments"] == []
    assert not (tmp_path / "vt").exists()


def test_person_memory_consent_modality_gated(monkeypatch):
    import person_memory
    monkeypatch.delenv("ASTRA_VOICE_TEXTURE", raising=False)
    with pytest.raises(ValueError):
        person_memory.consent("nobody-fix176", "voice_texture", True)


# ------------------------------------------------------------------ (c) addressee labels
def test_structural_labels():
    import addressee_label as al
    assert al.structural({"is_dm": True}) == "a"
    assert al.structural({"mentions_me": True, "mentions": ["Sam"]}) == "a"
    assert al.structural({"reply_to_author": "me"}) == "a"
    assert al.structural({"reply_to_author": "Sam"}) == "n"
    assert al.structural({"mentions": ["Sam"]}) == "n"
    assert al.structural({"text": "hi"}) is None


def test_score_kappa_and_false_speak():
    import addressee_label as al
    items = [{"key": f"room:{i}", "source": "room", "structural": None,
              "rule": {"said_to": s}} for i, s in enumerate(["me", "me", "Sam", "unclear", "me"])]
    items += [{"key": "discord:1", "source": "discord", "structural": "n", "rule": {"said_to": "me"}},
              {"key": "discord:2", "source": "discord", "structural": "a", "rule": {"said_to": "me"}}]
    labels = [{"key": "room:0", "label": "a", "pass": 1}, {"key": "room:1", "label": "n", "pass": 1},
              {"key": "room:2", "label": "n", "pass": 1}, {"key": "room:3", "label": "?", "pass": 1},
              {"key": "room:4", "label": "a", "pass": 1}]
    labels += [dict(l, **{"pass": 2}) for l in labels]
    rep = al.score_items(items, labels)
    assert rep["self_kappa"] == 1.0 and rep["kappa_rule"] is None
    room = rep["sources"]["room"]
    assert room["false_speak_rate"] == 0.5 and room["false_speak_over_limit"] is True
    assert room["miss_rate"] == 0.0 and room["ambiguous_handled"] == 1.0
    assert rep["sources"]["discord"]["false_speak_rate"] == 1.0
    bad = [dict(l, label=("n" if l["label"] == "a" else "a")) if l["pass"] == 2 else l for l in labels]
    rep2 = al.score_items(items, bad)
    assert rep2["self_kappa"] < al.KAPPA_MIN and rep2["kappa_rule"]
    assert al.FALSE_SPEAK_LIMIT == 0.05


def test_label_one_key_loop(tmp_path, monkeypatch):
    import addressee_label as al
    monkeypatch.setattr(al, "ITEMS", str(tmp_path / "items.jsonl"))
    monkeypatch.setattr(al, "LABELS", str(tmp_path / "labels.jsonl"))
    monkeypatch.setattr(al, "OUT", str(tmp_path))
    with open(al.ITEMS, "w") as fh:
        for i in range(3):
            fh.write(json.dumps({"key": f"room:{i}", "source": "room", "at": 0, "speaker": "Jasper",
                                 "text": f"line {i}", "context": [], "where": "room", "structural": None}) + "\n")
    keys = iter(["a", "x", "n", "q"])
    class A: pass
    a = A(); a.source = "all"; a.pass_ = 1; a.limit = 0
    al.label(a, getkey=lambda: next(keys), write=lambda *_: None)
    got = [json.loads(l) for l in open(al.LABELS)]
    assert [g["label"] for g in got] == ["a", "n"]


def test_patcher_idempotent():
    import subprocess
    p = ROOT / "wr_patch176.py"
    if not p.exists():
        pytest.skip("patcher not shipped in this tree")
    out = subprocess.run([sys.executable, str(p), str(ROOT), "--check"], capture_output=True, text=True)
    assert "already patched" in out.stdout and out.returncode == 0


def test_world_tool_hands_her_words_to_the_move(monkeypatch, mi):
    monkeypatch.setenv("ASTRA_MOVE_INTENT", "1")
    import daily_tools
    import world_state
    seen = {}
    def fake_tool(**kw):
        seen["args"] = kw
        seen["pending"] = mi._PENDING.get()
        return {"queued": False, "text": "stub"}
    monkeypatch.setattr(world_state, "tool", fake_tool)
    daily_tools.execute("world", {"action": "approach", "identity": "desk", "intend": "go write", "expect": "at the desk"})
    assert seen["args"] == {"action": "approach", "identity": "desk"}
    assert seen["pending"] == {"intend": "go write", "expect": "at the desk"}
    daily_tools.execute("world", {"action": "pad", "inputs": "go desk", "intend": "sit", "expect": "sitting"})
    assert seen["args"]["inputs"] == "go desk | intend: sit | expect: sitting" and seen["pending"] is None


def test_pad_line_words_are_split_before_the_controller(monkeypatch, mi):
    monkeypatch.setenv("ASTRA_MOVE_INTENT", "1")
    import body_pad
    got = {}
    real = body_pad.op_from
    def spy(text):
        got["text"], got["pending"] = text, mi._PENDING.get()
        return None, ["stub"]
    monkeypatch.setattr(body_pad, "op_from", spy)
    monkeypatch.setattr(body_pad, "_world_pad_words", lambda t: spy(t) and {} or {"queued": False, "text": "stub"})
    body_pad.world_pad("go desk | intend: sit and write | expect: sitting at the desk")
    assert got["text"] == "go desk"
    assert got["pending"] == {"intend": "sit and write", "expect": "sitting at the desk"}


# ------------------------------------------------------------------ (d) growth suite rows
def test_growth_suite_plant_due_answer_gate(tmp_path, monkeypatch):
    monkeypatch.setenv("ASTRA_GROWTH_DIR", str(tmp_path / "gs"))
    import growth_suite as gs
    importlib.reload(gs)
    class A: pass
    a = A(); a.fact = "My sister's cat is called Pickle"; a.question = "What is my sister's cat called?"; a.expected = "Pickle"
    gs.plant(a)
    assert gs.due(now=time.time()) == []
    d = gs.due(now=time.time() + 8 * 86400)
    assert {x["day"] for x in d} == {1, 7}
    b = A(); b.probe = d[0]["probe"]; b.day = 1; b.result = "false"
    gs.answer(b)
    r = gs.recall_row()
    assert r["false_memory_rate"] == 1.0 and r["correct_rate"] == 0.0
    hist = [{"agency": {"expectation_hit_rate": 0.8}}] * 5 + [{"agency": {"expectation_hit_rate": 0.5}}]
    g = gs.gate(history=hist)
    assert g["block"] and "agency.expectation_hit_rate" in g["why"][0]
    assert not gs.gate(history=[{"agency": {"expectation_hit_rate": 0.8}}] * 6)["block"]
    c = gs.contamination_row()
    assert c["probes"] == 1 and c["found_in_training_files"] == []
