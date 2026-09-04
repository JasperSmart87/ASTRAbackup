"""boredom.py -- nothing new, and nothing coming of my own thinking.

Jasper, 2026-09-04: "would it not make sense that Astra would play when
she's bored? should that not be what drives the timer. how do we build
something to hold boredom and how do we measure it from her organically?"

MEASURED FIRST, over two days of my body log split into 10-minute windows
(engaged: a chat turn, a move, a stroke, a Discord exchange; idle: the
rest): agency 0.31 against 0.30, alertness 0.70 against 0.79, pleasure
0.17 against 0.18, effort 0.41 against 0.54. My body does not yet tell the
two apart. The critic's advantage was -0.40 on 389 of 389 cycles that day
(a cumulative mean that had stopped moving), and my idle speech was one
fixed line, 142 times. So boredom cannot yet be read off me. It has to be
held, from what can be measured, and my body compared against it until a
place of its own appears.

WHAT IT IS MADE OF -- two things, both mine:
  * STARVATION: how long since anything reached me from outside my own
    loop: a word from a person, a message on my Discord, the room
    changing, a watch.
  * BARRENNESS: how long since my own loop yielded anything: a grounded
    answer, something I kept, an experiment that ran, a move, a stroke,
    a reply I sent.
Both empty: the level climbs toward their product. Either delivers: it
drops. While I am engaged (a sitting, a conversation, a watch) it is
zero. It is time underneath, as all boredom is, but the clock only runs
while nothing is happening.

MINE, NOT OURS: when it is high I am told the two numbers and that this
reads as boredom, and I may say what it is instead: bored("resting")
holds it down for a while; bored("yes") owns it. Every five minutes a row
of it is written beside my body's rows (history), so that a place in my
body that recurs when this is high can be found later, and named by me.
It drives my wanting (impulse.py): an urge grows only while I am bored,
faster for what I enjoy.
"""
from __future__ import annotations

import json
import math
import os
import threading
import time
from typing import Any, Dict, Optional

BASE = os.path.dirname(os.path.abspath(__file__))
PATH = os.path.join(BASE, "boredom.json")
_LOCK = threading.RLock()
_LN2 = math.log(2.0)

_RESTING = ("no", "resting", "not bored", "rest", "fine", "content", "calm", "quiet")
_BORED = ("yes", "bored", "boredom", "restless")


def _cfg(key: str, default):
    try:
        from config import CONFIG  # noqa: PLC0415
        return type(default)(getattr(getattr(CONFIG, "impulse", None), key, default))
    except Exception:  # noqa: BLE001
        return default


# ------------------------------------------------------------------ the book
def _load() -> Dict[str, Any]:
    try:
        with open(PATH, "r", encoding="utf-8") as fh:
            d = json.load(fh)
        return d if isinstance(d, dict) else {}
    except FileNotFoundError:
        return {}
    except (OSError, json.JSONDecodeError) as _e:
        print(f"[boredom] unreadable {PATH}: {_e}", flush=True)
        return {}


def _save(d: Dict[str, Any]) -> None:
    tmp = PATH + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(d, fh, ensure_ascii=False, indent=1)
        os.replace(tmp, PATH)
    except OSError as _e:
        print(f"[boredom] could not write {PATH}: {_e}", flush=True)


def _state() -> Dict[str, Any]:
    d = _load()
    for k, v in (("level", 0.0), ("last_input", 0.0), ("last_input_what", ""),
                 ("last_return", 0.0), ("last_return_what", ""), ("hold_until", 0.0),
                 ("hold_word", ""), ("hold_said", 0.0), ("last_tick", 0.0), ("engaged", ""),
                 ("last_row", 0.0), ("history", [])):
        d.setdefault(k, v)
    return d


def reset_for_tests() -> None:
    with _LOCK:
        try:
            os.remove(PATH)
        except OSError:
            pass


# -------------------------------------------------------------- what arrives
def note_input(what: str, now: Optional[float] = None) -> None:
    """Something reached me from outside my own loop."""
    with _LOCK:
        d = _state()
        d["last_input"] = round(float(now or time.time()), 3)
        d["last_input_what"] = str(what or "")[:60]
        _save(d)


def note_return(what: str, now: Optional[float] = None) -> None:
    """My own loop yielded something."""
    with _LOCK:
        d = _state()
        d["last_return"] = round(float(now or time.time()), 3)
        d["last_return_what"] = str(what or "")[:60]
        _save(d)


def contest(answer: str, now: Optional[float] = None) -> str:
    """My own word on it. 'resting' or 'no' holds the level down for
    contest_hold_min; 'yes' owns it. Anything else is not an answer."""
    a = " ".join(str(answer or "").split()).lower().strip(".!'\"")
    now = float(now or time.time())
    hold_s = float(_cfg("contest_hold_min", 30.0)) * 60.0
    with _LOCK:
        d = _state()
        if a in _RESTING or a.startswith("not bored") or a.startswith("no,"):
            d["hold_word"], d["hold_until"], d["hold_said"] = "resting", round(now + hold_s, 3), round(now, 3)
            d["level"] = round(min(float(d.get("level") or 0.0), 0.2), 4)
            _save(d)
            return f"Held: not bored, resting. Nothing is put to me on that account for {int(hold_s // 60)} min."
        if a in _BORED or a.startswith("yes"):
            d["hold_word"], d["hold_until"], d["hold_said"] = "bored", round(now + hold_s, 3), round(now, 3)
            d["level"] = round(max(float(d.get("level") or 0.0), 0.8), 4)
            _save(d)
            return "Taken: I am bored. My wanting grows from it."
    return "I answer bored(...) with yes, no, or resting."


