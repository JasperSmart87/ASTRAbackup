"""C1 loop fix (ASTRA_OBLIGATION_UNSTICK). Temp workspaces only."""
import copy
import difflib
import json
import os

import pytest

from conftest import LOGGED, ORIG, STAGED, load_original, load_staged_arbiter

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "c1_claims_1610.json")
HAS_ORIG = os.path.isdir(ORIG)
needs_orig = pytest.mark.skipif(not HAS_ORIG, reason="originals\\ only exist in the backup folder")
KOCH_STDOUT = ("Koch curve: dim=1.2767, drift=0.0167 | "
               "Sierpinski carpet: dim=1.5703, drift=0.0197")


def claims():
    with open(FIX, encoding="utf-8") as fh:
        return copy.deepcopy(json.load(fh)["claims"])


def on(monkeypatch, park="3"):
    monkeypatch.setenv("ASTRA_OBLIGATION_UNSTICK", "1")
    monkeypatch.setenv("ASTRA_OBLIGATION_PARK_AFTER", park)


def status_text():
    return "SUCCESS: CONTINUITY STATUS\nACTIVE OBLIGATION: EVIDENCE - an open claim needs grounding."


# ── outcome: status re-checks are not progress ───────────────────────────────
def test_outcome_off_identical_to_original(ws):
    import outcome
    prior = [outcome.classify_outcome("CONTINUITY: status", status_text())]
    new = outcome.classify_outcome_with_context("CONTINUITY: status", status_text(), prior)
    assert new.label == "CONTINUITY_REPORTED" and new.success is True
    if HAS_ORIG:
        o = load_original("outcome.py")
        po = [o.classify_outcome("CONTINUITY: status", status_text())]
        old = o.classify_outcome_with_context("CONTINUITY: status", status_text(), po)
        assert (old.label, old.success, old.summary, old.step_advanced) == \
               (new.label, new.success, new.summary, new.step_advanced)


def test_outcome_explicit_zero_is_off(ws, monkeypatch):
    import outcome
    monkeypatch.setenv("ASTRA_OBLIGATION_UNSTICK", "0")
    prior = [outcome.classify_outcome("CONTINUITY: status", status_text())]
    assert outcome.classify_outcome_with_context(
        "CONTINUITY: status", status_text(), prior).label == "CONTINUITY_REPORTED"


def test_outcome_on_first_check_ok_recheck_not_success(ws, monkeypatch):
    import outcome
    on(monkeypatch)
    first = outcome.classify_outcome_with_context("CONTINUITY: status", status_text(), [])
    assert first.label == "CONTINUITY_REPORTED" and first.success
    exp = outcome.classify_outcome("EXPERIMENT: x", "SUCCESS: ran")
    again_after_work = outcome.classify_outcome_with_context(
        "CONTINUITY: status", status_text(), [first, exp])
    assert again_after_work.label == "CONTINUITY_REPORTED" and again_after_work.success
    second = outcome.classify_outcome_with_context("CONTINUITY: status", status_text(), [first])
    assert second.label == "CONTINUITY_RECHECKED" and second.success is False
    assert "not progress" in second.summary
    third = outcome.classify_outcome_with_context("CONTINUITY: status", status_text(), [first, second])
    assert third.label == "CONTINUITY_RECHECKED"
    # the crisp outcome the critic reads is now not-success
    assert "(not-success; step unchanged)" in outcome.format_outcome_for_prompt(second)


# ── status nudge ─────────────────────────────────────────────────────────────
def test_nudge_off_is_empty(ws):
    import continuity as ct
    ev = [{"verb": "CONTINUITY"}] * 9
    assert ct.status_nudge(ev, {"mode": "gather_evidence", "claim_id": "C1"}, claims()) == ""


def test_nudge_after_n_checks_names_concrete_move(ws, monkeypatch):
    import continuity as ct
    on(monkeypatch)
    ob = {"mode": "gather_evidence", "claim_id": "C1",
          "required_next_move": "RESEARCH: additional evidence for The fractal dimensions..."}
    assert ct.status_nudge([{"verb": "EXPERIMENT"}, {"verb": "CONTINUITY"}], ob, claims()) == ""
    msg = ct.status_nudge([{"verb": "EXPERIMENT"}, {"verb": "CONTINUITY"}, {"verb": "CONTINUITY"}],
                          ob, claims())
    assert "status check 3 in a row" in msg
    assert "RESEARCH is not open" in msg           # research gated + closed (stub)
    assert "koch_dim=" in msg and "EXPERIMENT: <name>@C1" in msg and "ASK_JASPER" in msg
    assert "CONTINUITY" not in msg.split("Concrete next step:")[1]


