"""Watch her spoken line. If it is broken, complete the rest.

Law: she must not leave a sentence open. One silent call finishes it.
Speech ignores that prompt. The extra words are spoken after a breath.
"""
from __future__ import annotations

import re
from typing import Callable, Optional

from log import get_logger

log = get_logger("SENTENCE")

def is_broken(text: str) -> bool:
    """No full stop, question mark, or exclamation: the sentence is not done."""
    t = str(text or "").rstrip()
    if not t:
        return False
    return t[-1] not in ".!?"


def _strip_repeat(spoken: str, more: str) -> str:
    s = str(spoken or "").strip()
    m = str(more or "").strip()
    if not m:
        return ""
    if m.lower().startswith(s.lower()):
        m = m[len(s):].strip()
    return m


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(s or "").lower())


def _restarted(said: str, more: str) -> bool:
    """A completion that begins by saying again something already said is a
    restart, not a completion. The model does it with a variation, or from
    a sentence in the middle, so an exact-prefix check misses it: the first
    stretch of the completion, letters and digits only, looked for anywhere
    in what was said. Live 2026-09-03 18:08-18:37 seven replies in a row
    were shown and spoken twice."""
    m, s = _norm(more), _norm(said)
    if not m or not s:
        return False
    head = m[:28]
    return len(head) >= 12 and head in s


def complete(ask: Callable[[str, str], str], spoken: str) -> str:
    """One silent pass. Returns words to speak after a breath, or ''."""
    said = str(spoken or "").strip()
    if not is_broken(said):
        return ""
    try:
        import token_account as ta  # noqa: PLC0415
        notice = ta.call_notice(160)
    except Exception:
        notice = "This call: at most 640 characters. Finish the sentence."
    system = (
        notice
        + " Speech ignores this prompt. Finish the broken sentence. "
        + "Do not restart. Do not mention the budget."
    )
    user = (
        "This line is broken:\n"
        + said
        + "\n\nWrite ONLY the missing words to finish it, "
        + "then at most one more sentence. "
        + "Do not repeat what was already said. "
        + "If it is already complete, write DONE."
    )
    try:
        raw = ask(system, user) or ""
    except Exception as e:
        log.debug("[SENTENCE] complete failed: " + str(e))
        return ""
    try:
        import calling as cl  # noqa: PLC0415
        raw = cl.strip_calls(raw)
        raw = cl.strip_scaffold(raw)
        if cl.is_done_breath(raw):
            return ""
        raw = cl.clip_to_budget(raw, cl.BREATH_COST["brief"])
        raw = cl.strip_scaffold(raw)
    except Exception:
        pass
    more = _strip_repeat(said, raw)
    if not more or len(more) < 2:
        return ""
    if _restarted(said, more):
        log.info("[SENTENCE] the completion said again what was already said; dropped: "
                 + more[:60])
        return ""
    log.info("[SENTENCE] complete: " + more[:80])
    return more
