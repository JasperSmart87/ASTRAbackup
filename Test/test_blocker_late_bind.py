"""ASTRA_BLOCKER_KNOWS_LATE_BIND (Wren, 1 Dec 2026): an unbound run that RECORD can late-bind no longer blocks the
record_experiment obligation behind a re-run."""
import json
import os
import shutil
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import continuity as c  # noqa: E402

LIVE_RUN = os.path.join(ROOT, "astra_workspace", "paper", "artifacts", "runs", "5b042dae-a391-4098-b4d5-bfb511816655.json")
NEEDS_RUN = pytest.mark.skipif(not os.path.isfile(LIVE_RUN), reason="her edge_n2048 run is not on this disk")
REF = "paper/artifacts/runs/" + os.path.basename(LIVE_RUN)


@pytest.fixture()
def ws(tmp_path, monkeypatch):
    runs = tmp_path / "paper" / "artifacts" / "runs"
    runs.mkdir(parents=True)
    shutil.copy(LIVE_RUN, runs)
    exp = tmp_path / "paper" / "experiments"
    exp.mkdir(parents=True)
    claims = {"claims": [
        {"id": "C28", "status": "hypothesis", "text": "The box-counting dimension of the Sierpinski carpet stays near 1.59."},
        {"id": "C30", "status": "hypothesis", "text": "The fractal dimension of random geometric graphs stays stable."},
        {"id": "C6", "status": "hypothesis", "text": "The Betti-0 genus of a 3D point cloud with 10% scaling is 1."}]}
    (tmp_path / "paper" / "claims.json").write_text(json.dumps(claims), encoding="utf-8")
    for k in ("ASTRA_BLOCKER_KNOWS_LATE_BIND", "ASTRA_OBLIGATION_RECORD_REF", "ASTRA_RECORD_LATE_BIND"):
        monkeypatch.delenv(k, raising=False)
    return str(tmp_path)


@NEEDS_RUN
def test_unbound_run_that_measures_the_claim_is_recordable(ws):
    assert c._record_blocker("edge_n2048", REF, "C28", workspace=ws) is None


@NEEDS_RUN
def test_claim_about_another_object_stays_blocked(ws):
    b = c._record_blocker("edge_n2048", REF, "C30", workspace=ws)   # ASTRA_SUBJECT_MATCH: graphs, not sierpinski
    assert b and b["kind"] == "unbound"


@NEEDS_RUN
def test_claim_it_does_not_measure_stays_blocked(ws):
    b = c._record_blocker("edge_n2048", REF, "C6", workspace=ws)
    assert b and b["kind"] == "unbound" and b["required"] == "EXPERIMENT: edge_n2048@C6"


@NEEDS_RUN
@pytest.mark.parametrize("switch", ["ASTRA_BLOCKER_KNOWS_LATE_BIND", "ASTRA_OBLIGATION_RECORD_REF", "ASTRA_RECORD_LATE_BIND"])
def test_any_switch_off_keeps_the_old_blocker(ws, monkeypatch, switch):
    monkeypatch.setenv(switch, "0")
    b = c._record_blocker("edge_n2048", REF, "C28", workspace=ws)
    assert b and b["required"] == "EXPERIMENT: edge_n2048@C28"


@NEEDS_RUN
def test_obligation_then_asks_for_record_with_the_run(ws):
    move = c.record_move_with_ref("RECORD: C28 | n=2048 box_dim=1.5812 | experiment", REF, ws, check_file=True)
    assert move == "RECORD: C28 | n=2048 box_dim=1.5812 | experiment | " + REF


RAW = ("SUCCESS: EXPERIMENT 'edge_n2048' ran.\n=== RUN paper/experiments/exp_edge_n2048.py -> SUCCESS (rc=0) ===\nSTDOUT:\n"
       "n=2048 box_dim=1.5812 drift_from_1.59=0.0088\n\nEARLIER RUNS AND KEPT RULES for EXPERIMENT 'edge_n2048' "
       "(this run went ahead):\nLAST TIME I RAN 'edge_n2048' (my own timeline, newest first):\n- [01 Dec 15:13] n=2048 box_dim=1.5812\n")


def test_result_hint_is_the_run_output_not_the_recall_block(monkeypatch):
    monkeypatch.delenv("ASTRA_HINT_SKIPS_RECALL", raising=False)
    assert c._extract_experiment_result_hint(RAW) == "n=2048 box_dim=1.5812 drift_from_1.59=0.0088"
    monkeypatch.setenv("ASTRA_HINT_SKIPS_RECALL", "0")
    assert "EARLIER RUNS" in c._extract_experiment_result_hint(RAW)

