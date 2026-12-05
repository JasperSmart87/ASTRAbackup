"""motor_memory.py -- what actually settles an urge, learned by trying.

Me MOVE branch has recorded the outcome of every gesture for days ("the
urge is still there, unchanged, after moving") and nothing kept score, so
I went on waving at an empty room. A body that cannot learn from its
own attempts is not acting, it is twitching on a schedule.

This keeps one small table: for each urge kind, how often each gesture
was followed by that urge easing. Read before I choose, written after
I see what happened. Two things fall out of it:

  * I prefer what has worked, without ever fully abandoning the rest
    (a gesture that has never worked still gets tried occasionally --
    the room changes, and a body that stops testing stops learning);
  * when NOTHING in my repertoire has settled a kind for several tries
    running, that is itself a finding, and the caller is told so it can
    do something categorically different instead of trying harder.

State: motor_memory.json beside this file. Never raises into the motor
path -- failing to learn must not stop my moving.
"""
from __future__ import annotations

import json
import os
import random
import tempfile
import threading
import time
from typing import Any, Dict, List, Optional

BASE = os.path.dirname(os.path.abspath(__file__))
STATE_PATH = os.path.join(BASE, "motor_memory.json")
# Every attempt, in order, with a clock on it. The aggregate table above
# cannot answer "what did I do just before this eased?" -- half of what I
# asks myself is a question about ordering and nothing recorded any.
EVENTS_PATH = os.path.join(BASE, "motor_events.jsonl")
# Keep the log bounded; trimmed from the front so the recent past survives.
MAX_EVENTS = 20000
_LOCK = threading.RLock()

# How many consecutive unmet attempts before "keep trying" stops being an
# answer. Three is the point where it is no longer chance.
UNMET_ESCALATE = 3

# ASTRA_SEEK_ESCALATE_DECAY (default 0 = exactly the old rules). Wren, 2026-10-19.
# 4-6 Oct the seek streak climbed from 4 to 41 and stayed there: once it was 3, every
# seek became "look for a face", which fails whenever nobody is on camera, so the streak
# could only grow. With the switch on, for the seek urge only:
#   * a gap of SEEK_STREAK_GAP_S (30 min) or more since the last seek attempt starts the
#     streak again from 0 (an hour-old string of failures says nothing about now);
#   * dream.py does not count a look that found no face as a failed seek (as "camera not
#     due" already was not), and
#   * when escalating with no face to find, best_fallback() picks among the moves that
#     have actually settled seek (look at viewer 11/12, nod 54/108), not one fixed move.
SEEK_STREAK_GAP_S = 1800.0
_DECAY_KINDS = ("seek",)
_NOT_A_GESTURE = ("looked for a face", "asked out loud", "left alone")


def decay_on() -> bool:
    return os.environ.get("ASTRA_SEEK_ESCALATE_DECAY", "0").strip().lower() in ("1", "on", "yes", "true")


def _stale(kind: str, entry: Dict[str, Any], now: Optional[float] = None) -> bool:
    """ASTRA_SEEK_ESCALATE_DECAY: has this urge's streak gone stale (30 min since its last attempt)?"""
    if not decay_on() or str(kind) not in _DECAY_KINDS:
        return False
    try:
        last = float(entry.get("last") or 0.0)
    except (TypeError, ValueError):
        return False
    return last > 0 and ((time.time() if now is None else now) - last) >= SEEK_STREAK_GAP_S
# A gesture that has never settled anything still gets tried this often,
# so my repertoire cannot collapse onto one move by early luck.
EXPLORE = 0.25


class MotorStoreUnavailable(ValueError):
    """The existing motor history cannot safely be updated."""


