"""build 76 (staged_group76): live-turn budget, room addressee (shadow), audio end-of-turn shadow, and the
people-graph readiness check. Synthetic inputs only: no microphone, no model server, no Astra process."""
from pathlib import Path
import json
import math
import os
import struct
import subprocess
import sys
import threading
import time

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import turn_budget as tb  # noqa: E402
import room_addressee as ra  # noqa: E402
import eot_audio as eot  # noqa: E402

MODEL = ROOT / "models" / "smart-turn-v3.2-cpu.onnx"


@pytest.fixture(autouse=True)
def _iso(tmp_path, monkeypatch):
    for k in ("ASTRA_LIVE_TURN_BUDGET_MS", "ASTRA_LIVE_TURN_BUDGET_SHARES", "ASTRA_ROOM_ADDRESSEE",
              "ASTRA_EOT_AUDIO_SHADOW", "ASTRA_EOT_AUDIO_PROBE_MS", "ASTRA_EOT_AUDIO_MODEL",
              "ASTRA_TIMELINE_EDGES", "ASTRA_PEOPLE_GRAPH_RECALL"):   # a machine's own env must not leak in
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(tb, "SIGNALS_PATH", tmp_path / "tb.jsonl")
    monkeypatch.setattr(tb, "COSTS_PATH", tmp_path / "tb_costs.json")
    monkeypatch.setattr(ra, "LOG_PATH", tmp_path / "ra.jsonl")
    monkeypatch.setattr(eot, "LOG_PATH", tmp_path / "eot.jsonl")
    ra._LINES.clear()
    yield


def _rows(p):
    return [json.loads(l) for l in Path(p).read_text().splitlines()] if Path(p).exists() else []


# ------------------------------------------------------------------ (a) ASTRA_LIVE_TURN_BUDGET_MS

def test_budget_off_is_exactly_the_old_call_and_writes_nothing():
    seen = []
    with tb.turn(speaker_kind="person") as b:
        assert b is tb.NULL and tb.current() is tb.NULL
        assert b.run("timeline", "t", lambda p: seen.append(p) or "full", default="") == "full"
        assert seen == [None]                      # chat_block gets partial=None: its old path
        assert b.optional("prompt", "x", lambda: 7) == 7
        assert b.can_start("regen", "r", est_ms=10 ** 9) is True
    assert not tb.SIGNALS_PATH.exists() and not tb.COSTS_PATH.exists()


@pytest.mark.parametrize("raw", ["", "0", "-5", "abc", "1.5"])
def test_budget_bad_values_are_off(monkeypatch, raw):
    monkeypatch.setenv("ASTRA_LIVE_TURN_BUDGET_MS", raw)
    assert tb.on() is False


def test_budget_which_turns(monkeypatch):
    monkeypatch.setenv("ASTRA_LIVE_TURN_BUDGET_MS", "20000")
    assert tb.applies(speaker_kind="person") is True
    assert tb.applies(speaker_kind="person", autonomous=True) is False      # her own solo turn
    assert tb.applies(speaker_kind="person", conversation=False) is False
    assert tb.applies(speaker_kind="agent") is False                       # Wren's tests: not unless marked
    with tb.marked(True):
        assert tb.applies(speaker_kind="agent") is True
        with tb.turn(speaker_kind="agent") as b:
            assert b.active and b.kind == "agent_marked"
    assert tb.applies(speaker_kind="agent") is False


def test_budget_shares_parse(monkeypatch):
    monkeypatch.setenv("ASTRA_LIVE_TURN_BUDGET_SHARES", "timeline=0.5, regen=x, prompt=2, other=0.3")
    assert tb.shares() == {"timeline": 0.5, "regen": 0.25, "prompt": 0.30}


def test_budget_fast_part_returns_its_value_and_learns_its_cost(monkeypatch):
    monkeypatch.setenv("ASTRA_LIVE_TURN_BUDGET_MS", "10000")
    with tb.turn() as b:
        assert b.run("timeline", "timeline_chat", lambda p: "whole", default="") == "whole"
    assert tb.estimate_ms("timeline_chat") is not None
    assert not tb.SIGNALS_PATH.exists()          # no overrun, no row


