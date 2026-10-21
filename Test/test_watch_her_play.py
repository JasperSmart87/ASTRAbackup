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
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
app = pytest.importorskip("app")
_table = pytest.importorskip("astra_tools.games._table")

HTML = io.open(os.path.join(ROOT, "templates", "index.html"), encoding="utf-8").read()
BAT_BYTES = io.open(os.path.join(ROOT, "run_astra.bat"), "rb").read()
BAT = BAT_BYTES.decode("utf-8")
BRIDGE_HELPER = io.open(os.path.join(ROOT, "tools", "start_discord_bridge.ps1"), encoding="utf-8").read()


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.setenv("ASTRA_GAMES", "1")
    shutil.rmtree(_table.DIR, ignore_errors=True)
    # The bridge tests share one sandbox mirror; a beat one test wrote is
    # still fresh for the next unless cleared here.
    try:
        import discord_state as _ds0  # noqa: PLC0415
        os.remove(_ds0.bridge_beat_path())
    except (ImportError, OSError):
        pass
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


def test_the_log_belongs_to_one_game_and_the_poll_notices_another():
    """First pass: reset by game_open and nothing else, because game_open is
    pushed BEFORE open_game writes table.json and a poll in that window
    reads the old game. True, and not enough: a game_open lost to an SSE
    reconnect left the previous game's lines under 'as it happened'.

    Now the log is keyed to the table's opened_ts. game_open clears it and
    marks it waiting (null); the poll adopts only an OPEN game (the finished
    one in the race window is not open), and clears only for a game the log
    does not belong to."""
    assert HTML.count("let _gameLog ") == 1 and HTML.count("let _gameLogFor") == 1
    resets = [m.start() for m in re.finditer(r"_gameLog = \[\];", HTML)]
    assert len(resets) == 3, "the declaration, game_open, and the poll's mismatch branch"
    open_block = _between(HTML, "event.type==='game_open'", "event.type==='game_move'")
    assert "_gameLog = [];" in open_block and "_gameLogFor = null;" in open_block
    assert "refreshGame()" not in open_block, "no poll inside the race window it was written to avoid"
    refresh = _between(HTML, "async function refreshGame(", "async function askToPlay(")
    i_reset = refresh.index("_gameLog = [];")
    assert "ts !== _gameLogFor" in refresh[:i_reset][-200:], (
        "the poll may clear the log only for a game it does not belong to")
    assert "if(s.open && ts) _gameLogFor = ts;" in refresh, "adopt only an OPEN game"


def test_the_table_is_fetched_at_load_and_on_reconnect():
    """Nothing fetched the table at page load, so a dashboard opened
    mid-game showed an unlit button; a game_done lost with the panel closed
    left it lit. The table is the truth; read it at both moments."""
    assert "connectSSE(); refreshGame();" in HTML
    assert "refreshGame()" in _between(HTML, "es.onopen=", "es.onmessage=")


def test_a_move_lights_the_button():
    assert "_gameButtonTint(true)" in _between(HTML, "event.type==='game_move'", "event.type==='game_done'")


def test_the_header_counts_what_this_page_did_not_see():
    """The first live move after joining mid-game used to switch the log to a
    one-line 'as it happened'. The header now counts the table's accepted
    moves the log does not have -- and only when log and table agree on
    which game this is."""
    render = _between(HTML, "function _gameRenderLog(", "async function refreshGame(")
    assert "this page did not see" in render
    assert "s.opened_ts === _gameLogFor" in render
    assert "if(lines > _gameLogLines) el.scrollTop" in render, "follow growth; else stay where he is reading"
    line = _between(HTML, "function _gameLogLine(", "function _gameButtonTint(")
    assert "accepted: (out === 'ok' || out === 'won' || out === 'lost')" in line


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
    # This once asserted a section sign on an "ADVICE run5 (section sign) 6" comment. That comment was replaced when the allocator
    # note was rewritten, so the file legitimately holds no non-ASCII now (checked against git history, 2026-09-30). What the
    # assertion was for is that an edit never mangles the launcher's encoding: it must still decode as strict UTF-8.
    BAT_BYTES.decode("utf-8")


