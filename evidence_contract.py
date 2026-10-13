"""evidence_contract.py -- shared evidence, identity and clock contracts (W02).

An adapter, not a new store. It wraps what already arrives (body packets,
world reports, receipts) in envelopes that say who produced a thing, on
which clock it was observed, when it was received, what kind of source it
is, and whether a value is a measurement, a missing reading or an invalid
one. Nothing here invents a value: an out-of-range number is rejected with
its reason, not clamped; a missing channel stays missing; a late packet goes
to history without displacing what is newer; a heartbeat does not make a
stale sensor current; a receipt's age is never reported as a measured age.

Existing read interfaces are untouched. Callers that ignore the envelope
behave as before. Rollback is: stop attaching envelopes.
"""
from __future__ import annotations

import hashlib
from copy import deepcopy
import json
import math
import os
import time
import threading
import uuid
from typing import Any, Dict, Iterable, Optional

SCHEMA_VERSION = 1
AGENT_ID = "astra"

# One id per process. A restart is a new boot; the ledger in sleep_ledger.py
# says how the previous one ended. This never leaves the process boundary.
BOOT_ID = uuid.uuid4().hex
BOOT_AT = time.time()

CLOCK_DOMAINS = ("wall", "monotonic", "vessel", "commit_order")
SOURCE_CATEGORIES = ("sensor", "simulation", "native_inference", "retrieved_instruction",
                     "user", "system", "unknown")
OBSERVATION_STATUS = ("current_observed", "last_observed", "missing", "stale", "invalid",
                      "predicted", "conflicting")


def _finite(value) -> bool:
    try:
        return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
    except (OverflowError, ValueError):
        return False


# ---------------------------------------------------------------- identity

def branch_id() -> str:
    """The canonical instance unless a research branch names itself."""
    return (os.environ.get("ASTRA_BRANCH_ID") or "canonical").strip()[:64]


def model_identity() -> Dict[str, Any]:
    """What the architect is, as far as the disk says. Changing this must not
    rewrite agent, boot or branch identity (T023); it is its own field."""
    path = (os.environ.get("ASTRA_ARCHITECT_MODEL_PATH") or "").strip()
    out: Dict[str, Any] = {"mode": (os.environ.get("ASTRA_LLM_MODE") or "").strip() or None,
                           "path": os.path.basename(path.rstrip("\\/")) if path else None,
                           "config_hash": None}
    cfg = os.path.join(path, "config.json") if path else ""
    if cfg and os.path.isfile(cfg):
        try:
            with open(cfg, "rb") as fh:
                out["config_hash"] = hashlib.sha256(fh.read()).hexdigest()[:16]
        except OSError:
            pass
    return out


def identity() -> Dict[str, Any]:
    return {"agent_id": AGENT_ID, "boot_id": BOOT_ID, "boot_at": BOOT_AT,
            "branch_id": branch_id(), "model": model_identity(), "schema_version": SCHEMA_VERSION}


# ---------------------------------------------------------------- observations

def observation(quantity: str, value, *, units: str, source: str, source_category: str,
                observed_time=None, clock_domain: str = "wall", received_time=None,
                lower=None, upper=None, version=None, publisher_id=None,
                uncertainty=None, quality=None) -> Dict[str, Any]:
    """One quantity, with its status. Zero is a measurement (T009). None is
    missing. Non-finite or out-of-range is invalid and kept as reported, with
    the reason, never clamped (T017)."""
    if source_category not in SOURCE_CATEGORIES:
        source_category = "unknown"
    if clock_domain not in CLOCK_DOMAINS:
        raise ValueError(f"unknown clock domain {clock_domain!r}")
    row: Dict[str, Any] = {
        "quantity": str(quantity)[:80], "value_or_null": None, "reported": value, "units": str(units)[:32],
        "source": str(source)[:80], "source_category": source_category,
        "observed_time": observed_time if _finite(observed_time) else None, "clock_domain": clock_domain,
        "received_time": received_time if _finite(received_time) else None,
        "status": None, "reason": None, "version": version, "publisher_id": publisher_id,
        "uncertainty": uncertainty if _finite(uncertainty) else None, "quality": quality,
    }
    if value is None:
        row["status"], row["reason"] = "missing", "no value reported"
    elif not _finite(value):
        row["status"], row["reason"] = "invalid", f"not a finite number: {value!r}"
    elif lower is not None and value < lower:
        row["status"], row["reason"] = "invalid", f"{value} is below the lower bound {lower}"
    elif upper is not None and value > upper:
        row["status"], row["reason"] = "invalid", f"{value} is above the upper bound {upper}"
    else:
        row["value_or_null"], row["status"] = value, "current_observed"
    if row["observed_time"] is None and row["status"] == "current_observed":
        row["reason"] = "observed time unknown; received time is not a measured age"
    return row


