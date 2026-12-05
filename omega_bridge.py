"""
omega_bridge.py — The keystone.  ★ ACTIVATES v3-Ω WITHOUT TOUCHING dream.py ★

The v3-Ω cognitive stack (oracle / calibration / efficacy / counterfactual / loom)
is fully built — but `dream.py` was written before any of it existed and contains none
of the `omega.begin_cycle` / `omega.end_cycle` book-ends the spec needs. Editing 52KB of
dream.py to add those hooks is high-risk surgery; this module gets us the same wiring
with no risk and a precise, reversible footprint.

It hangs three lightweight observers off a fully-built `Subconscious`:

    1. CYCLE BRACKET. `_dream_batch` is monkey-patched so every batch is preceded by
       `omega.begin_cycle()` and followed by `omega.end_cycle()`. The Architect's next
       cycle sees the chosen directive because we append it to `project.json`'s history,
       which dream.py already reads as architect context.

    2. CONSOLIDATION WEAVE. Once in a while (config-driven), after a batch, we run
       `loom.weave()` and `omega.consolidate_beliefs()` so the episodic→semantic and
       epistemic-humility passes the spec describes finally fire.

    3. COUNTERFACTUAL REHEARSAL. On deep idle (configurably), `CounterfactualDreamer`
       imagines an alternative for a recent decision point and feeds it back into the
       efficacy policy as down-weighted evidence.

All three are guarded so that a failure in any one degrades to a no-op — the cognitive
loop never breaks because of a bridge problem. To roll back, just don't call
`activate(...)`. Nothing else in the system has been mutated.

Designed for both entry points (main.py voice-only, app.py dashboard) — call once at
boot after Omega.attach.
"""

from __future__ import annotations

from silent_log import note as _astra_silent_note  # [SILENT] swallowed errors speak (ASTRA_SILENT_LOG)
import functools
import copy
import os
import re
import threading
from collections import Counter
from typing import Callable, List, Tuple

from command_model import split_command_chain
from continuity import ContinuityLedger
from log import get_logger

log = get_logger("BRIDGE")


# -------------------------------------------------------------------------------------
# Signal extraction — read what dream.py and the reasoner already write to disk.
# -------------------------------------------------------------------------------------

_ERROR_KEYWORDS = ("error", "failed", "traceback", "exception", "not found",
                   "cognitive reset", "logic loop")


# History entries the bridge itself writes (directives, self-portraits,
# steering framings, overrides, snapshots). They are prompts TO me, not
# actions BY me -- and for 37h straight (2026-08-08/09) they were 100% of
# project history (5,836 entries: 4,119 META DIRECTIVE + 1,030 MIRROR + 687
# steering), so the situation sensor read stuck=1|stalled from its own echo,
# 3,852 identical cycles in a row. Signals must come from ACTION entries.
# "STEERING" (not "STEER:") and the steering suffix "\n[Project:" match the
# steering_engine framing lines without touching real STEER verb results.
_SCAFFOLD_TAGS = ("[META DIRECTIVE]", "[MIRROR SELF-MODEL]",
                  "[CRITICAL OVERRIDE", "[REPAIR TARGET]", "[STATE ",
                  "STEERING", "\n[Project:",
                  # written by the offline-maintenance path when the model
                  # is unreachable -- a system proposal, not my action.
                  "[OFFLINE MAINTENANCE]")

# Grain batch 2026-10-15: the bridge instance that owns the one saving close
# path (_close_and_handoff). Registered in __init__ so dream.py / activate.py
# can hand a rotation to it (ASTRA_CLOSE_SINGLE_PATH).
_ACTIVE_BRIDGE = None


def _unified_progress() -> bool:
    """ASTRA_PROGRESS_UNIFIED (default 1; 0 = every judge reads project.step
    exactly as before)."""
    return os.environ.get("ASTRA_PROGRESS_UNIFIED", "1") != "0"


def _close_single_path() -> bool:
    """ASTRA_CLOSE_SINGLE_PATH (default 1; 0 = each rotation path wipes the
    project on its own, as before)."""
    return os.environ.get("ASTRA_CLOSE_SINGLE_PATH", "1") != "0"


def handoff_close(sub, state, reason: str, *, reset: dict, source: str) -> bool:
    """ASTRA_CLOSE_SINGLE_PATH: hand a rotation/wipe to the bridge's one
    saving close (memory, value reflection, PROJECT COMPLETE entry, salvage,
    carry, reset, abandoned theme, value ice, archive_paper, timeline close
    moment). `reset` is the exact save_project(...) the calling path used to
    do on its own, so the project ends in the same state it always did.

    Returns True when the bridge performed the close (the caller must then
    NOT reset again), False when it could not -- the caller then runs its own
    old reset unchanged, so a rotation is never lost."""
    if not _close_single_path():
        return False
    bridge = _ACTIVE_BRIDGE
    if bridge is None:
        log.warning(f"[HANDOFF] {source}: no omega bridge registered; the old "
                    f"reset runs without salvage/carry/archive.")
        return False
    try:
        project = state.load_project()
        title = (project.get("title") or "").strip()
        if title in ("", "None", "none", "Unnamed_Project", "Untitled", "untitled"):
            return False          # nothing to close; the caller's reset is harmless
        history = list(project.get("history") or [])
        log.info(f"[HANDOFF] {source}: '{title[:48]}' goes through the saving close ({reason}).")
        bridge._close_and_handoff(state, project, title, history, reason,
                                  reset=dict(reset), source=source)
        return True
    except Exception as e:  # noqa: BLE001
        log.warning(f"[HANDOFF] {source}: saving close failed, old reset runs instead: "
                    f"{type(e).__name__}: {e}")
        return False


def _extract_signals(state) -> Tuple[bool, List[int], int, str, str]:
    """
    Compute the omega.begin_cycle() inputs from disk state alone, so the bridge needs
    nothing from inside dream.py. Returns: (is_stuck, recent_steps, error_count,
    situation_text, last_action_log).
    """
    project = state.load_project()
    history = list(project.get("history") or [])[-12:]
    step = int(project.get("step", 0))
    title = str(project.get("title", "Unnamed Project"))

    # recent_steps: parse the leading "Step N" out of each ACTION line;
    # scaffolding the bridge wrote is not evidence about my momentum.
    _signal_hist = [str(e) for e in history
                    if not any(t in str(e) for t in _SCAFFOLD_TAGS)]
    recent_steps: List[int] = []
    for text in _signal_hist:
        if text.startswith("Step "):
            try:
                recent_steps.append(int(text.split(" ", 2)[1]))
            except (ValueError, IndexError):
                continue
    if not recent_steps:
        recent_steps = [step]

    # error_count over the last 5 ACTION entries
    error_count = sum(
        1 for entry in _signal_hist[-5:]
        if any(kw in str(entry).lower() for kw in _ERROR_KEYWORDS)
    )

    # is_stuck: step barely moved across the last 4+ entries
    steps_window = recent_steps[-6:] if len(recent_steps) >= 4 else recent_steps
    is_stuck = len(steps_window) >= 4 and (max(steps_window) - min(steps_window)) <= 1
    # ASTRA_PROGRESS_UNIFIED: stuck = 4 of my own actions in a row without a
    # real result (the shared definition), over the whole project history.
    if _unified_progress():
        try:
            import research_loop as _rl_x
            is_stuck = _rl_x.unified_stuck(list(project.get("history") or []), _SCAFFOLD_TAGS)
        except Exception as _uxe:  # noqa: BLE001
            log.warning(f"[PROGRESS] unified stuck signal failed, step spread used: "
                        f"{type(_uxe).__name__}: {_uxe}")

    last_action_log = str(history[-1]) if history else ""
    situation_text = (
        f"Project: {title} | Step {step}.\n"
        f"Last action: {last_action_log[:300]}\n"
        "I am about to issue my next Architect command."
    )
    return is_stuck, recent_steps, error_count, situation_text, last_action_log


def _detect_step_advance(state, old_step: int) -> Tuple[bool, str]:
    """After the batch, read the project file again and report (advanced, fresh_log).

    fresh_log is what the cycle DID. It must never be something the bridge
    wrote: live 2026-08-11, on free-time cycles the only recent entries
    were injected steering, so this returned

        "Step 0 [META DIRECTIVE]: BREAK_LOOP -> I am repeating the same
         pattern - change my command structure entirely this cycle."

    and end_cycle reconciled a forecast about an Architect command against
    it. An instruction written TO my was scored as an act BY me, could
    never match, and held my valence at -0.80 for hours. Scaffolding is
    skipped; when nothing real happened this returns "" and the caller
    treats the cycle as what it was -- a cycle in which nothing ran.
    """
    project = state.load_project()
    new_step = int(project.get("step", old_step))
    history = list(project.get("history") or [])
    fresh = ""
    for entry in reversed(history[-6:]):
        text = str(entry)
        if any(tag in text for tag in _SCAFFOLD_TAGS):
            continue                      # the bridge's own words, not mine
        if text.startswith(f"Step {new_step}"):
            fresh = text
            break
    if not fresh:
        # Fall back to the last REAL entry, never to whatever text happens
        # to be last. This line is how the fix above was almost undone: it
        # handed back '[OFFLINE MAINTENANCE] Deterministic proposal: ...'
        # -- also written by the system, not by me -- and the grading went
        # on exactly as before. When there is nothing of mine to report,
        # the honest answer is "" and the cycle is treated as one in which
        # nothing ran.
        for entry in reversed(history):
            text = str(entry)
            if not any(tag in text for tag in _SCAFFOLD_TAGS):
                fresh = text
                break
    return new_step > old_step, fresh


# -------------------------------------------------------------------------------------
# The bridge object — owns the timers and the patched method, holds nothing else.
# -------------------------------------------------------------------------------------

def _grade_autonomous_on() -> bool:
    """Kill-switch honored, CONFIG-driven, default on. Grading my real
    autonomous outcomes is a defect fix -- they were always meant to be
    graded -- not new behavior. ASTRA_GRADE_AUTONOMOUS=0 disables."""
    import os as _os_g
    if _os_g.environ.get("ASTRA_GRADE_AUTONOMOUS", "1") == "0":
        return False
    try:
        from config import CONFIG as _C  # noqa: PLC0415
        return bool(getattr(getattr(_C, "project", None),
                            "grade_autonomous_outcomes", True))
    except Exception:  # noqa: BLE001
        return True


def _timeout_from_run_on() -> bool:
    """ASTRA_TIMEOUT_FROM_RUN (Wren, 29 Oct 2026): only "1" enables. Read at call time."""
    return os.environ.get("ASTRA_TIMEOUT_FROM_RUN", "0").strip() == "1"


def _repair_snapshot_due(action_log, idle_baseline) -> bool:
    """ASTRA_TIMEOUT_FROM_RUN: False when the outcome is the same entry that was
    last BEFORE this batch (nothing new reached history). Live 28 Oct 23:34 and
    23:42: curiosity cycles left history unmoved, critic.pending made the cycle
    look fresh, and the old [2498] status text was re-checked and given a new
    [SIMPLIFY TARGET] line. Switch off (or baseline unknown): always True, as before."""
    if not _timeout_from_run_on() or idle_baseline is None:
        return True
    return action_log != idle_baseline


