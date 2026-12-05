"""Self-edit gate (fix175, 30 Nov 2026; Jasper t1724u "yes please").

ASTRA_SELF_EDIT_GATE (default ON; 0/off/false/no = the old behaviour): no write to my own
source lands until Jasper approves that exact change. Every source writer calls this module
first (tools/self_checkpoint.apply_source_patch, tools/multi_shadow, dream_exec PROMOTE_VERB and
the ACTIVE_VERBS_SECTION virtual target). A held change goes into Jasper's queue with its diff,
reason and target; I am told plainly that it waits for him; the outcome (waiting, approved and
applied, turned down, stale) is a real row in my edit ledger and self-model, never dropped.

Growing what I may edit (APPROVE_WHITELIST, curriculum auto-add, trust-level growth) becomes a
proposal in the same queue. ASTRA_SELF_EDIT_OPEN / ASTRA_ALLOWLIST_ADVISORY still decide what I may
PROPOSE; with the gate on they no longer let anything be written without his approval.

Jasper decides from the dashboard (Improvement panel -> "Self-edits waiting for Jasper", served by
/api/self_edit_gate, loopback + panel header only) or at a terminal:
    python self_edit_gate.py --list | --show KEY | --approve KEY | --deny KEY [--why TEXT]
Decisions and Jasper-approved whitelist entries are signed (HMAC) with a key kept OUTSIDE my tree
(%LOCALAPPDATA%\\AstraSelfEditGate). No verb of mine reads or writes that folder.
Known limit (OS step, deferred to the tower): code run through execute_python / terminal_tool runs
with the same Windows rights as this process, so only a separate Windows account that cannot write
the source folder makes this physical.
"""
from __future__ import annotations

import ast
import datetime
import difflib
import hashlib
import hmac
import json
import os
import re
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SWITCH = "ASTRA_SELF_EDIT_GATE"
ROOT = os.path.dirname(os.path.abspath(__file__))
MAX_PENDING = int(os.environ.get("ASTRA_SELF_EDIT_GATE_MAX_PENDING", "25") or 25)
# The gate's own enforcement points: never proposable, never written through the gate.
GATE_FILES = frozenset({"self_edit_gate.py", "tools/self_checkpoint.py", "tools/kill_switch.py"})
# Not source: her workspace, her own tools (own_tools has its own exact-hash approval), data, logs.
NOT_SOURCE_PREFIXES = ("astra_workspace/", "astra_tools/", "data/", "logs/", "astra_comfy/", "backups/",
                       ".venv/", "venv/", "node_modules/", ".git/")
SOURCE_SUFFIXES = (".py", ".js", ".mjs", ".html", ".css", ".bat", ".cmd", ".ps1", ".toml", ".cfg", ".ini")
_LOCK = threading.RLock()


class Held(ValueError):
    """A source write that did not happen because it waits for Jasper (or was refused by the gate)."""

    def __init__(self, message: str, key: str = "", status: str = "pending"):
        super().__init__(message)
        self.key = key
        self.status = status


def on() -> bool:
    return os.environ.get(SWITCH, "1").strip().lower() not in ("0", "off", "false", "no")


def _now() -> float:
    return time.time()


def _stamp(ts: Optional[float] = None) -> str:
    return datetime.datetime.fromtimestamp(ts or _now()).strftime("%Y-%m-%d %H:%M")


def norm(target: str) -> str:
    t = str(target or "").replace("\\", "/").strip()
    while t.startswith("./"):
        t = t[2:]
    return t


def is_source(rel: str) -> bool:
    r = norm(rel)
    if not r or any(r.startswith(p) for p in NOT_SOURCE_PREFIXES):
        return False
    return r.lower().endswith(SOURCE_SUFFIXES)


def gate_dir(root: Optional[str] = None) -> str:
    d = os.environ.get("ASTRA_SELF_EDIT_GATE_DIR") or os.path.join(root or ROOT, "data", "self_edit_gate")
    os.makedirs(os.path.join(d, "queue"), exist_ok=True)
    return d


def key_dir() -> str:
    d = os.environ.get("ASTRA_SELF_EDIT_GATE_KEY_DIR")
    if not d:
        base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), ".local", "share")
        d = os.path.join(base, "AstraSelfEditGate")
    return d


