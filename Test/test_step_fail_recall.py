"""ASTRA_STEP_FAIL_SKIPS_RECALL (2 Dec 2026): the recall block reflection.py appends after a successful run is memory, not that run.
Live chain 9b206a109e9e, 14:11:00 GMT: a rc=0 run was shown as 'ERROR: the computation failed (a failed run)'."""
import step_loop as sl

OK = ("SUCCESS: EXPERIMENT 'edge_n32768_step2' ran (saved as paper/experiments/exp_edge_n32768_step2.py). RUN_ID: a65d36bc. "
      "RESULT_REF: paper/artifacts/runs/a65d36bc.json. READ paper/experiments/exp_edge_n32768_step2.py for the full script.\n"
      "STDOUT:\nn_points=131072 dim=1.58928 drift_from_1.59=0.0007\n\n"
      "EARLIER RUNS AND KEPT RULES for EXPERIMENT 'edge_n32768_step2' (this run went ahead):\n"
      "LAST TIME I RAN 'edge_n32768_step2' (my own timeline, newest first):\n"
      "- [02 Dec 12:04 TRIAL failure m:62a9e6db] TRIAL edge_n32768_step2 attempt 1 failed: === RUN paper/experiments/exp_edge_n32768_step2.py "
      "\u2192 FAILED (rc=1, 0.80s, astra_workspace\\paper\\experimen...\n")


def test_quoted_old_failure_does_not_fail_a_good_run(monkeypatch):
    monkeypatch.delenv("ASTRA_STEP_FAIL_SKIPS_RECALL", raising=False)
    assert sl.compute_failed(OK) == ""
    assert "failed" not in sl.compute_result(OK).lower().split("earlier runs")[0]


def test_switch_off_is_the_old_verdict(monkeypatch):
    monkeypatch.setenv("ASTRA_STEP_FAIL_SKIPS_RECALL", "0")
    assert sl.compute_failed(OK) == "a failed run"


def test_a_real_failure_before_the_note_still_fails(monkeypatch):
    monkeypatch.delenv("ASTRA_STEP_FAIL_SKIPS_RECALL", raising=False)
    bad = ("SUCCESS: EXPERIMENT 'x' ran.\nSTDERR:\nTraceback (most recent call last):\n  File \"<string>\", line 1, in <module>\n"
           "ValueError: boom\n\nEARLIER RUNS AND KEPT RULES for EXPERIMENT 'x' (this run went ahead):\n- ok\n")
    assert sl.compute_failed(bad) == "a traceback"
    assert sl.compute_failed("=== RUN a.py \u2192 FAILED (rc=1)\nSTDERR:\n...") == "a failed run"
    assert sl.compute_failed("ERROR: x\nEARLIER RUNS AND KEPT RULES for EXPERIMENT 'x'") == "an error"
