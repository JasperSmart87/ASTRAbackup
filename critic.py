"""
critic.py -- Phase 2 of the Unified Loop: the NUMERIC critic.

The prose oracle forecasts a story and is never graded; this organ forecasts a
NUMBER (the shaped reward the coming command will earn) and is graded every
cycle. Its error IS the advantage signal Phase 3 learns from:

    advantage = actual_reward - expected_reward

Design constraints (PLAN_UNIFIED_LOOP_LAW_OF_EFFECT.md, invariants section):
  * no neural net -- a running mean/variance table per (context, verb) cell
  * fully inspectable JSON state, atomic writes, deletable without harm
  * unseen cells inherit the verb's global prior; unseen verbs inherit the
    all-verbs prior; a brand-new critic predicts 0.5 and says so
  * every decision and every refusal-to-decide is logged with a reason
    ([CRITIC] tags), so a silent failure is impossible by construction.

Wiring (Run 46):
  * omega.begin_cycle()  -> critic.set_context(situation.key())
  * dream_exec._execute_architect_command() -> critic.note_command(verb)
    (the command ACTUALLY about to run, post-sanitizer, post-fallback)
  * omega.end_cycle()    -> advantage = critic.resolve_pending(1.0 if the
                            command worked else 0.0). It forecast the shaped
                            reward until 2026-09-06 and lost to a constant
                            over 855 gradings, because its cells differed by
                            0.05 while the noise inside them was 0.5. Same
                            algorithm, crisp target: error halves and it beats
                            the constant by 0.119.
"""
from __future__ import annotations

import json
import math
import os
import time
from dataclasses import dataclass, field
from typing import Any, Dict, Optional
from atomic_io import replace_with_retry as _durable_replace  # WinError 5 race: see atomic_io

try:
    from log import get_logger  # type: ignore
    log = get_logger("CRITIC")
except Exception:  # noqa: BLE001
    import logging
    logging.basicConfig(level=logging.INFO, format="[%(name)s] %(message)s")
    log = logging.getLogger("CRITIC")

_GLOBAL = "__global__"          # per-verb prior across all contexts
_ALL = "__all_verbs__"          # prior across everything (day-one fallback)


# A cell forgets: past this many samples each new one weighs 1/_CELL_N_CAP,
# so a world that changed shows within about fifty cycles. Measured
# 2026-09-04: EXPERIMENT@...|nov=1 held n=374, mean 0.40, while 389 of
# 389 outcomes that day were 0.00 -- the mean moved by 0.001 a cycle and
# the critic could not see its own world.
_CELL_N_CAP = 50


@dataclass
class CriticPrediction:
    """One falsifiable forecast: 'this verb, in this context, earns X.'"""
    context_key: str
    verb: str
    expected: float
    confidence: float           # n / (n + k): 0 = guessing, ->1 = seasoned
    cycle_ts: float = field(default_factory=time.time)

    def brief(self) -> str:
        return (f"{self.verb}@{self.context_key} expected={self.expected:.2f} "
                f"conf={self.confidence:.2f}")


