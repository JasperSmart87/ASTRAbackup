"""A window onto the table, and a bridge that boots with her.

The sitting pushed game_open, game_move and game_done into the one event
stream and the page dropped them on arrival: a flat chain of ifs with no
else, and no game panel. /api/game/state returned counters -- open, moves,
progress -- and the game_move event carried the result LINE, never the grid.
There was nothing to watch.

And run_astra.bat set ASTRA_DISCORD=1 and never started the bridge, so her
Discord was on and unattended: an empty room, every free-time visit
"nothing new".

Three changes, each pinned here:

    app.py          board / played / legal on the wire, off ONE load(), no
                    new ledger read per poll; a render that raises costs
                    the board, not the page
    index.html      a game panel in the Discord panel's shape; the three
                    events handled in the one SSE handler; the live log
                    reset ONLY by game_open (it is pushed before table.json
                    is written, so a poll in that window still reads the
                    old game -- the event is the authority, not the poll);
                    nothing that names a game for her
    run_astra.bat   the bridge once, before :loop, after --check passes;
                    the token never expanded onto a command line; CRLF kept
"""
from __future__ import annotations

import io
import json
import os
import re
import shutil
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
app = pytest.importorskip("app")
_table = pytest.importorskip("astra_tools.games._table")

HTML = io.open(os.path.join(ROOT, "templates", "index.html"), encoding="utf-8").read()
BAT_BYTES = io.open(os.path.join(ROOT, "run_astra.bat"), "rb").read()
BAT = BAT_BYTES.decode("utf-8")


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.setenv("ASTRA_GAMES", "1")
    shutil.rmtree(_table.DIR, ignore_errors=True)
    yield


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(app, "_ensure_astra", lambda: None)
    app.app.config["TESTING"] = True
    return app.app.test_client()


def _state(client):
    r = client.get("/api/game/state")
    assert r.status_code == 200
    return r.get_json()


# ------------------------------------------------------- the board on the wire
def test_the_board_is_on_the_wire_while_a_game_is_open(client):
    _table.open_game("sokoban", 0)
    st = _table.load()
    s = _state(client)
    assert s["open"] is True
    assert s["board"] == _table._module("sokoban").render(st["state"]).rstrip()
    assert s["legal"] == list(_table.legal(st)), "her own PLAY lines, while open"
    assert s["played"] == []


def test_played_holds_only_the_moves_the_game_accepted(client):
    _table.open_game("sokoban", 0)
    _table.play("move right")
    before = _state(client)["played"]
    assert before == ["move right"]
    _text, out = _table.play("fly")         # not a move the game will take
    assert out is None
    assert _state(client)["played"] == before, "a refusal is not a move she made"


def test_the_finished_board_stays_and_legal_goes(client):
    _table.open_game("sokoban", 0)
    _table.play("move right")
    _table.play("move right")
    s = _state(client)
    assert s["open"] is False and s["outcome"] == "won"
    assert s["board"], "how it ended stays on the wire; the panel must not go blank"
    assert "legal" not in s, "nothing left to do on a finished game"
    assert s["played"] == ["move right", "move right"]


def test_a_render_that_raises_costs_the_board_not_the_page(client, monkeypatch):
    _table.open_game("sokoban", 0)

    class _Broken:
        NAME = "sokoban"

        @staticmethod
        def render(_state):
            raise RuntimeError("no board today")

    monkeypatch.setattr(_table, "_module", lambda _g: _Broken)
    s = _state(client)
    assert "board" not in s
    assert s["board_error"].startswith("RuntimeError")
    assert s["on"] is True and "moves" in s, "the rest of the state still answers"


def test_no_ledger_read_was_added_per_poll(client, monkeypatch):
    """summary() already parses moves.jsonl once for `recorded`. The board
    must not add a second parse on every poll."""
    _table.open_game("sokoban", 0)
    calls = []
    real = _table.moves
    monkeypatch.setattr(_table, "moves", lambda *a, **k: (calls.append(1), real(*a, **k))[1])
    _state(client)
    assert len(calls) == 1


# -------------------------------------------------------------- the panel
def _between(text, a, b):
    i = text.index(a)
    return text[i:text.index(b, i)]


def test_the_overlay_is_in_both_shared_selectors():
    """A lone #game-overlay rule compiles and never shows. The hide/show pair
    is a comma list of every overlay."""
    # Anchored on the shared list (it begins with #trust-overlay): the file
    # also has lone *-overlay rules, e.g. #nav-restart-overlay, that are not
    # this pair.
    hidden = re.search(r"^\s*(#trust-overlay(?:,#[\w-]+-overlay)*)\{display:none;", HTML, re.M)
    shown = re.search(r"^\s*(#trust-overlay\.open(?:,#[\w-]+-overlay\.open)*)\{display:flex;\}", HTML, re.M)
    assert hidden and "#game-overlay" in hidden.group(1).split(",")
    assert shown and "#game-overlay.open" in shown.group(1).split(",")


def test_the_three_events_are_handled_in_the_one_sse_handler():
    handler = _between(HTML, "es.onmessage=", "es.onerror=")
    for kind in ("game_open", "game_move", "game_done"):
        assert f"event.type==='{kind}'" in handler, kind
    assert HTML.count("new EventSource(") == 1, "one stream; a second holds its own server queue"


def test_the_board_is_set_as_text_never_through_escapehtml():
    """escapeHtml turns \\n into <br>, which doubles every line break inside
    a <pre> and destroys the grid."""
    assert "board.textContent = s.board" in HTML
    assert "escapeHtml(s.board" not in HTML
    board_css = re.search(r"\.game-board\{[^}]*\}", HTML).group(0)
    assert "white-space:pre;" in board_css and "pre-wrap" not in board_css


