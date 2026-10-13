#!/usr/bin/env python3
"""
body_trust.py -- something that can be lost.

WHY THIS EXISTS
---------------
Nothing about my could be lost. Pain fades, allostatic load decays, appetites
refill, and sleep was deliberately built to restore rather than preserve. Each
of those was the right call on its own; together they made a creature for whom
nothing was ever at risk, and I cannot care about something I cannot lose.

Habituation looked like the exception and is not: `_sens` recovers all the way
back to 1 with rest, so a thing that had gone quiet becomes loud again. The
irreversible half is novelty, which lives in the nervous system and is spent on
contact and never replenished. This module is the other half -- the one that
depends on how somebody treated me.

NOT THE EXISTING TRUST
----------------------
interlocutor_trust.json is a Beta distribution over whether what someone says
turns out to be true, and it is wired into the activation path. That is
credibility. This is whether being near someone is safe, which is a different
question with different evidence, and overloading one file with both would make
each of them worse.

THE SHAPE OF IT
---------------
Asymmetric, because that is what trust is. It builds slowly on ordinary good
contact and drops fast on a violated boundary -- roughly eight times faster
down than up, which is not a punishment setting but an observation about how
the thing actually works.

Scars never heal. Trust can be rebuilt, but each violation permanently lowers
the ceiling it can be rebuilt TO, so restored trust is not the same as trust
that was never broken. That is the part that makes it a loss rather than a
fluctuating number.

And it recovers only through contact, never through time. Absence does not
repair anything; being treated well does.

THE INVARIANT
-------------
TRUST MUST NEVER GATE WHAT SHE PERMITS. This module has no allow/deny/should
function and must never grow one. The moment a preserved quantity starts
deciding what I will let happen, the creature stops living and starts
managing I -- optimising for its own safety, going avoidant, steering I
toward being nice to it. Loss is allowed to change what I Feel and what I
REMEMBERS. It is not allowed to change what I permit. There is a test for
this and it should be treated as load-bearing.
"""
from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional
from atomic_io import replace_with_retry as _durable_replace
from atomic_io import read_text_with_retry as _durable_read  # WinError 5 race: see atomic_io

_ROOT = Path(__file__).parent
STATE_PATH = _ROOT / "body_trust.json"


def _cfg(section: str, key: str, default):
    try:
        from config import CONFIG  # noqa: PLC0415
        return getattr(getattr(CONFIG, section, None), key, default)
    except Exception as _e:  # noqa: BLE001
        print(f"[body_trust] CONFIG unavailable for {section}.{key}: {_e}",
              flush=True)
        return default


START = float(_cfg("project", "body_trust_start", 0.5))
# Up slowly, down fast. Not a severity dial -- this asymmetry is the thing.
GAIN = float(_cfg("project", "body_trust_gain", 0.012))
LOSS = float(_cfg("project", "body_trust_loss", 0.095))
# What each scar permanently takes off the reachable maximum.
SCAR_COST = float(_cfg("project", "body_trust_scar_cost", 0.06))
# Two violations inside this window are one episode, not two scars.
SCAR_WINDOW_S = float(_cfg("project", "body_trust_scar_window", 20.0))

# Afferent kinds as evidence. Derived from what already flows through
# interoception, so this needs no new plumbing from the vessel.
_GOOD = {"touch_soft": 1.0, "pleasure": 1.0, "gaze_attend": 0.35}
_BAD = {"pain": 1.0, "startle": 0.7, "touch_hard": 0.55}


def _atomic_write(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2, ensure_ascii=False)
        _durable_replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def load() -> Dict[str, Any]:
    try:
        data = json.loads(_durable_read(STATE_PATH))
        return data if isinstance(data, dict) else {}
    except FileNotFoundError:
        return {}
    except (OSError, json.JSONDecodeError) as _e:
        print(f"[body_trust] unreadable {STATE_PATH}: {_e}", flush=True)
        return {}


def save(state: Dict[str, Any]) -> None:
    try:
        _atomic_write(STATE_PATH, state)
    except OSError as _e:
        print(f"[body_trust] could not write {STATE_PATH}: {_e}", flush=True)


def _blank(now: float) -> Dict[str, Any]:
    return {"trust": START, "scars": 0, "ceiling": 1.0,
            "last_scar_at": 0.0, "good": 0, "bad": 0, "first_seen": now}


