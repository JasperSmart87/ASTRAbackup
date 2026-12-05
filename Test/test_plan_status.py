"""Jasper 23 Oct 2026 23:41 BST: five staged items, each with its own switch; 0 = the old behaviour."""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))

import goal_stack
from outcome import Outcome

SAME = "UNCHANGED SINCE THE PREVIOUS STATUS CHECK"
ROADMAP = ("# ROADMAP\n[ ] Step 1: **EXPERIMENT** `sierpinski_carpet(order=3)` " + "x" * 240 + "\n\n"
           "[ ] Step 2: **VERIFY** `box_count_dimension(points)`\n")


def _neutral():
    return Outcome(label="CONTINUITY_REPORTED", success=False, command_verb="CONTINUITY",
                   summary="SUCCESS: CONTINUITY STATUS\n" + SAME + " at 21:09: the obligation and claims read the same as then.",
                   flags={"grade": "neutral"})


def _rechecked():
    return Outcome(label="CONTINUITY_RECHECKED", success=False, command_verb="CONTINUITY",
                   summary="Status checked again with nothing done")


def _failed():
    return Outcome(label="COMMAND_FAILED", success=False, command_verb="FORGE", summary="ERROR: tool not written")


def _stack(tmp_path, n_steps=2):
    g = goal_stack.GoalStack(str(tmp_path / "goal_stack.json"))
    g.data["active_goal"] = "T"
    g.data["subgoals"] = [{"id": f"g{i}", "title": f"s{i}", "status": "active" if i == 1 else "pending",
                           "evidence": [], "blockers": [], "next_action": ""} for i in range(1, n_steps + 1)]
    return g


# ---------------------------------------------------------------- 1 ASTRA_PLAN_NEUTRAL_NOT_FAIL
@pytest.mark.parametrize("make", [_neutral, _rechecked])
def test_neutral_status_counts_as_blocker_when_switch_0(tmp_path, monkeypatch, make):
    monkeypatch.setenv("ASTRA_PLAN_NEUTRAL_NOT_FAIL", "0")
    g = _stack(tmp_path)
    for _ in range(3):
        g.record_action(command="CONTINUITY: status", frame=None, outcome=make())
    assert len(g.data["subgoals"][0]["blockers"]) == 3
    assert g.data["subgoals"][0]["status"] == "blocked"


@pytest.mark.parametrize("make", [_neutral, _rechecked])
def test_neutral_status_is_not_a_blocker_when_on(tmp_path, monkeypatch, make):
    monkeypatch.setenv("ASTRA_PLAN_NEUTRAL_NOT_FAIL", "1")
    g = _stack(tmp_path)
    for _ in range(5):
        g.record_action(command="CONTINUITY: status", frame=None, outcome=make())
    sg = g.data["subgoals"][0]
    assert sg["blockers"] == [] and sg["status"] == "active"
    assert sg["next_action"] == "CONTINUITY: status"           # not chosen for change
    assert len(g.data["recent_outcomes"]) == 5                  # still recorded as outcomes


def test_real_failure_still_blocks_when_on(tmp_path, monkeypatch):
    monkeypatch.setenv("ASTRA_PLAN_NEUTRAL_NOT_FAIL", "1")
    g = _stack(tmp_path)
    for _ in range(3):
        g.record_action(command="FORGE: x", frame=None, outcome=_failed())
    assert len(g.data["subgoals"][0]["blockers"]) == 3 and g.data["subgoals"][0]["status"] == "blocked"


def test_reported_status_with_news_still_blocks_when_on(tmp_path, monkeypatch):
    monkeypatch.setenv("ASTRA_PLAN_NEUTRAL_NOT_FAIL", "1")
    g = _stack(tmp_path)
    o = Outcome(label="CONTINUITY_REPORTED", success=False, command_verb="CONTINUITY", summary="SUCCESS: CONTINUITY STATUS\nACTIVE OBLIGATION: RECORD")
    g.record_action(command="CONTINUITY: status", frame=None, outcome=o)
    assert len(g.data["subgoals"][0]["blockers"]) == 1


