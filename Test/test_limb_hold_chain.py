"""ASTRA_LIMB_HOLD_CHAIN (Wren, 2 Dec 2026): a named limb is never a walk target; '<limb> pose: <name>' is refused plainly."""
import os
import sys

import pytest

sys.path.insert(0, os.environ.get("WR_BODY_PAD_DIR") or os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import body_pad as bp  # noqa: E402


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("ASTRA_BODY_PAD", "1")
    monkeypatch.setenv("ASTRA_REFLEX_STUCK_RELEASE", "1")
    monkeypatch.delenv("ASTRA_LIMB_HOLD_CHAIN", raising=False)


def test_limb_plus_pose_name_is_refused_not_walked_to():
    op, notes = bp.op_from("pad hold left arm pose: cradle")
    assert op is None and "no named poses" in notes[0]
    _, why = bp.move_op("pad hold left arm pose: crouched_arm, hold right leg pose: bent_right_leg")
    assert why.count("was not done") == 2


def test_limb_hold_inside_a_line_is_a_limb_hold():
    op, notes = bp.op_from("pad hold right leg, look closely")
    assert op["inputs"] == [{"c": "LIMB", "mode": "hold", "with": [], "limbs": ["right leg"]}] and not op.get("goal")
    assert "'look closely' was not done" in notes[0]


def test_one_limb_input_per_line_in_her_order():
    op, notes = bp.op_from("pad let go of my left arm, hold right leg")
    assert op["inputs"] == [{"c": "LIMB", "mode": "release", "with": [], "limbs": ["left arm"]}]
    assert "'hold right leg' was not done" in notes[0]
    op, _ = bp.op_from("pad hold left arm, hold right leg")
    assert op["inputs"][0]["limbs"] == ["left arm", "right leg"] and len(op["inputs"]) == 1


def test_objects_and_buttons_unchanged(monkeypatch):
    # Lines that name no limb take exactly the old path, whatever other switches are set.
    for line in ("pad hold the ball", "pad hold l3", "pad hold l3, look crystal2", "pad go bed and lie"):
        on = bp.op_from(line)
        monkeypatch.setenv("ASTRA_LIMB_HOLD_CHAIN", "0")
        assert bp.op_from(line) == on, line
        monkeypatch.delenv("ASTRA_LIMB_HOLD_CHAIN")
    op, _ = bp.op_from("pad hold left arm")
    assert op["inputs"][0]["limbs"] == ["left arm"]


def test_help_no_longer_reads_like_a_pose_form():
    assert "|pose:" not in bp.limb_hold_help() and "no named poses" in bp.limb_hold_help()


def test_switch_off_is_as_before(monkeypatch):
    monkeypatch.setenv("ASTRA_LIMB_HOLD_CHAIN", "0")
    op, _ = bp.op_from("pad hold right leg, look closely")
    assert op["goal"]["target"] == "right leg"
    assert "|pose:" in bp.limb_hold_help()


def test_live_gaps_0821_0941():
    # 'hold pose' inside a line, holds with no commas, a thigh: all limb holds, never a walk.
    op, notes = bp.op_from("pad hold pose, look ball")
    assert op["inputs"][0]["c"] == "LIMB" and len(op["inputs"][0]["limbs"]) == 6 and "'look ball' was not done" in notes[0]
    op, _ = bp.op_from("pad hold right arm hold left arm hold trunk")
    assert op["inputs"] == [{"c": "LIMB", "mode": "hold", "with": [], "limbs": ["right arm", "left arm", "trunk"]}]
    op, _ = bp.op_from("pad hold left thigh, hold right thigh")
    assert op["inputs"][0]["limbs"] == ["left leg", "right leg"]
    op, _ = bp.op_from("pad go bed and hold the ball")   # no limb named: the old path, not a limb hold
    assert not (op and op.get("inputs") and op["inputs"][0].get("c") == "LIMB")

def test_trailing_underscore_verb_is_not_a_walk():
    # Live 11:01:08 / 11:01:20: 'pad hold left arm put_down' was read as go 'left arm put'.
    op, notes = bp.op_from("pad hold left arm put_down")
    assert op["inputs"] == [{"c": "LIMB", "mode": "hold", "with": [], "limbs": ["left arm"]}]
    assert not op.get("goal")
    assert "put_down" in notes[0] and "was not done" in notes[0]
    op, notes = bp.op_from("pad hold left arm look_closely")
    assert op["inputs"][0]["limbs"] == ["left arm"] and not op.get("goal")
    assert "look_closely" in notes[0]
    op, notes = bp.op_from("pad hold left arm putdown")
    assert op["inputs"][0]["c"] == "LIMB" and "putdown" in notes[0]
    op, notes = bp.op_from("pad hold right leg put_down look_closely")
    assert op["inputs"][0]["limbs"] == ["right leg"] and not op.get("goal")
    assert "put_down" in notes[0] and "look_closely" in notes[0]
    # A pose name that happens to contain an underscore is still a refused pose, not a peeled verb.
    op, notes = bp.op_from("pad hold left arm pose: crouched_arm")
    assert op is None and "no named poses" in notes[0]


def test_trailing_underscore_verb_switch_off(monkeypatch):
    monkeypatch.setenv("ASTRA_LIMB_HOLD_CHAIN", "0")
    op, _ = bp.op_from("pad hold left arm put_down")
    assert not (op and op.get("inputs") and op["inputs"][0].get("c") == "LIMB")
