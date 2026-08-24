"""Token account. Working context is 2048 (prompt + answer).

Cause: callers asked for 8560 output, 8192 architect, 4096 input.
The box can actually hold ~2048. Over-ask truncates or 400s.

Law: one budget. Prompt + max_tokens <= WORKING. Every call is logged.
"""
from __future__ import annotations

import json
import os
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

WORKING = int(os.environ.get("ASTRA_WORKING_CONTEXT", "2048"))
RESERVE_MIN = 192
LEDGER = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                      "token_ledger.jsonl")
NOTICE = (
    "Working context is 2048 tokens (prompt + answer). "
    "Stay inside it. Short answers."
)


def chars_of(tokens: int) -> int:
    return max(24, int(tokens) * 4)


def call_notice(out_tokens: int, working: int = WORKING) -> str:
    """Exact ceiling for THIS call. Put in the system text."""
    tok = max(16, int(out_tokens or 0))
    chars = chars_of(tok)
    return (
        f"This call: at most {chars} characters (~{tok} tokens). "
        f"Working context is {int(working)} tokens (prompt + answer). "
        "Finish every sentence you start. "
        "If you have more, stop at a sentence; a breath will be offered. "
        "Do not mention this budget out loud."
    )

_lock = threading.Lock()
_session = {
    "calls": 0,
    "prompt": 0,
    "completion": 0,
    "by_kind": {},
}