# ---------------------------------------------------------------- 2 ASTRA_PLAN_CLEAR_STATUS_BLOCKERS
def _her_like():
    st = "CONTINUITY_REPORTED: SUCCESS: CONTINUITY STATUS\n" + SAME + " at 21:05: same. (grade=neutral)"
    rc = "CONTINUITY_RECHECKED: Status checked again with nothing done"
    return {"active_goal": "T", "project_step": 1, "recent_outcomes": [{"label": "X"}], "updated_ts": 1.0,
            "subgoals": [
                {"id": "g1", "status": "blocked", "blockers": ["PREFLIGHT_ABORTED: a", "COMMAND_FAILED: b", st, st, st, st]},
                {"id": "g2", "status": "blocked", "blockers": [rc, rc, "OBSERVED: [RETIRED] 'edge_n500' (outcome_unknown=True)"]},
                {"id": "g4", "status": "blocked", "blockers": [rc, rc, rc]},
                {"id": "g7", "status": "completed", "blockers": []}]}


def test_clear_keeps_real_failures_and_unblocks_only_status_blocked():
    import wren_plan_clear_status_blockers as clr
    before = _her_like()
    new, rows = clr.clear(before)
    s = {sg["id"]: sg for sg in new["subgoals"]}
    assert s["g1"]["blockers"] == ["PREFLIGHT_ABORTED: a", "COMMAND_FAILED: b"] and s["g1"]["status"] == "blocked"
    assert s["g2"]["status"] == "blocked" and len(s["g2"]["blockers"]) == 1
    assert s["g4"]["blockers"] == [] and s["g4"]["status"] == "pending"
    assert s["g7"]["status"] == "completed"
    assert before == _her_like()                                         # input not modified
    assert {k: v for k, v in new.items() if k != "subgoals"} == {k: v for k, v in before.items() if k != "subgoals"}


def test_clear_switch_0_writes_nothing(tmp_path, monkeypatch):
    import wren_plan_clear_status_blockers as clr
    p = tmp_path / "goal_stack.json"
    p.write_text(json.dumps(_her_like(), indent=4))
    raw = p.read_bytes()
    monkeypatch.setenv("ASTRA_PLAN_CLEAR_STATUS_BLOCKERS", "0")
    assert clr.main(["x", str(p), str(tmp_path / "bk")]) == 0
    assert p.read_bytes() == raw and not (tmp_path / "bk").exists()


def test_clear_backs_up_byte_for_byte_and_runs_once(tmp_path, monkeypatch):
    import wren_plan_clear_status_blockers as clr
    monkeypatch.setenv("ASTRA_PLAN_CLEAR_STATUS_BLOCKERS", "1")
    p = tmp_path / "goal_stack.json"
    p.write_text(json.dumps(_her_like(), indent=4))
    raw = p.read_bytes()
    bk = tmp_path / "bk"
    assert clr.main(["x", str(p), str(bk), "--dry-run"]) == 0 and p.read_bytes() == raw
    assert clr.main(["x", str(p), str(bk)]) == 0
    assert (bk / "goal_stack.json").read_bytes() == raw
    new = json.loads(p.read_text())
    assert p.read_text() == json.dumps(new, indent=4)                   # her writer's format
    assert clr.main(["x", str(p), str(bk)]) == 1                         # a second run refuses
    p.write_bytes((bk / "goal_stack.json").read_bytes())                 # what rollback -Items 2 does
    assert p.read_bytes() == raw


# ---------------------------------------------------------------- 3 ASTRA_PLAN_FROM_ROADMAP
def test_roadmap_rewrite_ignored_when_switch_0(tmp_path, monkeypatch):
    monkeypatch.setenv("ASTRA_PLAN_FROM_ROADMAP", "0")
    monkeypatch.setenv("ASTRA_STEP_FROM_ROADMAP", "0")  # step-from-roadmap (24 Oct) also rebuilds from her roadmap
    g = _stack(tmp_path)
    old = json.loads(json.dumps(g.data["subgoals"]))
    g.sync_project({"title": "T", "step": 1}, ROADMAP)
    assert g.data["subgoals"] == old and "earlier_plans" not in g.data
    assert "from my roadmap" not in g.format_for_prompt()


def test_roadmap_rewrite_refreshes_steps_in_her_words(tmp_path, monkeypatch):
    monkeypatch.setenv("ASTRA_PLAN_FROM_ROADMAP", "1")
    g = _stack(tmp_path)
    g.data["subgoals"][0]["blockers"] = ["COMMAND_FAILED: b"]
    old = json.loads(json.dumps(g.data["subgoals"]))
    g.sync_project({"title": "T", "step": 1}, ROADMAP)
    s = g.data["subgoals"]
    assert [x["id"] for x in s] == ["g1", "g2"] and [x["status"] for x in s] == ["active", "pending"]
    assert s[0]["title"] == "**EXPERIMENT** `sierpinski_carpet(order=3)` " + "x" * 240     # verbatim, not cut at 220
    assert g.data["earlier_plans"][0]["subgoals"] == old
    text = g.format_for_prompt()
    assert 'g1: active - from my roadmap: "**EXPERIMENT**' in text
    g.sync_project({"title": "T", "step": 1}, ROADMAP.replace("[ ] Step 1", "[x] Step 1"))   # a tick is not a rewrite
    assert len(g.data["earlier_plans"]) == 1
    g.sync_project({"title": "T", "step": 1}, "no step lines")                               # nothing to read: no refresh
    assert len(g.data["earlier_plans"]) == 1 and len(g.data["subgoals"]) == 2