def test_the_bridge_starts_once_before_the_loop_after_check():
    starts = [m.start() for m in re.finditer(r'^powershell .*start_discord_bridge\.ps1', BAT, re.M)]
    assert len(starts) == 1, "one helper invocation per launcher lifetime"
    loop = BAT.index("\r\n:loop\r\n")
    assert starts[0] < loop, "inside :loop every wake and crash restart would spawn another bridge"
    check = BRIDGE_HELPER.index("-m astra_discord --check")
    launch = BRIDGE_HELPER.index("Start-Process -FilePath")
    assert check < launch
    assert "if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }" in BRIDGE_HELPER[check:launch]
    assert "if ($CheckOnly) { exit 0 }" in BRIDGE_HELPER[check:launch]
    assert BAT.count("\r\n:bridge_done\r\n") == 1


def test_the_token_is_never_expanded_onto_a_command_line():
    assert "%ASTRA_DISCORD_TOKEN%" not in BAT
    assert "ASTRA_DISCORD_TOKEN=" not in BAT, "never set here, never written here"


def test_the_bridge_is_skipped_cleanly_when_discord_is_off():
    assert 'if not "%ASTRA_DISCORD%"=="1" goto :bridge_done' in BAT


def test_the_hidden_bridge_retains_stdout_and_tracebacks():
    launch = BRIDGE_HELPER[BRIDGE_HELPER.index("Start-Process -FilePath"):]
    assert "-WindowStyle Hidden" in launch
    assert "-RedirectStandardOutput" in launch and "bridge-console.log" in launch
    assert "-RedirectStandardError" in launch and "bridge-errors.log" in launch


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
    # (20261020-2000) run_astra.bat now names her channel by its Discord id; a
    # recorded id is as much "a channel she has" as a recorded name.
    names = {str(r.get("name") or "").lstrip("#") for r in (rows or []) if isinstance(r, dict)}
    names |= {str(r.get("id")) for r in (rows or []) if isinstance(r, dict) and r.get("id")}
    if not names:
        pytest.skip("no channels recorded yet")
    for c in m.group(1).split(","):
        assert c.strip() in names, f"{c!r} is not a channel she has: {sorted(names)}"


# -------------------------------------------------- second pass: app and table
def test_opened_ts_is_on_the_wire(client):
    _table.open_game("sokoban", 0)
    assert _state(client)["opened_ts"] == _table.load()["opened_ts"]


def test_a_finished_game_on_the_table_is_not_what_she_is_doing():
    """_sitting is shared with the easel. With a won game on the table and
    her at the easel, 'Ask her to play' said she was already playing it."""
    _table.open_game("sokoban", 0)
    _table.play("move right")
    _table.play("move right")
    assert _table.load()["outcome"] == "won"
    assert app._sitting.acquire(blocking=False)
    try:
        assert app._game_ask_her() == {"asked": False, "already": True, "game": "a sitting"}
        out = app._open_and_play("sokoban")
        assert out["already"] is True and out["game"] == "a sitting"
    finally:
        app._sitting.release()


def test_a_game_left_open_by_a_restart_is_recorded_as_abandoned(client):
    _table.open_game("sokoban", 0)
    _table.play("move right")
    assert _table.load()["outcome"] is None
    assert _table.abandon("the process ended mid-game") == "sokoban"
    assert _table.load()["outcome"] == "abandoned"
    row = _table.moves()[-1]
    assert row["outcome"] == "abandoned" and row["reason"] == "the process ended mid-game"
    assert row["n_moves"] == 1 and row["action"] == ""
    assert _table.abandon("again") is None, "nothing open, nothing to do"
    s = _state(client)
    assert s["open"] is False and s["outcome"] == "abandoned" and s["board"]


