"""
activate.py — wire the v4 core onto a fully-built v3 organism.

activate_v4(parts) takes the dict returned by main.build_astra() (which has
already activated the omega bridge — ALL of the predictive cortex, loom,
counterfactual, curator, coping and rotation machinery keeps working) and then:

  1. Replaces the bridge's continuity-enforcement method with the Arbiter's
     single law (instance-level rebind; the bridge object is otherwise intact).
  2. Replaces ContinuityLedger.format_for_prompt so the obligation block the
     Architect READS is rendered from the very same Directive that enforcement
     will apply. One law, one text. Ledger persistence is preserved.
  3. Wraps dreamer._execute_architect_command (outermost) with: sanitizer ->
     honesty assessment of EXPERIMENT bodies -> demonstration-grade RECORD
     rewriting -> PATCH prechecks happen inside enforcement.
  4. Registers the 'demonstration' evidence kind at ~0 weight in paper._STRENGTH.

Nothing here writes to any file in the parent folder; every change is an
in-process rebind. Root csm/ remains the untouched backup.
"""
from __future__ import annotations

import os
import re
import types
from dataclasses import dataclass, field
from typing import Any, Dict, Optional, Set

from astra_v4.arbiter import Arbiter, Directive, _verb_of
from command_model import _ANGLE_PLACEHOLDER_RE
from astra_v4 import deliberator, families, foresight, honesty, sanitizer, v4_state
import command_model as _cm

import continuity
import paper as paper_mod
import behavior_guards as _bg
import novelty_reward as _nov
from log import get_logger

log = get_logger("V4")

DEMONSTRATION_WEIGHT = 0.05
REWARD_CLAMP = 0.35          # max efficacy reward for a failed/blocked/theater cycle
KNOWN_RESULT_CLAMP = 0.05    # Tickets 11+12 known-result / stale-research

RETIREMENT_DOWNGRADES = 2    # downgrades-to-Limitation before an experiment stays dead
CLAIM_DEDUP_JACCARD = 0.7    # token overlap above which a HYPOTHESIZE is a restatement
CLAIM_SIMILAR_JACCARD = 0.35 # overlap above which we WARN (paraphrase risk) but allow
ROTATION_GRACES = 3          # extra stagnation cycles granted while repair is fresh
REPAIR_LATCH_ESCAPE_AFTER = _bg.REPAIR_LATCH_ESCAPE_AFTER

# Guard messages returned by v4_exec (not real command results). If arbiter's
# required move has been poisoned with one of these (via stale history entries
# before the outcome.py fix), skip it rather than propagating garbage text.
_GUARD_PREFIXES = (
    "[ALREADY RAN]", "[OVERWRITE GUARD]", "[RETIRED]",
    "[SATURATED]", "[DUPLICATE]", "ERROR:", "NOTE:",
)

# Gemma occasionally outputs the arbiter obligation description verbatim as a
# CONTINUITY payload (live 2026-06-16 18:15: "CONTINUITY: DRAFT - a supported
# claim has no paper section..."). Burns a full cycle on a no-op report.
# Detect the pattern so the fallback fires the real required move instead.
_OBL_TEXT_RE = re.compile(
    r"(DRAFT|RECORD|VERIFY|REPAIR|EVIDENCE|RESEARCH BUDGET)"
    r"\s*[-:]\s*(a supported claim|an experiment|a claim has evidence|"
    r"a claim needs|research moves|sources that|broken)",
    re.IGNORECASE,
)

# NameError auto-import rescue: canonical import for common aliases. The 9B
# habitually writes plotting/maths code and forgets the import (live 01:05:
# `plt.figure()` -> NameError; she then spent 3 cycles failing to insert the
# import via replace-only PATCH). Missing imports are mechanical, not logic -
# the same class the artificer's docstring/dedent rescues already own.
_AUTO_IMPORTS = {
    "plt": "import matplotlib.pyplot as plt",
    "np": "import numpy as np",
    "pd": "import pandas as pd",
    "json": "import json",
    "random": "import random",
    "math": "import math",
    "os": "import os",
    "re": "import re",
    "nx": "import networkx as nx",
}
_NAME_ERROR_RE = re.compile(r"NameError: name '(\w+)' is not defined")


@dataclass
class V4Core:
    arbiter: Arbiter
    workspace: str
    dreamer: Any
    bridge: Any
    last_experiment: Optional[tuple] = None    # (name, Assessment or None)
    # honest-reward bookkeeping (set by the executor, consumed by the next
    # efficacy update): None | 'bad' | 'flagged'
    pending_reward_clamp: Optional[str] = None
    pending_reward_cap: Optional[float] = None
    ran_signatures: Set[str] = field(default_factory=set)
    # LOOP FINE (Jasper 2026-07-14): escalating penalty for repeating behaviour.
    # pending_loop_fine = escalation LEVEL for THIS cycle (0 = none), consumed by the
    # next critic resolve + efficacy update; loop_tracker is the per-core rolling memory
    # of recent concept signatures. Transient (NOT persisted by v4_state). Kill-switch:
    # ASTRA_LOOP_FINE=1.
    pending_loop_fine: int = 0
    loop_tracker: Any = None
    # claims that already received demonstration evidence this session.
    # A second demonstration RECORD on the same claim is redirected to CITE
    # or a real experiment instead of silently stacking zero-weight evidence.
    # Live 2026-06-20: C3 was RECORDed with demonstration evidence 3 times
    # in consecutive cycles because the claim stayed unsettled and the
    # evidence-mode obligation kept re-forming.
    demo_recorded_claims: Set[str] = field(default_factory=set)
    # stagnation-rotation graces while a fresh repair is in flight
    rotation_graces_left: int = 3
    graces_title: str = ""
    # experiment retirement: PATCHing a script resets the root 2-strike budget,
    # so a broken instrument can resurrect forever (live 2026-06-11: the
    # bridging_tension scan was downgraded to a Limitation 6+ times across 4
    # project rotations, ~5 hours). Twice-downgraded names stay dead.
    downgrade_counts: Dict[str, int] = field(default_factory=dict)
    retired_experiments: Set[str] = field(default_factory=set)
    # foresight calibration: how often her success/failure forecasts are right
    forecast_hits: int = 0
    forecast_misses: int = 0
    claim_families: Dict[str, dict] = field(default_factory=dict)
    # files the root has refused as not-found ("phantom files": a failed WRITE
    # leaves a .json RESULT_REF but no .py; live 22:40-01:02 she DEBUGed the
    # nonexistent exp_optimize_s_with_tension.py for ~8 cycles + a cognitive
    # reset, and the bridge's DEBUG nudge steered her INTO the phantom)
    missing_files: Set[str] = field(default_factory=set)
    # experiments that SUCCEEDED this session: re-running them burns a cycle
    # on data we already have. Cleared on project rotation.
    ran_this_session: Set[str] = field(default_factory=set)
    # Repair latch: consecutive escape-EXPERIMENT refusals while a repair
    # target is active. Escape after REPAIR_LATCH_ESCAPE_AFTER.
    repair_latch_refusals: int = 0
    repair_latch_key: str = ""
    force_next_move: str = ""
    # Durable tool facts that SURVIVE project rotation (ripser validated, etc.).
    tool_facts: list = field(default_factory=list)
    # Consecutive cycles whose actions ignore open roadmap steps.
    roadmap_drift_streak: int = 0


def _live_directive(core: V4Core) -> Directive:
    project = core.dreamer.brain.state.load_project()
    try:
        claims = list(core.dreamer._open_paper()._data.get("claims") or [])
    except Exception:  # noqa: BLE001
        claims = []
    return core.arbiter.decide(project, claims)


# ---------------------------------------------------------------- enforcement
def _make_enforce(core: V4Core):
    def v4_enforce(self, original_exec, command, *args, **kwargs):
        """Same contract as OmegaBridge._enforce_continuity_obligation:
        return None to pass through, or a result string to short-circuit."""
        # Verbs that must stay legal even when the law cannot be read:
        # without them a broken arbiter would be unfixable from inside.
        _REPAIR_VERBS = {"READ", "GREP", "DEBUG", "LINT", "PATCH",
                         "CONTINUITY", "DOCS"}
        try:
            directive = core.arbiter.current() or _live_directive(core)
        except Exception as e:  # noqa: BLE001
            # The arbiter IS the law. "Could not consult it" is not
            # "permitted": this used to return None, so every command ran
            # unchecked for as long as the outage lasted, and at DEBUG
            # level nobody saw it. Refuse, loudly, but leave the repair
            # verbs open so the outage can be diagnosed and fixed.
            _v = _verb_of(command)
            log.warning(f"[V4] arbiter unavailable ({type(e).__name__}: "
                        f"{e}) -- enforcement is failing CLOSED; only "
                        f"{sorted(_REPAIR_VERBS)} are legal until it "
                        f"answers again")
            if _v in _REPAIR_VERBS:
                return None
            return (
                f"BLOCKED: I cannot reach my own arbiter right now "
                f"({type(e).__name__}), so I cannot tell whether {_v} is "
                f"legal this cycle. I am not running it unchecked. "
                f"Diagnose the law first: READ or DEBUG, then PATCH."
            )
        if directive.mode == "free":
            return None
        verb = _verb_of(command)
        if verb == "PATCH":
            target = str(command).split(":", 1)[-1].split("|", 1)[0].strip()
            if (_exp_key(target) in core.retired_experiments
                    and directive.mode != "repair"):
                # In repair mode we MUST allow PATCH so a broken/retired
                # experiment script can actually be fixed. Outside repair
                # mode it is still wasted effort to patch a retired script.
                try:
                    self._record_continuity_rejection(verb, directive.mode,
                                                      directive.required)
                except Exception:  # noqa: BLE001
                    pass
                return (f"[RETIRED] {target} is a retired Limitation - patching "
                        f"it is wasted effort; it will not be re-run. Build a "
                        f"new instrument under a different name instead.")
        if directive.permits(command):
            # Reuse the proven placeholder guard for RECORD/CITE evidence.
            try:
                if self._continuity_allowed_command_is_placeholder(
                        directive.mode, verb, command):
                    return self._continuity_rejection(
                        verb, directive.mode, directive.required,
                        "placeholder evidence is not durable research progress")
            except Exception as _pe:  # noqa: BLE001
                # A placeholder check that could not run has not passed.
                # `pass` here let the placeholder through on exactly the
                # cycle the guard broke -- refuse instead.
                log.warning(f"[V4] placeholder guard failed for {verb}: "
                            f"{type(_pe).__name__}: {_pe} -- refusing")
                return self._continuity_rejection(
                    verb, directive.mode, directive.required,
                    "the placeholder-evidence guard could not be evaluated, "
                    "so this evidence is unverified")
            if verb == "PATCH":
                teaching = deliberator.precheck_patch(
                    _patch_precheck_root(core, command), command)
                if teaching:
                    try:
                        self._record_continuity_rejection(
                            verb, directive.mode, directive.required)
                    except Exception:  # noqa: BLE001
                        pass
                    return teaching
            # Repair latch: legal mode still forbids *escape* EXPERIMENTs
            # while a concrete repair target is open (live fractal thrash).
            _latch = _repair_latch_check(core, command)
            if _latch is not None:
                try:
                    self._record_continuity_rejection(
                        verb, directive.mode, directive.required)
                except Exception:  # noqa: BLE001
                    pass
                return _latch
            return None
        # Live 2026-06-10 23:31/23:59: a record_experiment obligation blocked
        # the very ANALYSIS experiments needed to compute the recordable number
        # (curve fits / derivatives over paper/figures artifacts). Analyzing
        # the pending result IS part of recording it.
        if (verb == "EXPERIMENT" and directive.mode == "record_experiment"
                and _reads_artifacts(command)):
            return None
        # Run 66 (Jasper: "arbiter mode-cycle carve-out"). Live 2026-07-20
        # 18:02/18:04: a CONCRETE, ready PATCH to fix her broken fractal script
        # was hard-blocked because mode=record_experiment, turning a correct
        # repair instinct into duplicate-HYPOTHESIZE thrash. The mode wheel
        # sequences the scientific loop, but a ready repair -- real file, real
        # matching old/new bytes, PROVEN by the SAME precheck the legal path
        # runs -- is worth more than forcing the wheel. Allow it despite a
        # forbidding mode, EXCEPT self_improve (its latch must stay dominant).
        # A placeholder / non-matching PATCH still falls through to refusal.
        # Kill-switch ASTRA_PATCH_CARVEOUT=0.
        if (verb == "PATCH" and directive.mode != "self_improve"
                and os.environ.get("ASTRA_PATCH_CARVEOUT", "1") == "1"):
            _carve_teach = deliberator.precheck_patch(
                _patch_precheck_root(core, command), command)
            if not _carve_teach:
                log.info(f"[ARBITER] PATCH carve-out: concrete ready repair "
                         f"allowed despite mode={directive.mode}")
                return None
        # Verb not legal this cycle: refuse, and TEACH the full legal set so
        # the next cycle has options instead of a guessing game.
        try:
            self._record_continuity_rejection(verb, directive.mode, directive.required)
        except Exception:  # noqa: BLE001
            pass
        _info_hint = ""
        if verb in ("RESEARCH", "SEARCH"):
            # Second skin (live 2026-07-08 21:13-21:17): repair mode blocked
            # RESEARCH/SEARCH while the failure was epistemic (nx.betti_number
            # does not exist) -- she needed the manual, not the wrench, and the
            # refusal never told her the manual is always open. Translate the
            # informational intent to its always-legal expressions.
            _info_hint = (" Your intent looks informational -- READ/DOCS/GREP are"
                          " ALWAYS legal, even now: DOCS: <library-or-API> looks up"
                          " correct usage (e.g. DOCS: ripser), READ: <file> shows"
                          " real content, GREP: <pattern> finds where things live.")
        log.warn(f"[ARBITER] blocked {verb}; mode={directive.mode}")
        return (f"[ARBITER] {verb or 'that command'} is not a legal move this "
                f"cycle. {directive.legal_moves_line()}. Active obligation "
                f"'{directive.mode}' - suggested: "
                f"{directive.required or '(see obligation block)'}{_info_hint}")
    return v4_enforce


