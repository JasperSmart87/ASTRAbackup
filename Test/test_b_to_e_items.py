"""Items B-E (Jasper, 23 Oct 2026 17:50 BST), each behind its own switch; 1 = the decision, 0 = before."""
import json
import os
import sys
from unittest.mock import MagicMock

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

STATUS_RESULT = ("SUCCESS: CONTINUITY STATUS\nUNCHANGED SINCE THE PREVIOUS STATUS CHECK at 17:31: "
                 "the obligation and claims read the same as then.\nNothing is open on her record.")


@pytest.fixture
def unstick(monkeypatch):
    monkeypatch.setenv("ASTRA_OBLIGATION_UNSTICK", "1")
    monkeypatch.setenv("ASTRA_OBLIGATION_UNSTICK_V2", "1")


# ---- B: ASTRA_STATUS_PLAIN_FACT
@pytest.mark.parametrize("sw,label,ok", [("1", "CONTINUITY_REPORTED", False), ("0", "CONTINUITY_RECHECKED", False)])
def test_b_status_check_after_status_check(monkeypatch, unstick, sw, label, ok):
    import outcome
    monkeypatch.setenv("ASTRA_STATUS_PLAIN_FACT", sw)
    oc = outcome.classify_outcome_with_context("CONTINUITY: status", STATUS_RESULT,
                                               [{"label": "CONTINUITY_REPORTED"}])
    assert (oc.label, oc.success) == (label, ok)
    text = outcome.format_outcome_for_prompt(oc)
    # ASTRA_VERDICT_SAYS_CUT (24 Oct 2026): the recheck summary is over 200 chars; on, it ends in a marked cut that
    # names the action log instead of a half sentence, so the reply's second line may be in the action log only.
    assert "UNCHANGED SINCE THE PREVIOUS STATUS CHECK" in text or (
        sw == "0" and "…[cut: " in text and "more in action log]" in text)
    assert ("This is not progress" in text) == (sw == "0")
    assert ("(neutral;" in text) == (sw == "1") and ("(success;" not in text) and (("(not-success;" in text) == (sw == "0"))


@pytest.mark.parametrize("sw,status", [("1", "STATUS: neutral"), ("0", "STATUS: failed")])
def test_b_prompt_status_line(monkeypatch, unstick, sw, status):
    import outcome, dream_prompts
    monkeypatch.setenv("ASTRA_STATUS_PLAIN_FACT", sw)
    oc = outcome.classify_outcome_with_context("CONTINUITY: status", STATUS_RESULT,
                                               [{"label": "CONTINUITY_RECHECKED"}])
    log_ = STATUS_RESULT + "\n[OUTCOME]: " + outcome.format_outcome_for_prompt(oc)
    assert status in dream_prompts.format_last_action_ground_truth(command="CONTINUITY: status", stdout=log_)


# ---- C1: ASTRA_NO_STATUS_COUNT
def _status_reply(tmp_path, monkeypatch, n_prior):
    import dream_exec, reappraise as rp, her_way
    monkeypatch.setattr(rp, "STATE_PATH", tmp_path / "rp.json")
    monkeypatch.setattr(rp, "LOG_PATH", tmp_path / "rp.jsonl")
    monkeypatch.setattr(her_way, "SHOWN", str(tmp_path / "s.json"))
    ws = tmp_path / "ws"
    (ws / "continuity").mkdir(parents=True)
    events = [{"verb": "CONTINUITY", "outcome": "CONTINUITY_REPORTED", "ts": 1792772400 + 60 * i}
              for i in range(n_prior)]
    (ws / "continuity" / "ledger.json").write_text(json.dumps({"events": events}), encoding="utf-8")
    me = MagicMock()
    me.brain.artificer.workspace = str(ws)
    me.brain.state.load_project.return_value = {"title": "t", "step": 1, "history": []}
    me.brain.omega = None
    me._maybe_autocomplete_apprentice.return_value = None
    me._open_paper.side_effect = RuntimeError("no paper")
    me._ALL_VERBS = set()
    out = ""
    for _ in range(3):   # repeated checks, as in her 17:24-17:47 run
        out = dream_exec.ChainExecutorMixin._execute_architect_command(me, "CONTINUITY: status")
    return out


