"""ASTRA_PAD_CHAIN_SHORTHAND (2 Dec 2026): 'look ball' is a pad look, not a failed chain verb.
Live 16:36-16:44 GMT: look ball produced R3+RS inputs and also 'parse failed: look is not a pad or goal action'."""
import os

import body_pad as bp


def setup_function():
    os.environ.pop("ASTRA_PAD_CHAIN_SHORTHAND", None)


def test_look_ball_is_left_for_the_pad():
    r = bp.parse_command_chain("look ball")
    assert r["errors"] == []
    assert r["failed"] == []
    assert r["goals"] == []


def test_look_diary_and_bare_look():
    for text in ("look diary", "look", "look the ball"):
        r = bp.parse_command_chain(text)
        assert r["errors"] == [], text
        assert r["goals"] == [], text


def test_pick_and_look_closely_unchanged():
    pick = bp.parse_command_chain("pick up the ball")
    assert pick["goals"] and pick["goals"][0]["action"] == "pick" and pick["goals"][0]["target"] == "ball"
    close = bp.parse_command_chain("look closely")
    assert close["errors"] == []
    assert close["goals"] and close["goals"][0]["action"] == "look closely"


def test_switch_off_is_the_old_failure():
    os.environ["ASTRA_PAD_CHAIN_SHORTHAND"] = "0"
    r = bp.parse_command_chain("look ball")
    assert r["errors"] and "look" in r["errors"][0] and "not a pad or goal action" in r["errors"][0]


def test_op_from_does_not_fail_the_parse(monkeypatch):
    os.environ.setdefault("ASTRA_BODY_PAD", "1")
    monkeypatch.delenv("ASTRA_PAD_CHAIN_SHORTHAND", raising=False)
    _op, notes = bp.op_from("look ball")
    assert not any("not a pad or goal action" in str(n) for n in notes)
