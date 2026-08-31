#!/usr/bin/env python3
"""
edit_ledger.py — U2 causal edit ledger (PLAN_BEYOND_AASI_2026-07-30).

Append-only JSONL at tools/edit_ledger.jsonl.

Every accepted AND rejected self-mod candidate gets one row. Rejected
candidates are the more valuable half and used to be discarded after
multi_shadow picked a winner.

Schema (one object per line):
  {
    "ts": "ISO-ish local timestamp",
    "target_file": "outcome.py",
    "module_class": "scoring",
    "edit_kind": "guard_added",
    "lines_changed": 4,
    "blast_radius": 0.12,
    "predicted_delta": null,   # filled by U3 patch-critic later
    "actual_delta": 0.0,
    "accepted": false,
    "author": "multi_shadow",
    "bench_tasks_moved": [],   # filled when Gradient A2 battery exists
    "cycle": 0,
    "source": "multi_shadow|self_checkpoint",
    "description": "...",
    "pre_score": 1.0,
    "post_score": 1.0,
    "status": "evaluated|compile_fail|skip|promoted|regressed|committed"
  }

Pure stdlib. Safe to import from multi_shadow / self_checkpoint / tests.
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

_TOOLS = Path(__file__).resolve().parent
PROJECT = _TOOLS.parent
LEDGER_PATH = _TOOLS / "edit_ledger.jsonl"

# Coarse module taxonomy for U3 cell keys (module_class, edit_kind, …).
_MODULE_CLASS: Dict[str, str] = {
    "outcome": "scoring",
    "critic": "scoring",
    "efficacy": "scoring",
    "calibration": "scoring",
    "novelty_reward": "scoring",
    "loop_fine": "scoring",
    "continuity": "obligation",
    "omega_bridge": "obligation",
    "dream_exec": "execution",
    "dream": "execution",
    "artificer": "execution",
    "command_model": "execution",
    "coder": "execution",
    "activate": "execution",
    "mirror": "self_model",
    "oracle": "self_model",
    "foresight": "self_model",
    "affect": "affect",
    "persona": "affect",
    "compass": "values",
    "values": "values",
    "arbiter": "law",
    "honesty": "law",
    "sanitizer": "law",
    "families": "law",
    "self_eval": "eval",
    "self_checkpoint": "eval",
    "shadow_eval": "eval",
    "multi_shadow": "eval",
    "edit_ledger": "eval",
    "pattern_aggregator": "detect",
    "brain": "core",
    "llm": "core",
    "vessel": "core",
    "config": "core",
}


def ledger_path() -> Path:
    """Live ledger path. Tests must set ASTRA_EDIT_LEDGER_PATH to a temp file."""
    env = os.environ.get("ASTRA_EDIT_LEDGER_PATH", "").strip()
    if env:
        return Path(env)
    return LEDGER_PATH


def classify_module_class(target_file: str) -> str:
    """Map a target path to a coarse module_class string."""
    n = str(target_file or "").replace("\\", "/").strip()
    base = os.path.basename(n)
    stem = base[:-3] if base.endswith(".py") else base
    stem = stem.lower()
    if stem in _MODULE_CLASS:
        return _MODULE_CLASS[stem]
    # tools/foo.py
    if "tools/" in n.lower() or n.lower().startswith("tools"):
        return _MODULE_CLASS.get(stem, "tools")
    if n.lower().startswith("astra_v4/") or "/astra_v4/" in n.lower():
        return _MODULE_CLASS.get(stem, "law")
    return "other"


def classify_edit_kind(
    description: str = "",
    old_text: str = "",
    new_text: str = "",
) -> str:
    """Cheap edit-kind tag from description + text sizes."""
    d = " ".join(str(description or "").lower().split())
    old = str(old_text or "")
    new = str(new_text or "")
    if re.search(r"\b(guard|defensive|except|fallback|cooldown)\b", d):
        return "guard_added"
    if re.search(r"\b(docstring|comment|note|typo|spelling)\b", d):
        return "docstring"
    if re.search(r"\b(rename|alias)\b", d):
        return "rename"
    if re.search(r"\b(refactor|extract|cleanup|format)\b", d):
        return "refactor"
    if not old.strip() and new.strip():
        return "addition"
    if old.strip() and not new.strip():
        return "deletion"
    if len(new) > max(40, int(len(old) * 1.5)):
        return "expand"
    if len(new) < max(1, int(len(old) * 0.5)):
        return "shrink"
    return "replace"


def estimate_lines_changed(old_text: str = "", new_text: str = "") -> int:
    """Line-level change count (max of added/removed line counts)."""
    old_lines = str(old_text or "").splitlines()
    new_lines = str(new_text or "").splitlines()
    # Approximate: absolute size delta in lines, at least 1 if any text differs.
    delta = abs(len(new_lines) - len(old_lines))
    if old_text != new_text:
        delta = max(delta, 1)
    # If multi-line replace of similar size, count non-equal lines roughly.
    if old_lines and new_lines and abs(len(old_lines) - len(new_lines)) <= 2:
        mism = sum(1 for a, b in zip(old_lines, new_lines) if a != b)
        mism += abs(len(old_lines) - len(new_lines))
        delta = max(delta, mism)
    return int(delta)


def estimate_blast_radius(
    target_file: str = "",
    lines_changed: int = 0,
) -> float:
    """Cheap 0..1 blast proxy until tools/blast_radius.py exists (X4).

    Uses changed-line fraction of the target file when readable; else a
    soft function of lines_changed alone.
    """
    lc = max(0, int(lines_changed or 0))
    path = PROJECT / str(target_file or "")
    n_lines = 0
    try:
        if path.is_file():
            n_lines = max(1, len(path.read_text(encoding="utf-8", errors="replace").splitlines()))
    except OSError:
        n_lines = 0
    if n_lines > 0:
        frac = lc / float(n_lines)
    else:
        frac = lc / 100.0
    # Clamp soft: tiny edits stay small; large rewrites approach 1.
    return round(max(0.0, min(1.0, frac * 2.0)), 4)


def _atomic_append_line(path: Path, line: str) -> None:
    """Append one line. Uses open(a) which is atomic enough for single-line
    JSONL under normal single-writer SI / multi_shadow use."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(line)
        if not line.endswith("\n"):
            fh.write("\n")


