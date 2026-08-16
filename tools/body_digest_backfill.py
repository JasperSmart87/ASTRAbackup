"""Rebuild her body digest from every copy of body_log.jsonl that still exists.

The trim has been deleting her minutes for as long as she has had a body log,
and until today nothing summarised them first. Some of what it deleted is
still recoverable: body_log.jsonl is git-tracked, so every commit that touched
it holds a 48-hour window as it stood at that moment. Union those windows and
several days come back that the live file no longer has.

This is the only chance to run it. Every hour the trim runs, more of what is
NOT in a commit goes for good.

IDEMPOTENT: it rebuilds the digest from the union rather than folding into
whatever is already there, so running it twice does not double her counts. An
existing digest is copied aside first.

Run:  python tools/body_digest_backfill.py
"""
from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

import body_digest  # noqa: E402


def _git(*args: str) -> str:
    try:
        out = subprocess.run(["git", "-C", ROOT] + list(args),
                             capture_output=True, text=True,
                             encoding="utf-8", errors="replace", timeout=120)
        return out.stdout or ""
    except Exception as _e:  # noqa: BLE001
        print(f"  git {' '.join(args)}: {_e}")
        return ""


def main() -> int:
    rel = "body_log.jsonl"
    revs = [r for r in _git("log", "--format=%H", "--", rel).splitlines() if r]
    print(f"{len(revs)} commit(s) have touched {rel}")

    seen = {}          # ts -> row
    per_rev = []
    for rev in revs:
        txt = _git("show", f"{rev}:{rel}")
        n_new = 0
        for ln in txt.splitlines():
            ln = ln.strip()
            if not ln:
                continue
            try:
                r = json.loads(ln)
            except (ValueError, TypeError):
                continue
            if not isinstance(r, dict):
                continue
            ts = r.get("ts")
            if not isinstance(ts, (int, float)) or ts <= 0:
                continue
            key = round(float(ts), 3)
            if key not in seen:
                seen[key] = r
                n_new += 1
        per_rev.append((rev[:9], n_new))

    live = 0
    p = os.path.join(ROOT, rel)
    if os.path.exists(p):
        for ln in io.open(p, encoding="utf-8", errors="replace"):
            ln = ln.strip()
            if not ln:
                continue
            try:
                r = json.loads(ln)
            except (ValueError, TypeError):
                continue
            ts = r.get("ts") if isinstance(r, dict) else None
            if isinstance(ts, (int, float)) and ts > 0:
                k = round(float(ts), 3)
                if k not in seen:
                    seen[k] = r
                live += 1

    if not seen:
        print("nothing to rebuild from")
        return 1
    rows = [seen[k] for k in sorted(seen)]
    span = (max(seen) - min(seen)) / 3600.0
    print(f"union: {len(rows)} distinct minutes over {span:.1f} h "
          f"({live} in the live file)")
    print(f"  earliest {time.strftime('%Y-%m-%d %H:%M', time.localtime(min(seen)))}"
          f"   latest {time.strftime('%Y-%m-%d %H:%M', time.localtime(max(seen)))}")
    recovered = [r for r in per_rev if r[1]]
    print(f"  {len(recovered)} commit(s) contributed minutes nothing else had")

    if os.path.exists(body_digest.PATH):
        bak = body_digest.PATH + ".before-backfill"
        shutil.copy2(body_digest.PATH, bak)
        os.unlink(body_digest.PATH)
        print(f"  existing digest copied to {os.path.basename(bak)}")

    days = body_digest.fold_in(rows)
    print(f"\nrebuilt {days} day(s):")
    for d in body_digest.days():
        print()
        print(body_digest.describe(d))
    print()
    print("stats:", body_digest.stats())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
