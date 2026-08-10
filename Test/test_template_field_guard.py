"""
test_template_field_guard.py -- Run 71 (live 2026-07-21 01:33).

The 7B copied the command help-text template back as its answer and the critic
paid it the biggest advantage in the episode (+0.45). A pipe FIELD that is
EXACTLY a placeholder token is never real content -- reject it at preflight.
Field-exact, so real filenames and real prose are untouched.
"""
from command_model import preflight_command


def _pf(s):
    return preflight_command(s, workspace="astra_workspace")


def test_draft_placeholder_template_rejected():
    r = _pf("DRAFT: claim_id | what the evidence showed | experiment")
    assert not r.ok
    assert "placeholder" in r.reason.lower()


def test_record_literature_placeholder_rejected():
    r = _pf("RECORD: C1 | evidence from literature search | experiment")
    assert not r.ok
    assert "placeholder" in r.reason.lower()


def test_record_experiment_evidence_token_is_valid():
    # 'experiment' as the 3rd RECORD field is a real evidence-type token, not a
    # placeholder -- must be allowed (the vacuous 2nd field is what's rejected).
    r = _pf("RECORD: C1 | betti numbers were {0:1, 1:0} | experiment")
    assert r.ok


def test_real_record_passes():
    # real claim id, real result prose, real experiment filename -> allowed
    r = _pf("RECORD: C1 | mean was 0.51 over 50 points | exp_generate_fractal_patterns.py")
    assert r.ok


def test_real_draft_prose_with_word_experiment_passes():
    # prose that merely mentions 'experiment' is not a placeholder field
    r = _pf("DRAFT: Results | The experiment produced clusters=1, supporting C1.")
    assert r.ok


def test_single_field_draft_still_stub_rescued():
    # no-pipe DRAFT keeps its stub-rescue (not intercepted by the guard)
    r = _pf("DRAFT: Introduction")
    assert r.ok
    assert r.replacement and "Introduction" in r.replacement


def test_killswitch_disables_guard():
    import os
    os.environ["ASTRA_TEMPLATE_FIELD_GUARD"] = "0"
    try:
        r = _pf("RECORD: C1 | evidence from literature search | experiment")
        assert r.ok or "placeholder" not in (r.reason or "").lower()
    finally:
        os.environ.pop("ASTRA_TEMPLATE_FIELD_GUARD", None)


if __name__ == "__main__":
    import pytest, sys
    sys.exit(pytest.main([__file__, "-q"]))
