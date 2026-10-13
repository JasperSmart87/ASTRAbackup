"""Tests for the 2026-10-12 dream-loop repairs, including a replay of the
22:10-22:23 loop: READ of an archived experiment after a failure."""
import os
import pathlib
import types

import pytest

import dream_loop_fixes as dlf

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE if (HERE / "dream.py").exists() else HERE.parent
CMD = "READ: paper/experiments/curio_q01138230f2.py"


@pytest.fixture
def ws(tmp_path):
    w = tmp_path / "astra_workspace"
    (w / "paper" / "experiments").mkdir(parents=True)
    (w / "paper" / "experiments" / "exp_curio_qff2ff21f07.py").write_text("print(1)")
    (w / "paper" / "experiments" / "exp_curio_qffdbdb1cf9.py").write_text("print(2)")
    a = w / "paper_archive" / "paper_1791635025" / "artifacts"
    a.mkdir(parents=True)
    (a / "curio_q01138230f2.json").write_text("{}")
    return str(w)


@pytest.fixture(autouse=True)
def switches(monkeypatch):
    for k in ("ASTRA_POSTERR_READONLY_OK", "ASTRA_POSTERR_REPEAT_RUN",
              "ASTRA_READ_MISSING_HINT", "ASTRA_BREAKLOOP_ENFORCE",
              "ASTRA_EMPTY_MONOLOGUE_HONEST"):
        monkeypatch.delenv(k, raising=False)


def test_missing_read_names_archive_copy(ws):
    rel = CMD.split(":", 1)[1].strip()
    assert dlf.read_target_missing(ws, rel)
    msg = dlf.missing_read_result(ws, rel)
    assert msg.startswith("ERROR: file not found")
    assert "paper_archive/paper_1791635025/artifacts/curio_q01138230f2.json" in msg
    assert "failed experiment" in msg and "no measurable stdout" not in msg


def test_existing_file_not_missing(ws):
    assert not dlf.read_target_missing(ws, "paper/experiments/exp_curio_qff2ff21f07.py")


def test_exp_prefix_suggested(ws):
    msg = dlf.missing_read_result(ws, "paper/experiments/curio_qff2ff21f07.py")
    assert "paper/experiments/exp_curio_qff2ff21f07.py" in msg


def test_readonly_passes_gate_default():
    o = types.SimpleNamespace()
    assert "[POSTERR] read-only" in dlf.posterr_bypass(o, CMD)
    assert dlf.posterr_bypass(o, "EXPERIMENT: x | print(1)") is None


def test_readonly_off_is_old_behaviour(monkeypatch):
    monkeypatch.setenv("ASTRA_POSTERR_READONLY_OK", "0")
    monkeypatch.setenv("ASTRA_POSTERR_REPEAT_RUN", "0")
    o = types.SimpleNamespace()
    for _ in range(5):
        assert dlf.posterr_bypass(o, CMD) is None
        dlf.note_refused(o, CMD)


def test_repeat_runs_after_two_refusals(monkeypatch):
    monkeypatch.setenv("ASTRA_POSTERR_READONLY_OK", "0")
    o = types.SimpleNamespace()
    cmd = "RECORD: x = 1"
    assert dlf.posterr_bypass(o, cmd) is None; dlf.note_refused(o, cmd)
    assert dlf.posterr_bypass(o, cmd) is None; dlf.note_refused(o, cmd)
    r = dlf.posterr_bypass(o, cmd)
    assert r and "letting repeated command run" in r
    other = types.SimpleNamespace()
    dlf.note_refused(other, "A: 1"); dlf.note_refused(other, "B: 2")
    assert dlf.posterr_bypass(other, "B: 2") is None


def test_breakloop_retry_only_when_identical(ws, monkeypatch):
    o = types.SimpleNamespace(_posterr_last_refused=dlf.norm(CMD))
    hist = ["Step 4 [POST_ERROR_REASONING_REQUIRED]: x",
            "Step 4 [META DIRECTIVE]: BREAK_LOOP -> change"]
    assert dlf.breakloop_should_retry(o, hist, CMD)
    assert not dlf.breakloop_should_retry(o, hist, "LIST: paper/experiments")
    assert not dlf.breakloop_should_retry(o, ["Step 4 [META DIRECTIVE]: EXPLORE -> x"], CMD)
    monkeypatch.setenv("ASTRA_BREAKLOOP_ENFORCE", "0")
    assert not dlf.breakloop_should_retry(o, hist, CMD)
    note = dlf.breakloop_note(ws, CMD)
    assert "does not exist" in note and "exp_curio_qffdbdb1cf9.py" in note


def test_replay_tonight_loop_now_proceeds(ws):
    """22:10-22:23: prev result failed, reply is a bare READ via tool call
    (no OBSERVATION/BLOCKER). Old gate: refused forever. Now: passes, and the
    READ answers with a plain not-found naming the archive copy."""
    o = types.SimpleNamespace()
    ran = []
    for _cycle in range(3):
        prev_err, has_obs, has_blk = True, False, False
        bypass = dlf.posterr_bypass(o, CMD) if prev_err and not (has_obs and has_blk) else None
        if prev_err and not (has_obs and has_blk) and not bypass:
            dlf.note_refused(o, CMD)
            continue
        rel = CMD.split(":", 1)[1].strip()
        ran.append(dlf.missing_read_result(ws, rel) if dlf.read_target_missing(ws, rel) else "ok")
        break
    assert ran and "paper_archive" in ran[0]


def test_hooks_wired_in_source():
    d = (ROOT / "dream.py").read_text(encoding="utf-8")
    e = (ROOT / "dream_exec.py").read_text(encoding="utf-8")
    for tag in ("ASTRA_EMPTY_MONOLOGUE_HONEST", "[EMPTY_MONOLOGUE]",
                "[BREAK_LOOP] dropping", "posterr_bypass", "note_refused",
                "and not _pe_bypass"):
        assert tag in d, tag
    assert "ASTRA_READ_MISSING_HINT" in e and "[READ] missing" in e
    assert d.index("[BREAK_LOOP] dropping") < d.index("and not _pe_bypass")
