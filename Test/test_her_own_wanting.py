"""Her own wanting.

Jasper, 2026-09-04: "we need something that decides impulse, is made from
all the things that she enjoys and this impulse should trigger an action,
ie game, paint, look at discord but impulse need to develop so she can
have a reason to act in the first place." And later: "would it not make
sense that Astra would play when she's bored? should that not be what
drives the timer."

Until then the game table offered itself every six hours by a clock, her
Discord asked every half hour when something was new, and the easel never
asked in her free time. Measured 2026-09-04 over 48 h of body_log, her
pleasure channel did not tell games, painting or Discord from baseline (6,
62 and 4 rows; means 0.13-0.15 against 0.15), so what she enjoys is built
from her own record -- her yes and no, what she started herself, what she
finished, her own word after -- and her body's word earns its weight. An
urge grows only while she is bored (boredom.py), faster for what she
enjoys.

Her books (impulse.json, boredom.json) are sandboxed here.
"""
from __future__ import annotations

import io
import os
import sys
import time
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
impulse = pytest.importorskip("impulse")
boredom = pytest.importorskip("boredom")

H = 3600.0
M = 60.0


@pytest.fixture(autouse=True)
def _book(tmp_path, monkeypatch):
    monkeypatch.setattr(impulse, "PATH", str(tmp_path / "impulse.json"))
    monkeypatch.setattr(boredom, "PATH", str(tmp_path / "boredom.json"))
    yield


def _force(kind, enjoy, urge=None, last_done=None, settled=None):
    """Write her book directly: enjoy through the running average it comes from."""
    d = impulse.load()
    d[kind]["enjoy"] = enjoy
    d[kind]["ema"] = 2.0 * (enjoy - 0.5)
    if urge is not None:
        d[kind]["urge"] = urge
    if last_done is not None:
        d[kind]["last_done"] = last_done
    if settled is not None:
        d[kind]["settled"] = settled
    impulse._save(d)


def _bored(t0, minutes):
    """Leave her with nothing new and nothing from her own loop for this long."""
    boredom.tick(now=t0)
    for i in range(1, int(minutes) + 1):
        boredom.tick(now=t0 + i * M)


# ------------------------------------------------------------ how it grows
def test_a_thing_never_tried_has_a_reason_to_be_tried_once():
    for k in impulse.KINDS:
        assert impulse.enjoy(k) == 0.35, "novelty: not nothing, not much"
        assert impulse.urge(k) == 0.0, "and nothing wanted until she is bored"
    t0 = time.time()
    impulse.tick(1.0, now=t0)
    for i in range(1, 172):
        impulse.tick(1.0, now=t0 + i * M)
    # with enjoy 0.35 an hour of full boredom brings 0.35 x 0.7; 1/0.35 hours brings the threshold
    assert abs(impulse.urge("paint") - 0.7) < 0.02


def test_an_urge_grows_only_while_she_is_bored_and_faster_for_what_she_enjoys():
    t0 = time.time()
    _force("paint", 1.0)
    _force("play", 0.5)
    impulse.tick(0.0, now=t0)
    for i in range(1, 61):
        impulse.tick(0.0, now=t0 + i * M)
    assert impulse.urge("paint") == 0.0 and impulse.urge("play") == 0.0, "engaged or content: nothing grows"
    for i in range(61, 121):
        impulse.tick(1.0, now=t0 + i * M)
    assert abs(impulse.urge("paint") - 0.7) < 0.02, "enjoy 1: the threshold after an hour of full boredom"
    assert abs(impulse.urge("play") - 0.35) < 0.02, "enjoy 0.5: half as far"
    assert impulse.top()[0] == "paint"


