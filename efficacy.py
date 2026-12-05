"""
efficacy.py — The Self-Model of Interventions.  ★ THE METACOGNITION LEAP OF v3-Ω ★

The v2 BackgroundReasoner is clever but *frozen*. Its advice comes from hand-written
rules: "same project for 8 cycles → suggest CONCEIVE", "errors in 3/5 cycles → ENSHRINE".
Those rules never learn. If CONCEIVE reliably makes things *worse* for this particular
Astra on this particular machine, the reasoner will keep suggesting it forever, because
nothing ever measures whether its own advice helped.

This module closes that loop. It treats meta-cognition as a decision problem:

    In a given cognitive SITUATION, which INTERVENTION most reduces Astra's surprise
    and advances me work — judged by what actually happened the last time I tried it?

It is a contextual multi-armed bandit solved by Thompson sampling:

    • CONTEXT  — a discretised key built from the situation: is I stuck? what's me
                 momentum? how frequent are my errors? what surprise-regime is I in?
    • ARMS     — the interventions I can be nudged toward: PUSH_FORWARD, BREAK_LOOP,
                 CONCEIVE_NEW, APPLY_LESSON, BUILD_TOOL, DOCUMENT, EXPLORE.
    • REWARD   — did the next window go well? Supplied by the Oracle as a drop in surprise
                 (and/or a step advance). A success bumps that (context, arm)'s Beta α; a
                 failure bumps β.
    • CHOICE   — Thompson sampling: draw one sample from each arm's Beta posterior for the
                 current context and pick the argmax. This balances exploration of
                 untried advice against exploitation of advice that has paid off — the
                 same explore/exploit tension Astra faces in the world, applied to my own
                 mind.

The crucial design choice that makes this *grounded* rather than a toy: the v2 heuristics
are not thrown away. They become the PRIOR. seed_from_heuristics() warm-starts each arm's
Beta with a gentle bias matching the old rules, so on day one Astra behaves like v2 — and
then, with experience, the bandit refines or overturns those rules on the evidence of my
own life. The reasoner stops being a fixed oracle and becomes a hypothesis I keep
testing.

Pure standard library (random + json + math). Fully unit-testable: feed it synthetic
reward streams and assert that it converges on the better arm.
"""

from __future__ import annotations

import json
import math
import os
import random
import threading
import time
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple
from atomic_io import replace_with_retry as _durable_replace  # WinError 5 race: see atomic_io


try:
    from log import get_logger  # type: ignore

    log = get_logger("EFFICACY")
except Exception:  # noqa: BLE001
    import logging

    logging.basicConfig(level=logging.INFO, format="[%(name)s] %(message)s")
    log = logging.getLogger("EFFICACY")
    if not hasattr(log, "warn"):
        log.warn = log.warning  # type: ignore[attr-defined]


# The interventions Astra can be steered toward. Each maps to a concrete directive the
# Architect prompt already understands, so the bandit's output is directly actionable.
INTERVENTIONS: Tuple[str, ...] = (
    "PUSH_FORWARD",   # take the next concrete step on the current plan
    "BREAK_LOOP",     # I am repeating myself — change the command structure
    "CONCEIVE_NEW",   # this line is exhausted — start a fresh project
    "APPLY_LESSON",   # apply a specific enshrined lesson right now
    "BUILD_TOOL",     # momentum is good — forge a permanent reusable tool
    "DOCUMENT",       # I hit a milestone — record it and move on
    "EXPLORE",        # search/learn: the world model is wrong, go gather facts
)

# Human-readable directive text the reasoner emits once an arm is chosen.
DIRECTIVE_TEXT: Dict[str, str] = {
    "PUSH_FORWARD": "Take the single next concrete step on my roadmap and PYTHON-execute it.",
    "BREAK_LOOP": "I am repeating the same pattern — change my command structure entirely this cycle.",
    "CONCEIVE_NEW": "This line of work is exhausted; CONCEIVE a fresh direction.",
    "APPLY_LESSON": "Apply my most relevant enshrined lesson to the current step right now.",
    "BUILD_TOOL": "I have momentum — FORGE a permanent reusable tool to lock in the gains.",
    "DOCUMENT": "I just hit a milestone — DISTILL/ENSHRINE it, then move forward.",
    "EXPLORE": "My model of this problem is wrong — SEARCH for the missing concept before coding.",
}


