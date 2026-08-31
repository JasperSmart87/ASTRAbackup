"""
corpus.py -- Phase 5.0 arc corpus harvester (the data curator).

Persists (context -> verified-correct command) pairs that today evaporate into
run logs. Only arcs the already-calibrated critic certifies -- verdict-confirmed,
advantage >= ASTRA_CORPUS_ADV_MIN, and a non-failure outcome -- become training
pairs. The healed `damaged -> final_command` pairs are the SFT gold for the
command-emission skill Run 42 proved unreachable by prompting.

Pure JSONL, atomic append (Run 44 rule), inspectable, deletable. This module only
SAVES data; training is P5.2. Deleting training_corpus.jsonl does not affect
ASTRA's behavior.

Invariant (Run 39/40): curation is the emergent-misalignment firewall. Reward
hacks are already filtered UPSTREAM (Run 71 template guard, Phase 3 advantage
gates) so vacuous/hacked arcs never reach here; this module additionally refuses
anything not verdict-confirmed and high-advantage. Kill-switch:
ASTRA_CORPUS_HARVEST=0.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import tempfile
import time
import uuid
from typing import Any, Dict, Optional
from atomic_io import replace_with_retry as _durable_replace  # WinError 5 race: see atomic_io

log = logging.getLogger("corpus")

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
        return float(_cfg("ASTRA_CORPUS_ADV_MIN", "0.15"))
    except (TypeError, ValueError):
        return 0.15


def _enabled() -> bool:
    return _cfg("ASTRA_CORPUS_HARVEST", "1") != "0"


def _is_num(x: Any) -> bool:
    try:
        float(x)
        return True
    except (TypeError, ValueError):
        return False


def _dedup_key(context: str, final_command: str) -> str:
    h = hashlib.sha256()
    h.update((context or "").strip().encode("utf-8", "replace"))
    h.update(b"\x00")
    h.update((final_command or "").strip().encode("utf-8", "replace"))
    return h.hexdigest()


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
        log.warning(f"[corpus] dedup read suppressed: {_e}")
    return keys


def is_curated(outcome: Any, advantage: Any, verdict: Any,
               adv_min: Optional[float] = None) -> bool:
    """The curation filter -- the critic's judgment made explicit. Keep an arc
    only if it is verdict-confirmed, cleared the advantage bar, and its outcome
    is not a known failure class."""
    if adv_min is None:
        adv_min = _adv_min()
    try:
        adv = float(advantage)
    except (TypeError, ValueError):
        return False
    if str(verdict).strip().lower() != "confirmed":
        return False
    if adv < adv_min:
        return False
    oc = str(outcome or "").strip().upper().replace(" ", "_")
    if oc in FAILURE_OUTCOMES:
        return False
    return True


def _atomic_append(path: str, line: str) -> None:
    """Read-existing + write-all-to-temp + os.replace. O(n) per write, but the
    corpus is small and crash-safety beats speed (Run 44 atomic-write rule)."""
    existing = ""
    if os.path.isfile(path):
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                existing = fh.read()
        except OSError as _e:
            log.warning(f"[corpus] read-before-append suppressed: {_e}")
            existing = ""
    if existing and not existing.endswith("\n"):
        existing += "\n"
    data = existing + line + "\n"
    d = os.path.dirname(os.path.abspath(path)) or "."
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".corpus_", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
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
        p = path or _corpus_path()
        key = _dedup_key(context, final_command)
        if key in _existing_keys(p):
            return None
        arc_id = str(uuid.uuid4())
        rec = {
            "ts": round(time.time(), 3),
            "arc_id": arc_id,
            "mode": str(mode or ""),
            "state": state or {},
            "context": (context or "").strip(),
            "damaged": (damaged.strip() if isinstance(damaged, str) and damaged.strip() else None),
            "final_command": (final_command or "").strip(),
            "outcome": str(outcome or "").strip().upper(),
            "reward": (float(reward) if _is_num(reward) else None),
            "advantage": float(advantage),
            "verdict": "confirmed",
            "healed_by": str(healed_by or "none"),
            "tags": list(tags) if tags else [],
            "dedup": key,
        }
        _atomic_append(p, json.dumps(rec, ensure_ascii=False))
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
