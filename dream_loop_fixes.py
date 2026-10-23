"""dream_loop_fixes -- helpers for four dream-loop repairs (2026-10-12).

Live 22:10-22:23: she READ a file that had been archived, the result came back
as a bare failure, the post-error gate refused every bare READ (no
OBSERVATION/BLOCKER prose), BREAK_LOOP was advisory only, and the empty prose
looked like "no monologue" although the command was her own tool call.

Each repair has its own switch, default "1"; "0" leaves behaviour exactly as
before. Every repair logs a tag when it acts. Nothing here is silenced: errors
are raised to the caller, which logs them.
"""
from __future__ import annotations

import difflib
import os
import re
from typing import List, Optional

READ_ONLY_VERBS = ("READ", "LIST", "LS", "GREP", "DOCS", "VIEW", "LINT")


def _on(name: str) -> bool:
    return os.environ.get(name, "1") == "1"


def norm(cmd) -> str:
    return " ".join(str(cmd or "").split())


def verb_of(cmd) -> str:
    m = re.match(r"\s*\**\s*([A-Za-z_]+)\s*:", str(cmd or ""))
    return m.group(1).upper() if m else ""


def is_read_only(cmd) -> bool:
    return verb_of(cmd) in READ_ONLY_VERBS


# ------------------------------------------------------------ 1) post-error gate
def posterr_bypass(owner, command) -> Optional[str]:
    """Return a reason string when the post-error gate should let `command`
    through, else None. Called only when the gate would otherwise refuse."""
    if _on("ASTRA_POSTERR_READONLY_OK") and is_read_only(command):
        return (f"[POSTERR] read-only command passes the post-error gate "
                f"(gathering evidence is allowed): {norm(command)[:120]}")
    if _on("ASTRA_POSTERR_REPEAT_RUN"):
        last = getattr(owner, "_posterr_last_refused", "") or ""
        count = int(getattr(owner, "_posterr_refused_count", 0) or 0)
        if last and norm(command) == last and count >= 2:
            owner._posterr_refused_count = 0
            return (f"[POSTERR] letting repeated command run (refused "
                    f"{count}x in a row): {norm(command)[:120]}")
    return None


def verdict_is_error(verdict, action_text) -> bool:
    """ASTRA_POST_ERROR_VERDICT (Jasper, 23 Oct 2026 19:36 BST): was her last step an error, read from its computed
    verdict "LABEL (grade; step): summary" -- the text the GROUND-TRUTH VERDICT line shows.
    Only the failed grade (not-success) counts. success and neutral do not; neutral is held as success=False inside
    Outcome, but its receipt carries the word neutral, which is what is read here. A not-success status check that
    reappraise.ungraded_status leaves ungraded (CONTINUITY_RECHECKED) is read as neutral too.
    No verdict, or a verdict without a grade: not an error (Jasper's decision: no word scan in its place)."""
    m = re.match(r"\s*[A-Z_]+\s*\((success|not-success|neutral);", str(verdict or ""))
    if not m or m.group(1) != "not-success":
        return False
    import reappraise  # noqa: PLC0415
    return not reappraise.ungraded_status(action_text)


def note_refused(owner, command) -> None:
    n = norm(command)
    if n and n == (getattr(owner, "_posterr_last_refused", "") or ""):
        owner._posterr_refused_count = int(
            getattr(owner, "_posterr_refused_count", 0) or 0) + 1
    else:
        owner._posterr_last_refused = n
        owner._posterr_refused_count = 1


# ------------------------------------------------------------ 2) READ missing
def _candidates(workspace: str, rel: str) -> List[str]:
    rel = rel.strip().strip("'\"").replace("\\", "/")
    if rel.startswith("astra_workspace/"):
        rel = rel[len("astra_workspace/"):]
    out = [os.path.join(workspace, rel)]
    if os.path.isabs(rel):
        out.append(rel)
    out.append(os.path.join(os.path.dirname(workspace), rel))
    return out


