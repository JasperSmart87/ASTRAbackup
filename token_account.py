"""Token account. One budget for prompt + answer, set by WORKING.

Cause: callers asked for 8560 output, 8192 architect, 4096 input, against
a budget far smaller than any of them. Over-ask truncates or 400s.

The size is per-model and env-driven (ASTRA_WORKING_CONTEXT), retuned
alongside config.py:114 -- the two read the same variable and must agree.
The old "~2048" here was measured against the previous architect and
outlived it.

Law: one budget. Prompt + max_tokens <= WORKING. Every call is logged.
"""
from __future__ import annotations

import json
import math
import os
import threading
import time
from copy import deepcopy
from typing import Any, Dict, List, Optional, Tuple

# Matches config.py:114. These two read the SAME env var and disagreed on
# the fallback (8192 there, 2048 here), so with nothing set the trimmer ran
# at a quarter of the configured context and cut history that did not need
# cutting. Per-model by design -- retune both together, never one alone.
class TokenBudgetError(ValueError):
    """The complete current request cannot fit the declared context."""


def _count(value: Any, name: str, *, minimum: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise TokenBudgetError(f'{name} must be a finite integer >= {minimum}')
    try:
        number = float(value)
        if not math.isfinite(number) or not number.is_integer() or number < minimum:
            raise ValueError()
        return int(number)
    except (ValueError, TypeError, OverflowError):
        raise TokenBudgetError(f'{name} must be a finite integer >= {minimum}') from None


WORKING = _count(os.environ.get("ASTRA_WORKING_CONTEXT", "8192"), 'working context', minimum=1)

# ASTRA_FIT_MEASURED (fit_shed.py, Wren 2026-12-01): odysseus_evidence.query_tools sets this, for one model call
# only, after her own tokenizer measured that the whole input fits the real context. It is a window in this
# module's estimate units, so fit_messages/cap_output do not cut what was measured to fit. 0 (default) = unchanged.
import contextlib as _contextlib
import contextvars as _contextvars
_MEASURED_WORKING = _contextvars.ContextVar('astra_measured_working', default=0)


@_contextlib.contextmanager
def measured_working(window):
    token = _MEASURED_WORKING.set(int(window or 0))
    try:
        yield
    finally:
        _MEASURED_WORKING.reset(token)


def _widen(working):
    extra = _MEASURED_WORKING.get()
    return max(working, extra) if extra else working
RESERVE_MIN = 192
LEDGER = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                      "token_ledger.jsonl")
# Derived, never written out. This is what SHE is told her limit is; a
# hardcoded number here becomes a false statement about her own context
# the moment the budget is retuned.
NOTICE = (
    "Working context is {} tokens (prompt + answer). "
    "Stay inside it. Short answers.".format(WORKING)
)


def chars_of(tokens: int) -> int:
    return max(24, int(tokens) * 4)


def call_notice(out_tokens: int, working: int = WORKING) -> str:
    """Exact ceiling for THIS call. Put in the system text."""
    tok = _count(out_tokens, 'output ceiling', minimum=1)
    working = _count(working, 'working context', minimum=1)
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
        if m.get('tool_calls'):
            n += estimate(json.dumps(m['tool_calls'], ensure_ascii=False, allow_nan=False))
    return n


def cap_output(prompt_tok: int, requested: int, working: int = WORKING) -> int:
    working = _widen(_count(working, 'working context', minimum=1))   # ASTRA_FIT_MEASURED
    prompt_tok = _count(prompt_tok, 'prompt estimate')
    want = _count(requested, 'requested output', minimum=1)
    room = working - prompt_tok - 16
    if room < 1:
        raise TokenBudgetError('No answer room remains in the working context')
    return min(want, room)


def fit_messages(
    messages: List[Dict[str, Any]],
    reserve: int,
    working: int = WORKING,
    *, current_request: Optional[str] = None,
) -> Tuple[List[Dict[str, Any]], int]:
    """Drop old complete turns; preserve instructions, request and newest tool group.

    Counts are conservative estimates. Exact tokenizer enforcement still belongs
    to the generation backend. Oversize immutable input never reaches generation.
    """
    from odysseus_evidence import _groups, ContextBudgetError
    working = _widen(_count(working, 'working context', minimum=1))   # ASTRA_FIT_MEASURED
    reserve = _count(reserve, 'answer/schema reserve', minimum=1)
    budget = working - reserve - 16
    if budget < 1:
        raise TokenBudgetError('Answer/schema reserve exceeds the working context')
    if not isinstance(messages, (list, tuple)) or any(not isinstance(m, dict) for m in messages):
        raise TokenBudgetError('Model input must contain message objects')
    msgs = deepcopy(messages)
    prefix = []
    while msgs and msgs[0].get('role') == 'system':
        prefix.append(msgs.pop(0))
    if any(m.get('role') == 'system' for m in msgs):
        raise TokenBudgetError('System instructions must precede conversation history')
    current = next((m for m in reversed(msgs) if m.get('role') == 'user'), None)
    if current_request is None and (current is None or not isinstance(current.get('content'), str)):
        raise TokenBudgetError('A complete text user request is required')
    request = current['content'] if current_request is None else current_request
    if not isinstance(request, str):
        raise TokenBudgetError('A complete text user request is required')
    try:
        groups, protected = _groups(msgs, request)
    except ContextBudgetError as error:
        raise TokenBudgetError(str(error)) from error
    kept = list(range(len(groups)))
    latest_tool = next((i for i in reversed(kept) if groups[i][0].get('tool_calls')), None)
    def build():
        return prefix + [m for i in kept for m in groups[i]]
    fitted = build()
    while estimate_messages(fitted) > budget:
        candidate = next((i for i in kept if i != protected and i != latest_tool
                          and (i < protected or groups[i][0].get('tool_calls'))), None)
        if candidate is None:
            raise TokenBudgetError('Complete instructions and current turn exceed the working context')
        kept.remove(candidate)
        fitted = build()
    return fitted, estimate_messages(fitted)


def record(
    kind: str,
    *,
    prompt: int,
    completion: int,
    max_out: int = 0,
    source: str = "",
) -> Dict[str, Any]:
    kind = str(kind or "unknown")[:48]
    prompt = _count(prompt, 'prompt count')
    completion = _count(completion, 'completion count')
    max_out = _count(max_out, 'output ceiling')
    total = prompt + completion
    row = {
        "ts": round(time.time(), 3),
        "kind": kind,
        "source": str(source or "")[:32],
        "prompt": prompt,
        "completion": completion,
        "total": total,
        "max_out": max_out,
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
                fh.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")
                fh.flush()
                os.fsync(fh.fileno())
            row['ledger_saved'] = True
        except Exception:
            row['ledger_saved'] = False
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
            "by_kind": deepcopy(_session["by_kind"]),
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
