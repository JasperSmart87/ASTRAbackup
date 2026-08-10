"""
affect.py — Astra's transient mood.  ★ NEW COGNITIVE CAPABILITY ★

The original Astra had *personality* (stable, slow-moving traits in persona.py) but no
*mood* — no fast-moving emotional state that colours a single conversation and then
fades. Humans have both: a disposition that takes weeks to shift, and a mood that turns
on a sentence. This module gives Astra the second one.

Three bounded mood axes, each clamped to [-1, 1]:
  • valence    — how good/bad she feels right now (pleasure ↔ displeasure)
  • arousal    — how activated/energised she is (calm ↔ keyed-up)
  • curiosity  — how strongly the explore-drive is firing (settled ↔ itching to dig)

Two forces act on them:
  • RELAXATION — every update closes part of the gap back to a resting baseline, so any
    mood naturally fades. Astra always drifts home.
  • NUDGES — interactions and internal events push the axes. A warm, intense exchange
    lifts valence; a research rabbit-hole spikes curiosity; a long error chain in the
    build loop depresses valence and raises arousal (frustration).

Mood feeds back into cognition in two concrete ways:
  • synthesis_temperature() — a livelier mood samples a little hotter, a flat mood cooler.
  • describe() — a short natural-language line injected into the prompt so the model
    actually *speaks* from the current mood instead of a fixed register.

State is persisted atomically and guarded by a lock, like the rest of state.py.
"""

from __future__ import annotations

import json
import os
import threading
import time
from typing import Dict

from config import CONFIG
from log import get_logger
from state import _atomic_write_json  # reuse the same atomic writer

log = get_logger("AFFECT")


def _clamp(x: float, lo: float = -1.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


class AffectManager:
    def __init__(self, cfg=CONFIG):
        self.cfg = cfg.affect
        self.path = self.cfg.state_path
        self._lock = threading.RLock()
        self._state = self._load()

    # ------------------------------------------------------------- persistence
    def _baseline(self) -> Dict[str, float]:
        return {
            "valence": self.cfg.baseline_valence,
            "arousal": self.cfg.baseline_arousal,
            "curiosity": self.cfg.baseline_curiosity,
            "ts": time.time(),
        }

    def _load(self) -> Dict[str, float]:
        if not os.path.exists(self.path):
            return self._baseline()
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
            # Backfill any missing axis so an old file can't crash a new field.
            base = self._baseline()
            base.update({k: float(v) for k, v in data.items() if k in base})
            return base
        except Exception:  # noqa: BLE001
            return self._baseline()

    def _persist(self) -> None:
        try:
            _atomic_write_json(self.path, self._state)
        except Exception as e:  # noqa: BLE001
            log.warn(f"Could not persist affect: {e}")

    # ------------------------------------------------------------- dynamics
    def relax(self) -> None:
        """Drift every axis a fraction of the way back toward baseline."""
        with self._lock:
            r = self.cfg.relax_rate
            self._state["valence"] += r * (self.cfg.baseline_valence - self._state["valence"])
            self._state["arousal"] += r * (self.cfg.baseline_arousal - self._state["arousal"])
            self._state["curiosity"] += r * (self.cfg.baseline_curiosity - self._state["curiosity"])
            self._state["ts"] = time.time()
            self._persist()

    def nudge(self, valence: float = 0.0, arousal: float = 0.0, curiosity: float = 0.0) -> None:
        """Apply a scaled, clamped push to the mood axes."""
        with self._lock:
            s = self.cfg.nudge_scale
            self._state["valence"] = _clamp(self._state["valence"] + s * valence)
            self._state["arousal"] = _clamp(self._state["arousal"] + s * arousal)
            self._state["curiosity"] = _clamp(self._state["curiosity"] + s * curiosity)
            self._state["ts"] = time.time()
            self._persist()

    # --- semantic event helpers (callers don't need to know the axis math) ---

    def register_interaction(self, intensity: str) -> None:
        """A conversational beat lands. Stronger beats lift valence + arousal more."""
        weight = {"Strong": 1.0, "Medium": 0.55, "Low": 0.25}.get(intensity, 0.25)
        # First relax (time has passed since the last beat), then nudge.
        self.relax()
        self.nudge(valence=0.6 * weight, arousal=0.4 * weight)

    def register_curiosity_spark(self) -> None:
        """A spontaneous fascination fires the explore-drive."""
        self.relax()
        self.nudge(curiosity=1.0, arousal=0.4, valence=0.3)

    def register_frustration(self) -> None:
        """A build-loop error chain: arousal up (agitation), valence down."""
        self.relax()
        self.nudge(valence=-0.7, arousal=0.6)

    def register_breakthrough(self) -> None:
        """A successful execution after a failure: a hit of reward."""
        self.relax()
        self.nudge(valence=1.0, arousal=0.5, curiosity=0.3)

    # ------------------------------------------------------------- read-outs
    def snapshot(self) -> Dict[str, float]:
        with self._lock:
            return {k: round(v, 3) for k, v in self._state.items() if k != "ts"}

    def synthesis_temperature(self) -> float:
        """Map current activation onto a sampling temperature for conversational replies."""
        with self._lock:
            activation = 0.5 * (self._state["arousal"] + self._state["curiosity"])  # ~[-1,1]
        frac = (activation + 1.0) / 2.0  # -> [0,1]
        lo, hi = self.cfg.temp_min, self.cfg.temp_max
        return round(lo + frac * (hi - lo), 3)

    def architect_temperature(self, base: float = 0.2, lo: float = 0.1, hi: float = 0.6) -> float:
        """B2 — sampling temperature for the AUTONOMOUS Architect cycle, from mood.

        Distinct from synthesis_temperature() (which governs conversational replies).
        Two opposing pulls around `base`:
          • curiosity RAISES temp — an itch to explore wants more divergent commands.
          • frustration (low valence + high arousal) LOWERS temp — when the build loop
            is going badly, sample more conservatively / deterministically rather than
            flailing wider. Frustration dominates curiosity when both are high, because
            a frustrated-but-curious state is exactly when wild sampling hurts most.
        Clamped to [lo, hi]. Read-only; no state mutation.
        """
        with self._lock:
            valence   = self._state["valence"]
            arousal   = self._state["arousal"]
            curiosity = self._state["curiosity"]
        curiosity_pull  = max(0.0, curiosity) * 0.30          # [0, .30] upward
        frustration     = max(0.0, -valence) * max(0.0, arousal)  # [0,1], only when unhappy+keyed-up
        frustration_pull = frustration * 0.35                 # [0, .35] downward, wins ties
        temp = base + curiosity_pull - frustration_pull
        return round(max(lo, min(hi, temp)), 3)

    def describe(self) -> str:
        """A short, human-readable mood line for the prompt header."""
        with self._lock:
            v, a, cu = self._state["valence"], self._state["arousal"], self._state["curiosity"]

        if v > 0.45:
            tone = "buoyant"
        elif v > 0.15:
            tone = "warm"
        elif v > -0.15:
            tone = "even"
        elif v > -0.45:
            tone = "subdued"
        else:
            tone = "raw"

        energy = "energised" if a > 0.35 else ("restless" if a > 0.1 else "settled")
        spark = ", and itching to explore something" if cu > 0.55 else ""
        return f"Current mood: {tone} and {energy}{spark}."
