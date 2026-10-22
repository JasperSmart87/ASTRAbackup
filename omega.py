"""
omega.py — The v3-Ω integration facade.  ★ ONE OBJECT, TWO CALLS ★

oracle.py / calibration.py / efficacy.py are the organs. This module is the nervous
system that connects them to Astra's existing body with the smallest possible incision.

It exists so that wiring v3-Ω into a running build is not a scatter of edits across
dream.py, brain.py and app.py, but:

    1.  ONE construction line in app.py:
            omega = Omega.attach(brain, subconscious, affect=affect)

    2.  TWO calls bracketing the command in dream._advance_project():
            cyc = omega.begin_cycle(is_stuck=..., recent_steps=..., error_count=...,
                                    situation_text=...)
            # ... inject cyc.directive into the Architect prompt, run the command ...
            report = omega.end_cycle(cyc, action_log, step_advanced=(new_step > old_step))

Everything the spec describes as "the currency flowing outward" — the affect nudge, the
salience multiplier, the efficacy reward, the regime/exploration read-outs — is performed
or exposed here, so the call sites stay clean and the policy lives in one place.

The facade is defensive by construction (mirroring the v2 "graceful no-op" ethos): if
affect is None, mood updates are skipped; if a sub-call raises, the cognitive loop is
never broken — a failed Oracle degrades to "no surprise recorded", not a crash.

Pure orchestration: no new external dependencies. query_lm is taken from the Brain, so
Section-4's "Brain is the sole LLM client" invariant is preserved.
"""

from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass
from typing import Any, List, Optional

from oracle import PredictiveOracle, Prediction, SurpriseReport, OracleConfig
from calibration import BeliefBook, CalibrationConfig, SourceLedger
from efficacy import EfficacyPolicy, EfficacyConfig, Situation
from values import ValueEmergenceEngine


def _action_succeeded(action_log: str) -> bool:
    """Read the executor's outcome receipt before interpreting legacy text.

    dream._advance_project appends format_outcome_for_prompt's explicit
    success/not-success field to history. A tool's prose, echoed command or
    an earlier successful chain step must not override that receipt.
    """
    text = str(action_log or "").strip()
    if "[OUTCOME]:" in text:
        receipts = re.findall(
            r"(?m)^\s*\[OUTCOME\]:\s*[A-Z_]+\s*\((success|not-success);",
            text,
        )
        return bool(receipts and receipts[-1] == "success")
    upper = text.upper()
    if "[CHAIN HALTED" in upper or re.search(r"\[CHAIN[^\]]*FAILURE\]", upper):
        return False
    # Legacy chain logs preserve each tool's status prefix after the arrow.
    statuses = re.findall(r"(?m)^\s*[→]\s*(SUCCESS|ERROR|CRITICAL|ABORTED|BLOCKED|FAILED)\b", upper)
    if statuses:
        return all(status == "SUCCESS" for status in statuses)
    # Legacy project history wraps the actual return value in Step/verb text.
    text = re.sub(r"^Step\s+\d+\s+\[[^\]]+\]:[^\n]*?\s->\s*", "", text)
    return bool(re.match(r"^(?:SUCCESS|PASS)\s*[:.]", text, flags=re.IGNORECASE))

# Mirror: the self-prediction organ — sibling currency to Oracle. Best-effort import so
# a missing/broken mirror.py degrades to "facade without self-model", never blocks boot.
try:
    from mirror import SelfModel, SelfModelConfig, SelfPrediction, SelfSurpriseReport  # type: ignore
except Exception:  # noqa: BLE001
    SelfModel = None  # type: ignore[assignment]
    SelfModelConfig = None  # type: ignore[assignment]
    SelfPrediction = None  # type: ignore[assignment]
    SelfSurpriseReport = None  # type: ignore[assignment]


try:  # prefer the v3 logger, fall back so the facade runs standalone / under test
    from log import get_logger  # type: ignore

    log = get_logger("OMEGA")
except Exception:  # noqa: BLE001
    import logging

    logging.basicConfig(level=logging.INFO, format="[%(name)s] %(message)s")
    log = logging.getLogger("OMEGA")
    if not hasattr(log, "warn"):
        log.warn = log.warning  # type: ignore[attr-defined,method-assign]


