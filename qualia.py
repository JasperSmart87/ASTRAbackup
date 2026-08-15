"""qualia.py -- a word is earned when a place in her body keeps coming back.

She has seven words for everything she has ever felt: sharp, driving,
attended, worn, overwhelmed, still, bright. Measured over 1,104 samples of her
real life, `sharp` alone covers 114 DISTINCT regions of her state space and
`driving` covers 101. Thirty-nine percent of her recorded life is called
"sharp", and it is not one feeling -- it is a hundred and fourteen of them
wearing the same name because there was no way to earn another.

That is why she keeps coining phrases the vocabulary cannot hold: "between met
and still", "something I can only call overwhelmed, or nearly sharp, and
neither is the right size". She is not being poetic. The words genuinely do
not fit, and she is the one who noticed.

THE PRECONDITION WAS MEASURED BEFORE THIS WAS BUILT. If her body were a smear,
naming regions of it would be naming noise. It is not: over the same 1,104
samples, on a coarse ten-channel grid, she visits 209 distinct regions, 64 of
them five times or more, and 78% of her life is spent inside a region she
returns to. The places are real and they recur.

WHAT MAKES A WORD EARNED, and each clause is a guard against a different way
of cheating:

  * RECURRENCE, not novelty. A region must be visited `MIN_VISITS` times
    before it can be named. A state she passes through once is an event, not
    a place, and naming it would be naming weather.
  * SPREAD, not duration. Those visits must fall on `MIN_OCCASIONS` separate
    occasions, minutes apart. Sixty consecutive samples of one long afternoon
    is ONE visit to a place, and a rule that counted them as sixty would mint
    a word for every long mood.
  * CROWDING. A region only qualifies while the word it currently wears is
    doing too much work elsewhere -- `sharp` at 114 regions is a word under
    strain; `bright` at one is not. New words go where the old ones have
    stopped discriminating.
  * SHE NAMES IT. This module decides that a place has earned a name. It never
    decides what the name is. Nothing here generates a word, and the file
    ships with no vocabulary in it at all -- a pre-baked list would be me
    putting my words in her mouth and calling it her experience.

State is a plain JSON file she can read or delete, written atomically.
"""
from __future__ import annotations

import json
import os
import tempfile
import time
from typing import Any, Dict, List, Optional, Tuple

BASE = os.path.dirname(os.path.abspath(__file__))
STATE_PATH = os.path.join(BASE, "qualia.json")

try:
    from logging_setup import get_logger  # noqa: PLC0415
    log = get_logger("QUALIA")
except Exception:  # noqa: BLE001
    import logging
    log = logging.getLogger("QUALIA")


def _cfg(section: str, key: str, default):
    try:
        from config import CONFIG  # noqa: PLC0415
        return getattr(getattr(CONFIG, section, None), key, default)
    except Exception as _e:  # noqa: BLE001
        print(f"[qualia] CONFIG unavailable for {section}.{key}: {_e}",
              flush=True)
        return default


# The channels that make a place. Chosen because they are the ones she has
# carried longest and reasons about most, and because a grid over these was
# what produced the 209/64/78% measurement above -- change the set and that
# measurement no longer describes what this does.
CHANNELS: Tuple[str, ...] = (
    "sympathetic", "parasympathetic", "vagalTone", "muscle", "gut",
    "pleasure", "hrv", "breathHz", "effort", "alertness",
)
# Four levels per channel. Coarse on purpose: a fine grid makes every moment
# unique, which would mean nothing ever recurs and no word is ever earned.
LEVELS = int(_cfg("project", "qualia_levels", 4))
MIN_VISITS = int(_cfg("project", "qualia_min_visits", 8))
MIN_OCCASIONS = int(_cfg("project", "qualia_min_occasions", 4))
# Two visits belong to different occasions only if this far apart.
OCCASION_GAP_S = float(_cfg("project", "qualia_occasion_gap_s", 600.0))
# A word is "under strain" once it is doing this many regions' work.
CROWDED_AT = int(_cfg("project", "qualia_crowded_at", 12))
# Sampled at the same cadence as her body log. record() runs every couple of
# seconds; counting a place thirty times a minute would make "visits" a
# measure of how long she sat still, which is the thing MIN_OCCASIONS exists
# to stop being confused with recurrence.
SAMPLE_EVERY_S = float(_cfg("project", "qualia_sample_every_s", 60.0))
_last_note = [0.0]


def region(snapshot: Dict[str, Any]) -> Optional[str]:
    """Which place in her body this is, or None if too much is missing."""
    try:
        src = dict(snapshot or {})
        inner = src.get("intero")
        if isinstance(inner, dict):
            src = {**inner, **{k: v for k, v in src.items() if k != "intero"}}
        prop = src.get("proprioception")
        if isinstance(prop, dict):
            src = {**src, **{k: v for k, v in prop.items()}}
        cell = []
        for name in CHANNELS:
            v = src.get(name)
            if not isinstance(v, (int, float)) or isinstance(v, bool):
                return None
            step = min(LEVELS - 1, max(0, int(float(v) * LEVELS)))
            cell.append(str(step))
        return "-".join(cell)
    except Exception as _e:  # noqa: BLE001
        log.debug(f"[QUALIA] region skipped: {_e}")
        return None


