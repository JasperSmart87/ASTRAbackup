"""ASTRA-owned tests for AASI detect→SI selection (first contributed group).

Covers:
  - CODE_BUG_DETECTED → mode=self_improve
  - SI queue head → mode=self_improve (science thrash cap)
  - resolve_obligation priority: repair still beats SI queue
"""
from __future__ import annotations

import json
from pathlib import Path

from continuity import (
    derive_obligation,
    resolve_obligation,
    _si_from_queue,
    format_obligation_for_prompt,
)


def test_si_instruction_noop_detection():
    from dream_exec import ChainExecutorMixin
    assert ChainExecutorMixin._si_instruction_is_noop(
        "If the module docstring already mentions Phase 4 entry, leave it. "
        "Otherwise restore that short paragraph."
    )
    assert not ChainExecutorMixin._si_instruction_is_noop(
        "Replace the broken import with exactly this line: from x import y"
    )


def test_self_improve_not_blocked_by_inventory_gate():
    """Live 19:31: inventory refused apprentice SELF_IMPROVE — must pass."""
    import behavior_guards as bg
    msg, n, force = bg.repair_latch_refusal(
        "SELF_IMPROVE: continuity.py | finish queue task",
        "exp_verify_circle_betti.py",
        0,
        inventory_pending=True,
    )
    assert msg is None
    msg2, _, _ = bg.repair_latch_refusal(
        "SLEEP: note",
        "exp_verify_circle_betti.py",
        0,
        inventory_pending=True,
    )
    assert msg2 is None
    # Still block escape EXPERIMENT during inventory
    msg3, _, _ = bg.repair_latch_refusal(
        "EXPERIMENT: other | print(1)",
        "exp_verify_circle_betti.py",
        0,
        inventory_pending=True,
    )
    assert msg3 is not None
    assert "INVENTORY" in msg3


def test_si_queue_beats_repair_in_resolve(tmp_path: Path):
    """Queue task must win over open experiment ImportError repair."""
    root = tmp_path
    tools = root / "tools"
    tools.mkdir()
    target = root / "continuity.py"
    old = "QUEUE_BEATS_REPAIR_MARKER = True\n"
    target.write_text(old + "y = 1\n", encoding="utf-8")
    (tools / "self_improve_queue.json").write_text(
        json.dumps([{
            "id": "P-WIN",
            "title": "queue wins",
            "target_file": "continuity.py",
            "old_text": "QUEUE_BEATS_REPAIR_MARKER = True",
        }]),
        encoding="utf-8",
    )
    ws = root / "astra_workspace"
    ws.mkdir()
    history = [
        "Step 4 [EXPERIMENT]: EXPERIMENT: exp_demo -> "
        "ERROR: failed\nDEBUG OUTPUT:\nException : ImportError: cannot import name x\n"
        "File      : paper/experiments/exp_demo.py\n"
        "Source    : from astra_tools.topology import compute_betti\n"
        "[OUTCOME]: RUNTIME_FAILED",
    ]
    ob = resolve_obligation(history, workspace=str(ws))
    assert ob is not None
    assert ob["mode"] == "self_improve"
    assert "P-WIN" in ob["error_type"] or "QueueTask" in ob["error_type"]


def test_code_bug_detect_si_short_history():
    history = [
        "Step 1 [CODE_BUG_DETECTED]: TypeError firing on consecutive cycles "
        "in the execution pipeline. SELF_IMPROVE required.",
    ]
    ob = derive_obligation(history)
    assert ob is not None
    assert ob["mode"] == "self_improve"
    assert "TypeError" in ob["error_type"] or "TypeError" in ob.get("note", "")


def test_si_queue_caps_science_when_task_ready(tmp_path: Path, monkeypatch):
    root = tmp_path
    tools = root / "tools"
    tools.mkdir()
    target = root / "continuity.py"
    old = "QUEUE_MARKER_OLD_TEXT_UNIQUE = 1\n"
    target.write_text(old + "x = 2\n", encoding="utf-8")
    (tools / "self_improve_queue.json").write_text(
        json.dumps([
            {
                "id": "T-TEST",
                "title": "queue thrash-cap task",
                "target_file": "continuity.py",
                "old_text": "QUEUE_MARKER_OLD_TEXT_UNIQUE = 1",
            }
        ]),
        encoding="utf-8",
    )
    ws = root / "astra_workspace"
    ws.mkdir()
    # No repair in history — free science would otherwise win
    history = ["Step 1 [READ]: noop"] * 4
    ob = resolve_obligation(history, workspace=str(ws))
    assert ob is not None
    assert ob["mode"] == "self_improve"
    assert "T-TEST" in ob["error_type"] or "QueueTask" in ob["error_type"]
    assert "SELF_IMPROVE: continuity.py" in ob["required_next_move"]
    prompt = format_obligation_for_prompt(ob)
    assert "science thrash" in prompt.lower() or "SELF_IMPROVE" in prompt


