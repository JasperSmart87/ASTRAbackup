"""
behavior_guards.py — session behavioural fixes (2026-07-26 log debug).

1. Repair latch: while an unresolved repair target exists, ban escape
   EXPERIMENTs under a new name (allow PATCH / same-name EXPERIMENT /
   inventory verbs). Escape after N latch refusals if wedged.
2. ImportError inventory hint text (wired from omega_bridge snapshot).
3. Result-quality: refuse-as-success paths (meta-claim, no-claim RECORD,
   latch, duplicate) count as 'bad' so critic/efficacy clamp ADV.
4. Roadmap drift: open-step citation + obligation clear after N drifts.
5. Tool facts: durable cross-rotation facts (e.g. ripser validated).
"""
from __future__ import annotations

import os
import re
import hashlib
from typing import Any, List, Optional, Sequence, Tuple
from experiment_receipts import checked_patch_receipt, checked_report_receipt

REPAIR_LATCH_ESCAPE_AFTER = 4
ROADMAP_DRIFT_CITE_AFTER = 3
ROADMAP_DRIFT_CLEAR_AFTER = 5
MAX_TOOL_FACTS = 24

_WORD_RE = re.compile(r"[a-z0-9]{3,}")
_REPAIR_TARGET_RE = re.compile(
    r"\[REPAIR TARGET\].*?'([^']+\.py)'", re.IGNORECASE | re.DOTALL
)
_REPAIR_TARGET_FILE_RE = re.compile(
    r"for '([^']+\.py)'", re.IGNORECASE
)


_GHOST_BASENAMES = frozenset({
    "", "the failing script", "failing script", "unknown", "none",
    "the failing script.py", "failing script.py",
})


def exp_key(name: str) -> str:
    base = str(name or "").replace("\\", "/").split("/")[-1].strip().lower()
    if base.endswith(".py"):
        base = base[:-3]
    if base.startswith("exp_"):
        base = base[4:]
    return base


def is_real_repair_filename(fname: str) -> bool:
    """True only for a concrete .py path — never ghost placeholders."""
    raw = str(fname or "").strip().strip("\"'`")
    if not raw:
        return False
    base = os.path.basename(raw.replace("\\", "/"))
    if base.lower() in _GHOST_BASENAMES:
        return False
    if not base.lower().endswith(".py"):
        return False
    # bare words mistaken for files
    if " " in base:
        return False
    return True


_CURRICULUM_SI_BASENAMES = frozenset({
    "si_import_hint.py",
    "si_placeholder_clean.py",
    "si_rate_tag.py",
})


def is_curriculum_si_path(fname: str) -> bool:
    """True for AASI curriculum sandbox targets (level-flip SI, not science repair).

    Live 2026-08-01 milestone: title 'ImportError guidance' + DEBUG nudge on
    si_import_hint.py latched REPAIR INVENTORY and blocked PATCH of the open
    apprentice snapshot. Curriculum SI must never be treated as experiment
    ImportError inventory. Matches full paths and bare basenames.
    """
    p = str(fname or "").replace("\\", "/").lower().strip()
    if not p:
        return False
    if "curriculum_sandbox" in p:
        return True
    base = os.path.basename(p)
    if base in _CURRICULUM_SI_BASENAMES:
        return True
    # future curriculum SI files: si_*.py basename convention
    if base.startswith("si_") and base.endswith(".py"):
        return True
    return False


def is_timeout_failure(text: str) -> bool:
    u = str(text or "").upper()
    return (
        "TIMED OUT" in u
        or "TIME OUT" in u
        or re.search(r"\bTIMEOUT\b", u) is not None
    )