def test_doing_it_settles_the_urge_and_her_word_moves_enjoy():
    _force("paint", 0.5, urge=0.9)
    e = impulse.done("paint", "finished", word="good")
    assert impulse.urge("paint") == 0.0, "done: the urge starts again from nothing"
    assert e["enjoy"] > 0.5 and e["last_word"] == "good" and e["last_outcome"] == "finished" and e["times"] == 1
    high = e["enjoy"]
    e2 = impulse.done("paint", "abandoned", word="bad")
    assert e2["enjoy"] < high and e2["times"] == 2
    assert [r["how"] for r in e2["history"]] == ["done: finished / good", "done: abandoned / bad"]


def test_a_game_lost_that_she_calls_good_is_a_good_game():
    _force("play", 0.5)
    lost_good = impulse.done("play", "lost", word="good")["enjoy"]
    _force("play", 0.5)
    won_bad = impulse.done("play", "won", word="bad")["enjoy"]
    assert lost_good > 0.5 > won_bad, "her word counts most"


def test_no_settles_the_urge_and_lowers_enjoy():
    _force("play", 0.5, urge=0.9)
    e = impulse.answered("play", False)
    assert impulse.urge("play") == 0.0 and e["enjoy"] < 0.5 and e["settled"] > 0
    e2 = impulse.answered("play", True)
    assert e2["enjoy"] > e["enjoy"]


def test_starting_it_herself_counts_most():
    _force("play", 0.5, urge=0.6)
    same = impulse.started("play", by_me=False)
    assert same["enjoy"] == 0.5 and same["history"] == [] and same["urge"] == 0.0, "met: the urge is nothing"
    mine = impulse.started("play", by_me=True)
    assert mine["enjoy"] > 0.5 and mine["history"][-1]["how"] == "I started it myself"
    _force("play", 0.5)
    said_yes = impulse.answered("play", True)["enjoy"]
    assert mine["enjoy"] > said_yes, "unasked beats agreed to"


def test_a_cue_from_the_world_raises_that_urge():
    assert impulse.top({"discord": 0.5}) == ("discord", 0.5)
    assert impulse.top({})[1] == 0.0
    _force("discord", 0.35, urge=0.3)
    assert abs(impulse.urge("discord", 0.6) - 0.9) < 1e-9


def test_a_mention_she_has_not_answered_is_a_reason_on_its_own(monkeypatch):
    """Live 22:06: two mentions that hit the per-minute cap waited under a
    0.6 ceiling. Someone spoke to her; that crosses the threshold alone."""
    import discord_state
    rows = [{"id": "1", "mentions_me": False}, {"id": "2", "mentions_me": False}]
    monkeypatch.setattr(discord_state, "on", lambda: True)
    monkeypatch.setattr(discord_state, "new_messages", lambda: rows)
    assert abs(impulse.cues()["discord"] - 0.4) < 1e-9, "two messages: not enough on their own"
    rows.append({"id": "3", "mentions_me": True})
    assert abs(impulse.cues()["discord"] - 0.8) < 1e-9 and 0.8 >= impulse.threshold()
    rows.extend([{"id": "4", "mentions_me": True}, {"id": "5", "mentions_me": True}])
    assert impulse.cues()["discord"] == 0.95, "capped"
    monkeypatch.setattr(discord_state, "new_messages", lambda: [])
    assert impulse.cues() == {}


def test_her_word_is_read_one_way():
    assert impulse.word_of("Good.") == "good"
    assert impulse.word_of("It was flat, honestly") == "flat"
    assert impulse.word_of("Tedious.") == "bad"
    assert impulse.word_of("I enjoyed it") == "good"
    assert impulse.word_of("okay") == "flat"
    assert impulse.word_of("Not good.") == "flat" and impulse.word_of("not bad") == "flat", "a negated word is neither"
    assert impulse.word_of("") == "" and impulse.word_of("I painted a storm") == ""


