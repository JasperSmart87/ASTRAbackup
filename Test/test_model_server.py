"""Own model server batch 2026-10-13 (ASTRA_OWN_MODEL_SERVER)."""
import io
from pathlib import Path

import pytest

import model_server as ms

ROOT = Path(__file__).resolve().parents[1]


def test_command_matches_jaspers_decisions(monkeypatch):
    for k in ("ASTRA_OWN_MODEL_PORT", "ASTRA_OWN_MODEL_CTX"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("ASTRA_OWN_MODEL_8B", "0")   # the 3B decisions; the 8B is test_model8b.py
    c = ms.command()
    pairs = dict(zip(c[1::1], c[2::1]))
    assert pairs["--port"] == "8089" and pairs["-c"] == "16384" and pairs["--parallel"] == "1"
    assert pairs["--ctx-checkpoints"] == "0" and pairs["-ngl"] == "all" and pairs["-fa"] == "on"
    assert pairs["--alias"] == "mistralai/ministral-3-3b" and pairs["--cache-ram"] == "8192"   # ASTRA_OWN_MODEL_CACHE_RAM default on (3 Dec 2026)
    assert pairs["--temp"] == "0.8" and pairs["--top-k"] == "40" and pairs["--top-p"] == "0.95"
    assert pairs["--min-p"] == "0.05" and pairs["--repeat-penalty"] == "1.1"
    assert "--mlock" not in c and pairs["--host"] == "127.0.0.1"
    assert c[0].endswith(r"llama.cpp\b11580\llama-server.exe")


def test_switch_off_is_old_behaviour(monkeypatch):
    monkeypatch.setenv("ASTRA_OWN_MODEL_SERVER", "0")
    monkeypatch.setenv("ASTRA_LLM_URL", "http://localhost:1234/v1")
    started = []
    monkeypatch.setattr(ms.threading, "Thread", lambda *a, **k: started.append(1))
    assert ms.boot() is False
    assert started == [] and ms.owns(ms.base_url()) is False
    import os
    assert os.environ["ASTRA_LLM_URL"] == "http://localhost:1234/v1"


def test_boot_points_url_and_starts_in_background(monkeypatch):
    monkeypatch.delenv("ASTRA_OWN_MODEL_SERVER", raising=False)
    monkeypatch.delenv("ASTRA_LLM_MODE", raising=False)
    monkeypatch.delenv("ASTRA_LLM_URL", raising=False)
    made = []
    class T:
        def __init__(self, target=None, name=None, daemon=None):
            made.append((name, daemon))
        def start(self):
            pass
    monkeypatch.setattr(ms.threading, "Thread", T)
    assert ms.boot() is True
    import os
    assert os.environ["ASTRA_LLM_URL"] == "http://127.0.0.1:8089/v1"
    assert made == [("astra-model-server", True)]
    assert ms.owns("http://127.0.0.1:8089/v1/") and not ms.owns("http://localhost:1234/v1")


def test_local_mode_does_not_start(monkeypatch):
    monkeypatch.delenv("ASTRA_OWN_MODEL_SERVER", raising=False)
    monkeypatch.setenv("ASTRA_LLM_MODE", "local")
    assert ms.boot() is False


def test_watchdog_backoff(monkeypatch):
    delays, starts = [], []
    class Ev:
        def wait(self, s):
            delays.append(s)
            return len(delays) > 8
    monkeypatch.setattr(ms, "_watch_stop", Ev())
    monkeypatch.setattr(ms, "healthy", lambda timeout=3.0: False)
    monkeypatch.setattr(ms, "_read_state", lambda: {})
    def boom(wait_s=0):
        starts.append(1)
        raise RuntimeError("no gpu")
    monkeypatch.setattr(ms, "start", boom)
    ms._watchdog()
    backoffs = [d for d in delays if d != 5.0]
    assert backoffs[:3] == [10, 20, 40] and len(starts) >= 3


def test_llm_ctx_probe_uses_props(monkeypatch):
    import llm
    monkeypatch.delenv("ASTRA_OWN_MODEL_SERVER", raising=False)
    monkeypatch.setattr(llm, "local_only", lambda: False)
    monkeypatch.setattr(ms, "loaded_ctx", lambda: (16384, 262144))
    monkeypatch.setitem(llm._CTX, "at", 0.0)
    assert llm._loaded_context("http://127.0.0.1:8089/v1") == (16384, 262144)
    monkeypatch.setitem(llm._CTX, "at", 0.0)
    monkeypatch.setenv("ASTRA_OWN_MODEL_SERVER", "0")
    calls = []
    monkeypatch.setattr("urllib.request.urlopen", lambda url, timeout=0: calls.append(url) or (_ for _ in ()).throw(OSError("down")))
    llm._loaded_context("http://127.0.0.1:8089/v1")
    assert calls and calls[0].endswith("/api/v0/models")


def test_app_wiring_source():
    s = io.open(ROOT / "app.py", encoding="utf-8").read()
    assert s.index("_model_server.boot(_ROOT)") < s.index("from config import CONFIG")
    i = s.index("def _clean_shutdown")
    body = s[i:s.index("def push_event", i)]
    assert body.index("os._exit(0)") < body.index("_ms_stop.stop(")  # restart exits first: server kept
    assert "_ms_stop.booted()" in body

def test_shutdown_stops_only_a_booted_server(monkeypatch):
    stopped = []
    monkeypatch.setattr(ms, "stop", lambda reason="": stopped.append(reason))
    monkeypatch.setattr(ms, "_booted", False)
    s = io.open(ROOT / "app.py", encoding="utf-8").read()
    assert "if _ms_stop.booted():" in s
    assert ms.booted() is False
    monkeypatch.setattr(ms, "_booted", True)
    assert ms.booted() is True
