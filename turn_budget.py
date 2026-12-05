"""turn_budget.py -- build 76 (Wren for Jasper, 28 Nov 2026; staged, not applied).

ASTRA_LIVE_TURN_BUDGET_MS (unset, empty, 0 or not a whole number = off; off = every helper here runs the
wrapped work exactly as before and writes nothing). On: a live conversation turn gets that many ms of wall
time inside memory_agent.run, and three parts of it get bounded shares of it:

    timeline   my timeline recall for the reply (timeline.chat_block)
    regen      the one anti-repeat regenerate (ASTRA_VOICE_NO_REPEAT)
    prompt     the optional parts of building the turn's context (people folder/digest, artworks,
               situation, lately record, said-first)

ASTRA_LIVE_TURN_BUDGET_SHARES (default "timeline=0.25,regen=0.25,prompt=0.30"): each stage's share of the
total, as fractions. When a stage is over its share I use what I already have: the recall gathered so far
(or none), the first reply instead of a second one, the context without the optional part. Nothing is
invented and no text is written for me; a part is only left out.

Every overrun is a learning signal: one row in turn_budget.jsonl (stage, item, outcome, share/used/over ms;
never any prompt or reply text), and each part's real cost -- including a recall that finished after I had
moved on -- updates a running estimate in turn_budget_costs.json, so a later turn does not start a part it
cannot finish in what is left (a regenerate is never started and then abandoned: llama-server serves one
generation at a time).

Which turns: a turn with a person (not my own solo/autonomous turns). An agent turn (speaker kind "agent",
e.g. Wren's tests) is NOT budgeted unless the request marks it: POST /chat with "live_budget": true.
"""
from __future__ import annotations

import contextvars
import json
import os
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Dict, Optional

SW = "ASTRA_LIVE_TURN_BUDGET_MS"
SW_SHARES = "ASTRA_LIVE_TURN_BUDGET_SHARES"
DEFAULT_SHARES = {"timeline": 0.25, "regen": 0.25, "prompt": 0.30}
MIN_MS, MAX_MS = 1000, 600000
EWMA_ALPHA = 0.3
SIGNALS_PATH = Path(os.environ.get("ASTRA_TURN_BUDGET_PATH", Path(__file__).with_name("turn_budget.jsonl")))
COSTS_PATH = Path(os.environ.get("ASTRA_TURN_BUDGET_COSTS", Path(__file__).with_name("turn_budget_costs.json")))

_CUR: contextvars.ContextVar = contextvars.ContextVar("astra_turn_budget", default=None)
_MARK: contextvars.ContextVar = contextvars.ContextVar("astra_turn_budget_mark", default=False)
_IO_LOCK = threading.Lock()


def total_ms() -> int:
    raw = os.environ.get(SW, "").strip()
    try:
        v = int(raw)
    except ValueError:
        return 0
    if v <= 0:
        return 0
    return max(MIN_MS, min(MAX_MS, v))


def on() -> bool:
    return total_ms() > 0


def shares() -> Dict[str, float]:
    out = dict(DEFAULT_SHARES)
    for part in os.environ.get(SW_SHARES, "").split(","):
        if "=" not in part:
            continue
        k, v = (s.strip() for s in part.split("=", 1))
        try:
            f = float(v)
        except ValueError:
            continue
        if k in out and 0.0 < f <= 1.0:
            out[k] = f
    return out


# ------------------------------------------------------------------ learning signal (numbers only)

def _signal(row: Dict[str, Any]) -> None:
    row = dict(at=round(time.time(), 3), **row)
    try:
        with _IO_LOCK:
            SIGNALS_PATH.parent.mkdir(parents=True, exist_ok=True)
            with SIGNALS_PATH.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(row) + "\n")
    except OSError:
        pass   # measuring must never break a turn


def _load_costs() -> Dict[str, Any]:
    try:
        return json.loads(COSTS_PATH.read_text(encoding="utf-8")) or {}
    except (OSError, ValueError):
        return {}


