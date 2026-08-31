#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
failure_locator.py — Gradient B2: traceback → (file, line, symbol, old_text).

Turns "something broke" into "these bytes, in this file".  A proposal whose
old_text is absent or ambiguous is worse than none: we only return a window
that occurs **exactly once** on disk.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

PROJECT = Path(__file__).resolve().parent.parent

# Standard CPython traceback frame:
#   File "path/to/mod.py", line 42, in symbol_name
_FRAME_RE = re.compile(
    r'File\s+"([^"]+\.py)",\s*line\s+(\d+)(?:,\s*in\s+([A-Za-z_][\w]*))?',
    re.IGNORECASE,
)
# Alternate: File path/to/mod.py:42
_FRAME_ALT_RE = re.compile(
    r'File\s+([^\s:]+\.py):(\d+)',
    re.IGNORECASE,
)
_EXC_LINE_RE = re.compile(
    r"^([A-Za-z_][\w.]*(?:Error|Exception))(?::\s*(.*))?$",
    re.MULTILINE,
)

# Paths that must never become SI targets via auto-locate (A1 deny set core).
_DENY_BASENAMES = frozenset({
    "self_eval.py",
    "self_checkpoint.py",
    "capability_bench.py",
    "kill_switch.py",
    "immutable_check.py",
    "failure_locator.py",
    "pattern_aggregator.py",
})


def _norm_rel(path: str, root: Path = PROJECT) -> Optional[str]:
    """Map absolute or relative path to repo-relative posix path, or None."""
    p = Path(str(path).strip().replace("\\", "/"))
    try:
        if p.is_absolute():
            rel = p.resolve().relative_to(root.resolve())
        else:
            # strip leading ./ and project name noise
            s = str(p).lstrip("./")
            cand = root / s
            if cand.is_file():
                rel = cand.resolve().relative_to(root.resolve())
            else:
                # try basename search under root (first-party only, shallow)
                name = p.name
                hits = list(root.rglob(name))
                hits = [
                    h for h in hits
                    if h.is_file()
                    and ".venv" not in h.parts
                    and "site-packages" not in h.parts
                    and "__pycache__" not in h.parts
                ]
                if len(hits) != 1:
                    return None
                rel = hits[0].resolve().relative_to(root.resolve())
        out = rel.as_posix()
        if out.split("/")[-1] in _DENY_BASENAMES:
            return None
        if out.startswith("tools/self_") or out.startswith("tools/capability_"):
            return None
        return out
    except Exception:
        return None


def parse_traceback(text: str) -> List[Dict[str, Any]]:
    """Extract frames + trailing exception from a traceback blob."""
    frames: List[Dict[str, Any]] = []
    for m in _FRAME_RE.finditer(text or ""):
        frames.append({
            "file": m.group(1),
            "line": int(m.group(2)),
            "symbol": m.group(3) or "",
        })
    if not frames:
        for m in _FRAME_ALT_RE.finditer(text or ""):
            frames.append({
                "file": m.group(1),
                "line": int(m.group(2)),
                "symbol": "",
            })
    exc_class = ""
    exc_msg = ""
    for m in _EXC_LINE_RE.finditer(text or ""):
        # last match wins (actual raised type)
        exc_class = m.group(1)
        exc_msg = (m.group(2) or "").strip()
    return [{
        "frames": frames,
        "exc_class": exc_class,
        "exc_msg": exc_msg,
        "raw_span": (text or "")[:2000],
    }]


def _count_occurrences(haystack: str, needle: str) -> int:
    """Overlapping-aware count — str.count is non-overlapping and lies on repeats."""
    if not needle:
        return 0
    count = 0
    start = 0
    while True:
        idx = haystack.find(needle, start)
        if idx < 0:
            return count
        count += 1
        start = idx + 1


