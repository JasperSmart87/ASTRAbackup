"""C2: a sitting at the game table, through the app.

The paint loop's shape: her own PLAY lines under the one-sitting lock, the
offer from a registered asker that never names a game for her, the lesson
she keeps or not, and the call that exists only with the flag on.
"""
from __future__ import annotations

import inspect
import os
import shutil
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

app = pytest.importorskip("app")
_table = pytest.importorskip("astra_tools.games._table")
_runner = pytest.importorskip("astra_tools.games._runner")
noted = pytest.importorskip("noted")


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.setenv("ASTRA_GAMES", "1")
    shutil.rmtree(_table.DIR, ignore_errors=True)
    try:
        os.remove(noted.PATH)
    except OSError:
        pass
    app._game_last_ask_ts[0] = 0.0
    # Long awake, so the settle guard is not what these tests are measuring.
    # The two that ARE about it set _BOOT_TS themselves.
    monkeypatch.setattr(app, "_BOOT_TS", 0.0)
    yield


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(app, "_ensure_astra", lambda: None)
    app.app.config["TESTING"] = True
    return app.app.test_client()


class _Brain:
    def __init__(self, replies, lesson="NONE"):
        self.replies, self.lesson, self.prompts = list(replies), lesson, []

    def query_lm(self, prompt, system=None, temp=0.7, history=None, max_tokens=None):
        self.prompts.append((prompt, system))
        if "The game is over" in prompt:
            return self.lesson
        return self.replies.pop(0) if self.replies else "PLAY: resign"


def test_a_sitting_plays_her_lines_records_and_asks_for_a_lesson(monkeypatch):
    b = _Brain(["PLAY: move right", "PLAY: move right"], lesson="sokoban: push toward the goal, not away")
    monkeypatch.setattr(app, "brain", b)
    events = []
    monkeypatch.setattr(app, "push_event", lambda k, d: events.append((k, d)))
    app._game_sitting("sokoban", 0)
    assert app._game_last["outcome"] == "won" and app._game_last["moves"] == 2
    assert [k for k, _ in events] == ["game_open", "game_move", "game_move", "game_done"]
    # The system line and the round's tail have to agree, or she is told to
    # reason and then asked not to. Move only: measured 2026-09-06, thinking
    # scored 0.12 against 0.36 and used the free look zero times in ten games.
    assert b.prompts[0][1].startswith("I am playing a game. I answer ONLY with PLAY lines")
    assert b.prompts[0][1] == _runner.SYSTEM
    assert b.prompts[0][0].endswith(_runner.TAIL)
    assert len(_table.moves()) == 2
    assert "lesson" in app._game_last and "noted book" in app._game_last["lesson"]
    rows = noted.rows()
    assert rows[0]["about"] == "game:sokoban" and rows[0]["source"] == "game"


def test_none_keeps_no_lesson(monkeypatch):
    monkeypatch.setattr(app, "brain", _Brain(["PLAY: move right", "PLAY: move right"], lesson="NONE"))
    monkeypatch.setattr(app, "push_event", lambda k, d: None)
    app._game_sitting("sokoban", 0)
    assert noted.rows() == [] and app._game_last["lesson"] == ""


def test_a_second_sitting_does_not_start_while_one_is_in_progress(monkeypatch):
    monkeypatch.setattr(app, "push_event", lambda k, d: None)
    assert app._sitting.acquire(blocking=False)
    try:
        out = app._open_and_play("wordle")
        assert out["already"] is True
        monkeypatch.setattr(app, "brain", _Brain([]))
        app._game_sitting("wordle", 1)
        assert _table.load() is None, "the second sitting opened nothing"
    finally:
        app._sitting.release()


def _stands_in_for_a_sitting(started):
    """A fake _game_sitting that takes the table, the way the real one does.

    The opener waits to be told the sitting has it before answering, so a
    stand-in that never answers is a sitting that never started.
    """
    def _fake(g, s=None, started_at=None):
        started.append(g)
        if started_at is not None:
            started_at["ok"] = True
            started_at["evt"].set()
    return _fake


def test_the_play_endpoint_opens_a_game_she_named(client, monkeypatch):
    started = []
    monkeypatch.setattr(app, "_game_sitting", _stands_in_for_a_sitting(started))
    r = client.post("/api/game/play", json={"game": "Wordle"})
    assert r.status_code == 200 and r.get_json()["playing"] is True
    for _ in range(50):
        if started:
            break
        time.sleep(0.02)
    assert started == ["wordle"]
    r2 = client.post("/api/game/play", json={"game": "chess"})
    assert r2.status_code == 400 and "no such game" in r2.get_json()["error"]
    monkeypatch.setenv("ASTRA_GAMES", "0")
    assert client.post("/api/game/play", json={"game": "wordle"}).status_code == 403


