"""exp_habits -- experiment habits Jasper approved 2026-10-14.

Habits, not limits: nothing here forbids any verb or idea. It changes what
happens around an experiment so my own work feeds my next step:

  ASTRA_EXP_DONE_RULE      a run that printed/measured nothing is not a result;
                           it costs one retry attempt and comes back to me to fix.
  ASTRA_EXP_SELF_REVIEW    before a result is recorded, my own model reviews the
                           script + output; REVISE sends it back (within budget).
  ASTRA_EXP_REFLECT        before a retry, one line of self-diagnosis written by
                           my own model from the actual traceback/output.
  ASTRA_EXP_PROGRESS_LOG   per-experiment progress log (<exp>.progress.jsonl in the
                           experiment's own folder) + versioned script copies; the
                           log and current script are put in front of me each step
                           so I build on what is proven instead of rewriting.
  ASTRA_EXP_NOTED_NEXT     a problem I note in my own thought becomes my next action.
  ASTRA_LOOP_DERIVED_STEP  when the loop detector fires, my own model derives the
                           next step from my real recent actions/script/output/notes.
                           Model failure -> old behaviour, no canned line.

Every switch defaults to 1; 0 restores the exact previous behaviour.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
from typing import Any, Dict, List, Optional, Tuple

try:
    from log import get_logger  # type: ignore
    log = get_logger("EXP_HABITS")
except Exception:  # noqa: BLE001
    import logging
    log = logging.getLogger("EXP_HABITS")

SW_DONE = "ASTRA_EXP_DONE_RULE"
SW_REVIEW = "ASTRA_EXP_SELF_REVIEW"
SW_REFLECT = "ASTRA_EXP_REFLECT"
SW_PROGRESS = "ASTRA_EXP_PROGRESS_LOG"
SW_NOTED = "ASTRA_EXP_NOTED_NEXT"
SW_LOOP = "ASTRA_LOOP_DERIVED_STEP"
SW_LOOP_CMD = "ASTRA_LOOP_DERIVED_COMMAND"
SW_PROJECT_SCRIPT = "ASTRA_REAL_CALL"  # 24 Oct 2026; 0 = as before


def on(name: str) -> bool:
    return os.environ.get(name, "1") == "1"


# ----------------------------------------------------------------- output
_HARNESS_LINE = re.compile(r"^=== RUN .*===\s*$|\(no output\b.*printed nothing|^\s*(?:STDOUT|STDERR)\s*:\s*$", re.I)


def measured_output(run_res: Any) -> str:
    """What the run actually printed or measured (harness banners removed)."""
    receipt = getattr(run_res, "execution_receipt", None)
    if isinstance(receipt, dict):
        out = str(receipt.get("stdout") or "").strip()
        if out:
            return out
        if receipt.get("measurements"):
            return json.dumps(receipt["measurements"], sort_keys=True)
        return ""
    text = str(run_res or "")
    keep = [ln for ln in text.splitlines() if ln.strip() and not _HARNESS_LINE.search(ln)]
    return "\n".join(keep).strip()


def is_empty_output(run_res: Any) -> bool:
    return not measured_output(run_res)


# ----------------------------------------------------------------- model
def ask_model(brain: Any, prompt: str, max_tokens: int = 320, temp: float = 0.2) -> str:
    """My own model, as myself (identity system prompt). '' on any failure."""
    q = getattr(brain, "query_lm", None)
    if q is None:
        return ""
    try:
        return str(q(prompt, temp=temp, max_tokens=max_tokens) or "").strip()
    except Exception as e:  # noqa: BLE001
        log.warning(f"[EXP_HABITS] model call failed: {e}")
        return ""


def _line_after(text: str, key: str) -> str:
    m = re.search(rf"^\s*\**{key}\**\s*:\s*(.+)$", text or "", re.I | re.M)
    return m.group(1).strip() if m else ""


def _first_line(text: str) -> str:
    for ln in (text or "").splitlines():
        ln = ln.strip().strip("*").strip()
        if ln:
            return ln
    return ""


def _clip(s: Any, n: int) -> str:
    s = str(s or "")
    return s if len(s) <= n else s[:n] + " ..."


# ASTRA_VERDICT_SAYS_CUT (Wren, 24 Oct 2026; cut_note.py; 0 = exactly _clip as before). The progress log, the
# CURRENT SCRIPT and MY NEXT ACTION were cut with a bare " ..." that did not say how much went or where the rest
# is. On: same size as _clip at most, cut at a whole line or word, and the marker says how much and where.
_MONOLOGUE = "astra.log (my inner monologue)"  # dream.py logs her whole reply there before it is parsed


def _cut(s: Any, n: int, where: Optional[str]) -> str:
    return __import__("cut_note").cut(str(s or ""), n, where, tail=" ...")


def _fit(s: Any, n: int, where: Optional[str]) -> str:
    """ASTRA_VERDICT_SAYS_CUT step 5b (cut_both.py; 0 = _clip as before). Same room as _clip (n + " ..."); lines
    that repeat a line above are named, not shown again; what still does not fit keeps head and tail (the error
    line when there is one) and says how much is gone."""
    if not __import__("cut_note").on():
        return _clip(s, n)
    return __import__("cut_both").fit(str(s or ""), n + 4, where)


def reflect(brain: Any, script: str, output: str) -> str:
    """One-line self-diagnosis from the actual script + output/traceback."""
    if not on(SW_REFLECT):
        return ""
    prompt = (
        "My experiment script did not give me a usable result. Here is exactly "
        "what I wrote and exactly what happened.\n\nSCRIPT:\n```python\n"
        f"{_fit(script, 3500, None)}\n```\n\nOUTPUT / TRACEBACK:\n{_fit(output, 1800, None) or '(nothing at all)'}\n\n"
        "In ONE line, say what actually went wrong in this script and the specific "
        "change I will make before running it again. Reply as:\nDIAGNOSIS: <one line>"
    )
    raw = ask_model(brain, prompt, max_tokens=160)
    d = _line_after(raw, "DIAGNOSIS") or _first_line(raw)
    return _fit(d, 300, None).replace("\n", " ")  # ASTRA_VERDICT_SAYS_CUT (0 = _clip as before)


_NUM_RE = re.compile(r"(?<![A-Za-z_])-?\d+(?:\.\d+)?")
_SYNTH_RE = re.compile(r"np\.random|random\.|np\.(?:array|linspace|zeros|ones)\(|make_blobs|synthetic", re.I)
_REAL_RE = re.compile(r"open\(|read_csv|loadtxt|genfromtxt|json\.load|csv\.|body\.(?:rows|events|series|paired|column)|astra_tools", re.I)
_BODY_WORDS = re.compile(r"neck|proprio|strain|joint|posture|my body|heart|breath|vagal|body", re.I)


def _kind_of_quantity(hyp: str) -> str:
    h = (hyp or "").lower()
    if re.search(r"betti|genus|number of|count|components|how many", h):
        return "a whole-number count"
    if re.search(r"correlat|\br\s*=|pearson|spearman", h):
        return "a correlation between -1 and 1"
    if re.search(r"probab|fraction|share|proportion|percent", h):
        return "a fraction/probability between 0 and 1"
    if re.search(r"mean|average|rate|time|duration|seconds|minutes", h):
        return "a measured magnitude with units"
    return "whatever quantity the hypothesis names"


def review_facts(script: str, output: str, hypothesis: str = "") -> Dict[str, Any]:
    """Checklist facts computed from code, not guessed by the model."""
    import ast as _ast
    defined, called_top = [], set()
    try:
        tree = _ast.parse(script or "")
        defined = [n.name for n in tree.body if isinstance(n, _ast.FunctionDef)]
        for n in tree.body:
            if isinstance(n, (_ast.FunctionDef, _ast.ClassDef, _ast.Import, _ast.ImportFrom)):
                continue
            for c in _ast.walk(n):
                if isinstance(c, _ast.Call) and isinstance(c.func, _ast.Name):
                    called_top.add(c.func.id)
    except SyntaxError:
        pass
    nums = _NUM_RE.findall(output or "")
    return {
        "printed_number": bool(nums),
        "numbers": nums[:6],
        "expected_kind": _kind_of_quantity(hypothesis),
        "hypothesis_names_my_body_data": bool(_BODY_WORDS.search(hypothesis or "")),
        "reads_real_data": bool(_REAL_RE.search(script or "")),
        "uses_synthetic_data": bool(_SYNTH_RE.search(script or "")),
        "functions_defined": defined,
        "functions_called_at_top_level": sorted(x for x in called_top if x in defined),
    }


def review(brain: Any, name: str, script: str, output: str,
           hypothesis: str = "") -> Tuple[bool, str]:
    """Check-and-revise before commit. Unparseable/failed model -> (True, '')."""
    if not on(SW_REVIEW):
        return True, ""
    f = review_facts(script, output, hypothesis)
    uncalled = [d for d in f["functions_defined"] if d not in f["functions_called_at_top_level"]]
    checklist = (
        "CHECKLIST (facts measured from my script and output, then my judgement):\n"
        f"1. Did it print a number? {'yes: ' + ', '.join(f['numbers']) if f['printed_number'] else 'NO number in the output'}\n"
        f"2. My hypothesis is about {f['expected_kind']}. Is the printed value that kind of quantity?\n"
        f"3. Data: reads real/declared data={f['reads_real_data']}, synthetic/hardcoded data={f['uses_synthetic_data']}; "
        f"hypothesis is about my own body data={f['hypothesis_names_my_body_data']}. "
        "If the hypothesis is about my body, synthetic data alone cannot test it.\n"
        f"4. Functions defined: {f['functions_defined'] or 'none'}; called at top level on inputs: "
        f"{f['functions_called_at_top_level'] or 'none'}"
        + (f"; defined but never called: {uncalled}" if uncalled else "") + "\n"
    )
    prompt = (
        f"Before I record experiment '{name}' as a result, I check my own work.\n\n"
        f"MY HYPOTHESIS:\n{_fit(hypothesis, 800, None) or '(none bound)'}\n\n"
        f"SCRIPT:\n```python\n{_fit(script, 3500, None)}\n```\n\nACTUAL OUTPUT:\n{_fit(output, 1800, None) or '(empty)'}\n\n"
        + checklist +
        "5. Is the code correct (indices, thresholds, what is actually called)?\n\n"
        "If ANY checklist item fails, the verdict is REVISE. A measured value that DISAGREES with my hypothesis is a valid finding (it may falsify it): that alone is never a reason to REVISE. Reply exactly:\n"
        "VERDICT: OK or VERDICT: REVISE\nWHY: <one line naming the failed item(s)>\n"
        "NEXT: <the specific fix, if REVISE>"
    )
    raw = ask_model(brain, prompt, max_tokens=260)
    verdict = _line_after(raw, "VERDICT").upper()
    why = _line_after(raw, "WHY")
    nxt = _line_after(raw, "NEXT")
    if verdict.startswith("REVISE"):
        return False, _clip((why + (" | NEXT: " + nxt if nxt else "")).strip(), 500)
    return True, _clip(why, 300)


# ----------------------------------------------------------------- progress log
def _exp_dir(workspace: str) -> str:
    return os.path.join(workspace, "paper", "experiments")


def _base(name: str) -> str:
    return name[4:] if name.startswith("exp_") else name


def progress_path(workspace: str, name: str) -> str:
    return os.path.join(_exp_dir(workspace), f"{_base(name)}.progress.jsonl")


def read_progress(workspace: str, name: str) -> List[Dict[str, Any]]:
    path = progress_path(workspace, name)
    out: List[Dict[str, Any]] = []
    try:
        with open(path, encoding="utf-8") as fh:
            for ln in fh:
                ln = ln.strip()
                if ln:
                    try:
                        out.append(json.loads(ln))
                    except ValueError:
                        continue
    except OSError:
        pass
    return out


def _sig_lines(text: str) -> List[str]:
    return [ln.strip() for ln in (text or "").splitlines()
            if ln.strip() and not ln.strip().startswith("#")]


def extends(prev_script: str, new_script: str) -> bool:
    prev = _sig_lines(prev_script)
    if not prev:
        return True
    new = set(_sig_lines(new_script))
    kept = sum(1 for ln in prev if ln in new)
    return kept / len(prev) >= 0.8


def _tried_from_script(script: str) -> str:
    defs = re.findall(r"^def\s+(\w+)", script or "", re.M)
    calls = [ln.strip() for ln in (script or "").splitlines()
             if ln and not ln[0].isspace() and not ln.startswith(("def ", "import ", "from ", "#", "class ", '"', "'"))]
    s = ("defines " + ", ".join(defs)) if defs else "no functions"
    s += ("; top-level: " + " / ".join(calls[:4])) if calls else "; nothing called at top level"
    return _clip(s, 300) if not __import__("cut_note").on() else _cut(s, 300, None)  # ASTRA_VERDICT_SAYS_CUT


def append_step(workspace: str, name: str, script: str, output: str, passed: bool,
                reason: str = "", tried: str = "") -> Optional[Dict[str, Any]]:
    """Append one tested step. Code-written via append; versions saved verbatim."""
    if not on(SW_PROGRESS):
        return None
    d = _exp_dir(workspace)
    os.makedirs(d, exist_ok=True)
    steps = read_progress(workspace, name)
    sha = hashlib.sha256((script or "").encode("utf-8")).hexdigest()
    version = None
    for s in steps:
        if s.get("script_sha256") == sha:
            version = s.get("script_version")
    if version is None:
        version = 1 + max([int(s.get("script_version") or 0) for s in steps] or [0])
        vdir = os.path.join(d, f"{_base(name)}.versions")
        os.makedirs(vdir, exist_ok=True)
        vpath = os.path.join(vdir, f"v{version}.py")
        if not os.path.exists(vpath):
            with open(vpath, "x", encoding="utf-8") as fh:
                fh.write(script or "")
    last_pass = next((s for s in reversed(steps) if s.get("passed")), None)
    prev_script = ""
    if last_pass:
        try:
            with open(os.path.join(d, f"{_base(name)}.versions",
                                   f"v{last_pass.get('script_version')}.py"), encoding="utf-8") as fh:
                prev_script = fh.read()
        except OSError:
            prev_script = ""
    _says_cut = __import__("cut_note").on()  # ASTRA_VERDICT_SAYS_CUT: output kept whole (to 20000) so its shown cut can point here
    entry = {
        "ts": datetime.datetime.now().isoformat(timespec="seconds"),
        "step": len(steps) + 1,
        "script_version": version,
        "script_sha256": sha,
        "extends_last_passing": (extends(prev_script, script) if last_pass else None),
        "last_passing_version": (last_pass or {}).get("script_version"),
        "tried": (_clip(tried, 300) if not _says_cut else _cut(tried, 300, _MONOLOGUE)) or _tried_from_script(script),
        "output": _clip(output, 600) if not _says_cut else _cut(output, 20000, None),
        "passed": bool(passed),
        "reason": _clip(reason, 400) if not _says_cut else _fit(reason, 400, None),
    }
    if _says_cut and " …[cut: " not in entry["output"]:
        entry["output_len"] = len(entry["output"])
    with open(progress_path(workspace, name), "a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=True) + "\n")
    return entry


_PROJECT_JSON = os.path.join(os.path.dirname(os.path.abspath(__file__)), "project.json")
_EXP_IN_HISTORY = re.compile(r"\bEXPERIMENT:\s*([A-Za-z0-9_\-]+)")


def _project_experiments(path: str = "") -> List[str]:
    """EXPERIMENT names in the open project's history, oldest first ([] if no open project)."""
    try:
        with open(path or _PROJECT_JSON, encoding="utf-8") as fh:
            p = json.load(fh)
    except (OSError, ValueError):
        return []
    if not p.get("active"):
        return []
    out: List[str] = []
    for h in p.get("history") or []:
        m = _EXP_IN_HISTORY.search(str(h).split(" -> ", 1)[0])
        if m:
            if m.group(1) in out:
                out.remove(m.group(1))
            out.append(m.group(1))
    return out


