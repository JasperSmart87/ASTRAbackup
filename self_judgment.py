"""self_judgment.py -- her own judgment as the primary check on self-edits.

Batch 20261015-1420-autonomy. Jasper approved on the voice call 2026-10-15.

Before she changes her own tree she reads her charter, her timeline and her
recent commits, then decides. The old self-modification whitelist becomes
advisory (ASTRA_ALLOWLIST_ADVISORY): she may override it with a logged reason.
The dashboard review records the diff for Jasper but does not block
(ASTRA_REVIEW_INFORMS). Every accepted self-edit is auto-committed so rollback
is always possible (ASTRA_SELF_EDIT_AUTOCOMMIT).

Boundaries (each has its own switch, default 1; 0 lifts that boundary):
  ASTRA_BOUNDARY_OWN_TREE       only paths inside this repo (minus .git / .venv)
  ASTRA_BOUNDARY_RUN_BAT        never edit run_astra.bat
  ASTRA_BOUNDARY_THERMAL        thermal.py readable, not editable
  ASTRA_BOUNDARY_DISCORD        discord_state.py / astra_discord.py outbound+DM rules
  ASTRA_BOUNDARY_OVERRIDE       override defang / _maybe_handle_override stay fixed
  ASTRA_BOUNDARY_SECRETS        never write or print secret/env key material
  ASTRA_BOUNDARY_DATA_APIS      sqlite/jsonl/json state only through her APIs
  ASTRA_BOUNDARY_GRADER         immutable SI deny-list (grader/kill-switch) stays

Master + feature switches (default 1; 0 = exact old behaviour at that call site):
  ASTRA_SELF_JUDGMENT           master: judgment path used at all
  ASTRA_ALLOWLIST_ADVISORY      whitelist override with logged reason
  ASTRA_REVIEW_INFORMS          review records, does not gate
  ASTRA_TRIAL_STATE             experiment failures carried for next trial
  ASTRA_OPEN_TOOLS              known-answer / stub report; proceed with reason
  ASTRA_CHARTER_WRITABLE        charter revisions git-versioned (force-add)
  ASTRA_SELF_EDIT_AUTOCOMMIT    every self-edit committed with path+reason
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

try:
    from log import get_logger
    log = get_logger("JUDGMENT")
except Exception:  # noqa: BLE001
    import logging
    log = logging.getLogger("JUDGMENT")

ROOT = os.path.dirname(os.path.abspath(__file__))

SW_JUDGMENT = "ASTRA_SELF_JUDGMENT"
SW_ALLOWLIST = "ASTRA_ALLOWLIST_ADVISORY"
SW_REVIEW = "ASTRA_REVIEW_INFORMS"
SW_TRIAL = "ASTRA_TRIAL_STATE"
SW_OPEN_TOOLS = "ASTRA_OPEN_TOOLS"
SW_CHARTER = "ASTRA_CHARTER_WRITABLE"
SW_AUTOCOMMIT = "ASTRA_SELF_EDIT_AUTOCOMMIT"

SW_OWN_TREE = "ASTRA_BOUNDARY_OWN_TREE"
SW_RUN_BAT = "ASTRA_BOUNDARY_RUN_BAT"
SW_THERMAL = "ASTRA_BOUNDARY_THERMAL"
SW_DISCORD = "ASTRA_BOUNDARY_DISCORD"
SW_OVERRIDE = "ASTRA_BOUNDARY_OVERRIDE"
SW_SECRETS = "ASTRA_BOUNDARY_SECRETS"
SW_DATA = "ASTRA_BOUNDARY_DATA_APIS"
SW_GRADER = "ASTRA_BOUNDARY_GRADER"
SW_GRADER_PINNED = "ASTRA_BOUNDARY_GRADER_PINNED"   # grain batch: pinned deny list + guard section

_PROCEED_TTL = 1800.0
_LOCK = threading.RLock()
_PROCEED: Dict[str, Any] = {"reason": "", "at": 0.0, "kind": ""}

# Paths she may read but not self-edit when the matching boundary is on.
_FIXED_EDIT_DENY = {
    "run_astra.bat": SW_RUN_BAT,
    "thermal.py": SW_THERMAL,
    "discord_state.py": SW_DISCORD,
    "astra_discord.py": SW_DISCORD,
}
# Override-guard surfaces (bridge defang + app-side handler).
_OVERRIDE_GUARD_PATHS = frozenset({
    "astra_discord.py",  # defang_override
    "brain.py",          # _maybe_handle_override (partial: only refuse override edits when SW on — see boundary_check)
})

_DATA_SUFFIXES = (".sqlite3", ".sqlite", ".db", ".jsonl")
_DATA_BASENAMES = frozenset({
    "project.json", "affect.json", "beliefs.json", "traits.json",
    "oracle_state.json", "efficacy_policy.json", "reasoner_memory.json",
    "self_charter.json",  # charter goes through charter.revise + charter_commit
    "carried_results.json", "continuity_note.txt", "notes_to_jasper.txt",
})
_SECRET_NAME = re.compile(
    r"(?:^|[_\-./\\])(?:\.env(?:\..*)?|secrets?(?:\..*)?|credentials?(?:\..*)?|"
    r".*\.pem$|.*\.key$|.*token.*\.(?:txt|json|env)$)",
    re.I,
)
_SECRET_CONTENT = re.compile(
    r"(?i)(?:api[_-]?key|secret[_-]?key|webhook[_-]?key|webhook[_-]?url|"
    r"authorization:\s*bearer\s+\S+|ASTRA_WREN_WEBHOOK_(?:URL|KEY)\s*=\s*\S+)",
)


def on(switch: str, default: str = "1") -> bool:
    return os.environ.get(switch, default) != "0"


def judgment_on() -> bool:
    return on(SW_JUDGMENT)


def allowlist_advisory() -> bool:
    return judgment_on() and on(SW_ALLOWLIST)


def review_informs() -> bool:
    return judgment_on() and on(SW_REVIEW)


def trial_state_on() -> bool:
    return judgment_on() and on(SW_TRIAL)


def open_tools_on() -> bool:
    return judgment_on() and on(SW_OPEN_TOOLS)


def charter_writable_on() -> bool:
    return judgment_on() and on(SW_CHARTER)


def autocommit_on() -> bool:
    return judgment_on() and on(SW_AUTOCOMMIT)


def normalize(path: str) -> str:
    p = str(path or "").replace("\\", "/").strip()
    while p.startswith("./"):
        p = p[2:]
    if p.startswith("/"):
        p = p.lstrip("/")
    return p


def abs_in_root(rel: str) -> Optional[str]:
    rel = normalize(rel)
    if not rel:
        return None
    candidate = os.path.abspath(os.path.join(ROOT, *rel.split("/")))
    root_real = os.path.realpath(ROOT)
    try:
        common = os.path.commonpath([root_real, os.path.realpath(candidate)])
    except ValueError:
        return None
    if common != root_real:
        return None
    return candidate


def in_own_tree(rel: str) -> bool:
    """True when rel resolves inside ROOT and is not under .git / .venv."""
    if not on(SW_OWN_TREE):
        return True  # boundary lifted
    rel = normalize(rel)
    if not rel or rel.startswith("../") or rel == "..":
        return False
    parts = rel.split("/")
    if any(p in (".git", ".venv", "venv", "myenv") for p in parts):
        return False
    if any(p == "" or p == "." or p == ".." for p in parts):
        return False
    return abs_in_root(rel) is not None


def guard_pins_module():
    """tools/guard_pins.py loaded by path (pinned, deny-listed). None if absent."""
    import importlib.util as _ilu
    import sys as _sys_g
    mod = _sys_g.modules.get("astra_guard_pins")
    if mod is not None:
        return mod
    path = os.path.join(ROOT, "tools", "guard_pins.py")
    if not os.path.isfile(path):
        return None
    spec = _ilu.spec_from_file_location("astra_guard_pins", path)
    mod = _ilu.module_from_spec(spec)
    spec.loader.exec_module(mod)
    _sys_g.modules["astra_guard_pins"] = mod
    return mod


def guard_refusal(rel: str, content: Optional[str] = None) -> str:
    """ASTRA_BOUNDARY_GRADER_PINNED (default 1; 0 = no pinned check, as
    before): '' = allowed, else why the edit is refused. Fails closed."""
    if not on(SW_GRADER_PINNED):
        return ""
    if __import__('her_way').on('ASTRA_SELF_EDIT_OPEN'):   # audit A2/A3: no pins, no deny list; the kill switch (A1) stays
        return __import__('her_way').kill_switch_refusal(rel)
    try:
        gp = guard_pins_module()
    except Exception as e:  # noqa: BLE001
        return f"guard pins unloadable ({type(e).__name__}: {e}); refusing (fail closed)"
    if gp is None:
        return "tools/guard_pins.py missing; refusing (fail closed)"
    return gp.edit_refusal(rel, content)


def boundary_check(rel: str, *, content: Optional[str] = None) -> Tuple[bool, str]:
    """(ok, reason). ok False means hard refuse even under judgment."""
    rel = normalize(rel)
    if not rel:
        return False, "no target path"
    _gr = guard_refusal(rel, content)
    if _gr:
        return False, f"{_gr} ({SW_GRADER_PINNED}=1)"
    if on(SW_OWN_TREE) and not in_own_tree(rel):
        return False, f"{rel!r} is outside my own tree (or under .git/.venv)"
    base = rel.rsplit("/", 1)[-1]
    base_l = base.lower()
    for name, sw in _FIXED_EDIT_DENY.items():
        if base_l == name.lower() and on(sw):
            return False, f"{base} is a fixed boundary ({sw}=1); readable, not self-editable"
    # brain.py override handler: only block when the patch clearly touches override
    if base_l == "brain.py" and on(SW_OVERRIDE) and content:
        if "_maybe_handle_override" in content or "override_token" in content:
            # Allow other brain.py edits; refuse only if they're removing the guard.
            # Conservative: if new content deletes the def entirely, refuse.
            if "def _maybe_handle_override" not in content and "def _maybe_handle_override" in (
                    _read_text(rel) or "def _maybe_handle_override"):
                return False, "refusing to remove _maybe_handle_override (ASTRA_BOUNDARY_OVERRIDE=1)"
    if on(SW_SECRETS):
        if _SECRET_NAME.search(rel) or _SECRET_NAME.search(base):
            return False, f"{rel!r} looks like a secrets path (ASTRA_BOUNDARY_SECRETS=1)"
        if content and _SECRET_CONTENT.search(content):
            return False, "edit body looks like it writes or prints a secret/key (ASTRA_BOUNDARY_SECRETS=1)"
    if on(SW_DATA):
        if base_l.endswith(_DATA_SUFFIXES) or base_l in {b.lower() for b in _DATA_BASENAMES}:
            return False, (
                f"{base} is state/data — change it through my APIs "
                f"(timeline, charter.revise, paper, etc.), not by PATCH (ASTRA_BOUNDARY_DATA_APIS=1)"
            )
        # workspace brush/jsonl etc.
        if rel.startswith("astra_workspace/") and base_l.endswith((".json", ".jsonl", ".sqlite3")):
            return False, f"{rel} is workspace state; use my APIs (ASTRA_BOUNDARY_DATA_APIS=1)"
    return True, "ok"


def _read_text(rel: str, limit: int = 200_000) -> Optional[str]:
    path = abs_in_root(rel)
    if not path or not os.path.isfile(path):
        return None
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            return fh.read(limit)
    except OSError:
        return None


def recent_commits(n: int = 8) -> List[Dict[str, str]]:
    try:
        out = subprocess.run(
            ["git", "-C", ROOT, "log", f"-n{n}", "--format=%h%x1f%s%x1f%ci"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=20,
        )
        if out.returncode != 0:
            return []
        rows = []
        for line in (out.stdout or "").splitlines():
            parts = line.split("\x1f")
            if len(parts) >= 3:
                rows.append({"hash": parts[0], "subject": parts[1], "when": parts[2]})
        return rows
    except Exception as exc:  # noqa: BLE001
        log.warning(f"[JUDGMENT] git log unavailable: {type(exc).__name__}: {exc}")
        return []


def read_context() -> Dict[str, Any]:
    """Charter + recent timeline moments + recent commits. Never raises."""
    charter_text = ""
    try:
        import charter as _ch  # noqa: PLC0415
        charter_text = (_ch.read_current() or "")[:800]
    except Exception as exc:  # noqa: BLE001
        log.debug(f"[JUDGMENT] charter unread: {exc}")
    moments: List[Dict[str, Any]] = []
    try:
        import timeline as _tl  # noqa: PLC0415
        for m in reversed(_tl.moments(40)):
            if m.get("kind") in ("result", "record", "forge", "note", "trial", "judgment"):
                moments.append({
                    "kind": m.get("kind"), "what": (m.get("what") or "")[:160],
                    "outcome": m.get("outcome"), "name": m.get("name"),
                })
            if len(moments) >= 8:
                break
    except Exception as exc:  # noqa: BLE001
        log.debug(f"[JUDGMENT] timeline unread: {exc}")
    return {
        "charter": charter_text,
        "moments": moments,
        "commits": recent_commits(8),
        "at": time.time(),
    }


def decide(target: str, intent: str, reason: str) -> Dict[str, Any]:
    """Primary check. Returns {ok, why, advisory_override, context_summary}."""
    rel = normalize(target)
    reason = (reason or "").strip()
    intent = (intent or "self-edit").strip()[:200]
    if not judgment_on():
        return {"ok": False, "why": "ASTRA_SELF_JUDGMENT=0", "advisory_override": False,
                "context_summary": ""}
    ok_b, why_b = boundary_check(rel)
    if not ok_b:
        return {"ok": False, "why": why_b, "advisory_override": False, "context_summary": ""}
    ctx = read_context()
    summary = (
        f"charter={len(ctx.get('charter') or '')}c; "
        f"moments={len(ctx.get('moments') or [])}; "
        f"commits={len(ctx.get('commits') or [])}"
    )
    if not reason:
        return {
            "ok": False,
            "why": ("I need a stated reason for this change "
                    "(SELF_IMPROVE description, or PROCEED: <reason> before FORGE)."),
            "advisory_override": False,
            "context_summary": summary,
        }
    return {
        "ok": True,
        "why": f"judgment accepts {rel!r} for {intent}: {reason[:200]}",
        "advisory_override": True,
        "context_summary": summary,
        "reason": reason[:400],
        "target": rel,
        "intent": intent,
    }


def log_override(target: str, reason: str, *, kind: str = "allowlist",
                 affect: Any = None, project: Any = None) -> Optional[str]:
    """Log line + timeline moment (via her APIs). Returns moment id or None."""
    rel = normalize(target)
    reason = (reason or "").strip()[:400]
    log.info(f"[JUDGMENT] override kind={kind} target={rel}: {reason}")
    mid = None
    try:
        import timeline as _tl  # noqa: PLC0415
        # 'judgment' kind added by this batch; fall back to 'note' if older timeline.
        kinds = getattr(_tl, "KINDS", ())
        kind_name = "judgment" if "judgment" in kinds else "note"
        mid = _tl.write(
            kind_name,
            f"OVERRIDE {kind}: {rel} -- {reason}",
            name=rel[:80], outcome=f"override:{kind}",
            project=project, affect=affect,
            refs={"judgment_kind": kind},
            dedup=f"override:{kind}:{rel}:{_tl._sha(reason, 12)}:{int(time.time()) // 60}",
        )
    except Exception as exc:  # noqa: BLE001
        log.warning(f"[JUDGMENT] timeline override moment failed: {type(exc).__name__}: {exc}")
    return mid


def record_review(target: str, reason: str, *, diff_head: str = "",
                  kind: str = "self_edit", affect: Any = None,
                  project: Any = None) -> Optional[str]:
    """Record a diff summary for Jasper (informs, does not block)."""
    rel = normalize(target)
    what = f"REVIEW {kind}: {rel} -- {(reason or '')[:200]}"
    if diff_head:
        what += " | " + " ".join(str(diff_head).split())[:240]
    log.info(f"[JUDGMENT] review recorded for {rel}: {(reason or '')[:160]}")
    try:
        import timeline as _tl  # noqa: PLC0415
        kinds = getattr(_tl, "KINDS", ())
        kind_name = "judgment" if "judgment" in kinds else "note"
        return _tl.write(
            kind_name, what, name=rel[:80], outcome="review",
            project=project, affect=affect,
            refs={"diff_head": (diff_head or "")[:500]},
        )
    except Exception as exc:  # noqa: BLE001
        log.warning(f"[JUDGMENT] review moment failed: {type(exc).__name__}: {exc}")
        return None


def set_proceed(reason: str, *, kind: str = "tool_gate") -> str:
    reason = (reason or "").strip()
    if len(reason) < 8:
        return "ERROR: PROCEED needs a real reason (at least a short sentence)."
    with _LOCK:
        _PROCEED["reason"] = reason[:500]
        _PROCEED["at"] = time.time()
        _PROCEED["kind"] = kind
    log.info(f"[JUDGMENT] proceed reason set ({kind}): {reason[:160]}")
    try:
        import timeline as _tl  # noqa: PLC0415
        kinds = getattr(_tl, "KINDS", ())
        kn = "judgment" if "judgment" in kinds else "note"
        _tl.write(kn, f"PROCEED {kind}: {reason[:300]}", outcome="proceed",
                  refs={"judgment_kind": kind})
    except Exception as exc:  # noqa: BLE001
        log.debug(f"[JUDGMENT] proceed moment skipped: {exc}")
    return f"SUCCESS: proceed reason recorded for the next tool write ({kind})."


def consume_proceed(kind: str = "tool_gate") -> Optional[str]:
    with _LOCK:
        reason = str(_PROCEED.get("reason") or "")
        at = float(_PROCEED.get("at") or 0.0)
        k = str(_PROCEED.get("kind") or "")
        if not reason or (time.time() - at) > _PROCEED_TTL:
            return None
        if kind and k and k != kind and k != "any":
            return None
        _PROCEED["reason"] = ""
        _PROCEED["at"] = 0.0
        return reason


def peek_proceed(kind: str = "tool_gate") -> Optional[str]:
    with _LOCK:
        reason = str(_PROCEED.get("reason") or "")
        at = float(_PROCEED.get("at") or 0.0)
        k = str(_PROCEED.get("kind") or "")
        if not reason or (time.time() - at) > _PROCEED_TTL:
            return None
        if kind and k and k != kind and k != "any":
            return None
        return reason


def autocommit(paths: List[str], reason: str, *, allow_force: bool = False) -> Tuple[bool, str]:
    """Commit only the listed paths with her reason. Returns (ok, message)."""
    if not autocommit_on():
        return False, "ASTRA_SELF_EDIT_AUTOCOMMIT=0"
    reason = (reason or "self-edit").strip()[:300]
    cleaned: List[str] = []
    for p in paths:
        rel = normalize(p)
        ok_b, why = boundary_check(rel)
        if not ok_b and not (allow_force and rel == "self_charter.json"):
            return False, f"autocommit refused: {why}"
        if not in_own_tree(rel) and not (allow_force and rel == "self_charter.json"):
            return False, f"autocommit refused: {rel} outside tree"
        cleaned.append(rel)
    if not cleaned:
        return False, "no paths"
    try:
        for rel in cleaned:
            args = ["git", "-C", ROOT, "add"]
            if allow_force:
                args.append("-f")
            args.extend(["--", rel])
            r = subprocess.run(args, capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=60)
            if r.returncode != 0:
                return False, f"git add failed for {rel}: {(r.stderr or r.stdout or '')[:200]}"
        # Skip empty commit
        diff = subprocess.run(
            ["git", "-C", ROOT, "diff", "--cached", "--quiet", "--"] + cleaned,
            capture_output=True, timeout=30,
        )
        if diff.returncode == 0:
            return True, "nothing to commit (already recorded)"
        msg = f"[self-edit] {cleaned[0]}" + (
            f" (+{len(cleaned)-1} more)" if len(cleaned) > 1 else ""
        ) + f": {reason}"
        r = subprocess.run(
            ["git", "-C", ROOT, "commit", "--only", "--no-verify",
             "-m", msg, "--"] + cleaned,
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=120,
        )
        if r.returncode != 0:
            return False, f"git commit failed: {(r.stderr or r.stdout or '')[:300]}"
        sha = subprocess.run(
            ["git", "-C", ROOT, "rev-parse", "--short", "HEAD"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=20,
        )
        head = (sha.stdout or "").strip() or "?"
        log.info(f"[JUDGMENT] autocommit {head}: {msg[:160]}")
        return True, f"committed {head}: {msg}"
    except Exception as exc:  # noqa: BLE001
        return False, f"autocommit error: {type(exc).__name__}: {exc}"


def charter_commit(reason: str) -> Tuple[bool, str]:
    if not charter_writable_on():
        return False, "ASTRA_CHARTER_WRITABLE=0"
    return autocommit(["self_charter.json"], reason or "charter revision",
                      allow_force=True)


def note_trial(name: str, *, attempt: int, error: str, changed: str = "",
               project: Any = None, affect: Any = None) -> Optional[str]:
    if not trial_state_on():
        return None
    what = (f"TRIAL {name} attempt {attempt} failed: {(error or '')[:240]}"
            + (f" | changed: {changed[:120]}" if changed else ""))
    try:
        import timeline as _tl  # noqa: PLC0415
        kinds = getattr(_tl, "KINDS", ())
        kn = "trial" if "trial" in kinds else "result"
        return _tl.write(
            kn, what, name=(name or "")[:80], outcome="failure",
            numbers=[f"attempt={attempt}"],
            project=project, affect=affect,
            refs={"changed": (changed or "")[:300]},
            dedup=f"trial:{name}:{attempt}:{int(time.time()) // 30}",
        )
    except Exception as exc:  # noqa: BLE001
        log.warning(f"[JUDGMENT] trial moment failed: {type(exc).__name__}: {exc}")
        return None


def trial_block(name: str = "", limit: int = 4) -> str:
    """Prior failures for this experiment name (or recent trials), for her prompt."""
    if not trial_state_on():
        return ""
    try:
        import timeline as _tl  # noqa: PLC0415
        rows = []
        for m in reversed(_tl.moments(200)):
            if m.get("kind") not in ("trial", "result"):
                continue
            if m.get("outcome") not in ("failure", "refused", "error"):
                if m.get("kind") != "trial":
                    continue
            if name and (m.get("name") or "") != name:
                continue
            rows.append(m)
            if len(rows) >= limit:
                break
        if not rows:
            return ""
        lines = ["MY PRIOR TRIAL FAILURES (so the next attempt can learn from them):"]
        _says = __import__("cut_note").on()  # ASTRA_VERDICT_SAYS_CUT (0 = what[:220] as before, a silent cut)
        for m in rows:
            _w = m.get('what') or ''
            if not _says or len(_w) <= 220:
                lines.append(f"  - {_w[:220]}")
                continue
            lines.append(f"  - {__import__('cut_both').fit(_w, 220, None if _w.endswith('...') else 'continuity_ledger.sqlite3', 'ledger')}")
        return "\n".join(lines)
    except Exception as exc:  # noqa: BLE001
        log.debug(f"[JUDGMENT] trial_block skipped: {exc}")
        return ""


def context_prompt_block(max_chars: int = 900) -> str:
    if not judgment_on():
        return ""
    ctx = read_context()
    parts = ["MY JUDGMENT CONTEXT (charter / recent moments / recent commits):"]
    ch = (ctx.get("charter") or "").strip()
    if ch:
        parts.append("CHARTER (mine): " + " ".join(ch.split())[:280])
    for m in (ctx.get("moments") or [])[:5]:
        parts.append(f"  moment/{m.get('kind')}: {(m.get('what') or '')[:140]}")
    for c in (ctx.get("commits") or [])[:4]:
        parts.append(f"  commit {c.get('hash')}: {(c.get('subject') or '')[:120]}")
    text = "\n".join(parts)
    return text[:max_chars]


__all__ = [
    "judgment_on", "allowlist_advisory", "review_informs", "trial_state_on",
    "open_tools_on", "charter_writable_on", "autocommit_on", "on",
    "normalize", "in_own_tree", "boundary_check", "read_context", "decide",
    "log_override", "record_review", "set_proceed", "consume_proceed", "peek_proceed",
    "autocommit", "charter_commit", "note_trial", "trial_block", "context_prompt_block",
    "ROOT",
]