# ASTRA_TIMEOUT_FROM_RUN (Wren, 29 Oct 2026; only "1" enables; unset or 0 = exactly as before).
# A run timed out when a runner SAID so, in its own words, at the start of a line -- not when
# the word "timeout" appears anywhere in the text. Live 28 Oct: a CONTINUITY status that listed
# past "EXPERIMENT -> TIMEOUT" events (23:17), a write refusal quoting her kept rule "every timeout
# was at order 20" (21:36) and a REVISE note quoting "CURRENT SCRIPT (timeout):" (22:49) were all
# graded TIMEOUT and each got a [SIMPLIFY TARGET] line; the one real timeout that night was
# koch_dimension_n500 at 21:46 ("ERROR: RUN '...' timed out at 60s. Process killed.").
# Each alternative below is a runner message as written in the code (file:line, 29 Oct 2026).
_RUN_TIMEOUT_LINE = re.compile(
    r"(?:ERROR: RUN '[^'\r\n]+' timed out at \d+s\. Process killed\."    # coder.py:555
    r"|TEST timed out at \d+s\."                                         # coder.py:743
    r"|ERROR: [^\r\n]+? timed out \(\d+s limit\)\."                       # artificer.py:2736
    r"|ERROR: pip install \S+ timed out\."                               # artificer.py:2820
    r"|ERROR: pydoc lookup for '[^'\r\n]+' timed out\."                  # coder.py:771
    r"|BLOCKED: the selftest for \S+ could not be run \(timeout\)"      # artificer.py:2288-2289
    r"|Self-checkpoint process timed out after \d+s\."                   # dream_exec.py:74
    r")"
)


def timeout_from_run_on() -> bool:
    """ASTRA_TIMEOUT_FROM_RUN: only "1" enables. Read at call time."""
    return os.environ.get("ASTRA_TIMEOUT_FROM_RUN", "0").strip() == "1"


def run_timed_out(text: str) -> bool:
    """True only when a line STARTS with a runner's own timeout message.

    A history entry is "Step N [VERB]: <command> -> <result>", so on the first
    line the text after each " -> " is also checked as a line start. Indented
    lines (quoted progress logs) and words inside prose never count.
    """
    lines = str(text or "").splitlines()
    if not lines:
        return False
    cands = list(lines) + lines[0].split(" -> ")[1:]
    return any(_RUN_TIMEOUT_LINE.match(c) for c in cands)


def is_missing_code_surface(text: str) -> bool:
    """True when the failure is 'file not in live workspace' (often archive-only).

    Live thrash: ERROR variants include 'active code surface', 'my code surface',
    and \"Astra's code surface\" — all must match so phantom DEBUG targets never
    become REPAIR TARGET.
    """
    u = str(text or "").upper()
    if "ARCHIVE-ONLY MATCHES" in u:
        return True
    # Any "not found … code surface" phrasing (active / me / Astra's)
    if "NOT FOUND" in u and "CODE SURFACE" in u:
        return True
    if "NOT FOUND IN ASTRA" in u and "CODE SURFACE" in u:
        return True
    return False


def missing_surface_forge_hint(filename: str) -> str:
    """Teaching when DEBUG/PATCH hit a missing file — FORGE, do not re-DEBUG."""
    base = os.path.basename(str(filename or "").strip()) or "exp_new.py"
    if not base.endswith(".py"):
        base = f"{base}.py"
    if not base.startswith("exp_"):
        stem = base[:-3] if base.endswith(".py") else base
        base = f"exp_{stem}.py" if not stem.startswith("exp_") else f"{stem}.py"
    return (
        f" MISSING SURFACE (not a PATCH target): '{base}' is not in the live "
        f"workspace (archive-only or never written). Do NOT DEBUG archive ghosts. "
        f"Next: FORGE: paper/experiments/{base} | <full working script>  "
        f"OR EXPERIMENT: {exp_key(base)} | <full multi-line script>. "
        f"Clear this name from repair thrash — inventing DEBUG targets walks the latch sideways."
    )