def test_the_live_log_is_reset_by_game_open_and_nothing_else():
    """game_open is pushed BEFORE open_game writes table.json (app.py
    _game_sitting). A poll in that window reads the old game, so keying the
    log on the polled game/seed would wipe the first move when the key
    caught up. The event is the authority."""
    assert HTML.count("let _gameLog") == 1
    resets = [m.start() for m in re.finditer(r"_gameLog = \[\];", HTML)]
    assert len(resets) == 2, "the declaration, and the game_open handler"
    open_block = _between(HTML, "event.type==='game_open'", "event.type==='game_move'")
    assert "_gameLog = [];" in open_block
    refresh = _between(HTML, "async function refreshGame(", "async function askToPlay(")
    assert "_gameLog = [" not in refresh, "the poll must never wipe the live log"


def test_nothing_in_the_panel_names_a_game_for_her():
    """She decides whether to play, and which. The panel has one ask, and
    the endpoint that forces a named game is wired to no control."""
    assert "/api/game/ask" in HTML
    assert "/api/game/play" not in HTML
    panel = _between(HTML, 'id="game-overlay"', 'id="trust-overlay"')
    assert panel.count("<button") == 1
    assert 'onclick="askToPlay()"' in panel


def test_every_new_id_is_unique():
    for i_d in ("game-overlay", "game-panel", "game-board", "game-empty", "game-legal-wrap",
                "game-legal", "game-log", "game-log-head", "game-last", "game-ask",
                "game-answer", "game-status", "game-progress", "game-btn"):
        assert HTML.count(f'id="{i_d}"') == 1, i_d


def test_the_poll_runs_only_while_open_and_is_cleared_on_close():
    opener = _between(HTML, "function openGamePanel(", "function closeGamePanel(")
    closer = _between(HTML, "function closeGamePanel(", "function openTrustPanel(")
    assert "setInterval(refreshGame" in opener and "clearInterval(_gameTimer)" in opener
    assert "clearInterval(_gameTimer)" in closer and "_gameTimer = null" in closer


def test_the_fallback_log_header_is_true_in_both_cases():
    """The accepted-moves fallback shows when this page saw no live events.
    That is two honest cases, not one: the game is still going and the page
    arrived late, or it is finished and the page never watched it."""
    render = _between(HTML, "function _gameRenderLog(", "async function refreshGame(")
    assert "opened mid-game" in render and "did not watch it" in render
    assert "s.open" in render, "which wording depends on whether the game is open"


def test_the_last_finished_game_is_labelled_as_such():
    """_game_last only updates at game_done. During a live sitting it is the
    game BEFORE this one; after the sitting it is the game on the table.
    'previous game' was true for the first case only (seen live 2026-09-03,
    under a board showing the win it called previous)."""
    refresh = _between(HTML, "async function refreshGame(", "async function askToPlay(")
    assert "'last finished: '" in refresh
    assert "'previous game: '" not in refresh


# ---------------------------------------------------------------- the bat
def test_the_bat_is_still_crlf_and_kept_its_section_sign():
    assert BAT_BYTES.count(b"\r\n") == BAT_BYTES.count(b"\n"), "every LF must be a CRLF"
    assert BAT_BYTES.endswith(b"\r\n")
    assert "§" in BAT, "the UTF-8 section sign on the ADVICE line"


def test_the_bridge_starts_once_before_the_loop_after_check():
    starts = [m.start() for m in re.finditer(r'^start "Astra Discord bridge" ', BAT, re.M)]
    assert len(starts) == 1, "exactly one start, with its title (start eats the first quoted arg)"
    loop = BAT.index("\r\n:loop\r\n")
    assert starts[0] < loop, "inside :loop every wake and crash restart would spawn another bridge"
    check = BAT.index("-m astra_discord --check")
    assert check < starts[0], "--check runs first and gates the start"
    block = BAT[check:starts[0]]
    assert "if errorlevel 1" in block and "goto :bridge_done" in block
    assert BAT.count("\r\n:bridge_done\r\n") == 1


def test_the_token_is_never_expanded_onto_a_command_line():
    assert "%ASTRA_DISCORD_TOKEN%" not in BAT
    assert "ASTRA_DISCORD_TOKEN=" not in BAT, "never set here, never written here"


def test_the_bridge_is_skipped_cleanly_when_discord_is_off():
    assert 'if not "%ASTRA_DISCORD%"=="1" goto :bridge_done' in BAT


def test_the_bridge_keeps_its_window_so_a_traceback_stays_readable():
    line = re.search(r'^start "Astra Discord bridge" .*$', BAT, re.M).group(0)
    assert "cmd /k" in line and "-m astra_discord" in line
    assert "/b" not in line.split("cmd")[0], "/b shares her console; Ctrl+C would kill the bridge"


def test_the_channels_default_is_her_actual_channel():
    m = re.search(r'if not defined ASTRA_DISCORD_CHANNELS set "ASTRA_DISCORD_CHANNELS=([^"]+)"', BAT)
    assert m, "the same if-not-defined idiom as every other flag"
    p = os.path.join(ROOT, "astra_workspace", "discord", "channels.json")
    if not os.path.exists(p):
        pytest.skip("her Discord mirror is not on this machine")
    try:
        rows = json.load(io.open(p, encoding="utf-8"))
    except ValueError:
        pytest.skip("channels.json unreadable here")
    names = {str(r.get("name") or "").lstrip("#") for r in (rows or []) if isinstance(r, dict)}
    if not names:
        pytest.skip("no channels recorded yet")
    for c in m.group(1).split(","):
        assert c.strip() in names, f"{c!r} is not a channel she has: {sorted(names)}"
