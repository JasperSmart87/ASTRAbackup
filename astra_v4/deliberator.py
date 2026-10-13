"""
deliberator.py — deterministic pre-execution checks that TEACH instead of loop.

The 20:52 failure mode: PATCH search-text mismatched the file, the error said
only "could not find your search text", and she re-emitted the same guess until
the loop detector fired a cognitive reset. The verifier could not help because
she had never seen the real file content (READ was blocked - fixed in arbiter).

precheck_patch() closes the loop from the other side: when a PATCH's old-text
is not on disk, the rejection EMBEDS the closest real lines from the file, so
the next attempt has ground truth to copy instead of a fourth guess.
"""
from __future__ import annotations

import difflib
import os
import re
from typing import Optional

_PATCH_RE = re.compile(r"^\s*PATCH\s*:\s*(.+)$", re.IGNORECASE | re.DOTALL)
_EXCLUDED_DIRS = frozenset({
    ".git", ".venv", "venv", "myenv", "site-packages", "node_modules",
    "__pycache__", "_vendor", "astra_memories", "memory_backups", "logs",
    "watch_timelines", "models", "adapters", "backup", "astra_release",
    "nova_forge", "notes_archive",
})
_PRIVATE_NAMES = frozenset({
    "traits.json", "beliefs.json", "oracle_state.json", "efficacy_policy.json",
    "reasoner_memory.json", "affect.json", "project.json", "notes_to_jasper.txt",
})
_TEXT_EXTENSIONS = frozenset({
    ".py", ".txt", ".md", ".rst", ".json", ".csv", ".tsv", ".cfg", ".ini",
    ".toml", ".yml", ".yaml", ".html", ".js", ".mjs", ".css",
})


def _permitted_parts(workspace: str, candidate: str):
    """Return lexical/resolved relative parts only when both stay in the root."""
    try:
        lexical_root = os.path.abspath(workspace)
        root = os.path.realpath(lexical_root)
        lexical = os.path.abspath(candidate)
        resolved = os.path.realpath(lexical)
        result = []
        for base, path in ((lexical_root, lexical), (root, resolved)):
            if os.path.normcase(os.path.commonpath((base, path))) != os.path.normcase(base):
                return None
            result.append(os.path.relpath(path, base).replace("\\", "/").split("/"))
        return result
    except (OSError, TypeError, ValueError):
        return None


def _allowed_path(workspace: str, candidate: str) -> bool:
    """Use the caller-selected workspace/SI root; never escape it by a link."""
    parts_list = _permitted_parts(workspace, candidate)
    if parts_list is None:
        return False
    try:
        for parts in parts_list:
            if any(part.casefold() in _EXCLUDED_DIRS for part in parts[:-1]):
                return False
            name = parts[-1].casefold()
            if (name in _PRIVATE_NAMES or name.startswith(".env")
                    or ":" in name or os.path.splitext(name)[1] not in _TEXT_EXTENSIONS):
                return False
        return True
    except (OSError, TypeError, ValueError):
        return False


def _candidate(workspace: str, requested: str) -> Optional[str]:
    requested = str(requested or "").strip().replace("\\", "/")
    if not workspace or not requested or "\x00" in requested:
        return None
    if ".." in requested.split("/"):
        return None
    path = os.path.join(os.path.abspath(workspace), requested)
    return path if _allowed_path(workspace, path) else None


def _find_file(workspace: str, requested: str) -> Optional[str]:
    requested = requested.strip().replace("\\", "/")
    cand = _candidate(workspace, requested)
    if cand is None:
        return None
    if os.path.isfile(cand):
        return os.path.realpath(cand)
    base = os.path.basename(requested)
    for root, dirs, files in os.walk(os.path.abspath(workspace)):
        kept = []
        for directory in dirs:
            parts_list = _permitted_parts(workspace, os.path.join(root, directory))
            if (not directory.startswith((".", "__")) and parts_list is not None
                    and not any(part.casefold() in _EXCLUDED_DIRS
                                for parts in parts_list for part in parts)):
                kept.append(directory)
        dirs[:] = kept
        if base in files:
            found = os.path.join(root, base)
            if _allowed_path(workspace, found) and os.path.isfile(found):
                return os.path.realpath(found)
    return None