def test_budget_slow_part_uses_what_it_has_and_logs_the_overrun_then_the_late_cost(monkeypatch):
    monkeypatch.setenv("ASTRA_LIVE_TURN_BUDGET_MS", "2000")
    monkeypatch.setenv("ASTRA_LIVE_TURN_BUDGET_SHARES", "timeline=0.1")     # 200 ms share
    release = threading.Event()

    def slow(partial):
        partial("first recall")
        release.wait(3)
        return "first recall + latest results"

    with tb.turn() as b:
        t0 = time.perf_counter()
        out = b.run("timeline", "timeline_chat", slow, default="")
        waited = time.perf_counter() - t0
        assert out == "first recall"
        assert waited < 1.0
        # the share is spent: the next timeline part is not started
        assert b.run("timeline", "timeline_chat", lambda p: "again", default="") == ""
    release.set()
    for _ in range(50):
        if any(r.get("kind") == "late_finish" for r in _rows(tb.SIGNALS_PATH)):
            break
        time.sleep(0.05)
    rows = _rows(tb.SIGNALS_PATH)
    kinds = [(r["kind"], r.get("outcome")) for r in rows]
    assert ("overrun", "used_partial") in kinds
    assert ("overrun", "not_started_share_spent") in kinds
    assert ("turn", None) in kinds
    assert any(r["kind"] == "late_finish" and r["real_ms"] >= r["waited_ms"] for r in rows)
    assert not any(isinstance(v, str) and "recall" in v for r in rows for v in r.values())   # no text logged


def test_budget_slow_part_with_nothing_yet_gives_the_default(monkeypatch):
    monkeypatch.setenv("ASTRA_LIVE_TURN_BUDGET_MS", "1000")
    monkeypatch.setenv("ASTRA_LIVE_TURN_BUDGET_SHARES", "timeline=0.1")
    with tb.turn() as b:
        assert b.run("timeline", "t", lambda p: time.sleep(0.5) or "late", default="") == ""
    assert any(r.get("outcome") == "used_nothing" for r in _rows(tb.SIGNALS_PATH))


def test_budget_errors_inside_a_part_still_raise(monkeypatch):
    monkeypatch.setenv("ASTRA_LIVE_TURN_BUDGET_MS", "5000")
    with tb.turn() as b:
        with pytest.raises(ValueError):
            b.run("timeline", "t", lambda p: (_ for _ in ()).throw(ValueError("x")))


def test_budget_optional_parts_skip_once_the_prompt_share_is_spent(monkeypatch):
    monkeypatch.setenv("ASTRA_LIVE_TURN_BUDGET_MS", "1000")
    monkeypatch.setenv("ASTRA_LIVE_TURN_BUDGET_SHARES", "prompt=0.2")       # 200 ms
    with tb.turn() as b:
        b.note("prompt", "recent_dialogue", 250.0)                          # a mandatory part ran long
        assert b.optional("prompt", "lately", lambda: "LATELY", default=None) is None
    rows = _rows(tb.SIGNALS_PATH)
    assert any(r.get("outcome") == "finished_over_share" and r["item"] == "recent_dialogue" for r in rows)
    assert any(r.get("outcome") == "skipped" and r["item"] == "lately" for r in rows)


def test_budget_learned_cost_stops_a_part_that_would_not_fit(monkeypatch):
    monkeypatch.setenv("ASTRA_LIVE_TURN_BUDGET_MS", "1000")
    tb.observe_cost("situated", 900.0)                                       # learned: it costs ~900 ms
    with tb.turn() as b:
        assert b.optional("prompt", "situated", lambda: "S") is None         # 300 ms share < 900 ms
        assert b.optional("prompt", "artworks", lambda: "A") == "A"          # never seen: tried


def test_budget_regenerate_only_starts_when_it_fits(monkeypatch):
    monkeypatch.setenv("ASTRA_LIVE_TURN_BUDGET_MS", "10000")
    with tb.turn() as b:
        assert b.can_start("regen", "voice_regen", est_ms=1000) is True      # 2500 ms share
        assert b.can_start("regen", "voice_regen", est_ms=4000) is False     # this turn's generate took 4 s
    assert any(r.get("outcome") == "not_started" for r in _rows(tb.SIGNALS_PATH))