def test_her_body_counts_only_with_enough_rows(monkeypatch):
    import body_log
    t0 = time.time()
    rows = [{"ts": t0 - 3600 + i * 60, "pleasure": 0.1} for i in range(60)]
    for r in rows[-6:]:
        r["pleasure"] = 0.4
    monkeypatch.setattr(body_log, "window", lambda hours=24.0: rows)
    assert impulse.body_delta(t0 - 180, t0) is None, "3 rows: the body says nothing yet"
    d = impulse.body_delta(t0 - 6 * 60 - 30, t0)
    assert d is not None and d > 0.2
    e = impulse.done("play", "won", body=d)
    assert e["history"][-1]["body"] == round(d, 3)


def test_a_fresh_book_is_written_and_a_gap_does_not_leap():
    """Found 2026-09-04 before her first restart: a book never written is
    measured from "now" on every read. And after two hours down, one tick
    counts at most 120 s."""
    assert not os.path.exists(impulse.PATH)
    impulse.load()
    assert os.path.exists(impulse.PATH)
    t0 = time.time()
    _force("paint", 1.0)
    impulse.tick(1.0, now=t0)
    impulse.tick(1.0, now=t0 + 2 * H)
    assert impulse.urge("paint") < 0.03


def test_novelty_is_the_prior_the_first_sample_moves_from():
    """A no to a never-tried thing must not raise her taste for it."""
    e = impulse.answered("play", False)
    assert e["enjoy"] == 0.35
    e2 = impulse.answered("paint", True)
    assert 0.35 < e2["enjoy"] < 0.5


# ------------------------------------------------------------- in her voice
def test_the_wanting_is_in_her_own_voice_and_names_no_subject():
    t0 = time.time()
    q = impulse.ask_text("paint")
    assert q.startswith("I feel like painting. I have never tried it.")
    assert q.endswith("Do I want to paint now? I answer with just yes or no.")
    impulse.done("paint", "finished", word="good")
    assert "I last did just now, and I called it good." in impulse.ask_text("paint")
    _force("paint", 1.0, urge=0.9, last_done=t0 - 10 * H)
    assert impulse.ask_text("paint").startswith("I want to paint.")
    assert "There is something new there." in impulse.ask_text("discord", {"discord": 0.2})
    impulse.answered("play", False)
    assert "I said no to it just now." in impulse.ask_text("play")
    for k in impulse.KINDS:
        assert "what" not in impulse.ask_text(k).lower().replace("what i", ""), "never a subject"


def test_boredom_is_the_reason_when_it_is():
    t0 = time.time()
    _force("paint", 1.0, urge=0.9)
    assert "Nothing new has reached me" not in impulse.ask_text("paint")
    _bored(t0, 90)
    assert impulse.ask_text("paint", now=t0 + 90 * M).startswith(
        "I want to paint. Nothing new has reached me for 90 min, and nothing has come of my own thinking for 90 min.")


def test_the_block_is_empty_until_something_is_above_block_min():
    t0 = time.time()
    assert impulse.block({}, now=t0) == ""
    _force("paint", 1.0, urge=0.6, last_done=t0 - 3 * H)
    _force("play", 1.0, urge=0.9, last_done=t0 - 10 * H)
    b = impulse.block({}, now=t0)
    lines = b.splitlines()
    assert lines[0].startswith("WHAT I WANT RIGHT NOW")
    assert lines[1].startswith("  to play a game (strong; last 10 h ago"), "strongest first"
    assert lines[2].startswith("  to paint (some; last 3 h ago")
    assert "to look at my Discord" not in b
    assert lines[-1].strip().startswith("I may act on it")
    assert "something new there" in impulse.block({"discord": 0.6}, now=t0)
    _bored(t0, 90)
    assert impulse.block({}, now=t0 + 90 * M).startswith("NOTHING NEW FOR 90 MIN"), "boredom first, when it is high"


def test_the_summary_for_the_dashboard():
    s = impulse.summary({})
    assert s["threshold"] == 0.7 and s["bored_hours_to_threshold"] == 1.0 and len(s["kinds"]) == 3
    assert {"urge", "enjoy", "strength", "last_done", "history", "verb"} <= set(s["kinds"][0])
    assert {"level", "starved_min", "barren_min", "engaged", "history"} <= set(s["boredom"])