def estimate(text: str) -> int:
    """~4 characters per English token. Exact tokenizer is not required."""
    s = str(text or "")
    if not s:
        return 0
    return max(1, (len(s) + 2) // 3)


def breakdown(parts: Optional[Dict[str, str]]) -> Dict[str, int]:
    out: Dict[str, int] = {}
    for k, v in (parts or {}).items():
        n = estimate(str(v or ""))
        if n:
            out[str(k)] = n
    return out


def format_breakdown(parts: Optional[Dict[str, str]]) -> str:
    b = breakdown(parts)
    bits = ["{0}={1}".format(k, n) for k, n in b.items()]
    s = sum(b.values())
    return " ".join(bits) + (" sum={0}".format(s) if bits else "sum=0")


def estimate_messages(messages: Optional[List[Dict[str, Any]]]) -> int:
    n = 0
    for m in messages or []:
        n += estimate(str(m.get("content") or ""))
        n += 4
    return n


def cap_output(prompt_tok: int, requested: int, working: int = WORKING) -> int:
    room = int(working) - int(prompt_tok) - 16
    if room < RESERVE_MIN:
        room = RESERVE_MIN
    want = int(requested or 0) or RESERVE_MIN
    if want < 1:
        want = RESERVE_MIN
    return max(16, min(want, room, int(working)))


KEEP_TURNS = 4  # last 2 user+assistant pairs. Memory of the talk.


def _trim_system(msgs: List[Dict[str, Any]], budget: int) -> List[Dict[str, Any]]:
    if not msgs:
        return msgs
    sys = dict(msgs[0])
    body = str(sys.get("content") or "")
    other = estimate_messages(msgs[1:])
    keep = max(400, (budget - other - 8) * 3)
    if len(body) <= keep:
        return msgs
    head = (keep * 2) // 3
    tail = keep - head
    sys["content"] = (
        body[:head]
        + "\n[middle trimmed to 2048-token working context]\n"
        + body[-tail:]
    )
    out = list(msgs)
    out[0] = sys
    return out


def fit_messages(
    messages: List[Dict[str, Any]],
    reserve: int,
    working: int = WORKING,
) -> Tuple[List[Dict[str, Any]], int]:
    """Fit into working context. Cut the system dump first. Keep recent talk."""
    budget = max(RESERVE_MIN, int(working) - max(RESERVE_MIN, int(reserve)))
    msgs = list(messages or [])
    est = estimate_messages(msgs)
    if est <= budget:
        return msgs, est
    msgs = _trim_system(msgs, budget)
    est = estimate_messages(msgs)
    keep_n = 1 + KEEP_TURNS
    while est > budget and len(msgs) > keep_n:
        del msgs[1]
        est = estimate_messages(msgs)
    if est > budget:
        msgs = _trim_system(msgs, budget)
        est = estimate_messages(msgs)
    if est > budget and msgs:
        last = dict(msgs[-1])
        body = str(last.get("content") or "")
        keep = max(80, (budget - estimate_messages(msgs[:-1]) - 8) * 3)
        if len(body) > keep:
            last["content"] = body[:keep] + "\n[trimmed to 2048-token working context]"
            msgs[-1] = last
            est = estimate_messages(msgs)
    return msgs, est


def record(
    kind: str,
    *,
    prompt: int,
    completion: int,
    max_out: int = 0,
    source: str = "",
) -> Dict[str, Any]:
    kind = str(kind or "unknown")[:48]
    prompt = int(prompt or 0)
    completion = int(completion or 0)
    total = prompt + completion
    row = {
        "ts": round(time.time(), 3),
        "kind": kind,
        "source": str(source or "")[:32],
        "prompt": prompt,
        "completion": completion,
        "total": total,
        "max_out": int(max_out or 0),
        "working": WORKING,
        "remain": max(0, WORKING - total),
    }
    with _lock:
        _session["calls"] += 1
        _session["prompt"] += prompt
        _session["completion"] += completion
        by = _session["by_kind"]
        slot = by.setdefault(kind, {"calls": 0, "prompt": 0, "completion": 0})
        slot["calls"] += 1
        slot["prompt"] += prompt
        slot["completion"] += completion
        row["session_total"] = _session["prompt"] + _session["completion"]
        row["session_calls"] = _session["calls"]
    try:
        with open(LEDGER, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    except Exception:
        pass
    return row


def session() -> Dict[str, Any]:
    with _lock:
        tot = _session["prompt"] + _session["completion"]
        return {
            "working": WORKING,
            "calls": _session["calls"],
            "prompt": _session["prompt"],
            "completion": _session["completion"],
            "total": tot,
            "by_kind": dict(_session["by_kind"]),
            "ledger": LEDGER,
        }


def snapshot_text() -> str:
    s = session()
    lines = [
        "TOKEN ACCOUNT  working={0}".format(s["working"]),
        "session calls={0}  prompt={1}  out={2}  total={3}".format(
            s["calls"], s["prompt"], s["completion"], s["total"]),
    ]
    for k, v in sorted((s.get("by_kind") or {}).items()):
        lines.append(
            "  {0}: calls={1} prompt={2} out={3}".format(
                k, v.get("calls"), v.get("prompt"), v.get("completion")))
    return "\n".join(lines)


def _lm_studio_context() -> Tuple[int, int]:
    try:
        from config import CONFIG  # noqa: PLC0415
        from llm import _loaded_context  # noqa: PLC0415
        return _loaded_context(CONFIG.llm.base_url)
    except Exception:
        return (0, 0)


if __name__ == "__main__":
    print(snapshot_text())
    ld, mx = _lm_studio_context()
    print("LM Studio loaded={0}  model_max={1}  (VRAM window, not request size)"
          .format(ld or "?", mx or "?"))
    try:
        from config import CONFIG  # noqa: PLC0415
        from charter import identity_prompt  # noqa: PLC0415
        ident = identity_prompt(CONFIG)
        print("identity_prompt tok~", estimate(ident), "chars", len(ident))
    except Exception as e:
        print("identity skip:", e)
    print("WORKING", WORKING)
    print("Law: dump nothing extra. Search with look_up. Summary only.")


# ---- the turn clock (P0): four numbers, not a feeling -----------------------
_TURN_T = {"t0": 0.0, "marks": {}}


def turn_start() -> None:
    """Wall-clock zero for this turn's stage marks."""
    _TURN_T["t0"] = time.monotonic()
    _TURN_T["marks"] = {}


def mark(stage: str) -> None:
    """First occurrence per turn wins; repeats are the same organ again."""
    if not _TURN_T["t0"]:
        return
    _TURN_T["marks"].setdefault(str(stage), time.monotonic() - _TURN_T["t0"])


def turn_report() -> str:
    m = _TURN_T["marks"]
    if not m:
        return ""
    return " ".join(
        k + "=" + str(int(v * 1000)) + "ms"
        for k, v in sorted(m.items(), key=lambda kv: kv[1]))