def _key_bytes(create: bool = False) -> Optional[bytes]:
    p = os.path.join(key_dir(), "gate.key")
    try:
        with open(p, "rb") as fh:
            k = fh.read().strip()
        if len(k) >= 32:
            return k
    except OSError:
        pass
    if not create:
        return None
    os.makedirs(key_dir(), exist_ok=True)
    k = os.urandom(32).hex().encode()
    with open(p, "wb") as fh:
        fh.write(k)
    return k


def _sign(*parts: str, create: bool = False) -> str:
    k = _key_bytes(create=create)
    if not k:
        return ""
    return hmac.new(k, "|".join(str(p) for p in parts).encode("utf-8"), hashlib.sha256).hexdigest()


def _verify(sig: str, *parts: str) -> bool:
    if not sig:
        return False
    want = _sign(*parts)
    return bool(want) and hmac.compare_digest(want, str(sig))


def sha_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def review_key(target: str, new_text: str) -> str:
    """Same key as self_edit_lifecycle.review_key, so a lifecycle hold and a gate hold agree."""
    return sha_bytes(f"{norm(target)}|{sha_bytes(new_text.encode('utf-8'))}".encode())[:16]


def _atomic_json(path: str, data: Any) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False, default=str)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _read_json(path: str, default: Any) -> Any:
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def _entry_path(key: str, root: Optional[str] = None) -> str:
    if not re.fullmatch(r"[0-9a-f]{8,64}", str(key or "")):
        raise ValueError("bad gate key")
    return os.path.join(gate_dir(root), "queue", f"{key}.json")


def _text_path(key: str, root: Optional[str] = None) -> str:
    return os.path.join(gate_dir(root), "queue", f"{key}.new.txt")


def load(key: str, root: Optional[str] = None) -> Optional[Dict[str, Any]]:
    try:
        e = _read_json(_entry_path(key, root), None)
    except ValueError:
        return None
    return e if isinstance(e, dict) else None


def entries(root: Optional[str] = None) -> List[Dict[str, Any]]:
    q = os.path.join(gate_dir(root), "queue")
    out = []
    for n in sorted(os.listdir(q)):
        if n.endswith(".json"):
            e = _read_json(os.path.join(q, n), None)
            if isinstance(e, dict) and e.get("key"):
                out.append(e)
    out.sort(key=lambda e: float(e.get("asked_at") or 0))
    return out


def pending(root: Optional[str] = None) -> List[Dict[str, Any]]:
    return [e for e in entries(root) if e.get("status") == "pending"]


def _decision_ok(e: Dict[str, Any], decision: str) -> bool:
    d = e.get("decision") or {}
    return (d.get("decision") == decision
            and _verify(str(d.get("sig") or ""), e.get("key", ""), e.get("kind", ""), e.get("target", ""),
                        e.get("new_sha", ""), decision, str(d.get("at", ""))))


def approved(e: Optional[Dict[str, Any]]) -> bool:
    return bool(e) and _decision_ok(e, "approved")


def _safe_rel(root: str, rel: str) -> Path:
    r = norm(rel)
    parts = r.split("/")
    if (not r or os.path.isabs(r) or ":" in r or any(p in ("", ".", "..") for p in parts)):
        raise ValueError(f"unsafe target path: {rel!r}")
    rootp = Path(root).resolve()
    p = (rootp / r).resolve()
    if not p.is_relative_to(rootp):
        raise ValueError(f"target resolves outside the project: {rel!r}")
    return p


def _diff(old: str, new: str, rel: str) -> str:
    d = "".join(difflib.unified_diff(old.splitlines(True), new.splitlines(True),
                                     fromfile=f"a/{rel}", tofile=f"b/{rel}", n=3))
    return d if len(d) <= 200_000 else d[:200_000] + "\n... (diff cut at 200000 chars)\n"


def touches_gate(old: str, new: str) -> bool:
    pat = re.compile(r"self_edit_gate|ASTRA_SELF_EDIT_GATE")
    return len(pat.findall(old or "")) != len(pat.findall(new or ""))


# ------------------------------------------------------------------ learning (honest outcomes)