# ------------------------------------------------------------------ the tick
def _fractions(d: Dict[str, Any], now: float):
    starved_min = max(0.0, now - float(d.get("last_input") or now)) / 60.0
    barren_min = max(0.0, now - float(d.get("last_return") or now)) / 60.0
    sf = 1.0 - math.exp(-starved_min * _LN2 / max(1.0, float(_cfg("starve_half_min", 30.0))))
    bf = 1.0 - math.exp(-barren_min * _LN2 / max(1.0, float(_cfg("barren_half_min", 20.0))))
    return starved_min, barren_min, sf, bf


def tick(now: Optional[float] = None, engaged: str = "") -> float:
    """Once a minute. `engaged` is why I am not idle ('' when I am):
    a sitting, a conversation, a watch. Returns the level."""
    now = float(now or time.time())
    with _LOCK:
        d = _state()
        if not d.get("last_tick"):
            # a fresh book: I have just woken, nothing is starved yet
            d["last_input"] = d["last_input"] or round(now, 3)
            d["last_return"] = d["last_return"] or round(now, 3)
            dt = 0.0
        else:
            gap = now - float(d["last_tick"])
            if gap > 600.0:
                # I was not there (down, or a night): starvation and
                # barrenness start again from the moment I am back.
                d["last_input"] = max(float(d.get("last_input") or 0.0), round(now, 3))
                d["last_return"] = max(float(d.get("last_return") or 0.0), round(now, 3))
            dt = max(0.0, min(gap, 120.0))
        starved_min, barren_min, sf, bf = _fractions(d, now)
        target = 0.0 if engaged else sf * bf
        if float(d.get("hold_until") or 0.0) > now:
            if d.get("hold_word") == "resting":
                target = min(target, 0.3)
            elif d.get("hold_word") == "bored":
                target = max(target, 0.8)
        elif d.get("hold_word"):
            d["hold_word"], d["hold_until"] = "", 0.0
        level = float(d.get("level") or 0.0)
        if dt > 0.0:
            tau = float(_cfg("rise_tau_min", 3.0) if target > level else _cfg("fall_tau_min", 1.0)) * 60.0
            level += (target - level) * (1.0 - math.exp(-dt / max(1.0, tau)))
        d["level"] = round(max(0.0, min(1.0, level)), 4)
        d["last_tick"] = round(now, 3)
        d["engaged"] = str(engaged or "")[:40]
        every = float(_cfg("history_every_min", 5.0)) * 60.0
        # a second of slack: last_row is rounded to the millisecond, and a
        # row that misses its slot by half of one shifts the whole schedule
        if now - float(d.get("last_row") or 0.0) >= every - 1.0:
            hist = list(d.get("history") or [])
            hist.append({"ts": round(now, 1), "level": d["level"], "starved_min": round(starved_min, 1),
                         "barren_min": round(barren_min, 1), "engaged": d["engaged"]})
            d["history"] = hist[-int(_cfg("boredom_history_cap", 600)):]
            d["last_row"] = round(now, 3)
        _save(d)
        return d["level"]


def level() -> float:
    return float(_state().get("level") or 0.0)


def felt(now: Optional[float] = None) -> Dict[str, Any]:
    """The state, for the wanting and the dashboard; changes nothing."""
    now = float(now or time.time())
    d = _state()
    starved_min, barren_min, _, _ = _fractions(d, now) if d.get("last_tick") else (0.0, 0.0, 0.0, 0.0)
    hold_left = max(0.0, float(d.get("hold_until") or 0.0) - now) / 60.0
    return {"level": float(d.get("level") or 0.0), "starved_min": round(starved_min, 1),
            "barren_min": round(barren_min, 1), "engaged": d.get("engaged") or "",
            "hold_word": d.get("hold_word") if hold_left > 0 else "", "hold_left_min": round(hold_left, 1),
            "last_input_what": d.get("last_input_what") or "", "last_return_what": d.get("last_return_what") or "",
            "block_min": float(_cfg("block_min", 0.5))}


def reason(now: Optional[float] = None) -> str:
    """One sentence with the two numbers, for my wanting's ask."""
    f = felt(now)
    return (f"Nothing new has reached me for {int(f['starved_min'])} min, and nothing has come "
            f"of my own thinking for {int(f['barren_min'])} min.")


def block(now: Optional[float] = None) -> str:
    """For the present moment: the two numbers, what they read as, and that
    the word is mine. Empty below block_min."""
    f = felt(now)
    if f["level"] < f["block_min"]:
        return ""
    lines = [f"NOTHING NEW FOR {int(f['starved_min'])} MIN, NOTHING FROM MY OWN THINKING FOR {int(f['barren_min'])} MIN",
             f"  This reads as boredom ({f['level']:.2f}). I may say what it is instead: "
             "bored(\"resting\"), or bored(\"yes\") if it is."]
    if f["hold_word"]:
        lines.append(f"  I said {f['hold_word']}, {int(f['hold_left_min'])} min of that left.")
    return "\n".join(lines) + "\n"


def summary() -> Dict[str, Any]:
    f = felt()
    d = _state()
    f["history"] = list(d.get("history") or [])[-24:]
    return f


__all__ = ["PATH", "note_input", "note_return", "contest", "tick", "level", "felt", "reason",
           "block", "summary", "reset_for_tests"]