def test_abandoned_does_not_count_as_finished_or_as_a_try(monkeypatch):
    import game_record
    # game_record has its own ledger paths; conftest isolates _table.DIR,
    # not these. Without this the test summed HER record and the bench's.
    monkeypatch.setattr(game_record, "MOVES_MINE", os.path.join(_table.DIR, "moves.jsonl"))
    monkeypatch.setattr(game_record, "MOVES_BENCH", os.path.join(_table.DIR, "no-bench.jsonl"))
    _table.open_game("sokoban", 0)
    _table.play("move right")
    _table.abandon("test")
    s = game_record.summary()
    assert s["games_finished"] == 0 and s["refused_rate"] == 0.0


def test_the_boot_reconcile_runs_before_the_games_watcher_starts():
    src = io.open(os.path.join(ROOT, "app.py"), encoding="utf-8").read()
    seg = _between(src, "target=discord_watcher", "_services_started = True")
    assert "_gt_boot.pause(" in seg
    assert seg.index(".pause(") < seg.index("target=games_watcher")
    assert "_sitting.locked()" in seg, "never close a game someone is at"


def test_restart_pause_retains_board_and_a_real_move_resumes(client):
    import game_state
    _table.open_game('sokoban', 0)
    _table.play('move right')
    before = _table.load()
    assert _table.pause('restart') == 'sokoban'
    paused = _table.load()
    assert paused['state'] == before['state']
    assert paused['moves'] == before['moves']
    assert paused['opened_ts'] == before['opened_ts']
    assert _table.summary()['paused']
    assert 'PAUSED' in game_state.block()
    assert _table.pause('again') is None
    _table.play('move right')
    assert _table.load()['outcome'] == 'won'
    assert not _table.summary()['paused']


def test_a_dropped_sse_client_is_closed_not_pinged_forever():
    src = io.open(os.path.join(ROOT, "app.py"), encoding="utf-8").read()
    gen = _between(src, "def generate():", "return Response(")
    assert "mine in _event_clients" in gen
    assert gen.index("mine in _event_clients") < gen.index('"type":"ping"')


def test_a_yes_that_names_the_game_is_the_whole_answer(monkeypatch):
    """Live 17:18: 'yes ... CALL play wordle', asked again, unreadable,
    logged as no."""
    asked = []
    monkeypatch.setattr(app, "_ask_her", lambda q, speaker="": (asked.append(q), ('yes\n\n**CALL:** {"fn": "play", "args": {"game": "wordle"}}', False))[1])
    monkeypatch.setattr(app, "_reply_is_hers", lambda t: True)
    monkeypatch.setattr(app, "push_event", lambda k, d: None)
    opened = []
    monkeypatch.setattr(app, "_open_and_play", lambda g, seed=None: (opened.append(g), {"game": g, "open": True, "playing": True})[1])
    out = app._game_ask_her()
    assert opened == ["wordle"] and out["playing"] is True and out["named_in"] == "the yes"
    assert len(asked) == 1, "she named it; asking which one again is not listening"


def test_the_free_time_line_says_what_happened():
    line = app._game_outcome_line
    assert line({"playing": True}) == "playing"
    assert line({"asked": True, "wants": False, "answer": "no thanks"}) == "no"
    assert line({"asked": True, "wants": None, "answer": "hmm"}).startswith("could not read her answer")
    assert line({"asked": True, "wants": True, "game": "", "answer": "the blue one"}).startswith("yes, but named no game")
    assert line({"asked": True, "wants": True, "busy": False, "answer": "yes"}) == "yes, then the model dropped before she named one"
    assert line({"asked": True, "hers": False}).startswith("not hers")
    assert line({"asked": True, "busy": True}) == "busy"
    assert line({"asked": False, "already": True, "game": "a sitting"}) == "busy"


# ------------------------------------------------------ second pass: the bridge
bridge = pytest.importorskip("astra_discord")
ds = pytest.importorskip("discord_state")


