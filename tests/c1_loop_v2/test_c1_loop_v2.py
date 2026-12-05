"""C1-loop v2: the three v1 gaps, tested on copies of her real data.

Fixtures (copied 16 Oct 2026 ~15:24 BST, read-only copies, meta stripped):
  recent_outcomes_1523.json  goal_stack.json recent_outcomes (the dicts dream.py
                             passes to classify_outcome_with_context)
  ledger_1524.json           continuity ledger events (200) + active obligation
  claims_1523.json           C1, C2, C13 from paper/claims.json (C1 record ts
                             15:02:48 BST; claims.json had last been written at
                             14:23:39, so C1 was unchanged through 14:24-14:52)
"""
import copy
import json
import os
import time

import pytest

from conftest import LOGGED, fixture, load_staged_arbiter

STATUS_RESULT = None


def _on(monkeypatch, v2=True, park=None):
    monkeypatch.setenv("ASTRA_OBLIGATION_UNSTICK", "1")
    if v2:
        monkeypatch.setenv("ASTRA_OBLIGATION_UNSTICK_V2", "1")
    if park is not None:
        monkeypatch.setenv("ASTRA_OBLIGATION_PARK_AFTER", str(park))


def _status_text():
    ro = fixture("recent_outcomes_1523.json")
    return ro[-1]["summary"]


def _claims():
    return fixture("claims_1523.json")


def _c1(claims):
    return next(c for c in claims if c["id"] == "C1")


def _shown_c1(claims):
    c1 = _c1(claims)
    return {"mode": "gather_evidence", "claim_id": "C1", "claim": c1["text"],
            "required_next_move": "RESEARCH: box-counting dimension under noise"}


def _seed_ledger(ws, events, active):
    d = os.path.join(ws, "continuity")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "ledger.json"), "w", encoding="utf-8") as fh:
        json.dump({"version": 1, "events": events, "active_obligation": active,
                   "updated_ts": time.time(), "next_step": None}, fh)


def _stuck(ws):
    p = os.path.join(ws, "continuity", "claim_stuck.json")
    if not os.path.exists(p):
        return {"target": None, "parked": {}}
    with open(p, encoding="utf-8") as fh:
        return json.load(fh)


# ------------------------------------------------------------ 1. the label
def test_real_priors_are_dicts():
    ro = fixture("recent_outcomes_1523.json")
    assert ro and all(isinstance(o, dict) for o in ro)
    assert ro[-1]["label"] == "CONTINUITY_REPORTED"


def test_status_result_classifies_as_reported(ws):
    from outcome import classify_outcome
    assert classify_outcome("CONTINUITY: status", _status_text()).label == "CONTINUITY_REPORTED"


def test_v2_rechecked_with_real_dict_priors(ws, monkeypatch):
    _on(monkeypatch)
    from outcome import classify_outcome_with_context
    o = classify_outcome_with_context("CONTINUITY: status", _status_text(),
                                      fixture("recent_outcomes_1523.json"))
    assert o.label == "CONTINUITY_RECHECKED" and o.success is False
    assert o.step_advanced is False


def test_v1_only_keeps_current_live_behaviour(ws, monkeypatch):
    _on(monkeypatch, v2=False)      # exactly what is live now
    from outcome import classify_outcome_with_context
    o = classify_outcome_with_context("CONTINUITY: status", _status_text(),
                                      fixture("recent_outcomes_1523.json"))
    assert o.label == "CONTINUITY_REPORTED" and o.success is True


def test_all_off_is_old_behaviour(ws, monkeypatch):
    monkeypatch.setenv("ASTRA_OBLIGATION_UNSTICK_V2", "1")   # v2 alone does nothing
    from outcome import classify_outcome_with_context, unstick_v2_on
    assert unstick_v2_on() is False
    o = classify_outcome_with_context("CONTINUITY: status", _status_text(),
                                      fixture("recent_outcomes_1523.json"))
    assert o.label == "CONTINUITY_REPORTED" and o.success is True


def test_v2_object_priors_still_work(ws, monkeypatch):
    _on(monkeypatch)
    from outcome import classify_outcome, classify_outcome_with_context
    prev = classify_outcome("CONTINUITY: status", _status_text())
    o = classify_outcome_with_context("CONTINUITY: status", _status_text(), [prev])
    assert o.label == "CONTINUITY_RECHECKED"


