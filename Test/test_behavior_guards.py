"""Unit tests for behaviour_guards (repair latch, quality, tool facts, drift, w2-w5)."""
from __future__ import annotations

from pathlib import Path

import behavior_guards as bg


def test_repair_latch_blocks_escape_experiment():
    msg, n, force = bg.repair_latch_refusal(
        "EXPERIMENT: fractal_scaling | print(1)",
        "exp_sierpinski_betti.py",
        0,
    )
    assert msg is not None
    assert "REPAIR LATCH" in msg
    assert n == 1
    assert "PATCH" in force or "sierpinski" in force


def test_repair_latch_allows_same_name_experiment():
    msg, n, force = bg.repair_latch_refusal(
        "EXPERIMENT: sierpinski_betti | from astra_tools.topology import dominant_b0",
        "exp_sierpinski_betti.py",
        2,
    )
    assert msg is None
    assert n == 0


def test_repair_latch_allows_matching_patch():
    msg, n, force = bg.repair_latch_refusal(
        "PATCH: paper/experiments/exp_sierpinski_betti.py | old | new",
        "exp_sierpinski_betti.py",
        3,
    )
    assert msg is None
    assert n == 0
    assert force == ""


def test_repair_latch_allows_inventory_verbs():
    for cmd in (
        "READ: astra_tools",
        "GREP: def | astra_tools",
        "DOCS: ripser",
        "DEBUG: exp_sierpinski_betti.py",
    ):
        msg, n, force = bg.repair_latch_refusal(cmd, "exp_sierpinski_betti.py", 1)
        assert msg is None, cmd


def test_repair_latch_escape_after_n():
    msg, n, force = bg.repair_latch_refusal(
        "EXPERIMENT: totally_new | print(1)",
        "exp_broken.py",
        bg.REPAIR_LATCH_ESCAPE_AFTER - 1,
    )
    assert msg is None
    assert n == 0


def test_ghost_filename_never_latches():
    msg, n, force = bg.repair_latch_refusal(
        "EXPERIMENT: anything | print(1)",
        "the failing script",
        3,
    )
    assert msg is None
    assert not bg.is_real_repair_filename("the failing script")
    assert not bg.is_real_repair_filename("")
    assert bg.is_real_repair_filename("exp_koch_curve_dimension.py")


def test_import_error_inventory_gate():
    msg, n, force = bg.repair_latch_refusal(
        "EXPERIMENT: koch_curve_dimension | from astra_tools.fractals import koch_curve",
        "exp_koch_curve_dimension.py",
        0,
        inventory_pending=True,
    )
    assert msg is not None
    assert "REPAIR INVENTORY" in msg
    assert force == "READ: astra_tools"

    # PATCH blocked until inventory
    msg2, _, force2 = bg.repair_latch_refusal(
        "PATCH: exp_koch_curve_dimension.py | a | b",
        "exp_koch_curve_dimension.py",
        0,
        inventory_pending=True,
    )
    assert msg2 is not None
    assert "INVENTORY" in msg2

    # READ astra_tools clears inventory and sets PATCH force
    msg3, _, force3 = bg.repair_latch_refusal(
        "READ: astra_tools",
        "exp_koch_curve_dimension.py",
        0,
        inventory_pending=True,
    )
    assert msg3 is None
    assert "PATCH" in force3


def test_curriculum_si_never_inventory_blocks_patch():
    """Milestone 2026-08-01: si_import_hint ImportError title must not block SI PATCH."""
    assert bg.is_curriculum_si_path("si_import_hint.py")
    assert bg.is_curriculum_si_path(
        "tools/curriculum_sandbox/si_import_hint.py"
    )
    assert not bg.is_curriculum_si_path("exp_koch_curve_dimension.py")

    # basename repair target alone must not latch inventory
    msg, n, force = bg.repair_latch_refusal(
        "PATCH: tools/curriculum_sandbox/si_import_hint.py | "
        "CURRICULUM_SI_LEVEL = 0  # run-aasi-seed-20260801 | "
        "CURRICULUM_SI_LEVEL = 1  # run-aasi-seed-20260801",
        "si_import_hint.py",
        0,
        inventory_pending=True,
    )
    assert msg is None

    # history must not active-repair on curriculum SI
    hist = [
        "Step 4 [EXPERIMENT]: EXPERIMENT: si_import_hint -> ERROR: "
        "ImportError: cannot import name x\n"
        "[REPAIR TARGET] for 'si_import_hint.py'\n"
        "[OUTCOME]: RUNTIME_FAILED",
    ]
    assert bg.active_repair_filename(hist) == ""