def _learn(e: Dict[str, Any], status: str, success: Optional[bool], summary: str) -> None:
    rel = str(e.get("target") or "")
    try:
        _root = ROOT
        if _root not in sys.path:
            sys.path.insert(0, _root)
        _tools = os.path.join(_root, "tools")
        if _tools not in sys.path:
            sys.path.insert(0, _tools)
        import edit_ledger as _el  # noqa: PLC0415
        _el.append_row(target_file=rel, description=str(e.get("reason") or "")[:240],
                       accepted=bool(success), author="astra", source="self_edit_gate", status=status,
                       extra={"gate_key": e.get("key"), "gate_kind": e.get("kind"), "via": e.get("via"),
                              "jasper_note": (e.get("decision") or {}).get("note", "")})
    except Exception as exc:  # noqa: BLE001
        print(f"[self_edit_gate] edit ledger row not written: {type(exc).__name__}: {exc}", file=sys.stderr)
    try:
        import self_model as _sm  # noqa: PLC0415
        _sm.observe_outcome(ref=f"gate:{e.get('key')}:{status}", at=_now(), source="self_edit",
                            success=success, area=rel, summary=summary[:300])
    except Exception:  # noqa: BLE001
        pass
    try:
        import self_judgment as _sj  # noqa: PLC0415
        _sj.record_review(rel, summary[:200], diff_head=str(e.get("reason") or "")[:240], kind="self_edit_gate")
    except Exception:  # noqa: BLE001
        pass


# ------------------------------------------------------------------ propose / check

def _proposal_message(e: Dict[str, Any], fresh: bool) -> str:
    what = ("adding " + e["target"] + " to the files I may edit" if e.get("kind") == "whitelist"
            else f"my change to {e['target']}")
    return (f"PENDING: {what} is waiting for Jasper's approval (self-edit gate, key {e['key']}). "
            f"Nothing was written{'' if fresh else '; it was already in his queue'}. "
            "He approves or turns it down from his dashboard; I will be told either way, and the same change "
            "goes through only once he approves it.")


def propose(root: str, target: str, *, kind: str = "patch", new_text: str = "", old_text: str = "",
            base_sha: str = "", reason: str = "", via: str = "") -> Tuple[Dict[str, Any], bool]:
    """Queue one change for Jasper (deduplicated by key). Returns (entry, fresh)."""
    rel = norm(target)
    if rel in GATE_FILES:
        raise Held(f"BLOCKED: {rel} is part of the self-edit gate itself; it is never proposed or written "
                   "by my own verbs. Nothing was written.", status="refused")
    key = review_key(rel, f"{kind}:{new_text}" if kind != "patch" else new_text)
    with _LOCK:
        e = load(key, root)
        if e and e.get("status") in ("pending", "approved"):
            return e, False
        if e and e.get("status") == "denied":
            note = (e.get("decision") or {}).get("note") or ""
            raise Held(f"DENIED: Jasper already turned down this exact {'request' if kind != 'patch' else 'change'} "
                       f"for {rel} (key {key})" + (f": {note}" if note else "") + ". Nothing was written or re-queued.",
                       key=key, status="denied")
        if e and e.get("status") == "applied":
            raise Held(f"NOTE: Jasper already approved this exact {'request' if kind != 'patch' else 'change'} for "
                       f"{rel} (key {key}) and it was applied. Nothing new was queued.", key=key, status="applied")
        if len(pending(root)) >= MAX_PENDING:
            e = {"key": key, "kind": kind, "target": rel, "reason": reason[:600], "via": via}
            _learn(e, "gate_queue_full", False, f"not queued: Jasper's queue already holds {MAX_PENDING}")
            raise Held(f"PENDING-REFUSED: Jasper's review queue already holds {MAX_PENDING} changes, so my change to "
                       f"{rel} was neither written nor queued. Wait for him to work through the queue.",
                       status="queue_full")
        new_sha = sha_bytes(new_text.encode("utf-8")) if kind == "patch" else ""
        e = {"key": key, "kind": kind, "target": rel, "via": via, "reason": (reason or "")[:1200],
             "base_sha": base_sha, "new_sha": new_sha, "asked_at": _now(), "asked": _stamp(),
             "status": "pending", "touches_gate": touches_gate(old_text, new_text) if kind == "patch" else False,
             "diff": _diff(old_text, new_text, rel) if kind == "patch" else "", "history": []}
        if kind == "patch":
            with open(_text_path(key, root), "w", encoding="utf-8", newline="") as fh:
                fh.write(new_text)
        _atomic_json(_entry_path(key, root), e)
    _learn(e, "pending_jasper", None, f"waiting for Jasper's approval (gate key {key}) via {via or 'self-edit'}")
    return e, True