def test_timeline_chat_block_hands_over_its_first_recall(monkeypatch):
    import timeline
    monkeypatch.setattr(timeline, "on", lambda sw: True)
    monkeypatch.setattr(timeline, "opt_in", lambda sw: False)
    monkeypatch.setattr(timeline, "moments", lambda *a, **k: [{"kind": "result"}])
    monkeypatch.setattr(timeline, "recall", lambda *a, **k: [("w", {"kind": "result"}, 1.0)])
    monkeypatch.setattr(timeline, "render", lambda picked, rows=None, width=200: f"R{len(picked)}")
    monkeypatch.setattr(timeline, "asks_block", lambda allm: "")
    got = []
    assert timeline.chat_block("what did you find", partial=got.append) == "R1"
    assert got == ["R1"]
    assert timeline.chat_block("what did you find") == "R1"                  # partial=None: old path


def test_memory_agent_and_app_carry_the_budget_hooks():
    ma = (ROOT / "memory_agent.py").read_text(encoding="utf-8")
    assert ma.count("__import__('turn_budget').current().run(") == 2
    for item in ("about_person", "speaker_digest", "artworks", "situated", "lately", "said_first",
                 "record_behind", "recent_dialogue", "watch_context", "voice_regen"):
        assert f"'{item}'" in ma, item
    assert "_tb_r.can_start('regen', 'voice_regen', est_ms=_tb_gen_ms)" in ma
    app = (ROOT / "app.py").read_text(encoding="utf-8")
    assert 'marked(data.get("live_budget") is True)' in app


# ------------------------------------------------------------------ (b) ASTRA_ROOM_ADDRESSEE

FACE_LOOKING = {"at": None, "names": ["Jasper"], "looking_names": ["Jasper"], "looking": True}
FACE_AWAY = {"at": None, "names": ["Jasper", "Liam"], "looking_names": [], "looking": False}


def _face(f, now):
    return dict(f, at=now)


def test_room_addressee_off_does_nothing():
    assert ra.mode() == "off"
    assert ra.for_turn("Astra, are you there?", speaker="Jasper", face=None) is None
    with ra.turn_fact({"said_to": "me"}):
        assert ra.current_fact() is None
    assert not ra.LOG_PATH.exists()


def test_room_addressee_name_spoken_to_her(monkeypatch):
    monkeypatch.setenv("ASTRA_ROOM_ADDRESSEE", "shadow")
    j = ra.judge("Astra, what do you think of the rain?", speaker="Jasper", face=None)
    assert j["said_to"] == "me" and j["confidence"] >= 0.8


def test_room_addressee_her_name_only_mentioned_is_not_to_her(monkeypatch):
    monkeypatch.setenv("ASTRA_ROOM_ADDRESSEE", "shadow")
    now = time.time()
    j = ra.judge("Did you hear what Astra said earlier?", speaker="Jasper", face=_face(FACE_AWAY, now), now=now)
    assert j["said_to"] != "me"


def test_room_addressee_name_spoken_to_someone_else(monkeypatch):
    monkeypatch.setenv("ASTRA_ROOM_ADDRESSEE", "shadow")
    now = time.time()
    j = ra.judge("Liam, could you pass me the charger?", speaker="Jasper", face=_face(FACE_AWAY, now), now=now)
    assert j["said_to"] == "Liam"


def test_room_addressee_plural_address_is_the_room(monkeypatch):
    monkeypatch.setenv("ASTRA_ROOM_ADDRESSEE", "shadow")
    now = time.time()
    j = ra.judge("What do you all want for dinner?", speaker="Jasper", face=_face(FACE_AWAY, now), now=now)
    assert j["said_to"] == "the room"


def test_room_addressee_gaze_decides_an_unnamed_line(monkeypatch):
    monkeypatch.setenv("ASTRA_ROOM_ADDRESSEE", "shadow")
    now = time.time()
    j = ra.judge("how was your morning", speaker="Jasper", face=_face(FACE_LOOKING, now), now=now)
    assert j["said_to"] == "me" and "gaze: looking at me" in j["how"]
    j2 = ra.judge("how was your morning", speaker="Jasper", face=_face(FACE_AWAY, now), now=now)
    assert j2["said_to"] == "Liam"                   # nobody looking at me, one other person here
    j3 = ra.judge("how was your morning", speaker=None, face=None, now=now)
    assert j3["said_to"] in ("unclear", "me")


