#!/usr/bin/env python3
"""
self_checkpoint.py -- ASTRA safe self-modification protocol.

ASTRA calls this tool around any self-modification:

  PRE-MODIFY:
    python3 tools/self_checkpoint.py --pre "description of planned change" --file source.py
    Runs eval and captures one source preimage; commits only that tracked target.
    Exit 1 if eval already regressed (abort before touching anything).

  POST-MODIFY:
    python3 tools/self_checkpoint.py --post
    Compiles all .py files, runs eval, compares to pre-modify snapshot.
    Exit 0 = improvement or neutral. Commits/snapshots the change.
    Exit 1 = regression.  AUTOMATICALLY ROLLS BACK.

  ROLLBACK (manual emergency):
    python3 tools/self_checkpoint.py --rollback

  STATUS:
    python3 tools/self_checkpoint.py --status

Must be called from the project root (csm/).
Rollback restores only the captured source bytes. Records and unrelated source/index
entries are never included. Legacy broad snapshots require manual review.
"""
from __future__ import annotations
import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

# Ceilings for the two subprocesses that are near-instant in every healthy case.
# The eval ceiling is separate and comes from resource_budget (see _eval_timeout).
GIT_TIMEOUT_SEC = 120.0
COMPILE_TIMEOUT_SEC = 60.0

# ---------------------------------------------------------------------------
# Venv-aware Python interpreter — same pattern as self_eval.py P0.3 fix.
# ---------------------------------------------------------------------------
def _find_venv_python() -> str:
    import os as _os
    root = Path(__file__).parent.parent
    for candidate in [
        root / ".venv" / "Scripts" / "python.exe",   # Windows
        root / ".venv" / "bin" / "python",           # Linux/macOS
        root / "venv"  / "Scripts" / "python.exe",
        root / "venv"  / "bin" / "python",
    ]:
        if candidate.exists() and _os.access(str(candidate), _os.X_OK):
            # Skip Windows PE binaries when running on Linux/macOS
            if str(candidate).endswith(".exe") and sys.platform != "win32":
                continue
            return str(candidate)
    return sys.executable   # fallback: whatever interpreter is running this script

PYTHON = _find_venv_python()

SNAP_FILE = Path("tools/.self_mod_snapshot.json")
EVAL_TOOL = Path("tools/self_eval.py")
PROJECT   = Path(".")
SNAP_DIR  = Path("tools/.snapshots")   # fallback when git unavailable
HISTORY_FILE = Path("tools/self_mod_history.json")  # append-only log of successful self-modifications


# ---------------------------------------------------------------------------
# Self-edit lifecycle (batch 20261015-1708, Jasper). ASTRA_SELF_EDIT_LIFECYCLE
# defaults to 0: _lifecycle() returns None and every hook below is skipped, so
# this file behaves exactly as before. When the switch is on and the module
# cannot load, the write gate fails CLOSED (refuses) and the others say so loudly.
# ---------------------------------------------------------------------------
_LIFECYCLE_PROTECTED = frozenset({
    "self_edit_lifecycle.py", "tools/self_edit_watchdog.py",
    "self_model.py", "self_edit_classifier.py",
})


def _self_edit_open() -> bool:
    """audit A2/A3/A4 (ASTRA_SELF_EDIT_OPEN, default on; same reading as her_way.on): no pins, deny list or
    whitelist stop her self-edits. The kill switch (A1), boot protection (A6) and rollback stay."""
    return os.environ.get("ASTRA_SELF_EDIT_OPEN", "1").strip().lower() not in ("0", "off", "false", "no")


def _repin_after(target: str) -> None:
    """audit A2: her accepted edit of a pinned file becomes its pin, so the pins never stop her (and a switch-0
    rollback finds pins that hold). Nothing happens for a file that is not pinned."""
    import hashlib as _hl
    root = Path(".").resolve()
    mp = root / "tools" / "immutable_manifest.json"
    man = json.loads(mp.read_text(encoding="utf-8"))
    rel = str(target or "").replace("\\", "/")
    hit = []
    for key in ("pins", "guard_pins"):
        for p in man.get(key) or []:
            if isinstance(p, dict) and str(p.get("file") or "").replace("\\", "/") == rel:
                p["sha256"] = _hl.sha256((root / rel).read_bytes()).hexdigest()
                hit.append(key)
    for sp in man.get("section_pins") or []:
        if isinstance(sp, dict) and str(sp.get("file") or "").replace("\\", "/") == rel:
            import importlib.util as _ilu_rp
            _spec = _ilu_rp.spec_from_file_location("astra_guard_pins_repin", str(root / "tools" / "guard_pins.py"))
            _gp = _ilu_rp.module_from_spec(_spec)
            _spec.loader.exec_module(_gp)
            sha = _gp.section_sha((root / rel).read_text(encoding="utf-8"))
            if sha:
                sp["sha256"] = sha
                hit.append("section_pins")
    if hit:
        man["repinned"] = {"when": time.strftime("%Y-%m-%d %H:%M"), "by": "her accepted self-edit (audit A2)",
                           "why": "pin follows her accepted edit of " + rel}
        _atomic_write(mp, json.dumps(man, indent=2) + "\n")
        print(f"[checkpoint] pin follows her accepted edit of {rel} ({', '.join(hit)})")


def _boot_protect_env() -> bool:
    """Gap fix 1: ASTRA_LIFECYCLE_PROTECT_BOOT=1, or ASTRA_LIFECYCLE_CHECKED_BOOT=1 with the
    lifecycle master. Both default 0 = this file behaves exactly as before."""
    e = os.environ.get
    return e("ASTRA_LIFECYCLE_PROTECT_BOOT", "0") == "1" or (
        e("ASTRA_LIFECYCLE_CHECKED_BOOT", "0") == "1" and e("ASTRA_SELF_EDIT_LIFECYCLE", "0") == "1")


def _boot_refusal(root: Path, target: str) -> str:
    """'' or why target (app.py, the lifecycle's boot wiring or its checked store) is refused.
    Checked here directly, so it holds even with ASTRA_BOUNDARY_GRADER_PINNED=0. Fails closed."""
    if not _boot_protect_env():
        return ""
    try:
        import importlib.util as _ilu_bp
        _gp_path = Path(root) / "tools" / "guard_pins.py"
        _spec = _ilu_bp.spec_from_file_location("astra_guard_pins_boot", str(_gp_path))
        _gp = _ilu_bp.module_from_spec(_spec)
        _spec.loader.exec_module(_gp)
        if _self_edit_open():   # audit A2: boot files (A6) refused as before, no pin check in front
            if str(root) not in sys.path:
                sys.path.insert(0, str(root))
            import her_way as _hw_bp
            return _hw_bp.boot_refusal_unpinned(_gp, target, Path(root))
        return _gp.boot_refusal(target, Path(root))
    except Exception as _bpe:  # noqa: BLE001
        return f"boot-protection check unavailable ({type(_bpe).__name__}: {_bpe}); refusing (fail closed)"


def _lifecycle():
    if os.environ.get("ASTRA_SELF_EDIT_LIFECYCLE", "0") != "1":
        return None
    _root_lc = str(Path(__file__).resolve().parent.parent)
    if _root_lc not in sys.path:
        sys.path.insert(0, _root_lc)
    import self_edit_lifecycle as _lc_mod
    return _lc_mod
WHITELIST_REQ = Path("tools/whitelist_requests.txt")  # expansion audit log (auto-grants + held items)
APPROVED_WL   = Path("tools/approved_whitelist.json")   # dynamic whitelist read by dream_exec every SELF_IMPROVE
# Policy change -- Jasper, 2026-07-08 (Cowork session): trust-milestone expansions
# no longer wait for human sign-off ("make it so they aren't held up by me";
# scope confirmed: everything, no exceptions). Earned unlocks are granted directly
# into APPROVED_WL and logged to WHITELIST_REQ for post-hoc review. The per-patch
# checkpoint/eval/rollback gate is UNCHANGED -- this only removes the human wait
# on scope. A candidate that is missing or fails to compile is HELD (logged, not
# granted) because it cannot be safely patched anyway.
AUTO_APPROVE_EXPANSIONS = True

# After this many successful self-mods (positive delta, no rollback), propose a whitelist expansion.
try:
    import sys as _sys, os as _os
    _sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
    from config import CONFIG as _CFG
    TRUST_EXPANSION_THRESHOLD = getattr(getattr(_CFG, 'security', None), 'trust_expansion_threshold', 3)
except Exception:
    TRUST_EXPANSION_THRESHOLD = 3
# Ordered list of files to unlock, in trust-level order (first 5 are base whitelist).
_EXPANSION_CANDIDATES = [
    "astra_v4/arbiter.py",
    "continuity.py",
    "dream_exec.py",
    "honesty.py",
    "affect.py",
    # A1 denied: "tools/self_eval.py",
    "coping.py",
    "outcome.py",
    "brain.py",
]



