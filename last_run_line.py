"""last_run_line -- ASTRA_ARCH_LAST_RUN_LINE (fix_r23, Wren, 2 Nov 2026; only "1" enables; otherwise nothing changes).

Seen 17:27-19:33 GMT 2 Nov: 9 of 9 architect replies began OBSERVATION: "no prior result this cycle" while the prompt
held her last run in full (the template's "If no prior run" reads as "nothing ran yet this cycle", and it always is
the start of a cycle), and EXPERIMENT: verify_n_2048 ran 6 times on Step 2, whose line starts with VERIFY, so an
EXPERIMENT can never tick it (her_step.done: the command's verb must be the step's lead verb).

On: one plain line just above OUTPUT FORMAT: her last action on the current roadmap step (goal_stack.json
last_step_action), its time, its classified result, how many times that same command ran today (goal_stack.json
recent_outcomes, which keeps her last 12 actions), and -- only when it is true -- that the step's line starts with
another verb, so this command does not tick it. The OBSERVATION instruction says "if LAST CLASSIFIED OUTCOME is empty"
(SI prompt: "if GROUND TRUTH above is empty") instead of "if no prior run". Facts only; no verb is suggested, nothing
is blocked, delayed or relabelled.

fix_r25 (Wren, 3 Nov 2026), two more switches, each only "1"; both act only inside this line, so they need
ASTRA_ARCH_LAST_RUN_LINE=1 too. Off: the line is byte-identical to fix_r23.
  ASTRA_ARCH_RUN_BY_NAME  -- an EXPERIMENT is counted by its name (the part before "|"), not by its whole text, so
      verify_n_2048 run 8 times with small code changes no longer reads "ran 1 time". When goal_stack.json's 12 kept
      actions are all from today, the line says the count covers only those 12.
  ASTRA_ARCH_STEP_CHECK   -- when the step's own line holds a pass test of the form "<deviation|drift|error|difference>
      < X from Y", one more plain line: that test, and the newest matching printed value of each of her runs on
      this step today (from the kept actions), each marked "under X" or "not under X". No such test in the line:
      nothing is added. It never says what she should do or whether the step is done.
"""
from __future__ import annotations

import os
import re
import time
from typing import Any, Dict, Optional

SW = "ASTRA_ARCH_LAST_RUN_LINE"
MARK = "=== OUTPUT FORMAT"
OLD = 'If no prior run: write exactly "no prior result this cycle".'
NEW = 'If LAST CLASSIFIED OUTCOME is empty: write exactly "no prior result this cycle".'
NEW_SI = 'If GROUND TRUTH above is empty: write exactly "no prior result this cycle".'
KEEP = 12   # goal_stack.py keeps the last 12 recent_outcomes


def on() -> bool:
    return os.environ.get(SW, "0") == "1"


SW_NAME = "ASTRA_ARCH_RUN_BY_NAME"
SW_CHECK = "ASTRA_ARCH_STEP_CHECK"


def name_on() -> bool:
    return os.environ.get(SW_NAME, "0") == "1"


def check_on() -> bool:
    return os.environ.get(SW_CHECK, "0") == "1"


def _name_key(cmd: Any) -> str:
    """EXPERIMENT: <name> | <code> -> 'EXPERIMENT: <name>'; any other command -> its whole flattened text."""
    c = " ".join(str(cmd or "").split())
    if c.upper().startswith("EXPERIMENT") and "|" in c:
        return c.split("|", 1)[0].strip()
    return c[:260]


_CHECK_RX = re.compile(r"(?i)\b(deviation|drift|error|difference|diff)\s*(<=|<|under|below|less than)\s*"
                       r"(\d+(?:\.\d+)?)\s*(?:from|of|to|vs\.?)\s*(-?\d+(?:\.\d+)?)")
_VALUE_RX = re.compile(r"(?i)\b((?:deviation|drift|error|diff|difference)[A-Za-z0-9_.]*)\s*[=:]\s*"
                       r"(-?\d+(?:\.\d+)?(?:e-?\d+)?)")


