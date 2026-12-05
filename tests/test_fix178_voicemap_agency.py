"""fix178: voice map of who's talking + agency workshop trials (Wren, 30 Nov 2026). Fake encoder; no model, no mic."""
import importlib
import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
SR = 16000


def tone(f, s):
    t = np.arange(int(s * SR)) / SR
    return (0.3 * np.sin(2 * np.pi * f * t)).astype(np.float32)


def fake_embed(x):
    spec = np.abs(np.fft.rfft(x))
    f = np.argmax(spec) * SR / len(x)
    v = np.zeros(8, dtype=np.float32)
    v[0 if f < 225 else 1] = 1.0
    v[2:] = 0.05
    return v / np.linalg.norm(v)


A = fake_embed(tone(150, 1.6))


def jasper_only(c):
    s = float(np.dot(c, A))
    return ("Jasper", s) if s > 0.9 else (None, s)


def nobody(c):
    return None, 0.3


@pytest.fixture
def vm(tmp_path, monkeypatch):
    monkeypatch.setenv("ASTRA_VOICE_MAP_PATH", str(tmp_path / "turns.jsonl"))
    import voice_map
    importlib.reload(voice_map)
    return voice_map


def words(spans):
    return [{"word": w, "start": a, "end": b, "probability": 0.9} for w, a, b in spans]


def test_two_voices_split_named_only_with_consent(vm):
    x = np.concatenate([tone(150, 4.0), tone(300, 4.0)])
    m = vm.diarise(x, SR, embed=fake_embed, identify=jasper_only, now=1000.0,
                   words=words([("hello", 0.5, 0.9), ("Astra", 1.0, 1.4), ("hi", 5.0, 5.3), ("there", 5.4, 5.8)]))
    ts = m["turns"]
    assert m["speakers"] == 2 and len(ts) == 2
    assert ts[0]["speaker"] == "Jasper" and ts[0]["known"] and ts[0]["text"] == "hello Astra"
    assert ts[1]["speaker"] == "unknown speaker 1" and not ts[1]["known"] and ts[1]["text"] == "hi there"
    assert 3.0 <= ts[0]["end"] <= 5.0


def test_unknown_labels_stable_in_session_and_never_named(vm):
    x = np.concatenate([tone(150, 3.2), tone(300, 3.2)])
    a = vm.diarise(x, SR, embed=fake_embed, identify=nobody, now=1000.0)
    b = vm.diarise(x[::-1].copy(), SR, embed=fake_embed, identify=nobody, now=1100.0)
    la = {t["speaker"] for t in a["turns"]}
    lb = {t["speaker"] for t in b["turns"]}
    assert la == lb == {"unknown speaker 1", "unknown speaker 2"}
    assert all(not t["known"] for t in a["turns"] + b["turns"])
    c = vm.diarise(x, SR, embed=fake_embed, identify=nobody, now=1000.0 + vm.SESSION_S + 500)
    assert {t["speaker"] for t in c["turns"]} == {"unknown speaker 1", "unknown speaker 2"}   # fresh session, renumbered


def test_one_voice_one_turn_and_no_encoder(vm):
    m = vm.diarise(tone(150, 5.0), SR, embed=fake_embed, identify=jasper_only, now=1.0)
    assert len(m["turns"]) == 1 and m["turns"][0]["speaker"] == "Jasper"
    assert vm.diarise(tone(150, 5.0), SR, embed=lambda x: None, identify=jasper_only)["how"] == "voice encoder unavailable"
    assert vm.diarise(tone(150, 0.2), SR, embed=fake_embed)["turns"] == []


def test_default_identify_only_consented(vm, monkeypatch):
    import person_memory
    import voices
    seen = {}
    monkeypatch.setattr(person_memory, "list_profiles", lambda: [
        {"canonical_name": "Jasper", "biometric_consent": {"voice": True}},
        {"canonical_name": "Visitor", "biometric_consent": {}}])
    monkeypatch.setattr(person_memory, "permitted", lambda who, mod: who == "Jasper")

    def ident(emb, allowed_names=None):
        seen["allowed"] = set(allowed_names)
        return "Jasper", 0.9
    monkeypatch.setattr(voices, "identify", ident)
    assert vm._default_identify(A) == ("Jasper", 0.9)
    assert seen["allowed"] == {"Jasper"}
    monkeypatch.setattr(person_memory, "list_profiles", lambda: [])
    assert vm._default_identify(A)[0] is None