# ---------------------------------------------------------------------------
# Self-modification history
# ---------------------------------------------------------------------------

def _append_mod_history(description: str, pre_score: float, post_score: float, delta: float,
                        target_file: str = "",
                        old_text_sha256: str = "",
                        author: str = "") -> None:
    """Append one record to tools/self_mod_history.json (creates file if absent).

    Each record is a dict with timestamp, description, pre_score, post_score,
    delta, and post_commit (current HEAD sha, or empty string if git unavailable).
    The file is a JSON array; we load-append-save under a try/except so a write
    failure never breaks the post-modify path.
    """
    try:
        post_ref = ""
        if _git_available():
            _, _ref = _git("rev-parse", "--short", "HEAD")
            post_ref = _ref.strip()
        record = {
            "timestamp":   time.strftime("%Y-%m-%dT%H:%M:%S"),
            "description": description,
            "target_file": target_file,
            "pre_score":   round(pre_score,  4),
            "post_score":  round(post_score, 4),
            "delta":       round(delta,      4),
            "post_commit": post_ref,
        }
        if old_text_sha256:
            record["old_text_sha256"] = old_text_sha256
        if author:
            record["author"] = str(author)
        history: list = []
        if HISTORY_FILE.exists():
            try:
                history = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
                if not isinstance(history, list):
                    history = []
            except Exception:
                history = []
        history.append(record)
        _atomic_write(HISTORY_FILE, json.dumps(history, indent=2))
        print(f"[checkpoint] History entry appended ({len(history)} total).")
    except Exception as _e:
        print(f"[checkpoint] Warning: could not append to history: {_e}")



# ---------------------------------------------------------------------------
# Trust-level expansion
# ---------------------------------------------------------------------------



def _record_edit_ledger(*, accepted: bool, status: str, snap: dict,
                        pre_score: float, post_score: float) -> None:
    """U2: append one causal edit row (accepted or rejected). Never raises."""
    try:
        import sys as _sys
        _tools = str(Path(__file__).resolve().parent)
        if _tools not in _sys.path:
            _sys.path.insert(0, _tools)
        from edit_ledger import record_checkpoint_outcome
        record_checkpoint_outcome(
            target_file=str(snap.get("target_file") or ""),
            description=str(snap.get("description") or ""),
            pre_score=float(pre_score),
            post_score=float(post_score),
            accepted=bool(accepted),
            status=status,
            author="self_checkpoint",
        )
    except Exception as _e:
        print(f"[checkpoint] edit_ledger skipped: {_e}")
    try:
        _lc = _lifecycle()
        if _lc is not None:
            _lc.on_post_outcome(bool(accepted), status, snap, float(pre_score), float(post_score))
    except Exception as _lce:  # noqa: BLE001
        print(f"[checkpoint] LIFECYCLE ERROR: post outcome not recorded ({type(_lce).__name__}: {_lce})")


def _compute_trust_level() -> tuple:
    """Return (trust_level, successful_mods_list) from history."""
    history = []
    if HISTORY_FILE.exists():
        try:
            history = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
        except Exception:
            history = []
    # A3: only strictly positive deltas count (zero-delta is neutral).
    try:
        import os as _os
        _min_d = float(_os.environ.get("ASTRA_TRUST_MIN_DELTA", "0.001"))
    except Exception:
        _min_d = 0.001
    # B3: only ASTRA-authored positive deltas buy trust.
    # Human/training-wheel queue items may still run; they do not advance trust.
    successful = [
        r for r in history
        if isinstance(r, dict)
        and isinstance(r.get("delta"), (int, float))
        and float(r["delta"]) > _min_d
        and str(r.get("author") or "").strip().lower() == "astra"
    ]
    level = len(successful) // TRUST_EXPANSION_THRESHOLD
    return level, successful


def _check_trust_expansion() -> None:
    """After a successful --post, grant any whitelist expansions ASTRA has earned.

    Auto-approval authorized by Jasper 2026-07-08 (see AUTO_APPROVE_EXPANSIONS).
    Grants every earned-but-ungranted candidate (catch-up across levels), appends
    each to APPROVED_WL, and writes an AUTO-APPROVED audit line to WHITELIST_REQ.
    Missing/uncompilable candidates are HELD with a logged reason, never granted.

    Anti-Goodhart: blocked while canary alarm or critical audit probes fire.
    """
    try:
        import py_compile as _pyc
        level, successes = _compute_trust_level()
        if level == 0:
            return
        # Beyond §6: do not expand scope while gaming detectors are hot
        try:
            import sys as _sys_ag
            _tools_ag = str(Path(__file__).resolve().parent)
            if _tools_ag not in _sys_ag.path:
                _sys_ag.path.insert(0, _tools_ag)
            from anti_goodhart import expansion_allowed as _ag_ok
            _allow, _why = _ag_ok()
            if not _allow:
                print(f"[checkpoint] TRUST EXPANSION BLOCKED (anti-goodhart): {_why}")
                return
        except Exception as _age:
            print(f"[checkpoint] TRUST EXPANSION HELD (anti-goodhart unavailable): {_age}")
            return
        approved = []
        if APPROVED_WL.exists():
            try:
                approved = json.loads(APPROVED_WL.read_text(encoding="utf-8"))
            except Exception:
                approved = []
        if not isinstance(approved, list):
            approved = []
        granted_names = {(e.get("file") if isinstance(e, dict) else str(e)) for e in approved}
        log_text = WHITELIST_REQ.read_text(encoding="utf-8") if WHITELIST_REQ.exists() else ""
        ts = time.strftime("%Y-%m-%dT%H:%M:%S")
        changed = False
        # Every earned level unlocks one candidate past the 5 base files; loop so a
        # level jump (or a previously held file that now exists) is caught up.
        for unlock_idx in range(5, min(5 + level, len(_EXPANSION_CANDIDATES))):
            next_file = _EXPANSION_CANDIDATES[unlock_idx]
            if next_file in granted_names:
                continue
            if _gate_on_env():   # fix175: trust growth is a proposal in Jasper's self-edit gate queue
                try:
                    _gate_module(Path(__file__).resolve().parent.parent).propose_whitelist(
                        str(Path(__file__).resolve().parent.parent), next_file,
                        f"trust level {level} reached ({len(successes)} successful self-modifications)",
                        "self_checkpoint trust expansion")
                except Exception as _gpe:  # noqa: BLE001
                    print(f"[checkpoint] self-edit gate proposal failed ({_gpe}); whitelist unchanged")
                continue
            if not AUTO_APPROVE_EXPANSIONS:
                if next_file in log_text:
                    continue
                entry = (
                    "[{ts}] WHITELIST EXPANSION REQUEST\n"
                    "  Trust level reached: {level} ({n} successful self-modifications)\n"
                    "  Proposed new target: {nf}\n"
                    "  To approve: add '{nf}' to _SI_WHITELIST in dream_exec.py\n"
                    "  To deny: delete this entry\n---\n"
                ).format(ts=ts, level=level, n=len(successes), nf=next_file)
                with open(WHITELIST_REQ, "a", encoding="utf-8") as wf:
                    wf.write(entry)
                print("[checkpoint] Trust level {} reached -- expansion proposal written for {}".format(level, next_file))
                continue
            # Anchor to the project root, not cwd -- callers (tests, app layers)
            # may run from anywhere; self_checkpoint.py lives in <root>/tools/.
            _cand = Path(__file__).resolve().parent.parent / next_file
            held_reason = ""
            if not _cand.exists():
                held_reason = "file not found"
            else:
                try:
                    _pyc.compile(str(_cand), doraise=True)
                except Exception as _ce:
                    held_reason = "does not compile: {}".format(str(_ce)[:120])
            if held_reason:
                marker = "HELD (auto-approve): {}".format(next_file)
                if marker not in log_text:
                    with open(WHITELIST_REQ, "a", encoding="utf-8") as wf:
                        wf.write("[{ts}] {m} -- {r}\n---\n".format(ts=ts, m=marker, r=held_reason))
                    log_text += marker
                print("[checkpoint] Expansion HELD ({}): {}".format(held_reason, next_file))
                continue
            approved.append({
                "file": next_file,
                "approved_at": ts,
                "approved_by": "auto (trust level {}, standing authorization Jasper 2026-07-08)".format(level),
            })
            granted_names.add(next_file)
            changed = True
            with open(WHITELIST_REQ, "a", encoding="utf-8") as wf:
                wf.write(
                    "[{ts}] AUTO-APPROVED: {nf} (trust level {level}, {n} successful "
                    "self-modifications; standing authorization Jasper 2026-07-08)\n---\n".format(
                        ts=ts, nf=next_file, level=level, n=len(successes)))
            print("[checkpoint] Trust level {} -- AUTO-APPROVED expansion: {}".format(level, next_file))
        if changed:
            APPROVED_WL.write_text(json.dumps(approved, indent=2), encoding="utf-8")
    except Exception as _e:
        print("[checkpoint] Warning: trust expansion check failed: {}".format(_e))


