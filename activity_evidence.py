"""Evidence trace for one durable activity lifecycle.

This is deliberately a reporting layer: it does not infer success from a
saved notebook or a requested action.  Missing links remain explicit.
"""
from __future__ import annotations

from typing import Any, Dict


def trace(identity: str) -> Dict[str, Any]:
    import activities

    events = activities.history(identity)
    if not events:
        raise ValueError("Unknown activity")
    first = events[0]["snapshot"]
    actions = []
    for event in events:
        action = event.get("action")
        if action in ("pause", "resume", "finish", "save"):
            actions.append({"action": action, "revision": event.get("revision"),
                            "at": event.get("at"), "actor": event.get("actor")})
    final = events[-1]["snapshot"]
    outcome = str(final.get("outcome") or "").strip()
    return {
        "activity_id": first["id"],
        "title": first["title"],
        "purpose": first["purpose"],
        "participant_ids": [p["id"] for p in first.get("participants", [])],
        "actions": actions,
        "final_state": final.get("state"),
        "notebook_present": bool(final.get("notebook")),
        "outcome": outcome or None,
        "evidence_status": {
            "activity_intent": "present",
            "action_history": "present" if actions else "missing",
            "artifact": "present" if final.get("notebook") else "missing",
            "recorded_outcome": "present" if outcome else "missing",
            "independent_outcome_verification": "missing",
        },
    }