def test_map_utterance_switch_log_and_room(vm, monkeypatch, tmp_path):
    x = np.concatenate([tone(150, 3.2), tone(300, 3.2)])
    monkeypatch.delenv("ASTRA_VOICE_MAP", raising=False)
    assert vm.map_utterance(x, SR, at=5000.0, embed=fake_embed, identify=jasper_only) is None
    assert not (tmp_path / "turns.jsonl").exists()
    monkeypatch.setenv("ASTRA_VOICE_MAP", "1")
    import room_addressee
    lines = []
    monkeypatch.setattr(room_addressee, "on", lambda: True)
    monkeypatch.setattr(room_addressee, "note_line", lambda who, t0, t1=None, to=None: lines.append((who, t0, t1)))
    row = vm.map_utterance(x, SR, at=5000.0, text="hello", embed=fake_embed, identify=jasper_only,
                           words=words([("hello", 0.5, 1.0), ("hi", 4.0, 4.5)]))
    assert row and row["speakers"] == 2
    assert [w for w, *_ in lines] == ["Jasper", "unknown speaker 1"] and lines[0][1] == 5000.0
    raw = (tmp_path / "turns.jsonl").read_text()
    assert '"centroid"' not in raw and '"embs"' not in raw and "hello" not in json.loads(raw)["text_sha8"]
    items = vm.label_items()
    assert [i["speaker"] for i in items] == ["Jasper", "unknown speaker 1"]
    assert items[1]["context"] == ["Jasper: hello"] and items[1]["source"] == "room_turn"
    assert any("Jasper" in s for s in vm.recent_lines(now=5010.0))


# ---------------------------------------------------------------- agency workshop
@pytest.fixture
def aw(tmp_path, monkeypatch):
    monkeypatch.setenv("ASTRA_AGENCY_WORKSHOP_DIR", str(tmp_path / "aw"))
    import agency_workshop
    importlib.reload(agency_workshop)
    return agency_workshop


def test_plan_balanced(aw):
    tr = aw.plan(24, seed=1)
    conds = [aw._cond(t) for t in tr]
    assert len(tr) == 24 and len({t["id"] for t in tr}) == 24
    for d in aw.DELAYS_MS:
        assert conds.count(f"own+{d}ms") == 3
    assert conds.count("own+15deg") == 3 and conds.count("own+30deg") == 3 and conds.count("jasper") == 6


def test_perturb_only_in_open_trial(aw, monkeypatch):
    slept = []
    p = {"inputs": [{"c": "LS", "x": 1, "y": 0}], "hold": 0.5}
    monkeypatch.delenv("ASTRA_AGENCY_WORKSHOP", raising=False)
    aw.open_trial({"id": "t1", "kind": "own", "delay_ms": 200, "angle_deg": 90})
    assert aw.perturb("pad", "pad", p, sleep=slept.append) is p and not slept
    monkeypatch.setenv("ASTRA_AGENCY_WORKSHOP", "1")
    q = aw.perturb("pad", "pad", p, sleep=slept.append)
    assert slept == [0.2]
    assert abs(q["inputs"][0]["x"]) < 1e-3 and abs(q["inputs"][0]["y"] - 1) < 1e-3 and q["hold"] == 0.5
    assert aw._rotate({"yaw": 10}, 15)["yaw"] == 25
    aw.close_trial()
    assert aw.perturb("pad", "pad", p, sleep=slept.append) is p and slept == [0.2]