def freshness(observed_time, now, *, fresh_seconds: float, clock_domain: str = "wall") -> Dict[str, Any]:
    """Age of ONE source on ITS clock. Nothing else can vouch for it (T021)."""
    if not _finite(fresh_seconds) or fresh_seconds < 0 or clock_domain not in CLOCK_DOMAINS:
        return {'age_s': None, 'current': False, 'reason': 'invalid freshness window or clock'}
    if not _finite(observed_time) or not _finite(now):
        return {"age_s": None, "current": False, "reason": "no observed time"}
    age = now - observed_time
    if age < 0:
        return {"age_s": round(age, 3), "current": False, "reason": "observed time is in the future on this clock"}
    return {"age_s": round(age, 3), "current": age <= fresh_seconds, "clock_domain": clock_domain,
            "reason": None if age <= fresh_seconds else f"older than {fresh_seconds} s"}


def per_source_freshness(sources: Dict[str, Dict[str, Any]], now) -> Dict[str, Dict[str, Any]]:
    """{name: {observed_time, fresh_seconds, clock_domain}} -> freshness per name.
    A live heartbeat entry is one source among others; it does not refresh a
    camera or a body measurement."""
    return {name: freshness(spec.get("observed_time"), now, fresh_seconds=float(spec.get("fresh_seconds", 10)),
                            clock_domain=spec.get("clock_domain", "wall"))
            for name, spec in sources.items()}


def admit(current: Optional[Dict[str, Any]], incoming: Dict[str, Any]) -> Dict[str, Any]:
    """Late arrival enriches history without replacing newer current state (T019).
    Returns {'current': ..., 'history': [...], 'late': bool}. Clocks must match."""
    if (not isinstance(incoming, dict) or incoming.get('status') != 'current_observed'
            or not _finite(incoming.get('value_or_null')) or not _finite(incoming.get('observed_time'))
            or incoming.get('clock_domain') not in CLOCK_DOMAINS):
        return {'current': current, 'history': [incoming], 'late': None,
                'reason': 'invalid or untimed observation retained only in history'}
    if current is None:
        return {"current": incoming, "history": [], "late": False, "reason": None}
    if current.get("clock_domain") != incoming.get("clock_domain"):
        return {"current": current, "history": [incoming], "late": None,
                "reason": "different clock domains cannot be ordered against each other"}
    t_cur, t_in = current.get("observed_time"), incoming.get("observed_time")
    if not _finite(t_in) or not _finite(t_cur):
        return {"current": current, "history": [incoming], "late": None, "reason": "observed time missing; kept as history"}
    if t_in > t_cur:
        older = dict(current, status="last_observed")
        return {"current": incoming, "history": [older], "late": False, "reason": None}
    return {"current": current, "history": [dict(incoming, status="last_observed")], "late": True,
            "reason": "arrived after a newer observation"}


def alignment(a: Dict[str, Any], b: Dict[str, Any], *, offset_uncertainty_s=None) -> Dict[str, Any]:
    """Two observations, possibly on different clocks. The gap between them is
    only known when they share a clock; otherwise the alignment error is
    stated, not hidden (T020)."""
    ta, tb = a.get("observed_time"), b.get("observed_time")
    if not (_finite(ta) and _finite(tb)):
        return {"gap_s": None, "aligned": False, "reason": "an observed time is missing"}
    if a.get("clock_domain") == b.get("clock_domain"):
        return {"gap_s": round(tb - ta, 3), "aligned": True, "alignment_error_s": 0.0, "reason": None}
    if _finite(offset_uncertainty_s):
        return {"gap_s": round(tb - ta, 3), "aligned": False, "alignment_error_s": float(offset_uncertainty_s),
                "reason": "different clocks; gap carries the stated alignment error"}
    return {"gap_s": None, "aligned": False, "alignment_error_s": None,
            "reason": "different clocks with no known offset; no gap can be stated"}


