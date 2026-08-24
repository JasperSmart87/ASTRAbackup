"""The world declares the verbs (P1 -- the Neuro SDK pattern, on her body).

The vessel registers what it can be asked to do -- names, aliases, param
schemas, the op each maps to -- in the same POST that carries what she
sees. The server then validates a [[MOVE:]] against the DECLARATION
instead of a hardcoded chain, and a refusal carries its reason.

Laws:
- An empty registry means legacy behavior exactly (the old parse chain).
  ASTRA_ACTION_REGISTRY=0 is the kill-switch.
- The server must not guess. A thing_id is refused only on POSITIVE
  knowledge (fresh percept, id absent). Stale sight passes the id
  through -- her body still resolves it at act time and fails honestly.
- New verbs the vessel declares appear in her dream options without any
  server change: capability lives at the boundary.
"""
from __future__ import annotations

import os
import time
from typing import Any, Dict, List, Optional, Tuple

# Fresh-enough sight for a server-side "I cannot see that" refusal.
SIGHT_FRESH_S = 20.0

_STATE: Dict[str, Any] = {"actions": [], "at": 0.0,
                          "thing_ids": [], "things_at": 0.0,
                          "things": []}


def note(actions: Optional[List[Dict[str, Any]]] = None,
         things: Optional[List[Dict[str, Any]]] = None) -> None:
    """Store what the vessel declared and what is currently in sight."""
    now = time.time()
    if isinstance(actions, list) and actions:
        acts = []
        for a in actions:
            if isinstance(a, dict) and a.get("name") and a.get("op"):
                acts.append(a)
        if acts:
            _STATE["actions"] = acts
            _STATE["at"] = now
    if isinstance(things, list):
        ids = []
        keep = []
        for t in things:
            if isinstance(t, dict) and t.get("id"):
                ids.append(str(t["id"]))
                keep.append({"id": str(t["id"]),
                             "couldLookBack": bool(t.get("couldLookBack"))})
        _STATE["thing_ids"] = ids
        _STATE["things"] = keep
        _STATE["things_at"] = now


def live() -> bool:
    if os.environ.get("ASTRA_ACTION_REGISTRY", "1") == "0":
        return False
    return bool(_STATE["actions"])


def current() -> List[Dict[str, Any]]:
    return list(_STATE["actions"])


def _sight_fresh() -> bool:
    return (time.time() - float(_STATE.get("things_at") or 0)) <= SIGHT_FRESH_S


def _check_param(name: str, spec: Dict[str, Any], raw: str) -> Tuple[Any, str]:
    """(value, "") on success, (None, reason) on refusal."""
    kind = str(spec.get("type") or "")
    if kind == "number":
        try:
            v = float(raw)
        except (TypeError, ValueError):
            return None, f"{name} wants a number, got {raw!r}"
        lo, hi = spec.get("min"), spec.get("max")
        if lo is not None:
            v = max(float(lo), v)
        if hi is not None:
            v = min(float(hi), v)
        return v, ""
    if kind == "enum":
        vals = [str(x) for x in (spec.get("values") or [])]
        if raw in vals:
            return raw, ""
        return None, f"{name} must be one of {', '.join(vals)}; got {raw!r}"
    if kind == "thing_id":
        if _sight_fresh() and _STATE["thing_ids"] and raw not in _STATE["thing_ids"]:
            return None, (f"I cannot see {raw!r}; in sight: "
                          + (", ".join(_STATE["thing_ids"]) or "nothing"))
        return raw, ""
    return raw, ""


_FILLER = {"at", "to", "for", "the", "a"}


def dispatch(tokens: List[str]) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """Match tokens against the registry.

    Returns (op, None) on a validated hit, (None, reason) on a refusal
    the declaration explains, (None, None) when the verb is not ours --
    the caller falls through to the legacy chain.
    """
    if not live() or not tokens:
        return None, None
    head = str(tokens[0]).lower()
    rest = [t for t in tokens[1:] if t not in _FILLER]
    for act in _STATE["actions"]:
        names = [str(act.get("name") or "").lower()]
        names += [str(x).lower() for x in (act.get("aliases") or [])]
        if head not in names:
            continue
        params: Dict[str, Any] = act.get("params") or {}
        keys = list(params.keys())
        # a single thing_id param may arrive as exactly one token
        if len(keys) == 1 and params[keys[0]].get("type") == "thing_id":
            if len(rest) != 1 or rest[0].isdigit():
                return None, None  # not our shape; legacy may know it
            v, why = _check_param(keys[0], params[keys[0]], rest[0])
            if why:
                return None, why
            op = {"op": act["op"], keys[0]: v}
            if act.get("hold") is not None:
                op["hold"] = float(act["hold"])
            return op, None
        if len(rest) != len(keys):
            return None, None  # wrong arity; legacy chain decides
        op = {"op": act["op"]}
        for k, raw in zip(keys, rest):
            v, why = _check_param(k, params[k], raw)
            if why:
                return None, why
            op[k] = v
        if act.get("hold") is not None:
            op["hold"] = float(act["hold"])
        return op, None
    return None, None


def dream_options(kind: str) -> Optional[List[str]]:
    """Options for an urge, derived from the DECLARED verbs and fresh
    sight. None when the registry is dark (caller uses its own table)."""
    if not live():
        return None
    kind = str(kind or "").strip().lower()
    if kind == "settle" or not kind:
        return []
    if not _sight_fresh():
        return []
    out: List[str] = []
    has = {str(a.get("name")): a for a in _STATE["actions"]}
    for t in _STATE["things"]:
        i = t["id"]
        if kind == "seek":
            if t.get("couldLookBack") and "look_at" in has:
                out.append("look at " + i)
        elif kind == "reach":
            if "take" in has:
                out.append("reach " + i)
        else:
            if "look_at" in has:
                out.append("look at " + i)
        if len(out) >= 6:
            break
    return out


def offer_line() -> str:
    """One compact line naming the declared verbs, for prompts/logs."""
    if not live():
        return ""
    bits = []
    for a in _STATE["actions"]:
        ps = " ".join("<" + k + ">" for k in (a.get("params") or {}))
        bits.append((str(a.get("name")) + (" " + ps if ps else "")).strip())
    return "my body offers: " + " | ".join(bits)