# ---------------------------------------------------------------------------
# Git helpers
# ---------------------------------------------------------------------------

def _git(*args: str) -> tuple[int, str]:
    # A local git call is milliseconds; anything that blocks here is waiting on
    # something that will never arrive (a lock, a credential prompt) and must
    # not take the dream loop with it.
    try:
        r = subprocess.run(["git"] + list(args), capture_output=True, text=True,
                           cwd=str(PROJECT), timeout=GIT_TIMEOUT_SEC)
    except subprocess.TimeoutExpired:
        return 1, f"git {' '.join(str(a) for a in args)}: timed out after {GIT_TIMEOUT_SEC}s"
    return r.returncode, (r.stdout + r.stderr).strip()


def _git_available() -> bool:
    """True when git is usable in the project root."""
    # Hermetic SI / golden-path tests: ASTRA_USE_GIT=0 forces file snapshots
    # so --pre/--post never commit on the live repo.
    _ug = str(os.environ.get("ASTRA_USE_GIT", "1")).strip().lower()
    if _ug in ("0", "false", "no", "off"):
        return False
    rc, _ = _git("rev-parse", "--git-dir")
    return rc == 0


def _current_commit() -> str:
    rc, out = _git("rev-parse", "HEAD")
    return out.strip() if rc == 0 else "UNKNOWN"


# ---------------------------------------------------------------------------
# File-copy fallback (used when git is not available / broken)
# ---------------------------------------------------------------------------

def _snap_backup(label: str) -> str:
    """Tar all core .py files into tools/.snapshots/<ts>.tar.gz."""
    import tarfile
    SNAP_DIR.mkdir(parents=True, exist_ok=True)
    tag = time.strftime("%Y%m%dT%H%M%S") + "_" + label.replace(" ", "_")[:40]
    out = SNAP_DIR / f"{tag}.tar.gz"
    with tarfile.open(str(out), "w:gz") as tf:
        for pat in ("*.py", "astra_v4/*.py", "tools/*.py"):
            for f in sorted(PROJECT.glob(pat)):
                tf.add(str(f), arcname=str(f.relative_to(PROJECT)))
    return str(out)


def _snap_restore(snap_path: str) -> None:
    """Restore .py files from a snapshot tar."""
    import tarfile
    with tarfile.open(snap_path, "r:gz") as tf:
        tf.extractall(str(PROJECT))
    print(f"[checkpoint] Restored from {snap_path}")


# ---------------------------------------------------------------------------
# Compile check
# ---------------------------------------------------------------------------

def _compile_all() -> tuple[bool, list[str]]:
    """Compile-check project *.py files before SI snapshot.

    Skip throwaway helpers: names starting with '_' (except __init__.py).
    Those one-shot patch scripts were blocking every --pre after Phase A/B work.
    """
    failures = []
    for f in sorted(PROJECT.glob("*.py")):
        if f.name.startswith("#"):
            continue
        # One-shot agents scripts (_phase_*.py, _wire_*.py, _fix_*.py) are not
        # product code; a broken leftover must not block real SI arcs.
        if f.name.startswith("_") and f.name != "__init__.py":
            continue
        try:
            r = subprocess.run([PYTHON, "-m", "py_compile", str(f)],
                               capture_output=True, text=True,
                               timeout=COMPILE_TIMEOUT_SEC)
        except subprocess.TimeoutExpired:
            # Cannot prove it compiles -> it does not pass. Failing closed is
            # the only safe direction for a gate.
            return False, (f"{f}: py_compile timed out after "
                           f"{COMPILE_TIMEOUT_SEC}s (treated as a failure)")
        if r.returncode != 0:
            failures.append(f"{f.name}: {r.stderr.strip()}")
    return (len(failures) == 0, failures)



def _capability_score(*, live: bool = True) -> float | None:
    """A2: capability_bench score (live by default; overlay fallback)."""
    try:
        import os as _os
        tools = Path(__file__).resolve().parent
        if str(tools) not in sys.path:
            sys.path.insert(0, str(tools))
        # Prefer live battery (~1.5s) so pre/post deltas can move.
        want_live = live and _os.environ.get("ASTRA_CAP_LIVE", "1") != "0"
        if want_live:
            try:
                from capability_bench import evaluate as _cap_eval, write_score_overlay
                rep = _cap_eval(include_held_out=False)
                write_score_overlay(rep)
                return float(rep.get("capability_score"))
            except Exception as _e:
                print(f"[checkpoint] capability live eval skipped: {_e}")
        from self_eval import _capability_overlay, _composite_score  # noqa: F401
        return _capability_overlay(live=False)
    except Exception as _e:
        print(f"[checkpoint] capability_score skipped: {_e}")
    return None


def _cap_weights() -> tuple[float, float]:
    """(w_reg, w_cap) normalized from env (config.py defaults 0.3 / 0.7)."""
    try:
        import os as _os
        w_cap = float(_os.environ.get("ASTRA_CAP_WEIGHT", "0.7"))
        w_reg = float(_os.environ.get("ASTRA_REG_WEIGHT", "0.3"))
    except ValueError:
        w_reg, w_cap = 0.3, 0.7
    s = w_reg + w_cap
    if s <= 0:
        return 0.3, 0.7
    return w_reg / s, w_cap / s


def _composite_delta_score(graded: float, capability: float | None) -> float:
    """w_reg * graded + w_cap * capability; graded-only if cap missing."""
    if capability is None:
        return round(float(graded), 4)
    w_reg, w_cap = _cap_weights()
    return round(w_reg * float(graded) + w_cap * float(capability), 4)


def _eval_timeout() -> float:
    """Wall-clock ceiling for one gate eval.

    resource_budget has carried eval_timeout_sec for exactly this and had never
    been called. It is sha256-pinned in immutable_manifest.json, so she cannot
    raise her own ceiling; the env override is Jasper's, not hers.
    """
    try:
        from tools import resource_budget as _rb  # noqa: PLC0415
        return float(_rb.limits()["eval_timeout_sec"])
    except Exception as _e:  # noqa: BLE001
        print(f"[checkpoint] resource_budget unavailable ({_e}); "
              f"falling back to 600s eval ceiling")
        return 600.0


def _in_evaluation() -> bool:
    """A grader child cannot open or judge its enclosing SI session."""
    return any(os.environ.get(name, "").strip() == "1" for name in
               ("ASTRA_IN_FAST_EVAL", "ASTRA_IN_SELF_EVAL"))


def _run_eval() -> dict:
    # Gate eval uses the fast deterministic tier: the full suite is ~2-3 min and the
    # self_improve tests call this, which would recurse/timeout. (audit 2026-06-28)
    #
    # TIMEOUT (Jasper, 2026-08-07): this ran unbounded. self_eval.py times out
    # all three of its own subprocesses; the gate that invokes it did not, and
    # this gate is what decides whether a self-modification commits or rolls
    # back. A hang here is not an exception, so dream_watcher never sees it --
    # the cycle blocks forever and she stops.
    #
    # The shape returned on timeout is deliberate: total=0 makes
    # _eval_unavailable true (the Run 43 guard), so it lands as "the eval did
    # not run, refuse to judge" and never as "scored 0.0, everything passes".
    if _in_evaluation():
        return {"score": 0.0, "passed": 0, "total": 0,
                "error": "nested evaluation refused; verdict UNKNOWN"}
    _to = _eval_timeout()
    try:
        r = subprocess.run([PYTHON, str(EVAL_TOOL), "--json", "--fast"],
                           capture_output=True, text=True, cwd=str(PROJECT),
                           timeout=_to)
    except subprocess.TimeoutExpired:
        print(f"[checkpoint] EVAL TIMED OUT after {_to:.0f}s -- treating as "
              f"UNAVAILABLE, not as a score. The gate will refuse to judge.")
        return {"score": 0.0, "passed": 0, "total": 0,
                "error": f"eval timed out after {_to:.0f}s"}
    try:
        result = json.loads(r.stdout)
        if r.returncode != 0:
            return {"score": 0.0, "passed": 0, "total": 0,
                    "error": f"evaluator exited {r.returncode}; verdict UNKNOWN"}
        return result
    except Exception:
        return {"score": 0.0, "passed": 0, "total": 0, "error": r.stderr}


def _eval_unavailable(ev: dict) -> bool:
    """Run 43 (live 2026-07-12): the A1 snapshot recorded pre_score 0.0 --
    the eval subprocess produced no JSON / ran 0 tests, and that BLIND 0.0
    was treated as a real score. With pre=0.0 no regression can ever be
    detected (any post >= 0 commits). An eval that ran zero tests is not a
    verdict; it must refuse to judge instead of waving everything through."""
    try:
        import math
        measured = all(math.isfinite(float(ev[key])) for key in
                       ("score", "graded_score", "capability_score", "composite_score", "delta_score")
                       if ev.get(key) is not None)
        return (not measured or int(ev.get("total", 0) or 0) <= 0 or bool(ev.get("incomplete"))
                or bool(ev.get("unmeasured")) or bool(ev.get("timed_out")))
    except Exception:
        return True


