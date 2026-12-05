"""Targeted tests for exp_habits (2026-10-14). Replays today's betti_0_genus_forge case
from COPIED artifacts (backups data dir), never the live workspace."""
import json, os, shutil, sys, types
import pytest

STAGED = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.environ.get("ASTRA_EH_DATA", r"C:\Astra\backups\20261014-1830-exphabits\data")
sys.path.insert(0, STAGED)
import exp_habits as eh  # noqa: E402

ALL = [eh.SW_DONE, eh.SW_REVIEW, eh.SW_REFLECT, eh.SW_PROGRESS, eh.SW_NOTED, eh.SW_LOOP]


class Brain:
    def __init__(self, ws, reply=None):
        self.prompts = []
        self.reply = reply
        self.artificer = types.SimpleNamespace(workspace=ws)

    def query_lm(self, prompt, temp=0.7, max_tokens=None, system=None):
        self.prompts.append(prompt)
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply(prompt) if callable(self.reply) else self.reply


class Owner:
    _EXPERIMENT_BUDGET = 2

    def __init__(self, brain):
        self.brain = brain
        self.artifacts, self.limitations = [], []

    def _write_experiment_artifact(self, name, data):
        self.artifacts.append(dict(data, name=name))
        return f"paper/artifacts/{name}.json"

    def _record_experiment_limitation(self, name, n, debug, ref):
        self.limitations.append((name, n, debug, ref))


class Run(str):
    pass


@pytest.fixture
def today(tmp_path, monkeypatch):
    for s in ALL:
        monkeypatch.delenv(s, raising=False)
    exp = tmp_path / "paper" / "experiments"; exp.mkdir(parents=True)
    art = tmp_path / "paper" / "artifacts"; art.mkdir()
    shutil.copy(os.path.join(DATA, "exp_betti_0_genus_forge.py"), exp)
    shutil.copy(os.path.join(DATA, "betti_0_genus_forge.json"), art)
    a = json.load(open(art / "betti_0_genus_forge.json", encoding="utf-8"))
    run = Run(a["run_output"]); run.execution_receipt = a["execution_receipt"]
    return str(tmp_path), run


def test_today_empty_output_is_not_recorded_as_success(today):
    ws, run = today
    b = Brain(ws, "DIAGNOSIS: it only defines betti_0_genus and never calls it or prints a result")
    o = Owner(b); fails = {}
    msg = eh.gate_success(o, "betti_0_genus_forge", "paper/experiments/exp_betti_0_genus_forge.py", run, fails)
    assert msg and msg.startswith("ERROR:") and "NOT recorded" in msg and "SUCCESS: EXPERIMENT" not in msg
    assert o.artifacts[-1]["status"] == "no_output" and fails["betti_0_genus_forge"] == 1
    assert "def betti_0_genus" in b.prompts[0] and "MY DIAGNOSIS: it only defines betti_0_genus" in msg
    # retry budget: second empty run downgrades to a Limitation, still never success
    msg2 = eh.gate_success(o, "betti_0_genus_forge", "paper/experiments/exp_betti_0_genus_forge.py", run, fails)
    assert msg2.startswith("EXPERIMENT DOWNGRADED") and o.limitations and fails["betti_0_genus_forge"] == 0


def test_switches_off_restore_old_path(today, monkeypatch):
    ws, run = today
    for s in ALL:
        monkeypatch.setenv(s, "0")
    b = Brain(ws, "x"); o = Owner(b)
    assert eh.gate_success(o, "betti_0_genus_forge", "paper/experiments/exp_betti_0_genus_forge.py", run, {}) is None
    assert b.prompts == [] and o.artifacts == []
    assert eh.loop_escalation_extra(o, ["a"], "CONTINUITY: status", ws) == ""
    assert eh.progress_context(ws) == "" and eh.next_action_block(o) == ""
    assert not os.path.exists(eh.progress_path(ws, "betti_0_genus_forge"))


def test_loop_break_uses_model_output_from_her_real_actions(today):
    ws, run = today
    hist = [f"Step {i} [CONTINUITY]: CONTINUITY: status -> SUCCESS: CONTINUITY STATUS ACTIVE OBLIGATION: RECORD" for i in range(5)]
    b = Brain(ws, "NEXT: zq7 append points=np.random.rand(5,3); print(betti_0_genus(points)) then rerun")
    o = Owner(b); o._eh_last_thought = "The script ran but printed nothing."
    extra = eh.loop_escalation_extra(o, hist, "CONTINUITY: status", ws, "SUCCESS: CONTINUITY STATUS")
    p = b.prompts[0]
    assert "def betti_0_genus" in p and "no output" in p and "CONTINUITY: status" in p and "printed nothing" in p
    assert "zq7" in extra  # exactly the model's words, no canned line
    assert o._habit_next_action["source"] == "derived" and "zq7" in eh.next_action_block(o)
    o2 = Owner(Brain(ws, RuntimeError("model down")))
    assert eh.loop_escalation_extra(o2, hist, "CONTINUITY: status", ws) == ""


