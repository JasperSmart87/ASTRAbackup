"""ASTRA_STEP_FROM_ROADMAP (Jasper, 24 Oct 2026 08:12 BST): her roadmap's first open step is the current step;
an action is recorded against it; a done step ticks [x] and the next one becomes current."""
import ast, json, os, sys
import pytest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import her_step  # noqa: E402
import goal_stack  # noqa: E402
from outcome import classify_outcome  # noqa: E402

ROADMAP = (
    "# Roadmap: C29\n"
    "[ ] Step 1: **EXPERIMENT** `sierpinski_carpet(order=3)` → generate fractal points, then **RECORD** `n_points=2048`\n"
    "[ ] Step 2: **VERIFY** `box_count_dimension(points)` → print measured dimension\n"
    "[ ] Step 3: DRAFT a short note on the result\n"
)
EXP_OK = ("SUCCESS: EXPERIMENT 'carpet' ran (saved as paper/experiments/exp_carpet.py). RUN_ID: x.\n"
          "=== RUN paper/experiments/exp_carpet.py → SUCCESS (rc=0, 0.37s) ===\nSTDOUT:\n"
          "Order 3 Sierpinski carpet dimension: 0.6548 (theoretical ~1.89)\n")
EXP_SIG = ("[SIGNATURE] line 2: astra_tools.fractals.sierpinski(n_points=10000, seed=0, n=None) has no parameter `order`. "
           "It would raise TypeError.\nChange the call to the real parameters above and re-run the EXPERIMENT. Nothing was run.")
STATUS = "SUCCESS: CONTINUITY STATUS\nUNCHANGED SINCE THE PREVIOUS STATUS CHECK"


@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setenv(her_step.SW, "1")
    (tmp_path / "paper").mkdir()
    (tmp_path / "paper" / "roadmap.txt").write_text(ROADMAP, encoding="utf-8")
    return str(tmp_path)


def _done(state, cmd, log):
    oc = classify_outcome(cmd, log)
    return her_step.done(state["current"], cmd, log, oc, False, "")


def test_current_is_first_open_step(ws):
    st = her_step.read(ws)
    assert [s["n"] for s in st["steps"]] == [1, 2, 3]
    assert st["current"]["n"] == 1 and her_step.number(st) == 1


def test_status_check_and_refused_call_do_not_tick(ws):
    st = her_step.read(ws)
    assert not _done(st, "CONTINUITY: status", STATUS)
    assert not _done(st, "EXPERIMENT: v | sierpinski(order=3)", EXP_SIG)


def test_real_experiment_result_ticks_step1_and_step2_becomes_current(ws):
    st = her_step.read(ws)
    assert _done(st, "EXPERIMENT: carpet | sierpinski_carpet(order=3)", EXP_OK)
    st = her_step.tick(st, st["current"])
    assert st["current"]["n"] == 2 and her_step.number(st) == 2
    text = open(her_step.path(ws), encoding="utf-8").read()
    assert "[x] Step 1:" in text and "[ ] Step 2:" in text and "[ ] Step 3:" in text


def test_verb_must_match_the_step(ws):
    st = her_step.read(ws)
    st = her_step.tick(st, st["current"])           # now Step 2 (VERIFY)
    assert not _done(st, "EXPERIMENT: again | sierpinski_carpet(order=3)", EXP_OK)


def test_all_ticked_number_is_past_last(ws):
    st = her_step.read(ws)
    for _ in range(3):
        st = her_step.tick(st, st["current"])
    assert st["current"] is None and her_step.number(st) == 4


def test_prompt_block_quotes_her_step_verbatim_and_labelled(ws):
    st = her_step.read(ws)
    b = her_step.prompt_block(st, {"step": 1, "command": "CONTINUITY: status", "label": "CONTINUITY_REPORTED", "ticked": False})
    assert 'from my roadmap: "**EXPERIMENT** `sierpinski_carpet(order=3)`' in b
    assert "Step 1 of 3" in b and "Last action recorded against Step 1: CONTINUITY: status" in b


def test_goal_stack_statuses_follow_ticks(ws, tmp_path):
    g = goal_stack.GoalStack(str(tmp_path / "gs.json"))
    project = {"title": "C29 project", "step": 1, "status": "active"}
    g.sync_project(project, open(her_step.path(ws), encoding="utf-8").read())
    assert [s["status"] for s in g.data["subgoals"]] == ["active", "pending", "pending"]
    st = her_step.read(ws)
    st = her_step.tick(st, st["current"])
    g.record_action(command="EXPERIMENT: carpet", frame=None,
                    outcome=classify_outcome("EXPERIMENT: carpet", EXP_OK), step_id="g1", ticked=True)
    g.sync_project({**project, "step": 2}, st["text"])
    assert [s["status"] for s in g.data["subgoals"]] == ["completed", "active", "pending"]
    assert g.data["project_step"] == 2
    assert g.data["last_step_action"]["step"] == 1 and g.data["last_step_action"]["ticked"] is True


def test_switch_off_is_as_before(tmp_path, monkeypatch):
    monkeypatch.setenv(her_step.SW, "0")
    assert not her_step.on()
    src = open(os.path.join(HERE, "dream.py"), encoding="utf-8").read()
    assert "_hs.on()" in src and "_hs_p.on()" in src
    ast.parse(src)