def repair_fallback_command(
    filename: str,
    *,
    inventory_pending: bool = False,
    file_exists: bool = True,
) -> str:
    """Deterministic next command under repair mode (never ghost DEBUG)."""
    if inventory_pending:
        return "READ: astra_tools"
    if not is_real_repair_filename(filename):
        return "READ: astra_tools"
    base = os.path.basename(filename)
    if not file_exists:
        path = base if base.startswith("exp_") else f"exp_{exp_key(base)}.py"
        if not path.endswith(".py"):
            path = path + ".py"
        return (
            f"FORGE: paper/experiments/{path} | "
            f"# recreate missing experiment {exp_key(base)}\n"
            f"print('FORGE body required: full working script')"
        )
    # Prefer same-name EXPERIMENT re-run with fixed body; PATCH needs exact bytes
    return f"EXPERIMENT: {exp_key(base)} | # fix the failing script then print a number"


def is_import_failure(text: str) -> bool:
    return bool(re.search(
        r"ImportError|ModuleNotFoundError|cannot import name",
        str(text or ""),
        re.I,
    ))


def timeout_simplify_hint(filename: str) -> str:
    """Teaching for run timeouts — not a PATCH repair."""
    fname = filename if is_real_repair_filename(filename) else "the experiment"
    short = exp_key(fname) if is_real_repair_filename(filename) else "smaller_run"
    return (
        f" SIMPLIFY (timeout, not a code bug): '{fname}' exceeded the run budget. "
        f"Do NOT PATCH a clean timeout. Next: EXPERIMENT: {short} with a SMALLER "
        f"workload (e.g. sierpinski(2000) not 40000; fewer points; drop heavy loops). "
        f"Or RECORD a limitation if the method is too slow for this machine."
    )


def _verb_of(command: str) -> str:
    # U4-1: shared canonicalize so markdown/synonyms match the command enum.
    try:
        from command_model import canonicalize_verb
        c = canonicalize_verb(command)
        if c:
            return c
    except Exception:
        pass
    head = str(command or "").strip().split(":", 1)[0].strip().upper()
    return head.split()[0] if head else ""


def _payload_of(command: str) -> str:
    s = str(command or "")
    if ":" not in s:
        return ""
    return s.split(":", 1)[1].strip()


def successful_repair_record(record, filename):
    """Only a command-bound byte change or successful rerun resolves repair policy."""
    if not isinstance(record, dict):
        return False
    command = str(record.get("command") or "")
    if _verb_of(command) == "PATCH":
        receipt = checked_patch_receipt(record, command)
        return bool(receipt and exp_key(receipt["target"]) == exp_key(filename))
    if _verb_of(command) == "EXPERIMENT":
        receipt = checked_report_receipt(record, command)
        return bool(receipt and exp_key(receipt["source"]["path"]) == exp_key(filename))
    return False


def successful_repair_after(record, history, failure_index, filename):
    if not successful_repair_record(record, filename):
        return False
    anchor = record.get("history_anchor_sha256")
    return isinstance(anchor, str) and any(
        hashlib.sha256(str(entry).encode("utf-8")).hexdigest() == anchor
        for entry in list(history)[failure_index:])


def _later_repair_record(action_history, index, history, filename):
    return any(successful_repair_after(record, history, index, filename)
               for record in (action_history or ()))


