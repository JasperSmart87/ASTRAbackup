#!/usr/bin/env python3
"""
self_eval.py -- ASTRA capability benchmark.

Runs a curated, stable subset of the test suite and reports a
normalised score [0.0 – 1.0].  ASTRA calls this before and after
any self-modification to verify she has not regressed.

Usage:
    python3 tools/self_eval.py              # print score to stdout
    python3 tools/self_eval.py --json       # machine-readable output
    python3 tools/self_eval.py --baseline   # write baseline score file

Exit codes:
    0  score >= baseline (or no baseline recorded)
    1  score < baseline  (regression detected)
    2  test runner error
"""
from __future__ import annotations
import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

# ---------------------------------------------------------------------------
# Venv-aware Python interpreter.
# When self_eval runs as a subprocess of the dream cycle, sys.executable is
# the system Python (e.g. /usr/bin/python3) which has no pytest installed.
# Detect the project venv explicitly so pytest always runs from the venv.
# Live 2026-06-25 P0.3: eval returned 0/0 (false zero) → trust level stuck
# at 0, safety gate blind, all P4.x self-improvement gated behind this.
# ---------------------------------------------------------------------------
def _find_venv_python() -> str:
    import os as _os
    root = Path(__file__).parent.parent
    for candidate in [
        root / ".venv" / "Scripts" / "python.exe",   # Windows
        root / ".venv" / "bin" / "python",           # Linux/macOS
        root / "venv"  / "Scripts" / "python.exe",
        root / "venv"  / "bin" / "python",
    ]:
        if candidate.exists() and _os.access(str(candidate), _os.X_OK):
            # Skip Windows PE binaries when running on Linux/macOS
            if str(candidate).endswith(".exe") and sys.platform != "win32":
                continue
            return str(candidate)
    return sys.executable  # fallback: system Python

PYTHON = _find_venv_python()

# Run 46 (2026-07-13, Bug O root cause): while ASTRA generates on CPU
# (REPENG at ~1.5 tok/s) the whole machine crawls; the 90s single-process
# fast tier then times out, reports total=0, and the checkpoint gate rightly
# refuses to judge -- which deadlocked an already-finished apprentice arc
# all night. Give the gate room to breathe under load; override with
# ASTRA_EVAL_TIMEOUT (seconds).
try:
    FAST_TIMEOUT = int(os.environ.get("ASTRA_EVAL_TIMEOUT", "600"))
except ValueError:
    FAST_TIMEOUT = 300