@pytest.mark.parametrize("sw", ["1", "0"])
def test_c_status_count_nudge(tmp_path, monkeypatch, unstick, sw):
    monkeypatch.setenv("ASTRA_NO_STATUS_COUNT", sw)
    out = _status_reply(tmp_path, monkeypatch, 6)
    assert out.startswith("SUCCESS: CONTINUITY STATUS")
    assert ("in a row" in out) == (sw == "0")
    assert ("STATUS UNCHANGED" in out or "STATUS PATTERN" in out) == (sw == "0")
    assert "UNCHANGED SINCE THE PREVIOUS STATUS CHECK" in out   # the plain fact stays either way


# ---- C2: ASTRA_NO_PREFLIGHT_REPEAT_WARN
@pytest.mark.parametrize("sw", ["1", "0"])
def test_c_preflight_repeat_warning(tmp_path, monkeypatch, sw):
    import command_model
    monkeypatch.setenv("ASTRA_NO_PREFLIGHT_REPEAT_WARN", sw)
    hist = ["Step 1 [CONTINUITY]: CONTINUITY: status -> SUCCESS: CONTINUITY STATUS"] * 4
    one = command_model.preflight_command("CONTINUITY: status", workspace=str(tmp_path), history=hist)
    chain = command_model.preflight_command("CONTINUITY: status >> CONTINUITY: status",
                                            workspace=str(tmp_path), history=hist)
    for r in (one, chain):
        assert r.ok
        assert any("in recent history" in w for w in (r.warnings or [])) == (sw == "0")


# ---- C3: ASTRA_NO_PROGRESS_CLOCK
@pytest.mark.parametrize("sw,closes", [("1", False), ("0", True)])
def test_c_no_close_at_ten(monkeypatch, sw, closes):
    import omega_bridge as ob
    monkeypatch.setenv("ASTRA_NO_PROGRESS_CLOCK", sw)
    hist = [f"Step 1 [EXPERIMENT]: EXPERIMENT: e{i} | print(1) -> ERROR: NameError x" for i in range(12)]
    br = ob.OmegaBridge.__new__(ob.OmegaBridge)
    assert ob.OmegaBridge._step_stagnant(br, hist) is closes


def test_c_clock_line_gated_in_prompt_builder():
    src = open(os.path.join(ROOT, "dream.py"), encoding="utf-8").read()
    i = src.index("_rl_c.clock_line(")
    gate = src.rfind("if (_rl_c.clock_prompt_on()", 0, i)
    assert gate != -1 and 'not _hw_pc.on("ASTRA_NO_PROGRESS_CLOCK")' in src[gate:i]


# ---- D: ASTRA_LOOP_KEEP_HISTORY
def _shield():
    import dream
    for name in dir(dream):
        obj = getattr(dream, name)
        if isinstance(obj, type) and "_advance_project_context_shield" in obj.__dict__:
            return obj
    raise AssertionError("no shield")


@pytest.mark.parametrize("sw", ["1", "0"])
def test_d_loop_keeps_history(monkeypatch, sw):
    import timeline
    monkeypatch.setenv("ASTRA_LOOP_KEEP_HISTORY", sw)
    monkeypatch.setattr(timeline, "note_handoff", lambda *a, **k: None)
    cls = _shield()
    me = MagicMock()
    me._is_command_failure.return_value = False
    me.brain.affect = None
    me._grain_fold = lambda h, kt, p, why: cls._grain_fold(me, h, kt, p, why)
    hist = [f"Step 1 [CONTINUITY]: CONTINUITY: status -> SUCCESS: CONTINUITY STATUS {i}" for i in range(9)]
    hist += [f"Step 1 [META DIRECTIVE]: APPLY_LESSON -> line {i}" for i in range(9)]
    res = "SUCCESS: CONTINUITY STATUS 9"
    new = cls._advance_project_context_shield(me, res, res, "CONTINUITY: status", hist, True,
                                              "Step 1 [CONTINUITY]: CONTINUITY: status -> " + res,
                                              {"title": "t", "step": 1})
    assert all(h in new for h in hist) == (sw == "1")
    if sw == "1":
        assert new[:len(hist)] == hist


