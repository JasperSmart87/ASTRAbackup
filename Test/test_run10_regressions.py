# -*- coding: utf-8 -*-
"""ADVICE_FOR_GROK_RUN10: checkpoint verdict, EXPERIMENT scaffold, SI cap, RepEng defaults."""
from __future__ import annotations

import re
from pathlib import Path

from outcome import classify_outcome


def test_checkpoint_not_experiment_ran():
    out = classify_outcome(
        "SELF_IMPROVE: --pre",
        "[checkpoint] autonomy=0.4987 require_contract=False blast=0.5\n"
        "[checkpoint] Running self-eval...",
    )
    assert out.label == "SELF_MOD_STATUS"
    assert out.label != "EXPERIMENT_RAN"


def test_experiment_with_checkpoint_text_not_experiment_ran():
    """Mis-tagged chain must not feed RECORD via EXPERIMENT_RAN."""
    out = classify_outcome(
        "EXPERIMENT: foo | print(1)",
        "SUCCESS: EXPERIMENT 'foo' ran.\n"
        "[checkpoint] autonomy=0.4987 require_contract=False blast=0.5",
    )
    assert out.label == "SELF_MOD_STATUS"


def test_real_experiment_still_experiment_ran():
    out = classify_outcome(
        "EXPERIMENT: box | code",
        "SUCCESS: EXPERIMENT 'box' ran (saved as paper/experiments/exp_box.py).\n"
        "=== RUN exp_box.py -> SUCCESS (rc=0) ===\n"
        "STDOUT:\n"
        "box_dimension=1.5901\n",
    )
    assert out.label == "EXPERIMENT_RAN"
    assert "1.5901" in out.summary
    assert "autonomy=" not in out.summary


def test_si_mode_cap_wired_in_arbiter():
    src = Path("astra_v4/arbiter.py").read_text(encoding="utf-8")
    assert "si_mode_max_consecutive_cycles" in src
    assert "science breath" in src.lower() or "HARD-RELEASE" in src
    from config import CONFIG
    assert int(CONFIG.security.si_mode_max_consecutive_cycles) >= 2


def test_repeng_defaults_in_config():
    from config import CONFIG
    assert int(CONFIG.security.repeng_cpu_threads) == 8
    assert float(CONFIG.security.repeng_max_time_s) == 45.0


def test_experiment_scaffold_gate_in_dream():
    """ADVICE_FOR_GROK_RUN14: scaffold only after error; static-ok code runs."""
    src = Path("dream.py").read_text(encoding="utf-8")
    # Run-10 always-on EXPERIMENT scaffold must be gone (it blocked valid listcomps).
    assert "EXPERIMENT_SCAFFOLD_REQUIRED" not in src
    assert "bare EXPERIMENT scaffold refuse" not in src
    # Run-8 / run-14: post-error bare monologue still exists.
    assert "post-error bare monologue refuse" in src
    # Run-14 §2.2: compiling EXPERIMENT body waives post-error scaffold.
    assert "EXPERIMENT body static-ok" in src
    assert "_static_ok" in src
    # Run-14 §2.3: refusals name the command (not blank before ->).
    assert "_cmd_snip" in src
    assert "POST_ERROR_REASONING_REQUIRED" in src