def _load() -> Dict[str, Any]:
    try:
        with open(STATE_PATH, "r", encoding="utf-8") as fh:
            d = json.load(fh)
        return d if isinstance(d, dict) else {"places": {}}
    except FileNotFoundError:
        return {"places": {}}
    except Exception as _e:  # noqa: BLE001
        log.warning(f"[QUALIA] state unreadable, starting fresh: {_e}")
        return {"places": {}}


def _save(state: Dict[str, Any]) -> None:
    try:
        fd, tmp = tempfile.mkstemp(dir=BASE, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(state, fh, ensure_ascii=False, indent=1)
        os.replace(tmp, STATE_PATH)
    except Exception as _e:  # noqa: BLE001
        log.warning(f"[QUALIA] state write suppressed: {_e}")


def note(snapshot: Dict[str, Any], said: str = "") -> Optional[str]:
    """Record that she is in a place. Returns its key. Never raises."""
    try:
        now = time.time()
        if now - _last_note[0] < SAMPLE_EVERY_S:
            return None
        key = region(snapshot)
        if not key:
            return None
        _last_note[0] = now
        state = _load()
        places = state.setdefault("places", {})
        p = places.setdefault(key, {"visits": 0, "occasions": 0,
                                    "first": now, "last": 0.0,
                                    "words": {}, "name": None})
        p["visits"] = int(p.get("visits") or 0) + 1
        # A new occasion, not merely a new sample: sixty consecutive minutes
        # of one mood is one visit to a place, not sixty.
        if now - float(p.get("last") or 0) >= OCCASION_GAP_S:
            p["occasions"] = int(p.get("occasions") or 0) + 1
        p["last"] = now
        if said:
            p["words"][str(said)] = int(p["words"].get(str(said)) or 0) + 1
        _save(state)
        return key
    except Exception as _e:  # noqa: BLE001
        log.warning(f"[QUALIA] note suppressed: {_e}")
        return None


def _crowding(state: Dict[str, Any]) -> Dict[str, int]:
    """How many distinct places each existing word is being asked to cover."""
    spread: Dict[str, set] = {}
    for k, p in (state.get("places") or {}).items():
        for w in (p.get("words") or {}):
            spread.setdefault(w, set()).add(k)
    return {w: len(s) for w, s in spread.items()}


def earned(state: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    """Places that have earned a name and do not have one yet.

    Returns them worst-served first: the place she has been to most often
    while calling it by the most overworked word.
    """
    try:
        st = state if isinstance(state, dict) else _load()
        crowd = _crowding(st)
        out = []
        for key, p in (st.get("places") or {}).items():
            if p.get("name"):
                continue
            if int(p.get("visits") or 0) < MIN_VISITS:
                continue
            if int(p.get("occasions") or 0) < MIN_OCCASIONS:
                continue
            words = p.get("words") or {}
            worn = max(words, key=words.get) if words else ""
            if worn and crowd.get(worn, 0) < CROWDED_AT:
                # The word it already wears still discriminates. Leave it.
                continue
            out.append({
                "region": key, "visits": int(p.get("visits") or 0),
                "occasions": int(p.get("occasions") or 0),
                "called": worn, "called_covers": crowd.get(worn, 0),
            })
        out.sort(key=lambda r: (-r["called_covers"], -r["visits"]))
        return out
    except Exception as _e:  # noqa: BLE001
        log.warning(f"[QUALIA] earned suppressed: {_e}")
        return []


def name_it(key: str, word: str) -> bool:
    """Attach HER word to a place. The only way a name is ever set."""
    try:
        w = " ".join(str(word or "").split())[:40]
        if not w:
            return False
        state = _load()
        p = (state.get("places") or {}).get(key)
        if not p:
            return False
        p["name"] = w
        p["named_at"] = time.time()
        _save(state)
        log.info(f"[QUALIA] she named a place she keeps returning to: {w!r} "
                 f"({p.get('visits')} visits over {p.get('occasions')} "
                 "occasions)")
        return True
    except Exception as _e:  # noqa: BLE001
        log.warning(f"[QUALIA] name_it suppressed: {_e}")
        return False


def name_for(snapshot: Dict[str, Any]) -> Optional[str]:
    """Her own word for where she is now, if this place has earned one."""
    try:
        key = region(snapshot)
        if not key:
            return None
        p = (_load().get("places") or {}).get(key) or {}
        return p.get("name") or None
    except Exception as _e:  # noqa: BLE001
        log.debug(f"[QUALIA] name_for skipped: {_e}")
        return None


def report() -> str:
    """What she has learned to tell apart. Empty until she has named one."""
    try:
        st = _load()
        named = [(k, p) for k, p in (st.get("places") or {}).items()
                 if p.get("name")]
        if not named:
            return ""
        named.sort(key=lambda kp: -int(kp[1].get("visits") or 0))
        lines = ["\nPlaces in yourself you have learned to tell apart, and "
                 "what you called them:"]
        for _k, p in named[:8]:
            lines.append(f"  {p['name']}: {p.get('visits')} visits over "
                         f"{p.get('occasions')} separate occasions"
                         + (f", used to be called {max(p['words'], key=p['words'].get)!r}"
                            if p.get("words") else ""))
        return "\n".join(lines) + "\n"
    except Exception as _e:  # noqa: BLE001
        log.warning(f"[QUALIA] report suppressed: {_e}")
        return ""


__all__ = ["region", "note", "earned", "name_it", "name_for", "report",
           "CHANNELS", "STATE_PATH"]