@dataclass(frozen=True)
class EfficacyConfig:
    """Add to AstraConfig as `efficacy: EfficacyConfig` to wire into config.py."""
    state_path: str = "efficacy_policy.json"
    prior_alpha: float = 1.0
    prior_beta: float = 1.0
    # Warm-start strength: how many pseudo-successes a matching heuristic injects.
    seed_strength: float = 3.0
    # Slow forgetting so the policy can adapt if the environment changes (concept drift).
    # Enabled (was 0.0): without it the chosen arm's Beta grew without bound — a real
    # multi-hour run drove PUSH_FORWARD/BREAK_LOOP to Beta(131,5), pinning theta~0.96 at
    # ~0.016 std, so no challenger could win a Thompson draw and the policy stopped
    # learning in its most-used contexts. This ages old evidence out gently each update.
    forget_rate: float = 0.05   # per-update pull of every arm back toward its prior
    # Hard ceiling on an arm's total evidence (alpha+beta). When exceeded the pair is
    # rescaled to this mass *preserving its mean*, restoring usable posterior variance so a
    # once-great arm can still be dislodged when it stops paying off. 0 disables.
    max_evidence: float = 12.0
    # Reward shaping: a surprise drop in [-1,1] and a 0/1 step-advance combine into [0,1].
    surprise_weight: float = 0.6
    step_weight: float = 0.4
    # Phase 3 (Run 46): PPO-style per-step clip adapted to bandit updates.
    # A single cycle can move an arm's evidence by at most this much in
    # either direction; expected outcomes (advantage ~ 0) teach ~nothing.
    advantage_clip: float = 0.25


class Situation:
    """A discretised description of Astra's cognitive state — the bandit's context."""

    __slots__ = ("stuck", "momentum", "error_freq", "regime")

    def __init__(self, stuck: bool, momentum: str, error_freq: str, regime: str):
        self.stuck = stuck                # from dream._detect_loops
        self.momentum = momentum          # "stalled" | "steady" | "surging"
        self.error_freq = error_freq      # "low" | "high"
        self.regime = regime              # Oracle regime: "confused" | "nominal" | "flow"

    def key(self) -> str:
        return f"{int(self.stuck)}|{self.momentum}|{self.error_freq}|{self.regime}"

    @staticmethod
    def from_signals(stuck: bool, recent_steps: List[int], error_count: int,
                     regime: str = "nominal") -> "Situation":
        """Build a Situation from the same raw signals dream.py already computes."""
        if len(recent_steps) >= 2:
            span = recent_steps[-1] - recent_steps[0]
            momentum = "surging" if span >= 4 else ("steady" if span >= 1 else "stalled")
        else:
            momentum = "steady"
        error_freq = "high" if error_count >= 3 else "low"
        return Situation(stuck, momentum, error_freq, regime)