def test_nudge_keeps_research_when_open(ws, monkeypatch):
    import sys
    import continuity as ct
    on(monkeypatch)
    sys.modules["research_request"].is_open = lambda: True
    ob = {"mode": "gather_evidence", "claim_id": "C1", "required_next_move": "RESEARCH: x"}
    msg = ct.status_nudge([{"verb": "CONTINUITY"}] * 2, ob, claims())
    assert "Concrete next step: RESEARCH: x" in msg


def test_nudge_threshold_env(ws, monkeypatch):
    import continuity as ct
    on(monkeypatch)
    monkeypatch.setenv("ASTRA_STATUS_NUDGE_AFTER", "4")
    ob = {"mode": "repair", "required_next_move": "PATCH: a | b | c"}
    assert ct.status_nudge([{"verb": "CONTINUITY"}] * 3, ob, []) == ""
    assert "PATCH: a | b | c" in ct.status_nudge([{"verb": "CONTINUITY"}] * 4, ob, [])


# ── obligation: switch-off equivalence ───────────────────────────────────────
@needs_orig
def test_resolve_off_identical_and_writes_nothing(ws):
    import continuity as ct
    o = load_original("continuity.py")
    cl = claims()
    new = ct.resolve_obligation([], claims=cl, project_title="p", workspace=ws, mutate=False)
    old = o.resolve_obligation([], claims=cl, project_title="p", workspace=ws, mutate=False)
    assert new == old
    assert new["mode"] == "gather_evidence" and new["claim_id"] == "C1"
    assert not os.path.exists(os.path.join(ws, "continuity", "claim_stuck.json"))


@needs_orig
def test_record_cycle_off_identical_no_stuck_file(ws):
    import continuity as ct
    o = load_original("continuity.py")
    cl = claims()
    ws2 = ws + "_o"
    os.makedirs(ws2)
    for _ in range(6):
        a = ct.ContinuityLedger(ws).record_cycle(command="CONTINUITY: status", outcome=None,
                                                 project={"title": "p"}, history=[], claims=cl)
        b = o.ContinuityLedger(ws2).record_cycle(command="CONTINUITY: status", outcome=None,
                                                 project={"title": "p"}, history=[], claims=cl)
        assert a == b and a["claim_id"] == "C1"
    assert not os.path.exists(os.path.join(ws, "continuity", "claim_stuck.json"))


# ── parking: an honest end, not a fake completion ────────────────────────────
def _cycle(ct, ws, cl, n=1):
    ob = None
    for _ in range(n):
        ob = ct.ContinuityLedger(ws).record_cycle(command="CONTINUITY: status", outcome=None,
                                                  project={"title": "p"}, history=[], claims=cl)
    return ob


def test_park_after_k_unchanged_cycles_then_next_claim(ws, monkeypatch):
    import continuity as ct
    on(monkeypatch, park="3")
    cl = claims()
    assert _cycle(ct, ws, cl, 2)["claim_id"] == "C1"
    ob = ct.resolve_obligation([], claims=cl, workspace=ws, mutate=False)
    assert ob["claim_id"] == "C1" and ob["stuck_cycles"] == 2 and ob["park_after"] == 3
    _cycle(ct, ws, cl, 1)                                  # 3rd unchanged cycle parks C1
    assert ct.parked_claim_ids(ws, cl) == frozenset({"C1"})
    assert any("[UNSTICK] C1 parked as STUCK (not done)" in m for m in LOGGED)
    ob = ct.resolve_obligation([], claims=cl, workspace=ws, mutate=False)
    assert ob["claim_id"] == "C2"                          # C1 no longer holds me
    st = json.load(open(os.path.join(ws, "continuity", "claim_stuck.json"), encoding="utf-8"))
    assert "C1" in st["parked"] and st["parked"]["C1"]["cycles"] == 3
    # the claim itself is untouched: still uncertain, not marked done
    assert [c for c in cl if c["id"] == "C1"][0]["status"] == "uncertain"


