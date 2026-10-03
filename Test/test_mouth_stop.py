"""E: her mouth can stop, and she is told she was cut off.

Neuro's SDK makes interruption protocol state: speech_finished carries
cancelled and a reason. Astra's mouth played every wav to its end and her
ears were deafened for its whole length, so nobody could interrupt her and
nothing recorded that anyone tried.

The wav playback is driven with a stubbed PortAudio stream: no device, no
sound, no waiting.
"""
from __future__ import annotations

import inspect
import os
import sys
import threading
import wave

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

mouth_mod = pytest.importorskip("mouth")


class _Stream:
    def __init__(self, on_write=None):
        self.written, self.on_write, self.stopped = 0, on_write, False

    def write(self, data):
        self.written += 1
        if self.on_write:
            self.on_write(self.written)

    def stop_stream(self):
        self.stopped = True

    def close(self):
        pass


class _PA:
    def __init__(self, stream):
        self._s = stream

    def get_format_from_width(self, w):
        return 8

    def open(self, **kw):
        return self._s

    def terminate(self):
        pass


def _wav(tmp_path, seconds=2.0, rate=22050):
    p = tmp_path / "say.wav"
    with wave.open(str(p), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(b"\0\0" * int(rate * seconds))
    return str(p)


def _mouth(monkeypatch, stream):
    m = mouth_mod.AstraMouth.__new__(mouth_mod.AstraMouth)
    monkeypatch.setattr(mouth_mod, "HAS_PYAUDIO", True)
    monkeypatch.setattr(mouth_mod, "pyaudio", type("_p", (), {"PyAudio": lambda: _PA(stream)}))
    return m


def test_a_whole_wav_plays_and_says_it_finished(monkeypatch, tmp_path):
    s = _Stream()
    m = _mouth(monkeypatch, s)
    secs = m._play_wav(_wav(tmp_path, seconds=2.0))
    assert secs == pytest.approx(2.0, abs=0.01)
    assert isinstance(secs, float)
    assert m.last_speech["finished"] is True and m.last_speech["cancelled"] is False
    assert m.last_speech["reason"] == "" and s.stopped is True


def test_stopping_mid_wav_returns_what_was_played_and_why(monkeypatch, tmp_path):
    s = _Stream()
    m = _mouth(monkeypatch, s)
    rate = 22050

    def cut(n):
        if n == 4:
            assert m.stop("someone spoke") is True
    s.on_write = cut
    secs = m._play_wav(_wav(tmp_path, seconds=2.0, rate=rate))
    assert 0 < secs < 2.0
    assert secs == pytest.approx(4 * 2048 / rate, abs=0.01)
    assert m.last_speech == {"finished": False, "cancelled": True,
                             "reason": "someone spoke", "seconds": secs, "of": 2.0}
    assert s.written == 4, "it stopped between chunks, not at the end"


def test_stop_with_nothing_playing_says_so_and_does_not_break_the_next_wav(monkeypatch, tmp_path):
    s = _Stream()
    m = _mouth(monkeypatch, s)
    assert m.stop("nobody") is False
    secs = m._play_wav(_wav(tmp_path, seconds=1.0))
    assert secs == pytest.approx(1.0, abs=0.01) and m.last_speech["cancelled"] is False


def test_the_event_is_made_on_demand_for_a_mouth_built_before_this():
    m = mouth_mod.AstraMouth.__new__(mouth_mod.AstraMouth)
    assert isinstance(m._stop_event(), threading.Event)
    assert m._stop_event() is m._stop_event()


def test_output_failure_clears_playing_so_watch_can_listen_again(monkeypatch, tmp_path):
    def fail(_):
        raise OSError('output device disconnected')
    stream = _Stream(on_write=fail)
    m = _mouth(monkeypatch, stream)
    assert m._play_wav(_wav(tmp_path)) == 0.0
    assert m._playing is False
    assert stream.stopped is True


# ------------------------------------------------------------ the app side
app = pytest.importorskip("app")


def test_the_ears_are_muted_with_the_flag_off_and_watched_with_it_on(monkeypatch):
    monkeypatch.setenv("ASTRA_BARGE_IN", "0")
    app._EARS_MUTE_UNTIL[0] = 0.0
    watched = []
    monkeypatch.setattr(app, "_watch_for_barge_in", lambda s: watched.append(s))
    app._mute_ears(3.0)
    assert app._EARS_MUTE_UNTIL[0] > 0 and watched == []
    monkeypatch.setenv("ASTRA_BARGE_IN", "1")
    app._EARS_MUTE_UNTIL[0] = 0.0
    app._mute_ears(3.0)
    assert app._EARS_MUTE_UNTIL[0] == 0.0, "with barge-in on she keeps listening"
    assert watched == [3.0]


def test_the_watcher_stops_her_only_after_someone_is_loud_for_long_enough(monkeypatch):
    import time
    levels = iter([100.0] * 3 + [2000.0] * 40)
    monkeypatch.setattr(app, "_read_mic_rms", lambda: next(levels, 0.0))
    monkeypatch.setattr(app, "_voice_cfg", lambda k, d: {"barge_rms": 900.0, "barge_min_s": 0.2}.get(k, d))
    stopped = []

    class _M:
        last_speech = {"finished": False, "cancelled": True, "reason": "someone spoke",
                       "seconds": 1.2, "of": 4.0}

        def stop(self, reason=""):
            stopped.append(reason)
            return True

    monkeypatch.setattr(app, "mouth", _M())
    app._barge.update({"until": 0.0, "cut": None})
    app._watch_for_barge_in(5.0)
    for _ in range(100):
        if stopped:
            break
        time.sleep(0.02)
    assert stopped == ["someone spoke"]
    assert app._barge["cut"]["cancelled"] is True


def test_the_cut_off_line_is_said_once_and_is_a_fact(monkeypatch):
    app._barge["cut"] = {"finished": False, "cancelled": True, "reason": "someone spoke",
                         "seconds": 1.2, "of": 4.0}
    line = app._cut_off_line()
    assert line == "I was cut off mid-sentence: someone spoke over me after 1.2s of 4.0s."
    assert app._cut_off_line() == "", "said once, then gone"


def test_the_line_reaches_her_next_turn():
    brain_mod = pytest.importorskip("brain")
    b = brain_mod.Brain.__new__(brain_mod.Brain)
    b._history_lock = threading.Lock()
    b.conversation_history = []
    b._speaker, b._speaker_how = "", ""
    b._cut_off = "I was cut off mid-sentence: someone spoke over me."
    src = inspect.getsource(brain_mod.Brain.think)
    assert "_cut_off" in src, "think() reads it"
    assert "_cut_off" in inspect.getsource(app.chat), "the chat endpoint hands it over"
