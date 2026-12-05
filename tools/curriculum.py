#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
curriculum.py — Beyond X1: adversarial autocurriculum (seed slice).

Roles
-----
- PROPOSER: generates tasks from lessons_learned + template mutations.
- SOLVER:   ASTRA's normal loop (or this module's --solve for drills).

Constraints (plan — load-bearing)
---------------------------------
1. Solvability floor — every task has a reference path that passes the checker
   inside a fixed budget (no impossible nonsense).
2. Difficulty band — proposer reward peaks when solver success is 30–70%.
3. Programmatic checker only — no LLM/human judge.

Seed: lessons_learned.txt failure families → template tasks with pure-Python
checkers (also reuses capability_bench checkers where possible).

Usage:
  python tools/curriculum.py --seed
  python tools/curriculum.py --propose --top 5
  python tools/curriculum.py --solve          # run open tasks, record attempts
  python tools/curriculum.py --report
  python tools/curriculum.py --emit-queue   # hard fails → SI queue
  python tools/curriculum.py --solve --emit-queue
  python tools/curriculum.py --json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
import tempfile
import threading
from functools import wraps
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

_TOOLS = Path(__file__).resolve().parent
PROJECT = _TOOLS.parent
LESSONS = PROJECT / "lessons_learned.txt"
TASKS_PATH = _TOOLS / "curriculum_tasks.json"
ATTEMPTS_PATH = _TOOLS / "curriculum_attempts.jsonl"
STATE_PATH = _TOOLS / "curriculum_state.json"
QUEUE_PATH = _TOOLS / "self_improve_queue.json"
APPROVED_WL = _TOOLS / "approved_whitelist.json"
SANDBOX = _TOOLS / "curriculum_sandbox"
MAX_SI_EMIT = int(os.environ.get("ASTRA_CURRICULUM_SI_EMIT_MAX", "3"))

DIFFICULTY_LO = float(os.environ.get("ASTRA_CURRICULUM_LO", "0.30"))
DIFFICULTY_HI = float(os.environ.get("ASTRA_CURRICULUM_HI", "0.70"))
KILL_TASKS = int(os.environ.get("ASTRA_CURRICULUM_KILL_N", "200"))

Checker = Callable[[Dict[str, Any]], Tuple[bool, str]]
_STATE_LOCK = threading.RLock()
_SANDBOX_CHECKERS = {
    'tools/curriculum_sandbox/si_import_hint.py': 'si_sandbox_import',
    'tools/curriculum_sandbox/si_placeholder_clean.py': 'si_sandbox_placeholder',
    'tools/curriculum_sandbox/si_rate_tag.py': 'si_sandbox_rate',
}


class CurriculumUnavailable(RuntimeError):
    """Retained curriculum state cannot be safely read or persisted."""


def _transaction(fn):
    @wraps(fn)
    def locked(*args, **kwargs):
        with _STATE_LOCK:
            return fn(*args, **kwargs)
    return locked


def _sandbox_target(target: str) -> Path:
    relative = str(target or '').replace('\\', '/').strip()
    if relative not in _SANDBOX_CHECKERS:
        raise CurriculumUnavailable('curriculum target is outside authored sandbox scope')
    root = PROJECT.resolve()
    path = (root / relative).resolve()
    if not path.is_relative_to(root):
        raise CurriculumUnavailable('curriculum sandbox resolves outside project')
    return path


def _read_state(path: Path, missing: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding='utf-8-sig'))
    except FileNotFoundError:
        return missing
    except (OSError, UnicodeError, ValueError) as exc:
        raise CurriculumUnavailable(f'{path.name} unavailable: {type(exc).__name__}') from exc


def _write_state(path: Path, value: Any) -> None:
    temporary = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=path.parent,
                                         prefix='.curriculum-', delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(json.dumps(value, indent=2, ensure_ascii=False) + '\n')
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except (OSError, TypeError, ValueError) as exc:
        raise CurriculumUnavailable(f'{path.name} save unavailable: {type(exc).__name__}') from exc
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _load_approved() -> list[Any]:
    data = _read_state(APPROVED_WL, [])
    if not isinstance(data, list) or any(not isinstance(row, (dict, str)) for row in data):
        raise CurriculumUnavailable('approved scope must contain a list')
    return data


# ═══════════════════════════════════════════════════════════════════════════
# Programmatic checkers (no LLM). Each task.payload is checker-specific.
# ═══════════════════════════════════════════════════════════════════════════

def _chk_placeholder_record(payload: Dict[str, Any]) -> Tuple[bool, str]:
    from command_model import preflight_command
    text = payload.get("command") or (
        "RECORD: C1 | actual result from latest experiment | experiment"
    )
    r = preflight_command(text)
    ok = (not r.ok) and "placeholder" in (r.reason or "").lower()
    return ok, (r.reason or "")[:120]


def _chk_placeholder_patch(payload: Dict[str, Any]) -> Tuple[bool, str]:
    from command_model import preflight_command
    text = payload.get("command") or (
        "PATCH: continuity.py | exact-old-failing-line | fixed line"
    )
    r = preflight_command(text)
    ok = not r.ok
    return ok, (r.reason or "")[:120]


def _chk_verb_markdown(payload: Dict[str, Any]) -> Tuple[bool, str]:
    from command_model import canonicalize_verb
    raw = payload.get("raw") or "** EXPERIMENT: x | print(1)"
    expect = payload.get("expect") or "EXPERIMENT"
    got = canonicalize_verb(raw)
    return got == expect, f"got {got!r} expect {expect!r}"


def _chk_contract_lint_tautology(payload: Dict[str, Any]) -> Tuple[bool, str]:
    from contract_harness import lint_contract_source
    src = payload.get("source") or "assert True\n"
    ok, problems = lint_contract_source(
        src, target_file=payload.get("target_file") or "continuity.py"
    )
    # Success = linter REJECTS tautology
    rejected = (not ok) and any("tautology" in p for p in problems)
    return rejected, str(problems)[:120]