def test_roadmap_titles_cut_at_220_when_switch_0(monkeypatch):
    monkeypatch.setenv("ASTRA_PLAN_FROM_ROADMAP", "0")
    monkeypatch.setenv("ASTRA_STEP_FROM_ROADMAP", "0")  # step-from-roadmap (24 Oct) also rebuilds from her roadmap
    sg = goal_stack.GoalStack._subgoals_from_roadmap(ROADMAP, "")
    assert len(sg[0].title) == 220


# ---------------------------------------------------------------- 4 ASTRA_TRIM_KEEP_TOOLS
API = "=== LIVE TOOL API (authoritative — only these astra_tools functions exist) ===\n- fractals.sierpinski_carpet(order, noise_scale)\n"


def _long_prompt():
    return ("=== IDENTITY ===\n" + "h" * 9000 + "\n=== YOUR EXPERIMENT FILES + WORKSPACE ===\nfigs\n"
            + "\n=== GOAL STACK ===\n" + "g" * 20000 + "\n" + API + "\n=== A NOTE FROM JASPER ===\n" + "m" * 20000
            + "\n=== OUTPUT FORMAT ===\n" + "t" * 3000)


@pytest.mark.parametrize("flag,kept", [("0", False), ("1", True)])
def test_trim_tool_list(monkeypatch, flag, kept):
    import dream
    import token_account as ta
    monkeypatch.setenv("ASTRA_TRIM_KEEP_TOOLS", flag)
    monkeypatch.setattr(ta, "WORKING", 8192)
    out = dream._fit_architect_prompt(_long_prompt(), [{"name": "x" * 500}])
    assert (API.strip() in out) is kept
    assert "=== YOUR EXPERIMENT FILES + WORKSPACE ===" in out and out.endswith("t" * 3000)
    assert ta.estimate(out) <= ta.WORKING - (ta.estimate(json.dumps([{"name": "x" * 500}])) + 320 + 512) - 96


# ---------------------------------------------------------------- 5 ASTRA_STATUS_NAMES_PROJECT
class _Art:
    def __init__(self, ws):
        self.workspace = str(ws)


class _State:
    def load_project(self):
        return {"title": "Sierpinski carpet n=2048", "step": 1, "claim_id": "C29", "active": True}


class _Brain:
    def __init__(self, ws):
        self.artificer, self.state, self.coder = _Art(ws), _State(), None


def _status(tmp_path):
    from dream_exec import ChainExecutorMixin

    class _Sub(ChainExecutorMixin):
        def __init__(self, ws):
            self.brain = _Brain(ws)
    (tmp_path / "paper").mkdir(exist_ok=True)
    (tmp_path / "paper" / "roadmap.txt").write_text("# R\n[x] Step 1: done one\n[ ] Step 2: **VERIFY** `box_count_dimension(points)`\n", encoding="utf-8")
    return _Sub(tmp_path)._execute_architect_command("CONTINUITY: status")


def test_status_has_no_project_lines_when_switch_0(tmp_path, monkeypatch):
    monkeypatch.setenv("ASTRA_STATUS_NAMES_PROJECT", "0")
    assert "Her project:" not in _status(tmp_path)


def test_status_names_project_and_step_as_facts(tmp_path, monkeypatch):
    monkeypatch.setenv("ASTRA_STATUS_NAMES_PROJECT", "1")
    out = _status(tmp_path)
    assert 'Active project on her record: claim C29, from my project: "Sierpinski carpet n=2048"' in out
    assert "Project step on her record: 1" in out
    assert 'First unticked step in her roadmap: Step 2, from my roadmap: "**VERIFY** `box_count_dimension(points)`"' in out
    assert out.index("Her project:") < out.index("Recent continuity events:")
    facts = out[out.index("Her project:"):out.index("Recent continuity events:")]
    for word in (" I ", " I'", " want", " should", " must", " need", "Do ", "Run "):
        assert word not in facts.replace('from my ', '')


def test_project_facts_empty_without_title():
    import her_way
    assert her_way.project_facts({}, "") == ""
