"""
persona.py — The trait-evolution engine: Astra's slow-moving personality.

Same three forces as the original design — entropy (decay), reinforcement, and novelty
injection — but with three improvements:

1. DEPENDENCY DIRECTION. Persona now takes the shared LLMClient and StateManager directly
   instead of reaching back through a fully-built Brain. It can be constructed before Brain,
   which is part of how the circular dependency disappears.

2. ATOMICITY. The whole decay+reinforce+inject sequence runs inside StateManager.update_traits,
   under the state lock. The original read traits, mutated, and wrote back with no lock, so
   the persona thread and the dream thread could overwrite each other. Fixed.

3. MOOD COUPLING. After scoring an interaction, persona nudges the new affect (mood) layer:
   a strong, warm beat lifts Astra's mood, which in turn warms my next reply. Personality
   (slow) and mood (fast) now talk to each other.

4. TRUST GATE. Trait shifts are now gated by a combined interlocutor/self-trust value.
   High trust → full drift expression. Low trust → traits held rigid, slower decay.
   The gate is computed once per interaction via TrustGate.compute() and stored as
   self._current_gate for the duration of _apply_trait_shift. Degrades gracefully if
   trust components are unavailable.
"""

from __future__ import annotations

import json
import random
import re
from typing import Any, Dict, Optional

from config import CONFIG
from log import get_logger

log = get_logger("PERSONA")

# Trust gate — optional; degrades gracefully if unavailable
try:
    from interlocutor_trust import InterlocutorTrust  # type: ignore
    from trust_gate import TrustGate  # type: ignore
    _TRUST_AVAILABLE = True
except Exception as _te:
    _TRUST_AVAILABLE = False
    log.debug(f"Trust gate unavailable (will run without): {_te}")


