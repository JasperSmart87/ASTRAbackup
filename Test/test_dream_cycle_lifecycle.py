import dataclasses
from pathlib import Path

import continuity as continuity_module
import research_request as research_request_module
import dream as dream_module
from config import AstraConfig


class CycleState:
    def __init__(self):
        self.project = {
            "title": "Lifecycle Reliability",
            "step": 1,
            "history": [],
            "active": True,
            # The tether (2026-08-07): science obligations only preempt
            # on a project somebody ASKED for. These tests model exactly
            # that -- a directed project's lifecycle.
            "origin": "directive",
        }

    def load_project(self):
        return dict(self.project)

    def save_project(self, title=None, step=None, history=None, active=None):
        if title is not None:
            self.project["title"] = title
        if step is not None:
            self.project["step"] = step
        if history is not None:
            self.project["history"] = history
        if active is not None:
            self.project["active"] = active

    def get_ego(self):
        return "Identity: Astra test harness."


class CycleVessel:
    def __init__(self):
        self.memories = []
        self.reinforced = []

    def add_memory(self, content, source="System", status="TRUE", **kwargs):
        mem_id = f"mem{len(self.memories) + 1}"
        self.memories.append({
            "id": mem_id,
            "content": content,
            "source": source,
            "status": status,
            **kwargs,
        })
        return mem_id

    def reinforce_by(self, ids, kind="retrieval"):
        self.reinforced.append((list(ids), kind))

    def get_by_status(self, status, limit=10):
        matches = [m for m in self.memories if m["status"] == status][:limit]
        return {
            "ids": [m["id"] for m in matches],
            "documents": [m["content"] for m in matches],
            "metadatas": [{"source": m["source"], "status": m["status"]} for m in matches],
        }

    def search_memory(self, keyword, limit=3):
        return ""


class CycleArtificer:
    def __init__(self, workspace: Path, tools_dir: Path):
        self.workspace = str(workspace)
        self.tools_dir = str(tools_dir)
        Path(self.workspace).mkdir(parents=True, exist_ok=True)
        Path(self.tools_dir).mkdir(parents=True, exist_ok=True)

    def get_tool_manual(self, project_title="", workspace_files=None):
        return "No forged tools available yet."

    def append_journal(self, text):
        pass

    def write_document(self, filename, content):
        path = Path(self.workspace) / Path(filename).name
        path.write_text(content, encoding="utf-8")
        return f"SUCCESS: Wrote {path.name}."

    def read_document(self, filename):
        path = Path(self.workspace) / Path(filename).name
        if not path.exists():
            return f"ERROR: File '{filename}' not found in workspace."
        return path.read_text(encoding="utf-8")


class CycleCoder:
    def __init__(self, workspace: Path):
        self.workspace = Path(workspace)

    def read_code(self, filename):
        path = self.workspace / Path(filename).name
        if not path.exists():
            return f"ERROR: File '{filename}' not found in workspace."
        return f"=== astra_workspace/{path.name} ===\n{path.read_text(encoding='utf-8')}"

    def run(self, target, args=""):
        path = self.workspace / Path(target).name
        if not path.exists():
            return f"ERROR: File '{target}' not found in workspace."
        return f"=== RUN {path.name} -> SUCCESS (rc=0) ===\nSTDOUT:\nok"

    def research(self, topic):
        return "[Paper title]: Useful literature result for " + topic


