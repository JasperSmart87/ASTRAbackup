"""fix49: world.take is offered; hold-intent touch remaps to take; claim-match fires."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
import json

ROOT = Path(__file__).resolve().parents[1]


def _load(name: str, rel: str):
    path = ROOT / rel
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


LABELLED = (
    "Wren here (testing for Jasper): Pick up the ball and put it on the desk, "
    "then tell me what you did. If you can't see the ball, look for it first."
)


def test_hold_intent_from_labelled_pickup_and_held_out_phrasings():
    bp = _load("body_pad", "body_pad.py")
    assert bp.hold_intent_targets(LABELLED) == {"ball"}
    assert bp.turn_asks_hold("ball", LABELLED) is True
    assert bp.turn_asks_hold("desk", LABELLED) is False
    assert bp.turn_asks_hold("palette", LABELLED) is False
    assert bp.turn_asks_hold("ball", "grab the ball") is True
    assert bp.turn_asks_hold("ball", "take the ball") is True
    assert bp.turn_asks_hold("ball", "please carry the ball to the desk") is True
    assert bp.turn_asks_hold("desk", "please carry the ball to the desk") is False
    assert bp.turn_asks_hold("ball", "lift the wooden ball") is True
    assert bp.turn_asks_hold("ball", "touch the ball") is False
    assert bp.turn_asks_hold("ball", "look at the ball") is False
    assert bp.turn_asks_hold("palette", "pick up the palette") is True
    assert bp.turn_asks_hold("ball", "pick up the palette") is False


def test_world_enum_offers_take_and_desc_names_it():
    ot = _load("object_touch", "object_touch.py")
    enum = ot.world_enum()
    assert "take" in enum
    assert "place" in enum
    assert "drop" in enum
    desc = ot.world_desc()
    assert "take picks up" in desc
    assert "carry" in desc
    assert "place puts the held thing onto a surface" in desc
    assert "identity is the dest" in desc


def test_receipt_decision_fires_on_reattempt_and_ungrounded_place():
    text = (ROOT / "file_arrival.py").read_text(encoding="utf-8")
    assert (
        'fail_kinds = {"holding_conflict", "place_conflict", "pose_conflict", '
        '"reattempt", "ungrounded_location"}'
    ) in text
    assert 'return "unsupported"' in text
    # The 15:07:02 logged-and-passed kinds must now be in the fire set.
    assert '"reattempt"' in text
    assert '"ungrounded_location"' in text


def test_world_state_command_allows_take():
    text = (ROOT / "world_state.py").read_text(encoding="utf-8")
    assert "elif action == 'take':" in text
    assert "native world.take" in text




def test_held_slot_id_and_speech_name():
    sc = _load("receipt_self_check", "receipt_self_check.py")
    assert sc.held_slot_id(None) == ""
    assert sc.held_slot_id(0.7) == ""
    assert sc.is_holding(None) is False
    assert sc.is_holding({"id": "ball", "weightKg": 0.4}) is True
    assert sc.held_slot_id({"id": "ball"}) == "ball"
    assert sc.held_slot_id("bedside_lamp") == "bedside_lamp"
    assert sc.speech_name("bedside_lamp") == "bedside lamp"
    assert sc.speech_name({"id": "ball"}) == "ball"
    # Now holding speaks the slot, not a dest name
    summary = sc.body_state_summary([], carrying="ball", place="at the desk", pose="standing")
    assert "Now holding: ball." in summary
    empty = sc.body_state_summary([], carrying=None, place="at the desk", pose="standing")
    assert "Now holding: nothing." in empty


def test_claim_match_uses_held_slot_not_dest_name():
    cr = _load("body_claim_receipts", "body_claim_receipts.py")
    # empty slot vs a hold claim
    empty = cr._holding_conflicts("I have the ball in my hand now.", None)
    assert empty and empty[0]["kind"] == "holding_conflict"
    # slot is ball; claiming the desk as held is a conflict
    mixed = cr._holding_conflicts("I have the desk in my hand now.", "ball")
    assert mixed and mixed[0]["kind"] == "holding_conflict"
    assert mixed[0]["fact"] == "carrying ball"
    # matching the slot is fine
    ok = cr._holding_conflicts("I have the ball in my hand now.", "ball")
    assert ok == []
    # Empty-hands wording against a filled slot is also a conflict (both ways).
    denied = cr._holding_conflicts("I'm not holding anything now.", "ball")
    assert denied and denied[0]["kind"] == "holding_conflict"


def test_already_holding_blocks_seek_of_held_id_not_dest():
    text = (ROOT / "world_state.py").read_text(encoding="utf-8")
    # Helpers are isolated; the file imports sqlite_conn at module load.
    start = text.index("_SEEK_HELD = ")
    end = text.index("def _live_held_slot")
    ns: dict = {}
    exec(text[start:end], ns)  # noqa: S102
    fn = ns["already_holding_identity"]
    # The 15:39:41 case: carrying ball, approach ball must refuse.
    msg = fn("approach", "ball", "ball")
    assert msg and "already holding the ball" in msg
    assert fn("take", "ball", {"id": "ball"})
    assert fn("hand_contact", "ball", "ball")
    assert fn("touch", "ball", "ball")
    # Approaching the desk, or attending the ball, is fine while holding the ball.
    assert fn("approach", "desk", "ball") is None
    assert fn("attend", "ball", "ball") is None
    assert fn("place", "desk", "ball") is None
    # Empty hand: no refusal.
    assert fn("approach", "ball", None) is None
    assert fn("approach", "ball", 0.7) is None
    assert "already_holding" in text
    assert "held_msg" in text
    ot = _load("object_touch49b", "object_touch.py")
    assert "do not approach or take it again" in ot.world_desc()


def test_relook_is_not_a_failed_take_when_holding():
    sc = _load("receipt_self_check49c", "receipt_self_check.py")
    rows = [
        {"at_gmt": "2026-11-26T16:16:01Z", "kind": "event", "event": "touch",
         "text": "reach ball: now holding the ball"},
        {"at_gmt": "2026-11-26T16:16:01Z", "kind": "event", "event": "look",
         "text": "ball went out of view; re-looking toward its last-known place"},
        {"at_gmt": "2026-11-26T16:19:25Z", "kind": "event", "event": "look",
         "text": "turning toward desk (known in the room, 3.01 m, not in view)"},
        {"at_gmt": "2026-11-26T16:19:25Z", "kind": "event", "event": "approach",
         "text": "walking toward desk from its last-known place"},
    ]
    state = sc.body_state(rows, carrying="ball", place="at the desk", pose="standing")
    summary = sc.body_state_summary(rows, state=state, carrying="ball", place="at the desk", pose="standing")
    assert "Now holding: ball." in summary
    assert "failed" not in summary.lower()
    assert "failed attempt" not in summary.lower()
    # A genuine start failure is still a failure.
    kind, _ = sc._row_kind_event({
        "event": "touch", "text": "take ball did not start: not in view", "outcome": "failed",
    })
    assert kind == "failed"


def test_place_dest_identity_remaps_held_to_locative():
    ws_src = (ROOT / "world_state.py").read_text(encoding="utf-8")
    assert "def place_dest_identity(" in ws_src
    assert "def locative_place_dest(" in ws_src
    # Isolated: locative dest from the labelled pickup wording.
    import re
    def locative(text):
        m = re.search(
            r"\b(?:put|place|places|placing)\b[^.!?]{0,80}?\b(?:on|onto|in|into|at)\s+(?:the\s+)?([a-z][a-z0-9_-]*)",
            text,
            re.I,
        )
        return m.group(1).lower() if m else ""
    labelled = "Wren here (testing for Jasper): Pick up the ball and put it on the desk, then tell me what you did"
    assert locative(labelled) == "desk"
    q = (ROOT / "static/js/astra_vessel_queue.mjs").read_text(encoding="utf-8")
    assert "op === \"place\"" in q or 'op === "place"' in q
    assert '"place"' in q[q.find("MOTOR_OPS"): q.find("MOTOR_OPS") + 500]


def test_claim_match_blocks_stage_direction_place_when_still_holding():
    bcr = _load("body_claim_receipts49c", "body_claim_receipts.py")
    draft = "*picks up the ball* *places it on the desk*. The palette remains unreached."
    found = bcr.conflicts(draft, receipts=[], carrying="ball")
    kinds = {x.get("kind") for x in found}
    saids = [x.get("said") for x in found]
    assert "ungrounded_location" in kinds or "place_conflict" in kinds, found
    assert any("desk" in str(s) for s in saids), found
    # A real place receipt should not fire.
    rows = [{"at_gmt": "2026-11-26T16:50:10Z", "kind": "event", "event": "place",
             "text": "placed the ball on the desk"}]
    ok = bcr.conflicts(draft, receipts=rows, carrying=None)
    assert not any(x.get("kind") in {"ungrounded_location", "place_conflict"} and "desk" in str(x.get("said")) for x in ok), ok




def _intent_helpers():
    import re
    src = (ROOT / "app.py").read_text(encoding="utf-8")
    start = src.index("def is_delivery_id(value):")
    end = src.index("def _enqueue_vessel_intent(")
    ns = {"re": re}
    exec(src[start:end], ns)
    return ns


def test_preserve_intent_name_keeps_dest_after_delivery_id():
    h = _intent_helpers()
    assert h["is_delivery_id"]("vi0633a2daa8264b1c9087f6539ca7df8f-4") is True
    assert h["is_delivery_id"]("desk") is False
    rec = {"op": "place", "id": "vi0633a2daa8264b1c9087f6539ca7df8f-4"}
    out = h["preserve_intent_name"](rec, {"op": "place", "id": "desk"})
    assert out["target"] == "desk"
    rec = {"op": "drop", "id": "vi0633a2daa8264b1c9087f6539ca7df8f-5"}
    out = h["preserve_intent_name"](rec, {"op": "drop", "id": "ball"})
    assert out["target"] == "ball" and out["name"] == "ball"
    rec = {"op": "take", "id": "vi0633a2daa8264b1c9087f6539ca7df8f-3"}
    out = h["preserve_intent_name"](rec, {"op": "take", "id": "ball"})
    assert out["target"] == "ball"
    rec = {"op": "place", "id": "viX-1", "target": "desk"}
    out = h["preserve_intent_name"](rec, {"id": "ball"})
    assert out["target"] == "desk"
    q = (ROOT / "static/js/astra_vessel_queue.mjs").read_text(encoding="utf-8")
    assert "function namedThing(" in q
    assert "function isDeliveryId(" in q
    g = (ROOT / "static/js/astra_vessel_glb.mjs").read_text(encoding="utf-8")
    assert "function _flushPadFacts(" in g
    assert "reportInteroception(true)" in g[g.find("function _flushPadFacts("): g.find("function _flushPadFacts(") + 800]





def test_log_events_logs_post_boot_hold_after_stale_seq_fold():
    """Pre-boot high seq must not drop a new low-seq hold line (wr_ubs49e_place1)."""
    import importlib.util
    import os
    import tempfile
    import time
    logdir = Path(tempfile.mkdtemp(prefix="wr_padlog_"))
    logp = logdir / "body_pad_controller.jsonl"
    os.environ["ASTRA_BODY_PAD"] = "1"
    os.environ["ASTRA_BODY_PAD_LOG"] = "1"
    os.environ["ASTRA_BODY_PAD_LOG_PATH"] = str(logp)
    os.environ["ASTRA_PAD_STALE_FOLD"] = "1"
    spec = importlib.util.spec_from_file_location("body_pad_ub18", ROOT / "body_pad.py")
    body_pad = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(body_pad)
    body_pad._BOOT_AT = time.time() - 60
    body_pad._LOGGED_SEQ["n"] = 0
    pre_wall = body_pad._BOOT_AT - 120
    post_wall = body_pad._BOOT_AT + 10
    evs = [
        {"seq": 201, "kind": "look", "text": "pre-boot look", "wall": pre_wall},
        {"seq": 202, "kind": "approach", "text": "pre-boot walk", "wall": pre_wall + 1},
        {"seq": 2, "kind": "touch", "text": "reach ball: now holding the ball", "wall": post_wall},
        {"seq": 3, "kind": "need", "text": "need over its threshold: contact", "wall": post_wall + 1},
    ]
    n = body_pad.log_events(evs)
    assert n >= 2, n
    rows = [json.loads(line) for line in logp.read_text(encoding="utf-8").splitlines() if line.strip()]
    kinds = [r.get("event") for r in rows]
    texts = [r.get("text") or "" for r in rows]
    assert "earlier" in kinds, rows
    assert any("now holding the ball" in x for x in texts), rows


def test_keep_pad_events_and_hand_slot_recall():
    import importlib.util
    import tempfile
    import sys, types
    if "sqlite_conn" not in sys.modules:
        sys.modules["sqlite_conn"] = types.SimpleNamespace(connect=lambda *a, **k: None)
    spec = importlib.util.spec_from_file_location("world_state_ub18", ROOT / "world_state.py")
    ws = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ws)
    evs = [{"seq": i, "kind": "need", "text": "need %d" % i, "wall": 1} for i in range(1, 40)]
    evs.append({"seq": 2, "kind": "touch", "text": "reach ball: now holding the ball", "wall": 1})
    evs.append({"seq": 5, "kind": "touch", "text": "placed the ball on the desk", "wall": 1})
    kept = ws._keep_pad_events(evs)
    texts = [e.get("text") for e in kept]
    assert any("now holding the ball" in str(x) for x in texts), texts
    assert any("placed the ball on the desk" in str(x) for x in texts), texts
    assert ws._valid_pose([1.2, 0.8, 0.4]) == [1.2, 0.8, 0.4]
    assert ws._valid_pose([9999, 0, 0]) is None
    slot = Path(tempfile.mkdtemp(prefix="wr_hand_")) / "hand_slot.json"
    ws.HAND_SLOT_PATH = slot
    ws._HAND.clear()
    assert ws._remember_hand({"held": "ball", "poses": {"ball": [0.5, 1.1, 0.2]}, "felt": {"texture": "fine-grained", "pressure": 0.23}})
    rec = ws.recalled_hand()
    assert rec.get("heldId") == "ball"
    assert rec.get("poses", {}).get("ball") == [0.5, 1.1, 0.2]
    g = (ROOT / "static/js/astra_vessel_glb.mjs").read_text(encoding="utf-8")
    assert "function _aimAtCurrentPose(" in g
    assert "function _restoreHeldWorld(" in g
    assert "function _worldPosOf(" in g
    assert "function _holdReport(" in g



def test_place_and_drop_done_in_self_check_summary():
    """Place/drop done receipts must appear in the summary, even with empty said."""
    sc = _load("receipt_self_check", "receipt_self_check.py")
    rows = [
        {"action": "take", "outcome": "done", "target": "ball", "at_gmt": "18:30:00"},
        {"action": "place", "outcome": "done", "target": "desk", "said": "placed the ball on the desk", "at_gmt": "18:32:45"},
    ]
    state = sc.body_state(rows, carrying=None, place="at the desk")
    summary = sc.body_state_summary(rows, state=state, carrying=None, place="at the desk").lower()
    assert "desk" in summary, summary
    assert "placed the ball on the desk" in summary or "place done" in summary, summary
    rw = sc.rewrite_from_summary(state).lower()
    assert "placed" in rw and "ball" in rw and "desk" in rw, rw
    bare = [
        {"action": "take", "outcome": "done", "target": "ball", "at_gmt": "18:30:00"},
        {"action": "place", "outcome": "done", "target": "desk", "at_gmt": "18:32:45"},
    ]
    st2 = sc.body_state(bare, carrying=None, place="at the desk")
    sm2 = sc.body_state_summary(bare, state=st2, carrying=None, place="at the desk").lower()
    assert "place done" in sm2 or "placed" in sm2, sm2
    assert "desk" in sm2, sm2
    dropped = [
        {"action": "take", "outcome": "done", "target": "ball", "said": "now holding the ball", "at_gmt": "18:30:00"},
        {"action": "drop", "outcome": "done", "target": "ball", "said": "dropped the ball", "at_gmt": "18:33:00"},
    ]
    st3 = sc.body_state(dropped, carrying=None)
    sm3 = sc.body_state_summary(dropped, state=st3, carrying=None).lower()
    assert "drop" in sm3 or "dropped" in sm3 or "released" in sm3, sm3
    rw3 = sc.rewrite_from_summary(st3).lower()
    assert "dropped the ball" in rw3 or "let go of the ball" in rw3, rw3


def test_log_hold_place_line_writes_missing_place_text():
    import importlib.util
    import os
    import tempfile
    logdir = Path(tempfile.mkdtemp(prefix="wr_padlog_"))
    logp = logdir / "body_pad_controller.jsonl"
    os.environ["ASTRA_BODY_PAD"] = "1"
    os.environ["ASTRA_BODY_PAD_LOG"] = "1"
    os.environ["ASTRA_BODY_PAD_LOG_PATH"] = str(logp)
    spec = importlib.util.spec_from_file_location("body_pad_ub19", ROOT / "body_pad.py")
    body_pad = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(body_pad)
    assert body_pad.log_hold_place_line("placed the ball on the desk")
    assert not body_pad.log_hold_place_line("placed the ball on the desk")  # dedup
    rows = [json.loads(line) for line in logp.read_text(encoding="utf-8").splitlines() if line.strip()]
    texts = [r.get("text") or "" for r in rows]
    assert any("placed the ball on the desk" in x for x in texts), rows
    assert body_pad.log_hold_place_line("reach ball: now holding the ball")
    rows = [json.loads(line) for line in logp.read_text(encoding="utf-8").splitlines() if line.strip()]
    texts = [r.get("text") or "" for r in rows]
    assert any("now holding the ball" in x for x in texts), rows


def test_place_rest_home_and_use_fact_in_vessel():
    g = (ROOT / "static/js/astra_vessel_glb.mjs").read_text(encoding="utf-8")
    assert "function _setRestHome(" in g
    assert "function _placeFact(" in g
    assert "_placeFact(placedSaid)" in g
    assert "_setRestHome(kind, mesh)" in g
    assert "_setRestHome(id, obj)" in g  # restore after wake uses the rest pose as home



def test_checker_verdict_is_not_published_and_take_done_is_ground():
    """A verdict reword cannot ship; a take-done receipt cannot be unsupported."""
    import json
    sc = _load("receipt_self_check", "receipt_self_check.py")
    verdict = "*go desk and place* → supported (matches logged arrival+placement)."
    assert sc.is_checker_verdict(verdict)
    assert sc.is_checker_verdict("*go ball and pick up* → **unsupported** (no grip).")
    assert not sc.is_checker_verdict("I picked up the ball and put it on the desk.")
    tagged = sc.prompt("draft", "pack", max_tokens=256, summary="I am at the desk.")
    assert "[TokenLim=256]" in tagged
    tagged2 = sc.first_person_reword_prompt("draft", "pack", max_tokens=128, summary="sum")
    assert "[TokenLim=128]" in tagged2
    rows = [
        {"action": "take", "outcome": "done", "target": "ball", "at_gmt": "19:11:45", "said": "now holding the ball"},
        {"action": "place", "outcome": "done", "target": "desk", "said": "placed the ball on the desk", "at_gmt": "19:11:50"},
    ]
    state = sc.body_state(rows, carrying=None, place="at the desk")
    draft = "I picked up the ball and put it on the desk."
    why = sc.contradicts_receipt(
        [{"n": "1", "mark": "unsupported", "why": "no take or hold recorded after arrival"}],
        verdict,
        draft,
        state,
    )
    assert why, why
    assert ("take" in why.lower() or "grip" in why.lower() or "verdict" in why.lower()), why

    def query_then_first_person(prompt, max_tokens=256, **k):
        if "previous rewrite was a checker" in prompt:
            return json.dumps({
                "marks": [{"n": 1, "mark": "supported", "why": "ok"}],
                "rewrite": "I picked up the ball and put it on the desk.",
            })
        return json.dumps({
            "marks": [{"n": 1, "mark": "unsupported", "why": "no grip recorded"}],
            "rewrite": verdict,
        })

    text, info = sc.finalise(draft, rows, query=query_then_first_person, outcomes=rows, live_fetch=lambda: rows)
    assert not sc.is_checker_verdict(text), text
    assert "desk" in text.lower()
    pub = sc.publish_text(text, info, outcomes=rows)
    assert not sc.is_checker_verdict(pub)
    assert "desk" in pub.lower()

    def query_always_verdict(prompt, max_tokens=256, **k):
        return json.dumps({
            "marks": [{"n": 1, "mark": "unsupported", "why": "no grip recorded"}],
            "rewrite": verdict,
        })

    text2, _info2 = sc.finalise(draft, rows, query=query_always_verdict, outcomes=rows, live_fetch=lambda: rows)
    assert not sc.is_checker_verdict(text2), text2
    assert "placed" in text2.lower() or "put" in text2.lower()
    assert "desk" in text2.lower()
    assert "ball" in text2.lower()
    assert text2.lower().startswith("i ") or " i " in " " + text2.lower()


def test_world_colour_is_grounded_and_invented_colour_is_not():
    sc = _load("receipt_self_check", "receipt_self_check.py")
    sc.live_object_colours = lambda: {"ball": "blue"}
    sents = sc.attribute_sentences({"ball": "blue"})
    assert any("blue" in s.lower() and "ball" in s.lower() for s in sents)
    rows = [
        {"action": "take", "outcome": "done", "target": "ball", "at_gmt": "19:11:45"},
        {"action": "place", "outcome": "done", "target": "desk", "said": "placed the ball on the desk", "at_gmt": "19:11:50"},
    ]
    state = sc.body_state(rows, carrying=None, place="at the desk")
    summary = sc.body_state_summary(rows, state=state, carrying=None, place="at the desk")
    # Force the world colour into the summary the judge reads.
    summary = summary + " " + " ".join(sc.attribute_sentences({"ball": "blue"}))
    draft = "I picked up the blue ball and put it on the desk."
    det = sc.deterministic_judge(draft, summary, state)
    colour_why = " ".join(m.get("why") or "" for m in det["marks"]).lower()
    assert "ungrounded colour blue" not in colour_why, det["marks"]
    det2 = sc.deterministic_judge("I picked up the green ball.", summary, state)
    why2 = " ".join(m.get("why") or "" for m in det2["marks"]).lower()
    assert "green" in why2, det2["marks"]
    bcr = _load("body_claim_receipts", "body_claim_receipts.py")
    bcr._world_colour_texts = lambda: ["blue ball", "the ball is blue"]
    assert bcr._attribute_conflicts("I picked up the blue ball.", {"ground": []}, None) == []
    found = bcr._attribute_conflicts("I picked up the green ball.", {"ground": []}, None)
    assert found and found[0].get("said") == "green ball", found
    assert bcr._holding_conflicts("I picked up the ball and put it on the desk.", None) == []
    assert bcr._holding_conflicts("I'm still holding the ball.", None)

def test_rewrite_from_summary_is_connected_first_person():
    """A rewrite is her own connected sentences, not a list of receipt fragments."""
    sc = _load("receipt_self_check", "receipt_self_check.py")
    rows = [
        {"action": "take", "outcome": "done", "target": "ball", "at_gmt": "18:30:00"},
        {"action": "place", "outcome": "done", "target": "desk", "said": "placed the ball on the desk", "at_gmt": "18:32:45"},
    ]
    state = sc.body_state(rows, carrying=None, place="at the desk", pose="standing")
    rw = sc.rewrite_from_summary(state)
    low = rw.lower()
    assert "picked up" in low or "gripped" in low or "placed" in low, rw
    assert "ball" in low and "desk" in low, rw
    assert low.startswith("i "), rw
    # Not a telegraphic list of separate arrival/stance receipts.
    assert "i have arrived at the ball" not in low or " and " in low, rw
    # Pick and place share a sentence when both are done.
    assert "and" in low, rw
    assert rw.count("I am at the desk.") + rw.count("I am standing.") < 2 or "standing at" in low, rw

    refused = [
        {"action": "pad", "outcome": "done", "target": "ball", "said": "arrived at the ball (0.72 m from its centre)", "at_gmt": "19:30:05"},
        {"action": "place", "outcome": "refused", "target": "desk", "said": "nothing is in the hands", "at_gmt": "19:30:19"},
    ]
    st2 = sc.body_state(refused, carrying=None, place="at the desk", pose="standing")
    rw2 = sc.rewrite_from_summary(st2)
    low2 = rw2.lower()
    assert low2.startswith("i "), rw2
    assert "i am standing at the desk" in low2 or ("standing" in low2 and "desk" in low2), rw2
    # Connected, not five separate receipt-shaped sentences.
    assert rw2.count(".") <= 4, rw2
    assert "not holding" in low2 or "hands" in low2, rw2



def test_locative_floor_near_landmark_is_not_a_go_target():
    """'put it on the floor near the bed' (and by/next to/beside) is a floor drop near X."""
    bp = _load("body_pad", "body_pad.py")
    held = "ball"
    for phr, prep in (
        ("put it on the floor near the bed", "near"),
        ("put it on the floor by the bed", "by"),
        ("put it on the floor next to the bed", "next to"),
        ("put it on the floor beside the bed", "beside"),
        ("put it near the bed", "near"),
        ("put the ball near the bed", "near"),
        ("put ball near bed", "near"),
    ):
        g = bp.parse_verb_segment(phr, last_target=held)
        assert g.get("action") in {"drop", "place"}, (phr, g)
        assert "ball near" not in (g.get("target") or ""), (phr, g)
        assert "it near" not in (g.get("target") or ""), (phr, g)
        assert (g.get("landmark") or "") == "bed", (phr, g)
        assert (g.get("surface") or "") == "floor", (phr, g)
        assert (g.get("offset") or "") == prep, (phr, g)
        assert (g.get("target") or "").startswith("floor "), (phr, g)
        assert (g.get("object") or held) == "ball", (phr, g)
        assert g.get("action") == "drop", (phr, g)

    loc = bp.parse_locative_dest("ball near bed", "ball")
    assert loc["surface"] == "floor" and loc["landmark"] == "bed"
    assert loc["target"] == "floor near bed"

    desk = bp.parse_verb_segment("put it on the desk beside the lamp", last_target="ball")
    assert desk.get("action") == "place", desk
    assert desk.get("surface") == "desk", desk
    assert desk.get("landmark") == "lamp", desk
    assert desk.get("target") == "desk beside lamp", desk

    chain = bp.parse_command_chain("put it on the floor near the bed")
    goals = chain.get("goals") or []
    assert goals, chain
    assert goals[0]["target"].startswith("floor ")
    assert goals[0].get("landmark") == "bed"
    assert "ball near" not in goals[0]["target"]


def test_claim_match_rejects_the_201002_invented_place():
    """Reproduce TEXT OUT 20:10:02: a reword that repeats an ungrounded place must not publish."""
    import json
    sc = _load("receipt_self_check", "receipt_self_check.py")
    bcr = _load("body_claim_receipts", "body_claim_receipts.py")
    invented = (
        "I am standing at the desk. I reached for the ball and now hold it in my hand. "
        "I walked to the floor near the bed and placed the ball there."
    )
    rows = [
        {
            "action": "take",
            "outcome": "done",
            "target": "ball",
            "said": "gripped the ball firmly, 0.40 kg",
            "at_gmt": "19:57:31",
        },
        {
            "action": "go",
            "outcome": "failed",
            "target": "ball near bed",
            "said": "go: no thing or place called 'ball near bed' is known here "
                    "(known: outside, door, bedroom, ball, desk, bed); nothing moved",
            "at_gmt": "20:01:25",
        },
    ]
    items = bcr.conflicts(invented, receipts=rows, carrying="ball", live=False)
    kinds = {x.get("kind") for x in items}
    saids = " ".join(str(x.get("said") or "") for x in items)
    assert "ungrounded_location" in kinds, items
    assert "place" in saids or "walk" in saids or "arrival" in saids, items
    assert sc.claim_receipt_block(invented, rows, carrying="ball")

    def query_invented(prompt, max_tokens=256, **k):
        return json.dumps({
            "marks": [
                {"n": 1, "mark": "supported", "why": "standing"},
                {"n": 2, "mark": "supported", "why": "hold"},
                {"n": 3, "mark": "unsupported", "why": "no place receipt"},
            ],
            "rewrite": invented,
        })

    draft = "I walked to the floor near the bed and placed the ball there."
    text, info = sc.finalise(
        draft, rows, query=query_invented, outcomes=rows, live_fetch=lambda: rows,
    )
    low = (text or "").lower()
    assert "placed the ball" not in low, text
    assert "walked to the floor near the bed" not in low, text
    assert "i " in (" " + low)
    # Still holding, no place done.
    assert "ball" in low, text
    pub = sc.publish_text(text, info, outcomes=rows)
    plow = (pub or "").lower()
    assert "placed the ball" not in plow, pub
    assert "walked to the floor near the bed" not in plow, pub
    # publish_text must also refuse the invented wording if a leak marks it rewritten.
    leaked = sc.publish_text(invented, {"rewritten": True}, outcomes=rows)
    llow = (leaked or "").lower()
    assert "placed the ball" not in llow, leaked
    assert "walked to the floor near the bed" not in llow, leaked


def test_world_followup_keeps_pad_and_mentions_place_or_drop():
    """After a world inspect, pad stays offered so a place or drop can still be issued."""
    src = (ROOT / "memory_agent.py").read_text(encoding="utf-8")
    start = src.index("_WORLD_FOLLOW_TOOLS")
    end = src.index("def _run(")
    ns = {}
    exec(src[start:end], ns)  # helpers only; the module imports the live tree
    without_pad = ns["world_followup_tool_names"](pad_on=False)
    assert "pad" not in without_pad
    assert "world" in without_pad
    with_pad = ns["world_followup_tool_names"](pad_on=True)
    assert with_pad[0] == "pad"
    assert "world" in with_pad
    # No outdoor or distance filter: the same names are used wherever she is.
    assert ns["world_followup_tool_names"](pad_on=True) == with_pad
    sys_off = ns["world_followup_system"](pad_on=False)
    assert "pad moves the body" not in sys_off
    sys_on = ns["world_followup_system"](pad_on=True)
    assert "pad moves the body" in sys_on
    assert "place or drop" in sys_on.lower()
    assert "world_followup_tool_names(pad_on=" in src
    assert "world_followup_system(pad_on=" in src
    # Conversation mid-turn also names pad, not only solo turns.
    assert "if __import__('body_pad').primary_on()" in src
    assert "if autonomous and os.environ.get('ASTRA_PLACE_FACTS', '0') == '1' and __import__('body_pad').primary_on()" not in src



def test_put_down_and_drop_resolve_to_held_slot_not_controller():
    """put_down / drop name the held thing, never the controller."""
    import body_pad as bp
    for text in ("put_down", "putdown", "put down", "drop"):
        chain = bp.parse_command_chain(text)
        goals = chain.get("goals") or []
        assert goals, text
        assert goals[0]["action"] == "drop", (text, goals[0])
        assert "PUTDOWN" not in str(goals)
    v = bp.parse_verb_segment("put_down", last_target="ball", last_dest=None)
    assert v["action"] == "drop"
    assert bp.drop_held_id("controller", "ball") == "ball"
    assert bp.drop_held_id("the controller", "ball") == "ball"
    assert bp.drop_held_id("right arm", "ball") == "ball"
    assert bp.drop_held_id("it", "ball") == "ball"
    assert bp.drop_held_id("", "ball") == "ball"
    assert bp.drop_held_id("pad", "ball") == "ball"
    # A named dest still drops, it does not become a go-target of the controller.
    g = bp.parse_command_chain("put the controller down")
    assert g["goals"] and g["goals"][0]["action"] == "drop"


def test_lie_and_bed_do_not_silently_clear_the_held_slot():
    """Sit, lie, sleep and use must not empty the hand as a side-effect."""
    src = (ROOT / "astra_vessel_glb.mjs").read_text(encoding="utf-8")
    assert "if (!u.book) _setCarried(null);" not in src
    # The pose block still exists, but it keeps the hold.
    assert "Keep whatever she is holding" in src
    assert "_dropThing(id, 0, { source: \"body_automatic\" })" in src



def test_hand_place_drop_are_not_hardcoded_to_the_ball():
    """Take, place, drop and rest-home work from the held-slot ID, for any movable."""
    import body_pad as bp
    for thing in ("diary", "palette", "cup", "book", "vase", "crystal0"):
        v = bp.parse_verb_segment("put_down", last_target=thing, last_dest=None)
        assert v["action"] == "drop", (thing, v)
        assert bp.drop_held_id("controller", thing) == thing
        assert bp.drop_held_id("it", thing) == thing
        chain = bp.parse_command_chain("pick up the %s and put it on the desk" % thing)
        goals = chain.get("goals") or []
        assert len(goals) >= 2, (thing, goals)
        assert goals[0]["action"] == "pick" and goals[0]["target"] == thing, (thing, goals[0])
        assert goals[1]["action"] in {"place", "drop"}
        assert goals[1].get("object") == thing or goals[1].get("target")
    vessel = (ROOT / "astra_vessel_glb.mjs").read_text(encoding="utf-8")
    assert "function _movableOf(" in vessel
    assert "function _clearMovableVel(" in vessel
    assert "Works for every movable, not only the ball." in vessel
    assert "if (kind === \"ball\" && worldBall && worldBall.vel)" not in vessel
    assert "id === \"ball\" || (typeof id === \"string\" && id.indexOf(\"crystal\") === 0)" not in vessel
    # Auto-take is no longer only the ball or a crystal.
    assert "A portable world thing, not only the ball or a crystal." in vessel
    queue = (ROOT / "static/js/astra_vessel_queue.mjs").read_text(encoding="utf-8")
    assert 'item.name || "ball"' not in queue
    assert "item.name) api.reachObject(item.name" in queue


if __name__ == "__main__":
    test_hold_intent_from_labelled_pickup_and_held_out_phrasings()
    test_world_enum_offers_take_and_desc_names_it()
    test_receipt_decision_fires_on_reattempt_and_ungrounded_place()
    test_world_state_command_allows_take()
    test_held_slot_id_and_speech_name()
    test_claim_match_uses_held_slot_not_dest_name()
    test_already_holding_blocks_seek_of_held_id_not_dest()
    test_relook_is_not_a_failed_take_when_holding()
    test_place_dest_identity_remaps_held_to_locative()
    test_claim_match_blocks_stage_direction_place_when_still_holding()
    test_preserve_intent_name_keeps_dest_after_delivery_id()
    test_log_events_logs_post_boot_hold_after_stale_seq_fold()
    test_keep_pad_events_and_hand_slot_recall()
    test_place_and_drop_done_in_self_check_summary()
    test_log_hold_place_line_writes_missing_place_text()
    test_place_rest_home_and_use_fact_in_vessel()
    test_checker_verdict_is_not_published_and_take_done_is_ground()
    test_world_colour_is_grounded_and_invented_colour_is_not()
    test_rewrite_from_summary_is_connected_first_person()
    test_locative_floor_near_landmark_is_not_a_go_target()
    test_claim_match_rejects_the_201002_invented_place()
    test_world_followup_keeps_pad_and_mentions_place_or_drop()
    test_put_down_and_drop_resolve_to_held_slot_not_controller()
    test_lie_and_bed_do_not_silently_clear_the_held_slot()
    test_hand_place_drop_are_not_hardcoded_to_the_ball()
    print("ok")


def test_lease_survives_one_late_beat_and_yields_to_a_sibling_pane():
    """Historical name: rail is a viewer now and cannot hold or steal the lease.
    A late second body-role iframe may still take over after LEASE_YIELD_S."""
    import sys
    import types

    intero = types.ModuleType("interoception")
    intero.snapshot_is_valid = lambda packet: True
    sys.modules["interoception"] = intero
    ev = types.ModuleType("evidence_contract")
    ev.body_packet_envelope = lambda *a, **k: {}
    ev.branch_id = lambda: "canonical"   # research.require_canonical reads it (T098); the stub predates that
    sys.modules["evidence_contract"] = ev

    bt = _load("body_telemetry", "body_telemetry.py")
    bt._lease = (None, 0)
    bt._epoch = 0
    bt._epoch_owner = None

    def packet(pid, role="body"):
        return {"publisher": {"id": pid, "role": role, "vessel_build_gen": 79},
                "vessel_build_gen": 79, "bodySchema": {"measurementVersion": 6}}

    t0 = 1000.0
    _state, adm = bt.record(packet("body-a"), lambda p: {"ok": True}, now=t0)
    assert adm["accepted"] is True
    assert bt.owner(now=t0 + 25.0) == "body-a"
    assert bt.owner(now=t0 + 39.9) == "body-a"
    assert bt.owner(now=t0 + 40.1) is None

    _sr, admr = bt.record(packet("rail", role="viewer"), lambda p: {"ok": True}, now=t0 + 2.0)
    assert admr["accepted"] is False
    assert admr["reason"] == "viewer_cannot_own_the_body"
    assert bt.owner(now=t0 + 2.0) == "body-a"

    _s2, adm2 = bt.record(packet("body-b"), lambda p: {"ok": True}, now=t0 + 2.0)
    assert adm2["accepted"] is False
    assert adm2["reason"] == "another_body_driver_is_reporting"

    _s3, adm3 = bt.record(packet("body-b"), lambda p: {"ok": True}, now=t0 + 8.1)
    assert adm3["accepted"] is True
    assert bt.owner(now=t0 + 8.1) == "body-b"
    assert bt.LEASE_SECONDS == 40
    assert bt.LEASE_YIELD_S == 8


def test_room_view_fresh_matches_the_surviving_lease():
    text = (ROOT / "world_state.py").read_text(encoding="utf-8")
    assert "return 40.0 if os.environ.get('ASTRA_ROOM_VIEW_FRESH_10S'" in text
    assert "matching body_telemetry.LEASE_SECONDS" in text


def test_repair_hand_hold_drops_floating_pose_and_keeps_a_near_hold():
    ws = _load("world_state_hold28", "world_state.py")
    floating = {
        "heldId": "ball",
        "felt": {"weightKg": 0.4},
        "poses": {"ball": [17.14, 4.83, -13.92], "palette": [0.85, 1.08, 0.75]},
    }
    fixed, repair = ws.repair_hand_hold(floating, body={"x": 1.95, "z": -8.93})
    assert repair and repair["action"] == "drop"
    assert fixed.get("heldId") in (None, "")
    # The hold is released; the ball keeps its own measured pose (never her feet).
    assert fixed["poses"]["ball"] == [17.14, 4.83, -13.92]
    assert "dropped the ball" in repair["said"]
    # Palette stays put.
    assert fixed["poses"]["palette"] == [0.85, 1.08, 0.75]

    near = {
        "heldId": "ball",
        "poses": {"ball": [2.0, 1.1, -8.8], "palette": [0.85, 1.08, 0.75]},
    }
    kept, repair2 = ws.repair_hand_hold(near, body={"x": 1.95, "z": -8.93})
    assert repair2 is None
    assert kept.get("heldId") == "ball"
    assert kept["poses"]["ball"] == [2.0, 1.1, -8.8]


def test_restart_with_hold_offmap_pose_is_released():
    """Wake path: a saved mid-air hold is not republished as still held."""
    ws = _load("world_state_hold28b", "world_state.py")
    rec = {"heldId": "ball", "poses": {"ball": [-0.777, 8.108, 15.813], "palette": [0.85, 1.08, 0.75]}}
    fixed, repair = ws.repair_hand_hold(rec, body=[0.0, 0.0])
    assert repair["action"] == "drop"
    assert fixed.get("heldId") in (None, "")
    assert fixed["poses"]["ball"] == [-0.777, 8.108, 15.813]


def test_claim_match_blocks_set_it_down_without_place_receipt():
    bcr = _load("body_claim_receipts28", "body_claim_receipts.py")
    sc = _load("receipt_self_check28", "receipt_self_check.py")
    text = "I lifted the blue ball I was holding and set it down beside me on the lawn."
    found = bcr.conflicts(text, receipts=[], carrying=None, live=False)
    kinds = {x.get("kind") for x in found}
    assert "ungrounded_location" in kinds, found
    reason = sc.claim_receipt_block(text, receipts=[], state={"carrying": None})
    assert reason, "claim-match must refuse a put-down with no place or drop receipt"
    shipped = sc.gated_candidate(text, receipts=[], state={"carrying": None})
    assert "set it down" not in shipped.lower()
    assert "on the lawn" not in shipped.lower()
    # A done drop receipt lets a drop claim through.
    rows = [{"at_gmt": "2026-11-27T00:23:00Z", "action": "drop", "outcome": "done",
             "target": "ball", "said": "dropped the ball", "text": "dropped the ball"}]
    ok = bcr.conflicts("I dropped the ball.", receipts=rows, carrying=None, live=False)
    assert not any(x.get("kind") == "ungrounded_location" for x in ok), ok