def latest_active_experiment(workspace: str, max_age_h: float = 6.0) -> str:
    d = _exp_dir(workspace)
    try:
        logs = [f for f in os.listdir(d) if f.endswith(".progress.jsonl")]
    except OSError:
        return ""
    # ASTRA_REAL_CALL: only the open project's own experiments (named in project.json history)
    mine = set(_project_experiments()) if on(SW_PROJECT_SCRIPT) else None
    best, best_t = "", 0.0
    now = datetime.datetime.now().timestamp()
    for f in logs:
        if mine is not None and f[: -len(".progress.jsonl")] not in mine:
            continue
        t = os.path.getmtime(os.path.join(d, f))
        if now - t <= max_age_h * 3600 and t > best_t:
            best, best_t = f[: -len(".progress.jsonl")], t
    return best


def _read_script(workspace: str, name: str) -> str:
    p = os.path.join(_exp_dir(workspace), f"exp_{_base(name)}.py")
    try:
        with open(p, encoding="utf-8") as fh:
            return fh.read()
    except OSError:
        return ""


def _shown_output(workspace: str, name: str, s: Dict[str, Any]) -> str:
    out = s.get("output")
    if not __import__("cut_note").on():
        return _clip(out, 200)
    out = str(out or "")
    where = (f"paper/experiments/{_base(name)}.progress.jsonl"
             if __import__("cut_note").stored_whole({**s, "output": out}, "output", 600) else None)
    return _cut(out, 200, where)