def test_room_addressee_reply_straight_after_her_line(monkeypatch):
    monkeypatch.setenv("ASTRA_ROOM_ADDRESSEE", "shadow")
    now = time.time()
    ra.note_line("astra", now - 4, now - 2, to="Jasper")
    j = ra.judge("yes I think so, why?", speaker="Jasper", face=None, now=now)
    assert j["said_to"] == "me" and "follow_up" in j["text_reason"]


def test_room_addressee_shadow_logs_but_keeps_the_prompt_unchanged(monkeypatch):
    monkeypatch.setenv("ASTRA_ROOM_ADDRESSEE", "shadow")
    j = ra.for_turn("Astra, are you awake?", speaker="Jasper", face=None)
    assert j["said_to"] == "me"
    with ra.turn_fact(j):
        assert ra.current_fact() is None
    rows = _rows(ra.LOG_PATH)
    assert rows and rows[0]["mode"] == "shadow" and rows[0]["words"] == 4
    assert "Astra, are you awake?" not in ra.LOG_PATH.read_text()          # no transcript text


def test_room_addressee_on_gives_one_capped_fact(monkeypatch):
    monkeypatch.setenv("ASTRA_ROOM_ADDRESSEE", "1")
    j = ra.for_turn("Astra, are you awake?", speaker="Jasper", face=None)
    with ra.turn_fact(j):
        f = ra.current_fact()
    assert f.startswith("said to: me (") and len(f) <= ra.FACT_CHARS
    assert ra.current_fact() is None                 # only for that turn


def test_participant_verdicts_do_not_change_with_the_switch(monkeypatch):
    import participant
    lines = ["Astra, what time is it?", "Liam could you pass me that", "um", "goodbye Astra",
             "[laughter]", "did you see what Astra did yesterday at the park"]
    now = time.time()
    verdicts = {}
    for mode in ("0", "shadow", "1"):
        monkeypatch.setenv("ASTRA_ROOM_ADDRESSEE", mode)
        p = participant.Participant()
        verdicts[mode] = [p.should_respond(t, face=_face(FACE_AWAY, now)) for t in lines]
    assert verdicts["0"] == verdicts["shadow"] == verdicts["1"]
    p = participant.Participant()
    monkeypatch.setenv("ASTRA_ROOM_ADDRESSEE", "shadow")
    assert p.should_respond(lines[0], face=_face(FACE_LOOKING, now)) == "YES"
    assert p.face_when_heard(lines[0])["names"] == ["Jasper"]
    assert p.last_addressee["said_to"] == "me"


def test_app_room_hooks_present():
    app = (ROOT / "app.py").read_text(encoding="utf-8")
    assert app.count("face=last_face_seen)") == 2                          # both should_respond calls
    import re  # build 80 widened this line to "with _ra.turn_fact(_ra_j), _portrait_turn_fact(_pc_t):" on purpose
    assert re.search(r"with (?:__import__\(\"turn_budget\"\)\.marked\([^\n]*?\), )?_ra\.turn_fact\(_ra_j\)", app) and '_ra.note_line("astra", _ra_t0, time.time(), to=_spk)' in app
    ma = (ROOT / "memory_agent.py").read_text(encoding="utf-8")
    assert "context['said_to'] = _ra_fact" in ma


# ------------------------------------------------------------------ (c) ASTRA_EOT_AUDIO_SHADOW

def _tone(amp, n=1024, rate=16000, hz=220.0):
    return struct.pack("%dh" % n, *[int(round(amp * math.sin(2 * math.pi * hz * i / rate))) for i in range(n)])


class _FakeStream:
    def __init__(self, chunks):
        self.chunks = list(chunks)

    def read(self, n, exception_on_overflow=False):
        return self.chunks.pop(0) if self.chunks else _tone(0)

    def stop_stream(self):
        pass

    def close(self):
        pass


def _listen(chunks):
    import ears
    e = ears.AstraEars(lazy=True)
    e._microphone_allowed = lambda: True
    e._ensure_ready = lambda: True
    e._open_stream = lambda: _FakeStream(chunks)
    e._finish = lambda frames: f"heard {len(frames)}"
    e._kick_draft = lambda frames, refresh: None
    return e.listen()