def precheck_patch(workspace: str, command: str) -> Optional[str]:
    """Return None when the PATCH looks executable; otherwise a teaching
    rejection string that includes the nearest REAL lines from the file."""
    m = _PATCH_RE.match(str(command or ""))
    if not m:
        return None
    payload = m.group(1)
    parts = payload.split("|")
    if len(parts) != 3:
        return (f"ERROR: PATCH uses exactly two pipes: `PATCH: file | old_text "
                f"| new_text` (got {len(parts) - 1}). Keep both pipes on the "
                f"command; multi-line old/new text is allowed (DOTALL parse). "
                f"Do not replace pipes with newlines as separators.")
    target, old_text = parts[0].strip(), parts[1].strip()
    new_text = parts[2].strip()
    if _candidate(workspace, target) is None:
        return "ERROR: PATCH target is outside the permitted workspace code/data surface."
    # Full-file rewrite affordance (2026-07-14): `PATCH: file | ALL | <whole new file>`
    # replaces the entire file, so a small model never has to reproduce old bytes
    # verbatim -- the #1 repair-loop failure class. Let it straight through; the
    # artificer does the rewrite (with a substantive-shrink guard) and validates it.
    if old_text.strip().lower() in {
            "all", "*", "full", "entire file", "whole file", "the entire file",
            "<all>", "<entire file>", "everything"}:
        path_all = _find_file(workspace, target)
        if path_all is None:
            return (f"ERROR: PATCH target '{target}' does not exist in the workspace. "
                    f"For a new file use WRITE: {target} | <full body>, or PATCH with "
                    f"ALL and the harness will promote to WRITE.")
        return None
    if not old_text or old_text.startswith("<"):
        return ("ERROR: PATCH old_text is a placeholder. Copy the exact failing "
                "line from the file excerpt in your obligation block.")
    path = _find_file(workspace, target)
    if path is None:
        return (f"ERROR: PATCH target '{target}' does not exist in the workspace. "
                f"Check the filename against the obligation block.")
    try:
        src = open(path, "r", encoding="utf-8", errors="replace").read()
    except OSError as e:
        return f"ERROR: PATCH target unreadable: {e}"

    # Whitespace-tolerant containment, mirroring the artificer's matcher.
    norm = " ".join(old_text.split())
    norm_new = " ".join(new_text.split())
    norm_src = " ".join(src.split())
    if norm and norm in norm_src:
        # Prefix-match hazard. Live 2026-06-11 13:17: old_text matched as a
        # PREFIX of a line that already carried the fix (`...['lambda'],`), so
        # the artificer's first-occurrence replace doubled the comma and
        # manufactured a brand-new SyntaxError; the reverse-patch attempt at
        # 13:20 then duplicated the line. When the corrected form ALREADY
        # exists and old_text merely extends into it, refuse and teach.
        if (norm_new and norm_new != norm and norm_new in norm_src
                and (norm_new.startswith(norm) or norm_new.endswith(norm))):
            return (
                f"ERROR: PATCH refused - the corrected text already exists in "
                f"{os.path.basename(path)}, and your old_text matches only as "
                f"part of that already-correct line. Applying this would corrupt "
                f"it (e.g. a doubled comma). If a BROKEN duplicate of the line "
                f"exists elsewhere, quote MORE surrounding context (the lines "
                f"above/below it) so the match is unambiguous, or READ: {target} "
                f"first.")
        return None   # will match - let the artificer do the real work

    # Teach: closest real lines to what she guessed.
    lines = src.splitlines()
    probe = old_text.splitlines()[0] if old_text else ""
    close = difflib.get_close_matches(probe.strip(), [l.strip() for l in lines],
                                      n=3, cutoff=0.3)
    shown = "\n".join(f"    {c}" for c in close) if close else "    (no similar line found)"
    # Run 35 (live 2026-07-10 20:09-21:57): near-miss lines alone did not
    # stop 90 minutes of PATCH-by-guess. Her experiment files are tiny --
    # when the whole file fits, SHOW it; guessing becomes impossible.
    excerpt = ""
    rewrite_hint = ""
    if len(lines) <= 40:
        rewrite_hint = (
            f"\n  EASIEST FIX: this file is small -- do NOT hunt for the old bytes. Use ALL "
            f"as old_text and put the WHOLE corrected file as new_text: real code with real "
            f"newlines, NEVER a description or a <placeholder>. Example (copy the SHAPE, "
            f"write your real code):\n"
            f"    PATCH: {target} | ALL | import numpy as np\n"
            f"    data = np.random.rand(50, 2)\n"
            f"    print('mean', float(data.mean()))\n")
        excerpt = ("\nThe ENTIRE actual content of the file is:\n---\n"
                   + src.rstrip() + "\n---\n"
                   "Copy your old_text from these REAL bytes, not from memory.")
    return (
        f"ERROR: PATCH old_text is NOT in {os.path.basename(path)} - the file on "
        f"disk differs from what you remember. The closest REAL lines are:\n{shown}\n"
        f"Copy one of these exactly as old_text, or READ: {target} first."
        + rewrite_hint + excerpt
    )