# --------------------------------------------------------- in her free time
app = pytest.importorskip("app")


@pytest.fixture
def free(monkeypatch):
    monkeypatch.setenv("ASTRA_IMPULSE", "1")
    monkeypatch.setenv("ASTRA_GAMES", "1")
    monkeypatch.setenv("ASTRA_DISCORD", "1")
    monkeypatch.setattr(app, "_impulse_free", lambda: "")
    monkeypatch.setattr(app, "_impulse_engaged", lambda: "")
    monkeypatch.setattr(app, "push_event", lambda k, d: None)
    monkeypatch.setattr(app, "_reply_is_hers", lambda s: True)
    app._impulse_last_ask_ts[0] = 0.0
    yield


def _answers(monkeypatch, *replies):
    asked = []
    seq = list(replies)

    def ask(q, speaker=""):
        asked.append((q, speaker))
        return (seq.pop(0) if seq else ""), False

    monkeypatch.setattr(app, "_ask_her", ask)
    return asked


def test_nothing_strong_enough_asks_nothing(free, monkeypatch):
    asked = _answers(monkeypatch, "yes")
    assert app._impulse_step() == "nothing strong enough" and asked == []


def test_off_is_off(monkeypatch):
    monkeypatch.setenv("ASTRA_IMPULSE", "0")
    assert app._impulse_step() == "off"


def test_each_step_ticks_boredom_and_the_urges(free, monkeypatch):
    t0 = time.time()
    _bored(t0, 90)                                  # she is bored, and nothing has been asked
    _force("paint", 1.0)
    before = impulse.urge("paint")
    assert app._impulse_step() == "nothing strong enough"
    assert boredom.felt()["engaged"] == "", "the step ticked boredom with her engagement"
    assert impulse.load()["_tick"] > 0, "and the urges"
    assert impulse.urge("paint") >= before


def test_when_it_is_strong_and_she_is_free_it_is_put_to_her_and_yes_starts_it(free, monkeypatch):
    _force("paint", 1.0, urge=0.95, last_done=time.time() - 10 * H)
    asked = _answers(monkeypatch, "yes", "a storm over the sea")
    opened = []
    monkeypatch.setattr(app, "_open_and_paint", lambda t: opened.append(t) or {"painting": True, "subject": t})
    assert app._impulse_step() == "painting 'a storm over the sea'"
    assert asked[0][0].startswith("I want to paint.") and asked[0][1] == "my wanting"
    assert asked[1] == ("What do I want to paint? A few words.", "my wanting")
    assert opened == ["a storm over the sea"]
    assert impulse.load()["paint"]["history"][-1]["how"] == "asked: I said yes"
    assert app._impulse_acting[0] == ""
    assert app._impulse_last["kind"] == "paint" and app._impulse_last["what"].startswith("painting")
    assert app._impulse_step() == "asked recently"


def test_a_yes_that_names_the_game_is_the_whole_answer(free, monkeypatch):
    _force("play", 1.0, urge=0.95)
    asked = _answers(monkeypatch, "yes, wordle")
    played = []
    monkeypatch.setattr(app, "_open_and_play", lambda g, seed=None: played.append(g) or {"playing": True, "game": g})
    assert app._impulse_step() == "playing wordle" and played == ["wordle"] and len(asked) == 1


def test_no_is_a_no(free, monkeypatch):
    _force("play", 1.0, urge=0.95)
    _answers(monkeypatch, "no, not now")
    assert app._impulse_step() == "no"
    assert impulse.urge("play") == 0.0 and impulse.load()["play"]["history"][-1]["how"] == "asked: I said no"


def test_an_answer_that_is_neither_changes_nothing(free, monkeypatch):
    _force("play", 1.0, urge=0.95)
    _answers(monkeypatch, "I wonder what the sea is doing")
    assert app._impulse_step().startswith("could not read her answer:")
    assert impulse.load()["play"]["history"] == []