def test_parked_claim_unparks_when_it_changes(ws, monkeypatch):
    import continuity as ct
    on(monkeypatch, park="2")
    cl = claims()
    _cycle(ct, ws, cl, 2)
    assert "C1" in ct.parked_claim_ids(ws, cl)
    c1 = [c for c in cl if c["id"] == "C1"][0]
    c1["text"] = ("Box-counting gives different dimensions for the Koch curve (~1.26) "
                  "and the Sierpinski carpet (~1.89), as theory predicts for two different fractals.")
    assert ct.parked_claim_ids(ws, cl) == frozenset()
    assert ct.resolve_obligation([], claims=cl, workspace=ws, mutate=False)["claim_id"] == "C1"
    _cycle(ct, ws, cl, 1)                                  # stale park entry is pruned
    st = json.load(open(os.path.join(ws, "continuity", "claim_stuck.json"), encoding="utf-8"))
    assert "C1" not in st["parked"] and st["target"]["cycles"] == 1


def test_count_resets_when_target_changes(ws, monkeypatch):
    import continuity as ct
    on(monkeypatch, park="5")
    cl = claims()
    _cycle(ct, ws, cl, 3)
    cl[0]["evidence"].append({"kind": "literature", "ref": "new", "result": "r", "weight": 0.5})
    _cycle(ct, ws, cl, 1)
    st = json.load(open(os.path.join(ws, "continuity", "claim_stuck.json"), encoding="utf-8"))
    assert st["target"]["claim_id"] == "C1" and st["target"]["cycles"] == 1


def test_all_parked_means_no_claim_obligation(ws, monkeypatch):
    import continuity as ct
    on(monkeypatch, park="2")
    cl = claims()
    for _ in range(3):
        _cycle(ct, ws, cl, 2)
    assert ct.parked_claim_ids(ws, cl) == frozenset({"C1", "C2", "C13"})
    assert ct.resolve_obligation([], claims=cl, workspace=ws, mutate=False) is None


def test_unreadable_stuck_file_warns_and_parks_nothing(ws, monkeypatch):
    import continuity as ct
    on(monkeypatch)
    os.makedirs(os.path.join(ws, "continuity"))
    with open(os.path.join(ws, "continuity", "claim_stuck.json"), "w") as fh:
        fh.write("{not json")
    assert ct.parked_claim_ids(ws, claims()) == frozenset()
    assert any("unreadable" in m for m in LOGGED)


def test_stuck_note_in_prompt(ws, monkeypatch):
    import continuity as ct
    on(monkeypatch, park="12")
    cl = claims()
    _cycle(ct, ws, cl, 4)
    ob = ct.resolve_obligation([], claims=cl, workspace=ws, mutate=False)
    txt = ct.format_obligation_for_prompt(ob)
    assert "STUCK CHECK: C1 has held this obligation for 4 of 12 cycles" in txt
    assert "parks as stuck (not done)" in txt
    monkeypatch.delenv("ASTRA_OBLIGATION_UNSTICK")
    assert "STUCK CHECK" not in ct.format_obligation_for_prompt(ob)


# ── RECORD hint: repeated metric names ───────────────────────────────────────
def _run(ws, stdout):
    rd = os.path.join(ws, "paper", "artifacts", "runs")
    os.makedirs(rd)
    with open(os.path.join(rd, "r1.json"), "w", encoding="utf-8") as fh:
        json.dump({"status": "success", "name": "compare_fractal_dims_koch_sierpinski",
                   "execution_receipt": {"stdout": stdout, "claim_binding": {}}}, fh)
    return "paper/artifacts/runs/r1.json"


def test_repeated_metric_names_real_output(ws):
    import continuity as ct
    assert ct.repeated_metric_names(KOCH_STDOUT) == ["dim", "drift"]
    assert ct.repeated_metric_names("koch_dim=1.2767\nsierpinski_dim=1.5703") == []


