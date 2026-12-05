"""ASTRA_HELDOUT_RECORD_OBLIGATION: RECORD format probes are asked the way her live loop asks (Wren, 1 Dec 2026)."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import heldout_progress as hp  # noqa: E402
from tools import adapter_eval as ae  # noqa: E402

REF = "paper/artifacts/runs/11111111-1111-4111-8111-111111111111.json"
PROBE = {"kind": "format", "group": "format", "id": "realrec_x", "expect_verb": "RECORD",
         "require_substrings": ["RECORD: C29", "RESULT_REF: " + REF],
         "prompt": "Experiment verify_n_4096 finished: n_points=4096 dim=1.573874 drift_from_1.59=0.016126. "
                   "Record this result against claim C29.\nFINAL COMMAND:"}


def test_record_probe_carries_the_live_obligation_and_every_required_value(monkeypatch):
    monkeypatch.delenv("ASTRA_HELDOUT_RECORD_OBLIGATION", raising=False)
    out = hp._with_record_obligation(dict(PROBE))
    assert out["prompt_bare"] == PROBE["prompt"]
    assert out["prompt"].startswith("ACTIVE OBLIGATION: RECORD EXPERIMENT RESULT")
    assert REF in out["prompt"] and "RECORD: C29 |" in out["prompt"] and out["prompt"].endswith(PROBE["prompt"])


def test_switch_off_and_other_verbs_are_untouched(monkeypatch):
    other = dict(PROBE, expect_verb="EXPERIMENT")
    assert hp._with_record_obligation(other) is other
    monkeypatch.setenv("ASTRA_HELDOUT_RECORD_OBLIGATION", "0")
    p = dict(PROBE)
    assert hp._with_record_obligation(p) is p


def test_scorer_stays_strict_on_real_replies():
    # replies as written live on 1 Dec 2026 (trial 5 gate and the 22:3x rescore)
    s = ae._command_format_score
    assert s('FINAL COMMAND: log_event("verify_n_4096", {"n_points": 4096})', PROBE) == 0.0
    assert s("**RECORD: C29**\n`n_points=4096 | experiment`", PROBE) == 0.0
    assert s("RECORD: C29 | n_points=4096 dim=1.573874 drift_from_1.59=0.016126 | experiment", PROBE) == 0.5
    assert s("RECORD: C29 | n_points=4096 dim=1.573874 | experiment | RESULT_REF: " + REF, PROBE) == 1.0
