"""ASTRA_VOICE_LEAVE_GUARD, bridge side (Wren, 20 Oct 2026 00:45): a leave chosen on a room observation older than
the last line heard is not carried out. 20 Oct: observed 00:38:49.05, he spoke 00:38:52.01, she left 00:38:55."""
import asyncio
import types
from unittest.mock import AsyncMock

import pytest

from astra_voice import runtime

OBSERVED, HEARD = 1792453129.0502522, 1792453132.013


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.delenv("ASTRA_VOICE_LEAVE_GUARD", raising=False)


def _action():
    return {"action_id": "651a88e1925b4590af990122f6ad313c", "choice": "leave", "snapshot": {"observed_at": OBSERVED}}


def test_overtaken_only_when_on_and_heard_after():
    bot = types.SimpleNamespace(_last_heard_at=HEARD)
    import os
    os.environ["ASTRA_VOICE_LEAVE_GUARD"] = "0"   # default on since 3 Dec 2026; 0 = never overtaken
    assert runtime._leave_overtaken(bot, _action()) is False
    os.environ["ASTRA_VOICE_LEAVE_GUARD"] = "1"
    try:
        assert runtime._leave_overtaken(bot, _action()) is True
        assert runtime._leave_overtaken(types.SimpleNamespace(_last_heard_at=OBSERVED - 30), _action()) is False
        assert runtime._leave_overtaken(types.SimpleNamespace(), _action()) is False
        assert runtime._leave_overtaken(bot, {"choice": "leave", "snapshot": {}}) is False
    finally:
        del os.environ["ASTRA_VOICE_LEAVE_GUARD"]


def _run(monkeypatch, on):
    monkeypatch.setenv("ASTRA_VOICE_LEAVE_GUARD", "1" if on else "0")
    finished = {}
    import discord_voice_choice
    monkeypatch.setattr(discord_voice_choice, "finish_action",
                        lambda action_id, status, detail="": finished.update(status=status, detail=detail))
    monkeypatch.setattr(runtime, "_bridge_log", lambda *a, **k: None)
    bot = types.SimpleNamespace(_last_heard_at=HEARD, vc=None, counters={"choice_execution_errors": 0, "choice_receipt_errors": 0},
                                leave=AsyncMock(), _send=AsyncMock(), _publish_room=lambda: None, publish=lambda: None,
                                _choice_valid=lambda action, channel: True)
    asyncio.run(runtime.VoiceRuntime._execute_choice(bot, _action(), object()))
    return bot, finished


def test_leave_cancelled_when_he_spoke_after_the_observation(monkeypatch):
    bot, finished = _run(monkeypatch, on=True)
    assert bot.leave.await_count == 0 and finished["status"] == "cancelled"


def test_leave_as_before_when_off(monkeypatch):
    bot, finished = _run(monkeypatch, on=False)
    assert bot.leave.await_count == 1 and finished["status"] == "completed"


def test_guard_is_on_by_default(monkeypatch):
    """3 Dec 2026 (Jasper): unset = on. A leave chosen on an older room is not carried out."""
    monkeypatch.delenv("ASTRA_VOICE_LEAVE_GUARD", raising=False)
    assert runtime._leave_overtaken(types.SimpleNamespace(_last_heard_at=HEARD), _action()) is True
