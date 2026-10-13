"""
counterfactual.py — The Forge of Maybes: counterfactual dreaming.  ★ NEW COGNITIVE ORGAN ★

v2 (and the v3 build loop) learn only from actions actually taken and paid for in real
execution time. A predictive agent can do something stranger and far more efficient: learn
from actions it merely IMAGINED.

During deep idle, the Dreamer asks what an alternative intervention might do.
The model's imagined outcome is retained as an explicitly unexecuted planning
estimate, separate from efficacy's measured Beta parameters. The weight damps
the estimate toward neutral; it is not a fractional observed trial. Repeated
rehearsal replaces a bounded latest estimate and cannot inflate confidence,
forget real outcomes or alter the measured policy's sampling distribution.

Planning estimates are process-local and inspectable through imagined_report;
no live policy history is migrated, and nothing is executed by this organ.

Injected dependencies: a query_lm callable, the EfficacyPolicy to pre-train, and
(optionally) the PredictiveOracle so the current regime informs the imagined Situation.
Fully unit-testable with a stub model and a real EfficacyPolicy — see test_counterfactual.py.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from typing import Any, Callable, List, Optional, Tuple

from efficacy import EfficacyPolicy, Situation, INTERVENTIONS


try:
    from log import get_logger  # type: ignore

    log = get_logger("COUNTERFACTUAL")
except Exception:  # noqa: BLE001
    import logging

    logging.basicConfig(level=logging.INFO, format="[%(name)s] %(message)s")
    log = logging.getLogger("COUNTERFACTUAL")
    if not hasattr(log, "warn"):
        log.warn = log.warning  # type: ignore[attr-defined]


@dataclass(frozen=True)
class CounterfactualConfig:
    """Add to AstraConfig as `counterfactual: CounterfactualConfig` if desired."""
    imagination_weight: float = 0.25     # fraction of a real reward an imagined one carries
    max_rollouts_per_pass: int = 2       # how many alternatives to dream per deep-idle pass
    history_lookback: int = 6            # how much recent trajectory to feed the world model


class CounterfactualDreamer:
    def __init__(
        self,
        query_lm: Callable[..., str],
        efficacy: EfficacyPolicy,
        oracle: Any = None,
        cfg: Optional[CounterfactualConfig] = None,
    ):
        self.query_lm = query_lm
        self.efficacy = efficacy
        self.oracle = oracle
        self.cfg = cfg or CounterfactualConfig()

    # ── public entry point, called from the dream cycle in deep idle ───────────────
    def imagine_from(self, project: dict, history: List[Any]) -> List[Tuple[str, float]]:
        """
        Run a few counterfactual rollouts off the current situation and pre-train the
        planning estimates. Returns (arm, damped_estimate) pairs; never executed
        rewards or observed trial credit. Never raises.
        """
        try:
            situation = self._situation(project, history)
            alternatives = self._pick_alternatives(situation)
            trajectory = self._trajectory_text(project, history)
            dreamt: List[Tuple[str, float]] = []
            for arm in alternatives:
                reward = self._simulate(arm, situation, trajectory)
                if reward is None:
                    continue
                keep = getattr(self.efficacy, "note_imagined", None)
                if not callable(keep):
                    log.info("counterfactual: policy has no separate planning surface; skipped.")
                    continue
                estimate = keep(situation, arm, reward, self.cfg.imagination_weight)
                damped = estimate["planning_estimate"]
                dreamt.append((arm, round(damped, 3)))
                log.info(f"counterfactual: '{arm}' imagined reward {reward:.2f} "
                         f"(planning estimate {damped:.2f}; measured trial credit=0).")
            return dreamt
        except Exception as e:  # noqa: BLE001
            log.warn(f"counterfactual dreaming failed (skipped): {e}")
            return []

    # ── build the Situation from the same signals the loop uses ────────────────────
    def _situation(self, project: dict, history: List[Any]) -> Situation:
        steps = self._recent_steps(history)
        error_count = sum(
            1 for h in history[-5:]
            if any(k in str(h).lower() for k in ("error", "failed", "traceback", "exception"))
        )
        regime = "nominal"
        if self.oracle is not None:
            try:
                regime = self.oracle.regime()
            except Exception:  # noqa: BLE001
                regime = "nominal"
        # Loops can't be detected from a single point here; treat as not-stuck for the dream.
        return Situation.from_signals(False, steps, error_count, regime)

    def _pick_alternatives(self, situation: Situation) -> List[str]:
        """
        Choose interventions to daydream about: prefer the ones the policy is LEAST sure
        about in this context (highest posterior variance) — that's where imagined
        evidence buys the most. Falls back to a deterministic slice if introspection fails.
        """
        try:
            ctx = self.efficacy.posterior_pairs(situation)

            def variance(pair):
                a, b = pair
                n = a + b
                return (a * b) / (n * n * (n + 1.0))

            ranked = sorted(INTERVENTIONS, key=lambda arm: variance(ctx[arm]), reverse=True)
            return ranked[: self.cfg.max_rollouts_per_pass]
        except Exception:  # noqa: BLE001
            return list(INTERVENTIONS[: self.cfg.max_rollouts_per_pass])

    # ── the world model: simulate an outcome and score it ──────────────────────────
    def _simulate(self, arm: str, situation: Situation, trajectory: str) -> Optional[float]:
        prompt = (
            "I am imagining an alternative past for an autonomous AI coding agent — a "
            "counterfactual rollout, not a real action.\n\n"
            f"RECENT TRAJECTORY:\n{trajectory}\n\n"
            f"COGNITIVE STATE: stuck={situation.stuck}, momentum={situation.momentum}, "
            f"errors={situation.error_freq}, regime={situation.regime}.\n\n"
            f"COUNTERFACTUAL: suppose that, at this point, I had instead chosen the "
            f"intervention '{arm}'. Simulate, briefly and honestly, how the next few steps "
            "would most likely have gone.\n\n"
            "Reply with STRICT JSON only:\n"
            '{"outcome": "<one sentence>", "success": <0.0 disaster .. 1.0 excellent>}'
        )
        try:
            raw = self.query_lm(
                prompt,
                system="I am a calibrated world-model simulating counterfactual outcomes.",
                temp=0.4,
            )
            obj = _loads_lenient(raw)
            score = obj.get("success")
            if isinstance(score, bool) or not isinstance(score, (int, float)) or not math.isfinite(score):
                raise ValueError("Simulation success must be a finite numeric estimate")
            return max(0.0, min(1.0, float(score)))
        except Exception as e:  # noqa: BLE001
            log.warn(f"simulation parse failed for '{arm}': {e}")
            return None

    # ── helpers ──────────────────────────────────────────────────────────────────
    def _trajectory_text(self, project: dict, history: List[Any]) -> str:
        recent = history[-self.cfg.history_lookback:] if history else []
        body = "\n".join(f"  {h}" for h in recent) or "  (no history yet)"
        return f"Project: {project.get('title', 'Unknown')} | Step {project.get('step', 0)}\n{body}"

    @staticmethod
    def _recent_steps(history: List[Any]) -> List[int]:
        steps: List[int] = []
        for h in history[-6:]:
            m = re.search(r"Step\s+(\d+)", str(h))
            if m:
                steps.append(int(m.group(1)))
        return steps or [0]


def _fix_latex_escapes(s: str) -> str:
    # Three passes needed because JSON escape chars overlap with LaTeX prefixes.
    # Pass 1: \X not in {", \, /, b, f, n, r, t, u} — obvious non-JSON escapes
    #         e.g. \Omega, \mathcal, \lambda, \phi, \psi
    # Pass 2: \u not followed by exactly 4 hex digits is LaTeX
    #         (\upsilon, \underline ...) not a JSON \uXXXX unicode escape.
    #         Live 2026-06-20: CONCEIVE_NEW sim failed with
    #         "Invalid \escape: line 2 col 154" — root cause was \upsilon.
    # Pass 3: \b/f/n/r/t followed by alpha = LaTeX command start, not JSON
    #         control char. Without this json.loads "succeeds" but silently
    #         replaces \beta with backspace+"eta", \tau with tab+"au", etc.
    s = re.sub(r'\\(?!["\\/bfnrtu])', r'\\\\', s)
    s = re.sub(r'\\u(?![0-9a-fA-F]{4})', r'\\\\u', s)
    s = re.sub(r'\\([bfnrt])(?=[a-zA-Z])', r'\\\\\1', s)
    return s

def _loads_lenient(raw: str) -> dict:
    if raw is None:
        raise ValueError("empty response")
    cleaned = re.sub(r"```(?:json)?", "", raw).strip()
    try:
        return json.loads(cleaned)
    except Exception:
        # Try fixing invalid LaTeX backslash escapes before giving up.
        fixed = _fix_latex_escapes(cleaned)
        try:
            return json.loads(fixed)
        except Exception:
            pass
        m = re.search(r"\{.*\}", fixed, re.DOTALL)
        if m:
            return json.loads(m.group(0))
        raise


__all__ = ["CounterfactualDreamer", "CounterfactualConfig"]