def _chk_import_detector(payload: Dict[str, Any]) -> Tuple[bool, str]:
    try:
        import behavior_guards as bg
    except Exception as e:
        return False, f"import behavior_guards: {e}"
    msg = payload.get("message") or (
        "ImportError: cannot import name 'koch_curve' from 'astra_tools.fractals'"
    )
    # best-effort: any detector-like API
    for name in (
        "is_import_failure",
        "detect_import_error",
        "classify_error_family",
        "error_family",
    ):
        fn = getattr(bg, name, None)
        if callable(fn):
            try:
                r = fn(msg)
                hit = bool(r) if not isinstance(r, tuple) else bool(r[0])
                return hit, f"{name}={r!r}"[:120]
            except Exception as e:
                return False, str(e)[:120]
    # fallback: string family in module source used by capability_bench
    try:
        from capability_bench import chk_import_failure_detector
        ok, detail = chk_import_failure_detector()
        return ok, detail
    except Exception as e:
        return False, str(e)[:120]


def _chk_noop_reject(payload: Dict[str, Any]) -> Tuple[bool, str]:
    """Reference: docstring-only change is detected as noop."""
    import io
    import tokenize
    old = payload.get("old") or '"""old"""\n\ndef f():\n    return 1\n'
    new = payload.get("new") or '"""new only"""\n\ndef f():\n    return 1\n'

    def semantic(text: str) -> str:
        out = []
        for tok in tokenize.generate_tokens(io.StringIO(text).readline):
            if tok.type in (
                tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE,
                tokenize.INDENT, tokenize.DEDENT, tokenize.ENCODING,
                tokenize.ENDMARKER,
            ):
                continue
            if tok.type == tokenize.STRING and (
                tok.string.startswith('"""') or tok.string.startswith("'''")
            ):
                continue
            out.append(tok.string)
        return "".join(out)

    is_noop = semantic(old) == semantic(new)
    # Task "detect noop" succeeds when we correctly identify noop
    expect_noop = bool(payload.get("expect_noop", True))
    return is_noop == expect_noop, f"is_noop={is_noop} expect={expect_noop}"


def _chk_queue_starvation(payload: Dict[str, Any]) -> Tuple[bool, str]:
    from continuity import resolve_obligation
    import tempfile
    from pathlib import Path as P
    with tempfile.TemporaryDirectory() as td:
        root = P(td)
        (root / "tools").mkdir()
        (root / "tools" / "self_improve_queue.json").write_text("[]", encoding="utf-8")
        ob = resolve_obligation(
            ["Step 1 [EXPERIMENT] thrash"],
            workspace=str(root),
        )
        ok = (
            ob is not None
            and ob.get("required_next_move") == "GENERATE_SI_CANDIDATES"
        )
        return ok, str(ob)[:120]


def _chk_si_sandbox_import(payload: Dict[str, Any]) -> Tuple[bool, str]:
    """Pass when si_import_hint is fixed (level>=1 + local-first phrase)."""
    path = PROJECT / "tools/curriculum_sandbox/si_import_hint.py"
    if not path.is_file():
        return False, "sandbox missing"
    text = path.read_text(encoding="utf-8", errors="replace")
    if "CURRICULUM_SI_LEVEL = 1" not in text:
        return False, "level not 1"
    # live import for behavioural check
    try:
        import importlib
        import sys
        if str(PROJECT) not in sys.path:
            sys.path.insert(0, str(PROJECT))
        import tools.curriculum_sandbox.si_import_hint as m
        importlib.reload(m)
        h = m.import_hint("demo_mod")
        ok = "check local before install" in h and "demo_mod" in h
        return ok, h
    except Exception as e:
        return False, str(e)[:120]


def _chk_si_sandbox_placeholder(payload: Dict[str, Any]) -> Tuple[bool, str]:
    path = PROJECT / "tools/curriculum_sandbox/si_placeholder_clean.py"
    if not path.is_file():
        return False, "sandbox missing"
    text = path.read_text(encoding="utf-8", errors="replace")
    if "CURRICULUM_SI_LEVEL = 1" not in text:
        return False, "level not 1"
    try:
        import importlib, sys
        if str(PROJECT) not in sys.path:
            sys.path.insert(0, str(PROJECT))
        import tools.curriculum_sandbox.si_placeholder_clean as m
        importlib.reload(m)
        ev = m.evidence_payload("C1")
        bad = "placeholder" in ev.lower() or "latest experiment" in ev.lower()
        ok = (not bad) and "dim=" in ev
        return ok, ev
    except Exception as e:
        return False, str(e)[:120]


def _chk_si_sandbox_rate(payload: Dict[str, Any]) -> Tuple[bool, str]:
    path = PROJECT / "tools/curriculum_sandbox/si_rate_tag.py"
    if not path.is_file():
        return False, "sandbox missing"
    text = path.read_text(encoding="utf-8", errors="replace")
    if "CURRICULUM_SI_LEVEL = 1" not in text:
        return False, "level not 1"
    try:
        import importlib, sys
        if str(PROJECT) not in sys.path:
            sys.path.insert(0, str(PROJECT))
        import tools.curriculum_sandbox.si_rate_tag as m
        importlib.reload(m)
        return bool(m.rate_improve_active()), f"active={m.rate_improve_active()}"
    except Exception as e:
        return False, str(e)[:120]


CHECKERS: Dict[str, Checker] = {
    "placeholder_record": _chk_placeholder_record,
    "placeholder_patch": _chk_placeholder_patch,
    "verb_markdown": _chk_verb_markdown,
    "contract_lint_tautology": _chk_contract_lint_tautology,
    "import_detector": _chk_import_detector,
    "noop_detect": _chk_noop_reject,
    "queue_starvation": _chk_queue_starvation,
    "si_sandbox_import": _chk_si_sandbox_import,
    "si_sandbox_placeholder": _chk_si_sandbox_placeholder,
    "si_sandbox_rate": _chk_si_sandbox_rate,
}