def active_repair_filename(history: Sequence[Any], lookback: int = 8, *, action_history=()) -> str:
    """Best-effort unresolved REAL repair target .py from project history.

    Never returns ghost placeholders ('the failing script'). Timeout failures
    are skipped (they are simplify, not PATCH, targets).
    """
    entries = [str(h) for h in (history or [])]
    if not entries:
        return ""
    start = max(0, len(entries) - int(lookback))
    for idx in range(len(entries) - 1, start - 1, -1):
        text = entries[idx]
        upper = text.upper()
        # Timeouts are not repair-PATCH targets
        if is_timeout_failure(text):
            continue
        if "[SIMPLIFY TARGET]" in upper:
            continue
        if "[REPAIR TARGET]" not in upper and "RUNTIME_FAILED" not in upper:
            if "TRACEBACK" not in upper and " FAILED (RC=" not in upper:
                continue
        fname = ""
        m = _REPAIR_TARGET_RE.search(text) or _REPAIR_TARGET_FILE_RE.search(text)
        if m:
            fname = os.path.basename(m.group(1).strip())
        if not fname:
            fm = re.search(r"([A-Za-z0-9_.-]+\.py)", text)
            if fm:
                fname = os.path.basename(fm.group(1))
        if not is_real_repair_filename(fname):
            em = re.search(r"EXPERIMENT\s+'([^']+)'", text, re.I)
            if not em:
                em = re.search(r"EXPERIMENT:\s*([A-Za-z0-9_.-]+)", text, re.I)
            if em:
                name = em.group(1).strip()
                if not name.lower().endswith(".py"):
                    if not name.lower().startswith("exp_"):
                        name = f"exp_{name}"
                    name = f"{name}.py"
                fname = os.path.basename(name)
        if not is_real_repair_filename(fname):
            continue
        # AASI: curriculum sandbox is SI level-flip, never science repair latch
        if is_curriculum_si_path(fname):
            continue
        # Immutable core (self_checkpoint, etc.) is not a science PATCH target.
        # Live 2026-08-01: RUN-fail on self_checkpoint latched REPAIR INVENTORY
        # and blocked the SI arc mid-flight.
        _base_imm = os.path.basename(str(fname or "")).lower()
        if _base_imm in {
            "self_checkpoint.py",
            "immutable_check.py",
            "capability_bench.py",
            "self_eval.py",
        }:
            continue
        # Ticket 4: never latch repair on disposable exp_ probes
        try:
            from continuity import is_disposable_experiment_script as _ides
            if _ides(fname):
                continue
        except Exception:  # noqa: BLE001
            _fb = os.path.basename(str(fname or "")).lower()
            if _fb.startswith("exp_"):
                continue
        later = entries[idx + 1:]
        resolved = _later_repair_record(action_history, idx, entries, fname)
        for e in later:
            # A limitation is a policy decision, not numerical confirmation.
            action = re.match(r"Step \d+ \[(EXPERIMENT|DOWNGRADE_EXPERIMENT)\]:\s*\1:\s*([^|\n]+)", e, re.I)
            result = e.split(" -> ", 1)[1].strip() if " -> " in e else ""
            downgrade = re.match(r"EXPERIMENT DOWNGRADED:\s*'([^']+)'", result, re.I)
            command_name = action.group(2).split(" -> ", 1)[0].strip().partition("@")[0] if action else ""
            if (action and downgrade and exp_key(command_name) == exp_key(fname)
                    and exp_key(downgrade.group(1)) == exp_key(fname)):
                resolved = True
                break
            # Inventory + successful re-run of same name also counts
            if re.search(r"Step \d+ \[READ\].*astra_tools", e, re.IGNORECASE):
                pass  # inventory alone does not resolve
        if resolved:
            continue
        return fname
    return ""


def repair_needs_inventory(history: Sequence[Any], lookback: int = 8, *, action_history=()) -> bool:
    """True when latest ImportError repair has no later inventory READ/GREP."""
    entries = [str(h) for h in (history or [])]
    if not entries:
        return False
    start = max(0, len(entries) - int(lookback))
    for idx in range(len(entries) - 1, start - 1, -1):
        text = entries[idx]
        upper = text.upper()
        is_import_repair = (
            is_import_failure(text)
            or "INVENTORY REQUIRED" in upper
        )
        if not is_import_repair:
            continue
        if "[REPAIR TARGET]" not in upper and "TRACEBACK" not in upper:
            if "IMPORTERROR" not in upper and "MODULENOTFOUND" not in upper:
                continue
        later = entries[idx + 1:]
        for e in later:
            if inventory_command_in_history_entry(e):
                return False
        target = (_REPAIR_TARGET_RE.search(text) or _REPAIR_TARGET_FILE_RE.search(text))
        if target and _later_repair_record(action_history, idx, entries, target.group(1)):
            return False
        return True
    return False


