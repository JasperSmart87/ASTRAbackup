from types import SimpleNamespace

from omega_bridge import OmegaBridge


class _State:
    def __init__(self, history):
        self.project = {
            "title": "Repair Target Project",
            "step": 1,
            "history": list(history),
            "active": True,
        }

    def load_project(self):
        return dict(self.project)

    def save_project(self, title=None, step=None, history=None, active=None):
        if title is not None:
            self.project["title"] = title
        if step is not None:
            self.project["step"] = step
        if history is not None:
            self.project["history"] = list(history)
        if active is not None:
            self.project["active"] = active


class _Vessel:
    def __init__(self):
        self.memories = []

    def add_memory(self, content, source="System", status="TRUE", **kwargs):
        self.memories.append((content, source, status, kwargs))
        return f"m{len(self.memories)}"


def _bridge(history=None, workspace="astra_workspace"):
    sub = SimpleNamespace()
    sub.brain = SimpleNamespace(
        artificer=SimpleNamespace(workspace=workspace),
        state=_State(history or []),
        vessel=_Vessel(),
    )
    bridge = OmegaBridge(subconscious=sub, omega=SimpleNamespace())
    bridge._paper_growing = lambda: False
    bridge._roadmap_fully_ticked = lambda: False
    bridge._oracle_bored = lambda: 0.0
    # omega_bridge.py:1780 calls this as _inquiry_exhausted(project=...)
    # (signature at omega_bridge.py:1409 gained `project=None`). A bare
    # `lambda: False` stub raises TypeError there and killed 7 tests.
    bridge._inquiry_exhausted = lambda **_kw: False
    return bridge


def test_repairable_experiment_failure_defers_stagnation_rotation():
    bridge = _bridge()
    history = [f"Step 1 [READ]: noop {i}" for i in range(9)]
    history.append(
        "Step 1 [EXPERIMENT]: EXPERIMENT: exp_demo -> "
        "ERROR: EXPERIMENT 'exp_demo' failed (attempt 1/2).\n"
        "RUN OUTPUT:\nTraceback (most recent call last):\nAttributeError: nope\n"
        "DEBUG OUTPUT:\nException : AttributeError: nope"
    )

    assert bridge._step_stagnant(history)
    assert bridge._recent_repairable_experiment(history)


def test_placeholder_experiment_failure_does_not_defer_stagnation_rotation():
    bridge = _bridge()
    history = [f"Step 1 [READ]: noop {i}" for i in range(9)]
    history.append(
        "Step 1 [EXPERIMENT]: EXPERIMENT: exp_demo -> "
        "ERROR: EXPERIMENT body is empty or only placeholder text."
    )

    assert bridge._step_stagnant(history)
    assert not bridge._recent_repairable_experiment(history)


def test_recent_repairable_experiment_failure_blocks_completion_rotation(tmp_path):
    history = [f"Step 1 [READ]: noop {i}" for i in range(9)]
    history.append(
        "Step 1 [EXPERIMENT]: EXPERIMENT: exp_demo -> "
        "ERROR: EXPERIMENT 'exp_demo' failed (attempt 1/2).\n"
        "RUN OUTPUT:\nTraceback (most recent call last):\n"
        "  File \"exp_demo.py\", line 1, in <module>\n"
        "RuntimeError: boom\n"
        "DEBUG OUTPUT:\nDEBUG ANALYSIS\n  Exception : RuntimeError: boom"
    )
    bridge = _bridge(history, workspace=str(tmp_path))

    bridge._check_project_completion(bridge.sub.brain.state)

    project = bridge.sub.brain.state.load_project()
    assert project["title"] == "Repair Target Project"
    assert project["active"] is True


def test_old_repairable_experiment_failure_can_rotate_after_window(tmp_path):
    history = [
        "Step 1 [EXPERIMENT]: EXPERIMENT: exp_demo -> "
        "ERROR: EXPERIMENT 'exp_demo' failed (attempt 1/2).\n"
        "RUN OUTPUT:\nTraceback (most recent call last):\n"
        "  File \"exp_demo.py\", line 1, in <module>\n"
        "RuntimeError: boom\n"
        "DEBUG OUTPUT:\nDEBUG ANALYSIS\n  Exception : RuntimeError: boom"
    ]
    history.extend(f"Step 1 [READ]: noop {i}" for i in range(13))
    bridge = _bridge(history, workspace=str(tmp_path))

    bridge._check_project_completion(bridge.sub.brain.state)

    project = bridge.sub.brain.state.load_project()
    assert project["title"] == "None"
    assert project["active"] is False