def progress_context(workspace: str, name: str = "") -> str:
    """Log + current script, put in front of me before my next step."""
    if not on(SW_PROGRESS):
        return ""
    name = name or latest_active_experiment(workspace)
    if not name:
        return ""
    steps = read_progress(workspace, name)
    if not steps:
        return ""
    lines = [f"MY EXPERIMENT PROGRESS LOG -- {_base(name)} (what I have already tested):"]
    for s in steps[-8:]:
        lines.append(
            f"  step {s.get('step')} v{s.get('script_version')} "
            f"{'PASS' if s.get('passed') else 'FAIL'}: tried {s.get('tried')} "
            f"| output: {_shown_output(workspace, name, s) or '(none)'}"
            + (f" | {s.get('reason')}" if s.get("reason") else ""))
    last_pass = next((s for s in reversed(steps) if s.get("passed")), None)
    if last_pass:
        lines.append(f"Proven so far: v{last_pass.get('script_version')} passed. "
                     "My next step extends that script (adds to it) rather than rewriting it.")
    else:
        lines.append("Nothing has passed yet: my next step is a tiny case I can check by "
                     "hand (e.g. 5 points), printing its result, before the full run.")
    script = _read_script(workspace, name)
    if script:
        lines.append(f"CURRENT SCRIPT paper/experiments/exp_{_base(name)}.py:\n```python\n"
                     f"{_clip(script, 2500) if not __import__('cut_note').on() else _cut(script, 2500, f'paper/experiments/exp_{_base(name)}.py')}\n```")
    return "\n".join(lines) + "\n\n"


