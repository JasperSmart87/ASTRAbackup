"""ASTRA_VOICE_TURN_PRIORITY + ASTRA_VOICE_TURN_TRACE (Wren, 21 Oct 2026): discord_voice_api.voice_turn.

Temporary bridge state and stand-in collaborators only: no real journal, people book or Brain is touched."""
import contextlib
import importlib
import sys
import threading
import time
import types

import pytest

for _name, _attrs in (("turn_journal", {}),
                      ("discord_voice_text", {"cap_reply": lambda t: t, "cap_chars": lambda t: t})):
    try:
        importlib.import_module(_name)
    except ImportError:  # the box copy has no such module; her tree does
        sys.modules[_name] = types.SimpleNamespace(**_attrs)

from flask import Flask  # noqa: E402

import chat_priority  # noqa: E402
import discord_voice_api as dva  # noqa: E402
import discord_voice_state as state  # noqa: E402


class Rec:
    def __init__(self):
        self.lines = []
    def _add(self, level, msg):
        self.lines.append((level, msg))
    def info(self, m): self._add("INFO", m)
    def warning(self, m): self._add("WARN", m)
    warn = warning
    def error(self, m): self._add("ERROR", m)
    def debug(self, m): self._add("DEBUG", m)
    def text(self):
        return "\n".join(m for _, m in self.lines)


class FakeJournal:
    def __init__(self):
        self.approved = []
    def voice_binding(self, *a, **k):
        return None
    @contextlib.contextmanager
    def voice_input(self, **k):
        yield {"journal_id": "j1"}
    def approve_voice(self, capture, **k):
        self.approved.append(k.get("status"))
        return {"status": k.get("status")}


def _lean():
    return types.SimpleNamespace(
        clean_lines=lambda x: list(x or []), payload=lambda lines: {"call_lines": list(lines or [])},
        no_repeat_on=lambda: False, group_roster_on=lambda: False, repair_on=lambda: False,
        use=lambda ctx: contextlib.nullcontext(), gen_tokens_max=lambda: 0, recent=lambda s: [])