# ---------------------------------------------------------------- prompt law
def _patch_prompt(core: V4Core) -> None:
    def v4_format(self, project=None, *, claims=None):
        obligation = None
        if project is not None:
            try:   # preserve the ledger's persistence side-effects
                obligation = self.update_from_project(project, claims=claims)
            except Exception:  # noqa: BLE001
                obligation = None
        try:
            d = core.arbiter.decide(project or {}, list(claims or []))
            if d.mode == "free":
                base = ("No active obligation. Follow your strongest open "
                        "question; HYPOTHESIZE before you EXPERIMENT.")
            else:
                base = d.prompt_block
        except Exception as e:  # noqa: BLE001
            log.debug(f"arbiter prompt fallback: {e}")
            base = continuity.format_obligation_for_prompt(obligation)
        try:
            if obligation and isinstance(obligation, dict):
                reason = str(obligation.get("reason") or "")
                if "ROADMAP DRIFT" in reason and "ROADMAP DRIFT" not in str(base):
                    base = str(base) + "\n" + reason
        except Exception:  # noqa: BLE001
            pass
        try:
            force = str(getattr(core, "force_next_move", "") or "").strip()
            if force:
                base = (str(base) + "\n"
                        f"FORCED NEXT MOVE (repair latch): {force}\n"
                        "Issue this (or READ/GREP inventory) before any new-name "
                        "EXPERIMENT. Escape EXPERIMENTs are blocked.")
        except Exception:  # noqa: BLE001
            pass
        try:
            facts = list(getattr(core, "tool_facts", None) or [])
            block = _bg.format_tool_facts_block(facts)
            if block:
                base = str(base) + "\n" + block
        except Exception:  # noqa: BLE001
            pass
        return base
    continuity.ContinuityLedger.format_for_prompt = v4_format


# ----------------------------------------------------------- executor wrapper
_PAYLOAD_RE = re.compile(r"^\s*[A-Z_]+\s*:\s*(.*)$", re.IGNORECASE | re.DOTALL)

_ARTIFACT_READ_RE = re.compile(
    r"paper[/\\]figures[/\\]|read_csv\(|read_json\(|loadtxt\(|genfromtxt\(")


def _reads_artifacts(command: str) -> bool:
    """True when an EXPERIMENT body consumes recorded artifacts (analysis)
    rather than only generating fresh synthetic data."""
    return bool(_ARTIFACT_READ_RE.search(str(command or "")))


_WORD_RE = re.compile(r"[a-z0-9]+")


def _token_jaccard(a: str, b: str) -> float:
    ta = set(_WORD_RE.findall(str(a).lower()))
    tb = set(_WORD_RE.findall(str(b).lower()))
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def _duplicate_claim(core: V4Core, text: str):
    """Return the existing claim dict this hypothesis restates, if any.
    Live 2026-06-10 23:00-00:05: C1, C4, C6 and C7 were the SAME sentence,
    re-registered every time a RECORD failed for want of a claim id."""
    try:
        claims = list(core.dreamer._open_paper()._data.get("claims") or [])
    except Exception:  # noqa: BLE001
        return None
    best, best_score = None, 0.0
    for claim in claims:
        score = _token_jaccard(text, str(claim.get("text") or ""))
        if score > best_score:
            best, best_score = claim, score
    if best is not None and best_score >= CLAIM_DEDUP_JACCARD:
        return best
    return None


def _similar_claim(core: V4Core, text: str):
    """Paraphrase-tier match: above CLAIM_SIMILAR_JACCARD but below the hard
    dedup threshold. Returns the most similar claim or None."""
    try:
        claims = list(core.dreamer._open_paper()._data.get("claims") or [])
    except Exception:  # noqa: BLE001
        return None
    best, best_score = None, 0.0
    for claim in claims:
        score = _token_jaccard(text, str(claim.get("text") or ""))
        if score > best_score:
            best, best_score = claim, score
    if best is not None and CLAIM_SIMILAR_JACCARD <= best_score < CLAIM_DEDUP_JACCARD:
        return best
    return None


def _result_quality(result_str: str) -> Optional[str]:
    """'bad' for failures/blocks/no-progress, 'flagged' for honesty theater.

    Delegates to behavior_guards so meta-claim / no-claim RECORD fallbacks
    (live 15:17 ADV +0.40 on a refused RECORD) clamp like hard failures.
    """
    return _bg.result_quality(result_str)


def _project_history(core: "V4Core") -> list:
    try:
        project = core.dreamer.brain.state.load_project()
        return list(project.get("history") or [])
    except Exception:  # noqa: BLE001
        return []


def _active_repair_filename(core: "V4Core") -> str:
    """Unresolved REAL repair target .py (ghost names never returned)."""
    history = _project_history(core)
    bridge = getattr(core, "bridge", None)
    if bridge is not None and hasattr(bridge, "_active_repair_target"):
        try:
            t = bridge._active_repair_target(history)
            if t and _bg.is_real_repair_filename(str(t.get("filename") or "")):
                return str(t["filename"])
        except Exception:  # noqa: BLE001
            pass
    return _bg.active_repair_filename(history)


def _repair_latch_check(core: "V4Core", command) -> Optional[str]:
    """Ban escape EXPERIMENTs; force inventory/PATCH; ignore ghost targets."""
    history = _project_history(core)
    fname = _active_repair_filename(core)
    if not _bg.is_real_repair_filename(fname):
        return None

    key, refusals = _bg.stable_latch_key_update(
        getattr(core, "repair_latch_key", "") or "",
        fname,
        int(getattr(core, "repair_latch_refusals", 0) or 0),
    )
    core.repair_latch_key = key
    core.repair_latch_refusals = refusals

    inv_pending = _bg.repair_needs_inventory(history)
    force = str(getattr(core, "force_next_move", "") or "")

    msg, n, new_force = _bg.repair_latch_refusal(
        str(command or ""),
        fname,
        refusals,
        escape_after=REPAIR_LATCH_ESCAPE_AFTER,
        inventory_pending=inv_pending,
        force_next=force,
    )
    core.repair_latch_refusals = n
    if new_force is not None:
        core.force_next_move = new_force or ""
    if msg:
        if not core.force_next_move:
            core.force_next_move = _bg.force_next_for_repair(
                fname, inventory_pending=inv_pending)
        if core.force_next_move and "Required next" not in msg:
            msg = msg.rstrip() + f" Required next: {core.force_next_move}"
        log.info(f"[V4] repair latch refused: {msg[:120]}")
        return msg
    if _verb_of(command) in ("PATCH", "EXPERIMENT") and n == 0:
        payload = _payload_of(command).split("|", 1)[0].strip()
        if _exp_key(payload) == _exp_key(fname):
            core.force_next_move = ""
        elif _verb_of(command) == "EXPERIMENT" and _exp_key(payload) != _exp_key(fname):
            log.info(f"[V4] repair latch ESCAPE after refusals — allowing "
                     f"new EXPERIMENT while target '{fname}' still open.")
            core.force_next_move = ""
            core.repair_latch_key = ""
    if _bg.inventory_command_satisfies(str(command or "")):
        log.info("[V4] repair inventory satisfied — PATCH of target now allowed.")
    return None


def _payload_of(command: str) -> str:
    m = _PAYLOAD_RE.match(str(command or ""))
    return m.group(1) if m else ""