def _wait_rows(kind, n, timeout=20.0):
    t = time.time()
    while time.time() - t < timeout:
        rows = [r for r in _rows(eot.LOG_PATH) if r.get("kind") == kind]
        if len(rows) >= n:
            return rows
        time.sleep(0.05)
    return [r for r in _rows(eot.LOG_PATH) if r.get("kind") == kind]


SPEECH, QUIET = _tone(3000), _tone(20)
# speech 1 s, a 0.45 s pause, speech 0.6 s, then quiet until the fixed 1.15 s gap ends the turn
UTTERANCE = [SPEECH] * 16 + [QUIET] * 7 + [SPEECH] * 10 + [QUIET] * 25


def test_eot_off_loads_nothing_and_the_ears_return_the_same():
    assert eot.listener(1024, 16000, 1.15) is None
    assert _listen(UTTERANCE) == _listen(UTTERANCE)
    assert not eot.LOG_PATH.exists()


def test_eot_shadow_logs_each_pause_with_what_really_happened(monkeypatch):
    monkeypatch.setenv("ASTRA_EOT_AUDIO_SHADOW", "1")
    monkeypatch.setattr(eot, "score", lambda pcm: 0.25 if len(pcm) < 16000 * 1.5 else 0.9)
    off = None
    with monkeypatch.context() as m:
        m.setenv("ASTRA_EOT_AUDIO_SHADOW", "0")
        off = _listen(UTTERANCE)
    on = _listen(UTTERANCE)
    assert on == off                                  # no behaviour change
    rows = _wait_rows("pause", 2)
    assert [r["outcome"] for r in rows] == ["resumed", "fixed_gap_end"]
    assert rows[0]["complete"] is False and rows[1]["complete"] is True
    assert rows[0]["probe_ms"] == 192 and rows[0]["fixed_gap_ms"] == 1150
    eot.note_continuation(False, utt=rows[1]["utt"])
    assert _wait_rows("continuation", 1)[0]["got_more"] is False


def test_eot_missing_model_is_logged_once_and_never_breaks_listening(monkeypatch, tmp_path):
    monkeypatch.setenv("ASTRA_EOT_AUDIO_SHADOW", "1")
    monkeypatch.setenv("ASTRA_EOT_AUDIO_MODEL", str(tmp_path / "absent.onnx"))
    monkeypatch.setitem(eot._STATE, "model", None)
    monkeypatch.setitem(eot._STATE, "error", None)
    assert _listen(UTTERANCE).startswith("heard")
    rows = _wait_rows("pause", 2)
    assert all(r["prob"] is None for r in rows)
    assert any(r.get("kind") == "unavailable" for r in _rows(eot.LOG_PATH))


@pytest.mark.skipif(not MODEL.is_file(), reason="Smart Turn ONNX not beside this tree")
def test_eot_real_model_scores_on_cpu(monkeypatch):
    pytest.importorskip("onnxruntime")
    pytest.importorskip("transformers")
    import hashlib
    import numpy as np
    assert hashlib.sha256(MODEL.read_bytes()).hexdigest() == eot.MODEL_SHA256
    monkeypatch.setenv("ASTRA_EOT_AUDIO_MODEL", str(MODEL))
    monkeypatch.setitem(eot._STATE, "model", None)
    monkeypatch.setitem(eot._STATE, "error", None)
    t = np.arange(16000 * 2) / 16000.0
    audio = (0.2 * np.sin(2 * np.pi * 180 * t) * (1 + np.sin(2 * np.pi * 3 * t))).astype(np.float32)
    eot.score(audio)                                   # warm
    t0 = time.perf_counter()
    p = eot.score(np.concatenate([audio, np.zeros(3200, np.float32)]))
    ms = (time.perf_counter() - t0) * 1000
    assert p is not None and 0.0 <= p <= 1.0
    print(f"smart-turn prob={p:.3f} cpu_ms={ms:.1f}")
    assert ms < 2000