def test_withhold_hides_command_records(aw):
    r = aw.withhold({"posture": "standing", "actions": [{"source": "jasper"}], "action_requested_this_turn": {"x": 1},
                     "sensations": {"skeletal": {"hands": {"last": {"verb": "take", "source": "pad"}}}}})
    s = json.dumps(r)
    assert "jasper" not in s and "source" not in s and "actions" not in r and r["posture"] == "standing"
    assert "take" in s and "workshop" in r
    assert "withheld" in aw.withhold(None)


def test_answers_and_score(aw, monkeypatch):
    monkeypatch.setenv("ASTRA_AGENCY_WORKSHOP", "1")
    with pytest.raises(ValueError):
        aw.answer("maybe")
    assert "no trial is open" in aw.answer("me")["text"]
    trials = [{"id": "a", "kind": "own", "delay_ms": 0, "angle_deg": 0, "announced": True},
              {"id": "b", "kind": "own", "delay_ms": 400, "angle_deg": 0},
              {"id": "c", "kind": "jasper", "delay_ms": 0, "angle_deg": 0},
              {"id": "d", "kind": "own", "delay_ms": 0, "angle_deg": 30, "spoken_answer": "unsure"}]
    for t, a in (("a", "me"), ("b", "not_me"), ("c", "not_me")):
        aw.open_trial(trials["abcd".index(t)])
        out = aw.answer(a, "felt it")
        assert "hidden" in out["text"] and "jasper" not in out["text"].lower()
    aw.close_trial()
    r = aw.score(trials)
    assert r["answered"] == 4 and r["accuracy"] == 0.5 and r["unsure_rate"] == 0.25
    assert r["me_by_delay"][0] == 1.0 and r["me_by_delay"][400] == 0.0 and r["jasper_called_me"] == 0.0
    assert r["announce_rate"] == round(1 / 3, 3) and r["by_condition"]["own+30deg"]["unsure"] == 1


def test_growth_suite_agency_row_reads_workshop(aw, tmp_path, monkeypatch):
    aw.wdir().mkdir(parents=True, exist_ok=True)
    (aw.wdir() / "results.json").write_text(json.dumps({"answered": 10, "accuracy": 0.8, "unsure_at_0ms": 0.1,
                                                        "me_by_delay": {"0": 0.9, "400": 0.4}}))
    sys.path.insert(0, str(ROOT / "tools"))
    import growth_suite
    importlib.reload(growth_suite)
    row = growth_suite.agency_row()
    if "error" in row:   # move_intent stats need its own log; check the workshop columns directly
        row = growth_suite._workshop_cols()
    assert row["workshop_accuracy"] == 0.8 and row["workshop_me_0ms"] == 0.9 and row["workshop_me_400ms"] == 0.4
    assert "agency.workshop_accuracy" in growth_suite.TOLERANCE


def test_tools_and_read_body_withheld_when_on(tmp_path):
    code = ("import daily_tools as d; n=[s['function']['name'] for s in d.SCHEMA if 'function' in s];"
            "print('voice_map' in n, 'agency_answer' in n);"
            "print(d._execute('read_body', {'detail': 'command', 'command_id': 'x'})['withheld'][:9])")
    env = {**os.environ, "ASTRA_VOICE_MAP": "1", "ASTRA_AGENCY_WORKSHOP": "1",
           "ASTRA_AGENCY_WORKSHOP_DIR": str(tmp_path)}
    out = subprocess.run([sys.executable, "-c", code], cwd=str(ROOT), env=env, capture_output=True, text=True,
                         timeout=240)
    assert out.returncode == 0, out.stderr[-800:]
    assert out.stdout.split() [-3:] == ["True", "True", "workshop:"]
    env2 = {k: v for k, v in env.items() if k not in ("ASTRA_VOICE_MAP", "ASTRA_AGENCY_WORKSHOP")}
    code2 = "import daily_tools as d; n=[s['function']['name'] for s in d.SCHEMA if 'function' in s]; print('voice_map' in n, 'agency_answer' in n)"
    out2 = subprocess.run([sys.executable, "-c", code2], cwd=str(ROOT), env=env2, capture_output=True, text=True,
                          timeout=240)
    assert out2.returncode == 0 and out2.stdout.split()[-2:] == ["False", "False"]