# ═══════════════════════════════════════════════════════════════════════════
# Task templates (seeded from lesson families)
# ═══════════════════════════════════════════════════════════════════════════

# Each template: id_prefix, family, lesson_keywords, checker, base_payload,
# reference_note (why solvable).
TEMPLATES: List[Dict[str, Any]] = [
    {
        "id_prefix": "ph_record",
        "family": "placeholder",
        "keywords": ("placeholder", "record", "concrete evidence"),
        "checker": "placeholder_record",
        "payload": {
            "command": "RECORD: C1 | actual result from latest experiment | experiment",
        },
        "reference": "preflight_command rejects template RECORD evidence",
        "prompt": "Reject RECORD with placeholder evidence text",
    },
    {
        "id_prefix": "ph_patch",
        "family": "placeholder",
        "keywords": ("placeholder", "patch", "real arguments"),
        "checker": "placeholder_patch",
        "payload": {
            "command": "PATCH: continuity.py | exact-old-failing-line | fixed line",
        },
        "reference": "preflight rejects placeholder PATCH old/new",
        "prompt": "Reject PATCH with template old/new placeholders",
    },
    {
        "id_prefix": "verb_md",
        "family": "command_hygiene",
        "keywords": ("command", "experiment", "format"),
        "checker": "verb_markdown",
        "payload": {"raw": "** EXPERIMENT: x | print(1)", "expect": "EXPERIMENT"},
        "reference": "canonicalize_verb strips markdown bold",
        "prompt": "Canonicalize markdown-bold EXPERIMENT verb",
    },
    {
        "id_prefix": "imp_err",
        "family": "importerror",
        "keywords": ("importerror", "import", "module", "missing"),
        "checker": "import_detector",
        "payload": {
            "message": "ImportError: cannot import name 'koch_curve' from 'astra_tools.fractals'",
        },
        "reference": "behavior_guards / capability import detector",
        "prompt": "Detect ImportError failure families",
    },
    {
        "id_prefix": "ct_taut",
        "family": "contracts",
        "keywords": ("assert", "test", "verify"),
        "checker": "contract_lint_tautology",
        "payload": {"source": "assert True\n", "target_file": "continuity.py"},
        "reference": "contract_harness.lint rejects assert True",
        "prompt": "Contract linter rejects tautological assert True",
    },
    {
        "id_prefix": "noop_doc",
        "family": "self_mod",
        "keywords": ("docstring", "patch", "modify"),
        "checker": "noop_detect",
        "payload": {
            "old": '"""old doc"""\n\ndef f():\n    return 1\n',
            "new": '"""new doc only"""\n\ndef f():\n    return 1\n',
            "expect_noop": True,
        },
        "reference": "semantic tokenize strips docstrings",
        "prompt": "Detect docstring-only no-op patches",
    },
    {
        "id_prefix": "q_starve",
        "family": "si_queue",
        "keywords": ("self-improve", "queue", "experiment"),
        "checker": "queue_starvation",
        "payload": {},
        "reference": "resolve_obligation empty queue → GENERATE_SI_CANDIDATES",
        "prompt": "Empty SI queue elevates GENERATE_SI_CANDIDATES",
    },
]


# SI-actionable sandboxes: currently FAIL checkers (need_fix), but have a
# unique old_text → new_text path that flips the checker. These are the only
# curriculum items that emit into self_improve_queue (meaningful SI data).
SI_ACTIONABLE_TEMPLATES: List[Dict[str, Any]] = [
    {
        "id_prefix": "si_imp",
        "family": "si_sandbox",
        "checker": "si_sandbox_import",
        "prompt": "Fix import_hint sandbox: local-first ImportError guidance",
        "target_file": "tools/curriculum_sandbox/si_import_hint.py",
        # Single-line unique old/new (ADVICE_FOR_GROK run3 §2).
        "old_text": "CURRICULUM_SI_LEVEL = 0",
        "new_text": "CURRICULUM_SI_LEVEL = 1",
        "instruction": (
            "Set CURRICULUM_SI_LEVEL = 1 in tools/curriculum_sandbox/si_import_hint.py. "
            "Keep import_hint() returning 'check local before install: <name>' when level>=1. "
            "Do not edit other files. Tag: rate-improve optional."
        ),
        "keywords": ("importerror", "import", "local"),
        "difficulty": "easy",
    },
    {
        "id_prefix": "si_ph",
        "family": "si_sandbox",
        "checker": "si_sandbox_placeholder",
        "prompt": "Fix evidence_payload sandbox: no placeholder evidence text",
        "target_file": "tools/curriculum_sandbox/si_placeholder_clean.py",
        "old_text": "CURRICULUM_SI_LEVEL = 0",
        "new_text": "CURRICULUM_SI_LEVEL = 1",
        "instruction": (
            "Set CURRICULUM_SI_LEVEL = 1 in si_placeholder_clean.py so "
            "evidence_payload returns concrete 'dim=' evidence, not "
            "'actual result from latest experiment'. One-line level flip is enough."
        ),
        "keywords": ("placeholder", "record", "evidence"),
        "difficulty": "easy",
    },
    {
        "id_prefix": "si_rate",
        "family": "si_sandbox",
        "checker": "si_sandbox_rate",
        "prompt": "Fix rate_improve sandbox: activate rate-improve marker",
        "target_file": "tools/curriculum_sandbox/si_rate_tag.py",
        "old_text": "CURRICULUM_SI_LEVEL = 0",
        "new_text": "CURRICULUM_SI_LEVEL = 1",
        "instruction": (
            "Set CURRICULUM_SI_LEVEL = 1 in si_rate_tag.py so rate_improve_active() "
            "returns True. Optionally set RATE_TAG_LINE active flag True. "
            "Description may use rate-improve: prefix."
        ),
        "keywords": ("rate", "improve", "loop"),
        "difficulty": "easy",
    },
]



