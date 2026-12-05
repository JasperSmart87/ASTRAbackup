"""
arbiter.py — the single law. One directive per cycle; prompt and enforcement
both read it, so they can never disagree.

Why this exists (live run 2026-06-10): continuity.derive_obligation() returns
exactly one obligation, re-derived from the history window every cycle. When a
broken script (repair) and an evidence-hungry claim (gather_evidence) coexist,
the surfaced obligation flip-flopped between cycles — at 20:49 the bridge
blocked PATCH ("requires RESEARCH"), at 20:51 it blocked EXPERIMENT ("requires
PATCH"). The Architect was in a state with no legal move. Separately, READ was
illegal in EVERY mode, so she could never quote the exact line a PATCH needs.

The Arbiter fixes this with four rules:
  R1  All candidate obligations are computed, then ONE wins by fixed priority:
        repair > record_experiment > verify_claim > cite_research >
        gather_evidence > free
      Repair is grounded in DISK truth, not just history text: a referenced
      experiment file that fails ast.parse keeps repair active even after the
      failure entry ages out of the window.
  R2  REQUIRED IS ALWAYS LEGAL: the verb of required_next_move is always in
      allowed_verbs (asserted at construction).
  R3  DIAGNOSTICS ARE ALWAYS LEGAL: READ / VIEW / DEBUG / DOCS / GREP /
      INSTALL / CONTINUITY are permitted in every mode. Investigation is never
      a violation; only *evidence-producing* verbs are gated.
  R4  RESEARCH IS BUDGETED: more than RESEARCH_BUDGET consecutive research
      moves with no new claim/evidence forces a synthesis directive with
      RESEARCH/SEARCH removed — the 25-search treadmill becomes impossible.

The repair directive embeds the failing lines VERBATIM, read fresh from disk,
so a PATCH can finally quote text that actually exists.
"""
from __future__ import annotations

import ast
import os
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, FrozenSet

import continuity as _cont

RESEARCH_BUDGET = 6           # consecutive research moves with no paper growth
_EXCERPT_CONTEXT = 4          # lines of context around the failing line

# R3: always-legal diagnostic / setup verbs.
UNIVERSAL_VERBS: FrozenSet[str] = frozenset({
    "READ", "VIEW", "DEBUG", "DOCS", "GREP", "INSTALL", "CONTINUITY", "LINT",
    "SELF_IMPROVE", "PROPOSE_VERB", "PROPOSE_MODULE", "SHADOW_MERGE", "GENERATE_CANDIDATES", "GENERATE_SI_CANDIDATES", "APPROVE_WHITELIST", "PROMOTE_VERB",
    # Tool-building verbs — universal by design (dream.py's constraint footer has
    # promised "FORGE/EXECUTE_TOOL always fine for diagnostics and tool-building"
    # since the prompt-side filter was written), but this law never caught up:
    # live 2026-07-08 21:09 the arbiter refused a coherent FORGE (betti_calculator
    # wrapper) under mode=force_synthesis and the fallback discarded the intention.
    # A research budget usually exhausts precisely because an instrument is
    # MISSING; forbidding instrument-building at that moment locks the loop shut.
    # The prompt and the law must never disagree about where the skin stretches.
    "FORGE", "EXECUTE_TOOL",
    # SLEEP -- self-restart with continuity (Jasper, 2026-07-09). Universal by
    # design: adopting a freshly committed self-modification requires a restart
    # in ANY mode, and the verb is rate-limited + note-gated in dream_exec.
    "SLEEP",
}) | frozenset(
    # ASTRA_TIMELINE_NOTEBOOK / ASTRA_TIMELINE_ASK (default 1; 0 = not legal, as
    # before): writing my notebook or asking Jasper never breaks an obligation.
    (("NOTEBOOK",) if os.environ.get("ASTRA_TIMELINE_NOTEBOOK", "1") != "0" else ())
    + (("ASK_JASPER",) if os.environ.get("ASTRA_TIMELINE_ASK", "1") != "0" else ())
    + (("PROCEED",) if os.environ.get("ASTRA_OPEN_TOOLS", "1") != "0"
       and os.environ.get("ASTRA_SELF_JUDGMENT", "1") != "0" else ())
    # ASTRA_SELF_MODEL (batch 20261015-1708, default 0 = unknown verb, as before)
    + (("SELF_MODEL",) if os.environ.get("ASTRA_SELF_MODEL", "0") == "1" else ())
)

_MODE_VERBS: Dict[str, FrozenSet[str]] = {
    # SELF_IMPROVE legal under repair so queue/in-flight arcs can finish
    # while a science ImportError is still open (live 19:31 contradiction).
    "repair":            frozenset({"PATCH", "EXPERIMENT", "RECORD", "VERIFY",
                                    "SELF_IMPROVE"}),
    # Live 20:06: under mode=self_improve she still chose EXPERIMENT (legal)
    # and thrash-imported compute_betti instead of finishing PATCH/--post.
    # Self-mod arcs are PATCH + --post only; science waits until SI closes.
    "self_improve":      frozenset({"PATCH", "SELF_IMPROVE"}),
    "record_experiment": frozenset({"RECORD", "HYPOTHESIZE"}),
    # Live 2026-06-11 10:41-10:59: verify_claim blocked EXPERIMENT four times
    # while the experiment WAS the verification (a peak-comparison analysis of
    # already-recorded data). Verifying a quantitative claim usually needs
    # computation; prose-only VERIFY is the degenerate case, not the rule.
    "verify_claim":      frozenset({"VERIFY", "RECORD", "EXPERIMENT"}),
    # Live 2026-06-11 (runs 4-6): supported claims created NO obligation, so
    # verified ideas were simply re-hypothesized forever - she never once
    # wrote the paper. A supported claim whose family has no drafted section
    # now demands DRAFT; drafting is how a line of inquiry CLOSES.
    "draft_section":     frozenset({"DRAFT", "SYNTHESIZE", "WRITE"}),
    "cite_research":     frozenset({"CITE", "HYPOTHESIZE"}),
    "gather_evidence":   frozenset({"RESEARCH", "SEARCH", "EXPERIMENT",
                                    "HYPOTHESIZE", "RECORD", "CITE"}),
    "force_synthesis":   frozenset({"HYPOTHESIZE", "RECORD", "DRAFT", "VERIFY",
                                    "SYNTHESIZE", "CITE", "EXPERIMENT"}),
}