class CycleBrain:
    def __init__(self, workspace: Path, tools_dir: Path):
        self.state = CycleState()
        self.vessel = CycleVessel()
        self.artificer = CycleArtificer(workspace, tools_dir)
        self.persona = None
        self.reasoner = None
        self.coder = CycleCoder(workspace)
        self.coping = None
        self.compass = None
        self.affect = None
        self.prompts = []
        self.architect_replies = [
            "\n".join([
                "OBSERVATION: Need a concrete saved artifact.",
                "HYPOTHESIS: A small file proves write lifecycle wiring.",
                "KNOWN FACTS: None.",
                "BLOCKER: None.",
                "CANDIDATE ACTIONS: WRITE demo.py.",
                "EXPECTED OUTCOME: demo.py exists and goal evidence records FILE_WRITTEN.",
                "FINAL COMMAND: WRITE: demo.py | print('ok')",
            ]),
            "\n".join([
                "OBSERVATION: Prior write should now be visible.",
                "HYPOTHESIS: Reading it confirms the saved artifact.",
                "KNOWN FACTS: demo.py was written.",
                "BLOCKER: None.",
                "CANDIDATE ACTIONS: READ demo.py.",
                "EXPECTED OUTCOME: File contents are visible in history.",
                "FINAL COMMAND: READ: demo.py",
            ]),
            "\n".join([
                "OBSERVATION: Prior read confirmed the file.",
                "HYPOTHESIS: Running it should produce ok.",
                "KNOWN FACTS: demo.py contains a print.",
                "BLOCKER: None.",
                "CANDIDATE ACTIONS: RUN demo.py.",
                "EXPECTED OUTCOME: CODE_RAN is recorded and the step advances.",
                "FINAL COMMAND: RUN: demo.py",
            ]),
        ]

    def query_lm(self, prompt, system=None, temp=0.7, history=None, max_tokens=None):
        system_text = (system or "").lower()
        if "proofreader" in system_text:
            return "KEEP"
        if "research scientist" in system_text:
            self.prompts.append(prompt)
            if self.architect_replies:
                return self.architect_replies.pop(0)
            return "FINAL COMMAND: READ: demo.py"
        return "ok"


def _cycle_config(tmp_path):
    cfg = AstraConfig()
    project = dataclasses.replace(
        cfg.project,
        project_path=str(tmp_path / "state" / "project.json"),
        goal_stack_path=str(tmp_path / "state" / "goal_stack.json"),
        lessons_path=str(tmp_path / "state" / "lessons_learned.txt"),
        reasoner_memory_path=str(tmp_path / "state" / "reasoner_memory.json"),
        workspace=str(tmp_path / "workspace"),
        tools_dir=str(tmp_path / "tools"),
        archives_dir=str(tmp_path / "archives"),
    )
    memory = dataclasses.replace(cfg.memory, chroma_path=str(tmp_path / "chroma"))
    return dataclasses.replace(cfg, project=project, memory=memory)


def test_dream_cycle_replays_command_outcome_goal_stack_and_next_prompt(tmp_path, monkeypatch):
    monkeypatch.setattr(dream_module, "HAS_OMEGA", False)
    # B4 starvation (empty SI queue -> mode=self_improve) reshapes
    # the architect into the engineer's room; these tests exercise
    # the PROJECT loop, so isolate SI exactly like omega above.
    monkeypatch.setattr(continuity_module, "_si_queue_starvation",
                        lambda workspace="": None)
    cfg = _cycle_config(tmp_path)
    brain = CycleBrain(Path(cfg.project.workspace), Path(cfg.project.tools_dir))
    Path(cfg.project.workspace, "roadmap.txt").write_text(
        "# ROADMAP\n"
        "[ ] Step 1: Write demo artifact\n"
        "[ ] Step 2: Read demo artifact\n"
        "[ ] Step 3: Run demo artifact\n",
        encoding="utf-8",
    )
    sub = dream_module.Subconscious(brain, cfg=cfg)

    first = sub._advance_project()

    assert "SUCCESS: Wrote demo.py." in first
    assert Path(cfg.project.workspace, "demo.py").read_text(encoding="utf-8") == "print('ok')"
    assert brain.state.project["step"] == 2
    assert any("[OUTCOME]: FILE_WRITTEN" in item for item in brain.state.project["history"])
    assert any(m["status"] == "INSIGHT" for m in brain.vessel.memories)

    active_goal = sub.goal_stack.data["active_goal"]
    subgoal = sub.goal_stack.data["subgoals"][0]
    recent = sub.goal_stack.data["recent_outcomes"][-1]
    assert active_goal == "Lifecycle Reliability"
    assert subgoal["status"] == "completed"
    assert any("FILE_WRITTEN" in item for item in subgoal["evidence"])
    assert recent["label"] == "FILE_WRITTEN"

    second = sub._advance_project()

    assert "SUCCESS. File Contents:" in second
    assert any("[OUTCOME]: FILE_READ" in item for item in brain.state.project["history"])
    assert "FILE_WRITTEN" in brain.prompts[1]
    assert "x g1: completed - Write demo artifact" in brain.prompts[1]
    assert "Recent classified outcomes" in brain.prompts[1]

    second_recent = sub.goal_stack.data["recent_outcomes"][-1]
    assert second_recent["label"] == "FILE_READ"
    assert sub.goal_stack.data["subgoals"][1]["status"] == "completed"

    third = sub._advance_project()

    assert "=== RUN demo.py -> SUCCESS" in third
    assert brain.state.project["step"] == 3
    assert any("[OUTCOME]: CODE_RAN" in item for item in brain.state.project["history"])
    assert sub.goal_stack.data["recent_outcomes"][-1]["label"] == "CODE_RAN"
    assert sub.goal_stack.data["subgoals"][2]["status"] == "completed"


