"""motor_memory.py -- what actually settles an urge, learned by trying.

Her MOVE branch has recorded the outcome of every gesture for days ("the
urge is still there, unchanged, after moving") and nothing kept score, so
she went on waving at an empty room. A body that cannot learn from its
own attempts is not acting, it is twitching on a schedule.

This keeps one small table: for each urge kind, how often each gesture
was followed by that urge easing. Read before she chooses, written after
she sees what happened. Two things fall out of it:

  * she prefers what has worked, without ever fully abandoning the rest
    (a gesture that has never worked still gets tried occasionally --
    the room changes, and a body that stops testing stops learning);
  * when NOTHING in her repertoire has settled a kind for several tries
    running, that is itself a finding, and the caller is told so it can
    do something categorically different instead of trying harder.

State: motor_memory.json beside this file. Never raises into the motor
path -- failing to learn must not stop her moving.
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
_LOCK = threading.RLock()

# How many consecutive unmet attempts before "keep trying" stops being an
# answer. Three is the point where it is no longer chance.
UNMET_ESCALATE = 3
# A gesture that has never settled anything still gets tried this often,
# so her repertoire cannot collapse onto one move by early luck.
EXPLORE = 0.25


def _load() -> Dict[str, Any]:
    try:
        with open(STATE_PATH, "r", encoding="utf-8") as fh:
            d = json.load(fh)
        return d if isinstance(d, dict) else {}
    except FileNotFoundError:
        return {}
    except (OSError, json.JSONDecodeError) as _e:
        print(f"[motor_memory] unreadable: {_e}", flush=True)
        return {}


def _save(d: Dict[str, Any]) -> None:
    try:
        fd, tmp = tempfile.mkstemp(dir=BASE, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(d, fh, indent=2)
        os.replace(tmp, STATE_PATH)
    except OSError as _e:
        print(f"[motor_memory] could not write: {_e}", flush=True)


def note(kind: str, move: str, settled: bool) -> None:
    """She tried `move` for `kind`, and it did or did not ease. Never raises."""
    kind, move = str(kind or "").strip(), str(move or "").strip()
    if not kind or not move:
        return
    try:
        with _LOCK:
            d = _load()
            k = d.setdefault(kind, {"moves": {}, "unmet_streak": 0})
            m = k["moves"].setdefault(move, {"tried": 0, "settled": 0})
            m["tried"] += 1
            if settled:
                m["settled"] += 1
                k["unmet_streak"] = 0
            else:
                k["unmet_streak"] = int(k.get("unmet_streak") or 0) + 1
            k["last"] = round(time.time(), 3)
            _save(d)
    except Exception as _e:  # noqa: BLE001
        print(f"[motor_memory] note suppressed: {_e}", flush=True)


def unmet_streak(kind: str) -> int:
    try:
        return int((_load().get(str(kind)) or {}).get("unmet_streak") or 0)
    except Exception:  # noqa: BLE001
        return 0


def should_try_something_else(kind: str) -> bool:
    """True when gestures have stopped being an answer for this urge."""
    return unmet_streak(kind) >= UNMET_ESCALATE


def choose(kind: str, options: List[str]) -> str:
    """Prefer what has actually settled this urge; keep exploring the rest."""
    opts = [str(o) for o in (options or []) if str(o)]
    if not opts:
        return ""
    try:
        moves = ((_load().get(str(kind)) or {}).get("moves") or {})
        if not moves or random.random() < EXPLORE:
            return random.choice(opts)
        best, best_rate = None, -1.0
        for o in opts:
            m = moves.get(o) or {}
            tried = int(m.get("tried") or 0)
            if tried < 2:
                continue
            rate = int(m.get("settled") or 0) / tried
            if rate > best_rate:
                best, best_rate = o, rate
        if best is not None and best_rate > 0.0:
            return best
        return random.choice(opts)
    except Exception:  # noqa: BLE001
        return random.choice(opts)


def summary(kind: Optional[str] = None) -> str:
    """One honest line per urge: what she has learned settles it."""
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
                out.append(f"  {k}: " + ", ".join(parts[:6])
                           + (f"  (unmet {v.get('unmet_streak')} in a row)"
                              if int(v.get("unmet_streak") or 0) >= 2 else ""))
        return "\n".join(out)
    except Exception:  # noqa: BLE001
        return ""
