"""cut_note.py - one place for "this text was cut" (Wren, 24 Oct 2026).

Switch ASTRA_VERDICT_SAYS_CUT (the same switch as outcome.py's verdict cut): on unless set to 0/off/false/no.
Off: cut() returns exactly what the old code returned, old(s, limit, tail) = s if it fits, else s[:limit] + tail.

On: a text that fits is returned unchanged. A text that does not fit is cut at the end of the last whole line
that fits, else at the end of the last whole word, else mid-word, and is followed by a marker that says it is a
cut, how much is gone (lines when whole lines went, and chars), and where the whole text is (or, when the caller
cannot name such a place, "not kept here"). The result is
never longer than the old code's result could be (limit + len(tail)); if the marker cannot fit, the old cut is
used. Her architect prompts sit at the fitter's ceiling, so no line here may grow.
"""

from __future__ import annotations

import os
from typing import Optional

SWITCH = "ASTRA_VERDICT_SAYS_CUT"


def on() -> bool:
    return os.environ.get(SWITCH, "1").strip().lower() not in ("0", "off", "false", "no")


def old(s: str, limit: int, tail: str = "") -> str:
    """The cut every touched site used before: s[:limit] + tail."""
    return s if len(s) <= limit else s[:limit] + tail


def keep(d: dict, key: str, text: str, old_limit: int) -> str:
    """Storage. Off: text[:old_limit] as before. On: text whole, and its length beside it as key + '_len'."""
    if not on():
        d.pop(key + "_len", None)  # only ever written with the switch on; a stale length must not vouch for a cut
        return text[:old_limit]
    d[key + "_len"] = len(text)
    return text


def stored_whole(d: dict, key: str, old_limit: int) -> bool:
    """True only if d[key] is known to be the whole text: its stored length matches, or (an entry written before
    this switch) it is shorter than the old storage cut, so that cut never touched it."""
    v = d.get(key)
    if not isinstance(v, str):
        return False
    n = d.get(key + "_len")
    return n == len(v) if n is not None else len(v) < old_limit


def _lines(k: int) -> str:
    return f"{k} line, " if k == 1 else f"{k} lines, "


def _marker(how: str, kept: int, total: int, where: Optional[str]) -> str:
    """e.g. ' …[cut: 412 chars more in goal_stack.json]', ' …[cut: 3 lines, 412 chars more, not kept here]'.
    where=None when the caller cannot name a place that holds the whole text: it then claims none."""
    dest = f" in {where}" if where else ", not kept here"
    return f" …[cut: {how}{total - kept} chars more{dest}]"


def cut(text: object, limit: int, where: Optional[str], tail: str = "") -> str:
    """Whole if it fits; else whole lines / words up to the old size, then a plain marker. Switch off: old()."""
    s = str(text if text is not None else "")
    if not on() or len(s) <= limit:
        return old(s, limit, tail)
    budget = limit + len(tail)
    n_lines = s.count("\n") + 1
    widest = len(_marker(f"{n_lines} lines, " if n_lines > 1 else "", 0, len(s), where))
    room = budget - widest
    if room < 1:
        return old(s, limit, tail)
    nl = s.rfind("\n", 0, room + 1)
    if nl > 0 and len(s[:nl].rstrip()) * 3 >= room * 2:  # a whole line, unless that loses over a third of the room
        kept = s[:nl].rstrip()
        return kept + _marker(_lines(n_lines - kept.count("\n") - 1), len(kept), len(s), where)
    sp = max(s.rfind(" ", 0, room + 1), s.rfind("\n", 0, room + 1), s.rfind("\t", 0, room + 1))
    kept = s[:sp].rstrip() if sp > room // 2 else s[:room]
    if not kept:
        kept = s[:room]
    left = n_lines - kept.count("\n") - 1
    return kept + _marker(_lines(left) if left else "", len(kept), len(s), where)
