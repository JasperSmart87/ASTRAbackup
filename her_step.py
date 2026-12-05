"""her_step -- ASTRA_STEP_FROM_ROADMAP (Jasper, 24 Oct 2026 08:12 BST; 0 = as before).

Her roadmap (paper/roadmap.txt, her own planner's lines) is the one source of
truth for "current step": the first step line still `[ ]`.
  - project.step is that step's number (dream.py section 8);
  - the goal stack's steps take their status from the tick boxes (goal_stack.py);
  - her action is recorded against the step that was current when she acted;
  - the current step is ticked `[x]` when her action on it is done, and the
    next open line becomes current.
Done: her command's verb is the verb her step line starts with (no verb at the
start of the line: any verb) and the action produced a real result by
research_loop.real_result; for a verb with no real-result definition (DRAFT,
HYPOTHESIZE, SYNTHESIZE, ...) the command succeeded by the outcome classifier.
"""
from __future__ import annotations

import os
import re
from typing import Any, Dict, List, Optional

SW = "ASTRA_STEP_FROM_ROADMAP"
_LINE = re.compile(r"^(\s*)\[([ xX])\]\s*Step\s+(\d+)\s*:\s*(.+)$")  # the step line goal_stack._subgoals_from_roadmap reads
_LEAD = re.compile(r"^[\s*`_~]*([A-Z][A-Z_]{3,})\b")
REAL_VERBS = ("EXPERIMENT", "RECORD", "VERIFY", "CITE", "FORGE", "SEARCH")


def on() -> bool:
    return __import__("her_way").on(SW)


def path(workspace: str) -> str:
    for p in (os.path.join(workspace, "paper", "roadmap.txt"), os.path.join(workspace, "roadmap.txt")):
        if os.path.isfile(p):
            return p
    return ""


def parse(text: str) -> List[Dict[str, Any]]:
    out = []
    for i, line in enumerate(str(text or "").splitlines()):
        m = _LINE.match(line)
        if m:
            out.append({"idx": i, "n": int(m.group(3)), "done": m.group(2) != " ",
                        "text": m.group(4).strip(), "id": "g" + m.group(3)})
    return out


def read(workspace: str) -> Dict[str, Any]:
    p = path(workspace)
    text = ""
    if p:
        with open(p, "r", encoding="utf-8", errors="replace") as fh:
            text = fh.read()
    steps = parse(text)
    cur = next((s for s in steps if not s["done"]), None)
    return {"path": p, "text": text, "steps": steps, "current": cur}


def number(state: Dict[str, Any]) -> Optional[int]:
    """project.step: the current step's number; all ticked = last number + 1; no step lines = None."""
    steps = state.get("steps") or []
    if not steps:
        return None
    cur = state.get("current")
    return cur["n"] if cur else steps[-1]["n"] + 1


def step_verb(step_text: str) -> str:
    m = _LEAD.match(str(step_text or ""))
    return m.group(1).upper() if m else ""


def command_verb(command: str) -> str:
    return str(command or "").split(":", 1)[0].strip().strip("*`").strip().upper()


def done(step: Optional[Dict[str, Any]], command: str, action_log: str, outcome: Any,
         action_failed: bool, outcome_line: str = "") -> bool:
    if not step or action_failed:
        return False
    want, verb = step_verb(step["text"]), command_verb(command)
    if want and verb != want:
        return False
    import research_loop as _rl
    if _rl.real_result(command, action_log, outcome_line):
        return True
    return verb not in REAL_VERBS and bool(getattr(outcome, "success", False))


# ASTRA_SHE_TICKS_STEP (her-choice-runs item 9; 0 = as before): she can close her own step. She writes [x] in the
# roadmap herself (the file is the source of truth, so that already carries), OR she states the step done in her
# output. An explicit self-declaration counts, in addition to the matching-real-result tick in done().
_SAYS_DONE = re.compile(
    r"^\s*(?:TICK|STEP[_ ]?DONE)\s*:\s*(?:step\s*)?(\d+)?\b"              # TICK: / STEP_DONE: command
    r"|\bstep\s*(\d+)?\s*(?:is\s+)?(?:now\s+)?(?:done|complete|finished)\b"  # "step 3 is done"
    r"|\b(?:mark|tick|close)\s+(?:this\s+)?step\s*(\d+)?\s*(?:as\s+)?(?:done|complete|\[x\])?",
    re.IGNORECASE | re.MULTILINE)


def she_ticks(step: Optional[Dict[str, Any]], command: str, action_log: str) -> bool:
    """True when she declares the current step done in her own command/output (item 9)."""
    if not step or not __import__("choice_runs").on("ASTRA_SHE_TICKS_STEP"):
        return False
    for blob in (command, action_log):
        for m in _SAYS_DONE.finditer(str(blob or "")):
            n = next((g for g in m.groups() if g), None)
            if n is None or int(n) == step["n"]:   # no number named = the current step; a number must match it
                return True
    return False


def tick(state: Dict[str, Any], step: Dict[str, Any]) -> Dict[str, Any]:
    lines = state["text"].splitlines()
    lines[step["idx"]] = re.sub(r"^(\s*)\[\s\]", r"\1[x]", lines[step["idx"]], count=1)
    text = "\n".join(lines) + "\n"
    tmp = state["path"] + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(tmp, state["path"])
    steps = parse(text)
    return {"path": state["path"], "text": text, "steps": steps,
            "current": next((s for s in steps if not s["done"]), None)}


