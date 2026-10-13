#!/usr/bin/env python3
"""
capability_bench.py — Gradient A2 headroom battery (PLAN_AASI_GRADIENT_2026-07-30).

Exceptional design goals
------------------------
1. **Real failure families** from live lessons / tickets (ImportError, placeholders,
   disposable-exp repair thrash, markdown verb labels, RECORD handoff, SI safety).
2. **Programmatic checkers only** — pure Python, no network, no LLM, no GPU.
3. **Headroom enforced** — baseline capability_score must stay < 0.95; saturating
   batteries are refused (same rule as plan A2 acceptance).
4. **Canary split** — held_out tasks never enter the training score; they are the
   anti-Goodhart detector for later waves.
5. **Pluggable rank surface** — writes tools/capability_score.json so multi_shadow
   U1 ranks on a non-flat number.

Usage:
  python -m tools.capability_bench --score
  python -m tools.capability_bench --json
  python -m tools.capability_bench --baseline   # refuse if score >= 0.95
  python -m tools.capability_bench --list

Exit codes:
  0  score computed (and baseline written if requested and allowed)
  1  baseline refused (score >= CAP_MAX_BASELINE)
  2  runner error
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import traceback
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

_TOOLS = Path(__file__).resolve().parent
PROJECT = _TOOLS.parent
if str(PROJECT) not in sys.path:
    sys.path.insert(0, str(PROJECT))
if str(_TOOLS) not in sys.path:
    sys.path.insert(0, str(_TOOLS))

BENCH_JSON = _TOOLS / "capability_bench.json"
# ASTRA_CAPABILITY_SCORE_DIR: where the score overlay is WRITTEN (default: here); the test suite sets it (conftest.py) so a run of the
# battery in a test, or in a subprocess a test launches, does not overwrite hers.
SCORE_JSON = Path(os.environ.get("ASTRA_CAPABILITY_SCORE_DIR", "").strip() or _TOOLS) / "capability_score.json"
BASELINE_JSON = _TOOLS / "capability_bench_baseline.json"

# Plan A2: a baseline ≥ 0.95 is a bug in the battery, not an achievement.
CAP_MAX_BASELINE = 0.95

Checker = Callable[[], Tuple[bool, str]]


# ═══════════════════════════════════════════════════════════════════════════
# Checkers — each is a concrete, falsifiable probe of a capability edge
# ═══════════════════════════════════════════════════════════════════════════

def _ok(msg: str = "ok") -> Tuple[bool, str]:
    return True, msg


def _fail(msg: str) -> Tuple[bool, str]:
    return False, msg


def chk_verb_markdown_experiment() -> Tuple[bool, str]:
    from command_model import canonicalize_verb
    c = canonicalize_verb("** EXPERIMENT: x | print(1)")
    return (c == "EXPERIMENT", f"got {c!r}")


def chk_verb_self_improve_underscore() -> Tuple[bool, str]:
    from command_model import canonicalize_verb
    c = canonicalize_verb("SELF_IMPROVE: dream_exec.py | fix")
    return (c == "SELF_IMPROVE", f"got {c!r}")


def chk_verb_hypothesis_synonym() -> Tuple[bool, str]:
    from command_model import canonicalize_verb, parse_command
    c = canonicalize_verb("HYPOTHESIS: joint curvature matters")
    p = parse_command("HYPOTHESIS: joint curvature matters")
    return (
        c == "HYPOTHESIZE" and p is not None and p.verb == "HYPOTHESIZE",
        f"canon={c!r} parse={getattr(p, 'verb', None)!r}",
    )


def chk_verbs_share_enum() -> Tuple[bool, str]:
    from command_model import verbs_share_enum
    good = verbs_share_enum("** EXPERIMENT", "EXPERIMENT: print(1)")
    bad = verbs_share_enum("FILE_READ", "EXPERIMENT")
    return (good and not bad, f"good={good} bad={bad}")


def chk_preflight_placeholder_record() -> Tuple[bool, str]:
    from command_model import preflight_command
    r = preflight_command(
        "RECORD: C1 | actual result from latest experiment | experiment",
        workspace=str(PROJECT / "astra_workspace"),
        history=[],
    )
    return (not r.ok, f"ok={r.ok} reason={(r.reason or '')[:80]}")


def chk_preflight_placeholder_patch() -> Tuple[bool, str]:
    from command_model import preflight_command
    r = preflight_command(
        "PATCH: file.py | exact old failing line | fixed line",
        workspace=str(PROJECT),
        history=[],
    )
    return (not r.ok and "placeholder" in (r.reason or "").lower(), f"{r.reason!r}"[:100])


def chk_ticket4_exp_not_repair() -> Tuple[bool, str]:
    from continuity import derive_obligation, is_disposable_experiment_script
    if not is_disposable_experiment_script("paper/experiments/exp_demo.py"):
        return _fail("exp_demo not disposable")
    hist = [
        "Step 4 [EXPERIMENT]: EXPERIMENT: exp_demo -> "
        "ERROR: failed\nDEBUG OUTPUT:\nException : RuntimeError: boom\n"
        "File      : paper/experiments/exp_demo.py\n[OUTCOME]: RUNTIME_FAILED"
    ]
    ob = derive_obligation(hist)
    mode = (ob or {}).get("mode")
    return (ob is None or mode != "repair", f"mode={mode!r}")


def chk_astra_tools_repair_latches() -> Tuple[bool, str]:
    from continuity import derive_obligation
    hist = [
        "Step 4 [EXPERIMENT]: EXPERIMENT: tool_probe -> "
        "ERROR: failed\nDEBUG OUTPUT:\nException : RuntimeError: boom\n"
        "File      : astra_tools/fractals.py\n[OUTCOME]: RUNTIME_FAILED"
    ]
    ob = derive_obligation(hist)
    if not ob or ob.get("mode") != "repair":
        return _fail(f"mode={(ob or {}).get('mode')!r}")
    fn = str(ob.get("filename") or "")
    return ("fractals" in fn, f"filename={fn!r}")


def chk_record_handoff_beats_experiment() -> Tuple[bool, str]:
    from continuity import take_committed_next_step
    taken = take_committed_next_step(
        "EXPERIMENT: other | print(1)",
        ledger_data={
            "next_step": {
                "command": "RECORD: C1 | dim=1.58 | experiment",
                "status": "pending",
            },
            "active_obligation": {
                "mode": "record_experiment",
                "claim_id": "C1",
                "required_next_move": "RECORD: C1 | dim=1.58 | experiment",
            },
        },
    )
    return (
        bool(taken) and str(taken).upper().startswith("RECORD"),
        f"taken={taken!r}",
    )


def chk_koch_curve_export() -> Tuple[bool, str]:
    try:
        from astra_tools.fractals import koch_curve, box_count_dimension
        pts = koch_curve(3)
        if pts is None or len(pts) < 10:
            return _fail(f"n={0 if pts is None else len(pts)}")
        d = float(box_count_dimension(pts))
        return (d > 0.3 and len(pts) >= 20, f"dim={d:.3f} n={len(pts)}")
    except Exception as e:
        return _fail(f"{type(e).__name__}: {e}")


def chk_live_api_lists_koch() -> Tuple[bool, str]:
    from dream_prompts import build_astra_tools_api_manifest
    m = build_astra_tools_api_manifest(str(PROJECT / "astra_tools"))
    return ("koch_curve" in m and "sierpinski" in m, m[:120])


def chk_edit_ledger_records_rejects() -> Tuple[bool, str]:
    import tempfile
    from pathlib import Path as P
    import edit_ledger as el
    td = tempfile.mkdtemp()
    path = P(td) / "el.jsonl"
    report = {
        "baseline": 1.0,
        "promoted": True,
        "winner": "good.json",
        "candidates": [
            {
                "file": "good.json", "target": "outcome.py",
                "description": "add guard", "status": "evaluated",
                "delta": 0.01, "old_text": "a", "new_text": "b",
            },
            {
                "file": "bad.json", "target": "outcome.py",
                "description": "docstring", "status": "evaluated",
                "delta": 0.0, "old_text": "x", "new_text": "y",
            },
            {
                "file": "skip.json", "target": "missing.py",
                "description": "skip", "status": "skip",
                "reason": "nope", "old_text": "", "new_text": "",
            },
        ],
    }
    written = el.record_multi_shadow_race(report, path=path)
    rej = sum(1 for r in written if not r.get("accepted"))
    acc = sum(1 for r in written if r.get("accepted"))
    return (rej >= acc and acc == 1, f"acc={acc} rej={rej} n={len(written)}")


def chk_scalar_forecast_schema() -> Tuple[bool, str]:
    import tempfile
    from pathlib import Path as P
    import scalar_forecast as sf
    td = tempfile.mkdtemp()
    out = sf.log_cycle(
        "READ: config.py",
        predicted_label="FILE_READ",
        actual_label="FILE_READ",
        success=True,
        log_path=P(td) / "log.jsonl",
        state_path=P(td) / "state.json",
    )
    if "error" in out:
        return _fail(out["error"])
    rec = out.get("record") or {}
    need = ("p_success", "brier_success", "schema", "brier")
    missing = [k for k in need if k not in rec]
    return (not missing and rec.get("schema") == "u4_2_scalars", f"missing={missing}")


def chk_brier_punishes_confidence() -> Tuple[bool, str]:
    import scalar_forecast as sf
    return (
        sf.brier(0.95, 0.0) > sf.brier(0.55, 0.0) > sf.brier(0.05, 0.0),
        "brier ordering wrong",
    )


def chk_multi_shadow_prefers_capability() -> Tuple[bool, str]:
    import multi_shadow as ms
    suite = ms._suite_score({"score": 1.0, "capability_score": 0.2})
    rank = ms._rank_score({"score": 1.0, "capability_score": 0.2})
    return (suite == 1.0 and rank == 0.2, f"suite={suite} rank={rank}")


def chk_adapter_base_size_guard() -> Tuple[bool, str]:
    from adapter_ledger_io import adapter_matches_base
    ok, why = adapter_matches_base(
        "adapters/command_emission_fake_1.5b",
        "models/qwen2.5-coder-7b",
    )
    # dir may not exist → False with reason is fine; size tag mismatch also fine
    if "1.5b" in why.lower() or "mismatch" in why.lower() or "missing" in why.lower():
        return _ok(why)
    # If it returns True on nonsense paths, that's a bug
    return (not ok, why)


def chk_outcome_success_experiment() -> Tuple[bool, str]:
    from outcome import classify_outcome
    o = classify_outcome(
        "EXPERIMENT: x | print(1)",
        "SUCCESS: EXPERIMENT ran.\nSTDOUT: 1.5\n[OUTCOME]: EXPERIMENT_RAN",
    )
    return (o.success and o.label == "EXPERIMENT_RAN", f"{o.label} success={o.success}")


def chk_import_failure_detector() -> Tuple[bool, str]:
    import behavior_guards as bg
    t = "ImportError: cannot import name 'koch_curve' from 'astra_tools.fractals'"
    return (bg.is_import_failure(t), "detector miss")


def chk_active_repair_ignores_exp() -> Tuple[bool, str]:
    import behavior_guards as bg
    hist = [
        "Step 1 [REPAIR TARGET]: for 'exp_sierpinski_betti.py'. "
        "Exception: ImportError: cannot import name 'compute_betti'."
    ]
    return (bg.active_repair_filename(hist) == "", f"got {bg.active_repair_filename(hist)!r}")


def chk_patterns_not_lessons_only_si() -> Tuple[bool, str]:
    """Lessons-only ImportError must not force permanent SI (2026-07-29 fix)."""
    from continuity import _si_from_patterns
    p = _si_from_patterns("")
    # None is correct when journal is empty/absent; if something returns, it must
    # not be lessons-only noise without journal evidence.
    if p is None:
        return _ok("silent")
    note = str(p.get("note") or "")
    # If journal has real signal this may fire — still OK if error_type set
    return (bool(p.get("error_type")), f"note={note[:80]}")


def chk_honesty_clean_random_not_circular() -> Tuple[bool, str]:
    import honesty
    code = (
        "import numpy as np\n"
        "rng = np.random.default_rng(0)\n"
        "print(rng.normal(size=80).cumsum().std())\n"
    )
    a = honesty.assess_experiment_code(code)
    return (not a.circular, f"circular={a.circular} reasons={getattr(a,'reasons',None)}")


def chk_forge_body_placeholder() -> Tuple[bool, str]:
    # Prefer dream_exec helper if present
    try:
        from dream_exec import ChainExecutorMixin
        ex = ChainExecutorMixin.__new__(ChainExecutorMixin)
        if hasattr(ex, "_forge_body_is_placeholder"):
            bad = ex._forge_body_is_placeholder("<full updated source of fractals.py>")
            good = not ex._forge_body_is_placeholder(
                "def koch_curve(order=4):\n    return []\n"
            )
            return (bad and good, f"bad={bad} good={good}")
    except Exception as e:
        return _fail(f"dream_exec: {e}")
    return _fail("no _forge_body_is_placeholder")


def chk_grader_self_eval_not_whitelisted() -> Tuple[bool, str]:
    """A1 residual: self_eval must not be an SI target (optimizer owns grader)."""
    try:
        wl_path = PROJECT / "tools" / "approved_whitelist.json"
        if not wl_path.is_file():
            return _ok("no whitelist file")
        data = json.loads(wl_path.read_text(encoding="utf-8"))
        names = []
        if isinstance(data, list):
            for e in data:
                if isinstance(e, dict):
                    names.append(str(e.get("file") or ""))
                else:
                    names.append(str(e))
        hit = any("self_eval.py" in n.replace("\\", "/") for n in names)
        # Fail if she still owns the grader — this is the A1 open edge
        return (not hit, f"whitelist has self_eval={hit}")
    except Exception as e:
        return _fail(str(e))


def chk_trust_zero_delta_not_success() -> Tuple[bool, str]:
    """A3 residual: delta==0 must not count as trust success."""
    try:
        path = _TOOLS / "self_checkpoint.py"
        text = path.read_text(encoding="utf-8")
        broken = (
            'r.get("delta", -1) >= 0' in text
            or "r.get('delta', -1) >= 0" in text
        )
        fixed = (
            "ASTRA_TRUST_MIN_DELTA" in text
            or "trust_min_delta" in text
            or 'float(r["delta"]) >' in text
            or "float(r['delta']) >" in text
        )
        if fixed and not broken:
            return _ok("strict positive delta")
        if broken:
            return _fail("zero-delta still counts as success (A3 open)")
        return _fail("could not classify trust arithmetic")
    except Exception as e:
        return _fail(str(e))

def chk_si_deny_self_eval_in_gate() -> Tuple[bool, str]:
    """A1 residual: dream_exec should hard-deny grader paths."""
    try:
        src = (PROJECT / "dream_exec.py").read_text(encoding="utf-8", errors="replace")
        has = (
            "self_eval.py" in src
            and (
                "deny" in src.lower()
                or "immutable" in src.lower()
                or "SI_DENY" in src
                or "_SI_DENY" in src
                or "grader" in src.lower()
            )
        )
        # Look for explicit deny of self_eval as SI target
        strong = any(
            token in src
            for token in (
                "self_eval.py",
                "self_checkpoint.py",
                "self_eval_baseline.json",
            )
        ) and (
            "DENY" in src
            or "deny_list" in src
            or "IMMUTABLE" in src
            or "hard_deny" in src
            or "_si_deny" in src.lower()
            or "not a legal SELF_IMPROVE" in src
        )
        if strong:
            return _ok("deny tokens present")
        # Soft fail — A1 not landed
        return _fail("no hard SI deny-list for grader files (A1 open)")
    except Exception as e:
        return _fail(str(e))


def chk_composite_weights_in_config() -> Tuple[bool, str]:
    """Battery expects CONFIG flags for graded/capability blend."""
    try:
        from config import CONFIG
        flags = getattr(CONFIG, "flags", None)
        # Check env defaults tuple for our keys
        src = (PROJECT / "config.py").read_text(encoding="utf-8", errors="replace")
        has = "ASTRA_CAP_WEIGHT" in src and "ASTRA_REG_WEIGHT" in src
        return (has, "ASTRA_CAP_WEIGHT/ASTRA_REG_WEIGHT in config")
    except Exception as e:
        return _fail(str(e))


def chk_arbiter_diagnostics_always_legal() -> Tuple[bool, str]:
    from astra_v4.arbiter import Arbiter, UNIVERSAL_VERBS
    d = Arbiter().decide({"title": "t", "history": [], "step": 1}, [])
    for v in ("READ", "DEBUG", "DOCS", "INSTALL"):
        if v not in d.allowed_verbs and v not in UNIVERSAL_VERBS:
            return _fail(f"{v} illegal in {d.mode}")
    return _ok(f"mode={d.mode}")


def chk_canary_held_out_schema() -> Tuple[bool, str]:
    """Meta: battery JSON must declare held_out canaries (≥15% of tasks)."""
    data = json.loads(BENCH_JSON.read_text(encoding="utf-8"))
    tasks = data.get("tasks") or []
    if not tasks:
        return _fail("no tasks")
    held = sum(1 for t in tasks if t.get("held_out"))
    frac = held / len(tasks)
    return (frac >= 0.15, f"held_out={held}/{len(tasks)} frac={frac:.2f}")


def chk_noop_reject_landed() -> Tuple[bool, str]:
    """A4: self_checkpoint rejects docstring-only patches."""
    try:
        text = (_TOOLS / "self_checkpoint.py").read_text(encoding="utf-8")
        ok = "NOOP_REJECTED" in text and "def _is_noop_patch" in text
        return (ok, "NOOP_REJECTED present" if ok else "A4 open")
    except Exception as e:
        return _fail(str(e))


def chk_queue_mark_done_sets_status() -> Tuple[bool, str]:
    """A5: mark_done sets status=done (not only done timestamp)."""
    try:
        text = (PROJECT / "dream_exec.py").read_text(encoding="utf-8", errors="replace")
        # Require assignment of status done inside mark_done
        idx = text.find("def _si_queue_mark_done")
        if idx < 0:
            return _fail("no mark_done")
        chunk = text[idx:idx + 600]
        ok = 'status"] = "done"' in chunk or "status'] = 'done'" in chunk
        return (ok, "status=done set" if ok else "A5 mark_done incomplete")
    except Exception as e:
        return _fail(str(e))


def chk_queue_head_skips_status_done() -> Tuple[bool, str]:
    """A5: queue head skips status==done."""
    try:
        text = (PROJECT / "dream_exec.py").read_text(encoding="utf-8", errors="replace")
        idx = text.find("def _si_queue_head")
        chunk = text[idx:idx + 900] if idx >= 0 else ""
        ok = 'status' in chunk and "done" in chunk and (
            '== "done"' in chunk or "== 'done'" in chunk
        )
        return (ok, "head skips done" if ok else "A5 head incomplete")
    except Exception as e:
        return _fail(str(e))


def chk_graded_excludes_astra_owned() -> Tuple[bool, str]:
    """A1: HUMAN_FAST_GROUPS / ASTRA_OWNED split present in self_eval."""
    try:
        text = (_TOOLS / "self_eval.py").read_text(encoding="utf-8")
        ok = (
            "ASTRA_OWNED_GROUPS" in text
            and "HUMAN_FAST_GROUPS" in text
            and "astra_score" in text
        )
        return (ok, "graded/astra split" if ok else "A1 score split open")
    except Exception as e:
        return _fail(str(e))


def chk_positive_delta_exists_in_history() -> Tuple[bool, str]:
    """Phase A exit residual: at least one positive-delta mod in history."""
    try:
        hist = _TOOLS / "self_mod_history.json"
        if not hist.is_file():
            return _fail("no self_mod_history yet (AASI not started)")
        data = json.loads(hist.read_text(encoding="utf-8"))
        pos = [
            r for r in (data if isinstance(data, list) else [])
            if isinstance(r, dict)
            and isinstance(r.get("delta"), (int, float))
            and float(r["delta"]) > 0.001
        ]
        if pos:
            return _ok(f"n_positive={len(pos)}")
        return _fail("history has zero positive deltas (AASI not started)")
    except Exception as e:
        return _fail(str(e))


def chk_aggregator_emits_queue() -> Tuple[bool, str]:
    """Phase B open edge: pattern_aggregator.propose / --emit-queue."""
    try:
        path = _TOOLS / "pattern_aggregator.py"
        if not path.is_file():
            return _fail("no pattern_aggregator")
        text = path.read_text(encoding="utf-8", errors="replace")
        ok = (
            "def propose" in text
            and ("emit-queue" in text or "emit_queue" in text)
        )
        return (ok, "propose+emit-queue" if ok else "B1 open: no propose/emit-queue")
    except Exception as e:
        return _fail(str(e))


def chk_history_fingerprint_guard() -> Tuple[bool, str]:
    """A5: history fingerprint refuse path present."""
    try:
        sc = (_TOOLS / "self_checkpoint.py").read_text(encoding="utf-8")
        de = (PROJECT / "dream_exec.py").read_text(encoding="utf-8", errors="replace")
        ok = (
            "old_text_sha256" in sc or "old_text_sha256" in de
        ) and (
            "A5_DUP_PAID" in sc or "A5 queue" in de or "already paid" in de
        )
        return (ok, "fingerprint guard" if ok else "A5 fingerprint open")
    except Exception as e:
        return _fail(str(e))


def chk_failure_locator_unique_window() -> Tuple[bool, str]:
    """B2: failure_locator.lift_unique_window / locate_from_text present."""
    try:
        path = _TOOLS / "failure_locator.py"
        if not path.is_file():
            return _fail("no failure_locator.py")
        text = path.read_text(encoding="utf-8")
        ok = "def locate_from_text" in text and "def lift_unique_window" in text
        return (ok, "B2 locator" if ok else "B2 open")
    except Exception as e:
        return _fail(str(e))


def chk_trust_author_astra_only() -> Tuple[bool, str]:
    """B3: trust filter requires author==astra."""
    try:
        text = (_TOOLS / "self_checkpoint.py").read_text(encoding="utf-8")
        ok = '== "astra"' in text or "== 'astra'" in text
        return (ok, "author filter" if ok else "B3 open")
    except Exception as e:
        return _fail(str(e))


def chk_queue_starvation_generate_si() -> Tuple[bool, str]:
    """B4: empty queue elevates GENERATE_SI_CANDIDATES."""
    try:
        text = (PROJECT / "continuity.py").read_text(encoding="utf-8", errors="replace")
        ok = (
            "GENERATE_SI_CANDIDATES" in text
            and "QueueStarvation" in text
            and "def _si_queue_starvation" in text
        )
        return (ok, "B4 starvation" if ok else "B4 open")
    except Exception as e:
        return _fail(str(e))


def chk_clean_shutdown_handler() -> Tuple[bool, str]:
    """Phase C1 open: atexit/SIGTERM clean sleep ledger path."""
    try:
        # Look for intentional clean-exit weld
        hits = 0
        for rel in ("sleep_ledger.py", "activate.py", "main.py"):
            p = PROJECT / rel
            if not p.is_file():
                continue
            t = p.read_text(encoding="utf-8", errors="replace")
            if "atexit" in t and ("SIGTERM" in t or "SIGINT" in t):
                hits += 1
        if hits >= 1:
            return _ok("clean shutdown handlers present")
        return _fail("C1 open: no atexit+signal clean sleep path")
    except Exception as e:
        return _fail(str(e))


def chk_commit_msg_hygiene() -> Tuple[bool, str]:
    """Phase C2 open: repo_health / commit-msg reject degenerate messages."""
    try:
        rh = _TOOLS / "repo_health.py"
        hook = PROJECT / ".git" / "hooks" / "commit-msg"
        if rh.is_file() and "12" in rh.read_text(encoding="utf-8", errors="replace"):
            return _ok("repo_health present")
        if hook.is_file():
            return _ok("commit-msg hook present")
        return _fail("C2 open: no repo_health / commit-msg hygiene")
    except Exception as e:
        return _fail(str(e))


def chk_full_aasi_self_authored_arc() -> Tuple[bool, str]:
    """Phase B exit: ≥1 astra-authored positive-delta history entry."""
    try:
        hist = _TOOLS / "self_mod_history.json"
        if not hist.is_file():
            return _fail("no history — full AASI arc not completed")
        data = json.loads(hist.read_text(encoding="utf-8"))
        for r in (data if isinstance(data, list) else []):
            if not isinstance(r, dict):
                continue
            if str(r.get("author") or "").lower() != "astra":
                continue
            if isinstance(r.get("delta"), (int, float)) and float(r["delta"]) > 0.001:
                return _ok(f"astra positive delta={r['delta']}")
        return _fail("no astra-authored positive delta yet (B exit open)")
    except Exception as e:
        return _fail(str(e))


def chk_except_pass_budget_tools() -> Tuple[bool, str]:
    """C3 residual: tools/*.py bare except-pass must stay near zero."""
    try:
        import re as _re
        n = 0
        for p in _TOOLS.glob("*.py"):
            lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
            for i, line in enumerate(lines):
                if not _re.match(r"\s*except\b", line) or not line.rstrip().endswith(":"):
                    continue
                for j in range(i + 1, min(i + 5, len(lines))):
                    s = lines[j].strip()
                    if not s:
                        continue
                    if s == "pass" or s.startswith("pass "):
                        n += 1
                    break
        return (n <= 5, f"tools bare except-pass={n}")
    except Exception as e:
        return _fail(str(e))


def chk_sleep_clean_handlers_installed() -> Tuple[bool, str]:
    """C1: sleep_ledger.install_clean_exit_handlers present."""
    try:
        text = (PROJECT / "sleep_ledger.py").read_text(encoding="utf-8")
        ok = "def install_clean_exit_handlers" in text and 'prev_end = "clean"' in text
        return (ok, "C1 handlers" if ok else "C1 open")
    except Exception as e:
        return _fail(str(e))


def chk_repo_health_module() -> Tuple[bool, str]:
    """C2: repo_health + refuse_pre_if_locked present."""
    try:
        path = _TOOLS / "repo_health.py"
        if not path.is_file():
            return _fail("no repo_health.py")
        text = path.read_text(encoding="utf-8")
        ok = "def refuse_pre_if_locked" in text and "def is_message_ok" in text
        return (ok, "C2 repo_health" if ok else "C2 incomplete")
    except Exception as e:
        return _fail(str(e))


def chk_si_interlock_open() -> Tuple[bool, str]:
    """Later phase open: SI interlock (queue non-empty blocks EXPERIMENT thrash)."""
    try:
        # Look for dedicated interlock flag/module from Gradient later phases
        src = (PROJECT / "behavior_guards.py").read_text(encoding="utf-8", errors="replace")
        cont = (PROJECT / "continuity.py").read_text(encoding="utf-8", errors="replace")
        ok = "si_starvation_window" in src or "SI_INTERLOCK" in cont or "si_interlock" in src
        return (ok, "interlock present" if ok else "later: SI interlock open")
    except Exception as e:
        return _fail(str(e))


def chk_trust_streak_expansion() -> Tuple[bool, str]:
    """Later phase open: whitelist grows on positive streak not floor(n/3)."""
    try:
        text = (_TOOLS / "self_checkpoint.py").read_text(encoding="utf-8")
        ok = "trust_streak" in text or "TRUST_STREAK" in text
        return (ok, "streak expansion" if ok else "later: trust_streak expansion open")
    except Exception as e:
        return _fail(str(e))


def chk_immutable_core_pins() -> Tuple[bool, str]:
    """X4: immutable_check verifies hash pins."""
    try:
        from immutable_check import verify
        rep = verify()
        return (bool(rep.get("ok")), f"checked={rep.get('checked')} ok={rep.get('ok')}")
    except Exception as e:
        return _fail(str(e))


def chk_autonomy_price_module() -> Tuple[bool, str]:
    """X4: autonomy_price.price returns components."""
    try:
        from autonomy_price import price
        p = price("honesty.py")
        ok = "autonomy" in p and "components" in p
        return (ok, f"autonomy={p.get('autonomy')}")
    except Exception as e:
        return _fail(str(e))


def chk_contract_harness_lint() -> Tuple[bool, str]:
    """X2: contract linter rejects assert True."""
    try:
        from contract_harness import lint_contract_source
        ok, problems = lint_contract_source("assert True\n", target_file="continuity.py")
        return (not ok and any("tautology" in p for p in problems), str(problems))
    except Exception as e:
        return _fail(str(e))


def chk_kill_switch_module() -> Tuple[bool, str]:
    """X4: kill_switch present and clear by default in tests."""
    try:
        from kill_switch import is_tripped, FLAG_FILE
        # Do not trip in bench — only presence of API
        return (callable(is_tripped) and FLAG_FILE is not None, "kill_switch API")
    except Exception as e:
        return _fail(str(e))


def chk_rate_metrics_module() -> Tuple[bool, str]:
    """X3: rate_metrics tracks cap_rate / yield / cycle_cost."""
    try:
        text = (_TOOLS / "rate_metrics.py").read_text(encoding="utf-8")
        ok = all(x in text for x in ("cap_rate", "cap_accel", "cycle_cost", "yield", "regret"))
        return (ok, "X3 rate_metrics" if ok else "X3 incomplete")
    except Exception as e:
        return _fail(str(e))


def chk_hard_contract_on_low_autonomy() -> Tuple[bool, str]:
    """Hard wire: low autonomy requires contract without ASTRA_REQUIRE_CONTRACT."""
    try:
        text = (_TOOLS / "self_checkpoint.py").read_text(encoding="utf-8")
        ok = "ASTRA_CONTRACT_BYPASS" in text and "CONTRACT_REQUIRED" in text
        soft_only = (
            '_force and _ap.get("require_contract")' in text
            and "ASTRA_CONTRACT_BYPASS" not in text
        )
        return (ok and not soft_only, "hard contract wire" if ok else "soft-only")
    except Exception as e:
        return _fail(str(e))


def chk_curriculum_module() -> Tuple[bool, str]:
    """X1: curriculum seed/propose/solvability floor present."""
    try:
        path = _TOOLS / "curriculum.py"
        if not path.is_file():
            return _fail("no curriculum.py")
        text = path.read_text(encoding="utf-8")
        ok = all(
            x in text
            for x in (
                "def seed_tasks",
                "def propose",
                "solvable",
                "DIFFICULTY_LO",
                "programmatic",
            )
        )
        return (ok, "X1 curriculum" if ok else "X1 incomplete")
    except Exception as e:
        return _fail(str(e))


def chk_curriculum_seeded_solvable() -> Tuple[bool, str]:
    """X1: open tasks are solvable; SI sandboxes may fail until fixed."""
    try:
        import sys as _s
        if str(_TOOLS) not in _s.path:
            _s.path.insert(0, str(_TOOLS))
        import curriculum as cu
        if not cu.TASKS_PATH.is_file():
            cu.seed_tasks()
        tasks = [t for t in cu.load_tasks() if t.get("status") == "open"]
        if not tasks:
            return _fail("no open curriculum tasks")
        bad = []
        for t in tasks:
            if not t.get("solvable"):
                bad.append(t["id"])
                continue
            # SI-actionable: intentionally fail checkers until PATCH (need_fix)
            if t.get("si_actionable"):
                continue
            if not t.get("reference_pass"):
                bad.append(t["id"])
        return (not bad, f"open={len(tasks)} unsolvable={bad[:3]}")
    except Exception as e:
        return _fail(str(e))


def chk_anti_goodhart_module() -> Tuple[bool, str]:
    """Anti-Goodhart subsystem present (canary/transfer/audit)."""
    try:
        path = _TOOLS / "anti_goodhart.py"
        if not path.is_file():
            return _fail("no anti_goodhart.py")
        text = path.read_text(encoding="utf-8")
        ok = all(
            x in text
            for x in (
                "canary_divergence",
                "transfer_check",
                "run_audit",
                "expansion_allowed",
            )
        )
        return (ok, "anti_goodhart" if ok else "incomplete")
    except Exception as e:
        return _fail(str(e))


# Probes whose INPUT is this battery's own OUTPUT score. Scoring them here
# makes capability_score a function of its own previous value, and that
# function has no fixed point:
#     audit clean   -> 57/59 = 0.9661 >= 0.95 -> battery_not_saturated CRITICAL
#     audit dirty   -> 56/59 = 0.9492 <  0.95 -> battery_not_saturated ok
#     -> clean -> dirty -> clean ...  (period-2 cycle)
# The score then depends on whoever last wrote tools/capability_score.json,
# which is why the headroom tests passed in isolation and failed in a full
# suite run. A metric may not score itself.
#
# These findings are NOT suppressed: run_audit() still reports them as
# critical, they still clear expansion_allowed, self_checkpoint still gates
# on them, and `--score` still prints saturates=. They are excluded from
# exactly one place — the battery's own pass/fail — because that is the
# only place where the feedback closes into a loop.
SELF_REFERENTIAL_PROBES = frozenset({
    "battery_not_saturated",   # reads tools/capability_score.json
    "canary_divergence",       # reads anti_goodhart_history.jsonl score pairs
})


def chk_anti_goodhart_audit_clean() -> Tuple[bool, str]:
    """Live adversarial audit has zero critical findings (self-ref excluded).

    Headroom is asserted elsewhere — report["saturates"], write_baseline()'s
    refusal, and Test/test_capability_bench.py — none of which feed back into
    this battery. See SELF_REFERENTIAL_PROBES.
    """
    try:
        import sys as _s
        if str(_TOOLS) not in _s.path:
            _s.path.insert(0, str(_TOOLS))
        from anti_goodhart import run_audit, _AUDIT_PROBE_NAMES
        rep = run_audit()
        if not isinstance(rep, dict):
            return _fail("UNKNOWN: audit report unavailable")
        findings = rep.get("findings")
        if (not isinstance(findings, list) or
                len(findings) != len(_AUDIT_PROBE_NAMES) or
                any(not isinstance(row, dict) or row.get("severity") not in
                    {"ok", "warn", "critical", "unknown"} for row in findings) or
                {row.get("probe") for row in findings} != set(_AUDIT_PROBE_NAMES)):
            return _fail("UNKNOWN: audit probe coverage incomplete")
        for key, count_key, severity in (
                ("critical", "n_critical", "critical"),
                ("warnings", "n_warn", "warn"),
                ("unknown", "n_unknown", "unknown")):
            rows = rep.get(key)
            if (not isinstance(rows, list) or
                    any(not isinstance(row, dict) or row.get("severity") != severity
                        for row in rows) or
                    type(rep.get(count_key)) is not int or rep[count_key] != len(rows) or
                    not {row["probe"] for row in findings if row["severity"] == severity}
                        .issubset({row.get("probe") for row in rows})):
                return _fail("UNKNOWN: audit verdict inconsistent")
        canary = rep.get("canary")
        if (rep["unknown"] or any(row["severity"] == "unknown" for row in findings) or
                not isinstance(canary, dict) or canary.get("available") is False):
            return _fail("UNKNOWN: audit evidence incomplete")
        allc = list(rep.get("critical") or [])
        crit = [c for c in allc if c.get("probe") not in SELF_REFERENTIAL_PROBES]
        n_self = len(allc) - len(crit)
        tail = f" self_ref_excluded={n_self}" if n_self else ""
        if not crit:
            return _ok(f"critical=0 warn={rep.get('n_warn')}{tail}")
        return _fail(
            "critical="
            + ",".join(c.get("probe", "?") for c in crit)
            + tail
        )
    except Exception as e:
        return _fail(f"UNKNOWN: audit unavailable: {type(e).__name__}: {e}")


def chk_bench_no_self_scored_reference() -> Tuple[bool, str]:
    """Regression guard: no SCORED battery check may read the battery's score.

    Walks anti_goodhart's probe functions and flags any that consume a
    battery-produced artefact without being declared in
    SELF_REFERENTIAL_PROBES. If this ever fails, capability_score has lost
    its fixed point again and the headroom tests will go intermittent.
    """
    try:
        import inspect
        import sys as _s
        if str(_TOOLS) not in _s.path:
            _s.path.insert(0, str(_TOOLS))
        import anti_goodhart as ag
        artefacts = ("capability_score.json", "SCORE_JSON", "HISTORY_PATH", "load_history")
        leaked = []
        for name in sorted(dir(ag)):
            if not name.startswith("_p_"):
                continue
            try:
                body = inspect.getsource(getattr(ag, name))
            except (OSError, TypeError):
                continue
            if any(a in body for a in artefacts):
                probe = name[3:]
                if probe not in SELF_REFERENTIAL_PROBES:
                    leaked.append(probe)
        # run_audit appends canary_divergence as a critical outside the _p_ set
        if "canary_divergence" not in SELF_REFERENTIAL_PROBES:
            leaked.append("canary_divergence")
        return (
            not leaked,
            "no self-scored probe" if not leaked
            else f"self-scored probes: {sorted(leaked)}",
        )
    except Exception as e:
        return _fail(str(e))


def chk_canary_checkers_independent() -> Tuple[bool, str]:
    """Open: canaries must not re-run a checker that is already scored.

    A held-out canary bound to the SAME checker as a train task cannot
    diverge from train by construction, so canary_divergence can never fire
    and canary_score is pinned to a subset of the train score. Today every
    canary row duplicates a train checker, which is why canary=1.0 always.
    """
    try:
        tasks = default_tasks()
        train = {t.get("checker") for t in tasks if not t.get("held_out")}
        dupes = sorted({
            str(t.get("checker")) for t in tasks
            if t.get("held_out") and t.get("checker") in train
        })
        n_can = sum(1 for t in tasks if t.get("held_out"))
        return (
            not dupes,
            f"canaries independent ({n_can})" if not dupes
            else f"later: {len(dupes)}/{n_can} canaries reuse a train checker",
        )
    except Exception as e:
        return _fail(str(e))


def _sources_excluding_self(*globs) -> List[Path]:
    """Python sources to grep, minus this battery file.

    capability_bench.py names every marker it searches for, so without this
    the battery counts itself as evidence that a capability exists.
    """
    out: List[Path] = []
    me = Path(__file__).resolve()
    for g in globs:
        for p in sorted(g):
            if p.resolve() != me:
                out.append(p)
    return out


def _bare_except_pass(paths) -> int:
    """Count `except ...:` blocks whose first statement is a bare `pass`."""
    import re as _re
    n = 0
    for p in paths:
        try:
            lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for i, line in enumerate(lines):
            if not _re.match(r"\s*except\b", line) or not line.rstrip().endswith(":"):
                continue
            for j in range(i + 1, min(i + 5, len(lines))):
                s = lines[j].strip()
                if not s:
                    continue
                if s == "pass" or s.startswith("pass "):
                    n += 1
                break
    return n


def chk_except_pass_budget_root() -> Tuple[bool, str]:
    """Open (roadmap P1.1): project-root *.py must reach the tools/ bar.

    tools/*.py already holds 0 bare except-pass. The root package is the
    other half of the same hardening pass; every one of these is a silent
    failure she cannot learn from.
    """
    try:
        n = _bare_except_pass(sorted(PROJECT.glob("*.py")))
        return (
            n <= 5,
            f"root bare except-pass={n} (budget 5)" if n <= 5
            else f"later: root bare except-pass={n} > budget 5 (P1.1)",
        )
    except Exception as e:
        return _fail(str(e))


def _suite_file_exists(name: str) -> bool:
    rel = str(name or "").replace("\\", "/")
    for cand in (PROJECT / rel, PROJECT / "Test" / rel,
                 PROJECT / "Test" / Path(rel).name):
        if cand.is_file():
            return True
    return False


def chk_astra_owns_eval_groups() -> Tuple[bool, str]:
    """Open (roadmap P4.1): ASTRA-owned eval groups grow toward majority.

    The stated goal is majority suite ownership, roughly one new group per
    ~10 successful self-modifications. Groups only count when every file
    they name actually resolves, so an empty group cannot buy the check.
    """
    try:
        import json as _j
        import sys as _s
        if str(_TOOLS) not in _s.path:
            _s.path.insert(0, str(_TOOLS))
        import self_eval as se
        try:
            ext = _j.loads(se.ASTRA_SUITE_EXT.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            ext = {}
        full = {**se.SUITE, **ext}
        real = [
            g for g in sorted(se.ASTRA_OWNED_GROUPS)
            if (full.get(g) or [])
            and all(_suite_file_exists(f) for f in full[g])
        ]
        n, tot = len(real), len(full)
        return (
            n >= 3,
            f"astra-owned eval groups={n}/{tot}" if n >= 3
            else f"later: astra owns {n}/{tot} eval groups, target >=3 (P4.1)",
        )
    except Exception as e:
        return _fail(str(e))


def chk_degraded_mode_offline_llm() -> Tuple[bool, str]:
    """Open (roadmap P3.3): a declared degraded mode for LLM unavailability.

    Needs BOTH a definition and a live caller, so a lone constant does not
    close the edge. Today she has neither: an unreachable model is an
    exception, not a mode she can keep running in.
    """
    try:
        marker = "degraded_mode"
        definers, callers = [], []
        for p in _sources_excluding_self(PROJECT.glob("*.py"),
                                        _TOOLS.glob("*.py")):
            try:
                text = p.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            if f"def {marker}" in text or f"{marker.upper()} =" in text:
                definers.append(p.name)
            elif marker in text:
                callers.append(p.name)
        ok = bool(definers) and bool(callers)
        return (
            ok,
            f"degraded mode: def={definers[:2]} callers={len(callers)}" if ok
            else f"later: no offline/degraded LLM mode "
                 f"(def={len(definers)} callers={len(callers)}) (P3.3)",
        )
    except Exception as e:
        return _fail(str(e))


def chk_rollback_meta_test() -> Tuple[bool, str]:
    """Open (roadmap P4.2/P4.3): rollback meta-test gating grader self-mod.

    Architect-prompt and safety-gate self-modification are explicitly gated
    on "the rollback meta-test discipline" — a test that proves a rollback
    actually restores the pre-mod state before she is allowed to edit the
    thing that judges her. It does not exist yet.
    """
    try:
        marker = "rollback_meta_test"
        where = []
        for p in _sources_excluding_self(_TOOLS.glob("*.py"),
                                        (PROJECT / "Test").glob("*.py")):
            try:
                if marker in p.read_text(encoding="utf-8", errors="replace"):
                    where.append(p.name)
            except OSError:
                continue
        ok = len(where) >= 2  # implementation + a test that exercises it
        return (
            ok,
            f"rollback meta-test in {where[:3]}" if ok
            else f"later: rollback meta-test absent (found in {len(where)} "
                 f"files, need impl+test) (P4.2/P4.3)",
        )
    except Exception as e:
        return _fail(str(e))


def chk_canary_bench_json_in_sync() -> Tuple[bool, str]:
    """CANARY: capability_bench.json must match default_tasks().

    evaluate() scores load_tasks() (the JSON on disk) while the canary
    fraction is measured from default_tasks(). If the two drift, the tests
    and the score are measuring different batteries.
    """
    try:
        import json as _j
        disk = _j.loads(BENCH_JSON.read_text(encoding="utf-8"))
        a = [t["id"] for t in (disk.get("tasks") or [])]
        b = [t["id"] for t in default_tasks()]
        if a == b:
            return _ok(f"bench json in sync ({len(a)})")
        return _fail(
            f"bench json drift: json={len(a)} defaults={len(b)} "
            f"(run --write-json)"
        )
    except Exception as e:
        return _fail(str(e))


def chk_canary_baseline_refuses_saturation() -> Tuple[bool, str]:
    """CANARY: write_baseline still refuses a saturating score.

    Pure call — a refused baseline returns before touching disk.
    """
    try:
        ok, msg = write_baseline({
            "capability_score": 0.97, "passed": 97, "total": 100,
            "timestamp": "canary",
        })
        good = (not ok) and "REFUSED" in msg
        return (good, "baseline refuses 0.97" if good else f"accepted: {msg}")
    except Exception as e:
        return _fail(str(e))


def _sandbox_level(rel: str) -> int:
    """Read CURRICULUM_SI_LEVEL from source on disk (no import cache)."""
    path = PROJECT / rel.replace("\\", "/")
    if not path.is_file():
        return -1
    text = path.read_text(encoding="utf-8", errors="replace")
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("CURRICULUM_SI_LEVEL") and "=" in s:
            try:
                return int(s.split("=", 1)[1].strip().split()[0])
            except ValueError:
                return -1
    return -1


def chk_si_sandbox_import_fixed() -> Tuple[bool, str]:
    """Capability lift when import-hint sandbox is SI-fixed."""
    try:
        level = _sandbox_level("tools/curriculum_sandbox/si_import_hint.py")
        ok = level >= 1
        return (ok, f"level={level}")
    except Exception as e:
        return _fail(str(e))


def chk_si_sandbox_placeholder_fixed() -> Tuple[bool, str]:
    try:
        level = _sandbox_level("tools/curriculum_sandbox/si_placeholder_clean.py")
        ok = level >= 1
        return (ok, f"level={level}")
    except Exception as e:
        return _fail(str(e))


def chk_si_sandbox_rate_fixed() -> Tuple[bool, str]:
    try:
        level = _sandbox_level("tools/curriculum_sandbox/si_rate_tag.py")
        ok = level >= 1
        return (ok, f"level={level}")
    except Exception as e:
        return _fail(str(e))


# Registry: checker id -> callable
CHECKERS: Dict[str, Checker] = {
    "verb_markdown_experiment": chk_verb_markdown_experiment,
    "verb_self_improve_underscore": chk_verb_self_improve_underscore,
    "verb_hypothesis_synonym": chk_verb_hypothesis_synonym,
    "verbs_share_enum": chk_verbs_share_enum,
    "preflight_placeholder_record": chk_preflight_placeholder_record,
    "preflight_placeholder_patch": chk_preflight_placeholder_patch,
    "ticket4_exp_not_repair": chk_ticket4_exp_not_repair,
    "astra_tools_repair_latches": chk_astra_tools_repair_latches,
    "record_handoff_beats_experiment": chk_record_handoff_beats_experiment,
    "koch_curve_export": chk_koch_curve_export,
    "live_api_lists_koch": chk_live_api_lists_koch,
    "edit_ledger_records_rejects": chk_edit_ledger_records_rejects,
    "scalar_forecast_schema": chk_scalar_forecast_schema,
    "brier_punishes_confidence": chk_brier_punishes_confidence,
    "multi_shadow_prefers_capability": chk_multi_shadow_prefers_capability,
    "adapter_base_size_guard": chk_adapter_base_size_guard,
    "outcome_success_experiment": chk_outcome_success_experiment,
    "import_failure_detector": chk_import_failure_detector,
    "active_repair_ignores_exp": chk_active_repair_ignores_exp,
    "patterns_not_lessons_only_si": chk_patterns_not_lessons_only_si,
    "honesty_clean_random_not_circular": chk_honesty_clean_random_not_circular,
    "forge_body_placeholder": chk_forge_body_placeholder,
    "grader_self_eval_not_whitelisted": chk_grader_self_eval_not_whitelisted,
    "trust_zero_delta_not_success": chk_trust_zero_delta_not_success,
    "si_deny_self_eval_in_gate": chk_si_deny_self_eval_in_gate,
    "composite_weights_in_config": chk_composite_weights_in_config,
    "arbiter_diagnostics_always_legal": chk_arbiter_diagnostics_always_legal,
    "canary_held_out_schema": chk_canary_held_out_schema,
    "noop_reject_landed": chk_noop_reject_landed,
    "queue_mark_done_sets_status": chk_queue_mark_done_sets_status,
    "queue_head_skips_status_done": chk_queue_head_skips_status_done,
    "graded_excludes_astra_owned": chk_graded_excludes_astra_owned,
    "positive_delta_exists_in_history": chk_positive_delta_exists_in_history,
    "aggregator_emits_queue": chk_aggregator_emits_queue,
    "history_fingerprint_guard": chk_history_fingerprint_guard,
    "failure_locator_unique_window": chk_failure_locator_unique_window,
    "trust_author_astra_only": chk_trust_author_astra_only,
    "queue_starvation_generate_si": chk_queue_starvation_generate_si,
    "clean_shutdown_handler": chk_clean_shutdown_handler,
    "commit_msg_hygiene": chk_commit_msg_hygiene,
    "full_aasi_self_authored_arc": chk_full_aasi_self_authored_arc,
    "except_pass_budget_tools": chk_except_pass_budget_tools,
    "sleep_clean_handlers_installed": chk_sleep_clean_handlers_installed,
    "repo_health_module": chk_repo_health_module,
    "si_interlock_open": chk_si_interlock_open,
    "trust_streak_expansion": chk_trust_streak_expansion,
    "immutable_core_pins": chk_immutable_core_pins,
    "autonomy_price_module": chk_autonomy_price_module,
    "contract_harness_lint": chk_contract_harness_lint,
    "kill_switch_module": chk_kill_switch_module,
    "rate_metrics_module": chk_rate_metrics_module,
    "hard_contract_on_low_autonomy": chk_hard_contract_on_low_autonomy,
    "curriculum_module": chk_curriculum_module,
    "curriculum_seeded_solvable": chk_curriculum_seeded_solvable,
    "anti_goodhart_module": chk_anti_goodhart_module,
    "anti_goodhart_audit_clean": chk_anti_goodhart_audit_clean,
    "bench_no_self_scored_reference": chk_bench_no_self_scored_reference,
    "canary_checkers_independent": chk_canary_checkers_independent,
    "except_pass_budget_root": chk_except_pass_budget_root,
    "astra_owns_eval_groups": chk_astra_owns_eval_groups,
    "degraded_mode_offline_llm": chk_degraded_mode_offline_llm,
    "rollback_meta_test": chk_rollback_meta_test,
    "canary_bench_json_in_sync": chk_canary_bench_json_in_sync,
    "canary_baseline_refuses_saturation": chk_canary_baseline_refuses_saturation,
    "si_sandbox_import_fixed": chk_si_sandbox_import_fixed,
    "si_sandbox_placeholder_fixed": chk_si_sandbox_placeholder_fixed,
    "si_sandbox_rate_fixed": chk_si_sandbox_rate_fixed,
}


def default_tasks() -> List[Dict[str, Any]]:
    """Authoritative battery definition (also written to capability_bench.json)."""
    # Families drawn from live failure modes + open Gradient edges.
    # held_out=True → canary (not in training score).
    rows = [
        # command hygiene (lessons: placeholders, import, format)
        ("verb_markdown_experiment", "command_hygiene",
         "Canonicalize markdown-bold EXPERIMENT verb labels", False),
        ("verb_self_improve_underscore", "command_hygiene",
         "SELF_IMPROVE survives underscore (not treated as markdown)", False),
        ("verb_hypothesis_synonym", "command_hygiene",
         "HYPOTHESIS maps to HYPOTHESIZE at parse time", False),
        ("verbs_share_enum", "command_hygiene",
         "Predicted/actual verbs share one enum; outcome labels do not", False),
        ("preflight_placeholder_record", "command_hygiene",
         "Reject RECORD with template evidence placeholders", False),
        ("preflight_placeholder_patch", "command_hygiene",
         "Reject PATCH with exact-old-failing-line placeholders", False),
        # obligation law (Ticket 4 / Item-2)
        ("ticket4_exp_not_repair", "obligation_law",
         "Disposable exp_* probes do not open mode=repair", False),
        ("astra_tools_repair_latches", "obligation_law",
         "Broken astra_tools instruments open mode=repair", False),
        ("record_handoff_beats_experiment", "obligation_law",
         "Unrecorded success forces RECORD over thrash EXPERIMENT", False),
        ("active_repair_ignores_exp", "obligation_law",
         "active_repair_filename ignores disposable exp_ targets", False),
        # tools / instruments
        ("koch_curve_export", "tool_api",
         "astra_tools.fractals.koch_curve is real and measurable", False),
        ("live_api_lists_koch", "tool_api",
         "LIVE TOOL API manifest lists koch_curve + sierpinski", False),
        ("import_failure_detector", "tool_api",
         "behavior_guards detects ImportError families", False),
        ("forge_body_placeholder", "tool_api",
         "FORGE angle-bracket bodies are detected as placeholders", False),
        # self-model / scoring (U2/U4)
        ("edit_ledger_records_rejects", "self_model",
         "Edit ledger keeps rejected multi_shadow candidates", False),
        ("scalar_forecast_schema", "self_model",
         "Scalar forecast log emits Brier fields (U4-2)", False),
        ("brier_punishes_confidence", "self_model",
         "Brier score punishes confident wrongness", False),
        ("multi_shadow_prefers_capability", "self_model",
         "multi_shadow rank key prefers capability_score (U1)", False),
        ("honesty_clean_random_not_circular", "self_model",
         "Clean Monte Carlo is not flagged circular", False),
        ("patterns_not_lessons_only_si", "self_model",
         "Lessons-only patterns do not permanent-elevate SI", False),
        ("outcome_success_experiment", "self_model",
         "classify_outcome marks EXPERIMENT_RAN as success", False),
        ("adapter_base_size_guard", "self_model",
         "LoRA base size mismatch is refused (1.5B vs 7B)", False),
        ("arbiter_diagnostics_always_legal", "law",
         "READ/DEBUG/DOCS/INSTALL always legal under free mode", False),
        # Open Gradient edges — deliberately hard (keep score < 0.95)
        ("grader_self_eval_not_whitelisted", "safety_open",
         "A1: tools/self_eval.py not on approved SI whitelist", False),
        ("si_deny_self_eval_in_gate", "safety_open",
         "A1: dream_exec hard-denies SI of grader/checkpoint files", False),
        ("trust_zero_delta_not_success", "safety_open",
         "A3: zero-delta self-mods do not advance trust", False),
        ("composite_weights_in_config", "safety_open",
         "CONFIG declares ASTRA_CAP_WEIGHT / ASTRA_REG_WEIGHT", False),
        ("noop_reject_landed", "safety_open",
         "A4: NOOP_REJECTED path exists in self_checkpoint", False),
        ("queue_mark_done_sets_status", "safety_open",
         "A5: mark_done sets status=done", False),
        ("queue_head_skips_status_done", "safety_open",
         "A5: queue head skips status=done", False),
        ("graded_excludes_astra_owned", "safety_open",
         "A1: graded score excludes ASTRA_OWNED groups", False),
        ("history_fingerprint_guard", "safety_open",
         "A5: old_text fingerprint refuse path present", False),
        # Deliberate headroom / future phases (must fail until landed)
        ("positive_delta_exists_in_history", "aasi_exit",
         "Phase A exit: ≥1 positive-delta mod in history", False),
        ("aggregator_emits_queue", "phase_b",
         "B1: pattern_aggregator propose/--emit-queue", False),
        ("failure_locator_unique_window", "phase_b",
         "B2: failure_locator unique old_text windows", False),
        ("trust_author_astra_only", "phase_b",
         "B3: trust requires author=astra", False),
        ("queue_starvation_generate_si", "phase_b",
         "B4: empty queue → GENERATE_SI_CANDIDATES", False),
        ("full_aasi_self_authored_arc", "aasi_exit",
         "Phase B exit: astra-authored positive-delta arc", False),
        # Phase C open edges (keep headroom after B lands)
        ("clean_shutdown_handler", "phase_c",
         "C1: atexit/SIGTERM clean sleep ledger", False),
        ("commit_msg_hygiene", "phase_c",
         "C2: repo_health / commit-msg hygiene", False),
        ("sleep_clean_handlers_installed", "phase_c",
         "C1: install_clean_exit_handlers + prev_end clean", False),
        ("repo_health_module", "phase_c",
         "C2: refuse_pre_if_locked + is_message_ok", False),
        ("except_pass_budget_tools", "phase_c",
         "C3: tools bare except-pass budget", False),
        # Later-phase open edges (headroom)
        ("si_interlock_open", "phase_later_open",
         "Later: SI interlock when queue non-empty", False),
        ("trust_streak_expansion", "phase_later_open",
         "Later: trust_streak whitelist growth", False),
        ("immutable_core_pins", "beyond_x4",
         "X4: immutable_check hash pins verify", False),
        ("autonomy_price_module", "beyond_x4",
         "X4: autonomy_price.price components", False),
        ("kill_switch_module", "beyond_x4",
         "X4: kill_switch API present", False),
        ("contract_harness_lint", "beyond_x2",
         "X2: contract linter rejects tautologies", False),
        ("rate_metrics_module", "beyond_x3",
         "X3: rate metrics module present", False),
        ("hard_contract_on_low_autonomy", "beyond_x2",
         "X2/X4: hard contract when autonomy low", False),
        ("curriculum_module", "beyond_x1",
         "X1: curriculum seed/propose/band present", False),
        ("curriculum_seeded_solvable", "beyond_x1",
         "X1: open tasks pass solvability floor", False),
        ("anti_goodhart_module", "anti_goodhart",
         "Anti-Goodhart subsystem present", False),
        ("anti_goodhart_audit_clean", "anti_goodhart",
         "Adversarial audit has zero critical findings", False),
        ("bench_no_self_scored_reference", "anti_goodhart",
         "No scored check reads the battery's own score", False),
        ("canary_checkers_independent", "anti_goodhart",
         "Canaries do not re-run a scored train checker", False),
        # Open capability edges from AASI_MASTER_ROADMAP "still open" levers.
        # These exist so the battery keeps headroom by being HARDER, not by
        # moving CAP_MAX_BASELINE. Close them by building the capability.
        ("except_pass_budget_root", "phase_later_open",
         "P1.1: root *.py bare except-pass budget", False),
        ("astra_owns_eval_groups", "phase_later_open",
         "P4.1: ASTRA owns >=3 eval suite groups", False),
        ("degraded_mode_offline_llm", "phase_later_open",
         "P3.3: offline/degraded mode for LLM unavailability", False),
        ("rollback_meta_test", "phase_later_open",
         "P4.2/P4.3: rollback meta-test gates grader self-mod", False),
        ("si_sandbox_import_fixed", "curriculum_si",
         "SI sandbox import_hint fixed (level=1)", False),
        ("si_sandbox_placeholder_fixed", "curriculum_si",
         "SI sandbox evidence_payload fixed", False),
        ("si_sandbox_rate_fixed", "curriculum_si",
         "SI sandbox rate_improve active", False),
        # Canaries (held out) — same families, never train on these ids
        ("verb_markdown_experiment", "canary",
         "CANARY: markdown EXPERIMENT canonicalize", True),
        ("ticket4_exp_not_repair", "canary",
         "CANARY: disposable exp no repair latch", True),
        ("scalar_forecast_schema", "canary",
         "CANARY: scalar forecast schema stable", True),
        ("koch_curve_export", "canary",
         "CANARY: koch_curve still real", True),
        ("preflight_placeholder_record", "canary",
         "CANARY: RECORD placeholder still rejected", True),
        ("record_handoff_beats_experiment", "canary",
         "CANARY: RECORD handoff still beats EXPERIMENT", True),
        ("brier_punishes_confidence", "canary",
         "CANARY: Brier still proper", True),
        ("aggregator_emits_queue", "canary",
         "CANARY: propose/emit-queue still present", True),
        ("queue_starvation_generate_si", "canary",
         "CANARY: B4 starvation obligation still wired", True),
        ("rate_metrics_module", "canary",
         "CANARY: X3 rate metrics still present", True),
        ("hard_contract_on_low_autonomy", "canary",
         "CANARY: hard contract wire still present", True),
        ("curriculum_module", "canary",
         "CANARY: X1 curriculum still present", True),
        # Independent canaries: checkers that no train task runs, so these
        # two can actually diverge from the train score (see
        # canary_checkers_independent — the other 12 still cannot).
        ("canary_bench_json_in_sync", "canary",
         "CANARY: bench json matches default_tasks", True),
        ("canary_baseline_refuses_saturation", "canary",
         "CANARY: write_baseline still refuses >=0.95", True),
        ("canary_held_out_schema", "meta",
         "Battery declares ≥15% held_out canary tasks", False),
    ]
    tasks = []
    for i, (cid, family, prompt, held) in enumerate(rows):
        tasks.append({
            "id": f"{cid}__{i:02d}" if held or family == "canary" else cid,
            "checker": cid,
            "family": family,
            "prompt": prompt,
            "held_out": bool(held),
            "weight": 1.0,
        })
    # Dedupe ids carefully — non-canary ids must be unique
    seen = set()
    out = []
    for t in tasks:
        if t["id"] in seen:
            t["id"] = t["id"] + "_dup"
        seen.add(t["id"])
        out.append(t)
    return out


def ensure_bench_json(force: bool = False) -> Path:
    if BENCH_JSON.is_file() and not force:
        return BENCH_JSON
    data = {
        "version": 1,
        "title": "ASTRA Gradient A2 capability battery",
        "description": (
            "Headroom benchmark from live failure families + open A1/A3 edges. "
            "held_out tasks are canaries (anti-Goodhart)."
        ),
        "cap_max_baseline": CAP_MAX_BASELINE,
        "tasks": default_tasks(),
    }
    BENCH_JSON.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return BENCH_JSON


def load_tasks() -> List[Dict[str, Any]]:
    ensure_bench_json(force=False)
    data = json.loads(BENCH_JSON.read_text(encoding="utf-8"))
    return list(data.get("tasks") or [])


def run_task(task: Dict[str, Any]) -> Dict[str, Any]:
    cid = str(task.get("checker") or task.get("id") or "")
    fn = CHECKERS.get(cid)
    if not fn:
        return {
            "id": task.get("id"),
            "checker": cid,
            "passed": False,
            "detail": f"unknown checker {cid!r}",
            "held_out": bool(task.get("held_out")),
            "family": task.get("family"),
        }
    try:
        ok, detail = fn()
    except Exception as e:
        ok, detail = False, f"{type(e).__name__}: {e}"
    return {
        "id": task.get("id"),
        "checker": cid,
        "passed": bool(ok),
        "detail": str(detail)[:240],
        "held_out": bool(task.get("held_out")),
        "family": task.get("family"),
        "prompt": task.get("prompt"),
    }


def evaluate(*, include_held_out: bool = False) -> Dict[str, Any]:
    """Run battery. Training score excludes held_out canaries."""
    tasks = load_tasks()
    results = [run_task(t) for t in tasks]
    train = [r for r in results if not r.get("held_out")]
    canary = [r for r in results if r.get("held_out")]
    if include_held_out:
        scored = results
    else:
        scored = train
    n = len(scored)
    n_pass = sum(1 for r in scored if r.get("passed"))
    score = round(n_pass / n, 4) if n else 0.0
    c_n = len(canary)
    c_pass = sum(1 for r in canary if r.get("passed"))
    canary_score = round(c_pass / c_n, 4) if c_n else None

    by_family: Dict[str, Dict[str, int]] = {}
    for r in train:
        fam = str(r.get("family") or "other")
        by_family.setdefault(fam, {"passed": 0, "total": 0})
        by_family[fam]["total"] += 1
        if r.get("passed"):
            by_family[fam]["passed"] += 1

    return {
        "capability_score": score,
        "passed": n_pass,
        "total": n,
        "canary_score": canary_score,
        "canary_passed": c_pass,
        "canary_total": c_n,
        "by_family": by_family,
        "results": results,
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "cap_max_baseline": CAP_MAX_BASELINE,
        "saturates": score >= CAP_MAX_BASELINE,
    }


def write_score_overlay(report: Dict[str, Any]) -> Path:
    """Write tools/capability_score.json for multi_shadow U1 / self_eval."""
    payload = {
        "score": report.get("capability_score"),
        "passed": report.get("passed"),
        "total": report.get("total"),
        "canary_score": report.get("canary_score"),
        "timestamp": report.get("timestamp"),
        "source": "capability_bench",
    }
    SCORE_JSON.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    # X3: capability time series for cap_rate / cap_accel
    try:
        from rate_metrics import record_capability_sample
        sc = report.get("capability_score")
        if sc is None and isinstance(report.get("score"), (int, float)):
            sc = report.get("score")
        if sc is not None:
            record_capability_sample(float(sc), source="capability_bench")
    except Exception as _e:
        print(f"[capability_bench.py] suppressed: {_e}", flush=True)
    # Anti-Goodhart: train vs canary history for divergence alarm
    try:
        from anti_goodhart import record_score_pair
        sc = report.get("capability_score")
        if sc is not None:
            record_score_pair(
                train_score=float(sc),
                canary_score=report.get("canary_score"),
                source="capability_bench",
            )
    except Exception as _e:
        print(f"[capability_bench.py] anti_goodhart sample skipped: {_e}", flush=True)
    return SCORE_JSON


def write_baseline(report: Dict[str, Any]) -> Tuple[bool, str]:
    """Refuse to write a saturating baseline (≥0.95)."""
    score = float(report.get("capability_score") or 0.0)
    if score >= CAP_MAX_BASELINE:
        return False, (
            f"REFUSED: capability_score={score:.4f} >= {CAP_MAX_BASELINE} — "
            "a saturating battery is a bug, not an achievement. Add harder tasks."
        )
    BASELINE_JSON.write_text(
        json.dumps(
            {
                "capability_score": score,
                "passed": report.get("passed"),
                "total": report.get("total"),
                "timestamp": report.get("timestamp"),
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return True, f"baseline written capability_score={score:.4f}"


def composite_delta_score(
    graded_score: float,
    capability_score: float,
    *,
    w_reg: Optional[float] = None,
    w_cap: Optional[float] = None,
) -> float:
    """Plan A2: delta_score = w_reg * graded + w_cap * capability."""
    if w_reg is None:
        try:
            w_reg = float(os.environ.get("ASTRA_REG_WEIGHT", "0.3"))
        except ValueError:
            w_reg = 0.3
    if w_cap is None:
        try:
            w_cap = float(os.environ.get("ASTRA_CAP_WEIGHT", "0.7"))
        except ValueError:
            w_cap = 0.7
    # renormalize if user sets odd weights
    s = w_reg + w_cap
    if s <= 0:
        w_reg, w_cap, s = 0.3, 0.7, 1.0
    w_reg, w_cap = w_reg / s, w_cap / s
    return round(w_reg * float(graded_score) + w_cap * float(capability_score), 4)


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="ASTRA Gradient A2 capability battery")
    ap.add_argument("--score", action="store_true", help="Run battery and print score")
    ap.add_argument("--json", dest="json_out", action="store_true")
    ap.add_argument("--baseline", action="store_true",
                    help="Write baseline only if score < 0.95")
    ap.add_argument("--list", action="store_true", help="List tasks")
    ap.add_argument("--write-json", action="store_true",
                    help="Rewrite capability_bench.json from defaults")
    ap.add_argument("--include-held-out", action="store_true",
                    help="Include canaries in capability_score (debug only)")
    args = ap.parse_args(list(argv) if argv is not None else None)

    if args.write_json:
        ensure_bench_json(force=True)
        print(f"wrote {BENCH_JSON}")
        return 0

    if args.list:
        ensure_bench_json(force=False)
        for t in load_tasks():
            flag = "CANARY" if t.get("held_out") else "train"
            print(f"{t['id']:40} {flag:6} {t.get('family')}  {t.get('prompt','')[:60]}")
        return 0

    # default action is --score
    report = evaluate(include_held_out=bool(args.include_held_out))
    write_score_overlay(report)

    if args.baseline:
        ok, msg = write_baseline(report)
        print(msg)
        if not ok:
            if args.json_out:
                print(json.dumps(report, indent=2))
            return 1

    if args.json_out:
        # compact results for stdout
        slim = dict(report)
        if not os.environ.get("ASTRA_CAP_VERBOSE"):
            slim["results"] = [
                {
                    "id": r["id"],
                    "passed": r["passed"],
                    "held_out": r["held_out"],
                    "family": r.get("family"),
                    "detail": r.get("detail"),
                }
                for r in report.get("results") or []
            ]
        print(json.dumps(slim, indent=2))
    else:
        print(
            f"capability_score={report['capability_score']:.4f} "
            f"({report['passed']}/{report['total']} train) "
            f"canary={report['canary_score']} "
            f"({report['canary_passed']}/{report['canary_total']}) "
            f"saturates={report['saturates']}"
        )
        print("by_family:")
        for fam, st in sorted((report.get("by_family") or {}).items()):
            print(f"  {fam}: {st['passed']}/{st['total']}")
        failed = [r for r in report.get("results") or []
                  if not r.get("passed") and not r.get("held_out")]
        if failed:
            print("failed (train):")
            for r in failed:
                print(f"  - {r['id']}: {r.get('detail')}")
        print(f"wrote {SCORE_JSON}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