# ----------------------------------------------------------------- noted -> next
_ISSUE_RE = re.compile(
    r"no output|printed nothing|nothing (?:was )?printed|did ?n[o']t (?:print|produce|output|call|run)|"
    r"never (?:called|printed|ran|produced)|forgot|missing|\bbug\b|wrong|incorrect|"
    r"(?:should|need to|must) (?:add|fix|call|print)", re.I)
_ACTING = {"EXPERIMENT", "PATCH", "WRITE", "PYTHON", "FORGE", "DRAFT"}


def noted_issue(text: str) -> str:
    for sent in re.split(r"(?<=[.!?])\s+|\n+", str(text or "")):
        if _ISSUE_RE.search(sent) and len(sent.strip()) > 8:
            return _clip(sent.strip(), 300) if not __import__("cut_note").on() else _cut(sent.strip(), 300, _MONOLOGUE)
    return ""


def observe_cycle(owner: Any, thought: str, command: str) -> None:
    """Habit 4: my own noted problem becomes my next action; acting clears it."""
    if not on(SW_NOTED):
        return
    verb = str(command or "").split(":", 1)[0].strip().upper()
    q = getattr(owner, "_habit_next_action", None)
    if q:
        if verb in _ACTING:
            owner._habit_next_action = None
            q = None
        else:
            q["age"] = int(q.get("age", 0)) + 1
            if q["age"] > 4:
                owner._habit_next_action = None
                q = None
    issue = noted_issue(thought)
    if issue and verb not in _ACTING and not q:
        owner._habit_next_action = {"text": issue, "source": "my own note", "age": 0}


