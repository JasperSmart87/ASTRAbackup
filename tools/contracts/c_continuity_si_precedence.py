# -*- coding: utf-8 -*-
"""Contract: continuity.resolve_obligation SI precedence + starvation guard.

Three invariants of continuity.py that were each won from a live failure and
each cost her a stalled cycle when they broke. All three are properties of
resolve_obligation, so this is a regression contract: it passes on the current
tree and must keep passing (must_fail_before=False for live use).

  1. In-flight snapshot BEATS an open queue task.
     "Live 2026-08-01: queue beat open snap -> required_next re-elected
     SELF_IMPROVE forever; model never saw exact PATCH as required move."
     If _si_from_queue is ever moved above _si_from_inflight_snapshot the
     half-finished edit is abandoned every cycle. The fixture below carries a
     genuinely electable queue task, so a reordering really does flip it.

  2. An in-flight snapshot whose edit is NOT yet on disk must surface the
     EXACT patch bytes (PATCH: <tgt> | <old> | <new>), and one whose edit IS
     on disk must surface SELF_IMPROVE: --post. Collapsing either branch back
     to a bare "SELF_IMPROVE" is what made the arc unfinishable.

  3. A workspace with NO tools/self_improve_queue.json is not a drained queue.
     Without this, QueueStarvation pre-empted derive_obligation in any fresh
     or restored tree -- and since omega_bridge does not whitelist mode
     "self_improve", the continuity layer then enforced nothing at all
     (fail-OPEN). Presence of the queue file is the precondition.
"""
from __future__ import annotations

import json
import tempfile
from pathlib import Path


def _workspace(tmp: Path, *, queue_task: bool, snapshot: dict | None,
               widget_body: str | None) -> Path:
    """Build a hermetic repo-shaped workspace.

    No project.json is written, so _si_queue_yields_to_her_time() stays False
    and the queue is genuinely electable.
    """
    tools = tmp / "tools"
    tools.mkdir(parents=True, exist_ok=True)
    if widget_body is not None:
        (tmp / "widget.py").write_text(widget_body, encoding="utf-8")
    if queue_task:
        (tools / "self_improve_queue.json").write_text(
            json.dumps([{
                "id": "Q-1",
                "title": "queue task that is genuinely electable",
                "target_file": "widget.py",
                "old_text": "ALPHA = 0",
                "status": "open",
                "done": None,
            }]),
            encoding="utf-8",
        )
    if snapshot is not None:
        (tools / ".self_mod_snapshot.json").write_text(
            json.dumps(snapshot), encoding="utf-8"
        )
    return tmp


_SNAP = {
    "target_file": "widget.py",
    "description": "raise ALPHA",
    "task_old_text": "ALPHA = 0",
    "task_new_text": "ALPHA = 1",
}


def test_queue_task_is_electable_on_its_own():
    """Guard the guard: the fixture's queue task must really win when alone.

    Without this, invariant 1 could pass for the wrong reason (a queue task
    that was never electable cannot lose a precedence contest).
    """
    from continuity import resolve_obligation

    with tempfile.TemporaryDirectory() as td:
        root = _workspace(Path(td), queue_task=True, snapshot=None,
                          widget_body="ALPHA = 0\n")
        ob = resolve_obligation(["Step 1 [EXPERIMENT] thrash"],
                                workspace=str(root))
        assert ob is not None
        assert str(ob.get("error_type") or "").startswith("QueueTask("), ob
        assert ob.get("mode") == "self_improve"


def test_inflight_snapshot_outranks_open_queue_task():
    """Invariant 1: the unfinished edit is finished before a new one starts."""
    from continuity import resolve_obligation

    with tempfile.TemporaryDirectory() as td:
        root = _workspace(Path(td), queue_task=True, snapshot=_SNAP,
                          widget_body="ALPHA = 0\n")
        ob = resolve_obligation(["Step 1 [EXPERIMENT] thrash"],
                                workspace=str(root))
        assert ob is not None
        assert ob.get("error_type") == "InFlightSnapshot", ob
        assert not str(ob.get("error_type") or "").startswith("QueueTask(")


def test_inflight_edit_not_on_disk_requires_exact_patch_bytes():
    """Invariant 2a: required_next_move carries old|new verbatim."""
    from continuity import resolve_obligation

    with tempfile.TemporaryDirectory() as td:
        root = _workspace(Path(td), queue_task=False, snapshot=_SNAP,
                          widget_body="ALPHA = 0\n")
        ob = resolve_obligation([], workspace=str(root))
        assert ob is not None
        assert ob.get("required_next_move") == (
            "PATCH: widget.py | ALPHA = 0 | ALPHA = 1"
        ), ob.get("required_next_move")


def test_inflight_edit_already_on_disk_requires_post():
    """Invariant 2b: edit landed -> close the arc, do not re-elect it."""
    from continuity import resolve_obligation

    with tempfile.TemporaryDirectory() as td:
        root = _workspace(Path(td), queue_task=False, snapshot=_SNAP,
                          widget_body="ALPHA = 1\n")
        ob = resolve_obligation([], workspace=str(root))
        assert ob is not None
        assert ob.get("required_next_move") == "SELF_IMPROVE: --post", ob
        assert "PATCH:" not in str(ob.get("required_next_move"))


def test_absent_queue_file_is_not_starvation():
    """Invariant 3: no SI subsystem != drained queue (the fail-OPEN bug)."""
    from continuity import resolve_obligation

    with tempfile.TemporaryDirectory() as td:
        root = _workspace(Path(td), queue_task=False, snapshot=None,
                          widget_body=None)
        assert not (root / "tools" / "self_improve_queue.json").is_file()
        ob = resolve_obligation(["Step 1 [EXPERIMENT] thrash"],
                                workspace=str(root))
        got = str((ob or {}).get("error_type") or "")
        assert got != "QueueStarvation", ob


def test_empty_queue_file_is_starvation():
    """Complement of invariant 3: a queue that exists and is empty DOES starve.

    Pins the boundary from the other side, so invariant 3 cannot be
    'fixed' by disabling starvation detection altogether.
    """
    from continuity import resolve_obligation

    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        (root / "tools").mkdir(parents=True, exist_ok=True)
        (root / "tools" / "self_improve_queue.json").write_text(
            "[]", encoding="utf-8"
        )
        ob = resolve_obligation(["Step 1 [EXPERIMENT] thrash"],
                                workspace=str(root))
        assert ob is not None
        assert ob.get("error_type") == "QueueStarvation", ob
        assert ob.get("required_next_move") == "GENERATE_SI_CANDIDATES"