def _predict_refusal(core: V4Core, command) -> Optional[str]:
    """Deterministic preview of refusals v4 itself would issue. MUST be a
    SUBSET of real refusals (never stricter), so a failed retry simply falls
    through to identical behavior. Live runs 4-6: every refusal burned a full
    cycle (forecast + monologue + reward) before the teaching text arrived."""
    verb = _verb_of(command)
    # General guard: if the payload starts with obligation-description text
    # ("ACTIVE OBLIGATION: RECORD - ...", "REQUIRED NEXT MOVE:", etc.)
    # the command was built from corrupted result_hint data. Any verb with
    # this payload is wrong; refuse it so the fallback is discarded.
    _raw_payload = _payload_of(command).lstrip()
    if re.match(r"ACTIVE\s+OBLIGATION\s*:", _raw_payload, re.IGNORECASE):
        return (
            "ERROR: command payload is an obligation-description string, not real "
            "content — the result_hint was corrupted. Issue the actual "
            f"{verb} command with substantive content instead."
        )
    # Repair latch / inventory / force-next mirror (peek only).
    try:
        history = _project_history(core)
        fname = _active_repair_filename(core)
        if _bg.is_real_repair_filename(fname) and verb in (
                "EXPERIMENT", "PATCH", "READ", "GREP", "DOCS", "SYNTHESIZE",
                "RESEARCH", "HYPOTHESIZE", "RECORD", "WRITE"):
            inv = _bg.repair_needs_inventory(history)
            msg, _n, _f = _bg.repair_latch_refusal(
                str(command or ""), fname,
                int(getattr(core, "repair_latch_refusals", 0) or 0),
                escape_after=REPAIR_LATCH_ESCAPE_AFTER,
                inventory_pending=inv,
                force_next=str(getattr(core, "force_next_move", "") or ""),
            )
            if msg is not None:
                return msg
    except Exception:  # noqa: BLE001
        pass
    d = core.arbiter.current()
    if (d is not None and not d.permits(command)
            # the enforce path has an analysis-experiment exception in record
            # mode - do not predict what enforcement might allow
            and not (d.mode == "record_experiment" and verb == "EXPERIMENT")
            # Run 66: enforce allows a concrete ready PATCH despite mode; the
            # predictor MUST stay a subset, so never pre-refuse PATCH here.
            and not (verb == "PATCH" and d.mode != "self_improve"
                     and os.environ.get("ASTRA_PATCH_CARVEOUT", "1") == "1")):
        _pi_hint = ""
        if verb in ("RESEARCH", "SEARCH"):
            _pi_hint = (" Informational intent? READ/DOCS/GREP are ALWAYS legal:"
                        " try DOCS: <library-or-API> or READ: <file> instead.")
        return (f"[ARBITER] {verb} is illegal this cycle (mode={d.mode}). "
                + d.legal_moves_line() + _pi_hint)
    if verb in ("EXPERIMENT", "PATCH"):
        target = _payload_of(command).split("|", 1)[0].strip()
        if _exp_key(target) in core.retired_experiments:
            # Task-21 fix: PATCH is allowed on retired experiments in repair
            # mode so a broken script can actually be fixed. Mirror the bridge
            # enforcement condition exactly so _predict_refusal stays a strict
            # subset (never stricter) of real enforcement.
            _cur = core.arbiter.current()
            if not (verb == "PATCH" and _cur is not None
                    and _cur.mode == "repair"):
                return (f"[RETIRED] '{target}' is permanently retired - it will be "
                        f"refused. Use a NEW name or CITE literature.")
    if verb in ("DEBUG", "PATCH", "EXPERIMENT", "READ"):
        payload = _payload_of(command)
        target = payload.split("|", 1)[0].strip()
        body = payload.split("|", 1)[1] if "|" in payload else ""
        creates_file = verb == "EXPERIMENT" and len(body.strip()) > 40
        if verb == "READ" and not target.endswith(".py"):
            target = ""  # only python sources share the not-found refusal
        if not creates_file and _exp_key(target) in getattr(core, "missing_files", set()):
            # Self-heal against ground truth (live 2026-07-08 22:15-22:27): the
            # missing_files belief PERSISTS across restarts, but the workspace
            # persists too -- a script written in a prior session is physically
            # on disk now. Refusing to READ/DEBUG/PATCH a file that actually
            # exists burned cycles (she READ exp_betti_analyzer.py and was told
            # it "does not exist on disk" while the artificer had just written
            # it). Verify before asserting absence; if present, drop the stale
            # belief and let the command through.
            _base = target if target.endswith(".py") else target + ".py"
            _on_disk = None
            try:
                _on_disk = deliberator._find_file(core.workspace, _base)
            except Exception:  # noqa: BLE001
                _on_disk = None
            if _on_disk:
                try:
                    core.missing_files.discard(_exp_key(target))
                    v4_state.save(core)
                except Exception:  # noqa: BLE001
                    pass
            else:
                return (f"[MISSING] '{target}' does not exist on disk - the root "
                        f"already refused it as not-found (its earlier WRITE never "
                        f"succeeded; only a .json result stub exists). DEBUG/PATCH "
                        f"cannot fix a file that was never written. Either CREATE it: "
                        f"`EXPERIMENT: {target} | <full multi-line script>`, or run an "
                        f"experiment that actually exists.")
    if verb == "HYPOTHESIZE":
        text = _payload_of(command).strip()
        sat = families.would_saturate(core, text)
        if sat is not None:
            return sat
        dup = _duplicate_claim(core, text)
        if dup is not None:
            cid = str(dup.get("id") or "?")
            return (f"[DUPLICATE] restates existing claim {cid}; no new claim "
                    f"would be created. RECORD/VERIFY {cid} instead.")
    if verb == "CONTINUITY":
        # Live 2026-06-16 18:15: Gemma echoed the arbiter obligation text as the
        # CONTINUITY payload. Refuse it so the fallback uses the real required move.
        if _OBL_TEXT_RE.search(_payload_of(command)):
            return (
                "ERROR: you echoed the obligation description as a command — "
                "that text tells you what to DO, not a verb to issue. "
                "Issue the actual command directly: DRAFT, RECORD, VERIFY, etc."
            )
    # EXPERIMENT/WRITE/FORGE/PATCH: if the body is still an angle-bracket
    # placeholder (<rewrite the full script cleanly>, <exact old line>, etc.)
    # OR a prose placeholder (exact old failing line, fixed line — from
    # continuity._repair_next_move) preflight will abort it. Detect here so
    # the deterministic fallback path discards the broken template instead of
    # spinning in a preflight loop.
    if verb in ("EXPERIMENT", "WRITE", "FORGE", "PATCH"):
        _body_for_ph = _payload_of(command)
        _parts_for_ph = _body_for_ph.split("|")
        # Check all content after the filename for angle-bracket placeholders
        # (part[1] = old text, part[2] = new text for PATCH — must check both)
        _body_tail = "|".join(_parts_for_ph[1:]) if len(_parts_for_ph) > 1 else _body_for_ph
        if _ANGLE_PLACEHOLDER_RE.search(_body_tail):
            return (
                f"ERROR: {verb} body still contains an angle-bracket placeholder "
                f"— replace it with real content before issuing the command."
            )
        # For PATCH: also catch prose placeholders in old/new fields
        # (e.g. continuity._repair_next_move emits
        # `PATCH: file | exact old failing line | fixed line`)
        if verb == "PATCH" and len(_parts_for_ph) >= 3:
            _patch_cmd = _cm.parse_command(str(command) if hasattr(command, '__str__') else command)
            if _patch_cmd and _cm._patch_has_prose_placeholder(_patch_cmd):
                return (
                    "ERROR: PATCH old/new fields are still prose placeholders "
                    "(e.g. 'exact old failing line'). Copy the exact bytes from "
                    "the file using READ or the repair excerpt, then PATCH with "
                    "the literal old and new lines."
                )
    if verb == "RECORD":
        # Live 2026-06-11 21:15 + 21:26 (and twice the previous run): RECORD
        # against a not-yet-hypothesized claim id burns a full cycle on a
        # mechanical error the root will definitely raise.
        cid = _payload_of(command).split("|", 1)[0].strip()
        # Live 2026-06-16 16:07: she recorded literal '<result>' as the evidence
        # body because she hadn't READ the output yet. Unfilled template
        # placeholders produce junk evidence that poisons the paper permanently.
        _record_parts = _payload_of(command).split("|", 2)
        _body = _record_parts[1].strip() if len(_record_parts) > 1 else ""
        _ph_m = re.search(r"<(?:result|evidence|value|number|data|your[_ \w]+)>",
                          _body, re.IGNORECASE)
        if _ph_m:
            return (f"ERROR: RECORD body for {cid} is still a template placeholder "
                    f"({_ph_m.group()!r}). READ the experiment output file first "
                    f"to get the actual numbers, then RECORD with the real finding. "
                    f"Placeholder evidence corrupts the paper permanently.")
        try:
            claims = list(core.dreamer._open_paper()._data.get("claims") or [])
        except Exception:  # noqa: BLE001
            claims = []
        ids = {str(c.get("id") or "").strip().upper() for c in claims if c.get("id")}
        if ids and cid.upper() not in ids:
            # Ticket 10: do NOT refuse when the executor can auto-bind
            # (sole open claim or best text-match). Refusing here starved
            # RECORD of reward and taught the actor to avoid it.
            _can_bind = False
            try:
                _paper = core.dreamer._open_paper()
                _bound = _paper.resolve_record_target(cid, _body)
                _can_bind = _bound is not None
            except Exception:  # noqa: BLE001
                open_cs = [
                    c for c in claims
                    if str(c.get("status") or "") in ("hypothesis", "uncertain")
                ]
                _can_bind = len(open_cs) == 1
            if not _can_bind:
                return (f"ERROR: no claim '{cid[:60]}'. HYPOTHESIZE it first, or use "
                        f"one of these existing claim ids: "
                        + ", ".join(sorted(ids, key=_claim_sort_key, reverse=True)[:5]) + ".")
            # else fall through — executor will AUTO-BOUND and record
    return None


def _inner_retry(core: V4Core, command, refusal: str) -> Optional[str]:
    """One cheap re-decision INSIDE the cycle instead of burning the next one.
    Deterministic law as the critic, the LLM only as the reviser - the
    draft->critique->revise wishlist item in its safe, degenerate form."""
    try:
        llm = core.dreamer.brain.llm
        # Live 2026-06-12 01:15-02:21: 9 predictions, 9x "no parsable
        # command" - gemma answers the old prompt with prose/analysis. Give
        # it the exact output shape, an example, and channel the completion.
        out = llm.query(
            f"COMMAND: {str(command)[:300]}\n"
            f"REFUSAL: {refusal[:600]}\n\n"
            f"The command above was refused before execution. Issue ONE "
            f"different command that the refusal allows. Your entire reply "
            f"must be a single line of the exact form `VERB: payload` and "
            f"nothing else - no reasoning, no markdown, no quotes.\n"
            f"Example of a complete, correct reply:\n"
            f"VERIFY: C44\n\n"
            f"Corrected command:",
            system="You repair refused agent commands. Output exactly one "
                   "line of the form `VERB: payload`. Never explain.",
            temp=0.2, max_tokens=220)
        # Live 2026-06-11 21:40-21:58: 4 predictions, 0 replacements - the
        # model wraps its answer ("FINAL COMMAND: HYPOTHESIZE: ...") so the
        # first-line-with-a-colon parse yielded no verb and the revision was
        # silently discarded. Scan ALL lines, strip wrappers, demand a verb.
        line = ""
        for raw in str(out or "").splitlines():
            cand = raw.strip().strip("`").strip()
            cand = re.sub(r"^(?:FINAL\s+COMMAND|COMMAND|ACTION)\s*:\s*", "",
                          cand, flags=re.IGNORECASE)
            cand = cand.lstrip("-*> ").strip()
            if cand and _verb_of(cand):
                line = cand
                break
        if not line or len(line) > 400:
            sample = " / ".join(str(out or "").strip().splitlines()[:2])[:120]
            log.info(f"[V4] inner retry: reviser output had no parsable "
                     f"command (got: {sample!r}).")
            return None
        line = sanitizer.clean_command(line)
        if _predict_refusal(core, line) is None:
            log.info(f"[V4] inner retry: refused {_verb_of(command)} replaced "
                     f"in-cycle -> {line[:90]}")
            return line
        log.info("[V4] inner retry: revision still illegal - discarded.")
    except Exception as e:  # noqa: BLE001
        log.info(f"[V4] inner retry skipped ({type(e).__name__}).")
    return None


def _fallback_rate_limited(core, fallback: str, window: float = 600.0) -> bool:
    """True when this exact deterministic-fallback command was already
    substituted within `window` seconds -- records the use otherwise.

    Live 2026-07-09 13:09 (and 12:47, 12:48, 12:49): every refused duplicate
    HYPOTHESIZE substituted the SAME required-move RESEARCH, and because the
    substitution happens INSIDE the executor (after preflight already ran on
    the original command), it bypassed every repeat cap and re-searched the
    identical query for the Nth time. One substitution per fallback text per
    window; suppressed repeats pass the original through to enforcement,
    whose refusal message teaches."""
    import time as _fb_time
    hist = getattr(core, "_fallback_history", None)
    if hist is None:
        hist = {}
        try:
            core._fallback_history = hist
        except Exception:  # noqa: BLE001
            return False
    last = hist.get(fallback, 0.0)
    if (_fb_time.time() - last) < window:
        return True
    hist[fallback] = _fb_time.time()
    return False


def _fallback_exhausted(core, fallback, cap: int = 3) -> bool:
    """Run 46 (2026-07-13, Bug N): the 10-min rate limit never caught the
    all-night treadmill because the SAME required-move fallback was
    re-substituted at >10-min spacing -- ~25 aborted repeats of one
    contaminated RESEARCH query, 5 hours, zero progress. A fallback that has
    already been substituted `cap` times this process has proven it cannot
    advance the project; refusing to substitute it again hands the cycle
    back to the teaching messages instead of feeding the loop."""
    counts = getattr(core, "_v4_fb_counts", None)
    if counts is None:
        counts = {}
        try:
            core._v4_fb_counts = counts
        except Exception:  # noqa: BLE001
            return False
    return counts.get(fallback, 0) >= cap


def _fallback_count(core, fallback) -> None:
    """Increment the per-process substitution counter for this fallback."""
    try:
        core._v4_fb_counts[fallback] = core._v4_fb_counts.get(fallback, 0) + 1
    except Exception:  # noqa: BLE001
        pass


_META_CLAIM_MARKERS = (
    "project scope", "research question", "scope and objectives",
    "the existing literature", "key findings from the literature",
    "literature review", "best practices for defining",
    "objectives in a document",
    # The duplicate-hypothesis fallback's own phrasing (live 2026-07-09
    # 16:53: C4/C5 were "result=0.58... indicates a specific testable claim
    # worth recording" -- a sentence ABOUT recording, registered as science).
    "testable claim worth recording", "indicates a specific testable claim",
)


def _meta_claim_rejection(text: str):
    """Refuse HYPOTHESIZE payloads that are PLANS, not claims (or None).

    Live 2026-07-09 13:16-13:30: C9/C10/C11 were all variants of "define the
    project scope / synthesize key findings / formulate a research question"
    -- tasks about doing research, not claims about the world. Meta-claims
    can never earn experimental evidence, so the obligation loop dedupes
    them forever, and every dedupe fired the deterministic fallback: the
    treadmill fed itself. A claim must name an observable the world could
    contradict; planning already lives in the roadmap."""
    low = " ".join(str(text).lower().split())
    hit = next((m for m in _META_CLAIM_MARKERS if m in low), None)
    if hit is None:
        return None
    return (
        f"NOTE: that is a PLAN for how to do research (\"{hit}\"), not a "
        f"testable claim about the world -- no claim was created. A claim "
        f"names an observable reality could contradict, e.g. 'the Betti-1 "
        f"count of the topic graph rises as documents are shuffled'. Your "
        f"roadmap already holds the plan; advance it instead: EXPERIMENT "
        f"(compute a number on local data) or FORGE (build the instrument "
        f"you are missing)."
    )


