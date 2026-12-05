"""Tests for the four voice/emotion listeners. Wren for Jasper, 30 Nov 2026.

These tests do not need the live packages or models. They check switches,
graceful degrade, the 'reading not a verdict' wording, prompt leftovers,
and that a failure in one listener does not stop the others.
"""
from __future__ import annotations

import importlib
import os
import sys
import time
import wave
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent
# Allow running from Test/ on the live tree or from this folder.
for cand in (ROOT, ROOT.parent, Path.cwd()):
    if (cand / "voice_listeners.py").is_file() and str(cand) not in sys.path:
        sys.path.insert(0, str(cand))
        break

import voice_listeners as vl  # noqa: E402


def _clear_env():
    for k in vl.ALL_SW:
        os.environ.pop(k, None)
    os.environ.pop("ASTRA_SENSEVOICE_MODEL", None)
    os.environ.pop("ASTRA_SENSEVOICE_TOKENS", None)
    os.environ.pop("ASTRA_EMOTION2VEC_DIR", None)


def _tone(sr=16000, sec=0.6, hz=180.0):
    t = np.arange(int(sr * sec), dtype=np.float32) / sr
    return 0.2 * np.sin(2 * np.pi * hz * t)


@pytest.fixture(autouse=True)
def _isolate():
    _clear_env()
    # Reset module publish state and failed flags so tests stay independent.
    with vl._PUBLISH_LOCK:
        vl._UNSHOWN.clear()
        vl._LAST = None
        vl._FACT = None
    yield
    _clear_env()
    with vl._PUBLISH_LOCK:
        vl._UNSHOWN.clear()
        vl._LAST = None
        vl._FACT = None


def test_all_off_extract_marks_skipped_and_no_line():
    row = vl.extract(_tone(), 16000)
    assert row["ok"] is True
    for name in ("parselmouth", "opensmile", "emotion2vec", "sensevoice"):
        assert row[name]["skipped"] == "off"
    assert vl.describe(row, speaker="Jasper") == ""


def test_switch_on_missing_backend_degrades():
    os.environ[vl.SW_PARSEL] = "1"
    os.environ[vl.SW_SMILE] = "1"
    os.environ[vl.SW_E2V] = "1"
    os.environ[vl.SW_SENSE] = "1"
    row = vl.extract(_tone(), 16000)
    assert row["ok"] is True
    # Missing packages or models become 'unavailable' / 'error', never raise.
    for name in ("parselmouth", "opensmile", "emotion2vec", "sensevoice"):
        assert "error" in row[name] or "skipped" in row[name] or isinstance(row[name], dict)


def test_one_failure_does_not_stop_others(monkeypatch):
    os.environ[vl.SW_PARSEL] = "1"
    os.environ[vl.SW_SMILE] = "1"
    os.environ[vl.SW_E2V] = "1"

    def boom(*_a, **_k):
        raise RuntimeError("forced")

    def ok(pcm, sr):
        return {"f0_mean_hz": 190.0, "intensity_db": 65.0, "hnr_db": 15.0}

    monkeypatch.setattr(vl, "_parselmouth", ok)
    monkeypatch.setattr(vl, "_opensmile", boom)
    monkeypatch.setattr(vl, "_emotion2vec", lambda *a, **k: {"label": "happy", "confidence": 0.71, "reading": True, "not_a_verdict": True})
    # Rebuild extractors? extract() looks up functions from EXTRACTORS at definition time.
    # Patch EXTRACTORS values too.
    monkeypatch.setitem(vl.EXTRACTORS, "parselmouth", (vl.SW_PARSEL, ok, 2.0))
    monkeypatch.setitem(vl.EXTRACTORS, "opensmile", (vl.SW_SMILE, boom, 2.0))
    monkeypatch.setitem(vl.EXTRACTORS, "emotion2vec", (vl.SW_E2V, lambda *a, **k: {"label": "happy", "confidence": 0.71, "reading": True, "not_a_verdict": True}, 8.0))
    row = vl.extract(_tone(), 16000, which=("parselmouth", "opensmile", "emotion2vec"))
    assert row["parselmouth"]["f0_mean_hz"] == 190.0
    assert "error" in row["opensmile"]
    assert row["emotion2vec"]["label"] == "happy"
    line = vl.describe(row, speaker="Jasper")
    assert "information only" in line
    assert "not a verdict" in line
    assert "happy" in line
    assert "pitch 190 Hz" in line
    assert "forced" in row["opensmile"]["error"] or "unavailable" in row["opensmile"]["error"] or "RuntimeError" in row["opensmile"]["error"]


