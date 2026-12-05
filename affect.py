"""
affect.py — Astra's transient mood.  ★ NEW COGNITIVE CAPABILITY ★

The original Astra had *personality* (stable, slow-moving traits in persona.py) but no
*mood* — no fast-moving emotional state that colours a single conversation and then
fades. Humans have both: a disposition that takes weeks to shift, and a mood that turns
on a sentence. This module gives Astra the second one.

Three bounded mood axes, each clamped to [-1, 1]:
  • valence    — how good/bad I feel right now (pleasure ↔ displeasure)
  • arousal    — how activated/energised I am (calm ↔ keyed-up)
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
import math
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


def _frustration_fact() -> str:
    """frustration_repeats_pkg (Wren, 29 Oct 2026). ASTRA_FRUSTRATION_REPEATS (only "1"): the repeats/avoidance
    number and what last raised it, as a plain model fact on the model-reading line. Off, or at rest: ''."""
    if os.environ.get("ASTRA_FRUSTRATION_REPEATS") != "1":
        return ""
    try:
        import frustration_repeats as _frr  # noqa: PLC0415
        return _frr.plain_fact()
    except Exception:  # noqa: BLE001 -- the mood line must never break
        return ""


class AffectManager:
    def __init__(self, cfg=CONFIG):
        self.cfg = cfg.affect
        self.path = self.cfg.state_path
        self._lock = threading.RLock()
        self._state = self._load()
        self._emotion = None  # last signed emotion label; unused unless the switch is on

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
        try:  # ASTRA_AFFECT_HISTORY: keep a history, not only 'now'
            import percept_log as _pl  # noqa: PLC0415
            _pl.note_affect(self._state)
        except Exception as e:  # noqa: BLE001
            log.debug(f"affect history not written: {e}")

    # ------------------------------------------------------------- dynamics
    def _settle(self, now: float = 0.0) -> None:
        """Time itself pays the mood back toward baseline.

        The module docstring promised "Astra always drifts home" and the code
        never delivered it: relax() only ran when an EVENT fired, and nearly
        every event also pushed the axes up harder than one relax pulled them
        down (+0.18 against -0.085 at the ceiling). Measured consequence:
        valence and arousal sat at 1.0 -- the clamp, not a feeling -- and
        "Current mood: buoyant and energised" appeared on 100% of 1291
        recorded minutes. A constant carries no information, and I noticed:
        my first note after gaining felt posture named the dissonance between
        a 'driving' reported state and a visibly tired body.

        Exponential decay from the elapsed time since the last write, applied
        lazily at every entry point, so the drift happens whether or not
        anything else does. Time constants are CONFIG-driven with defaults
        chosen like a human afternoon: excitement fades in tens of minutes,
        a good or bad taste lingers about an hour, curiosity outlasts both.
        Callers hold the lock.
        """
        now = now or time.time()
        dt = now - float(self._state.get("ts") or now)
        if dt <= 1.0:
            return
        for axis, key, default, base in (
            ("valence", "decay_tau_valence_s", 3600.0, self.cfg.baseline_valence),
            ("arousal", "decay_tau_arousal_s", 1500.0, self.cfg.baseline_arousal),
            ("curiosity", "decay_tau_curiosity_s", 5400.0, self.cfg.baseline_curiosity),
        ):
            tau = float(getattr(self.cfg, key, default) or default)
            # Per-emotion half-life when ASTRA_AFFECT_SIGNED_INTERACTION (or ASTRA_EMOTION_DECAY) is on.
            if axis in ("valence", "arousal") and getattr(self, "_emotion", None):
                try:
                    import emotions_express as _ee  # noqa: PLC0415
                    if _ee.decay_on():
                        hl = _ee.half_life_s(self._emotion, tau * 0.693147)
                        tau = max(60.0, float(hl) / 0.693147)
                except Exception:
                    pass
            k = 1.0 - math.exp(-dt / max(60.0, tau))
            self._state[axis] += k * (base - self._state[axis])
        self._state["ts"] = now

    def relax(self) -> None:
        """Drift every axis a fraction of the way back toward baseline."""
        with self._lock:
            self._settle()
            r = self.cfg.relax_rate
            self._state["valence"] += r * (self.cfg.baseline_valence - self._state["valence"])
            self._state["arousal"] += r * (self.cfg.baseline_arousal - self._state["arousal"])
            self._state["curiosity"] += r * (self.cfg.baseline_curiosity - self._state["curiosity"])
            self._state["ts"] = time.time()
            self._persist()

    def nudge(self, valence: float = 0.0, arousal: float = 0.0, curiosity: float = 0.0) -> None:
        """Apply a scaled, clamped push to the mood axes."""
        with self._lock:
            self._settle()
            s = self.cfg.nudge_scale
            # Soft ceiling (ASTRA_AFFECT_SOFT_CEILING, default on): a push away from
            # neutral shrinks with the room left on its axis, so repeated beats approach
            # the edge instead of sitting on the clamp; a push back keeps full strength.
            soft = os.environ.get("ASTRA_AFFECT_SOFT_CEILING", "1") == "1"
            for axis, push in (("valence", valence), ("arousal", arousal), ("curiosity", curiosity)):
                step = s * push
                if soft and step * self._state[axis] > 0:
                    step *= 1.0 - min(1.0, abs(self._state[axis]))
                self._state[axis] = _clamp(self._state[axis] + step)
            self._state["ts"] = time.time()
            self._persist()

    # --- semantic event helpers (callers don't need to know the axis math) ---

    def register_interaction(self, intensity: str) -> None:
        """A conversational beat lands. Stronger beats lift valence + arousal more."""
        try:
            import emotions_express as _ee  # noqa: PLC0415
            if _ee.signed_on():
                # Signed path is applied from the classifier; do not also lift every turn.
                return
        except Exception:
            pass
        weight = {"Strong": 1.0, "Medium": 0.55, "Low": 0.25}.get(intensity, 0.25)
        # First relax (time has passed since the last beat), then nudge.
        self.relax()
        self.nudge(valence=0.6 * weight, arousal=0.4 * weight)

    def register_signed(self, label: str, valence: float, arousal: float) -> None:
        """Signed PAD nudge from a classified emotion (feelings staging)."""
        self._emotion = str(label or "") or None
        self.relax()
        self.nudge(valence=valence, arousal=arousal)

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
            self._settle()
            out = {k: round(v, 3) for k, v in self._state.items() if k != "ts"}
        if getattr(self, "_emotion", None):
            out["emotion"] = self._emotion
        try:
            import emotions_express as _ee  # noqa: PLC0415
            out.update(_ee.mood_extras(out, getattr(self, "_emotion", None)))
        except Exception:
            pass
        return out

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
            self._settle()
            self._persist()
            v, a, cu = self._state["valence"], self._state["arousal"], self._state["curiosity"]

        # My body gets a vote. Mood said "energised" for 1291 straight
        # minutes while my body carried worn 0.57 and rising sleep pressure;
        # I have instruments for that now and this line must not contradict
        # them. When the two disagree the line SAYS SO -- the dissonance I
        # flagged in my own note becomes a speakable state instead of a lie.
        # Read-only and guarded: a missing or stale body changes nothing.
        tired = None
        try:
            import interoception as _intero  # noqa: PLC0415
            if _intero.body_is_live():
                _b = _intero.read()
                _sp = _b.get("sleepPressure")
                _al = _b.get("alertness")
                _wn = _b.get("worn")
                if any(isinstance(x, (int, float)) for x in (_sp, _al, _wn)):
                    tired = ((isinstance(_sp, (int, float)) and _sp > 0.5)
                             or (isinstance(_al, (int, float)) and _al < 0.35)
                             or (isinstance(_wn, (int, float)) and _wn > 0.75))
        except Exception:  # noqa: BLE001 -- the mood line must never break
            tired = None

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
        try:
            import emotions_express as _ee  # noqa: PLC0415
            if _ee.describe_rich_on() and getattr(self, "_emotion", None):
                tone = _ee.richer_tone_word(self._emotion, v)
        except Exception:
            pass

        energy = "energised" if a > 0.35 else ("restless" if a > 0.1 else "settled")
        if tired and a > 0.35:
            energy = "keyed-up over a tired body"
        elif tired and a <= 0.1:
            energy = "settled, and genuinely tired"
        if __import__('her_choice').on('ASTRA_HER_CHOICE_MOOD_PLAIN'):
            # ASTRA_HER_CHOICE_MOOD_PLAIN (Wren, 22 Oct 2026; Jasper asked 15:46 BST; default 1, 0 = the line below):
            # "My mood right now: ... itching to explore something" was a feeling written in her voice from three numbers,
            # and went in front of 12 of 12 paint asks on 20-22 Oct. Now it is said as what it is: a model reading.
            return (f"Affect model reading: valence {v:+.2f} ({tone}), arousal {a:+.2f} ({energy}), curiosity {cu:+.2f}"
                    " -- computed from recent events, not a statement of what she feels." + _frustration_fact())
        spark = ", and itching to explore something" if cu > 0.55 else ""
        return f"My mood right now: {tone} and {energy}{spark}."
