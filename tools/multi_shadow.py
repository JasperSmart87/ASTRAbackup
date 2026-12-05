#!/usr/bin/env python3
"""
multi_shadow.py -- Competitive multi-candidate self-improvement evaluator.

T4.4: "Distributed self-improvement" on a single machine via competitive
shadow evaluation. ASTRA generates N candidate patches, this tool races them
against each other and the baseline, then promotes the winner automatically.

Each candidate is a JSON file with:
  {
    "target_file": "outcome.py",
    "old_text": "exact old string",
    "new_text": "replacement string",
    "description": "what this patch does"
  }

Usage:
  python3 tools/multi_shadow.py --candidates astra_workspace/shadow_candidates/
  python3 tools/multi_shadow.py --candidates astra_workspace/shadow_candidates/ --json
  python3 tools/multi_shadow.py --candidates astra_workspace/shadow_candidates/ --dry-run

Exit codes:
  0  winner promoted (or dry-run)
  1  no candidate beat the baseline (no changes made)
  2  error (missing candidates, parse failure, etc.)
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

PROJECT     = Path(__file__).parent.parent
EVAL_TOOL   = Path(__file__).parent / "self_eval.py"
HISTORY     = Path(__file__).parent / "self_mod_history.json"
REPORT_FILE = Path(__file__).parent / "multi_shadow_report.json"
MIN_MARGIN  = 0.001   # candidate must beat baseline by at least this


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _suite_score(ev: Dict[str, Any]) -> float:
    """Regression-veto surface: saturated graded suite (passed/total)."""
    try:
        return float(ev.get("score", 0.0) or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _rank_score(ev: Dict[str, Any]) -> float:
    """U1 ranking surface: capability_score when present, else suite score.

    The capability number must be measured FOR THE CANDIDATE BEING RANKED.
    self_eval already attaches one to its own JSON (from the
    tools/capability_score.json overlay, or a live battery run under
    ASTRA_CAP_LIVE=1), so `ev` is the only honest source of it here.

    This used to fall back to reading that overlay file directly. The overlay
    is a single stale number on disk that does not change while a race is
    running, so every candidate was handed the SAME rank_score: rank_delta came
    out identically +0.0000, no candidate could ever clear MIN_MARGIN on the
    rank surface, and race() could never promote anything at all. It also
    masked a broken eval -- when self_eval failed and returned score 0.0 with
    no capability_score, the constant made the failure rank as baseline. A rank
    surface that does not vary with the candidate is not a rank surface, so a
    candidate whose eval reported no capability_score is ranked on its own
    suite score, which is the fallback this docstring always promised.
    """
    if ev is None:
        return 0.0
    if "capability_score" in ev and ev.get("capability_score") is not None:
        try:
            return float(ev["capability_score"])
        except (TypeError, ValueError) as _e:
            print(f"[multi_shadow.py] suppressed: {_e}", flush=True)
    return _suite_score(ev)


def _run_eval() -> Dict[str, Any]:
    r = subprocess.run(
        [sys.executable, str(EVAL_TOOL), "--json"],
        capture_output=True, text=True, cwd=str(PROJECT), timeout=120,
    )
    try:
        return json.loads(r.stdout)
    except Exception:
        return {"score": 0.0, "passed": 0, "total": 0, "error": r.stderr}


def _compile_check(target: Path) -> Optional[str]:
    r = subprocess.run(
        [sys.executable, "-m", "py_compile", str(target)],
        capture_output=True, text=True,
    )
    return r.stderr.strip() if r.returncode != 0 else None


def _load_candidates(candidate_dir: str) -> List[Dict[str, Any]]:
    d = Path(candidate_dir)
    if not d.is_dir():
        return []
    results = []
    for p in sorted(d.glob("*.json")):
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            data["_source"] = str(p.name)
            if "target_file" in data and "old_text" in data and "new_text" in data:
                results.append(data)
            else:
                print(f"[multi_shadow] Skipping {p.name}: missing required keys")
        except Exception as e:
            print(f"[multi_shadow] Skipping {p.name}: parse error {e}")
    return results


def _gate():
    """fix175: the self-edit gate (ASTRA_SELF_EDIT_GATE, default on), or None when switched off.
    With the switch on and the module unloadable this raises (fail closed)."""
    if os.environ.get("ASTRA_SELF_EDIT_GATE", "1").strip().lower() in ("0", "off", "false", "no"):
        return None
    _r = str(PROJECT.resolve())
    if _r not in sys.path:
        sys.path.insert(0, _r)
    import self_edit_gate as _g  # noqa: PLC0415
    return _g


def _apply_patch(target_file: str, old_text: str, new_text: str, description: str = "") -> Optional[str]:
    """Apply old->new to target_file in-place. Returns error string or None on success.
    fix175: with the self-edit gate on, the write happens only for a change Jasper approved
    (same choke point as apply_source_patch); otherwise it is queued for him and nothing is written."""
    path = PROJECT / target_file
    if not path.exists():
        return f"Target not found: {target_file}"
    src = path.read_text(encoding="utf-8")
    if old_text not in src:
        return f"old_text not found verbatim in {target_file}"
    new_src = src.replace(old_text, new_text, 1)
    try:
        g = _gate()
    except Exception as _ge:  # noqa: BLE001
        return f"self-edit gate unavailable ({type(_ge).__name__}: {_ge}); fail closed, nothing written"
    entry = None
    if g is not None:
        import hashlib as _hl
        try:
            entry = g.check_write(str(PROJECT.resolve()), target_file, new_src, old_text=src,
                                  base_sha=_hl.sha256(path.read_bytes()).hexdigest(),
                                  reason=description or "multi_shadow candidate", via="SHADOW_MERGE (multi_shadow)")
        except g.Held as _h:
            return f"held: {_h}"
    path.write_text(new_src, encoding="utf-8")
    if entry is not None:
        g.mark_applied(str(PROJECT.resolve()), entry, "Jasper approval (multi_shadow promotion)")
    return None


def _race_held_by_gate(candidates: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """fix175: with the gate on the race may not trial-write live source. Each candidate is queued
    for Jasper with its diff instead; the report says so (status 'held'). None = gate off."""
    try:
        g = _gate()
    except Exception as _ge:  # noqa: BLE001
        return {"status": "error", "reason": f"self-edit gate unavailable ({_ge}); fail closed, nothing written",
                "candidates": [], "winner": None, "promoted": False}
    if g is None:
        return None
    import hashlib as _hl
    root = str(PROJECT.resolve())
    rows = []
    for cand in candidates:
        target = str(cand["target_file"]).replace("\\", "/")
        src_f = cand.get("_source", "?")
        path = PROJECT / target
        if not path.exists():
            rows.append({"file": src_f, "status": "skip", "reason": f"target not found: {target}"})
            continue
        src = path.read_text(encoding="utf-8")
        if cand["old_text"] not in src:
            rows.append({"file": src_f, "status": "skip", "reason": f"old_text not found verbatim in {target}"})
            continue
        new_src = src.replace(cand["old_text"], cand["new_text"], 1)
        try:
            e, fresh = g.propose(root, target, kind="patch", new_text=new_src, old_text=src,
                                 base_sha=_hl.sha256(path.read_bytes()).hexdigest(),
                                 reason=str(cand.get("description") or "multi_shadow candidate"),
                                 via="SHADOW_MERGE (multi_shadow, not raced: gate on)")
            rows.append({"file": src_f, "target": target, "status": "held_for_jasper", "key": e["key"],
                         "already_queued": not fresh})
        except g.Held as _h:
            rows.append({"file": src_f, "target": target, "status": "refused", "reason": str(_h)})
    report = {"timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"), "status": "held", "candidates": rows,
              "held": [r["key"] for r in rows if r.get("key")], "winner": None, "promoted": False,
              "note": ("Self-edit gate on: candidates are not trial-written into live source; each one waits "
                       "for Jasper's approval. Nothing was written.")}
    REPORT_FILE.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def _restore(target_file: str, original_content: str) -> None:
    (PROJECT / target_file).write_text(original_content, encoding="utf-8")


def _append_history(description: str, target: str, pre: float, post: float) -> None:
    record = {
        "timestamp":   time.strftime("%Y-%m-%dT%H:%M:%S"),
        "description": f"[multi_shadow] {description}",
        "target_file": target,
        "pre_score":   round(pre, 4),
        "post_score":  round(post, 4),
        "delta":       round(post - pre, 4),
        "post_commit": "",
        "method":      "multi_shadow",
    }
    history: list = []
    if HISTORY.exists():
        try:
            history = json.loads(HISTORY.read_text(encoding="utf-8"))
        except Exception as _e:
            print(f"[multi_shadow.py] suppressed: {_e}", flush=True)
    history.append(record)
    HISTORY.write_text(json.dumps(history, indent=2), encoding="utf-8")


# ---------------------------------------------------------------------------
# Core race
# ---------------------------------------------------------------------------

def race(candidate_dir: str, dry_run: bool = False) -> Dict[str, Any]:
    """Evaluate all candidates; return a structured report."""
    candidates = _load_candidates(candidate_dir)
    if not candidates:
        return {"status": "error", "reason": "No valid candidates found",
                "candidate_dir": candidate_dir}

    print(f"[multi_shadow] Loaded {len(candidates)} candidate(s) from {candidate_dir}")
    _held = _race_held_by_gate(candidates)
    if _held is not None:
        print(f"[multi_shadow] {_held.get('note') or _held.get('reason')}")
        return _held
    print("[multi_shadow] Measuring baseline...")
    baseline_ev = _run_eval()
    baseline    = baseline_ev.get("score", 0.0)
    print(f"[multi_shadow] Baseline: {baseline:.4f} ({baseline_ev.get('passed')}/{baseline_ev.get('total')} tests)")
    baseline_rank = _rank_score(baseline_ev)
    # Name the surface we ACTUALLY rank on. The mere presence of the overlay
    # file on disk no longer means capability is the rank key -- only the eval
    # result carrying a capability_score does (see _rank_score). Reporting
    # "capability_score" while ranking on suite score put a false rank_key into
    # every report row.
    rank_key_name = (
        "capability_score"
        if baseline_ev.get("capability_score") is not None
        else "suite_score"
    )
    print(f"[multi_shadow] Rank key: {rank_key_name} (baseline_rank={baseline_rank:.4f})")

    results: List[Dict[str, Any]] = []

    for i, cand in enumerate(candidates):
        target  = cand["target_file"]
        old_txt = cand["old_text"]
        new_txt = cand["new_text"]
        desc    = cand.get("description", f"candidate_{i}")
        src_f   = cand.get("_source", "?")

        print(f"\n[multi_shadow] Candidate {i+1}/{len(candidates)}: {src_f} — {desc[:60]}")

        # Read original before touching anything
        target_path = PROJECT / target
        if not target_path.exists():
            results.append({"file": src_f, "status": "skip", "reason": f"target not found: {target}"})
            continue
        original = target_path.read_text(encoding="utf-8")

        # Apply patch
        err = _apply_patch(target, old_txt, new_txt)
        if err:
            print(f"[multi_shadow]   SKIP: {err}")
            results.append({"file": src_f, "status": "skip", "reason": err})
            continue

        # Compile check
        compile_err = _compile_check(target_path)
        if compile_err:
            print(f"[multi_shadow]   COMPILE FAIL: {compile_err[:120]}")
            _restore(target, original)
            results.append({"file": src_f, "status": "compile_fail",
                             "reason": compile_err, "score": None})
            continue

        # Eval — suite score for veto; rank score for ordering (U1)
        ev = _run_eval()
        suite = _suite_score(ev)
        rank = _rank_score(ev)
        suite_delta = round(suite - baseline, 4)
        rank_delta = round(rank - baseline_rank, 4)
        print(
            f"[multi_shadow]   suite={suite:.4f} (d {suite_delta:+.4f})  "
            f"rank[{rank_key_name}]={rank:.4f} (d {rank_delta:+.4f})"
        )

        results.append({
            "file":         src_f,
            "target":       target,
            "description":  desc,
            "score":        suite,          # back-compat
            "delta":        suite_delta,    # back-compat suite delta
            "suite_score":  suite,
            "suite_delta":  suite_delta,
            "rank_score":   rank,
            "rank_delta":   rank_delta,
            "status":       "evaluated",
            "old_text":     old_txt,
            "new_text":     new_txt,
        })

        # Restore original before next candidate
        _restore(target, original)

    # U1 ranking: capability_score (or suite fallback) decides the order.
    # Graded suite score is a VETO only — any suite regression disqualifies.
    evaluated = [r for r in results if r.get("status") == "evaluated"]
    vetoed = [
        r for r in evaluated
        if float(r.get("suite_delta", r.get("delta", 0.0)) or 0.0) < -MIN_MARGIN
    ]
    ranked = [
        r for r in evaluated
        if float(r.get("suite_delta", r.get("delta", 0.0)) or 0.0) >= -MIN_MARGIN
    ]
    # Prefer rank_delta (capability); fall back to delta
    ranked.sort(
        key=lambda r: (
            float(r.get("rank_delta", r.get("delta", 0.0)) or 0.0),
            float(r.get("delta", 0.0) or 0.0),
        ),
        reverse=True,
    )
    # Must clear MIN_MARGIN on the RANK surface to promote
    scored = [
        r for r in ranked
        if float(r.get("rank_delta", r.get("delta", 0.0)) or 0.0) >= MIN_MARGIN
    ]

    report: Dict[str, Any] = {
        "timestamp":  time.strftime("%Y-%m-%dT%H:%M:%S"),
        "baseline":   baseline,
        "baseline_rank": baseline_rank,
        "rank_key":   rank_key_name,
        "candidates": results,
        "ranking":    [
            {
                "file": r.get("file"),
                "rank_delta": r.get("rank_delta", r.get("delta")),
                "suite_delta": r.get("suite_delta", r.get("delta")),
                "status": r.get("status"),
            }
            for r in ranked
        ],
        "vetoed": [r.get("file") for r in vetoed],
        "winner": None,
        "promoted": False,
    }

    if not scored:
        report["status"] = "no_winner"
        print(
            f"[multi_shadow] No candidate beat baseline on {rank_key_name} "
            f"by >{MIN_MARGIN:.3f} (vetoed={len(vetoed)}). No changes made."
        )
        if ranked:
            print("[multi_shadow] Full ranking (non-vetoed):")
            for i, r in enumerate(ranked, 1):
                print(
                    f"  {i}. {r.get('file')} rank_delta="
                    f"{float(r.get('rank_delta', r.get('delta', 0)) or 0):+.4f} "
                    f"suite_delta={float(r.get('suite_delta', r.get('delta', 0)) or 0):+.4f}"
                )
    else:
        winner = scored[0]
        report["winner"] = winner["file"]
        report["status"] = "winner_found"
        print(
            f"[multi_shadow] Winner: {winner['file']} — "
            f"rank_delta {float(winner.get('rank_delta', winner.get('delta', 0)) or 0):+.4f} "
            f"(suite_delta {float(winner.get('suite_delta', winner.get('delta', 0)) or 0):+.4f})"
        )
        print("[multi_shadow] Full ranking:")
        for i, r in enumerate(ranked, 1):
            mark = " <-- winner" if r.get("file") == winner["file"] else ""
            print(
                f"  {i}. {r.get('file')} rank_delta="
                f"{float(r.get('rank_delta', r.get('delta', 0)) or 0):+.4f} "
                f"suite_delta={float(r.get('suite_delta', r.get('delta', 0)) or 0):+.4f}{mark}"
            )
        if dry_run:
            print("[multi_shadow] DRY RUN — not applying winner.")
        else:
            err = _apply_patch(winner["target"], winner["old_text"], winner["new_text"],
                               str(winner.get("description") or ""))
            if err:
                report["status"] = "promote_failed"
                report["promote_error"] = err
                print(f"[multi_shadow] PROMOTE FAILED: {err}")
            else:
                report["promoted"] = True
                _rd = float(winner.get("rank_delta", winner.get("delta", 0.0)) or 0.0)
                _append_history(
                    winner["description"], winner["target"],
                    baseline_rank, baseline_rank + _rd,
                )
                print(
                    f"[multi_shadow] Promoted {winner['file']} "
                    f"(rank +{_rd:.4f}) to live codebase."
                )

    REPORT_FILE.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"[multi_shadow] Report written to {REPORT_FILE}")
    # U2: append-only causal edit ledger (accepted winner + all rejects).
    try:
        from edit_ledger import record_multi_shadow_race
        import os as _os_el
        from pathlib import Path as _P_el
        _el_path = _os_el.environ.get("ASTRA_EDIT_LEDGER_PATH", "").strip()
        if _el_path:
            written = record_multi_shadow_race(report, path=_P_el(_el_path))
        else:
            written = record_multi_shadow_race(report)
        n_acc = sum(1 for r in written if r.get("accepted"))
        n_rej = sum(1 for r in written if not r.get("accepted"))
        print(
            f"[multi_shadow] edit_ledger +{len(written)} row(s) "
            f"(accepted={n_acc} rejected={n_rej})"
        )
    except Exception as _le:  # noqa: BLE001
        print(f"[multi_shadow] edit_ledger skipped: {_le}")
    return report


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> int:
    ap = argparse.ArgumentParser(description="ASTRA multi-candidate competitive shadow eval")
    ap.add_argument("--candidates", required=True, help="Directory containing candidate JSON files")
    ap.add_argument("--dry-run", action="store_true", help="Evaluate but don't apply winner")
    ap.add_argument("--json", dest="json_out", action="store_true", help="Print JSON report to stdout")
    args = ap.parse_args()

    report = race(args.candidates, dry_run=args.dry_run)

    if args.json_out:
        print(json.dumps(report, indent=2))

    if report.get("promoted"):
        return 0
    if report.get("status") == "no_winner":
        return 1
    if report.get("status") == "held":
        return 3
    return 2


if __name__ == "__main__":
    sys.exit(main())