# ---------------------------------------------------------------------------
# Suite definition -- only tests that are self-contained and reliably pass.
# Grouped by capability area so partial failures are interpretable.
# ---------------------------------------------------------------------------
SUITE: dict[str, list[str]] = {
    "continuity":  ["test_continuity_ledger.py", "test_continuity_command.py"],
    "experiments": ["test_experiment_harness.py"],
    "commands":    ["test_command_model.py", "test_no_pipe_verbs.py"],
    "patching":    ["test_patch_placeholder_rejection.py",
                    "test_patch_diagnostics.py",
                    "test_patch_path_pipe_verifier.py"],
    "coder":       ["test_coder_paths.py"],
    "prompts":     ["test_dream_prompts.py"],
    "omega":       ["test_omega.py",
                    "test_omega_bridge_continuity_enforcement.py",
                    "test_omega_bridge_normalise.py",
                    "test_omega_bridge_stagnation.py"],
    "lifecycle":   ["test_dream_cycle_lifecycle.py"],
    "self_improve": ["test_self_improve.py"],
    "propose_verb":  ["tools/test_propose_verb.py"],  # file lives in tools/, not root (audit 2026-06-28)
    "mirror":      ["test_mirror.py", "test_mirror_prompt_injection.py"],  # self-model calibration + prompt injection (audit pass-2 / phase C)
    "types":       ["test_types_mypy.py"],  # mypy type-check gate on curated clean core modules (phase D / D4)
    "trust":       ["test_trust_gate_phase_e.py", "test_arbiter_si_latch.py"],  # trust-gate invariants + self_improve latch/priority (phase E / B1 hardening)
    "shadow":      ["test_multi_shadow.py"],  # competitive multi-candidate race selection (D3 core)
    "whitelist":   ["test_whitelist_coverage.py"],  # truth-grounds base self-mod whitelist files (honesty.py, affect.py) so autonomous mods get a real eval delta (audit 2026-07-08)
    "verifier":    ["test_verifier_grounding.py"],  # second-skin: proofreader sees target-file content, prescriptive aborts (Jasper design, 2026-07-08)
    "installs":    ["test_install_guard.py"],  # dependency-confusion guard: local module names never pip-installed from PyPI (live 2026-07-08 21:59)
    "offline":     ["test_offline_research_hint.py"],
    "local_pkg":   ["test_install_local_module.py"],
    "inflight_law": ["test_inflight_patch_law.py"],
    "state_res": ["test_state_resilience.py"],
    "apprentice":  ["test_si_apprentice.py"],
    "value_ice":   ["test_value_ice.py"],
    "value_reflection": ["test_value_reflection.py"],  # reflect-and-name principles on rotate  # value cooldown: bench an abandoned theme's value for a spell, thaw at full strength, CORE never touched (Jasper, 2026-07-13)
    "coping":      ["test_coping_learning.py"],  # learner anti-superstition rules (memory-hygiene audit 2026-07-12)  # human-pre-approved concrete self-fix queue (option B, 2026-07-12)  # PATCH-at-inflight-target universal + prose placeholder + cross-file repeat (live 2026-07-10 19:16-19:29)  # own-tool INSTALL refusal + real pip error surfaced (live 2026-07-10 15:31)  # prescriptive offline steer when web research fails (live 2026-07-08 22:16)
    "phantom":     ["test_phantom_selfheal.py"],  # missing_files self-heals vs disk (live 2026-07-08 22:15)
    "confab":      ["test_record_confabulation_guard.py",
                    "test_no_placeholder_record_handoff.py"],  # RECORD rejects numbers no experiment printed; run-7 handoff structural rule
    "si_gate":     ["test_si_target_gate.py"],  # E-P3-17: SELF_IMPROVE validates target (whitelist+disk) BEFORE snapshotting; stale in-flight replacement is auditable (live 2026-07-08 19:50)
    "si_reconcile": ["test_si_reconcile.py"],  # E-P3-18: in-flight SI snapshots revalidated at every touchpoint; stale orphans quarantined by rename (live 2026-07-09 04:06)
    "sleep":       ["test_sleep_verb.py"],
    "si_auto_shadow": ["test_si_auto_shadow.py"],  # D3 auto multi_shadow during SI
    "offline_maint": ["test_offline_maintenance.py"],  # offline dream uses aggregate()
  # SLEEP verb + sleep ledger: self-restart with continuity, rate-limited, crash-wake rollback note (Jasper, 2026-07-09)
    "tvstub":      ["test_torchvision_stub.py"],  # torchvision stub survives deep module imports (transformers image_utils); Layer 2 RepE stays alive (live 2026-07-09 11:45)
    "fallback":    ["test_fallback_ratelimit.py"],  # deterministic-fallback rate limit: same substitution max once per 10 min, both activate copies (live 2026-07-09 13:09)
    "hygiene":     ["test_import_hygiene.py"],  # E13 fork quarantine: no sys.path pollution with astra_v4/ or Backup/; bare imports must bind ROOT copies (audit 2026-07-08 Run 4)
    "forge_guard": ["test_forge_overwrite_guard.py"],  # E-P3-23 stub-over-working-tool blocked; E-P3-22 constant-laundering RECORD refused (live 2026-07-09 15:33/15:12)
    "critic":      ["test_critic.py"],            # Phase 2 (Run 46): numeric critic -- forecast, advantage, calibration
    "advantage":   ["test_advantage_updates.py"],  # Phase 3 (Run 46): clipped advantage updates + anti-superstition lesson gate
    "actor":       ["test_actor_coupling.py"],     # Phase 4 (Run 46): flag-gated candidate selection + trust ledger line
    "thrash":      ["test_thrash_rotate.py"],      # outcome-based rotation (Jasper, 2026-07-15)
    "tool_gate":   ["test_tool_gate.py"],
    "format_heal": ["test_format_heal.py"],       # whitespace-only reformat of flattened one-liners (Run 54, 2026-07-18)
    "faces":       ["test_faces.py"],             # face reading ported from Vesper: known-face ID + gaze heuristic (Run 57, 2026-07-18)
    "stub_guard":  ["test_stub_guard.py"],        # reject empty-body stub whose None result is consumed (Run 60, 2026-07-20)
    "exp_resolve": ["test_exp_name_resolve.py"],   # bare experiment name -> exp_-prefixed file, last resort (Run 61, 2026-07-20)
    "patch_exp":   ["test_patch_exp_fallback.py"],  # PATCH bare experiment name -> exp_ file, scoped to paper/experiments (Run 67, 2026-07-20)
    "tool_hint":   ["test_tool_import_hint.py"],   # undefined-name gate suggests exact astra_tools import (Run 70, 2026-07-21)
    "tmpl_guard":  ["test_template_field_guard.py"],  # reject help-text placeholder fields in DRAFT/RECORD/CITE (Run 71, 2026-07-21)
    "patch_wholefile": ["test_patch_wholefile.py"],  # one-pipe PATCH -> whole-file rewrite (2026-07-21)
    "corpus":      ["test_corpus.py"],   # P5.0 arc corpus harvester: curated (context->command) pairs (2026-07-21)
    "corpus_hook": ["test_corpus_harvest_hook.py"],  # P5.0 live wiring: omega_bridge harvests certified arcs (2026-07-21)
    "adapter_eval":  ["test_adapter_eval.py"],   # P5.1 behavioral eval gate (2026-07-21)
    "adapter_train": ["test_adapter_train.py"],  # P5.2 train/checkpoint/eval/rollback harness (2026-07-21)
    "adapter_ledger": ["test_adapter_ledger_io.py"],  # P5.4 trust ledger + sleep-triggered self-update proposal (2026-07-21)
    "architect_local": ["test_local_architect.py"],  # P5.5 local adaptable architect: routing + fallback safety (2026-07-21)
    "repeng_device": ["test_repeng_device.py"],  # P5.5 pin the steerer off-GPU so the 4-bit architect keeps VRAM (2026-07-22)
    "vision_local": ["test_local_vision.py"],  # P5.6 local eyes (Gemma-3n) routing + GPU-borrow safety (2026-07-22)
    "identity_corpus": ["test_identity_corpus.py"],  # P6 identity training data + fmt (2026-07-23)
    "identity_eval": ["test_identity_eval.py"],  # P6 identity honesty gate (2026-07-23)
    "identity_cycle": ["test_identity_cycle.py"],  # P6 dual-gate training orchestration (2026-07-23)
    "embed_local": ["test_embedder_local.py"],  # P5.5 in-process embeddings so ASTRA needs no LM Studio (2026-07-22)
    "outcome_verdict": ["test_outcome_verdict.py"],  # Run 85 EXPERIMENT_RAN verdict shows computed output, not save boilerplate (2026-07-21)
    "ellipsis_guard": ["test_ellipsis_guard.py"],  # Run 86 reject `data = ...` bare-Ellipsis placeholder before run (2026-07-21)
    "themes":      ["test_themes.py"],  # Run 87 content-word theme similarity: stop rotation re-synthesising the same attractor (2026-07-22)
    "tool_ghost_lib": ["test_tool_ghost_lib.py"],  # Run 88 reject self-authored tool that uses np/pd/plt without importing it (2026-07-22)
    "arbiter_carveout": ["test_astra_v4.py::TestEnforcementSingleLaw"],  # Run 66: ready-PATCH carve-out despite forbidding mode; self_improve stays dominant
    "loop_fine":   ["test_loop_fine.py"],          # escalating fine on circling concepts incl. RESEARCH loops (Run 64, 2026-07-20)          # instrument-tier gate: astra_tools writes must pass their own selftest (Run 52, 2026-07-18)      # outcome-based rotation: step-creep-proof dead-inquiry escape (Jasper, 2026-07-15)
    "relevance":   ["test_relevance_gate.py"],  # E-P3-21: kind=experiment RECORD must MEASURE the claim; method-only (topology) overlap is not relevance; both activate copies welded (Run 26, 2026-07-09)
    "golden":      ["test_golden_path.py", "test_guard_liveness.py"],  # SPEC_GOLDEN_PATH_TEST: harness without model + guard graph
    "run8_adapt":  ["test_run8_adaptation.py"],  # ADVICE_FOR_GROK_RUN8: identical-fail + post-error OBSERVATION/BLOCKER + loop escalate
    "run9_meas":   ["test_run9_measured_status.py"],  # ADVICE_FOR_GROK_RUN9: MEASURED vs SYSTEM STATUS + measurement-destroy PATCH
    "run10_reg":   ["test_run10_regressions.py"],  # ADVICE_FOR_GROK_RUN10: checkpoint≠EXPERIMENT_RAN, EXPERIMENT scaffold, RepEng defaults
    "run11_ouro":  ["test_run11_ouroboros.py"],  # ADVICE_FOR_GROK_RUN11: no poisoned RECORD fallback; label-vs-call
    "norm_ops":    ["test_command_normalisation_preserves_operators.py"],  # ADVICE_FOR_GROK_RUN12: * must not strip multiply
    "run13_gram":  ["test_run13_grammar_and_shrink.py"],  # ADVICE_FOR_GROK_RUN13: ; for refuse; shrink skip; vision GPU
    "call_schemas": ["test_call_schemas.py"],  # C1: typed CALL arguments, refusal with the legal values, correction in the same turn (2026-09-02)
    "history_speakers": ["test_history_speakers.py"],  # A1: who said what in her working context; the unplaced-speaker line (2026-09-02)
    "remember_tool": ["test_remember_tool.py"],  # A2: the people book returns the biography; remember() keeps one thing (2026-09-02)
    "system_askers": ["test_system_askers.py"],  # A3: the easel and the game table are registered askers, not people (2026-09-02)
    "thread_gist": ["test_thread_gist.py", "test_retained_calls.py"],  # B1: the thread survives compaction; a retained call stays one more turn (2026-09-02)
    "turn_reflection": ["test_turn_reflection.py"],  # B2: every few turns she is asked what is worth keeping; NONE keeps nothing (2026-09-02)
    "discord": ["test_discord_mirror.py", "test_discord_bridge.py", "test_discord_app.py"],  # F: her own Discord: the mirror, the bridge against fakes, the turns and visits (2026-09-02)
    "games": ["test_games_table.py", "test_game_sitting.py"],  # C2: the game table and the three games; a sitting through her own PLAY lines (2026-09-02)
    "puzzle_bench": ["test_puzzle_bench.py"],  # C3: the standing puzzle test, scored with a stub solver (no model) (2026-09-02)
    "persona_gguf": ["test_adapter_merge_gguf.py"],  # D: the merge-and-export gates, with the heavy steps stubbed (2026-09-02)
    "barge_in": ["test_mouth_stop.py"],  # E: her mouth can be stopped, and she is told she was cut off (2026-09-02)
}

