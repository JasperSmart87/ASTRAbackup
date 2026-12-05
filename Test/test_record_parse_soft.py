"""ASTRA_RECORD_PARSE_SOFT (Wren, 21 Oct 2026): replay of the live 07:23 BST RECORD that crashed her dream cycle."""
import pytest

import command_model as cm
from experiment_receipts import ReceiptError, split_record_payload

LIVE_0723 = ("RECORD: Clarify whether **C21** is a duplicate of **C20**. "
             "If so, consolidate evidence under one claim.")


def test_live_prose_record_is_a_plain_rejection(monkeypatch, tmp_path):
    monkeypatch.setenv("ASTRA_RECORD_PARSE_SOFT", "1")
    res = cm.preflight_command(LIVE_0723, workspace=str(tmp_path))
    assert res.ok is False and res.replacement is None
    assert "RECORD needs claim_id" in res.reason
    assert "RECORD: <claim_id> | <result> | <kind>" in res.reason
    assert "nothing recorded" in res.reason
    # dream._advance_project_run_verified turns this into "ABORTED BY PREFLIGHT: <brief>",
    # which dream_exec._is_command_failure counts as a failed command.
    assert res.brief() == res.reason
    assert ("ABORTED BY PREFLIGHT: " + res.brief()).upper().startswith("ABORTED")


def test_switch_off_keeps_the_old_raise(monkeypatch, tmp_path):
    monkeypatch.delenv("ASTRA_RECORD_PARSE_SOFT", raising=False)
    with pytest.raises(ReceiptError):
        cm.preflight_command(LIVE_0723, workspace=str(tmp_path))


def test_the_format_in_the_message_is_what_receipts_parse():
    assert split_record_payload("<claim_id> | <result> | experiment") == ("<claim_id>", "<result>", "experiment", "")
    assert split_record_payload("<claim_id> | <result> | literature | <artifact_ref>") == (
        "<claim_id>", "<result>", "literature", "<artifact_ref>")
    assert split_record_payload("<claim_id> | <result>")[2] == "reasoning"
    with pytest.raises(ReceiptError):
        split_record_payload("<claim_id>")


def test_well_formed_record_is_not_touched(monkeypatch, tmp_path):
    monkeypatch.setenv("ASTRA_RECORD_PARSE_SOFT", "1")
    res = cm.preflight_command("RECORD: C1 | value=1 | reasoning", workspace=str(tmp_path))
    assert "RECORD not run" not in (res.reason or "")