def test_ears_and_app_carry_the_eot_hooks():
    e = (ROOT / "ears.py").read_text(encoding="utf-8")
    assert e.count("_eot.") == 4 and "ASTRA_EARS_LEVEL" in e      # on top of build 75
    app = (ROOT / "app.py").read_text(encoding="utf-8")
    assert 'note_continuation(bool(_continuation), utt=_eot_utt)' in app


# ------------------------------------------------------------------ people graph local addressee (build 76 follow-up)

def test_people_graph_local_edge_always_includes_her_when_addressee_is_off():
    import people_graph as pg
    refs = pg.edges("Jasper", "Liam, could you pass me the charger?", present=["Jasper", "Liam"])
    assert "Astra" in refs["to"]                    # today's always-me behaviour


def test_people_graph_local_edge_uses_the_room_guess_when_addressee_is_on(monkeypatch):
    import people_graph as pg
    monkeypatch.setenv("ASTRA_ROOM_ADDRESSEE", "1")
    refs = pg.edges("Jasper", "Liam, could you pass me the charger?", present=["Jasper", "Liam"])
    assert "Liam" in refs["to"] and "Astra" not in refs["to"]
    refs_me = pg.edges("Jasper", "Astra, are you awake?", present=["Jasper", "Liam"])
    assert "Astra" in refs_me["to"]


def test_people_graph_local_edge_room_and_unclear_name_nobody(monkeypatch):
    import people_graph as pg
    monkeypatch.setenv("ASTRA_ROOM_ADDRESSEE", "1")
    now = time.time()
    with ra.turn_fact({"said_to": "the room", "band": "medium", "how": ["words: a plural address"],
                       "text_reason": "a plural address"}):
        refs = pg.edges("Jasper", "What do you all want for dinner?")
    assert "Astra" not in refs["to"]
    with ra.turn_fact({"said_to": "unclear", "band": "low", "how": [], "text_reason": "unclear"}):
        refs2 = pg.edges("Jasper", "hm anyway")
    assert refs2["to"] == []


def test_people_graph_shadow_keeps_today_and_logs_what_it_would_record(monkeypatch):
    import people_graph as pg
    monkeypatch.setenv("ASTRA_ROOM_ADDRESSEE", "shadow")
    refs = pg.edges("Jasper", "Liam, could you pass me the charger?", present=["Jasper", "Liam"])
    assert "Astra" in refs["to"]                                 # today's behaviour
    rows = [r for r in _rows(ra.LOG_PATH) if r.get("kind") == "edge"]
    assert rows and rows[0]["mode"] == "shadow"
    assert rows[0]["would_to"] == ["Liam"] and rows[0]["said_to"] == "Liam"
    assert "charger" not in ra.LOG_PATH.read_text()


def test_people_graph_prefers_the_judgement_from_this_turn(monkeypatch):
    import people_graph as pg
    monkeypatch.setenv("ASTRA_ROOM_ADDRESSEE", "1")
    with ra.turn_fact({"said_to": "Liam", "band": "high", "how": ["words: in_first_words"],
                       "text_reason": "in_first_words"}):
        refs = pg.edges("Jasper", "what do you think")          # no name in the text
    assert refs["to"] == ["Liam"]


def test_people_graph_discord_voice_path_is_unchanged(monkeypatch):
    import people_graph as pg, voice_lean
    monkeypatch.setenv("ASTRA_ROOM_ADDRESSEE", "1")
    monkeypatch.setattr(voice_lean, "current", lambda: {"lean": True})
    refs = pg.edges("Jasper", "Liam, could you pass me the charger?", present=["Jasper", "Liam"])
    # Discord voice only admits lines said to her (the room-addressee switch does not apply here)
    assert "Astra" in refs["to"]


# ------------------------------------------------------------------ (d) people graph readiness

def test_people_graph_readiness_static_check():
    tool = ROOT / "tools" / "pg_readiness.py"
    if not tool.is_file():
        pytest.skip("pg_readiness.py not in this tree")
    r = subprocess.run([sys.executable, str(tool), str(ROOT)], capture_output=True, text=True, timeout=120)
    print(r.stdout)
    assert r.returncode == 0, r.stdout + r.stderr


def test_people_graph_switches_default_off_when_unset():
    import people_graph
    assert people_graph.edges_on() is False and people_graph.recall_on() is False