def _channels(monkeypatch, names):
    # CONFIG.discord is frozen and its channels are fixed at config import;
    # the bridge reads them through one helper so a test can stand in.
    monkeypatch.setattr(bridge, "_channels", lambda: list(names))


def test_check_reports_each_state_and_never_prints_the_token(monkeypatch, capsys):
    monkeypatch.setenv("ASTRA_DISCORD", "1")
    monkeypatch.delenv("ASTRA_DISCORD_TOKEN", raising=False)
    _channels(monkeypatch, ["general"])
    assert bridge.check() == 2
    monkeypatch.setenv("ASTRA_DISCORD_TOKEN", "sekrit-token-value")
    assert bridge.check() == 0
    _channels(monkeypatch, [])
    assert bridge.check() == 2, "no channels is NOT READY: a bridge with none blinds her"
    out = capsys.readouterr().out
    assert "sekrit-token-value" not in out
    assert "NOT READY" in out and "READY -- python -m astra_discord" in out
    assert "channels to watch: (none)" in out


def test_a_second_bridge_refuses_to_start_and_check_says_so(monkeypatch, capsys):
    """The lock is the fact. A heartbeat was time-enforced and had two
    windows (two starts within half a second; a login slower than the
    beat); the kernel holds the lock and drops it on any death."""
    monkeypatch.setenv("ASTRA_DISCORD", "1")
    monkeypatch.setenv("ASTRA_DISCORD_TOKEN", "sekrit-token-value")
    _channels(monkeypatch, ["general"])
    held = bridge._try_lock()          # another bridge, for the length of this test
    assert held is not None
    try:
        os.makedirs(ds.DIR, exist_ok=True)
        with io.open(ds.bridge_beat_path(), "w", encoding="utf-8") as fh:
            json.dump({"pid": 424242, "ts": time.time()}, fh)
        assert bridge.other_bridge() is not None
        assert bridge.check() == 3
        assert bridge.main() == 3, "refused before discord is even imported"
        assert bridge._LOCK_FD is None, "the loser holds nothing"
        out = capsys.readouterr().out
        assert "sekrit-token-value" not in out and "424242" in out
    finally:
        bridge._unlock(held)
    # The lock is free, but the fake beat is still fresh -- and a fresh beat
    # from another pid is a bridge too. Stale it, then nobody is there.
    with io.open(ds.bridge_beat_path(), "w", encoding="utf-8") as fh:
        json.dump({"pid": 424242, "ts": time.time() - 60}, fh)
    assert bridge.other_bridge() is None, "lock released and beat stale: nobody there"
    assert bridge.check() == 0


def test_a_fresh_beat_from_another_pid_is_a_bridge_too(monkeypatch):
    """The bridge on Jasper's machine when this landed was the old code: it
    beats and holds no lock. It must still block a twin. A stale beat is a
    dead bridge and blocks nothing."""
    monkeypatch.setenv("ASTRA_DISCORD", "1")
    monkeypatch.setenv("ASTRA_DISCORD_TOKEN", "sekrit-token-value")
    os.makedirs(ds.DIR, exist_ok=True)
    with io.open(ds.bridge_beat_path(), "w", encoding="utf-8") as fh:
        json.dump({"pid": 424242, "ts": time.time()}, fh)
    assert bridge.other_bridge() is not None
    assert bridge.main() == 3 and bridge._LOCK_FD is None, "refused, and the lock let go"
    fd = bridge._try_lock()
    assert fd is not None, "the loser let the lock go"
    bridge._unlock(fd)
    with io.open(ds.bridge_beat_path(), "w", encoding="utf-8") as fh:
        json.dump({"pid": 424242, "ts": time.time() - 60}, fh)
    assert ds.bridge_alive() is False and bridge.other_bridge() is None


def test_the_lock_is_taken_once_and_released():
    a = bridge._try_lock()
    assert a is not None
    assert bridge._try_lock() is None, "held: a second taker fails at once, no waiting"
    bridge._unlock(a)
    b = bridge._try_lock()
    assert b is not None, "released: free again"
    bridge._unlock(b)


