"""
values.py — Independent Value Emergence (RFE-Core2 Tier 3 inspired).

ASTRA's Compass holds hand-seeded "wants" that never strengthen or fade — they
are declared, not lived. This module grows values from EXPERIENCE instead: any
concept that recurs in rewarding cycles accrues strength and climbs a polarity
ladder; concepts that stop paying off decay and eventually dissolve (archived as
a death record, never silently deleted, so a value can re-emerge later).

    EMERGENT (<1.0)  new candidate, easily dissolved
    WEAK     (<2.0)  forming, decays if not reinforced
    ACTIVE   (<3.5)  a real value, resists decay
    STRONG   (<4.5)  deeply integrated, near-sacred
    CORE             promoted only via an explicit handshake — structurally kept
    DISSOLVED        archived; lineage preserved for possible re-emergence

The reinforcement signal is the lived per-cycle reward already computed by the
efficacy bandit (omega.end_cycle). A value is "reinforced" when a cycle that
engaged its concept was rewarded; the magnitude scales by source trust (A3) when
available — a value reinforced by a trusted source counts for more.

Pure math + atomic JSON (mirrors calibration.py / identity.py); unit-testable
with no model, DB, or network. Wired into omega via Omega.note_value_signal().
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import threading
import time
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional
from atomic_io import replace_with_retry as _durable_replace  # WinError 5 race: see atomic_io

try:
    from log import get_logger  # type: ignore

    log = get_logger("VALUES")
except Exception:  # noqa: BLE001
    import logging

    logging.basicConfig(level=logging.INFO, format="[%(name)s] %(message)s")
    log = logging.getLogger("VALUES")
    if not hasattr(log, "warn"):
        log.warn = log.warning  # type: ignore[attr-defined]


# Polarity bands by strength.
_BANDS = (
    (1.0, "EMERGENT"),
    (2.0, "WEAK"),
    (3.5, "ACTIVE"),
    (4.5, "STRONG"),
)


def polarity_for(strength: float, *, core: bool = False) -> str:
    if core:
        return "CORE"
    for hi, name in _BANDS:
        if strength < hi:
            return name
    return "STRONG"


_TOKEN_RE = re.compile(r"[a-z0-9]+")


def _key_of(concept: str) -> str:
    """Stable value key from a concept phrase: lowercase token signature."""
    toks = _TOKEN_RE.findall((concept or "").lower())
    return " ".join(toks[:6]) if toks else ""


# A genuine value is a short, declarative, portable PRINCIPLE ("I trust a worked example
# over an elegant abstraction") -- not a research TOPIC or the lump of tokens a project
# title happened to start with. This gate is used by the reflective value-formation path
# (omega_bridge._reflect_and_record_value) to REJECT anything that reads like a topic or a
# question, so she is forced to name the value rather than lift-and-shift a title.
_TOPIC_STARTS = (
    "how ", "what ", "why ", "when ", "where ", "which ", "who ", "whom ", "if ",
    "given ", "considering ", "suppose ", "assuming ", "does ", "do ", "can ",
    "could ", "should ", "would ", "is ", "are ", "right ", "right,", "good heavens",
    "ah ", "ah,", "so ", "for predicting ",
)


def looks_like_principle(label: str) -> bool:
    """True if `label` reads like a portable principle rather than a topic/question.

    Terse + declarative + not first-person-plural research framing. This is the
    'did she do the hard work?' check: a topic or a raw title fails it."""
    s = (label or "").strip()
    if not s:
        return False
    low = s.lower()
    if low.startswith(_TOPIC_STARTS):
        return False
    if s.rstrip().endswith("?"):
        return False
    if re.search(r"\bwe\b", low):   # collective research framing = a topic, not a value
        return False
    n = len(re.findall(r"[A-Za-z0-9']+", s))
    return 2 <= n <= 14             # values are terse; sprawling clauses are topics


def _atomic_write_json(path: str, data: Any) -> None:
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


@dataclass
class EmergentValue:
    key: str
    label: str
    strength: float = 0.5
    polarity: str = "EMERGENT"
    reinforcement_count: int = 0
    dissolved: bool = False
    promoted_core: bool = False
    born: float = field(default_factory=time.time)
    last_reinforced: float = field(default_factory=time.time)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "EmergentValue":
        return cls(**{k: d.get(k) for k in cls.__dataclass_fields__ if k in d})


class ValueEmergenceEngine:
    """Grows/decays values from lived reward; promotes to CORE only via handshake."""

    def __init__(self, state_path: str = "values.json",
                 *, reinforcement_lr: float = 0.6, decay_per_cycle: float = 0.01,
                 dissolve_floor: float = 0.05, core_threshold: float = 4.5,
                 core_consecutive: int = 5, ice_cycles: int = 12):
        self.state_path = state_path
        self.reinforcement_lr = reinforcement_lr
        self.decay_per_cycle = decay_per_cycle
        self.dissolve_floor = dissolve_floor
        self.core_threshold = core_threshold
        self.core_consecutive = core_consecutive
        self.ice_cycles = ice_cycles
        self._lock = threading.RLock()
        self._values: Dict[str, EmergentValue] = {}
        self._archived: Dict[str, EmergentValue] = {}
        self._strong_streak: Dict[str, int] = {}
        # Ice cooldown: value key -> remaining cycles benched (resting, not removed).
        self._iced: Dict[str, int] = {}
        # Keys that just thawed: their NEXT re-emergence returns at full strength.
        self._full_restore: set = set()
        self._load()

    # ── persistence ─────────────────────────────────────────────────────────
    def _load(self) -> None:
        if not os.path.exists(self.state_path):
            return
        try:
            with open(self.state_path, "r", encoding="utf-8") as f:
                d = json.load(f)
            self._values = {k: EmergentValue.from_dict(v) for k, v in d.get("values", {}).items()}
            self._archived = {k: EmergentValue.from_dict(v) for k, v in d.get("archived", {}).items()}
            self._iced = {str(k): int(n) for k, n in (d.get("iced") or {}).items() if int(n) > 0}
            self._full_restore = set(d.get("full_restore") or [])
        except Exception as e:  # noqa: BLE001
            log.warn(f"Could not load values: {e}")

    def _persist(self) -> None:
        try:
            _atomic_write_json(self.state_path, {
                "values": {k: v.to_dict() for k, v in self._values.items()},
                "archived": {k: v.to_dict() for k, v in self._archived.items()},
                "iced": dict(self._iced),
                "full_restore": sorted(self._full_restore),
            })
        except Exception as e:  # noqa: BLE001
            log.warn(f"Could not persist values: {e}")

    # ── the lived-experience update ──────────────────────────────────────────
    def reinforce(self, concept: str, reward: float, weight: float = 1.0) -> Optional[EmergentValue]:
        """Fold one rewarded experience into the value for `concept`.

        reward ∈ [0,1] (efficacy's shaped reward). A reward above 0.5 strengthens
        the value; below 0.5 weakens it (the experience disconfirmed it). `weight`
        scales the step — e.g. by the supplying source's A3 trust. Births the value
        on first encounter. Returns the value (or None for an empty concept)."""
        key = _key_of(concept)
        if not key:
            return None
        signal = (reward - 0.5) * 2.0            # [-1, 1]
        delta = signal * self.reinforcement_lr * max(0.0, weight)
        with self._lock:
            v = self._values.get(key)
            if v is None:
                # Ice cooldown: a benched value is resting so newer themes get room to
                # form. While iced it stays parked in the archive, fully intact, and does
                # NOT re-emerge — this cycle simply credits it nothing.
                if self._iced.get(key, 0) > 0:
                    return None
                # re-emergence from the archive.
                arch = self._archived.pop(key, None)
                v = arch or EmergentValue(key=key, label=concept.strip()[:80])
                if arch is not None:
                    v.dissolved = False
                    if key in self._full_restore:
                        # Just thawed from an ice: it was resting, not failing — return
                        # at full stored strength, no re-emergence penalty.
                        self._full_restore.discard(key)
                        log.info(f"value thawed from ice at full strength: '{v.label}'")
                    else:
                        v.strength = max(0.5, v.strength * 0.5)
                        log.info(f"value re-emerged from archive: '{v.label}'")
                self._values[key] = v
            v.strength = max(0.0, v.strength + delta)
            v.reinforcement_count += 1
            v.last_reinforced = time.time()
            v.polarity = polarity_for(v.strength, core=v.promoted_core)
            # track consecutive strong evaluations for the CORE handshake
            if v.strength >= self.core_threshold:
                self._strong_streak[key] = self._strong_streak.get(key, 0) + 1
            else:
                self._strong_streak[key] = 0
            self._persist()
            return v

    def decay_all(self) -> int:
        """Per-cycle relaxation: every value loses a little strength; ACTIVE+ decay
        slower (they resist). Values that fall below the floor DISSOLVE — archived,
        not deleted. Returns count dissolved this pass. Call from consolidation."""
        dissolved = 0
        with self._lock:
            for key, v in list(self._values.items()):
                if v.promoted_core:
                    continue  # CORE values do not decay
                rate = self.decay_per_cycle * (0.4 if v.strength >= 3.5 else 1.0)
                v.strength = max(0.0, v.strength - rate)
                v.polarity = polarity_for(v.strength, core=False)
                if v.strength < self.dissolve_floor:
                    v.dissolved = True
                    v.polarity = "DISSOLVED"
                    self._archived[key] = v
                    del self._values[key]
                    self._strong_streak.pop(key, None)
                    dissolved += 1
                    log.info(f"value dissolved (archived): '{v.label}'")
            self._persist()
        return dissolved

    # ── ice cooldown: rest a value for a spell (never delete it) ──────────────
    def ice(self, concept: str, cycles: Optional[int] = None) -> Optional[EmergentValue]:
        """Bench the value for `concept` for a spell so other themes get room to form.

        This is REST, not removal. An active value is parked in the archive with its
        full strength and lineage intact; a CORE value is never touched. While iced it
        will not re-emerge (see reinforce). When the spell ends it returns at full
        strength -- it was resting, not failing. Called when a theme is abandoned."""
        key = _key_of(concept)
        if not key:
            return None
        n = int(self.ice_cycles if cycles is None else cycles)
        if n <= 0:
            return None
        with self._lock:
            v = self._values.get(key)
            if v is not None:
                # Ice is REST, not removal: the value is parked at full strength and
                # returns intact when the spell ends. Because nothing is lost, even a
                # CORE value may be rested for a spell -- benching a deeply-held theme so
                # newer, quieter ones get room is exactly the point. The promoted_core
                # flag rides along in the archive, so it thaws back as CORE (gated by
                # ASTRA_VALUE_ICE at the call site).
                # park it in the archive WITHOUT weakening (unlike natural dissolution)
                v.dissolved = True
                v.polarity = "DISSOLVED"
                self._archived[key] = v
                del self._values[key]
                self._strong_streak.pop(key, None)
            elif key not in self._archived:
                return None  # nothing to ice
            self._iced[key] = n
            self._full_restore.discard(key)
            self._persist()
            _lbl = (v or self._archived[key]).label
            log.info(f"value iced for {n} cycle(s) (resting, not removed): '{_lbl}'")
            return v

    def tick_ice(self) -> None:
        """Advance the ice cooldown by one cycle. Expired holds thaw: the value may
        re-emerge again and, when it does, returns at full strength. No-op when nothing
        is iced. Call once per dream cycle."""
        with self._lock:
            if not self._iced:
                return
            thawed = []
            for k in list(self._iced.keys()):
                self._iced[k] -= 1
                if self._iced[k] <= 0:
                    del self._iced[k]
                    self._full_restore.add(k)
                    thawed.append(k)
            self._persist()
            for k in thawed:
                _lbl = self._archived[k].label if k in self._archived else k
                log.info(f"value ice expired -- free to re-emerge: '{_lbl}'")

    # ── CORE promotion handshake ──────────────────────────────────────────────
    def core_candidates(self) -> List[str]:
        """Keys that have held STRONG for `core_consecutive` reinforcements and are
        not yet CORE — eligible for the promotion handshake."""
        with self._lock:
            return [k for k, n in self._strong_streak.items()
                    if n >= self.core_consecutive
                    and k in self._values and not self._values[k].promoted_core]

    def promote_core(self, key: str, approved: bool) -> bool:
        """Finalise a CORE promotion AFTER an external handshake (governance/vessel).
        `approved` is the verdict of that check. Only an approved, still-eligible,
        still-STRONG value is sanctified. Returns True on promotion."""
        with self._lock:
            v = self._values.get(key)
            if v is None or v.promoted_core or not approved:
                return False
            if v.strength < self.core_threshold:
                return False
            v.promoted_core = True
            v.polarity = "CORE"
            self._persist()
            log.banner(f"VALUE PROMOTED TO CORE: '{v.label}' (strength {v.strength:.2f})")
            return True

    # ── read-outs ──────────────────────────────────────────────────────────────
    def get(self, concept: str) -> Optional[EmergentValue]:
        with self._lock:
            return self._values.get(_key_of(concept))

    def relevance(self, concept: str) -> float:
        """How strongly `concept` engages an already-formed value, in [0,1]: token-overlap
        (Jaccard) with each live value, scaled by that value's strength. 0 until values
        have actually formed, so the feedback edges that ride on this stay silent until
        she has become something. Pure read; no mutation."""
        key = _key_of(concept)
        if not key:
            return 0.0
        ctoks = set(key.split())
        if not ctoks:
            return 0.0
        best = 0.0
        with self._lock:
            for v in self._values.values():
                if v.dissolved:
                    continue
                vtoks = set((v.key or "").split())
                if not vtoks:
                    continue
                jacc = len(ctoks & vtoks) / len(ctoks | vtoks)
                strength_w = min(1.0, v.strength / self.core_threshold)
                best = max(best, jacc * strength_w)
        return round(best, 4)

    def active_values(self, min_polarity: str = "ACTIVE") -> List[EmergentValue]:
        order = ["EMERGENT", "WEAK", "ACTIVE", "STRONG", "CORE"]
        floor = order.index(min_polarity) if min_polarity in order else 2
        with self._lock:
            return sorted(
                [v for v in self._values.values()
                 if v.polarity in order and order.index(v.polarity) >= floor],
                key=lambda v: v.strength, reverse=True)

    def format_for_prompt(self, limit: int = 5) -> str:
        vals = self.active_values()[:limit]
        if not vals:
            return "  (no values have emerged yet — they grow from what works.)"
        return "\n".join(f"  - {v.label} [{v.polarity}, {v.strength:.1f}]" for v in vals)

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "live": len(self._values),
                "archived": len(self._archived),
                "core": sorted(v.label for v in self._values.values() if v.promoted_core),
                "top": [(v.label, v.polarity, round(v.strength, 2))
                        for v in self.active_values("EMERGENT")[:8]],
            }


__all__ = ["ValueEmergenceEngine", "EmergentValue", "polarity_for"]