def _wrap_executor(core: V4Core) -> None:
    orig_exec = core.dreamer._execute_architect_command   # bridge-wrapped bound callable

    def v4_exec(command, *args, **kwargs):
        command = sanitizer.clean_command(command)
        # Run 47 (live 2026-07-13 14:46-16:51): refused cycles logged
        # "[CRITIC] resolve skipped" ~40x -- the critic was BLIND to exactly
        # the cycles with the strongest signal (refusals reliably earn the
        # 0.35 clamp), which is why calibration could not beat the
        # constant-mean baseline. Register the forecast for the verb she
        # EMITTED before any refusal can return early; if the command (or a
        # substitute) actually executes, dream_exec re-notes the executed
        # verb and only that final pending is graded.
        try:
            _omega0 = getattr(getattr(core.dreamer, "brain", None), "omega", None)
            _crit0 = getattr(_omega0, "critic", None)
            if _crit0 is not None:
                _verb0 = _verb_of(command)
                if _verb0:
                    _crit0.note_command(_verb0)
        except Exception as _c0e:  # noqa: BLE001
            log.info(f"[CRITIC] pre-refusal note skipped: {_c0e}")
        refusal = _predict_refusal(core, command)
        if refusal is not None:
            log.info(f"[V4] refusal predicted pre-execution: {refusal[:90]}")
            # Live 2026-06-16: _predict_refusal is deterministic (wrong mode,
            # retired experiment, placeholder text, obligation text). The inner
            # retry consistently returns "Cognitive error: neural link severed"
            # (6/6 refused commands in the session) — wasting a full LLM call
            # each time. Skip it and go straight to the required-move fallback.
            # _inner_retry is still used when the BRIDGE refuses (not predicted),
            # giving the LLM a chance to reformulate for non-deterministic cases.
            # Run 38 (live 2026-07-12 08:23-08:31): the passive apprentice
            # offer rendered twice and was ignored twice -- the continuity
            # obligation out-shouts a suggestion. A refused move is a FREE
            # cycle: spend it electing the pre-approved apprentice task
            # instead of another lap of the research treadmill. The election
            # is rate-limited and only fires when no session is in flight;
            # the arc itself (PATCH from shown bytes, --post) stays hers.
            _appr_done = False
            try:
                _appr = core.dreamer._si_queue_head()
                _appr_open = (core.dreamer._si_reconcile_inflight()[0]
                              is not None)
            except Exception:  # noqa: BLE001
                _appr, _appr_open = None, False
            if _appr_open:
                # Run 46 (2026-07-13, Bug O): a refused cycle is a FREE
                # cycle, and an apprentice arc ALREADY in flight outranks any
                # fallback research. The all-night deadlock happened because
                # SATURATED refusals returned before
                # _execute_architect_command ever ran, so the auto-complete
                # inside it never saw those cycles and the banner rode every
                # prompt. The helper stands aside for compliant commands, is
                # idempotent, backoff-rate-limited, and runs the full
                # precheck/verify/eval/commit gate.
                try:
                    _arc = core.dreamer._maybe_autocomplete_apprentice(command)
                except Exception:  # noqa: BLE001
                    _arc = None
                if _arc is not None:
                    log.info("[V4] refused cycle spent closing the in-flight "
                             "apprentice arc.")
                    return _arc
                # 2026-07-26: when --post (or zero-byte attempts) already
                # failed once, escalate fallback to --rollback and NEVER
                # suppress it (rate-limit/exhaust used to pass the illegal
                # original verb through → permanent SI deadlock).
                try:
                    _si_snap, _ = core.dreamer._si_reconcile_inflight()
                except Exception:  # noqa: BLE001
                    _si_snap = None
                _zbf = int((_si_snap or {}).get("zero_byte_fails", 0) or 0)
                _apf = int((_si_snap or {}).get("auto_post_fails", 0) or 0)
                if _si_snap is not None and (_zbf >= 1 or _apf >= 1):
                    _edit_done = False
                    try:
                        _edit_done = bool(
                            core.dreamer._si_task_edit_applied(_si_snap))
                    except Exception:  # noqa: BLE001
                        _edit_done = False
                    # Bytes already on disk + only eval-blocked --post fails:
                    # keep retrying --post. Zero-byte thrash → --rollback.
                    if _edit_done and _zbf == 0:
                        _esc = "SELF_IMPROVE: --post"
                    else:
                        _esc = "SELF_IMPROVE: --rollback"
                    if _predict_refusal(core, _esc) is None:
                        log.info(
                            f"[V4] SI stuck escalate -> {_esc} "
                            f"(zero_byte_fails={_zbf} auto_post_fails={_apf} "
                            f"edit_done={_edit_done})"
                        )
                        command = sanitizer.clean_command(_esc)
                        _appr_done = True
            if _appr and not _appr_open:
                _appr_cmd = (f"SELF_IMPROVE: {_appr['target_file']} | "
                             f"{_appr.get('title', 'apprentice task')}")
                if (_predict_refusal(core, _appr_cmd) is None
                        and not _fallback_rate_limited(core, _appr_cmd)):
                    log.info(f"[V4] apprentice preemption - electing queued "
                             f"task {_appr.get('id')} on this refused cycle.")
                    command = _appr_cmd
                    _appr_done = True
            d = core.arbiter.current()
            if not _appr_done and d is not None and d.required and d.mode != "free":
                fallback = sanitizer.clean_command(d.required)
                if getattr(d, "mode", "") == "repair":
                    try:
                        import os as _os_rf
                        _rf = _active_repair_filename(core)
                        _fb_v = _verb_of(fallback)
                        _hist = _project_history(core)
                        _inv = _bg.repair_needs_inventory(_hist)
                        _exists = False
                        if _bg.is_real_repair_filename(_rf):
                            try:
                                _exists = bool(deliberator._find_file(
                                    core.workspace, _os_rf.path.basename(_rf)))
                            except Exception:  # noqa: BLE001
                                _wp = _os_rf.path.join(
                                    core.workspace, "paper", "experiments",
                                    _os_rf.path.basename(_rf))
                                _exists = _os_rf.path.isfile(_wp)
                        if (_fb_v == "DEBUG"
                                or _bg.is_missing_code_surface(str(fallback))
                                or (not _exists and _bg.is_real_repair_filename(_rf))):
                            fallback = sanitizer.clean_command(
                                _bg.repair_fallback_command(
                                    _rf or "exp_missing.py",
                                    inventory_pending=_inv,
                                    file_exists=_exists,
                                ))
                            log.info(f"[V4] repair fallback rewritten (no ghost "
                                     f"DEBUG): {fallback[:90]}")
                    except Exception as _rfbe:  # noqa: BLE001
                        log.debug(f"[V4] repair fallback rewrite skipped: {_rfbe}")
                fb_upper = (fallback or "").strip().upper()
                if any(fb_upper.startswith(p.upper()) for p in _GUARD_PREFIXES):
                    # d.required was poisoned by a stale [ALREADY RAN] /
                    # [OVERWRITE GUARD] message in project history. Discarding
                    # prevents that garbage from becoming the next command.
                    log.info("[V4] deterministic fallback is a guard/error "
                             f"message - discarded: {fallback[:80]!r}")
                elif fallback and _predict_refusal(core, fallback) is None:
                    if _fallback_exhausted(core, fallback):
                        log.info("[V4] deterministic fallback EXHAUSTED (3+ "
                                 "substitutions this session) - the treadmill "
                                 "stops here; passing original through to "
                                 "enforcement.")
                    elif _fallback_rate_limited(core, fallback):
                        log.info("[V4] deterministic fallback suppressed "
                                 "(same substitution within 10 min) - passing "
                                 "original through to enforcement.")
                    else:
                        log.info(f"[V4] skipping inner retry - using required "
                                 f"move as deterministic fallback: {fallback[:90]}")
                        _fallback_count(core, fallback)
                        command = fallback
                else:
                    log.info("[V4] deterministic fallback also illegal - "
                             "passing original through to enforcement.")
        verb = _verb_of(command)

        if verb == "HYPOTHESIZE":
            text = _payload_of(command).strip()
            # Cross-rotation family gate (Groundhog Day fix): C22-C39 were one
            # idea re-hypothesized after every rotation. The family ledger
            # persists; past SATURATION restatements with no drafted section,
            # the only exits are VERIFY, DRAFT, or a genuinely new question.
            _meta = _meta_claim_rejection(text)
            if _meta is not None:
                log.info("[V4] meta-claim refused (plan, not claim).")
                return _meta
            sat = families.note_hypothesis(core, text)
            v4_state.save(core)
            if sat is not None:
                log.info("[V4] hypothesis family saturated - restatement refused.")
                return sat
            dup = _duplicate_claim(core, text)
            if dup is not None:
                cid = str(dup.get("id") or "?")
                log.info(f"[V4] duplicate hypothesis deduped to {cid}.")
                return (f"NOTE: that is a restatement of EXISTING claim {cid} "
                        f"(\"{str(dup.get('text') or '')[:90]}...\"). No new claim "
                        f"was created. RECORD your evidence against {cid} directly: "
                        f"`RECORD: {cid} | <result> | <experiment|literature|reasoning>`. "
                        f"Restating this hypothesis again will be deduped again "
                        f"and earns NO progress - choose VERIFY: {cid} or a new "
                        f"experiment instead.")
            near = _similar_claim(core, text)
            if near is not None:
                # Paraphrase tier (live 00:19: C8 restated C7 at 0.44 overlap -
                # below the hard threshold, above coincidence). The claim is
                # still created; she is warned so evidence doesn't split.
                cid = str(near.get("id") or "?")
                result = orig_exec(command, *args, **kwargs)
                return (str(result)
                        + f"\n[NOTE] This hypothesis closely resembles existing "
                          f"claim {cid}. If it is the same idea reworded, prefer "
                          f"RECORDing future evidence against {cid} instead of "
                          f"splitting it across duplicates.")

        if verb == "EXPERIMENT":
            payload = _payload_of(command)
            name = payload.split("|", 1)[0].strip()
            if _exp_key(name) in core.retired_experiments:
                return (f"[RETIRED] '{name}' has already been downgraded to a "
                        f"Limitation {RETIREMENT_DOWNGRADES}+ times this session and "
                        f"will not run again, even after patches. The Limitation is "
                        f"already recorded in the paper. Write a NEW, simpler "
                        f"experiment under a DIFFERENT name, or CITE literature for "
                        f"this claim instead.")
            # Duplicate-run guard: if this experiment already SUCCEEDED this
            # session its results are on disk; re-running wastes a full cycle.
            # Live 2026-06-16: exp_triple_intersection_scan ran 4 times in one
            # project because a record_experiment obligation kept re-forming
            # before she had a chance to RECORD the previous result.
            exp_k = _exp_key(name)
            if exp_k in core.ran_this_session:
                return (f"[ALREADY RAN] '{name}' already ran successfully this "
                        f"session - its output is in paper/figures/. "
                        f"RECORD the result against its claim id instead of "
                        f"re-running: `RECORD: <claim_id> | <result> | experiment`. "
                        f"If you need a different measurement, create a NEW "
                        f"experiment under a different name.")
            try:
                _block = _nov.should_block_experiment(
                    str(command), _project_history(core),
                    ran_keys=getattr(core, "ran_signatures", ()) or ())
                if _block:
                    return _block
            except Exception:  # noqa: BLE001
                pass
            body = payload.split("|", 1)[1] if "|" in payload else ""
            # Overwrite guard: a body that LOOKS LIKE CODE but is much shorter
            # than the existing script on disk is almost certainly an accidental
            # overwrite. We only trigger on bodies that contain Python structure
            # (imports, newlines, def/class) — bare run-words like '| python'
            # are legitimate re-run forms and must not be blocked.
            # Live 2026-06-16 16:29: 'EXPERIMENT: exp_triple_intersection_scan.py
            # | import numpy as np; print("Running...")' replaced a 150-line
            # script with a two-line stub. The correct form to re-run an existing
            # script is EXPERIMENT: name (no body).
            _body_looks_like_code = (
                body.strip()
                and ("import " in body or "\n" in body or
                     "def " in body or "class " in body)
            )
            if _body_looks_like_code and len(body.strip()) < 300:
                existing_path = deliberator._find_file(
                    core.workspace, (name if name.endswith(".py") else name + ".py"))
                if existing_path:
                    try:
                        existing_src = open(
                            existing_path, "r", encoding="utf-8",
                            errors="replace").read().strip()
                        if len(existing_src) > len(body.strip()) * 3 and len(existing_src) > 200:
                            return (
                                f"[OVERWRITE GUARD] '{name}' already exists on disk "
                                f"({len(existing_src)} chars) and the body you provided "
                                f"({len(body.strip())} chars) is much shorter - this "
                                f"looks like an accidental overwrite that would replace "
                                f"a working script with a stub. "
                                f"To RE-RUN the existing script use: "
                                f"`EXPERIMENT: {name}` (no body). "
                                f"To REPLACE the script entirely, provide a full "
                                f"implementation (all imports, all logic, all output)."
                            )
                    except Exception:  # noqa: BLE001
                        pass
            assessment = None
            if body.strip() and len(body.strip()) > 40:
                try:
                    assessment = honesty.assess_experiment_code(body.strip())
                except Exception:  # noqa: BLE001
                    assessment = None
            if assessment is None:
                # Live 2026-06-11 21:13/21:23: `EXPERIMENT: <name>.py | python`
                # re-runs the FILE on disk with a trivial body, so the
                # body-only assessment never fired and a flagged simulation's
                # numbers (lambda=2.01, tau=0.649) entered the paper unflagged.
                # Assess the script on disk instead.
                assessment = _assess_script_on_disk(core, name)
            result = orig_exec(command, *args, **kwargs)
            result_str = "" if result is None else str(result)
            upper = result_str.upper()
            if "SUCCESS" in upper:
                # Mark as run so duplicate re-runs are blocked for this session
                core.ran_this_session.add(_exp_key(name))
                try:
                    _sig = _nov.experiment_body_signature(str(command))
                    if getattr(core, "ran_signatures", None) is None:
                        core.ran_signatures = set()
                    core.ran_signatures.add(_sig)
                except Exception:
                    pass
                try:
                    core.tool_facts = _bg.harvest_tool_facts(
                        getattr(core, "tool_facts", []) or [], result_str)
                    v4_state.save(core)
                except Exception:  # noqa: BLE001
                    pass
                core.last_experiment = (
                    name, assessment if (assessment and assessment.flagged) else None)
                if assessment and assessment.flagged:
                    result_str += "\n" + assessment.teaching_note(name)
                    log.info(f"[HONESTY] experiment '{name}' flagged as "
                             f"demonstration-of-assumption.")
                    return result_str
                # Live 01:54-01:02 (4 lost cycles): a clean run with empty
                # stdout read as a mystery. Say it plainly.
                if "STDOUT" not in upper:
                    _script = body.strip() or ""
                    if not _script:
                        _dp = deliberator._find_file(
                            core.workspace,
                            name if name.endswith(".py") else name + ".py")
                        if _dp:
                            try:
                                _script = open(
                                    _dp, encoding="utf-8", errors="replace").read()
                            except Exception:  # noqa: BLE001
                                pass
                    _fn_note = _uncalled_function_note(_script)
                    return result_str + (_fn_note or "") + _SILENT_RUN_NOTE
                return result_str
            # Downgrade tally runs FIRST and unconditionally. Live 2026-06-11
            # 09:11-13:34: every KeyError-shaped downgrade returned through the
            # schema-hint branch BEFORE reaching this tally, so retirement took
            # 4 downgrades instead of 2 (~3h of re-runs on dead instruments).
            # The tally also keys on the REAL path the runner reports
            # ("=== RUN <path> ->"), so alias names (exp_bridge_tension_scan
            # executing exp_bridging_tension_scan.py at 11:51) can no longer
            # split the count across two keys.
            retire_note = ""
            if "EXPERIMENT DOWNGRADED" in upper:
                run_path = _run_path_of(result_str)
                tally_key = _exp_key(run_path) if run_path else _exp_key(name)
                core.downgrade_counts[tally_key] = (
                    core.downgrade_counts.get(tally_key, 0) + 1)
                v4_state.save(core)
                if core.downgrade_counts[tally_key] >= RETIREMENT_DOWNGRADES:
                    core.retired_experiments.add(tally_key)
                    core.retired_experiments.add(_exp_key(name))
                    v4_state.save(core)
                    log.info(f"[V4] experiment '{tally_key}' RETIRED after "
                             f"{core.downgrade_counts[tally_key]} downgrades.")
                    retire_note = (
                        f"\n[RETIRED] '{name}' is now permanently retired this "
                        f"session - further PATCH/EXPERIMENT on it will be "
                        f"refused. Move on: simpler test under a new name, or "
                        f"CITE literature.")
            mt_hint = _mathtext_hint(result_str)
            if mt_hint:
                return result_str + mt_hint + retire_note
            if "NAMEERROR" in upper:
                return _auto_import_rescue(core, name, result_str) + retire_note
            if "KEYERROR" in upper:
                return result_str + _schema_hint(core, name) + retire_note
            if retire_note:
                return result_str + retire_note
            return result

        if verb in ("DRAFT", "SYNTHESIZE"):
            result = orig_exec(command, *args, **kwargs)
            if "SUCCESS" in ("" if result is None else str(result)).upper():
                try:
                    claims = list(core.dreamer._open_paper()._data.get("claims") or [])
                except Exception:  # noqa: BLE001
                    claims = []
                families.note_draft(core, _payload_of(command), claims)
                v4_state.save(core)
            return result

        if verb == "RECORD":
            parts = _payload_of(command).split("|", 2)
            kind = parts[2].strip().lower() if len(parts) > 2 else ""
            if kind.startswith("experiment"):
                # Live 2026-06-10 22:02: experiment-kind evidence can also come
                # from a PRIOR session's artifact (no in-session run for the
                # wrapper to have assessed). Fall back to assessing the most
                # recent experiment script on disk before trusting the kind.
                if core.last_experiment is None:
                    _assess_latest_artifact(core)
                flagged = core.last_experiment and core.last_experiment[1] is not None
                if flagged:
                    handled = _record_demonstration(core, parts)
                    if handled is not None:
                        return handled
                # E-P3-21 (Run 25): real number, wrong subject. A kind=experiment
                # RECORD whose experiment measured something the claim is not
                # about must not SETTLE the claim -- downgrade + teach, no block.
                gap = _experiment_relevance_downgrade(core, parts)
                if gap is not None:
                    return gap
            return orig_exec(command, *args, **kwargs)

        if verb == "PATCH":
            result = orig_exec(command, *args, **kwargs)
            result_str = "" if result is None else str(result)
            if "SUCCESS" in result_str.upper():
                # Repair succeeded: un-retire the experiment so arbiter can
                # schedule it for a fresh run (re-acquires real data).
                patch_key = _exp_key(
                    str(command).split(":", 1)[-1].split("|", 1)[0].strip()
                )
                if patch_key in core.retired_experiments:
                    core.retired_experiments.discard(patch_key)
                    core.downgrade_counts.pop(patch_key, None)
                    v4_state.save(core)
                    log.info(f"[V4] PATCH succeeded on retired key '{patch_key}' "
                             f"— retirement cleared, experiment eligible for rerun.")
            return result

        return orig_exec(command, *args, **kwargs)

    def v4_exec_with_quality(command, *args, **kwargs):
        result = v4_exec(command, *args, **kwargs)
        _result_str = "" if result is None else str(result)
        _track_phantom_files(core, command, _result_str)
        quality = _result_quality(_result_str)
        if quality:
            core.pending_reward_clamp = quality
        # Tickets 11+12: known-result / stale-research → near-zero reward
        try:
            hist = _project_history(core)
            clamp = _nov.reward_clamp_for(str(command or ""), _result_str, hist)
            if clamp is not None:
                reason, _cap = clamp
                core.pending_reward_clamp = reason
                core.pending_reward_cap = float(_cap)
                log.info(f"[NOVELTY] reward clamp reason={reason} cap={_cap:.2f}")
        except Exception as _ne:  # noqa: BLE001
            log.debug(f"[NOVELTY] clamp skipped: {_ne}")
        # LOOP FINE: measure whether THIS cycle is a non-productive repeat of a recent
        # concept, and set the escalation level the reward/critic wrappers will fine.
        # Productive = a clear advance (SUCCESS and not a bad-quality outcome); productive
        # repeats are spared AND reset the streak, so legitimate iteration is never fined.
        try:
            import loop_fine
            if loop_fine.enabled():
                if core.loop_tracker is None:
                    core.loop_tracker = loop_fine.LoopTracker()
                # Run 64 (Jasper: "reshape RESEARCH reward"): RESEARCH/SEARCH
                # ALWAYS return LITERATURE_FOUND ("SUCCESS"), so the automatic
                # success marked every reworded repeat "productive", reset its
                # own loop-fine streak, and the escalating fine built for
                # exactly this loop (see loop_fine.py header) NEVER accrued.
                # Re-fetching the same literature advances nothing: gather-verb
                # success must NOT count as productive, so a circling gather
                # concept accrues the fine like any other loop. Legitimate
                # single/second research is still spared (loop_fine threshold=3).
                _gverb = (str(command).split(":", 1)[0].strip().upper()
                          if command else "")
                _productive = (("SUCCESS" in _result_str.upper())
                               and not quality
                               and _gverb not in ("RESEARCH", "SEARCH"))
                core.pending_loop_fine = core.loop_tracker.observe(command, _productive)
                if core.pending_loop_fine > 0:
                    log.info(f"[LOOP_FINE] repeating behaviour x{core.pending_loop_fine} "
                             f"detected -> fine "
                             f"{loop_fine.fine_for_level(core.pending_loop_fine):.2f} "
                             f"on this cycle's ground truth")
        except Exception as _lfe:  # noqa: BLE001
            log.debug(f"loop-fine observe skipped: {type(_lfe).__name__}: {_lfe}")
        return result

    core.dreamer._execute_architect_command = v4_exec_with_quality


