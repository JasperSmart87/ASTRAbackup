"""ASTRA_VOICE_JOIN_FAIL_REASON: a failed voice join says why, in the bridge
log and in the native action's receipt. At 0 everything is as before."""
import asyncio
from types import SimpleNamespace

import pytest

import astra_discord
import discord_voice_choice as choice
from astra_voice import runtime


@pytest.fixture
def rt(monkeypatch):
    lines, sent = [], []
    monkeypatch.setattr(astra_discord, "_log", lambda m: lines.append(m))
    r = runtime.VoiceRuntime(SimpleNamespace(guilds=[]))
    async def leave(*a, **k):
        return None
    async def send(ch, text):
        sent.append(text)
    monkeypatch.setattr(r, "leave", leave)
    monkeypatch.setattr(r, "_send", send)
    monkeypatch.setattr(r, "publish", lambda *a, **k: None)
    import psutil
    monkeypatch.setattr(psutil, "virtual_memory", lambda: SimpleNamespace(available=int(0.55 * 1024 ** 3)))
    monkeypatch.setenv("ASTRA_VOICE_MIN_FREE_GB", "1.5")
    r.lines, r.sent = lines, sent
    return r


@pytest.mark.parametrize("on", ["1", "0"])
def test_ram_gate_join_failure(rt, monkeypatch, on):
    monkeypatch.setenv("ASTRA_VOICE_JOIN_FAIL_REASON", on)
    asyncio.run(rt.join(object(), object(), None))
    assert rt.phase == "failed"
    assert rt.error == "join: insufficient free RAM for voice"      # unchanged either way
    assert rt.sent == ["[voice notice] Voice could not start: RuntimeError. Check Astra's voice status."]
    if on == "1":
        assert rt.lines == ["[VOICE] join failed: RuntimeError: insufficient free RAM for voice: "
                            "0.55 GB free, 1.50 GB required"]
    else:
        assert rt.lines == [] and not hasattr(rt, "_join_fail_reason")


def test_other_exception_logs_type_and_message(rt, monkeypatch):
    monkeypatch.setenv("ASTRA_VOICE_JOIN_FAIL_REASON", "1")
    import psutil
    monkeypatch.setattr(psutil, "virtual_memory", lambda: SimpleNamespace(available=8 * 1024 ** 3))
    import astra_voice.recv.apicheck as apicheck
    monkeypatch.setattr(apicheck, "check_private_apis", lambda: {"ok": False})
    asyncio.run(rt.join(object(), object(), None))
    assert rt.lines == ["[VOICE] join failed: RuntimeError: voice dependency API check failed"]


@pytest.mark.parametrize("on", ["1", "0"])
def test_native_receipt_carries_reason(rt, monkeypatch, on):
    monkeypatch.setenv("ASTRA_VOICE_JOIN_FAIL_REASON", on)
    finished = []
    monkeypatch.setattr(choice, "finish_action", lambda aid, status, detail="": finished.append((status, detail)))
    monkeypatch.setattr(choice, "action_current", lambda *a: True)
    monkeypatch.setattr(rt, "_choice_valid", lambda *a: True)
    monkeypatch.setattr(rt, "_publish_room", lambda: None)
    asyncio.run(rt._execute_choice({"action_id": "a1", "choice": "join"}, object()))
    base = "Join failed or stopped; listening was not established."
    if on == "1":
        assert finished == [("failed", base + " Reason: RuntimeError: insufficient free RAM for voice: "
                             "0.55 GB free, 1.50 GB required")]
        assert len(rt.lines) == 1                                     # logged once, in join()
    else:
        assert finished == [("failed", base)] and rt.lines == []