def receipt_age(received_time, now) -> Dict[str, Any]:
    """How long since we received it. Explicitly NOT how old the measurement is."""
    if not (_finite(received_time) and _finite(now)):
        return {"receipt_age_s": None, "is_measured_age": False}
    return {"receipt_age_s": round(now - received_time, 3), "is_measured_age": False}


def comparable(a: Dict[str, Any], b: Dict[str, Any]) -> Dict[str, Any]:
    """May these two be compared? Publisher, version, quantity and units must
    match; otherwise the reason is returned (T022)."""
    reasons = []
    for key, label in (("quantity", "different quantities"), ("units", "different units"),
                       ("publisher_id", "publisher changed"), ("version", "measurement version changed")):
        va, vb = a.get(key), b.get(key)
        if key in ("publisher_id", "version") and (va is None or vb is None):
            reasons.append(f"{key} unavailable")
        elif va != vb:
            reasons.append(label)
    if a.get("clock_domain") != b.get("clock_domain"):
        reasons.append("different clock domains")
    for side, row in (("first", a), ("second", b)):
        if row.get('status') not in ('current_observed', 'last_observed') or not _finite(row.get('value_or_null')):
            reasons.append(f"{side} value {row.get('status') or 'unknown'}")
    return {"comparable": not reasons, "reasons": reasons}


# ---------------------------------------------------------------- events

def payload_hash(payload: Dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:16]


def envelope(event_type: str, payload: Dict[str, Any], *, producer_id: str, source_category: str,
             observed_time=None, clock_domain: str = "wall", received_time=None,
             dedup_key: Optional[str] = None, event_id: Optional[str] = None,
             publisher_id=None, ownership_epoch=None, measurement_version=None,
             trigger_event_id=None, evidence_ids: Optional[Iterable[str]] = None) -> Dict[str, Any]:
    """The event contract from the pack, filled from what we actually know.
    committed_sequence is None here: acceptance order belongs to the ledger (W03)."""
    if source_category not in SOURCE_CATEGORIES:
        raise ValueError(f"unknown source category {source_category!r}")
    if clock_domain not in CLOCK_DOMAINS:
        raise ValueError(f"unknown clock domain {clock_domain!r}")
    if not isinstance(payload, dict):
        raise ValueError('event payload must be an object')
    payload = deepcopy(payload)
    ident = identity()
    received = received_time if _finite(received_time) else time.time()
    body = json.dumps(payload, sort_keys=True, default=str)
    dedup = dedup_key or hashlib.sha256(f"{producer_id}|{event_type}|{body}".encode("utf-8")).hexdigest()[:24]
    return {
        "event_id": event_id or uuid.uuid4().hex, "event_type": str(event_type)[:64],
        "schema_version": SCHEMA_VERSION, "agent_id": ident["agent_id"], "branch_id": ident["branch_id"],
        "boot_id": ident["boot_id"], "producer_id": str(producer_id)[:80], "producer_dedup_key": dedup,
        "committed_sequence": None,
        "observed_time": observed_time if _finite(observed_time) else None, "clock_domain": clock_domain,
        "received_time_utc": received, "source_category": source_category, "payload": payload,
        "publisher_id": publisher_id, "ownership_epoch": ownership_epoch,
        "measurement_version": measurement_version, "model_hash": ident["model"]["config_hash"],
        "trigger_event_id": trigger_event_id, "evidence_ids": list(evidence_ids or []),
        "payload_hash": payload_hash(payload),
    }


REQUIRED_EVENT_FIELDS = ("event_id", "event_type", "schema_version", "agent_id", "branch_id", "boot_id",
                         "producer_id", "producer_dedup_key", "observed_time", "clock_domain",
                         "received_time_utc", "source_category", "payload")