BASELINE_FILE  = Path(__file__).parent / "self_eval_baseline.json"
# Fast gate tier for self_checkpoint --pre/--post. Deterministic, quick groups only,
# run in ONE pytest process (single cold-import). Excludes self_improve (it calls
# self_checkpoint -> would recurse into the eval), and the slow organism/IO groups
# lifecycle/patching/propose_verb. (audit 2026-06-28)
FAST_GROUPS = ["continuity", "experiments", "commands", "coder", "prompts", "omega", "mirror", "trust", "shadow", "whitelist", "verifier", "installs", "offline", "phantom", "confab", "si_gate", "si_reconcile", "sleep", "si_auto_shadow", "offline_maint", "tvstub", "fallback", "forge_guard", "relevance", "local_pkg", "inflight_law", "state_res", "apprentice", "coping", "critic", "advantage", "actor", "value_ice", "value_reflection", "thrash", "tool_gate", "format_heal", "faces", "stub_guard", "exp_resolve", "patch_exp", "tool_hint", "tmpl_guard", "patch_wholefile", "corpus", "corpus_hook", "adapter_eval", "adapter_train", "adapter_ledger", "architect_local", "outcome_verdict", "ellipsis_guard", "themes", "tool_ghost_lib", "loop_fine", "arbiter_carveout", "repeng_device", "embed_local", "vision_local", "identity_corpus", "identity_eval", "identity_cycle", "aasi_detect", "aasi_ghost", "golden", "run8_adapt", "run9_meas", "run10_reg", "run11_ouro", "norm_ops", "run13_gram", "call_schemas", "history_speakers", "remember_tool", "system_askers", "thread_gist", "turn_reflection", "discord", "games", "puzzle_bench", "persona_gguf", "barge_in", "hygiene"]  # hygiene LAST: collects after every other file, so runtime path-pollution from any of them fails loudly. golden: harness path without model (skips when nested under SI eval).
# aasi_detect / aasi_ghost: ASTRA-owned groups (P4.1) in self_eval_astra_ext.json.