def test_disposable_exp_does_not_open_repair_when_si_queue_empty(tmp_path: Path):
    """Ticket 4: failed throwaway exp_*.py must not latch mode=repair."""
    root = tmp_path
    tools = root / "tools"
    tools.mkdir()
    (tools / "self_improve_queue.json").write_text("[]", encoding="utf-8")
    ws = root / "astra_workspace"
    ws.mkdir()
    history = [
        "Step 4 [EXPERIMENT]: EXPERIMENT: exp_demo -> "
        "ERROR: EXPERIMENT 'exp_demo' failed (attempt 1/2).\n"
        "RUN OUTPUT:\nTraceback (most recent call last):\n"
        "  File \"paper/experiments/exp_demo.py\", line 9, in <module>\n"
        "RuntimeError: boom\n"
        "DEBUG OUTPUT:\nDEBUG ANALYSIS\n"
        "  Exception : RuntimeError: boom\n"
        "  Source    : raise RuntimeError('boom')\n"
        "[OUTCOME]: RUNTIME_FAILED",
    ]
    ob = resolve_obligation(history, workspace=str(ws))
    # Disposable probes: no repair mode (free / other obligations only)
    assert ob is None or ob.get("mode") != "repair"


def test_instrument_failure_still_opens_repair(tmp_path: Path):
    """Broken astra_tools instrument still enters mode=repair."""
    root = tmp_path
    tools = root / "tools"
    tools.mkdir()
    (tools / "self_improve_queue.json").write_text("[]", encoding="utf-8")
    (root / "astra_tools").mkdir()
    (root / "astra_tools" / "fractals.py").write_text(
        "def sierpinski():\n    pass\n", encoding="utf-8"
    )
    ws = root / "astra_workspace"
    ws.mkdir()
    history = [
        "Step 1 [RUN]: RUN: astra_tools/fractals.py\n"
        "File: astra_tools/fractals.py\n"
        "Exception: SyntaxError: invalid syntax\n"
        "[OUTCOME]: RUNTIME_FAILED",
    ]
    ob = resolve_obligation(history, workspace=str(ws))
    assert ob is not None
    assert ob["mode"] == "repair"
    assert "fractals" in ob.get("filename", "")


def test_missing_surface_not_repair_obligation():
    """Archive-only DEBUG miss must not create mode=repair."""
    history = [
        "Step 1 [DEBUG]: DEBUG: validate_dominant_betti.py -> "
        "ERROR: 'validate_dominant_betti.py' not found in her active code surface. "
        "Archive-only matches found: astra_workspace\\paper_archive\\exp.py. "
        "CRITICAL: Do NOT read from paper_archive."
    ]
    from continuity import derive_obligation, _repairable
    assert _repairable(history[0]) is False
    ob = derive_obligation(history)
    assert ob is None or ob.get("mode") != "repair"


def test_si_from_queue_skips_stale_old_text(tmp_path: Path):
    root = tmp_path
    tools = root / "tools"
    tools.mkdir()
    (root / "continuity.py").write_text("fresh = 1\n", encoding="utf-8")
    (tools / "self_improve_queue.json").write_text(
        json.dumps([{
            "id": "STALE",
            "title": "stale",
            "target_file": "continuity.py",
            "old_text": "this string is not in the file",
        }]),
        encoding="utf-8",
    )
    ws = root / "astra_workspace"
    ws.mkdir()
    assert _si_from_queue(str(ws)) is None


def test_code_bug_not_reelevated_during_abandon_cooldown(tmp_path: Path, monkeypatch):
    """After auto-abandon, CODE_BUG history must not re-elevate the same target."""
    from continuity import (
        record_si_abandon,
        si_abandon_cooled,
        _active_self_improve,
        resolve_obligation,
    )
    root = tmp_path
    (root / "tools").mkdir()
    ws = root / "astra_workspace"
    ws.mkdir()
    monkeypatch.setenv("ASTRA_SI_ABANDON_COOLDOWN_SEC", "3600")
    record_si_abandon(
        root=str(root),
        target_file="dream_exec.py",
        error_type="TypeError",
        reason="attempts auto-abandoned",
    )
    assert si_abandon_cooled(
        root=str(root), target_file="dream_exec.py", error_type="TypeError"
    )
    history = [
        "Step 1 [CODE_BUG_DETECTED]: TypeError firing on consecutive cycles "
        "in dream_exec.py. SELF_IMPROVE required.",
    ]
    assert _active_self_improve(history, workspace=str(ws)) is None
    ob = resolve_obligation(history, workspace=str(ws))
    # CODE_BUG must not re-elevate during cooldown. B4 may still surface
    # QueueStarvation → GENERATE_SI_CANDIDATES (empty queue); that is not
    # a CODE_BUG re-elevation of dream_exec.py.
    if ob is not None and ob.get("mode") == "self_improve":
        assert ob.get("error_type") == "QueueStarvation", ob
        assert ob.get("required_next_move") == "GENERATE_SI_CANDIDATES"
        assert "dream_exec" not in str(ob.get("filename") or "")