# self_improve is FIRST: it only fires after a bug has recurred >=3x (repair
# already tried and failed to hold), so it must shout the loudest and preempt
# everything, else she keeps repairing the symptom and stays stuck in the loop.
# (audit pass-2 / engineered-B1: "it needs to shout the loudest")
_PRIORITY = ["self_improve", "repair", "record_experiment", "verify_claim", "draft_section",
             "cite_research", "gather_evidence"]

# SELF_IMPROVE latch: cycles a fired self-improve obligation stays the active law
# after its evidence scrolls out of the 10-entry window. Bounded so it can never
# pin her. (audit pass-2 / engineered-B1)
_SI_LATCH_TTL = 6


def _self_improve_cleared(entries: List[str]) -> bool:
    """True when a recent entry shows a COMPLETED self-mod (post-commit tag
    '[self-improve]') -> clears the latch immediately."""
    for e in entries[-3:]:
        if "[SELF-IMPROVE]" in str(e).upper():
            return True
    return False

_VERB_RE = re.compile(r"^\s*([A-Z_]+)\s*:", re.IGNORECASE)
_LINE_NO_RE = re.compile(r"Line\s*[:=]\s*(\d+)")
_RESEARCH_VERBS = {"RESEARCH", "SEARCH"}
_GROWTH_MARKERS = ("SUCCESS: recorded", "SUCCESS: registered hypothesis",
                   "SUCCESS: cited", "SUCCESS: verified", "Limitation recorded")


def _exp_key(name: str) -> str:
    """Normalized experiment key (mirror of activate._exp_key; duplicated here
    because activate imports this module)."""
    base = str(name or "").replace("\\", "/").split("/")[-1].strip().lower()
    if base.endswith(".py"):
        base = base[:-3]
    if base.startswith("exp_"):
        base = base[4:]
    return base


def _verb_of(text: str) -> str:
    # U4-1: prefer shared canonicalize (markdown / synonyms); regex fallback.
    try:
        from command_model import canonicalize_verb
        c = canonicalize_verb(text)
        if c:
            return c
    except Exception:
        pass
    m = _VERB_RE.match(str(text or ""))
    return m.group(1).upper() if m else ""