def test_unrecorded_successful_experiment_blocks_completion_rotation(tmp_path):
    history = [
        "Step 1 [EXPERIMENT]: EXPERIMENT: exp_signal -> "
        "SUCCESS: EXPERIMENT 'exp_signal' ran (saved as paper/experiments/exp_signal.py). "
        "RESULT_REF: paper/figures/exp_signal_result.json.\n"
        "[OUTCOME]: EXPERIMENT_RAN"
    ]
    history.extend(f"Step 1 [READ]: noop {i}" for i in range(13))
    bridge = _bridge(history, workspace=str(tmp_path))

    bridge._check_project_completion(bridge.sub.brain.state)

    project = bridge.sub.brain.state.load_project()
    assert project["title"] == "Repair Target Project"
    assert project["active"] is True


def test_uncited_successful_research_blocks_completion_rotation(tmp_path):
    history = [
        "Step 1 [RESEARCH]: RESEARCH: signal literature -> "
        "SUCCESS: Web results\n1. Signal paper - https://example.test/paper"
    ]
    history.extend(f"Step 1 [READ]: noop {i}" for i in range(13))
    paper_dir = tmp_path / "paper"
    paper_dir.mkdir()
    (paper_dir / "claims.json").write_text(
        '{"claims":[{"id":"C1","text":"signal rises","status":"hypothesis","evidence":[]}]}',
        encoding="utf-8",
    )
    bridge = _bridge(history, workspace=str(tmp_path))

    bridge._check_project_completion(bridge.sub.brain.state)

    project = bridge.sub.brain.state.load_project()
    assert project["title"] == "Repair Target Project"
    assert project["active"] is True


def test_open_claim_without_evidence_blocks_completion_rotation(tmp_path):
    history = [f"Step 1 [READ]: noop {i}" for i in range(13)]
    paper_dir = tmp_path / "paper"
    paper_dir.mkdir()
    (paper_dir / "claims.json").write_text(
        '{"claims":[{"id":"C1","text":"signal rises","status":"hypothesis","evidence":[]}]}',
        encoding="utf-8",
    )
    bridge = _bridge(history, workspace=str(tmp_path))

    bridge._check_project_completion(bridge.sub.brain.state)

    project = bridge.sub.brain.state.load_project()
    assert project["title"] == "Repair Target Project"
    assert project["active"] is True


def test_recorded_successful_experiment_can_rotate_if_stagnant(tmp_path):
    history = [
        "Step 1 [EXPERIMENT]: EXPERIMENT: exp_signal -> "
        "SUCCESS: EXPERIMENT 'exp_signal' ran (saved as paper/experiments/exp_signal.py). "
        "RESULT_REF: paper/figures/exp_signal_result.json.\n"
        "[OUTCOME]: EXPERIMENT_RAN",
        "Step 1 [RECORD]: RECORD: C1 | signal rose | experiment -> "
        "SUCCESS: recorded experiment evidence on C1.",
    ]
    history.extend(f"Step 1 [READ]: noop {i}" for i in range(13))
    bridge = _bridge(history, workspace=str(tmp_path))

    bridge._check_project_completion(bridge.sub.brain.state)

    project = bridge.sub.brain.state.load_project()
    assert project["title"] == "None"
    assert project["active"] is False


def test_experiment_failure_injects_debug_nudge_and_repair_snapshot(tmp_path):
    # Ticket 4: REPAIR TARGET snapshot only for forged instruments.
    tools = tmp_path / "astra_tools"
    tools.mkdir(parents=True, exist_ok=True)
    (tools / "fractals.py").write_text("raise RuntimeError('boom')\n", encoding="utf-8")
    history = [
        "Step 1 [EXPERIMENT]: EXPERIMENT: tool_probe -> "
        "ERROR: EXPERIMENT 'tool_probe' failed (attempt 1/2).\n"
        "RUN OUTPUT:\nTraceback (most recent call last):\n"
        "  File \"astra_tools/fractals.py\", line 9, in <module>\n"
        "    raise RuntimeError('boom')\n"
        "RuntimeError: boom\n"
        "DEBUG OUTPUT:\nDEBUG ANALYSIS\n"
        "  Exception : RuntimeError: boom\n"
        "  File      : astra_tools/fractals.py\n"
        "  Line      : 9\n"
        "  Source    : raise RuntimeError('boom')"
    ]
    bridge = _bridge(history, workspace=str(tmp_path))

    bridge._inject_debug_nudge(bridge.sub.brain.state)
    bridge._inject_repair_snapshot(bridge.sub.brain.state, history[-1])

    updated = bridge.sub.brain.state.load_project()["history"]
    assert any(
        "[CRITICAL OVERRIDE / DEBUG]" in item and "fractals.py" in item
        for item in updated
    ) or any("DEBUG" in item and "fractals.py" in item for item in updated)
    assert any(
        "[REPAIR TARGET]" in item and "RuntimeError: boom" in item
        for item in updated
    )