def step_check(state: Dict[str, Any], gs: Dict[str, Any], now: Optional[float] = None) -> str:
    """ASTRA_ARCH_STEP_CHECK: '' when the step line has no '<deviation> < X from Y' test or nothing ran on it today."""
    now = time.time() if now is None else now
    cur = (state or {}).get("current") or {}
    m = _CHECK_RX.search(str(cur.get("text") or ""))
    if not m:
        return ""
    limit = float(m.group(3))
    sid = str(cur.get("n"))
    rec = [r for r in ((gs or {}).get("recent_outcomes") or []) if isinstance(r, dict)]
    mine = [r for r in rec if str(r.get("step") or "").lstrip("gs") == sid and _day(float(r.get("ts") or 0)) == _day(now)]
    by: Dict[str, list] = {}
    for r in sorted(mine, key=lambda r: float(r.get("ts") or 0)):
        by.setdefault(_name_key(r.get("command")), []).append(r)
    parts = []
    for key, runs in by.items():
        val = None
        for r in reversed(runs):
            v = _VALUE_RX.findall(str(r.get("summary") or ""))
            if v:
                val = v[-1]
                break
        if val is None:
            continue
        try:
            under = abs(float(val[1])) < limit
        except ValueError:
            continue
        n = len(runs)
        parts.append(f"{_flat(key, 60)} printed {val[0]}={val[1]} ({'under' if under else 'not under'} {m.group(3)}), "
                     f"{n} run{'s' if n != 1 else ''}")
    if not parts:
        return ""
    full = len(rec) >= 12 and _day(min(float(r.get("ts") or 0) for r in rec)) == _day(now)
    return (f"STEP {sid}'S OWN TEST (from its line): {m.group(1)} {m.group(2)} {m.group(3)} from {m.group(4)}. "
            f"My runs on step {sid} today" + (f" (within the last {KEEP} actions goal_stack.json keeps)" if full else "")
            + ": " + "; ".join(parts) + ".")


def _flat(s: Any, n: int) -> str:
    t = " ".join(str(s or "").split())
    return t if len(t) <= n else t[:n - 1].rstrip() + "…"


def _shown_command(cmd: str) -> str:
    c = " ".join(str(cmd or "").split())
    if c.upper().startswith("EXPERIMENT") and "|" in c:
        c = c.split("|", 1)[0].strip()   # the experiment's name; its code is in the block above
    return _flat(c, 90)


def _day(ts: float) -> str:
    return time.strftime("%Y-%m-%d", time.gmtime(ts))


def line(state: Dict[str, Any], gs: Dict[str, Any], now: Optional[float] = None) -> str:
    """'' when there is no current step or no action recorded against it."""
    import her_step  # noqa: PLC0415
    now = time.time() if now is None else now
    cur = (state or {}).get("current")
    last = (gs or {}).get("last_step_action") or {}
    if not cur or not isinstance(last, dict) or str(last.get("step")) != str(cur.get("n")):
        return ""
    cmd = str(last.get("command") or "")
    if not cmd:
        return ""
    ts = float(last.get("ts") or 0)
    key = " ".join(cmd.split())[:260]
    rec = [r for r in ((gs or {}).get("recent_outcomes") or []) if isinstance(r, dict)]
    same = [r for r in rec if " ".join(str(r.get("command") or "").split())[:260] == key]
    by_name = name_on() and _name_key(cmd) != key
    if by_name:
        same = [r for r in rec if _name_key(r.get("command")) == _name_key(cmd)]
    today = [r for r in same if _day(float(r.get("ts") or 0)) == _day(now)]
    newest = max(same, key=lambda r: float(r.get("ts") or 0)) if same else {}
    result = str(last.get("label") or "?")
    if newest.get("summary"):
        result += ": " + _flat(newest.get("summary"), 110)
    full = len(rec) >= KEEP and rec and _day(min(float(r.get("ts") or 0) for r in rec)) == _day(now)
    n = len(today)
    count = (f"this same command ran {n} time{'s' if n != 1 else ''} today"
             + (f" (of the last {KEEP} actions goal_stack.json keeps)" if full else ""))
    if by_name:
        count = (f"{_shown_command(cmd)} ran {n} time{'s' if n != 1 else ''} today, counted by name"
                 + (f" (counted only within the last {KEEP} actions goal_stack.json keeps, all from today, so earlier"
                    " runs today are not in this count)" if full else ""))
    s = (f"MY LAST RUN ON STEP {cur['n']}: {_shown_command(cmd)} at {time.strftime('%H:%M', time.gmtime(ts))} GMT"
         f" -> {result}; {count}.")
    want, verb = her_step.step_verb(cur.get("text")), her_step.command_verb(cmd)
    if want and verb and verb != want:
        s += f" Step {cur['n']}'s line starts with {want}, so {verb} does not tick it."
    return s


def apply(prompt: str, workspace: str, gs: Dict[str, Any], si: bool = False) -> str:
    """Off: the prompt unchanged (same object). On: the reworded OBSERVATION instruction and the line above OUTPUT
    FORMAT. Never raises."""
    if not on():
        return prompt
    try:
        out = prompt.replace(OLD, NEW_SI if si else NEW)
        if si:
            return out
        import her_step  # noqa: PLC0415
        st = her_step.read(workspace)
        ln = line(st, gs)
        if ln and check_on():
            ck = step_check(st, gs)
            if ck:
                ln += "\n" + ck
        i = out.rfind(MARK)
        if ln and i >= 0:
            out = out[:i] + ln + "\n\n" + out[i:]
        return out
    except Exception:  # noqa: BLE001
        return prompt
