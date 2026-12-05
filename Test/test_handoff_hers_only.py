"""ASTRA_HANDOFF_HERS_ONLY and ASTRA_JASPER_NOTE_PLAIN (Wren, 25 Oct 2026).

A next step code wrote (continuity/next_step.json, source obligation / science_arc / claim_frontier) is never shown
to her as "I already decided", never put in place of the command she emitted, never skips her hobby roll, and is
retired with a log line. A step whose source says she wrote it is kept and shown as her note. An empty note from
Jasper reads "No note from Jasper." instead of the sentinel "None". Switch 0 = as before.
"""
import json
import os

import continuity as C
import dream_prompts as P

CODE_STEP = {"command": "EXPERIMENT: test_numpy_round@C29", "reason": "obligation mode=record_experiment",
             "source": "obligation", "mode": "record_experiment", "status": "pending", "ts": 1792944396.3,
             "from_verb": "EXPERIMENT"}
OBLIGATION = {"mode": "record_experiment", "experiment": "test_numpy_round", "claim_id": "C29",
              "required_next_move": "EXPERIMENT: test_numpy_round@C29"}


def _ws(tmp_path, step=CODE_STEP):
    cont = tmp_path / "continuity"
    cont.mkdir()
    (cont / "next_step.json").write_text(json.dumps(step), encoding="utf-8")
    (cont / "ledger.json").write_text(json.dumps({"version": 1, "events": [{"verb": "EXPERIMENT"}],
                                                  "active_obligation": OBLIGATION, "next_step": step}),
                                      encoding="utf-8")
    return str(tmp_path)


def test_code_step_never_replaces_her_command(tmp_path, monkeypatch):
    monkeypatch.setenv("ASTRA_HANDOFF_HERS_ONLY", "1")
    ws = _ws(tmp_path)
    for cmd in ("SLEEP: rest", "SEE: canvas", "HYPOTHESIZE: x", "SEARCH: y", "EXPERIMENT: z | print(1)"):
        assert C.take_committed_next_step(cmd, workspace=ws) is None


def test_code_step_not_shown_as_hers(monkeypatch):
    monkeypatch.setenv("ASTRA_HANDOFF_HERS_ONLY", "1")
    assert C.format_next_step_for_prompt(CODE_STEP) == ""
    hers = dict(CODE_STEP, source="her", command="EXPERIMENT: mine | print(2)")
    block = C.format_next_step_for_prompt(hers)
    assert "I wrote: EXPERIMENT: mine" in block and "TAKE THIS STEP" not in block and "already decided" not in block


def test_code_step_retired_with_log_and_obligation_kept(tmp_path, monkeypatch, caplog):
    monkeypatch.setenv("ASTRA_HANDOFF_HERS_ONLY", "1")
    ws = _ws(tmp_path)
    retired = C.retire_code_next_step(ws, None, where="test")
    assert retired and retired["command"] == CODE_STEP["command"]
    assert not os.path.exists(os.path.join(ws, "continuity", "next_step.json"))
    led = json.loads((tmp_path / "continuity" / "ledger.json").read_text(encoding="utf-8"))
    assert led["next_step"] is None
    assert led["active_obligation"] == OBLIGATION and len(led["events"]) == 1


def test_her_step_survives_retire(tmp_path, monkeypatch):
    monkeypatch.setenv("ASTRA_HANDOFF_HERS_ONLY", "1")
    hers = dict(CODE_STEP, source="her")
    ws = _ws(tmp_path, hers)
    assert C.retire_code_next_step(ws, None) is None
    assert os.path.exists(os.path.join(ws, "continuity", "next_step.json"))
    assert json.loads((tmp_path / "continuity" / "ledger.json").read_text(encoding="utf-8"))["next_step"]["source"] == "her"


def test_switch_0_is_as_before(tmp_path, monkeypatch):
    monkeypatch.setenv("ASTRA_HANDOFF_HERS_ONLY", "0")
    ws = _ws(tmp_path)
    assert C.take_committed_next_step("SLEEP: rest", workspace=ws) == CODE_STEP["command"]
    assert "COMMITTED NEXT STEP" in C.format_next_step_for_prompt(CODE_STEP)
    assert C.retire_code_next_step(ws, None) is None
    assert os.path.exists(os.path.join(ws, "continuity", "next_step.json"))


def test_jasper_note_plain(monkeypatch):
    monkeypatch.setenv("ASTRA_JASPER_NOTE_PLAIN", "1")
    for empty in ("None", None, "", "  "):
        assert P.plain_jasper_note(empty) == "No note from Jasper."
    assert P.plain_jasper_note("sleep well") == "sleep well"
    monkeypatch.setenv("ASTRA_JASPER_NOTE_PLAIN", "0")
    assert P.plain_jasper_note("None") == "None"