def test_v2_ledger_shaped_dicts(ws, monkeypatch):
    _on(monkeypatch)
    from outcome import classify_outcome_with_context, prior_label
    ev = [e for e in fixture("ledger_1524.json")["events"] if e["verb"] == "CONTINUITY"][-1]
    assert "label" not in ev and prior_label(ev) == "CONTINUITY_REPORTED"
    o = classify_outcome_with_context("CONTINUITY: status", _status_text(), [ev])
    assert o.label == "CONTINUITY_RECHECKED"


def test_v2_first_check_after_other_work_is_reported(ws, monkeypatch):
    _on(monkeypatch)
    from outcome import classify_outcome_with_context
    read = [e for e in fixture("ledger_1524.json")["events"] if e["outcome"] == "FILE_READ"][-1]
    o = classify_outcome_with_context("CONTINUITY: status", _status_text(), [read])
    assert o.label == "CONTINUITY_REPORTED" and o.success is True


# ----------------------------------------- 2. count the claim she is shown
def test_v1_counts_ledger_pick_never_c1(ws, monkeypatch):
    """The live gap: ledger obligation is self_improve, so nothing counts."""
    _on(monkeypatch, v2=False)
    import continuity as ct
    lf = fixture("ledger_1524.json")
    assert lf["active_obligation"]["mode"] == "self_improve"
    claims = _claims()
    ct.note_shown_obligation(ws, "gather_evidence", _shown_c1(claims))
    for _ in range(3):
        ct.note_obligation_cycle(ws, lf["active_obligation"], claims)
    assert _stuck(ws)["target"] is None


def test_v2_record_cycle_counts_shown_c1(ws, monkeypatch):
    _on(monkeypatch)
    import continuity as ct
    lf = fixture("ledger_1524.json")
    claims = _claims()
    _seed_ledger(ws, lf["events"], lf["active_obligation"])
    ct.note_shown_obligation(ws, "gather_evidence", _shown_c1(claims))
    led = ct.ContinuityLedger(ws)
    led.record_cycle(command="CONTINUITY: status", outcome=None,
                     project={"title": "t", "step": 1}, history=[], claims=claims)
    t = _stuck(ws)["target"]
    assert t["claim_id"] == "C1" and t["cycles"] == 1
    assert any("[UNSTICK] C1 held the obligation" in m for m in LOGGED)


def test_v2_free_breath_does_not_reset(ws, monkeypatch):
    _on(monkeypatch)
    import continuity as ct
    claims = _claims()
    lf = fixture("ledger_1524.json")
    _seed_ledger(ws, lf["events"], lf["active_obligation"])
    led = ct.ContinuityLedger(ws)
    kw = dict(command="CONTINUITY: status", outcome=None,
              project={"title": "t", "step": 1}, history=[], claims=claims)
    ct.note_shown_obligation(ws, "gather_evidence", _shown_c1(claims))
    led.record_cycle(**kw)
    led.record_cycle(**kw)
    ct.note_shown_obligation(ws, "free", None)      # streak-cap breath
    led.record_cycle(**kw)
    assert _stuck(ws)["target"]["cycles"] == 2
    ct.note_shown_obligation(ws, "gather_evidence", _shown_c1(claims))
    led.record_cycle(**kw)
    assert _stuck(ws)["target"]["cycles"] == 3


def test_v2_no_arbiter_falls_back_to_ledger(ws, monkeypatch):
    _on(monkeypatch)
    import continuity as ct
    claims = _claims()
    known, ob = ct.shown_obligation(ws)
    assert known is False and ob is None


def test_v2_stale_shown_is_ignored(ws, monkeypatch):
    _on(monkeypatch)
    import continuity as ct
    ct.note_shown_obligation(ws, "gather_evidence", _shown_c1(_claims()))
    ct._SHOWN[ct._ws_key(ws)]["ts"] -= ct.SHOWN_MAX_AGE_S + 5
    assert ct.shown_obligation(ws) == (False, None)


def test_force_synthesis_counts_as_evidence(ws, monkeypatch):
    _on(monkeypatch)
    import continuity as ct
    ct.note_shown_obligation(ws, "force_synthesis", _shown_c1(_claims()))
    known, ob = ct.shown_obligation(ws)
    assert known and ob["mode"] == "gather_evidence" and ob["claim_id"] == "C1"


