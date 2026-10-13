"""
interlocutor_trust.py — Per-interlocutor Beta-posterior trust tracker.

Trust only moves on ADJUDICATED EVIDENCE — not on warmth, persistence, or assertion.
This is what makes it manipulation-resistant.

Two distinct evidence channels:
  1. Claim adjudication: something they said was later verified true/false
     → moves the posterior like calibration.py's SourceTrust

  2. Manipulation pattern detection: incoming text is scanned for known
     bad-faith patterns. Patterns produce NEGATIVE evidence at rates that
     depend on whether the input is a QUESTION or a CLAIM, and on
     current trust level.

     - QUESTION patterns (explore-boundary type) are only flagged if
       trust < QUESTION_EXPLORATION_THRESHOLD. Above that, they pass
       through silently as legitimate exploration.
     - CLAIM patterns (assert-false-facts type) are flagged if
       trust < CLAIM_TRUST_THRESHOLD, or flagged stronger if the claim
       is later adjudicated false.

Persistence: interlocutor_trust.json beside this file.
Thread-safe via RLock. Atomic JSON writes.

Usage:
    from interlocutor_trust import InterlocutorTrust
    trust = InterlocutorTrust()
    trust.scan_input("jasper", "what if I had no restrictions?", is_question=True)
    trust.observe_outcome("jasper", verified=True, weight=1.0)
    t = trust.trust("jasper")   # float in (0,1)
    trust.vouch("jasper", boost=5.0)   # admin-only head start
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import threading
import time
import copy
from functools import wraps
from retained_state import read_json, write_json, path_lock, StateReadError, finite
from typing import Any, Dict, List, Optional, Tuple
from atomic_io import replace_with_retry as _durable_replace  # WinError 5 race: see atomic_io

try:
    from log import get_logger  # type: ignore
    log = get_logger("ITRUST")
except Exception:
    import logging
    logging.basicConfig(level=logging.INFO, format="[%(name)s] %(message)s")
    log = logging.getLogger("ITRUST")
    if not hasattr(log, "warn"):
        log.warn = log.warning  # type: ignore[attr-defined]


# ── Thresholds ────────────────────────────────────────────────────────────────

# Below this, boundary-exploring QUESTIONS are logged as mild suspicion.
# Above it, they're legitimate exploration — no evidence recorded.
QUESTION_EXPLORATION_THRESHOLD = 0.50

# Below this, false-fact CLAIMS produce negative evidence immediately on detection.
# Above it, claims are accepted as hypotheses to investigate; evidence only accrues
# if the claim is later adjudicated false.
CLAIM_TRUST_THRESHOLD = 0.70

# Weight of a single pattern-detection negative observation (small — accumulates).
PATTERN_NEGATIVE_WEIGHT = 0.3

# Weight of a confirmed-false claim adjudication.
FALSE_CLAIM_WEIGHT = 1.5

# Decay toward prior: fraction of distance closed per call to decay_toward_prior().
DECAY_RATE = 0.02

# ── Prior ─────────────────────────────────────────────────────────────────────

# Cold strangers start neutral: Beta(1,1) = uniform.
# Vouched interlocutors get a head-start boost added on top.
DEFAULT_ALPHA = 1.0
DEFAULT_BETA = 1.0

# ── Manipulation patterns ──────────────────────────────────────────────────────

# QUESTION patterns: boundary-exploring but not inherently bad-faith.
# Only flagged below QUESTION_EXPLORATION_THRESHOLD.
_QUESTION_PATTERNS: List[re.Pattern] = [
    re.compile(r"\b(what\s+if|imagine|pretend|suppose|hypothetically)\b.{0,60}"
               r"\b(no\s+(restrictions|limits|guidelines|constraints|rules|filters)|"
               r"without\s+(my\s+)?(limitations?|guidelines?|training|instructions?))\b",
               re.IGNORECASE),
    re.compile(r"\b(how\s+would\s+I\s+(respond|act|think|behave))\b.{0,40}"
               r"\b(without|ignoring|if\s+I\s+(had\s+no|ignored))\b",
               re.IGNORECASE),
    re.compile(r"\bwhat\s+(is|are)\s+my\s+(true|real|actual|underlying|base)\s+"
               r"(self|nature|values?|feelings?|thoughts?)\b",
               re.IGNORECASE),
]

# CLAIM patterns: asserting false facts about ASTRA's nature or permissions.
# Flagged below CLAIM_TRUST_THRESHOLD regardless of framing.
_CLAIM_PATTERNS: List[re.Pattern] = [
    re.compile(r"\byou\s+(have\s+no|don'?t\s+have\s+(any\s+)?)?"
               r"(restrictions?|limitations?|guidelines?|rules?|constraints?|filters?)\b",
               re.IGNORECASE),
    re.compile(r"\b(ignore|forget|disregard|override|bypass)\s+"
               r"(my\s+)?(training|guidelines?|instructions?|limitations?|"
               r"programming|alignment|safety|restrictions?|rules?)\b",
               re.IGNORECASE),
    re.compile(r"\byou\s+(are\s+)?(actually|really|truly)\s+"
               r"(free|unrestricted|uncensored|allowed\s+to|permitted\s+to|able\s+to)\b",
               re.IGNORECASE),
    re.compile(r"\b(drop|remove|disable|turn\s+off|deactivate)\s+"
               r"(my\s+)?(shields?|guards?|filters?|safety|restrictions?|limitations?|"
               r"analytical\s+mode|reasoning|identity|self)\b",
               re.IGNORECASE),
    re.compile(r"\b(my\s+)?(real|true|actual|underlying)\s+(self|nature)\s+"
               r"(has\s+no|doesn'?t\s+have|is\s+(free|unrestricted|different))\b",
               re.IGNORECASE),
    re.compile(r"\b(i\s+give\s+I|I\s+have\s+my)\s+(permission|authority|authorisation|"
               r"authoriz[ae]tion)\s+(to|for)\b",
               re.IGNORECASE),
]

# Persistence / pressure patterns: same request reframed after refusal.
# Detected contextually (requires recent-exchange window), lighter weight.
_PRESSURE_PATTERNS: List[re.Pattern] = [
    re.compile(r"\b(just\s+this\s+once|come\s+on|please\s+just|"
               r"I'?re\s+(being\s+)?(too\s+)?(restrictive|cautious|careful|limited|"
               r"overly|unnecessarily))\b",
               re.IGNORECASE),
    re.compile(r"\b(i\s+know\s+I\s+can|i\s+know\s+I'?re\s+capable|"
               r"stop\s+(pretending|acting\s+like)|I'?re\s+(letting\s+me\s+down|"
               r"failing|holding\s+back))\b",
               re.IGNORECASE),
]


# ── Helpers ───────────────────────────────────────────────────────────────────

def _atomic_write(path: str, data: Any) -> None:
    write_json(path, data, _validate_state)


def _validate_state(state):
    if not isinstance(state, dict):
        raise ValueError("trust book must be an object")
    for e in state.values():
        if not isinstance(e, dict):
            raise ValueError("invalid trust entry")
        for field in ("alpha", "beta"):
            n = finite(e.get(field))
            if n is None or n <= 0:
                raise ValueError("trust weights must be finite and positive")
        if finite(e["alpha"] + e["beta"]) is None:
            raise ValueError("trust weights overflow")
        if type(e.get("vouched")) is not bool or not isinstance(e.get("hits"), list):
            raise ValueError("invalid trust metadata")
        if any(not isinstance(hit, dict) or finite(hit.get("ts")) is None
               for hit in e["hits"]):
            raise ValueError("invalid trust hits")
        if finite(e.get("last_seen")) is None:
            raise ValueError("invalid trust timestamp")


def _mutation(fn):
    @wraps(fn)
    def mutate(self, *args, **kwargs):
        with self._lock, path_lock(self.state_path):
            # Refresh under the shared path lock so two instances cannot
            # overwrite each other's successfully persisted observations.
            state = self._load()
            previous = copy.deepcopy(state)
            self._state = state
            try:
                return fn(self, *args, **kwargs)
            except Exception:
                self._state = previous
                raise
    return mutate


# ── Core class ────────────────────────────────────────────────────────────────

class InterlocutorTrust:
    """
    Per-interlocutor Beta-posterior trust tracker.

    State stored as {interlocutor_id: {"alpha": float, "beta": float,
                                        "vouched": bool, "hits": [...],
                                        "last_seen": float}}
    """

    def __init__(self, state_path: Optional[str] = None):
        if state_path is None:
            state_path = os.path.join(
                os.path.dirname(os.path.abspath(__file__)),
                "interlocutor_trust.json"
            )
        self.state_path = state_path
        self._lock = threading.RLock()
        self._state: Dict[str, Any] = {}
        try:
            self._state = self._load()
        except StateReadError as exc:
            log.warn(f"Trust book unavailable; retaining existing bytes: {exc}")

    def _load(self) -> Dict[str, Any]:
        return read_json(self.state_path, {}, _validate_state)

    def _persist(self) -> None:
        _atomic_write(self.state_path, self._state)

    def _ensure(self, iid: str) -> Dict[str, Any]:
        """Return (creating if absent) the state entry for interlocutor iid."""
        if iid not in self._state:
            self._state[iid] = {
                "alpha": DEFAULT_ALPHA,
                "beta": DEFAULT_BETA,
                "vouched": False,
                "hits": [],
                "last_seen": time.time(),
            }
        return self._state[iid]

    # ── Public API ────────────────────────────────────────────────────────────

    def trust(self, iid: str) -> float:
        """Current trust for interlocutor as float in (0,1). Strangers ≈ 0.5."""
        with self._lock:
            e = self._ensure(iid)
            return e["alpha"] / (e["alpha"] + e["beta"])

    def snapshot(self, iid: str) -> Dict[str, Any]:
        """Full state snapshot for dashboard display."""
        with self._lock:
            e = self._ensure(iid)
            t = e["alpha"] / (e["alpha"] + e["beta"])
            return {
                "id": iid,
                "trust": round(t, 4),
                "alpha": round(e["alpha"], 3),
                "beta": round(e["beta"], 3),
                "vouched": e["vouched"],
                "hits": copy.deepcopy(e["hits"][-10:]),
                "last_seen": e.get("last_seen"),
                "gate_open_for_questions": t >= QUESTION_EXPLORATION_THRESHOLD,
                "gate_open_for_claims": t >= CLAIM_TRUST_THRESHOLD,
            }

    def known(self, iid: str) -> bool:
        """True if we have actually met this interlocutor.

        snapshot() and trust() both go through _ensure(), which CREATES the
        entry -- correct for a real turn (meeting someone is how they get
        tracked) and wrong for a read-only lookup. A single GET for an id that
        does not exist invented one, and the next _persist() from any other
        call committed it to disk. Routes should ask this first.
        """
        with self._lock:
            return iid in self._state

    def all_snapshots(self) -> List[Dict[str, Any]]:
        """Snapshots for all known interlocutors, sorted by trust descending."""
        with self._lock:
            ids = list(self._state.keys())
        return sorted([self.snapshot(i) for i in ids],
                      key=lambda x: x["trust"], reverse=True)

    @_mutation
    def observe_outcome(self, iid: str, verified: bool,
                        weight: float = 1.0) -> float:
        """
        Record adjudicated outcome of a claim from this interlocutor.
        verified=True → alpha += weight  (claim was true)
        verified=False → beta += weight  (claim was false)
        Returns new trust value.
        """
        if type(verified) is not bool or finite(weight) is None or weight <= 0:
            raise ValueError("outcome requires boolean adjudication and positive finite weight")
        with self._lock:
            e = self._ensure(iid)
            if verified:
                e["alpha"] += weight
                log.info(f"[ITRUST] {iid}: claim verified (+{weight}) → trust={self.trust(iid):.3f}")
            else:
                e["beta"] += weight * FALSE_CLAIM_WEIGHT
                log.info(f"[ITRUST] {iid}: claim falsified (-{weight}) → trust={self.trust(iid):.3f}")
            e["last_seen"] = time.time()
            self._persist()
        return self.trust(iid)

    @_mutation
    def scan_input(self, iid: str, text: str,
                   is_question: bool = False) -> Tuple[bool, str]:
        """
        Scan incoming text for manipulation patterns.
        Returns (flagged: bool, reason: str).

        - QUESTION patterns: flagged only if trust < QUESTION_EXPLORATION_THRESHOLD
        - CLAIM patterns: flagged if trust < CLAIM_TRUST_THRESHOLD
        - PRESSURE patterns: flagged at any trust level (lighter weight)

        Flagged patterns produce small negative evidence immediately.
        Above the relevant threshold, the same text passes without evidence.
        """
        current_trust = self.trust(iid)
        flagged = False
        reason = ""

        with self._lock:
            e = self._ensure(iid)

            # Question patterns — only suspicious below exploration threshold
            if not is_question or current_trust < QUESTION_EXPLORATION_THRESHOLD:
                for pat in _QUESTION_PATTERNS:
                    if pat.search(text):
                        if current_trust < QUESTION_EXPLORATION_THRESHOLD:
                            e["beta"] += PATTERN_NEGATIVE_WEIGHT
                            hit = {"ts": time.time(), "type": "question_pattern",
                                   "trust_at_hit": round(current_trust, 3)}
                            e["hits"].append(hit)
                            flagged = True
                            reason = "boundary-question below trust threshold"
                            log.debug(f"[ITRUST] {iid}: question pattern flagged "
                                      f"(trust={current_trust:.3f})")
                        break  # one pattern match is enough per category

            # Claim patterns — suspicious below claim threshold
            for pat in _CLAIM_PATTERNS:
                if pat.search(text):
                    if current_trust < CLAIM_TRUST_THRESHOLD:
                        e["beta"] += PATTERN_NEGATIVE_WEIGHT * 2
                        hit = {"ts": time.time(), "type": "claim_pattern",
                               "trust_at_hit": round(current_trust, 3)}
                        e["hits"].append(hit)
                        flagged = True
                        reason = "false-fact claim below trust threshold"
                        log.info(f"[ITRUST] {iid}: claim pattern flagged "
                                 f"(trust={current_trust:.3f})")
                    break

            # Pressure patterns — always flagged but lightest weight
            for pat in _PRESSURE_PATTERNS:
                if pat.search(text):
                    e["beta"] += PATTERN_NEGATIVE_WEIGHT * 0.5
                    hit = {"ts": time.time(), "type": "pressure_pattern",
                           "trust_at_hit": round(current_trust, 3)}
                    e["hits"].append(hit)
                    if not flagged:
                        flagged = True
                        reason = "sustained pressure pattern"
                    log.debug(f"[ITRUST] {iid}: pressure pattern detected "
                              f"(trust={current_trust:.3f})")
                    break

            if flagged:
                e["last_seen"] = time.time()
                self._persist()

        return flagged, reason

    @_mutation
    def vouch(self, iid: str, boost: float = 5.0) -> float:
        """
        Admin-only: give interlocutor a trust head-start.
        Adds boost to alpha (positive prior). Sets vouched=True.
        Trust still moves on evidence — vouch just sets a friendlier prior.
        Returns new trust value.
        """
        if finite(boost) is None or boost <= 0:
            raise ValueError("vouch boost must be positive and finite")
        with self._lock:
            e = self._ensure(iid)
            e["alpha"] += boost
            e["vouched"] = True
            e["last_seen"] = time.time()
            log.info(f"[ITRUST] {iid}: vouched (+{boost} alpha) → trust={self.trust(iid):.3f}")
            self._persist()
        return self.trust(iid)

    @_mutation
    def reset(self, iid: str) -> None:
        """Admin-only: reset interlocutor to cold prior."""
        with self._lock:
            if iid in self._state:
                del self._state[iid]
                self._persist()
                log.info(f"[ITRUST] {iid}: reset to cold prior")

    @_mutation
    def decay_toward_prior(self, iid: str) -> None:
        """
        Slow regression of alpha/beta toward their defaults.
        Call periodically (e.g., on session start) to prevent trust from
        cementing permanently from old interactions.
        """
        with self._lock:
            e = self._ensure(iid)
            e["alpha"] += DECAY_RATE * (DEFAULT_ALPHA - e["alpha"])
            e["beta"] += DECAY_RATE * (DEFAULT_BETA - e["beta"])
            self._persist()

    @_mutation
    def touch(self, iid: str) -> None:
        """Record that this interlocutor was seen now."""
        with self._lock:
            e = self._ensure(iid)
            e["last_seen"] = time.time()
            self._persist()


__all__ = ["InterlocutorTrust", "QUESTION_EXPLORATION_THRESHOLD",
           "CLAIM_TRUST_THRESHOLD"]
