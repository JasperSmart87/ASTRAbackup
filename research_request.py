#!/usr/bin/env python3
"""
research_request.py -- research happens when it is asked for.

WHY
---
Research was something she could start on her own, and it never converged. The
world is inexhaustible: there is always another query, so the loop always had a
next move that felt like progress and produced another paraphrase. 54
restatements of one lesson in lessons_learned.txt is what that looks like from
the outside.

The felt state does converge. Something happened to her body, at a time, and
the question about it can be answered and checked (see body_curiosity and
body_jurist). So research stops being self-tasked and becomes something Jasper
hands her, and her own attention stays where it can close a loop.

WHAT THIS IS NOT
----------------
Not a ban. RESEARCH remains a legal verb and works exactly as before once a
request is open -- the difference is who starts it. And the refusal is
deliberately informative rather than a wall: READ / DOCS / GREP were always
legal and remain so, which is the difference between "you may not look things
up" and "look them up in the sources you already have".

One request grants a BOUNDED CHAIN of research actions (2026-08-10, the
rabbit hole): max_steps searches (default 3), each consumed AFTER its
search succeeds, each recorded as {query, summary, ts, tags}. The TTL
still bounds wall-clock, so an old request cannot quietly re-authorise
research days later. A spent chain keeps its steps and holds a visible
closing duty until a synthesis closes it -- chains close, they do not
peter out.
"""
from __future__ import annotations

import json
import os
import tempfile
import threading
import re
import time

from atomic_io import read_text_with_retry as _durable_read
from pathlib import Path
from typing import Any, Dict, Optional

_ROOT = Path(__file__).parent
STATE_PATH = _ROOT / "research_request.json"


def _cfg(section: str, key: str, default):
    try:
        from config import CONFIG  # noqa: PLC0415
        return getattr(getattr(CONFIG, section, None), key, default)
    except Exception as _e:  # noqa: BLE001
        print(f"[research_request] CONFIG unavailable for {section}.{key}: {_e}",
              flush=True)
        return default


def gated() -> bool:
    """True when research must be requested. CONFIG-driven so she can see it."""
    return bool(_cfg("project", "research_requires_request", True))


# A request left open forever is the same as no gate at all.
TTL_SEC = float(_cfg("project", "research_request_ttl_sec", 3600.0))


_IO_LOCK = threading.RLock()


def _replace_with_retry(tmp: str, path: Path) -> None:
    """os.replace is refused (WinError 5/32) while any other handle is open
    on the destination -- the dashboard polls these files on Flask threads.
    Same lock+retry interoception.py adopted 2026-08-06; live failure here
    2026-08-10 15:30:31 cost an answered question its persistence."""
    tries = int(_cfg("project", "body_write_retries", 6))
    backoff = float(_cfg("project", "body_write_backoff_s", 0.02))
    last = None
    for attempt in range(max(1, tries)):
        try:
            os.replace(tmp, path)
            return
        except PermissionError as _e:
            last = _e
            time.sleep(backoff * (attempt + 1))
    if last is not None:
        raise last