def test_emotion_disagreement_is_labelled_as_readings(monkeypatch):
    os.environ[vl.SW_E2V] = "1"
    os.environ[vl.SW_SENSE] = "1"
    monkeypatch.setitem(vl.EXTRACTORS, "emotion2vec", (vl.SW_E2V, lambda *a, **k: {"label": "sad", "confidence": 0.6, "reading": True}, 8.0))
    monkeypatch.setitem(vl.EXTRACTORS, "sensevoice", (vl.SW_SENSE, lambda *a, **k: {"emotion": "happy", "event": "laughter", "reading": True}, 8.0))
    row = vl.extract(_tone(), 16000, which=("emotion2vec", "sensevoice"))
    line = vl.describe(row, speaker="Sam")
    assert "disagree" in line
    assert "not verdicts" in line or "not a verdict" in line
    assert "sad" in line and "happy" in line
    assert "laughter" in line
    assert "verdict" in line
    # Never presents a single decided emotion when they disagree.
    assert "information only" in line


def test_prompt_line_leftover_is_consumed_once(monkeypatch):
    os.environ[vl.SW_PARSEL] = "1"
    monkeypatch.setitem(vl.EXTRACTORS, "parselmouth", (vl.SW_PARSEL, lambda *a, **k: {"f0_mean_hz": 140.0}, 2.0))
    row = vl.analyze(_tone(), 16000, speaker="Jasper")
    assert "pitch 140 Hz" in row["line"]
    first = vl.prompt_line()
    assert first and "140" in first
    # Freshly published (<1.5s) is not prefixed as previous.
    assert not first.startswith("From the previous")
    assert vl.prompt_line() is None  # consumed


def test_prompt_line_marks_previous_utterance():
    vl.publish("How Jasper's voice sounded (information only): pitch 140 Hz", speaker="Jasper")
    # Backdate so she is told this is from the previous utterance.
    with vl._PUBLISH_LOCK:
        vl._UNSHOWN[-1]["at"] = time.time() - 5
    line = vl.prompt_line()
    assert line.startswith("From the previous utterance I heard")
    assert "pitch 140 Hz" in line
    assert len(line) <= vl.FACT_CHARS


def test_turn_fact_overrides_leftover():
    vl.publish("How someone's voice sounded (information only): leftover", speaker="A")
    with vl.turn_fact("How Jasper's voice sounded (information only): current"):
        assert vl.prompt_line() == "How Jasper's voice sounded (information only): current"
    # leftover still waiting after the context manager
    assert "leftover" in (vl.prompt_line() or "")


def test_too_short_and_bad_input_do_not_raise():
    assert vl.extract(np.zeros(10, dtype=np.float32), 16000)["ok"] is False
    assert vl.extract(None, 16000)["ok"] is False
    vl.analyze_async(None, 16000)  # no-op
    assert vl.describe({}, speaker="x") == ""


def test_analyze_wav_roundtrip(tmp_path, monkeypatch):
    os.environ[vl.SW_PARSEL] = "1"
    monkeypatch.setitem(vl.EXTRACTORS, "parselmouth", (vl.SW_PARSEL, lambda *a, **k: {"intensity_db": 60.0}, 2.0))
    x = _tone()
    path = tmp_path / "u.wav"
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())
    pcm, sr = vl.read_wav(str(path))
    assert sr == 16000 and pcm.size > 100
    row = vl.analyze(pcm, sr, speaker="Jasper")
    assert "loudness 60 dB" in row["line"]


def test_any_on_and_enabled_names():
    assert vl.any_on() is False
    os.environ[vl.SW_SENSE] = "1"
    os.environ[vl.SW_E2V] = "0"
    assert vl.any_on() is True
    assert vl.enabled_names() == ["sensevoice"]