def estimate_ms(item: str) -> Optional[float]:
    """What this part has really cost lately (running average), or None before it has been seen."""
    e = _load_costs().get(item)
    try:
        return float(e["ewma_ms"]) if e and int(e.get("n", 0)) > 0 else None
    except (TypeError, ValueError, KeyError):
        return None


def observe_cost(item: str, ms: float) -> None:
    try:
        with _IO_LOCK:
            costs = _load_costs()
            e = costs.get(item) or {}
            n = int(e.get("n", 0))
            old = float(e.get("ewma_ms", ms))
            costs[item] = {"ewma_ms": round(ms if n == 0 else (1 - EWMA_ALPHA) * old + EWMA_ALPHA * ms, 1),
                           "n": n + 1, "last_ms": round(ms, 1), "at": round(time.time(), 3)}
            COSTS_PATH.parent.mkdir(parents=True, exist_ok=True)
            tmp = COSTS_PATH.with_name(COSTS_PATH.name + ".tmp")
            tmp.write_text(json.dumps(costs, indent=1, sort_keys=True), encoding="utf-8")
            os.replace(tmp, COSTS_PATH)
    except (OSError, ValueError, TypeError):
        pass


# ------------------------------------------------------------------ the budget

class _Partial:
    """What a bounded part has gathered so far; the part calls it with each better value."""
    def __init__(self):
        self.value = None
        self.has = False
        self._lock = threading.Lock()

    def __call__(self, value):
        with self._lock:
            self.value, self.has = value, True


def _no_partial(_value):
    return None


class Null:
    """Off, or a turn that is not budgeted: everything runs exactly as before."""
    active = False

    def run(self, stage, item, fn, default=None):
        return fn(None)

    def optional(self, stage, item, fn, default=None):
        return fn()

    def can_start(self, stage, item, est_ms=None):
        return True

    def note(self, stage, item, ms):
        return None

    def left_ms(self, stage):
        return float("inf")


NULL = Null()