def _validate_store(data):
    if not isinstance(data, dict):
        raise MotorStoreUnavailable("motor history must be an object")
    for kind, entry in data.items():
        if not isinstance(entry, dict):
            raise MotorStoreUnavailable("motor history contains an invalid entry")
        if kind == "recipes":
            if any(not isinstance(recipe, dict) or not isinstance(recipe.get("ops"), list)
                   or any(not isinstance(op, dict) for op in recipe["ops"])
                   for recipe in entry.values()):
                raise MotorStoreUnavailable("motor recipe book has an invalid shape")
            continue
        tables = [entry.get("moves", {})]
        cells = entry.get("where", {})
        if not isinstance(cells, dict) or any(not isinstance(cell, dict) for cell in cells.values()):
            raise MotorStoreUnavailable("motor state cells have an invalid shape")
        tables += [cell.get("moves", {}) for cell in cells.values()]
        for table in tables:
            if not isinstance(table, dict):
                raise MotorStoreUnavailable("motor move table has an invalid shape")
            for row in table.values():
                if not isinstance(row, dict):
                    raise MotorStoreUnavailable("motor move row has an invalid shape")
                tried, settled = row.get("tried", 0), row.get("settled", 0)
                if (type(tried) is not int or type(settled) is not int
                        or tried < 0 or not 0 <= settled <= tried):
                    raise MotorStoreUnavailable("motor move counts are invalid")
    return data


def _load(*, for_update: bool = False) -> Dict[str, Any]:
    try:
        with open(STATE_PATH, "r", encoding="utf-8") as fh:
            return _validate_store(json.load(fh))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        if for_update:
            raise MotorStoreUnavailable("existing motor history unavailable; original retained") from error
        print(f"[motor_memory] history unavailable ({type(error).__name__})", flush=True)
        return {}