def _latest_experiment_code(core: "V4Core") -> str:
    """Best-effort read of the most recent experiment script's source to widen
    the experiment's concept bag (fewer false relevance gaps). Returns "" on any
    failure -- the relevance gate fires only on ZERO overlap, so missing source
    can only make it MORE conservative, never less. Capped so a huge script
    cannot dominate the token bag."""
    try:
        import os as _os
        exp_dir = _os.path.join(core.workspace, "paper", "experiments")
        cands = [_os.path.join(exp_dir, f) for f in _os.listdir(exp_dir)
                 if f.endswith(".py")]
        if not cands:
            return ""
        latest = max(cands, key=_os.path.getmtime)
        return open(latest, "r", encoding="utf-8",
                    errors="replace").read()[:4000]
    except Exception:  # noqa: BLE001
        return ""


def _experiment_relevance_downgrade(core: "V4Core", parts) -> Optional[str]:
    """E-P3-21 (live 2026-07-09 Run 25): a kind=experiment RECORD whose
    experiment shares NO topical concept with the claim measured something the
    claim is not about -- real provenance, zero relevance. Downgrade the
    evidence to demonstration weight (does NOT settle the claim) and teach the
    mismatch; never hard-block a first attempt. Returns None when the experiment
    IS topically relevant, or when the claim/experiment cannot be read, so the
    normal RECORD path is unchanged for every legitimate case."""
    try:
        cid = parts[0].strip()
        result_text = parts[1].strip() if len(parts) > 1 else ""
        if not cid:
            return None
        paper = core.dreamer._open_paper()
        claim = paper.get_claim(cid)
        if claim is None:
            return None
        claim_text = str(claim.get("text") or "")
        if not claim_text:
            return None
        exp_name = (core.last_experiment or ("", None))[0] or ""
        experiment_text = f"{exp_name} {result_text} {_latest_experiment_code(core)}"
        if _cm.experiment_supports_claim(claim_text, experiment_text):
            return None
        resolved = str(claim.get("id") or cid)
        demo_set = core.demo_recorded_claims
        if resolved in demo_set or cid in demo_set:
            return (
                f"[BLOCKED] {resolved} was already flagged this session: the "
                f"experiment you keep citing did not measure what the claim is "
                f"about. Re-recording will not settle it. Write an EXPERIMENT "
                f"whose printed number is ABOUT '{claim_text[:70]}' -- or FORGE "
                f"a claim your existing instruments can actually measure."
            )
        try:
            paper.attach_evidence(resolved, "demonstration",
                                  ref=result_text[:60], result=result_text,
                                  trust=1.0)
            paper.save()
        except Exception:  # noqa: BLE001
            pass
        demo_set.add(resolved)
        demo_set.add(cid)
        claim_c = sorted(_cm._relevance_concepts(claim_text))[:6]
        exp_c = sorted(_cm._relevance_concepts(experiment_text))[:6]
        return (
            f"SUCCESS: recorded as demonstration only (weight "
            f"~{DEMONSTRATION_WEIGHT}, does NOT settle {resolved}). RELEVANCE "
            f"GAP: the claim is about {claim_c}; the experiment measured "
            f"{exp_c} -- no shared concept. A measurement is evidence for a "
            f"claim only when it is taken ON what the claim asserts. To settle "
            f"{resolved}, EXPERIMENT on the claim's own subject, or HYPOTHESIZE "
            f"a claim your betti/entropy tools can measure directly."
        )
    except Exception as e:  # noqa: BLE001
        log.debug(f"relevance downgrade skipped: {e}")
        return None