def test_non_claim_modes_are_no_claim(ws, monkeypatch):
    _on(monkeypatch)
    import continuity as ct
    ct.note_shown_obligation(ws, "repair", {"filename": "x.py"})
    assert ct.shown_obligation(ws) == (True, None)


def test_arbiter_decide_records_when_v2_on(ws, monkeypatch):
    _on(monkeypatch)
    import continuity as ct
    arb = load_staged_arbiter()
    a = arb.Arbiter(ws)
    d = a.decide({"title": "t", "history": []}, _claims())
    known, ob = ct.shown_obligation(ws)
    assert known
    if d.mode in ("gather_evidence", "verify_claim", "force_synthesis"):
        assert ob and ob["claim_id"] == (d.obligation or {}).get("claim_id")
    else:
        assert ob is None


def test_arbiter_decide_records_nothing_when_v2_off(ws, monkeypatch):
    _on(monkeypatch, v2=False)
    import continuity as ct
    arb = load_staged_arbiter()
    arb.Arbiter(ws).decide({"title": "t", "history": []}, _claims())
    assert ct._SHOWN == {}


def test_arbiter_same_directive_with_and_without_v2(ws, monkeypatch):
    arb = load_staged_arbiter()
    _on(monkeypatch, v2=False)
    d1 = arb.Arbiter(ws).decide({"title": "t", "history": []}, _claims())
    _on(monkeypatch)
    d2 = arb.Arbiter(ws).decide({"title": "t", "history": []}, _claims())
    assert (d1.mode, d1.required, d1.allowed_verbs, d1.prompt_block) == \
           (d2.mode, d2.required, d2.allowed_verbs, d2.prompt_block)


def test_v2_parks_c1_and_change_unparks(ws, monkeypatch):
    _on(monkeypatch, park=3)
    import continuity as ct
    claims = _claims()
    _seed_ledger(ws, [], None)
    led = ct.ContinuityLedger(ws)
    ct.note_shown_obligation(ws, "gather_evidence", _shown_c1(claims))
    for _ in range(3):
        led.record_cycle(command="CONTINUITY: status", outcome=None,
                         project={"title": "t", "step": 1}, history=[], claims=claims)
    assert "C1" in _stuck(ws)["parked"]
    assert ct.parked_claim_ids(ws, claims) == frozenset({"C1"})
    assert any("C1 parked as STUCK" in m for m in LOGGED)
    moved = copy.deepcopy(claims)
    _c1(moved)["text"] += " (box-counting, 0.01 noise)"
    assert ct.parked_claim_ids(ws, moved) == frozenset()


# ------------------------------------------------ 3. nudge reaches her
def test_v2_nudge_logs_and_names_c1(ws, monkeypatch):
    _on(monkeypatch)
    import continuity as ct
    claims = _claims()
    ev = fixture("ledger_1524.json")["events"]
    n = ct.status_nudge(ev, _shown_c1(claims), claims)
    assert "STATUS UNCHANGED" in n and "@C1" in n
    assert any(m.startswith("[UNSTICK] status nudge shown: check") for m in LOGGED)


def test_v1_nudge_has_no_log_line(ws, monkeypatch):
    _on(monkeypatch, v2=False)
    import continuity as ct
    claims = _claims()
    n = ct.status_nudge(fixture("ledger_1524.json")["events"], _shown_c1(claims), claims)
    assert "STATUS UNCHANGED" in n
    assert not any("status nudge shown" in m for m in LOGGED)


def test_v1_nudge_with_ledger_pick_suggests_si(ws, monkeypatch):
    """What she was actually told under v1: the ledger's self_improve move."""
    _on(monkeypatch, v2=False)
    import continuity as ct
    lf = fixture("ledger_1524.json")
    n = ct.status_nudge(lf["events"], lf["active_obligation"], _claims())
    assert "GENERATE_SI_CANDIDATES" in n and "C1" not in n


def test_dream_exec_branch_uses_shown_obligation():
    """The CONTINUITY branch is deep inside _execute_architect_command; check
    the staged source picks the shown obligation only under v2."""
    from conftest import STAGED
    src = open(os.path.join(STAGED, "dream_exec.py"), encoding="utf-8").read()
    i = src.index('elif verb == "CONTINUITY":')
    j = src.index('elif verb == "RESEARCH":', i)
    br = src[i:j]
    assert "_ct.unstick_v2_on()" in br and "_ct.shown_obligation(workspace)" in br
    assert "_ct.status_nudge(events, ledger.active_obligation(), claims)" in br
    assert "_ct.status_nudge(events, _nob, claims)" in br
    compile(src, "dream_exec.py", "exec")