# A1: ASTRA-owned groups report but never feed graded score / delta.
ASTRA_OWNED_GROUPS = frozenset({"aasi_detect", "aasi_ghost"})
HUMAN_FAST_GROUPS = [g for g in FAST_GROUPS if g not in ASTRA_OWNED_GROUPS]

ASTRA_SUITE_EXT = Path(__file__).parent / "self_eval_astra_ext.json"


def _load_astra_extensions() -> dict:
    """Load ASTRA-contributed test groups from self_eval_astra_ext.json.

    Format: {"group_name": ["test_file.py", ...], ...}
    ASTRA adds groups here via SELF_IMPROVE: tools/self_eval.py after she
    earns trust level 2 (6 successful self-modifications, no rollbacks).
    Phase 4.1 entry: first group is aasi_detect (detect→SI + behavior_guards).
    Returns empty dict if the file is absent or malformed.
    """
    if not ASTRA_SUITE_EXT.exists():
        return {}
    try:
        ext = json.loads(ASTRA_SUITE_EXT.read_text(encoding="utf-8"))
        return {k: v for k, v in ext.items() if isinstance(v, list)} if isinstance(ext, dict) else {}
    except Exception:
        return {}


# ---------------------------------------------------------------------------
# Where the tests actually live.
#
# THE GATE WENT BLIND ON 2026-08-03. pytest.ini records the cause in its own
# comments: "The 146 root-level tests were moved into `Test/` on 2026-08-03."
# SUITE below still names them at the repo root, so every group invoked pytest
# with a path that no longer existed, pytest answered "file or directory not
# found", collected nothing, and the summary parser read 0 passed / 0 failed.
# The checkpoint then did exactly the right thing with that -- "EVAL
# UNAVAILABLE (0 tests ran) -- a blind gate cannot protect a self-modification"
# -- and aborted every --pre. Her entire self-improvement arc has been blocked
# since, by a directory rename.
#
# Resolving against the directories tests may live in, rather than assuming
# the root, means the next reorganisation cannot silently blind the gate again.
# ---------------------------------------------------------------------------
_TEST_DIRS = ("", "Test", "tools")