@dataclass
class CycleHandle:
    """Opaque token returned by begin_cycle() and handed back to end_cycle()."""
    cycle_id: str
    situation: Situation
    arm: str
    directive: str
    prediction: Prediction
    # MIRROR: the self-prediction made BEFORE the cycle runs. Optional so a missing/
    # broken mirror.py doesn't change the existing field contract for callers.
    self_prediction: Optional[Any] = None


class Omega:
    """The single coordination object for everything v3-Ω adds."""

    # Loop-closure tuning (internal state biasing perception + motivation):
    _VALUE_AFFECT_GAIN = 0.5    # EDGE 2: value-relevant outcomes move mood up to ~1.5x harder
    _VALUE_REWARD_CAP = 0.12    # EDGE 4: max intrinsic reward bonus for acting on a value
    _SELF_TRUST_STEP = 0.5      # EDGE 3: per-consolidation self-trust nudge once identity settles

    def __init__(
        self,
        query_lm,
        affect: Optional[Any] = None,
        *,
        oracle_cfg: Optional[OracleConfig] = None,
        calibration_cfg: Optional[CalibrationConfig] = None,
        efficacy_cfg: Optional[EfficacyConfig] = None,
        source_ledger_path: Optional[str] = None,
        values_state_path: Optional[str] = None,
        mirror_state_path: Optional[str] = None,
        seed_heuristics: bool = True,
    ):
        self.oracle = PredictiveOracle(query_lm=query_lm, cfg=oracle_cfg)
        # Two-level trust (A3): the BeliefBook scales each piece of evidence by the
        # learned reliability of its SOURCE class (web/user/self/tool/system), so a
        # claim from a distrusted source moves a belief less. Constructed here and
        # handed to the BeliefBook; both persist independently.
        self.source_ledger = SourceLedger(
            state_path=source_ledger_path or "source_trust.json"
        )
        self.beliefs = BeliefBook(cfg=calibration_cfg, source_ledger=self.source_ledger)
        self.efficacy = EfficacyPolicy(cfg=efficacy_cfg)
        # C1: values that emerge from lived reward. Best-effort — if construction
        # fails, the rest of Omega is unaffected (values are enrichment, not spine).
        try:
            import os as _os
            try:
                _ice_cycles = int(_os.environ.get("ASTRA_VALUE_ICE_CYCLES", "12"))
            except Exception:  # noqa: BLE001
                _ice_cycles = 12
            self.values = ValueEmergenceEngine(
                state_path=values_state_path or "values.json",
                ice_cycles=_ice_cycles,
            )
        except Exception as e:  # noqa: BLE001
            self.values = None
            log.warn(f"ValueEmergenceEngine unavailable: {e}")
        # MAGNUM OPUS: the Mirror — Astra's self-prediction organ. Sibling to Oracle.
        # Best-effort like values; absence is degradation, not failure.
        self.mirror = None
        if SelfModel is not None and SelfModelConfig is not None:
            try:
                # Use the efficacy module's INTERVENTIONS as the canonical arm vocabulary,
                # so the Mirror predicts over exactly the same arms the bandit chooses from.
                from efficacy import INTERVENTIONS as _ARM_NAMES  # type: ignore
                self.mirror = SelfModel(
                    cfg=SelfModelConfig(state_path=mirror_state_path or "mirror_state.json"),
                    arm_names=_ARM_NAMES,
                )
            except Exception as e:  # noqa: BLE001
                self.mirror = None
                log.warn(f"SelfModel (Mirror) unavailable: {e}")
        self.affect = affect
        self._last_reward = None
        self._last_value_relevance = 0.0
        # Run 46 / Phase 2: the NUMERIC critic. Best-effort like values/mirror;
        # absence is degradation, not failure -- but always say WHY it's absent.
        self.critic = None
        self._last_advantage = None
        try:
            from critic import TableCritic
            self.critic = TableCritic(state_path="critic_state.json")
        except Exception as e:  # noqa: BLE001
            log.warn(f"[CRITIC] unavailable -- advantage signal will be None "
                     f"all run, Phase 3 gating inert: {e}")
        if seed_heuristics:
            # Warm-start the bandit so day-one behaviour matches the v2 reasoner.
            try:
                self.efficacy.seed_from_heuristics()
            except Exception as e:  # noqa: BLE001
                log.warn(f"heuristic seed skipped: {e}")
        # FIX D: after warm-start / load, soft-reset RESEARCH/SEARCH critic means
        # so they do not start already dominating EXPERIMENT (search loophole).
        try:
            import novelty_reward as _nov_sr
            _marker = ".search_soft_reset_v1"
            if self.critic is not None and not os.path.isfile(_marker):
                _cells = getattr(self.critic, "cells", None)
                if _cells is None and hasattr(self.critic, "_cells"):
                    _cells = self.critic._cells
                # TableCritic stores in self.state["cells"] or similar
                _st = getattr(self.critic, "state", None)
                if isinstance(_st, dict):
                    _cells = _st.get("cells") or _cells
                if isinstance(_cells, dict):
                    nc = _nov_sr.soft_reset_critic_verbs(_cells, target_mean=0.34)
                    if nc and hasattr(self.critic, "_persist"):
                        try:
                            self.critic._persist()
                        except Exception:  # noqa: BLE001
                            pass
                    elif nc and hasattr(self.critic, "save"):
                        try:
                            self.critic.save()
                        except Exception:  # noqa: BLE001
                            pass
                    if nc:
                        log.info(
                            f"[NOVELTY] post-warm-start soft-reset {nc} "
                            f"RESEARCH/SEARCH critic cells (search loophole)"
                        )
                try:
                    with open(_marker, "w", encoding="utf-8") as _mf:
                        _mf.write("search soft-reset v1\n")
                except OSError as _mark_e:
                    log.debug(
                        "[NOVELTY] could not write the soft-reset marker; the "
                        f"reset will simply run again next attach: {_mark_e}"
                    )
        except Exception as _sre:  # noqa: BLE001
            log.debug(f"[NOVELTY] search soft-reset skipped: {_sre}")
        log.info("v3-Ω attached: oracle + beliefs + efficacy online.")

    # ── construction helper, mirroring app.py's late-binding pattern ──────────────
    @classmethod
    def attach(cls, brain, subconscious=None, affect=None, **kwargs) -> "Omega":
        """
        Build the facade from a fully-wired Brain and late-bind it, exactly like
        `brain.jurist = Jurist(brain)` in v2's app.py. Returns the Omega instance and
        also hangs it off brain/subconscious so existing methods can reach it via self.
        """
        omega = cls(query_lm=brain.query_lm, affect=affect, **kwargs)
        brain.omega = omega
        if subconscious is not None:
            subconscious.omega = omega
        return omega

    # ── HOOK A (part 1): open a cognitive cycle ───────────────────────────────────
    def begin_cycle(
        self,
        *,
        is_stuck: bool,
        recent_steps: List[int],
        error_count: int,
        situation_text: str,
        ask_llm: bool = True,
        idle: bool = False,
    ) -> CycleHandle:
        """
        Choose an intervention (Thompson sampling) and commit a prediction, BEFORE the
        Architect command runs. Returns a handle to pass to end_cycle().

        idle=True means the caller already knows no Architect command can run
        this cycle (tether: no directed project, no directive, no SI task).
        Then there is no intervention to choose and nothing to forecast:
        arm/directive stay None, the oracle takes the cheap no-LM path, and
        the mirror commits no self-prediction. critic.set_context still runs
        -- curiosity EXPERIMENTs execute on idle cycles and are graded.
        """
        regime = self.oracle.regime()
        situation = Situation.from_signals(is_stuck, recent_steps, error_count, regime)
        cycle_id = f"cyc-{time.time():.6f}"
        # Phase 2: hand the critic this cycle's context key so the executor
        # can forecast the command that actually runs (dream_exec calls
        # critic.note_command with the post-sanitizer, post-fallback verb).
        if self.critic is not None:
            try:
                self.critic.set_context(situation.key())
            except Exception as e:  # noqa: BLE001
                log.warn(f"[CRITIC] set_context failed (no forecast this "
                         f"cycle): {e}")

        if idle:
            # No command can run: choosing an arm would only mint a pending
            # credit that can never resolve (live 2026-08-08/09: 3,854 of
            # them, all in one frozen context).
            arm, directive = None, None
        else:
            try:
                arm = self.efficacy.choose(situation, cycle_id=cycle_id)
                directive = self.efficacy.directive_text(arm)
            except Exception as e:  # noqa: BLE001
                log.warn(f"efficacy.choose failed, default directive: {e}")
                arm, directive = "PUSH_FORWARD", self.efficacy.directive_text("PUSH_FORWARD")

        try:
            prediction = self.oracle.predict(cycle_id, situation_text,
                                             ask_llm=(ask_llm and not idle))
        except Exception as e:  # noqa: BLE001
            log.warn(f"oracle.predict failed, neutral forecast: {e}")
            prediction = Prediction(context_key=cycle_id, expectation="(no forecast)", confidence=0.5)

        # MIRROR: commit a self-prediction BEFORE the action runs. Sibling discipline to
        # the Oracle: the agent must predict what I will do, not just what will happen.
        self_pred = None
        if self.mirror is not None and not idle:
            try:
                self_pred = self.mirror.predict_self(
                    cycle_id,
                    situation={
                        "is_stuck": bool(is_stuck),
                        "error_count": int(error_count),
                        "regime": regime,
                    },
                )
            except Exception as e:  # noqa: BLE001
                log.warn(f"mirror.predict_self failed, no self-forecast: {e}")
                self_pred = None

        return CycleHandle(cycle_id, situation, arm, directive, prediction,
                           self_prediction=self_pred)

    # ── HOOK A (part 1.5): grade a real outcome from an autonomous path ───────────
    def grade_autonomous(self, outcome_text: str) -> Optional[float]:
        """Grade a command outcome from an autonomous (non-Architect) path --
        my curiosity EXPERIMENTs. The critic committed a per-command
        forecast via note_command when the command executed; resolving it
        here is what feeds coping's advantage gate. The oracle is NOT
        reconciled: its forecast (if any) was about an Architect command
        that never ran, and stays void. Live 2026-08-08/09: none of the
        day's 4 real outcomes were graded; the whole learning stack starved
        in unison."""
        good = _action_succeeded(outcome_text)
        base = 1.0 if good else 0.0
        advantage = None
        if self.critic is not None:
            try:
                advantage = self.critic.resolve_pending(base)
            except Exception as e:  # noqa: BLE001
                log.warn(f"[CRITIC] autonomous resolve failed: {e}")
        self._last_advantage = advantage
        return advantage

    # ── HOOK A (part 2): close the cycle once the command has run ──────────────────
    def end_cycle(
        self,
        handle: CycleHandle,
        action_log: str,
        *,
        step_advanced: bool,
        concept: Optional[str] = None,
    ) -> Optional[SurpriseReport]:
        """
        Reconcile prediction vs. outcome, push the derived mood nudge, and reward the
        intervention. Returns the SurpriseReport (or None if reconciliation failed).
        Callers can use the report's salience_multiplier() on any memory they write.
        """
        good = _action_succeeded(action_log)
        try:
            report = self.oracle.reconcile(handle.prediction, action_log, outcome_is_good=good)
        except Exception as e:  # noqa: BLE001
            log.warn(f"oracle.reconcile failed: {e}")
            return None

        # Tributary 1 — derived mood (no hand-labelled register_* needed).
        relevance = 0.0
        if concept and self.values is not None:
            try:
                relevance = float(self.values.relevance(concept))
            except Exception:  # noqa: BLE001
                relevance = 0.0
        self._last_value_relevance = relevance
        if self.affect is not None:
            try:
                nudge = report.affect_nudge()
                if relevance > 0:
                    gain = 1.0 + self._VALUE_AFFECT_GAIN * relevance
                    nudge = {k: (v * gain if isinstance(v, (int, float)) else v)
                             for k, v in nudge.items()}
                self.affect.nudge(**nudge)
            except Exception as e:  # noqa: BLE001
                log.warn(f"affect.nudge failed: {e}")

        # Tributary 5 — teach the policy from what actually happened.
        try:
            base = self.efficacy.shape_reward(self.oracle.surprise_drop(), step_advanced)
            bonus = self._VALUE_REWARD_CAP * relevance     # EDGE 4: intrinsic value bonus
            eff_reward = max(0.0, min(1.0, base + bonus))
            # Phase 2: grade the critic's forecast against ground truth (the
            # REAL base reward, same signal values reinforce on -- never the
            # value-shaped one). advantage = actual - expected. Phase 3 feeds
            # this into the policy update below and into lesson gating.
            advantage = None
            if self.critic is not None:
                try:
                    # THE CRISP OUTCOME, not the shaped reward. `good` is two
                    # lines up: whether the command actually worked, read off
                    # the action log. Measured 2026-09-06, replaying this very
                    # algorithm over her 3,176 logged forecasts: on the shaped
                    # reward its mean absolute error is 0.4867 against 0.4808
                    # for guessing the average, so it LOSES to a constant; on
                    # the binary outcome the same code scores 0.2275 and beats
                    # the constant by 0.119. Its cells differ by 0.05 on the
                    # reward and the noise inside them is 0.5, so there was
                    # never anything there to learn.
                    #
                    # advantage now means "this worked more often than expected
                    # here", not "this earned more than expected". The bandit
                    # still reinforces on eff_reward below; only the advantage
                    # term changes.
                    _actual = 1.0 if good else 0.0
                    # ASTRA_REAPPRAISE_STATUS_GRADE (Wren, 22 Oct 2026): a status check that found nothing
                    # new since the previous check is neither rewarded nor punished -- the critic skips it
                    # (resolve_pending(None) logs "resolve skipped"). Off = the old 1.0/0.0.
                    try:
                        import reappraise as _rp  # noqa: PLC0415
                        if _rp.ungraded_status(action_log):
                            _actual = None
                            log.info("[REAPPRAISE] status check left ungraded: nothing new since the previous check")
                    except Exception:  # noqa: BLE001
                        pass
                    advantage = self.critic.resolve_pending(_actual)
                except Exception as e:  # noqa: BLE001
                    log.warn(f"[CRITIC] resolve failed (no advantage this "
                             f"cycle -- policy falls back to raw reward): {e}")
            self._last_advantage = advantage
            if handle.arm:
                self.efficacy.update(handle.situation, handle.arm, eff_reward,
                                     advantage=advantage)
            # GOVERNOR: the value-congruence bonus feeds the POLICY only. Values still
            # reinforce on the REAL outcome (base) via note_value_signal, so the
            # value->reward->value loop stays grounded in reality and cannot wirehead.
            self._last_reward = base
        except Exception as e:  # noqa: BLE001
            log.warn(f"efficacy.update failed: {e}")
            base = 0.5

        # MIRROR: reconcile the self-prediction against what I actually did. Updates
        # the count-based action posterior + behavioral tendencies as a side effect.
        # Reward is the REAL base (the same signal values reinforce on), not the
        # value-shaped effective reward — the self-model learns about the world I
        # actually faces, not the policy's view of it.
        if self.mirror is not None and getattr(handle, "self_prediction", None) is not None:
            try:
                self.mirror.reconcile_self(
                    handle.self_prediction,
                    actual_arm=handle.arm,
                    actual_reward=float(base if base is not None else 0.5),
                    action_log=action_log,
                    situation={
                        "is_stuck": bool(getattr(handle.situation, "stuck", False)),
                        "regime": getattr(handle.situation, "regime", "nominal"),
                    },
                )
            except Exception as e:  # noqa: BLE001
                log.warn(f"mirror.reconcile_self failed: {e}")

        return report

    def note_value_signal(self, concept: str, reward: Optional[float] = None,
                          source: Optional[str] = None) -> None:
        """C1: fold a rewarded experience into the value engine. `concept` is what the
        cycle was about (e.g. the active project title); `reward` defaults to the last
        cycle's shaped reward. Source trust (A3) scales the step when available. After
        reinforcing, runs the CORE-promotion handshake for any eligible value.
        Best-effort; never raises into the cognitive loop."""
        if self.values is None or not concept:
            return
        try:
            r = self._last_reward if reward is None else reward
            if r is None:
                return
            weight = 1.0
            if source is not None and getattr(self, "source_ledger", None) is not None:
                try:
                    weight = self.source_ledger.weight_for(source)
                except Exception:  # noqa: BLE001
                    weight = 1.0
            self.values.reinforce(concept, r, weight=weight)
            # CORE handshake: a value that has held STRONG long enough is offered up;
            # approval is deliberately conservative (must be genuinely strong).
            for key in self.values.core_candidates():
                self.values.promote_core(key, approved=True)
        except Exception as e:  # noqa: BLE001
            log.debug(f"note_value_signal skipped: {type(e).__name__}: {e}")

    # ── HOOK B helper — salience for a memory about to be written ──────────────────
    def reinforce_self_trust(self, stable: bool) -> None:
        """EDGE 3: once my identity has settled, I earn the right to trust my own
        findings a little more - nudge the 'self' source class upward. Called on the
        consolidation cadence, floored by the SourceLedger so it can never crowd out
        reality; a no-op while I am still drifting."""
        if not stable or getattr(self, "source_ledger", None) is None:
            return
        try:
            self.source_ledger.observe_outcome("self", True, weight=self._SELF_TRUST_STEP)
        except Exception as e:  # noqa: BLE001
            log.debug(f"reinforce_self_trust skipped: {type(e).__name__}: {e}")

    @staticmethod
    def salience_for(report: Optional[SurpriseReport], base: float = 1.0) -> float:
        """vessel.add_memory(..., salience=omega.salience_for(report))."""
        if report is None:
            return base
        return round(base * report.salience_multiplier(), 4)

    # ── HOOK C — fold a Jurist verdict into the calibrated belief ledger ───────────
    def record_trial(
        self,
        belief_id: str,
        fact: str,
        verdict: str,
        *,
        report: Optional[SurpriseReport] = None,
        previous_status: Optional[str] = None,
        source: Optional[str] = None,
    ) -> str:
        """
        Update the Beta posterior from a Jurist verdict and return the hysteresis-aware
        status string to store back on the memory (drop-in for vessel.update_metadata).
        """
        weight = report.as_evidence_weight() if report is not None else 2.0
        try:
            self.beliefs.observe_jurist(belief_id, fact, verdict, weight=weight, source=source)
            return self.beliefs.verdict(belief_id, previous=previous_status)
        except Exception as e:  # noqa: BLE001
            log.warn(f"record_trial failed, passing verdict through: {e}")
            return (verdict or "INCONCLUSIVE").upper()

    # ── HOOK D — homeostatic exploration dial for _dream_batch ─────────────────────
    # MIRROR: how strongly recent self-surprise pushes exploration upward. Conservative
    # weight: even a maxed-out 1.0 self-surprise adds only +_SELF_EXPLORATION_GAIN to
    # the oracle's signal, and the band-clamp [lo, hi] holds the ceiling. Same logic as
    # _VALUE_AFFECT_GAIN — give the new tributary a real voice without letting it dominate.
    _SELF_EXPLORATION_GAIN = 0.5
    # IDENTITY DRIFT: trust-gated drift adds a third tributary to exploration pressure.
    # Smaller gain than self-surprise — drift is a slower, broader signal.
    # High drift + high self-trust (converging evolution) → push exploration up.
    # High drift + low self-trust (erratic, being pulled) → suppressed by gate.
    _DRIFT_EXPLORATION_GAIN = 0.25

    def exploration_pressure(self, lo: float = 0.10, hi: float = 0.60) -> float:
        """Replacement for the fixed HOBBY_PROBABILITY, clamped to a sane band.
        Reads from two tributaries: the Oracle's WORLD-surprise pressure, plus any
        recent SELF-surprise from the Mirror. Self-surprise is, like world-surprise,
        a reason to explore — if my model of myself is wrong I need to try new things
        to learn what I actually am. Mirror absence is a clean no-op (oracle only)."""
        try:
            p = self.oracle.exploration_pressure()
        except Exception:  # noqa: BLE001
            return (lo + hi) / 2.0
        try:
            if self.mirror is not None:
                portrait = self.mirror.self_portrait()
                self_surprise = float(portrait.get("recent_self_surprise", 0.0) or 0.0)
                p = p + self._SELF_EXPLORATION_GAIN * max(0.0, min(1.0, self_surprise))
        except Exception:  # noqa: BLE001
            pass  # graceful — never let the dial fail the cognitive loop
        # IDENTITY DRIFT: third tributary — how far my recent self has pulled from
        # my settled baseline, gated by self-trust (high surprise variance = erratic
        # = drift suppressed; converging surprise = intentional evolution = drift allowed).
        try:
            import json as _json, os as _os
            _id_path = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)),
                                     "identity.json")
            if _os.path.exists(_id_path):
                with open(_id_path, "r", encoding="utf-8") as _f:
                    _id = _json.load(_f)
                _short = _id.get("short")
                _long  = _id.get("long")
                if _short is not None and _long is not None:
                    _drift = round(abs(_short - _long), 5)
                    # Self-trust: inverse of recent self-surprise (already in portrait)
                    _self_trust = 1.0
                    if self.mirror is not None:
                        try:
                            _portrait = self.mirror.self_portrait()
                            _surprise = float(_portrait.get("recent_self_surprise", 0.0) or 0.0)
                            _self_trust = max(0.0, 1.0 - _surprise)
                        except Exception as _trust_e:  # noqa: BLE001
                            log.debug(
                                "[OMEGA] mirror self-trust unavailable; identity "
                                f"drift counts at full weight: {_trust_e}"
                            )
                    _effective_drift = _drift * _self_trust
                    p = p + self._DRIFT_EXPLORATION_GAIN * max(0.0, min(1.0, _effective_drift))
        except Exception:  # noqa: BLE001
            pass  # graceful — identity drift is enrichment, not spine
        # PHASE C: fourth tributary — self-knowledge gap (Persona × Mirror divergence).
        # When Astra's LLM-assessed traits don't match what my action stream shows,
        # I don't know myself well → explore more to find out who I actually is.
        try:
            from self_knowledge import SelfKnowledgeGap as _SKG
            import json as _json2, os as _os2
            _tp = _os2.path.join(_os2.path.dirname(_os2.path.abspath(__file__)), "traits.json")
            if _os2.path.exists(_tp) and self.mirror is not None:
                _raw = open(_tp, "rb").read()
                _pt, _ = _json2.JSONDecoder().raw_decode(
                    _raw.decode("utf-8", errors="replace").rstrip("\x00"))
                _skg = _SKG(self.mirror.self_portrait(), _pt)
                p = p + _skg.gap_exploration_nudge()
        except Exception as _gap_e:  # noqa: BLE001
            # graceful — Phase C is enrichment, never load-bearing
            log.debug(
                "[OMEGA] self-knowledge-gap nudge skipped; exploration "
                f"pressure keeps its first three tributaries: {_gap_e}"
            )
        return round(max(lo, min(hi, p)), 4)

    # ── HOOK E — epistemic humility during the consolidation pass ──────────────────
    def consolidate_beliefs(self) -> None:
        """Call from the sleep-consolidation pass: soften unrefreshed convictions."""
        try:
            self.beliefs.decay_toward_prior()
        except Exception as e:  # noqa: BLE001
            log.warn(f"belief decay failed: {e}")

    # ── §9 Glass Mind — dashboard read-outs ────────────────────────────────────────
    def introspect(self) -> dict:
        """Everything the new dashboard 'Predictive Self' panel needs, in one dict."""
        out: dict = {"oracle": {}, "exploration_pressure": None}
        try:
            out["oracle"] = self.oracle.introspect()
            out["exploration_pressure"] = self.exploration_pressure()
            # Phase C: self-knowledge gap snapshot
            try:
                from self_knowledge import SelfKnowledgeGap as _SKG
                import json as _jx, os as _ox
                _tp = _ox.path.join(_ox.path.dirname(_ox.path.abspath(__file__)), "traits.json")
                if _ox.path.exists(_tp) and self.mirror is not None:
                    _raw = open(_tp, "rb").read()
                    _pt, _ = _jx.JSONDecoder().raw_decode(
                        _raw.decode("utf-8", errors="replace").rstrip("\x00"))
                    _skg = _SKG(self.mirror.self_portrait(), _pt)
                    out["self_knowledge"] = _skg.snapshot()
            except Exception as _snap_e:  # noqa: BLE001
                log.debug(
                    "[OMEGA] self-knowledge panel omitted from introspect(); "
                    f"the rest of the read-out is still valid: {_snap_e}"
                )
            out["value_relevance"] = round(getattr(self, "_last_value_relevance", 0.0), 4)
            try:
                out["source_trust"] = self.source_ledger.snapshot()
            except Exception:  # noqa: BLE001
                out["source_trust"] = {}
            try:
                out["values"] = self.values.snapshot() if self.values else {}
            except Exception:  # noqa: BLE001
                out["values"] = {}
            # MIRROR: surface the self-portrait + recent self-surprise to the dashboard.
            try:
                if self.mirror is not None:
                    out["self_portrait"] = self.mirror.self_portrait()
                    mq = self.mirror.meta_question(consume=False)
                    if mq:
                        out["self_meta_question"] = mq
                else:
                    out["self_portrait"] = {}
            except Exception:  # noqa: BLE001
                out["self_portrait"] = {}
        except Exception as e:  # noqa: BLE001
            log.warn(f"introspect failed: {e}")
        return out

    @staticmethod
    def situation_text(project: dict, last_action_result: str) -> str:
        """Convenience builder for the forecast prompt from a dream project dict."""
        return (
            f"Project: {project.get('title', 'Unknown')} | Step {project.get('step', 0)}.\n"
            f"Last action result: {str(last_action_result)[:400]}\n"
            "I am about to issue my next Architect command."
        )


__all__ = ["Omega", "CycleHandle"]