def check_write(root: str, target: str, new_text: str, *, old_text: str, base_sha: str,
                reason: str = "", via: str = "") -> Optional[Dict[str, Any]]:
    """Before any source write. Gate off or not source -> None (write as before).
    Jasper-approved exact change on the same base -> the entry (caller writes, then calls mark_applied).
    Otherwise queue it and raise Held with the plain message for her."""
    rel = norm(target)
    if not on() or not is_source(rel):
        if on() and rel in GATE_FILES:
            raise Held(f"BLOCKED: {rel} is part of the self-edit gate; never written by my own verbs.", status="refused")
        return None
    key = review_key(rel, new_text)
    e = load(key, root)
    if approved(e) and e.get("status") == "approved":
        if e.get("base_sha") in ("", base_sha):
            return e
        raise Held(f"PENDING-STALE: Jasper approved this change to {rel} for an earlier version of the file; "
                   "the file has changed since, so nothing was written. Propose it again against the current file.",
                   key=key, status="stale")
    e, fresh = propose(root, rel, kind="patch", new_text=new_text, old_text=old_text,
                       base_sha=base_sha, reason=reason, via=via)
    raise Held(_proposal_message(e, fresh), key=e["key"])


def mark_applied(root: str, e: Dict[str, Any], by: str) -> None:
    with _LOCK:
        cur = load(e["key"], root) or e
        cur["status"] = "applied"
        cur["applied_at"] = _now()
        cur.setdefault("history", []).append({"at": _stamp(), "event": "applied", "by": by})
        _atomic_json(_entry_path(cur["key"], root), cur)
    _learn(cur, "approved_by_jasper_applied", True,
           f"Jasper approved my change to {cur['target']} and it was written ({by}); it loads at my next restart")


# ------------------------------------------------------------------ Jasper's decisions (panel / terminal only)

def _decide(root: str, key: str, decision: str, by: str, note: str = "") -> Dict[str, Any]:
    with _LOCK:
        e = load(key, root)
        if not e:
            raise KeyError("no such proposal")
        if e.get("status") != "pending":
            raise ValueError(f"proposal is {e.get('status')}, not pending")
        at = _now()
        sig = _sign(e["key"], e.get("kind", ""), e.get("target", ""), e.get("new_sha", ""), decision, str(at),
                    create=True)
        e["decision"] = {"decision": decision, "by": by, "at": at, "when": _stamp(at), "note": note[:600], "sig": sig}
        e["status"] = decision
        e.setdefault("history", []).append({"at": _stamp(at), "event": decision, "by": by})
        _atomic_json(_entry_path(key, root), e)
    return e


def _set_status(root: str, e: Dict[str, Any], status: str, detail: str) -> Dict[str, Any]:
    with _LOCK:
        cur = load(e["key"], root) or e
        cur["status"] = status
        cur["detail"] = detail[:800]
        cur.setdefault("history", []).append({"at": _stamp(), "event": status, "detail": detail[:300]})
        _atomic_json(_entry_path(cur["key"], root), cur)
    return cur


def deny(root: str, key: str, by: str, note: str = "") -> Dict[str, Any]:
    """Astra asked (fix175, 30 Nov): a turn-down always carries Jasper's reason, so she can learn from it."""
    if len((note or "").strip()) < 3:
        raise ValueError("a turn-down needs a short reason for her (she asked to know exactly why)")
    e = _decide(root, key, "denied", by, note)
    what = "adding " + e["target"] + " to my editable files" if e.get("kind") == "whitelist" else f"my change to {e['target']}"
    _learn(e, "denied_by_jasper", False, f"Jasper turned down {what}" + (f": {note}" if note else ""))
    return e


def approve(root: str, key: str, by: str, note: str = "") -> Dict[str, Any]:
    """Jasper approves; the change is applied now (patch) or the file joins the whitelist (signed)."""
    e = _decide(root, key, "approved", by, note)
    if e.get("kind") == "whitelist":
        return _apply_whitelist(root, e, by)
    if e.get("kind") == "patch":
        return apply_approved(root, e, by)
    return e