def build_row(
    *,
    target_file: str = "",
    description: str = "",
    old_text: str = "",
    new_text: str = "",
    actual_delta: Optional[float] = None,
    predicted_delta: Optional[float] = None,
    accepted: bool = False,
    author: str = "astra",
    source: str = "unknown",
    status: str = "",
    pre_score: Optional[float] = None,
    post_score: Optional[float] = None,
    bench_tasks_moved: Optional[List[str]] = None,
    cycle: int = 0,
    extra: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Build one ledger row with derived fields filled."""
    lines = estimate_lines_changed(old_text, new_text)
    row: Dict[str, Any] = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "target_file": str(target_file or ""),
        "module_class": classify_module_class(target_file),
        "edit_kind": classify_edit_kind(description, old_text, new_text),
        "lines_changed": lines,
        "blast_radius": estimate_blast_radius(target_file, lines),
        "predicted_delta": predicted_delta,
        "actual_delta": (
            None if actual_delta is None else round(float(actual_delta), 6)
        ),
        "accepted": bool(accepted),
        "author": str(author or "astra"),
        "bench_tasks_moved": list(bench_tasks_moved or []),
        "cycle": int(cycle or 0),
        "source": str(source or "unknown"),
        "description": str(description or "")[:240],
        "status": str(status or ("accepted" if accepted else "rejected")),
    }
    if pre_score is not None:
        row["pre_score"] = round(float(pre_score), 6)
    if post_score is not None:
        row["post_score"] = round(float(post_score), 6)
    if extra:
        for k, v in extra.items():
            if k not in row:
                row[k] = v
    return row


def append_row(
    row: Optional[Dict[str, Any]] = None,
    *,
    path: Optional[Path] = None,
    **kwargs: Any,
) -> Dict[str, Any]:
    """Append one row. Pass either a full row dict or kwargs to build_row."""
    if row is None:
        row = build_row(**kwargs)
    out = path or ledger_path()
    _atomic_append_line(out, json.dumps(row, ensure_ascii=False, default=str))
    return row


def load_rows(path: Optional[Path] = None) -> List[Dict[str, Any]]:
    """Load all ledger rows (skip corrupt lines)."""
    p = path or ledger_path()
    if not p.is_file():
        return []
    rows: List[Dict[str, Any]] = []
    try:
        text = p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            rows.append(obj)
    return rows


def count_rows(path: Optional[Path] = None) -> int:
    return len(load_rows(path))


def summary(path: Optional[Path] = None) -> Dict[str, Any]:
    """Acceptance-oriented counts for U2."""
    rows = load_rows(path)
    accepted = [r for r in rows if r.get("accepted")]
    rejected = [r for r in rows if not r.get("accepted")]
    return {
        "path": str(path or ledger_path()),
        "n": len(rows),
        "n_accepted": len(accepted),
        "n_rejected": len(rejected),
        "rejected_fraction": (
            round(len(rejected) / len(rows), 4) if rows else 0.0
        ),
        "module_classes": sorted({
            str(r.get("module_class") or "") for r in rows if r.get("module_class")
        }),
        "edit_kinds": sorted({
            str(r.get("edit_kind") or "") for r in rows if r.get("edit_kind")
        }),
    }


def record_multi_shadow_race(
    report: Dict[str, Any],
    *,
    path: Optional[Path] = None,
    cycle: int = 0,
) -> List[Dict[str, Any]]:
    """Write one ledger row per candidate in a multi_shadow race report.

    Accepted only for the promoted winner. Evaluated losers, compile fails,
    and skips are rejected rows (training data for U3).
    """
    if not isinstance(report, dict):
        return []
    winner_file = report.get("winner")
    promoted = bool(report.get("promoted"))
    baseline = report.get("baseline")
    written: List[Dict[str, Any]] = []
    for cand in list(report.get("candidates") or []):
        if not isinstance(cand, dict):
            continue
        status = str(cand.get("status") or "")
        is_winner = (
            promoted
            and winner_file is not None
            and cand.get("file") == winner_file
        )
        # Only evaluated / compile_fail / skip produce rows.
        if status not in {"evaluated", "compile_fail", "skip", "promote_failed"}:
            # still record if it has a target (defensive)
            if not cand.get("target") and not cand.get("target_file"):
                continue
        delta = cand.get("delta")
        if delta is None and cand.get("score") is not None and baseline is not None:
            try:
                delta = float(cand["score"]) - float(baseline)
            except (TypeError, ValueError):
                delta = None
        post = cand.get("score")
        if post is None and baseline is not None and delta is not None:
            try:
                post = float(baseline) + float(delta)
            except (TypeError, ValueError):
                post = None
        row = append_row(
            path=path,
            target_file=str(cand.get("target") or cand.get("target_file") or ""),
            description=str(cand.get("description") or cand.get("file") or ""),
            old_text=str(cand.get("old_text") or ""),
            new_text=str(cand.get("new_text") or ""),
            actual_delta=delta,
            predicted_delta=None,
            accepted=bool(is_winner),
            author="multi_shadow",
            source="multi_shadow",
            status=("promoted" if is_winner else status or "rejected"),
            pre_score=baseline if baseline is not None else None,
            post_score=post,
            cycle=cycle,
            extra={
                "candidate_file": cand.get("file"),
                "reason": cand.get("reason"),
            },
        )
        written.append(row)
    return written


def record_checkpoint_outcome(
    *,
    target_file: str = "",
    description: str = "",
    pre_score: float,
    post_score: float,
    accepted: bool,
    status: str = "",
    author: str = "self_checkpoint",
    cycle: int = 0,
    path: Optional[Path] = None,
    old_text: str = "",
    new_text: str = "",
) -> Dict[str, Any]:
    """Append one row from self_checkpoint --post / rollback outcomes."""
    delta = round(float(post_score) - float(pre_score), 6)
    return append_row(
        path=path,
        target_file=target_file,
        description=description,
        old_text=old_text,
        new_text=new_text,
        actual_delta=delta,
        accepted=accepted,
        author=author,
        source="self_checkpoint",
        status=status or ("committed" if accepted else "regressed"),
        pre_score=pre_score,
        post_score=post_score,
        cycle=cycle,
    )


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv: Optional[Iterable[str]] = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="ASTRA U2 edit ledger")
    ap.add_argument("--summary", action="store_true", help="Print counts")
    ap.add_argument("--json", dest="json_out", action="store_true")
    ap.add_argument("--path", default="", help="Override ledger path")
    args = ap.parse_args(list(argv) if argv is not None else None)
    p = Path(args.path) if args.path else LEDGER_PATH
    if args.summary or args.json_out:
        s = summary(p)
        if args.json_out:
            print(json.dumps(s, indent=2))
        else:
            print(
                f"edit_ledger n={s['n']} accepted={s['n_accepted']} "
                f"rejected={s['n_rejected']} "
                f"rejected_fraction={s['rejected_fraction']}"
            )
            if s["module_classes"]:
                print("module_classes:", ", ".join(s["module_classes"]))
            if s["edit_kinds"]:
                print("edit_kinds:", ", ".join(s["edit_kinds"]))
        return 0
    ap.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