def inventory_command_satisfies(command: str) -> bool:
    """True when command is inventory of astra_tools (or real package DOCS)."""
    verb = _verb_of(command)
    payload = _payload_of(command).lower()
    if verb == "READ" and (
        "astra_tools" in payload
        or payload.rstrip("/\\").endswith("topology.py")
        or payload.rstrip("/\\").endswith("fractals.py")
        or "betti_calculator" in payload
    ):
        return True
    if verb == "GREP" and ("astra_tools" in payload or "def " in payload):
        return True
    if verb == "DOCS" and payload.strip():
        return True
    return False


def inventory_command_in_history_entry(entry: str) -> bool:
    u = str(entry or "")
    result = u.split("->", 1)[-1].strip()
    if not re.match(r"^SUCCESS(?:\b|[.:])", result, re.I):
        return False
    if re.search(r"Step \d+ \[READ\].*astra_tools", u, re.I):
        return True
    if re.search(r"Step \d+ \[GREP\].*astra_tools", u, re.I):
        return True
    if re.search(r"Step \d+ \[DOCS\]", u, re.I):
        return True
    if "SUCCESS" in u.upper() and "ASTRA_TOOLS" in u.upper() and "[READ]" in u.upper():
        return True
    return False


def force_next_for_repair(
    filename: str,
    *,
    inventory_pending: bool,
) -> str:
    """Required next move after a latch refuse (or ImportError gate)."""
    if inventory_pending:
        return "READ: astra_tools"
    if is_real_repair_filename(filename):
        base = os.path.basename(filename)
        path = base if base.startswith("exp_") or "/" in filename or "\\" in filename \
            else f"paper/experiments/{base}"
        if not path.endswith(".py"):
            path = path + ".py"
        return (
            f"PATCH: {path} | <exact old failing line> | <fixed line>"
        )
    return "READ: astra_tools"


def stable_latch_key_update(
    current_key: str,
    filename: str,
    refusals: int,
) -> Tuple[str, int]:
    """Keep refusal counter stable across ghost↔real flips of the SAME target.

    - Ghost filename: leave key+refusals unchanged (caller must not latch).
    - New real key different from current: reset refusals to 0.
    - Same real key: keep refusals.
    """
    if not is_real_repair_filename(filename):
        return str(current_key or ""), int(refusals or 0)
    k = exp_key(filename)
    cur = str(current_key or "")
    if not cur:
        return k, int(refusals or 0)
    if k != cur:
        return k, 0
    return k, int(refusals or 0)


_INVENTORY_VERBS = frozenset({
    "READ", "GREP", "DOCS", "DEBUG", "FORGE", "INSTALL", "SLEEP",
    "RECORD", "VERIFY", "LINT", "VIEW", "EXECUTE_TOOL",
})

# Always allowed even during repair latch / ImportError inventory (live 19:31:
# apprentice elected SELF_IMPROVE then inventory gate refused it → rotate).
_SI_ALWAYS_VERBS = frozenset({
    "SELF_IMPROVE", "SLEEP", "SHADOW_MERGE", "APPROVE_WHITELIST",
})