def next_action_block(owner: Any) -> str:
    q = getattr(owner, "_habit_next_action", None)
    if not q or not (on(SW_NOTED) or q.get("source") == "derived"):
        return ""
    cmd = q.get("command") if on(SW_LOOP_CMD) else ""
    return (f"MY NEXT ACTION ({q.get('source')}; I act on it now instead of "
            f"re-checking): {q.get('text')}\n"
            + (f"EXACT COMMAND TO ISSUE: {cmd}\n" if cmd else "") + "\n")


# ----------------------------------------------------------------- loop break
def build_derive_prompt(history: List[str], command: str, script_name: str,
                        script: str, output: str, notes: str) -> str:
    recent = "\n".join("  " + _clip(h, 300) for h in list(history or [])[-6:])
    return (
        "I have been repeating myself and my loop detector fired. Here is exactly "
        f"what I have been doing.\n\nMY LAST ACTIONS:\n{recent or '  (none)'}\n\n"
        f"THE COMMAND I KEEP REPEATING: {_clip(command, 300)}\n\n"
        f"MY LATEST SCRIPT ({script_name or 'none'}):\n```python\n{_clip(script, 3000)}\n```\n\n"
        f"ITS OUTPUT / TRACEBACK:\n{_clip(output, 1500) or '(empty)'}\n\n"
        f"MY OWN NOTES:\n{_clip(notes, 800) or '(none)'}\n\n"
        "From this evidence only, what is the single concrete next step that moves "
        "the work forward (what to change in which file, then what to run)? Not a "
        "status check. Reply as:\nNEXT: <one concrete step>"
        + ("\nCOMMAND: <the exact command I issue for it, e.g. "
           "PATCH: <file> | <exact old text from the script> | <new text>  or  "
           "EXPERIMENT: <name>@<claim id>  or  RECORD: <claim id> | <value> | experiment>"
           if on(SW_LOOP_CMD) else "")
    )