# ------------------------------------- 4. replay of 14:24-14:52 (real data)
def _replay(ws, monkeypatch, park, until_ts):
    _on(monkeypatch, park=park)
    import continuity as ct
    from outcome import classify_outcome_with_context
    lf = fixture("ledger_1524.json")
    claims = _claims()
    start = 1792157000.0          # 14:23:20 BST: count from the first cycle after the paper last changed (14:23:39)
    events = lf["events"]
    before = [e for e in events if e["ts"] < start]
    real = [e for e in events if start <= e["ts"] <= until_ts]
    _seed_ledger(ws, before, lf["active_obligation"])
    led = ct.ContinuityLedger(ws)
    priors = [{"label": e["outcome"], "command": e["command"], "ts": e["ts"]}
              for e in before[-6:]]
    rows = []
    for e in real:
        ct.note_shown_obligation(ws, "gather_evidence", _shown_c1(claims))
        LOGGED.clear()
        nudge = ""
        if e["verb"] == "CONTINUITY":
            nudge = ct.status_nudge(led.load()["events"], ct.shown_obligation(ws)[1], claims)
            result = _status_text() + nudge
        else:
            result = "FAILED: replayed non-status step"
        o = classify_outcome_with_context(e["command"], result, priors)
        if e["verb"] != "CONTINUITY":
            o = type(o)(label=e["outcome"], success=e["success"],
                        command_verb=e["verb"], summary="replayed",
                        step_advanced=False, flags=getattr(o, "flags", None) or [])
        led.record_cycle(command=e["command"], outcome=o,
                         project={"title": e["project"], "step": 1},
                         history=[], claims=claims)
        priors.append({"label": o.label, "command": e["command"], "ts": e["ts"]})
        rows.append((time.strftime("%H:%M:%S", time.localtime(e["ts"])), e["verb"],
                     o.label, bool(nudge), list(LOGGED), _stuck(ws)))
    return rows


def test_replay_1424_1447_label_nudge_park(ws, monkeypatch):
    """The 9 real status checks 14:24:15-14:47:16. With parking at 9 it parks
    on the 14:47 check; label and nudge fire from the 2nd/3rd check."""
    rows = _replay(ws, monkeypatch, park=9, until_ts=1792158437.0)   # 14:47:17
    assert [r[1] for r in rows] == ["CONTINUITY"] * 9
    assert rows[0][2] == "CONTINUITY_REPORTED"            # after ASK_JASPER
    assert all(r[2] == "CONTINUITY_RECHECKED" for r in rows[1:])
    assert [r[3] for r in rows] == [False, False] + [True] * 7
    assert all(any("status nudge shown" in m for m in r[4]) for r in rows[2:])
    assert [r[5]["target"]["cycles"] for r in rows[:8]] == list(range(1, 9))
    assert "C1" in rows[8][5]["parked"] and rows[8][5]["target"] is None
    assert any("C1 parked as STUCK" in m for m in rows[8][4])


def test_replay_default_twelve_parks_at_1455(ws, monkeypatch):
    """Same real sequence with the live default (12): parks on the 12th cycle
    since the paper last changed (14:23:39), the 14:55 sierpinski_noise_500
    experiment."""
    rows = _replay(ws, monkeypatch, park=None, until_ts=1792160000.0)  # to ~15:13
    parked_at = next(r[0] for r in rows if "C1" in r[5]["parked"])
    assert parked_at == "14:55:01"
    assert sum(1 for r in rows if r[2] == "CONTINUITY_RECHECKED") >= 10


def test_replay_v1_live_behaviour_never_fires(ws, monkeypatch):
    """Control: today's live code path (v2 off) on the same streak."""
    import continuity as ct
    from outcome import classify_outcome_with_context
    monkeypatch.setenv("ASTRA_OBLIGATION_UNSTICK", "1")
    lf = fixture("ledger_1524.json")
    claims = _claims()
    priors = fixture("recent_outcomes_1523.json")
    o = classify_outcome_with_context("CONTINUITY: status", _status_text(), priors)
    assert o.label == "CONTINUITY_REPORTED"
    for _ in range(12):
        ct.note_obligation_cycle(ws, lf["active_obligation"], claims)
    assert _stuck(ws)["parked"] == {}