def _apply_whitelist(root: str, e: Dict[str, Any], by: str) -> Dict[str, Any]:
    rel = e["target"]
    p = os.path.join(root, "tools", "approved_whitelist.json")
    with _LOCK:
        data = _read_json(p, [])
        if not isinstance(data, list):
            data = []
        if not any((x.get("file") if isinstance(x, dict) else str(x)) == rel for x in data):
            ent = {"file": rel, "approved_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                   "approved_by": f"Jasper ({by}, self-edit gate key {e['key']})", "revalidate": True}
            sign_whitelist_entry(ent)
            data.append(ent)
            _atomic_json(p, data)
    out = _set_status(root, e, "applied", "added to tools/approved_whitelist.json (signed)")
    _learn(out, "approved_by_jasper_applied", True, f"Jasper approved adding {rel} to the files I may propose edits to")
    return out


def apply_approved(root: str, e: Dict[str, Any], by: str) -> Dict[str, Any]:
    """Write an approved patch. Through apply_source_patch when my open self-improve session owns the
    target (so my --post still evaluates and commits it), else an atomic write with the same checks."""
    rel = e["target"]
    try:
        path = _safe_rel(root, rel)
        new_text = Path(_text_path(e["key"], root)).read_text(encoding="utf-8")
    except (OSError, ValueError) as exc:
        out = _set_status(root, e, "failed", f"could not load the approved change: {exc}")
        _learn(out, "approved_not_applied", False, f"Jasper approved my change to {rel} but it could not be loaded")
        return out
    if sha_bytes(new_text.encode("utf-8")) != e.get("new_sha"):
        out = _set_status(root, e, "failed", "stored change does not match its approved hash; not written")
        _learn(out, "approved_not_applied", False, f"approved change to {rel} failed its hash check; not written")
        return out
    cur = path.read_bytes() if path.exists() else b""
    cur_sha = sha_bytes(cur)
    if cur_sha == e.get("new_sha"):
        mark_applied(root, e, by + " (already on disk)")
        return load(e["key"], root) or e
    if e.get("base_sha") and cur_sha != e.get("base_sha"):
        out = _set_status(root, e, "stale", f"{rel} changed since I proposed this; not written. I can propose it again.")
        _learn(out, "approved_but_stale", False,
               f"Jasper approved my change to {rel}, but the file had changed since, so it was not written")
        return out
    if rel.endswith(".py"):
        try:
            ast.parse(new_text)
        except SyntaxError as se:
            out = _set_status(root, e, "failed", f"does not parse: {se}")
            _learn(out, "approved_not_applied", False, f"approved change to {rel} does not parse; not written")
            return out
    if os.environ.get("ASTRA_BOUNDARY_GRADER_PINNED", "1") != "0" and rel.endswith(".py"):
        try:
            if root not in sys.path:
                sys.path.insert(0, root)
            import self_judgment as _sj  # noqa: PLC0415
            why = _sj.guard_refusal(rel, new_text)
        except Exception as exc:  # noqa: BLE001
            why = f"guard unavailable ({type(exc).__name__}: {exc})"
        if why:
            out = _set_status(root, e, "failed", f"guard refused: {why}")
            _learn(out, "approved_not_applied", False, f"approved change to {rel} refused by the guard: {why}")
            return out
    try:   # boot-protected files (app.py, the lifecycle's boot wiring) stay hand-applied only
        if root not in sys.path:
            sys.path.insert(0, root)
        import importlib.util as _ilu
        _spec = _ilu.spec_from_file_location("seg_cp_boot", os.path.join(ROOT, "tools", "self_checkpoint.py"))
        _cp = _ilu.module_from_spec(_spec)
        _spec.loader.exec_module(_cp)
        _bp = _cp._boot_refusal(Path(root), rel) if _cp._boot_protect_env() else ""
    except Exception as exc:  # noqa: BLE001
        _bp = f"boot-protection check unavailable ({type(exc).__name__}: {exc})"
    if _bp:
        out = _set_status(root, e, "failed", f"boot-protected, not written by the gate: {_bp}. Apply it by hand if you mean it.")
        _learn(out, "approved_not_applied", False, f"approved change to {rel} is boot-protected; not written")
        return out
    try:   # the lifecycle's own Jasper hold (same key) honours his decision too
        import self_edit_lifecycle as _sel2  # noqa: PLC0415
        _sel2.approve(e["key"], f"Jasper ({by}, self-edit gate)")
    except Exception:  # noqa: BLE001
        pass
    try:
        snap = _read_json(os.path.join(root, "tools", ".self_mod_snapshot.json"), None)
        owned = isinstance(snap, dict) and norm(str(snap.get("target_file") or "")) == rel
        if owned and rel.endswith(".py"):
            if os.path.join(root, "tools") not in sys.path:
                sys.path.insert(0, root)
            from tools.self_checkpoint import apply_source_patch  # noqa: PLC0415
            apply_source_patch(root, rel, new_text, cur_sha)   # the gate lets this exact approved change through
            how = "written inside my open self-improve session; my SELF_IMPROVE: --post evaluates and commits it"
        else:
            ck = False
            if (os.environ.get("ASTRA_SELF_EDIT_LIFECYCLE", "0") == "1"
                    and os.environ.get("ASTRA_LIFECYCLE_CHECKED_BOOT", "0") == "1" and path.exists()):
                import self_edit_lifecycle as _sel  # noqa: PLC0415
                # a file the checked store already guards must be written as checked, or the next boot reverts it
                ck = os.path.exists(_sel._ck_paths(rel)["rec"])
            if ck:
                why = _sel.checked_write(root, rel, new_text, via=f"Jasper approval {e['key']}")
                if why:
                    raise ValueError(why)
            else:
                _write_bytes(path, new_text.encode("utf-8"))
            how = "written; it loads at my next restart"
            mark_applied(root, e, by)
    except Exception as exc:  # noqa: BLE001
        out = _set_status(root, e, "failed", f"write failed: {type(exc).__name__}: {exc}")
        _learn(out, "approved_not_applied", False, f"approved change to {rel} could not be written: {exc}")
        return out
    out = load(e["key"], root) or e
    if out.get("status") != "applied":   # session path: apply_source_patch marks it; make sure either way
        mark_applied(root, out, by)
    return _set_status(root, out, "applied", how)


def _write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".gate.tmp")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, str(path))
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