def prompt_block(state: Dict[str, Any], last: Optional[Dict[str, Any]] = None) -> str:
    """Her current step, verbatim and labelled as hers, and the plain facts about it."""
    steps = state.get("steps") or []
    if not steps:
        return ""
    hw = __import__("her_way")
    cur = state.get("current")
    ticked = [s for s in steps if s["done"]]
    lines = []
    if cur:
        lines.append("CURRENT ROADMAP STEP: Step %d of %d (paper/roadmap.txt), %s"
                     % (cur["n"], len(steps), hw.hers("roadmap", None, cur["text"])))
    else:
        lines.append("ROADMAP: all %d steps ticked [x] (paper/roadmap.txt)." % len(steps))
    lines.append("Ticked [x]: " + (", ".join("Step %d" % s["n"] for s in ticked) if ticked else "none"))
    if last and last.get("step") is not None:
        # ASTRA_VERDICT_SAYS_CUT (Wren, 24 Oct 2026; cut_note.py; 0 = [:160] as before): a cut says so, how much,
        # and where the whole command is (goal_stack.json last_step_action, kept whole when the switch is on).
        _cmd = str(last.get("command") or "")
        _where = "goal_stack.json" if __import__("cut_note").stored_whole(last, "command", 260) else None
        lines.append("Last action recorded against Step %s: %s -> %s%s"
                     % (last["step"], __import__("cut_note").cut(" ".join(_cmd.split()), 160, _where),
                        last.get("label") or "?", " (Step %s ticked [x])" % last["step"] if last.get("ticked") else ""))
    if cur and hw.closes_on():   # ASTRA_SAY_HOW_IT_CLOSES: how this step closes, as plain facts
        lines.extend(how_it_closes(state, cur))
    return "\n".join(lines) + "\n\n"


# ASTRA_SAY_HOW_IT_CLOSES (Wren, staged 29 Oct 2026; only "1" enables; otherwise prompt_block is byte-identical).
# Facts taken from the code that closes a step: done() above (the command's verb is the step's lead verb and
# research_loop.real_event reads a VERIFY reply starting "SUCCESS: verified"; dream_exec's VERIFY replies that only
# for a claim with evidence, else "NOTE: ... has no evidence yet"), she_ticks() (TICK: <n>, when
# ASTRA_SHE_TICKS_STEP is not 0) and read() (the roadmap file is read fresh, so an [x] written there closes the
# step). Live values: the claim ids the step names, else her project's claim_id (project.json), and that claim's
# evidence count (paper/claims.json). Read-only; nothing here blocks, delays or changes any command.
PROJECT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "project.json")
_CLAIM_ID = re.compile(r"\bC(\d+)\b")


def _read_json(p: str) -> Any:
    try:
        import json
        with open(p, "r", encoding="utf-8", errors="replace") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def _claims_by_id(roadmap_path: str) -> Dict[str, Dict[str, Any]]:
    d = os.path.dirname(roadmap_path)
    paper = d if os.path.basename(d).lower() == "paper" else os.path.join(d, "paper")
    data = _read_json(os.path.join(paper, "claims.json"))
    rows = data.get("claims") if isinstance(data, dict) else data
    return {str(c.get("id") or "").upper(): c for c in (rows or []) if isinstance(c, dict) and c.get("id")}


def how_it_closes(state: Dict[str, Any], cur: Dict[str, Any]) -> List[str]:
    n = cur["n"]
    where = "paper/roadmap.txt" if os.path.basename(os.path.dirname(state.get("path") or "")).lower() == "paper" \
        else "roadmap.txt"
    out = []
    if step_verb(cur["text"]) == "VERIFY":
        out.append('How Step %d closes: its line starts with VERIFY, so a VERIFY command whose reply starts '
                   '"SUCCESS: verified" ticks it [x]. VERIFY: <claim id> replies "SUCCESS: verified" for a claim '
                   'that has evidence entries and "NOTE: ... has no evidence yet" for a claim with none.' % n)
        claims = _claims_by_id(state.get("path") or "")
        named = []
        for m in _CLAIM_ID.finditer(cur["text"]):
            if "C" + m.group(1) not in named:
                named.append("C" + m.group(1))
        tag = " (named in Step %d)" % n
        if not named:
            proj = _read_json(PROJECT)
            pc = str(proj.get("claim_id") or "").strip().upper() if isinstance(proj, dict) else ""
            if pc:
                named, tag = [pc], " (the claim of her active project)"
        for cid in named:
            c = claims.get(cid)
            if c is None:
                out.append("Claim %s%s is not in paper/claims.json." % (cid, tag))
                continue
            k = len(c.get("evidence") or [])
            out.append("Claim %s%s has %s in paper/claims.json, so VERIFY: %s replies %s."
                       % (cid, tag, ("%d evidence entr%s" % (k, "y" if k == 1 else "ies")) if k else "no evidence entries",
                          cid, '"SUCCESS: verified"' if k else '"NOTE: ... has no evidence yet"'))
    ticks = __import__("choice_runs").on("ASTRA_SHE_TICKS_STEP")
    out.append("Step %d also closes when [x] is written on its line in %s%s."
               % (n, where, (", or with the command TICK: %d" % n) if ticks else ""))
    return out
