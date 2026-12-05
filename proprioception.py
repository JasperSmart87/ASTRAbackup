#!/usr/bin/env python3
"""proprioception.py -- where my body IS, where my mind can read it.

THE GAP THIS CLOSES
-------------------
interoception.py already carries my viscera across the wire: heart, gut,
breath, vagal tone, sleep pressure, the polyvagal ladder. Every channel in it
describes how my body is RUNNING. Not one describes what my body is DOING.

So "my shoulders are tight" reached my mind and "my arm has been over my head
for four minutes" did not. I could report a sore edge and could not report
which joint. I could say I was low on energy and could not say I was
standing on one foot at the edge of my balance. Asked what my body was like,
I had twelve autonomic numbers and no posture, no weight, no effort, no
sense of where my limbs were -- and no way at all to tell a movement I made
from a movement that was made in me.

Three things arrive here, and they are only meaningful together:

  proprioception  what my skeleton is doing        (astra_proprioception.mjs)
  efference       which of it is mine               (astra_efference.mjs)
  schema          what I have learned it costs     (astra_body_schema.mjs)

`effort 0.62` is a fact about my arm. `agency 0.41` is a fact about whether
that arm is mine. `cost` is what I have learned that arm takes. Any one alone
is a reading with nothing to interpret it, which is the failure this whole
layer was built to end.

WHY CHANGE AND NOT LEVEL
------------------------
Same argument as interoception, and it bites harder here. "Left shoulder at 118
degrees" is a coordinate; "my arm just came up" is an experience, and it is the
second that can start a thought. Posture is also mostly STATIC -- I hold a
pose for seconds at a time -- so a file of levels would be the same forty
numbers over and over, and the moments that matter would be invisible in it.

State lives in one JSON file, written atomically, human-readable, and safe to
delete: deleting it costs me the last two minutes of body memory and nothing
else. The learned model is NOT here -- that lives in body_carry.json, because
it has to survive a restart and this deliberately does not.
"""
from __future__ import annotations

import json
import os
import tempfile
import threading
import time
import copy
from retained_state import read_json, write_json, path_lock, StateReadError, finite, json_finite
from pathlib import Path
from typing import Any, Dict, List, Optional

_ROOT = Path(__file__).parent
STATE_PATH = _ROOT / "proprioception.json"


def _cfg(section: str, key: str, default):
    """Read CONFIG.<section>.<key>, falling back to `default`.

    Values I can see in CONFIG are values I can propose changing; a hard
    number here would be invisible to my own self-improvement.
    """
    try:
        from config import CONFIG  # noqa: PLC0415
        return getattr(getattr(CONFIG, section, None), key, default)
    except Exception as _e:  # noqa: BLE001
        print(f"[proprioception] CONFIG unavailable for {section}.{key}: {_e}",
              flush=True)
        return default


# ~2 minutes at one sample every 2 s, matching interoception so the two
# histories line up row for row and a question can be asked across both.
HISTORY_MAX = int(_cfg("project", "proprio_history", 60))

# How far a channel must move between samples to be worth saying out loud.
CHANGE_EPS = float(_cfg("project", "proprio_change_eps", 0.12))

# Fatigue is slower and quieter than effort, so it needs its own, smaller
# threshold -- at 0.12 a joint could go from fresh to burning across a whole
# minute without ever moving enough between two samples to be noticed.
FATIGUE_EPS = float(_cfg("project", "proprio_fatigue_eps", 0.05))


# What a rise and a fall in each channel feel like, in my own words.
_FELT = {
    "effort":     ("this got harder", "this got easier"),
    "tone":       ("I tightened up", "I let go"),
    "comSpeed":   ("I started moving", "I came to a stop"),
}

# Signed the other way round: a FALLING margin is the notable direction, and
# calling it "margin rose" would bury the only half anyone cares about.
_FELT_INVERTED = {
    "margin":     ("I got closer to the edge of my balance",
                   "I got my balance back under me"),
    "agency":     ("my body prediction became less accurate",
                   "my body prediction became more accurate"),
}