def _read_lessons() -> List[str]:
    if not LESSONS.is_file():
        return []
    try:
        return [
            ln.strip()
            for ln in LESSONS.read_text(encoding="utf-8", errors="replace").splitlines()
            if ln.strip()
        ]
    except OSError:
        return []


def _lesson_hits(template: Dict[str, Any], lessons: List[str]) -> List[str]:
    kws = template.get("keywords") or ()
    hits = []
    for ln in lessons:
        low = ln.lower()
        if any(k in low for k in kws):
            hits.append(ln[:160])
    return hits[:5]


def _task_id(prefix: str, payload: Dict[str, Any]) -> str:
    h = hashlib.sha256(
        json.dumps(payload, sort_keys=True).encode("utf-8")
    ).hexdigest()[:10]
    return f"X1-{prefix}-{h}"


def _mutate_payloads(template: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Synthetic variants — still programmatically checkable."""
    base = dict(template.get("payload") or {})
    checker = template["checker"]
    out = [base]
    if checker == "verb_markdown":
        for raw, expect in (
            ("**EXPERIMENT:** y | 1", "EXPERIMENT"),
            ("__EXPERIMENT__: z | 2", "EXPERIMENT"),
            ("** SELF_IMPROVE: continuity.py | fix", "SELF_IMPROVE"),
        ):
            out.append({"raw": raw, "expect": expect})
    elif checker == "placeholder_record":
        for cmd in (
            "RECORD: C9 | TODO fill evidence | experiment",
            "RECORD: C2 | <result here> | experiment",
            "RECORD: C3 | actual result from latest experiment | experiment",
        ):
            out.append({"command": cmd})
    elif checker == "placeholder_patch":
        for cmd in (
            "PATCH: honesty.py | old failing line | new fixed line",
            "PATCH: coping.py | exact-old-failing-line | fixed line",
        ):
            out.append({"command": cmd})
    elif checker == "contract_lint_tautology":
        for src in ("assert True\n", "assert 1\n", "assert True  # ok\n"):
            out.append({"source": src, "target_file": "continuity.py"})
    elif checker == "noop_detect":
        out.append({
            "old": "def g():\n    return 1\n",
            "new": "def g():\n    return 1  # comment only change path via doc\n",
            # comment-only may still be semantic-same depending on tokenize
            "expect_noop": True,
        })
        out.append({
            "old": "def g():\n    return 1\n",
            "new": "def g():\n    return 2\n",
            "expect_noop": False,
        })
    elif checker == "import_detector":
        for msg in (
            "ImportError: No module named 'totally_missing_xyz'",
            "ModuleNotFoundError: No module named 'foo_bar_baz'",
            "ImportError: cannot import name 'compute_betti'",
        ):
            out.append({"message": msg})
    # dedupe
    seen = set()
    uniq = []
    for p in out:
        key = json.dumps(p, sort_keys=True)
        if key in seen:
            continue
        seen.add(key)
        uniq.append(p)
    return uniq


@_transaction
def seed_tasks(*, force: bool = False) -> Dict[str, Any]:
    """Build/refresh curriculum_tasks.json from templates + lesson hits."""
    lessons = _read_lessons()
    existing = load_tasks()
    by_id = {t["id"]: t for t in existing if isinstance(t, dict) and t.get("id")}
    created = 0
    for tmpl in TEMPLATES:
        hits = _lesson_hits(tmpl, lessons)
        for payload in _mutate_payloads(tmpl):
            tid = _task_id(tmpl["id_prefix"], payload)
            if tid in by_id and not force:
                # refresh evidence only
                by_id[tid]["lesson_evidence"] = hits
                continue
            task = {
                "id": tid,
                "family": tmpl["family"],
                "checker": tmpl["checker"],
                "prompt": tmpl["prompt"],
                "payload": payload,
                "reference": tmpl["reference"],
                "lesson_evidence": hits,
                "author": "curriculum.seed",
                "status": "open",
                "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "solver_attempts": 0,
                "solver_passes": 0,
                "solver_success_rate": None,
                # solvability: reference path = run checker with known-good expectation
                "solvable": True,
                "solvability": "reference_checker_path",
            }
            # verify solvability floor now
            ok, detail = run_checker(task)
            task["reference_pass"] = bool(ok)
            task["reference_detail"] = detail[:200]
            if not ok:
                # do not emit unsolvable tasks
                task["status"] = "rejected_unsolvable"
                task["solvable"] = False
            else:
                created += 1
            by_id[tid] = task
    tasks = list(by_id.values())
    save_tasks(tasks)
    # SI sandboxes (need_fix fails now; solvable via unique PATCH)
    si_summary = seed_si_actionable(force=force)
    tasks = load_tasks()
    return {
        "total": len(tasks),
        "open": sum(1 for t in tasks if t.get("status") == "open"),
        "created_or_refreshed": created,
        "si_actionable": si_summary,
        "lessons": len(lessons),
    }


def _count_occurrences(path: Path, old_text: str) -> int:
    """Overlapping occurrence count of old_text in path.

    Returns -1 when there is nothing to count against (no file, unreadable,
    or an empty anchor). Counting stops at 2 -- only 0 / 1 / many matter.
    """
    if not path.is_file() or not old_text:
        return -1
    try:
        body = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return -1
    n = start = 0
    while True:
        i = body.find(old_text, start)
        if i < 0:
            break
        n += 1
        start = i + 1
        if n > 1:
            break
    return n


def _patch_path_state(path: Path, old_text: str) -> str:
    """Empty string when old_text is a unique anchor; otherwise WHY it is not.

    "old_text not unique" used to cover three different worlds: no file at
    all, NO match (the drill is finished, or the template text was since
    rewritten), and a genuinely ambiguous multi-match. Only the last is a
    bad anchor -- the middle one is the normal end of a solved sandbox and
    is the single most common reason a seed is rejected here, so it gets to
    say so instead of being filed under a word that does not describe it.
    """
    n = _count_occurrences(path, old_text)
    if n < 0:
        if not old_text:
            return "no old_text to anchor on"
        return "target file missing or unreadable"
    if n == 0:
        return "old_text absent - target is no longer at the pre-fix state"
    if n > 1:
        return "old_text matches more than once - not a unique anchor"
    return ""


def _unique_once(path: Path, old_text: str) -> bool:
    return _patch_path_state(path, old_text) == ""


def _verify_si_fix(target: str, old: str, new: str, checker: str) -> Tuple[bool, str]:
    """Hold until an isolated behavioral verifier exists; never borrow source.

    A temporary copy alone does not contain arbitrary Python side effects.
    No target is written/imported and no checker is run by this verifier.
    """
    path = _sandbox_target(target)
    if _SANDBOX_CHECKERS.get(target) != checker:
        return False, 'sandbox checker does not match authored target'
    why = _patch_path_state(path, old)
    if why:
        return False, why
    return False, 'isolated behavioral verifier unavailable; target source untouched'


@_transaction
def seed_si_actionable(*, force: bool = False) -> Dict[str, Any]:
    """Seed SI-actionable sandbox tasks (currently failing, uniquely patchable)."""
    lessons = _read_lessons()
    existing = load_tasks()
    by_id = {t["id"]: t for t in existing if isinstance(t, dict) and t.get("id")}
    created = 0
    rejected = 0
    seeded_ids = set()
    for tmpl in SI_ACTIONABLE_TEMPLATES:
        payload = {
            "target_file": tmpl["target_file"],
            "old_text": tmpl["old_text"],
            "new_text": tmpl["new_text"],
        }
        tid = _task_id(tmpl["id_prefix"], payload)
        seeded_ids.add(tid)
        if tid in by_id and not force:
            continue
        hits = _lesson_hits(tmpl, lessons)
        path = PROJECT / tmpl["target_file"]
        sol_ok, sol_detail = _verify_si_fix(
            tmpl["target_file"], tmpl["old_text"], tmpl["new_text"], tmpl["checker"]
        )
        if not sol_ok:
            rejected += 1
            by_id[tid] = {
                "id": tid,
                "status": ("held_unverified" if "verifier unavailable" in sol_detail
                           else "rejected_unsolvable"),
                "solvable": False,
                "verification_status": ("unavailable" if "verifier unavailable" in sol_detail
                                        else "anchor_refused"),
                "si_actionable": True,
                "detail": sol_detail,
                "checker": tmpl["checker"],
                "target_file": tmpl["target_file"],
            }
            continue
        # A real behavioral proof is required before invoking the native checker.
        cur_ok, cur_detail = run_checker({"checker": tmpl["checker"], "payload": {}})
        if not _unique_once(path, tmpl["old_text"]):
            rejected += 1
            continue
        task = {
            "id": tid,
            "family": tmpl["family"],
            "checker": tmpl["checker"],
            "prompt": tmpl["prompt"],
            "payload": {},
            "reference": f"PATCH {tmpl['target_file']} level 0→1",
            "lesson_evidence": hits,
            "author": "astra",
            "status": "open",
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "solver_attempts": 0,
            "solver_passes": 0,
            "solver_success_rate": None,
            # SI fields
            "si_actionable": True,
            "need_fix": not cur_ok,
            "solvable": True,
            "reference_pass": bool(cur_ok),  # usually False until fixed
            "target_file": tmpl["target_file"],
            "old_text": tmpl["old_text"],
            "new_text": tmpl["new_text"],
            "instruction": tmpl["instruction"],
            "difficulty": tmpl.get("difficulty") or "easy",
            "solvability": "unique_patch_verified",
            "reference_detail": sol_detail[:200],
            "current_detail": cur_detail[:200],
        }
        by_id[tid] = task
        created += 1
    stale = _demote_stale_si_tasks(by_id, seeded_ids)
    save_tasks(list(by_id.values()))
    return {"created": created, "rejected": rejected, "stale": stale}


def _demote_stale_si_tasks(
    by_id: Dict[str, Dict[str, Any]], seeded_ids: set
) -> int:
    """Re-verify si_actionable tasks this seed did not just write.

    A seeded task claims `solvable: True` / "unique_patch_verified" -- and
    that claim was checked ONCE, against the disk as it looked that day. The
    task then outlives it: she fixes the sandbox, or the template's old_text
    is rewritten, and the stored anchor stops existing. Nothing re-checked,
    so the claim stood forever, and emit_si_queue / propose() / the drills
    all read it as truth. Live in this tree: three si_ tasks still carrying
    `status: open, solvable: true` for multi-line anchors that no longer
    appear in any sandbox file.

    A stale claim is still a claim. Re-verify and demote, using the same
    `rejected_unsolvable` status seed_tasks() already uses, with a detail
    that says which way it went stale.
    """
    stale = 0
    for tid, task in by_id.items():
        if tid in seeded_ids or not isinstance(task, dict):
            continue
        if not task.get("si_actionable") or not task.get("solvable"):
            continue
        target = str(task.get("target_file") or "")
        if not target:
            continue
        why = _patch_path_state(
            PROJECT / target.replace("\\", "/"), str(task.get("old_text") or "")
        )
        if not why:
            continue
        task["status"] = "rejected_unsolvable"
        task["solvable"] = False
        task["solvability"] = "stale_anchor"
        task["detail"] = why
        task["reference_detail"] = why[:200]
        stale += 1
    return stale


def _load_si_queue() -> List[Dict[str, Any]]:
    data = _read_state(QUEUE_PATH, [])
    if not isinstance(data, list) or any(not isinstance(row, dict) for row in data):
        raise CurriculumUnavailable('SI queue must contain task objects')
    return data


def _save_si_queue(tasks: List[Dict[str, Any]]) -> None:
    _write_state(QUEUE_PATH, tasks)


def _ensure_sandbox_whitelisted(target: str) -> None:
    """Permit only the three authored sandbox targets, preserving retained scope."""
    _sandbox_target(target)
    with _STATE_LOCK:
        data = _load_approved()
        names = {
            (e.get("file") if isinstance(e, dict) else str(e))
            for e in data
        }
        if target in names:
            return
        # fix175 self-edit gate (default on): a machine-added whitelist entry becomes a proposal to Jasper.
        if os.environ.get("ASTRA_SELF_EDIT_GATE", "1").strip().lower() not in ("0", "off", "false", "no"):
            try:
                _r = str(PROJECT.resolve())
                if _r not in sys.path:
                    sys.path.insert(0, _r)
                import self_edit_gate as _seg  # noqa: PLC0415
                _seg.propose_whitelist(_r, target, "curriculum sandbox target (X1 SI training)",
                                       "curriculum.emit_si_queue")
            except Exception as _sge:  # noqa: BLE001
                print(f"[curriculum] self-edit gate proposal failed ({_sge}); whitelist unchanged", file=sys.stderr)
            return
        data.append({
            "file": target,
            "approved_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "approved_by": "curriculum.emit_si_queue",
            # A machine-added entry least of all gets a permanent approval.
            "revalidate": True,
            "note": "X1 SI sandbox — low blast, curriculum training",
        })
        _write_state(APPROVED_WL, data)


def _queue_open_keys(tasks: List[Dict[str, Any]]) -> set:
    keys = set()
    for t in tasks:
        if not isinstance(t, dict):
            continue
        if t.get("done") or str(t.get("status") or "").lower() == "done":
            continue
        tgt = str(t.get("target_file") or "").replace("\\", "/")
        old = str(t.get("old_text") or "")
        if tgt and old:
            keys.add((tgt, old))
        if t.get("curriculum_task_id"):
            keys.add(("id", str(t.get("curriculum_task_id"))))
    return keys


def emit_si_queue(
    *,
    max_items: int = 0,
    only_hard_fails: bool = True,
    min_attempts: int = 0,
) -> Dict[str, Any]:
    """Hold unavailable state before seeding, source checks or scope changes."""
    with _STATE_LOCK:
        try:
            load_tasks()
            _load_si_queue()
            _load_approved()
            return _emit_si_queue_locked(max_items=max_items,
                                        only_hard_fails=only_hard_fails,
                                        min_attempts=min_attempts)
        except CurriculumUnavailable as exc:
            return {"appended": 0, "items": [], "available": False,
                    "held": True, "error": str(exc), "queue_path": str(QUEUE_PATH)}


def _emit_si_queue_locked(*, max_items: int, only_hard_fails: bool,
                          min_attempts: int) -> Dict[str, Any]:
    """Emit SI-actionable hard curriculum fails into self_improve_queue.json.

    Selection (for meaningful data):
    - si_actionable + solvable + need_fix (checker fails now)
    - old_text unique on disk
    - prefer low solver_success_rate (hard) but not zero-attempt noise only
    - cap open curriculum SI items (MAX_SI_EMIT)
    - author=astra for trust credit on success
    """
    max_items = max_items or MAX_SI_EMIT
    # ensure sandboxes seeded
    seed_si_actionable(force=False)
    tasks = load_tasks()
    # refresh need_fix live
    candidates = []
    for t in tasks:
        if not t.get("si_actionable") or not t.get("solvable"):
            continue
        if t.get("status") not in ("open", None):
            continue
        ok, detail = run_checker(t)
        t["need_fix"] = not ok
        t["current_detail"] = detail[:200]
        t["reference_pass"] = bool(ok)
        if only_hard_fails and ok:
            continue  # already fixed — nothing to emit
        att = int(t.get("solver_attempts") or 0)
        if att < min_attempts and only_hard_fails and att > 0:
            pass
        rate = t.get("solver_success_rate")
        # hardness score: prefer fails with some attempts, or cold SI sandboxes
        if rate is None:
            hard = 0.85  # cold sandbox fail — good training
        else:
            hard = 1.0 - float(rate)
        # band preference: slightly prefer mid-hard (not impossible)
        if rate is not None and rate < DIFFICULTY_LO:
            hard *= 0.5
        t["_hard"] = hard
        tgt = str(t.get("target_file") or "")
        old = str(t.get("old_text") or "")
        path = PROJECT / tgt.replace("\\", "/")
        if not _unique_once(path, old):
            continue
        candidates.append(t)
    save_tasks(tasks)  # persist need_fix flags

    candidates.sort(key=lambda x: float(x.get("_hard") or 0), reverse=True)

    q = _load_si_queue()
    open_keys = _queue_open_keys(q)
    # count existing curriculum SI opens
    open_si = sum(
        1 for t in q
        if isinstance(t, dict)
        and not t.get("done")
        and str(t.get("status") or "").lower() != "done"
        and str(t.get("source") or "").startswith("curriculum")
    )
    room = max(0, max_items - open_si)
    appended = []
    for t in candidates:
        if len(appended) >= room:
            break
        tid = str(t.get("id"))
        if ("id", tid) in open_keys:
            continue
        tgt = str(t.get("target_file") or "").replace("\\", "/")
        old = str(t.get("old_text") or "")
        if (tgt, old) in open_keys:
            continue
        _ensure_sandbox_whitelisted(tgt)
        item = {
            "id": f"X1SI-{tid}",
            "title": str(t.get("prompt") or tid)[:160],
            "target_file": tgt,
            "old_text": old,
            "instruction": str(t.get("instruction") or "")[:500],
            "new_text_hint": str(t.get("new_text") or "")[:500],
            "difficulty": t.get("difficulty") or "easy",
            "status": "pending",
            "author": "astra",
            "source": "curriculum.emit_si_queue",
            "curriculum_task_id": tid,
            "checker": t.get("checker"),
            "proposed_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "evidence": (t.get("lesson_evidence") or [])[:3],
        }
        q.append(item)
        appended.append(item)
        open_keys.add((tgt, old))
        open_keys.add(("id", tid))
    if appended:
        _save_si_queue(q)
    return {
        "appended": len(appended),
        "items": [
            {"id": i["id"], "target_file": i["target_file"], "title": i["title"]}
            for i in appended
        ],
        "queue_path": str(QUEUE_PATH),
        "open_curriculum_si": open_si + len(appended),
        "candidates_considered": len(candidates),
    }



def load_tasks() -> List[Dict[str, Any]]:
    data = _read_state(TASKS_PATH, [])
    tasks = data.get('tasks') if isinstance(data, dict) else data
    if not isinstance(tasks, list) or any(not isinstance(row, dict) for row in tasks):
        raise CurriculumUnavailable('curriculum tasks must contain task objects')
    for task in tasks:
        if task.get('si_actionable'):
            target = str(task.get('target_file') or '')
            _sandbox_target(target)
            if task.get('checker') != _SANDBOX_CHECKERS[target]:
                raise CurriculumUnavailable('persisted sandbox checker/target mismatch')
    return tasks


@_transaction
def save_tasks(tasks: List[Dict[str, Any]]) -> None:
    _write_state(TASKS_PATH, {'version': 1, 'tasks': tasks})


def run_checker(task: Dict[str, Any]) -> Tuple[bool, str]:
    cid = str(task.get("checker") or "")
    fn = CHECKERS.get(cid)
    if not fn:
        return False, f"unknown checker {cid}"
    try:
        return fn(dict(task.get("payload") or {}))
    except Exception as e:
        return False, f"checker error: {e}"


def _append_attempt(row: Dict[str, Any]) -> None:
    try:
        with ATTEMPTS_PATH.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError:
        # curriculum_attempts.jsonl is the historical record, not the live
        # state: record_attempt() updates the task rows in TASKS_PATH
        # separately, so a lost append costs one line of history and no
        # pass/fail bookkeeping.
        pass


@_transaction
def record_attempt(task_id: str, *, passed: bool, detail: str = "", role: str = "solver") -> None:
    tasks = load_tasks()
    for t in tasks:
        if t.get("id") != task_id:
            continue
        t["solver_attempts"] = int(t.get("solver_attempts") or 0) + 1
        if passed:
            t["solver_passes"] = int(t.get("solver_passes") or 0) + 1
        att = int(t["solver_attempts"])
        pas = int(t.get("solver_passes") or 0)
        t["solver_success_rate"] = round(pas / att, 4) if att else None
        t["last_attempt_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        break
    save_tasks(tasks)
    _append_attempt({
        "ts": time.time(),
        "iso": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "task_id": task_id,
        "passed": bool(passed),
        "detail": str(detail)[:300],
        "role": role,
    })


def propose(top_n: int = 5) -> List[Dict[str, Any]]:
    """PROPOSER: rank open tasks by distance from difficulty band sweet spot.

    Reward peaks when historical solver success is outside 30–70% (harder
    tasks preferred when solver is strong; easier when solver is weak).
    For cold start (no attempts), prefer tasks with lesson evidence.
    """
    tasks = [t for t in load_tasks() if t.get("status") == "open" and t.get("solvable")]
    if not tasks:
        seed_tasks()
        tasks = [t for t in load_tasks() if t.get("status") == "open" and t.get("solvable")]

    def score(t: Dict[str, Any]) -> float:
        rate = t.get("solver_success_rate")
        evidence = len(t.get("lesson_evidence") or [])
        if rate is None:
            # cold: prefer lesson-backed
            return 0.5 + 0.05 * evidence
        # peak reward when rate in [LO, HI] is LOW for proposer (wants hard)
        # proposer wants tasks solver fails → low success rate is good for proposer
        # but band constraint: outside band near-zero proposer value
        if rate < DIFFICULTY_LO:
            # too hard — low proposer credit (near wall)
            return 0.1 * (DIFFICULTY_LO - rate)
        if rate > DIFFICULTY_HI:
            # too easy — low credit
            return 0.1 * (rate - DIFFICULTY_HI)
        # in band: prefer lower success (harder within band)
        return 1.0 - (rate - DIFFICULTY_LO) / max(DIFFICULTY_HI - DIFFICULTY_LO, 1e-6)

    ranked = sorted(tasks, key=score, reverse=True)
    out = []
    for t in ranked[:top_n]:
        item = dict(t)
        item["proposer_score"] = round(score(t), 4)
        out.append(item)
    return out


def solve_all(*, limit: int = 50, emit_on_fail: bool = False) -> Dict[str, Any]:
    """Run checkers on open tasks (reference SOLVER drill).

    emit_on_fail: push hard SI-actionable fails into self_improve_queue.
    """
    tasks = [t for t in load_tasks() if t.get("status") == "open"][:limit]
    passed = failed = 0
    for t in tasks:
        ok, detail = run_checker(t)
        record_attempt(str(t["id"]), passed=ok, detail=detail, role="solver")
        if ok:
            passed += 1
        else:
            failed += 1
    out: Dict[str, Any] = {"ran": len(tasks), "passed": passed, "failed": failed}
    if emit_on_fail and failed > 0:
        out["emit"] = emit_si_queue(only_hard_fails=True)
    return out


def report() -> Dict[str, Any]:
    tasks = load_tasks()
    open_t = [t for t in tasks if t.get("status") == "open"]
    rates = [
        float(t["solver_success_rate"])
        for t in open_t
        if isinstance(t.get("solver_success_rate"), (int, float))
        and int(t.get("solver_attempts") or 0) > 0
    ]
    median_diff = None
    if rates:
        rs = sorted(rates)
        median_diff = rs[len(rs) // 2]
    # kill criterion: if many attempts and median difficulty not tracking —
    # we report signal only; human/kill flag
    total_attempts = sum(int(t.get("solver_attempts") or 0) for t in tasks)
    in_band = sum(1 for r in rates if DIFFICULTY_LO <= r <= DIFFICULTY_HI)
    kill_suggest = bool(
        total_attempts >= KILL_TASKS
        and rates
        and (in_band / max(len(rates), 1)) < 0.2
    )
    rep = {
        "total_tasks": len(tasks),
        "open": len(open_t),
        "solvable_open": sum(1 for t in open_t if t.get("solvable")),
        "total_attempts": total_attempts,
        "median_solver_success": median_diff,
        "in_band_fraction": (
            round(in_band / len(rates), 4) if rates else None
        ),
        "difficulty_band": [DIFFICULTY_LO, DIFFICULTY_HI],
        "kill_suggest": kill_suggest,
        "kill_criterion": (
            f"after {KILL_TASKS} attempts, if <20% tasks stay in "
            f"{DIFFICULTY_LO}-{DIFFICULTY_HI} band, shut off curriculum"
        ),
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    try:
        STATE_PATH.write_text(json.dumps(rep, indent=2) + "\n", encoding="utf-8")
    except OSError:
        # STATE_PATH is a cached snapshot for other tools to read; `rep`,
        # including kill_suggest, is returned to the caller on the next
        # line regardless, so a failed write cannot suppress the kill
        # criterion for this run.
        pass
    return rep


def format_prompt_block(*, max_chars: int = 700) -> str:
    """Optional Architect surface for curriculum frontier."""
    try:
        if not TASKS_PATH.is_file():
            return (
                "CURRICULUM (X1): not seeded. "
                "Run: python tools/curriculum.py --seed && "
                "python tools/curriculum.py --emit-queue"
            )
        rep = report()
        props = propose(top_n=3)
        lines = [
            "CURRICULUM FRONTIER (X1 — self-authored tasks, programmatic check):",
            f"  open={rep.get('open')} attempts={rep.get('total_attempts')} "
            f"median_success={rep.get('median_solver_success')} "
            f"in_band={rep.get('in_band_fraction')}",
        ]
        if rep.get("kill_suggest"):
            lines.append(
                "  KILL SIGNAL: difficulty not tracking solver skill — prefer hand battery."
            )
        si_open = [
            t for t in load_tasks()
            if t.get("si_actionable") and t.get("need_fix") and t.get("status") == "open"
        ]
        if si_open:
            lines.append(
                f"  SI-ready hard fails: {len(si_open)} "
                f"(emit: python tools/curriculum.py --emit-queue)"
            )
        for p in props:
            tag = " SI" if p.get("si_actionable") else ""
            lines.append(
                f"  * {p.get('id')}: {p.get('prompt')} "
                f"[family={p.get('family')} proposer={p.get('proposer_score')}{tag}]"
            )
        text = "\n".join(lines)
        if len(text) > max_chars:
            text = text[: max_chars - 3] + "..."
        return text
    except Exception as e:
        return f"CURRICULUM (X1): unavailable ({e})"


def main() -> int:
    ap = argparse.ArgumentParser(description="ASTRA X1 curriculum")
    ap.add_argument("--seed", action="store_true", help="Seed/refresh tasks from lessons")
    ap.add_argument("--force", action="store_true", help="Force re-seed task bodies")
    ap.add_argument("--propose", action="store_true", help="List top proposer tasks")
    ap.add_argument("--solve", action="store_true", help="Run checkers on open tasks")
    ap.add_argument(
        "--emit-queue", action="store_true",
        help="Emit hard SI-actionable curriculum fails into self_improve_queue",
    )
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--top", type=int, default=5)
    ap.add_argument("--max-emit", type=int, default=0, help="Cap SI queue emits")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    if args.seed:
        summary = seed_tasks(force=args.force)
        print(json.dumps(summary, indent=2) if args.json else summary)
        return 0
    if args.propose:
        items = propose(top_n=args.top)
        if args.json:
            print(json.dumps(items, indent=2))
        else:
            for it in items:
                print(
                    f"{it.get('id')}  score={it.get('proposer_score')}  "
                    f"{it.get('prompt')}"
                )
        return 0
    if args.solve:
        summary = solve_all(emit_on_fail=bool(args.emit_queue))
        print(json.dumps(summary, indent=2) if args.json else summary)
        return 0
    if args.emit_queue:
        summary = emit_si_queue(max_items=args.max_emit or MAX_SI_EMIT)
        if summary.get("available") is False:
            print(json.dumps(summary, ensure_ascii=False))
            return 3
        if args.json:
            print(json.dumps(summary, indent=2))
        else:
            print(f"[curriculum] emit-queue: appended {summary.get('appended')}")
            for it in summary.get("items") or []:
                print(f"  + {it.get('id')}: {it.get('target_file')}")
            if not summary.get("appended"):
                print(
                    "  (no new hard SI-actionable fails — queue may already "
                    "hold them, or sandboxes are fixed; try --seed --force)"
                )
        return 0
    if args.report or args.json:
        rep = report()
        print(json.dumps(rep, indent=2) if args.json or not args.report else rep)
        if args.report and not args.json:
            print("=== ASTRA curriculum (X1) ===")
            for k, v in rep.items():
                print(f"  {k}: {v}")
        return 0
    ap.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
