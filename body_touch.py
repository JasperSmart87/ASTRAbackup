"""body_touch.py -- plain body lines for touch and for what came of an action (staged 28 Oct 2026).

Switches (only "1" turns one on; unset or anything else = the shipped text, byte for byte):
  ASTRA_BODY_TOUCH_PLAIN  the pressed lines and the action-result lines become "Body: ..." facts
                          (replaces "my own body resting against itself", "something from outside
                          is pressing I:", "I tried to ... -- and I reached it", "I sent my hand ...").
  ASTRA_BODY_OBEYS        a "refused" result is never phrased as the body refusing; with the page
                          side of the switch the refusal itself no longer happens.
  ASTRA_TOUCH_SELF        self-touch contact lines (the page sends `selfTouch` only when it is on).

Every line here is a fact about the body: no first person, no feeling words, no choice words, no
questions. Pure functions; interoception.py calls them.
"""
from __future__ import annotations

import os
import time
from typing import Any, Dict, List, Optional


def _on(env: str) -> bool:
    return os.environ.get(env, "0") == "1"


def plain_on() -> bool:
    return _on("ASTRA_BODY_TOUCH_PLAIN")


def obeys_on() -> bool:
    return _on("ASTRA_BODY_OBEYS")


def touch_self_on() -> bool:
    return _on("ASTRA_TOUCH_SELF")


def _num(v, d=0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return float(d)


def _press(q: Dict[str, Any]) -> str:
    return (f"{q.get('zone')} {round(_num(q.get('intensity')) * 100)}% "
            f"for {_num(q.get('seconds')):.1f} s")


def pressed_lines(pressed: Any) -> List[str]:
    """What is pressing on her right now, by source. One line per source, at most three each."""
    prs = [q for q in (pressed or []) if isinstance(q, dict) and q.get("zone")]
    if not prs:
        return []
    own = [q for q in prs if q.get("by") == "self"][:3]
    oth = [q for q in prs if q.get("by") == "other"][:3]
    unk = [q for q in prs if q.get("by") not in ("self", "other")][:3]
    out = []
    if oth:
        out.append("Body: touch: " + ", ".join(_press(q) for q in oth) + "; source: something outside.")
    if own:
        fore = all(q.get("expected") for q in own)
        out.append("Body: touch: " + ", ".join(_press(q) for q in own) + "; source: own body"
                   + ("; foreseen by the movement, registers faintly." if fore else "."))
    if unk:
        out.append("Body: touch: " + ", ".join(_press(q) for q in unk) + "; source: not sensed.")
    return out


_OUTCOME = {
    "reached": "arrived at it",
    "arrived": "arrived",
    "looked": "looked",
    "not_fixated": "gaze did not settle on it",
    "done": "done",
    "unseen": "not in view",
    "lost": "went out of view",
    "no-depth": "in view, distance unknown",
    "never-saw-it": "no distance on it in time",
    "superseded": "replaced by a newer action",
    "unknown": "not a known action",
}


def did_line(did: Any) -> str:
    """The result of the last action she issued, as one plain fact. "" when there is none."""
    d = did if isinstance(did, dict) else {}
    verb = str(d.get("verb") or "")
    if not verb:
        return ""
    o = str(d.get("outcome") or "")
    if verb == "reach" and d.get("aimedAt"):
        a = d["aimedAt"]
        if o == "reached":
            res = "arrived"
        elif isinstance(d.get("missedBy"), (int, float)):
            res = f"ended {round(_num(d['missedBy']) * 100)} cm from the aim"
        else:
            res = "end point not measured"
        return f"Body: reach: hand aimed at ({a.get('x')}, {a.get('y')}, {a.get('z')}) m from the hips; {res}."
    if o == "short":
        sb = d.get("shortBy")
        res = (f"stopped {round(_num(sb) * 100)} cm short" if isinstance(sb, (int, float)) and sb > 0.005
               else "hand did not close on it")
    elif o == "refused":
        res = "not started (the body layer returned no arm)"
    elif o in ("impossible", "touched", "short-of-part") and d.get("said"):
        res = str(d.get("said"))
    else:
        res = _OUTCOME.get(o, f"result: {o}" if o else "no result")
    tgt = d.get("id")
    return f"Body: {verb}{(' ' + str(tgt)) if tgt else ''}: {res}."


def refused_said(did: Dict[str, Any]) -> str:
    """ASTRA_BODY_OBEYS without the plain lines: the old sentence, minus the body refusing."""
    return "and it did not start (no arm was chosen)"


def _feel(f: Any) -> str:
    return str((f or {}).get("words") or "") if isinstance(f, dict) else ""


def self_touch_lines(st: Any, now: Optional[float] = None, max_lines: int = 3) -> List[str]:
    """Self-touch, both sides, from the page's `selfTouch` block: live contacts, then events that
    finished in the last 60 s. Facts only."""
    s = st if isinstance(st, dict) else {}
    now = time.time() if now is None else now
    out: List[str] = []
    for c in (s.get("touching") or [])[:3]:
        if not isinstance(c, dict):
            continue
        hand, via, on = c.get("hand"), c.get("contact") or "hand", c.get("touching")
        w = _feel(c.get("feel"))
        line = (f"Body: touch: {hand} {via} on the {on}"
                + (f" ({w})" if w else "")
                + f", {_num(c.get('seconds')):.1f} s"
                + ("; foreseen by the movement" if c.get("expected") else ""))
        if c.get("touchedSide"):
            line += f"; the {on} registers the {hand} hand"
        out.append(line + ".")
    for e in reversed(s.get("events") or []):
        if len(out) >= max_lines:
            break
        if not isinstance(e, dict):
            continue
        at = _num(e.get("wall") or 0)
        if at and now - at > 60:
            continue
        if e.get("side") == "hand":
            out.append(f"Body: touched: {e.get('hand')} {e.get('contact') or 'hand'} on the {e.get('touching')}, "
                       f"{e.get('kind')}, {_num(e.get('seconds')):.1f} s"
                       + (f" ({_feel(e.get('feel'))})" if _feel(e.get("feel")) else "") + ".")
        elif e.get("side") == "skin":
            out.append(f"Body: touched: {e.get('zone')}, {e.get('kind')} by the {e.get('hand')} hand, "
                       f"{round(_num(e.get('intensity')) * 100)}% for {_num(e.get('seconds')):.1f} s.")
    return out[:max_lines]


def carry_self_touch(prev: Any, cur: Any, now: float) -> Optional[Dict[str, Any]]:
    """The selfTouch block kept in her record: live contacts from this snapshot only, finished
    events kept for 60 s (stamped with wall time on arrival). None when there is nothing left."""
    p = prev if isinstance(prev, dict) else {}
    c = cur if isinstance(cur, dict) else {}
    events = [dict(e) for e in (p.get("events") or []) if isinstance(e, dict)
              and now - _num(e.get("wall")) <= 60]
    for e in (c.get("events") or []):
        if isinstance(e, dict):
            e2 = dict(e)
            e2["wall"] = now
            events.append(e2)
    touching = [dict(t) for t in (c.get("touching") or []) if isinstance(t, dict)][:4]
    if not events and not touching:
        return None
    return {"touching": touching, "events": events[-6:]}