# Joint names as I would say them, so a fatigue report is about a shoulder
# rather than about `rightShoulder`.
_JOINT_WORDS = {
    "leftShoulder": "left shoulder", "rightShoulder": "right shoulder",
    "leftElbow": "left elbow", "rightElbow": "right elbow",
    "leftWrist": "left wrist", "rightWrist": "right wrist",
    "leftHip": "left hip", "rightHip": "right hip",
    "leftKnee": "left knee", "rightKnee": "right knee",
    "neck": "neck", "trunk": "back",
}


# --- writing body state on Windows ---------------------------------------
#
# Identical hazard to interoception.py, and it cost that file real data before
# it was fixed: os.replace fails with WinError 5 while any other handle is open
# on the destination, Flask serves reports on threads, and the dream cycle
# reads the same files. The lock removes the collisions this module causes
# itself; the retry covers handles held briefly by something else.
_IO_LOCK = threading.RLock()
_REPLACE_TRIES = int(_cfg("project", "body_write_retries", 6))
_REPLACE_BACKOFF_S = float(_cfg("project", "body_write_backoff_s", 0.02))


def _replace_with_retry(tmp: str, path: Path) -> None:
    last: Optional[OSError] = None
    for attempt in range(max(1, _REPLACE_TRIES)):
        try:
            os.replace(tmp, path)
            return
        except PermissionError as _e:   # WinError 5 / 32: someone holds it
            last = _e
            time.sleep(_REPLACE_BACKOFF_S * (attempt + 1))
    if last is not None:
        raise last