def test_conclusion_from_history_picks_substantive_finding_over_noise():
    # The rotated title is remembered WITH a conclusion; the distiller must skip [READ]
    # noise and surface the real finding (2026-07-14, title->memory not title->value).
    history = [f"Step 1 [READ]: noop {i}" for i in range(5)]
    history.append(
        "Step 1 [RECORD]: RECORD: C1 | signal rose 12% under shuffle | experiment -> "
        "SUCCESS: recorded evidence on C1."
    )
    history.append("Step 1 [READ]: noop trailing")
    c = OmegaBridge._conclusion_from_history(history)
    assert "C1" in c and "signal rose" in c
    assert "noop" not in c
    # empty history degrades gracefully, never raises
    assert OmegaBridge._conclusion_from_history([]).startswith("no substantive")


def test_stagnant_rotation_writes_conclusion_memory(tmp_path):
    history = [
        "Step 1 [EXPERIMENT]: EXPERIMENT: exp_signal -> "
        "SUCCESS: EXPERIMENT 'exp_signal' ran (saved as paper/experiments/exp_signal.py). "
        "RESULT_REF: paper/figures/exp_signal_result.json.\n"
        "[OUTCOME]: EXPERIMENT_RAN",
        "Step 1 [RECORD]: RECORD: C1 | signal rose | experiment -> "
        "SUCCESS: recorded experiment evidence on C1.",
    ]
    history.extend(f"Step 1 [READ]: noop {i}" for i in range(13))
    bridge = _bridge(history, workspace=str(tmp_path))

    bridge._check_project_completion(bridge.sub.brain.state)

    project = bridge.sub.brain.state.load_project()
    assert project["title"] == "None"  # it rotated
    mems = bridge.sub.brain.vessel.memories
    assert any("CONCLUDED INQUIRY" in m[0] and "Repair Target Project" in m[0] for m in mems), \
        "rotation must leave a conclusion-memory so the title is remembered, not lost"
    assert any("What it came to:" in m[0] for m in mems)


def test_undischargeable_obligation_releases_and_rotates(tmp_path):
    # The metaphor deadlock: gather_evidence blocked rotation for cycle after cycle while
    # the step counter sat frozen. After enough consecutive blocked cycles it must release.
    history = [f"Step 1 [RESEARCH]: RESEARCH: same query v{i} -> SUCCESS: web results"
               for i in range(13)]  # Run 51: clears newborn grace; pin tests streak release
    bridge = _bridge(history, workspace=str(tmp_path))
    bridge._active_continuity_obligation = lambda project: "gather_evidence"
    for _ in range(bridge._OBLIGATION_ESCAPE_STREAK + 2):          # simulate stuck cycles
        bridge._check_project_completion(bridge.sub.brain.state)
        if bridge.sub.brain.state.load_project()["title"] == "None":
            break
    project = bridge.sub.brain.state.load_project()
    assert project["title"] == "None", "a dead, undischargeable inquiry must be released"
    assert project["active"] is False
    assert any("CONCLUDED INQUIRY" in m[0] for m in bridge.sub.brain.vessel.memories)


def test_obligation_defers_on_a_single_cycle(tmp_path):
    # One blocked cycle is NOT a deadlock -- a legit RECORD/CITE obligation must still defer.
    history = ["Step 1 [EXPERIMENT]: exp ran -> SUCCESS RESULT_REF: r.json"]
    bridge = _bridge(history, workspace=str(tmp_path))
    bridge._active_continuity_obligation = lambda project: "record_experiment"
    bridge._check_project_completion(bridge.sub.brain.state)
    project = bridge.sub.brain.state.load_project()
    assert project["title"] == "Repair Target Project", "one cycle should still defer"
    assert project["active"] is True


def test_streak_resets_when_step_advances(tmp_path):
    # If the step counter moves, the obligation is being discharged -> streak resets, so a
    # progressing project is never force-rotated.
    bridge = _bridge(["Step 1 [READ]: noop"], workspace=str(tmp_path))
    bridge._active_continuity_obligation = lambda project: "gather_evidence"
    for i in range(bridge._OBLIGATION_ESCAPE_STREAK + 5):
        bridge.sub.brain.state.save_project(step=i)                # step advances each cycle
        bridge._check_project_completion(bridge.sub.brain.state)
        assert bridge.sub.brain.state.load_project()["title"] == "Repair Target Project"


def test_obligation_escape_kill_switch_off_keeps_deferring(tmp_path, monkeypatch):
    monkeypatch.setenv("ASTRA_OBLIGATION_ESCAPE", "0")
    history = ["Step 1 [RESEARCH]: RESEARCH: same query -> SUCCESS: web results"]
    bridge = _bridge(history, workspace=str(tmp_path))
    bridge._active_continuity_obligation = lambda project: "gather_evidence"
    for _ in range(bridge._OBLIGATION_ESCAPE_STREAK + 5):
        bridge._check_project_completion(bridge.sub.brain.state)
    project = bridge.sub.brain.state.load_project()
    assert project["title"] == "Repair Target Project", "kill-switch off => no escape"
