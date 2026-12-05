"""Voice batch 2026-10-13, bridge side (runs in venv-voice): coalesce, low-confidence confirm, bridge log."""
import asyncio, io, sys, types
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------- runtime
@pytest.fixture
def bridge_lines(monkeypatch):
    lines = []
    fake = types.ModuleType("astra_discord")
    fake._log = lines.append
    monkeypatch.setitem(sys.modules, "astra_discord", fake)
    return lines


def _rt():
    from astra_voice import runtime
    rt = object.__new__(runtime.VoiceRuntime)
    rt._queue = asyncio.Queue(maxsize=8)
    rt._queued_by_speaker = Counter()
    rt.counters = Counter()
    rt.log = None
    return runtime, rt


def _put(rt, epoch, uid, seq, text):
    rt._queue.put_nowait((epoch, {"user_id": uid, "seq": seq, "text": text, "said_to": {"who": "astra"}}))
    rt._queued_by_speaker[uid] += 1


def test_coalesce_merges_same_speaker_keeps_others(bridge_lines):
    runtime, rt = _rt()
    first = {"user_id": 1, "seq": 2, "text": "Hello Astra.", "said_to": {}}
    _put(rt, 5, 1, 4, "Nice, voice works.")
    _put(rt, 5, 2, 5, "Other person.")
    _put(rt, 5, 1, 6, "So we reached voice chat.")
    out = rt._coalesce(5, first)
    assert out["seq"] == 6 and out["text"] == "Hello Astra. Nice, voice works. So we reached voice chat."
    assert rt._queue.qsize() == 1 and rt._queue.get_nowait()[1]["user_id"] == 2
    assert rt._queued_by_speaker[1] == 0 and rt.counters["turns_coalesced"] == 2
    assert any("merged waiting turns 2,4,6" in l for l in bridge_lines)


def test_coalesce_single_turn_unchanged(bridge_lines):
    runtime, rt = _rt()
    row = {"user_id": 1, "seq": 2, "text": "Hi", "said_to": {}}
    assert rt._coalesce(5, row) is row


def test_low_confidence(monkeypatch):
    from astra_voice import runtime
    monkeypatch.delenv("ASTRA_VOICE_LOWCONF_LOGPROB", raising=False)
    assert runtime._low_confidence({"avg_logprob": -0.95})
    assert not runtime._low_confidence({"avg_logprob": -0.5})
    assert not runtime._low_confidence({})
    monkeypatch.setenv("ASTRA_VOICE_LOWCONF_LOGPROB", "-0.6")
    assert runtime._low_confidence({"avg_logprob": -0.687})


def test_bridge_log_switch(monkeypatch, bridge_lines):
    from astra_voice import runtime
    monkeypatch.delenv("ASTRA_VOICE_BRIDGE_LOG", raising=False)
    runtime._bridge_log("[VOICE] joined x")
    monkeypatch.setenv("ASTRA_VOICE_BRIDGE_LOG", "0")
    runtime._bridge_log("[VOICE] hidden")
    assert bridge_lines == ["[VOICE] joined x"]


def test_switches_off_old_conversation_source():
    s = io.open(ROOT / "astra_voice" / "runtime.py", encoding="utf-8").read()
    for name in ("ASTRA_VOICE_COALESCE_TURNS", "ASTRA_VOICE_LOWCONF_CONFIRM", "ASTRA_VOICE_LEAN_PROMPT"):
        assert '_voice_switch("%s")' % name in s
    api = io.open(ROOT / "discord_voice_api.py", encoding="utf-8").read()
    assert "voice_lean.no_repeat_on()" in api and "brain.think(admitted_text" in api and api.count("brain.think(") == 1 and "voice_lean.clean_lines(body.get(\"recent_call\"))" in api