def test_my_own_beat_is_not_another_bridge():
    bridge.beat()
    assert ds.bridge_alive() is True
    assert bridge.other_bridge() is None


def test_the_heartbeat_reaches_the_dashboard_summary(monkeypatch):
    monkeypatch.setenv("ASTRA_DISCORD", "1")
    assert ds.summary()["bridge"]["alive"] is False
    bridge.beat()
    s = ds.summary()["bridge"]
    assert s["alive"] is True and s["pid"] == os.getpid() and s["age_s"] is not None


def test_the_discord_panel_says_whether_the_bridge_is_running():
    """A bridge dead from a bad token sat in a kept window behind her
    console and looked, from the dashboard, exactly like a healthy one."""
    fn = _between(HTML, "async function refreshDiscord(", "async function askToLookAtDiscord(")
    assert "bridge running" in fn and "bridge NOT running" in fn
    assert "s.bridge" in fn


def test_the_bat_handles_already_running_and_a_tokenless_shell():
    # (20261020-2000) the tokenless-shell check moved from the bat into the helper
    # (it reads the User token itself and exits 3 without one); the bat gates the
    # bridge on ASTRA_DISCORD before calling the helper. Original: tests_updated\.
    gate = 'if not "%ASTRA_DISCORD%"=="1" goto :bridge_done'
    assert gate in BAT and BAT.index(gate) < BAT.index("start_discord_bridge.ps1") < BAT.index("\n:bridge_done")
    assert BRIDGE_HELPER.index("if (-not $env:ASTRA_DISCORD_TOKEN) {") < BRIDGE_HELPER.index("if ($LASTEXITCODE -eq 3) { exit 3 }")
    assert "if ($LASTEXITCODE -eq 3) { exit 3 }" in BRIDGE_HELPER
    assert "if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }" in BRIDGE_HELPER
    assert "if errorlevel 1 echo" in BAT
    assert "run this again" not in BAT, "she boots regardless; that line was false"
    assert "<" not in _between(BAT, gate, "\n:bridge_done"), (
        "no redirection characters inside an echo")


# ------------------------------------------- the 17:46 run: free time and the log
def test_free_time_is_not_free_time_mid_conversation(monkeypatch):
    """The Discord offer fired 36 s after her reply to Jasper, while he was
    typing; her next reply to HIM opened with the answer to it."""
    monkeypatch.setattr(app, "last_human_time", time.time() - 30)
    assert app._in_conversation(5.0) is True
    monkeypatch.setattr(app, "last_human_time", time.time() - 6 * 60)
    assert app._in_conversation(5.0) is False
    monkeypatch.setattr(app, "last_human_time", 0.0)
    assert app._in_conversation(5.0) is False, "nobody has spoken yet: not a conversation"
    src = io.open(os.path.join(ROOT, "app.py"), encoding="utf-8").read()
    for fn in ("def _game_free_time_step", "def _discord_free_time_step"):
        seg = _between(src, fn, "\ndef ")
        assert 'return "in conversation"' in seg, fn
        assert seg.index("_in_conversation(") < seg.index("_settled("), (
            fn + ": before the settle clock, so the line says which it was")
    # both watchers keep quiet about it; since 2026-09-04 their quiet lists end
    # with "her wanting decides" (impulse.py), so the count is of that tail
    assert src.count('"her wanting decides")') == 2, "both watchers keep quiet about it"
    assert src.count('"in conversation"') >= 4, "in conversation is still on both lists"
    import config
    assert config.CONFIG.games.idle_min == 5.0
    assert config.CONFIG.discord.visit_idle_min == 5.0


def test_the_discord_line_does_not_call_an_unreadable_answer_no():
    src = io.open(os.path.join(ROOT, "app.py"), encoding="utf-8").read()
    seg = _between(src, "def _discord_free_time_step", "\ndef discord_watcher")
    assert "if wants is None:" in seg and "could not read her answer" in seg
    assert seg.index("if wants is None:") < seg.index('return "no"')