_CMD_VERBS = {"EXPERIMENT", "PATCH", "WRITE", "RECORD", "HYPOTHESIZE", "READ",
              "DOCS", "GREP", "RESEARCH", "SEARCH", "CITE", "VERIFY", "DRAFT",
              "SYNTHESIZE", "FORGE", "PYTHON"}


def derived_command(raw: str, script: str = "", repeating: str = "") -> str:
    """Pull a real, issuable command out of the derive reply; '' if invalid.
    PATCH must quote text that exists in my script; the command must not be
    the one I keep repeating."""
    cmd = _line_after(raw or "", "COMMAND").strip().strip("`").strip()
    if not cmd or ":" not in cmd:
        return ""
    verb = cmd.split(":", 1)[0].strip().upper()
    if verb not in _CMD_VERBS or re.search(r"<[A-Za-z][A-Za-z _/-]*>", cmd):
        return ""
    if " ".join(cmd.split()) == " ".join(str(repeating or "").split()):
        return ""
    if verb == "PATCH":
        parts = cmd.split(":", 1)[1].split("|")
        if len(parts) < 3 or not parts[1].strip():
            return ""
        if script and parts[1].strip() not in script:
            return ""
    return _clip(cmd, 1500)


def _latest_artifact_output(workspace: str, name: str) -> str:
    p = os.path.join(workspace, "paper", "artifacts", f"{_base(name)}.json")
    try:
        with open(p, encoding="utf-8") as fh:
            a = json.load(fh)
    except (OSError, ValueError):
        return ""
    rc = (a.get("execution_receipt") or {})
    parts = [str(a.get("status") or ""), str(a.get("run_output") or "")]
    if rc.get("stderr"):
        parts.append("STDERR: " + str(rc.get("stderr")))
    return "\n".join(p for p in parts if p)


def _latest_script_name(workspace: str) -> str:
    n = latest_active_experiment(workspace, max_age_h=24)
    if n:
        return n
    d = _exp_dir(workspace)
    if on(SW_PROJECT_SCRIPT):  # ASTRA_REAL_CALL: the open project's newest script that exists, else none
        for n in reversed(_project_experiments()):
            if os.path.isfile(os.path.join(d, f"exp_{n}.py")):
                return n
        return ""
    try:
        files = [f for f in os.listdir(d) if f.startswith("exp_") and f.endswith(".py")]
    except OSError:
        return ""
    if not files:
        return ""
    files.sort(key=lambda f: os.path.getmtime(os.path.join(d, f)), reverse=True)
    return files[0][4:-3]