@pytest.fixture
def voice(tmp_path, monkeypatch):
    for name in ("ASTRA_VOICE_DIR", "ASTRA_VOICE_TURN_PRIORITY", "ASTRA_VOICE_TURN_TRACE",
                 "ASTRA_VOICE_TURN_LOCK_WAIT_S", "ASTRA_CHAT_PRIORITY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setitem(sys.modules, "voice_lean", _lean())
    monkeypatch.setitem(sys.modules, "given_names", types.SimpleNamespace(
        every_line_on=lambda: False, on=lambda: False, how_known_note=lambda s: ""))
    monkeypatch.setitem(sys.modules, "people", types.SimpleNamespace(
        register_discord=lambda uid, name: "discord:" + uid, spoke=lambda s: None))
    monkeypatch.setitem(sys.modules, "astra_discord", types.SimpleNamespace(defang_override=lambda t: t))
    journal = FakeJournal()
    monkeypatch.setattr(dva, "journal", journal)
    rec = Rec()
    monkeypatch.setattr(dva, "log", rec)
    monkeypatch.setattr(chat_priority, "_waiting", 0)
    seen = {"waiting_during_wait": None, "raise": None}

    class Brain:
        _active_turn_journal_id = None
        def think(self, text, **kwargs):
            if seen["raise"]:
                raise seen["raise"]
            return "I can hear you.", "TRUE"

    lock = threading.Lock()
    app = Flask(__name__)
    app.register_blueprint(dva.create_voice_blueprint(get_brain=Brain, ensure_ready=lambda: None,
        cognitive_lock=lock, root=tmp_path, reply_allowed=lambda text: True))
    runtime = {"secret": "s" * 40, "session_id": "e" * 32, "ts": time.time(),
               "connected": True, "listening": True, "guild_id": "11", "channel_id": "22"}
    state.write(runtime, root=tmp_path)
    body = {"session_id": runtime["session_id"], "turn_id": "call:1", "text": "Astra, hello.",
            "user_id": "1000000000000033", "name": "Jasper", "guild_id": "11", "channel_id": "22",
            "said_to": {"who": "astra", "confidence": 0.9}}
    client = app.test_client()
    def post(**over):
        return client.post("/api/discord/voice/turn", json={**body, **over},
                           headers={"X-Astra-Voice": runtime["secret"]})
    return types.SimpleNamespace(post=post, lock=lock, rec=rec, journal=journal, seen=seen)


def _hold(lock, seconds, watch=None):
    lock.acquire()
    def run():
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if watch is not None and chat_priority.waiting():
                watch["waiting_during_wait"] = True
            time.sleep(0.02)
        lock.release()
    t = threading.Thread(target=run, daemon=True)
    t.start()
    return t


def test_off_keeps_short_wait_and_never_counts_a_waiting_human(voice):
    t = _hold(voice.lock, 1.5, watch=voice.seen)
    started = time.monotonic()
    r = voice.post()
    assert r.status_code == 202 and r.json == {"status": "busy"}
    assert time.monotonic() - started < 1.0
    assert voice.seen["waiting_during_wait"] is None
    assert voice.rec.lines == []
    t.join()


def test_on_waits_for_the_lock_and_counts_as_waiting_human(voice, monkeypatch):
    monkeypatch.setenv("ASTRA_VOICE_TURN_PRIORITY", "1")
    t = _hold(voice.lock, 1.2, watch=voice.seen)
    r = voice.post()
    t.join()
    assert r.json["status"] == "answered" and r.json["spoken_reply"] == "I can hear you."
    assert voice.seen["waiting_during_wait"] is True
    assert chat_priority.waiting() is False
    assert "waited" in voice.rec.text()


def test_on_still_busy_after_the_wait_is_logged_and_counter_released(voice, monkeypatch):
    monkeypatch.setenv("ASTRA_VOICE_TURN_PRIORITY", "1")
    monkeypatch.setenv("ASTRA_VOICE_TURN_LOCK_WAIT_S", "0.5")
    t = _hold(voice.lock, 1.5)
    r = voice.post()
    assert r.status_code == 202 and r.json == {"status": "busy"}
    assert chat_priority.waiting() is False
    assert "call:1 unanswered: busy" in voice.rec.text()
    t.join()
    assert voice.post().json["status"] == "answered"   # the bridge's retry is still safe


def test_default_wait_covers_the_bridge_retry_window(monkeypatch):
    monkeypatch.delenv("ASTRA_VOICE_TURN_LOCK_WAIT_S", raising=False)
    assert 15.0 < dva._turn_lock_wait_s() <= 16.0
    for raw, want in (("0", 0.2), ("99", 30.0), ("nan", 15.5), ("x", 15.5), ("3", 3.0)):
        monkeypatch.setenv("ASTRA_VOICE_TURN_LOCK_WAIT_S", raw)
        assert dva._turn_lock_wait_s() == want


@pytest.mark.parametrize("trace", ["0", "1"])
def test_failure_reply_shape_unchanged_and_traceback_only_when_on(voice, monkeypatch, trace):
    monkeypatch.setenv("ASTRA_VOICE_TURN_TRACE", trace)
    voice.seen["raise"] = KeyError("roster")
    r = voice.post()
    assert r.status_code == 200
    assert r.json == {"status": "failed", "reply": "", "spoken_reply": "", "turn_id": "call:1", "error": "KeyError"}
    assert voice.journal.approved == ["failed"]
    assert not voice.lock.locked()
    logged = voice.rec.text()
    if trace == "1":
        assert "Traceback (most recent call last)" in logged and "KeyError: 'roster'" in logged
        assert "s" * 40 not in logged
    else:
        assert logged == ""


def test_priority_on_names_why_a_failed_line_went_unanswered(voice, monkeypatch):
    monkeypatch.setenv("ASTRA_VOICE_TURN_PRIORITY", "1")
    voice.seen["raise"] = RuntimeError("boom")
    assert voice.post().json["status"] == "failed"
    assert "call:1 unanswered: failed (RuntimeError)" in voice.rec.text()
    assert chat_priority.waiting() is False