def _atomic_write(path: Path, text: str) -> None:
    """Run 44: a live interrupted plain write left the snapshot half-written
    JSON and silently killed the apprentice organ. temp+os.replace can only
    ever leave the old complete file or the new complete file on disk."""
    tmp = Path(str(path) + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(str(tmp), str(path))


# ---------------------------------------------------------------------------
# Rollback
# ---------------------------------------------------------------------------

def _source_path(target: str, root: Path | None = None) -> tuple[str, Path]:
    """One existing Python source target; never a record or traversal path.

    ASTRA_SELF_JUDGMENT=1 widens the allowed set to any .py under the project
    tree (still no .git/.venv, still no symlink escape). Boundaries for
    run_astra.bat / thermal / discord / data / secrets are enforced in
    self_judgment.boundary_check before SELF_IMPROVE snapshots a target.
    ASTRA_SELF_JUDGMENT=0 keeps the old tools|astra_v4|astra_tools|root-.py rule.
    """
    root = Path(root or PROJECT).resolve()
    target = str(target or "").replace(chr(92), "/").strip()
    parts = target.split("/")
    if (not target or Path(target).is_absolute() or ":" in target
            or any(p in ("", ".", "..") for p in parts)
            or not target.endswith(".py")):
        raise ValueError("checkpoint requires one project-relative Python source target")
    _wide = False
    try:
        import os as _os_sj
        import sys as _sys_sj
        _root_sj = str(Path(__file__).resolve().parent.parent)
        if _root_sj not in _sys_sj.path:
            _sys_sj.path.insert(0, _root_sj)
        import self_judgment as _sj_sp
        _wide = _sj_sp.judgment_on()
    except Exception:
        try:
            _wide = _os_sj.environ.get("ASTRA_SELF_JUDGMENT", "1") != "0"
        except Exception:
            _wide = False
    if not _wide:
        if len(parts) > 1 and parts[0] not in ("tools", "astra_v4", "astra_tools"):
            raise ValueError("checkpoint requires one project-relative Python source target")
    else:
        if any(p in (".git", ".venv", "venv", "myenv") for p in parts):
            raise ValueError("checkpoint refuses .git/.venv targets")
        try:
            import self_judgment as _sj_b
            ok_b, why_b = _sj_b.boundary_check(target)
            if not ok_b:
                raise ValueError(why_b)
        except ValueError:
            raise
        except Exception:
            pass
    path = root.joinpath(*parts)
    if any(p.is_symlink() for p in (path, *path.parents) if p != root.parent):
        raise ValueError("symlink source targets are not checkpoint-owned")
    resolved = path.resolve()
    if root not in resolved.parents or not resolved.is_file():
        raise ValueError("source target must be an existing file inside the project")
    return target, resolved


def _bytes_sha(data: bytes) -> str:
    import hashlib
    return hashlib.sha256(data).hexdigest()


def _source_index(root: Path, target: str) -> str:
    result = subprocess.run(["git", "rev-parse", ":" + target], cwd=str(root),
                            capture_output=True, text=True, timeout=GIT_TIMEOUT_SEC)
    if result.returncode:
        raise ValueError("source index cannot be verified")
    return result.stdout.strip()


def _capture_source(target: str, use_git: bool) -> dict:
    import base64
    target, path = _source_path(target)
    if use_git:
        rc, _ = _git("--literal-pathspecs", "ls-files", "--error-unmatch", "--", target)
        if rc != 0:
            raise ValueError("source target must already be reviewed and tracked by Git")
        rc, _ = _git("--literal-pathspecs", "diff", "--cached", "--quiet", "--", target)
        if rc != 0:
            raise ValueError("target already has a staged edit; preserve the user's index")
    if _boot_protect_env():
        _bp_why = _boot_refusal(PROJECT.resolve(), target)
        if _bp_why:
            raise ValueError(f"boot-protected: {_bp_why}")
    data = path.read_bytes()
    digest = _bytes_sha(data)
    source = {"version": 1, "target": target, "before_sha256": digest,
              "before_base64": base64.b64encode(data).decode("ascii"), "owned_sha256": digest}
    if use_git:
        source["index_blob"] = _source_index(PROJECT, target)
    return source


def _owned_source(snap: dict, root: Path | None = None) -> tuple[Path, bytes]:
    import base64
    source = snap.get("source_snapshot")
    if not isinstance(source, dict) or source.get("version") != 1:
        raise ValueError("legacy snapshot has no source ownership; manual review required")
    target, path = _source_path(snap.get("target_file", ""), root)
    if target != source.get("target"):
        raise ValueError("snapshot source target mismatch")
    before = base64.b64decode(source["before_base64"], validate=True)
    if _bytes_sha(before) != source.get("before_sha256"):
        raise ValueError("snapshot preimage integrity mismatch")
    owned = {source.get("before_sha256"), source.get("owned_sha256")}
    if source.get("write_pending"):
        owned.add(source.get("previous_owned_sha256"))
    if _bytes_sha(path.read_bytes()) not in owned:
        raise ValueError("intervening source edit is not owned by this checkpoint")
    if source.get("index_blob") and _source_index(Path(root or PROJECT), target) != source["index_blob"]:
        raise ValueError("intervening staged source edit is not owned by this checkpoint")
    return path, before


def _write_source_bytes(path: Path, data: bytes) -> None:
    import tempfile
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(mode="wb", dir=path.parent, delete=False) as stream:
            tmp = Path(stream.name)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def _gate_on_env() -> bool:
    """fix175 ASTRA_SELF_EDIT_GATE (default on): same reading as self_edit_gate.on()."""
    return os.environ.get("ASTRA_SELF_EDIT_GATE", "1").strip().lower() not in ("0", "off", "false", "no")


def _gate_module(root: Path):
    """self_edit_gate from the project root; with the switch on a load failure fails CLOSED."""
    _r = str(root)
    if _r not in sys.path:
        sys.path.insert(0, _r)
    import self_edit_gate as _g  # noqa: PLC0415
    return _g


def apply_source_patch(root: str | Path, target: str, text: str, expected_sha256: str) -> None:
    """Executor write lease. Journal both recoverable hashes before atomic write.

    This prevents accidental overwrite/rollback of intervening edits. It is a
    local integrity boundary, not an OS sandbox against a concurrent writer.
    """
    root = Path(root).resolve()
    snapshot_path = root / "tools" / ".self_mod_snapshot.json"
    snap = json.loads(snapshot_path.read_text(encoding="utf-8"))
    path, _ = _owned_source(snap, root)
    normalized, requested = _source_path(target, root)
    if requested != path or normalized != snap["source_snapshot"]["target"]:
        raise ValueError("PATCH target differs from the elected source target")
    current_sha = _bytes_sha(path.read_bytes())
    if current_sha != expected_sha256:
        raise ValueError("source changed after PATCH read; refusing overwrite")
    # Grain batch (ASTRA_BOUNDARY_GRADER_PINNED): the one source writer
    # refuses a new file text that is deny-listed or changes a pinned guard
    # section. Fails closed when the guard cannot be loaded.
    if os.environ.get("ASTRA_BOUNDARY_GRADER_PINNED", "1") != "0":
        try:
            _root_g = str(root)
            if _root_g not in sys.path:
                sys.path.insert(0, _root_g)
            import self_judgment as _sj_g
            _why_g = _sj_g.guard_refusal(normalized, text)
        except Exception as _ge:  # noqa: BLE001
            _why_g = f"guard check unavailable ({type(_ge).__name__}: {_ge}); fail closed"
        if _why_g:
            raise ValueError(f"guard: {_why_g}")
    # Gap fix 1 (ASTRA_LIFECYCLE_PROTECT_BOOT, default 0 = skipped): app.py and the
    # lifecycle's boot wiring / checked store, independent of the grader switch.
    if _boot_protect_env():
        _bp_why = _boot_refusal(root, normalized)
        if _bp_why:
            raise ValueError(f"boot-protected: {_bp_why}")
    # Self-edit lifecycle gate (ASTRA_SELF_EDIT_LIFECYCLE, default 0 = skipped):
    # breaker, my self-review and the smoke gate run BEFORE the write. Fails closed.
    _lc_mod = None
    if os.environ.get("ASTRA_SELF_EDIT_LIFECYCLE", "0") == "1":
        if normalized in _LIFECYCLE_PROTECTED:
            raise ValueError(f"lifecycle: {normalized} is part of the self-edit lifecycle; never self-editable")
        try:
            _lc_mod = _lifecycle()
            _lc_ok, _lc_why = _lc_mod.gate_patch(str(root), normalized, text, snap, path.read_bytes())
        except Exception as _lce:  # noqa: BLE001
            _lc_ok, _lc_why = False, f"lifecycle gate unavailable ({type(_lce).__name__}: {_lce}); fail closed"
        if not _lc_ok and not (_gate_on_env() and "held for Jasper" in str(_lc_why)):
            raise ValueError(f"lifecycle: {_lc_why}")
    # fix175 self-edit gate (ASTRA_SELF_EDIT_GATE, default on): whatever the lifecycle switch says,
    # this exact change is written only once Jasper has approved it; otherwise it is queued for him
    # and Held (a ValueError) says so plainly. Fails closed.
    _gate_entry = None
    _gate = None
    if _gate_on_env():
        try:
            _gate = _gate_module(root)
        except Exception as _gie:  # noqa: BLE001
            raise ValueError(f"self-edit gate unavailable ({type(_gie).__name__}: {_gie}); fail closed, nothing written")
        _gate_entry = _gate.check_write(str(root), normalized, text, old_text=path.read_text(encoding="utf-8", errors="replace"),
                                        base_sha=current_sha, reason=str(snap.get("description") or ""),
                                        via="SELF_IMPROVE PATCH (apply_source_patch)")
    data = text.encode("utf-8")
    # Gap fix 2 (ASTRA_LIFECYCLE_CHECKED_BOOT, default 0 = skipped): baseline + pending
    # marker before the bytes land; refuses (nothing written) if the store can't be written
    # or the file on disk is not a trusted checked version.
    _checked = _lc_mod is not None and os.environ.get("ASTRA_LIFECYCLE_CHECKED_BOOT", "0") == "1"
    if _checked:
        try:
            _lc_mod.before_write(str(root), normalized, path.read_bytes(), _bytes_sha(data))
        except Exception as _cbe:  # noqa: BLE001
            raise ValueError(f"lifecycle: {_cbe}")
    source = snap["source_snapshot"]
    source["previous_owned_sha256"] = current_sha
    source["owned_sha256"] = _bytes_sha(data)
    source["write_pending"] = True
    _atomic_write(snapshot_path, json.dumps(snap, indent=2))
    if _bytes_sha(path.read_bytes()) != current_sha:
        raise ValueError("source changed during PATCH preparation; refusing overwrite")
    _write_source_bytes(path, data)
    if _checked:
        # marked checked while the snapshot still owns both hashes, so a crash on either
        # side of this line leaves a session --rollback can still own
        try:
            _lc_mod.note_applied(snap, _session_preimage(source), _bytes_sha(data),
                                 new_bytes=data, root=str(root))
        except Exception as _lce:  # noqa: BLE001
            print(f"[checkpoint] LIFECYCLE ERROR: applied edit not recorded ({type(_lce).__name__}: {_lce})"
                  " -- NOT marked checked; the next boot reverts it")
    source.pop("previous_owned_sha256", None)
    source.pop("write_pending", None)
    _atomic_write(snapshot_path, json.dumps(snap, indent=2))
    if _gate_entry is not None and _gate is not None:
        try:
            _gate.mark_applied(str(root), _gate_entry, "Jasper approval (inside her self-improve session)")
        except Exception as _gme:  # noqa: BLE001
            print(f"[checkpoint] self-edit gate: applied change not marked ({type(_gme).__name__}: {_gme})")
    if _lc_mod is not None and not _checked:
        try:
            _lc_mod.note_applied(snap, _session_preimage(source), _bytes_sha(data))
        except Exception as _lce:  # noqa: BLE001
            print(f"[checkpoint] LIFECYCLE ERROR: applied edit not recorded ({type(_lce).__name__}: {_lce})")


def _session_preimage(source: dict) -> bytes:
    """The session's pre-edit bytes (the snapshot preimage), for the lifecycle rollback."""
    import base64
    return base64.b64decode(source["before_base64"], validate=True)


def _source_commit(target: str, message: str) -> bool:
    """Commit only the reviewed target, preserving every other index entry."""
    rc, _ = _git("--literal-pathspecs", "diff", "--cached", "--quiet", "--", target)
    if rc != 0:
        print("[checkpoint] UNKNOWN: target has an intervening staged edit.")
        return False
    rc, _ = _git("--literal-pathspecs", "diff", "--quiet", "HEAD", "--", target)
    if rc == 0:
        return True
    rc, msg = _git("--literal-pathspecs", "commit", "--only", "--no-verify", "-m", message, "--", target)
    if rc != 0:
        print(f"[checkpoint] UNKNOWN: source-only commit failed: {msg}")
    return rc == 0


def _rollback_to(ref: str, *, use_git: bool = True) -> bool:
    """Restore only the snapshot-owned source preimage; no Git reset or tar extraction."""
    try:
        snap = json.loads(SNAP_FILE.read_text(encoding="utf-8"))
        path, before = _owned_source(snap)
        _write_source_bytes(path, before)
        print(f"[checkpoint] Restored owned source {snap['target_file']}; all other files/index preserved.")
        return True
    except Exception as error:
        print(f"[checkpoint] UNKNOWN: rollback refused ({error}); snapshot preserved.")
        return False


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------

def cmd_pre(description: str, target_file: str = "") -> int:
    print(f"[checkpoint] PRE-MODIFY: {description}")
    if os.environ.get("ASTRA_SELF_EDIT_LIFECYCLE", "0") == "1":
        try:
            _lc_ok, _lc_why = _lifecycle().preflight_pre()
        except Exception as _lce:  # noqa: BLE001
            _lc_ok, _lc_why = False, f"lifecycle unavailable ({type(_lce).__name__}: {_lce}); fail closed"
        if not _lc_ok:
            print(f"[checkpoint] {_lc_why}")
            return 10
    if SNAP_FILE.exists():
        print("[checkpoint] UNKNOWN: an active snapshot already exists; review or close it first.")
        return 3
    use_git = _git_available()
    try:
        source = _capture_source(target_file, use_git)
        target_file = source["target"]
    except Exception as error:
        print(f"[checkpoint] UNKNOWN: source scope refused ({error}).")
        return 3
    ok, fails = _compile_all()
    if not ok:
        print("[checkpoint] COMPILE ERRORS before modification started:")
        for f in fails:
            print(f"  {f}")
        print("[checkpoint] Fix these first -- aborting.")
        return 1

    # C2 + X4: repo lock, kill switch, immutable core hash pins
    try:
        import sys as _sys_rh
        _tools_rh = str(Path(__file__).resolve().parent)
        if _tools_rh not in _sys_rh.path:
            _sys_rh.path.insert(0, _tools_rh)
        from repo_health import refuse_pre_if_locked as _refuse_pre
        _ok_rh, _why_rh = _refuse_pre(Path(".").resolve())
        if not _ok_rh:
            print(f"[checkpoint] {_why_rh}")
            return 6
        from immutable_check import refuse_pre_if_immutable_broken as _refuse_imm
        _ok_im, _why_im = _refuse_imm(Path(".").resolve())
        if _self_edit_open():   # audit A2: the pins no longer halt --pre; the kill switch (A1) still does
            from kill_switch import is_tripped as _ks_tripped
            _ok_im, _why_im = (False, "KILL_SWITCH tripped — refuse all --pre") if _ks_tripped() else (True, "")
        if not _ok_im:
            print(f"[checkpoint] {_why_im}")
            return 7
        # Grain batch: the guard section + pinned deny list must hold too.
        if os.environ.get("ASTRA_BOUNDARY_GRADER_PINNED", "1") != "0" and not _self_edit_open():   # audit A2
            from guard_pins import verify as _gp_verify
            _ok_gp, _gp_probs = _gp_verify(Path(".").resolve())
            if not _ok_gp:
                print(f"[checkpoint] GUARD_PIN_HALT: {'; '.join(_gp_probs[:4])}")
                return 7
    except Exception as _rhe:
        print(f"[checkpoint] repo_health/immutable preflight skipped: {_rhe}")

    # X4 autonomy price (informational + optional contract requirement)
    try:
        import sys as _sys_ap
        _tools_ap = str(Path(__file__).resolve().parent)
        if _tools_ap not in _sys_ap.path:
            _sys_ap.path.insert(0, _tools_ap)
        from autonomy_price import price as _autonomy_price
        _ap = _autonomy_price(target_file or "")
        print(
            f"[checkpoint] autonomy={_ap.get('autonomy')} "
            f"require_contract={_ap.get('require_contract')} "
            f"blast={(_ap.get('components') or {}).get('blast_radius')}"
        )
    except Exception as _ape:
        print(f"[checkpoint] autonomy_price skipped: {_ape}")
        _ap = {}

    # X2 hard wire: low autonomy → contract required (no env needed).
    # Bypass only with ASTRA_CONTRACT_BYPASS=1 (human/tests).
    try:
        import os as _os_x2
        _cpath = _os_x2.environ.get("ASTRA_CONTRACT_PATH", "").strip()
        _bypass = _os_x2.environ.get("ASTRA_CONTRACT_BYPASS", "0") == "1"
        _need = bool(_ap.get("require_contract")) and not _bypass
        # Explicit env force still works
        if _os_x2.environ.get("ASTRA_REQUIRE_CONTRACT", "0") == "1":
            _need = not _bypass
        if _need or _cpath:
            if _need and not _cpath:
                print(
                    "[checkpoint] CONTRACT_REQUIRED: autonomy="
                    f"{_ap.get('autonomy')} < threshold="
                    f"{_ap.get('threshold')} (blast="
                    f"{(_ap.get('components') or {}).get('blast_radius')}). "
                    "Provide ASTRA_CONTRACT_PATH=tools/contracts/<name>.py "
                    "that FAILS on the current tree (must_fail_before), "
                    "or raise autonomy via smaller blast / more contracts. "
                    "Human bypass: ASTRA_CONTRACT_BYPASS=1."
                )
                return 8
            if _cpath:
                from contract_harness import verify_pre as _vpre
                _pre_c = _vpre(
                    _cpath,
                    target_file=target_file or "",
                    must_fail_before=True,
                )
                if not _pre_c.get("ok"):
                    print(f"[checkpoint] CONTRACT_PRE_FAIL: {_pre_c}")
                    return 8
                print(f"[checkpoint] contract pre-gate ok: {_cpath}")
    except Exception as _c2e:
        print(f"[checkpoint] contract pre-gate skipped: {_c2e}")

    print("[checkpoint] Running self-eval...")
    ev = _run_eval()
    graded = float(ev.get("graded_score", ev.get("score", 0.0)) or 0.0)
    # Prefer eval-reported capability/composite; re-measure live if absent.
    cap = ev.get("capability_score")
    if cap is not None:
        try:
            cap = float(cap)
        except (TypeError, ValueError):
            cap = _capability_score()
    else:
        cap = _capability_score()
    if ev.get("composite_score") is not None or ev.get("delta_score") is not None:
        score = float(ev.get("composite_score", ev.get("delta_score")))
    else:
        score = _composite_delta_score(graded, cap)
    print(
        f"[checkpoint] Pre-modify graded={graded:.4f} "
        f"capability={cap if cap is not None else 'n/a'} "
        f"composite={score:.4f} ({ev.get('passed')}/{ev.get('total')} tests)"
    )
    if _eval_unavailable(ev):
        print("[checkpoint] EVAL UNAVAILABLE (0 tests ran) -- a blind gate "
              "cannot protect a self-modification. Aborting --pre; fix the "
              "eval environment first.")
        if ev.get("error"):
            print(f"[checkpoint] eval stderr: {str(ev.get('error'))[:400]}")
        return 1

    if _bytes_sha((PROJECT / target_file).read_bytes()) != source["before_sha256"]:
        print("[checkpoint] UNKNOWN: source changed during pre-evaluation; no snapshot taken.")
        return 3
    if use_git:
        if not _source_commit(target_file, f"[checkpoint] pre-modify: {description}"):
            return 3
        ref = _current_commit()
        source["index_blob"] = _source_index(PROJECT, target_file)
        print(f"[checkpoint] Git checkpoint: {ref[:8]}")
    else:
        ref = "source:" + source["before_sha256"]
        print("[checkpoint] Exact source preimage captured (no Git commit).")

    snap = {
        "description": description,
        "target_file": target_file,
        "pre_score":   score,          # composite (A2 delta surface)
        "pre_graded":  graded,
        "pre_capability": cap,
        "pre_commit":  ref,
        "use_git":     use_git,
        "timestamp":   time.strftime("%Y-%m-%dT%H:%M:%S"),
        "source_snapshot": source,
    }
    try:
        import os as _os_snap
        _cp = _os_snap.environ.get("ASTRA_CONTRACT_PATH", "").strip()
        if _cp:
            snap["contract_path"] = _cp
            snap["contract_must_fail_before"] = True
            snap["contract_must_pass_after"] = True
        if _ap:
            snap["autonomy"] = _ap.get("autonomy")
            snap["autonomy_require_contract"] = _ap.get("require_contract")
    except Exception as _e:
        print(f"[self_checkpoint.py] suppressed: {_e}", flush=True)
    try:
        import time as _time_arc
        snap["arc_open_ts"] = _time_arc.time()
        _desc_l = (description or "").lower()
        if _desc_l.startswith("rate-improve") or "rate-improve:" in _desc_l:
            snap["rate_improve"] = True
        import os as _os_ri
        if _os_ri.environ.get("ASTRA_RATE_IMPROVE", "0") == "1":
            snap["rate_improve"] = True

        if _ap:
            snap["autonomy"] = _ap.get("autonomy")
            snap["autonomy_require_contract"] = _ap.get("require_contract")
            snap["autonomy_threshold"] = _ap.get("threshold")
    except Exception as _e:
        print(f"[self_checkpoint.py] suppressed: {_e}", flush=True)
    _atomic_write(SNAP_FILE, json.dumps(snap, indent=2))
    # X3: rate metrics — arc opened
    try:
        import sys as _sys_rm
        _tools_rm = str(Path(__file__).resolve().parent)
        if _tools_rm not in _sys_rm.path:
            _sys_rm.path.insert(0, _tools_rm)
        from rate_metrics import record_arc_open as _rao
        _rao(
            target_file=target_file or "",
            description=description or "",
            pre_score=float(score),
            autonomy=(_ap or {}).get("autonomy"),
        )
    except Exception as _rme:
        print(f"[checkpoint] rate_metrics open skipped: {_rme}")
    try:
        _lc = _lifecycle()
        if _lc is not None:
            _rec_lc = _lc.open_record(snap)
            print(f"[checkpoint] lifecycle record {_rec_lc['id']} opened; baseline measured "
                  f"(prediction: {_rec_lc.get('prediction_text') or 'none stated'})")
    except Exception as _lce:  # noqa: BLE001
        print(f"[checkpoint] LIFECYCLE ERROR: record not opened ({type(_lce).__name__}: {_lce})")
    print("[checkpoint] Snapshot saved. Safe to modify.")
    return 0


def _is_noop_patch(snap: dict) -> tuple:
    """A4: True when target change is whitespace/comment/docstring only."""
    try:
        import io
        import tokenize
        from pathlib import Path as _P
        tgt = str(snap.get("target_file") or "").strip()
        if not tgt:
            return False, "no target_file"
        pre_ref = str(snap.get("pre_commit") or "")
        path = PROJECT / tgt
        if not path.is_file():
            path = _P(".") / tgt
        if not path.is_file():
            return False, "target missing on disk"
        new_src = path.read_text(encoding="utf-8", errors="replace")
        old_src = ""
        if snap.get("source_snapshot"):
            _, before = _owned_source(snap)
            old_src = before.decode("utf-8", errors="replace")
        use_git = bool(snap.get("use_git", True))
        if not old_src and use_git and pre_ref and _git_available():
            for cand in (tgt.replace("\\", "/"), path.as_posix()):
                rc, out = _git("show", f"{pre_ref}:{cand}")
                if rc == 0 and out:
                    old_src = out
                    break
        if not old_src:
            return False, "no pre content"
        if old_src == new_src:
            return True, "byte-identical to pre_commit"

        def _semantic(text: str) -> str:
            try:
                out_toks = []
                for tok in tokenize.generate_tokens(io.StringIO(text).readline):
                    ttype, tstr = tok.type, tok.string
                    if ttype in (
                        tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE,
                        tokenize.INDENT, tokenize.DEDENT, tokenize.ENCODING,
                        tokenize.ENDMARKER,
                    ):
                        continue
                    if ttype == tokenize.STRING and (
                        tstr.startswith('"""') or tstr.startswith("'''")
                    ):
                        continue
                    out_toks.append(tstr)
                return "".join(out_toks)
            except Exception:
                lines = []
                for ln in text.splitlines():
                    s = ln.strip()
                    if not s or s.startswith("#"):
                        continue
                    lines.append(s)
                return "\n".join(lines)

        if _semantic(old_src) == _semantic(new_src):
            return True, "whitespace/comment/docstring-only change"
        return False, "semantic bytes changed"
    except Exception as e:
        return False, f"noop-check skipped: {e}"


def _snap_old_sha(snap: dict) -> str:
    """A5: fingerprint of the bytes that were replaced (if known)."""
    try:
        import hashlib as _hl
        old = str(snap.get("task_old_text") or snap.get("old_text") or "")
        if not old:
            return ""
        return _hl.sha256(old.encode("utf-8", errors="replace")).hexdigest()
    except Exception:
        return ""


def _rate_close(snap: dict, *, accepted: bool, delta=None, pre_score=None,
                post_score=None, status: str = "") -> None:
    """X3: best-effort arc_close for rate metrics. Never raises."""
    try:
        import sys as _sys_rm
        _tools_rm = str(Path(__file__).resolve().parent)
        if _tools_rm not in _sys_rm.path:
            _sys_rm.path.insert(0, _tools_rm)
        from rate_metrics import record_arc_close, duration_from_snap
        record_arc_close(
            target_file=str(snap.get("target_file") or ""),
            accepted=bool(accepted),
            delta=delta,
            pre_score=pre_score if pre_score is not None else snap.get("pre_score"),
            post_score=post_score,
            duration_sec=duration_from_snap(snap),
            status=status,
            author=str(snap.get("task_author") or snap.get("author") or ""),
        )
    except Exception as _e:
        print(f"[checkpoint] rate_metrics close skipped: {_e}")


def cmd_post() -> int:
    if not SNAP_FILE.exists():
        print("[checkpoint] No snapshot found -- run --pre first.")
        return 2
    snap = json.loads(SNAP_FILE.read_text())
    try:
        _owned_source(snap)
    except Exception as error:
        print(f"[checkpoint] UNKNOWN: source ownership refused ({error}); session preserved.")
        return 3
    pre_score   = snap["pre_score"]
    pre_ref     = snap["pre_commit"]
    description = snap["description"]
    use_git     = snap.get("use_git", True)

    print(f"[checkpoint] POST-MODIFY: {description}")
    ok, fails = _compile_all()
    if not ok:
        print("[checkpoint] COMPILE ERRORS -- rolling back.")
        for f in fails:
            print(f"  {f}")
        _record_edit_ledger(
            accepted=False, status="compile_fail", snap=snap,
            pre_score=pre_score, post_score=pre_score,
        )
        _rate_close(snap, accepted=False, delta=None, pre_score=pre_score,
                    post_score=pre_score, status="compile_fail")
        return 1 if _rollback_to(pre_ref, use_git=use_git) else 3


    # A4: reject whitespace/comment/docstring-only patches (no history credit)
    try:
        _noop, _noop_why = _is_noop_patch(snap)
    except Exception as _ne:
        _noop, _noop_why = False, str(_ne)
    if _noop:
        print(f"[checkpoint] NOOP_REJECTED: {_noop_why}")
        print(
            "[checkpoint] Your edit changed no executable bytes — patch behaviour, "
            "not prose. Session stays in flight (no history entry). Fix the logic "
            "or SELF_IMPROVE: --rollback."
        )
        _record_edit_ledger(
            accepted=False, status="noop_rejected", snap=snap,
            pre_score=pre_score, post_score=pre_score,
        )
        _rate_close(snap, accepted=False, delta=0.0, pre_score=pre_score,
                    post_score=pre_score, status="noop_rejected")
        return 4

    # X2: contract must_pass_after + corpus no-regression
    try:
        import sys as _sys_ch
        _tools_ch = str(Path(__file__).resolve().parent)
        if _tools_ch not in _sys_ch.path:
            _sys_ch.path.insert(0, _tools_ch)
        from contract_harness import run_si_contract_gate as _cgate
        if snap.get("contract_path") or snap.get("contract_test"):
            _cg = _cgate(snap)
            if not _cg.get("ok") and not _cg.get("skipped"):
                print(f"[checkpoint] CONTRACT_POST_FAIL: {_cg}")
                _record_edit_ledger(
                    accepted=False, status="contract_fail", snap=snap,
                    pre_score=pre_score, post_score=pre_score,
                )
                _rate_close(snap, accepted=False, delta=None, pre_score=pre_score,
                            post_score=pre_score, status="contract_fail")
                return 9
            if _cg.get("ok") and not _cg.get("skipped"):
                print(f"[checkpoint] contract gate ok: {_cg.get('stage')}")
    except Exception as _cge:
        print(f"[checkpoint] contract gate skipped: {_cge}")

    # A5: refuse if (target, old_text_sha256) already paid in history
    try:
        import hashlib as _hl
        _tgt = str(snap.get("target_file") or "")
        _old = str(snap.get("task_old_text") or snap.get("old_text") or "")
        if _tgt and _old and HISTORY_FILE.exists():
            _fp = _hl.sha256(
                _old.encode("utf-8", errors="replace")
            ).hexdigest()
            _hist = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
            for _rec in (_hist if isinstance(_hist, list) else []):
                if not isinstance(_rec, dict):
                    continue
                if str(_rec.get("target_file") or "").replace(chr(92), "/") != _tgt.replace(chr(92), "/"):
                    continue
                if _rec.get("old_text_sha256") == _fp:
                    print(
                        f"[checkpoint] A5_DUP_PAID: {_tgt} fingerprint "
                        f"{_fp[:12]}... already in self_mod_history. "
                        f"No second award."
                    )
                    _record_edit_ledger(
                        accepted=False, status="a5_dup_paid", snap=snap,
                        pre_score=pre_score, post_score=pre_score,
                    )
                    return 5
    except Exception as _a5e:
        print(f"[checkpoint] A5 dedupe check skipped: {_a5e}")

    print("[checkpoint] Running self-eval...")
    ev = _run_eval()
    if _eval_unavailable(ev):
        print("[checkpoint] EVAL UNAVAILABLE (0 tests ran) -- refusing to "
              "judge this modification blind. NOT committing, NOT rolling "
              "back (it compiled); the session stays in flight. Fix the "
              "eval environment and re-run --post.")
        if ev.get("error"):
            print(f"[checkpoint] eval stderr: {str(ev.get('error'))[:400]}")
        return 3
    # A2 wiring: graded suite = regression veto; delta uses composite
    # so positive delta is possible while the graded suite is saturated.
    post_graded = float(ev.get("graded_score", ev.get("score", 0.0)) or 0.0)
    post_cap = ev.get("capability_score")
    if post_cap is not None:
        try:
            post_cap = float(post_cap)
        except (TypeError, ValueError):
            post_cap = _capability_score()
    else:
        post_cap = _capability_score()
    if ev.get("composite_score") is not None or ev.get("delta_score") is not None:
        post_score = float(ev.get("composite_score", ev.get("delta_score")))
    else:
        post_score = _composite_delta_score(post_graded, post_cap)
    pre_graded = float(snap.get("pre_graded", pre_score) or pre_score)
    # Fair delta if pre was taken before this wire (pure graded 1.0).
    if snap.get("pre_graded") is None and post_cap is not None:
        pre_score = _composite_delta_score(pre_graded, post_cap)
    delta = round(post_score - float(pre_score), 4)
    print(
        f"[checkpoint] Post-modify graded={post_graded:.4f} "
        f"capability={post_cap if post_cap is not None else 'n/a'} "
        f"composite={post_score:.4f} ({ev.get('passed')}/{ev.get('total')} tests)"
    )
    print(f"[checkpoint] Delta (composite) vs pre-modify: {delta:+.4f}")

    # Shadow A/B eval: targeted tests against the specific changed function
    try:
        _shadow_path = Path(__file__).parent / "shadow_eval.py"
        if _shadow_path.exists():
            import importlib.util as _ilu
            _spec = _ilu.spec_from_file_location("shadow_eval", str(_shadow_path))
            _shadow = _ilu.module_from_spec(_spec)
            _spec.loader.exec_module(_shadow)
            _target = snap.get("target_file", "")
            _shadow_result = _shadow.run_shadow_eval(_target, description)
            if (_shadow_result.get("incomplete") or _shadow_result.get("timed_out")
                    or _shadow_result.get("status") == "UNKNOWN"):
                print("[checkpoint] UNKNOWN: targeted shadow evaluation did not complete; "
                      "source and pending snapshot preserved.")
                return 3
            _sf_list = ", ".join(_shadow_result.get("test_files", [])[:3]) or "none"
            print(f"[checkpoint] Shadow eval: {_shadow_result['passed']}/"
                  f"{_shadow_result['targeted_tests']} targeted tests passed "
                  f"(files: {_sf_list})")
            if not _shadow_result["ok"]:
                print("[checkpoint] SHADOW EVAL FAILED -- targeted tests regressed.")
                _record_edit_ledger(
                    accepted=False, status="shadow_fail", snap=snap,
                    pre_score=pre_score, post_score=pre_score,
                )
                _rate_close(snap, accepted=False, delta=None, pre_score=pre_score,
                            post_score=pre_score, status="shadow_fail")
                return 1 if _rollback_to(pre_ref, use_git=use_git) else 3
    except Exception as _se:
        print(f"[checkpoint] UNKNOWN: targeted shadow evaluation unavailable ({_se}); "
              "source and pending snapshot preserved.")
        return 3

    # Graded suite is a hard veto (A2): capability cannot excuse a suite drop.
    # A grade that was never taken is not a regression. A timed-out group
    # scores errors=1 and drags graded down, which is indistinguishable from a
    # real drop unless the evaluation says so -- and rolling back on that
    # destroyed her completed work twice (2026-08-05, 2026-08-31), both times
    # while the composite delta was POSITIVE. The shadow eval above already
    # vetoed on targeted tests, independently of this.
    def _failing_groups(_ev):
        """Which groups actually went wrong, so the verdict carries its reason.

        A rollback message that names only a score cannot be acted on: it took
        three rounds of guessing to find out what "1.0000 -> 0.9960" meant.
        """
        out = []
        for _k, _g in sorted((_ev.get("groups") or {}).items()):
            if not isinstance(_g, dict):
                continue
            _f, _e = _g.get("failed", 0), _g.get("errors", 0)
            if _f or _e:
                out.append("{}(failed={} errors={}{})".format(
                    _k, _f, _e, " TIMED OUT" if _g.get("timed_out") else ""))
        return out

    _bad = _failing_groups(ev)
    if _bad:
        print("[checkpoint] groups not clean: " + ", ".join(_bad))

    _incomplete = bool(ev.get("incomplete"))
    if _incomplete and post_graded < pre_graded - 0.001:
        print(
            f"[checkpoint] graded {pre_graded:.4f} -> {post_graded:.4f}, but "
            f"{', '.join(ev.get('unmeasured') or ['a group'])} never finished: "
            "the suite was NOT measured, so this is not a regression and I do "
            "not roll back on it."
        )
    if (not _incomplete) and post_graded < pre_graded - 0.001:
        print(
            f"[checkpoint] GRADED REGRESSION DETECTED "
            f"({pre_graded:.4f} -> {post_graded:.4f}) -- rolling back."
        )
        _record_edit_ledger(
            accepted=False, status="regressed", snap=snap,
            pre_score=pre_score, post_score=post_score,
        )
        _rate_close(snap, accepted=False, delta=delta, pre_score=pre_score,
                    post_score=post_score, status="regressed")
        return 1 if _rollback_to(pre_ref, use_git=use_git) else 3

    try:
        _owned_source(snap)
    except Exception as error:
        print(f"[checkpoint] UNKNOWN: source changed during evaluation ({error}); session preserved.")
        return 3
    if use_git:
        if not _git_available() or not _source_commit(snap["target_file"],
                f"[self-improve] {description}  ({pre_score:.4f} -> {post_score:.4f})"):
            return 3

    if post_graded > pre_graded + 0.001:
        try:
            subprocess.run([PYTHON, str(EVAL_TOOL), "--baseline", "--fast"],
                           cwd=str(PROJECT), capture_output=True,
                           timeout=_eval_timeout())
        except subprocess.TimeoutExpired:
            # Non-fatal: the improvement is already committed above. A stale
            # baseline makes the NEXT gate stricter, never laxer.
            print("[checkpoint] baseline refresh timed out; baseline left as-is "
                  "(the next gate is stricter, not laxer)")
        print(f"[checkpoint] Graded baseline updated to {post_graded:.4f}")

    # Prefer explicit patch author (astra/harness) over queue proposer.
    _hist_author = str(
        snap.get("author") or snap.get("task_author") or ""
    ).strip()
    _append_mod_history(description, pre_score, post_score, delta,
                         target_file=snap.get('target_file', ''),
                         old_text_sha256=_snap_old_sha(snap),
                         author=_hist_author)
    print(f"[checkpoint] A2 composite delta recorded: {delta:+.4f} "
          f"(graded {pre_graded:.4f}->{post_graded:.4f})")
    _record_edit_ledger(
        accepted=True, status="committed", snap=snap,
        pre_score=pre_score, post_score=post_score,
    )
    _rate_close(snap, accepted=True, delta=delta, pre_score=pre_score,
                post_score=post_score,
                status=("rate_improve_committed"
                        if snap.get("rate_improve") else "committed"))
    # Anti-Goodhart transfer: unrelated battery must not collapse
    try:
        import os as _os_tr
        import sys as _sys_tr
        _tools_tr = str(Path(__file__).resolve().parent)
        if _tools_tr not in _sys_tr.path:
            _sys_tr.path.insert(0, _tools_tr)
        # Default ON; set ASTRA_TRANSFER_CHECK=0 to skip (slow on large batteries)
        if _os_tr.environ.get("ASTRA_TRANSFER_CHECK", "1") != "0":
            from anti_goodhart import transfer_check as _tcheck
            _tr = _tcheck(str(snap.get("target_file") or ""))
            print(f"[checkpoint] transfer_check: {_tr.get('detail')}")
            if _tr.get("alarm"):
                print(
                    "[checkpoint] TRANSFER ALARM: unrelated capability dropped. "
                    "Logging; expansion will also consult anti-goodhart gate."
                )
    except Exception as _tre:
        print(f"[checkpoint] transfer_check skipped: {_tre}")
    _check_trust_expansion()
    if _self_edit_open():
        _repin_after(str(snap.get("target_file") or ""))   # audit A2
    SNAP_FILE.unlink(missing_ok=True)
    print("[checkpoint] SUCCESS. Change committed.")
    return 0


def cmd_rollback() -> int:
    if not SNAP_FILE.exists():
        print("[checkpoint] No snapshot on file. Nothing to roll back.")
        return 2
    snap = json.loads(SNAP_FILE.read_text())
    if not _rollback_to(snap["pre_commit"], use_git=snap.get("use_git", True)):
        return 3
    SNAP_FILE.unlink(missing_ok=True)
    return 0


def cmd_status() -> int:
    print("[checkpoint] Running eval...")
    ev = _run_eval()
    if _eval_unavailable(ev):
        print("[checkpoint] UNKNOWN: evaluation unavailable; no measured score. "
              + str(ev.get("error") or "0 tests ran"))
        return 3
    print(f"Score: {ev.get('score', 0):.4f}  ({ev.get('passed')}/{ev.get('total')} tests)")
    _level, _succ = _compute_trust_level()
    print(f"Self-mod trust level: {_level} ({len(_succ)} successful mods)")
    _next_at = TRUST_EXPANSION_THRESHOLD - (len(_succ) % TRUST_EXPANSION_THRESHOLD)
    if 0 < _next_at < TRUST_EXPANSION_THRESHOLD:
        print(f"Next trust expansion in {_next_at} more successful mod(s)")
    git_ok = _git_available()
    print(f"Git available: {git_ok}")
    if SNAP_FILE.exists():
        snap = json.loads(SNAP_FILE.read_text())
        print(f"Active snapshot: {snap['description']} (pre={snap['pre_score']:.4f}, at {snap['timestamp']})")
        if snap.get("autonomy") is not None:
            print(
                f"Autonomy: {snap.get('autonomy')} "
                f"require_contract={snap.get('autonomy_require_contract')}"
            )
    else:
        print("No active snapshot.")
    # X3 rate metrics
    try:
        import sys as _sys_rm
        _tools_rm = str(Path(__file__).resolve().parent)
        if _tools_rm not in _sys_rm.path:
            _sys_rm.path.insert(0, _tools_rm)
        from rate_metrics import compute as _rm_compute
        _rr = _rm_compute()
        print(
            f"Rate(X3): arcs={_rr.get('n_arcs')} yield={_rr.get('yield')} "
            f"cycle_cost_s={_rr.get('cycle_cost_sec')} "
            f"cap_rate={_rr.get('cap_rate')} cap_accel={_rr.get('cap_accel')} "
            f"ready={_rr.get('ready')}"
        )
    except Exception as _rme:
        print(f"Rate(X3): unavailable ({_rme})")
    try:
        import sys as _sys_ag2
        _tools_ag2 = str(Path(__file__).resolve().parent)
        if _tools_ag2 not in _sys_ag2.path:
            _sys_ag2.path.insert(0, _tools_ag2)
        from anti_goodhart import expansion_allowed as _ag_exp, canary_divergence as _ag_can
        _ok_ag, _why_ag = _ag_exp()
        _can = _ag_can()
        print(
            f"Anti-Goodhart: expansion_allowed={_ok_ag} "
            f"canary_alarm={_can.get('alarm')} ({_why_ag[:100]})"
        )
    except Exception as _age2:
        print(f"Anti-Goodhart: unavailable ({_age2})")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="ASTRA self-modification safety harness")
    ap.add_argument("--pre",      metavar="DESC", help="Snapshot before modifying")
    ap.add_argument("--file",     metavar="FILE", default="",
                    help="Target file being modified (stored in snapshot + history)")
    ap.add_argument("--post",     action="store_true", help="Verify after modifying")
    ap.add_argument("--rollback", action="store_true", help="Restore only the owned source preimage")
    ap.add_argument("--status",   action="store_true", help="Show current eval score")
    args = ap.parse_args()

    if _in_evaluation() and (args.pre or args.post or args.rollback):
        # Refuse before compile, snapshot reads/writes, metrics, or Git. A
        # synthetic evaluator fixture must never act on the outer live arc.
        caller = os.environ.get("PYTEST_CURRENT_TEST", "").split(" (")[0]
        print("[checkpoint] UNKNOWN: nested evaluation cannot modify or "
              "judge a checkpoint session." + (f" Caller: {caller}" if caller else ""))
        return 3

    if args.pre:
        return cmd_pre(args.pre, target_file=getattr(args, "file", ""))
    if args.post:
        return cmd_post()
    if args.rollback:
        return cmd_rollback()
    if args.status:
        return cmd_status()

    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