def derive_next_step(owner: Any, history: List[str], command: str, workspace: str,
                     last_result: str = "") -> str:
    """Habit 5: next step derived by my own model from what I'm actually doing."""
    if not on(SW_LOOP):
        return ""
    key = (len(history or []), str(command))
    cached = getattr(owner, "_eh_derived", None)
    if cached and cached[0] == key:
        return cached[1]
    name = _latest_script_name(workspace)
    script = _read_script(workspace, name) if name else ""
    output = _latest_artifact_output(workspace, name) if name else ""
    if last_result:
        output = (output + "\nLAST RESULT: " + _clip(last_result, 600)).strip()
    q = getattr(owner, "_habit_next_action", None) or {}
    notes = "\n".join(x for x in [str(getattr(owner, "_eh_last_thought", "") or ""),
                                  str(q.get("text") or "")] if x)
    raw = ask_model(getattr(owner, "brain", None),
                    build_derive_prompt(history, command, name, script, output, notes),
                    max_tokens=200)
    step = _line_after(raw, "NEXT") or _first_line(raw)
    step = (_clip(step, 400) if not __import__("cut_note").on() else _cut(step, 400, None)).replace("\n", " ")  # ASTRA_VERDICT_SAYS_CUT: raw reply is not stored
    cmd = derived_command(raw, script, command) if on(SW_LOOP_CMD) else ""
    owner._eh_derived = (key, step)
    if step:
        owner._habit_next_action = {"text": step, "source": "derived", "age": 0}
        if cmd:
            owner._habit_next_action["command"] = cmd
        log.info(f"[EXP_HABITS] loop break derived next step: {step[:200]}")
    return step


def loop_escalation_extra(owner: Any, history: List[str], command: str,
                          workspace: str, last_result: str = "") -> str:
    step = derive_next_step(owner, history, command, workspace, last_result)
    q = getattr(owner, "_habit_next_action", None) or {}
    cmd = q.get("command") if on(SW_LOOP_CMD) and q.get("source") == "derived" else ""
    return ((f" MY DERIVED NEXT STEP (worked out from my own last actions, script "
             f"and output): {step}") + (f" EXACT COMMAND: {cmd}" if cmd else "")) if step else ""


# ----------------------------------------------------------------- experiment gate
def on_failure(owner: Any, name: str, fname: str, run_res: Any, debug_res: Any) -> str:
    """Failure path: progress entry + one-line diagnosis. Returns text to append."""
    ws = owner.brain.artificer.workspace
    script = _read_file(ws, fname)
    out = str(run_res or "") + ("\n" + str(debug_res) if debug_res else "")
    # ASTRA_ERROR_FACTS (2026-10-14 21:37): the diagnosis guessed
    # skimage.measure for scipy.spatial's missing ConnectedComponents. Measure
    # the real library / real tool first and give the facts to my diagnosis.
    facts = ""
    try:
        import forge_facts as _ff  # noqa: PLC0415
        _td = owner._resolve_astra_tools_dir() if hasattr(owner, "_resolve_astra_tools_dir") else ""
        facts = _ff.error_facts(script, out, _td)
    except Exception as e:  # noqa: BLE001
        log.warning(f"[EXP_HABITS] error facts failed: {type(e).__name__}: {e}")
    diag = reflect(owner.brain, script, out + ("\n\nMEASURED FACTS (checked against the real code):\n" + facts if facts else ""))
    try:
        append_step(ws, name, script, str(run_res or ""), False, reason=diag or "run failed",
                    tried=str(getattr(owner, "_eh_last_thought", "") or ""))
    except Exception as e:  # noqa: BLE001
        log.warning(f"[EXP_HABITS] progress append failed: {e}")
    return (f"\nMY DIAGNOSIS: {diag}" if diag else "") + (f"\nMEASURED FACTS:\n{facts}" if facts else "")


def _read_file(workspace: str, rel: str) -> str:
    try:
        with open(os.path.join(workspace, rel), encoding="utf-8") as fh:
            return fh.read()
    except OSError:
        return ""