def _resolve_test_paths(files: list[str]) -> tuple[list[str], list[str]]:
    """Map suite entries onto real files. Returns (resolved, unresolved).

    Entries may carry a ``::NodeId`` selector, which is preserved. An entry
    that cannot be resolved is REPORTED, never dropped quietly: a gate suite
    that shrinks without saying so lets a regression through in the gap.
    """
    root = Path(__file__).parent.parent
    resolved: list[str] = []
    unresolved: list[str] = []
    for entry in files:
        path_part, sep, node = str(entry).partition("::")
        found = None
        for candidate in (path_part, Path(path_part).name):
            for d in _TEST_DIRS:
                rel = f"{d}/{candidate}" if d else candidate
                if (root / rel).is_file():
                    found = rel
                    break
            if found:
                break
        if found:
            resolved.append(found + sep + node if sep else found)
        else:
            unresolved.append(entry)
    if unresolved:
        print(
            "[self_eval] {} suite entr{} could not be located and will NOT be "
            "graded: {}".format(
                len(unresolved),
                "y" if len(unresolved) == 1 else "ies",
                ", ".join(unresolved[:8]),
            ),
            file=sys.stderr, flush=True,
        )
    return resolved, unresolved


def run_group(name: str, files: list[str], project_root: Path) -> dict:
    """Run one capability group; return {passed, failed, errors, duration}."""
    start = time.time()
    files, _unresolved = _resolve_test_paths(files)
    if not files:
        return {"passed": 0, "failed": 0, "errors": 1,
                "duration": 0.0, "rc": -1, "unresolved": len(_unresolved)}
    try:
        # The FULL battery must also declare itself (the fast path
        # already did): without this, golden's own SI --pre/--post
        # re-entered the battery, the battery re-entered golden, and
        # only the 120s timeout broke the recursion -- read as
        # errors:1, a graded dip, and a false ROLLBACK (live
        # 2026-08-25 15:19, the stage-6 failure). NOTE: this file is
        # in the SI snapshot list -- an uncommitted edit here gets
        # rolled back by the very machinery it fixes (it happened,
        # 16:0x today). Commit eval-file edits before running golden.
        _genv = dict(os.environ)
        _genv["ASTRA_IN_SELF_EVAL"] = "1"
        result = subprocess.run(
            [PYTHON, "-m", "pytest", "--tb=no", "-q"] + files,
            capture_output=True, text=True, cwd=str(project_root),
            # 300, not 120: test_self_improve.py runs real SI cycles with
            # subprocesses and takes ~122s. At 120 it was killed 1.8s from
            # the end, scored errors=1, and the resulting graded dip rolled
            # her work back twice (2026-08-05, 2026-08-31).
            timeout=300, env=_genv,
        )
    except subprocess.TimeoutExpired:
        # A frozen group becomes a visible error, never an infinite freeze.
        return {"passed": 0, "failed": 0, "errors": 1,
                "duration": round(time.time() - start, 2), "rc": -1,
                "timed_out": True}
    duration = round(time.time() - start, 2)
    stdout = result.stdout
    # Parse pytest summary line, e.g. "42 passed, 3 failed in 1.2s"
    passed = failed = errors = 0
    for line in stdout.splitlines():
        if " passed" in line or " failed" in line or " error" in line:
            parts = line.split()
            for i, part in enumerate(parts):
                if part == "passed" and i > 0:
                    try: passed = int(parts[i - 1])
                    except ValueError: pass
                if part in ("failed", "error") and i > 0:
                    try: failed += int(parts[i - 1])
                    except ValueError: pass
    return {
        "passed": passed, "failed": failed,
        "errors": errors, "duration": duration,
        "rc": result.returncode,
    }



