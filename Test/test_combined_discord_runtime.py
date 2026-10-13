"""One gateway client owns text and voice; all services are isolated fakes."""
import asyncio
import sys
import threading
from types import SimpleNamespace

import pytest

import astra_discord as bridge


@pytest.mark.parametrize("shutdown_fails", [False, True])
def test_one_client_dispatches_both_modes_and_always_closes_gateway(monkeypatch, shutdown_fails):
    events, clients = [], []
    class Inbound:
        def run(self): pass
        def stop(self): events.append("inbound.stop")
        def identify(self, user): events.append("identify")
        def catch_up(self, rows): events.append("catchup")
    class Thread:
        def __init__(self, **kw): pass
        def start(self): pass
        def join(self, timeout): pass
    class Client:
        def __init__(self, **kw):
            clients.append(self)
            self.guilds = []
            self.user = SimpleNamespace(id=999)
        def event(self, fn):
            setattr(self, fn.__name__, fn)
            return fn
        async def close(self): events.append("gateway.close")
        def run(self, token, **kw):
            assert token == "fixture-token"
            async def calls():
                await self.on_ready()
                await self.on_ready()
                await self.on_message("voice-command")
                await self.on_message("ordinary-text")
                await self.on_voice_state_update("member", "before", "after")
                if shutdown_fails:
                    with pytest.raises(RuntimeError, match="fixture teardown"):
                        await self.close()
                else:
                    await self.close()
                await asyncio.sleep(0)
            asyncio.run(calls())
    class Voice:
        def __init__(self, client):
            assert clients == [client]
            events.append("voice.construct")
        async def ready(self): events.append("voice.ready")
        async def message(self, message):
            events.append("voice.message:" + message)
            return message == "voice-command"
        async def voice_state(self, *args):
            assert args == ("member", "before", "after")
            events.append("voice.state")
        async def shutdown(self):
            events.append("voice.shutdown")
            if shutdown_fails: raise RuntimeError("fixture teardown")
    async def text(message, *args): events.append("text:" + message)
    async def pump(client): events.append("pump")
    monkeypatch.setitem(sys.modules, "discord", SimpleNamespace(
        Client=Client, Intents=SimpleNamespace(default=lambda: SimpleNamespace())))
    monkeypatch.setenv("ASTRA_DISCORD", "1")
    monkeypatch.setenv("ASTRA_DISCORD_TOKEN", "fixture-token")
    monkeypatch.setattr(sys, "argv", ["astra_discord"])
    monkeypatch.setattr(bridge, "_LOCK_FD", None)
    monkeypatch.setattr(bridge, "_try_lock", lambda: 123)
    monkeypatch.setattr(bridge, "_unlock", lambda fd: events.append("unlock"))
    monkeypatch.setattr(bridge, "_channels", lambda: ["general"])
    monkeypatch.setattr(bridge, "_build_inbound", lambda settings: Inbound())
    monkeypatch.setattr(bridge, "_log", lambda *args: None)
    monkeypatch.setattr(bridge, "open_log", lambda: None)
    monkeypatch.setattr(bridge, "beat", lambda: None)
    monkeypatch.setattr(bridge, "handle_message", text)
    monkeypatch.setattr(bridge, "pump", pump)
    monkeypatch.setattr(bridge, "threading", SimpleNamespace(Thread=Thread, Event=threading.Event))
    monkeypatch.setattr(bridge.ds, "bridge_beat", lambda: None)
    monkeypatch.setattr(bridge.ds, "bridge_alive", lambda: False)
    monkeypatch.setattr(bridge.ds, "set_channels", lambda rows: None)
    monkeypatch.setattr(bridge.ds, "inbox", lambda: [])
    assert bridge.main(voice_factory=Voice) == 0
    assert len(clients) == 1 and events.count("voice.construct") == 1
    assert events.count("voice.ready") == 2 and events.count("pump") == 1
    assert "text:voice-command" not in events and "text:ordinary-text" in events
    assert "voice.state" in events
    assert events.index("voice.shutdown") < events.index("gateway.close")
    assert events[-2:] == ["inbound.stop", "unlock"]
