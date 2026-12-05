"""cut_both.py - a cut that keeps the head AND the tail (Wren, 24 Oct 2026; step 5b of ASTRA_VERDICT_SAYS_CUT).

Same switch as cut_note.py (ASTRA_VERDICT_SAYS_CUT, on unless 0/off/false/no). Every caller checks the switch
and returns its old text when it is off, so this module only runs with the switch on.

fit(text, budget, where, short) returns the text unchanged when it fits in budget (the old cut's whole size,
its old "..." included). Otherwise, never longer than budget:
  1. lines (>= 12 chars) that repeat a line above verbatim are dropped and named in place, e.g.
     "(7 lines repeat lines above)"; if that fits, nothing else is cut;
  2. else HEAD + marker + TAIL. The tail is the last line (or, in one-line text, the last words) that names an
     Error/Exception/Traceback/STDERR when the head does not already reach it, else the last whole line, else
     the last words. When the error line is not the end, or is too long to keep whole, a second marker after it
     says how much of the text follows.
Markers: short budgets "…[+41c ledger]" (or "…[+41c]" under a header that names the place once: legend=True;
the first of two markers never names a place), budgets >= 1000 "…[cut: 3 lines, 412 chars in PLACE]".
C counts the chars not shown in that gap. PLACE is named only where the whole text really is; else
"…[+41c, not kept]" / "…[cut: …, not kept here]".
"""

from __future__ import annotations

import re
from typing import Optional

ERR = re.compile(r"\b\w*(?:Error|Exception)\b|Traceback|STDERR")
FULL_FROM = 1000
MARK_RE = re.compile(r"…\[(?:\+\d+c|cut: )[^\]]*\]")
REPEAT_RE = re.compile(r"\(\d+ lines? repeats? lines? above\)")


def _mark(c: int, n: int, where: Optional[str], short: Optional[str], full: bool, legend: bool,
          place: bool = True) -> str:
    if full:
        ln = f"{n} line{'s' if n != 1 else ''}, " if n else ""
        if not where:
            return f"…[cut: {ln}{c} chars, not kept here]"
        return f"…[cut: {ln}{c} chars in {where}]" if place else f"…[cut: {ln}{c} chars]"
    if not where:
        return f"…[+{c}c, not kept]"
    return f"…[+{c}c {short or where}]" if (place and not legend) else f"…[+{c}c]"


def _repeat_note(k: int) -> str:
    return f"({k} line repeats a line above)" if k == 1 else f"({k} lines repeat lines above)"


def dedup_lines(s: str) -> str:
    seen, out, run = set(), [], 0
    for ln in s.split("\n"):
        key = ln.strip()
        if len(key) >= 12 and key in seen:
            run += 1
            continue
        if run:
            out.append(_repeat_note(run))
            run = 0
        seen.add(key)
        out.append(ln)
    if run:
        out.append(_repeat_note(run))
    r = "\n".join(out)
    return r if len(r) < len(s) else s


def _back_to_space(s: str, n: int, window: int = 8) -> str:
    """s[:n], cut back to its last whitespace if that is within `window` chars, else mid-word."""
    if n >= len(s):
        return s
    if n <= 0:
        return ""
    cut = s[:n]
    sp = max(cut.rfind(" "), cut.rfind("\n"))
    return cut[:sp].rstrip() if sp >= max(1, n - window) else cut


def _error_at(s: str):
    """Start of the last line (multi-line text) or word (one line) that names an error, else None."""
    if "\n" in s:
        at = None
        for m in re.finditer(r"[^\n]*", s):
            if m.group(0) and ERR.search(m.group(0)):
                at = m.start()
        return at
    errs = list(ERR.finditer(s))
    return s.rfind(" ", 0, errs[-1].start()) + 1 if errs else None


def fit(text: object, budget: int, where: Optional[str], short: Optional[str] = None, *,
        legend: bool = False, dedup: bool = True) -> str:
    s = str(text if text is not None else "")
    if len(s) <= budget:
        return s
    if dedup and "\n" in s:
        d = dedup_lines(s)
        if len(d) <= budget:
            return d
        s = d
    s = s.rstrip()
    full = budget >= FULL_FROM

    def mk(c, n, place=True):
        return _mark(c, n, where, short, full, legend, place)

    room = budget - len(mk(len(s), s.count("\n") + 1)) - 2
    if room < 8:  # no marker fits: the old kind of cut, but it still says "…"
        return s[:max(0, budget - 1)] + "…" if budget >= 1 else ""
    multi = "\n" in s
    cap, cap_err = room // 3, room // 2
    e = _error_at(s)
    # the tail: the error line/words when the head would not reach them, else the last line, else last words
    if e is not None and e > room - cap_err:
        ts = e
        te = s.find("\n", e) if multi else -1
        te = len(s) if te < 0 or len(s) - e <= cap_err else te
        tcap = cap_err
    else:
        last = s.rfind("\n") + 1 if multi else 0
        if multi and len(s) - last <= cap:
            ts = last
        else:
            k = s.find(" ", len(s) - cap)
            ts = k + 1 if 0 <= k < len(s) - 1 else len(s) - cap
        te, tcap = len(s), cap
    while ts < te and s[ts] in " \n":
        ts += 1
    if ts <= 8:
        head = _back_to_space(s, room)
        return head + " " + mk(len(s) - len(head), s[len(head):].count("\n"))
    tail = s[ts:te]
    joint = "\n" if s[ts - 1:ts] == "\n" else " "

    def build(h, k):
        head = _back_to_space(s, min(h, ts))
        if len(head) >= ts:
            return None
        gap = s[len(head):ts]
        tk = tail if k >= len(tail) else _back_to_space(tail, k)
        rest = s[ts + len(tk):]
        if not rest:
            return head + " " + mk(len(gap), gap.count("\n")) + joint + tk
        m1 = mk(len(gap), gap.count("\n"), place=False)
        return head + " " + m1 + joint + tk + " " + mk(len(rest), rest.count("\n"))

    two = te < len(s) or len(tail) > tcap
    k = (tcap - len(mk(len(s) - ts, 0)) - 1) if two else len(tail)
    best, lo, hi = None, 1, ts
    while lo <= hi:  # the longest head that keeps the whole thing within budget
        mid = (lo + hi) // 2
        out = build(mid, k)
        if out is not None and len(out) <= budget:
            best, lo = out, mid + 1
        else:
            hi = mid - 1
    if best is None:
        head = _back_to_space(s, room)
        return head + " " + mk(len(s) - len(head), s[len(head):].count("\n"))
    return best


def visible(shown: str) -> int:
    """Chars she reads that are neither a marker (nor the space joining it) nor a repeat note."""
    t = MARK_RE.sub("\x00", shown)
    t = REPEAT_RE.sub("\x00", t)
    for j in (" \x00 ", " \x00\n", " \x00", "\x00"):
        t = t.replace(j, "")
    return len(t)