def repair_latch_refusal(
    command: str,
    repair_filename: str,
    refusals_so_far: int,
    *,
    escape_after: int = REPAIR_LATCH_ESCAPE_AFTER,
    inventory_pending: bool = False,
    force_next: str = "",
) -> Tuple[Optional[str], int, str]:
    """
    Return (refusal_message_or_None, updated_refusal_count, force_next_move).

    Ghost filenames never latch. While a REAL repair target is open:
    - EXPERIMENT under a different name is refused (until escape_after).
    - PATCH of a different file is refused.
    - If inventory_pending, PATCH and same-name EXPERIMENT are also refused
      until READ/GREP/DOCS inventory of astra_tools runs.
    - SELF_IMPROVE / SLEEP always pass (AASI queue must not be blocked by repair).
    """
    fname = (repair_filename or "").strip()
    if not is_real_repair_filename(fname):
        return None, int(refusals_so_far or 0), str(force_next or "")

    verb = _verb_of(command)
    if not verb:
        return None, refusals_so_far, str(force_next or "")

    # AASI: never block the self-improve arc for science-repair inventory
    if verb in _SI_ALWAYS_VERBS:
        return None, int(refusals_so_far or 0), str(force_next or "")

    # Curriculum SI targets are not experiment ImportError repairs. Never latch
    # inventory against them (milestone 2026-08-01: blocked PATCH of open snap).
    if is_curriculum_si_path(fname):
        return None, int(refusals_so_far or 0), str(force_next or "")

    target_key = exp_key(fname)
    payload_head = _payload_of(command).split("|", 1)[0].strip()
    cmd_key = exp_key(payload_head)
    force = str(force_next or "")

    # Inventory gate (ImportError): must READ/GREP before PATCH or re-EXPERIMENT
    # (SELF_IMPROVE already passed above)
    if inventory_pending:
        if inventory_command_satisfies(command):
            # inventory done — force becomes on-target PATCH
            return None, int(refusals_so_far or 0), force_next_for_repair(
                fname, inventory_pending=False)
        # AASI: PATCH into curriculum sandbox is the apprentice arc, not
        # inventing astra_tools symbols — always allow.
        if verb == "PATCH" and is_curriculum_si_path(payload_head):
            return None, 0, ""
        if verb in ("PATCH", "EXPERIMENT"):
            req = force_next_for_repair(fname, inventory_pending=True)
            n = int(refusals_so_far or 0)
            if verb == "EXPERIMENT" and cmd_key != target_key:
                n = n + 1
            return (
                f"[REPAIR INVENTORY] ImportError repair for '{fname}'. "
                f"Do NOT PATCH or EXPERIMENT yet. Required this cycle: {req}  "
                f"then GREP: def | astra_tools. Only after inventory may I "
                f"PATCH: {fname} with symbols that actually exist. "
                f"SELF_IMPROVE is still legal if a queue/in-flight arc is open."
            ), n, req
        if verb not in _INVENTORY_VERBS:
            # Other non-inventory verbs: soft-block with same teaching
            req = force_next_for_repair(fname, inventory_pending=True)
            return (
                f"[REPAIR INVENTORY] ImportError repair for '{fname}'. "
                f"Required: {req} (or SELF_IMPROVE if a queue task is waiting)."
            ), int(refusals_so_far or 0), req
        return None, int(refusals_so_far or 0), force or force_next_for_repair(
            fname, inventory_pending=True)

    # Normal inventory verbs always pass
    if verb in _INVENTORY_VERBS:
        if inventory_command_satisfies(command) and force.upper().startswith("READ"):
            # completed forced inventory
            return None, int(refusals_so_far or 0), force_next_for_repair(
                fname, inventory_pending=False)
        return None, int(refusals_so_far or 0), force

    if verb == "PATCH":
        if cmd_key == target_key or fname in payload_head or cmd_key in exp_key(payload_head):
            return None, 0, ""  # on-target patch clears force + streak
        n = int(refusals_so_far) + 1
        if n >= escape_after:
            return None, 0, ""
        req = force_next_for_repair(fname, inventory_pending=False)
        return (
            f"[REPAIR LATCH] Active repair target is '{fname}'. "
            f"Required next: {req}  "
            f"(not a different path). "
            f"({escape_after - n} latch refusals left before escape.)"
        ), n, req

    if verb == "EXPERIMENT":
        if cmd_key == target_key:
            return None, 0, ""  # same-name re-run allowed after inventory
        n = int(refusals_so_far) + 1
        if n >= escape_after:
            return None, 0, ""  # escape
        short = target_key
        req = force_next_for_repair(fname, inventory_pending=False)
        return (
            f"[REPAIR LATCH] Active repair target is '{fname}'. "
            f"Do NOT start a new experiment under a different name. "
            f"Required next: {req}  "
            f"OR  EXPERIMENT: {short} | <fixed full script> (same name only). "
            f"({escape_after - n} latch refusals left before escape.)"
        ), n, req

    return None, int(refusals_so_far or 0), force


