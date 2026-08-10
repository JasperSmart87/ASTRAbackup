"""
frontier.py — FrontierGroup: uncategorised traits that have no box yet.

WHAT IT DOES
------------
Traits from persona.py that don't match any named influence group (original five
or any previously graduated group) collect here. Two things can happen to them:

1. GRADUATION
   When a polarity sub-group (positive-dominant or negative-dominant traits) reaches
   maturity, it gets named by the LLM and written to named_groups.json as a permanent
   first-class group. Those traits leave the frontier. TraitInfluence picks up the new
   group on its next call and treats it identically to warmth / rigor / creativity.

   Positive and negative sub-groups graduate independently — traits from a breakthrough
   and traits from a struggle in the same session don't get forced into the same box.

2. POLARITY TRACKING
   Every shift observed on a frontier trait is recorded with its sign. A trait's
   "dominant polarity" is determined by its net weight (sum of all +/- shifts).
   This is the only thing used to separate sub-groups for naming — it reflects
   what kind of events actually built the trait, not when they happened.

WHAT IT DOES NOT DO
-------------------
- It does not suppress negative traits. A box of "nasty stuff" is valid and graduates
  the same way a positive box does.
- It does not lump positive and negative emergence together just because they happened
  in the same session. Temporal proximity is irrelevant; polarity history is what counts.
- It does not hold traits that already have a box. If a trait matches a graduated group's
  keyword signature or member list, trait_influence.py routes it there directly.

SNAPSHOT DEFENCE (simplified)
------------------------------
Rather than a separate polarity buffer, the snapshot is now updated only when the
group's COMPOSITION is stable (no new members, no member removal for N cycles).
Rapid membership churn (new trait arrives or old one fades) defers the snapshot
until things settle. This is simpler and correct: the snapshot captures a settled
group identity, not a mid-formation state.

Persistence: frontier_state.json (atomic JSON, RLock).
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
import time
from typing import Any, Dict, List, Optional, Tuple
from atomic_io import replace_with_retry as _durable_replace  # WinError 5 race: see atomic_io

try:
    from log import get_logger          # type: ignore
    log = get_logger("FRONTIER")
except Exception:
    import logging
    logging.basicConfig(level=logging.INFO, format="[%(name)s] %(message)s")
    log = logging.getLogger("FRONTIER")
    if not hasattr(log, "warn"):
        log.warn = log.warning          # type: ignore[attr-defined]


# ── Tuning ────────────────────────────────────────────────────────────────────

MATURITY_MIN_MEMBERS     = 3      # minimum frontier members in a sub-group to name it
MATURITY_SCORE_THRESHOLD = 50.0   # minimum mean score for the sub-group
STABILITY_CYCLES_NEEDED  = 5      # cycles with unchanged membership before snapshot advances
NAMING_COOLDOWN          = 300.0  # seconds between auto-naming attempts
RENAME_DRIFT_THRESHOLD   = 0.50   # fraction of members replaced → flag for rename


# ── Helpers ───────────────────────────────────────────────────────────────────

def _atomic_write(path: str, data: Any) -> None:
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=directory, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        _durable_replace(tmp, path)
    except Exception:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass
        raise


# ── Core class ────────────────────────────────────────────────────────────────

class FrontierGroup:
    """
    Collects uncategorised traits, separates by dominant polarity, and graduates
    mature sub-groups into permanent named influence groups.
    """

    def __init__(self, state_path: Optional[str] = None,
                 named_groups_path: Optional[str] = None,
                 llm: Optional[Any] = None):
        base = os.path.dirname(os.path.abspath(__file__))
        self.state_path       = state_path       or os.path.join(base, "frontier_state.json")
        self.named_groups_path = named_groups_path or os.path.join(base, "named_groups.json")
        self._llm  = llm
        self._lock = threading.RLock()
        self._s    = self._load()

    # ── Persistence ───────────────────────────────────────────────────────────

    def _load(self) -> Dict[str, Any]:
        if os.path.exists(self.state_path):
            try:
                with open(self.state_path, "r", encoding="utf-8") as f:
                    d = json.load(f)
                d.setdefault("traits", {})
                d.setdefault("snapshot", {})
                d.setdefault("stability_streak", 0)
                d.setdefault("last_naming_ts", {"positive": 0.0, "negative": 0.0})
                return d
            except Exception as e:
                log.warn(f"[FRONTIER] Could not load state: {e}")
        return {
            "traits": {},            # {name: {score, net_weight, pos_count, neg_count}}
            "snapshot": {},          # {name: score} — stable reference
            "stability_streak": 0,   # cycles without membership change
            "last_naming_ts": {"positive": 0.0, "negative": 0.0},
        }

    def _persist(self) -> None:
        try:
            _atomic_write(self.state_path, self._s)
        except Exception as e:
            log.warn(f"[FRONTIER] Could not persist state: {e}")

    # ── Public API ────────────────────────────────────────────────────────────

    def sync_from_traits(self, all_traits: Dict[str, Any], known_lower: set) -> None:
        """
        Update frontier membership from the live trait matrix.
        Traits in known_lower (named groups + graduated groups) are excluded.
        Call once per cycle before reading influence_scalar().
        """
        with self._lock:
            lower_all = {k.lower(): (k, v) for k, v in all_traits.items()}
            old_members = set(self._s["traits"].keys())

            # Remove faded traits
            dead = [m for m in list(self._s["traits"])
                    if m.lower() not in lower_all]
            for m in dead:
                log.info(f"[FRONTIER] '{m}' faded — removed from frontier")
                self._s["traits"].pop(m, None)
                self._s["snapshot"].pop(m, None)

            # Add new uncategorised traits
            for lname, (canonical, data) in lower_all.items():
                if lname in known_lower:
                    continue
                score = float(data.get("score", 0.0))
                if canonical not in self._s["traits"]:
                    log.info(f"[FRONTIER] New member: '{canonical}' (score={score:.1f})")
                    self._s["traits"][canonical] = {
                        "score":     score,
                        "net_weight": 0.0,
                        "pos_count":  0,
                        "neg_count":  0,
                    }
                    self._s["snapshot"].setdefault(canonical, score)
                else:
                    self._s["traits"][canonical]["score"] = score

            new_members = set(self._s["traits"].keys())
            if old_members == new_members:
                self._s["stability_streak"] += 1
                if self._s["stability_streak"] >= STABILITY_CYCLES_NEEDED:
                    self._commit_snapshot()
            else:
                self._s["stability_streak"] = 0

            self._persist()

    def observe_shift(self, trait_name: str, delta: float, *,
                     is_decay: bool = False) -> None:
        """Record a shift on a frontier trait. Positive delta = reinforced.

        is_decay=True marks passive time-decay (salience loss from disuse).
        Decay still updates net_weight so the score drifts naturally, but
        it does NOT increment neg_count — that counter is reserved for
        deliberate suppression events (active negative reinforcement).
        Without this guard, any trait on the frontier that isn't exhibited
        every cycle accumulates neg_count at the decay rate, creating a
        structural negative spiral unrelated to the trait's actual value.
        Live: 'Boundary' reached pos=1 neg=19 purely from 19 decay cycles.
        """
        with self._lock:
            if trait_name not in self._s["traits"]:
                return
            entry = self._s["traits"][trait_name]
            entry["net_weight"] = entry.get("net_weight", 0.0) + delta
            if delta > 0:
                entry["pos_count"] = entry.get("pos_count", 0) + 1
            elif not is_decay:
                # Only count deliberate negative reinforcement, not passive decay.
                entry["neg_count"] = entry.get("neg_count", 0) + 1
            self._persist()

    def dominant_polarity(self, trait_name: str) -> str:
        """'positive', 'negative', or 'neutral' based on net shift weight."""
        with self._lock:
            entry = self._s["traits"].get(trait_name, {})
            nw = entry.get("net_weight", 0.0)
        if nw > 1.0:
            return "positive"
        if nw < -1.0:
            return "negative"
        return "neutral"

    def sub_groups(self) -> Dict[str, List[Tuple[str, float]]]:
        """
        Split frontier members into polarity sub-groups.
        Returns {"positive": [(name, score), ...], "negative": [...], "neutral": [...]}
        """
        with self._lock:
            traits = dict(self._s["traits"])
        result: Dict[str, List[Tuple[str, float]]] = {
            "positive": [], "negative": [], "neutral": []
        }
        for name, data in traits.items():
            nw = data.get("net_weight", 0.0)
            score = data.get("score", 0.0)
            if nw > 1.0:
                result["positive"].append((name, score))
            elif nw < -1.0:
                result["negative"].append((name, score))
            else:
                result["neutral"].append((name, score))
        for k in result:
            result[k].sort(key=lambda x: x[1], reverse=True)
        return result

    def mature_sub_groups(self) -> List[str]:
        """Return polarity labels ('positive', 'negative') whose sub-groups are mature."""
        groups = self.sub_groups()
        mature = []
        for polarity in ("positive", "negative"):
            members = groups[polarity]
            if len(members) < MATURITY_MIN_MEMBERS:
                continue
            mean_score = sum(s for _, s in members) / len(members)
            if mean_score >= MATURITY_SCORE_THRESHOLD:
                mature.append(polarity)
        return mature

    def try_graduate(self, polarity: str, llm: Optional[Any] = None) -> Optional[str]:
        """
        Attempt to name and graduate a mature polarity sub-group.
        On success: writes the group to named_groups.json, removes graduated traits
        from the frontier, returns the new group name.
        On failure or cooldown: returns None.
        """
        now = time.time()
        with self._lock:
            cooldown_ts = self._s["last_naming_ts"].get(polarity, 0.0)
            if now - cooldown_ts < NAMING_COOLDOWN:
                return None

        groups = self.sub_groups()
        members = groups.get(polarity, [])
        if len(members) < MATURITY_MIN_MEMBERS:
            return None
        mean_score = sum(s for _, s in members) / len(members)
        if mean_score < MATURITY_SCORE_THRESHOLD:
            return None

        trait_names = [n for n, _ in members]
        client = llm or self._llm
        name = self._call_llm_for_name(trait_names, polarity, client)

        # Write to named_groups.json
        try:
            from named_groups import NamedGroupRegistry  # type: ignore
            registry = NamedGroupRegistry(path=self.named_groups_path)
            registry.register(name=name, traits=trait_names,
                              polarity=polarity, source="frontier")
        except Exception as e:
            log.warn(f"[FRONTIER] Could not write named group: {e}")
            return None

        # Remove graduated traits from frontier
        with self._lock:
            for trait_name in trait_names:
                self._s["traits"].pop(trait_name, None)
                self._s["snapshot"].pop(trait_name, None)
            self._s["last_naming_ts"][polarity] = now
            self._s["stability_streak"] = 0
            self._persist()

        log.info(f"[FRONTIER] Graduated {polarity} sub-group as '{name}' "
                 f"({len(trait_names)} traits)")
        return name

    def influence_scalar(self) -> float:
        """Mean normalised score [0,1] of all current frontier members."""
        with self._lock:
            scores = [d["score"] for d in self._s["traits"].values()]
        return round(sum(scores) / len(scores) / 100.0, 4) if scores else 0.0

    def snapshot_influence_scalar(self) -> float:
        """Mean normalised score from the crystallised snapshot."""
        with self._lock:
            scores = list(self._s["snapshot"].values())
        return round(sum(scores) / len(scores) / 100.0, 4) if scores else 0.0

    def snapshot(self) -> Dict[str, Any]:
        """Dashboard-friendly view of current frontier state."""
        with self._lock:
            traits = dict(self._s["traits"])
            snap   = dict(self._s["snapshot"])
            streak = self._s.get("stability_streak", 0)

        groups = self.sub_groups()
        members = []
        for name, data in traits.items():
            snap_score = snap.get(name, data["score"])
            members.append({
                "name":      name,
                "score":     round(data["score"], 1),
                "snapshot":  round(snap_score, 1),
                "delta":     round(data["score"] - snap_score, 1),
                "polarity":  self.dominant_polarity(name),
                "net_weight": round(data.get("net_weight", 0.0), 2),
            })
        members.sort(key=lambda x: x["score"], reverse=True)

        mature = self.mature_sub_groups()
        return {
            "members":            members,
            "sub_groups":         {k: [n for n, _ in v] for k, v in groups.items()},
            "mature_sub_groups":  mature,
            "stability_streak":   streak,
            "influence":          self.influence_scalar(),
            "snapshot_influence": self.snapshot_influence_scalar(),
        }

    def rename_group(self, name: str = "", llm: Optional[Any] = None) -> str:
        """
        Rename the most recently graduated named group.
        If name is provided, use it directly.
        If name is empty, ask the LLM to generate a fresh name from current members.
        Returns the new name on success, raises on failure.
        """
        try:
            from named_groups import NamedGroupRegistry  # type: ignore
        except ImportError as e:
            raise RuntimeError(f"NamedGroupRegistry not available: {e}")

        registry = NamedGroupRegistry(path=self.named_groups_path)
        groups = registry.all()
        if not groups:
            raise RuntimeError("No graduated groups to rename.")

        # Target: most recently graduated group
        target = max(groups, key=lambda g: g.get("born_at", 0))

        if name.strip():
            new_name = name.strip()
        else:
            # Auto-generate via LLM from the group's current members
            client = llm or self._llm
            polarity = target.get("polarity", "positive")
            traits = target.get("traits", [])
            new_name = self._call_llm_for_name(traits, polarity, client)

        old_name = target.get("name", "unknown")
        registry.rename(old_name, new_name)
        log.info(f"[FRONTIER] Renamed '{old_name}' → '{new_name}'")
        return new_name

    # ── Internals ─────────────────────────────────────────────────────────────

    def _commit_snapshot(self) -> None:
        """Advance snapshot to current live scores. Call under lock."""
        self._s["snapshot"] = {k: v["score"] for k, v in self._s["traits"].items()}

    def _call_llm_for_name(self, trait_names: List[str],
                           polarity: str, client: Optional[Any]) -> str:
        """Ask LLM for a 2-3 word group name. Falls back to heuristic."""
        if not client:
            return f"{'Emerging' if polarity == 'positive' else 'Shadow'} Cluster"
        try:
            context = ("These traits emerged from positive, constructive experiences."
                       if polarity == "positive" else
                       "These traits emerged from challenging, difficult, or negative experiences.")
            prompt = (
                f"{context}\n"
                f"Trait names: {', '.join(trait_names)}\n\n"
                f"Give this cluster a concise 2-3 word name capturing what they share. "
                f"Output ONLY the name — no explanation, no punctuation."
            )
            raw = client.query(
                prompt,
                system="You are naming a psychological trait cluster for an AI's self-model. Be precise.",
                temp=0.4,
            )
            name = (raw or "").strip().strip('"').strip("'").splitlines()[0][:40].strip()
            return name or (f"{'Emerging' if polarity == 'positive' else 'Shadow'} Cluster")
        except Exception as e:
            log.debug(f"[FRONTIER] LLM naming failed: {e}")
            return f"{'Emerging' if polarity == 'positive' else 'Shadow'} Cluster"


__all__ = ["FrontierGroup", "MATURITY_MIN_MEMBERS", "MATURITY_SCORE_THRESHOLD"]
