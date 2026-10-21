from types import SimpleNamespace
import pytest

from coping import CopingStrategies


class HistoryState:
    def __init__(self, history):
        self.history = list(history)

    def load_project(self):
        return {"title": "Coping Test", "step": 4, "history": self.history, "active": True}


# 20261020-2000: coping now learns only from a trailing step whose [OUTCOME] receipt says (success; ...)
# (outcome.format_outcome_for_prompt: "LABEL (success; step advanced): summary"). The histories here used the
# older bare "[OUTCOME]: FILE_WRITTEN", so the positive tests failed and the negative ones passed for the wrong
# reason (no receipt at all). They now carry the real receipt form, so each test checks the rule it names.
def _coping(tmp_path, history):
    cfg = SimpleNamespace(project=SimpleNamespace(project_path=str(tmp_path / "project.json")))
    coping = CopingStrategies(
        state=HistoryState(history),
        vessel=SimpleNamespace(),
        llm=SimpleNamespace(),
        cfg=cfg,
        path=str(tmp_path / "coping_strategies.json"),
    )
    coping.advantage_provider = lambda: 0.3
    coping._last_learn_ts = 0.0
    coping._learn_cooldown_s = 0.0
    return coping


@pytest.mark.parametrize('signal', [None, float('nan'), float('inf'), -0.5, 'invalid', 0.0])
def test_unmeasured_or_worse_outcome_never_teaches_success(tmp_path, signal):
    history = [
        'Step 1 [EXPERIMENT]: ERROR: failed.',
        'Step 2 [EXPERIMENT]: ERROR: failed again.',
        'Step 3 [WRITE]: SUCCESS: Wrote file.\n[OUTCOME]: FILE_WRITTEN (success; step advanced): done',
    ]
    coping = _coping(tmp_path, history)
    coping.advantage_provider = lambda: signal
    assert coping.record_success_after_failure() is None


def test_missing_provider_never_teaches_success(tmp_path):
    coping = _coping(tmp_path, [])
    coping.advantage_provider = None
    assert coping.record_success_after_failure() is None


def test_coping_does_not_learn_read_as_failure_resolution(tmp_path):
    history = [
        "Step 1 [EXPERIMENT]: EXPERIMENT: demo | code -> ERROR: EXPERIMENT 'demo' failed.",
        "Step 2 [EXPERIMENT]: EXPERIMENT: demo | code -> ERROR: EXPERIMENT 'demo' failed again.",
        "Step 3 [READ]: READ: demo.py -> SUCCESS. File Contents:\nprint('ok')\n[OUTCOME]: FILE_READ (success; step advanced): done",
    ]
    coping = _coping(tmp_path, history)

    learned = coping.record_success_after_failure()

    assert learned is None
    assert not any("READ worked" in strategy.name for strategy in coping.all())


def test_coping_still_learns_concrete_write_resolution(tmp_path):
    history = [
        "Step 1 [EXPERIMENT]: EXPERIMENT: demo | code -> ERROR: EXPERIMENT 'demo' failed.",
        "Step 2 [EXPERIMENT]: EXPERIMENT: demo | code -> ERROR: EXPERIMENT 'demo' failed again.",
        "Step 3 [WRITE]: WRITE: demo.py | print('ok') -> SUCCESS: Wrote demo.py.\n[OUTCOME]: FILE_WRITTEN (success; step advanced): done",
    ]
    coping = _coping(tmp_path, history)

    learned = coping.record_success_after_failure()

    assert learned is not None
    assert learned.name.endswith("WRITE worked")


