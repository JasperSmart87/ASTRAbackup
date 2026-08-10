import json
from types import SimpleNamespace

from omega_bridge import OmegaBridge


class _State:
    def __init__(self, history):
        self.project = {
            "title": "Continuity Enforcement",
            "step": 4,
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
            self.project["active"] = bool(active)


def _write_claims(workspace, claims):
    paper_dir = workspace / "paper"
    paper_dir.mkdir(parents=True, exist_ok=True)
    (paper_dir / "claims.json").write_text(
        json.dumps({
            "question": "continuity",
            "hypothesis": "",
            "sections": {},
            "claims": claims,
            "limitations": [],
            "meta": {},
        }),
        encoding="utf-8",
    )


def _bridge(tmp_path, history, claims):
    _write_claims(tmp_path, claims)
    sub = SimpleNamespace()
    sub.brain = SimpleNamespace(
        artificer=SimpleNamespace(workspace=str(tmp_path)),
        state=_State(history),
    )
    return OmegaBridge(subconscious=sub, omega=SimpleNamespace())


def test_continuity_verify_obligation_autoruns_verify(tmp_path):
    bridge = _bridge(
        tmp_path,
        ["Step 3 [RECORD]: RECORD: C1 | result | experiment -> SUCCESS"],
        [{
            "id": "C1",
            "text": "signal rises",
            "status": "hypothesis",
            "confidence": 0.7,
            "evidence": [{"kind": "experiment", "ref": "result"}],
        }],
    )
    calls = []

    def original(command):
        calls.append(command)
        return "SUCCESS: verified C1 -> supported"

    result = bridge._enforce_then_execute(original, "READ: notes.txt")

    assert calls == ["VERIFY: C1"]
    assert "BRIDGE OVERRIDE" in result
    assert "active continuity obligation 'verify_claim'" in result
    history = bridge.sub.brain.state.load_project()["history"]
    assert any("[REJECTED / CONTINUITY]" in item for item in history)


def test_continuity_record_obligation_blocks_without_fabricating_result(tmp_path):
    bridge = _bridge(
        tmp_path,
        [
            "Step 3 [EXPERIMENT]: EXPERIMENT: exp_c1_signal -> "
            "SUCCESS: EXPERIMENT 'exp_c1_signal' ran.\n[OUTCOME]: EXPERIMENT_RAN"
        ],
        [{
            "id": "C1",
            "text": "signal rises",
            "status": "hypothesis",
            "confidence": 0.3,
            "evidence": [],
        }],
    )
    calls = []

    def original(command):
        calls.append(command)
        return "SHOULD NOT RUN"

    result = bridge._enforce_then_execute(original, "READ: unrelated.py")

    assert calls == []
    assert "requires: RECORD: C1 | actual result from latest experiment | experiment" in result
    assert "No substitute command was executed" in result
    history = bridge.sub.brain.state.load_project()["history"]
    assert any("[REJECTED / CONTINUITY]" in item for item in history)


def test_record_obligation_without_claim_allows_hypothesis_creation(tmp_path):
    bridge = _bridge(
        tmp_path,
        [
            "Step 3 [EXPERIMENT]: EXPERIMENT: exp_signal -> "
            "SUCCESS: EXPERIMENT 'exp_signal' ran.\n[OUTCOME]: EXPERIMENT_RAN"
        ],
        [],
    )
    calls = []

    def original(command):
        calls.append(command)
        return "SUCCESS: registered hypothesis C1."

    result = bridge._enforce_then_execute(
        original,
        "HYPOTHESIZE: The exp_signal result shows a measurable signal increase.",
    )

    assert calls == ["HYPOTHESIZE: The exp_signal result shows a measurable signal increase."]
    assert result.startswith("SUCCESS: registered hypothesis")


def test_record_obligation_without_claim_blocks_unrelated_read_with_hypothesis_target(tmp_path):
    bridge = _bridge(
        tmp_path,
        [
            "Step 3 [EXPERIMENT]: EXPERIMENT: exp_signal -> "
            "SUCCESS: EXPERIMENT 'exp_signal' ran.\n"
            "STDOUT:\nmean=0.42\n[OUTCOME]: EXPERIMENT_RAN"
        ],
        [],
    )
    calls = []

    def original(command):
        calls.append(command)
        return "SHOULD NOT RUN"

    result = bridge._enforce_then_execute(original, "READ: unrelated.py")

    assert calls == []
    assert "active continuity obligation 'record_experiment'" in result
    assert "requires: HYPOTHESIZE:" in result
    assert "mean=0.42" in result


def test_continuity_record_obligation_rejection_uses_result_hint(tmp_path):
    bridge = _bridge(
        tmp_path,
        [
            "Step 3 [EXPERIMENT]: EXPERIMENT: exp_c1_signal -> "
            "SUCCESS: EXPERIMENT 'exp_c1_signal' ran. RESULT_REF: paper/figures/exp_c1_signal.json.\n"
            "=== RUN paper/experiments/exp_c1_signal.py -> SUCCESS (rc=0) ===\n"
            "STDOUT:\nmean=0.42\n"
            "[OUTCOME]: EXPERIMENT_RAN"
        ],
        [{
            "id": "C1",
            "text": "signal rises",
            "status": "hypothesis",
            "confidence": 0.3,
            "evidence": [],
        }],
    )
    calls = []

    def original(command):
        calls.append(command)
        return "SHOULD NOT RUN"

    result = bridge._enforce_then_execute(original, "READ: unrelated.py")

    assert calls == []
    assert "requires: RECORD: C1 | mean=0.42 | experiment" in result


def test_continuity_record_obligation_allows_read_of_result_ref(tmp_path):
    bridge = _bridge(
        tmp_path,
        [
            "Step 3 [EXPERIMENT]: EXPERIMENT: exp_signal -> "
            "SUCCESS: EXPERIMENT 'exp_signal' ran. "
            "RESULT_REF: paper/figures/exp_signal_result.json.\n"
            "[OUTCOME]: EXPERIMENT_RAN"
        ],
        [{
            "id": "C1",
            "text": "signal rises",
            "status": "hypothesis",
            "confidence": 0.3,
            "evidence": [],
        }],
    )
    calls = []

    def original(command):
        calls.append(command)
        return "SUCCESS: read result data"

    result = bridge._enforce_then_execute(
        original,
        "READ: paper/figures/exp_signal_result.json",
    )

    assert calls == ["READ: paper/figures/exp_signal_result.json"]
    assert result == "SUCCESS: read result data"
    history = bridge.sub.brain.state.load_project()["history"]
    assert not any("[REJECTED / CONTINUITY]" in item for item in history)


def test_continuity_status_allowed_during_record_obligation(tmp_path):
    bridge = _bridge(
        tmp_path,
        [
            "Step 3 [EXPERIMENT]: EXPERIMENT: exp_signal -> "
            "SUCCESS: EXPERIMENT 'exp_signal' ran.\n[OUTCOME]: EXPERIMENT_RAN"
        ],
        [{
            "id": "C1",
            "text": "signal rises",
            "status": "hypothesis",
            "confidence": 0.3,
            "evidence": [],
        }],
    )
    calls = []

    def original(command):
        calls.append(command)
        return "SUCCESS: CONTINUITY STATUS\nACTIVE OBLIGATION: RECORD EXPERIMENT RESULT"

    result = bridge._enforce_then_execute(original, "CONTINUITY: status")

    assert calls == ["CONTINUITY: status"]
    assert result.startswith("SUCCESS: CONTINUITY STATUS")
    history = bridge.sub.brain.state.load_project()["history"]
    assert not any("[REJECTED / CONTINUITY]" in item for item in history)


def test_continuity_record_obligation_allows_record(tmp_path):
    bridge = _bridge(
        tmp_path,
        [
            "Step 3 [EXPERIMENT]: EXPERIMENT: exp_signal -> "
            "SUCCESS: EXPERIMENT 'exp_signal' ran.\n[OUTCOME]: EXPERIMENT_RAN"
        ],
        [{
            "id": "C1",
            "text": "signal rises",
            "status": "hypothesis",
            "confidence": 0.3,
            "evidence": [],
        }],
    )
    calls = []

    def original(command):
        calls.append(command)
        return "SUCCESS: recorded experiment evidence on C1"

    result = bridge._enforce_then_execute(
        original,
        "RECORD: C1 | signal rose in the saved result | experiment",
    )

    assert calls == ["RECORD: C1 | signal rose in the saved result | experiment"]
    assert result == "SUCCESS: recorded experiment evidence on C1"


def test_continuity_record_obligation_rejects_placeholder_record(tmp_path):
    bridge = _bridge(
        tmp_path,
        [
            "Step 3 [EXPERIMENT]: EXPERIMENT: exp_signal -> "
            "SUCCESS: EXPERIMENT 'exp_signal' ran.\n[OUTCOME]: EXPERIMENT_RAN"
        ],
        [{
            "id": "C1",
            "text": "signal rises",
            "status": "hypothesis",
            "confidence": 0.3,
            "evidence": [],
        }],
    )
    calls = []

    def original(command):
        calls.append(command)
        return "SHOULD NOT RUN"

    result = bridge._enforce_then_execute(
        original,
        "RECORD: C1 | actual result from latest experiment | experiment",
    )

    assert calls == []
    assert "placeholder evidence is not durable research progress" in result
    history = bridge.sub.brain.state.load_project()["history"]
    assert any("[REJECTED / CONTINUITY]" in item for item in history)


def test_continuity_cite_obligation_blocks_without_fabricating_source(tmp_path):
    bridge = _bridge(
        tmp_path,
        [
            "Step 3 [RESEARCH]: RESEARCH: signal literature -> "
            "SUCCESS: Web results\n1. Signal paper - https://example.test/paper"
        ],
        [{
            "id": "C1",
            "text": "signal rises",
            "status": "hypothesis",
            "confidence": 0.3,
            "evidence": [],
        }],
    )
    calls = []

    def original(command):
        calls.append(command)
        return "SHOULD NOT RUN"

    result = bridge._enforce_then_execute(original, "READ: unrelated.py")

    assert calls == []
    assert "active continuity obligation 'cite_research'" in result
    assert "requires: CITE: C1 | Signal paper - https://example.test/paper" in result
    assert "No substitute command was executed" in result


def test_cite_obligation_without_claim_allows_hypothesis_creation(tmp_path):
    bridge = _bridge(
        tmp_path,
        [
            "Step 3 [RESEARCH]: RESEARCH: signal literature -> "
            "Signal paper - https://example.test/paper"
        ],
        [],
    )
    calls = []

    def original(command):
        calls.append(command)
        return "SUCCESS: registered hypothesis C1."

    result = bridge._enforce_then_execute(
        original,
        "HYPOTHESIZE: Signal paper supports a measurable signal increase claim.",
    )

    assert calls == ["HYPOTHESIZE: Signal paper supports a measurable signal increase claim."]
    assert result.startswith("SUCCESS: registered hypothesis")


def test_cite_obligation_without_claim_blocks_unrelated_read_with_hypothesis_target(tmp_path):
    bridge = _bridge(
        tmp_path,
        [
            "Step 3 [RESEARCH]: RESEARCH: signal literature -> "
            "Signal paper - https://example.test/paper"
        ],
        [],
    )
    calls = []

    def original(command):
        calls.append(command)
        return "SHOULD NOT RUN"

    result = bridge._enforce_then_execute(original, "READ: unrelated.py")

    assert calls == []
    assert "active continuity obligation 'cite_research'" in result
    assert "requires: HYPOTHESIZE:" in result
    assert "Signal paper" in result


def test_continuity_cite_obligation_allows_cite(tmp_path):
    bridge = _bridge(
        tmp_path,
        [
            "Step 3 [RESEARCH]: RESEARCH: signal literature -> "
            "SUCCESS: Web results\n1. Signal paper - https://example.test/paper"
        ],
        [{
            "id": "C1",
            "text": "signal rises",
            "status": "hypothesis",
            "confidence": 0.3,
            "evidence": [],
        }],
    )
    calls = []

    def original(command):
        calls.append(command)
        return "SUCCESS: cited 'Signal paper' on C1."

    result = bridge._enforce_then_execute(
        original,
        "CITE: C1 | Signal paper - https://example.test/paper",
    )

    assert calls == ["CITE: C1 | Signal paper - https://example.test/paper"]
    assert result == "SUCCESS: cited 'Signal paper' on C1."


def test_continuity_cite_obligation_rejects_placeholder_cite(tmp_path):
    bridge = _bridge(
        tmp_path,
        [
            "Step 3 [RESEARCH]: RESEARCH: signal literature -> "
            "SUCCESS: Web results\n1. Signal paper - https://example.test/paper"
        ],
        [{
            "id": "C1",
            "text": "signal rises",
            "status": "hypothesis",
            "confidence": 0.3,
            "evidence": [],
        }],
    )
    calls = []

    def original(command):
        calls.append(command)
        return "SHOULD NOT RUN"

    result = bridge._enforce_then_execute(
        original,
        "CITE: C1 | actual source or finding from latest research",
    )

    assert calls == []
    assert "placeholder evidence is not durable research progress" in result
    assert "Signal paper - https://example.test/paper" in result


def test_continuity_gather_evidence_obligation_blocks_unrelated_read(tmp_path):
    bridge = _bridge(
        tmp_path,
        [],
        [{
            "id": "C1",
            "text": "signal rises",
            "status": "hypothesis",
            "confidence": 0.3,
            "evidence": [],
        }],
    )
    calls = []

    def original(command):
        calls.append(command)
        return "SHOULD NOT RUN"

    result = bridge._enforce_then_execute(original, "READ: unrelated.py")

    assert calls == []
    assert "active continuity obligation 'gather_evidence'" in result
    # Run 46 (Bug P): the required move is now claim-only, no title mashup.
    assert "RESEARCH: signal rises" in result


def test_continuity_gather_evidence_obligation_allows_research(tmp_path):
    bridge = _bridge(
        tmp_path,
        [],
        [{
            "id": "C1",
            "text": "signal rises",
            "status": "hypothesis",
            "confidence": 0.3,
            "evidence": [],
        }],
    )
    calls = []

    def original(command):
        calls.append(command)
        return "SUCCESS: Web results\n1. Signal paper"

    result = bridge._enforce_then_execute(
        original,
        "RESEARCH: signal rises",
    )

    assert calls == ["RESEARCH: signal rises"]
    assert result.startswith("SUCCESS: Web results")


def test_uncertain_claim_with_evidence_blocks_repeat_verify(tmp_path):
    bridge = _bridge(
        tmp_path,
        [],
        [{
            "id": "C1",
            "text": "signal rises",
            "status": "uncertain",
            "confidence": 0.52,
            "evidence": [{"kind": "literature", "ref": "mixed source"}],
        }],
    )
    calls = []

    def original(command):
        calls.append(command)
        return "SHOULD NOT RUN"

    result = bridge._enforce_then_execute(original, "VERIFY: C1")

    assert calls == []
    assert "active continuity obligation 'gather_evidence'" in result
    # Run 46 (Bug P): claim-only query, no project-title contamination.
    assert "requires: RESEARCH: additional evidence for signal rises" in result


def test_continuity_repair_obligation_allows_read_of_failing_file(tmp_path):
    bridge = _bridge(
        tmp_path,
        [
            "Step 4 [EXPERIMENT]: EXPERIMENT: exp_demo -> "
            "ERROR: failed\nDEBUG OUTPUT:\nException : RuntimeError: boom\n"
            "File      : paper/experiments/exp_demo.py\n[OUTCOME]: RUNTIME_FAILED"
        ],
        [],
    )
    calls = []

    def original(command):
        calls.append(command)
        return "SUCCESS: source shown"

    result = bridge._enforce_then_execute(original, "READ: exp_demo.py")

    assert calls == ["READ: exp_demo.py"]
    assert result == "SUCCESS: source shown"


def test_continuity_repair_obligation_blocks_unrelated_read(tmp_path):
    # Ticket 4: repair obligation only for forged instruments.
    tools = tmp_path / "astra_tools"
    tools.mkdir(parents=True, exist_ok=True)
    (tools / "fractals.py").write_text("raise RuntimeError('boom')\n", encoding="utf-8")
    bridge = _bridge(
        tmp_path,
        [
            "Step 4 [EXPERIMENT]: EXPERIMENT: tool_probe -> "
            "ERROR: failed\nDEBUG OUTPUT:\nException : RuntimeError: boom\n"
            "File      : astra_tools/fractals.py\n[OUTCOME]: RUNTIME_FAILED"
        ],
        [],
    )
    calls = []

    def original(command):
        calls.append(command)
        return "SHOULD NOT RUN"

    result = bridge._enforce_then_execute(original, "READ: other.py")

    assert calls == []
    assert "active continuity obligation 'repair'" in result
    assert "PATCH:" in result and "fractals.py" in result