def import_error_inventory_hint(filename: str, exception: str) -> str:
    """Extra REPAIR TARGET text when the failure is an import/module error."""
    ex = str(exception or "")
    if not is_import_failure(ex):
        return ""
    fname = filename if is_real_repair_filename(filename) else "the failing .py"
    return (
        f" [INVENTORY REQUIRED] BLOCKER: import/symbol failure — do NOT invent APIs. "
        f"Required NEXT cycle: READ: astra_tools  then  GREP: def | astra_tools  "
        f"(or DOCS: <real library>). Only then PATCH: {fname} with symbols "
        f"that actually exist (dominant_b0 lives in astra_tools.topology, "
        f"not fractals; there is no astra_tools.datasets by default)."
    )


def result_quality(result_str: str) -> Optional[str]:
    """'bad' for failures/blocks/no-progress, 'flagged' for honesty theater."""
    if not result_str:
        return None
    upper = result_str.upper()
    if "HONESTY NOTE" in upper:
        return "flagged"
    head = result_str.strip()[:240].upper()
    if (head.startswith("ERROR:") or head.startswith("UNSUCCESSFUL")
            or head.startswith("FAILURE:") or head.startswith("FAILED")
            or head.startswith("[RETIRED]")
            or head.startswith("[SATURATED]")
            or head.startswith("[DUPLICATE]")
            or head.startswith("[REPAIR LATCH]")
            or head.startswith("[REPAIR INVENTORY]")
            or head.startswith("[REPAIR REQUIRED]")
            or head.startswith("[ALREADY RAN]")
            or head.startswith("[OVERWRITE GUARD]")
            or head.startswith("[MISSING]")
            or "[ARBITER]" in upper
            or "ABORTED BY" in upper or "BRIDGE OVERRIDE" in upper
            or "[REJECTED" in upper):
        return "bad"
    # Live 15:17: RECORD refused → meta-claim fallback returned NOTE: and
    # critic still graded RECORD with ADV +0.40. No claim created = no progress.
    if ("NO CLAIM WAS CREATED" in upper
            or "THAT IS A PLAN FOR HOW" in upper
            or "THAT IS A RESTATEMENT OF EXISTING CLAIM" in upper
            or "META-CLAIM REFUSED" in upper
            or re.search(r"NO CLAIM\s+'", upper)
            or "ERROR: NO CLAIM" in upper):
        return "bad"
    return None


# ── tool facts (cross-rotation) ─────────────────────────────────────────────

_FACT_PATTERNS = (
    (re.compile(r"ripser", re.I),
     "ripser is available; prior runs validated Betti output on simple shapes"),
    (re.compile(r"betti\s*=\s*\{[^}]*0\s*:\s*1[^}]*1\s*:\s*1", re.I),
     "circle Betti validation succeeded ({0:1, 1:1}) this session"),
    (re.compile(r"dominant_b0", re.I),
     "dominant_b0 (astra_tools.topology) has produced successful experiment output"),
    (re.compile(r"box_count_dimension|box_dimension\s*=", re.I),
     "box_count_dimension (astra_tools.fractals) has produced successful experiment output"),
    (re.compile(r"SUCCESS:\s*Installed\s+(\w+)", re.I),
     None),  # special: capture group
)


def harvest_tool_facts(existing: Sequence[str], result_str: str, *, command=None) -> List[str]:
    """Keep captured measurements; a mentioned tool does not prove availability."""
    facts = list(existing or [])
    receipt = checked_report_receipt(result_str, command)
    if receipt is None:
        return facts[-MAX_TOOL_FACTS:]
    for name, value in receipt["measurements"].items():
        fact = (f"Run {receipt['run_id']} captured {name}={value} in stdout "
                f"(source {receipt['source']['sha256']}; interpretation unverified)")
        if fact not in facts:
            facts.append(fact)
    return facts[-MAX_TOOL_FACTS:]