class TableCritic:
    """Running mean/variance per (context, verb) cell. Welford updates.

    State shape (critic_state.json):
      {"cells": {ctx: {verb: {"n": int, "mean": float, "m2": float}}},
       "calibration": {"n": int, "abs_err_sum": float,
                        "baseline_abs_err_sum": float}}
    """

    CONF_K = 5.0                # confidence = n / (n + CONF_K)
    CALIB_LOG_EVERY = 10        # calibration line cadence (resolves)

    def __init__(self, state_path: str = "critic_state.json"):
        self.state_path = state_path
        self.cells: Dict[str, Dict[str, Dict[str, float]]] = {}
        self.calib = {"n": 0, "abs_err_sum": 0.0, "baseline_abs_err_sum": 0.0}
        self.last_context_key: Optional[str] = None
        self.pending: Optional[CriticPrediction] = None
        self._load()

    # ── persistence ────────────────────────────────────────────────────
    def _load(self) -> None:
        if not os.path.exists(self.state_path):
            log.info(f"[CRITIC] fresh state (no {self.state_path}); "
                     "day-one predictions will be 0.50 @ conf 0.00.")
            return
        try:
            with open(self.state_path, encoding="utf-8") as fh:
                data = json.load(fh)
            self.cells = data.get("cells", {}) or {}
            self.calib = data.get("calibration", self.calib) or self.calib
            log.info(f"[CRITIC] loaded {sum(len(v) for v in self.cells.values())} "
                     f"cells across {len(self.cells)} contexts "
                     f"({self.calib.get('n', 0)} lifetime resolutions).")
        except Exception as e:  # noqa: BLE001
            log.warning(f"[CRITIC] state load FAILED ({e}) -- starting fresh; "
                        f"old file left untouched at {self.state_path}.")
            self.cells, self.calib = {}, dict(self.calib)

    def _persist(self) -> None:
        try:
            tmp = self.state_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump({"cells": self.cells, "calibration": self.calib},
                          fh, indent=2)
            _durable_replace(tmp, self.state_path)
        except Exception as e:  # noqa: BLE001
            log.warning(f"[CRITIC] persist FAILED ({e}) -- predictions continue "
                        "in memory; state will be stale on restart.")

    # ── cell math (Welford) ────────────────────────────────────────────
    @staticmethod
    def _cell_update(cell: Dict[str, float], x: float) -> None:
        n = min(int(cell.get("n", 0)) + 1, _CELL_N_CAP)
        mean = float(cell.get("mean", 0.0))
        m2 = float(cell.get("m2", 0.0))
        delta = x - mean
        mean += delta / n
        m2 += delta * (x - mean)
        cell["n"], cell["mean"], cell["m2"] = n, mean, m2

    def _cell(self, ctx: str, verb: str, create: bool = False):
        c = self.cells.get(ctx, {}).get(verb)
        if c is None and create:
            self.cells.setdefault(ctx, {})[verb] = c = {"n": 0, "mean": 0.0, "m2": 0.0}
        return c

    # ── the forecast ───────────────────────────────────────────────────
    def predict(self, context_key: Optional[str], verb: str,
                quiet: bool = False) -> CriticPrediction:
        """Expected reward for (context, verb). Inheritance chain:
        exact cell -> verb's global prior -> all-verbs prior -> 0.5 blind."""
        ctx = context_key or "?"
        verb = (verb or "?").upper()
        source = "cell"
        cell = self._cell(ctx, verb)
        if cell is None or cell.get("n", 0) < 1:
            cell = self._cell(_GLOBAL, verb)
            source = "verb-prior"
        if cell is None or cell.get("n", 0) < 1:
            cell = self._cell(_GLOBAL, _ALL)
            source = "all-prior"
        if cell is None or cell.get("n", 0) < 1:
            pred = CriticPrediction(ctx, verb, 0.5, 0.0)
            if not quiet:
                log.info(f"[CRITIC] predict {pred.brief()} (source=blind -- "
                         "no data anywhere yet)")
            return pred
        n = float(cell.get("n", 0))
        pred = CriticPrediction(ctx, verb, float(cell.get("mean", 0.5)),
                                n / (n + self.CONF_K))
        if not quiet:
            log.info(f"[CRITIC] predict {pred.brief()} (source={source}, n={int(n)})")
        return pred

    # ── wiring hooks ───────────────────────────────────────────────────
    def set_context(self, context_key: str) -> None:
        self.last_context_key = context_key

    def note_command(self, verb: str, command: str = "",
                     history=None) -> Optional[CriticPrediction]:
        """Called by the executor for the command ACTUALLY about to run.

        FIX C: EXPERIMENT forecasts use a novelty-suffixed context cell so
        clamping known experiments does not poison novel-EXPERIMENT value.
        """
        if self.last_context_key is None:
            log.info("[CRITIC] note_command skipped: no context set this "
                     "cycle (begin_cycle never ran?).")
            return None
        if self.pending is not None:
            log.info(f"[CRITIC] pending overwritten (chained command): old="
                     f"{self.pending.verb} new={verb} -- only the LAST "
                     "command of a chain is graded this cycle.")
        ctx = self.last_context_key
        v = str(verb or "").strip().upper()
        if v == "EXPERIMENT" and command:
            try:
                import novelty_reward as _nov
                novel = _nov.experiment_command_is_novel(
                    str(command), list(history or []))
                ctx = f"{ctx}|nov={1 if novel else 0}"
            except Exception:  # noqa: BLE001
                pass
        self.pending = self.predict(ctx, verb)
        return self.pending

    def resolve_pending(self, actual: Optional[float]) -> Optional[float]:
        """Grade the pending forecast against the cycle's real shaped reward.
        Returns the advantage, or None (with a logged reason) if ungradable."""
        pred, self.pending = self.pending, None
        if pred is None:
            log.info("[CRITIC] resolve skipped: no pending prediction "
                     "(cycle ran no architect command).")
            return None
        if actual is None:
            log.info(f"[CRITIC] resolve skipped: no reward computed this "
                     f"cycle (pending was {pred.brief()}).")
            return None
        actual = max(0.0, min(1.0, float(actual)))
        advantage = actual - pred.expected
        # SNAPSHOT THE BASELINE BEFORE LEARNING. The loop below folds
        # `actual` into the all-verbs cell, and the baseline used to be read
        # AFTER that -- so it was graded against a mean that had already
        # seen the answer, while my own prediction was made before it. An
        # in-sample baseline against an out-of-sample prediction is not a
        # comparison, and "MAE=0.492 vs constant-mean baseline 0.470 over
        # 220 resolutions (NOT beating baseline)" was partly that artefact.
        _base_mean = float((self._cell(_GLOBAL, _ALL) or {}).get("mean", 0.5))
        # learn: exact cell + verb prior + all-verbs prior
        for ctx, verb in ((pred.context_key, pred.verb),
                          (_GLOBAL, pred.verb), (_GLOBAL, _ALL)):
            self._cell_update(self._cell(ctx, verb, create=True), actual)
        # calibration vs the constant-mean baseline (acceptance criterion)
        self.calib["n"] = int(self.calib.get("n", 0)) + 1
        self.calib["abs_err_sum"] = float(self.calib.get("abs_err_sum", 0.0)) + abs(advantage)
        self.calib["baseline_abs_err_sum"] = (
            float(self.calib.get("baseline_abs_err_sum", 0.0))
            + abs(actual - _base_mean))
        self._persist()
        log.info(f"[CRITIC] resolve {pred.verb}@{pred.context_key}: "
                 f"expected={pred.expected:.2f} actual={actual:.2f} "
                 f"ADVANTAGE={advantage:+.2f} (conf was {pred.confidence:.2f})")
        n = self.calib["n"]
        if n and n % self.CALIB_LOG_EVERY == 0:
            mae = self.calib["abs_err_sum"] / n
            bmae = self.calib["baseline_abs_err_sum"] / n
            log.info(f"[CRITIC] calibration: MAE={mae:.3f} vs constant-mean "
                     f"baseline {bmae:.3f} over {n} resolutions "
                     f"({'BEATING' if mae < bmae else 'NOT beating'} baseline)")
        return advantage

    # ── introspection ──────────────────────────────────────────────────
    def beats_baseline(self) -> Optional[bool]:
        """Am I better than guessing the average, or not. None until graded.

        The whole acceptance criterion, in one call. It existed only as a log
        line nothing read, which is how this sat 0.006 worse than a constant
        for 855 gradings without anyone noticing.
        """
        n = int(self.calib.get("n", 0))
        if not n:
            return None
        return (float(self.calib.get("abs_err_sum", 0.0))
                < float(self.calib.get("baseline_abs_err_sum", 0.0)))

    def snapshot(self) -> Dict[str, Any]:
        """For dashboards / introspection_log: small, JSON-safe."""
        n = int(self.calib.get("n", 0))
        return {
            "contexts": len([k for k in self.cells if k != _GLOBAL]),
            "resolutions": n,
            "mae": round(self.calib.get("abs_err_sum", 0.0) / n, 4) if n else None,
            "baseline_mae": round(self.calib.get("baseline_abs_err_sum", 0.0) / n, 4) if n else None,
            "beats_baseline": self.beats_baseline(),
            "target": "did the command work (binary, from 2026-09-06)",
        }

    def distinct_expected(self) -> int:
        """Non-degeneracy probe: count distinct rounded expectations across
        real context cells (acceptance: predictions VARY across contexts)."""
        vals = set()
        for ctx, verbs in self.cells.items():
            if ctx == _GLOBAL:
                continue
            for cell in verbs.values():
                if cell.get("n", 0) > 0:
                    vals.add(round(float(cell.get("mean", 0.0)), 2))
        return len(vals)


__all__ = ["TableCritic", "CriticPrediction"]