def read_target_missing(workspace: str, rel: str) -> bool:
    return not any(os.path.exists(p) for p in _candidates(workspace, rel))


def closest_matches(workspace: str, rel: str, limit: int = 3) -> List[str]:
    rel = rel.strip().strip("'\"").replace("\\", "/")
    base = os.path.basename(rel)
    stem = os.path.splitext(base)[0]
    found: List[str] = []
    # same folder: exp_ prefix, or prefix stripped
    d = os.path.dirname(rel)
    for alt in ("exp_" + base, base[4:] if base.startswith("exp_") else None):
        if alt:
            p = os.path.join(workspace, d, alt)
            if os.path.exists(p):
                found.append(os.path.relpath(p, workspace).replace("\\", "/"))
    # archived copies (any extension) under paper_archive
    arch = os.path.join(workspace, "paper_archive")
    if os.path.isdir(arch) and stem:
        for root, _dirs, files in os.walk(arch):
            for f in files:
                if os.path.splitext(f)[0] in (stem, "exp_" + stem):
                    found.append(os.path.relpath(os.path.join(root, f),
                                                 workspace).replace("\\", "/"))
    # fuzzy in the same folder
    folder = os.path.join(workspace, d)
    if len(found) < limit and os.path.isdir(folder):
        names = os.listdir(folder)
        for n in difflib.get_close_matches(base, names, n=limit, cutoff=0.75):
            r = os.path.relpath(os.path.join(folder, n), workspace).replace("\\", "/")
            if r not in found:
                found.append(r)
    return found[:limit]


def missing_read_result(workspace: str, rel: str) -> str:
    near = closest_matches(workspace, rel)
    if near:
        tail = "Closest existing: " + "; ".join(near) + "."
        if any("paper_archive/" in n for n in near):
            tail += " (Its paper was archived; the archive copy is read-only history.)"
    else:
        tail = "Nothing with a similar name exists. LIST the folder to see what is there."
    return (f"ERROR: file not found: {rel}. This is not a failed experiment -- "
            f"the file does not exist. {tail}")


# ------------------------------------------------------------ 3) BREAK_LOOP
def latest_directive(history, window: int = 8) -> str:
    for h in reversed(list(history or [])[-window:]):
        m = re.search(r"\[META DIRECTIVE\]:\s*([A-Z_]+)", str(h))
        if m:
            return m.group(1)
    return ""


def breakloop_should_retry(owner, history, command) -> bool:
    if not _on("ASTRA_BREAKLOOP_ENFORCE"):
        return False
    if latest_directive(history) != "BREAK_LOOP":
        return False
    n = norm(command)
    prev = {norm(getattr(owner, "_posterr_last_refused", "")),
            norm(getattr(owner, "_last_failed_command", ""))} - {""}
    return bool(n) and n in prev


def existing_experiments(workspace: str, limit: int = 12) -> List[str]:
    d = os.path.join(workspace, "paper", "experiments")
    try:
        files = [f for f in os.listdir(d) if f.endswith(".py")]
    except OSError:
        return []
    files.sort(key=lambda f: os.path.getmtime(os.path.join(d, f)), reverse=True)
    return ["paper/experiments/" + f for f in files[:limit]]


def breakloop_note(workspace: str, command) -> str:
    v = verb_of(command)
    target = norm(command).split(":", 1)[1].strip() if ":" in norm(command) else ""
    why = "failed or was refused last cycle"
    if v == "READ" and target and read_target_missing(workspace, target):
        why = "is a READ of a file that does not exist"
    exps = existing_experiments(workspace)
    lst = ("\n".join("  - " + e for e in exps) if exps else "  (none found)")
    return ("\n>>> BREAK_LOOP (my own choice this cycle): my proposed command "
            f"`{norm(command)[:160]}` {why}. I will not send it again. "
            "Choose a different command. Experiments that do exist:\n"
            f"{lst}\n")