def test_stable_latch_key_does_not_reset_on_ghost():
    key, n = bg.stable_latch_key_update("koch_curve_dimension", "the failing script", 3)
    assert key == "koch_curve_dimension"
    assert n == 3
    key2, n2 = bg.stable_latch_key_update("koch_curve_dimension", "exp_koch_curve_dimension.py", 3)
    assert key2 == "koch_curve_dimension"
    assert n2 == 3
    key3, n3 = bg.stable_latch_key_update("koch_curve_dimension", "exp_other.py", 3)
    assert key3 == "other"
    assert n3 == 0


def test_import_error_inventory_hint():
    h = bg.import_error_inventory_hint(
        "exp_sierpinski_betti.py",
        "ImportError: cannot import name 'compute_betti' from 'astra_tools.topology'",
    )
    assert "BLOCKER" in h
    assert "READ: astra_tools" in h
    assert "INVENTORY REQUIRED" in h
    assert bg.import_error_inventory_hint("x.py", "RuntimeError: boom") == ""


def test_timeout_simplify_not_import():
    assert bg.is_timeout_failure("ERROR: RUN timed out at 60s. Process killed.")
    assert not bg.is_timeout_failure("ImportError: cannot import name x")
    hint = bg.timeout_simplify_hint("exp_sierpinski_betti.py")
    assert "SIMPLIFY" in hint
    assert "Do NOT PATCH" in hint or "do not PATCH" in hint.lower()


def test_missing_active_code_surface_and_archive():
    """Live 19:02 phrasing used 'active code surface' + archive-only."""
    msg = (
        "ERROR: 'validate_dominant_betti.py' not found in her active code surface. "
        "Archive-only matches found: astra_workspace\\paper_archive\\..."
    )
    assert bg.is_missing_code_surface(msg)
    assert bg.is_missing_code_surface(
        "ERROR: 'x.py' not found in her code surface (searched: workspace)"
    )
    assert bg.is_missing_code_surface(
        "ERROR: 'ripser_check.py' not found in Astra's code surface "
        "(searched: workspace, tools, archives)"
    )
    assert not bg.is_missing_code_surface("ImportError: cannot import name koch_curve")
    hint = bg.missing_surface_forge_hint("validate_dominant_betti.py")
    assert "FORGE" in hint
    assert "DEBUG archive" in hint or "Do NOT DEBUG" in hint
    # Fallback never returns bare DEBUG of a ghost
    fb = bg.repair_fallback_command("validate_dominant_betti.py", file_exists=False)
    assert fb.upper().startswith("FORGE") or "FORGE:" in fb.upper()
    assert not fb.upper().startswith("DEBUG:")
    fb2 = bg.repair_fallback_command("exp_real.py", file_exists=True)
    assert fb2.upper().startswith("EXPERIMENT:")


def test_result_quality_meta_claim_and_no_claim():
    assert bg.result_quality(
        'NOTE: that is a PLAN for how to do research ("define the project"), not a '
        "testable claim about the world -- no claim was created."
    ) == "bad"
    assert bg.result_quality(
        "ERROR: no claim 'C44'. HYPOTHESIZE it first, or use one of these existing "
        "claim ids: C10"
    ) == "bad"
    assert bg.result_quality("[REPAIR LATCH] Active repair target is 'x.py'.") == "bad"
    assert bg.result_quality("[REPAIR INVENTORY] ImportError repair") == "bad"
    assert bg.result_quality("SUCCESS: EXPERIMENT 'foo' ran.") is None
    assert bg.result_quality("HONESTY NOTE: demonstration") == "flagged"