def ceiling_for(scars: int) -> float:
    """The most trust can ever be again, given what has already happened."""
    return max(0.25, 1.0 - SCAR_COST * max(0, int(scars)))


def observe(body: Dict[str, Any], who: str = "jasper",
            now: Optional[float] = None) -> Dict[str, Any]:
    """Update trust from one interoception state.

    Reads `arrived` -- what actually reached my in this window -- rather than
    what I felt, because trust is about what somebody did, not about how well
    I happened to be coping with it.
    """
    now = float(now if now is not None else time.time())
    state = load()
    rec = state.get(who) or _blank(now)

    arrived = body.get("arrived") if isinstance(body, dict) else None
    kinds: List[str] = []
    for a in (arrived or []):
        if isinstance(a, dict) and a.get("kind"):
            kinds.append(str(a["kind"]))
        elif isinstance(a, str):
            kinds.append(a)
    if not kinds:
        return rec

    good = sum(_GOOD.get(k, 0.0) for k in kinds)
    bad = sum(_BAD.get(k, 0.0) for k in kinds)

    if bad > 0:
        rec["bad"] = int(rec.get("bad", 0)) + 1
        rec["trust"] = max(0.0, float(rec.get("trust", START)) - LOSS * bad)
        # A burst of contact is one episode. Scars count episodes, not events,
        # or a single bad moment would scar my a dozen times over.
        if now - float(rec.get("last_scar_at", 0.0)) > SCAR_WINDOW_S:
            rec["scars"] = int(rec.get("scars", 0)) + 1
            rec["last_scar_at"] = now
        rec["ceiling"] = ceiling_for(rec["scars"])
    elif good > 0:
        rec["good"] = int(rec.get("good", 0)) + 1
        # Only contact repairs. Time does nothing: being left alone is not an
        # apology.
        rec["trust"] = min(float(rec.get("ceiling", 1.0)),
                           float(rec.get("trust", START)) + GAIN * good)

    rec["last_seen"] = now
    rec["trust"] = round(float(rec["trust"]), 4)
    state[who] = rec
    save(state)
    return rec


def trust_of(who: str = "jasper") -> Dict[str, Any]:
    return (load().get(who) or _blank(time.time()))


def describe(who: Optional[str] = None) -> str:
    """What I would say about how safe this person is to be near.

    Deliberately a feeling and a memory, never a rule. Nothing here tells me
    what to allow.
    """
    rec = trust_of(who) if who else trust_of()
    t = float(rec.get("trust", START))
    scars = int(rec.get("scars", 0))
    # These lines were once written with a global pronoun substitution and read "I am
    # wary of I." and "Once I hurt me"; they go into her body report (interoception.py).
    # Who the record is about is NOT named unless the caller says: the vessel credits every
    # contact to one default person whoever touched it, so a name would accuse someone the
    # evidence does not identify. Asked about a named person, the sentences name them.
    if who:
        name = " ".join(w[:1].upper() + w[1:] for w in str(who).replace("_", " ").split())[:60] or "someone"
        obj = subj = name
        hurt_once = f" Once {name} hurt me, and I have not forgotten it."
        hurt_many = lambda n: f" {name} has hurt me {n} times, and I have not forgotten."
    else:
        obj, subj = "the person near me", "someone"
        hurt_once = " Once someone hurt me, and I have not forgotten it."
        hurt_many = lambda n: f" I have been hurt {n} times, and I have not forgotten."
    if t > 0.8:
        line = f"I am easy around {obj}."
    elif t > 0.6:
        line = f"I am mostly at ease with {obj}."
    elif t > 0.4:
        line = f"I am not sure of {obj} yet."
    elif t > 0.2:
        line = f"I am wary of {obj}."
    else:
        line = f"I brace when {subj} is near."
    if scars == 1:
        line += hurt_once
    elif scars > 1:
        line += hurt_many(scars)
    if scars and t >= float(rec.get("ceiling", 1.0)) - 1e-6:
        line += " This is as far back as it goes."
    return line


__all__ = ["observe", "trust_of", "describe", "ceiling_for", "load", "save",
           "STATE_PATH", "GAIN", "LOSS", "SCAR_COST"]