# ------------------------------------------------------------------ whitelist growth

def sign_whitelist_entry(ent: Dict[str, Any]) -> Dict[str, Any]:
    """Jasper's surfaces only (dashboard / gate approval): sign an approved_whitelist.json entry."""
    ent["gate_sig"] = _sign("whitelist", norm(ent.get("file", "")), str(ent.get("approved_at", "")), create=True)
    return ent


def _baseline_path(root: str) -> str:
    return os.path.join(gate_dir(root), "whitelist_baseline.json")


def baseline(root: str, current_files: Optional[List[str]] = None, trust_level: Optional[int] = None) -> Dict[str, Any]:
    """The editable-file list and trust level frozen when the gate first ran. Signed."""
    p = _baseline_path(root)
    b = _read_json(p, None)
    if isinstance(b, dict) and _verify(str(b.get("sig") or ""), "baseline", json.dumps(sorted(b.get("files") or [])),
                                       str(b.get("trust_level"))):
        return b
    if current_files is None:
        return {"files": [], "trust_level": 0, "missing": True}
    b = {"files": sorted({norm(f) for f in current_files}), "trust_level": int(trust_level or 0),
         "frozen": _stamp()}
    b["sig"] = _sign("baseline", json.dumps(b["files"]), str(b["trust_level"]), create=True)
    _atomic_json(p, b)
    return b


def trust_level(root: str) -> int:
    """Same count as dream_exec._si_effective_whitelist: strictly positive deltas, every 3 = one level."""
    h = _read_json(os.path.join(root, "tools", "self_mod_history.json"), [])
    if not isinstance(h, list):
        return 0
    return len([r for r in h if isinstance(r, dict) and isinstance(r.get("delta"), (int, float))
                and float(r.get("delta")) > 0.001]) // 3


def ensure_baseline(root: str) -> Dict[str, Any]:
    """The signed baseline, frozen now from approved_whitelist.json and the trust level if missing."""
    b = baseline(root)
    if not b.get("missing"):
        return b
    aw = _read_json(os.path.join(root, "tools", "approved_whitelist.json"), [])
    files = [(x.get("file") if isinstance(x, dict) else str(x)) for x in (aw if isinstance(aw, list) else [])]
    return baseline(root, [f for f in files if f], trust_level(root))