def _atomic_write(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2, ensure_ascii=False)
        with _IO_LOCK:
            _replace_with_retry(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def read() -> Dict[str, Any]:
    try:
        data = json.loads(_durable_read(STATE_PATH))
        return data if isinstance(data, dict) else {}
    except FileNotFoundError:
        return {}
    except (OSError, json.JSONDecodeError) as _e:
        print(f"[research_request] unreadable {STATE_PATH}: {_e}", flush=True)
        return {}


def _max_depth() -> int:
    return max(1, min(12, int(_cfg("project", "research_chain_max_depth", 3))))


def request(topic: str = "", by: str = "jasper",
            max_steps: Optional[int] = None) -> Dict[str, Any]:
    """Open a research request. This is what the button calls.

    max_steps: how many linked searches this click funds (the rabbit-hole
    budget). Defaults to CONFIG project.research_chain_max_depth."""
    try:
        depth = int(max_steps) if max_steps else _max_depth()
    except (TypeError, ValueError):
        depth = _max_depth()
    depth = max(1, min(12, depth))
    state = {
        "open": True,
        "topic": str(topic or "").strip(),
        "by": str(by or "jasper"),
        "at": round(time.time(), 3),
        "max_steps": depth,
        "remaining": depth,
        "chain": [],
    }
    try:
        _atomic_write(STATE_PATH, state)
    except OSError as _e:
        print(f"[research_request] could not write {STATE_PATH}: {_e}", flush=True)
    return state


def _remaining(state: Dict[str, Any]) -> int:
    """Steps left. Back-compat: a pre-chain state file is a 1-step chain."""
    try:
        return max(0, int(state.get("remaining", 1)))
    except (TypeError, ValueError):
        return 0


def is_open() -> bool:
    state = read()
    if not state.get("open"):
        return False
    if _remaining(state) <= 0:
        return False
    try:
        age = time.time() - float(state.get("at") or 0)
    except (TypeError, ValueError):
        return False
    return age <= TTL_SEC


def topic() -> str:
    return str(read().get("topic") or "") if is_open() else ""


# Words that overlap between any two English phrases and mean nothing about
# whether they share a subject.
_STOP = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "by", "can", "do", "does", "for",
    "from", "how", "i", "if", "in", "is", "it", "its", "me", "my", "of", "on",
    "or", "the", "to", "what", "when", "where", "which", "who", "why", "with",
    "you", "your", "about", "into", "that", "this", "was", "were", "will",
})


def _stem(w: str) -> str:
    """The light stem body_curiosity uses: unstemmed overlap is the exact
    hole the overnight rephrase treadmill slid through (touched/touch).

    The plural "s" is only stripped when it really is a plural. Stripping
    it blindly mangled every word that merely ENDS in s -- measured live
    2026-08-10: conscious->consciou, cross->cros, bypass->bypas, bias->bia
    -- so two questions using the same word stopped matching each other."""
    if w.endswith("ss") or w.endswith("us") or w.endswith("is"):
        return w                      # cross, conscious, bias: already root
    for suf in ("ing", "ed", "es", "s"):
        if w.endswith(suf) and len(w) - len(suf) >= 3:
            return w[: -len(suf)]
    return w


def subject_words(t: str) -> set:
    return {_stem(w) for w in re.findall(r"[a-z0-9]+", str(t or "").lower())
            if len(w) > 2 and w not in _STOP}


def same_subject(a: str, b: str) -> bool:
    """True when two phrasings are plausibly about the same thing.

    Used to decide whether her RESEARCH payload is her wording of the topic
    that was requested, or a different subject entirely. Deliberately crude --
    stemmed content-word overlap, no model call -- because the consequence of
    being wrong is a line of explanation in her result, not a wrong action.
    """
    wa, wb = subject_words(a), subject_words(b)
    if not wa or not wb:
        return False
    # Against the smaller set: "polyvagal theory" inside a longer question
    # about polyvagal theory should still count as the same subject.
    return len(wa & wb) / min(len(wa), len(wb)) >= _cfg(
        "project", "research_topic_overlap", 0.5)


def consume(query: str = "", summary: str = "", tags=None,
            force_close: bool = False) -> bool:
    """Spend ONE chain step, recording what it was spent on.

    Called AFTER the search succeeds -- the old flow consumed before the
    search ran, so a failed search burned Jasper's click and recorded
    nothing. Returns True if a step was open to spend."""
    if not is_open():
        return False
    state = read()
    step_cap = max(1, int(_cfg("project", "research_chain_step_cap", 12)))
    chain = list(state.get("chain") or [])[-(step_cap - 1):]
    chain.append({
        "query": str(query or "")[:200],
        "summary": str(summary or "")[:300],
        "ts": round(time.time(), 3),
        "tags": [str(t)[:40] for t in (tags or [])][:6],
    })
    state["chain"] = chain
    state["remaining"] = max(0, _remaining(state) - 1)
    if state["remaining"] <= 0 or force_close:
        state["open"] = False
        state["consumed_at"] = round(time.time(), 3)
    try:
        _atomic_write(STATE_PATH, state)
    except OSError as _e:
        print(f"[research_request] could not write {STATE_PATH}: {_e}", flush=True)
    return True


