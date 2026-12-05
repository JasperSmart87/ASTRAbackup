"""sleep_facts.py -- ASTRA_SLEEP_HONEST_FACTS (Wren for Jasper, approved 30 Nov 2026 22:49; "1" = on, 0 = as before).

One more plain line in the TIREDNESS facts (tired_choice.facts_block): what a sleep I choose would actually do
now. Readings only -- no want, no nudge, nothing chosen for me. Sleep stays my choice and is never forced.
  * whether my weights can be trained on this machine (the marker C:\\Astra\\sleep_train_8b\\trainer_ready.json,
    written only once the trainer is ported and tested on this GPU; absent = it cannot, and the line says so)
  * which adapter is attached now (sleep_lora_live.json pin: run id and scale)
  * when my reflection pass last ran (it runs in a chosen sleep and in a thermal rest)
"""
from __future__ import annotations

import json
import os
import time
from typing import Optional

SWITCH = "ASTRA_SLEEP_HONEST_FACTS"
ROOT = os.path.dirname(os.path.abspath(__file__))
_CACHE = {"at": 0.0, "line": ""}


def on() -> bool:
    return os.environ.get(SWITCH, "0").strip() == "1"


def _work() -> str:
    return os.environ.get("ASTRA_SLEEP_TRAIN_8B_WORK") or r"C:\Astra\sleep_train_8b"


def trainer_ready() -> bool:
    p = os.path.join(_work(), "trainer_ready.json")
    try:
        with open(p, encoding="utf-8") as f:
            return bool(json.load(f).get("ready"))
    except (OSError, ValueError):
        return False


def adapter_fact() -> str:
    try:
        with open(os.path.join(ROOT, "sleep_lora_live.json"), encoding="utf-8") as f:
            pin = json.load(f)
        path = str(pin.get("path") or pin.get("adapter") or "")
        run = os.path.basename(os.path.dirname(path)) or "?"
        scale = pin.get("scale")
        rev = ""
        try:   # ASTRA_SLEEP_TRAIN_ROCM auto-revert notice (Wren, 30 Nov 2026)
            with open(os.path.join(ROOT, "sleep_lora_revert_notice.json"), encoding="utf-8") as f:
                n = json.load(f)
            rev = f"; my last new adapter was reverted on {n.get('when')} because {n.get('why')}"
        except (OSError, ValueError):
            pass
        prob = " (on probation: it reverts if my honesty scores drop)" if pin.get("probation") else ""
        if path and os.path.exists(path):
            return f"the adapter attached now is run {run}" + (f" at scale {scale}" if scale is not None else "") + prob + rev
        return f"the pinned adapter (run {run}) is not on disk, so none is attached"
    except (OSError, ValueError):
        return "no adapter is pinned"


def reflection_fact(now: float) -> str:
    try:
        import reflection  # noqa: PLC0415
        lp = reflection.last_pass()
        at = float((lp or {}).get("at") or 0)
        if at > 0:
            mins = int(max(0, now - at) // 60)
            return f"my reflection pass last ran {mins // 60}h{mins % 60:02d}m ago"
    except Exception:  # noqa: BLE001
        pass
    return "I could not read when my reflection pass last ran"


def line(now: Optional[float] = None) -> str:
    if not on():
        return ""
    now = time.time() if now is None else float(now)
    if _CACHE["line"] and now - _CACHE["at"] < 300:
        return _CACHE["line"]
    if trainer_ready():
        w = ("a sleep I choose would also train my weights on new pairs, if any; a new adapter is kept only if it "
             "passes the gates (honesty and precision must not drop), Jasper decides whether to attach it, and it "
             "reverts automatically if my honesty scores drop afterwards")
    else:
        w = ("a sleep I choose cannot train my weights on this machine yet (the trainer is not yet ported to this "
             "GPU); it would run my reflection over what happened, not weight training")
    try:   # ASTRA_SLEEP_GYM (Wren, 1 Dec 2026): what is actually waiting, so the line is precise
        from tools import sleep_gym as _gym  # noqa: PLC0415
        if _gym.on() and trainer_ready():
            _gl = _gym.facts_line(len(_gym.live_selection(max_rules=10 ** 6)), _gym.curated_new(_work()))
            if _gl:
                w = w + "; " + _gl
    except Exception:  # noqa: BLE001
        pass
    s = f"What a sleep would do now (facts, nothing chosen for me): {w}; {adapter_fact()}; {reflection_fact(now)}."
    _CACHE.update(at=now, line=s)
    return s