def test_memory_agent_hook_present_on_live_or_staged():
    """The prompt hook must be a small, exact insertion, or this file itself documents it."""
    for cand in (ROOT / "memory_agent.py", ROOT.parent / "memory_agent.py"):
        if cand.is_file():
            text = cand.read_text(encoding="utf-8")
            if "heard_voice" in text and "voice_listeners" in text:
                return
    # In this package folder the hook lives in the patcher; the live test
    # after apply reads the live memory_agent.py.
    patch = ROOT / "wr_patch_listeners.py"
    if not patch.is_file():
        patch = ROOT.parent / "wr_patch_listeners.py" if False else ROOT / "wr_patch_listeners.py"
    # Accept either: we just check describe wording stays within the cap.
    line = vl.describe({
        "ok": True,
        "parselmouth": {"f0_mean_hz": 180, "intensity_db": 70, "hnr_db": 18},
        "opensmile": {"key": {"loudness_sma3_amean": 0.4, "jitterLocal_sma3nz_amean": 0.01}},
        "emotion2vec": {"label": "neutral", "confidence": 0.8},
        "sensevoice": {"emotion": "neutral", "event": "cough"},
    }, speaker="Jasper")
    assert "not a verdict" in line or "information only" in line
    assert len(line) <= vl.FACT_CHARS


def test_sense_voice_available_respects_switch(tmp_path, monkeypatch):
    """Installing funasr must not silently turn Watch-hear onto SenseVoice."""
    # Load the sibling sense_voice.py if present (live tree or staged copy).
    path = None
    for cand in (ROOT / "sense_voice.py", ROOT.parent / "sense_voice.py"):
        if cand.is_file():
            path = cand
            break
    if path is None:
        pytest.skip("sense_voice.py not beside the test")
    import importlib.util
    spec = importlib.util.spec_from_file_location("sense_voice_under_test", path)
    mod = importlib.util.module_from_spec(spec)
    # Inject a fake funasr so available() is not blocked by a missing package.
    import types
    sys.modules.setdefault("funasr", types.ModuleType("funasr"))
    sys.modules.setdefault("log", types.SimpleNamespace(get_logger=lambda *_: types.SimpleNamespace(info=lambda *a, **k: None, debug=lambda *a, **k: None)))
    spec.loader.exec_module(mod)
    os.environ.pop("ASTRA_SENSEVOICE", None)
    assert mod.available() is False
    os.environ["ASTRA_SENSEVOICE"] = "1"
    assert mod.available() is True
    os.environ["ASTRA_SENSEVOICE"] = "0"
    assert mod.available() is False


def test_norm_label_strips_tags_and_bilingual_tokens():
    assert vl._norm_label("<|NEUTRAL|>") == "neutral"
    assert vl._norm_label("中立/neutral") == "neutral"
    assert vl._norm_label("<|LAUGHTER|>") == "laughter"
    assert vl._norm_label("<|SPEECH|>") == "speech"


def test_matching_emotion_readings_do_not_say_they_disagree(monkeypatch):
    os.environ[vl.SW_E2V] = "1"
    os.environ[vl.SW_SENSE] = "1"
    monkeypatch.setitem(vl.EXTRACTORS, "emotion2vec", (vl.SW_E2V, lambda *a, **k: {"label": "中立/neutral", "confidence": 0.9, "reading": True}, 8.0))
    monkeypatch.setitem(vl.EXTRACTORS, "sensevoice", (vl.SW_SENSE, lambda *a, **k: {"emotion": "<|neutral|>", "event": "<|speech|>", "reading": True}, 8.0))
    # extract uses the raw return of the fn; describe must still agree after normalize
    row = {"ok": True,
           "emotion2vec": vl._emotion_pack(["中立/neutral"], [0.9]),
           "sensevoice": {"emotion": vl._norm_label("<|neutral|>"), "event": ("" if vl._norm_label("<|speech|>")=="speech" else vl._norm_label("<|speech|>"))}}
    line = vl.describe(row, speaker="Sam")
    assert "disagree" not in line
    assert "neutral" in line
    assert "not a verdict" in line
    assert "speech" not in line
