"""ASTRA_OBLIGATION_RECORD_REF (Wren, 1 Dec 2026): the record_experiment obligation asks for RECORD in its full
legal form, with the obligation's own result_ref as the fourth field; nothing else changes."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import continuity as c  # noqa: E402
import experiment_receipts as er  # noqa: E402

REF = "paper/artifacts/runs/5b042dae-a391-4098-b4d5-bfb511816655.json"
MOVE = "RECORD: C28 | n=2048 box_dim=1.5812 drift_from_1.59=0.0088 | experiment"
OB = {"mode": "record_experiment", "experiment": "edge_n2048", "result_ref": REF,
      "result_hint": "n=2048 box_dim=1.5812 drift_from_1.59=0.0088", "claim_id": "C28",
      "open_claim_ids": ["C28"], "required_next_move": MOVE}


def _required(text):
    return next(line for line in text.splitlines() if line.startswith("Required next move:"))


def test_obligation_shows_the_full_form_with_its_own_values(monkeypatch):
    monkeypatch.delenv("ASTRA_OBLIGATION_RECORD_REF", raising=False)
    line = _required(c.format_obligation_for_prompt(dict(OB)))
    assert line == "Required next move: " + MOVE + " | " + REF
    cid, ev, kind, ref = er.split_record_payload(line.split("RECORD:", 1)[1])
    assert (cid, kind, ref) == ("C28", "experiment", REF) and ev == OB["result_hint"]


def test_built_from_fields_not_hardcoded(monkeypatch):
    other = "paper/artifacts/runs/aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee.json"
    ob = dict(OB, result_ref=other, claim_id="C3", open_claim_ids=["C3"],
              required_next_move="RECORD: C3 | k=7 | experiment")
    assert _required(c.format_obligation_for_prompt(ob)).endswith("RECORD: C3 | k=7 | experiment | " + other)


def test_left_alone_when_it_would_not_be_honest():
    assert c.record_move_with_ref(MOVE, "") == MOVE                       # no ref
    assert c.record_move_with_ref(MOVE, "../outside.json") == MOVE        # not paper/artifacts
    assert c.record_move_with_ref(MOVE, "see latest experiment output") == MOVE
    assert c.record_move_with_ref("RECORD: C28 | x=1 | reasoning", REF) == "RECORD: C28 | x=1 | reasoning"
    assert c.record_move_with_ref("EXPERIMENT: edge_n2048@C28", REF) == "EXPERIMENT: edge_n2048@C28"
    has = MOVE + " | " + REF
    assert c.record_move_with_ref(has, REF) == has                        # never twice


def test_blocked_obligation_unchanged():
    ob = dict(OB, required_next_move="EXPERIMENT: edge_n2048@C28", record_blocker="unbound")
    assert _required(c.format_obligation_for_prompt(ob)) == "Required next move: EXPERIMENT: edge_n2048@C28"


def test_check_file_needs_the_run_on_disk(tmp_path):
    run = tmp_path / "paper" / "artifacts" / "runs"
    run.mkdir(parents=True)
    (run / os.path.basename(REF)).write_text("{}", encoding="utf-8")
    assert c.record_move_with_ref(MOVE, REF, str(tmp_path), check_file=True) == MOVE + " | " + REF
    missing = "paper/artifacts/runs/00000000-0000-4000-8000-000000000000.json"
    assert c.record_move_with_ref(MOVE, missing, str(tmp_path), check_file=True) == MOVE


def test_switch_off_is_the_old_text(monkeypatch):
    monkeypatch.setenv("ASTRA_OBLIGATION_RECORD_REF", "0")
    assert _required(c.format_obligation_for_prompt(dict(OB))) == "Required next move: " + MOVE