def _capability_overlay(*, live: bool = False) -> float | None:
    """U1/A2 hook: tools/capability_score.json or live capability_bench run.

    Written by `python -m tools.capability_bench --score`. When present,
    multi_shadow ranks on this number; suite score is a regression veto only.
    Set ASTRA_CAP_LIVE=1 to recompute the battery on every eval (slower).
    """
    try:
        if live or os.environ.get("ASTRA_CAP_LIVE", "0") == "1":
            try:
                from capability_bench import evaluate as _cap_eval, write_score_overlay
                rep = _cap_eval(include_held_out=False)
                write_score_overlay(rep)
                return float(rep.get("capability_score", 0.0))
            except Exception as _e:
                print(f"[self_eval.py] suppressed: {_e}", flush=True)
        p = Path(__file__).parent / "capability_score.json"
        if not p.is_file():
            return None
        data = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(data, dict) and data.get("score") is not None:
            return float(data["score"])
        if isinstance(data, (int, float)):
            return float(data)
    except Exception:
        return None
    return None


def _composite_score(graded: float, capability: float | None) -> float:
    """A2: w_reg * graded_score + w_cap * capability_score (CONFIG/env)."""
    try:
        w_cap = float(os.environ.get("ASTRA_CAP_WEIGHT", "0.7"))
    except ValueError:
        w_cap = 0.7
    try:
        w_reg = float(os.environ.get("ASTRA_REG_WEIGHT", "0.3"))
    except ValueError:
        w_reg = 0.3
    if capability is None:
        return round(float(graded), 4)
    s = w_reg + w_cap
    if s <= 0:
        w_reg, w_cap, s = 0.3, 0.7, 1.0
    w_reg, w_cap = w_reg / s, w_cap / s
    return round(w_reg * float(graded) + w_cap * float(capability), 4)