def whitelist_entry_counts(root: str, ent: Any, base: Dict[str, Any]) -> bool:
    f = norm(ent.get("file") if isinstance(ent, dict) else str(ent))
    if not f:
        return False
    if f in set(base.get("files") or []):
        return True
    if isinstance(ent, dict) and _verify(str(ent.get("gate_sig") or ""), "whitelist", f, str(ent.get("approved_at", ""))):
        return True
    return False


def propose_whitelist(root: str, rel: str, reason: str, via: str) -> str:
    """Growth of what I may edit, as a proposal for Jasper. Returns the plain message."""
    try:
        e, fresh = propose(root, rel, kind="whitelist", reason=reason, via=via)
        return _proposal_message(e, fresh)
    except Held as h:
        return str(h)


# ------------------------------------------------------------------ what I am told

def context_line(root: Optional[str] = None, hours: float = 48.0) -> str:
    if not on():
        return ""
    try:
        es = entries(root)
    except Exception:  # noqa: BLE001
        return ""
    pend = [e for e in es if e.get("status") == "pending"]
    recent = [e for e in es if e.get("status") in ("applied", "denied", "stale", "failed")
              and _now() - float((e.get("decision") or {}).get("at") or e.get("asked_at") or 0) < hours * 3600]
    s = ">>> SELF-EDIT GATE: every change to my own source waits for Jasper's approval before it is written."
    if pend:
        s += f" {len(pend)} waiting: " + "; ".join(f"{e['target']} ({e['kind']}, key {e['key']})" for e in pend[-3:]) + "."
    for e in recent[-3:]:
        st = e.get("status")
        note = (e.get("decision") or {}).get("note") or ""
        word = {"applied": "approved and written", "denied": "turned down", "stale": "approved but stale (file changed; not written)",
                "failed": "approved but could not be written"}[st]
        s += f" Jasper {word}: {e['target']} ({e['key']})" + (f" - {note[:120]}" if note else "") + "."
    return s + "\n"


def public_view(e: Dict[str, Any]) -> Dict[str, Any]:
    d = e.get("decision") or {}
    return {"key": e.get("key"), "kind": e.get("kind"), "target": e.get("target"), "via": e.get("via"),
            "reason": e.get("reason"), "asked": e.get("asked"), "status": e.get("status"),
            "touches_gate": bool(e.get("touches_gate")), "diff": e.get("diff") or "",
            "decided": d.get("when"), "decided_by": d.get("by"), "note": d.get("note"), "detail": e.get("detail", "")}


# ------------------------------------------------------------------ terminal (Jasper)

def _confirm(word: str) -> bool:
    if not sys.stdin.isatty():
        print(f"refused: this needs a person at a terminal typing {word}")
        return False
    return input(f"Type {word} to confirm: ").strip() == word


def main(argv: Optional[List[str]] = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="Jasper's self-edit gate queue")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--show")
    ap.add_argument("--approve")
    ap.add_argument("--deny")
    ap.add_argument("--why", default="")
    ap.add_argument("--init", action="store_true", help="create the signing key (installer)")
    a = ap.parse_args(argv)
    root = ROOT
    if a.init:
        _key_bytes(create=True)
        b = ensure_baseline(root)
        print(json.dumps({"gate_key_present": bool(_key_bytes()), "baseline_files": len(b.get("files") or []),
                          "baseline_trust_level": b.get("trust_level"), "frozen": b.get("frozen")}))
        return 0
    if a.show:
        e = load(a.show, root)
        print(json.dumps(public_view(e), indent=2) if e else "no such proposal")
        return 0 if e else 2
    if a.approve or a.deny:
        if not _confirm("APPROVE" if a.approve else "DENY"):
            return 2
        try:
            if a.deny and len(a.why.strip()) < 3:
                print("refused: --why REASON is required to turn a change down (she learns from the reason)")
                return 2
            e = (approve(root, a.approve, "terminal") if a.approve else deny(root, a.deny, "terminal", a.why))
        except (KeyError, ValueError) as exc:
            print(f"refused: {exc}")
            return 2
        print(json.dumps({k: e.get(k) for k in ("key", "target", "status", "detail")}, indent=2))
        return 0
    print(json.dumps({"gate_on": on(), "pending": [public_view(e) | {"diff": (e.get("diff") or "")[:400]} for e in pending(root)]},
                     indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