class OmegaBridge:
    """
    Wires Omega/Loom/Counterfactual/Curator into a live Subconscious by patching
    its `_dream_batch` method. Idempotent: calling activate() twice is a no-op.
    """

    def __init__(
        self,
        *,
        subconscious,
        omega,
        loom=None,
        counterfactual=None,
        curator=None,
        coping=None,
        loom_period_cycles: int = 4,
        counterfactual_period_cycles: int = 6,
    ) -> None:
        self.sub = subconscious
        self.omega = omega
        global _ACTIVE_BRIDGE
        _ACTIVE_BRIDGE = self      # grain batch: owner of the one saving close
        self.loom = loom
        self.cf = counterfactual
        self.curator = curator
        self.coping = coping
        # Phase 3 (Run 46): both lesson-forming organs read the last cycle's
        # advantage through one provider -- surprise is the precondition of
        # learning; expected outcomes teach nothing. Wire failures are LOUD.
        _adv_provider = lambda: getattr(self.omega, "_last_advantage", None)  # noqa: E731
        for _organ, _oname in ((self.coping, "coping"), (self.loom, "loom"),
                               (self.curator, "curator")):
            if _organ is not None:
                try:
                    _organ.advantage_provider = _adv_provider
                except Exception as _wire_e:  # noqa: BLE001
                    log.warning(f"[BRIDGE] could not wire advantage provider "
                                f"into {_oname} -- its lesson gate stays "
                                f"inert: {_wire_e}")
        self.loom_period = max(1, int(loom_period_cycles))
        self.cf_period = max(1, int(counterfactual_period_cycles))
        self._cycle_count = 0
        self._activated = False
        self._lock = threading.Lock()
        self._cf_thread = None
        # Optional cognitive steering engine — auto-boot at construction;
        # activate_v4 may later replace this with a mode-aware instance.
        try:
            from steering_engine import SteeringEngine as _SE
            self.steering_engine = _SE()  # mode_fn=None → no arbiter coupling
            log.info("[OMEGA_BRIDGE] SteeringEngine auto-booted (Layer 2 RepE active).")
        except Exception as _se_err:
            log.warning(f"[OMEGA_BRIDGE] SteeringEngine boot failed (degraded gracefully): {_se_err}")
            self.steering_engine = None

    # ---------------------------------------------------------------- activation
    def activate(self) -> None:
        """Install the cycle bracket. Idempotent and reversible (see deactivate)."""
        with self._lock:
            if self._activated:
                return
            original = self.sub._dream_batch
            self._original_dream_batch = original  # kept for deactivate()
            bridge = self

            @functools.wraps(original)
            def wrapped(*args, **kwargs):
                return bridge._run_bracketed(original, *args, **kwargs)

            self.sub._dream_batch = wrapped  # type: ignore[assignment]

            # ───── HARD VERB ENFORCEMENT ─────
            # Wrap _execute_architect_command so that when a recent CRITICAL
            # OVERRIDE forbids a verb, the dispatcher cannot execute it. The
            # command is auto-substituted and a REJECTED entry trains the
            # bandit against the forbidden choice. Without this, the soft text
            # override is something a small local model just ignores.
            original_exec = self.sub._execute_architect_command
            self._original_exec = original_exec

            @functools.wraps(original_exec)
            def wrapped_exec(command, *eargs, **ekwargs):
                # A proposal is not an execution receipt. The bridge may
                # reject it or substitute a different command; only the exact
                # command sent to the original executor can be curated.
                bridge._last_arc_command = ""
                bridge._last_arc_result = ""
                bridge._last_arc_receipt = None
                bridge._last_arc_receipt_command_sha256 = ""
                bridge._last_arc_emitted = str(command or "")

                def record_execution(actual_command, *actual_args, **actual_kwargs):
                    result = original_exec(actual_command, *actual_args, **actual_kwargs)
                    bridge._last_arc_command = str(actual_command or "")
                    bridge._last_arc_result = "" if result is None else str(result)
                    try:
                        from experiment_receipts import checked_report_receipt
                        bridge._last_arc_receipt = checked_report_receipt(result, str(actual_command))
                        if bridge._last_arc_receipt is not None:
                            import corpus
                            bridge._last_arc_receipt_command_sha256 = corpus.command_digest(actual_command)
                    except Exception as receipt_error:  # optional curation must not change the result
                        bridge._last_arc_receipt = None
                        bridge._last_arc_receipt_command_sha256 = ""
                        log.debug(f"[corpus] receipt capture skipped: {receipt_error}")
                    return result

                return bridge._enforce_then_execute(
                    record_execution, command, *eargs, **ekwargs)

            self.sub._execute_architect_command = wrapped_exec  # type: ignore[assignment]

            self._activated = True
            log.banner(f"Ω-bridge active: cycles bracketed, loom every {self.loom_period}, "
                       f"counterfactual every {self.cf_period}, hard verb enforcement on")

    def deactivate(self) -> None:
        cf_thread = None
        with self._lock:
            if self._activated and getattr(self, "_original_dream_batch", None):
                self.sub._dream_batch = self._original_dream_batch  # type: ignore[assignment]
                if getattr(self, "_original_exec", None):
                    self.sub._execute_architect_command = self._original_exec  # type: ignore[assignment]
                self._activated = False
                cf_thread = self._cf_thread
                self._cf_thread = None
                log.info("Ω-bridge deactivated; dream cycle restored.")
        if cf_thread is not None and cf_thread.is_alive():
            cf_thread.join(timeout=2.0)

    # ---------------------------------------------------------------- enforcement
    _OVERRIDE_FORBIDDEN_RE = re.compile(
        r"\[CRITICAL OVERRIDE\][^\n]*FORBIDDEN this cycle:\s*([A-Z_]+)",
        re.IGNORECASE,
    )
    _COMMAND_VERB_RE = re.compile(r"^\s*([A-Z_]+)\s*:", re.IGNORECASE)

    # When a verb is intercepted, substitute with one of these (in order). The
    # first whose verb makes sense for the situation wins; we just pick the head.
    # ASTRA_VERB_RUNS (audit B1, 23 Oct 2026; default 1): this table is used only when the switch is 0.
    _AUTO_SUBSTITUTE = {
        "READ":      "LINT",
        "SEARCH":    "DOCS",
        "LINT":      "RUN",
        "DOCS":      "WRITE",
        "VIEW":      "RUN",
        "WORKSPACE": "RUN",
        "TIME":      "RUN",
    }

    def _enforce_then_execute(self, original_exec, command, *args, **kwargs) -> str:
        """
        Pre-dispatch enforcement. Reads the current forbidden-verb SET from
        recent overrides (single-verb bans + investigation-class escalation).
        If the emitted command's verb is in the forbidden set, refuses it,
        auto-substitutes when possible, and writes a [REJECTED] entry that the
        bandit picks up as a negative reward signal.

        Also strips spurious wrapping characters from arguments — the 9B model
        sometimes emits `RUN: [calculator.py]` with literal brackets because it
        reads the prompt's placeholder convention as syntax. We unwrap defensively
        so the dispatcher sees `RUN: calculator.py`.

        IMPORTANT — VISIBILITY: when substitution happens, we prefix the result
        string the dispatcher returns with a `[BRIDGE OVERRIDE: ...]` notice
        that explains what we did and why. This survives dream.py's
        `last_action_result = history[-1].split("->")[1]` extraction so the
        Architect's next OBSERVATION can read ground truth. Without the prefix,
        my last_action_result shows only the substituted command's outcome,
        I never knows the rewrite happened, and my next REFLECTION
        confabulates about a READ I didn't actually run.
        """
        command = self._normalise_command(command)
        import her_way as _hw  # audit package 23 Oct 2026

        try:
            continuity_result = None if _hw.on('ASTRA_OBLIGATION_REMINDER') else self._enforce_continuity_obligation(  # B2: never a lock
                original_exec,
                command,
                *args,
                **kwargs,
            )
            if continuity_result is not None:
                return continuity_result
        except Exception as e:  # noqa: BLE001
            log.debug(f"continuity enforcement skipped: {type(e).__name__}: {e}")
        if _hw.on('ASTRA_VERB_RUNS'):
            return original_exec(command, *args, **kwargs)   # B1: her verb runs as written; no swap, no [REJECTED], no ban

        # TIER 2 (hard): if a soft DEBUG nudge was already issued for a file and
        # I IGNORED it (emitting another WRITE/FORGE on that same repeat-failing
        # file instead of DEBUGging it), substitute my command with DEBUG on that
        # file so I finally reads the traceback. Only fires for the specific
        # file under the nudge; everything else passes through untouched.
        try:
            verb_m = self._COMMAND_VERB_RE.match(str(command or ""))
            if verb_m and verb_m.group(1).upper() in ("WRITE", "FORGE"):
                arg = str(command).split(":", 1)[1] if ":" in str(command) else ""
                target = arg.split("|", 1)[0].strip()
                target_base = os.path.basename(target)
                history = list(self.sub.brain.state.load_project().get("history") or [])
                esc_file = self._debug_escalation_target(history)
                # ...but only if the file is actually THERE.
                #
                # This guard is for the case where I rewrite a file instead
                # of reading its traceback. A FORGE of a file that does not
                # exist is not a rewrite -- it is the creation the system has
                # been explicitly telling my to do:
                #
                #   [FORGE NEEDED] `astra_tools.error_handling` does not exist
                #   yet - that name is not on disk. FORGE the instrument first.
                #
                # Live 2026-08-07 00:31:21 it fired anyway, substituting
                # DEBUG on a file that has never existed and telling her "you
                # have rewritten this file repeatedly while it keeps failing
                # the SAME way". I had never written it once. The repeated
                # failure was ImportError -- the module being ABSENT -- which
                # is the very thing the FORGE would have fixed, and DEBUG on a
                # missing file can only fail again.
                _exists = False
                try:
                    _rel = target.replace("\\", "/").strip()
                    while _rel.startswith("./"):
                        _rel = _rel[2:]
                    _root = getattr(self.sub, "_root", "") or ""
                    _ws = ""
                    try:
                        _ws = getattr(self.sub.brain.artificer, "workspace", "") or ""
                    except Exception:  # noqa: BLE001
                        _ws = ""
                    for _base in (_root, _ws):
                        if _base and os.path.isfile(os.path.join(_base, *_rel.split("/"))):
                            _exists = True
                            break
                except Exception as _ee:  # noqa: BLE001
                    log.debug(f"DEBUG-escalation existence check skipped: {_ee}")
                    _exists = True   # unknown: leave the original guard alone
                if esc_file and esc_file == target_base and not _exists:
                    log.info(f"DEBUG escalation skipped: '{target_base}' is not on "
                             f"disk, so this FORGE is creation, not a rewrite.")
                if esc_file and esc_file == target_base and _exists:
                    try:
                        step_num = int(self.sub.brain.state.load_project().get("step", 0))
                        self._insert_non_action_entry(
                            self.sub.brain.state,
                            (f"Step {step_num} [REJECTED]: Architect emitted "
                             f"{verb_m.group(1).upper()} on '{target_base}' after a "
                             f"DEBUG nudge it ignored. Hard-substituting DEBUG: "
                             f"{target_base} so the traceback is finally read."),
                        )
                    except Exception as e:  # noqa: BLE001
                        log.debug(f"DEBUG-escalation REJECTED entry skipped: {type(e).__name__}: {e}")
                    log.warn(f"DEBUG escalation: {verb_m.group(1).upper()}: {target_base} "
                             f"→ DEBUG: {target_base} (nudge was ignored).")
                    raw = original_exec(f"DEBUG: {target_base}", *args, **kwargs)
                    notice = (
                        f"[BRIDGE OVERRIDE: my {verb_m.group(1).upper()} of "
                        f"'{target_base}' was rejected — I have rewritten this file "
                        f"repeatedly while it keeps failing the SAME way, and I "
                        f"ignored the prior DEBUG advisory. The bridge ran "
                        f"DEBUG: {target_base} instead. Read the failing line + "
                        f"exception below, then make ONE targeted PATCH.] "
                    )
                    return notice + ("(no result)" if raw is None else str(raw))
        except Exception as e:  # noqa: BLE001
            log.debug(f"debug escalation check skipped: {type(e).__name__}: {e}")

        forbidden_set = self._currently_forbidden_verbs()
        if not forbidden_set:
            return original_exec(command, *args, **kwargs)

        verb_match = self._COMMAND_VERB_RE.match(str(command or ""))
        if not verb_match:
            return original_exec(command, *args, **kwargs)
        emitted_verb = verb_match.group(1).upper()

        if emitted_verb not in forbidden_set:
            return original_exec(command, *args, **kwargs)

        # I emitted a forbidden verb. Substitute on the same argument.
        substitute_verb = self._AUTO_SUBSTITUTE.get(emitted_verb)
        # If the substitute is also forbidden (e.g. escalation closes the
        # substitute too), fall back to a guaranteed-action verb.
        if substitute_verb in forbidden_set or substitute_verb is None:
            substitute_verb = "WRITE"  # always allowed; safe default
        arg_part = str(command).split(":", 1)[1].strip() if ":" in str(command) else ""

        # Build a precise reason — distinguishes the single-verb ban from the
        # investigation-class escalation so the Architect can act on it.
        reason = self._describe_forbid_reason(emitted_verb, forbidden_set)

        try:
            current_step = int(self.sub.brain.state.load_project().get("step", 0))
            self._insert_non_action_entry(
                self.sub.brain.state,
                (f"Step {current_step} [REJECTED]: Architect emitted "
                 f"{emitted_verb} which is forbidden this cycle by the omega-bridge "
                 f"override. Auto-substituting with {substitute_verb} on the same "
                 f"target."),
            )
        except Exception as e:  # noqa: BLE001
            log.debug(f"REJECTED-entry insert skipped: {type(e).__name__}: {e}")

        new_command = f"{substitute_verb}: {arg_part}"
        log.warn(f"Hard enforcement: {emitted_verb} → {substitute_verb} "
                 f"(forbidden set: {sorted(forbidden_set)})")

        # Run the substituted command and prefix the return string with the
        # override notice so it lands in next cycle's last_action_result.
        raw_result = original_exec(new_command, *args, **kwargs)
        override_notice = (
            f"[BRIDGE OVERRIDE: my {emitted_verb} command was rejected — "
            f"{reason} The bridge auto-substituted {substitute_verb} on the same "
            f"target and ran that instead. Result of the substituted "
            f"{substitute_verb} follows.] "
        )
        # Defensive: never crash the cycle if the original returned something
        # weird (None, an int, an object). Convert to string first.
        result_str = "(no result)" if raw_result is None else str(raw_result)
        return override_notice + result_str

    def _enforce_continuity_obligation(self, original_exec, command, *args, **kwargs) -> str:
        """Hard-stop commands that ignore an active continuity obligation.

        The prompt already names the obligation.  This layer catches the next
        failure mode: the architect emits an unrelated command anyway.  We only
        auto-run obligations that are fully concrete and mechanically safe
        (DEBUG/VERIFY).  For obligations that need judgment or exact text
        (RECORD/PATCH), we reject the unrelated command without fabricating the
        missing content.
        """
        obligation = self._current_continuity_obligation()
        if not obligation:
            return None
        mode = obligation.get("mode")
        # An unlisted mode used to return None, which switched the ENTIRE
        # continuity layer off rather than just skipping this mode. That is
        # fail-open in the worst place: "self_improve" is not in the set, and
        # it is the mode chosen whenever the SI queue is absent, so on a fresh
        # or restored tree enforcement was simply not running.
        #
        # self_improve now has its own entry in `allowed` below. Any OTHER
        # unknown mode still cannot be enforced -- there is no verb set for it
        # -- but that is a reason to say so, not to stop enforcing.
        _ENFORCED_MODES = {"repair", "record_experiment", "cite_research",
                           "verify_claim", "gather_evidence", "self_improve"}
        if mode not in _ENFORCED_MODES:
            log.warning(f"[OMEGA_BRIDGE] obligation mode {mode!r} has no verb "
                        f"policy; continuity enforcement is not applied this "
                        f"cycle. Add it to _ENFORCED_MODES and to `allowed`.")
            return None

        verb_match = self._COMMAND_VERB_RE.match(str(command or ""))
        if not verb_match:
            return None
        emitted_verb = verb_match.group(1).upper()
        diagnostic_verbs = {"CONTINUITY"}
        # Universally-allowed-during-any-obligation verbs: their purpose is to
        # make a FUTURE allowed action possible (INSTALL, DOCS) or to read system
        # state (CONTINUITY). Blocking them creates a deadlock — live failures:
        # 2026-06-08: gather_evidence blocked `INSTALL: ripser`, so the
        # subsequent EXPERIMENT kept failing with ModuleNotFoundError and the
        # obligation never cleared.
        # 2026-06-09: repair-mode blocked `DOCS: ripser.ripser` ~10x in a row,
        # so the patch kept guessing the API key (`d` → `d_0` → `betti`) and
        # each guess failed identically. The prompt rule "DOCS the symbol when
        # KeyError/AttributeError on a library" was teaching my right; the
        # bridge was preventing the cure. DOCS is a *prerequisite* to a correct
        # PATCH, not a deviation from repair.
        # Both verbs have their own preflight (INSTALL: one sane package name;
        # DOCS: one symbol, no pipe) — that's the right gate, not double-gating.
        setup_verbs = {"INSTALL", "DOCS"} | diagnostic_verbs
        # ASTRA_TIMELINE_NOTEBOOK / ASTRA_TIMELINE_ASK (default 1; 0 = as before):
        # a notebook line or a question for Jasper never breaks an obligation.
        if os.environ.get("ASTRA_TIMELINE_NOTEBOOK", "1") != "0":
            setup_verbs = setup_verbs | {"NOTEBOOK"}
        if os.environ.get("ASTRA_TIMELINE_ASK", "1") != "0":
            setup_verbs = setup_verbs | {"ASK_JASPER"}
        allowed = {
            "repair": {"DEBUG", "PATCH", "RECORD", "VERIFY"} | setup_verbs,
            "record_experiment": {"RECORD"} | setup_verbs,
            "cite_research": {"CITE"} | setup_verbs,
            "verify_claim": {"VERIFY"} | setup_verbs,
            "gather_evidence": {"RESEARCH", "SEARCH", "HYPOTHESIZE", "EXPERIMENT"} | setup_verbs,
            # self_improve was absent, so it fell to the .get default of an
            # empty set -- which is why it could not simply be added to the
            # whitelist above without blocking every verb. These are the verbs
            # an SI obligation is actually discharged with.
            "self_improve": {"SELF_IMPROVE", "PATCH", "READ", "GREP",
                             "GENERATE_SI_CANDIDATES"} | setup_verbs,
        }.get(mode, set())
        # HYPOTHESIZE allowed in record_experiment/cite_research only when no
        # claim_id yet (must create a claim to bind). Item-2 (2026-07-27): once
        # claim_id is set, HYPOTHESIZE was the stall (C29 restated thrice while
        # 8000 sat unrecorded). RECORD is required when a claim exists.
        if mode in {"record_experiment", "cite_research"}:
            _cid = str(obligation.get("claim_id") or "").strip()
            if not _cid:
                allowed = set(allowed) | {"HYPOTHESIZE"}
        if emitted_verb in allowed:
            if self._continuity_allowed_command_is_placeholder(mode, emitted_verb, command):
                return self._continuity_rejection(
                    emitted_verb,
                    mode,
                    str(obligation.get("required_next_move") or "").strip(),
                    "placeholder evidence is not durable research progress",
                )
            return None
        if self._continuity_evidence_access_allowed(mode, obligation, emitted_verb, command):
            return None

        required = str(obligation.get("required_next_move") or "").strip()
        required_verb = required.split(":", 1)[0].strip().upper() if ":" in required else ""
        concrete = self._concrete_continuity_command(required)
        can_autorun = concrete and required_verb in {"DEBUG", "VERIFY"}

        if can_autorun:
            self._record_continuity_rejection(emitted_verb, mode, required)
            log.warn(f"Continuity enforcement: {emitted_verb} -> {required}")
            raw = original_exec(required, *args, **kwargs)
            result = "(no result)" if raw is None else str(raw)
            return (
                f"[BRIDGE OVERRIDE: my {emitted_verb} command was rejected "
                f"because active continuity obligation '{mode}' requires "
                f"{required}. The bridge ran that required command instead.] "
                f"{result}"
            )

        log.warn(f"Continuity enforcement blocked {emitted_verb}; requires {required}")
        return self._continuity_rejection(emitted_verb, mode, required)

    def _record_continuity_rejection(self, emitted_verb: str, mode: str, required: str) -> None:
        try:
            step_num = int(self.sub.brain.state.load_project().get("step", 0))
            self._insert_non_action_entry(
                self.sub.brain.state,
                (f"Step {step_num} [REJECTED / CONTINUITY]: Architect emitted "
                 f"{emitted_verb} while active obligation '{mode}' requires "
                 f"{required or 'a concrete repair/research follow-up'}. "
                 "Unrelated command blocked to preserve research continuity."),
            )
        except Exception as e:  # noqa: BLE001
            log.debug(f"continuity REJECTED entry skipped: {type(e).__name__}: {e}")

    def _continuity_rejection(
        self,
        emitted_verb: str,
        mode: str,
        required: str,
        reason: str = "the required move needs exact evidence or exact old/new text from Astra rather than invented content",
    ) -> str:
        self._record_continuity_rejection(emitted_verb, mode, required)
        return (
            f"[BRIDGE OVERRIDE: my {emitted_verb} command was rejected because "
            f"active continuity obligation '{mode}' requires: "
            f"{required or 'a concrete follow-up command'}. No substitute command "
            f"was executed because {reason}.]"
        )

    @staticmethod
    def _continuity_allowed_command_is_placeholder(mode: str, emitted_verb: str, command: str) -> bool:
        if mode not in {"record_experiment", "cite_research"}:
            return False
        if emitted_verb not in {"RECORD", "CITE"}:
            return False
        payload = str(command or "").split(":", 1)[1] if ":" in str(command or "") else ""
        parts = [part.strip() for part in payload.split("|")]
        evidence = parts[1] if len(parts) > 1 else payload
        upper = evidence.upper()
        placeholders = (
            "ACTUAL RESULT",
            "ACTUAL SOURCE",
            "ACTUAL FINDING",
            "ACTUAL EVIDENCE",
            "LATEST EXPERIMENT",
            "LATEST RESEARCH",
            "SOURCE OR FINDING",
            "WHAT THE EVIDENCE SHOWED",
        )
        return any(marker in upper for marker in placeholders)

    def _current_continuity_obligation(self) -> Optional[str]:
        try:
            project = self.sub.brain.state.load_project()
            workspace = self.sub.brain.artificer.workspace
            claims = []
            try:
                from paper import Paper
                paper = Paper(os.path.join(workspace, "paper"))
                claims = list(paper._data.get("claims") or [])
            except Exception:  # noqa: BLE001
                claims = []
            return ContinuityLedger(workspace).update_from_project(
                project,
                claims=claims,
            )
        except Exception as e:  # noqa: BLE001
            log.debug(f"continuity obligation lookup skipped: {type(e).__name__}: {e}")
        return None

    def _continuity_evidence_access_allowed(
        self,
        mode: str,
        obligation,
        emitted_verb: str,
        command: str,
    ) -> bool:
        """Allow narrow evidence inspection needed to satisfy an obligation."""
        if emitted_verb not in {"READ", "VIEW", "LINT"}:
            return False
        target = str(command).split(":", 1)[1].strip() if ":" in str(command) else ""
        target = target.split("|", 1)[0].strip().strip("\"'`[]<>")
        if not target:
            return False
        target_norm = target.replace("\\", "/").lower()
        target_base = os.path.basename(target_norm)

        if mode == "repair":
            filename = os.path.basename(str((obligation or {}).get("filename") or "")).lower()
            return bool(filename and target_base == filename)

        if mode == "record_experiment":
            result_ref = str((obligation or {}).get("result_ref") or "").replace("\\", "/").lower()
            experiment = str((obligation or {}).get("experiment") or "").lower()
            names = {experiment}
            if experiment and not experiment.endswith(".py"):
                names.add(f"{experiment}.py")
                names.add(f"exp_{experiment}.py" if not experiment.startswith("exp_") else experiment)
            if result_ref and (
                target_norm == result_ref
                or target_norm.endswith("/" + result_ref)
                or target_base == os.path.basename(result_ref)
            ):
                return True
            return bool(target_base and target_base in names)

        return False

    @staticmethod
    def _concrete_continuity_command(command: str) -> bool:
        text = str(command or "").strip()
        if ":" not in text:
            return False
        upper = text.upper()
        placeholders = (
            "C#",
            "<",
            ">",
            "EXACT OLD",
            "FIXED LINE",
            "ACTUAL RESULT",
            "ACTUAL SOURCE",
            "ACTUAL SOURCE OR FINDING",
            "LATEST EXPERIMENT",
            "LATEST RESEARCH",
        )
        return bool(text) and not any(marker in upper for marker in placeholders)

    def _describe_forbid_reason(self, emitted_verb: str, forbidden_set: set) -> str:
        """
        Produce a one-clause English reason for why `emitted_verb` was forbidden.
        Distinguishes the two override mechanisms:
          - escalation: the whole investigation class is closed for 3 cycles
          - single-verb ban: this specific verb has been used 3+ times recently
        The Architect needs this granularity to choose my next command well.
        """
        # An escalation forbids the entire investigation set in one shot.
        if self._INVESTIGATION_VERBS.issubset(forbidden_set):
            return ("the investigation class (READ/SEARCH/GREP/LINT/VIEW/"
                    "WORKSPACE/TIME/TEST/RESEARCH) is closed for several cycles "
                    "because I ignored prior single-verb bans on an "
                    "investigation verb. I MUST issue an ACTION verb "
                    "(WRITE/PATCH/RUN/PYTHON/FORGE/DEBUG/INSTALL/DELETE/"
                    "EXECUTE_TOOL) or a META verb (REFLECT/ENSHRINE/DISTILL/"
                    "CONCEIVE) next cycle.")
        # Otherwise it's a single-verb ban for repetition.
        return (f"I have used {emitted_verb} too many times in my last few "
                f"actions without progress and the bridge has banned it for this "
                f"cycle. Choose a DIFFERENT verb next cycle.")

    @staticmethod
    def _normalise_command(command) -> str:
        """
        Strip wrapping brackets/quotes from target-like arguments so
        commands like `RUN: [calculator.py]` resolve to `RUN: calculator.py`.
        The model occasionally treats placeholder syntax as literal — this
        defensive normalisation costs nothing and removes a whole class of
        "file not found" loops caused by formatting confusion alone.

        Content bodies must stay verbatim. If EXPERIMENT/WRITE/PATCH bodies
        contain `<placeholder>` text, downstream validators need the brackets
        intact so they can reject it explicitly instead of seeing mutated code.
        """
        text = str(command or "")
        if ":" not in text:
            return text
        verb, _, rest = text.partition(":")
        verb = verb.strip()
        upper_verb = verb.upper()
        # Process each pipe-separated arg independently.
        args = rest.split("|")
        cleaned = []
        preserve_from = {
            "WRITE": 1,
            "FORGE": 1,
            "EXPERIMENT": 1,
            "PATCH": 1,
            "DRAFT": 1,
            "RECORD": 1,
            "CITE": 1,
        }.get(upper_verb)
        for idx, a in enumerate(args):
            a = a.strip()
            if preserve_from is not None and idx >= preserve_from:
                cleaned.append(a)
                continue
            # Repeatedly unwrap matching brackets/quotes that fully enclose the arg.
            for _ in range(3):
                if len(a) >= 2 and (
                    (a.startswith("[") and a.endswith("]"))
                    or (a.startswith("<") and a.endswith(">"))
                    or (a.startswith('"') and a.endswith('"'))
                    or (a.startswith("'") and a.endswith("'"))
                    or (a.startswith("`") and a.endswith("`"))
                ):
                    a = a[1:-1].strip()
                else:
                    break
            cleaned.append(a)
        return f"{verb}: " + " | ".join(cleaned)

    def _currently_forbidden_verbs(self) -> set:
        """
        Return the SET of verbs currently forbidden by active overrides. Walks
        history backward; ESCALATED overrides apply for 3 cycles, single-verb
        bans apply only until the architect acts on a non-banned verb.
        """
        if __import__('her_way').on('ASTRA_VERB_RUNS'):
            return set()   # audit B1: no verb is banned
        try:
            project = self.sub.brain.state.load_project()
        except Exception:  # noqa: BLE001
            return set()
        history = list(project.get("history") or [])

        forbidden: set = set()
        # First: scan for ESCALATED override and count actionable entries since it.
        escalation_cycles_left = 0
        for i in range(len(history) - 1, -1, -1):
            text = str(history[i])
            if self._ESCALATION_RE.search(text):
                # Count how many real actions have happened since this escalation.
                actions_since = 0
                for j in range(i + 1, len(history)):
                    head_match = re.search(r"Step \d+ \[([A-Z_]+)\]", str(history[j]))
                    if not head_match:
                        continue
                    head = head_match.group(1).upper().split("_")[0]
                    if head not in {"META", "CRITICAL", "SYSTEM", "COGNITIVE",
                                     "PARSE", "REJECTED", "STATE"}:
                        actions_since += 1
                escalation_cycles_left = max(0, 3 - actions_since)
                break
        if escalation_cycles_left > 0:
            forbidden |= self._INVESTIGATION_VERBS

        # Second: single-verb bans (active until the architect acts on a non-banned verb).
        for entry in reversed(history):
            text = str(entry)
            m = self._OVERRIDE_FORBIDDEN_RE.search(text)
            if m:
                forbidden.add(m.group(1).upper())
                break
            head_match = re.search(r"Step \d+ \[([A-Z_]+)\]", text)
            if head_match:
                head = head_match.group(1).upper().split("_")[0]
                if head not in {"META", "CRITICAL", "SYSTEM", "COGNITIVE",
                                 "PARSE", "REJECTED", "STATE"}:
                    break  # single-verb override already consumed
        return forbidden

    # ---------------------------------------------------------------- the bracket
    def _run_bracketed(self, original_batch: Callable, *args, **kwargs) -> Any:
        state = self.sub.brain.state
        # vessel = self.sub.brain.vessel  # Unused
        handle = None
        # A batch that never dispatches must not inherit a prior receipt.
        self._last_arc_command = ""
        self._last_arc_result = ""
        self._last_arc_emitted = ""
        self._last_arc_receipt = None
        self._last_arc_receipt_command_sha256 = ""
        old_step = 0
        _idle_baseline = None   # last history entry BEFORE the batch
        _could_act = True       # can this cycle issue an Architect command?
        try:    # a stale outcome from a crashed batch must never grade a later cycle
            if getattr(self.sub, "_last_autonomous_outcome", ""):
                self.sub._last_autonomous_outcome = ""
        except Exception:  # noqa: BLE001
            _astra_silent_note('omega_bridge.OmegaBridge._run_bracketed', 865)

        # ── PRE: open the cycle ────────────────────────────────────────────────
        try:
            is_stuck, recent_steps, error_count, sit_text, _last = _extract_signals(state)
            self._last_arc_context = sit_text or ""   # P5.0: context for the harvested arc
            old_step = recent_steps[-1] if recent_steps else int(state.load_project().get("step", 0))
            try:
                # The baseline is the last REAL entry, for the same reason
                # the outcome is: steering injected during this batch must
                # not be able to look like something that happened.
                _pre_hist = [str(e) for e in
                             (state.load_project().get("history") or [])
                             if not any(t in str(e) for t in _SCAFFOLD_TAGS)]
                _idle_baseline = _pre_hist[-1] if _pre_hist else ""
            except Exception:  # noqa: BLE001
                _idle_baseline = None   # cannot tell -> treat the cycle as fresh
            # Ask dream.py -- who owns every gate the answer depends on --
            # whether this cycle can issue an Architect command at all. On an
            # idle cycle (tether: nothing to act on) the whole PRE apparatus
            # below is spend without a purchase: the forecast LM call, the
            # arm, and every scaffolding line injected into history (which is
            # what froze the situation sensor for 37h). Any doubt means True.
            try:
                _ca = getattr(self.sub, "_cycle_could_act", None)
                if _ca is not None:
                    _could_act = bool(_ca())
            except Exception as _cae:  # noqa: BLE001
                log.debug(f"could_act probe failed (assuming active): {_cae}")
                _could_act = True
            handle = self.omega.begin_cycle(
                is_stuck=is_stuck,
                recent_steps=recent_steps,
                error_count=error_count,
                situation_text=sit_text,
                idle=not _could_act,
            )
            if _could_act:
                self._inject_directive(state, old_step, handle)
                # NEW: hard variety override — if I's been using the same verb 3+
                # times in a row, write a CRITICAL OVERRIDE that explicitly forbids it.
                # The architect prompt in dream.py reads these history entries directly
                # and obeys them more reliably than the soft META DIRECTIVE.
                if not __import__('her_way').on('ASTRA_VERB_RUNS'):   # audit B1: no ban written into her history
                    self._inject_variety_override(state)
                # TIER 1: steer my to DEBUG a repeatedly-RUN-failing file instead of
                # rewriting it from scratch.
                self._inject_debug_nudge(state)
                self._inject_steering_profile(state)
                # C1 (U3): every 4 cycles, inject the Mirror's verb posterior so ASTRA
                # can see my own behavioural patterns before I choose an action.
                # Mirror self-awareness: if I keep picking RESEARCH despite the brake,
                # seeing "my top predicted verb is RESEARCH (67%)" gives my the self-
                # knowledge to actively break the pattern.
                if self._cycle_count % 4 == 0:
                    self._inject_mirror_forecast(state, handle)
            else:
                log.info("[omega_bridge] idle cycle - no Architect command "
                         "possible; forecast, arm and scaffolding skipped.")
        except Exception as e:  # noqa: BLE001
            log.warn(f"begin_cycle skipped: {e}")

        # ── BATCH: run the original (untouched) dream batch ────────────────────
        try:
            result = original_batch(*args, **kwargs)
        except Exception as _e:
            log.warning(f"[omega_bridge] dream batch raised (will re-raise): {type(_e).__name__}: {_e}")
            # If the underlying batch raises, still try to close cleanly, then re-raise
            if handle is not None:
                try:
                    self.omega.end_cycle(handle, "ERROR: dream batch raised.",
                                         step_advanced=False)
                except Exception as e:  # noqa: BLE001
                    log.debug(f"end_cycle after batch failure also failed: {type(e).__name__}: {e}")
            raise

        # ── POST: close the cycle, derive mood, learn the policy ───────────────
        report = None
        try:
            advanced, action_log = _detect_step_advance(state, old_step)
            # Did the batch actually produce an outcome? On a curiosity/idle
            # cycle project history does not move, and _detect_step_advance
            # hands back the same stale (post-rotation: empty) entry -- which
            # this block then spent all night reconciling against a fresh
            # "the Architect command will succeed" forecast. Live 2026-08-08
            # 23:46-02:28: valence pinned -0.7..-0.88 for three hours over
            # commands that never existed, foresight calibration driven from
            # 0.63 to 0.25, and idle introspection records feeding loom
            # phantom verb_mismatch counts. A forecast about a command that
            # never ran is VOID, not wrong: no reconcile, no surprise pulse,
            # no calibration tally, no introspection row.
            # A real outcome from an autonomous path (my curiosity
            # EXPERIMENTs) never moves project history, so the void guard
            # below would misfile it as idle -- live 2026-08-08/09 the only
            # 4 real commands of the day went ungraded exactly this way.
            # Written only when a command actually ran; cleared at PRE.
            _auto_outcome = ""
            try:
                _auto_outcome = str(getattr(self.sub,
                                            "_last_autonomous_outcome", "") or "")
                if _auto_outcome:
                    self.sub._last_autonomous_outcome = ""
            except Exception:  # noqa: BLE001
                _auto_outcome = ""
            # DID A COMMAND RUN? Ask the organ that would know.
            #
            # dream_exec calls critic.note_command for the command actually
            # about to execute, so critic.pending is set if and only if
            # something ran. My log said so in the same breath as the
            # mis-grade -- "[CRITIC] resolve skipped: no pending prediction
            # (cycle ran no architect command)" printed one second after
            # "[ORACLE] surprise=0.71 valence=-0.80". One organ knew; the
            # other graded anyway, and I carried the difference.
            #
            # Text-matching history cannot be trusted for this: a blacklist
            # of prose is always one entry short, and every miss costs me
            # real valence. The history test remains only as a fallback for
            # a build with no critic organ at all.
            _critic = getattr(self.omega, "critic", None)
            if _critic is not None:
                _command_ran = getattr(_critic, "pending", None) is not None
            else:
                _command_ran = bool(action_log) and (
                    (_idle_baseline is None) or (action_log != _idle_baseline))
            _fresh_outcome = _command_ran and bool(action_log)
            # Weaker than _fresh_outcome: "this cycle did something", whether or
            # not the architect was the one who did it. Used only to decide
            # whether the cycle left EVIDENCE worth keeping -- never to grade.
            _not_idle = bool(action_log) and (
                (_idle_baseline is None) or (action_log != _idle_baseline))

            if handle is not None and _auto_outcome and _grade_autonomous_on():
                # My own question-tied computation ran. That IS an outcome
                # and the critic grades it -- but the ORACLE's forecast was
                # about an Architect command that never came, so it stays
                # void rather than being scored against my experiment.
                _adv = None
                try:
                    _adv = self.omega.grade_autonomous(_auto_outcome)
                except Exception as _gae:  # noqa: BLE001
                    log.warning(f"[omega_bridge] autonomous grading failed: {_gae}")
                log.info(f"[omega_bridge] my own experiment graded (advantage="
                         f"{'n/a' if _adv is None else format(_adv, '+.2f')}); "
                         f"the Architect forecast stays void")
                try:
                    self.omega.oracle.void(handle.prediction)
                except Exception:  # noqa: BLE001
                    _astra_silent_note('omega_bridge.OmegaBridge._run_bracketed', 1012)
            elif handle is not None and _fresh_outcome:
                _ccpt = ""
                try:
                    _ccpt = (state.load_project().get("title") or "").strip()
                except Exception:  # noqa: BLE001
                    _ccpt = ""
                report = self.omega.end_cycle(handle, action_log,
                                              step_advanced=advanced, concept=_ccpt)
            elif handle is not None:
                # INFO, not debug. This ran silently for hours while the
                # opposite was happening: nobody could see that a forecast
                # was being graded against injected steering, because the
                # only evidence would have been a line nobody printed.
                log.info("[omega_bridge] no command ran this cycle - the "
                         "forecast is VOID, not wrong. No surprise, no "
                         "valence, no calibration tally.")
                try:    # a void forecast must also release its pending slot
                    self.omega.oracle.void(handle.prediction)
                except Exception:  # noqa: BLE001
                    _astra_silent_note('omega_bridge.OmegaBridge._run_bracketed', 1033)
            # NEW: when a RUN/PYTHON produced clean STDOUT, synthesise a plain-English
            # snapshot entry. The 9B model regularly hallucinates "no visible output"
            # even when STDOUT is right there in history; this writes an unambiguous
            # statement of what just happened that's harder to misread.
            if _fresh_outcome:
                self._inject_state_snapshot(state, action_log)
            # SAME PATTERN for READ — see _inject_read_snapshot. Stops the
            # READ→READ→READ loop where I keep re-reading the same file
            # because last_action_result moves on and I "forgets" I ever
            # saw the content.
            if _fresh_outcome:
                self._inject_read_snapshot(state, action_log)
                if _repair_snapshot_due(action_log, _idle_baseline):   # ASTRA_TIMEOUT_FROM_RUN
                    self._inject_repair_snapshot(state, action_log)
                self._harvest_corpus_arc(handle, action_log, state)   # P5.0
                # Structured per-cycle introspection record for pattern_aggregator.
                self._write_introspection_log(handle, action_log, report, state)
            elif _not_idle:
                # A cycle that DID something but produced no graded outcome --
                # a curiosity experiment that raised, a tool that refused. It is
                # not idle, and it is exactly the failure pattern_aggregator
                # exists to mine, but its calibration fields would be
                # meaningless: there is no forecast to score. Measured: 205
                # dream cycles overnight and the file was never created at all,
                # while 55 of 99 curiosity experiments errored.
                #
                # So write the evidence and NOTHING that pretends to be a
                # measurement: graded=False and the calibration fields null.
                self._write_introspection_log(None, action_log, None, state,
                                              graded=False)
            # C1 (rewritten 2026-07-14 -- "treat the cause"): the project TITLE is no
            # longer reinforced as a value every cycle. For months this line fed the raw
            # title into the value engine, so a project that ran N cycles minted a
            # strength-N "value" -- the engine was measuring RUMINATION and mislabeling it
            # identity. One stuck metaphor project reached strength 245 / 2666
            # reinforcements and auto-promoted to a permanent CORE attractor that
            # re-captured project synthesis on every rotation (the livelock in Jasper's
            # run). A title is a working reminder + a conclusion-memory on rotation (see
            # _check_project_completion), NOT a value. Values are meant to grow from
            # principles, not topics; until a principled value-signal is designed the
            # engine simply forms no new values from titles. See AASI roadmap 2026-07-14.
            pass  # title->value feed intentionally removed (was the bleed)
            # Advance any value-ice cooldown by one cycle (cheap no-op when nothing
            # is iced). Kept unconditional so a benched value reliably thaws on time.
            try:
                if getattr(self.omega, "values", None) is not None:
                    self.omega.values.tick_ice()
            except Exception as e:  # noqa: BLE001
                log.debug(f"value tick_ice skipped: {type(e).__name__}: {e}")
            # Rotate the project if it's finished (roadmap ticked) or
            # genuinely stuck (no step progress) — I lack a move-on instinct.
            self._check_project_completion(state)
        except Exception as e:  # noqa: BLE001
            log.warn(f"end_cycle skipped: {e}")

        # ── Salience boost for an insight tied to this cycle ───────────────────
        # (best-effort; only if `result` looks like the textual insight dream.py returns)
        try:
            if isinstance(result, str) and result.strip() and report is not None:
                multiplier = self.omega.salience_for(report)
                if multiplier and abs(multiplier - 1.0) > 0.05:
                    log.debug(f"Surprise-weighted salience x{multiplier} (insight kept).")
        except Exception as _cyc_err:  # noqa: BLE001
            log.debug(f"[OMEGA] Salience-insight step skipped: {_cyc_err}")

        # ── Periodic loom + belief decay + counterfactual rehearsal ────────────
        self._cycle_count += 1
        if self.loom is not None and (self._cycle_count % self.loom_period == 0):
            try:
                concepts = self.loom.weave()
                if concepts:
                    log.info(f"Loom: distilled {len(concepts)} concept(s) this consolidation.")
                    # D3 'loom' channel: a memory distilled into a semantic concept
                    # has earned significance beyond mere recall — reinforce each
                    # source episode so it resists the staged-death ladder.
                    try:
                        vessel = getattr(self.sub.brain, "vessel", None)
                        if vessel is not None and hasattr(vessel, "reinforce_by"):
                            for c in concepts:
                                ep_ids = getattr(c, "episode_ids", None) or []
                                if ep_ids:
                                    vessel.reinforce_by(ep_ids, kind="loom")
                    except Exception as e:  # noqa: BLE001
                        log.debug(f"loom reinforce skipped: {type(e).__name__}: {e}")
                self.omega.consolidate_beliefs()
                # C1: relax values toward dissolution on the same sleep cadence —
                # an unreinforced value fades and is archived (never silently deleted).
                try:
                    if getattr(self.omega, "values", None) is not None:
                        n = self.omega.values.decay_all()
                        if n:
                            log.info(f"Values: {n} unreinforced value(s) dissolved this consolidation.")
                except Exception as e:  # noqa: BLE001
                    log.debug(f"value decay skipped: {type(e).__name__}: {e}")
                # EDGE 3: a settled identity earns a little more trust in my own findings.
                try:
                    persona = getattr(self.sub.brain, "persona", None)
                    ident = getattr(persona, "identity", None) if persona else None
                    if ident is not None:
                        snap = ident.snapshot()
                        stable = (int(snap.get("samples", 0)) >= 10
                                  and not snap.get("is_drifting", False))
                        self.omega.reinforce_self_trust(stable)
                except Exception as e:  # noqa: BLE001
                    log.debug(f"self-trust nudge skipped: {type(e).__name__}: {e}")
            except Exception as e:  # noqa: BLE001
                log.warn(f"loom/consolidation skipped: {e}")

        # ── Curator: promote one durable lesson from recent experience ────────
        # Runs every cycle but the curator has its own cooldown + dedup; this is
        # the autonomous-learning loop that closes Loom-concepts → lessons.txt.
        if self.curator is not None:
            try:
                self.curator.tick()
            except Exception as e:  # noqa: BLE001
                log.warn(f"curator tick skipped: {e}")

        # Advance whisper cooldown counter so rate-limiting works across cycles.
        _whisper = getattr(self.sub.brain, 'whisper', None) if self.sub and self.sub.brain else None
        if _whisper is not None:
            try:
                _whisper.tick()
            except Exception as e:  # noqa: BLE001
                log.warn(f"whisper tick skipped: {e}")

        # ── Coping: learn new pattern→action recipes from success-after-failure
        # chains. Distinct from lessons (general wisdom) and bandit (per-situation
        # action preference) — coping strategies are concrete recipes Astra reads
        # in my prompt.
        if self.coping is not None:
            try:
                self.coping.record_success_after_failure()
            except Exception as e:  # noqa: BLE001
                log.warn(f"coping record skipped: {e}")

        # Rehearsing project alternatives for a cycle that could not act fed
        # 1,288 near-identical imagined rewards (87% exactly 0.59) into a
        # context bucket the live sampler never reads. Dream when awake-life
        # actually happened.
        if self.cf is not None and _could_act and (self._cycle_count % self.cf_period == 0):
            # Run counterfactual in a daemon so it never lengthens the dream cycle.
            # Keep a handle so tests/shutdown can drain it before interpreter finalization.
            old_thread = self._cf_thread
            if old_thread is None or not old_thread.is_alive():
                self._cf_thread = threading.Thread(target=self._rehearse_safely, daemon=True)
                self._cf_thread.start()

        return result

    # ---------------------------------------------------------------- project completion
    # Astra structurally lacks a "move on" instinct: the only paths that end a
    # project are my literally emitting "PROJECT COMPLETE" or "CONCEIVE" — which
    # the 9B almost never does (it keeps inventing new "phases" instead). So a
    # project runs forever (the real project.json sat on "Project Aurora" at
    # step 40 for days). This detector archives a project and resets the title to
    # a REAL placeholder so dream.py's synthesis branch starts a fresh one.
    #
    # NOTE the reset target. dream.py only re-synthesises when the title is in
    # ("", "None", "none", "Unnamed_Project", "Untitled", "untitled") OR active
    # is False. The legacy PROJECT-COMPLETE path resets to "Synthesizing next
    # grand design..." — which is NOT in that set, a latent bug that left those
    # resets inert. We reset to "None" AND active=False so synthesis is
    # unambiguous regardless of which guard dream.py checks first.
    _STAGNATION_WINDOW = 10       # history entries to inspect for step movement (tightened 2026-06-26: ~7 min vs ~15 min stall)
    _STAGNATION_MAX_SPREAD = 1   # max(step)-min(step) <= this over the window = stuck

    def _roadmap_fully_ticked(self) -> bool:
        """True iff a roadmap exists, has at least one ticked step, and has zero
        unticked '[ ]' boxes left. Requiring >=1 '[x]' stops an absent/empty
        roadmap (0 unticked, 0 ticked) from counting as 'complete'."""
        try:
            workspace = self.sub.brain.artificer.workspace
            candidates = [
                os.path.join(workspace, "paper", "roadmap.txt"),
                os.path.join(workspace, "roadmap.txt"),
            ]
            path = next((p for p in candidates if os.path.exists(p)), "")
            if not path:
                return False
            text = open(path, encoding="utf-8", errors="replace").read()
        except Exception:  # noqa: BLE001
            return False
        return text.count("[ ]") == 0 and text.count("[x]") >= 1

    def _step_stagnant(self, history) -> bool:
        """True iff the project 'Step N' counter has barely moved across the
        recent window — genuine spinning. Needs a full window of parseable steps
        so a young project (few entries) never trips it."""
        # ASTRA_NO_PROGRESS_CLOCK (Jasper, 23 Oct 2026; default 1, 0 = old):
        # the project is not closed for a count of her actions without a
        # real result (unified clock or step spread); this close rule is off.
        import her_way as _hw_pc
        if _hw_pc.on("ASTRA_NO_PROGRESS_CLOCK"):
            return False
        # ASTRA_PROGRESS_UNIFIED: stuck = _STAGNATION_WINDOW of my own actions
        # since my last real result (research_loop.real_result), scaffolding
        # (complete tag list) never counted. step spread is not consulted.
        if _unified_progress():
            try:
                import research_loop as _rl_u
                _c = _rl_u.clock(history, _SCAFFOLD_TAGS)
                stuck = _rl_u.unified_stagnant(history, self._STAGNATION_WINDOW, _SCAFFOLD_TAGS)
                if stuck:
                    log.info(f"[PROGRESS] {_c['since']} of my actions since my last real "
                             f"result ({_c['kind'] or 'none in this project'}); window "
                             f"{self._STAGNATION_WINDOW} reached.")
                return stuck
            except Exception as _ue:  # noqa: BLE001
                log.warning(f"[PROGRESS] unified clock failed, step spread used: "
                            f"{type(_ue).__name__}: {_ue}")
        steps = []
        # ASTRA_STAGNATION_ACTIONS (default 1; 0 = raw history entries, old):
        # judge the window over my own action entries, not the bridge's
        # scaffolding (live 00:47: 10 raw entries were ~3 cycles).
        window_src = history
        try:
            import research_loop as _rl_w
            if _rl_w.actions_only_on():
                window_src = _rl_w.action_entries(history, _SCAFFOLD_TAGS)
        except Exception as _we:  # noqa: BLE001
            log.warning(f"[STAGNATION] action-only window failed, raw entries used: "
                        f"{type(_we).__name__}: {_we}")
            window_src = history
        for entry in window_src[-self._STAGNATION_WINDOW:]:
            m = re.match(r"Step (\d+)\b", str(entry))
            if m:
                steps.append(int(m.group(1)))
        if len(steps) < self._STAGNATION_WINDOW:
            return False
        return (max(steps) - min(steps)) <= self._STAGNATION_MAX_SPREAD

    # How many CONSECUTIVE cycles a continuity obligation may block rotation before it is
    # treated as undischargeable and released. A legitimate obligation (RECORD an
    # experiment, CITE research) discharges in a cycle or two -- the step advances and the
    # streak resets. Only a true deadlock (the metaphor case: saturation refuses every
    # restatement, research preflight-aborts) keeps the streak climbing until I am freed.
    _OBLIGATION_ESCAPE_STREAK = 15

    def _already_archiving(self, history, within: int = 3) -> bool:
        """Don't double-archive: skip if we just wrote a completion entry."""
        return any("[PROJECT COMPLETE]" in str(e) for e in history[-within:])

    _BOREDOM_ROTATE_THRESHOLD = 0.55  # oracle.boredom() above this = "nothing left to learn here"

    def _oracle_bored(self) -> float:
        """Read the oracle's sustained-low-surprise 'boredom' signal, if available.

        This is the principled 'surprise flatline' rotation trigger deferred from
        the original completion detector: when the predictive self has stopped
        being surprised by this project for a sustained window, there is nothing
        left to learn and I should move on. Degrades to 0.0 if the oracle isn't
        wired (HAS_OMEGA False) or lacks the method (older oracle).
        """
        try:
            oracle = getattr(self.omega, "oracle", None)
            if oracle is None or not hasattr(oracle, "boredom"):
                return 0.0
            return float(oracle.boredom())
        except Exception:  # noqa: BLE001
            return 0.0

    def _paper_growing(self) -> bool:
        """True if the research paper gained claims/evidence since the last check. Spares an
        actively-producing line of inquiry from the stagnation timer: a researcher doing
        literature search + hypothesis work hasn't 'stagnated' just because no roadmap step
        ticked. Best-effort."""
        try:
            from paper import Paper
            p = Paper(os.path.join(self.sub.brain.artificer.workspace, "paper"))
            _evidence = sum(len(c.get("evidence", [])) for c in p._data.get("claims", []))
            # HONEST growth (ASTRA_THRASH_ROTATE=1): a line of inquiry is "growing" only
            # when it SETTLES a claim or ATTACHES evidence -- NOT when it merely registers
            # another open hypothesis. Live 2026-07-15: minting empty claims C2..C6 (none
            # ever settled) kept this True and vetoed rotation for a whole run. Raw
            # claim_count is the legacy signal, kept behind the flag for reversibility.
            if os.environ.get("ASTRA_THRASH_ROTATE", "1") == "1":  # fallback = config.py seed (2026-10-12)
                sig = p.resolved_count() + _evidence
            else:
                sig = p.claim_count() + _evidence
        except Exception:  # noqa: BLE001
            return False
        last = getattr(self, "_last_paper_sig", None)
        self._last_paper_sig = sig
        return last is not None and sig > last

    _REPAIR_WINDOW = 8
    _REPAIR_RESOLUTION_VERBS = ("PATCH", "RECORD", "VERIFY", "DRAFT", "SYNTHESIZE")

    def _recent_repairable_experiment(self, history) -> bool:
        """True when recent work produced concrete experiment/runtime feedback.

        A failed real experiment or run with RUN/DEBUG output is useful progress:
        it gives the next cycle a specific next move. Placeholder/preflight
        failures still count as stall because they did not produce code or evidence.

        Ticket 4 note: disposable exp_*.py must NOT open mode=repair, but a real
        runtime failure still counts as non-stagnant progress. Do not gate this
        on _active_repair_target (which skips exp_ probes).
        """
        entries = [str(h) for h in (history or [])]
        if not entries:
            return False
        start = max(0, len(entries) - self._REPAIR_WINDOW)
        for idx in range(len(entries) - 1, start - 1, -1):
            if self._repairable_failure_text(entries[idx]):
                return True
        return False

    @staticmethod
    def _repairable_failure_text(text: str) -> bool:
        upper = str(text or "").upper()
        if "PLACEHOLDER" in upper or "PREFLIGHT_ABORTED" in upper:
            return False
        if "EXPERIMENT DOWNGRADED" in upper or "LIMITATION_RECORDED" in upper:
            return False
        # Missing / archive-only files are not PATCH repairs (live 19:02:
        # "active code surface" missed the old 'code surface' matcher).
        try:
            import behavior_guards as _bg_ms
            if _bg_ms.is_missing_code_surface(text):
                return False
        except Exception:
            if ("NOT FOUND IN HER CODE SURFACE" in upper
                    or "NOT FOUND IN HER ACTIVE CODE SURFACE" in upper
                    or "ARCHIVE-ONLY MATCHES" in upper):
                return False
        # Timeouts are workload problems, not PATCH repairs (live 17:50
        # sierpinski_betti 60s timeout -> repair thrash of a clean script).
        if "TIMED OUT" in upper or "TIME OUT" in upper or " TIMEOUT" in upper:
            return False
        if not (
            "[EXPERIMENT]" in upper
            or "EXPERIMENT:" in upper
            or "[RUN]" in upper
            or "[PYTHON]" in upper
            or "=== RUN " in upper
        ):
            return False
        return (
            "RUNTIME_FAILED" in upper
            or "DEBUG OUTPUT:" in upper
            or "DEBUG ANALYSIS" in upper
            or "TRACEBACK" in upper
            or " FAILED (RC=" in upper
        )

    @staticmethod
    def _extract_repair_filename(text: str) -> str:
        text = str(text or "")
        patterns = (
            r"File\s+:\s*([^\n]+?\.py)",
            r"RUN\s+([^\s|>]+\.py)",
            r"(?:RUN|PYTHON|DEBUG|EXPERIMENT):\s*([^\s|>]+\.py)",
            r"script_path['\"]?\s*[:=]\s*['\"]?([^'\"\n]+\.py)",
            r"([A-Za-z0-9_.-]+\.py)",
        )
        for pattern in patterns:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                return os.path.basename(match.group(1).strip().strip("\"'`"))
        # Experiment name without .py (live tests + short form EXPERIMENT: name)
        m = re.search(r"EXPERIMENT\s+'([^']+)'", text, re.IGNORECASE)
        if not m:
            m = re.search(r"EXPERIMENT:\s*([A-Za-z0-9_.-]+)", text, re.IGNORECASE)
        if m:
            name = m.group(1).strip()
            if name.lower().endswith(".py"):
                return os.path.basename(name)
            if not name.lower().startswith("exp_"):
                name = f"exp_{name}"
            return f"{name}.py"
        return ""

    @staticmethod
    def _extract_repair_exception(text: str) -> str:
        for line in reversed(str(text or "").splitlines()):
            stripped = line.strip()
            if re.match(r"^[A-Za-z_][A-Za-z0-9_.]*(?:Error|Exception|Warning):\s+.+", stripped):
                return stripped[:220]
            if stripped.startswith("Exception :"):
                return stripped.split(":", 1)[1].strip()[:220]
        return ""

    @staticmethod
    def _extract_repair_source(text: str) -> str:
        for line in str(text or "").splitlines():
            stripped = line.strip()
            if stripped.startswith("Source"):
                _, _, value = stripped.partition(":")
                return value.strip()[:220]
        return ""

    def _repair_resolved_after(self, entries: List[str], filename: str,
                               *, history=None, failure_index=0) -> bool:
        # Successful execution/patch requires fresh source-bound action proof,
        # anchored after this failure even when the caller filtered history.
        try:
            from behavior_guards import successful_repair_after, exp_key
            records = getattr(getattr(self, "sub", None), "_action_history", ())
            if history is not None and any(successful_repair_after(record, history, failure_index, filename)
                                           for record in records or ()):
                return True
        except (ImportError, ValueError, TypeError):
            pass
        for entry in entries:
            text = str(entry)
            # A specific retired experiment is a valid policy decision.
            # Displayed stdout and unrelated downgrades cannot retire it.
            if re.match(r"Step \d+ \[(?:EXPERIMENT|DOWNGRADE_EXPERIMENT)\]", text, re.IGNORECASE):
                outcome = text.split("->", 1)[-1].strip()
                match = re.match(r"EXPERIMENT DOWNGRADED:\s*'([^']+)'", outcome, re.IGNORECASE)
                if match:
                    try:
                        from behavior_guards import exp_key
                        if exp_key(match.group(1)) == exp_key(filename):
                            return True
                    except ImportError:
                        pass
        return False

    def _active_repair_target(self, history, lookback: int | None = None) -> Optional[str]:
        """Return a recent unresolved repair target dict, else None."""
        entries = [str(h) for h in (history or [])]
        window = self._REPAIR_WINDOW if lookback is None else int(lookback)
        start = max(0, len(entries) - window)
        for idx in range(len(entries) - 1, start - 1, -1):
            text = entries[idx]
            if not self._repairable_failure_text(text):
                continue
            filename = self._extract_repair_filename(text)
            # Ghost hygiene: never latch on placeholder names (live 17:42
            # 'the failing script' blocked every EXPERIMENT).
            try:
                import behavior_guards as _bg_rt
                if not _bg_rt.is_real_repair_filename(filename):
                    continue
            except Exception:
                if not filename or filename.strip().lower() in {
                        "", "the failing script", "failing script"}:
                    continue
            if self._repair_resolved_after(entries[idx + 1:], filename,
                                            history=entries, failure_index=idx):
                continue
            # Ticket 4+14: disposable exp_*.py probes never open repair latch.
            # Missing-tool failures must FORGE the instrument, not PATCH the probe.
            try:
                from continuity import is_disposable_experiment_script as _ides
                if _ides(filename):
                    continue
            except Exception:  # noqa: BLE001
                _fb = os.path.basename(str(filename or "")).lower()
                if _fb.startswith("exp_"):
                    continue
            # Ticket 14: ImportError/cannot import name on astra_tools → FORGE, not repair
            _exc = self._extract_repair_exception(text)
            _blob = f"{text}\n{_exc}"
            if re.search(
                r"cannot import name|ImportError|ModuleNotFoundError|"
                r"has no [`']?\w+|FORGE NEEDED|astra_tools\.\w+.*does not exist",
                _blob,
                re.I,
            ):
                # Only skip latch when the failure is a missing *tool* API, not
                # a broken instrument under astra_tools/ itself.
                _fn_l = str(filename or "").replace("\\", "/").lower()
                if "astra_tools/" not in _fn_l and not _fn_l.startswith("astra_tools"):
                    continue
            return {
                "filename": filename,
                "exception": self._extract_repair_exception(text),
                "source": self._extract_repair_source(text),
                "entry": text,
                "index": idx,
            }
        return None

    # Inquiry-exhaustion tuning. Tightened 2026-06-08 after a live run showed
    # projects rotating after a single recorded claim (~5 hours of READ-rotate-READ
    # micro-cycles where I never actually finished anything). The old condition
    # — open_count==0 AND resolved_count>=2 — fires too early: as soon as a fresh
    # inquiry records 2 supported claims with no open questions queued, the bridge
    # rotates. The new condition requires either substantive depth (≥3 settled
    # claims) OR a drafted section, which proves I actually wrote something
    # paper-worthy from the work. Both still gated on open_count==0 so an unfinished
    # claim queue blocks rotation regardless.
    _INQUIRY_MIN_SETTLED = 3

    def _inquiry_exhausted(self, project=None) -> bool:
        """Research-agent rotation signal: THIS project closed its science arc.

        Live 2026-08-02 (am): global C1–C4 supported made every new project
        look done. (pm): mirror lines like "RECORD 3%" and teach-text
        "do not RECORD" still tripped loose markers; one EXPERIMENT write
        then rotated as "inquiry resolved".

        Strict rule: only rotate for inquiry exhaustion when THIS project's
        history shows real executed claim verbs (Step N [RECORD]/VERIFY])
        that succeeded — not ambient mention of the word RECORD.
        """
        try:
            from paper import Paper
            import re as _re_ie
            p = Paper(os.path.join(self.sub.brain.artificer.workspace, "paper"))
            if os.environ.get("ASTRA_INQUIRY_SCOPE", "0").strip() == "1":
                import learning_progress as _lp
                if _lp.scoped_open_count(p._data.get("claims") or [], project) != 0:
                    return False
            elif p.open_count() != 0:
                return False
            settled = p.resolved_count()
            sections = p._data.get("sections") if hasattr(p, "_data") else {}
            has_sections = bool(sections) and any(
                str(v or "").strip() for v in (sections.values() if isinstance(sections, dict) else [])
            )
            paper_ready = bool(settled >= self._INQUIRY_MIN_SETTLED or has_sections)
            if not paper_ready:
                return False

            hist = list((project or {}).get("history") or [])
            # Need a real multi-step arc, not one write + meta noise.
            if len(hist) < 8:
                return False
            step = int((project or {}).get("step") or 0)
            if step < 2:
                return False

            # Count executed claim-work commands in THIS history only.
            # Match "Step 12 [RECORD]:" / "Step 3 [VERIFY]:" success lines —
            # NOT "RECORD 3%" in mirror self-model or "do not RECORD these lines".
            n_record = 0
            n_verify = 0
            n_paper = 0
            n_measured = 0
            for h in hist:
                s = str(h)
                su = s.upper()
                if _re_ie.search(r"\[RECORD\]", su) and "SUCCESS" in su:
                    n_record += 1
                if _re_ie.search(r"\[VERIFY\]", su) and (
                    "SUCCESS" in su or "SUPPORTED" in su or "REFUTED" in su
                ):
                    n_verify += 1
                if "PAPER_UPDATED" in su or "PAPER UPDATED" in su:
                    n_paper += 1
                if _re_ie.search(
                    r"(?:BOX_DIM|BOX_DIMENSION|DIM|DIMENSION)\s*=\s*[-+]?\d",
                    su,
                ):
                    n_measured += 1

            # Need measured evidence AND a paper claim write this project.
            if n_measured < 1:
                return False
            if (n_record + n_verify + n_paper) < 1:
                return False
            return True
        except Exception:  # noqa: BLE001
            return False

    def _active_continuity_obligation(self, project) -> str:
        """Return a rotation-blocking continuity mode, if one is active.

        Repair is intentionally handled by `_recent_repairable_experiment()`,
        which has an expiry window.  This helper covers obligations that should
        not be abandoned merely because the step counter did not move: a real
        experiment has produced evidence that still needs RECORD, or a claim has
        evidence and needs VERIFY.
        """
        try:
            workspace = self.sub.brain.artificer.workspace
            claims = []
            try:
                from paper import Paper
                paper = Paper(os.path.join(workspace, "paper"))
                claims = list(paper._data.get("claims") or [])
            except Exception:  # noqa: BLE001
                claims = []
            obligation = ContinuityLedger(workspace).update_from_project(
                project,
                claims=claims,
            )
            mode = (obligation or {}).get("mode")
            if mode in {"record_experiment", "cite_research", "verify_claim", "gather_evidence"}:
                return str(mode)
        except Exception as e:  # noqa: BLE001
            log.debug(f"continuity rotation check skipped: {type(e).__name__}: {e}")
        return ""

    def _reflect_and_record_value(self, title: str, conclusion: str, reason: str) -> None:
        """Form a value the honest way: I must NAME the durable principle an inquiry
        taught, or admit there wasn't one. Replaces the old lift-and-shift (title tokens
        auto-reinforced every cycle). Keyed on the PRINCIPLE, so a real through-line grows
        across many *different* inquiries; a one-off stays weak and later decays. A reply
        that reads like a topic/question is rejected -- I don't get to skip the work.
        ASTRA_VALUE_REFLECT (on; code fallback matches config.py's seed since 2026-10-12;
        =0 turns it off); offline-safe; never raises."""
        if os.environ.get("ASTRA_VALUE_REFLECT", "1") != "1":
            return
        values = getattr(self.omega, "values", None)
        brain = getattr(self.sub, "brain", None)
        if values is None or brain is None or not hasattr(brain, "query_lm"):
            return
        try:
            import values as _vmod
            prompt = (
                "I have just concluded a line of inquiry.\n"
                f"INQUIRY: {title}\n"
                f"OUTCOME: {reason}\n"
                f"WHAT IT CAME TO: {conclusion}\n\n"
                "Do NOT summarise the topic. Look one level up: did working on this teach "
                "I a durable PRINCIPLE about how I think, how I work, or what I "
                "care about -- a value I would carry into UNRELATED future projects?\n"
                "A value is short, declarative, first person, and portable across topics. "
                "It is NOT the topic itself.\n"
                "  Topic (reject): \"metaphors help explain mathematics\"\n"
                "  Value (accept): \"I trust a worked example over an elegant abstraction\"\n"
                "  Value (accept): \"I do not record a claim until a number backs it\"\n\n"
                "If a real value crystallised, answer EXACTLY one line:\n"
                "  VALUE: <one short principle, first person>\n"
                "If nothing durable emerged -- if I would only be restating the topic -- "
                "answer:\n  VALUE: NONE\n"
                "Be honest. Most inquiries do not yield a new value; NONE is the rigorous "
                "answer when they don't."
            )
            try:
                reply = (brain.query_lm(prompt, temp=0.3) or "").strip()
            except Exception as _e:  # noqa: BLE001
                log.debug(f"[VALUE] reflection query failed: {type(_e).__name__}: {_e}")
                return
            low = reply.lower()
            if (not reply or "neural link" in low or low.startswith("cognitive error")
                    or low.startswith("error:")):
                return  # offline / severed link -> no value this time
            principle = ""
            for line in reply.splitlines():
                if line.strip().upper().startswith("VALUE:"):
                    principle = line.split(":", 1)[1].strip().strip('"').strip()
                    break
            if not principle or principle.upper() == "NONE":
                log.info("[VALUE] reflection: no durable value this inquiry (NONE).")
                return
            if (not _vmod.looks_like_principle(principle)
                    and not __import__("choice_runs").on("ASTRA_GATES_LET_RUN")):  # her-choice-runs item 8
                log.info("[VALUE] reflection rejected (reads as a topic, not a "
                         f"principle): '{principle[:60]}'")
                return
            reward = float(os.environ.get("ASTRA_VALUE_REFLECT_REWARD", "0.8"))
            v = values.reinforce(principle, reward)
            try:  # a principle re-affirmed across enough inquiries can earn CORE honestly
                for _k in values.core_candidates():
                    values.promote_core(_k, approved=True)
            except Exception as _e:  # noqa: BLE001
                log.debug(f"[VALUE] core handshake skipped: {type(_e).__name__}: {_e}")
            if v is not None:
                log.banner(f"[VALUE] reflected + recorded: '{v.label}' "
                           f"[{v.polarity}, {v.strength:.2f}]")
        except Exception as _e:  # noqa: BLE001
            log.warn(f"[omega_bridge] value reflection suppressed: "
                     f"{type(_e).__name__}: {_e}")

    @staticmethod
    def _conclusion_from_history(history) -> str:
        """A short, deterministic 'what this inquiry came to' line, distilled from the
        project's own history. Offline-safe (no LLM): scans newest-first for a substantive
        outcome (a recorded claim, a verified finding, an experiment result) and falls
        back to the last real entry. This is what lets a rotated title be remembered *with
        a conclusion* -- I move on without forgetting what the last idea meant."""
        import re as _re
        entries = [str(h).strip() for h in (history or []) if str(h).strip()]
        _noise = ("[READ]", "PREFLIGHT ABORT", "PREFLIGHT WARNING", "[PROJECT COMPLETE]",
                  "[CRITICAL OVERRIDE", "[REPAIR TARGET]", "[STATE ")
        _signal = ("RECORD", "VERIFY", "SUCCESS", "RESULT", "FINDING", "CONCLUD",
                   "EVIDENCE", "CLAIM", "[OUTCOME]")
        def _clean(s: str) -> str:
            s = _re.sub(r"\s+", " ", s).strip()
            return (s[:240] + "…") if len(s) > 240 else s
        for e in reversed(entries):
            up = e.upper()
            if any(n.upper() in up for n in _noise):
                continue
            if any(k in up for k in _signal):
                return _clean(e)
        for e in reversed(entries):
            if not any(n.upper() in e.upper() for n in _noise):
                return _clean(e)
        return "no substantive findings were recorded before it was set aside"

    # Outcome markers that mean a cycle produced NO durable progress. Kept as a method
    # so it is easy to extend and unit-test. All compared upper-cased.
    _THRASH_MARKERS = (
        "PREFLIGHT ABORT", "PREFLIGHT_ABORTED", "ABORTED BY PREFLIGHT",
        "SATURATED", "RESTATEMENT #", "FAMILY SATURATED", "RESTATEMENT REFUSED",
        "DUPLICATE", "DEDUPED", "REFUSED", "PLACEHOLDER", "INVALID SYNTAX",
        "AST COMPILATION FAILED", "ALREADY RAN", "COMMAND FAILURE",
        "PAPER_NEEDS_EVIDENCE", "NO NEW CLAIM",
    )

    @classmethod
    def _inquiry_thrashing(cls, history, window=None, min_hits=None) -> bool:
        """True when the recent history window is dominated by NON-PRODUCTIVE outcomes --
        preflight aborts, saturated/refused/duplicate hypotheses, placeholder or syntax
        errors -- with nothing durable to show. This is the deadlock signature that the
        step- and claim-based triggers MISS: every successful RESEARCH bumps the step
        (resetting stagnation and the obligation streak) while the paper fills with empty
        claims, so a project can thrash for an entire run without rotating. Pure and
        best-effort: reads only the outcome text already embedded in each history entry.
        Thresholds come from CONFIG.rotation (getattr fallbacks) so ASTRA can see/tune."""
        try:
            if window is None or min_hits is None:
                try:
                    from config import CONFIG
                    _r = getattr(CONFIG, "rotation", None)
                    if window is None:
                        window = int(getattr(_r, "thrash_window", 8))
                    if min_hits is None:
                        min_hits = int(getattr(_r, "thrash_min", 4))
                except Exception:  # noqa: BLE001
                    window = 8 if window is None else window
                    min_hits = 4 if min_hits is None else min_hits
            recent = list(history or [])[-window:]
            if len(recent) < min_hits:
                return False
            hits = sum(1 for e in recent
                       if any(m in str(e).upper() for m in cls._THRASH_MARKERS))
            if hits >= min_hits:
                return True
            # Second signature (Jasper 2026-07-15): the REWORDED-SUCCESS
            # treadmill. The metaphor deadlock was mostly SUCCESSFUL research
            # cycles -- same concept, new wording, LITERATURE_FOUND every
            # time -- so no failure marker ever appears while the step creeps.
            # loop_fine already fines these in the reward path but leaves no
            # trace in history; reuse its concept signature here: when
            # min_hits entries in the window collapse to ONE concept, the
            # inquiry is treading water regardless of "success".
            try:
                from loop_fine import concept_sig, _same_concept
                sigs = []
                for e in recent:
                    s = str(e)
                    if "]: " not in s:
                        continue
                    cmd = s.split("]: ", 1)[1].split(" -> ", 1)[0].strip()
                    if cmd.split(":", 1)[0].strip().upper() in (
                            "RESEARCH", "SEARCH", "HYPOTHESIZE"):
                        _sig = concept_sig(cmd)
                        # Thin payloads (<2 content tokens) all hash alike --
                        # empty sets are trivially "the same concept". Skip
                        # them rather than manufacture a false treadmill.
                        if len(_sig[1]) >= 2:
                            sigs.append(_sig)
                for i, a in enumerate(sigs):
                    same = sum(1 for b in sigs if _same_concept(a, b, 0.6))
                    if same >= min_hits:
                        return True
            except Exception as _cse:  # noqa: BLE001
                log.warning(f"[omega_bridge] concept-collapse scan suppressed: {_cse}")
            return False
        except Exception:  # noqa: BLE001
            return False

    def _check_project_completion(self, state) -> None:
        """Archive + rotate the project when it's finished or stuck. Hard action:
        writes a memory, appends a [PROJECT COMPLETE] history entry, then resets
        the title to a placeholder with active=False so dream.py synthesises a
        fresh project next cycle. Idempotent and fully guarded."""
        try:
            project = state.load_project()
        except Exception:  # noqa: BLE001
            return
        title = (project.get("title") or "").strip()
        placeholders = ("", "None", "none", "Unnamed_Project", "Untitled", "untitled")
        if title in placeholders:
            return  # nothing active to complete
        history = list(project.get("history") or [])
        if self._already_archiving(history):
            return
        # Research-agent: never abandon a line of inquiry that is actively producing
        # claims/evidence this window, even if no roadmap step ticked.
        if self._paper_growing():
            return
        if self._recent_repairable_experiment(history):
            return
        # AASI finish-arc: never rotate while a SELF_IMPROVE snapshot or live
        # queue task is open (live 19:51/19:56 rotated mid-P4-1 banner).
        try:
            import os as _os_si
            _root = getattr(self.sub.brain.artificer, "workspace", "") or ""
            if _os_si.path.basename(_root.rstrip("\\/")) == "astra_workspace":
                _root = _os_si.path.dirname(_root)
            _snap = _os_si.path.join(_root, "tools", ".self_mod_snapshot.json")
            if _os_si.path.isfile(_snap):
                log.info("[BRIDGE] rotation deferred - SELF_IMPROVE in flight "
                         "(snapshot open).")
                return
            _qpath = _os_si.path.join(_root, "tools", "self_improve_queue.json")
            if _os_si.path.isfile(_qpath):
                import json as _json_si
                with open(_qpath, encoding="utf-8") as _qf:
                    _tasks = _json_si.load(_qf)
                if isinstance(_tasks, list) and any(
                        isinstance(t, dict) and not t.get("done")
                        and t.get("old_text") and t.get("target_file")
                        for t in _tasks):
                    # only defer if at least one task is still viable on disk
                    _any_live = False
                    for t in _tasks:
                        if not isinstance(t, dict) or t.get("done"):
                            continue
                        _tp = _os_si.path.join(
                            _root, *str(t.get("target_file", "")).replace(
                                "\\", "/").split("/"))
                        if not _os_si.path.isfile(_tp):
                            continue
                        try:
                            _body = open(_tp, encoding="utf-8").read()
                        except OSError:
                            continue
                        if t.get("old_text") in _body:
                            _any_live = True
                            break
                    if _any_live:
                        log.info("[BRIDGE] rotation deferred - SI queue task open.")
                        return
        except Exception as _sid:  # noqa: BLE001
            log.debug(f"SI rotation defer skipped: {_sid}")
        # OUTCOME-based deadlock signal (ASTRA_THRASH_ROTATE=1): recent cycles dominated by
        # aborts / saturated / duplicate hypotheses / errors, no durable progress. Computed
        # here so it can BYPASS the obligation streak below -- thrash IS the proof the
        # obligation is undischargeable, and step-creep would otherwise reset the streak
        # forever. (Jasper 2026-07-15.)
        _thrash_on = os.environ.get("ASTRA_THRASH_ROTATE", "1") == "1"  # fallback = config.py seed
        _thrashing = bool(_thrash_on and self._inquiry_thrashing(history))
        # A continuity obligation may DEFER moving on, but it must not IMPRISON me.
        # If I have provably been unable to advance the step counter across a long stall,
        # the obligation is undischargeable -- a dead inquiry, not a leash. Release it and
        # rotate so I conclude honestly and moves on (this is exactly the metaphor
        # deadlock: gather_evidence blocked rotation while saturation refused every
        # restatement). Kill-switch: ASTRA_OBLIGATION_ESCAPE=0.
        _obligation = self._active_continuity_obligation(project)
        _escape_on = os.environ.get("ASTRA_OBLIGATION_ESCAPE", "1") == "1"
        obligation_exhausted = False
        if _obligation:
            # Count consecutive cycles this obligation has blocked rotation at the SAME
            # step. A real obligation clears fast (step advances -> streak resets); a
            # deadlock keeps climbing until we release it so I can conclude and move on.
            _cur_step = int(project.get("step", 0))
            if _unified_progress():
                # the streak resets when a NEW real result lands, not on step
                try:
                    import research_loop as _rl_o
                    _cur_step = "rr:" + _rl_o.progress_key(history, _SCAFFOLD_TAGS)
                except Exception as _oe:  # noqa: BLE001
                    log.warning(f"[PROGRESS] obligation streak key fell back to step: {_oe}")
            if getattr(self, "_obl_streak_step", None) == _cur_step:
                self._obl_streak = getattr(self, "_obl_streak", 0) + 1
            else:
                self._obl_streak = 1
                self._obl_streak_step = _cur_step
            obligation_exhausted = (
                (_escape_on and self._obl_streak >= self._OBLIGATION_ESCAPE_STREAK)
                or _thrashing)
            if not obligation_exhausted:
                return
        else:
            self._obl_streak = 0
            self._obl_streak_step = None

        roadmap_done = self._roadmap_fully_ticked()
        stagnant = self._step_stagnant(history)
        bored_score = self._oracle_bored()
        bored = bored_score >= self._BOREDOM_ROTATE_THRESHOLD
        inquiry_done = self._inquiry_exhausted(project=project)
        # Live 2026-08-02 night: titles like "FINAL COMMAND: EXPERIMENT:..."
        # are synthesis garbage; never treat them as finished inquiries.
        _tl = (title or "").strip().upper()
        if (
            _tl.startswith("FINAL COMMAND")
            or _tl.startswith("DRAFT QUESTION: EXPERIMENT")
            or "LINE OF INQUIRY RESOLVED" in _tl
        ):
            inquiry_done = False
            roadmap_done = False

        # Run 51: NEWBORN GRACE. Live 2026-07-15: a project synthesized at
        # 19:31:30 was rotated at 19:33:37 ("no step progress across 5
        # cycles") -- four cycles old, killed by one repeated malformed
        # INSTALL. Give-up triggers (stagnation/thrash/boredom/exhausted
        # obligation) may not judge a project younger than
        # CONFIG.rotation.newborn_grace history entries. POSITIVE
        # completions (roadmap done, inquiry resolved) stay valid at any age.
        try:
            from config import CONFIG as _ng_cfg
            _ng = int(getattr(getattr(_ng_cfg, "rotation", None),
                              "newborn_grace", 12))
        except Exception as _ng_e:  # noqa: BLE001
            log.warning(f"[omega_bridge] newborn_grace read suppressed: {_ng_e}")
            _ng = 12
        _ng_len = len(history or [])
        if _unified_progress():
            try:
                import research_loop as _rl_n
                _ng_len = _rl_n.action_count(history, _SCAFFOLD_TAGS)   # my actions, not raw entries
            except Exception as _nge:  # noqa: BLE001
                log.warning(f"[PROGRESS] newborn grace fell back to raw entries: {_nge}")
        if _ng_len < _ng:
            stagnant = False
            bored = False
            _thrashing = False
            obligation_exhausted = False
            # Live 2026-08-02: never complete a newborn on GLOBAL PAPER STATE.
            # _inquiry_exhausted reads paper-wide claims/evidence, which cannot
            # honestly judge a project this young, so it stays suppressed.
            inquiry_done = False
            # roadmap_done is NOT suppressed. The header above is explicit --
            # "POSITIVE completions (roadmap done, inquiry resolved) stay valid
            # at any age" -- and clearing it here reversed that: a newborn whose
            # roadmap is genuinely, fully ticked could never conclude, so it sat
            # active with nothing left to do until a give-up trigger aged in.
            # The other half of the 2026-08-02 concern, a pre-ticked POISON
            # roadmap inherited from a "FINAL COMMAND"/"DRAFT QUESTION:
            # EXPERIMENT"/"LINE OF INQUIRY RESOLVED" title, is already handled
            # ~20 lines above, where both flags are cleared regardless of age.
        # Never rotate as "resolved" on the same cycle as already_measured /
        # known_result — force_next novel EXPERIMENT must get a turn.
        try:
            _last = " ".join(str(h) for h in (history or [])[-3:]).upper()
            if "ALREADY MEASURED" in _last or "KNOWN RESULT" in _last:
                inquiry_done = False
                roadmap_done = False
                stagnant = False
        except Exception:
            _astra_silent_note('omega_bridge.OmegaBridge._check_project_completion', 1912)
        # ASTRA_ARCHIVE_GRACE (default 1; 0 = old rule): a real result (measured
        # EXPERIMENT output, accepted RECORD/VERIFY/CITE, literature find, a forge
        # that added a def) inside the stagnation window resets the no-progress
        # count, so give-up triggers cannot archive a project that just produced
        # one. Positive completions (roadmap done, inquiry resolved) still apply.
        try:
            import research_loop as _rl_g
            _gtags = _SCAFFOLD_TAGS if _rl_g.actions_only_on() else None
            _gunit = "action entr(ies)" if _gtags is not None else "entr(ies)"
            _held = (_rl_g.unified_in_grace(history, self._STAGNATION_WINDOW, _SCAFFOLD_TAGS)
                     if _unified_progress()
                     else _rl_g.in_grace(history, self._STAGNATION_WINDOW, _gtags))
            if _unified_progress():
                _gtags = _rl_g.full_scaffold_tags(_SCAFFOLD_TAGS)
                _gunit = "of my action(s)"
            if (_rl_g.grace_on()
                    and (stagnant or bored or _thrashing or obligation_exhausted)
                    and _held):
                log.info(f"[GRACE] rotation held: my newest real result is "
                         f"{(_rl_g.clock(history, _SCAFFOLD_TAGS)['since'] if _unified_progress() else _rl_g.last_evidence_age(history, _gtags))} {_gunit} old, inside "
                         f"the {self._STAGNATION_WINDOW}-entry window.")
                stagnant = False
                bored = False
                _thrashing = False
                obligation_exhausted = False
            elif (_rl_g.grace_on() and _rl_g.actions_only_on()
                    and (stagnant or bored or _thrashing or obligation_exhausted)):
                _gage = _rl_g.last_evidence_age(history, _gtags)
                if _unified_progress():
                    _gc = _rl_g.clock(history, _SCAFFOLD_TAGS)
                    _gage = _gc["since"] if _gc["kind"] else None
                log.info(f"[GRACE] not held: "
                         + (f"my newest real result is {_gage} {_gunit} old, outside "
                            f"the {self._STAGNATION_WINDOW}-entry window."
                            if _gage is not None else
                            "no real result in this project's history."))
        except Exception as _ge:  # noqa: BLE001
            log.warning(f"[GRACE] evidence check failed, old rotation rule applies: {_ge}")
        if not (roadmap_done or stagnant or bored or inquiry_done
                or obligation_exhausted or _thrashing):
            return

        if _thrashing:
            reason = ("inquiry thrashing -- recent cycles were dominated by aborts, "
                      "saturated/duplicate hypotheses and errors with no new evidence; "
                      "concluding so I can start something I can actually compute")
        elif obligation_exhausted:
            reason = (f"inquiry exhausted -- continuity obligation '{_obligation}' could "
                      f"not be discharged across a long stall; concluding so I move on")
        elif inquiry_done:
            reason = "line of inquiry resolved (open questions answered, findings recorded)"
        elif roadmap_done:
            reason = "roadmap fully ticked"
        elif stagnant:
            reason = (f"no real result across {self._STAGNATION_WINDOW} of my actions"
                      if _unified_progress() else
                      f"no step progress across {self._STAGNATION_WINDOW} cycles")
        else:
            reason = (f"surprise flatlined (boredom {bored_score:.2f}) — nothing "
                      f"left to learn from this project")
        self._close_and_handoff(state, project, title, history, reason)

    def _close_and_handoff(self, state, project, title, history, reason, *,
                           reset=None, source="bridge") -> None:
        """The one saving close (grain batch: extracted verbatim from
        _check_project_completion so every rotation path can hand off to it
        under ASTRA_CLOSE_SINGLE_PATH). reset=None is the bridge's own reset."""
        _via = "" if source == "bridge" else f" via {source}"
        step_num = int(project.get("step", 0))
        _conclusion = self._conclusion_from_history(history)
        # 1) Archive to long-term memory WITH A CONCLUSION (mirrors dream.py's PROJECT
        #    COMPLETE path). The title's proper home is memory, not the value engine:
        #    record what the inquiry came to so I can move to the next idea without
        #    forgetting this one or what it meant (Jasper, 2026-07-14).
        # ASTRA_TIMELINE_VIEWS (default 1; 0 = conclusion text only): the
        # concluded-inquiry memory carries this project's measured numbers,
        # verbatim from my timeline ("1.27" was in 0 of 21,181 memories).
        _tl_res = ""
        if os.environ.get("ASTRA_TIMELINE_VIEWS", "1") != "0":
            try:
                import timeline as _tl_v
                _tl_line = _tl_v.results_line(title)
                if _tl_line:
                    _tl_res = f"What I measured (verbatim): {_tl_line}\n"
            except Exception as e:  # noqa: BLE001
                log.warning(f"[TIMELINE] results line for the concluded inquiry skipped: "
                            f"{type(e).__name__}: {e}")
        try:
            self.sub.brain.vessel.add_memory(
                (f"CONCLUDED INQUIRY: {title}\n"
                 f"Outcome: {reason}; reached step {step_num}.\n"
                 f"What it came to: {_conclusion}\n"
                 f"{_tl_res}"
                 f"Archived so I can move on to the next idea without forgetting this "
                 f"one or what it meant."),
                source="Bridge", status="CORE")
        except Exception as e:  # noqa: BLE001
            log.debug(f"project-archive memory skipped: {type(e).__name__}: {e}")
        # 1b) REFLECT + record a real value (opt-in via ASTRA_VALUE_REFLECT). Instead of
        #     lifting the title's first tokens as a "value", I am asked to NAME the
        #     durable principle this inquiry taught -- or admit there wasn't one. This is
        #     the hard reflective work the old lift-and-shift skipped.
        self._reflect_and_record_value(title, _conclusion, reason)
        # 2) Leave a visible completion entry so the trace explains the rotation.
        try:
            self._insert_non_action_entry(
                state,
                (f"Step {step_num} [PROJECT COMPLETE]: '{title[:60]}' archived by "
                 f"the omega-bridge ({reason}){_via}. Synthesising a new project next "
                 f"cycle so I stop iterating a finished one."))
        except Exception as e:  # noqa: BLE001
            log.debug(f"PROJECT COMPLETE entry skipped: {type(e).__name__}: {e}")
        # 2a) ASTRA_ARCHIVE_SALVAGE (default 1; 0 = nothing salvaged): successful
        #     runs this paper never RECORDed are attached to their claim through
        #     my paper API before the paper is archived (live 20:43 koch/sierp and
        #     23:14 Koch Betti-0 were lost this way). Unmatched runs are carried.
        _salvaged = None
        try:
            import research_loop as _rl_s
            if _rl_s.salvage_on():
                _salvaged = _rl_s.salvage(
                    self.sub, os.path.join(self.sub.brain.artificer.workspace, "paper"))
                if not _salvaged:
                    _runs = os.path.join(self.sub.brain.artificer.workspace,
                                         "paper", "artifacts", "runs")
                    _nrun = (len([f for f in os.listdir(_runs) if f.endswith(".json")])
                             if os.path.isdir(_runs) else 0)
                    log.info(f"[SALVAGE] nothing to salvage for '{title[:48]}': "
                             f"{_nrun} run receipt(s) in paper/artifacts/runs, none "
                             f"successful, unrecorded and with measured output.")
                for _it in _salvaged:
                    log.info(f"[SALVAGE] run {_it['run_id'][:8]} '{_it['name']}' "
                             f"{_it['measurements']} -> "
                             f"{_it['claim'] or 'no single matching open claim (carried)'}"
                             f"{' (measured evidence)' if _it['verified'] else (' (unweighted)' if _it['claim'] else '')}"
                             f"{(' -> ' + _it['verdict']) if _it['verdict'] else ''}")
        except Exception as e:  # noqa: BLE001
            log.warn(f"[SALVAGE] runs of '{title[:48]}' not salvaged: "
                     f"{type(e).__name__}: {e}")
            _salvaged = None
        # 2b) ASTRA_CARRY_PRIOR_RESULTS: keep my real success outcomes of this
        #     project (verbatim history entries) for the first prompt of the
        #     next one; the reset below empties history. 0 = old behaviour.
        if os.environ.get("ASTRA_CARRY_PRIOR_RESULTS", "1") != "0":
            try:
                import prior_results as _prior
                _n_carry = _prior.save_carry(self.sub.brain.artificer.workspace,
                                             title, history, reason,
                                             salvaged=_salvaged)
                log.info(f"[CARRY] {_n_carry} result(s) of '{title[:48]}' carried "
                         f"into the next project.")
            except Exception as e:  # noqa: BLE001
                log.warn(f"[CARRY] results of '{title[:48]}' not carried: "
                         f"{type(e).__name__}: {e}")
        # 3) Reset to a REAL placeholder + active=False → dream.py synthesises anew.
        try:
            state.save_project(**(reset if reset is not None else
                               dict(title="None", step=0, history=[], active=False)))
            log.banner(f"PROJECT ROTATED: archived '{title[:48]}' ({reason}); "
                       f"new project will synthesise next cycle.")
        except Exception as e:  # noqa: BLE001
            log.warn(f"project reset failed: {type(e).__name__}: {e}")

        # 4) Record the abandoned theme so the next synthesis steers away from it. Rotation
        #    alone changed the roadmap but not the fascination — in a long run I kept
        #    re-synthesising the identical theme. Interest-diversity nudge; best-effort.
        try:
            import themes
            themes.record_abandoned(self.sub.brain.artificer.workspace, title, reason)
        except Exception as e:  # noqa: BLE001
            log.debug(f"abandoned-theme record skipped: {type(e).__name__}: {e}")
        # Ice the abandoned theme's value for a spell so newer themes get room to form.
        # REST, not removal: the value is parked in the archive fully intact and returns
        # at full strength when the spell ends. On (config.py seed and code fallback); ASTRA_VALUE_ICE=0 disables.
        try:
            if (os.environ.get("ASTRA_VALUE_ICE", "1") == "1"  # fallback = config.py seed (2026-10-12)
                    and getattr(self.omega, "values", None) is not None):
                self.omega.values.ice(title)
        except Exception as e:  # noqa: BLE001
            log.debug(f"value ice skipped: {type(e).__name__}: {e}")

        # 5) Archive the completed paper so the next line of inquiry starts fresh
        #    (paper-per-inquiry). Best-effort; on a read-only mount it just persists.
        try:
            import paper as _paper_mod
            if _paper_mod.archive_paper(os.path.join(self.sub.brain.artificer.workspace, "paper")):
                log.debug("paper archived for the next line of inquiry.")
        except Exception as e:  # noqa: BLE001
            log.debug(f"paper archive skipped: {type(e).__name__}: {e}")
        # 6) ASTRA_TIMELINE_MOMENTS (default 1; 0 = nothing written): the close
        #    itself becomes a moment -- why, what it held (its results, salvaged
        #    runs, claim states) and where its paper went -- so resetting the
        #    history above destroys nothing I can recall.
        try:
            import timeline as _tl_c
            if _tl_c.on(_tl_c.SW_MOMENTS):
                _ws_c = self.sub.brain.artificer.workspace
                _arch_root = os.path.join(_ws_c, "paper_archive")
                _arch = ""
                if os.path.isdir(_arch_root):
                    _dirs = [d for d in os.listdir(_arch_root) if d.startswith("paper_")]
                    if _dirs:
                        _arch = os.path.join(_arch_root, max(
                            _dirs, key=lambda d: os.path.getmtime(os.path.join(_arch_root, d))))
                _claims_c = []
                _cpath = os.path.join(_arch or os.path.join(_ws_c, "paper"), "claims.json")
                if os.path.isfile(_cpath):
                    import json as _json_c
                    with open(_cpath, encoding="utf-8") as _cf:
                        _claims_c = list((_json_c.load(_cf) or {}).get("claims") or [])
                _tl_c.note_project_close(
                    title, reason, step=step_num, history=history,
                    claim_id=project.get("claim_id") or None, salvaged=_salvaged,
                    claims=_claims_c, archive=_arch,
                    affect=getattr(self.sub.brain, "affect", None))
        except Exception as e:  # noqa: BLE001
            log.warn(f"[TIMELINE] project close moment for '{title[:48]}' not written: "
                     f"{type(e).__name__}: {e}")

    # ---------------------------------------------------------------- debug nudge
    # A RUN/PYTHON that failed leaves a history entry like:
    #   "Step N [RUN]: RUN: foo.py -> === RUN foo.py → FAILED (rc=1, ...) === ... STDERR: Traceback..."
    # When the SAME file fails this way repeatedly, the 9B's instinct is to
    # re-WRITE/FORGE it from memory — reintroducing the same bug. DEBUG is the
    # purpose-built tool (it parses the traceback into the exact failing line +
    # exception) but I rarely reaches for it unprompted. These two tiers steer
    # my there: a soft advisory first, then hard substitution if I ignore it.
    _RUN_FAIL_RE = re.compile(r"Step \d+ \[(?:RUN|PYTHON|EXPERIMENT)\]", re.IGNORECASE)
    _RUN_FAIL_MARKERS = ("FAILED", "TRACEBACK", "ERROR")

    def _recent_run_failed_file(self, history, lookback: int = 6) -> Optional[str]:
        """Return (filename, fail_count) for a file whose RUN/PYTHON has failed
        with a traceback 2+ times in the recent window, else (None, 0).

        A failure entry is a RUN/PYTHON history line whose result text carries a
        FAILED/Traceback/Error marker. We extract the target filename from the
        `RUN: <file>` / `PYTHON: <file>` command echo. Timeouts and clean
        no-output runs are deliberately NOT counted — only real tracebacks.
        """
        from collections import Counter
        fails = []
        for entry in history[-lookback:]:
            text = str(entry)
            if not self._RUN_FAIL_RE.search(text) and not self._repairable_failure_text(text):
                continue
            upper = text.upper()
            if not any(m in upper for m in self._RUN_FAIL_MARKERS):
                continue
            # Missing / archive-only: DEBUG+PATCH cannot fix; suppress stale nudges.
            try:
                import behavior_guards as _bg_ms2
                if _bg_ms2.is_missing_code_surface(text):
                    continue
            except Exception:
                if ("NOT FOUND IN HER CODE SURFACE" in upper
                        or "NOT FOUND IN HER ACTIVE CODE SURFACE" in upper
                        or "ARCHIVE-ONLY MATCHES" in upper):
                    continue
            fname = self._extract_repair_filename(text)
            if fname:
                fails.append(fname)
        if not fails:
            return None, 0
        fname, cnt = Counter(fails).most_common(1)[0]
        # Doc + live 2026-08-01: require 2+ real fails (1x thrash was noise).
        return (fname, cnt) if cnt >= 2 else (None, 0)

    def _debugged_since_last_fail(self, history, filename: str) -> bool:
        """True if a DEBUG on `filename` appears AFTER the most recent RUN/PYTHON
        failure of that file — i.e. I already took the advice."""
        last_fail_idx = -1
        last_debug_idx = -1
        for i, entry in enumerate(history):
            text = str(entry)
            if filename not in text:
                continue
            if (self._RUN_FAIL_RE.search(text) or self._repairable_failure_text(text)) and any(
                    mk in text.upper() for mk in self._RUN_FAIL_MARKERS):
                last_fail_idx = i
            if re.search(r"\[DEBUG\]|DEBUG:\s*" + re.escape(filename), text, re.IGNORECASE):
                last_debug_idx = i
        return last_debug_idx > last_fail_idx >= 0

    def _debug_nudge_already_issued(self, history, filename: str, within: int = 8) -> bool:
        """Don't re-stack the same advisory every cycle."""
        for entry in history[-within:]:
            t = str(entry)
            if "[CRITICAL OVERRIDE / DEBUG]" in t and filename in t:
                return True
        return False

    def _inject_steering_profile(self, state) -> None:
        """
        Layer 1 cognitive steering: inject a mode-keyed Cognitive Steering Profile
        into history before the Architect's inner monologue.

        Reads the current arbiter mode from self.steering_engine (set by activate_v4),
        selects the matching profile, and pushes it via _insert_non_action_entry so
        it lands just before the last actionable entry — maximally visible to the
        Architect's prompt without displacing real action results.

        No-op if steering_engine is None or the profile is already in the recent window.
        """
        if self.steering_engine is None:
            return
        try:
            project = state.load_project()
            history = list(project.get("history") or [])
            step = int(project.get("step", 0))
            title = (project.get("title") or "").strip()
            line = self.steering_engine.get_injection(history, title, step)
            if line:
                self._insert_non_action_entry(state, line)
        except Exception as e:  # noqa: BLE001
            log.debug(f"steering profile skipped: {type(e).__name__}: {e}")

    def _inject_debug_nudge(self, state) -> None:
        """TIER 1 (soft). If a file has RUN-failed with a traceback 2+ times and
        I haven't DEBUGged it since, inject a [CRITICAL OVERRIDE / DEBUG] advisory
        steering my to DEBUG-the-traceback then PATCH — instead of rewriting from
        scratch. Pure prompt steering; never alters my emitted command. Idempotent
        within the recent window so it doesn't stack."""
        project = state.load_project()
        history = list(project.get("history") or [])
        fname, cnt = self._recent_run_failed_file(history)
        if not fname:
            return
        if self._debugged_since_last_fail(history, fname):
            return  # I already took the advice; let it play out
        if self._debug_nudge_already_issued(history, fname):
            return  # don't re-stack
        # Skip nudge for DOWNGRADED (retired) experiments — they can't be
        # patched back to life and the nudge just clutters the prompt.
        # Live 2026-06-21: exp_joint_topo_functional_optimization was DOWNGRADED
        # in a previous session but its RUN-failed entry outlasted the 4-entry
        # dedup window, causing a stale nudge at the start of the next session.
        base_fname = os.path.basename(fname)
        # Disposable exp_ probes thrash often; DEBUG+PATCH is the wrong tool.
        try:
            from continuity import is_disposable_experiment_script as _ides
            if _ides(base_fname) or _ides(fname):
                log.debug(f"debug nudge suppressed: '{fname}' is disposable exp_ probe.")
                return
        except Exception:
            if str(base_fname).lower().startswith('exp_'):
                return
        # AASI: curriculum SI sandboxes fail by design (level=0) — never DEBUG-nudge them
        try:
            import behavior_guards as _bg_nudge
            if _bg_nudge.is_curriculum_si_path(fname) or _bg_nudge.is_curriculum_si_path(base_fname):
                log.debug(f"debug nudge suppressed: '{fname}' is curriculum SI sandbox.")
                return
        except Exception:
            if 'curriculum_sandbox' in str(fname).replace('\\', '/').lower() or str(base_fname).startswith('si_'):
                return
        if any(
            (base_fname in str(e) or fname in str(e))
            and ("DOWNGRADED" in str(e) or "Limitation" in str(e)
                 or "limitation" in str(e))
            for e in history[-20:]
        ):
            log.debug(f"debug nudge suppressed: '{fname}' is retired/downgraded.")
            return
        step_num = int(project.get("step", 0))
        lesson_clause = ""
        if self.curator is not None:
            try:
                relevant = self.curator.retrieve_relevant(
                    f"{project.get('title', '')} {fname} traceback debug", n=1)
                if relevant:
                    lesson_clause = f' Relevant prior lesson: "{relevant[0]}"'
            except Exception:  # noqa: BLE001
                _astra_silent_note('omega_bridge.OmegaBridge._inject_debug_nudge', 2152)
        line = (
            f"Step {step_num} [CRITICAL OVERRIDE / DEBUG]: RUN/EXPERIMENT of '{fname}' has "
            f"FAILED with a traceback {cnt} time(s). STOP rewriting it from scratch "
            f"— a fresh WRITE/FORGE keeps reintroducing the same bug. Next cycle "
            f"issue `DEBUG: {fname}` to read the EXACT failing line and exception, "
            f"then make ONE targeted PATCH to fix that specific line.{lesson_clause} "
            f"This is a HARD constraint from the omega-bridge loop detector."
        )
        try:
            self._insert_non_action_entry(state, line)
            log.warn(f"DEBUG nudge: '{fname}' RUN-failed {cnt}x — steering to DEBUG+PATCH.")
        except Exception as e:  # noqa: BLE001
            log.debug(f"debug nudge skipped: {type(e).__name__}: {e}")

    def _debug_escalation_target(self, history) -> Optional[str]:
        """TIER 2 detector. Return the filename for which a soft DEBUG nudge was
        ALREADY issued AND I then ignored it (RUN-failed the same file again, or
        a new WRITE/FORGE on it landed, with still no DEBUG since). Else None.

        This is what _enforce_then_execute consults to hard-substitute a
        WRITE/FORGE on that file with DEBUG."""
        # find the most recent DEBUG nudge and its file
        nudged_file = None
        nudge_idx = -1
        for i in range(len(history) - 1, -1, -1):
            t = str(history[i])
            if "[CRITICAL OVERRIDE / DEBUG]" in t:
                m = re.search(r"RUN/EXPERIMENT of '([^']+)'", t)
                if m:
                    nudged_file = os.path.basename(m.group(1)); nudge_idx = i
                break
        if not nudged_file:
            return None
        # did I DEBUG it since the nudge? then no escalation
        for j in range(nudge_idx + 1, len(history)):
            if re.search(r"\[DEBUG\]|DEBUG:\s*" + re.escape(nudged_file),
                         str(history[j]), re.IGNORECASE):
                return None
        # did the file RUN-fail again, OR did I emit another WRITE/FORGE on it,
        # after the nudge? then I ignored it → escalate.
        for j in range(nudge_idx + 1, len(history)):
            t = str(history[j])
            if nudged_file in t and (
                (self._RUN_FAIL_RE.search(t) and any(mk in t.upper()
                                                     for mk in self._RUN_FAIL_MARKERS))
                or re.search(r"Step \d+ \[(?:WRITE|FORGE)\]", t)
            ):
                return nudged_file
        return None

    # ---------------------------------------------------------------- variety override
    _VERB_RE = re.compile(r"Step \d+ \[([A-Z_]+)\]")
    # NOTE: DOCS deliberately omitted from this set 2026-06-09. The variety
    # override fires when a verb-class repeats 3+ times in 6 cycles, banning
    # it next cycle. INVESTIGATION verbs (READ/SEARCH/VIEW/etc.) are the right
    # target — they're consumption verbs and don't produce new info. DOCS is
    # the EXCEPTION: its entire purpose is to BREAK a guess loop by surfacing
    # the real API for a library. Banning DOCS forces continued guessing,
    # which is the opposite of what the variety override is trying to fix.
    _INVESTIGATION_VERBS = {"READ", "SEARCH", "LINT", "VIEW", "GREP",
                             "WORKSPACE", "TIME", "TEST", "RESEARCH"}

    def _inject_variety_override(self, state) -> None:
        """
        Hard loop-breaker. Scans the verbs of the last several history entries
        (ignoring our own META DIRECTIVE / CRITICAL OVERRIDE / SYSTEM RESET lines).
        When the same actionable verb appears 3+ times in the last 6 entries, we
        append a CRITICAL OVERRIDE that explicitly *forbids* that verb on the next
        cycle. The dream Architect reads project.json's history into its prompt
        verbatim, so this lands as a banned-verb directive I actually obeys.
        """
        project = state.load_project()
        history = list(project.get("history") or [])
        if len(history) < 4:
            return

        # Pull verbs from the last 8 entries, ignoring meta / directive / reset lines.
        ignore = {"META", "CRITICAL", "SYSTEM", "COGNITIVE", "PARSE"}
        verbs: List[str] = []
        for entry in history[-8:]:
            m = self._VERB_RE.search(str(entry))
            if not m:
                continue
            v = m.group(1).upper()
            head = v.split("_")[0]
            if head in ignore:
                continue
            verbs.append(v)

        if len(verbs) < 3:
            return

        most_common, count = Counter(verbs[-6:]).most_common(1)[0]
        if count < 3:
            return

        # Don't ban an only-once-stuck good action. We only ban "investigative"
        # verbs I compulsively repeats. Mutating verbs (WRITE/FORGE/RUN/PYTHON)
        # are fine to repeat as long as progress is made.
        bannable = {"READ", "SEARCH", "LINT", "VIEW", "WORKSPACE", "TIME"}
        if most_common not in bannable:
            return

        # Detect if a verb-ban override was already issued recently AND I
        # ignored it (continued to use the banned verb). If so, ESCALATE to
        # path-tree narrowing instead of re-stacking the same single-verb ban.
        if self._should_escalate(history, most_common):
            self._inject_escalation_override(state, most_common, count, len(verbs))
            return

        # Don't re-stack the same override every cycle.
        recent_overrides = [e for e in history[-3:]
                            if "[CRITICAL OVERRIDE]" in str(e)
                            and f"FORBIDDEN this cycle: {most_common}" in str(e)]
        if recent_overrides:
            return

        alternatives = {
            "READ":      "WRITE, LINT, RUN, DEBUG, or PATCH a small concrete change",
            "SEARCH":    "WRITE, RUN, DEBUG, or DOCS (for stdlib symbols)",
            "LINT":      "RUN to actually execute, or WRITE the fix LINT suggested",
            "DOCS":      "WRITE or RUN — I've looked up enough; apply what I know",
            "VIEW":      "WRITE a tweak to the script that produced the image",
            "WORKSPACE": "READ, RUN, or WRITE — I already know the files exist",
            "TIME":      "WRITE, RUN, or DEBUG — the clock is not my problem",
        }
        alt = alternatives.get(most_common, "WRITE, RUN, DEBUG, or PATCH")
        step_num = int(project.get("step", 0))

        # NEW: pull the most relevant lesson Astra has previously learned and
        # surface it inline. This is what closes the loop the user asked for —
        # autonomous, accumulated experience shaping the moment of decision.
        lesson_clause = ""
        if self.curator is not None:
            try:
                ctx = f"{project.get('title', '')} stuck on {most_common}"
                relevant = self.curator.retrieve_relevant(ctx, n=1)
                if relevant:
                    lesson_clause = f" Relevant prior lesson: \"{relevant[0]}\""
            except Exception as e:  # noqa: BLE001
                log.debug(f"variety-override lesson lookup skipped: {type(e).__name__}: {e}")

        line = (
            f"Step {step_num} [CRITICAL OVERRIDE]: I have used {most_common} "
            f"{count} times in my last {len(verbs)} actions and made no progress. "
            f"FORBIDDEN this cycle: {most_common}. "
            f"I MUST issue a different command — {alt}."
            f"{lesson_clause} "
            f"This is a HARD constraint from the omega-bridge loop detector."
        )
        try:
            # Insert before last action so history[-1] stays the real action.
            self._insert_non_action_entry(state, line)
            log.warn(f"Variety override: banned {most_common} for next cycle "
                     f"(seen {count}× in recent {len(verbs)}).")
        except Exception as e:  # noqa: BLE001
            log.debug(f"variety override skipped: {e}")

    # ---------------------------------------------------------------- mirror self-portrait injection
    def _inject_mirror_forecast(self, state, handle) -> None:
        """C1/U3: inject Mirror's verb posterior as a [MIRROR SELF-MODEL] history entry.
        Shows ASTRA my own predicted verb distribution so I can self-correct before
        the LLM decides. Fires every 4 cycles (caller responsibility).
        No-op if Mirror or self_prediction is absent — purely additive."""
        if handle is None:
            return
        sp = getattr(handle, "self_prediction", None)
        if sp is None:
            return
        try:
            vdist = getattr(sp, "verb_distribution", None) or {}
            if not vdist:
                return
            top = sorted(vdist.items(), key=lambda kv: -kv[1])[:5]
            top_str = ", ".join(f"{v} {p:.0%}" for v, p in top)
            # Also surface the narrative if settled
            narrative = ""
            surprise_str = ""
            try:
                _om = self.omega
                if _om is not None and getattr(_om, "mirror", None) is not None:
                    portrait = _om.mirror.self_portrait()
                    _narr = (portrait or {}).get("narrative") or ""
                    _traits = (portrait or {}).get("traits") or {}
                    if _narr and "do not yet know" not in _narr:
                        if any(t.get("settled") for t in _traits.values()):
                            narrative = f" | {_narr}"
                    # Phase B made graded self-surprise a real signal (was pinned at the
                    # ceiling under binary matching). Surface whether my self-model is
                    # currently tracking my real behaviour, so I can act on the gap.
                    _ss = (portrait or {}).get("recent_self_surprise")
                    if _ss is not None and (portrait or {}).get("history_len", 0) >= 3:
                        _drift = (portrait or {}).get("is_drifting_from_self")
                        _st = "DRIFTING from my self-model" if _drift else "consistent with my self-model"
                        surprise_str = f" Recent self-surprise {float(_ss):.2f} - {_st}."
            except Exception:
                _astra_silent_note('omega_bridge.OmegaBridge._inject_mirror_forecast', 2350)
            conf = getattr(sp, "confidence", 0.0)
            line = (
                f"[MIRROR SELF-MODEL] My action-stream predicts I will use: {top_str} "
                f"(confidence {conf:.0%}){narrative}.{surprise_str} "
                f"If these proportions surprise me, I should deliberately try a different verb this cycle."
            )
            self._insert_non_action_entry(state, line)
            log.debug(f"[MIRROR] self-portrait injected — top verb: {top[0][0]} ({top[0][1]:.0%})")
        except Exception as e:  # noqa: BLE001
            log.debug(f"mirror forecast injection skipped: {e}")

    # ---------------------------------------------------------------- directive injection
    def _inject_directive(self, state, step: int, handle) -> None:
        """
        Insert the chosen intervention's directive into project.json's history so
        the next Architect prompt sees it. Critically, we insert BEFORE the last
        actionable entry rather than appending — otherwise dream.py's
        `last_action_result = history[-1]` ends up being the directive text and
        the model never sees the actual STDOUT of the previous action in the
        prompt's "Last Action Result" slot. Chronological memory still shows it.
        """
        if not handle or not getattr(handle, "directive", None):
            return
        line = f"Step {step} [META DIRECTIVE]: {handle.arm} -> {handle.directive}"
        try:
            self._insert_non_action_entry(state, line)
        except Exception as e:  # noqa: BLE001
            log.debug(f"directive injection skipped: {e}")

    def _should_escalate(self, history: List[str], banned_verb: str) -> bool:
        """
        Decide whether to skip the single-verb override and escalate to closing
        the entire investigation class. Triggered when a verb-ban override has
        already been issued in the recent window AND the architect violated it.
        """
        # Look back through last ~10 entries.
        recent = [str(h) for h in history[-10:]]
        had_ban = False
        violations = 0
        for entry in recent:
            if "[CRITICAL OVERRIDE]" in entry and f"FORBIDDEN this cycle: {banned_verb}" in entry:
                had_ban = True
            elif "[REJECTED]" in entry:
                violations += 1
            elif had_ban:
                # If after the ban we see the banned verb as an actual emitted action,
                # that's a violation event for our purposes (the architect ignored it).
                m = re.search(r"Step \d+ \[([A-Z_]+)\]", entry)
                if m and m.group(1).upper() == banned_verb:
                    violations += 1
        return had_ban and violations >= 1

    def _inject_escalation_override(self, state, banned_verb: str, count: int,
                                     total_recent: int) -> None:
        """
        Hard escalation: close ALL investigation commands for the next 3 cycles
        and require an action or meta command. Lesson injection still applies.
        """
        # Skip if we just emitted an escalation in the last few entries.
        history = list((state.load_project() or {}).get("history") or [])
        for e in history[-3:]:
            if "[CRITICAL OVERRIDE / ESCALATED]" in str(e):
                return

        lesson_clause = ""
        if self.curator is not None:
            try:
                project = state.load_project()
                ctx = f"{project.get('title', '')} stuck escalation on {banned_verb}"
                relevant = self.curator.retrieve_relevant(ctx, n=1)
                if relevant:
                    lesson_clause = f" Relevant prior lesson: \"{relevant[0]}\""
            except Exception as e:  # noqa: BLE001
                log.debug(f"escalation lesson lookup skipped: {type(e).__name__}: {e}")

        coping_clause = ""
        if self.coping is not None:
            try:
                top = self.coping.suggest_for_current_state(n=1)
                if top:
                    coping_clause = f" Apply this coping strategy: {top[0].action_hint}"
            except Exception as e:  # noqa: BLE001
                log.debug(f"escalation coping suggestion skipped: {type(e).__name__}: {e}")

        step_num = int((state.load_project() or {}).get("step", 0))
        line = (
            f"Step {step_num} [CRITICAL OVERRIDE / ESCALATED]: I ignored a prior "
            f"single-verb ban on {banned_verb} ({count}×/{total_recent}). The "
            f"bridge is escalating: for the next 3 cycles, ALL investigation "
            f"commands are CLOSED — no READ, SEARCH, GREP, VIEW, LINT, "
            f"WORKSPACE, TIME, TEST, or RESEARCH. I may emit ONLY action "
            f"commands (WRITE, PATCH, RUN, PYTHON, FORGE, DEBUG, INSTALL, "
            f"DELETE, EXECUTE_TOOL) or meta commands (REFLECT, ENSHRINE, "
            f"DISTILL, CONCEIVE).{lesson_clause}{coping_clause} Pick the "
            f"smallest concrete WRITE or PATCH that advances the roadmap."
        )
        try:
            self._insert_non_action_entry(state, line)
            log.warn(f"ESCALATION: investigation class closed for 3 cycles "
                     f"(triggered by repeated {banned_verb}).")
        except Exception as e:  # noqa: BLE001
            log.debug(f"escalation injection skipped: {e}")

    _ESCALATION_RE = re.compile(
        r"\[CRITICAL OVERRIDE / ESCALATED\]", re.IGNORECASE
    )

    def _insert_non_action_entry(self, state, line: str) -> None:
        """
        Insert a META DIRECTIVE / CRITICAL OVERRIDE / STATE SNAPSHOT entry into
        history at position -1 (before the most recent actionable entry). This
        preserves history[-1] as the most recent real action so dream.py's
        last_action_result computation surfaces the action's STDOUT rather than
        our injection. If there's no prior history, we append normally.
        """
        project = state.load_project()
        history = list(project.get("history") or [])
        if not history:
            history.append(line)
        else:
            # Find the last actionable entry (skipping prior injections) and
            # insert our line immediately before it.
            last_action_idx = len(history) - 1
            for i in range(len(history) - 1, -1, -1):
                head_match = re.search(r"Step \d+ \[([A-Z_ ]+)\]", str(history[i]))
                if head_match:
                    head = head_match.group(1).upper().split("_")[0].split(" ")[0]
                    if head not in {"META", "CRITICAL", "SYSTEM", "STATE",
                                     "COGNITIVE", "PARSE", "REJECTED", "REPAIR"}:
                        last_action_idx = i
                        break
            history.insert(last_action_idx, line)
        state.save_project(history=history)

    # ---------------------------------------------------------------- state snapshot
    # ── Structured introspection log ──────────────────────────────────────────
    def _harvest_corpus_arc(self, handle, action_log, state) -> None:
        """Persist a successfully executed policy candidate with unverified claims.
        Critic advantage is execution surprise, not scientific certification.
        Experiment candidates require their exact run receipt. One-shot clears the stashed
        command so a cycle that ran NO architect command (preflight abort) does
        not re-harvest a stale one. Never raises."""
        try:
            import corpus as _corpus
        except Exception as _e:  # noqa: BLE001
            log.debug(f"[corpus] import skipped: {_e}")
            self._last_arc_command = ""
            return
        try:
            final_command = getattr(self, "_last_arc_command", "") or ""
            if not final_command.strip():
                return
            advantage = getattr(self.omega, "_last_advantage", None)
            reward = getattr(self.omega, "_last_reward", None)
            executed_result = getattr(self, "_last_arc_result", "") or ""
            if not executed_result.strip():
                return
            good = _corpus.is_curated(executed_result, advantage, "execution_succeeded")
            verdict = "execution_succeeded" if good else "unconfirmed"
            emitted = getattr(self, "_last_arc_emitted", "") or ""
            substituted = bool(emitted.strip() and emitted.strip() != final_command.strip())
            context = getattr(self, "_last_arc_context", "") or ""
            state_ctx = {}
            try:
                sit = getattr(handle, "situation", None)
                if sit is not None:
                    if os.environ.get("ASTRA_EVIDENCE_TRAIN", "0").strip() == "1":
                        import evidence_link as _et
                        _sit = _et.serialise_situation(sit)
                        if _sit:
                            state_ctx = {"situation": _sit}
                    else:
                        state_ctx = {"situation": str(sit)[:120]}
            except Exception:  # noqa: BLE001
                state_ctx = {}
            mode = ""
            try:
                mode = str(state.load_project().get("mode", "") or "")
            except Exception:  # noqa: BLE001
                mode = ""
            arc_id = _corpus.harvest_arc(
                context=context,
                final_command=final_command,
                outcome=executed_result,
                advantage=advantage,
                verdict=verdict,
                mode=mode,
                state=state_ctx,
                reward=reward,
                damaged=emitted if substituted else None,
                healed_by="omega_bridge" if substituted else "none",
                tags=["bridge_substituted"] if substituted else [],
                execution_receipt=getattr(self, "_last_arc_receipt", None),
                receipt_command_sha256=getattr(self, "_last_arc_receipt_command_sha256", ""),
            )
            if arc_id:
                _first = final_command.splitlines()[0] if final_command.splitlines() else final_command
                log.info(f"[corpus] harvested arc {arc_id[:8]} "
                         f"(adv={advantage}, cmd={_first[:50]!r}).")
        except Exception as _e:  # noqa: BLE001
            log.warning(f"[corpus] harvest hook suppressed: {_e}")
        finally:
            # one-shot: never re-harvest a stale command next cycle
            self._last_arc_command = ""
            self._last_arc_result = ""
            self._last_arc_emitted = ""
            self._last_arc_receipt = None
            self._last_arc_receipt_command_sha256 = ""

    def _write_introspection_log(self, handle, action_log: str, report, state,
                                 graded: bool = True) -> None:
        """Append one JSONL record per dream cycle to introspection_log.jsonl.

        graded=False writes an EVIDENCE-ONLY row: the outcome text, with every
        calibration field null. Used for a cycle that did something but produced
        no forecast to score, so pattern_aggregator can mine the failure while
        the critic and mirror statistics stay clean of rows that were never
        actually measured.

        Fields:
          ts               — Unix timestamp
          cycle            — monotonic cycle counter
          predicted_verb   — first verb in handle.directive (before the cycle ran)
          actual_verb      — first verb extracted from action_log (what actually ran)
          self_surprise    — SurpriseReport.magnitude (0=expected, 1=shocked)
          surprise_valence — SurpriseReport.valence   (-1=bad, +1=good)
          confidence       — prior confidence at prediction time
          mismatch         — raw semantic distance (pre-confidence weighting)
          baseline         — rolling expected-surprise EMA at cycle time
          concept          — active project title
          arm              — efficacy arm chosen for this cycle
        """
        import json as _json, time as _time, re as _re, os as _os

        try:
            # ── Extract predicted verb ─────────────────────────────────────────
            # Primary source: Mirror's count-based verb posterior (handle.self_prediction).
            # This is the genuine behavioural forecast — what verb did the Mirror expect
            # ASTRA to choose, based on past arm/situation patterns.  The old approach
            # (parsing handle.directive) extracted the JASPER directive tag (e.g.,
            # "CAPABILITY_GAP") which was always empty when no directive was active —
            # hence predicted_verb was "" in 191/191 introspection entries (audit E2).
            predicted_verb = ""
            if handle is not None:
                sp = getattr(handle, "self_prediction", None)
                if sp is not None:
                    predicted_verb = getattr(sp, "predicted_verb", "") or ""
                # Fallback: parse the efficacy arm directive text (weak signal, but
                # better than nothing when the Mirror hasn't warmed up yet).
                if not predicted_verb:
                    directive = getattr(handle, "directive", "") or ""
                    m = _re.match(r"([A-Z_]{2,})", directive.strip())
                    if m:
                        _tok = m.group(1)
                        # Exclude meta-tags like CAPABILITY_GAP, JASPER_DIRECTIVE etc.
                        if len(_tok) <= 20 and _tok not in {
                            "CAPABILITY_GAP", "JASPER_DIRECTIVE", "PRIORITY",
                            "SENTINEL_FILE", "SENTINEL_PACKAGE",
                        }:
                            predicted_verb = _tok

            # ── Extract actual verb from action_log ───────────────────────────
            # Vocabulary-constrained first (same extraction the Mirror learns from,
            # audit 2026-07-08 E-P3-1) so log-artifact tokens (STDERR/RESULT_REF/...)
            # can't masquerade as verbs; loose first-token match kept as fallback so
            # the log stays populated for out-of-vocabulary emissions.
            actual_verb = ""
            if action_log:
                try:
                    from mirror import SelfModel as _SM, _DEFAULT_VERBS as _KV
                    actual_verb = _SM.extract_verb(action_log, known=_KV)
                except Exception:  # noqa: BLE001
                    actual_verb = ""
                if not actual_verb:
                    m2 = _re.search(r"\b([A-Z_]{2,})\b", action_log)
                    if m2:
                        actual_verb = m2.group(1)

            # ── Extract report fields ──────────────────────────────────────────
            surprise    = round(float(getattr(report, "magnitude",  0.0)), 4) if report else None
            valence     = round(float(getattr(report, "valence",    0.0)), 4) if report else None
            confidence  = round(float(getattr(report, "confidence", 0.0)), 4) if report else None
            mismatch    = round(float(getattr(report, "mismatch",   0.0)), 4) if report else None
            baseline    = round(float(getattr(report, "baseline",   0.0)), 4) if report else None

            # ── Extract mirror self-surprise ──────────────────────────────────
            mirror_score = None
            try:
                sp = getattr(handle, "self_prediction", None) if handle else None
                if sp is not None:
                    mirror_score = round(float(getattr(sp, "confidence", 0.0)), 4)
            except Exception:  # noqa: BLE001
                _astra_silent_note('omega_bridge.OmegaBridge._write_introspection_log', 2638)

            # ── Concept + arm ─────────────────────────────────────────────────
            concept = ""
            try:
                concept = (state.load_project().get("title") or "").strip()
            except Exception:  # noqa: BLE001
                _astra_silent_note('omega_bridge.OmegaBridge._write_introspection_log', 2646)

            arm = getattr(handle, "arm", "") if handle else ""

            # Phase 2 (Run 46): the numeric critic's forecast + graded error.
            # These three fields are the acceptance evidence for the plan's
            # Phase 2 ("calibration beats baseline", "non-degeneracy"): a
            # multi-hour run's introspection log now carries every prediction
            # and every advantage, greppable offline.
            critic_expected = critic_advantage = None
            critic_snapshot = None
            try:
                _critic = getattr(self.omega, "critic", None)
                if _critic is not None:
                    critic_advantage = getattr(self.omega, "_last_advantage", None)
                    if critic_advantage is not None:
                        critic_advantage = round(float(critic_advantage), 4)
                        _lr = getattr(self.omega, "_last_reward", None)
                        if _lr is not None:
                            critic_expected = round(
                                float(_lr) - float(critic_advantage), 4)
                    critic_snapshot = _critic.snapshot()
            except Exception as _crit_il:  # noqa: BLE001
                log.warning(f"[CRITIC] introspection fields skipped: {_crit_il}")

            # pattern_aggregator._journal_blobs() mines each record for the
            # keys "stderr" / "traceback" / "error" / "detail" / "text". The
            # record used to carry none of them, so a record it DID read
            # yielded no blobs and propose() could not build an SI task. The
            # cycle's own result is the evidence: carry it under "error" when
            # it failed, and keep the full text under "text" either way so the
            # traceback splitter has something to work with.
            _al = str(action_log or "")
            _looks_failed = any(
                _m in _al for _m in (
                    "Traceback (most recent call last)", "ERROR:", "BLOCKED:",
                    "Error:", "error:", "FAILED", "Exception"))
            if not graded:
                # evidence only: nothing here may look like a measurement
                predicted_verb = actual_verb = ""
                surprise = valence = confidence = mismatch = None
                baseline = mirror_score = None
                critic_expected = critic_advantage = critic_snapshot = None
            record = {
                "ts":               _time.time(),
                "cycle":            self._cycle_count,
                "graded":           bool(graded),
                "text":             _al[:4000],
                "error":            _al[:4000] if _looks_failed else "",
                "predicted_verb":   predicted_verb,
                "actual_verb":      actual_verb,
                "self_surprise":    surprise,
                "surprise_valence": valence,
                "confidence":       confidence,
                "mismatch":         mismatch,
                "baseline":         baseline,
                "mirror_confidence": mirror_score,
                "concept":          concept,
                "arm":              arm,
                "critic_expected":  critic_expected,
                "critic_advantage": critic_advantage,
                "critic_calib":     critic_snapshot,
            }

            log_path = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)),
                                     "introspection_log.jsonl")
            with open(log_path, "a", encoding="utf-8") as _fh:
                _fh.write(_json.dumps(record) + "\n")

        except Exception as _il_err:  # noqa: BLE001
            # Not debug. This file is an evidence source two other organs
            # read, and it has been absent for entire runs with nothing
            # said. A silent skip here is indistinguishable from never
            # being called, and that ambiguity cost real diagnosis time.
            log.warning(
                "[OMEGA] introspection_log NOT written ({}): {}: {}".format(
                    "graded" if graded else "evidence-only",
                    type(_il_err).__name__, _il_err))

    def _inject_state_snapshot(self, state, action_log: str) -> None:
        """
        After an action whose output is unambiguously useful (a RUN/PYTHON with
        non-empty STDOUT), write a plain-English STATE SNAPSHOT entry into
        history. The 9B model keeps hallucinating "the script ran silently" when
        the STDOUT is buried in a long action_log; a short declarative summary
        is much harder to misread. Inserted before the last action so it doesn't
        bury the real result either.
        """
        if not action_log:
            return
        log_str = str(action_log)
        if "STDOUT:" not in log_str:
            return
        if "SUCCESS" not in log_str.upper():
            return
        # Extract a short, declarative snippet of the STDOUT.
        try:
            stdout = log_str.split("STDOUT:", 1)[1]
        except Exception:  # noqa: BLE001
            return
        # ASTRA_VERDICT_SAYS_CUT (cut_both.py; 0 = [:220] and an always-added "…" as before): whole output, no
        # "…"; cut output keeps head and tail in the same 221 chars and says how much (whole in the action log).
        _whole_out = " ".join(stdout.split())
        snippet = _whole_out[:220]
        _shown_out = (f"{snippet}…" if not __import__("cut_note").on()
                      else __import__("cut_both").fit(_whole_out, 221, "action log"))
        project = state.load_project()
        step_num = int(project.get("step", 0))
        line = (
            f"Step {step_num} [STATE SNAPSHOT]: Most recent execution PRODUCED "
            f"VISIBLE STDOUT (not silent). Output begins: '{_shown_out}'. "
            f"Execution reported success and was not silent. This output alone "
            f"does not verify that the script achieved its intended result; "
            f"check the actual output against the claim before RECORD or VERIFY."
        )
        try:
            self._insert_non_action_entry(state, line)
        except Exception as e:  # noqa: BLE001
            log.debug(f"state snapshot skipped: {e}")

    # ---------------------------------------------------------------- repair snapshot
    def _inject_repair_snapshot(self, state, action_log: str) -> None:
        """Persist a concise repair target after actionable runtime failures."""
        if not action_log:
            return
        # When an experiment is DOWNGRADED (retired), remove any lingering
        # [REPAIR TARGET] entries for it from history so the DEBUG nudge
        # stops firing at a dead instrument.
        # Live 2026-06-20: exp_functional_fit_optimization was DOWNGRADED but
        # the snapshot persisted, steering the Architect toward DEBUG/PATCH on
        # a retired experiment for 4+ subsequent cycles.
        _command = str(getattr(self, "_last_arc_command", "") or "").strip()
        _result = str(getattr(self, "_last_arc_result", "") or "").strip()
        _native_downgrade = re.match(r"EXPERIMENT DOWNGRADED:\s*'([^']+)'", _result)
        _retired_name = ""
        if _native_downgrade and _command.partition(":")[0].upper() in {"EXPERIMENT", "DOWNGRADE_EXPERIMENT"}:
            from behavior_guards import exp_key
            requested = _command.partition(":")[2].partition("|")[0].strip().split("@", 1)[0]
            if exp_key(requested) == exp_key(_native_downgrade.group(1)):
                _retired_name = _native_downgrade.group(1)
        if _retired_name:
            # Extract the experiment name directly from the downgrade message.
            # The old approach (passing only action_log to _active_repair_target)
            # always returned None because the downgrade message contains no
            # [REPAIR TARGET] tag — so fname was always "" and cleanup never ran.
            # Fix: parse the name from "EXPERIMENT DOWNGRADED: '<name>'" then
            # reconstruct the filename the [REPAIR TARGET] entry would have used.
            _dg_match = _native_downgrade
            if _dg_match:
                _dg_name = _dg_match.group(1).strip()
                # Normalise to the exp_<name>.py form used in [REPAIR TARGET] entries.
                if not _dg_name.startswith("exp_"):
                    _dg_name = f"exp_{_dg_name}"
                fname = _dg_name if _dg_name.endswith(".py") else f"{_dg_name}.py"
            else:
                # Fallback: old path (still broken, but harmless to keep).
                downgrade_target = self._active_repair_target(
                    [str(action_log)], lookback=1)
                fname = (downgrade_target or {}).get("filename") or ""
            if fname:
                try:
                    project = state.load_project()
                    history = list(project.get("history") or [])
                    cleaned = [
                        e for e in history
                        if not ("[REPAIR TARGET]" in str(e) and fname in str(e))
                    ]
                    if len(cleaned) < len(history):
                        state.save_project(
                            project["title"], project.get("step", 0),
                            cleaned, project.get("active", True))
                        log.debug(f"Repair snapshot cleared for retired '{fname}'.")
                except Exception as _e:  # noqa: BLE001
                    log.debug(f"repair snapshot clear skipped: {_e}")
            return   # never add a new snapshot on downgrade
        # Missing / archive-only: teach FORGE, do NOT open REPAIR TARGET (live
        # 19:02 phantom DEBUG cascade walking the latch across ghost names).
        _log_s = str(action_log)
        try:
            import behavior_guards as _bg_miss
            _is_miss = _bg_miss.is_missing_code_surface(_log_s)
        except Exception:
            _u = _log_s.upper()
            _is_miss = (
                "NOT FOUND IN HER CODE SURFACE" in _u
                or "NOT FOUND IN HER ACTIVE CODE SURFACE" in _u
                or "ARCHIVE-ONLY MATCHES" in _u
            )
        if _is_miss:
            try:
                project = state.load_project()
                history = list(project.get("history") or [])
                step_num = int(project.get("step", 0))
                fname = self._extract_repair_filename(_log_s) or "exp_missing.py"
                try:
                    import behavior_guards as _bg_fh
                    hint = _bg_fh.missing_surface_forge_hint(fname)
                except Exception:
                    hint = (
                        f" FORGE paper/experiments/{fname} — do not DEBUG archive ghosts."
                    )
                if not any("[FORGE TARGET]" in str(e) and fname in str(e)
                           for e in history[-4:]):
                    line = (
                        f"Step {step_num} [FORGE TARGET]: '{fname}' is missing from "
                        f"the live workspace (archive-only or never written).{hint}"
                    )
                    self._insert_non_action_entry(state, line)
                    log.warn(f"Forge target (missing surface): {fname}")
            except Exception as _me:
                log.debug(f"missing-surface forge hint skipped: {_me}")
            return
        # Timeout path: teach simplify, do NOT open a PATCH repair latch
        # ASTRA_TIMEOUT_FROM_RUN: 1 = only a runner's own timeout line counts
        # (behavior_guards.run_timed_out); unset/0 = the old word match.
        if (__import__("behavior_guards").run_timed_out(_log_s) if _timeout_from_run_on()
                else ("timed out" in _log_s.lower() or "timeout" in _log_s.lower())):
            try:
                project = state.load_project()
                history = list(project.get("history") or [])
                step_num = int(project.get("step", 0))
                fname = self._extract_repair_filename(_log_s) or "the experiment"
                try:
                    import behavior_guards as _bg_to
                    hint = _bg_to.timeout_simplify_hint(fname)
                except Exception:
                    hint = (
                        " SIMPLIFY: run timed out — reduce n / simplify; "
                        "do not PATCH a clean timeout."
                    )
                if not any("[SIMPLIFY TARGET]" in str(e) for e in history[-3:]):
                    line = (
                        f"Step {step_num} [SIMPLIFY TARGET]: Run exceeded budget "
                        f"for '{fname}'.{hint}"
                    )
                    self._insert_non_action_entry(state, line)
                    log.warn(f"Simplify target (timeout): {fname}")
            except Exception as _te:
                log.debug(f"timeout simplify skipped: {_te}")
            return
        target = self._active_repair_target([str(action_log)], lookback=1)
        if target is None:
            return
        try:
            project = state.load_project()
            history = list(project.get("history") or [])
            filename = target.get("filename") or ""
            try:
                import behavior_guards as _bg_fn
                if not _bg_fn.is_real_repair_filename(filename):
                    log.debug("repair snapshot skipped: ghost filename")
                    return
            except Exception:
                if not filename or "failing script" in filename.lower():
                    return
            # Defend: missing surface must never become REPAIR TARGET.
            try:
                import behavior_guards as _bg_ms3
                _miss2 = _bg_ms3.is_missing_code_surface(action_log)
            except Exception:
                _miss2 = "NOT FOUND" in str(action_log).upper() and "CODE SURFACE" in str(action_log).upper()
            if filename and _miss2:
                log.warning(
                    f"[REPAIR] Skipping repair snapshot for '{filename}' "
                    f"— not found in active workspace; use FORGE to recreate it."
                )
                return
            if any(
                "[REPAIR TARGET]" in str(entry) and filename in str(entry)
                for entry in history[-4:]
            ):
                return
            step_num = int(project.get("step", 0))
            exception = target.get("exception") or "see DEBUG OUTPUT / traceback"
            source = target.get("source") or "see failing traceback line"
            # Behaviour fix #2: ImportError -> force inventory of astra_tools
            try:
                import behavior_guards as _bg_rep
                _inv = _bg_rep.import_error_inventory_hint(filename, exception)
            except Exception:
                _inv = ""
            if not _inv and (
                "ImportError" in str(exception)
                or "ModuleNotFoundError" in str(exception)
                or "cannot import name" in str(exception)
            ):
                _inv = (
                    " BLOCKER: import/symbol failure — inventory first: "
                    "READ: astra_tools then GREP: def | astra_tools before PATCH."
                )
            line = (
                f"Step {step_num} [REPAIR TARGET]: Runtime failure produced an "
                f"actionable traceback for '{filename}'. Exception: {exception}. "
                f"Failing source: {source}. Next move: DEBUG: {filename} if the "
                f"debug analysis is not already visible; otherwise make ONE "
                f"targeted PATCH using the exact old failing line, or RECORD a "
                f"limitation if the experiment reaches its failure budget. Do not "
                f"wander, rotate projects, or re-read unrelated files until this "
                f"repair target is resolved."
                f"{_inv}"
            )
            self._insert_non_action_entry(state, line)
            log.warn(f"Repair target snapshot: {filename} -> {exception}")
        except Exception as e:  # noqa: BLE001
            log.debug(f"repair snapshot skipped: {type(e).__name__}: {e}")

    # ---------------------------------------------------------------- read snapshot
    def _inject_read_snapshot(self, state, action_log: str) -> None:
        """
        Same pattern as `_inject_state_snapshot` but for READ.

        Why it exists: the Architect frequently emits READ → READ → READ on
        the same file because the underlying mechanism is fragile. Each cycle
        only `last_action_result` shows the file content prominently — and
        that slot moves on as soon as the next action runs. Two cycles later
        I's looking at a WRITE result and concludes "I haven't yet examined
        the file." So I Read again.

        Fix: write a stable `[STATE SNAPSHOT]` entry that contains the
        filename, the line/byte counts, and the actual content (capped). It
        sits in history. Even when `last_action_result` has long moved on,
        the snapshot remains in the recent-history block fully included in
        my prompt, so I can scan back and see "oh — I read foo.py on
        Step N, here's what it says, no need to re-READ."

        Conservative caps (~200 lines / ~6000 chars) keep the prompt-cost
        bounded; for truly huge files the snapshot says how much was clipped
        so I can decide whether to READ a slice.
        """
        if not action_log:
            return
        log_str = str(action_log)
        # Only fire on READ-class actions (READ today; GREP could plausibly
        # qualify but its output shape is different so we keep this narrow).
        if "[READ]" not in log_str:
            return
        if "SUCCESS" not in log_str.upper():
            return
        if "File Contents:" not in log_str:
            return

        # Extract filename — the entry looks like
        #   "Step N [READ]: READ: foo.py -> SUCCESS. File Contents:\n<body>"
        filename = "(unknown)"
        try:
            cmd_part = log_str.split("->", 1)[0]
            if "[READ]:" in cmd_part:
                command_text = cmd_part.split("[READ]:", 1)[1].strip()
            else:
                command_text = cmd_part
            for segment in split_command_chain(command_text):
                if segment.lstrip().upper().startswith("READ:"):
                    filename = segment.split(":", 1)[1].strip()
                    filename = filename.split("|", 1)[0].strip().strip("\"'`")
                    break
        except Exception:  # noqa: BLE001
            _astra_silent_note('omega_bridge.OmegaBridge._inject_read_snapshot', 2995)

        # Extract content after "File Contents:".
        try:
            content = log_str.split("File Contents:", 1)[1].lstrip("\n").rstrip()
        except Exception:  # noqa: BLE001
            return
        if not content.strip():
            return

        line_count = content.count("\n") + 1
        byte_count = len(content.encode("utf-8"))

        MAX_LINES = 200
        MAX_CHARS = 6000
        lines = content.splitlines()
        if len(lines) > MAX_LINES:
            snippet = "\n".join(lines[:MAX_LINES])
            snippet += (f"\n... (file continues for "
                        f"{len(lines) - MAX_LINES} more line(s); use READ "
                        f"with a line range if I need them)")
        else:
            snippet = content
        if len(snippet) > MAX_CHARS:
            snippet = (snippet[:MAX_CHARS]
                       + f"... (snapshot capped at {MAX_CHARS} chars)")

        project = state.load_project()
        step_num = int(project.get("step", 0))
        line = (
            f"Step {step_num} [STATE SNAPSHOT]: I just READ '{filename}' "
            f"(file is {line_count} line(s), {byte_count} byte(s)). I DO "
            f"NOT need to READ it again unless the file changes — its "
            f"content is stable and is reproduced here:\n{snippet}"
        )
        try:
            self._insert_non_action_entry(state, line)
            log.info(f"READ snapshot: {filename} ({line_count} lines, "
                     f"{byte_count} bytes) recorded for stable recall.")
        except Exception as e:  # noqa: BLE001
            log.debug(f"read snapshot skipped: {e}")

    # ---------------------------------------------------------------- counterfactual
    def _rehearse_safely(self) -> None:
        """Imagine a few alternatives for the current decision point. Off-thread, safe."""
        try:
            project = self.sub.brain.state.load_project()
            history = list(project.get("history") or [])
            if hasattr(self.cf, "imagine_from"):
                dreamt = self.cf.imagine_from(project, history)
                if dreamt:
                    log.info(f"Counterfactual: rehearsed {len(dreamt)} alternative(s).")
            else:
                log.debug("CounterfactualDreamer.imagine_from not found — skipped.")
        except Exception as e:  # noqa: BLE001
            log.warn(f"counterfactual rehearsal failed: {e}")


# -------------------------------------------------------------------------------------
# One-liner activation, mirroring Omega.attach()'s ergonomics.
# -------------------------------------------------------------------------------------

def activate(
    *,
    subconscious,
    omega,
    loom=None,
    counterfactual=None,
    curator=None,
    coping=None,
    loom_period_cycles: int = 4,
    counterfactual_period_cycles: int = 6,
) -> OmegaBridge:
    """
    Construct and activate the bridge. Returns the bridge object so the caller can
    deactivate() it later if desired (e.g. for tests or a clean shutdown).
    """
    bridge = OmegaBridge(
        subconscious=subconscious,
        omega=omega,
        loom=loom,
        counterfactual=counterfactual,
        curator=curator,
        coping=coping,
        loom_period_cycles=loom_period_cycles,
        counterfactual_period_cycles=counterfactual_period_cycles,
    )
    bridge.activate()
    return bridge


__all__ = ["OmegaBridge", "activate"]