def format_tool_facts_block(facts: Sequence[str]) -> str:
    if not facts:
        return ""
    lines = "\n".join(f"- {f}" for f in list(facts)[-12:])
    return (
        "=== CARRIED OBSERVATIONS (historical notes without receipts remain unverified) ===\n"
        f"{lines}\n"
        "Captured stdout is execution evidence; verify tool availability and scientific "
        "interpretation separately before relying on historical notes.\n"
    )


# ── roadmap drift ───────────────────────────────────────────────────────────

def open_roadmap_steps(workspace: str) -> List[str]:
    """Return unticked roadmap step lines (text after the checkbox)."""
    if not workspace:
        return []
    candidates = (
        os.path.join(workspace, "paper", "roadmap.txt"),
        os.path.join(workspace, "roadmap.txt"),
    )
    path = next((p for p in candidates if os.path.isfile(p)), "")
    if not path:
        return []
    try:
        raw = open(path, "r", encoding="utf-8", errors="replace").read()
    except Exception:  # noqa: BLE001
        return []
    steps = []
    for line in raw.splitlines():
        m = re.match(r"\s*\[\s*\]\s*(.+)$", line)
        if m:
            steps.append(m.group(1).strip())
    return steps


def _tokens(text: str) -> set:
    return set(_WORD_RE.findall(str(text or "").lower()))


def history_aligns_with_roadmap(
    history: Sequence[Any],
    open_steps: Sequence[str],
    *,
    lookback: int = 4,
    min_jaccard: float = 0.08,
) -> bool:
    """True when recent action history shares content words with open roadmap steps."""
    if not open_steps:
        return True  # no roadmap → no drift signal
    step_toks = set()
    for s in open_steps:
        step_toks |= _tokens(s)
    # Drop ultra-generic planning words that appear in every roadmap
    step_toks -= {
        "the", "and", "for", "with", "using", "from", "into", "step",
        "project", "define", "research", "implement", "design", "collect",
        "analyze", "iterate", "based", "data", "basic", "initial",
    }
    if not step_toks:
        return True
    entries = [str(h) for h in (history or [])][-int(lookback):]
    if not entries:
        return True
    hist_toks = set()
    for e in entries:
        hist_toks |= _tokens(e)
    if not hist_toks:
        return False
    inter = len(hist_toks & step_toks)
    union = len(hist_toks | step_toks)
    if union <= 0:
        return False
    return (inter / union) >= min_jaccard or inter >= 3


def roadmap_drift_update(
    streak: int,
    history: Sequence[Any],
    workspace: str,
) -> Tuple[int, Optional[str], bool]:
    """
    Returns (new_streak, cite_message_or_None, clear_obligation).

    After ROADMAP_DRIFT_CITE_AFTER consecutive misaligned cycles → cite open step.
    After ROADMAP_DRIFT_CLEAR_AFTER → also clear obligation for one free breath.
    """
    steps = open_roadmap_steps(workspace)
    if not steps:
        return 0, None, False
    if history_aligns_with_roadmap(history, steps):
        return 0, None, False
    n = int(streak) + 1
    cite = None
    clear = False
    if n >= ROADMAP_DRIFT_CITE_AFTER:
        first = steps[0]
        cite = (
            f"ROADMAP DRIFT ({n} cycles): open step still unchecked — "
            f"'{first[:160]}'. Cite this step in my next move "
            f"(WRITE/EXPERIMENT/RESEARCH that advances it) or SLEEP. "
            f"Continuity must not lock I on off-roadmap topology thrash."
        )
    if n >= ROADMAP_DRIFT_CLEAR_AFTER:
        clear = True
        n = 0  # reset after clear
    return n, cite, clear