def test_failed_chain_with_successful_first_step_does_not_advance_project(tmp_path, monkeypatch):
    monkeypatch.setattr(dream_module, "HAS_OMEGA", False)
    # B4 starvation (empty SI queue -> mode=self_improve) reshapes
    # the architect into the engineer's room; these tests exercise
    # the PROJECT loop, so isolate SI exactly like omega above.
    monkeypatch.setattr(continuity_module, "_si_queue_starvation",
                        lambda workspace="": None)
    cfg = _cycle_config(tmp_path)
    brain = CycleBrain(Path(cfg.project.workspace), Path(cfg.project.tools_dir))
    brain.architect_replies = [
        "\n".join([
            "OBSERVATION: New research claim needs evidence.",
            "HYPOTHESIS: A small experiment should test it.",
            "KNOWN FACTS: No experiment has run.",
            "BLOCKER: The script body is syntactically invalid.",
            "CANDIDATE ACTIONS: HYPOTHESIZE then EXPERIMENT.",
            "EXPECTED OUTCOME: Invalid code is rejected without advancing.",
            (
                "FINAL COMMAND: HYPOTHESIZE: Collatz symbolic trajectories have "
                "stable box-counting dimension. >> EXPERIMENT: "
                "collatz_hausdorff_dim_scan | def nope(:\n"
                "    pass"
            ),
        ])
    ]
    Path(cfg.project.workspace, "roadmap.txt").write_text(
        "# ROADMAP\n[ ] Step 1: Run first experiment\n",
        encoding="utf-8",
    )
    sub = dream_module.Subconscious(brain, cfg=cfg)

    result = sub._advance_project()

    # Chains preflight as a WHOLE now: an invalid later step means
    # no step executes -- stronger than the old register-then-halt
    # contract (the bad chain registers nothing at all).
    assert "ABORTED BY PREFLIGHT" in result
    assert "My EXPERIMENT has 1 problem" in result
    assert "Step 2" in result
    assert brain.state.project["step"] == 1
    assert any("[OUTCOME]: PREFLIGHT_ABORTED" in item for item in brain.state.project["history"])
    assert not any(m["status"] == "INSIGHT" for m in brain.vessel.memories)