def test_two_step_progress_step2_sees_step1(tmp_path, monkeypatch):
    for s in ALL:
        monkeypatch.delenv(s, raising=False)
    ws = str(tmp_path); exp = tmp_path / "paper" / "experiments"; exp.mkdir(parents=True)
    rel = "paper/experiments/exp_b0.py"
    s1 = "import numpy as np\ndef count(p):\n    return 2\npts = np.zeros((5,3))\nprint('components=', count(pts))\n"
    (exp / "exp_b0.py").write_text(s1)
    o = Owner(Brain(ws, "VERDICT: OK\nWHY: prints the hand-checkable 5-point count"))
    r1 = Run("=== RUN x ===\ncomponents= 2")
    assert eh.gate_success(o, "b0", rel, r1, {}) is None
    ctx = eh.progress_context(ws, "b0")  # what she sees before step 2
    assert "step 1 v1 PASS" in ctx and "components= 2" in ctx and "def count" in ctx and "extends that script" in ctx
    s2 = s1 + "big = np.random.rand(200,3)\nprint('components_full=', count(big))\n"
    (exp / "exp_b0.py").write_text(s2)
    assert eh.gate_success(o, "b0", rel, Run("components= 2\ncomponents_full= 2"), {}) is None
    steps = eh.read_progress(ws, "b0")
    assert [s["script_version"] for s in steps] == [1, 2] and steps[1]["extends_last_passing"] is True
    assert steps[1]["last_passing_version"] == 1
    assert (exp / "b0.versions" / "v1.py").read_text() == s1


def test_self_review_revise_holds_then_budget(tmp_path, monkeypatch):
    for s in ALL:
        monkeypatch.delenv(s, raising=False)
    ws = str(tmp_path); exp = tmp_path / "paper" / "experiments"; exp.mkdir(parents=True)
    (exp / "exp_e.py").write_text("print(3)\n")
    o = Owner(Brain(ws, "VERDICT: REVISE\nWHY: edges use loop counter j not neighbour index\nNEXT: use idx[i][j]"))
    m = eh.gate_success(o, "e", "paper/experiments/exp_e.py", Run("3"), {})
    assert m.startswith("ERROR:") and "loop counter" in m and o.artifacts[-1]["status"] == "self_review_revise"
    # at the last attempt the review no longer blocks a run that did measure something
    assert eh.gate_success(o, "e", "paper/experiments/exp_e.py", Run("3"), {"e": 1}) is None


def test_noted_problem_becomes_next_action():
    o = types.SimpleNamespace()
    eh.observe_cycle(o, "Ran fine. But it printed nothing, so I need to add a print and call it.", "CONTINUITY: status")
    assert "printed nothing" in eh.next_action_block(o)
    eh.observe_cycle(o, "checking again", "CONTINUITY: status")
    assert o._habit_next_action  # still queued while she only re-checks
    eh.observe_cycle(o, "fixing", "EXPERIMENT: b | print(1)")
    assert o._habit_next_action is None


@pytest.mark.skipif(os.environ.get("ASTRA_EH_LIVE") != "1", reason="live model check opt-in")
def test_live_model_derives_add_output_step(today):
    import urllib.request
    ws, run = today

    class LiveBrain(Brain):
        def query_lm(self, prompt, temp=0.7, max_tokens=None, system=None):
            req = urllib.request.Request("http://127.0.0.1:8089/v1/chat/completions",
                data=json.dumps({"messages": [{"role": "user", "content": prompt}],
                                 "temperature": temp, "max_tokens": max_tokens}).encode(),
                headers={"Content-Type": "application/json"})
            out = json.load(urllib.request.urlopen(req, timeout=240))["choices"][0]["message"]["content"]
            self.prompts.append(out); return out
    hist = [f"Step {i} [CONTINUITY]: CONTINUITY: status -> ACTIVE OBLIGATION: RECORD betti_0_genus_forge" for i in range(5)]
    o = Owner(LiveBrain(ws)); o._eh_last_thought = "My script ran but it printed nothing."
    step = eh.derive_next_step(o, hist, "CONTINUITY: status", ws)
    print("LIVE DERIVED:", step)
    assert step and any(k in step.lower() for k in ("print", "call", "output", "betti_0_genus("))



def test_review_facts_today_and_hypothesis_kind():
    src = open(os.path.join(DATA, "exp_betti_0_genus_forge.py"), encoding="utf-8").read()
    f = eh.review_facts(src, "", "The Betti-0 genus of a 3D point cloud ... proprioceptive strain episode")
    assert f["printed_number"] is False and f["functions_defined"] == ["betti_0_genus"]
    assert f["functions_called_at_top_level"] == [] and f["expected_kind"] == "a whole-number count"
    assert f["hypothesis_names_my_body_data"] is True and f["reads_real_data"] is False


def test_body_events_finds_her_real_neck_strain(tmp_path):
    import importlib.util
    spec = importlib.util.spec_from_file_location("body_staged", os.path.join(STAGED, "astra_tools", "body.py"))
    b = importlib.util.module_from_spec(spec); spec.loader.exec_module(b)
    log = os.path.join(DATA, "body_log_copy.jsonl")
    if not os.path.exists(log):
        pytest.skip("copied body log not present")
    ev = b.events("proprio_strain", "neckTwist", src=b.rows(log))
    assert len(ev) > 100 and all(0 <= e["intensity"] <= 1 for e in ev)
    assert ev == sorted(ev, key=lambda e: e["at"])