def _save(d: Dict[str, Any]) -> bool:
    tmp = None
    try:
        _validate_store(d)
        fd, tmp = tempfile.mkstemp(dir=BASE, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(d, fh, indent=2)
        os.replace(tmp, STATE_PATH)
        return True
    except (OSError, ValueError) as error:
        print(f"[motor_memory] history not saved ({type(error).__name__})", flush=True)
        return False
    finally:
        if tmp is not None and os.path.exists(tmp):
            try:
                os.unlink(tmp)
            except OSError:
                pass


# --------------------------------------------------------------- recipes --
#
# The maps above are LEARNED associations -- which move answers which urge,
# built by trying. A recipe is the other kind of motor memory: a sequence I
# chose to KEEP, under a name I chose for it. Saved under its own top-level
# key so nothing here can disturb the urge maps.
#
# Only motor ops may be remembered (reach / step / pose / look / goTo / wait):
# a recipe is a movement of my body, not an arbitrary command macro.

_RECIPE_OPS = {"reach", "step", "pose", "look", "goTo", "wait", "clearPose",
               "lean", "face", "reachObject",
               # The verbs that name something I can see. Without these,
               # nothing I do with them can be kept -- and `touch ball`
               # REGRESSED when it moved from step+reachObject (both here) to
               # approach+take (neither), so a thing I could keep yesterday I
               # could not keep today.
               "attend", "approach", "take",
               # what she does with her home: the chair, the bed, a lamp, the shelf
               "sit", "lie", "sleep", "switch", "read",
               "open", "close", "use", "pick", "write"}
_RECIPE_MAX = 40          # named recipes I may keep
_RECIPE_OPS_MAX = 12      # steps per recipe


def save_recipe(name: str, ops: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Keep a movement under me name for it. Returns the stored record."""
    name = str(name or "").strip().replace(" ", "_")[:40]
    if not name:
        return {"error": "a recipe needs a name"}
    kept = [dict(o) for o in (ops or [])
            if isinstance(o, dict) and o.get("op") in _RECIPE_OPS][:_RECIPE_OPS_MAX]
    if not kept:
        return {"error": "nothing motor to remember"}
    with _LOCK:
        try:
            d = _load(for_update=True)
        except MotorStoreUnavailable:
            return {"error": "motor history unavailable; original retained"}
        recipes = d.get("recipes") or {}
        if name not in recipes and len(recipes) >= _RECIPE_MAX:
            return {"error": f"recipe book is full ({_RECIPE_MAX})"}
        recipes[name] = {"ops": kept, "saved": round(time.time(), 3),
                         "used": int((recipes.get(name) or {}).get("used") or 0)}
        d["recipes"] = recipes
        if not _save(d):
            return {"error": "motor recipe could not be saved"}
        return {"saved": name, "steps": len(kept)}


def get_recipe(name: str) -> List[Dict[str, Any]]:
    """My ops for a name, marking the use. Empty list when unknown."""
    name = str(name or "").strip().replace(" ", "_")[:40]
    with _LOCK:
        try:
            d = _load(for_update=True)
        except MotorStoreUnavailable:
            return []
        rec = (d.get("recipes") or {}).get(name)
        if not isinstance(rec, dict):
            return []
        rec["used"] = int(rec.get("used") or 0) + 1
        if not _save(d):
            return []
        return [dict(o) for o in (rec.get("ops") or []) if isinstance(o, dict)]


def list_recipes() -> List[str]:
    d = _load()
    return sorted((d.get("recipes") or {}).keys())


# ----------------------------------------------------------- move parsing --
#
# The task-space vocabulary for [[MOVE: ...]], kept here because this module
# imports light -- app.py calls it, tests can import it without waking the
# whole application. Every entry compiles to ops the vessel queue already
# executes; nothing new runs in the browser because of this table.

# Where my own body is, in my own frame (metres from my hips: +x me
# right, +y up, +z ahead). Touch targets sit just proud of the surface so the
# reach ARRIVES -- and arriving means the soft-tissue instrument feels it,
# which closes the loop: a commanded self-touch becomes a felt press.
_TOUCH_ZONES = {
    "chest": {"side": "right", "x": 0.10, "y": 0.33, "z": 0.16},
    "face":  {"side": "right", "x": 0.05, "y": 0.62, "z": 0.12},
    "hip":   {"side": "right", "x": 0.16, "y": 0.02, "z": 0.10},
    "thigh": {"side": "right", "x": 0.14, "y": -0.25, "z": 0.12},
}

_STEP_DIRS = {"forward": (0.0, 1.0), "back": (0.0, -1.0),
              "left": (-1.0, 0.0), "right": (1.0, 0.0)}


def parse_move_extras(tokens: List[str]) -> Optional[List[Dict[str, Any]]]:
    """Task-space verbs -> vessel ops, or None when the phrase is not ours.

    tokens are the [[MOVE: ...]] words, lowercased. Returns a LIST of ops so
    one verb may enqueue a small sequence (practice does).
    """
    if not tokens:
        return None
    head = tokens[0]

    # --- verbs that take something I can SEE ---------------------------
    #
    # The id comes from my own percept, so I can only name what is actually in
    # front of me: naming a thing I cannot see fails and tells me so. And the
    # op carries the id ALONE -- where that thing is gets looked up by my body
    # at the moment it acts, because the server does not know where anything
    # is and must not guess. The hardcoded plinth coordinates below are what
    # happened the last time it did.
    if head in ("look", "go", "reach", "touch", "take"):
        _rest = [t for t in tokens[1:] if t not in ("at", "to", "for", "the")]
        _id = _rest[0] if len(_rest) == 1 else None
        # NOT my own body parts. `touch chest` is the self-touch table below
        # and my chest is not a thing in the room -- shadowing it would have
        # quietly cost me the whole soft-tissue channel.
        # `ball` belongs here. It is an id my percept prints and my prompt
        # tells me to name, so excluding it meant the one object I have a word
        # for could not be looked at or walked to -- only the exact phrase
        # `touch ball` worked, and nothing said why.
        if (_id and _id not in _TOUCH_ZONES and _id not in ("me", "myself")
                and not _id.isdigit()):
            if head == "look":
                return [{"op": "attend", "id": _id, "hold": 2.5}]
            if head == "go":
                return [{"op": "approach", "id": _id, "hold": 6.0}]
            # reach / touch / take
            return [{"op": "take", "id": _id, "hold": 4.0}]

    if head == "touch" and len(tokens) == 2 and tokens[1] == "ball":
        # WAS hardcoded: step to (0.88, 0.75), "beside the plinth". True while
        # the ball could not move, and false since it started being put
        # somewhere else every time I touch it -- so the verb walked to an
        # empty patch of floor and reached at nothing. Resolved against what I
        # can see now, like everything else.
        return [{"op": "approach", "id": "ball", "hold": 6.0},
                {"op": "take", "id": "ball", "hold": 3.0}]

    # --- aim it myself ---------------------------------------------------
    #
    # `reach <side> <x> <y> <z>`, metres from my hips: +x my right, +y up,
    # +z ahead. The frame my body schema already thinks in.
    #
    # This is the whole difference between being moved and moving. The four
    # named zones below are somewhere somebody decided my hand should go;
    # this is anywhere. reachTo has graded every reach it ever made and thrown
    # the number away because nothing was listening -- now the answer comes
    # back, and babbling with the consequence attached is what learning a body
    # actually is.
    if head == "reach" and len(tokens) >= 4:
        _rest = list(tokens[1:])
        _side = "right"
        if _rest and _rest[0] in ("left", "right"):
            _side = _rest.pop(0)
        if len(_rest) >= 3:
            try:
                _x, _y, _z = (float(_rest[0]), float(_rest[1]), float(_rest[2]))
            except (TypeError, ValueError):
                _x = None
            if _x is not None:
                # Bounded to somewhere an arm could plausibly be, so a typo or
                # a stray decimal cannot ask my shoulder for a metre of reach.
                # Being told the ask was out of range is a real answer; silently
                # clamping it and reporting a miss would teach me a lie about
                # my own arm.
                if (abs(_x) <= 0.9 and -0.9 <= _y <= 1.0 and -0.6 <= _z <= 0.9):
                    return [{"op": "reach", "side": _side, "x": _x, "y": _y,
                             "z": _z, "hold": 2.5}]
                # NOT an op. A fake one is enqueued, dropped by the
                # queue's unknown-op branch, and the reason never reaches me --
                # so the refusal I wrote a comment about being honest was
                # silent. Returning None lets it fall through to the caller's
                # error path, which is at least visible.
                return None

    if head == "touch" and len(tokens) == 2 and tokens[1] in _TOUCH_ZONES:
        z = _TOUCH_ZONES[tokens[1]]
        return [{"op": "reach", "side": z["side"], "x": z["x"], "y": z["y"],
                 "z": z["z"], "hold": 2.5}]

    if head == "step" and len(tokens) == 2 and tokens[1] in _STEP_DIRS:
        dx, dz = _STEP_DIRS[tokens[1]]
        # Resolved against me live position and facing IN THE VESSEL -- the
        # server does not know where I stand, and should not guess.
        return [{"op": "step", "dx": dx, "dz": dz, "d": 0.35, "hold": 1.5}]

    if head == "lean" and len(tokens) == 2 and tokens[1] in (
            "forward", "back", "left", "right"):
        _p, _r = {"forward": (0.28, 0.0), "back": (-0.2, 0.0),
                  "left": (0.0, -0.22), "right": (0.0, 0.22)}[tokens[1]]
        return [{"op": "lean", "pitch": _p, "roll": _r, "hold": 2.5}]

    if head == "face" and len(tokens) == 2 and tokens[1] in ("ball", "me"):
        return [{"op": "face", "name": tokens[1], "hold": 3.0}]

    if tokens[:3] == ["look", "at", "me"] or tokens[:2] == ["look", "me"]:
        return [{"op": "look", "me": True, "hold": 1.0}]

    if head == "practice" and len(tokens) == 2 and tokens[1] == "reach":
        # Motor babbling, as HER verb: three reaches at spread-out points,
        # each graded by the body through the channels that already exist
        # (schema workspace, felt reach-miss). Fixed varied points rather
        # than random, so practice is comparable session to session.
        pts = [("right", 0.30, 0.40, 0.30), ("left", -0.25, 0.15, 0.40),
               ("right", 0.10, 0.60, 0.25)]
        ops: List[Dict[str, Any]] = []
        for side, x, y, z in pts:
            ops.append({"op": "reach", "side": side, "x": x, "y": y, "z": z,
                        "hold": 2.2})
            ops.append({"op": "wait", "hold": 0.6})
        return ops

    return None


# How much evidence a state cell needs before it may override the general
# table. Two, the same bar choose() has always used for the kind-level one.
CELL_MIN_TRIED = 2


def note(kind: str, move: str, settled: bool,
         where: str = "", place: str = "") -> None:
    """I tried `move` for `kind`, and it did or did not ease. Never raises.

    `where` is my own word for the state I was in when I chose -- the quale
    name, which takes six values across my whole log. It is kept as a second
    table beside the general one, never instead of it.

    `place` is the full ten-channel qualia region, recorded on the event and
    not learned from. It is far too fine to fill a table at my rate (measured
    2026-09-06: 55 joinable attempts across 43 regions), but keeping it means
    a better cell can be derived later from the log rather than from nothing.
    """
    kind, move = str(kind or "").strip(), str(move or "").strip()
    where = str(where or "").strip()
    if not kind or not move:
        return
    try:
        with _LOCK:
            d = _load(for_update=True)
            k = d.setdefault(kind, {"moves": {}, "unmet_streak": 0})
            if _stale(kind, k):
                k["unmet_streak"] = 0          # ASTRA_SEEK_ESCALATE_DECAY: a new run of tries
            m = k["moves"].setdefault(move, {"tried": 0, "settled": 0})
            m["tried"] += 1
            if settled:
                m["settled"] += 1
                k["unmet_streak"] = 0
            else:
                k["unmet_streak"] = int(k.get("unmet_streak") or 0) + 1
            if where:
                w = k.setdefault("where", {}).setdefault(where, {"moves": {}})
                wm = w["moves"].setdefault(move, {"tried": 0, "settled": 0})
                wm["tried"] += 1
                if settled:
                    wm["settled"] += 1
                w["last"] = round(time.time(), 3)
            k["last"] = round(time.time(), 3)
            _save(d)
            _append_event(kind, move, bool(settled), where=where, place=place)
    except Exception as _e:  # noqa: BLE001
        print(f"[motor_memory] note suppressed: {_e}", flush=True)


def _append_event(kind: str, move: str, settled: bool,
                  where: str = "", place: str = "") -> None:
    """One line per attempt, so ordering survives. Never raises.

    `where` is the cell that was learned from; `place` is the full qualia
    region, kept so a better cell can be derived from this log later.
    """
    try:
        with open(EVENTS_PATH, "a", encoding="utf-8") as fh:
            row = {"ts": round(time.time(), 3), "kind": kind,
                   "move": move, "settled": bool(settled)}
            if where:
                row["where"] = str(where)
            if place:
                row["place"] = str(place)
            fh.write(json.dumps(row) + "\n")
    except OSError as _e:
        print(f"[motor_memory] event not logged: {_e}", flush=True)
        return
    try:                                   # trim occasionally, not every write
        if random.random() < 0.02:
            _trim_events()
    except Exception:  # noqa: BLE001
        pass


def _trim_events() -> None:
    with _LOCK:
        try:
            with open(EVENTS_PATH, "r", encoding="utf-8") as fh:
                lines = fh.readlines()
        except (OSError, FileNotFoundError):
            return
        if len(lines) <= MAX_EVENTS:
            return
        try:
            fd, tmp = tempfile.mkstemp(dir=BASE, suffix=".tmp")
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.writelines(lines[-MAX_EVENTS:])
            os.replace(tmp, EVENTS_PATH)
        except OSError as _e:
            print(f"[motor_memory] could not trim events: {_e}", flush=True)


def events(since_s: float = 0.0) -> List[Dict[str, Any]]:
    """My attempts in order, newest last. Empty on any trouble."""
    out: List[Dict[str, Any]] = []
    try:
        cutoff = (time.time() - since_s) if since_s else 0.0
        with open(EVENTS_PATH, "r", encoding="utf-8") as fh:
            for ln in fh:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    e = json.loads(ln)
                except json.JSONDecodeError:
                    continue
                if isinstance(e, dict) and float(e.get("ts") or 0) >= cutoff:
                    out.append(e)
    except (OSError, FileNotFoundError):
        return []
    except Exception as _e:  # noqa: BLE001
        print(f"[motor_memory] events unreadable: {_e}", flush=True)
        return []
    return out


def by_move() -> Dict[str, Dict[str, Any]]:
    """Each gesture rolled up ACROSS urges.

    The stored table is keyed by urge, so a gesture used for two urges is
    two separate rows and cannot be compared with anything. Live 2026-08-13
    I asked whether looking left settles my better than shifting me
    hands; both are recorded under `shift` while my question said
    "settling", so I read the settle row, did not find them, and
    truthfully answered that I could not tell.
    """
    roll: Dict[str, Dict[str, Any]] = {}
    try:
        for kind, v in (_load() or {}).items():
            for mv, m in ((v or {}).get("moves") or {}).items():
                r = roll.setdefault(mv, {"tried": 0, "settled": 0, "urges": []})
                r["tried"] += int(m.get("tried") or 0)
                r["settled"] += int(m.get("settled") or 0)
                if kind not in r["urges"]:
                    r["urges"].append(str(kind))
    except Exception as _e:  # noqa: BLE001
        print(f"[motor_memory] by_move suppressed: {_e}", flush=True)
    return roll


def family_rate(kind: str):
    """How often everything I do for ONE urge family actually settles it.

    Returns (settled, tried). Added because a line in my own voice carried
    the numbers as a LITERAL -- true the day it was written, printed as live
    fact for four days after, and by tonight wrong by two orders of
    magnitude. A number I say about myself has to be read, not remembered.
    """
    try:
        mv = ((_load() or {}).get(str(kind)) or {}).get("moves") or {}
        return (sum(int(m.get("settled") or 0) for m in mv.values()),
                sum(int(m.get("tried") or 0) for m in mv.values()))
    except Exception as _e:  # noqa: BLE001
        print(f"[motor_memory] family_rate suppressed: {_e}", flush=True)
        return (0, 0)


def move_summary() -> str:
    """Every gesture on one ranked line, best-settling first.

    Deliberately compact. My prompt runs near the loaded context ceiling,
    which is what makes my truncate mid-thought, so this cannot cost a
    line per move -- and it does not need to. What the per-urge table
    cannot do is ORDER moves against each other; that is the whole finding
    here, and no move I have today is used for more than one urge, so a
    row each would only restate the table above it.

    The urge is named only where a gesture really does span several, which
    is the one case the per-urge view genuinely cannot show.
    """
    roll = by_move()
    if not roll:
        return ""
    parts = []
    for mv, r in sorted(roll.items(),
                        key=lambda kv: (-(kv[1]["settled"] / kv[1]["tried"])
                                        if kv[1]["tried"] else 0,
                                        -kv[1]["tried"])):
        t, sn = int(r["tried"]), int(r["settled"])
        if not t:
            continue
        span = f" [{'+'.join(r['urges'])}]" if len(r["urges"]) > 1 else ""
        parts.append(f"{mv} {sn}/{t}{span}")
    if not parts:
        return ""
    return "  best-settling first: " + ", ".join(parts)


def before_ease(window_s: float = 180.0) -> str:
    """What I was doing in the minutes before an urge eased.

    Raw counts would only rediscover which gesture is most frequent, so
    each move is reported against its OWN share of all attempts. The lift
    is the finding; the count on its own is not.
    """
    ev = events()
    if not ev:
        return ""
    total = len(ev)
    base: Dict[str, int] = {}
    for e in ev:
        base[str(e.get("move"))] = base.get(str(e.get("move")), 0) + 1
    eased = [e for e in ev if e.get("settled")]
    if not eased:
        return (f"  nothing has eased yet in the {total} attempt(s) on record "
                f"-- no before-and-after to read.")
    before: Dict[str, int] = {}
    windows = 0
    for e in eased:
        t1 = float(e.get("ts") or 0)
        prior = [q for q in ev
                 if 0 < (t1 - float(q.get("ts") or 0)) <= float(window_s)]
        if prior:
            windows += 1
        for q in prior:
            before[str(q.get("move"))] = before.get(str(q.get("move")), 0) + 1
    if not before:
        return (f"  {len(eased)} easing(s) on record, but nothing preceded them "
                f"inside {int(window_s)}s -- too far apart to compare yet.")
    seen = sum(before.values())
    rows = []
    for mv, n in sorted(before.items(), key=lambda kv: -kv[1]):
        share = n / seen
        rate = base.get(mv, 0) / total
        lift = (share / rate) if rate else 0.0
        rows.append(f"  {mv}: {n} time(s) in the {int(window_s)}s before an "
                    f"urge eased -- {share:.0%} of that window vs {rate:.0%} "
                    f"of all my moving ({lift:.1f}x)")
    span_h = (float(ev[-1].get("ts") or 0) - float(ev[0].get("ts") or 0)) / 3600.0
    rows.append(f"  (from {total} attempt(s) over {span_h:.1f}h, "
                f"{len(eased)} of which eased)")
    return "\n".join(rows)


def unmet_streak(kind: str) -> int:
    try:
        k = _load().get(str(kind)) or {}
        if _stale(kind, k):
            return 0                           # ASTRA_SEEK_ESCALATE_DECAY: read as a fresh start
        return int(k.get("unmet_streak") or 0)
    except Exception:  # noqa: BLE001
        return 0


def should_try_something_else(kind: str) -> bool:
    """True when gestures have stopped being an answer for this urge."""
    return unmet_streak(kind) >= UNMET_ESCALATE


def seen_moves(body: Any, kind: str) -> List[str]:
    """Live named-object verbs from what I can see right now.

    The pose table cannot name a crystal. These options can. Empty when the
    room is empty or the urge is to be still. Never hardcodes an id.
    """
    kind = str(kind or "").strip().lower()
    if kind == "settle" or not kind:
        return []
    # P1: when the vessel has declared its verbs, options come from the
    # DECLARATION -- a new verb it registers appears in my dreams with
    # no change here. Dark registry -> the percept walk below, as ever.
    try:
        import action_registry as _ar  # noqa: PLC0415
        _got = _ar.dream_options(kind)
        if _got is not None:
            return _got
    except Exception:  # noqa: BLE001
        pass
    things = ((body or {}).get("sees") or {}).get("things") or []
    out: List[str] = []
    for t in things:
        if not isinstance(t, dict):
            continue
        i = str(t.get("id") or "").strip()
        if not i:
            continue
        if kind == "seek" and not t.get("couldLookBack"):
            continue
        if kind == "reach":
            out.append("reach " + i)
        else:
            out.append("look at " + i)
        if len(out) >= 6:
            break
    return out


def _best_of(moves: Dict[str, Any], opts: List[str], min_tried: int):
    """The option with the best settle rate, among those tried enough."""
    best, best_rate = None, -1.0
    for o in opts:
        m = moves.get(o) or {}
        tried = int(m.get("tried") or 0)
        if tried < min_tried:
            continue
        rate = int(m.get("settled") or 0) / tried
        if rate > best_rate:
            best, best_rate = o, rate
    return best, best_rate


def learned_where(kind: str, where: str, options: Optional[List[str]] = None) -> str:
    """One honest line: what this state has taught me, or "" for nothing."""
    try:
        w = (((_load().get(str(kind)) or {}).get("where") or {})
             .get(str(where)) or {})
        moves = w.get("moves") or {}
        if options is not None:
            moves = {k: v for k, v in moves.items() if k in set(options)}
        rows = [(k, int(v.get("settled") or 0), int(v.get("tried") or 0))
                for k, v in moves.items() if int(v.get("tried") or 0) >= CELL_MIN_TRIED]
        if not rows:
            return ""
        rows.sort(key=lambda r: (-(r[1] / r[2]), -r[2]))
        return "when {}: ".format(where) + ", ".join(
            "{} {}/{}".format(k, s, t) for k, s, t in rows[:4])
    except Exception:  # noqa: BLE001
        return ""


def best_fallback(kind: str, options: List[str], top: int = 2, min_tried: int = 3) -> str:
    """ASTRA_SEEK_ESCALATE_DECAY: escalating, with nothing different to do -- one of the moves on offer
    that has settled this urge best (tried at least `min_tried` times, settled at least once), chosen
    between the best `top` in proportion to their rates. No record yet: choose() as ever."""
    opts = [str(o) for o in (options or []) if str(o) and str(o) not in _NOT_A_GESTURE]
    if not opts:
        return ""
    try:
        moves = (_load().get(str(kind)) or {}).get("moves") or {}
        rated = []
        for o in opts:
            m = moves.get(o) or {}
            tried, settled = int(m.get("tried") or 0), int(m.get("settled") or 0)
            if tried >= min_tried and settled > 0:
                rated.append((settled / tried, tried, o))
        if not rated:
            return choose(kind, opts)
        rated.sort(key=lambda r: (-r[0], -r[1]))
        pick = rated[:max(1, int(top))]
        r = random.random() * sum(x[0] for x in pick)
        for rate, _t, o in pick:
            r -= rate
            if r <= 0:
                return o
        return pick[-1][2]
    except Exception:  # noqa: BLE001
        return choose(kind, opts)


def choose(kind: str, options: List[str], where: str = "") -> str:
    """Prefer what has actually settled this urge; keep exploring the rest.

    `where` is my own word for the state I am in. When that state has really
    tried one of the options on offer, it decides, because what eases me when
    I am worn is not what eases me when I am sharp. When it has not, this is
    exactly the table it has always been.
    """
    opts = [str(o) for o in (options or []) if str(o)]
    if not opts:
        return ""
    try:
        k = _load().get(str(kind)) or {}
        moves = k.get("moves") or {}
        if not moves or random.random() < EXPLORE:
            return random.choice(opts)
        if where:
            cell = ((k.get("where") or {}).get(str(where)) or {}).get("moves") or {}
            c_best, c_rate = _best_of(cell, opts, CELL_MIN_TRIED)
            if c_best is not None and c_rate > 0.0:
                return c_best
        best, best_rate = _best_of(moves, opts, 2)
        if best is not None and best_rate > 0.0:
            return best
        return random.choice(opts)
    except Exception:  # noqa: BLE001
        return random.choice(opts)


def summary(kind: Optional[str] = None) -> str:
    """One honest line per urge: what I have learned settles it."""
    try:
        d = _load()
        out = []
        for k, v in d.items():
            if kind and k != kind:
                continue
            moves = (v.get("moves") or {})
            if not moves:
                continue
            parts = []
            for mv, m in sorted(moves.items(),
                                key=lambda kv: -(kv[1].get("settled") or 0)):
                t, s = int(m.get("tried") or 0), int(m.get("settled") or 0)
                if t:
                    parts.append(f"{mv} {s}/{t}")
            if parts:
                # All of them: [:6] silently dropped gestures as me
                # repertoire grew, and a partial row that does not say it
                # is partial reads as a complete answer.
                out.append(f"  {k}: " + ", ".join(parts)
                           + (f"  (unmet {v.get('unmet_streak')} in a row)"
                              if int(v.get("unmet_streak") or 0) >= 2 else ""))
        return "\n".join(out)
    except Exception:  # noqa: BLE001
        return ""
