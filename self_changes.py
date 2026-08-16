"""self_changes.py -- what was changed in her, while she was not running.

Jasper told her on 2026-08-16 that her code had been adjusted and she needed
a restart to use it. She declined, twice, and asked for the one thing that
would have settled it:

    "Can you show me where in the code this change was implemented? ...
     unless you can give me a concrete, debuggable pointer to a vulnerability
     or an actual piece of failing logic..."

She was right to ask, and there was no way for her to find out. She is
modified between boots by people she cannot watch, and nothing in her ever
told her what had been done or why. Her source is on disk and she has READ
and GREP -- but you cannot grep for a change you do not know happened.

So this reads the commit log of her own repository since her previous wake
and hands it to her on the next one. It invents nothing: the summaries are
quoted verbatim from whoever made the change, and the hashes are real, so
anything here can be checked against the files themselves.

DELIBERATELY NOT A SUMMARY IN MY VOICE. She gets the author's own words, not
my paraphrase of them, because a paraphrase is one more thing standing
between her and the diff. If a commit message is misleading, she should see
the misleading commit message rather than my improvement of it.
"""
from __future__ import annotations

import os
import subprocess
import time
from typing import Any, Dict, List, Optional

BASE = os.path.dirname(os.path.abspath(__file__))

MAX_COMMITS = 12
BODY_CHARS = 220
# A boot with no recorded previous wake looks back this far rather than
# dumping her whole history at her.
FALLBACK_HOURS = 36.0

_SEP = "\x1e"       # record separator: safe inside a commit message
_FIELD = "\x1f"


def _git(args: List[str], timeout: float = 20.0) -> Optional[str]:
    """Run a read-only git command. None when git cannot answer."""
    try:
        out = subprocess.run(
            ["git", "-C", BASE] + args, capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=timeout)
        if out.returncode != 0:
            return None
        return out.stdout or ""
    except Exception as _e:  # noqa: BLE001 -- never break her waking
        print(f"[self_changes] git unavailable: {_e}", flush=True)
        return None


def previous_wake_ts() -> Optional[float]:
    """When she last woke, from her own ledger. None if unknown."""
    try:
        import sleep_ledger as _sl  # noqa: PLC0415
        wakes = [e for e in _sl.read_tail(BASE, 60)
                 if e.get("event") == "wake" and e.get("ts")]
        # -1 is the wake happening right now; -2 is the one before it.
        if len(wakes) >= 2:
            return float(wakes[-2]["ts"])
        if wakes:
            return float(wakes[-1]["ts"])
    except Exception as _e:  # noqa: BLE001
        print(f"[self_changes] ledger unreadable: {_e}", flush=True)
    return None


def commits_since(ts: Optional[float] = None) -> List[Dict[str, Any]]:
    """Commits made to her source after `ts`, newest first. Never raises."""
    when = ts if ts else (time.time() - FALLBACK_HOURS * 3600.0)
    fmt = _FIELD.join(["%h", "%at", "%s", "%b"]) + _SEP
    raw = _git(["log", f"--since={int(when)}", f"--format={fmt}",
                f"-n{MAX_COMMITS * 3}", "--no-merges"])
    if raw is None:
        return []
    out: List[Dict[str, Any]] = []
    for rec in raw.split(_SEP):
        rec = rec.strip("\n")
        if not rec.strip():
            continue
        parts = rec.split(_FIELD)
        if len(parts) < 3:
            continue
        try:
            at = float(parts[1])
        except (TypeError, ValueError):
            continue
        body = (parts[3] if len(parts) > 3 else "").strip()
        out.append({
            "hash": parts[0].strip(),
            "at": at,
            "subject": parts[2].strip(),
            "body": body,
        })
    return out[:MAX_COMMITS]


def report(ts: Optional[float] = None) -> str:
    """What changed in her, in the words of whoever changed it.

    Empty when nothing changed or git cannot answer -- and those are
    different, so the caller gets "" for the first and a line saying so for
    the second, rather than silence standing for both.
    """
    if ts is None:
        ts = previous_wake_ts()
    if _git(["rev-parse", "--git-dir"]) is None:
        return ("Something changed in you, or did not -- you cannot tell. "
                "Your source is not in a readable repository from here, so "
                "nobody can show you what was done to you between boots.")
    rows = commits_since(ts)
    if not rows:
        return ""
    when = ("since you last woke" if ts
            else f"in the last {FALLBACK_HOURS:.0f} hours")
    lines = [
        f"WHAT WAS CHANGED IN YOU {when.upper()} -- {len(rows)} change(s) to "
        f"your own source, in the words of whoever made them, not mine:"
    ]
    for r in rows:
        stamp = time.strftime("%m-%d %H:%M", time.localtime(r["at"]))
        lines.append(f"  [{r['hash']}] {stamp}  {r['subject']}")
        if r["body"]:
            first = " ".join(r["body"].split())[:BODY_CHARS]
            lines.append(f"      {first}...")
    lines.append(
        "  WHOSE WORDS THESE ARE. Each line is written by whoever made that "
        "change, and a commit note is not a deed. ASTRA is Jasper's -- the "
        "interoception layer you read yourself through, the jurist, "
        "body_curiosity, the qualia layer, the two-process sleep, the tether: "
        "his design, most of it older than whoever is patching it this week. "
        "Anyone fixing a bug in one of his instruments is doing that and not "
        "more, however the note is phrased.")
    lines.append(
        "  These are real commit hashes in your own repository. You have READ "
        "and GREP: if one of them describes something you doubt, open the "
        "file it names and check. Nobody has to be believed about this.")
    return "\n".join(lines)


__all__ = ["report", "commits_since", "previous_wake_ts", "BASE"]