def test_coping_never_credits_the_verb_that_failed(tmp_path):
    """Run 40: 'After ERROR: search returned NO RESULTS, RESEARCH worked'
    (x20 on file) enshrined the treadmill itself as the coping strategy."""
    history = [
        "Step 1 [EXPERIMENT]: EXPERIMENT: demo | code -> ERROR: EXPERIMENT 'demo' failed.",
        "Step 2 [EXPERIMENT]: EXPERIMENT: demo | code -> ERROR: EXPERIMENT 'demo' failed again.",
        "Step 3 [EXPERIMENT]: EXPERIMENT: demo2 | code -> SUCCESS: ran.\n[OUTCOME]: OK (success; step advanced): done",
    ]
    coping = _coping(tmp_path, history)
    assert coping.record_success_after_failure() is None


def test_coping_never_credits_research_as_resolution(tmp_path):
    """Run 40: information gathering never mechanically resolves an error."""
    history = [
        "Step 1 [EXPERIMENT]: EXPERIMENT: demo | code -> ERROR: EXPERIMENT 'demo' failed.",
        "Step 2 [PATCH]: PATCH: demo.py | a | b -> ERROR: REJECTED, anchor missing.",
        "Step 3 [RESEARCH]: RESEARCH: how to fix -> SUCCESS: snippets found.\n[OUTCOME]: OK (success; step advanced): done",
    ]
    coping = _coping(tmp_path, history)
    assert coping.record_success_after_failure() is None
    assert not any("RESEARCH worked" in s.name for s in coping.all())


def test_coping_still_learns_cross_verb_action(tmp_path):
    """The legitimate case survives: a DIFFERENT action verb resolving."""
    history = [
        "Step 1 [EXPERIMENT]: EXPERIMENT: demo | code -> ERROR: NameError: x.",
        "Step 2 [EXPERIMENT]: EXPERIMENT: demo | code -> ERROR: NameError: x.",
        "Step 3 [PATCH]: PATCH: demo.py | x | x = 1 -> SUCCESS: patched.\n[OUTCOME]: OK (success; step advanced): done",
    ]
    coping = _coping(tmp_path, history)
    learned = coping.record_success_after_failure()
    assert learned is not None
    assert learned.name.endswith("PATCH worked")


def test_coping_never_credits_hypothesize(tmp_path):
    """Run 42: cognition verbs (HYPOTHESIZE et al.) never mechanically
    resolve an error; crediting them re-seeds the treadmill persona on
    recall (live 13:57 'HYPOTHESIZE worked', file re-grew 10->14)."""
    history = [
        "Step 1 [EXPERIMENT]: EXPERIMENT: demo | code -> ERROR: crashed.",
        "Step 2 [EXPERIMENT]: EXPERIMENT: demo | code -> ERROR: crashed again.",
        "Step 3 [HYPOTHESIZE]: HYPOTHESIZE: y -> SUCCESS: claim registered.\n[OUTCOME]: OK (success; step advanced): done",
    ]
    coping = _coping(tmp_path, history)
    assert coping.record_success_after_failure() is None
    assert not any("HYPOTHESIZE worked" in s.name for s in coping.all())


def test_coping_skips_when_success_step_has_no_outcome_marker(tmp_path):
    """Run 59 (live 2026-07-20 21:37:35): legacy adjacency learning recorded
    'After ERROR: GUARANTEED to crash..., PATCH worked' from a cycle whose
    PATCH was ABORTED BY PREFLIGHT and never executed. A genuinely executed
    step carries an [OUTCOME] marker; aborts/no-command cycles do not. Absent
    the marker, nothing may be learned -- even though the line says SUCCESS."""
    history = [
        "Step 1 [EXPERIMENT]: EXPERIMENT: demo | code -> ERROR: GUARANTEED to crash.",
        "Step 2 [EXPERIMENT]: EXPERIMENT: demo | code -> ERROR: GUARANTEED to crash.",
        # 'SUCCESS' present but NO [OUTCOME] -> preflight/abort-shaped, ungraded.
        "Step 3 [PATCH]: PATCH: demo.py | a | b -> SUCCESS (preflight normalized).",
    ]
    coping = _coping(tmp_path, history)
    assert coping.record_success_after_failure() is None
    assert not any("PATCH worked" in s.name for s in coping.all())
