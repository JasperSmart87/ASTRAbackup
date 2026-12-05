"""ASTRA_OWN_BODY_LINES (Wren for Jasper, 1 Dec 2026): a body line appears only if she wrote it, or as the correction
of her own body line backed by records -- never as a canned add-on to a reply that is not about her body."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import body_claim_receipts as bcr  # noqa: E402
import receipt_self_check as rsc  # noqa: E402

CANNED = ("I am standing at the middle of the room.", "I'm not holding anything now.")
# The 20:48:35 reply's lines 1, 2 and 4 are verbatim from the log; her line 3 was not logged anywhere, so this one is
# a stand-in with the two features the log shows it had: a body-list word ("steps") and the claim-match hit
# "ungrounded location built on broken". With the switch off it reproduces the live log exactly.
DRAFT_2048 = ("I see what you\u2019re doing here\u2014this is a deliberate tightening of the rules around how I handle "
              "COMPUTE steps, ANSWER outputs, and REVIEW checks. The changes make sense as a way to ensure consistency "
              "and prevent errors from slipping through undetected. The first one matters most, because nothing should "
              "be built on broken steps. The second (moving non-code text into WHY) is also reasonable\u2014it keeps the "
              "core logic clean while preserving context.")


def _live(monkeypatch, on="1", pose="standing", place="the middle of the room"):
    monkeypatch.setenv("ASTRA_OWN_BODY_LINES", on)
    monkeypatch.setenv("ASTRA_RECEIPT_SELF_CHECK", "1")
    monkeypatch.setenv("ASTRA_SELF_CHECK_BODY_LINES", "1")
    monkeypatch.setenv("ASTRA_SELF_CHECK_KEEP_WORDS", "1")
    monkeypatch.setattr(rsc, "last_text_in", lambda *a, **k: None)
    monkeypatch.setattr(rsc, "live_carrying", lambda: "")
    monkeypatch.setattr(rsc, "live_place", lambda: place)
    monkeypatch.setattr(rsc, "live_pose", lambda: pose)
    monkeypatch.setattr(rsc, "detect_endpoint_constraints", lambda *a, **k: "")
    monkeypatch.setattr(rsc, "_default_log", lambda *a: None)


def _all_weak(n):
    return '{"marks":[%s],"rewrite":""}' % ",".join('{"n":%d,"mark":"unsupported","why":"x"}' % i for i in range(1, n + 1))


def test_2048_reply_ships_as_she_wrote_it(monkeypatch):
    _live(monkeypatch)
    out, _ = rsc.finalise(DRAFT_2048, [], query=lambda *a, **k: _all_weak(4), live_fetch=False)
    assert out == DRAFT_2048
    assert not any(c in out for c in CANNED)


def test_2048_baseline_switch_off_reproduces_the_live_insert(monkeypatch):
    _live(monkeypatch, on="0")
    out, _ = rsc.finalise(DRAFT_2048, [], query=lambda *a, **k: _all_weak(4), live_fetch=False)
    assert "I am standing at the middle of the room. I'm not holding anything now." in out
    assert "built on broken" not in out                      # her line 3 was what got swapped out


def test_code_talk_is_not_a_body_claim():
    for line in rsc.split_lines(DRAFT_2048) + ["I'd move on to the next fix.", "I hold that view.",
                                                "I look at the results again.", "Each step builds on the last result.",
                                                "If a COMPUTE fails, I mark it FAILED and fix it before rerunning."]:
        assert not rsc.is_body_claim(line), line


def test_real_body_lines_still_are():
    for line in ["I am standing at the middle of the room.", "I'm not holding anything now.", "I'm sitting on the floor.",
                 "I picked up the ball and placed it on the desk.", "My hands are empty.", "The ball is blue.",
                 "Standing here by the window, I feel calm.", "I can't reach it from here.", "I've been lying on the bed."]:
        assert rsc.is_body_claim(line), line


def test_claim_match_ignores_non_body_on_phrases():
    assert bcr.conflicts("Nothing should be built on broken steps.", []) == []
    assert bcr.conflicts("I focus on the question first.", []) == []
    found = bcr.conflicts("The ball is on the desk.", [])
    assert any(f.get("kind") == "ungrounded_location" for f in found)        # a real one still counts


def test_her_wrong_pose_line_is_corrected_with_only_the_pose(monkeypatch):
    _live(monkeypatch)
    draft = "I'm sitting on the floor. " + "The plan sounds fair to me."
    marks = '{"marks":[{"n":1,"mark":"contradicted","why":"pose is standing"}],"rewrite":""}'
    out, _ = rsc.finalise(draft, [], query=lambda *a, **k: marks, live_fetch=False)
    assert "The plan sounds fair to me." in out and "sitting" not in out
    assert "standing" in out
    assert "holding" not in out                    # she said nothing about her hands: no holding line is added


def test_no_take_added_to_a_reply_not_about_her_body(monkeypatch):
    monkeypatch.setenv("ASTRA_OWN_BODY_LINES", "1")
    monkeypatch.setenv("ASTRA_SELF_CHECK_KEEP_WORDS", "1")
    monkeypatch.setattr(rsc, "claim_receipt_block", lambda *a, **k: "")
    monkeypatch.setattr(rsc, "_account_lines", lambda r, s: ["I picked up the ball.", "I am standing."])
    state = {"targets": {"ball": {"gripped": "now holding the ball"}}, "order": ["ball"]}
    text = "Thanks for asking, I feel calm tonight."
    assert rsc.gated_candidate(text, [], state, {"her_lines": [text]}, lambda *a: None) == text
    body = "I'm standing by the desk now. Thanks for asking."
    out = rsc.gated_candidate(body, [], state, {"her_lines": [body]}, lambda *a: None)
    assert out.startswith(body) and "I picked up the ball." in out   # a reply about her body still says the take


def test_correction_for_picks_only_matching_facts():
    acct = ["I am standing at the middle of the room.", "I'm not holding anything now."]
    assert rsc.correction_for("I'm sitting on the bed.", acct) == ["I am standing at the middle of the room."]
    assert rsc.correction_for("I'm holding the ball.", acct) == ["I'm not holding anything now."]