def _assess_latest_artifact(core: V4Core) -> None:
    """Assess the most recently modified experiment script on disk so that
    artifact-based experiment evidence (run in a previous session) still goes
    through the honesty gate. Best-effort: any failure leaves state untouched."""
    try:
        import os as _os
        exp_dir = _os.path.join(core.workspace, "paper", "experiments")
        cands = [_os.path.join(exp_dir, f) for f in _os.listdir(exp_dir)
                 if f.endswith(".py")]
        if not cands:
            return
        latest = max(cands, key=_os.path.getmtime)
        code = open(latest, "r", encoding="utf-8", errors="replace").read()
        assessment = honesty.assess_experiment_code(code)
        name = _os.path.splitext(_os.path.basename(latest))[0]
        core.last_experiment = (name, assessment if assessment.flagged else None)
        if assessment.flagged:
            log.info(f"[HONESTY] prior-session artifact '{name}' flagged as "
                     f"demonstration-of-assumption.")
    except Exception as e:  # noqa: BLE001
        log.debug(f"artifact assessment skipped: {e}")


def _patch_to_create_rewrite(cmd: str, reject: str):
    """Run 55 (live 2026-07-18 15:59): blocked from EXPERIMENT by six syntax
    refusals, she now tries to CREATE files with PATCH -- her new_text is the
    complete intended program, but the target never existed, so the precheck
    kills the cycle and the code inside it is discarded. Jasper's law: "if
    she needs to make it, that's a new file, not a search." When a PATCH is
    rejected for a NONEXISTENT target and its new_text looks like a whole
    program (imports/defs, substantial), convert it to an EXPERIMENT of the
    same stem -- create + run through the standard gates, INCLUDING the
    format healer for flattened bodies. Returns the rewritten command or
    None."""
    try:
        if "does not exist in the workspace" not in str(reject):
            return None
        payload = cmd.split(":", 1)[1] if ":" in cmd else ""
        parts = payload.split("|", 2)
        if len(parts) != 3:
            return None
        target, old_txt, new_text = (
            parts[0].strip(), parts[1].strip(), parts[2].strip())
        # Ticket 2: ALL/empty old on missing file -> WRITE (not EXPERIMENT).
        _all_s = {
            "all", "*", "full", "entire file", "whole file", "the entire file",
            "<all>", "<entire file>", "everything", "",
        }
        if old_txt.lower() in _all_s and new_text.strip():
            tnorm = target.replace("\\", "/").strip().lstrip("/")
            if tnorm.startswith("astra_tools/") and tnorm.count("/") >= 2:
                tnorm = "astra_tools/" + tnorm.rsplit("/", 1)[-1]
            return f"WRITE: {tnorm} | {new_text}"
        target, new_text = parts[0].strip(), parts[2].strip()
        if len(new_text) < 80:
            return None
        if not ("import " in new_text or "def " in new_text):
            return None
        import os as _os_pc
        stem = _os_pc.path.splitext(_os_pc.path.basename(
            target.replace("\\", "/")))[0]
        if stem.startswith("exp_"):
            stem = stem[4:]
        if not stem:
            return None
        return f"EXPERIMENT: {stem} | {new_text}"
    except Exception:  # noqa: BLE001
        return None


def _patch_precheck_root(core: "V4Core", command: str) -> str:
    """Run 43 (live 2026-07-12 14:43): the deliberator precheck resolved
    PATCH targets ONLY under the sandbox workspace, so the first apprentice
    auto-complete PATCH at a csm-root file (continuity.py, task A1) died with
    "does not exist in the workspace" -- even though the Run 34 law had made
    it legal and dream_exec routes exactly that patch to the csm root. When
    the in-flight self-improve law applies to this PATCH, precheck against
    the SAME root the law and dream_exec use; every other PATCH keeps the
    sandbox workspace."""
    try:
        from astra_v4.arbiter import _si_inflight_patch_ok, _si_snapshot_root
        if _si_inflight_patch_ok(command):
            return _si_snapshot_root()
    except Exception:  # noqa: BLE001
        pass
    return core.workspace


def _wrap_verifier(core: V4Core) -> None:
    """Deterministic precheck outranks the LLM proofreader for PATCH.

    Live 2026-06-10 22:19: a perfectly valid PATCH (old-text verified on disk,
    exactly two pipes) was ABORTED BY VERIFICATION with a confabulated
    'syntactically incorrect'. When the deliberator has already proven the
    patch can apply, a second stochastic opinion only adds noise."""
    dreamer = core.dreamer
    try:
        orig_verify = dreamer._verify_command_before_execute
    except AttributeError:
        return

    def v4_verify(command, project, last_action_result):
        cmd = str(command or "")
        if cmd.strip().upper().startswith("PATCH:") and ">>" not in cmd:
            _reject = deliberator.precheck_patch(
                _patch_precheck_root(core, cmd), cmd)
            if _reject is None:
                return command, "v4: PATCH passed deterministic precheck - LLM proofread skipped"
            # Run 55: a PATCH aimed at a NONEXISTENT file whose new_text is
            # a complete program is a CREATE in disguise -- convert it to an
            # EXPERIMENT (create + run) instead of discarding her code.
            _cfp = _patch_to_create_rewrite(cmd, _reject)
            if _cfp is not None:
                return _cfp, ("v4: PATCH targeted a file that does not exist, "
                              "but your new_text is a complete program -- "
                              "converted to EXPERIMENT (creates AND runs the "
                              "file). Law: to create, never PATCH.")
            # Run 35 (live 2026-07-10 20:09-21:57): a FAILED precheck used to
            # fall through to the LLM proofreader, which confabulated file
            # contents back at her ("the file is a valid script, no changes
            # needed", invented Expected texts) -- ~90 min of PATCH-by-guess.
            # Ground truth outranks the stochastic opinion in BOTH directions.
            return None, _reject
        return orig_verify(command, project, last_action_result)

    dreamer._verify_command_before_execute = v4_verify


def _auto_import_rescue(core: V4Core, name: str, result_str: str) -> str:
    """On EXPERIMENT failure from a missing canonical import, prepend the
    import to the script on disk (atomic, idempotent) and tell her to re-run.
    Returns the (possibly annotated) result string."""
    m = _NAME_ERROR_RE.search(result_str)
    if not m:
        return result_str
    alias = m.group(1)
    import_line = _AUTO_IMPORTS.get(alias)
    if not import_line:
        return result_str
    base = name if name.endswith(".py") else f"{name}.py"
    candidates = [base] if base.startswith("exp_") else [f"exp_{base}", base]
    path = None
    for cand in candidates:
        path = deliberator._find_file(core.workspace, cand)
        if path:
            break
    if not path:
        return result_str
    try:
        src_text = open(path, "r", encoding="utf-8", errors="replace").read()
        if re.search(rf"^\s*{re.escape(import_line)}\s*$", src_text, re.MULTILINE):
            return result_str        # already there; the error is something else
        import os as _os
        import tempfile as _tempfile
        fd, tmp = _tempfile.mkstemp(dir=_os.path.dirname(path), suffix=".tmp")
        with _os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(import_line + "\n" + src_text)
            f.flush()
            _os.fsync(f.fileno())
        _os.replace(tmp, path)
        log.info(f"[V4] auto-import: prepended '{import_line}' to {_os.path.basename(path)}")
        return (result_str
                + f"\n[AUTO-IMPORT] The missing `{import_line}` was prepended to "
                  f"{_os.path.basename(path)} for you - this was a mechanical omission, "
                  f"not a logic error. Re-run it: EXPERIMENT: "
                  f"{_os.path.splitext(_os.path.basename(path))[0]}")
    except Exception as e:  # noqa: BLE001
        log.debug(f"auto-import rescue skipped: {e}")
        return result_str


_RUN_PATH_RE = re.compile(r"===\s*RUN\s+(\S+?)\s+->")


def _run_path_of(result_str: str) -> str:
    """The actual script path the root runner executed, parsed from its own
    report line. Ground truth for downgrade tallying - the command's NAME can
    be an alias of the file that really ran."""
    m = _RUN_PATH_RE.search(str(result_str or ""))
    return m.group(1) if m else ""


def _mathtext_hint(result_str: str) -> str:
    """Live 2026-06-12 02:39-03:06: matplotlib ParseException on a label whose
    '\\frac' had been eaten by Python's '\\f' escape ('rac{...' in the error);
    the traceback points at savefig (where rendering happens), so she patched
    the title 3x while the broken label line survived. Name the real culprit."""
    if "ParseException" not in result_str or "mathtext" not in result_str:
        return ""
    return ("\n[V4 HINT] The mangled text in the error (e.g. 'rac{' or 'au') is a "
            "LaTeX command whose FIRST LETTER was eaten by a Python string escape: "
            "in a normal string '\\f' (of \\frac) is a formfeed and '\\t' (of "
            "\\tau) is a tab. The broken code is the label=/title STRING where it "
            "is DEFINED (a plt.plot/plt.title line) - NOT savefig; the traceback "
            "only shows where rendering happens. Fix: PATCH that label/title string "
            "to plain words with no $...$ math at all.")


def _claim_sort_key(cid: str):
    """C9 must not sort above C48 (lexicographic bug, live 22:34)."""
    m = re.search(r"(\d+)", cid)
    return int(m.group(1)) if m else 0


def _track_phantom_files(core: V4Core, command, result_str: str) -> None:
    """Mark names the root refused as not-found; clear them on a successful
    write. Marking only on OBSERVED refusals keeps the predictor a strict
    subset of root behavior (root also searches tools/archives we cannot)."""
    try:
        verb = _verb_of(command)
        target = _payload_of(command).split("|", 1)[0].strip()
        if not target:
            return
        key = _exp_key(target)
        if "not found in her code surface" in result_str:
            if key not in core.missing_files:
                core.missing_files.add(key)
                v4_state.save(core)
        elif (verb in ("EXPERIMENT", "WRITE", "FORGE")
              and key in core.missing_files
              and ("SUCCESS" in result_str.upper()
                   or "DOCUMENT WRITTEN" in result_str.upper())):
            core.missing_files.discard(key)
            v4_state.save(core)
    except Exception:  # noqa: BLE001
        pass


def _assess_script_on_disk(core: V4Core, name: str):
    """Honesty assessment of the named experiment file in her workspace."""
    base = name if name.endswith(".py") else name + ".py"
    path = deliberator._find_file(core.workspace, base)
    if not path:
        return None
    try:
        code = open(path, "r", encoding="utf-8", errors="replace").read()
        if len(code.strip()) > 40:
            return honesty.assess_experiment_code(code)
    except Exception:  # noqa: BLE001
        pass
    return None


def _exp_key(name: str) -> str:
    base = str(name or "").replace("\\", "/").split("/")[-1].strip().lower()
    if base.endswith(".py"):
        base = base[:-3]
    if base.startswith("exp_"):
        base = base[4:]
    return base


_SUBSCRIPT_RE = re.compile(r"\w+\[\s*['\"]([^'\"]+)['\"]\s*\]")
_DF_LITERAL_RE = re.compile(r"DataFrame\s*\(\s*\{(.{0,800}?)\}", re.DOTALL)
_DICT_KEY_RE = re.compile(r"['\"]([A-Za-z_][\w ]*)['\"]\s*:")
_DATA_FILE_RE = re.compile(r"read_(?:csv|json)\(\s*['\"]([^'\"]+)['\"]")