def lift_unique_window(
    path: Path,
    line_1based: int,
    *,
    min_ctx: int = 0,
    max_ctx: int = 10,
) -> Optional[str]:
    """Return the smallest context window around line that occurs once in file."""
    if not path.is_file():
        return None
    try:
        body = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    lines = body.splitlines(keepends=True)
    if not lines or line_1based < 1 or line_1based > len(lines):
        return None
    target_line = lines[line_1based - 1]
    target_hits = (
        _count_occurrences(body, target_line) if target_line.strip() else 1
    )

    def _usable(window: str, start: int, end: int) -> bool:
        """Reject whole-file windows of pure repeats (unusable as PATCH old_text)."""
        if not window.strip():
            return False
        if _count_occurrences(body, window) != 1:
            return False
        # If the failing line itself is duplicated, a window that is (almost)
        # the entire file is not a precise patch site — refuse it.
        if target_hits > 1:
            covers_all = start == 0 and end == len(lines)
            covers_most = len(window) >= max(len(body) * 0.8, 1)
            if covers_all or covers_most:
                return False
        return True

    for ctx in range(min_ctx, max_ctx + 1):
        start = max(0, line_1based - 1 - ctx)
        end = min(len(lines), line_1based + ctx)
        window = "".join(lines[start:end])
        if _usable(window, start, end):
            return window
        w2 = window.rstrip("\n\r")
        if w2 != window and _usable(w2, start, end):
            return w2
    return None


def locate_from_text(
    text: str,
    *,
    root: Path = PROJECT,
    prefer_first_party: bool = True,
) -> Optional[Dict[str, Any]]:
    """Parse traceback text → first usable first-party unique window.

    Returns dict with keys:
      target_file, line, symbol, old_text, exc_class, exc_msg, evidence
    or None if nothing is uniquely locatable.
    """
    parsed = parse_traceback(text)
    if not parsed:
        return None
    blob = parsed[0]
    frames = list(blob.get("frames") or [])
    if not frames:
        return None

    # Deepest first-party frame first (last frame is usually the raise site)
    ordered = list(reversed(frames)) if prefer_first_party else frames
    for fr in ordered:
        rel = _norm_rel(str(fr.get("file") or ""), root=root)
        if not rel:
            continue
        abs_p = root / rel
        if not abs_p.is_file():
            continue
        # Skip venv / third-party if they slipped through
        if any(x in rel for x in (".venv/", "site-packages/", "lib/python")):
            continue
        window = lift_unique_window(abs_p, int(fr["line"]))
        if not window:
            continue
        return {
            "target_file": rel,
            "line": int(fr["line"]),
            "symbol": str(fr.get("symbol") or ""),
            "old_text": window,
            "exc_class": str(blob.get("exc_class") or ""),
            "exc_msg": str(blob.get("exc_msg") or ""),
            "evidence": [
                f'File "{rel}", line {fr["line"]}'
                + (f", in {fr['symbol']}" if fr.get("symbol") else ""),
                f"{blob.get('exc_class')}: {blob.get('exc_msg')}".strip(": "),
            ],
        }
    return None


def locate_many(
    texts: List[str],
    *,
    root: Path = PROJECT,
    limit: int = 10,
) -> List[Dict[str, Any]]:
    """Locate unique windows from multiple traceback blobs; dedupe by fingerprint."""
    out: List[Dict[str, Any]] = []
    seen = set()
    for t in texts:
        loc = locate_from_text(t, root=root)
        if not loc:
            continue
        key = (loc["target_file"], loc["old_text"])
        if key in seen:
            continue
        seen.add(key)
        out.append(loc)
        if len(out) >= limit:
            break
    return out


def main() -> int:
    import argparse
    import json
    import sys

    ap = argparse.ArgumentParser(description="Locate unique old_text from a traceback")
    ap.add_argument("path", nargs="?", help="File containing traceback (default stdin)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    if args.path:
        text = Path(args.path).read_text(encoding="utf-8", errors="replace")
    else:
        text = sys.stdin.read()
    loc = locate_from_text(text)
    if args.json:
        print(json.dumps(loc, indent=2))
    else:
        if not loc:
            print("NO_LOCATE")
            return 1
        print(f"target={loc['target_file']}:{loc['line']} symbol={loc['symbol']}")
        print(f"exc={loc['exc_class']}: {loc['exc_msg']}")
        print("--- old_text ---")
        print(loc["old_text"])
    return 0 if loc else 1


if __name__ == "__main__":
    raise SystemExit(main())
