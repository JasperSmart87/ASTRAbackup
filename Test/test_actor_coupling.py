"""Phase 4 acceptance tests: the actor joint (Run 46, flag-gated).

Plan acceptance: '[ACTOR] candidates=3 chose #2 (predicted ...)'-style
selection; the chosen candidate is what executes; harness test with a
scripted monologue. Flag OFF must be a byte-identical no-op.
"""
import json
import os
from types import SimpleNamespace

import pytest

from critic import CriticPrediction
from dream import Subconscious


MONOLOGUE = """OBSERVATION: stuck on the same claim.
CANDIDATE ACTIONS:
1. RESEARCH: what is already known about X?
2. EXPERIMENT: exp_x.py | import numpy as np; print(np.mean([1,2,3]))
3. HYPOTHESIZE: X is invariant under Y.
EXPECTED OUTCOME: a number instead of another restatement.
FINAL COMMAND: RESEARCH: what is already known about X?
"""


class FakeCritic:
    """Deterministic critic: EXPERIMENT is known-great, RESEARCH known-poor.
    confidence=1.0 -> the actor's exploration noise is exactly zero."""
    last_context_key = "0|steady|low|nominal"
    def __init__(self):
        self.calls = []
    def predict(self, ctx, verb, quiet=False):
        self.calls.append(verb)
        table = {"EXPERIMENT": 0.9, "RESEARCH": 0.1, "HYPOTHESIZE": 0.2}
        return CriticPrediction(ctx or "?", verb, table.get(verb, 0.5), 1.0)


def _stub(critic):
    return SimpleNamespace(brain=SimpleNamespace(
        omega=SimpleNamespace(critic=critic)))


def test_flag_off_is_noop(monkeypatch):
    monkeypatch.setenv("ASTRA_ACTOR_COUPLING", "0")
    out = Subconscious._actor_select_command(
        _stub(FakeCritic()), MONOLOGUE, "RESEARCH: what is already known about X?")
    assert out == "RESEARCH: what is already known about X?"


def test_actor_picks_best_predicted_candidate(monkeypatch):
    monkeypatch.setenv("ASTRA_ACTOR_COUPLING", "1")
    fc = FakeCritic()
    out = Subconscious._actor_select_command(
        _stub(fc), MONOLOGUE, "RESEARCH: what is already known about X?")
    assert out.startswith("EXPERIMENT:")
    assert "EXPERIMENT" in fc.calls and "RESEARCH" in fc.calls


def test_actor_skips_without_candidates(monkeypatch):
    monkeypatch.setenv("ASTRA_ACTOR_COUPLING", "1")
    out = Subconscious._actor_select_command(
        _stub(FakeCritic()), "OBSERVATION: nothing.\nFINAL COMMAND: READ: x.py",
        "READ: x.py")
    assert out == "READ: x.py"


def test_actor_survives_missing_critic(monkeypatch):
    monkeypatch.setenv("ASTRA_ACTOR_COUPLING", "1")
    stub = SimpleNamespace(brain=SimpleNamespace(omega=None))
    out = Subconscious._actor_select_command(stub, MONOLOGUE, "READ: x.py")
    assert out == "READ: x.py"


def test_trust_ledger_line(tmp_path):
    tools = tmp_path / "tools"
    tools.mkdir()
    (tools / "self_mod_history.json").write_text(json.dumps(
        [{"delta": 0.01}, {"delta": 0.0}, {"delta": 0.2}, {"delta": -0.1}]))
    stub = SimpleNamespace(_root=str(tmp_path))
    line = Subconscious._trust_ledger_line(stub)
    assert "TRUST LEDGER: level 1" in line
    assert "3 verified" in line


def test_trust_ledger_line_absent_file_is_empty():
    stub = SimpleNamespace(_root="/nonexistent/nowhere")
    assert Subconscious._trust_ledger_line(stub) == ""


# --- Ticket 7 regression: brainstorm bullets must not beat FINAL COMMAND ---
MONOLOGUE_ILLEGAL = """OBSERVATION: claim C1 open, result ready.
CANDIDATE ACTIONS:
1. **RECORD:** C1 | box_dimension=1.5899 | sierpinski experiment
2. **EXPLORE:** quantum entanglement modeling in VR
3. **SYNTHESIZE:** biophilic VR research program
EXPECTED OUTCOME: claim updated.
FINAL COMMAND: RECORD: C1 | box_dimension=1.5899 | sierpinski experiment
"""


class ExplorePreferringCritic(FakeCritic):
    """Gives EXPLORE an absurdly high score so a missing filter would pick it."""
    def predict(self, ctx, verb, quiet=False):
        self.calls.append(verb)
        table = {
            "EXPLORE": 0.99,
            "RECORD": 0.35,
            "SYNTHESIZE": 0.40,
            "EXPERIMENT": 0.9,
            "RESEARCH": 0.1,
        }
        return CriticPrediction(ctx or "?", verb, table.get(verb, 0.5), 1.0)


def test_actor_never_picks_illegal_explore(monkeypatch):
    monkeypatch.setenv("ASTRA_ACTOR_COUPLING", "1")
    from command_model import KNOWN_VERBS
    fc = ExplorePreferringCritic()
    final = "RECORD: C1 | box_dimension=1.5899 | sierpinski experiment"
    out = Subconscious._actor_select_command(
        _stub(fc), MONOLOGUE_ILLEGAL, final)
    # Brief T7: real RECORD chosen; never EXPLORE (preflight-abort class)
    assert not out.upper().startswith("EXPLORE"), out
    assert out.upper().startswith("RECORD:"), out
    assert "EXPLORE" not in fc.calls
    verb = out.split(":", 1)[0].strip().upper()
    assert verb in KNOWN_VERBS, out



def test_actor_keeps_final_when_only_illegal_bullets(monkeypatch):
    monkeypatch.setenv("ASTRA_ACTOR_COUPLING", "1")
    mono = """CANDIDATE ACTIONS:
1. **EXPLORE:** something weird
2. **BRAINSTORM:** more nonsense
EXPECTED OUTCOME: nah
FINAL COMMAND: RECORD: C1 | result | exp
"""
    final = "RECORD: C1 | result | exp"
    out = Subconscious._actor_select_command(
        _stub(ExplorePreferringCritic()), mono, final)
    assert out.startswith("RECORD:"), out

