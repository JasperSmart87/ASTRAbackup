"""Voice-addressing batch 2026-10-13 (bridge side, venv-voice): attention window, ask-if-unsure, skip log."""
import asyncio, sys, types
from collections import Counter, deque

import pytest


@pytest.fixture
def lines(monkeypatch):
    out = []
    fake = types.ModuleType("astra_discord")
    fake._log = out.append
    monkeypatch.setitem(sys.modules, "astra_discord", fake)
    for k in ("ASTRA_VOICE_ATTENTION_WINDOW", "ASTRA_VOICE_ASK_IF_UNSURE", "ASTRA_VOICE_SKIP_LOG",
              "ASTRA_VOICE_ATTENTION_S", "ASTRA_VOICE_ASK_GAP_S"):
        monkeypatch.delenv(k, raising=False)
    return out


def _rt():
    from astra_voice import runtime
    rt = object.__new__(runtime.VoiceRuntime)
    rt._queue = asyncio.Queue(maxsize=8)
    rt._queued_by_speaker = Counter()
    rt.counters = Counter()
    rt.log = None
    rt.epoch = 3
    rt._attention, rt._asked_at, rt._last_ask = {}, {}, 0.0
    rt._recent_call = deque(maxlen=6)
    return runtime, rt


def _row(seq, text, who, conf, reason, uid=7, name="Morgan"):
    return {"user_id": uid, "name": name, "seq": seq, "text": text,
            "said_to": {"who": who, "confidence": conf, "reason": reason}}


def test_attention_window_takes_followups(lines):
    runtime, rt = _rt()
    rt._attention["7"] = runtime.time.monotonic() + 45
    out = rt._address_fallback(_row(24, "What is your opinion?", "astra", 0.3, "question_after_pause"), {"who": "astra", "confidence": 0.3, "reason": "question_after_pause"})
    assert out["said_to"] == {"who": "astra", "confidence": 0.6, "reason": "attention_window"}
    out = rt._address_fallback(_row(25, "That's far enough. Yeah.", None, 0.0, "unclear"), {"who": None, "confidence": 0.0, "reason": "unclear"})
    assert out is not None and rt.counters["attention_window_turns"] == 2


def test_window_not_for_lines_aimed_at_someone_else(lines):
    runtime, rt = _rt()
    rt._attention["7"] = runtime.time.monotonic() + 45
    said = {"who": "760197816001364008", "confidence": 0.8, "reason": "name_in_first_words"}
    assert rt._address_fallback(_row(26, "Jasper, what do you think?", said["who"], 0.8, said["reason"]), said) is None
    assert any("aimed at someone else" in l for l in lines)


def test_window_expired_question_asks_once_then_rate_limited(lines):
    runtime, rt = _rt()
    rt._attention["7"] = runtime.time.monotonic() - 1
    said = {"who": "astra", "confidence": 0.3, "reason": "question_after_pause"}
    assert rt._address_fallback(_row(24, "What is your opinion?", "astra", 0.3, said["reason"]), said) is None
    epoch, ask = rt._queue.get_nowait()
    assert ask["_ask"] and ask["seq"] == 24
    assert rt._attention["7"] > runtime.time.monotonic()  # his answer lands in the window
    rt._attention.clear()
    assert rt._address_fallback(_row(25, "Do you know who you're talking to?", "astra", 0.3, said["reason"]), said) is None
    assert rt._queue.empty()
    assert any("asked recently" in l for l in lines)


def test_question_outside_window_with_no_guess_asks(lines):
    runtime, rt = _rt()
    said = {"who": None, "confidence": 0.0, "reason": "unclear"}
    rt._address_fallback(_row(30, "Is that something you can derive?", None, 0.0, "unclear"), said)
    assert rt._queue.qsize() == 1


def test_plain_unaddressed_line_is_logged_with_score(lines):
    runtime, rt = _rt()
    said = {"who": None, "confidence": 0.0, "reason": "unclear"}
    assert rt._address_fallback(_row(31, "You just get lucky for some reason.", None, 0.0, "unclear"), said) is None
    assert any("skipped seq 31 from Morgan: to_her None 0.0 (unclear) -- not addressed to me" in l for l in lines)


def test_switches_off_old_behaviour(lines, monkeypatch):
    for k in ("ASTRA_VOICE_ATTENTION_WINDOW", "ASTRA_VOICE_ASK_IF_UNSURE", "ASTRA_VOICE_SKIP_LOG"):
        monkeypatch.setenv(k, "0")
    runtime, rt = _rt()
    rt._attention["7"] = runtime.time.monotonic() + 45
    said = {"who": "astra", "confidence": 0.3, "reason": "question_after_pause"}
    assert rt._address_fallback(_row(24, "What is your opinion?", "astra", 0.3, said["reason"]), said) is None
    assert rt._queue.empty() and not any("skipped" in l for l in lines)


def test_coalesce_never_swallows_an_ask(lines):
    runtime, rt = _rt()
    rt._queue.put_nowait((3, dict(_row(5, "x", "astra", 0.3, "r"), _ask=True)))
    rt._queued_by_speaker[7] += 1
    out = rt._coalesce(3, _row(4, "first", "astra", 0.9, "n"))
    assert out["text"] == "first" and rt._queue.qsize() == 1


def test_wiring_source():
    import io
    from pathlib import Path
    s = io.open(Path(__file__).resolve().parents[1] / "astra_voice" / "runtime.py", encoding="utf-8").read()
    assert "row = self._address_fallback(row, said)" in s and 'ASK_LINE = "Was that for me?"' in s
    assert 'self._attention[str(to)] = time.monotonic() + _attention_s()' in s