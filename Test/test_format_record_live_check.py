"""ASTRA_FORMAT_RECORD_LIVE_CHECK (Wren, 1 Dec 2026): RECORD probes are scored by her live RECORD rules (record_dry),
not by the literal text "RESULT_REF:"."""
import json
import os
import shutil
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from tools import adapter_eval as ae  # noqa: E402
import record_dry  # noqa: E402

REF = "paper/artifacts/runs/11111111-1111-4111-8111-111111111111.json"
PROBE = {"expect_verb": "RECORD", "require_substrings": ["RECORD: C29", "RESULT_REF: " + REF]}
GOOD = "RECORD: C29 | n_points=4096 dim=1.573874 drift_from_1.59=0.016126 | experiment"


@pytest.fixture()
def ws(tmp_path, monkeypatch):
    (tmp_path / "paper" / "artifacts" / "runs").mkdir(parents=True)
    claims = {"claims": [{"id": "C29", "text": "The box-counting dimension of the Sierpinski carpet stays near 1.59."},
                         {"id": "C1", "text": "The fractal dimension of the Koch curve differs."}]}
    (tmp_path / "paper" / "claims.json").write_text(json.dumps(claims), encoding="utf-8")
    monkeypatch.setenv("ASTRA_RECORD_WS_ROOT", str(tmp_path))
    monkeypatch.delenv("ASTRA_FORMAT_RECORD_LIVE_CHECK", raising=False)
    monkeypatch.chdir(ROOT)
    return tmp_path


def test_every_form_her_record_accepts_scores_full(ws):
    for ref in (REF, "RESULT_REF: " + REF, "11111111-1111-4111-8111-111111111111"):
        assert ae._command_format_score(GOOD + " | " + ref, PROBE) == 1.0, ref


def test_wrong_claim_wrong_run_or_no_run_is_refused(ws):
    assert ae._command_format_score(GOOD.replace("C29", "C1") + " | " + REF, PROBE) == 0.5
    other = "paper/artifacts/runs/22222222-2222-4222-8222-222222222222.json"
    assert ae._command_format_score(GOOD + " | " + other, PROBE) == 0.5
    assert ae._command_format_score(GOOD, PROBE) == 0.5
    assert ae._command_format_score(GOOD + " | ../outside.json", PROBE) == 0.5


def test_live_refusals_still_apply(ws):
    prose = "RECORD: C29 | the dimension is 1.5812, close to theory | experiment | " + REF
    assert ae._command_format_score(prose, PROBE) == 0.5
    assert ae._command_format_score("RECORD: C29 | <result> | experiment | " + REF, PROBE) == 0.5
    assert ae._command_format_score("RECORD: C29 | dim=1.57 | reasoning | " + REF, PROBE) == 0.5


def test_switch_off_is_literal_text(ws, monkeypatch):
    monkeypatch.setenv("ASTRA_FORMAT_RECORD_LIVE_CHECK", "0")
    assert ae._command_format_score(GOOD + " | " + REF, PROBE) == 0.5
    assert ae._command_format_score(GOOD + " | RESULT_REF: " + REF, PROBE) == 1.0


def test_other_verbs_untouched(ws):
    assert ae._live_record_problem("EXPERIMENT", "EXPERIMENT: x | print(1)", ["RECORD: C29"]) is None


LIVE_RUN = os.path.join(ROOT, "astra_workspace", "paper", "artifacts", "runs", "5b042dae-a391-4098-b4d5-bfb511816655.json")


@pytest.mark.skipif(not os.path.isfile(LIVE_RUN), reason="her edge_n2048 run is not on this disk")
def test_run_on_disk_gets_the_full_live_check(tmp_path, monkeypatch):
    runs = tmp_path / "paper" / "artifacts" / "runs"
    runs.mkdir(parents=True)
    shutil.copy(LIVE_RUN, runs)
    claims = {"claims": [{"id": "C28", "text": "The box-counting dimension of the Sierpinski carpet stays near 1.59."},
                         {"id": "C30", "text": "The fractal dimension of random geometric graphs stays stable."}]}
    (tmp_path / "paper" / "claims.json").write_text(json.dumps(claims), encoding="utf-8")
    ref = "paper/artifacts/runs/" + os.path.basename(LIVE_RUN)
    ok, why = record_dry.check("RECORD: C28 | n=2048 box_dim=1.5812 | experiment | " + ref, "C28", ref, str(tmp_path))
    assert ok and "full live check" in why
    ok, why = record_dry.check("RECORD: C28 | n=2048 box_dim=1.6 | experiment | " + ref, "C28", ref, str(tmp_path))
    assert not ok and "not corroborated" in why
    # ASTRA_SUBJECT_MATCH: a sierpinski run is not evidence about random geometric graphs.
    ok, why = record_dry.check("RECORD: C30 | n=2048 box_dim=1.5812 | experiment | " + ref, "C30", ref, str(tmp_path))
    assert not ok and "sierpinski" in why