def chain() -> list:
    """Recorded steps of the current (open or spent) chain."""
    return list(read().get("chain") or [])


def step_is_rephrase(topic_text: str) -> bool:
    """A next query that is a rephrase of a prior step is the treadmill."""
    return any(same_subject(topic_text, str(st.get("query") or ""))
               for st in chain())


def needs_synthesize() -> bool:
    """A spent chain holds a closing duty until a synthesis closes it."""
    state = read()
    if state.get("open") and is_open():
        return False
    if state.get("synthesized"):
        return False
    return bool(state.get("chain"))


def close_chain(synthesis: str = "", by: str = "astra") -> bool:
    """Mark the chain closed by a synthesis. Returns True if one was waiting."""
    state = read()
    if not state.get("chain") or state.get("synthesized"):
        return False
    state["open"] = False
    state["synthesized"] = True
    state["synthesis"] = str(synthesis or "")[:400]
    state["synthesized_by"] = str(by or "astra")
    state["synthesized_at"] = round(time.time(), 3)
    try:
        _atomic_write(STATE_PATH, state)
    except OSError as _e:
        print(f"[research_request] could not write {STATE_PATH}: {_e}", flush=True)
    return True


def last_step_age() -> float:
    ch = chain()
    if not ch:
        return 0.0
    try:
        return max(0.0, time.time() - float(ch[-1].get("ts") or 0))
    except (TypeError, ValueError):
        return 0.0


def get_status_block() -> str:
    """Prompt-ready view of the chain, so an open request is a visible
    affordance instead of a silent tripwire (she used to discover Jasper's
    click only if she happened to try RESEARCH)."""
    state = read()
    ch = list(state.get("chain") or [])
    steps_lines = "\n".join(
        f"  {i + 1}. {str(st.get('query') or '')[:70]} -> "
        f"{str(st.get('summary') or '')[:90]}"
        for i, st in enumerate(ch[-3:]))
    if is_open():
        head = (f">>> ACTIVE INQUIRY CHAIN (Jasper's Research button)\n"
                f"Topic: {str(state.get('topic') or '')[:90]}\n"
                f"Steps remaining: {_remaining(state)}/"
                f"{int(state.get('max_steps') or 1)}\n")
        if steps_lines:
            head += f"Steps taken:\n{steps_lines}\n"
        head += ("Spend a step with RESEARCH: <question>. Follow what the "
                 "last step opened -- deepen, do not rephrase. When the "
                 "budget ends, you will close the chain with what you hold.\n")
        return head
    if needs_synthesize():
        return (f">>> CHAIN BUDGET SPENT - CLOSE IT\n"
                f"Topic: {str(state.get('topic') or '')[:90]}\n"
                f"Steps taken:\n{steps_lines}\n"
                "Do not open a new hole. Close this one:\n"
                "  RESEARCH: CLOSE | <your synthesis - what these steps "
                "add up to, and what it CONNECTS to>\n")
    return ""


def clear() -> None:
    try:
        if STATE_PATH.exists():
            STATE_PATH.unlink()
    except OSError as _e:
        print(f"[research_request] could not clear {STATE_PATH}: {_e}", flush=True)


def refusal(topic_asked: str = "") -> str:
    """What she is told instead. Informative, not a wall."""
    asked = f" on '{topic_asked[:60]}'" if topic_asked else ""
    return (
        f"RESEARCH{asked} was not requested, so it is not yours to start right "
        "now. This is not a ban and nothing is broken: READ, DOCS and GREP are "
        "always legal and reach everything you already hold. "
        "Your own attention belongs on what your body is doing and the "
        "questions it raises -- those can actually be answered and checked. "
        "Jasper opens research with the Research button when he wants it."
    )


__all__ = ["gated", "request", "is_open", "topic", "consume", "clear",
           "refusal", "read", "STATE_PATH", "TTL_SEC", "chain",
           "step_is_rephrase", "needs_synthesize", "close_chain",
           "get_status_block", "same_subject", "subject_words",
           "last_step_age"]