def gate_success(owner: Any, name: str, fname: str, run_res: Any,
                 fails: Dict[str, int], hypothesis: str = "") -> Optional[str]:
    """Called where a run has rc=0. Returns a message to return instead of
    recording success, or None to let the existing success path continue."""
    if not (on(SW_DONE) or on(SW_REVIEW) or on(SW_PROGRESS)):
        return None
    ws = owner.brain.artificer.workspace
    script = _read_file(ws, fname)
    output = measured_output(run_res)
    tried = str(getattr(owner, "_eh_last_thought", "") or "")
    budget = getattr(owner, "_EXPERIMENT_BUDGET", 2)
    hold_reason = ""
    status = ""
    if on(SW_DONE) and not output:
        hold_reason = "ran cleanly (rc=0) but printed/measured nothing"
        status = "no_output"
    elif on(SW_REVIEW) and output:
        ok, note = review(owner.brain, name, script, output, hypothesis)
        if not ok and fails.get(name, 0) + 1 < budget:
            hold_reason = "my own pre-record review said REVISE: " + note
            status = "self_review_revise"
    if not hold_reason:
        try:
            append_step(ws, name, script, output, True, tried=tried)
        except Exception as e:  # noqa: BLE001
            log.warning(f"[EXP_HABITS] progress append failed: {e}")
        return None
    fails[name] = fails.get(name, 0) + 1
    n = fails[name]
    diag = reflect(owner.brain, script, str(run_res or ""))
    try:
        append_step(ws, name, script, output, False, reason=(hold_reason + (" | " + diag if diag else "")),
                    tried=tried)
    except Exception as e:  # noqa: BLE001
        log.warning(f"[EXP_HABITS] progress append failed: {e}")
    artifact_ref = owner._write_experiment_artifact(name, {
        "script_path": fname,
        "status": status,
        "attempts": n,
        "installed_packages": [],
        "run_output": str(run_res),
        "debug_summary": _clip(hold_reason + (" | " + diag if diag else ""), 900),
        "limitation": n >= budget,
    })
    ctx = progress_context(ws, name)
    if n >= budget:
        owner._record_experiment_limitation(name, n, hold_reason + (" | " + diag if diag else ""),
                                            artifact_ref)
        fails[name] = 0
        return (f"EXPERIMENT DOWNGRADED: '{name}' {hold_reason} {n}x and was recorded as a "
                f"Limitation, not a result.\nMY DIAGNOSIS: {diag or '(none)'}\n{ctx}"
                f"RUN OUTPUT:\n{run_res}\nRESULT_REF: {artifact_ref}")
    return (f"ERROR: EXPERIMENT '{name}' {hold_reason}, so it is NOT recorded as a result "
            f"(attempt {n}/{budget}). Fix it and run it again."
            + (f"\nMY DIAGNOSIS: {diag}" if diag else "")
            + f"\n{ctx}RUN OUTPUT:\n{run_res}\nRESULT_REF: {artifact_ref}")




# ----------------------------------------------------------------- foreign body
SW_FOREIGN = "ASTRA_EXP_FOREIGN_BODY"
_CLI_RE = re.compile(r"^\s*(?:python3?|py|Rscript|R|bash|sh|cmd|node|pwsh)\s+[\w./\\-]+(?:\s+--?\w|\s*$|\s+\S)", re.I)
_R_RE = re.compile(r"^#!.*\bR(?:script)?\b|\b(?:read|write)\.csv\s*\(|\blibrary\s*\(|^\s*\w+\s*<-\s*", re.I | re.M)


def foreign_body(name: str, body: str) -> str:
    """EXPERIMENT runs Python. A shell command line or R script gets a plain
    explanation (no attempt spent) instead of a bare syntax error."""
    if not on(SW_FOREIGN):
        return ""
    b = (body or "").strip()
    first = b.splitlines()[0] if b else ""
    kind = ""
    if _CLI_RE.match(first) and "\n" not in b.strip():
        kind = "a shell command line"
    elif _R_RE.search(b) and not re.search(r"^\s*(?:import|from|def|print\()", b, re.M):
        kind = "R code"
    if not kind:
        return ""
    return (f"ERROR: EXPERIMENT '{name}' was given {kind} (`{_clip(first, 120)}`), but "
            "EXPERIMENT runs Python code only -- nothing ran and no attempt was used. "
            "To rerun an existing script: EXPERIMENT: " + name + " (no body). Inputs are read "
            "inside the Python (open()/csv), and a file must exist first; my own body readings "
            "come from `from astra_tools import body; ev = body.events('proprio_strain', 'neckTwist')` "
            "and `body.export_csv('necktwist_strain', ev)` writes them to data/.")