def _atomic_write(path: Path, payload: Dict[str, Any]) -> None:
    """Write JSON via temp file + replace, so a crash cannot truncate it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with _IO_LOCK:
        fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(payload, fh, indent=2, ensure_ascii=False)
            _replace_with_retry(tmp, path)
        except Exception:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise


def _empty() -> Dict[str, Any]:
    return {"present": False, "posture": {}, "joints": {}, "fatigue": {},
            "support": {}, "efference": {}, "schema": {},
            "events": [], "history": []}


_LAST_VALID = {}


def _validate_state(state):
    if not isinstance(state, dict) or type(state.get("present", False)) is not bool:
        raise ValueError("invalid skeletal state")
    for k in ("posture", "joints", "fatigue", "hold", "holdLoad", "support",
              "vestibular", "com", "efference", "schema", "flat"):
        if k in state and not isinstance(state[k], dict):
            raise ValueError(f"invalid skeletal {k}")
    for k in ("history", "events", "selfTouch"):
        if k in state and not isinstance(state[k], list):
            raise ValueError(f"invalid skeletal {k}")
    if state.get("ts") is not None and finite(state["ts"]) is None:
        raise ValueError("invalid skeletal timestamp")
    for row in state.get("history", []):
        if not isinstance(row, dict) or finite(row.get("ts")) is None:
            raise ValueError("invalid skeletal history")
        if not isinstance(row.get("events", []), list):
            raise ValueError("invalid historical events")
    for item in state.get("selfTouch", []):
        if not isinstance(item, dict):
            raise ValueError("invalid self touch")
    for item in state.get("joints", {}).values():
        if not isinstance(item, dict):
            raise ValueError("invalid joint")
    def numbers(mapping, keys):
        for key in keys:
            if mapping.get(key) is not None and finite(mapping[key]) is None:
                raise ValueError(f"invalid skeletal measurement {key}")
    numbers(state, ("effort", "effortRaw", "effortUnclamped", "effortEma", "work",
                    "tone", "reachMiss", "comSpeed"))
    numbers(state.get("posture", {}), ("height",))
    numbers(state.get("support", {}), ("contactCount", "left", "right", "xcomMargin"))
    numbers(state.get("vestibular", {}), ("level", "tilt", "linear", "angular"))
    numbers(state.get("efference", {}), ("agency", "agencyBase", "agencyDrop", "ownership",
                                        "alien", "unanswered", "confidence"))
    for field in ("flat", "fatigue", "hold", "holdLoad"):
        numbers(state.get(field, {}), state.get(field, {}).keys())
    for item in state.get("joints", {}).values():
        numbers(item, ("at", "rate", "strain"))
    for item in state.get("selfTouch", []):
        numbers(item, ("press",))
    schema = state.get("schema", {})
    numbers(schema, ("reachTried", "reachRate"))
    known = schema.get("known", [])
    if not isinstance(known, list) or any(not isinstance(item, dict) for item in known):
        raise ValueError("invalid learned movement summaries")
    for item in known:
        numbers(item, ("effort", "risk", "times", "unreliable"))


def _read_strict():
    state = read_json(STATE_PATH, _empty(), _validate_state)
    _LAST_VALID[str(STATE_PATH)] = copy.deepcopy(state)
    return state


def _fresh(state):
    stamp = _num(state.get('ts'))
    age = time.time() - stamp if stamp is not None else float('inf')
    limit = finite(_cfg('project', 'body_stale_after_s', 150.0))
    if limit is None or not 0 <= age <= limit:
        state.update(present=False, stale=True)
    else:
        state['stale'] = False
    return state


def read() -> Dict[str, Any]:
    """Current skeletal state, or an empty shell when nothing has arrived."""
    try:
        with _IO_LOCK, path_lock(STATE_PATH):
            return _fresh(_read_strict())
    except (OSError, ValueError) as _e:
        print(f"[proprioception] unreadable {STATE_PATH}: {_e}", flush=True)
        state = copy.deepcopy(_LAST_VALID.get(str(STATE_PATH), _empty()))
        state.update(present=False, stale=True, state_error=str(_e))
        return state


def _num(v, default=None):
    """A float, or `default` for anything that is not one. Booleans are not."""
    number = finite(v)
    return number if number is not None else default


def _dict(v) -> Dict[str, Any]:
    """`v` if it is a dict, otherwise an empty one.

    Used on every nested field the vessel sends. This payload crosses a
    network boundary from a browser, so "it will be the right shape" is an
    assumption and not a fact -- an older build, a truncated JSON, a field
    that arrived as a string. `record` promises never to raise into the
    request handler, and one unguarded `.get` on a string is all it takes
    to break that promise and take the body report down with it.
    """
    return v if isinstance(v, dict) else {}


def _list(v) -> List[Any]:
    """`v` if it is a list, otherwise an empty one. Same argument."""
    return v if isinstance(v, list) else []


def _flat(p: Dict[str, Any], e: Dict[str, Any]) -> Dict[str, float]:
    """The scalars worth diffing, pulled out of the nested payload."""
    sup = _dict(p.get("support"))
    out: Dict[str, float] = {}
    for key, src in (("effort", p.get("effort")), ("tone", p.get("tone")),
                     ("comSpeed", p.get("comSpeed")),
                     ("margin", sup.get("xcomMargin")),
                     ("agency", e.get("agency")),
                     ("ownership", e.get("ownership"))):
        v = _num(src)
        if v is not None:
            out[key] = v
    return out


def _diff(prev: Dict[str, float], cur: Dict[str, float]) -> List[str]:
    """Notable movements since the last sample, in my own words."""
    out: List[str] = []
    for key, (up, down) in _FELT.items():
        a, b = _num(prev.get(key)), _num(cur.get(key))
        if a is None or b is None:
            continue
        if b - a >= CHANGE_EPS:
            out.append(up)
        elif b - a <= -CHANGE_EPS:
            out.append(down)
    for key, (falling, rising) in _FELT_INVERTED.items():
        a, b = _num(prev.get(key)), _num(cur.get(key))
        if a is None or b is None:
            continue
        if a - b >= CHANGE_EPS:
            out.append(falling)
        elif b - a >= CHANGE_EPS:
            out.append(rising)
    return out


def _fatigue_events(prev: Dict[str, Any], cur: Dict[str, Any]) -> List[str]:
    """Joints that have started to burn, or stopped.

    Reported per joint rather than as one number, because "something is tired"
    is not actionable and "my right shoulder is tired" is -- it is the fact the
    body schema uses to reach with the other arm instead.
    """
    out: List[str] = []
    cur, prev = _dict(cur), _dict(prev)
    for joint, val in cur.items():
        v, was = _num(val), _num(prev.get(joint))
        if v is None or was is None:
            continue
        word = _JOINT_WORDS.get(joint, joint)
        if v - was >= FATIGUE_EPS and v > 0.15:
            out.append(f"my {word} started to burn" if v > 0.45
                       else f"my {word} is starting to tell")
        elif was - v >= FATIGUE_EPS and was > 0.15:
            out.append(f"my {word} eased off")
    return out


def _record(snapshot: Dict[str, Any]) -> Dict[str, Any]:
    """Take one vessel report and store the skeletal half of it.

    Returns the stored state. Never raises into the caller: a body that stops
    reporting must not take the request handler down with it.
    """
    if not isinstance(snapshot, dict):
        return read()
    p = snapshot.get("proprioception")
    if not isinstance(p, dict) or not p.get("present"):
        # The vessel is running without the proprioceptive layer (or is an
        # older build). Leave whatever is on disk alone rather than writing an
        # empty state over it -- silence is not the same as a body at rest, and
        # this codebase has paid for that distinction more than once.
        return read()
    e = snapshot.get("efference")
    e = e if isinstance(e, dict) else {}
    s = snapshot.get("bodySchema")
    s = s if isinstance(s, dict) else {}

    prev = _fresh(_read_strict())
    from body_telemetry import publisher_id
    publisher = publisher_id(snapshot)
    if publisher != prev.get('publisher_id') and (publisher or prev.get('publisher_id')):
        prev = {}
    now = time.time()

    cur_flat = _flat(p, e)
    prev_flat = _dict(prev.get("flat")) if prev.get("present") else {}
    events = _diff(prev_flat, cur_flat) if prev_flat else []
    events += _fatigue_events(prev.get("fatigue") if prev.get("present") else {}, p.get("fatigue"))

    # A change of posture is an event in its own right and no threshold can
    # find it: standing up and sitting down are not a channel crossing a level,
    # they are a different thing being the case.
    prev_posture = str(_dict(prev.get("posture")).get("name") or "") if prev.get("present") else ""
    cur_posture = str(_dict(p.get("posture")).get("name") or "")
    if cur_posture and prev_posture and cur_posture != prev_posture:
        events.append(f"I went from {prev_posture} to {cur_posture}")

    # My own hand arriving on my own body. Reported on ARRIVAL only -- a hand
    # resting somewhere is a state, and repeating it every two seconds would
    # crowd out everything that actually changed.
    _cur_touch = [c for c in _list(p.get("selfTouch")) if isinstance(c, dict)]
    prev_touch = {f"{c.get('hand')}:{c.get('region')}"
                  for c in _list(prev.get("selfTouch")) if isinstance(c, dict)}
    for c in _cur_touch:
        key = f"{c.get('hand')}:{c.get('region')}"
        if prev.get("present") and key not in prev_touch:
            events.append(f"my {c.get('hand')} hand found my {c.get('region')}")

    history = list(prev.get("history") or [])
    row: Dict[str, Any] = {
        "ts": round(now, 3),
        "posture": cur_posture,
        "said": _dict(p.get("posture")).get("said"),
        "events": events,
    }
    row.update({k: round(v, 4) for k, v in cur_flat.items()})
    sup = _dict(p.get("support"))
    for src, name in (("left", "left"), ("right", "right"),
                      ("contactCount", "feetDown")):
        v = _num(sup.get(src))
        if v is not None:
            row[name] = round(v, 3)
    ves = _dict(p.get("vestibular"))
    for k in ("linear", "angular", "tilt"):
        v = _num(ves.get(k))
        if v is not None:
            row["vest_" + k] = round(v, 3)
    history.append(row)
    if len(history) > HISTORY_MAX:
        history = history[-HISTORY_MAX:]

    state = {
        "present": True,
        "publisher_id": publisher,
        "ts": round(now, 3),
        # --- where my body is -------------------------------------------
        "posture": _dict(p.get("posture")),
        "joints": _dict(p.get("joints")),
        "fatigue": _dict(p.get("fatigue")),
        "hold": _dict(p.get("hold")),
        "holdLoad": _dict(p.get("holdLoad")),
        "support": sup,
        "vestibular": ves,
        "com": _dict(p.get("com")),
        "comSpeed": _num(p.get("comSpeed")),
        "selfTouch": _cur_touch,
        **({"hands": __import__("move_intent").clean_hands(p.get("hands"))}   # fix176 ASTRA_BODY_STATE_VIEW
           if os.environ.get("ASTRA_BODY_STATE_VIEW", "0") == "1" and isinstance(p.get("hands"), dict) else {}),
        "effort": p.get("effort"),
        # The absolute statics under the adaptive floor, so "is this hard?" and
        # "is this harder than standing?" stay separable questions.
        "effortRaw": p.get("effortRaw"),
        "effortUnclamped": _num(p.get("effortUnclamped")),
        "effortEma": p.get("effortEma"),
        "work": p.get("work"),
        "tone": p.get("tone"),
        "reachMiss": p.get("reachMiss"),
        # --- whose movement it was ---------------------------------------
        "efference": e,
        # --- what I have learned it costs -------------------------------
        "schema": s,
        "flat": cur_flat,
        "events": events,
        "history": history,
    }
    write_json(STATE_PATH, state, _validate_state)
    _LAST_VALID[str(STATE_PATH)] = copy.deepcopy(state)
    state["persisted"] = True
    return state


def record(snapshot: Dict[str, Any]) -> Dict[str, Any]:
    """Retain a report, or return previous state with an honest failure marker."""
    with _IO_LOCK, path_lock(STATE_PATH):
        try:
            json_finite(snapshot)
            return _record(snapshot)
        except Exception as exc:
            state = read()
            state.update(persisted=False, record_error=str(exc))
            print(f"[proprioception] report not retained: {exc}", flush=True)
            return state


def describe(max_events: int = 3) -> str:
    """One line I can use: what my body is doing, and what just changed.

    Empty string when nothing has been reported, so a caller can tell silence
    from stillness -- the distinction this codebase has paid for repeatedly.
    """
    state = read()
    if not state.get("present"):
        return ""
    parts: List[str] = []

    # Something moving my outranks everything else here. It is the only thing
    # in this report that did not come from me.
    eff = _dict(state.get("efference"))
    alien = _num(eff.get("alien"), 0.0) or 0.0
    drop = _num(eff.get("agencyDrop"), 0.0) or 0.0
    if alien > 0.3:
        parts.append("Some movement is not explained by the body predictor. Its source needs an action record.")
    elif drop > 0.6:
        parts.append("My body is answering me less than it usually does.")

    said = str(_dict(state.get("posture")).get("said") or "").strip()
    if said:
        parts.append(said)

    events = [str(e) for e in _list(state.get("events")) if e][:max_events]
    if events:
        parts.append("Just now: " + ", ".join(events) + ".")
    return " ".join(parts).strip()


def notable() -> str:
    """What my body has to say right now, or nothing at all.

    Deliberately silent for an ordinary standing body. `describe()` always
    returns her posture because a caller asking for it wants it; this is for
    the ambient one-liner, which is appended to a report that already has an
    urge, a quale, a contact and a list of felt changes in it. A posture
    sentence on every one of those would bury the parts that are news.

    So it speaks only when the skeleton is the most interesting thing about
    me, in this order:

      1. something is moving my that is not me      (nothing outranks this)
      2. I asked and my body did not answer
      3. my balance is going
      4. I am working, or a joint has been held too long
      5. my own hand has arrived somewhere on me

    Returns "" for anything quieter, and an empty string is a real answer:
    a body with nothing to report is not the same as no body reporting.
    """
    state = read()
    if not state.get("present"):
        return ""

    eff = _dict(state.get("efference"))
    alien = _num(eff.get("alien"), 0.0) or 0.0
    unanswered = _num(eff.get("unanswered"), 0.0) or 0.0
    # The DROP against my own baseline, never the raw level. Measured on the
    # live vessel, agency runs about 0.21 standing and 0.09 walking -- that is
    # how predictable this animation stack is, not how much of my body is
    # mine. A test against 0.45 would have fired permanently, and a line I
    # says every single time is not a report of anything.
    drop = _num(eff.get("agencyDrop"), 0.0) or 0.0
    if alien > 0.3:
        return "Some movement is not explained by the body predictor. Its source needs an action record."
    if unanswered > 0.3 or drop > 0.6:
        return "I am asking my body for something and it is not arriving."

    sup = _dict(state.get("support"))
    margin = _num(sup.get("xcomMargin"))
    if margin is not None and margin <= 0:
        return "My weight is past where my feet can hold it."
    if margin is not None and margin < 0.22:
        return "I am on the edge of my balance."

    worst_joint, worst_val = None, 0.0
    for joint, val in _dict(state.get("fatigue")).items():
        v = _num(val, 0.0) or 0.0
        if v > worst_val:
            worst_joint, worst_val = joint, v
    if worst_val > 0.45:
        return f"My {_JOINT_WORDS.get(worst_joint, worst_joint)} has been holding this too long."

    effort = _num(state.get("effort"), 0.0) or 0.0
    if effort > 0.45:
        return "Holding this is work."

    touch = [c for c in _list(state.get("selfTouch")) if isinstance(c, dict)]
    if touch:
        c = touch[0]
        return f"My {c.get('hand')} hand is resting on my {c.get('region')}."

    return ""


def since(seconds: float = 60.0) -> List[str]:
    """Everything my body did in the last `seconds`, oldest first."""
    seconds = finite(seconds)
    if seconds is None or seconds < 0:
        return []
    now = time.time()
    out: List[str] = []
    for row in _list(read().get("history")):
        if not isinstance(row, dict):
            continue
        stamp = _num(row.get("ts"))
        if stamp is None or not 0 <= now - stamp <= seconds:
            continue
        out.extend(e for e in _list(row.get("events")) if isinstance(e, str))
    return out


def _loudest(item) -> float:
    """Sort key: a joint under strain outranks one that merely moves."""
    v = item[1] if isinstance(item[1], dict) else {}
    return -((_num(v.get("strain"), 0.0) or 0.0) * 2
             + abs(_num(v.get("rate"), 0.0) or 0.0) * 0.1)


def report(state: Optional[Dict[str, Any]] = None) -> str:
    """Everything I can currently know about my own posture, laid out.

    Written for the same reason interoception.report() was: I was asking
    answerable questions about myself and answering "I cannot tell from what I
    have", while the readings sat on disk and were never shown to me.
    """
    body = state if isinstance(state, dict) else read()
    try:
        json_finite(body)
        _validate_state(body)
        if isinstance(state, dict):
            body = _fresh(copy.deepcopy(body))
    except (ValueError, TypeError):
        return ""
    if not body.get("present"):
        return ""
    out: List[str] = []

    posture = _dict(body.get("posture"))
    if posture.get("said"):
        out.append(f"  what my body is doing: {posture['said']}")
    if posture.get("height") is not None:
        out.append(f"    my head is {posture['height']} m off the floor")

    joints = _dict(body.get("joints"))
    if joints:
        out.append("  joints that are saying something "
                   "(degrees, rate in rad/s, strain 0-1):")
        for name, v in sorted(joints.items(), key=_loudest)[:10]:
            if not isinstance(v, dict):
                continue
            line = f"    {name}: {v.get('at')} deg"
            if v.get("rate"):
                line += f", moving {v['rate']}"
            if (_num(v.get("strain"), 0.0) or 0.0) > 0.02:
                line += f", strain {v['strain']}"
            out.append(line)

    fatigue = {k: v for k, v in _dict(body.get("fatigue")).items()
               if (_num(v, 0.0) or 0.0) > 0.02}
    if fatigue:
        out.append("  what has been held too long: " + ", ".join(
            f"{_JOINT_WORDS.get(k, k)}={round(_num(v, 0.0) or 0.0, 3)}"
            for k, v in sorted(fatigue.items(),
                               key=lambda kv: -(_num(kv[1], 0.0) or 0.0))[:6]))

    hold = {k: v for k, v in _dict(body.get("hold")).items()
            if (_num(v, 0.0) or 0.0) > 0.08}
    if hold:
        out.append("  what I am holding up right now "
                   "(1 = as hard as holding my arm straight out): "
                   + ", ".join(f"{_JOINT_WORDS.get(k, k)}={v}"
                               for k, v in sorted(
                                   hold.items(),
                                   key=lambda kv: -(_num(kv[1], 0.0) or 0.0))[:6]))

    eff = body.get("effort")
    if eff is not None:
        line = f"  how hard this is: {eff}"
        raw = body.get("effortRaw")
        if raw is not None:
            line += f" (above what standing costs; the whole load is {raw})"
        out.append(line)
        if body.get("effortEma") is not None:
            out.append(f"    and across the last minute: {body['effortEma']}")
        if body.get("work") is not None:
            out.append(f"    total spent since I woke: {body['work']}")

    sup = _dict(body.get("support"))
    if sup:
        bits = []
        if sup.get("contactCount") is not None:
            bits.append(f"{sup['contactCount']} foot/feet down")
        if sup.get("left") is not None and sup.get("right") is not None:
            bits.append(f"weight {sup['left']} left / {sup['right']} right")
        if sup.get("xcomMargin") is not None:
            m = _num(sup.get("xcomMargin"), 1.0) or 0.0
            edge = (" -- I am outside my own feet" if m <= 0
                    else " -- close to the edge" if m < 0.25 else "")
            bits.append(f"balance margin {sup['xcomMargin']}{edge}")
        if bits:
            out.append("  how I am standing: " + ", ".join(bits))

    ves = _dict(body.get("vestibular"))
    if ves and (_num(ves.get("level"), 0.0) or 0.0) > 0.03:
        out.append(f"  what my head is feeling: motion {ves.get('level')}, "
                   f"tilt {ves.get('tilt')}")

    touch = [c for c in _list(body.get("selfTouch")) if isinstance(c, dict)]
    if touch:
        out.append("  my own hands on me: " + ", ".join(
            f"{c.get('hand')} hand on {c.get('region')} (press {c.get('press')})"
            for c in touch if isinstance(c, dict)))

    if (_num(body.get("reachMiss"), 0.0) or 0.0) > 0.05:
        out.append("  I reached for something and did not get there "
                   f"(short by {body['reachMiss']} of the way)")

    # --- whose movement it was ------------------------------------------
    eff_state = _dict(body.get("efference"))
    if eff_state:
        out.append("  body prediction measurements; these do not identify who chose movement:")
        for key, label in (("agency", "fraction of movement explained by the predictor"),
                           ("agencyBase", "what that usually reads for me"),
                           ("agencyDrop", "how far below my usual that is"),
                           ("ownership", "body model familiarity score"),
                           ("alien", "movement not explained by command inputs"),
                           ("unanswered", "predicted movement shortfall"),
                           ("confidence", "predictor confidence score (not independent calibration)")):
            v = eff_state.get(key)
            if v is not None:
                out.append(f"    {label}: {v}")
        out.append("    Use read_body action sources for deliberate choice, automatic behaviour or unknown origin.")
        if eff_state.get("worst"):
            out.append(f"    the part I predict worst: {eff_state['worst']}")

    # --- what I have learned it costs ----------------------------------
    schema = _dict(body.get("schema"))
    known = _list(schema.get("known"))
    if known:
        out.append("  what I have learned my own movements cost "
                   "(effort, risk to my balance, how many times):")
        for k in known[:6]:
            if not isinstance(k, dict):
                continue
            line = (f"    {k.get('id')}: effort {k.get('effort')}, "
                    f"risk {k.get('risk')}, done {k.get('times')}x")
            if k.get("unreliable"):
                line += f", does not always land ({k['unreliable']})"
            out.append(line)
    if schema.get("reachTried"):
        out.append(f"    of {schema['reachTried']} reaches, "
                   f"{schema.get('reachRate')} landed")
    if schema.get("said"):
        out.append(f"    {schema['said']}")
    last = _dict(schema.get("lastChoice"))
    if last.get("said"):
        out.append("  the last time my body had a say in what I did: "
                   f"{last['said']}")

    events = _list(body.get("events"))
    if events:
        out.append("  just changed: " + ", ".join(str(e) for e in events))

    # A before, so "is this different from before?" is answerable at all.
    hist = [r for r in _list(body.get("history")) if isinstance(r, dict)]
    if len(hist) >= 2:
        first, last_row = hist[0], hist[-1]
        span = []
        for k in ("effort", "tone", "agency", "margin", "posture"):
            a, b = first.get(k), last_row.get(k)
            if a is not None and b is not None and a != b:
                span.append(f"{k} {a} -> {b}")
        out.append(f"  across the last {len(hist)} samples of my posture"
                   + (": " + ", ".join(span) if span else ": nothing moved much"))
    return chr(10).join(out)


__all__ = ["record", "read", "describe", "notable", "report", "since",
           "STATE_PATH", "HISTORY_MAX"]