def test_placeholder_experiment_chain_aborts_in_preflight(tmp_path, monkeypatch):
    monkeypatch.setattr(dream_module, "HAS_OMEGA", False)
    # B4 starvation (empty SI queue -> mode=self_improve) reshapes
    # the architect into the engineer's room; these tests exercise
    # the PROJECT loop, so isolate SI exactly like omega above.
    monkeypatch.setattr(continuity_module, "_si_queue_starvation",
                        lambda workspace="": None)
    cfg = _cycle_config(tmp_path)
    brain = CycleBrain(Path(cfg.project.workspace), Path(cfg.project.tools_dir))
    brain.architect_replies = [
        "\n".join([
            "OBSERVATION: New research claim needs evidence.",
            "HYPOTHESIS: A small experiment should test it.",
            "KNOWN FACTS: No experiment has run.",
            "BLOCKER: The script body is missing.",
            "CANDIDATE ACTIONS: HYPOTHESIZE then EXPERIMENT.",
            "EXPECTED OUTCOME: Placeholder code is rejected before execution.",
            (
                "FINAL COMMAND: HYPOTHESIZE: Collatz symbolic trajectories have "
                "stable box-counting dimension. >> EXPERIMENT: "
                "collatz_hausdorff_dim_scan | "
                "<one complete, self-contained python script>"
            ),
        ])
    ]
    Path(cfg.project.workspace, "roadmap.txt").write_text(
        "# ROADMAP\n[ ] Step 1: Run first experiment\n",
        encoding="utf-8",
    )
    sub = dream_module.Subconscious(brain, cfg=cfg)

    result = sub._advance_project()

    assert "ABORTED BY PREFLIGHT" in result
    assert "placeholder text" in result
    assert "SUCCESS: registered hypothesis" not in result
    assert brain.state.project["step"] == 1
    assert any("[OUTCOME]: PREFLIGHT_ABORTED" in item for item in brain.state.project["history"])


def test_repairable_failure_suppresses_hobby_roll(tmp_path, monkeypatch):
    monkeypatch.setattr(dream_module, "HAS_OMEGA", False)
    # B4 starvation (empty SI queue -> mode=self_improve) reshapes
    # the architect into the engineer's room; these tests exercise
    # the PROJECT loop, so isolate SI exactly like omega above.
    monkeypatch.setattr(continuity_module, "_si_queue_starvation",
                        lambda workspace="": None)
    monkeypatch.setattr(dream_module.random, "random", lambda: 0.0)
    cfg = _cycle_config(tmp_path)
    brain = CycleBrain(Path(cfg.project.workspace), Path(cfg.project.tools_dir))
    brain.state.project["history"] = [
        "Step 1 [EXPERIMENT]: EXPERIMENT: exp_demo -> "
        "ERROR: EXPERIMENT 'exp_demo' failed (attempt 1/2).\n"
        "DEBUG OUTPUT:\nDEBUG ANALYSIS\n"
        "  Exception : RuntimeError: boom\n"
        "  File      : astra_workspace\\paper\\experiments\\exp_demo.py\n"
        "  Source    : raise RuntimeError('boom')\n"
        "[OUTCOME]: RUNTIME_FAILED"
    ]
    sub = dream_module.Subconscious(brain, cfg=cfg)
    called = {"advance": 0, "hobby": 0}

    def advance():
        called["advance"] += 1
        return "advanced repair"

    def hobby():
        called["hobby"] += 1
        return "wandered"

    sub._advance_project = advance
    sub._pursue_hobby = hobby

    result = sub._dream_batch()

    assert result == "advanced repair"
    assert called == {"advance": 1, "hobby": 0}