def test_the_ask_puts_two_questions_and_names_no_game(client, monkeypatch):
    asked = []
    answers = iter(["yes", "Sokoban, please."])
    monkeypatch.setattr(app, "_ask_her", lambda q, speaker="": (asked.append((q, speaker)) or (next(answers), False)))
    started = []
    monkeypatch.setattr(app, "_game_sitting", _stands_in_for_a_sitting(started))
    monkeypatch.setattr(app, "push_event", lambda k, d: None)
    out = client.post("/api/game/ask", json={}).get_json()
    assert out["wants"] is True and out["game"] == "sokoban" and out["playing"] is True
    q1, who1 = asked[0]
    assert q1.startswith("You have a game table: mastermind, sokoban, wordle, memory_match.")
    assert "Answer with just yes or no" in q1 and who1 == "the game table"
    q2, who2 = asked[1]
    assert q2.startswith("Which one: mastermind, sokoban, wordle, memory_match?") and who2 == "the game table"
    for _ in range(50):
        if started:
            break
        time.sleep(0.02)
    assert started == ["sokoban"]


def test_no_means_no_second_question(client, monkeypatch):
    asked = []
    monkeypatch.setattr(app, "_ask_her", lambda q, speaker="": (asked.append(q) or ("no", False)))
    monkeypatch.setattr(app, "push_event", lambda k, d: None)
    out = client.post("/api/game/ask", json={}).get_json()
    assert out["wants"] is False and len(asked) == 1


def test_the_free_time_offer_respects_the_interval(monkeypatch):
    asked = []
    monkeypatch.setattr(app, "_ask_her", lambda q, speaker="": (asked.append(q) or ("no", False)))
    monkeypatch.setattr(app, "push_event", lambda k, d: None)
    monkeypatch.setattr(app, "watch_status", lambda: {"on": False})
    assert app._game_free_time_step() == "no"
    assert app._game_free_time_step() == "offered recently"
    assert len(asked) == 1


def test_the_state_endpoint(client):
    _table.open_game("mastermind", 1)
    s = client.get("/api/game/state").get_json()
    assert s["open"] is True and s["game"] == "mastermind" and s["on"] is True


def test_play_exists_only_with_the_flag_and_is_typed():
    brain_mod = pytest.importorskip("brain")
    src = inspect.getsource(brain_mod.Brain._build_registry)
    seg = src[src.index("ASTRA_GAMES"):][:3200]
    assert '_add("play"' in seg and "/api/game/play" in seg
    assert "doing=True, retain=True" in seg
    assert '"enum": _games' in seg
    from config import CONFIG
    assert CONFIG.games.enabled == ("mastermind", "sokoban", "wordle", "memory_match")
    assert "the game table" in [n for n, _ in CONFIG.web.system_askers]

# ------------------------------------------- a no given while waking is not a no
# Live, 2026-09-02 21:33. She booted at 21:33:51; the game table asked at
# 21:34:25 and her Discord at 21:34:31 -- thirty-four and forty seconds
# after she came up, six seconds apart, while she was mid-synthesis on her
# first thought of the session. She said no to both, and the interval then
# locked her out for six hours. Both timers started at 0.0, so the first
# tick of each watcher always fired immediately.
def test_nothing_offers_her_a_game_while_she_is_still_waking(monkeypatch):
    asked = []
    monkeypatch.setattr(app, "_ask_her", lambda q, speaker="": (asked.append(q) or ("no", False)))
    monkeypatch.setattr(app, "push_event", lambda k, d: None)
    monkeypatch.setattr(app, "watch_status", lambda: {"on": False})
    monkeypatch.setattr(app, "_BOOT_TS", time.time())
    assert app._game_free_time_step() == "still waking"
    assert asked == [], "she was asked before she had woken up"

    # twenty minutes later she is asked properly
    monkeypatch.setattr(app, "_BOOT_TS", time.time() - 21 * 60)
    assert app._game_free_time_step() == "no"
    assert len(asked) == 1


def test_nothing_asks_about_discord_while_she_is_still_waking(monkeypatch):
    import discord_state as ds
    monkeypatch.setenv("ASTRA_DISCORD", "1")
    ds.append_inbox({"id": "1", "channel": "general", "channel_id": "7",
                     "author": "Liam", "author_id": "42", "text": "hello",
                     "ts": 1_700_000_000.0, "mentions_me": False, "is_dm": False})
    asked = []
    monkeypatch.setattr(app, "_ask_her", lambda q, speaker="": (asked.append(q) or ("no", False)))
    monkeypatch.setattr(app, "push_event", lambda k, d: None)
    monkeypatch.setattr(app, "watch_status", lambda: {"on": False})
    monkeypatch.setattr(app, "_BOOT_TS", time.time())
    app._discord_last_ask_ts[0] = 0.0
    assert app._discord_free_time_step() == "still waking"
    assert asked == []

    monkeypatch.setattr(app, "_BOOT_TS", time.time() - 11 * 60)
    assert app._discord_free_time_step() == "no"
    assert len(asked) == 1


def test_the_settle_periods_are_in_config():
    from config import CONFIG
    assert CONFIG.games.settle_min >= 10.0
    assert CONFIG.discord.settle_min >= 5.0
    assert CONFIG.games.settle_min > CONFIG.discord.settle_min, (
        "a game is a bigger ask than a glance at a channel")

