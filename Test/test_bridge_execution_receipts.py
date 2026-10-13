"""Exercise the installed bridge dispatcher with only inert, fixture executors."""
import json
import threading
from types import SimpleNamespace

import pytest

from omega_bridge import OmegaBridge


class State:
    def __init__(self, history=()):
        self.project = {"title": "Fixture", "step": 3, "history": list(history), "mode": "repair"}

    def load_project(self):
        return dict(self.project)

    def save_project(self, **updates):
        self.project.update(updates)


def installed_bridge(tmp_path, monkeypatch, executor, forbidden=()):
    state = State()
    bridge = OmegaBridge.__new__(OmegaBridge)
    bridge.sub = SimpleNamespace(_dream_batch=lambda: None,
        _execute_architect_command=executor,
        brain=SimpleNamespace(state=state, artificer=SimpleNamespace(workspace=str(tmp_path))))
    bridge._lock = threading.Lock()
    bridge._activated = False
    bridge.loom_period = bridge.cf_period = 1
    bridge._last_arc_context = "Fixture context"
    bridge.omega = SimpleNamespace(_last_advantage=0.5, _last_reward=0.8)
    bridge._enforce_continuity_obligation = lambda *args, **kwargs: None
    bridge._debug_escalation_target = lambda history: None
    bridge._currently_forbidden_verbs = lambda: set(forbidden)
    monkeypatch.setenv("ASTRA_CORPUS_HARVEST", "1")
    monkeypatch.setenv("ASTRA_CORPUS_ADV_MIN", "0.15")
    monkeypatch.setenv("ASTRA_CORPUS_PATH", str(tmp_path / "corpus.jsonl"))
    monkeypatch.setenv("ASTRA_CORPUS_VERB_GATE", "1")
    monkeypatch.setenv("ASTRA_CORPUS_VERBS", "EXPERIMENT,PATCH,FORGE,WRITE")
    bridge.activate()
    return bridge


def records(tmp_path):
    path = tmp_path / "corpus.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


def test_substitution_curates_actual_command_with_emission_provenance(tmp_path, monkeypatch):
    calls = []

    def executor(command):
        calls.append(command)
        return "SUCCESS: fixture artifact produced"

    bridge = installed_bridge(tmp_path, monkeypatch, executor, forbidden={"RESEARCH"})
    emitted = "RESEARCH: fixture.py | print(17)"
    result = bridge.sub._execute_architect_command(emitted)
    assert "BRIDGE OVERRIDE" in result
    assert calls == ["WRITE: fixture.py | print(17)"]
    assert bridge._last_arc_command == calls[0]
    bridge._harvest_corpus_arc(None, "Step 3 [RESEARCH]: " + emitted + " -> " + result,
                               bridge.sub.brain.state)
    [receipt] = records(tmp_path)
    assert receipt["final_command"] == calls[0]
    assert receipt["damaged"] == emitted
    assert receipt["healed_by"] == "omega_bridge"
    assert receipt["tags"] == ["bridge_substituted"]
    assert receipt["outcome"] == "SUCCESS: FIXTURE ARTIFACT PRODUCED"


def test_successful_substituted_debug_cannot_certify_original_write(tmp_path, monkeypatch):
    calls = []
    bridge = installed_bridge(tmp_path, monkeypatch,
        lambda command: calls.append(command) or "SUCCESS: fixture debug inspected", {"WRITE"})
    bridge._debug_escalation_target = lambda history: "fixture.py"
    (tmp_path / "fixture.py").write_text("print(17)\n", encoding="utf-8")
    emitted = "WRITE: fixture.py | print(99)"
    result = bridge.sub._execute_architect_command(emitted)
    assert calls == ["DEBUG: fixture.py"]
    bridge._harvest_corpus_arc(None, result, bridge.sub.brain.state)
    assert records(tmp_path) == []  # DEBUG is inspection, not artifact-producing training gold.


def test_blocked_dispatch_clears_previous_success_receipt(tmp_path, monkeypatch):
    calls = []
    bridge = installed_bridge(tmp_path, monkeypatch,
        lambda command: calls.append(command) or "SUCCESS: fixture artifact produced")
    bridge.sub._execute_architect_command("EXPERIMENT: fixture | print(17)")
    assert bridge._last_arc_command
    bridge._enforce_continuity_obligation = lambda *args, **kwargs: "[BRIDGE OVERRIDE: refused]"
    bridge.sub._execute_architect_command("EXPERIMENT: other | print(99)")
    assert calls == ["EXPERIMENT: fixture | print(17)"]
    assert bridge._last_arc_command == bridge._last_arc_result == ""
    bridge._harvest_corpus_arc(None, "SUCCESS: unrelated stale log", bridge.sub.brain.state)
    assert records(tmp_path) == []


def test_executor_exception_cannot_reuse_receipt(tmp_path, monkeypatch):
    def executor(command):
        if "other" in command:
            raise RuntimeError("fixture crash")
        return "SUCCESS: fixture artifact produced"

    bridge = installed_bridge(tmp_path, monkeypatch, executor)
    bridge.sub._execute_architect_command("EXPERIMENT: fixture | print(17)")
    with pytest.raises(RuntimeError, match="fixture crash"):
        bridge.sub._execute_architect_command("EXPERIMENT: other | print(99)")
    bridge._harvest_corpus_arc(None, "SUCCESS: unrelated stale log", bridge.sub.brain.state)
    assert records(tmp_path) == []


def test_failure_receipt_beats_stale_success_action_log(tmp_path, monkeypatch):
    bridge = installed_bridge(tmp_path, monkeypatch, lambda command: "ERROR: fixture failed")
    bridge.sub._execute_architect_command("EXPERIMENT: fixture | print(17)")
    bridge._harvest_corpus_arc(None, "SUCCESS: unrelated stale log", bridge.sub.brain.state)
    assert records(tmp_path) == []


def test_missing_executor_result_is_not_a_receipt(tmp_path, monkeypatch):
    bridge = installed_bridge(tmp_path, monkeypatch, lambda command: None)
    bridge.sub._execute_architect_command("EXPERIMENT: fixture | print(17)")
    bridge._harvest_corpus_arc(None, "SUCCESS: unrelated stale log", bridge.sub.brain.state)
    assert records(tmp_path) == []


def test_repeated_docs_remains_available_to_repair_api_guesses():
    bridge = OmegaBridge.__new__(OmegaBridge)
    bridge.curator = None
    state = State([f"Step {n} [DOCS]: DOCS: fixture.symbol -> SUCCESS" for n in range(5)])
    before = state.load_project()["history"]
    bridge._inject_variety_override(state)
    assert state.load_project()["history"] == before


def test_stdout_snapshot_does_not_claim_intended_result_was_verified():
    bridge = OmegaBridge.__new__(OmegaBridge)
    state = State(["Step 3 [RUN]: RUN: fixture.py -> SUCCESS\nSTDOUT:\nwrong=17"])
    bridge._inject_state_snapshot(state, state.load_project()["history"][-1])
    snapshot = state.load_project()["history"][0]
    assert "VISIBLE STDOUT" in snapshot
    assert "does not verify" in snapshot
    assert "working as intended" not in snapshot


def test_read_snapshot_reports_utf8_bytes():
    bridge = OmegaBridge.__new__(OmegaBridge)
    state = State(["Step 3 [READ]: READ: fixture.py -> SUCCESS. File Contents:\né"])
    bridge._inject_read_snapshot(state, state.load_project()["history"][-1])
    assert "1 line(s), 2 byte(s)" in state.load_project()["history"][0]
