"""ASTRA_SELF_CHECK_KEEP_WORDS (Wren for Jasper, 1 Dec 2026): the self-check may correct a body line in place,
but her other sentences always ship as she wrote them. Switch "0" = the old whole-reply swap."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import receipt_self_check as rsc  # noqa: E402

# Shaped like the 18:52/18:53 replies to Wren: her answer about REVIEW, no body claim in it.
REVIEW = ("Yes, treat them differently. If REVIEW marks an answer → unsupported, I dig for more evidence first. "
          "If it marks it unfalsifiable, I stop and say the data cannot settle it. "
          "That keeps me from guessing twice.")
BODY_LINE = "I am standing at the middle of the room."


def _live(monkeypatch, pose="standing", place="the middle of the room"):
    monkeypatch.setenv("ASTRA_RECEIPT_SELF_CHECK", "1")
    monkeypatch.setenv("ASTRA_SELF_CHECK_BODY_LINES", "1")
    monkeypatch.setattr(rsc, "last_text_in", lambda *a, **k: None)
    monkeypatch.setattr(rsc, "live_carrying", lambda: "")
    monkeypatch.setattr(rsc, "live_place", lambda: place)
    monkeypatch.setattr(rsc, "live_pose", lambda: pose)
    monkeypatch.setattr(rsc, "detect_endpoint_constraints", lambda *a, **k: "")
    monkeypatch.setattr(rsc, "_default_log", lambda *a: None)


def _verdict_marks(n):
    return '{"marks":[%s],"rewrite":"%s"}' % (
        ",".join('{"n":%d,"mark":"unsupported","why":"not in body state"}' % i for i in range(1, n + 1)),
        "I am standing at the middle of the room. I'm not holding anything now.")


def test_1853_her_words_not_replaced_by_body_line(monkeypatch):
    _live(monkeypatch)
    monkeypatch.setenv("ASTRA_SELF_CHECK_KEEP_WORDS", "1")
    out, info = rsc.finalise(REVIEW, [], query=lambda *a, **k: _verdict_marks(4), live_fetch=False)
    assert out == REVIEW


def test_her_own_words_trip_the_verdict_filter():
    assert rsc.is_checker_verdict(REVIEW)       # why the whole-text gate called her reply a "checker verdict"


def test_1853_baseline_switch_off_swaps_whole_reply(monkeypatch):
    _live(monkeypatch)
    monkeypatch.setenv("ASTRA_SELF_CHECK_KEEP_WORDS", "0")
    out, _ = rsc.finalise(REVIEW, [], query=lambda *a, **k: _verdict_marks(4), live_fetch=False)
    assert "dig for more evidence" not in out          # the bug, reproduced with the switch off
    assert "standing" in out


def test_1852_unparseable_keeps_her_lines_and_fixes_only_the_body_line(monkeypatch):
    _live(monkeypatch)
    monkeypatch.setenv("ASTRA_SELF_CHECK_KEEP_WORDS", "1")
    draft = "I'm sitting on the floor. " + REVIEW
    cut = '{"marks":[{"n":1,"mark":"contradicted","why":"pose is stan'   # max_tokens cut the JSON
    out, info = rsc.finalise(draft, [], query=lambda *a, **k: cut, live_fetch=False)
    assert info["skipped"] == "unparseable"
    for line in rsc.split_lines(REVIEW):
        assert line in out
    assert "sitting" not in out
    assert "standing" in out
    assert out.count(BODY_LINE) <= 1


def test_1852_baseline_switch_off_drops_her_reply(monkeypatch):
    _live(monkeypatch)
    monkeypatch.setenv("ASTRA_SELF_CHECK_KEEP_WORDS", "0")
    draft = "I'm sitting on the floor. " + REVIEW
    out, _ = rsc.finalise(draft, [], query=lambda *a, **k: '{"marks":[{"n":1', live_fetch=False)
    assert "dig for more evidence" not in out


def test_model_whole_rewrite_cannot_drop_her_lines(monkeypatch):
    _live(monkeypatch)
    monkeypatch.setenv("ASTRA_SELF_CHECK_KEEP_WORDS", "1")
    draft = "I'm lying on the bed. Let me know if anything feels off during the warm start."
    raw = ('{"marks":[{"n":1,"mark":"contradicted","why":"pose is standing"}],'
           '"rewrite":"I am standing. I am not gripping anything right now."}')
    out, _ = rsc.finalise(draft, [], query=lambda *a, **k: raw, live_fetch=False)
    assert "Let me know if anything feels off during the warm start." in out
    assert "lying on the bed" not in out
    assert "standing" in out


def test_all_body_draft_still_corrected(monkeypatch):
    _live(monkeypatch)
    monkeypatch.setenv("ASTRA_SELF_CHECK_KEEP_WORDS", "1")
    draft = "I'm sitting on the floor."
    raw = '{"marks":[{"n":1,"mark":"contradicted","why":"pose is standing"}],"rewrite":"I am standing."}'
    out, _ = rsc.finalise(draft, [], query=lambda *a, **k: raw, live_fetch=False)
    assert "sitting" not in out


def test_body_line_said_once():
    t = ("That sounds like a good plan. I am crouching at the middle of the room. "
         "I am crouching at the middle of the room. I'm not holding anything now. I'm not holding anything now.")
    out = rsc.dedupe_body_sentences(t)
    assert out.count("I am crouching at the middle of the room.") == 1
    assert out.count("I'm not holding anything now.") == 1
    assert out.startswith("That sounds like a good plan.")
    keep = "Yes. Yes. I agree."
    assert rsc.dedupe_body_sentences(keep) == keep            # her own repeats are hers


def test_budget_fits_the_draft(monkeypatch):
    monkeypatch.delenv("ASTRA_SELF_CHECK_TOKEN_CAP", raising=False)
    assert rsc.check_budget("I am here.") == 256
    long = " ".join(["This is one of her longer sentences about the plan we made today."] * 8)
    b = rsc.check_budget(long)
    assert 256 < b <= 1024
    assert rsc.check_budget(long * 20) == 1024
    monkeypatch.setenv("ASTRA_SELF_CHECK_TOKEN_CAP", "512")
    assert rsc.check_budget(long * 20) == 512


def test_finalise_uses_and_tags_the_budget(monkeypatch):
    _live(monkeypatch)
    monkeypatch.setenv("ASTRA_SELF_CHECK_SKIP_NONBODY", "0")   # this test is about the check's own budget, so the check must run
    monkeypatch.setenv("ASTRA_SELF_CHECK_KEEP_WORDS", "1")
    seen = {}

    def q(prompt, max_tokens=0, **k):
        seen["max"] = max_tokens
        seen["tag"] = rsc.token_tag(max_tokens) in prompt
        return '{"marks":[{"n":1,"mark":"supported","why":""}],"rewrite":""}'
    draft = " ".join(["She wrote a long and careful answer to the question here."] * 8)
    _out, info = rsc.finalise(draft, [], query=q, live_fetch=False)
    assert seen["max"] > 256 and seen["tag"] and info["tag"] == rsc.token_tag(seen["max"])


def test_publish_text_keeps_her_verdict_like_words(monkeypatch):
    monkeypatch.setenv("ASTRA_SELF_CHECK_KEEP_WORDS", "1")
    info = {"rewritten": True, "her_lines": rsc.split_lines(REVIEW)}
    out = rsc.publish_text(REVIEW, info, outcomes=[])
    assert out == REVIEW


def test_checker_written_verdict_line_still_removed(monkeypatch):
    monkeypatch.setenv("ASTRA_SELF_CHECK_KEEP_WORDS", "1")
    text = "I would love that. Line 2 → unsupported."
    out = rsc.gated_candidate(text, [], {}, {"her_lines": ["I would love that."]}, lambda *a: None)
    assert out == "I would love that."


def test_missing_take_is_added_not_swapped(monkeypatch):
    # Behaviour with ASTRA_OWN_BODY_LINES=0. With it on (Jasper 1 Dec 20:49) a reply that is not about her body gets
    # no body sentence added: see tests/test_own_body_lines.py::test_no_take_added_to_a_reply_not_about_her_body.
    monkeypatch.setenv("ASTRA_OWN_BODY_LINES", "0")
    monkeypatch.setenv("ASTRA_SELF_CHECK_KEEP_WORDS", "1")
    monkeypatch.setattr(rsc, "claim_receipt_block", lambda *a, **k: "")
    monkeypatch.setattr(rsc, "_account_lines", lambda r, s: ["I picked up the ball.", "I am standing."])
    state = {"targets": {"ball": {"gripped": "now holding the ball"}}, "order": ["ball"]}
    text = "Thanks for asking, I feel calm tonight."
    out = rsc.gated_candidate(text, [], state, {"her_lines": [text]}, lambda *a: None)
    assert out.startswith(text) and "I picked up the ball." in out


def test_pose_disagreement_does_not_correct_her(monkeypatch):
    _live(monkeypatch, pose="standing")
    monkeypatch.setenv("ASTRA_SELF_CHECK_KEEP_WORDS", "1")
    rows = [{"kind": "outcome", "outcome": "done", "said": "hold L3: sitting on the floor"}]
    draft = "I'm sitting on the floor. " + REVIEW
    out, info = rsc.finalise(draft, rows, query=lambda *a, **k: '{"marks":[{"n":1', live_fetch=False)
    assert info.get("pose_disputed") == "standing vs sitting"
    assert out.startswith("I'm sitting on the floor.")
    assert "I am standing" not in out


def test_receipt_pose_reads_latest():
    rows = [{"outcome": "done", "said": "pad handoff: posture lying"},
            {"outcome": "done", "said": "hold L3: sitting on the floor"},
            {"outcome": "failed", "said": "pad handoff: posture standing"}]
    assert rsc.receipt_pose(rows) == "sitting"
    assert rsc.receipt_pose([{"said": "walked to the desk"}]) == ""


def test_1923_model_only_mark_on_a_true_body_line_is_not_acted_on(monkeypatch):
    # Live 19:23:45: the model marked "I'm not holding anything now." contradicted by "Now holding: nothing".
    _live(monkeypatch)
    monkeypatch.setenv("ASTRA_SELF_CHECK_KEEP_WORDS", "1")
    draft = ("I am standing at the middle of the room. I'm not holding anything now. "
             "The change feels right to me.")
    raw = ('{"marks":[{"n":1,"mark":"unsupported","why":"not in body state"},'
           '{"n":2,"mark":"contradicted","why":"contradicts Now holding: nothing"}],'
           '"rewrite":"I stand at the center of the room. The ball is blue. I hold nothing."}')
    out, _ = rsc.finalise(draft, [], query=lambda *a, **k: raw, live_fetch=False)
    assert out == draft


def test_confirmed_wrong_pose_still_corrected_with_records_account(monkeypatch):
    _live(monkeypatch)
    monkeypatch.setenv("ASTRA_SELF_CHECK_KEEP_WORDS", "1")
    draft = "I'm sitting on the floor. The change feels right to me."
    raw = ('{"marks":[{"n":1,"mark":"contradicted","why":"pose is standing"}],'
           '"rewrite":"I stand at the center of the room. The ball is blue."}')
    out, _ = rsc.finalise(draft, [], query=lambda *a, **k: raw, live_fetch=False)
    assert "sitting" not in out and "The change feels right to me." in out
    assert "ball is blue" not in out          # the records' account, not the model's extra attributes