def test_repair_target_history_reaches_next_architect_prompt(tmp_path, monkeypatch):
    monkeypatch.setattr(dream_module, "HAS_OMEGA", False)
    # B4 starvation (empty SI queue -> mode=self_improve) reshapes
    # the architect into the engineer's room; these tests exercise
    # the PROJECT loop, so isolate SI exactly like omega above.
    monkeypatch.setattr(continuity_module, "_si_queue_starvation",
                        lambda workspace="": None)
    cfg = _cycle_config(tmp_path)
    brain = CycleBrain(Path(cfg.project.workspace), Path(cfg.project.tools_dir))
    # Ticket 4: repair latches on forged instruments under astra_tools/.
    tools = Path(cfg.project.tools_dir)
    tools.mkdir(parents=True, exist_ok=True)
    (tools / "fractals.py").write_text("raise RuntimeError('boom')\n", encoding="utf-8")
    brain.state.project["history"] = [
        "Step 1 [REPAIR TARGET]: Runtime failure produced an actionable traceback "
        "for 'astra_tools/fractals.py'. Exception: RuntimeError: boom. Failing source: "
        "raise RuntimeError('boom'). Next move: DEBUG: fractals.py if the debug "
        "analysis is not already visible; otherwise make ONE targeted PATCH.",
        "Step 1 [EXPERIMENT]: EXPERIMENT: tool_probe -> "
        "ERROR: EXPERIMENT 'tool_probe' failed (attempt 1/2).\n"
        "DEBUG OUTPUT:\nDEBUG ANALYSIS\n"
        "  Exception : RuntimeError: boom\n"
        "  File      : astra_tools/fractals.py\n"
        "  Source    : raise RuntimeError('boom')\n"
        "[OUTCOME]: RUNTIME_FAILED",
    ]
    brain.architect_replies = [
        "\n".join([
            "OBSERVATION: Repair target is visible.",
            "HYPOTHESIS: I should patch the failing line.",
            "KNOWN FACTS: fractals.py raises RuntimeError.",
            "BLOCKER: RuntimeError.",
            "CANDIDATE ACTIONS: DEBUG or PATCH.",
            "EXPECTED OUTCOME: targeted repair.",
            "FINAL COMMAND: READ: demo.py",
        ])
    ]
    Path(cfg.project.workspace, "roadmap.txt").write_text(
        "# ROADMAP\n[ ] Step 1: Repair runtime failure\n",
        encoding="utf-8",
    )
    sub = dream_module.Subconscious(brain, cfg=cfg)

    sub._advance_project()

    assert brain.prompts
    assert "=== CONTINUITY LEDGER" in brain.prompts[0]
    assert "ACTIVE OBLIGATION: REPAIR" in brain.prompts[0]
    assert "[REPAIR TARGET]" in brain.prompts[0]
    assert "RuntimeError: boom" in brain.prompts[0]
    assert "ONE targeted PATCH" in brain.prompts[0]


def test_successful_experiment_continuity_obligation_reaches_prompt(tmp_path, monkeypatch):
    monkeypatch.setattr(dream_module, "HAS_OMEGA", False)
    # B4 starvation (empty SI queue -> mode=self_improve) reshapes
    # the architect into the engineer's room; these tests exercise
    # the PROJECT loop, so isolate SI exactly like omega above.
    monkeypatch.setattr(continuity_module, "_si_queue_starvation",
                        lambda workspace="": None)
    cfg = _cycle_config(tmp_path)
    brain = CycleBrain(Path(cfg.project.workspace), Path(cfg.project.tools_dir))
    brain.state.project["history"] = [
        "Step 1 [EXPERIMENT]: EXPERIMENT: exp_signal -> "
        "SUCCESS: EXPERIMENT 'exp_signal' ran (saved as paper/experiments/exp_signal.py). "
        # A recordable measurement is required since 2026-07-31: no
        # claim AND no number must not latch RECORD (it walled
        # EXPERIMENT forever, live).
        "STDOUT: signal_mean=0.83\n"
        "RESULT_REF: paper/figures/exp_signal_result.json.\n"
        "[OUTCOME]: EXPERIMENT_RAN",
    ]
    brain.architect_replies = [
        "\n".join([
            "OBSERVATION: The experiment result must be recorded.",
            "HYPOTHESIS: Recording it will preserve the evidence.",
            "KNOWN FACTS: exp_signal ran.",
            "BLOCKER: Evidence is not attached to a claim.",
            "CANDIDATE ACTIONS: RECORD the result.",
            "EXPECTED OUTCOME: claim evidence is attached.",
            "FINAL COMMAND: READ: demo.py",
        ])
    ]
    Path(cfg.project.workspace, "roadmap.txt").write_text(
        "# ROADMAP\n[ ] Step 1: Record experiment result\n",
        encoding="utf-8",
    )
    sub = dream_module.Subconscious(brain, cfg=cfg)

    sub._advance_project()

    assert brain.prompts
    assert "ACTIVE OBLIGATION: RECORD EXPERIMENT RESULT" in brain.prompts[0]
    assert "Required next move: HYPOTHESIZE:" in brain.prompts[0]
    # the obligation now carries the experiment and its actual number
    assert "Experiment: exp_signal" in brain.prompts[0]
    assert "signal_mean=0.83" in brain.prompts[0]