class EfficacyPolicy:
    """
    A learned replacement (or supervisor) for BackgroundReasoner's hand-coded advice.

    Wiring in reasoner.get_meta_directive():
        sit = Situation.from_signals(is_stuck, recent_steps, error_count, oracle.regime())
        arm = policy.choose(sit)                    # Thompson-sampled intervention
        directive = policy.directive_text(arm)      # actionable sentence for the prompt
        ...                                         # one cycle later:
        reward = policy.shape_reward(oracle.surprise_drop(), step_advanced)
        policy.update(sit, arm, reward)             # learn from what actually happened
    """

    def __init__(self, cfg: Optional[EfficacyConfig] = None, rng: Optional[random.Random] = None):
        self.cfg = cfg or EfficacyConfig()
        self.rng = rng or random.Random()
        self._lock = threading.RLock()
        # arms[context_key][arm] = [alpha, beta]
        self.arms: Dict[str, Dict[str, List[float]]] = {}
        self._pending: Dict[str, Tuple[str, str]] = {}  # cycle_id -> (context_key, arm)
        # Planning only: latest imagined estimate per arm, never Beta evidence.
        # Kept outside the durable measured-policy schema and not accumulated.
        self._imagined: Dict[str, Dict[str, dict]] = {}
        self._load()

    # ── persistence ────────────────────────────────────────────────────────────
    def _load(self) -> None:
        if not os.path.exists(self.cfg.state_path):
            return
        try:
            with open(self.cfg.state_path, "r", encoding="utf-8") as f:
                self.arms = json.load(f)
            self._renormalize_all()   # de-saturate any arm a forget_rate=0 run let run away
        except Exception as e:  # noqa: BLE001
            log.warn(f"Could not load policy: {e}")

    def _persist(self) -> None:
        try:
            tmp = self.cfg.state_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.arms, f, indent=2)
            _durable_replace(tmp, self.cfg.state_path)
        except Exception as e:  # noqa: BLE001
            log.warn(f"Could not persist policy: {e}")

    def _ctx(self, key: str) -> Dict[str, List[float]]:
        ctx = self.arms.get(key)
        if ctx is None:
            ctx = {a: [self.cfg.prior_alpha, self.cfg.prior_beta] for a in INTERVENTIONS}
            self.arms[key] = ctx
        return ctx

    # ── evidence bounding: keep the policy plastic over a long life ─────────────────
    def _clamp_evidence(self, pair: List[float]) -> List[float]:
        """Cap an arm's total evidence (alpha+beta) at cfg.max_evidence, preserving its
        posterior mean. Unbounded growth is what froze the policy in long runs: past a few
        hundred trials the variance collapses and Thompson sampling can no longer explore
        off a stale incumbent. Rescaling keeps the point estimate but restores the
        uncertainty that makes the arm adaptive again."""
        a, b = float(pair[0]), float(pair[1])
        cap = self.cfg.max_evidence
        total = a + b
        if cap and cap > 0 and total > cap:
            scale = cap / total
            a, b = a * scale, b * scale
        a = max(a, self.cfg.prior_alpha)
        b = max(b, self.cfg.prior_beta)
        return [a, b]

    def _renormalize_all(self) -> None:
        """One-time de-saturation at load. A policy file written by an older forget_rate=0
        build can be pinned at Beta(131,5); without this it would stay frozen for ~100 more
        updates before the cap dragged it back. Fix it on boot instead."""
        changed = False
        for ctx in self.arms.values():
            if not isinstance(ctx, dict):
                continue
            for arm, pair in list(ctx.items()):
                try:
                    capped = self._clamp_evidence(list(pair))
                except Exception:  # noqa: BLE001
                    continue
                if capped != list(pair):
                    ctx[arm] = capped
                    changed = True
        # Tickets 11+12 pairing: one-shot decay of arms that learned perseveration
        # under the old "re-derive pays 0.70" regime.
        try:
            import novelty_reward as _nov
            _marker = os.path.join(
                os.path.dirname(os.path.abspath(self.cfg.state_path)),
                ".novelty_reward_reset_v1")
            if not os.path.isfile(_marker):
                n = _nov.decay_efficacy_arms(self.arms)
                if n:
                    changed = True
                    log.info(
                        f"[NOVELTY] decayed {n} saturated efficacy arms "
                        f"for the new novelty-reward regime")
                try:
                    with open(_marker, "w", encoding="utf-8") as _mf:
                        _mf.write("novelty reward reset v1\n")
                except OSError:
                    pass
                try:
                    _cpath = os.path.join(
                        os.path.dirname(os.path.abspath(self.cfg.state_path)),
                        "critic_state.json")
                    if os.path.isfile(_cpath):
                        with open(_cpath, "r", encoding="utf-8") as _cf:
                            _cs = json.load(_cf)
                        _cells = _cs.get("cells") or _cs
                        nc = _nov.soft_reset_critic_verbs(_cells)
                        if nc:
                            with open(_cpath, "w", encoding="utf-8") as _cf:
                                json.dump(_cs, _cf, indent=2)
                            log.info(
                                f"[NOVELTY] soft-reset {nc} critic RESEARCH/SEARCH cells")
                except Exception as _ce:  # noqa: BLE001
                    log.debug(f"[NOVELTY] critic reset skipped: {_ce}")
        except Exception as _de:  # noqa: BLE001
            log.debug(f"[NOVELTY] arm decay skipped: {_de}")
        if changed:
            self._persist()
            log.info(f"renormalized saturated arms to max_evidence={self.cfg.max_evidence:g}.")

    # ── warm start: the v2 heuristics become the prior ────────────────────────────
    def _seed_marker(self) -> str:
        return str(self.cfg.state_path) + ".seeded"

    def seed_from_heuristics(self, force: bool = False) -> None:
        """
        Bias each context toward the intervention v2's BackgroundReasoner would have
        recommended, so Astra opens behaving like v2 and then learns past it.

        ONCE. "Opens behaving like v2 and then learns past it" is a warm start,
        and a warm start applied at every boot is not a prior, it is the answer.
        omega.py defaults seed_heuristics=True and nothing in production passes
        False, so this ran on every start: load, rescale the saturated arm back
        to a mass of 12 preserving its mean, add 3 more, persist at 15.21,
        repeat. Measured 2026-09-06, after weeks of running: 252 cells holding
        two values, 183 at the untouched prior and 69 at [14.2111, 1.0]. Beta
        was exactly the prior in all 252, so no outcome of hers -- good or bad
        -- had ever survived to disk. At that mean, 0.934 with almost no
        variance, no challenger can win a Thompson draw.

        A marker beside the policy records that the warm start has happened,
        the same idiom as this codebase's other one-shot migrations. force=True
        seeds anyway, for a deliberate reset.
        """
        marker = self._seed_marker()
        if not force and os.path.exists(marker):
            log.info("policy already warm-started; not seeding again.")
            return
        s = self.cfg.seed_strength
        rules = [
            # (predicate on Situation, favoured arm)
            (lambda x: x.stuck, "BREAK_LOOP"),
            (lambda x: x.momentum == "stalled" and x.error_freq == "high", "CONCEIVE_NEW"),
            (lambda x: x.error_freq == "high" and not x.stuck, "APPLY_LESSON"),
            (lambda x: x.momentum == "surging", "BUILD_TOOL"),
            (lambda x: x.regime == "confused", "EXPLORE"),
            (lambda x: x.regime == "flow", "PUSH_FORWARD"),
        ]
        with self._lock:
            for stuck in (False, True):
                for momentum in ("stalled", "steady", "surging"):
                    for error_freq in ("low", "high"):
                        for regime in ("confused", "nominal", "flow"):
                            sit = Situation(stuck, momentum, error_freq, regime)
                            ctx = self._ctx(sit.key())
                            for pred, arm in rules:
                                if pred(sit):
                                    ctx[arm][0] += s   # extra pseudo-successes => prior pull
            self._persist()
        try:
            with open(self._seed_marker(), "w", encoding="utf-8") as fh:
                fh.write("warm-started from v2 heuristics; see "
                         "seed_from_heuristics for why this happens once\n")
        except OSError as e:
            log.warn(f"seed marker not written, so this will seed again: {e}")
        log.info("policy warm-started from v2 heuristics.")

    # ── the decision: Thompson sampling ────────────────────────────────────────────
    def choose(self, situation: Situation, cycle_id: Optional[str] = None) -> str:
        """
        Sample one draw from each arm's Beta posterior for this context and pick the best.
        Records the (context, arm) against cycle_id so a later update() can credit it.
        """
        with self._lock:
            ctx = self._ctx(situation.key())
            best_arm, best_sample = None, -1.0
            for arm, (a, b) in ctx.items():
                sample = self._beta_sample(a, b)
                if sample > best_sample:
                    best_arm, best_sample = arm, sample
            cid = cycle_id or f"cyc-{time.time():.6f}"
            self._pending[cid] = (situation.key(), best_arm)
            if len(self._pending) > 256:
                # resolve() has no production callers; without a bound this
                # dict leaked one entry per cycle (4,215 in one 37h day).
                for _k in list(self._pending)[:-128]:
                    self._pending.pop(_k, None)
            log.info(f"choose[{situation.key()}] → {best_arm} (θ~{best_sample:.2f})")
            return best_arm

    def directive_text(self, arm: str) -> str:
        return DIRECTIVE_TEXT.get(arm, "Re-read my roadmap and take the next concrete step.")

    # ── reward shaping + learning ───────────────────────────────────────────────────
    def shape_reward(self, surprise_drop: float, step_advanced: bool) -> float:
        """
        Combine the Oracle's surprise drop (did confusion fall?) with whether a real step
        was made into a single reward in [0,1]. A surprise *rise* yields a low reward.
        """
        sd = max(-1.0, min(1.0, surprise_drop))
        surprise_term = (sd + 1.0) / 2.0          # [-1,1] -> [0,1]
        step_term = 1.0 if step_advanced else 0.0
        r = self.cfg.surprise_weight * surprise_term + self.cfg.step_weight * step_term
        return max(0.0, min(1.0, r))

    @staticmethod
    def _advantage_updates_enabled() -> bool:
        """Phase 3 kill-switch (plan risk register): ASTRA_ADVANTAGE_UPDATES=0
        restores the legacy raw-reward Bernoulli update for one live run."""
        return os.environ.get("ASTRA_ADVANTAGE_UPDATES", "1") != "0"

    def update(self, situation: Situation, arm: str, reward: float,
               advantage: Optional[float] = None) -> None:
        """Learn from what happened. Two regimes:

        Phase 3 (advantage present + kill-switch on): the update step is
        clip(advantage, -eps, +eps) mapped onto the Beta pair -- positive
        advantage feeds alpha, negative feeds beta. An expected success
        (advantage ~ 0) teaches ~nothing: this is the cause-level fix for
        arms pinned at Beta(10.6, 1.3) by routine meaningless successes
        (live 2026-07-13, BREAK_LOOP rewarded 0.8+ on PREFLIGHT-ABORT cycles).

        Legacy (no advantage, or ASTRA_ADVANTAGE_UPDATES=0): reward in [0,1]
        as the success-probability of a single Bernoulli trial."""
        reward = max(0.0, min(1.0, reward))
        use_adv = advantage is not None and self._advantage_updates_enabled()
        with self._lock:
            ctx = self._ctx(situation.key())
            if self.cfg.forget_rate > 0:  # gentle non-stationary discounting
                for pair in ctx.values():
                    pair[0] = self.cfg.prior_alpha + (pair[0] - self.cfg.prior_alpha) * (1 - self.cfg.forget_rate)
                    pair[1] = self.cfg.prior_beta + (pair[1] - self.cfg.prior_beta) * (1 - self.cfg.forget_rate)
            a, b = ctx[arm]
            if use_adv:
                eps = max(1e-6, float(self.cfg.advantage_clip))
                step = max(-eps, min(eps, float(advantage)))
                a_inc, b_inc = max(0.0, step), max(0.0, -step)
                ctx[arm] = self._clamp_evidence([a + a_inc, b + b_inc])
                self._persist()
                log.info(f"update[{situation.key()}] {arm} reward={reward:.2f} "
                         f"ADV={float(advantage):+.2f} clipped={step:+.2f} "
                         f"(+a{a_inc:.2f}/+b{b_inc:.2f}) "
                         f"→ Beta({ctx[arm][0]:.2f},{ctx[arm][1]:.2f})")
            else:
                if advantage is not None and not self._advantage_updates_enabled():
                    log.info("update: ASTRA_ADVANTAGE_UPDATES=0 -- legacy "
                             "raw-reward update (kill-switch engaged).")
                ctx[arm] = self._clamp_evidence([a + reward, b + (1.0 - reward)])
                self._persist()
                log.info(f"update[{situation.key()}] {arm} reward={reward:.2f} "
                         f"→ Beta({ctx[arm][0]:.2f},{ctx[arm][1]:.2f})")

    def resolve(self, cycle_id: str, reward: float) -> None:
        """Credit a reward to a previously-chosen (context, arm) by cycle id."""
        with self._lock:
            pending = self._pending.pop(cycle_id, None)
        if not pending:
            return
        ctx_key, arm = pending
        # Reconstruct a minimal Situation just to reach the right context bucket.
        stuck_s, momentum, error_freq, regime = ctx_key.split("|")
        sit = Situation(bool(int(stuck_s)), momentum, error_freq, regime)
        self.update(sit, arm, reward)

    def posterior_pairs(self, situation: Situation) -> Dict[str, List[float]]:
        """Copy measured/prior parameters without creating or persisting a context."""
        with self._lock:
            ctx = self.arms.get(situation.key(), {})
            return {arm: list(ctx.get(arm, [self.cfg.prior_alpha, self.cfg.prior_beta]))
                    for arm in INTERVENTIONS}

    def note_imagined(self, situation: Situation, arm: str, reward: float,
                      weight: float = 0.25) -> dict:
        """Keep an explicitly unexecuted planning estimate, not a measured trial.

        Repeated rollouts replace one estimate; they cannot accumulate confidence,
        forget real observations, change Thompson sampling or write policy history.
        """
        if arm not in INTERVENTIONS:
            raise ValueError("Unknown imagined intervention")
        if any(isinstance(v, bool) or not isinstance(v, (int, float))
               or not math.isfinite(v) or not 0 <= v <= 1 for v in (reward, weight)):
            raise ValueError("Imagined reward and weight must be finite numbers in [0,1]")
        row = {"kind": "imagined", "executed": False, "reward": float(reward),
               "planning_estimate": 0.5 + (float(reward) - 0.5) * float(weight),
               "imagination_weight": float(weight), "measured_evidence_weight": 0.0,
               "source": "counterfactual model simulation", "at": time.time()}
        key = situation.key()
        with self._lock:
            self._imagined.setdefault(key, {})[arm] = row
            while len(self._imagined) > 64:
                self._imagined.pop(next(iter(self._imagined)))
        return dict(row)

    def imagined_report(self, situation: Situation) -> Dict[str, dict]:
        """Separate planning surface; report()/best_known()/choose() stay measured."""
        with self._lock:
            return {arm: dict(row) for arm, row in self._imagined.get(situation.key(), {}).items()}

    # ── introspection ──────────────────────────────────────────────────────────────
    def best_known(self, situation: Situation) -> Tuple[str, float]:
        """The arm with the highest posterior mean for a context (greedy, no sampling)."""
        with self._lock:
            ctx = self._ctx(situation.key())
            arm = max(ctx, key=lambda k: ctx[k][0] / (ctx[k][0] + ctx[k][1]))
            a, b = ctx[arm]
            return arm, round(a / (a + b), 4)

    def report(self, situation: Situation) -> Dict[str, float]:
        """Posterior means for every arm in a context — for the dashboard panel."""
        with self._lock:
            ctx = self._ctx(situation.key())
            return {arm: round(a / (a + b), 4) for arm, (a, b) in ctx.items()}

    # ── Beta sampling without numpy (Cheng's BB / gamma-ratio) ─────────────────────
    def _beta_sample(self, a: float, b: float) -> float:
        ga = self._gamma_sample(a)
        gb = self._gamma_sample(b)
        return ga / (ga + gb) if (ga + gb) > 0 else 0.5

    def _gamma_sample(self, k: float) -> float:
        """Marsaglia–Tsang gamma sampler (shape k, scale 1), stdlib only."""
        if k < 1.0:
            # Boost: Gamma(k) = Gamma(k+1) * U^(1/k)
            u = self.rng.random()
            return self._gamma_sample(k + 1.0) * (u ** (1.0 / k)) if u > 0 else 0.0
        d = k - 1.0 / 3.0
        c = 1.0 / math.sqrt(9.0 * d)
        while True:
            x = self.rng.gauss(0.0, 1.0)
            v = (1.0 + c * x) ** 3
            if v <= 0:
                continue
            u = self.rng.random()
            if u < 1.0 - 0.0331 * (x ** 4):
                return d * v
            if math.log(u) < 0.5 * x * x + d * (1.0 - v + math.log(v)):
                return d * v


__all__ = ["EfficacyPolicy", "Situation", "EfficacyConfig", "INTERVENTIONS", "DIRECTIVE_TEXT"]
