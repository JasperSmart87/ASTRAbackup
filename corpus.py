"""
corpus.py -- Phase 5.0 arc corpus harvester (the data curator).

Persists candidate (context -> successfully executed command) pairs. Critic
advantage describes execution-policy surprise, not scientific truth or completed
user goals. Experiment candidates require a source-bound native execution receipt.
Every saved arc explicitly retains unverified claim status; these candidates are
not the reviewed dataset used by the current adaptive-learning trainer.

Pure JSONL, atomic append (Run 44 rule), inspectable, deletable. This module only
SAVES data; training is P5.2. Deleting training_corpus.jsonl does not affect
ASTRA's behavior.

Success and a high execution advantage are admission filters, not certification
that the generated program measures its proposed claim. Kill-switch:
ASTRA_CORPUS_HARVEST=0.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import re
import tempfile
import threading
import time
import uuid
from typing import Any, Dict, Optional
from atomic_io import replace_with_retry as _durable_replace  # WinError 5 race: see atomic_io

log = logging.getLogger("corpus")
_WRITE_LOCK = threading.RLock()

# Outcomes that mean the arc did NOT accomplish anything -- never harvest these,
# even if some upstream miscredit assigned positive advantage. verdict==confirmed
# + advantage gate should already exclude them; this is belt-and-suspenders.
FAILURE_OUTCOMES = frozenset({
    "COMMAND_FAILURE", "ABORTED", "ABORTED_BY_PREFLIGHT",
    "ABORTED_BY_VERIFICATION", "PREFLIGHT_ABORT", "ERROR", "CRASH",
    "REFUSED", "GUARANTEED_CRASH", "TIMEOUT", "NONE", "FAILURE",
})

# Only ARTIFACT-PRODUCING verbs are worth distilling into weights. The
# command-emission skill (Run 42's ceiling) is "emit a clean, runnable command
# that DOES something" -- not "run another RESEARCH query". Live 2026-07-21
# 12:xx: the harvester was keeping DRAFT/READ/HYPOTHESIZE arcs that scored
# positive advantage only because the critic under-predicted that cell (noise,
# not merit), plus arbiter-forced fallbacks (RESEARCH->DRAFT substitutions).
# Training on those would distill the research loop itself. Gate to the verbs
# that leave a real artifact. CONFIG: ASTRA_CORPUS_VERBS.
_TRIVIAL_CODE_LINES = frozenset({"pass", "..."})


def _productive_verbs() -> frozenset:
    raw = os.environ.get("ASTRA_CORPUS_VERBS", "EXPERIMENT,PATCH,FORGE,WRITE")
    return frozenset(v.strip().upper() for v in raw.split(",") if v.strip())


def _command_verb(final_command: str) -> str:
    head = str(final_command or "").strip()
    for sep in (":", "|"):
        if sep in head:
            head = head.split(sep, 1)[0]
    return head.strip().upper()


def _has_real_code(final_command: str) -> bool:
    """True if the command body carries at least one non-trivial code line --
    not just a name/path, a comment, pass, ellipsis, a docstring delimiter, or a
    TODO stub. Blocks FORGE-a-TODO-stub arcs from the training corpus."""
    body = str(final_command or "")
    if ":" in body:
        body = body.split(":", 1)[1]
    parts = body.split("|")
    code = "|".join(parts[1:]) if len(parts) > 1 else parts[0]
    for line in code.replace(";", "\n").splitlines():
        st = line.strip()
        if not st:
            continue
        if st.startswith("#"):
            continue
        if st in _TRIVIAL_CODE_LINES:
            continue
        if set(st) <= {chr(34), chr(39)}:   # a line that is only quote chars (docstring fence)
            continue
        if st.upper().startswith("TODO"):
            continue
        return True
    return False


def is_productive_command(final_command: str) -> bool:
    """Distillation-worthy only if the verb produces an artifact AND the body is
    real code (not a stub). Kill-switch: ASTRA_CORPUS_VERB_GATE=0."""
    if os.environ.get("ASTRA_CORPUS_VERB_GATE", "1") == "0":
        return True
    if _command_verb(final_command) not in _productive_verbs():
        return False
    return _has_real_code(final_command)


def _cfg(key: str, default: str) -> str:
    # config.py seeds these into os.environ at import (setdefault); a shell
    # override always wins. Robust when config isn't imported (tests).
    return str(os.environ.get(key, default))


def _corpus_path() -> str:
    return _cfg("ASTRA_CORPUS_PATH", "training_corpus.jsonl")


def _adv_min() -> float:
    try:
        value = float(_cfg("ASTRA_CORPUS_ADV_MIN", "0.15"))
        return value if math.isfinite(value) else 0.15
    except (TypeError, ValueError):
        return 0.15


def _enabled() -> bool:
    return _cfg("ASTRA_CORPUS_HARVEST", "1") != "0"


def _is_num(x: Any) -> bool:
    try:
        return not isinstance(x, bool) and math.isfinite(float(x))
    except (TypeError, ValueError):
        return False


def _dedup_key(context: str, final_command: str) -> str:
    h = hashlib.sha256()
    h.update((context or "").strip().encode("utf-8", "replace"))
    h.update(b"\x00")
    h.update((final_command or "").strip().encode("utf-8", "replace"))
    return h.hexdigest()


def command_digest(final_command: str) -> str:
    """Bind a native receipt capture to the exact dispatched command."""
    return hashlib.sha256(str(final_command or "").strip().encode("utf-8")).hexdigest()


def _experiment_provenance(final_command: str, receipt: Any,
                           receipt_command_sha256: str) -> Optional[Dict[str, Any]]:
    """Verify execution provenance, never infer claim truth from measurements."""
    if receipt_command_sha256 != command_digest(final_command):
        return None
    try:
        from experiment_receipts import validate_execution_receipt
        verified = validate_execution_receipt(receipt)
    except (ImportError, TypeError, ValueError):
        return None
    if verified.get("returncode") != 0:
        return None
    return {"verification": "execution_receipt", "command_sha256": receipt_command_sha256,
            "run_id": verified["run_id"], "source_sha256": verified["source"]["sha256"],
            "receipt_sha256": verified["receipt_sha256"],
            "measurements": verified["measurements"], "receipt": verified}


def _existing_keys(path: str) -> set:
    keys: set = set()
    if not os.path.isfile(path):
        return keys
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue
                k = rec.get("dedup")
                if k:
                    keys.add(k)
    except OSError as _e:
        # Dedup is a read-modify-write precondition, not an optional hint.
        # harvest_arc catches this error without touching existing records.
        raise
    return keys


def is_curated(outcome: Any, advantage: Any, verdict: Any,
               adv_min: Optional[float] = None) -> bool:
    """Execution-policy filter; success does not confirm scientific claims.

    Accept the historical caller token ``confirmed`` as an execution request;
    persisted records normalize it to ``execution_succeeded`` with claims unverified.
    """
    if adv_min is None:
        adv_min = _adv_min()
    if isinstance(advantage, bool):
        return False
    try:
        adv = float(advantage)
        threshold = float(adv_min)
    except (TypeError, ValueError):
        return False
    if str(verdict).strip().lower() not in {"confirmed", "execution_succeeded"}:
        return False
    if not math.isfinite(adv) or not math.isfinite(threshold) or adv < threshold:
        return False
    # Omega passes either a direct result or dream.py's exact history envelope:
    # Step N [VERB]: command-summary -> result. Success mentioned in arbitrary
    # prose/commands is not a successful outcome. Preserve this real producer.
    oc = str(outcome or "").strip().upper()
    if oc.startswith('STEP '):
        match = re.match(r'^STEP \d+ \[[^\]\r\n]+\]: [^\r\n]*? -> (.*)$', oc, re.S)
        if not match:
            return False
        oc = match[1].strip()
    oc = re.sub(r'^\[[A-Z0-9_]+\]\s*:?[ \t]*', '', oc)
    if not re.match(r'^SUCCESS(?=$|[\s:.\[])', oc):
        return False
    if any(marker in oc for marker in ('[CHAIN HALTED', '-> ERROR:', '→ ERROR:',
            '-> FAILED', '→ FAILED', 'TEST → FAIL', 'TRACEBACK (MOST RECENT CALL LAST)')):
        return False
    return True


def _atomic_append(path: str, line: str) -> None:
    """Read-existing + write-all-to-temp + os.replace. O(n) per write, but the
    corpus is small and crash-safety beats speed (Run 44 atomic-write rule)."""
    with _WRITE_LOCK:
        existing = b""
        if os.path.isfile(path):
            # An unreadable prior corpus must never become an empty corpus.
            # Preserve bytes of even malformed historical rows losslessly.
            with open(path, 'rb') as fh:
                existing = fh.read()
        if existing and not existing.endswith(b"\n"):
            existing += b"\n"
        data = existing + line.encode('utf-8') + b"\n"
        d = os.path.dirname(os.path.abspath(path)) or "."
        fd, tmp = tempfile.mkstemp(dir=d, prefix=".corpus_", suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
            _durable_replace(tmp, path)
        finally:
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass


def harvest_arc(*, context: str, final_command: str, outcome: str,
                advantage: Any, verdict: str, mode: str = "",
                state: Optional[Dict[str, Any]] = None,
                damaged: Optional[str] = None, reward: Any = None,
                healed_by: str = "none", tags: Any = None,
                execution_receipt: Optional[Dict[str, Any]] = None,
                receipt_command_sha256: str = "",
                path: Optional[str] = None) -> Optional[str]:
    """Persist ONE curated arc. Returns the record's arc_id if written, else None
    (disabled, empty, filtered, or duplicate). NEVER raises -- harvesting must
    never take down a dream cycle."""
    try:
        if not _enabled():
            return None
        if not (final_command or "").strip():
            return None
        if not is_curated(outcome, advantage, verdict):
            return None
        if not is_productive_command(final_command):
            return None
        if os.environ.get("ASTRA_EVIDENCE_TRAIN", "0").strip() == "1":
            import evidence_link as _et
            if _et.context_is_placeholder(context):
                return None
            if isinstance(state, dict) and _et.context_is_placeholder(str(state.get("situation") or "")):
                state = {key: value for key, value in state.items() if key != "situation"}
        if reward is not None and not _is_num(reward):
            return None
        provenance = {"verification": "executor_result",
                      "command_sha256": command_digest(final_command),
                      "outcome_sha256": hashlib.sha256(str(outcome or "").encode("utf-8")).hexdigest(),
                      "measurements": {}, "run_id": None, "source_sha256": None}
        if _command_verb(final_command) == "EXPERIMENT":
            provenance = _experiment_provenance(final_command, execution_receipt, receipt_command_sha256)
            if provenance is None:
                return None
        p = path or _corpus_path()
        key = _dedup_key(context, final_command)
        arc_id = str(uuid.uuid4())
        rec = {
            "ts": round(time.time(), 3),
            "arc_id": arc_id,
            "mode": str(mode or ""),
            "state": state or {},
            "context": (context or "").strip(),
            "damaged": (damaged.strip() if isinstance(damaged, str) and damaged.strip() else None),
            "final_command": (final_command or "").strip(),
            "outcome": str(outcome or "").strip(),
            "reward": (float(reward) if _is_num(reward) else None),
            "advantage": float(advantage),
            "verdict": "execution_succeeded",
            "candidate_kind": "execution_policy",
            "claim_status": "unverified",
            "provenance": provenance,
            "healed_by": str(healed_by or "none"),
            "tags": list(tags) if tags else [],
            "dedup": key,
        }
        # Serialize dedup and append together. This coordinates writers in
        # this process; independent processes require external ownership.
        line = json.dumps(rec, ensure_ascii=False, allow_nan=False)
        with _WRITE_LOCK:
            if key in _existing_keys(p):
                return None
            _atomic_append(p, line)
        return arc_id
    except Exception as _e:  # noqa: BLE001 - never crash the loop over data capture
        log.warning(f"[corpus] harvest suppressed: {_e}")
        return None


def count_records(path: Optional[str] = None) -> int:
    p = path or _corpus_path()
    if not os.path.isfile(p):
        return 0
    n = 0
    try:
        with open(p, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if line.strip():
                    n += 1
    except OSError as _e:
        log.warning(f"[corpus] count suppressed: {_e}")
        return 0
    return n