def test_cite_research_obligation_suppresses_hobby_roll(tmp_path, monkeypatch):
    monkeypatch.setattr(dream_module, "HAS_OMEGA", False)
    # B4 starvation (empty SI queue -> mode=self_improve) reshapes
    # the architect into the engineer's room; these tests exercise
    # the PROJECT loop, so isolate SI exactly like omega above.
    monkeypatch.setattr(continuity_module, "_si_queue_starvation",
                        lambda workspace="": None)
    monkeypatch.setattr(dream_module.random, "random", lambda: 0.0)
    cfg = _cycle_config(tmp_path)
    brain = CycleBrain(Path(cfg.project.workspace), Path(cfg.project.tools_dir))
    paper_dir = Path(cfg.project.workspace) / "paper"
    paper_dir.mkdir(parents=True, exist_ok=True)
    (paper_dir / "claims.json").write_text(
        '{"claims":[{"id":"C1","text":"signal rises","status":"hypothesis","evidence":[]}]}',
        encoding="utf-8",
    )
    brain.state.project["history"] = [
        "Step 1 [RESEARCH]: RESEARCH: signal literature -> "
        "[Signal paper]: useful result - https://example.test/paper"
    ]
    sub = dream_module.Subconscious(brain, cfg=cfg)
    called = {"advance": 0, "hobby": 0}

    def advance():
        called["advance"] += 1
        return "advanced citation"

    def hobby():
        called["hobby"] += 1
        return "wandered"

    sub._advance_project = advance
    sub._pursue_hobby = hobby

    result = sub._dream_batch()

    assert result == "advanced citation"
    assert called == {"advance": 1, "hobby": 0}


def test_gather_evidence_obligation_suppresses_hobby_roll(tmp_path, monkeypatch):
    monkeypatch.setattr(dream_module, "HAS_OMEGA", False)
    # B4 starvation (empty SI queue -> mode=self_improve) reshapes
    # the architect into the engineer's room; these tests exercise
    # the PROJECT loop, so isolate SI exactly like omega above.
    monkeypatch.setattr(continuity_module, "_si_queue_starvation",
                        lambda workspace="": None)
    monkeypatch.setattr(dream_module.random, "random", lambda: 0.0)
    cfg = _cycle_config(tmp_path)
    brain = CycleBrain(Path(cfg.project.workspace), Path(cfg.project.tools_dir))
    paper_dir = Path(cfg.project.workspace) / "paper"
    paper_dir.mkdir(parents=True, exist_ok=True)
    (paper_dir / "claims.json").write_text(
        '{"claims":[{"id":"C1","text":"signal rises","status":"hypothesis","evidence":[]}]}',
        encoding="utf-8",
    )
    sub = dream_module.Subconscious(brain, cfg=cfg)
    called = {"advance": 0, "hobby": 0}

    def advance():
        called["advance"] += 1
        return "advanced evidence"

    def hobby():
        called["hobby"] += 1
        return "wandered"

    sub._advance_project = advance
    sub._pursue_hobby = hobby

    result = sub._dream_batch()

    assert result == "advanced evidence"
    assert called == {"advance": 1, "hobby": 0}


