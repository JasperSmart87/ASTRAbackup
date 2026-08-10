"""
Phase C: the Mirror self-portrait must reach the Architect prompt.

Verifies _inject_mirror_forecast (omega_bridge) renders ASTRA's own behavioural
posterior into the prompt history every 4 cycles, surfaces the Phase-B graded
self-surprise signal, and is a safe no-op when no self-prediction exists.

Constructs the bridge via __new__ to skip the heavy real __init__ (steering boot
etc.) — we only exercise the injection method, which needs self.omega.mirror and
the real _insert_non_action_entry.
"""
from __future__ import annotations
def _repo_root():
    """Repo root, regardless of where this test file lives (suite moved into
    Test/ on 2026-08-03, so dirname(__file__) is no longer the root)."""
    import os as _o
    _d = _o.path.dirname(_o.path.abspath(__file__))
    while not _o.path.exists(_o.path.join(_d, "pytest.ini")) and _o.path.dirname(_d) != _d:
        _d = _o.path.dirname(_d)
    return _d


import os
import sys
import types
import tempfile

HERE = _repo_root()
# repo-root walk-up (suite moved into Test/ 2026-08-03)
# Paths below are authored relative to the REPO ROOT, which is where this
# file used to live. pytest.ini marks the root and is absent from Test/.
while not os.path.exists(os.path.join(HERE, "pytest.ini")) and os.path.dirname(HERE) != HERE:
    HERE = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from omega_bridge import OmegaBridge
from mirror import SelfModel, SelfModelConfig




class _FakeState:
    """Minimal stand-in for state.py's project store."""
    def __init__(self, history=None):
        self.history = list(history or [])

    def load_project(self):
        return {"history": list(self.history)}

    def save_project(self, history=None, **_kw):
        if history is not None:
            self.history = list(history)


def _bridge_with_mirror(tmpdir, *, trained=True):
    br = OmegaBridge.__new__(OmegaBridge)          # skip heavy __init__
    m = SelfModel(cfg=SelfModelConfig(state_path=os.path.join(tmpdir, "m.json")))
    if trained:
        for i in range(40):
            p = m.predict_self(f"w{i}", situation={})
            m.reconcile_self(p, actual_arm="PUSH_FORWARD", actual_verb="EXPERIMENT",
                             actual_reward=0.5, situation={})
    br.omega = types.SimpleNamespace(mirror=m)
    return br, m


def test_injects_self_model_line_with_top_verb():
    with tempfile.TemporaryDirectory() as td:
        br, m = _bridge_with_mirror(td)
        handle = types.SimpleNamespace(self_prediction=m.predict_self("live", situation={}))
        state = _FakeState(["Step 1 [EXPERIMENT] ran a thing"])
        br._inject_mirror_forecast(state, handle)
        joined = "\n".join(state.history)
        assert "[MIRROR SELF-MODEL]" in joined
        assert "EXPERIMENT" in joined           # her trained top verb is surfaced


def test_surfaces_graded_self_surprise():
    # Phase B: the injected line must report recent self-surprise + drift state,
    # which only carries information once surprise is graded (not binary-saturated).
    with tempfile.TemporaryDirectory() as td:
        br, m = _bridge_with_mirror(td)         # trained -> history_len >= 3
        handle = types.SimpleNamespace(self_prediction=m.predict_self("live", situation={}))
        state = _FakeState(["Step 9 [EXPERIMENT] y"])
        br._inject_mirror_forecast(state, handle)
        joined = "\n".join(state.history).lower()
        assert "self-surprise" in joined
        assert ("drifting" in joined) or ("consistent with my self-model" in joined)


def test_noop_without_self_prediction():
    with tempfile.TemporaryDirectory() as td:
        br, _m = _bridge_with_mirror(td)
        state = _FakeState(["Step 1 [READ] x"])
        br._inject_mirror_forecast(state, types.SimpleNamespace(self_prediction=None))
        assert all("[MIRROR SELF-MODEL]" not in h for h in state.history)


def test_preserves_last_real_action_entry():
    # The injection inserts BEFORE the most recent actionable entry so dream.py still
    # reads the real action's result as history[-1].
    with tempfile.TemporaryDirectory() as td:
        br, m = _bridge_with_mirror(td)
        handle = types.SimpleNamespace(self_prediction=m.predict_self("live", situation={}))
        state = _FakeState(["Step 5 [EXPERIMENT] the real last action"])
        br._inject_mirror_forecast(state, handle)
        assert state.history[-1] == "Step 5 [EXPERIMENT] the real last action"
        assert any("[MIRROR SELF-MODEL]" in h for h in state.history)