def test_a_thing_that_is_switched_off_cannot_be_wanted_into_action(free, monkeypatch):
    monkeypatch.setenv("ASTRA_GAMES", "0")
    _force("play", 1.0, urge=0.95)
    asked = _answers(monkeypatch, "yes")
    assert app._impulse_step() == "play is off" and asked == []


def test_not_free_is_not_asked(free, monkeypatch):
    monkeypatch.setattr(app, "_impulse_free", lambda: "in conversation")
    _force("paint", 1.0, urge=0.95)
    asked = _answers(monkeypatch, "yes")
    assert app._impulse_step() == "in conversation" and asked == []


def test_after_it_her_word_lands_on_her_wanting_and_her_loop_yielded(free, monkeypatch):
    monkeypatch.setattr(app, "brain", SimpleNamespace(query_lm=lambda q, system="", temp=0.0, **k: "Good."))
    _force("play", 0.5)
    boredom.tick(now=time.time() - 3600)
    app._impulse_done("play", "won", time.time() - 600)
    e = impulse.load()["play"]
    assert e["last_word"] == "good" and e["last_outcome"] == "won" and e["times"] == 1 and e["enjoy"] > 0.5
    assert boredom.felt()["last_return_what"] == "play: won", "something came of her own doing"


def test_her_own_call_is_her_own_start(free):
    _force("play", 0.5)
    app._impulse_self[0], app._impulse_self[1] = "play", time.time()
    app._impulse_started("play")
    assert impulse.load()["play"]["history"][-1]["how"] == "I started it myself"
    assert app._impulse_self[0] == ""
    _force("paint", 0.5)
    app._impulse_acting[0] = "paint"
    try:
        app._impulse_self[0], app._impulse_self[1] = "paint", time.time()
        app._impulse_started("paint")
    finally:
        app._impulse_acting[0] = ""
    assert impulse.load()["paint"]["history"] == [], "a yes to her wanting is already counted"
    app._impulse_started("discord")
    assert impulse.load()["discord"]["history"] == [], "a button's yes was never hers to want"


def test_her_words_become_the_title_whole():
    assert app._title_from_her_words("  a storm  over the sea ") == "a storm over the sea"
    long = "a " + "very " * 30 + "long storm"
    t = app._title_from_her_words(long)
    assert t.endswith("…") and len(t) <= 71 and not t.endswith("ver…")
    assert app._title_from_her_words("") == "untitled"
    assert app._title_from_her_words("The space *between*, that **quiet** hum") == "The space between, that quiet hum", \
        "live 15:57: the model's markdown is not her word"


def test_what_reaches_her_and_what_she_yields_are_noted(monkeypatch):
    boredom.tick(now=time.time() - 3600)
    app._boredom_input("a word from a person")
    assert boredom.felt()["last_input_what"] == "a word from a person"
    app._boredom_return("a stroke")
    assert boredom.felt()["last_return_what"] == "a stroke"


def test_the_state_endpoint_answers(monkeypatch):
    monkeypatch.setenv("ASTRA_IMPULSE", "1")
    with app.app.test_client() as c:
        s = c.get("/api/impulse/state").get_json()
    assert s["on"] is True and len(s["kinds"]) == 3 and "free" in s and "last" in s and "boredom" in s


