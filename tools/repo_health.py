#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
repo_health.py — Gradient C2: git substrate hygiene.

Reports (and can refuse):
  - stale .git/index.lock
  - uncommitted path count
  - last-N degenerate commit messages (<12 chars or ^[@.\\s]*$)
  - index integrity via `git read-tree -m -n HEAD` (dry)

Also provides is_message_ok() for the commit-msg hook.

Usage:
  python tools/repo_health.py --check
  python tools/repo_health.py --check --json
  python tools/repo_health.py --validate-msg "my message here"
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

PROJECT = Path(__file__).resolve().parent.parent
MIN_MSG_LEN = 12
_DEGENERATE_RE = re.compile(r"^[@.\s]*$")


def _git(root: Path, *args: str, timeout: int = 30) -> Tuple[int, str]:
    try:
        r = subprocess.run(
            ["git", *args],
            cwd=str(root),
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        out = (r.stdout or "") + (r.stderr or "")
        return r.returncode, out.strip()
    except Exception as e:
        return 1, str(e)


def is_message_ok(msg: str) -> Tuple[bool, str]:
    """Reject messages under 12 chars or matching ^[@.\\s]*$."""
    text = (msg or "").strip()
    # subject line only (first line)
    subject = text.splitlines()[0].strip() if text else ""
    if len(subject) < MIN_MSG_LEN:
        return False, f"commit subject too short ({len(subject)} < {MIN_MSG_LEN})"
    if _DEGENERATE_RE.match(subject):
        return False, "degenerate commit subject (only @ . whitespace)"
    return True, "ok"


def check_index_lock(root: Path = PROJECT) -> Dict[str, Any]:
    lock = root / ".git" / "index.lock"
    exists = lock.is_file()
    return {
        "ok": not exists,
        "path": str(lock),
        "exists": exists,
        "detail": "stale index.lock present" if exists else "no index.lock",
    }


def check_uncommitted(root: Path = PROJECT) -> Dict[str, Any]:
    rc, out = _git(root, "status", "--porcelain")
    if rc != 0:
        return {"ok": False, "count": -1, "detail": f"git status failed: {out[:200]}"}
    lines = [ln for ln in out.splitlines() if ln.strip()]
    return {
        "ok": True,
        "count": len(lines),
        "detail": f"{len(lines)} uncommitted path(s)",
        "sample": lines[:20],
    }


def check_recent_messages(root: Path = PROJECT, n: int = 12) -> Dict[str, Any]:
    rc, out = _git(root, "log", f"-{n}", "--pretty=%s")
    if rc != 0:
        return {
            "ok": False,
            "degenerate": [],
            "detail": f"git log failed: {out[:200]}",
        }
    bad = []
    msgs = []
    for line in out.splitlines():
        s = line.strip()
        if not s:
            continue
        msgs.append(s)
        ok, why = is_message_ok(s)
        if not ok:
            bad.append({"subject": s, "why": why})
    return {
        "ok": len(bad) == 0,
        "checked": len(msgs),
        "degenerate": bad,
        "detail": (
            f"{len(bad)} degenerate of last {len(msgs)}"
            if bad else f"last {len(msgs)} subjects ok"
        ),
    }


def check_index_integrity(root: Path = PROJECT) -> Dict[str, Any]:
    """Dry-run merge of HEAD into index; non-zero = index problems."""
    rc, out = _git(root, "read-tree", "-m", "-n", "HEAD")
    # Some git versions: read-tree -n may still touch; -m -n HEAD is the plan.
    if rc != 0:
        # Fallback: git fsck --no-dangling is heavy; try update-index --refresh --stdin empty
        rc2, out2 = _git(root, "diff-index", "--quiet", "HEAD", "--")
        # diff-index quiet: 0 clean vs HEAD for tracked; 1 differences; other fail
        if rc2 in (0, 1):
            return {
                "ok": True,
                "detail": "read-tree dry failed but diff-index usable",
                "read_tree": out[:200],
            }
        return {
            "ok": False,
            "detail": f"index integrity fail: {out[:200] or out2[:200]}",
        }
    return {"ok": True, "detail": "read-tree -m -n HEAD ok"}


def check(
    root: Path = PROJECT,
    *,
    fail_on_lock: bool = True,
    fail_on_degenerate: bool = False,
    fail_on_uncommitted: Optional[int] = None,
) -> Dict[str, Any]:
    """Full report. exit-style ok=False if hard failures."""
    report: Dict[str, Any] = {
        "root": str(root),
        "index_lock": check_index_lock(root),
        "uncommitted": check_uncommitted(root),
        "messages": check_recent_messages(root),
        "index_integrity": check_index_integrity(root),
    }
    hard = []
    if fail_on_lock and not report["index_lock"]["ok"]:
        hard.append("index.lock")
    if not report["index_integrity"]["ok"]:
        hard.append("index_integrity")
    if fail_on_degenerate and not report["messages"]["ok"]:
        hard.append("degenerate_messages")
    if fail_on_uncommitted is not None:
        c = report["uncommitted"].get("count", 0)
        if isinstance(c, int) and c > fail_on_uncommitted:
            hard.append(f"uncommitted>{fail_on_uncommitted}")
    report["hard_failures"] = hard
    report["ok"] = len(hard) == 0
    return report


def refuse_pre_if_locked(root: Path = PROJECT) -> Tuple[bool, str]:
    """C2: --pre must refuse when .git/index.lock exists."""
    info = check_index_lock(root)
    if not info["ok"]:
        return False, (
            "REFUSED: .git/index.lock is present. Another git process may be "
            "running, or a previous git died mid-write. Clear the lock only if "
            "no git is active, then re-run --pre."
        )
    integ = check_index_integrity(root)
    if not integ["ok"]:
        return False, f"REFUSED: git index integrity: {integ.get('detail')}"
    return True, "ok"


def main() -> int:
    ap = argparse.ArgumentParser(description="ASTRA git substrate health")
    ap.add_argument("--check", action="store_true", help="Run full health report")
    ap.add_argument("--json", action="store_true")
    ap.add_argument(
        "--validate-msg", metavar="MSG",
        help="Validate a commit message (exit 1 if bad)",
    )
    ap.add_argument(
        "--fail-degenerate", action="store_true",
        help="Treat recent degenerate messages as hard failure",
    )
    ap.add_argument(
        "--max-uncommitted", type=int, default=None,
        help="Hard-fail if uncommitted paths exceed N",
    )
    ap.add_argument(
        "--root", default=str(PROJECT),
        help="Repo root (default: project parent of tools/)",
    )
    args = ap.parse_args()
    root = Path(args.root)

    if args.validate_msg is not None:
        ok, why = is_message_ok(args.validate_msg)
        if args.json:
            print(json.dumps({"ok": ok, "detail": why}))
        else:
            print("OK" if ok else f"BAD: {why}")
        return 0 if ok else 1

    if not args.check:
        ap.print_help()
        return 2

    rep = check(
        root,
        fail_on_lock=True,
        fail_on_degenerate=args.fail_degenerate,
        fail_on_uncommitted=args.max_uncommitted,
    )
    if args.json:
        print(json.dumps(rep, indent=2))
    else:
        print("=== ASTRA repo_health ===")
        print(f"root: {rep['root']}")
        for key in ("index_lock", "uncommitted", "messages", "index_integrity"):
            block = rep[key]
            flag = "OK" if block.get("ok") else "FAIL"
            print(f"  [{flag}] {key}: {block.get('detail')}")
            if key == "messages" and block.get("degenerate"):
                for d in block["degenerate"][:5]:
                    print(f"         - {d.get('subject')!r}: {d.get('why')}")
        print(f"overall: {'OK' if rep['ok'] else 'FAIL'} hard={rep['hard_failures']}")
    return 0 if rep["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