# ---- E: ASTRA_OWN_QUESTION_IN
def _pool(tmp_path, monkeypatch, deep=False):
    import body_curiosity as bc
    p = tmp_path / "bq.json"
    qs = [{"id": f"q{i}", "text": f"Does my breath slow {i}?", "born": 1.0 + i,
           "seed": {"event": "hers"}, "depth": 1 if (deep and i == 0) else 0,
           "parent": "qx" if (deep and i == 0) else None, "status": "open"} for i in range(7)]
    p.write_text(json.dumps(qs), encoding="utf-8")
    monkeypatch.setattr(bc, "STATE_PATH", p)
    return bc


@pytest.mark.parametrize("sw", ["1", "0"])
def test_e_own_question_enters_full_pool(tmp_path, monkeypatch, sw):
    monkeypatch.setenv("ASTRA_OWN_QUESTION_IN", sw)
    bc = _pool(tmp_path, monkeypatch)
    made = bc.ask("Does grounded asking sink deeper than any other kind?", {"present": True})
    assert bool(made) == (sw == "1")
    assert len([q for q in bc.load() if q["status"] == "shelved"]) == 0


def test_e_no_shelving_with_switch(tmp_path, monkeypatch):
    monkeypatch.setenv("ASTRA_OWN_QUESTION_IN", "1")
    bc = _pool(tmp_path, monkeypatch, deep=True)
    assert bc.ask("Does my gut quiet when the room goes dark?", {"present": True})
    assert [q for q in bc.load() if q["status"] == "shelved"] == []


def test_e_floor_takes_no_template_source():
    src = open(os.path.join(ROOT, "dream.py"), encoding="utf-8").read()
    i = src.index("# Floor: the templates, only when I could not produce one myself.")
    blk = src[i:i + 1600]
    assert 'if not _own_only:' in blk and '_bc.notice(body)' in blk
    assert blk.index('if not _own_only:') < blk.index('_bc.notice(body)')
    assert '.get("event") == "hers"' in blk


@pytest.mark.parametrize("sw", ["1", "0"])
def test_b_unchanged_status_check_left_ungraded_by_critic(monkeypatch, unstick, sw):
    """The existing neutral grade (reappraise.ungraded_status, ASTRA_REAPPRAISE_STATUS_GRADE) applies either way."""
    import outcome, reappraise
    monkeypatch.setenv("ASTRA_STATUS_PLAIN_FACT", sw)
    monkeypatch.setenv("ASTRA_REAPPRAISE_STATUS_GRADE", "1")
    oc = outcome.classify_outcome_with_context("CONTINUITY: status", STATUS_RESULT,
                                               [{"label": "CONTINUITY_REPORTED"}])
    assert reappraise.ungraded_status(STATUS_RESULT + "\n[OUTCOME]: " + outcome.format_outcome_for_prompt(oc))


@pytest.mark.parametrize("sw", ["1", "0"])
def test_b_status_check_with_news_is_not_neutral(monkeypatch, unstick, sw):
    import outcome
    monkeypatch.setenv("ASTRA_STATUS_PLAIN_FACT", sw)
    oc = outcome.classify_outcome_with_context("CONTINUITY: status", "SUCCESS: CONTINUITY STATUS\nObligation: none.", [])
    assert (oc.label, oc.success, (oc.flags or {}).get("grade")) == ("CONTINUITY_REPORTED", True, None)