def _schema_hint(core: V4Core, name: str) -> str:
    """On a pandas KeyError, show her the ACTUAL columns next to the keys she
    subscripted. Live 2026-06-11 01:50-08:09: eight PATCHes guessed the key
    (Conceptual_Distance -> Lambda -> Constraint_Level -> ...) while the
    DataFrame defining lambda/Entropy/Distance/Overlap sat five lines above."""
    try:
        base = name if str(name).endswith(".py") else f"{name}.py"
        cands = [base] if base.startswith("exp_") else [f"exp_{base}", base]
        path = None
        for cand in cands:
            path = deliberator._find_file(core.workspace, cand)
            if path:
                break
        if not path:
            return ""
        src_text = open(path, "r", encoding="utf-8", errors="replace").read()
        parts = []
        used = sorted(set(_SUBSCRIPT_RE.findall(src_text)))
        if used:
            parts.append(f"keys the script SUBSCRIPTS: {used}")
        m = _DF_LITERAL_RE.search(src_text)
        if m:
            defined = sorted(set(_DICT_KEY_RE.findall(m.group(1))))
            if defined:
                parts.append(f"columns DEFINED in the script's own DataFrame: {defined}")
        for data_rel in _DATA_FILE_RE.findall(src_text)[:2]:
            data_path = deliberator._find_file(core.workspace,
                                               data_rel.split("/")[-1])
            if not data_path:
                continue
            try:
                if data_path.endswith(".json"):
                    import json as _json
                    payload = _json.load(open(data_path, encoding="utf-8"))
                    if isinstance(payload, dict):
                        parts.append(f"top-level keys in {data_rel}: {sorted(payload)[:8]}")
                    elif isinstance(payload, list) and payload and isinstance(payload[0], dict):
                        parts.append(f"record keys in {data_rel}: {sorted(payload[0])[:8]}")
                else:
                    first = open(data_path, encoding="utf-8",
                                 errors="replace").readline().strip()
                    parts.append(f"first line of {data_rel} (header?): {first[:120]}")
            except Exception:  # noqa: BLE001
                continue
        if not parts:
            return ""
        return ("\n[SCHEMA HINT] " + "; ".join(parts)
                + ". A KeyError means a subscripted key is not in that list - "
                  "copy a DEFINED name exactly (case matters); do not guess again.")
    except Exception as e:  # noqa: BLE001
        log.debug(f"schema hint skipped: {e}")
        return ""


_SILENT_RUN_NOTE = (
    "\n[NOTE] The run SUCCEEDED but printed nothing to stdout, so there is no "
    "number to RECORD. If you need a result, PATCH the script to print() the "
    "key values (and/or save them to paper/figures/), then re-run."
)


def _uncalled_function_note(script_body: str) -> str:
    """Detect scripts that define top-level functions but never call them.

    Live 2026-06-25: ASTRA wrote run_multi_metric_correlation_scan() and
    never called it.  Zero stdout, zero error, zero clue.  This gives a
    targeted "forgot to call X()" message so she can PATCH in one cycle.
    """
    if not (script_body or "").strip():
        return ""
    try:
        import ast as _ast
        tree = _ast.parse(script_body)
    except SyntaxError:
        return ""
    defined = {
        node.name
        for node in tree.body
        if isinstance(node, (_ast.FunctionDef, _ast.AsyncFunctionDef))
    }
    if not defined:
        return ""
    called: set = set()
    for node in tree.body:
        if isinstance(node, _ast.Expr) and isinstance(node.value, _ast.Call):
            func = node.value.func
            if isinstance(func, _ast.Name):
                called.add(func.id)
        elif isinstance(node, _ast.If):
            for sub in _ast.walk(node):
                if isinstance(sub, _ast.Call) and isinstance(sub.func, _ast.Name):
                    called.add(sub.func.id)
    uncalled = defined - called
    if not uncalled:
        return ""
    names = ", ".join(sorted(uncalled))
    first = sorted(uncalled)[0]
    return (
        f"\n[NOTE] Function(s) {names} defined but never CALLED at module level "
        f"-- this is why stdout was empty.  PATCH the script to call it, e.g.:\n"
        f"  {first}()\n"
        f"or: if __name__ == '__main__': {first}()"
    )



def _record_demonstration(core: V4Core, parts) -> Optional[str]:
    """Attach the evidence as kind='demonstration' (~0 weight) with a teaching
    SUCCESS message. Returns None to fall back to the normal handler when the
    claim cannot be resolved (its error text already teaches claim ids).

    After the first demonstration RECORD on a claim, a second attempt is
    blocked and redirected to real evidence gathering. This prevents the
    obligation re-forming loop where the claim stays unsettled and the
    Architect keeps RECORDing demonstration evidence every cycle.
    Live 2026-06-20: C3 was demonstration-recorded 3 times in a row.
    """
    try:
        cid = parts[0].strip()
        result_text = parts[1].strip() if len(parts) > 1 else ""
        if not (cid and result_text):
            return None
        paper = core.dreamer._open_paper()
        claim = paper.get_claim(cid)
        if claim is None:
            return None
        resolved = str(claim.get("id") or cid)
        # Block repeated demonstration RECORDs on the same claim — they don't
        # advance the claim and waste cycles while the obligation re-forms.
        demo_set = core.demo_recorded_claims
        if resolved in demo_set or cid in demo_set:
            name = (core.last_experiment or ("this experiment", None))[0]
            return (
                f"[BLOCKED] {resolved} already has demonstration evidence from "
                f"this session — re-recording adds no weight and the claim will "
                f"remain unsettled. To actually advance it:\n"
                f"  • CITE: a real paper or source that supports the claim\n"
                f"  • EXPERIMENT: write a NEW script that generates measurable "
                f"output (not hardcoded values) — previous '{name}' was flagged "
                f"as demonstration-of-assumption.\n"
                f"  • HYPOTHESIZE: refine the claim into something testable with "
                f"a simpler, more direct test."
            )
        paper.attach_evidence(resolved, "demonstration", ref=result_text[:60],
                              result=result_text, trust=1.0)
        paper.save()
        demo_set.add(resolved)
        demo_set.add(cid)
        name, assessment = core.last_experiment
        return (f"SUCCESS: recorded demonstration evidence on {resolved} "
                f"(weight ~{DEMONSTRATION_WEIGHT}, does not settle the claim). "
                + assessment.teaching_note(name))
    except Exception as e:  # noqa: BLE001
        log.debug(f"demonstration record fallback: {e}")
        return None


def _wrap_efficacy(core: V4Core, omega) -> None:
    """Honest-reward clamp. Live 2026-06-10 23:07: a circular demonstration
    earned efficacy reward 1.00; blocked moves routinely earned 0.7-0.9. The
    bandit was learning that theater and rejection are winning strategies.
    The cycle's reward is clamped when the executor saw a failure, a block,
    or honesty-flagged output."""
    if omega is None or not hasattr(omega, "efficacy"):
        return
    # Loop-fine visibility: log the kill-switch state ONCE at boot so a silent
    # run (flag never set in the process) is diagnosable at a glance. (Jasper 2026-07-14)
    try:
        import os
        import loop_fine as _lf
        _on = _lf.enabled()
        log.info(f"[LOOP_FINE] enabled={_on} "
                 f"(env ASTRA_LOOP_FINE={os.environ.get('ASTRA_LOOP_FINE', '0')!r}); "
                 f"threshold={_lf._cfg('threshold', 3)} step={_lf._cfg('step', 0.20)} "
                 f"-- {'escalating fines active' if _on else 'set ASTRA_LOOP_FINE=1 to activate'}")
    except Exception as _lfe:  # noqa: BLE001
        log.warning(f"[LOOP_FINE] state probe failed: {type(_lfe).__name__}: {_lfe}")
    orig_update = omega.efficacy.update

    def v4_update(situation, arm, reward, *args, **kwargs):
        _cap = REWARD_CLAMP
        try:
            if getattr(core, "pending_reward_cap", None) is not None:
                _cap = float(core.pending_reward_cap)
        except Exception:
            _cap = REWARD_CLAMP
        if core.pending_reward_clamp and reward > _cap:
            log.info(f"[V4] reward clamped {reward:.2f} -> {_cap:.2f} "
                     f"({core.pending_reward_clamp} outcome this cycle)")
            reward = _cap
        # LOOP FINE deepens BELOW the clamp, escalating with the streak. (In advantage
        # mode the Beta update is driven by the critic's ground truth, which v4_resolve
        # already fined; this keeps the logged/legacy reward honest and clears the flag.)
        if core.pending_loop_fine:
            try:
                import loop_fine
                _f = loop_fine.fine_for_level(core.pending_loop_fine)
                _new = max(0.0, reward - _f)
                if _new < reward:
                    log.info(f"[LOOP_FINE] reward {reward:.2f} -> {_new:.2f} "
                             f"(repeating behaviour x{core.pending_loop_fine})")
                reward = _new
            except Exception as _lfe:  # noqa: BLE001
                log.debug(f"loop-fine reward apply skipped: {_lfe}")
        core.pending_reward_clamp = None
        core.pending_reward_cap = None
        core.pending_loop_fine = 0
        return orig_update(situation, arm, reward, *args, **kwargs)

    omega.efficacy.update = v4_update

    # Run 47: the critic's ground truth must be clamped by the SAME hand
    # that clamps the bandit -- omega.end_cycle resolves the critic BEFORE
    # the (wrapped) efficacy.update runs, so without this the critic would
    # learn that a refused/flagged cycle earned the UNCLAMPED shaped reward
    # (theater pays 0.82). Read the clamp flag; never clear it here -- the
    # update wrapper above still owns clearing it.
    _crit_w = getattr(omega, "critic", None)
    if _crit_w is not None and hasattr(_crit_w, "resolve_pending"):
        orig_resolve = _crit_w.resolve_pending

        def v4_resolve(actual, *a, **kw):
            try:
                _cap = REWARD_CLAMP
                if getattr(core, "pending_reward_cap", None) is not None:
                    _cap = float(core.pending_reward_cap)
                if (actual is not None and core.pending_reward_clamp
                        and float(actual) > _cap):
                    log.info(f"[CRITIC] ground truth clamped "
                             f"{float(actual):.2f} -> {_cap:.2f} "
                             f"({core.pending_reward_clamp} outcome; critic "
                             "learns the honest number).")
                    actual = _cap
                # LOOP FINE: subtract the escalating fine from the ground truth so, in
                # advantage mode, the looping (context, arm) takes a deeper negative
                # advantage every repeat -- the real lever that makes looping unattractive.
                # Do NOT clear the flag here; v4_update owns clearing it (it runs after).
                if actual is not None and core.pending_loop_fine:
                    import loop_fine
                    _f = loop_fine.fine_for_level(core.pending_loop_fine)
                    _new = max(0.0, float(actual) - _f)
                    if _new < float(actual):
                        log.info(f"[LOOP_FINE] ground truth {float(actual):.2f} -> "
                                 f"{_new:.2f} (repeating behaviour x"
                                 f"{core.pending_loop_fine}; critic learns to avoid the loop)")
                    actual = _new
            except Exception as _vre:  # noqa: BLE001
                log.warning(f"[CRITIC] resolve clamp check failed: {_vre}")
            return orig_resolve(actual, *a, **kw)

        _crit_w.resolve_pending = v4_resolve