class Budget:
    active = True

    def __init__(self, total: int, share: Dict[str, float], *, kind: str = "person", clock=time.perf_counter):
        self.total = float(total)
        self.share = dict(share)
        self.kind = kind
        self.clock = clock
        self.t0 = clock()
        self.used: Dict[str, float] = {k: 0.0 for k in share}
        self.over: Dict[str, int] = {k: 0 for k in share}

    def share_ms(self, stage: str) -> float:
        return self.total * float(self.share.get(stage, 0.0))

    def left_ms(self, stage: str) -> float:
        stage_left = self.share_ms(stage) - self.used.get(stage, 0.0)
        turn_left = self.total - (self.clock() - self.t0) * 1000.0
        return max(0.0, min(stage_left, turn_left))

    def _charge(self, stage, ms):
        self.used[stage] = self.used.get(stage, 0.0) + max(0.0, ms)

    def _over(self, stage, item, outcome, used_ms, **extra):
        self.over[stage] = self.over.get(stage, 0) + 1
        _signal(dict(kind="overrun", stage=stage, item=item, outcome=outcome, turn_kind=self.kind,
                     share_ms=round(self.share_ms(stage), 1), used_ms=round(used_ms, 1),
                     stage_used_ms=round(self.used.get(stage, 0.0), 1),
                     over_ms=round(max(0.0, self.used.get(stage, 0.0) - self.share_ms(stage)), 1), **extra))

    def note(self, stage, item, ms):
        """A part that ran outside run/optional (its time still counts against the stage)."""
        self._charge(stage, ms)
        observe_cost(item, ms)
        if self.used.get(stage, 0.0) > self.share_ms(stage):
            self._over(stage, item, "finished_over_share", ms)

    def run(self, stage: str, item: str, fn: Callable[[Callable[[Any], None]], Any], default=None):
        """Run fn(partial) for at most what is left of this stage. Over: what fn has handed to
        partial() so far (else `default`); fn keeps running in the background, and its real cost
        is learned when it ends. An exception inside fn is raised here, as before."""
        left = self.left_ms(stage)
        if left <= 0:
            self._over(stage, item, "not_started_share_spent", 0.0)
            return default
        holder = _Partial()
        box: Dict[str, Any] = {}
        done = threading.Event()
        started = self.clock()
        budget = self

        def work():
            try:
                box["value"] = fn(holder)
            except BaseException as exc:  # noqa: BLE001
                box["error"] = exc
            finally:
                ms = (budget.clock() - started) * 1000.0
                box["ms"] = ms
                done.set()
                if box.get("late"):
                    observe_cost(item, ms)
                    _signal(dict(kind="late_finish", stage=stage, item=item, turn_kind=budget.kind,
                                 real_ms=round(ms, 1), waited_ms=round(box["waited"], 1)))

        ctx = contextvars.copy_context()
        threading.Thread(target=ctx.run, args=(work,), daemon=True, name="astra-budget-" + item).start()
        finished = done.wait(timeout=left / 1000.0)
        if finished:
            ms = box.get("ms", (self.clock() - started) * 1000.0)
            self._charge(stage, ms)
            observe_cost(item, ms)
            if "error" in box:
                raise box["error"]
            return box.get("value")
        waited = (self.clock() - started) * 1000.0
        box["waited"] = waited
        box["late"] = True
        if done.is_set():          # finished in the instant between the wait and here
            box["late"] = False
            self._charge(stage, box.get("ms", waited))
            if "error" in box:
                raise box["error"]
            return box.get("value")
        self._charge(stage, waited)
        self._over(stage, item, "used_partial" if holder.has else "used_nothing", waited)
        return holder.value if holder.has else default

    def optional(self, stage: str, item: str, fn: Callable[[], Any], default=None):
        """An optional context part: run it only when it fits in what is left of the stage."""
        left = self.left_ms(stage)
        est = estimate_ms(item)
        if left <= 0 or (est is not None and est > left):
            self._over(stage, item, "skipped", 0.0, est_ms=None if est is None else round(est, 1),
                       left_ms=round(left, 1))
            return default
        started = self.clock()
        try:
            return fn()
        finally:
            self.note(stage, item, (self.clock() - started) * 1000.0)

    def can_start(self, stage: str, item: str, est_ms: Optional[float] = None) -> bool:
        """Start a part that cannot be abandoned midway only if its expected cost fits."""
        left = self.left_ms(stage)
        learned = estimate_ms(item)
        est = max(v for v in (est_ms, learned, 0.0) if v is not None)
        if left <= 0 or est > left:
            self._over(stage, item, "not_started", 0.0, est_ms=round(est, 1), left_ms=round(left, 1))
            return False
        return True

    def summary(self) -> Dict[str, Any]:
        return dict(kind="turn", turn_kind=self.kind, total_ms=self.total,
                    elapsed_ms=round((self.clock() - self.t0) * 1000.0, 1),
                    used_ms={k: round(v, 1) for k, v in self.used.items()},
                    overruns={k: v for k, v in self.over.items() if v})


def current():
    b = _CUR.get()
    return b if b is not None else NULL


def applies(*, speaker_kind: str = "person", autonomous: bool = False, conversation: bool = True) -> bool:
    if not on() or autonomous or not conversation:
        return False
    if str(speaker_kind or "person").lower() == "agent" and not _MARK.get():
        return False
    return True


@contextmanager
def marked(flag: bool):
    """The chat route: this agent/test request asked to be budgeted like a live turn."""
    tok = _MARK.set(bool(flag))
    try:
        yield
    finally:
        _MARK.reset(tok)


@contextmanager
def turn(*, speaker_kind: str = "person", autonomous: bool = False, conversation: bool = True):
    """One memory_agent turn. Off or not a live turn: NULL (nothing changes, nothing written)."""
    if not applies(speaker_kind=speaker_kind, autonomous=autonomous, conversation=conversation):
        yield NULL
        return
    b = Budget(total_ms(), shares(), kind=("agent_marked" if str(speaker_kind).lower() == "agent" else "person"))
    tok = _CUR.set(b)
    try:
        yield b
    finally:
        _CUR.reset(tok)
        if any(b.over.values()):
            _signal(b.summary())