def test_research_action_advances_project_and_records_literature_outcome(tmp_path, monkeypatch):
    monkeypatch.setattr(dream_module, "HAS_OMEGA", False)
    # Research is request-gated now (research_request.py,
    # 2026-08-10); this test predates the gate and exercises the
    # RESEARCH outcome path itself, so model the knob being off.
    monkeypatch.setattr(research_request_module, "gated",
                        lambda: False)
    # B4 starvation (empty SI queue -> mode=self_improve) reshapes
    # the architect into the engineer's room; these tests exercise
    # the PROJECT loop, so isolate SI exactly like omega above.
    monkeypatch.setattr(continuity_module, "_si_queue_starvation",
                        lambda workspace="": None)
    cfg = _cycle_config(tmp_path)
    brain = CycleBrain(Path(cfg.project.workspace), Path(cfg.project.tools_dir))
    brain.architect_replies = [
        "\n".join([
            "OBSERVATION: The claim needs external grounding.",
            "HYPOTHESIS: Literature can ground it.",
            "KNOWN FACTS: The paper has an open claim.",
            "BLOCKER: No citation yet.",
            "CANDIDATE ACTIONS: RESEARCH the claim.",
            "EXPECTED OUTCOME: A source appears for citation.",
            "FINAL COMMAND: RESEARCH: topology attention",
        ])
    ]
    Path(cfg.project.workspace, "roadmap.txt").write_text(
        "# ROADMAP\n[ ] Step 1: Find literature\n",
        encoding="utf-8",
    )
    sub = dream_module.Subconscious(brain, cfg=cfg)

    result = sub._advance_project()

    assert "[Paper title]: Useful literature result for topology attention" in result
    assert brain.state.project["step"] == 2
    assert any("[OUTCOME]: LITERATURE_FOUND" in item for item in brain.state.project["history"])
    assert sub.goal_stack.data["recent_outcomes"][-1]["label"] == "LITERATURE_FOUND"


def test_continuity_status_output_is_preserved_in_project_history(tmp_path, monkeypatch):
    monkeypatch.setattr(dream_module, "HAS_OMEGA", False)
    # B4 starvation (empty SI queue -> mode=self_improve) reshapes
    # the architect into the engineer's room; these tests exercise
    # the PROJECT loop, so isolate SI exactly like omega above.
    monkeypatch.setattr(continuity_module, "_si_queue_starvation",
                        lambda workspace="": None)
    cfg = _cycle_config(tmp_path)
    brain = CycleBrain(Path(cfg.project.workspace), Path(cfg.project.tools_dir))
    long_tail = " ".join(f"detail{i}" for i in range(120))
    brain.architect_replies = [
        "\n".join([
            "OBSERVATION: Need the continuity status.",
            "HYPOTHESIS: Reading continuity preserves the next obligation.",
            "KNOWN FACTS: A diagnostic is available.",
            "BLOCKER: None.",
            "CANDIDATE ACTIONS: CONTINUITY status.",
            "EXPECTED OUTCOME: The active obligation remains visible.",
            "FINAL COMMAND: CONTINUITY: status",
        ])
    ]
    Path(cfg.project.workspace, "roadmap.txt").write_text(
        "# ROADMAP\n[ ] Step 1: Inspect continuity\n",
        encoding="utf-8",
    )
    sub = dream_module.Subconscious(brain, cfg=cfg)

    def fake_execute(command):
        assert command == "CONTINUITY: status"
        return (
            "SUCCESS: CONTINUITY STATUS\n"
            "ACTIVE OBLIGATION: VERIFY CLAIM\n"
            "Required next move: VERIFY: C1\n"
            f"{long_tail}"
        )

    sub._execute_command_chain = fake_execute

    sub._advance_project()

    history = "\n".join(brain.state.project["history"])
    assert "ACTIVE OBLIGATION: VERIFY CLAIM" in history
    assert "Required next move: VERIFY: C1" in history
    assert "detail119" in history