class Persona:
    def __init__(self, state_manager, llm, affect=None, cfg=CONFIG,
                 interlocutor_trust=None, trust_gate=None, frontier=None):
        self.state = state_manager
        self.llm = llm
        self.affect = affect  # optional AffectManager
        self.cfg = cfg.persona
        self.temp = cfg.temp.persona
        self.max_transient_traits = self.cfg.max_transient_traits

        # Trust gate components (optional — passed in from activate.py)
        self._itrust: Optional[Any] = interlocutor_trust
        self._gate: Optional[Any] = trust_gate
        # Holds the gate value computed for the current interaction
        self._current_gate: float = 1.0
        # Frontier group — collects uncategorised traits (optional)
        self._frontier: Optional[Any] = frontier

        # D1: multi-timescale identity drift. Optional, best-effort — a self-monitor
        # ("am I drifting from who I've been?"), never load-bearing for persona itself.
        try:
            from identity import IdentityDrift
            import os as _os
            # Write identity.json beside traits.json so state.get_ego (which reads
            # it from the traits dir) and this writer agree on the location.
            _tp = getattr(self.state, "traits_path", None)
            _idir = _os.path.dirname(_os.path.abspath(_tp)) if _tp else "."
            self.identity = IdentityDrift(state_path=_os.path.join(_idir, "identity.json"))
        except Exception as e:  # noqa: BLE001
            self.identity = None
            log.debug(f"IdentityDrift unavailable: {e}")

    def evaluate_interaction(self, user_text: str, astra_reply: str,
                             interlocutor_id: str = "user",
                             mirror: Optional[Any] = None) -> None:
        """Analyse the emotional texture of an exchange and evolve the trait matrix."""
        log.debug("Analysing interaction for psychological shift…")

        # Compute trust gate for this interaction
        self._current_gate = 1.0
        if self._gate is not None and self._itrust is not None:
            try:
                self._current_gate = self._gate.compute(interlocutor_id, mirror=mirror)
                log.debug(f"[PERSONA] Trust gate for '{interlocutor_id}': "
                          f"{self._current_gate:.3f}")
                # Also scan input for manipulation patterns
                flagged, reason = self._itrust.scan_input(
                    interlocutor_id, user_text,
                    is_question=user_text.strip().endswith("?")
                )
                if flagged:
                    self._current_gate = self._gate.compute(interlocutor_id, mirror=mirror)
                    log.info(f"[PERSONA] Pattern flag for '{interlocutor_id}': {reason} "
                             f"(gate now {self._current_gate:.3f})")
            except Exception as e:  # noqa: BLE001
                log.debug(f"[PERSONA] Trust gate skipped: {e}")
                self._current_gate = 1.0

        traits = self.state.load_traits()
        active_traits = list(traits.keys())

        prompt = f"""
        ACT AS: An objective psychological analyzer for an autonomous AI.
        INTERACTION:
        User: "{user_text}"
        Astra: "{astra_reply}"

        AVAILABLE TRAITS: {active_traits}

        TASK:
        1. 'exhibited': Which EXACT trait from AVAILABLE TRAITS did Astra most lean into?
        2. 'intensity': How strong was it? (ONLY: Low, Medium, or Strong)
        3. 'new': If a genuinely new facet emerged, suggest ONE word. Otherwise null.

        FORMAT: Output ONLY raw JSON:
        {{"exhibited": "TraitName", "intensity": "Medium", "new": "TraitName"}}
        """
        raw = self.llm.query(
            prompt, system="I am Astra's subconscious psychological cortex.", temp=self.temp
        )

        # Detect LLM failures: if the response is an error sentinel, skip silently
        if raw and ("Cognitive error:" in raw or "neural link severed" in raw
                    or "I lost that thought" in raw):
            log.debug("Persona evaluator encountered LLM failure — skipping trait shift.")
            return

        cleaned = re.sub(r"```json|```", "", raw or "").strip()

        # Some fine-tunes return EMPTY when they have nothing notable to report.
        if not cleaned:
            log.debug("Persona evaluator returned empty — no trait shift "
                      "this cycle (model declined to score).")
            return

        try:
            analysis = json.loads(cleaned)
        except Exception as e:  # noqa: BLE001
            recovery_match = re.search(r"\{[^{}]*\}", cleaned, re.DOTALL)
            if recovery_match:
                try:
                    analysis = json.loads(recovery_match.group(0))
                except Exception:  # noqa: BLE001
                    log.warn(f"Could not parse psychological shift: {e}. "
                             f"Response (first 200 chars): {cleaned[:200]!r}")
                    return
            else:
                log.warn(f"Could not parse psychological shift: {e}. "
                         f"Response (first 200 chars): {cleaned[:200]!r}")
                return

        exhibited = analysis.get("exhibited")
        new_trait = analysis.get("new")
        intensity = analysis.get("intensity")

        # Atomic mutation under the state lock.
        updated_traits = self.state.update_traits(
            lambda t: self._apply_trait_shift(t, exhibited, new_trait, intensity)
        )

        # D1: fold the freshly-updated trait matrix into the identity EMAs.
        if self.identity is not None:
            try:
                self.identity.observe(updated_traits)
            except Exception as e:  # noqa: BLE001
                log.debug(f"identity.observe skipped: {e}")

        # Couple into the fast mood layer.
        if self.affect is not None:
            try:
                import emotions_express as _ee  # noqa: PLC0415
                _skip = _ee.signed_on()
            except Exception:
                _skip = False
            if not _skip:
                try:
                    self.affect.register_interaction(intensity or "Low")
                except Exception as e:  # noqa: BLE001
                    log.debug(f"Affect nudge skipped: {e}")

    # ------------------------------------------------------------- internals

    def _jitter_identical_seeds(self, traits: dict) -> None:
        """Break mass-extinction: identical seed scores fade on the same tick.

        ADVICE run5 §7: many traits at the same score all cross the threshold
        together. One-time desync when a bucket has 3+ identical scores.
        """
        if not isinstance(traits, dict) or len(traits) < 3:
            return
        buckets: dict = {}
        for name, data in traits.items():
            if not isinstance(data, dict):
                continue
            # Jitter any identical-score cluster (core or transient) so mass
            # fade cannot empty the persona surface in one tick (ADVICE run6 §5).
            try:
                sc = round(float(data.get("score", 0)), 3)
            except (TypeError, ValueError):
                continue
            buckets.setdefault(sc, []).append(name)
        for sc, names in buckets.items():
            if len(names) < 3:
                continue
            for name in names:
                try:
                    data = traits[name]
                    jitter = random.uniform(-10.0, 10.0)
                    data["score"] = max(
                        5.0, min(95.0, float(data["score"]) + jitter)
                    )
                except Exception as _jit_e:  # noqa: BLE001
                    log.debug(
                        f"[PERSONA] Could not de-tie trait '{name}' "
                        f"(non-numeric score?); it keeps its shared score "
                        f"and may fade with the cluster: {_jit_e}"
                    )

    def _apply_trait_shift(self, traits: Dict[str, Dict[str, Any]],
                           exhibited: Optional[str], new_trait: Optional[str],
                           intensity: Optional[str]) -> Dict[str, Dict[str, Any]]:
        keys_lower = {k.lower(): k for k in traits.keys()}
        self._jitter_identical_seeds(traits)
        exhibited_clean = exhibited.lower().strip() if exhibited else ""
        new_clean = new_trait.title().strip() if new_trait else ""

        # Trust gate: gate=1.0 → full expression; gate→0 → rigid, slow decay
        gate = max(0.0, min(1.0, self._current_gate))
        gated = gate < 0.99  # only log if gate is actually suppressing something

        # 1. Slowed entropy — only a fraction of interactions cause any decay.
        if random.random() < self.cfg.decay_probability:
            for name, data in list(traits.items()):
                if data["type"] == "transient":
                    # Never fade the trait being exhibited this pass — it's
                    # about to receive a boost and deleting it first causes a
                    # KeyError and silently drops the reinforcement signal.
                    if name.lower() == exhibited_clean:
                        continue
                    base_rate = self.cfg.decay_slow if data["score"] > 70 else self.cfg.decay_fast
                    # Low trust → decay slowed (traits held more rigid)
                    rate = self._gate.apply_to_decay(base_rate, gate) if self._gate else base_rate
                    data["score"] -= rate
                    if self._frontier is not None:
                        try:
                            self._frontier.observe_shift(name, -rate, is_decay=True)
                        except Exception as _fr_e:  # noqa: BLE001
                            log.debug(
                                f"[PERSONA] Frontier missed the decay of '{name}'; "
                                f"the trait score itself is already updated: {_fr_e}"
                            )
                    if data["score"] <= 0:
                        log.info(f"Trait '{name}' faded into the subconscious.")
                        del traits[name]

        # 2. Reinforcement of the exhibited trait — gated by trust.
        if exhibited_clean in keys_lower:
            key = keys_lower[exhibited_clean]
            # Guard: trait may have faded out of the active dict in the same
            # update pass (step 1 above). Skip the boost rather than KeyError.
            if key not in traits:
                log.debug(f"[PERSONA] Trait '{key}' already faded — skipping boost.")
            else:
                raw_boost = {"Strong": self.cfg.boost_strong,
                             "Medium": self.cfg.boost_medium}.get(intensity, self.cfg.boost_low)
                boost = self._gate.apply_to_boost(raw_boost, gate) if self._gate else raw_boost
                traits[key]["score"] = min(100, traits[key]["score"] + boost)
                # Both of these were OUTSIDE this else: and referenced raw_boost
                # and boost, which are only assigned here. On the already-faded
                # branch above that is an UnboundLocalError -- swallowed by the
                # frontier try/except, and a hard crash in the `if gated:` log.
                # Neither means anything without a boost, so both belong here.
                if gated:
                    log.debug(f"[PERSONA] Trait '{key}' boost {raw_boost:.1f}→{boost:.1f} "
                              f"(gate={gate:.3f})")
                # Notify frontier of positive shift (if it's a frontier member)
                if self._frontier is not None:
                    try:
                        self._frontier.observe_shift(key, boost)
                    except Exception as _fe:  # noqa: BLE001
                        log.debug(f"[PERSONA] frontier observe_shift('{key}') "
                                  f"skipped: {type(_fe).__name__}: {_fe}")

        # 3. Novelty injection — also gated: low trust suppresses new traits emerging.
        # "None"/"null" are LLM non-answers, not traits (live 2026-07-09 14:30:
        # a literal 'None' facet emerged and joined the frontier at score 35).
        if (new_clean and new_clean.lower() not in keys_lower
                and new_clean.lower() not in ("null", "none", "n/a", "nil")):
            if len(new_clean.split()) == 1 and len(new_clean) < 20:
                # Gate determines probability of novelty injection being accepted
                novelty_roll = random.random()
                if novelty_roll > gate:
                    log.debug(f"[PERSONA] Novelty '{new_clean}' suppressed by trust gate "
                              f"(gate={gate:.3f}, roll={novelty_roll:.3f})")
                else:
                    transient_count = sum(1 for t in traits.values() if t["type"] == "transient")
                    if transient_count < self.max_transient_traits:
                        _seed = max(15.0, min(85.0, float(self.cfg.new_trait_score) + random.uniform(-10.0, 10.0))); traits[new_clean] = {"score": _seed, "type": "transient"}
                        log.info(f"New personality facet emerged: {new_clean}")
                    else:
                        transients = [k for k, v in traits.items() if v["type"] == "transient"]
                        if transients:
                            weakest = min(transients, key=lambda k: traits[k]["score"])
                            if traits[weakest]["score"] < self.cfg.weakest_replace_below:
                                log.info(f"Replaced '{weakest}' with '{new_clean}'.")
                                del traits[weakest]
                                _seed = max(15.0, min(85.0, float(self.cfg.new_trait_score) + random.uniform(-10.0, 10.0)))
                                traits[new_clean] = {"score": _seed,
                                                     "type": "transient"}
        return traits