def test_code_bug_elevates_when_cooldown_expired(tmp_path: Path, monkeypatch):
    from continuity import _active_self_improve
    import json
    import time

    root = tmp_path
    tools = root / "tools"
    tools.mkdir()
    ws = root / "astra_workspace"
    ws.mkdir()
    cool = {
        "entries": [{
            "ts": time.time() - 99999,
            "target": "dream_exec.py",
            "error_type": "TypeError",
            "reason": "old",
        }]
    }
    (tools / ".si_abandon_cooldown.json").write_text(
        json.dumps(cool), encoding="utf-8"
    )
    monkeypatch.setenv("ASTRA_SI_ABANDON_COOLDOWN_SEC", "60")
    history = [
        "Step 1 [CODE_BUG_DETECTED]: TypeError firing on consecutive cycles "
        "in dream_exec.py. SELF_IMPROVE required.",
    ]
    ob = _active_self_improve(history, workspace=str(ws))
    assert ob is not None
    assert ob["mode"] == "self_improve"


def test_attempts_quarantine_writes_cooldown(tmp_path: Path, monkeypatch):
    """Reconcile auto-abandon records cooldown for the snapshot target."""
    import datetime as _dt
    import json
    from dream_exec import ChainExecutorMixin
    from continuity import si_abandon_cooled
    from unittest.mock import MagicMock

    root = tmp_path
    tools = root / "tools"
    tools.mkdir()
    (root / "continuity.py").write_text("# live\n", encoding="utf-8")
    snap = {
        "description": "stuck",
        "target_file": "continuity.py",
        "pre_score": 1.0,
        "pre_commit": "abc",
        "timestamp": _dt.datetime.now().isoformat(timespec="seconds"),
        "attempts": 3,
    }
    (tools / ".self_mod_snapshot.json").write_text(
        json.dumps(snap), encoding="utf-8"
    )
    monkeypatch.setenv("ASTRA_SI_INFLIGHT_MAX_ATTEMPTS", "3")

    class _T(ChainExecutorMixin):
        pass

    t = _T.__new__(_T)
    t._root = str(root)
    t.brain = MagicMock()
    result, note = t._si_reconcile_inflight()
    assert result is None
    assert "auto-abandoned" in note
    assert si_abandon_cooled(root=str(root), target_file="continuity.py")


def test_clear_si_abandon_on_completed_mod(tmp_path: Path, monkeypatch):
    from continuity import record_si_abandon, clear_si_abandon_cooldown, si_abandon_cooled
    root = tmp_path
    (root / "tools").mkdir()
    monkeypatch.setenv("ASTRA_SI_ABANDON_COOLDOWN", "10")
    record_si_abandon(root=str(root), target_file="dream_exec.py", error_type="TypeError")
    assert si_abandon_cooled(root=str(root), target_file="dream_exec.py")
    clear_si_abandon_cooldown(root=str(root), target_file="dream_exec.py")
    assert not si_abandon_cooled(root=str(root), target_file="dream_exec.py")


def test_tick_si_abandon_cycles(tmp_path: Path, monkeypatch):
    from continuity import record_si_abandon, tick_si_abandon_cooldowns, si_abandon_cooled
    import json
    root = tmp_path
    (root / "tools").mkdir()
    monkeypatch.setenv("ASTRA_SI_ABANDON_COOLDOWN", "2")
    record_si_abandon(root=str(root), target_file="continuity.py", error_type="X")
    assert si_abandon_cooled(root=str(root), target_file="continuity.py")
    tick_si_abandon_cooldowns(root=str(root))
    assert si_abandon_cooled(root=str(root), target_file="continuity.py")
    tick_si_abandon_cooldowns(root=str(root))
    assert not si_abandon_cooled(root=str(root), target_file="continuity.py")


def test_signal_b_excludes_self_improve_blocks():
    """Signal B must not re-elevate SI from arbiter blocks under mode=self_improve."""
    from continuity import _active_self_improve

    si_only = [
        (
            f"Step {i} [EXPERIMENT]: EXPERIMENT: x | y -> "
            "[ARBITER] EXPERIMENT is illegal this cycle (mode=self_improve)"
        )
        for i in range(1, 6)
    ]
    assert _active_self_improve(si_only) is None

    record_thrash = [
        (
            f"Step {i} [EXPERIMENT]: EXPERIMENT: x | y -> "
            "[ARBITER] EXPERIMENT is illegal this cycle (mode=record_experiment)"
        )
        for i in range(1, 6)
    ]
    ob = _active_self_improve(record_thrash)
    assert ob is not None
    assert "ArbiterBlock" in ob["error_type"]
    assert "record_experiment" in ob["error_type"]