def _wrap_rotation(core: V4Core) -> None:
    """Stagnation-rotation grace during fresh repair. Live 2026-06-10 23:53:
    the project was archived seconds after a plausibly-correct PATCH landed,
    abandoning the fix. Repair gets up to ROTATION_GRACES extra cycles before
    stagnation may rotate; all other rotation triggers are untouched, and the
    grace pool does not refill within a project, so a wedged repair still
    rotates eventually."""
    bridge = core.bridge
    if bridge is None or not hasattr(bridge, "_check_project_completion"):
        return
    orig_check = bridge._check_project_completion

    def v4_check(state):
        try:
            title = str(state.load_project().get("title") or "")
            if title != core.graces_title:
                core.graces_title = title
                core.rotation_graces_left = ROTATION_GRACES
                # New project: experiments from the old project are irrelevant
                old_count = len(core.ran_this_session)
                core.ran_this_session.clear()
                # tool_facts INTENTIONALLY survive rotation (live 15:54:
                # post-rotation monologue forgot ripser already worked).
                core.repair_latch_refusals = 0
                core.repair_latch_key = ""
                core.force_next_move = ""
                core.roadmap_drift_streak = 0
                # Also clear the dream-layer fail counter so a script that
                # failed once in the old project doesn't start the new project
                # at 1/2 strikes and get insta-downgraded on its first run.
                # Live 2026-06-20: exp_joint_topo_functional_optimization
                # carried a stale fail=1 across rotation, hit fail=2 (budget)
                # on the very first re-attempt in the new project → spurious
                # DOWNGRADED, then path-as-content write loop.
                try:
                    core.dreamer._experiment_fails = {}
                except Exception:  # noqa: BLE001
                    pass
                # Clear demonstration-record dedup set so the new project
                # starts with a fresh slate — claims have different IDs.
                core.demo_recorded_claims.clear()
                if old_count:
                    log.info(f"[V4] project rotated - cleared {old_count} "
                             f"session experiment records.")
                _tf = getattr(core, "tool_facts", None) or []
                if _tf:
                    log.info(f"[V4] project rotated - kept {len(_tf)} tool "
                             f"fact(s) across rotation.")
                    try:
                        v4_state.save(core)
                    except Exception:  # noqa: BLE001
                        pass
            directive = core.arbiter.current()
            if (directive is not None and directive.mode == "repair"
                    and core.rotation_graces_left > 0):
                core.rotation_graces_left -= 1
                log.info(f"[V4] rotation check deferred - repair in flight "
                         f"({core.rotation_graces_left} grace(s) left).")
                return None
        except Exception as e:  # noqa: BLE001
            log.debug(f"rotation grace skipped: {e}")
        return orig_check(state)

    bridge._check_project_completion = v4_check


# ------------------------------------------------------------------ activate
def _wrap_themes(core: V4Core) -> None:
    """Saturated family exemplars join the grand-design AVOID block. Root
    already passes _recent_abandoned_themes() into the synthesizer prompt;
    live runs 4-6 showed title-based avoidance alone lets the same idea back
    in reworded - exemplars name the IDEA, not the project title."""
    dreamer = core.dreamer
    orig = getattr(dreamer, "_recent_abandoned_themes", None)
    if orig is None or getattr(orig, "_v4_wrapped", False):
        return

    def v4_themes(*a, **k):
        base = []
        try:
            base = list(orig(*a, **k) or [])
        except Exception:  # noqa: BLE001
            pass
        return base + families.saturated_exemplars(core)

    v4_themes._v4_wrapped = True
    dreamer._recent_abandoned_themes = v4_themes


HOBBY_STREAK_CAP = 24   # the ledger is consulted ~2x/cycle -> ~12 cycles


def _wrap_hobby_cap() -> None:
    """Every cycle of runs 4-6 logged 'skipping hobby roll - continuity
    obligation active': an obligation ALWAYS exists, so the hobby / boredom /
    flow machinery has been functionally dead since v4 went live. After
    ~HOBBY_STREAK_CAP consecutive obligation hits, ONE consultation returns
    no obligation - a single free breath; the obligation re-derives untouched
    on the very next call.

    Also: roadmap-drift clear (behaviour fix #4).
    """
    try:
        import dream as _dream
    except Exception as e:  # noqa: BLE001
        log.debug(f"[V4] hobby cap skipped: {e}")
        return
    orig_cls = _dream.ContinuityLedger
    if getattr(orig_cls, "_v4_capped", False):
        return
    streak = {"n": 0}
    drift = {"n": 0}

    class V4CappedLedger(orig_cls):
        _v4_capped = True

        def update_from_project(self, *a, **k):
            ob = super().update_from_project(*a, **k)
            try:
                project = a[0] if a else k.get("project")
                history = list((project or {}).get("history") or [])
                ws = getattr(self, "workspace", "") or ""
                new_n, cite, clear = _bg.roadmap_drift_update(
                    drift["n"], history, ws)
                drift["n"] = new_n
                if cite:
                    log.info(f"[V4] {cite[:120]}")
                    if ob is not None and isinstance(ob, dict):
                        note = str(ob.get("reason") or "")
                        if "ROADMAP DRIFT" not in note:
                            ob = dict(ob)
                            ob["reason"] = (cite + (" | " + note if note else ""))
                            steps = _bg.open_roadmap_steps(ws)
                            if steps:
                                ob["required_next_move"] = (
                                    f"Advance roadmap: {steps[0][:120]}"
                                )
                if clear and ob is not None:
                    log.info("[V4] roadmap drift clear - one free breath "
                             "(obligation released; open step was ignored).")
                    drift["n"] = 0
                    return None
            except Exception as _de:  # noqa: BLE001
                log.debug(f"[V4] roadmap drift skipped: {_de}")
            if ob:
                streak["n"] += 1
                if streak["n"] >= HOBBY_STREAK_CAP:
                    streak["n"] = 0
                    log.info("[V4] obligation streak capped - one free breath "
                             "(hobby roll allowed this consultation).")
                    return None
            else:
                streak["n"] = 0
            return ob

    _dream.ContinuityLedger = V4CappedLedger


def _make_preflight(orig, result_cls):
    """Salvage single-argument verbs called with a pipe payload. Live
    2026-06-11 10:54 and 11:47: `VERIFY: C27 | <analysis prose>` aborted twice
    with a teaching message she re-violated anyway - the payload was her
    evidence summary, mechanically separable from the argument. Truncating at
    the first pipe turns a dead cycle into the move she meant."""
    def v4_preflight(command, **kwargs):
        res = orig(command, **kwargs)
        try:
            if (not res.ok and not res.replacement
                    and "single argument" in (res.reason or "")
                    and " >> " not in str(command)):
                head = str(command).partition("|")[0].strip()
                if ":" in head and head.split(":", 1)[1].strip():
                    verb = head.split(":", 1)[0].strip().upper()
                    return result_cls(
                        True, replacement=head,
                        warnings=[f"V4 salvage: {verb} takes a single argument; "
                                  f"dropped everything after the first pipe. If "
                                  f"that payload was evidence, RECORD it "
                                  f"separately."])
        except Exception:  # noqa: BLE001
            pass
        return res
    v4_preflight._v4_wrapped = True
    return v4_preflight


def _wrap_preflight() -> None:
    """In-process rebind of dream.preflight_command (root file untouched)."""
    try:
        import dream as _dream
        from command_model import PreflightResult
    except Exception as e:  # noqa: BLE001
        log.debug(f"[V4] preflight salvage skipped: {e}")
        return
    if getattr(_dream.preflight_command, "_v4_wrapped", False):
        return
    _dream.preflight_command = _make_preflight(
        _dream.preflight_command, PreflightResult)


def _wrap_steering(core: "V4Core") -> None:
    """
    Attach a SteeringEngine to the bridge so begin_cycle injects a
    Cognitive Steering Profile before each Architect generation pass.

    The mode_fn closure reads the live arbiter directive each cycle, so
    the profile always matches the current obligation (repair/verify/draft/…).
    """
    bridge = core.bridge
    if bridge is None:
        return
    try:
        import sys, os
        # Ensure csm root is on path (activate.py lives in astra_v4/)
        _csm = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        if _csm not in sys.path:
            sys.path.insert(0, _csm)
        from steering_engine import SteeringEngine

        def _mode_fn() -> str:
            try:
                d = core.arbiter.current()
                return (d.mode if d is not None else "default") or "default"
            except Exception:
                return "default"

        engine = SteeringEngine(mode_fn=_mode_fn)
        bridge.steering_engine = engine
        log.info("[V4] Cognitive SteeringEngine attached to bridge.")
    except Exception as e:
        log.debug(f"SteeringEngine skipped: {e}")



def _wrap_trust_frontier(core: "V4Core") -> None:
    """
    Wire the live InterlocutorTrust + FrontierGroup instances from brain
    into the active persona so they share in-session state.

    Also patches evaluate_interaction call-sites to pass the correct
    interlocutor_id:
      - dream.py autonomous cycles  → "astra"  (self-directed reflection)
      - brain.py user conversations → "jasper" (default, configurable)

    Degrades gracefully if trust/frontier were not constructed at boot.
    """
    try:
        import sys, os, types as _types
        _csm = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        if _csm not in sys.path:
            sys.path.insert(0, _csm)

        brain = core.dreamer.brain
        persona = getattr(brain, "persona", None)
        if persona is None:
            return

        itrust  = getattr(brain, "interlocutor_trust", None)
        tgate   = getattr(brain, "trust_gate", None)
        frontier = getattr(brain, "frontier", None)

        if itrust is None and frontier is None:
            log.debug("[V4] Trust/frontier not available — skipping wrap")
            return

        # Ensure persona has the live instances (in case it was built before them)
        if itrust is not None and persona._itrust is None:
            persona._itrust = itrust
        if tgate is not None and persona._gate is None:
            persona._gate = tgate
        if frontier is not None and persona._frontier is None:
            persona._frontier = frontier

        # Pre-vouch "jasper" as the trusted developer interlocutor.
        # This sets a high-trust prior without locking out evidence updates.
        if itrust is not None:
            try:
                current = itrust.trust("jasper")
                if current < 0.75:          # only vouch if not already high
                    itrust.vouch("jasper", boost=5.0)
                    log.info("[V4] Pre-vouched 'jasper' in InterlocutorTrust.")
            except Exception:
                pass

        # Try auto-graduate any already-mature frontier sub-groups on boot
        if frontier is not None:
            try:
                from trait_influence import _all_known_lower
                all_traits = brain.state.load_traits()
                known = _all_known_lower()
                frontier.sync_from_traits(all_traits, known)
                for polarity in frontier.mature_sub_groups():
                    name = frontier.try_graduate(polarity, llm=brain.llm)
                    if name:
                        log.info(f"[V4] Frontier auto-graduated '{name}' on boot.")
            except Exception as _e:
                log.debug(f"[V4] Frontier boot-graduation skipped: {_e}")

        log.info("[V4] Trust gate + FrontierGroup wired into persona.")

    except Exception as e:
        log.debug(f"[V4] _wrap_trust_frontier skipped: {e}")


def activate_v4(parts: Dict[str, Any]) -> V4Core:
    dreamer = parts["dreamer"]
    bridge = parts.get("bridge")
    workspace = dreamer.brain.artificer.workspace
    core = V4Core(arbiter=Arbiter(workspace), workspace=workspace,
                  dreamer=dreamer, bridge=bridge)

    # 1. demonstration-grade evidence weight
    paper_mod._STRENGTH.setdefault("demonstration", DEMONSTRATION_WEIGHT)

    # 2. single law at the bridge's enforcement point
    if bridge is not None:
        bridge._enforce_continuity_obligation = types.MethodType(
            _make_enforce(core), bridge)

    # 3. the prompt reads the same law
    _patch_prompt(core)

    # 4. sanitize + honesty at the outermost executor
    _wrap_executor(core)

    # 5. deterministic PATCH precheck outranks the LLM proofreader
    _wrap_verifier(core)

    # 6. honest reward + rotation grace
    _wrap_efficacy(core, parts.get("omega"))
    _wrap_rotation(core)

    # 7. persistent v4 memory (retirement + calibration survive restarts)
    v4_state.load(core)
    # The arbiter must never demand repair of a retired instrument (live
    # 2026-06-11 16:10-20:01: repair directive vs [RETIRED] refusal loop).
    core.arbiter.retired_provider = (lambda: core.retired_experiments)
    core.arbiter.drafted_provider = (lambda text: families.is_drafted(core, text))

    # 8. foresight: falsifiable forecasts, directional surprise, calibrated
    #    confidence - the oracle's surprise finally carries information
    omega = parts.get("omega")
    foresight.wrap_oracle(core, getattr(omega, "oracle", None))

    # 9. preflight salvage: single-argument verbs with pipe payloads are
    #    truncated instead of aborted (VERIFY: C27 | ... -> VERIFY: C27)
    _wrap_preflight()

    # 10. saturated idea families feed the grand-design AVOID block
    _wrap_themes(core)

    # 11. one free breath after ~12 consecutive obligation cycles
    _wrap_hobby_cap()

    # 12. cognitive steering engine — mode-keyed prompt-level (+ optional RepE) steering
    _wrap_steering(core)

    # 13. trust gate + frontier group — self-model wiring
    _wrap_trust_frontier(core)

    log.banner("ASTRA v4 CORE ACTIVE - single arbiter law, honesty tagging, "
               "research budget, sanitized execution")
    return core