def evaluate(project_root: Path) -> dict:
    groups: dict[str, dict] = {}
    # Merge ASTRA-contributed test groups (trust level 2+)
    full_suite = {**SUITE, **_load_astra_extensions()}
    graded_passed = graded_tests = 0
    astra_passed = astra_tests = 0
    for name, files in full_suite.items():
        g = run_group(name, files, project_root)
        groups[name] = g
        n = g["passed"] + g["failed"] + g["errors"]
        if name in ASTRA_OWNED_GROUPS:
            # A1: report but never feed graded score / delta
            astra_passed += g["passed"]
            astra_tests += n
        else:
            graded_passed += g["passed"]
            graded_tests += n
    score = round(graded_passed / graded_tests, 4) if graded_tests else 0.0
    astra_score = round(astra_passed / astra_tests, 4) if astra_tests else None
    # A group that timed out was not measured -- it did not fail. Saying so
    # is the difference between "the edit broke tests" and "we did not find
    # out", and only the first is grounds for rolling anything back.
    _unmeasured = sorted(k for k, g in groups.items() if g.get("timed_out"))
    out = {
        "score":        score,          # graded suite (regression floor)
        "graded_score": score,
        "passed":       graded_passed,
        "total":        graded_tests,
        "groups":       groups,
        "incomplete":   bool(_unmeasured),
        "unmeasured":   _unmeasured,
        "timestamp":    time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    if astra_score is not None:
        out["astra_score"] = astra_score
        out["astra_passed"] = astra_passed
        out["astra_total"] = astra_tests
    _cap = _capability_overlay()
    if _cap is not None:
        out["capability_score"] = round(float(_cap), 4)
        out["delta_score"] = _composite_score(score, _cap)
        # multi_shadow U1 ranks on capability_score; SI delta can use delta_score
        out["composite_score"] = out["delta_score"]
    return out


def load_baseline() -> float | None:
    if not BASELINE_FILE.exists():
        return None
    try:
        return float(json.loads(BASELINE_FILE.read_text())["score"])
    except Exception:
        return None


def _parse_pytest_counts(stdout: str) -> tuple:
    """Return (passed, failed, errors) from pytest -q summary lines."""
    passed = failed = errors = 0
    for line in (stdout or "").splitlines():
        if " passed" in line or " failed" in line or " error" in line:
            parts = line.replace(",", " ").split()
            for i, part in enumerate(parts):
                if part == "passed" and i > 0:
                    try:
                        passed = int(parts[i - 1])
                    except ValueError as _e:
                        print(f"[self_eval.py] suppressed: {_e}", flush=True)
                if part == "failed" and i > 0:
                    try:
                        failed = int(parts[i - 1])
                    except ValueError as _e:
                        print(f"[self_eval.py] suppressed: {_e}", flush=True)
                if part in ("error", "errors") and i > 0:
                    try:
                        errors = int(parts[i - 1])
                    except ValueError as _e:
                        print(f"[self_eval.py] suppressed: {_e}", flush=True)
    return passed, failed, errors


def evaluate_fast(project_root: Path) -> dict:
    """Fast gate: HUMAN_FAST_GROUPS feed graded score; ASTRA-owned report only.

    Gradient A1: optimizer must not own the grader. ASTRA_OWNED_GROUPS never
    enter score/delta. evaluate_fast returns graded score + optional astra_score.
    """
    full_suite = {**SUITE, **_load_astra_extensions()}
    human_files = []
    for g in HUMAN_FAST_GROUPS:
        human_files.extend(full_suite.get(g, []))
    astra_files = []
    for g in ASTRA_OWNED_GROUPS:
        astra_files.extend(full_suite.get(g, []))
    human_files, _human_unresolved = _resolve_test_paths(human_files)
    astra_files, _astra_unresolved = _resolve_test_paths(astra_files)
    start = time.time()
    try:
        # Nested SI --pre/--post must not re-enter golden (would recurse).
        _env = dict(os.environ)
        _env["ASTRA_IN_FAST_EVAL"] = "1"
        r = subprocess.run(
            [PYTHON, "-m", "pytest", "--tb=no", "-q"] + human_files,
            capture_output=True, text=True, cwd=str(project_root),
            timeout=FAST_TIMEOUT,
            env=_env,
        )
    except subprocess.TimeoutExpired:
        return {"score": 0.0, "graded_score": 0.0, "passed": 0, "total": 0,
                "groups": {}, "fast": True, "timed_out": True,
                "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S")}
    passed, failed, errors = _parse_pytest_counts(r.stdout)
    total = passed + failed + errors
    score = round(passed / total, 4) if total else 0.0
    result = {
        "score": score,
        "graded_score": score,
        "passed": passed,
        "total": total,
        "groups": {
            "fast": {
                "passed": passed,
                "failed": failed + errors,
                "rc": r.returncode,
                "duration": round(time.time() - start, 2),
            }
        },
        "fast": True,
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    # Informational ASTRA-owned score (never feeds delta)
    if astra_files:
        try:
            ra = subprocess.run(
                [PYTHON, "-m", "pytest", "--tb=no", "-q"] + astra_files,
                capture_output=True, text=True, cwd=str(project_root),
                timeout=min(FAST_TIMEOUT, 60),
                env=_env,
            )
            ap, af, ae = _parse_pytest_counts(ra.stdout)
            at = ap + af + ae
            if at:
                result["astra_score"] = round(ap / at, 4)
                result["astra_passed"] = ap
                result["astra_total"] = at
        except Exception as _e:
            print(f"[self_eval.py] suppressed: {_e}", flush=True)
    if total == 0 and not result.get("timed_out"):
        result["stderr_tail"] = (r.stderr or "")[-800:]
        result["stdout_tail"] = (r.stdout or "")[-800:]
    # A2: capability into delta surface (same fields as evaluate())
    _cap = _capability_overlay()
    if _cap is not None:
        result["capability_score"] = round(float(_cap), 4)
        result["delta_score"] = _composite_score(score, _cap)
        result["composite_score"] = result["delta_score"]
    return result


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json",     action="store_true", help="Machine-readable output")
    ap.add_argument("--baseline", action="store_true", help="Save current score as baseline")
    ap.add_argument("--fast",     action="store_true", help="Run only the fast deterministic gate tier")
    args = ap.parse_args()

    project_root = Path(__file__).parent.parent
    result = evaluate_fast(project_root) if args.fast else evaluate(project_root)
    baseline = load_baseline()

    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(f"\n=== ASTRA Self-Eval ===")
        print(f"Score:  {result['score']:.4f}  ({result['passed']}/{result['total']} tests)")
        if baseline is not None:
            delta = result["score"] - baseline
            symbol = "+" if delta >= 0 else ""
            print(f"vs baseline {baseline:.4f}: {symbol}{delta:+.4f}")
        for grp, g in result["groups"].items():
            status = "OK" if g["rc"] == 0 else "FAIL"
            print(f"  [{status}] {grp:14s}  {g['passed']}p/{g['passed']+g['failed']}t  ({g['duration']}s)")

    if args.baseline:
        BASELINE_FILE.write_text(json.dumps(result, indent=2))
        print(f"[self_eval] Baseline saved: {result['score']:.4f}")
        return 0

    if baseline is not None and result["score"] < baseline - 0.001:
        # Diagnostic must NOT go to stdout in --json mode: self_checkpoint does
        # json.loads(stdout), and a trailing non-JSON line makes it fall back to
        # 0/0 -> corrupts pre_score/delta and can dodge rollback. (audit 2026-06-28)
        if not args.json:
            print(f"[self_eval] REGRESSION: {result['score']:.4f} < baseline {baseline:.4f}")
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