def test_harvest_and_format_tool_facts():
    import hashlib
    from experiment_receipts import build_execution_receipt, ExecutionReport
    source = b"print(compute_betti())\n"
    command = "EXPERIMENT: circle | print(compute_betti())"
    receipt = build_execution_receipt(source_path="circle.py", source_bytes=source,
        source_after_sha256=hashlib.sha256(source).hexdigest(), argv=["python", "circle.py"],
        cwd="fixture", returncode=0, stdout="b0=1; b1=1", stderr="", started_at=1, completed_at=2)
    facts = bg.harvest_tool_facts(
        [], ExecutionReport("SUCCESS: EXPERIMENT circle", receipt, command), command=command,
    )
    assert any("b0=1" in f for f in facts)
    assert not any("ripser is available" in f for f in facts)
    block = bg.format_tool_facts_block(facts)
    assert "CARRIED OBSERVATIONS" in block


def test_roadmap_drift_cite_and_clear(tmp_path: Path):
    paper = tmp_path / "paper"
    paper.mkdir()
    (paper / "roadmap.txt").write_text(
        "# ROADMAP\n"
        "[ ] Step 1: Define biophilic design scope in VR environments\n"
        "[ ] Step 2: Research literature on biophilic design\n",
        encoding="utf-8",
    )
    history = [
        "Step 1 [EXPERIMENT]: EXPERIMENT: sierpinski_betti -> SUCCESS box_dimension=1.58",
        "Step 1 [EXPERIMENT]: EXPERIMENT: fractal_scaling -> SUCCESS dim=1.59",
        "Step 1 [EXPERIMENT]: EXPERIMENT: dominant_b0 -> SUCCESS clusters=1",
    ]
    n, cite, clear = bg.roadmap_drift_update(0, history, str(tmp_path))
    assert n >= 1
    n2, cite2, clear2 = n, None, False
    for _ in range(bg.ROADMAP_DRIFT_CITE_AFTER):
        n2, cite2, clear2 = bg.roadmap_drift_update(n2, history, str(tmp_path))
    assert cite2 is not None
    assert "ROADMAP DRIFT" in cite2
    n3, cite3, clear3 = n2, cite2, clear2
    for _ in range(bg.ROADMAP_DRIFT_CLEAR_AFTER + 2):
        n3, cite3, clear3 = bg.roadmap_drift_update(n3, history, str(tmp_path))
        if clear3:
            break
    assert clear3 is True


def test_active_repair_filename_from_snapshot():
    # Ticket 4: disposable exp_* never latches repair; forged instruments do.
    history = [
        "Step 1 [EXPERIMENT]: failed",
        "Step 1 [REPAIR TARGET]: Runtime failure produced an actionable traceback "
        "for 'fractals.py'. Exception: AttributeError: boom. "
        "Failing source: astra_tools/fractals.py line 12.",
    ]
    assert bg.active_repair_filename(history) == "fractals.py"
    # disposable exp_* probes are ignored
    assert bg.active_repair_filename([
        "Step 1 [REPAIR TARGET]: for 'exp_sierpinski_betti.py'. Exception: ImportError"
    ]) == ""
    # ghost not returned
    assert bg.active_repair_filename([
        "Step 1 [REPAIR TARGET]: for 'the failing script'. Exception: boom"
    ]) == ""
    # timeout not returned as repair target
    assert bg.active_repair_filename([
        "Step 1 [EXPERIMENT]: timed out at 60s for exp_big.py Traceback"
    ]) == ""


def test_repair_needs_inventory():
    history = [
        "Step 1 [REPAIR TARGET]: for 'exp_koch_curve_dimension.py'. "
        "Exception: ImportError: cannot import name 'koch_curve'. "
        "[INVENTORY REQUIRED] BLOCKER",
    ]
    assert bg.repair_needs_inventory(history) is True
    history2 = history + [
        "Step 2 [READ]: READ: astra_tools -> SUCCESS: listed modules",
    ]
    assert bg.repair_needs_inventory(history2) is False