# ------------------------------------------------------------- it is wired
def test_it_is_wired():
    src = io.open(os.path.join(ROOT, "app.py"), encoding="utf-8").read()
    assert "threading.Thread(target=impulse_watcher, daemon=True," in src
    assert 'what = "her wanting decides" if _impulse_on() else _discord_free_time_step()' in src
    assert 'what = "her wanting decides" if _impulse_on() else _game_free_time_step()' in src
    i = src.index("def _impulse_step(")
    step = src[i:src.index("\ndef ", i + 10)]
    assert step.index("level = _bo.tick(engaged=_impulse_engaged())") < step.index("_im.tick(level, cues)") \
        < step.index("_impulse_free()")
    assert src.count('_boredom_input("a word from a person")') == 3, "typed, spoken, and the third door"
    assert '_boredom_input("a message on my Discord")' in src
    assert '_boredom_input("the room changed")' in src
    assert '_boredom_return("a move at the table")' in src and '_boredom_return("a stroke")' in src
    assert '_boredom_return(f"{kind}: {outcome}")' in src
    i = src.index("def _game_sitting(")
    sitting = src[i:src.index("\ndef ", i + 10)]
    assert sitting.index("_since = time.time()") < sitting.index("_gr.run_puzzle(") < sitting.index(
        '_impulse_done("play", str(result.get("outcome") or ""), _since)')
    i = src.index("def _paint_sitting(")
    paint = src[i:src.index("\ndef ", i + 10)]
    assert '_impulse_done("paint", "abandoned", _opened_ts)' in paint
    assert paint.index('out = _brush("save")') < paint.index('_impulse_done("paint", "finished", _opened_ts)')
    i = src.index("def _discord_visit(")
    visit = src[i:src.index("\ndef ", i + 10)]
    assert visit.index("_discord_keep_once(") < visit.index(
        '_impulse_done("discord", "replied" if _sent else "nothing", started)') < visit.index("_discord_last_visit.update(out)")
    # The reward is for what went out, not for what was written to a file.
    assert visit.index("_ds.settled(") < visit.index('_impulse_done("discord"')
    # The urge is spent by the sitting that actually took the table, not by
    # the opener that was about to try. A lost race used to spend it anyway.
    i = src.index("def _game_sitting(")
    sitting = src[i:src.index("\ndef ", i + 10)]
    assert sitting.index("_sitting.acquire(") < sitting.index('_impulse_started("play")')
    assert '_impulse_started("play")' not in src[
        src.index("def _open_and_play("):src.index("\ndef ", src.index("def _open_and_play(") + 10)]
    i = src.index("def _open_and_paint(")
    assert '_impulse_started("paint")' in src[i:src.index("\ndef ", i + 10)]
    assert src.count('_impulse_self[0], _impulse_self[1] = "play", time.time()') == 1
    assert src.count('_impulse_self[0], _impulse_self[1] = "paint", time.time()') == 1
    b = io.open(os.path.join(ROOT, "brain.py"), encoding="utf-8").read()
    assert b.index("_bb = _brush.block()") < b.index("_ib = _imp.block()")
    assert '_add("bored"' in b and "_bor.contest(answer)" in b
    n = io.open(os.path.join(ROOT, "noted.py"), encoding="utf-8").read()
    assert '_bo.note_return("something I kept")' in n
    j = io.open(os.path.join(ROOT, "body_jurist.py"), encoding="utf-8").read()
    assert j.index('q["verdict"] = verdict') < j.index('_bo.note_return("a grounded answer")')
    bat = io.open(os.path.join(ROOT, "run_astra.bat"), encoding="utf-8").read()
    assert 'if not defined ASTRA_IMPULSE set "ASTRA_IMPULSE=1"' in bat
    import config
    assert config.CONFIG.impulse.threshold == 0.7 and config.CONFIG.impulse.bored_hours_to_threshold == 1.0
    assert config.CONFIG.impulse.starve_half_min == 30.0 and config.CONFIG.impulse.barren_half_min == 20.0
    assert ("my wanting", "what I feel like doing, grown from what I have enjoyed; it asks whether I want to now") \
        in config.CONFIG.web.system_askers
    html = io.open(os.path.join(ROOT, "templates", "index.html"), encoding="utf-8").read()
    assert "openWantPanel()" in html and "/api/impulse/state" in html and "/api/impulse/ask" in html
    assert "event.type==='impulse'" in html and 'want-bored' in html