def validate_event(event: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(event, dict):
        return {'valid': False, 'problems': ['event must be an object']}
    missing = [k for k in REQUIRED_EVENT_FIELDS if k not in event]
    problems = list(f"missing {k}" for k in missing)
    for field in ('event_id', 'event_type', 'agent_id', 'branch_id', 'boot_id', 'producer_id', 'producer_dedup_key'):
        if not isinstance(event.get(field), str) or not event[field].strip():
            problems.append(f'{field} must be a nonempty string')
    if isinstance(event.get('schema_version'), bool) or event.get('schema_version') != SCHEMA_VERSION:
        problems.append('unsupported schema version')
    if not isinstance(event.get('payload'), dict):
        problems.append('payload must be an object')
    elif 'payload_hash' in event:
        try:
            if event['payload_hash'] != payload_hash(event['payload']):
                problems.append('payload hash mismatch')
        except (ValueError, TypeError, OverflowError):
            problems.append('payload cannot be hashed')
    if event.get("clock_domain") not in CLOCK_DOMAINS:
        problems.append("unknown clock domain")
    if event.get("source_category") not in SOURCE_CATEGORIES:
        problems.append("unknown source category")
    if event.get("observed_time") is not None and not _finite(event.get("observed_time")):
        problems.append("observed time is not a finite number")
    if not _finite(event.get("received_time_utc")):
        problems.append("received time is not a finite number")
    return {"valid": not problems, "problems": problems}


class Dedup:
    """Repeated delivery of the same event is one event; the same id with a
    different payload is a conflict and is refused, never overwritten."""
    def __init__(self):
        self.seen: Dict[str, str] = {}
        self._lock = threading.RLock()

    def check(self, event: Dict[str, Any]) -> Dict[str, Any]:
        validation = validate_event(event)
        key = event.get('event_id') if isinstance(event, dict) else None
        digest = payload_hash(event['payload']) if isinstance(event, dict) and isinstance(event.get('payload'), dict) else None
        with self._lock:
            if not validation['valid']:
                return {'accept': False, 'duplicate': False,
                        'conflict': isinstance(key, str) and key in self.seen and self.seen[key] != digest,
                        'reason': 'invalid event: ' + '; '.join(validation['problems'])}
            if key in self.seen:
                if self.seen[key] == digest:
                    return {"accept": False, "duplicate": True, "conflict": False, "reason": "already delivered"}
                return {"accept": False, "duplicate": False, "conflict": True,
                        "reason": "event id reused with a different payload"}
            self.seen[key] = digest
            return {"accept": True, "duplicate": False, "conflict": False, "reason": None}


# ---------------------------------------------------------------- adapters for what arrives today

def body_packet_envelope(packet: Dict[str, Any], *, received_time=None) -> Dict[str, Any]:
    """Wrap a renderer body packet. Its clock is the vessel's own (`t`, seconds
    since the page loaded); the wall time is when the server received it. The
    two are not the same clock and the envelope says so."""
    from body_telemetry import publisher_id
    schema = packet.get("bodySchema", {}) if isinstance(packet, dict) else {}
    version = schema.get("measurementVersion") if isinstance(schema, dict) else None
    t = packet.get("t") if isinstance(packet, dict) else None
    env = envelope("body_packet", {"keys": sorted(k for k in packet)[:40] if isinstance(packet, dict) else []},
                   producer_id=publisher_id(packet) or "unknown_publisher", source_category="simulation",
                   observed_time=t if _finite(t) else None, clock_domain="vessel",
                   received_time=received_time, publisher_id=publisher_id(packet), measurement_version=version)
    env["clock_note"] = ("observed_time is the vessel clock; received_time_utc is wall time at the server. "
                         "Their offset is not measured here; receipt age is not measured age.")
    return env


def native_claim(text: str, *, producer_id: str = "architect", received_time=None) -> Dict[str, Any]:
    """A sentence the model produced is native inference, not a sensor reading (T024)."""
    return envelope("native_claim", {"text": str(text)[:2000]}, producer_id=producer_id,
                    source_category="native_inference", received_time=received_time)


def retrieved_text(text: str, *, origin: str, received_time=None) -> Dict[str, Any]:
    """Something read back from memory or a file is a retrieved instruction or
    record. It carries no authority to act and is never a measurement (T024)."""
    return envelope("retrieved_text", {"text": str(text)[:2000], "origin": str(origin)[:200]},
                    producer_id=f"retrieval:{origin}"[:80], source_category="retrieved_instruction",
                    received_time=received_time)