def _si_snapshot_root() -> str:
    """The root the self-improve law lives under: env override for tests,
    else the csm project root (parent of this package). Run 43: exposed so
    the deliberator precheck can resolve in-flight targets against the SAME
    root as the law and dream_exec, instead of the sandbox workspace."""
    return (os.environ.get("ASTRA_SI_SNAPSHOT_ROOT")
            or os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _boot_protect_on() -> bool:
    """Self-edit lifecycle gap fix 1: ASTRA_LIFECYCLE_PROTECT_BOOT=1, or
    ASTRA_LIFECYCLE_CHECKED_BOOT=1 with ASTRA_SELF_EDIT_LIFECYCLE=1 (all default 0)."""
    e = os.environ.get
    return e("ASTRA_LIFECYCLE_PROTECT_BOOT", "0") == "1" or (
        e("ASTRA_LIFECYCLE_CHECKED_BOOT", "0") == "1" and e("ASTRA_SELF_EDIT_LIFECYCLE", "0") == "1")


def _si_inflight_patch_ok(command: str) -> bool:
    """True when a self-improve snapshot is open AND this PATCH targets its
    file (basename match is enough -- dream_exec re-validates strictly)."""
    try:
        import json as _json
        root = _si_snapshot_root()
        snap = os.path.join(root, "tools", ".self_mod_snapshot.json")
        if not os.path.isfile(snap):
            return False
        with open(snap, "r", encoding="utf-8") as fh:
            tgt = str(_json.load(fh).get("target_file", "")).strip()
        if not tgt or not os.path.isfile(os.path.join(root, tgt)):
            return False
        head = (command.partition(":")[2].split("|", 1)[0]
                .strip().strip("'\"` ").replace("\\", "/"))
        _ok = bool(head) and os.path.basename(head) == os.path.basename(tgt)
        if _ok and _boot_protect_on():
            # Gap fix 1: never make a PATCH of a boot-protected file a universal move
            # (dream_exec and self_checkpoint refuse it as well). Default off.
            try:
                import importlib.util as _ilu_bp
                _spec = _ilu_bp.spec_from_file_location(
                    "astra_guard_pins_arb", os.path.join(root, "tools", "guard_pins.py"))
                _gp = _ilu_bp.module_from_spec(_spec)
                _spec.loader.exec_module(_gp)
                if (__import__('her_way').boot_refusal_unpinned(_gp, tgt, root) if __import__('her_way').on('ASTRA_SELF_EDIT_OPEN')   # audit A2: no pin check
                        else _gp.boot_refusal(tgt, root)):
                    return False
            except Exception as _bpe:  # noqa: BLE001  (fail closed: the move is not universal)
                import sys as _sys_bp
                print(f"[ARBITER] boot-protection check unavailable ({type(_bpe).__name__}: {_bpe}); "
                      f"PATCH of {tgt} not made universal", file=_sys_bp.stderr, flush=True)
                return False
        return _ok
    except Exception:  # noqa: BLE001
        return False


@dataclass
class Directive:
    mode: str                                   # 'free' or a _MODE_VERBS key
    required: str = ""                          # the suggested concrete move
    allowed_verbs: FrozenSet[str] = frozenset() # empty + mode=='free' => no gate
    prompt_block: str = ""
    obligation: Optional[Dict[str, Any]] = None
    repair_excerpt: str = ""

    def __post_init__(self):
        if self.mode != "free":
            self.allowed_verbs = frozenset(self.allowed_verbs) | UNIVERSAL_VERBS
            req_verb = _verb_of(self.required)
            # R2: the required move is always legal. If a required verb ever
            # falls outside the mode set, widen the set rather than deadlock.
            if req_verb and req_verb not in self.allowed_verbs:
                self.allowed_verbs = self.allowed_verbs | {req_verb}

    def permits(self, command: str) -> bool:
        if self.mode == "free":
            return True
        verb = _verb_of(command)
        # Run 34 (live 2026-07-10 19:23-19:29): the in-flight self-improve
        # banner instructs "PATCH: <target>" while most modes list PATCH as
        # NOT legal -- the law contradicted the banner in the SAME prompt,
        # and the arc could never be finished. A PATCH aimed at the open
        # session's target is universal; dream_exec still whitelist- and
        # byte-gates the actual patch.
        if verb == "PATCH" and _si_inflight_patch_ok(command):
            return True
        if not verb:
            return True   # unparseable -> let downstream validators teach
        return verb in self.allowed_verbs

    def legal_moves_line(self) -> str:
        if self.mode == "free":
            return ""
        return ("LEGAL MOVES THIS CYCLE: "
                + ", ".join(sorted(self.allowed_verbs)))


class Arbiter:
    """Stateful only in the cheapest way: caches the directive computed at
    prompt-build time so enforcement at execution time reads the SAME law."""

    def __init__(self, workspace: str = ""):
        self.workspace = os.path.abspath(workspace) if workspace else ""
        self._current: Optional[Directive] = None
        self._si_latch: Optional[Dict[str, Any]] = None  # {"obligation":..,"ttl":int}
        # Set by activate_v4 to core.retired_experiments (a live set of
        # normalized experiment keys). Default: nothing is retired.
        self.retired_provider = None
        # Set by activate_v4: callable(claim_text) -> bool, True when the
        # claim's family already has a drafted paper section.
        self.drafted_provider = None

    def _retired_keys(self):
        try:
            return set(self.retired_provider()) if self.retired_provider else set()
        except Exception:  # noqa: BLE001
            return set()

    # ------------------------------------------------------------------ decide
    def decide(self, project: Dict[str, Any],
               claims: Optional[List[Dict[str, Any]]] = None) -> Directive:
        d = self._decide(project, claims)
        if _cont.unstick_v2_on():
            # ASTRA_OBLIGATION_UNSTICK_V2: remember the claim I am being shown
            # so record_cycle counts stuck cycles for it (v1 counted the
            # ledger's self_improve pick and never reached C1). Bookkeeping
            # only: a failure here is logged, the directive is unchanged.
            try:
                _cont.note_shown_obligation(self.workspace, d.mode,
                                            getattr(d, "obligation", None))
            except Exception as _se:  # noqa: BLE001
                from log import get_logger  # noqa: PLC0415
                get_logger("V4").warning(
                    f"[UNSTICK] shown-claim note skipped: "
                    f"{type(_se).__name__}: {_se}")
        return d

    def _decide(self, project: Dict[str, Any],
                claims: Optional[List[Dict[str, Any]]] = None) -> Directive:
        entries = [str(h) for h in (project or {}).get("history") or []]
        claims = claims or []
        title = str((project or {}).get("title") or "")

        candidates: Dict[str, Dict[str, Any]] = {}
        # All candidates, independently (this is the fix for the flip-flop:
        # we SEE every obligation, then apply one stable priority).
        try:
            rep = _cont._active_repair(entries)
        except Exception:  # noqa: BLE001
            rep = None
        if not rep:
            rep = self._disk_repair_candidate(entries)
        retired_note = ""
        if rep:
            fname = str(rep.get("filename") or "")
            if fname and _exp_key(fname) in self._retired_keys():
                # Live 2026-06-11 16:10-20:01: combined_constraint_scan was
                # RETIRED (persisted across the restart) but still
                # syntax-broken ON DISK, so the disk-repair candidate kept
                # resurrecting a repair directive whose required move the
                # executor refuses ([RETIRED]) - an arbiter-vs-executor
                # contradiction that burned ~15 cycles and one cognitive
                # reset. Retired instruments are recorded Limitations, not
                # repair work: drop the candidate and say so in the prompt.
                retired_note = (
                    f"\nNOTE: {fname} is broken on disk but RETIRED - its "
                    f"failure is already recorded as a Limitation. Do NOT "
                    f"PATCH or re-run it. Build a new instrument under a NEW "
                    f"name, or CITE literature.")
                rep = None
        if rep:
            candidates["repair"] = rep
        try:
            # History CODE_BUG + SI queue + in-flight snapshot (same as
            # continuity.resolve_obligation SI leg) so mode=self_improve wins
            # over repair thrash when AASI work is waiting.
            si = _cont._active_self_improve(entries)
            if not si:
                _ws = self.workspace or ""
                si = (_cont._si_from_queue(_ws)
                      or _cont._si_from_inflight_snapshot(_ws))
            if si:
                candidates["self_improve"] = si
        except Exception:  # noqa: BLE001
            pass
        # DRILL HOOK (engineered-B1): a sentinel file deterministically forces a
        # self_improve obligation so the loop can be witnessed without depending on
        # ledger-window timing. Absent in normal operation -> zero effect. Delete it
        # to return to normal. Optional JSON body: {"target":..,"desc":..}.
        try:
            _root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            _force_path = os.path.join(_root, "tools", ".force_self_improve.json")
            if os.path.exists(_force_path) and not os.environ.get("PYTEST_CURRENT_TEST"):
                _t, _desc = "dream_exec.py", "drill: exercise the self-improve loop"
                try:
                    import json as _json
                    _cfg = _json.loads(open(_force_path, encoding="utf-8").read() or "{}")
                    if isinstance(_cfg, dict):
                        _t = str(_cfg.get("target") or _t)
                        _desc = str(_cfg.get("desc") or _desc)
                except Exception:  # noqa: BLE001
                    pass
                # Step-aware: once a --pre snapshot is active, advance the required
                # move to --post so the V4 deterministic fallback completes the loop
                # (pre -> post) without depending on the model choosing step 2.
                _snap = os.path.join(_root, "tools", ".self_mod_snapshot.json")
                if os.path.exists(_snap):
                    _req = "SELF_IMPROVE: --post"
                    _note = ("DRILL: a self-improve snapshot is active. Issue "
                             "SELF_IMPROVE: --post to validate the eval and commit "
                             "(increments trust).")
                else:
                    _req = f"SELF_IMPROVE: {_t} | {_desc}"
                    _note = ("DRILL: forced self-improve obligation (sentinel present). "
                             "Step 1: SELF_IMPROVE: <target> | <desc> to snapshot, then "
                             "SELF_IMPROVE: --post to commit.")
                candidates["self_improve"] = {
                    "mode": "self_improve", "error_type": "DrillForced",
                    "filename": _t, "recurrence_count": 3,
                    "required_next_move": _req,
                    "note": _note,
                }
        except Exception:  # noqa: BLE001
            pass
        try:
            rec = _cont._unrecorded_experiment(entries, claims)
            if rec:
                # Live 2026-07-31: nan / meta-HYPOTHESIZE requirements wall
                # EXPERIMENT forever. Drop unusable obligations.
                _req = str(rec.get("required_next_move") or "")
                _rh = str(rec.get("result_hint") or "")
                _cid = rec.get("claim_id")
                _meta = (
                    "testable claim worth" in _req.lower()
                    or "indicates a specific testable claim" in _req.lower()
                )
                _junk = False
                try:
                    _junk = bool(_cont._result_hint_unrecordable(_rh))
                except Exception:  # noqa: BLE001
                    _junk = False
                if (not _cid) and (_meta or _junk or not _rh):
                    pass  # do not latch
                else:
                    candidates["record_experiment"] = rec
        except Exception:  # noqa: BLE001
            pass
        try:
            cit = _cont._uncited_research(entries, claims)
            # A cite obligation is only real when there is a real source to
            # cite. Live 2026-06-10 19:45-class bug: a no-result search body
            # ("no usable source found...") became a mandatory CITE of nothing.
            if cit and self._citable(cit, entries):
                candidates["cite_research"] = cit
        except Exception:  # noqa: BLE001
            pass
        self._claim_candidates(claims, title, candidates)
        self._draft_candidate(claims, candidates, entries)

        # FIX 2: drop phantom self_improve (no snapshot / vague seed / --post alone)
        try:
            _ws = self.workspace or ""
            if "self_improve" in candidates:
                _si_ob = candidates["self_improve"]
                if not _cont.si_obligation_is_grounded(_si_ob, _ws):
                    candidates.pop("self_improve", None)
                    self._si_latch = None
                    self._si_latch_streak = 0
                    try:
                        import logging as _logging
                        _logging.getLogger(__name__).info(
                            "[ARBITER] dropped ungrounded self_improve "
                            "(no session / vague seed) — phantom mode blocked"
                        )
                    except Exception:  # noqa: BLE001
                        pass
            elif self._si_latch is not None:
                _latched = (self._si_latch or {}).get("obligation")
                if not _cont.si_obligation_is_grounded(_latched, _ws):
                    self._si_latch = None
                    self._si_latch_streak = 0
        except Exception:  # noqa: BLE001
            pass

        # SELF_IMPROVE LATCH: hold a fired self-improve obligation across cycles so
        # it is not lost when its evidence scrolls out of the window or a hobby roll
        # tries to rotate projects. Bounded by _SI_LATCH_TTL; cleared on a completed
        # self-mod.
        try:
            if not hasattr(self, "_si_latch_streak"):
                self._si_latch_streak = 0
            try:
                _K = int(os.environ.get(
                    "ASTRA_SI_MODE_MAX_CONSECUTIVE",
                    os.environ.get("ASTRA_SI_LATCH_HARD_RELEASE", "5"),
                ))
            except (TypeError, ValueError):
                _K = 5
            try:
                from config import CONFIG as _CFG_SI
                _K = int(getattr(
                    getattr(_CFG_SI, "security", None),
                    "si_mode_max_consecutive_cycles",
                    _K,
                ) or _K)
            except Exception:  # noqa: BLE001
                pass
            _K = max(2, _K)
            # Science breath: after hard-release, skip queue SI for one cycle
            # so EXPERIMENT can run (ADVICE run5 §3).
            if int(getattr(self, "_si_science_breath", 0) or 0) > 0:
                self._si_science_breath = int(self._si_science_breath) - 1
                candidates.pop("self_improve", None)
                self._si_latch = None
                try:
                    import logging as _logging
                    _logging.getLogger(__name__).info(
                        "[ARBITER] SI science breath active — EXPERIMENT legal "
                        f"this cycle (remaining={self._si_science_breath})"
                    )
                except Exception:  # noqa: BLE001
                    pass
            if "self_improve" in candidates:
                self._si_latch_streak = int(getattr(self, "_si_latch_streak", 0) or 0) + 1
                if self._si_latch_streak >= _K and not __import__('her_way').on('ASTRA_NO_COUNT_CAPS'):   # audit B3
                    self._si_latch = None
                    self._si_latch_streak = 0
                    self._si_science_breath = 1
                    candidates.pop("self_improve", None)
                    try:
                        import logging as _logging
                        _logging.getLogger(__name__).info(
                            f"[ARBITER] SI latch HARD-RELEASE after {_K} "
                            f"consecutive elections — one science breath granted"
                        )
                    except Exception:  # noqa: BLE001
                        pass
                else:
                    self._si_latch = {
                        "obligation": candidates["self_improve"],
                        "ttl": _SI_LATCH_TTL,
                    }
            elif self._si_latch is not None:
                if _self_improve_cleared(entries) or int(self._si_latch.get("ttl", 0)) <= 0:
                    self._si_latch = None
                    self._si_latch_streak = 0
                else:
                    candidates["self_improve"] = self._si_latch["obligation"]
                    self._si_latch["ttl"] = int(self._si_latch["ttl"]) - 1
                    self._si_latch_streak = int(getattr(self, "_si_latch_streak", 0) or 0) + 1
                    if self._si_latch_streak >= _K and not __import__('her_way').on('ASTRA_NO_COUNT_CAPS'):   # audit B3
                        self._si_latch = None
                        self._si_latch_streak = 0
                        candidates.pop("self_improve", None)
            else:
                if _self_improve_cleared(entries):
                    self._si_latch_streak = 0
        except Exception:  # noqa: BLE001
            self._si_latch = None
            self._si_latch_streak = 0

        mode = next((m for m in _PRIORITY if m in candidates), None)
        # Set by the streak cap below. It grants ONE cycle of widened verbs;
        # it never re-elects a different mode. See the cap body for why.
        _breath = False
        # Generic mode streak cap (ADVICE run6): no non-free mode may own the
        # law for more than N consecutive cycles. Prevents record_experiment
        # (and future modes) from walling EXPERIMENT forever.
        try:
            if not hasattr(self, "_mode_streak"):
                self._mode_streak = {"mode": None, "n": 0}
            _cap = 3
            try:
                from config import CONFIG as _CFG_M
                _sec = getattr(_CFG_M, "security", None)
                _cap = int(getattr(_sec, "mode_max_consecutive_cycles", 3) or 3)
                if mode == "record_experiment":
                    _cap = int(getattr(
                        _sec, "record_mode_max_consecutive_cycles", _cap) or _cap)
                elif mode == "self_improve":
                    _cap = int(getattr(
                        _sec, "si_mode_max_consecutive_cycles", _cap) or _cap)
            except Exception:  # noqa: BLE001
                pass
            try:
                import os as _os_m
                if mode == "record_experiment":
                    _cap = int(_os_m.environ.get(
                        "ASTRA_RECORD_MODE_MAX_CONSECUTIVE", str(_cap)))
                elif mode == "self_improve":
                    _cap = int(_os_m.environ.get(
                        "ASTRA_SI_MODE_MAX_CONSECUTIVE", str(_cap)))
                else:
                    _cap = int(_os_m.environ.get(
                        "ASTRA_MODE_MAX_CONSECUTIVE", str(_cap)))
            except (TypeError, ValueError):
                pass
            _cap = max(2, _cap)
            if mode is None or mode == "free":
                self._mode_streak = {"mode": "free", "n": 0}
            else:
                _st = self._mode_streak or {"mode": None, "n": 0}
                if _st.get("mode") == mode:
                    _st["n"] = int(_st.get("n") or 0) + 1
                else:
                    _st = {"mode": mode, "n": 1}
                self._mode_streak = _st
                if int(_st["n"]) > _cap and not __import__('her_way').on('ASTRA_NO_COUNT_CAPS'):   # audit B3
                    try:
                        import logging as _logging
                        _logging.getLogger(__name__).info(
                            f"[ARBITER] mode={mode} streak {_st['n']} > cap {_cap} "
                            f"— free breath (EXPERIMENT legal this cycle)"
                        )
                    except Exception:  # noqa: BLE001
                        pass
                    # The breath widens the LEGAL VERBS for one cycle; it
                    # does NOT re-elect a different mode. Popping the winner
                    # and re-running _PRIORITY flipped the active law while
                    # the obligation was still unresolved (repair silently
                    # became gather_evidence on the 4th consecutive cycle) --
                    # the 20:49 two-organ contradiction this module exists to
                    # kill. The cap's own log line above states the intent as
                    # a verb grant ("EXPERIMENT legal this cycle"), not a mode
                    # swap; the SI latch keeps its own bounded release (TTL +
                    # hard-release + science breath) a few blocks above.
                    _breath = True
                    self._mode_streak = {"mode": mode, "n": 0}
        except Exception:  # noqa: BLE001
            pass

        if mode is None:
            d = Directive(mode="free")
            d.prompt_block = retired_note.lstrip()
            self._current = d
            return d

        obligation = candidates[mode]

        # R4: research budget. Only downgrades research-flavored directives;
        # repair/record/cite/verify are already synthesis-shaped.
        if mode == "gather_evidence" and self._research_exhausted(entries):
            d = self._force_synthesis_directive(obligation)
            d.prompt_block += retired_note
            self._current = d
            return d

        required = str(obligation.get("required_next_move") or "").strip()
        excerpt = ""
        if mode == "repair":
            excerpt = self._repair_excerpt(obligation, entries)
        allowed = _MODE_VERBS[mode]
        # Live 2026-06-11 06:00-07:01: verify_claim blocked RESEARCH ~10 times
        # while VERIFY itself kept looping -> two cognitive resets. Verification
        # legitimately needs literature; grant it, but under the same research
        # budget so it cannot become a treadmill.
        if mode == "verify_claim" and not self._research_exhausted(entries):
            allowed = allowed | frozenset({"RESEARCH", "SEARCH"})
        # Live 2026-06-11 10:12-10:16 / 11:31: the bridge nudged "steering to
        # DEBUG+PATCH" on a runtime-broken experiment (KeyError - parses fine,
        # so no disk-repair candidate) while gather_evidence blocked PATCH.
        # Two organs giving contradictory law is the v3 disease this module
        # exists to kill. When a recent experiment actually failed, fixing the
        # instrument IS evidence-gathering: PATCH becomes legal.
        if (mode in ("gather_evidence", "verify_claim")
                and self._recent_exp_failure(entries)):
            allowed = allowed | frozenset({"PATCH"})
        # ASTRA_OBLIGATION_UNSTICK: an uncertain claim WITH evidence could
        # never be settled under gather_evidence (VERIFY was illegal), so
        # even enough new evidence could not close it. VERIFY is legal there.
        if (mode == "gather_evidence" and _cont.unstick_on()
                and (obligation or {}).get("claim_id")):
            _gcid = str((obligation or {}).get("claim_id"))
            if any(str(c.get("id") or "").strip() == _gcid and c.get("evidence")
                   for c in claims):
                allowed = allowed | frozenset({"VERIFY"})
        # Streak-cap breath: the mode stands, but science is legal this cycle
        # so no obligation can wall EXPERIMENT forever.
        if _breath:
            allowed = allowed | frozenset({"EXPERIMENT", "RESEARCH",
                                           "SEARCH", "HYPOTHESIZE"})
        d = Directive(
            mode=mode,
            required=required,
            allowed_verbs=allowed,
            obligation=obligation,
            repair_excerpt=excerpt,
        )
        d.prompt_block = self._render(d) + retired_note
        self._current = d
        return d

    def current(self) -> Optional[Directive]:
        return self._current

    # ------------------------------------------------- candidate helpers
    @staticmethod
    def _recent_exp_failure(entries: List[str]) -> bool:
        """A real experiment failure in the recent window (run output shapes
        only - not aborts or blocked moves)."""
        recent = "\n".join(entries[-10:])
        return ("FAILED (rc=" in recent
                or "EXPERIMENT DOWNGRADED" in recent
                or "Traceback (most recent call last)" in recent)


    @staticmethod
    def _citable(cit: Dict[str, Any], entries: List[str]) -> bool:
        """True when the research that spawned this cite obligation actually
        produced a source: a URL in the hint or in the recent entries."""
        hint = str(cit.get("source_hint") or "")
        if re.search(r"https?://", hint):
            return True
        recent = "\n".join(entries[-6:])
        return bool(re.search(r"https?://", recent))


    def _claim_candidates(self, claims, title, candidates) -> None:
        """verify_claim / gather_evidence from claim statuses (same shapes as
        continuity.derive_obligation's tail, computed as CANDIDATES)."""
        # ASTRA_OBLIGATION_UNSTICK: a claim parked as stuck (unchanged for
        # PARK_AFTER cycles) is not re-elected here either, so the prompt and
        # the hobby gate agree. Empty set (switch off) = the old loop exactly.
        _parked = frozenset()
        _unstick = _cont.unstick_on()
        if _unstick:
            _parked = _cont.parked_claim_ids(self.workspace, claims or [])
        for claim in claims:
            if _parked and str(claim.get("id") or "").strip() in _parked:
                continue
            status = str(claim.get("status") or "").lower()
            evidence = claim.get("evidence") or []
            cid = str(claim.get("id") or "").strip()
            text = str(claim.get("text") or "").strip()
            if status == "hypothesis" and evidence and "verify_claim" not in candidates:
                candidates["verify_claim"] = {
                    "mode": "verify_claim", "claim_id": cid, "claim": text,
                    "required_next_move": f"VERIFY: {cid}",
                }
            elif status in {"hypothesis", "uncertain"} and "gather_evidence" not in candidates:
                # Run 46 (2026-07-13, Bug P): title+text mashed into one query
                # produced a contaminated, mid-word-truncated search string
                # that the deterministic fallback then re-ran all night.
                # Search the CLAIM itself; the title only when no claim text.
                required = (f"RESEARCH: {text}"[:240] if text
                            else "HYPOTHESIZE or RESEARCH the most testable open claim")
                candidates["gather_evidence"] = {
                    "mode": "gather_evidence", "claim_id": cid, "claim": text,
                    "required_next_move": required,
                }
                if _unstick:
                    candidates["gather_evidence"] = _cont.annotate_stuck(
                        candidates["gather_evidence"], self.workspace, claims or [])

    def _draft_candidate(self, claims, candidates, entries=None) -> None:
        """A supported claim with no drafted section demands DRAFT.

        entries: recent project history lines — used as a belt-and-suspenders
        fallback when families.is_drafted() returns False for a claim that was
        actually drafted before the families system started tracking it.
        """
        if "draft_section" in candidates or self.drafted_provider is None:
            return
        recent = list(entries or [])[-40:]
        for claim in claims or []:
            if str(claim.get("status") or "").lower() != "supported":
                continue
            text = str(claim.get("text") or "")
            cid = str(claim.get("id") or "").strip()
            try:
                if self.drafted_provider(text):
                    continue
            except Exception:  # noqa: BLE001
                return
            # Belt-and-suspenders: skip if a DRAFT mentioning this claim ID
            # appears with a SUCCESS marker in recent history.  Catches claims
            # that families.note_draft() couldn't mark because no family entry
            # existed at the time the DRAFT ran (pre-families claims).
            if cid and any(
                "DRAFT" in e and cid in e and "SUCCESS" in e.upper()
                for e in recent
            ):
                continue
            # Section name: first 70 chars of claim text (or claim id if empty).
            # MUST be "DRAFT: SectionName | prose" — live 2026-06-16 17:40: the
            # previous "DRAFT: the paper section arguing ..." form had no pipe,
            # so dream_exec rejected it with "DRAFT requires: SectionName | prose".
            _section_name = text[:70].rstrip(". ").strip() or f"Claim {cid}"
            candidates["draft_section"] = {
                "mode": "draft_section", "claim_id": cid, "claim": text,
                "required_next_move": (
                    f"DRAFT: {_section_name} | "
                    f"Synthesise all recorded evidence for claim {cid} into a "
                    f"coherent paper argument. State the core finding, cite "
                    f"supporting experiments by name with key numerical results, "
                    f"and explain the theoretical significance for the paper's "
                    f"overall framework."
                ),
            }
            return

    def _disk_repair_candidate(self, entries: List[str]) -> Optional[Dict[str, Any]]:
        """Ground repair in DISK truth: if a recently-referenced experiment file
        fails ast.parse right now, repair stays active even when the failure
        entry has aged out of the history window."""
        if not self.workspace:
            return None
        recent = "\n".join(entries[-12:])
        for name in re.findall(r"([\w.\-/\\]+\.py)", recent):
            path = self._find_file(os.path.basename(name))
            if not path:
                continue
            # Ticket 4: disposable exp_*.py never open disk-repair mode
            try:
                if _cont.is_disposable_experiment_script(
                        os.path.basename(path)) or _cont.is_disposable_experiment_script(name):
                    continue
            except Exception:  # noqa: BLE001
                if os.path.basename(path).lower().startswith("exp_"):
                    continue
            try:
                src = open(path, "r", encoding="utf-8", errors="replace").read()
                # CPython 3.11 raises SyntaxError ("source code string cannot
                # contain null bytes") for NULs, older builds raised
                # ValueError. Detecting the corruption ourselves keeps the
                # dedicated NUL branch below reachable on every version --
                # without this it was dead code and an interrupted write was
                # reported as an ordinary SyntaxError with no line number.
                if "\x00" in src:
                    raise ValueError("source code string cannot contain null bytes")
                ast.parse(src)
            except SyntaxError as e:
                rel = os.path.relpath(path, self.workspace)
                # Use DEBUG (always safe, no placeholder) so the model
                # inspects the file before patching. A PATCH template with
                # "<write the corrected line here>" gets applied literally by
                # the deterministic fallback — DEBUG avoids that corruption.
                name_only = os.path.splitext(os.path.basename(path))[0]
                _req = f"DEBUG: {name_only}"
                return {
                    "mode": "repair",
                    "filename": os.path.basename(path),
                    "exception": f"SyntaxError: {e.msg} (line {e.lineno})",
                    "required_next_move": _req,
                    "line_no": e.lineno,
                }
            except ValueError:
                # NUL bytes (interrupted write) raise ValueError, not
                # SyntaxError - the Aurora-loop corruption class. Seen live
                # 2026-06-10: exp_entropy_constraint_scan.py, 199 NULs.
                # Use DEBUG (always actionable, no placeholder) so the model
                # can inspect the file before attempting a rewrite.
                rel = os.path.relpath(path, self.workspace)
                name_only = os.path.splitext(os.path.basename(path))[0]
                return {
                    "mode": "repair",
                    "filename": os.path.basename(path),
                    "exception": "ValueError: file contains NUL bytes (interrupted write)",
                    "required_next_move": f"DEBUG: {name_only}",
                    "line_no": 1,
                }
            except Exception:  # noqa: BLE001
                continue
        return None

    # ------------------------------------------------- research budget
    def _research_exhausted(self, entries: List[str]) -> bool:
        run = 0
        for entry in reversed(entries):
            verb_m = re.search(r"\[([A-Z_ /]+)\]", entry)
            verb = (verb_m.group(1).strip().upper() if verb_m else _verb_of(entry))
            if any(marker in entry for marker in _GROWTH_MARKERS):
                return False
            if verb in _RESEARCH_VERBS:
                run += 1
                if run >= RESEARCH_BUDGET:
                    return True
                continue
            if verb in {"REJECTED / CONTINUITY", "META DIRECTIVE", "BRIDGE OVERRIDE"}:
                continue   # noise entries do not reset the run
            if verb:
                return False
        return False

    def _force_synthesis_directive(self, obligation: Dict[str, Any]) -> Directive:
        cid = str(obligation.get("claim_id") or "").strip()
        target = f" on claim {cid}" if cid else ""
        required = (f"HYPOTHESIZE: <the most testable specific claim your research "
                    f"so far implies{target}>")
        d = Directive(
            mode="force_synthesis",
            required=required,
            allowed_verbs=_MODE_VERBS["force_synthesis"],
            obligation=obligation,
        )
        d.prompt_block = self._render(d)
        return d

    # ------------------------------------------------- repair grounding
    def _find_file(self, basename: str) -> Optional[str]:
        if not (self.workspace and basename):
            return None
        direct = os.path.join(self.workspace, "paper", "experiments", basename)
        if os.path.isfile(direct):
            return direct
        for root, dirs, files in os.walk(self.workspace):
            dirs[:] = [x for x in dirs if not x.startswith((".", "__"))]
            if basename in files:
                return os.path.join(root, basename)
        return None

    def _repair_excerpt(self, obligation: Dict[str, Any],
                        entries: List[str]) -> str:
        path = self._find_file(str(obligation.get("filename") or ""))
        if not path:
            return ""
        try:
            lines = open(path, "r", encoding="utf-8", errors="replace").read().splitlines()
        except OSError:
            return ""
        line_no = obligation.get("line_no")
        if not line_no:
            recent = "\n".join(entries[-8:])
            m = None
            for m in _LINE_NO_RE.finditer(recent):
                pass   # keep the LAST match (most recent failure)
            if m:
                line_no = int(m.group(1))
        if not line_no or not (1 <= int(line_no) <= len(lines)):
            line_no = 1
        line_no = int(line_no)
        lo = max(1, line_no - _EXCERPT_CONTEXT)
        hi = min(len(lines), line_no + _EXCERPT_CONTEXT)
        shown = []
        for i in range(lo, hi + 1):
            marker = ">>" if i == line_no else "  "
            shown.append(f"{marker} {lines[i-1]}")
        rel = os.path.relpath(path, self.workspace) if self.workspace else path
        return (f"FILE ON DISK ({rel}, line {line_no} failed):\n"
                + "\n".join(shown)
                + "\nFor PATCH, copy the OLD line EXACTLY as shown above "
                  "(without the marker), then give the fixed line.")

    # ------------------------------------------------- prompt rendering
    def _render(self, d: Directive) -> str:
        ob = d.obligation or {}
        head = {
            "self_improve": (
                "ACTIVE OBLIGATION: SELF_IMPROVE — recurring code-level bug detected. "
                "Fix your own pipeline. Three steps, in order — do not skip any:"
                "\n  Step 1: SELF_IMPROVE: <whitelisted_file> | <description>"
                "\n  Step 2: PATCH: <same_file> | <exact_old_line> | <fixed_line>"
                "\n  Step 3: SELF_IMPROVE: --post"
                "\nWhitelisted: astra_v4/arbiter.py, continuity.py, "
                "dream_exec.py, honesty.py, affect.py"
            ),
            "repair": "ACTIVE OBLIGATION: REPAIR - a broken instrument blocks all evidence.",
            "record_experiment": "ACTIVE OBLIGATION: RECORD - an experiment produced a result that is not yet in the paper.",
            "verify_claim": "ACTIVE OBLIGATION: VERIFY - a claim has evidence awaiting adjudication.",
            "cite_research": "ACTIVE OBLIGATION: CITE - research found a source that is not yet anchored to a claim.",
            "gather_evidence": "ACTIVE OBLIGATION: EVIDENCE - an open claim needs grounding.",
            "draft_section": ("ACTIVE OBLIGATION: DRAFT - a supported claim has no "
                              "paper section. Writing it is how this line of inquiry "
                              "CLOSES; until then the idea will keep circling."),
            "force_synthesis": ("RESEARCH BUDGET EXHAUSTED - %d research moves produced no new "
                                "claim or evidence. Searching again is not allowed this cycle: "
                                "synthesize what you already have." % RESEARCH_BUDGET),
        }.get(d.mode, "")
        parts = [head]
        for key in ("filename", "exception", "experiment", "result_ref",
                    "result_hint", "claim_id", "claim"):
            val = str(ob.get(key) or "").strip()
            if val:
                parts.append(f"  {key.replace('_', ' ').title()}: {val[:200]}")
        if d.required:
            parts.append(f"  Suggested move: {d.required}")
        if d.mode in ("gather_evidence", "verify_claim"):
            _sn = _cont.stuck_note(ob)
            if _sn:
                parts.append("  " + _sn.strip())
        if d.repair_excerpt:
            parts.append(d.repair_excerpt)
        parts.append("  " + d.legal_moves_line())
        parts.append("  Diagnostics (READ/DEBUG/DOCS/INSTALL) are always allowed. "
                     "Do not rotate projects while an obligation is active.")
        return "\n".join(p for p in parts if p)