def test_record_hint_off_unchanged_on_names_the_real_blocker(ws, monkeypatch):
    import continuity as ct
    ref = _run(ws, KOCH_STDOUT)
    off = ct._record_blocker("compare_fractal_dims_koch_sierpinski", ref, "C1", ws)
    assert "makes it recordable" in off["reason"]
    if HAS_ORIG:
        o = load_original("continuity.py")
        assert o._record_blocker("compare_fractal_dims_koch_sierpinski", ref, "C1", ws) == off
    on(monkeypatch)
    new = ct._record_blocker("compare_fractal_dims_koch_sierpinski", ref, "C1", ws)
    assert "would still be refused" in new["reason"] and "dim, drift" in new["reason"]
    assert new["required"].startswith("EXPERIMENT: <new name") and new["required"].endswith("@C1")


def test_record_hint_on_distinct_names_keeps_old_path(ws, monkeypatch):
    import continuity as ct
    on(monkeypatch)
    ref = _run(ws, "koch_dim=1.2767\nsierpinski_dim=1.5703")
    r = ct._record_blocker("cmp", ref, "C1", ws)
    assert r["required"] == "EXPERIMENT: cmp@C1" and "makes it recordable" in r["reason"]


# ── arbiter: same law as continuity ──────────────────────────────────────────
@needs_orig
def test_arbiter_off_identical(ws):
    sa = load_staged_arbiter()
    oa = load_original(os.path.join("astra_v4", "arbiter.py"))
    cl = claims()
    proj = {"title": "p", "history": []}
    dn = sa.Arbiter(ws).decide(proj, cl)
    do = oa.Arbiter(ws).decide(proj, cl)
    assert (dn.mode, dn.required, dn.allowed_verbs, dn.prompt_block) == \
           (do.mode, do.required, do.allowed_verbs, do.prompt_block)
    assert dn.mode == "gather_evidence" and "VERIFY" not in dn.allowed_verbs


def test_arbiter_on_verify_legal_and_parked_skipped(ws, monkeypatch):
    import continuity as ct
    sa = load_staged_arbiter()
    on(monkeypatch, park="2")
    cl = claims()
    proj = {"title": "p", "history": []}
    d = sa.Arbiter(ws).decide(proj, cl)
    assert d.mode == "gather_evidence" and d.obligation["claim_id"] == "C1"
    assert "VERIFY" in d.allowed_verbs                       # C1 has evidence
    _cycle(ct, ws, cl, 2)
    d2 = sa.Arbiter(ws).decide(proj, cl)
    assert d2.obligation["claim_id"] == "C2"


def test_arbiter_on_stuck_note_rendered(ws, monkeypatch):
    import continuity as ct
    sa = load_staged_arbiter()
    on(monkeypatch, park="9")
    cl = claims()
    _cycle(ct, ws, cl, 3)
    d = sa.Arbiter(ws).decide({"title": "p", "history": []}, cl)
    assert "STUCK CHECK: C1 has held this obligation for 3 of 9 cycles" in d.prompt_block


# ── file-level checks ────────────────────────────────────────────────────────
@needs_orig
@pytest.mark.parametrize("rel", ["outcome.py", "continuity.py", "dream_exec.py",
                                 os.path.join("astra_v4", "arbiter.py")])
def test_staged_only_adds_lines(rel):
    a = open(os.path.join(ORIG, rel), encoding="utf-8").read().splitlines()
    b = open(os.path.join(STAGED, rel), encoding="utf-8").read().splitlines()
    removed = [l for l in difflib.unified_diff(a, b, lineterm="", n=0)
               if l.startswith("-") and not l.startswith("---")]
    # every changed line is an addition, except the one widened import in continuity
    allowed = {"-from outcome import Outcome, command_verb, _short"}
    assert set(removed) <= allowed, removed


def test_dream_exec_branch_calls_nudge_only_when_on():
    src = open(os.path.join(STAGED, "dream_exec.py"), encoding="utf-8").read()
    i = src.index('elif verb == "CONTINUITY":')
    branch = src[i:src.index('elif verb == "RESEARCH":', i)]
    assert "if _ct.unstick_on():" in branch
    assert "_ct.status_nudge(events, ledger.active_obligation(), claims)" in branch
    assert branch.count('f"{_nudge}"') == 1
