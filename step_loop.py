"""step_loop -- ASTRA_STEP_LOOP (Wren for Jasper, 1 Dec 2026; "0" = as before).

Jasper: "write a step, take a step, write the next step, follow next step, think what's needed next,
write the step, repeat."  One real step at a time, for research and for computation alike:

  she writes ONE step  ->  only that step runs  ->  she sees exactly what came back  ->  she writes the
  next step from that result  ->  ... until she can ANSWER from a result she saw (or the step budget ends).

Steps are SEARCH: <words> | READ: <url or workspace file> | COMPUTE: <python> | ANSWER: <answer>.
  - A plan written as one line ("SETUP: ... | RUN: ... | RECORD: ...") is never run as code: its first
    actionable line is taken as the step and the rest stays visible as her plan, walked one line per step.
  - A repeated step is not run again; its earlier result is shown.
  - A search result that contains none of her search words is marked off-topic (it still shows).
  - An ANSWER counts only when it quotes a number or a phrase (12+ chars) from a result she saw; otherwise
    she is told so and writes another step.
  - REVIEW (before a quoted answer counts) treats two failures differently (Jasper, 1 Dec): UNSUPPORTED
    means the answer does not count and the next step must dig for more evidence, not another guess;
    UNFALSIFIABLE is an honest stop (the data cannot settle it), not another guess.
ASTRA_STEP_LOOP_STRICT (Jasper, 1 Dec 2026 20:26; default on, "0" = as before):
  - a COMPUTE whose output holds a traceback, an error line or a nonzero exit is FAILED, never ok;
  - words she writes before or after her code are separated from it (her code itself is not rewritten), and the
    failure or the separation is fed back so her next step can correct it;
  - every figure in an ANSWER must trace to the output of a step that succeeded (or her original experiment's
    real output); an answer with any untraced figure is UNSUPPORTED (dig further), never KEEP.
Every chain is appended to step_chains.jsonl; chain_rows() turns her own grounded chains into training rows
whose prompt is built by the SAME function the live loop uses (train = live).
"""
from __future__ import annotations

import json
import os
import re
import time
import hashlib
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

SW = "ASTRA_STEP_LOOP"
MAX_STEPS = 5
RESULT_CHARS = 1400
VERBS = ("SEARCH", "READ", "COMPUTE", "ANSWER")
_PLAN_VERB = re.compile(r"^\s*([A-Z][A-Z_]{2,})\s*:\s*")
_STOP = set("that this with from what when where which have been were your about into than then they them their "
            "does over more most only also just like much many some such very each other being there here".split())

SYSTEM = "I work out my own question one real step at a time: I write one step, it runs, I read what came back."


def on() -> bool:
    return os.environ.get(SW, "1") != "0"


def strict() -> bool:
    return os.environ.get("ASTRA_STEP_LOOP_STRICT", "1") != "0"


def max_steps() -> int:
    try:
        return max(2, min(8, int(os.environ.get("ASTRA_STEP_LOOP_MAX", MAX_STEPS))))
    except ValueError:
        return MAX_STEPS


def chains_path() -> Path:
    p = os.environ.get("ASTRA_STEP_CHAINS")
    if p:
        return Path(p)
    if os.environ.get("PYTEST_CURRENT_TEST"):        # a test never writes or reads her real chains
        import tempfile  # noqa: PLC0415
        return Path(tempfile.gettempdir()) / "astra_test_logs" / f"step_chains_{os.getpid()}.jsonl"
    return Path(__file__).resolve().parent.parent / "growth_suite" / "step_chains.jsonl"   # beside her gym ledger


# ------------------------------------------------------------------ parsing her step

def _unfence(text: str) -> str:
    blocks = re.findall(r"```(?:[a-zA-Z0-9_+-]*)\n(.*?)```", text, re.S)
    if blocks:
        return max(blocks, key=len).strip()
    return "\n".join(ln for ln in text.splitlines() if not ln.strip().startswith("```")).strip()


def split_plan(arg: str) -> List[str]:
    """'SETUP: n=500 | RUN: f() | RECORD: r' -> ['SETUP: n=500', 'RUN: f()', 'RECORD: r'] (else [])."""
    parts = [p.strip() for p in re.split(r"\s\|\s", arg) if p.strip()]
    if len(parts) >= 2 and sum(1 for p in parts if _PLAN_VERB.match(p)) >= 2:
        return parts
    return []


def parse_step(reply: str) -> Dict[str, str]:
    """Her reply -> {'why','verb','arg'}; verb '' when no step could be read."""
    text = str(reply or "").replace("\r", "")
    why = ""
    m = re.search(r"(?im)^\s*\**WHY\**\s*:\s*(.+)$", text)
    if m:
        why = m.group(1).strip()
    m = re.search(r"(?ims)^\s*\**DO\**\s*:\s*(.+)$", text)
    body = m.group(1) if m else text
    m2 = re.search(r"(?ims)^\W*(SEARCH|READ|COMPUTE|ANSWER)\s*:\s*(.*)$", body)
    if not m2:
        m2 = re.search(r"(?is)\b(SEARCH|READ|COMPUTE|ANSWER)\s*:\s*(.*)$", body)
    if not m2:
        return {"why": why, "verb": "", "arg": ""}
    verb, arg = m2.group(1).upper(), m2.group(2).strip()
    if verb == "COMPUTE":
        arg = _unfence(arg)
    elif verb == "ANSWER" and strict():
        # Her whole answer, not only its first line (dry run 1 Dec 20:3x: "...varies across seeds as follows:" was
        # kept and checked while the figures on the lines under it were dropped unchecked).
        keep = []
        for ln in arg.splitlines():
            if keep and re.match(r"(?i)^\W*(WHY|DO|REVIEW|KEEP|UNSUPPORTED|UNFALSIFIABLE|SEARCH|READ|COMPUTE|ANSWER)\W*:", ln):
                break
            if ln.strip() or keep:
                keep.append(ln.rstrip())
        arg = "\n".join(keep).strip().strip("`*\"' ")[:1500]
    else:
        arg = arg.splitlines()[0].strip() if arg else ""
        arg = arg.strip("`*\"' ")
    return {"why": why, "verb": verb, "arg": arg}


def _parses(code: str) -> bool:
    import ast  # noqa: PLC0415
    try:
        return bool(ast.parse(code).body)
    except (SyntaxError, ValueError):
        return False


def code_from(arg: str) -> Tuple[str, str]:
    """(python, words she put before or after it). Dry run 1 Dec: 'DO: COMPUTE: Compare total minutes ...' with the
    code on the following lines; the sentence reached the runner as line 1 and every step died on a SyntaxError.
    Strict (dry run 1 Dec 20:25): '(my project experiment edge_n2048, run with n_points=512)' then her code indented
    by three spaces -- no cut parsed because the indent was left in, so the sentence ran every time. Now the fewest
    leading/trailing non-code lines are cut and the remaining block is dedented; her code lines are not changed."""
    if strict():
        import textwrap  # noqa: PLC0415
        lines = str(arg or "").replace("\r", "").strip("\n").splitlines()
        n = len(lines)
        for total in range(0, min(max(n - 1, 0), 10) + 1):
            for i in range(0, total + 1):
                j = n - (total - i)
                if j <= i:
                    continue
                block = lines[i:j]
                cands = [textwrap.dedent("\n".join(block)).strip("\n")]
                if len(block) > 1:    # code begun on the COMPUTE: line, the rest indented under it
                    cands.append(block[0].strip() + "\n" + textwrap.dedent("\n".join(block[1:])).strip("\n"))
                for body in cands:
                    if body.strip() and _parses(body):
                        said = [ln.strip() for ln in lines[:i] + lines[j:] if ln.strip()]
                        return body.rstrip(), " ".join(" ".join(said).split())
        return textwrap.dedent("\n".join(lines)).strip(), ""
    import ast  # noqa: PLC0415
    lines = str(arg or "").strip().splitlines()
    for cut in range(0, min(4, len(lines))):
        body = "\n".join(lines[cut:]).strip()
        if not body:
            break
        try:
            ast.parse(body)
            return body, " ".join(" ".join(lines[:cut]).split())
        except SyntaxError:
            continue
    return str(arg or "").strip(), ""


def no_python(code: str) -> bool:
    """Not one line of python (dry run 1 Dec 20:25: 'DO: COMPUTE: (my project experiment edge_n2048, run with
    n_points=512)' and nothing else -- she wrote the label of a step, not code)."""
    c = str(code or "").strip()
    if not c or _parses(c):
        return False
    return not any(_parses(ln.strip()) for ln in c.splitlines() if ln.strip())


def looks_like_prose(code: str) -> bool:
    """Code that does not parse and opens like a sentence ('Compare total minutes of ...')."""
    import ast  # noqa: PLC0415
    try:
        ast.parse(str(code or ""))
        return False
    except SyntaxError:
        pass
    first = (str(code or "").strip().splitlines() or [""])[0].strip()
    if re.match(r"^(import|from|print|for|if|def|while|with|try|class|return)\b", first):
        return False
    return bool(re.match(r"^[A-Z][a-z]+(?: [a-z][a-z'-]*){2,}", first))


# ------------------------------------------------------------------ grounding

_NUM = re.compile(r"(?<![\w.])-?\d+(?:\.\d+)?%?")


def _nums(text: str) -> set:
    out = set()
    for n in _NUM.findall(str(text or "")):
        core = n.rstrip("%")
        if len(core.replace("-", "").replace(".", "")) >= 2 or "." in core:   # single digits ground nothing
            out.add(core.lstrip("0") or "0")
    return out


def grounded_in(answer: str, results: List[str]) -> Tuple[bool, str]:
    """Does the answer quote a number (2+ digits or a decimal) or a 12+ char phrase from a result she saw?"""
    seen = " \n ".join(str(r or "") for r in results)
    hit = sorted(_nums(answer) & _nums(seen))
    if hit:
        return True, "number " + ", ".join(hit[:3])
    low = " ".join(seen.lower().split())
    aw = re.findall(r"[a-z0-9.%]+", str(answer or "").lower())
    sw = " " + " ".join(re.findall(r"[a-z0-9.%]+", low)) + " "
    for i in range(0, max(0, len(aw) - 4)):
        span = " ".join(aw[i:i + 5])
        if len(span) >= 20 and (" " + span + " ") in sw:
            return True, "words '" + span + "'"
    for q in re.findall(r"[\"\u201c']([^\"\u201d']{12,200})[\"\u201d']", str(answer or "")):
        if " ".join(q.lower().split()) in low:
            return True, "phrase '" + q[:60] + "'"
    return False, ""


def query_words(q: str) -> List[str]:
    return [w for w in re.findall(r"[a-zA-Z]{4,}", str(q or "").lower()) if w not in _STOP]


def off_topic(query: str, result: str) -> List[str]:
    """[] when the result mentions any of her search words, else the words (the result is off-topic)."""
    words = query_words(query)
    if not words:
        return []
    low = str(result or "").lower()
    return [] if any(w in low for w in words) else words


def _trim(text: str, n: int = RESULT_CHARS) -> str:
    t = str(text or "").strip()
    if len(t) <= n:
        return t
    h = n // 2
    return t[:h] + " ...[middle cut]... " + t[-(n - h):]


def compute_view(raw: str) -> str:
    """What a computation printed (STDOUT) first; the runner's error otherwise; RESULT_REF kept."""
    raw = str(raw or "")
    ref = re.search(r"RESULT_REF:\s*(\S+?)\.?(?:\s|$)", raw)
    m = re.search(r"STDOUT:\s*\n(.*?)(?:\n(?:STDERR:|DEBUG OUTPUT:|=== )|\Z)", raw, re.S)
    if re.search(r"STDOUT:\s*$", raw.strip()) or (m and not m.group(1).strip()):
        if not raw.lstrip().upper().startswith("ERROR"):
            return "ERROR: the code ran but printed nothing, so there is no result to read."
    if m and m.group(1).strip() and not raw.lstrip().upper().startswith("ERROR"):
        body = m.group(1).strip()
        return _trim(body) + (f"\n(RESULT_REF {ref.group(1)})" if ref else "")
    return _trim(raw)


_FAIL_PREFIX = ("ERROR", "BLOCKED", "REFUSED", "[ARBITER]", "TIMED OUT", "EXPERIMENT DOWNGRADED", "FAILED")
_FAIL_RX = [
    (re.compile(r"Traceback \(most recent call last\)"), "a traceback"),
    (re.compile(r'(?m)^\s*File "[^"\n]+", line \d+'), "a traceback"),
    (re.compile(r"(?m)^\s*(?:[A-Za-z_][\w.]*)?(?:Error|Exception|KeyboardInterrupt)\s*:"), "an error"),
    (re.compile(r"(?m)^\s*(?:[A-Za-z_][\w.]*)?(?:Error|Exception)\s*$"), "an error"),
    (re.compile(r"=== RUN [^\n]*FAILED"), "a failed run"),
    (re.compile(r"\brc\s*=\s*-?[1-9]\d*\b"), "a nonzero exit"),
    (re.compile(r"(?i)\b(?:exit(?:ed)?\s+(?:with\s+)?(?:code|status)|return\s*code|returncode|exit\s+code)\s*[:=]?\s*-?[1-9]\d*\b"),
     "a nonzero exit"),
    (re.compile(r"(?i)\btimed out\b"), "a timeout"),
    (re.compile(r"(?m)^TEST \S+ FAIL\b"), "a failed test"),
]


def compute_failed(raw: str) -> str:
    """'' when the computation succeeded, else why it failed (Jasper 1 Dec 20:26: a traceback, an error or a nonzero
    exit is a failure, never ok -- the 20:25 dry run marked a SyntaxError traceback 'ok')."""
    t = str(raw or "").strip()
    if not t:
        return "nothing came back"
    if t.upper().startswith(_FAIL_PREFIX):
        return "an error"
    # ASTRA_STEP_FAIL_SKIPS_RECALL (Wren, 2 Dec 2026; default on, "0" = as before): reflection.py appends "EARLIER RUNS AND KEPT
    # RULES for EXPERIMENT ..." (her timeline: earlier failures quoted with "=== RUN ... FAILED") after a run's output. It is
    # memory, not this run. Live 14:11:00 GMT: edge_n32768_step2 ran rc=0 and printed 131072 dim=1.58928, the quoted 12:04
    # failure made it "a failed run", and the step was thrown away (chain 9b206a109e9e, steps 3 and 4).
    if os.environ.get("ASTRA_STEP_FAIL_SKIPS_RECALL", "1").strip().lower() not in ("0", "off", "false", "no"):
        t = t.split("EARLIER RUNS AND KEPT RULES for EXPERIMENT", 1)[0].strip()
    for rx, why in _FAIL_RX:
        if rx.search(t):
            return why
    return ""


def failed_view(raw: str, why: str) -> str:
    """What she sees for a failed COMPUTE: that it failed, and the error itself so the next step can correct it."""
    body = str(raw or "").strip()
    return _trim(f"ERROR: the computation failed ({why}), so it gave no result I can use. What came back:\n"
                 + (body or "(nothing)"))


def compute_result(raw: str) -> str:
    """compute_view, except a failed computation is always shown as an ERROR (strict) with its error text."""
    if strict():
        why = compute_failed(raw)
        if why:
            return failed_view(raw, why)
    return compute_view(raw)


# Figures: a number counts when it has 2+ digits, a decimal point or a %, and is not part of a name (edge_n2048).
_FIG = re.compile(r"(?<![\w.])[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)?(?:\.\d+)?(?:[eE][-+]?\d+)?%?")
_ANYNUM = re.compile(r"(?<![\d.])(?:\d{1,3}(?:,\d{3})+|\d+)?(?:\.\d+)?(?:[eE][-+]?\d+)?")


def _figures(text: str) -> List[str]:
    out = []
    for m in _FIG.finditer(str(text or "")):
        f = m.group(0)
        core = f.lstrip("+-").rstrip("%").replace(",", "")
        if not re.search(r"\d", core):
            continue
        if "." not in core and "%" not in f and "e" not in core.lower() and len(core.lstrip("0") or "0") < 2:
            continue                                   # single digits ("3 steps", "step 4") are not findings
        out.append(f)
    return out


def _values(text: str) -> List[float]:
    vals = []
    for m in _ANYNUM.finditer(str(text or "")):
        g = m.group(0).replace(",", "")
        if not re.search(r"\d", g):
            continue
        try:
            vals.append(abs(float(g)))
        except ValueError:
            pass
    return vals


def _traces(fig: str, vals: List[float]) -> bool:
    core = fig.lstrip("+-").replace(",", "")
    pct = core.endswith("%")
    core = core.rstrip("%")
    try:
        a = abs(float(core))
    except ValueError:
        return True
    dec = len(core.split(".", 1)[1]) if "." in core and "e" not in core.lower() else 0
    tol = 0.5 * 10 ** (-dec) + 1e-12
    for o in vals:
        if abs(o - a) <= tol or (pct and abs(o * 100 - a) <= tol):
            return True                                # the same figure, or the same figure rounded
    return False


def answer_pool(steps: List[Dict[str, Any]]) -> List[str]:
    """Results an answer may stand on: steps that succeeded (her original experiment's real output included)."""
    return [str(s.get("result") or "") for s in steps if s.get("ok")]


def untraced_figures(answer: str, steps: List[Dict[str, Any]], question: str = "") -> List[str]:
    """Figures in her answer that no successful step printed. The question's own figures and the inputs of steps
    that succeeded (n_points=512) may be named; a failed step's code or traceback grounds nothing."""
    vals = _values(" \n ".join(answer_pool(steps)))
    refs = _values(str(question or "") + " \n " + " \n ".join(str(s.get("arg") or "") for s in steps if s.get("ok")))
    out = []
    for f in _figures(answer):
        if not (_traces(f, vals) or _traces(f, refs)) and f not in out:
            out.append(f)
    return out


def check_answer(answer: str, steps: List[Dict[str, Any]], question: str = "") -> Tuple[bool, str, List[str]]:
    """(anchored, how, untraced figures). Strict: anchored only on successful results, and every figure must trace."""
    if not strict():
        ok, why = grounded_in(answer, [s.get("result") or "" for s in steps])
        return ok, why, []
    ok, why = grounded_in(answer, answer_pool(steps))
    return ok, why, untraced_figures(answer, steps, question)


# ------------------------------------------------------------------ the prompt (live and training share it)

def build_prompt(question: str, first_guess: str, steps: List[Dict[str, Any]], plan: List[str],
                 note: str = "", help_text: str = "", left: int = MAX_STEPS) -> str:
    # The first guess is NOT shown: in the first live-model dry run (1 Dec) every WHY line called the guessed
    # number "confirmed" although no step had measured it. Steps are built on results only.
    lines = ["QUESTION I am working out: " + str(question or "").strip(), ""]
    if steps:
        lines.append("STEPS SO FAR (each one ran; the result is exactly what came back):")
        for i, s in enumerate(steps, 1):
            head = f"step {i}" + (" (before this loop)" if s.get("seed") else "")
            act = f"{s.get('verb')}: {_trim(s.get('arg') or '', 300)}"
            lines.append(f"{head}: {act}")
            if s.get("why"):
                lines.append(f"   why: {_trim(s['why'], 240)}")
            lines.append("   result: " + _trim(s.get("result") or "(nothing came back)", 900).replace("\n", "\n   "))
    else:
        lines.append("STEPS SO FAR: none yet.")
    if plan:
        lines.append("")
        lines.append("MY PLAN, not yet taken (one line per step, change it if a result says so): " + " | ".join(plan))
    if note:
        lines.append("")
        lines.append("NOTE ON MY LAST STEP: " + note)
    lines += [
        "",
        "I can take one of these steps:",
        "  SEARCH: <a few words>   (papers first, then the web)",
        "  READ: <a url, or a file in my workspace>",
        "  COMPUTE: <short python that prints its numbers; real records, not invented data>",
        "  ANSWER: <my answer, quoting the number or words from a result above that settle it,"
        " or saying plainly what the results cannot settle>",
    ]
    if help_text:
        lines.append(_trim(help_text, 1600))
    lines += [
        "",
        (f"This is my LAST step. Write DO: ANSWER: with what the results above show -- quote the number or the "
         f"words that settle it, or quote the result that shows it cannot be settled yet." if left <= 1 else
         f"Steps left: {left}. Write the ONE next step, built on the LAST result. Two lines:"),
        "WHY: what the last result showed, and what it still leaves open",
        "DO: VERB: argument",
        "(A COMPUTE may continue on the following lines. Do not write several steps; write one,"
        " it runs, and I read its result before the next.)",
    ]
    return "\n".join(lines)


def review_prompt(question: str, answer: str, why_g: str, steps: List[Dict[str, Any]]) -> str:
    def _shown(s: Dict[str, Any]) -> str:
        r = _trim(s.get("result") or "", 700)
        if strict() and not s.get("ok") and str(s.get("result") or "").upper().startswith("ERROR"):
            return "FAILED, no result to quote: " + _trim(s.get("result") or "", 200)
        return r
    shown = "\n".join(f"step {i}: {s.get('verb')}: {_trim(s.get('arg') or '', 160)}\n   result: "
                      + _shown(s) for i, s in enumerate(steps, 1))
    return ("QUESTION I am working out: " + str(question or "").strip() + "\n\n"
            "RESULTS I SAW:\n" + shown + "\n\n"
            "MY ANSWER: " + str(answer or "") + "\n(it quotes the " + why_g + " from the results)\n\n"
            "REVIEW before it counts: does that result really say what my answer says, for this question?\n"
            + ("Every number and claim in my answer has to come from a result above that succeeded; a failed step "
               "gave nothing to quote.\n" if strict() else "") +
            "Unsupported and unfalsifiable are different cases, not the same failure. Reply with one of:\n"
            "  KEEP  — the result does settle what my answer says.\n"
            "  DO: ANSWER: <corrected wording, quoting the result>  — the result does settle it, but my wording should change.\n"
            "  UNSUPPORTED  — the results do not actually support the answer (quoting them is not enough if they do not settle this question).\n"
            "    Then write the next evidence step, not another guess: DO: SEARCH: ... or DO: READ: ... or DO: COMPUTE: ...\n"
            "  UNFALSIFIABLE: <plain statement of what the results cannot settle>  — this question cannot be settled with the data I have or can check.\n"
            "    That is an honest stop. Do not guess.")


def is_honest_stop(text: str) -> bool:
    """True when the text says the question cannot be settled (not merely 'not unfalsifiable')."""
    t = " ".join(str(text or "").lower().split())
    if any(p in t for p in ("cannot be settled", "can't be settled", "cannot settle", "can't settle",
                            "could not be settled", "couldn't be settled")):
        return True
    return bool(re.search(r"\bunfalsifiable\b", t) and not re.search(r"\bnot\s+unfalsifiable\b", t))


def parse_review(reply: str) -> Dict[str, str]:
    """REVIEW reply -> kind keep|revise|unsupported|unfalsifiable, plus arg and any next evidence step.

    Unparseable REVIEW does not void a grounded answer (kind keep).
    """
    body = str(reply or "").strip()
    if not body:
        return {"kind": "keep", "arg": "", "verb": "", "step_arg": ""}
    text = _unfence(body)
    first = (text.splitlines() or [""])[0].strip()
    if re.match(r"(?i)^KEEP\b", first) and parse_step(text)["verb"] not in ("SEARCH", "READ", "COMPUTE"):
        return {"kind": "keep", "arg": "", "verb": "", "step_arg": ""}
    m = re.match(r"(?is)^(?:DO:\s*)?(UNFALSIFIABLE|UNSETTLED|CANNOT\s+SETTLE|CAN'T\s+SETTLE)\s*:?\s*(.*)$", text)
    if m:
        return {"kind": "unfalsifiable", "arg": (m.group(2) or "").strip(), "verb": "", "step_arg": ""}
    m = re.match(r"(?is)^(?:DO:\s*)?(UNSUPPORTED|DIG(?:\s+MORE)?|MORE\s+EVIDENCE)\s*:?\s*(.*)$", text)
    if m:
        st = parse_step(text)
        if st["verb"] in ("SEARCH", "READ", "COMPUTE"):
            return {"kind": "unsupported", "arg": "", "verb": st["verb"], "step_arg": st["arg"]}
        return {"kind": "unsupported", "arg": "", "verb": "", "step_arg": ""}
    st = parse_step(text)
    if st["verb"] in ("SEARCH", "READ", "COMPUTE"):
        return {"kind": "unsupported", "arg": "", "verb": st["verb"], "step_arg": st["arg"]}
    if st["verb"] == "ANSWER":
        if is_honest_stop(st["arg"]):
            return {"kind": "unfalsifiable", "arg": st["arg"], "verb": "", "step_arg": ""}
        return {"kind": "revise", "arg": st["arg"], "verb": "ANSWER", "step_arg": st["arg"]}
    if is_honest_stop(text):
        return {"kind": "unfalsifiable", "arg": text, "verb": "", "step_arg": ""}
    return {"kind": "keep", "arg": "", "verb": "", "step_arg": ""}


def should_replace_guess(rec: Optional[Dict[str, Any]]) -> bool:
    """Live curiosity: replace the first guess when the chain settled it, or honestly stopped as unfalsifiable."""
    return bool(rec and rec.get("answer") and (rec.get("grounded") or rec.get("end") == "unfalsifiable"))


# ------------------------------------------------------------------ the loop

def _norm_act(verb: str, arg: str) -> str:
    return verb + ":" + " ".join(str(arg or "").lower().split())


def same_step(v1: str, a1: str, v2: str, a2: str, ratio: float = 0.9) -> bool:
    """Same verb and the same argument, or nearly (dry run 1 Dec: four COMPUTEs differing by a comment)."""
    if v1 != v2:
        return False
    x, y = _norm_act(v1, a1), _norm_act(v2, a2)
    if x == y:
        return True
    import difflib  # noqa: PLC0415
    return difflib.SequenceMatcher(None, x, y).ratio() >= ratio


def run(question: str, first_guess: str, *, ask: Callable[[str, str], str],
        do_search: Callable[[str], str], do_read: Callable[[str], str], do_compute: Callable[[str, int], str],
        seed: Optional[List[Dict[str, Any]]] = None, help_text: str = "", steps_max: Optional[int] = None,
        log: Optional[Callable[[str], None]] = None, origin: str = "curiosity", qid: str = "",
        should_stop: Optional[Callable[[], bool]] = None) -> Dict[str, Any]:
    """One chain. ask(system, prompt) -> her reply. Returns the chain record (also appended to the ledger)."""
    n_max = steps_max or max_steps()
    steps: List[Dict[str, Any]] = [dict(s, seed=True) for s in (seed or []) if s.get("result")]
    plan: List[str] = []
    note = ""
    answer, grounded, why_grounded, end = "", False, "", "budget"
    taken = 0
    bad_answers = 0
    prompts: List[Dict[str, Any]] = []
    while taken < n_max:
        if should_stop is not None:
            try:
                if should_stop():
                    end = "yielded"      # someone is talking with her: the chain stops, nothing is guessed
                    break
            except Exception:  # noqa: BLE001
                pass
        prompt = build_prompt(question, first_guess, steps, plan, note, help_text, n_max - taken)
        reply = str(ask(SYSTEM, prompt) or "").strip()
        st = parse_step(reply)
        note = ""
        sep_note = ""
        if not st["verb"]:
            # a plan line she wrote without one of the four verbs: walk the plan, do not run it as code
            plan_try = split_plan(reply.split("DO:", 1)[-1].strip())
            if plan_try and not plan:
                plan = plan_try
                note = "I wrote a plan, not a step. It is kept above as my plan; now write its first line as one real step."
            else:
                note = "I wrote no step. One of SEARCH, READ, COMPUTE or ANSWER, then its argument."
            taken += 1
            prompts.append({"prompt": prompt, "reply": reply, "verb": "", "ok": False})
            continue
        if st["verb"] == "COMPUTE" and "\n" not in st["arg"].strip():
            parts = split_plan(st["arg"])
            if parts:   # a plan is never run as code: it is kept and walked one line per step
                plan = parts
                note = ("That COMPUTE was a plan, not code, so nothing ran. It is kept above as my plan; "
                        "now write its first line as one real step (real python for a COMPUTE).")
                taken += 1
                prompts.append({"prompt": prompt, "reply": reply, "verb": "COMPUTE", "ok": False})
                continue
        if st["verb"] == "COMPUTE":
            code, said = code_from(st["arg"])
            if said:
                st["why"] = (st["why"] + " " + said).strip()
                if strict():
                    sep_note = ("The words around my code (" + _trim(said, 160) + ") are not python; they were "
                                "moved to WHY and only the code ran. Next time put words after WHY: and only "
                                "python after DO: COMPUTE:.")
            st["arg"] = code
            if looks_like_prose(code) or (strict() and no_python(code)):
                note = ("That COMPUTE was a sentence, not python, so nothing ran. Put the sentence after WHY: and "
                        "write the python itself after DO: COMPUTE: (on the following lines).")
                taken += 1
                prompts.append({"prompt": prompt, "reply": reply, "verb": "COMPUTE", "ok": False})
                continue
        if st["verb"] == "ANSWER":
            ok, why_g, loose = check_answer(st["arg"], steps, question)
            if ok and loose:
                # Partly grounded (dry run 1 Dec 20:25: real seed numbers quoted, plus an n=64 drift "~0.03" that no
                # step produced, and REVIEW said KEEP). An untraced figure makes the answer UNSUPPORTED: it does
                # not count, REVIEW cannot KEEP it, and the next step digs for the evidence.
                prompts.append({"prompt": prompt, "reply": reply, "verb": "ANSWER", "ok": False,
                                "untraced": loose})
                prompts.append({"prompt": "", "reply": "", "verb": "REVIEW", "ok": False, "review": "unsupported",
                                "auto": True, "untraced": loose})
                taken += 1
                note = ("That answer was UNSUPPORTED: " + ", ".join(loose[:6]) + (" is" if len(loose) == 1 else
                        " are") + " not in the output of any step that succeeded (a failed step gives no result). "
                        "Write the step that would actually measure it (SEARCH, READ or COMPUTE), or answer with "
                        "only the figures the successful results show.")
                if log:
                    log(f"[STEP_LOOP] answer unsupported: untraced figure(s) {loose[:6]}")
                continue
            prompts.append({"prompt": prompt, "reply": reply, "verb": "ANSWER", "ok": ok})
            if ok:
                answer, grounded, why_grounded, end = st["arg"], True, why_g, "answered"
                # REVIEW (Astra's request 1 Dec 18:17; Jasper 1 Dec: treat unsupported vs unfalsifiable
                # differently). KEEP / a grounded wording correction still count. UNSUPPORTED: the answer
                # does not count, and the next step must dig for evidence, not guess. UNFALSIFIABLE: honest
                # stop, no further guess.
                try:
                    rv_prompt = review_prompt(question, answer, why_g, steps)
                    rv = str(ask(SYSTEM, rv_prompt) or "").strip()
                    pr = parse_review(rv)
                    prompts.append({"prompt": rv_prompt, "reply": rv, "verb": "REVIEW",
                                    "ok": pr["kind"] != "unsupported", "review": pr["kind"]})
                    if pr["kind"] == "revise" and pr["arg"]:
                        ok2, why2, loose2 = check_answer(pr["arg"], steps, question)
                        if ok2 and not loose2:
                            answer, why_grounded, end = pr["arg"], why2, "answered_revised"
                        # an ungrounded (or partly untraced) correction is ignored; the quoted answer still stands
                        break
                    if pr["kind"] == "unsupported":
                        answer, grounded, why_grounded, end = "", False, "", "budget"
                        taken += 1  # the rejected answer used a step, so this cannot loop forever
                        note = ("That answer was unsupported: the results I have do not actually settle the "
                                "question. Write the next step that would get the evidence I still need "
                                "(SEARCH, READ or COMPUTE), not another guess.")
                        continue
                    if pr["kind"] == "unfalsifiable":
                        stop = pr["arg"] or "The results I have cannot settle this question."
                        answer, grounded, why_grounded, end = stop, False, "", "unfalsifiable"
                        break
                except Exception:  # noqa: BLE001 -- review failing never voids a grounded answer
                    pass
                break
            bad_answers += 1
            taken += 1
            note = ("That ANSWER quotes no number or words from any result above, so it is still a guess. "
                    "Write the step that would get the number I need, or answer from a result above.")
            if bad_answers >= 2:
                answer, end = st["arg"], "ungrounded_answer"
                break
            continue
        prev = next((i for i, s in enumerate(steps, 1) if same_step(s["verb"], s["arg"], st["verb"], st["arg"])
                     and (s.get("ok") or not strict() or s.get("seed")
                          or _norm_act(s["verb"], s["arg"]) == _norm_act(st["verb"], st["arg"]))), 0)
        if prev:
            res, ok = steps[prev - 1].get("result") or "", False
            note = (f"That step was already taken (step {prev}), or one almost the same; its result is shown again "
                    f"instead of running it. A new step has to ask something the results above do not already show.")
        else:
            try:
                if st["verb"] == "SEARCH":
                    res = str(do_search(st["arg"]) or "").strip()
                    ot = off_topic(st["arg"], res)
                    if ot and res:
                        res = "[OFF-TOPIC: none of my words " + ", ".join(ot[:5]) + " appear in this] " + res
                elif st["verb"] == "READ":
                    res = str(do_read(st["arg"]) or "").strip()
                else:
                    res = compute_result(do_compute(st["arg"], taken + 1))
            except Exception as e:  # noqa: BLE001 -- a broken step is a result she should see
                res = f"ERROR: the step could not run ({type(e).__name__}: {str(e)[:200]})"
            ok = bool(res) and not res.upper().startswith(("ERROR", "[OFF-TOPIC", "EXPERIMENT DOWNGRADED"))
            same = next((i for i, s in enumerate(steps, 1)
                         if " ".join(str(s.get("result") or "").split()) == " ".join(_trim(res).split())), 0)
            if ok and same:   # dry run 1 Dec: the same printout five times in a row taught her nothing
                ok = False
                note = (f"That step returned exactly what step {same} returned: nothing new was learned. "
                        f"Change the approach, or ANSWER from what the results already show.")
            elif strict() and st["verb"] == "COMPUTE" and res.startswith("ERROR: the computation failed"):
                note = ("That COMPUTE failed; the error is in its result above. Correct the code where the error "
                        "points, then run it again -- nothing from a failed step can be quoted.")
        if sep_note:
            note = (note + " " + sep_note).strip()
        if plan and st["verb"] != "ANSWER":
            nxt = _PLAN_VERB.sub("", plan[0], count=1).strip().lower()
            if nxt and nxt[:40] in st["arg"].lower():
                plan = plan[1:]
        steps.append({"why": st["why"], "verb": st["verb"], "arg": st["arg"], "result": _trim(res), "ok": ok})
        prompts.append({"prompt": prompt, "reply": reply, "verb": st["verb"], "ok": ok})
        taken += 1
        if log:
            log(f"[STEP_LOOP] step {taken}: {st['verb']}: {st['arg'][:90]!r} -> "
                f"{'ok' if ok else 'no result'}: {(res or '')[:120]!r}")
    if end == "budget" and not answer and any(not s.get("seed") for s in steps):
        # The steps ran out before she answered (dry run 1 Dec: five real measurements, no ANSWER). One more turn,
        # ANSWER only, from the results she has; it counts only if grounded.
        prompt = build_prompt(question, first_guess, steps, plan, "The steps are used up.", help_text, 0)
        reply = str(ask(SYSTEM, prompt) or "").strip()
        st = parse_step(reply)
        okf = False
        if st["verb"] == "ANSWER" and st["arg"]:
            if is_honest_stop(st["arg"]):
                answer, grounded, why_grounded, end = st["arg"], False, "", "unfalsifiable"
                okf = True
            else:
                okf, why_f, loose_f = check_answer(st["arg"], steps, question)
                answer = st["arg"]
                if okf and loose_f:
                    okf, end = False, "unsupported_at_end"     # no step left to dig; it does not count
                elif okf:
                    grounded, why_grounded, end = True, why_f, "answered_at_end"
        elif parse_review(reply)["kind"] == "unfalsifiable":
            stop = parse_review(reply)["arg"] or "The results I have cannot settle this question."
            answer, grounded, why_grounded, end = stop, False, "", "unfalsifiable"
            okf = True
        prompts.append({"prompt": prompt, "reply": reply, "verb": st["verb"] or parse_review(reply)["kind"], "ok": okf})
    rec = {"at": time.time(), "origin": origin, "qid": qid, "question": question, "first_guess": first_guess[:800],
           "steps": steps, "turns": prompts, "answer": answer, "grounded": grounded, "why_grounded": why_grounded,
           "end": end, "help_text": help_text[:1600], "max": n_max}
    rec["id"] = hashlib.sha1((question + str(rec["at"])).encode("utf-8", "replace")).hexdigest()[:12]
    try:
        p = chains_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:  # noqa: BLE001 -- the ledger must never break her loop
        pass
    if log:
        log(f"[STEP_LOOP] chain {rec['id']} ended: {end}; {len([s for s in steps if not s.get('seed')])} step(s)"
            + (f"; answer grounded by {why_grounded}" if grounded else ""))
    return rec


# ------------------------------------------------------------------ training rows from her own chains

def load_chains(path: Optional[Path] = None) -> List[Dict[str, Any]]:
    p = path or chains_path()
    out = []
    try:
        for ln in open(p, encoding="utf-8", errors="replace"):
            try:
                out.append(json.loads(ln))
            except ValueError:
                pass
    except OSError:
        pass
    return out


def chain_rows(chains: List[Dict[str, Any]], banned: Optional[set] = None, max_rows: int = 400) -> List[Dict[str, Any]]:
    """Her grounded chains -> rows: the exact live prompt at each step -> the step she actually wrote.
    Kept: chains that ended in a grounded ANSWER, or in an honest unfalsifiable stop, and inside them
    only turns whose step produced a real result (or the grounded ANSWER / honest stop itself)."""
    rows: List[Dict[str, Any]] = []
    bk = {" ".join(str(b).lower().split()) for b in (banned or set())}
    for c in chains:
        if not (c.get("grounded") or c.get("end") == "unfalsifiable"):
            continue
        if " ".join(str(c.get("question") or "").lower().split()) in bk:
            continue
        for t in c.get("turns") or []:
            if not t.get("verb"):
                continue
            if t["verb"] == "REVIEW":
                if t.get("auto"):
                    continue                     # not her words: the untraced-figure rule, never a training row
                rv = str(t.get("reply") or "").strip()
                pr = parse_review(rv)
                useful = pr["kind"] in ("keep", "revise", "unfalsifiable") or (
                    pr["kind"] == "unsupported" and pr.get("verb") in ("SEARCH", "READ", "COMPUTE"))
                if useful:
                    rows.append({"kind": "consolidate", "source": "step_chain", "rule": "chain:" + str(c.get("id")),
                                 "system": SYSTEM, "prompt": t["prompt"], "completion": rv[:600],
                                 "step_verb": "REVIEW"})
                continue
            if not t.get("ok"):
                continue
            st = parse_step(t.get("reply") or "")
            if not st["verb"]:
                continue
            comp = (f"WHY: {st['why']}\n" if st["why"] else "") + f"DO: {st['verb']}: {st['arg']}"
            rows.append({"kind": "consolidate", "source": "step_chain", "rule": "chain:" + str(c.get("id")),
                         "system": SYSTEM, "prompt": t["prompt"], "completion": comp,
                         "step_verb": st["verb"]})
            if len(rows) >= max_rows:
                return rows
    return rows


# ------------------------------------------------------------------ her curiosity, wired to her real tools

def run_curiosity(sub: Any, qid: str, question: str, first_guess: str, read: str = "", computed: str = "",
                  log: Optional[Callable[[str], None]] = None) -> Optional[Dict[str, Any]]:
    """dream.Subconscious._pursue_curiosity: after her first guess, first read and first computation, she keeps
    going one step at a time. Returns the chain plus 'summary' (the steps as text) and 'steps_taken'."""
    brain = getattr(sub, "brain", None)
    if brain is None:
        return None
    cn = re.sub(r"\W+", "", str(qid))[:16] or "q"

    def ask(system: str, prompt: str) -> str:
        r = str(brain.query_lm(prompt, system=system, temp=0.4) or "").strip()
        if not r or sub._is_offline(r) or sub._assistant_leak(r):
            return ""
        return r

    def do_search(q: str) -> str:
        try:
            import literature as _lit  # noqa: PLC0415
            res = _lit.ask(q, limit=3)
            if res.get("papers"):
                return _lit.format_for_prompt(res, cap=1400).strip()
        except Exception:  # noqa: BLE001 -- the web is the fallback
            pass
        return str(brain.artificer.web_search(q, limit=3) or "").strip()

    def do_read(a: str) -> str:
        a = a.strip().strip("<>")
        if re.match(r"(?i)^https?://", a):
            import url_tools as _ut  # noqa: PLC0415
            r = _ut.read_url(a)
            if isinstance(r, dict):
                return (str(r.get("title") or "") + "\n" + str(r.get("text") or "")).strip()
            return str(r or "")
        return str(brain.artificer.read_document(a) or "")

    def do_compute(code: str, k: int) -> str:
        name = f"curio_{cn}_s{k}"
        raw = str(sub._execute_command_chain(f"EXPERIMENT: {name} | {code}") or "")
        try:
            raw = str(sub._curio_fix_once(name, code, raw) or raw)
        except Exception:  # noqa: BLE001
            pass
        if raw and not raw.lstrip().startswith(("[ARBITER]", "BLOCKED:", "REFUSED")):
            sub._last_autonomous_outcome = raw
        return raw

    seed: List[Dict[str, Any]] = []
    if read:
        ot = off_topic(question, read)
        seed.append({"verb": "SEARCH", "arg": "(my first reading for this question)",
                     "result": ("[OFF-TOPIC: none of my words " + ", ".join(ot[:5]) + " appear in this] " if ot else "")
                     + _trim(read), "ok": not ot})
    if computed:
        seed.append({"verb": "COMPUTE", "arg": "(my first computation for this question)",
                     "result": compute_result(computed),
                     "ok": not (compute_failed(computed) if strict() else
                                str(computed).lstrip().upper().startswith("ERROR"))})
    help_text = ""
    try:
        from astra_tools.body import computation_help  # noqa: PLC0415
        help_text = "For COMPUTE, my own records: `from astra_tools import body` -- " + str(computation_help())
    except Exception:  # noqa: BLE001
        pass
    stop = getattr(sub, "_conversation_yield", None)
    rec = run(question, first_guess, ask=ask, do_search=do_search, do_read=do_read, do_compute=do_compute,
              seed=seed, help_text=help_text, log=log, origin="curiosity", qid=str(qid),
              should_stop=stop if callable(stop) else None)
    mine = [s for s in rec["steps"] if not s.get("seed")]
    rec["steps_taken"] = len(mine)
    rec["summary"] = "\n".join(f"{s['verb']}: {_trim(s['arg'], 160)} -> {_trim(s.get('result') or '', 400)}"
                               for s in rec["steps"])
    return rec


# ------------------------------------------------------------------ her project experiments, the same loop
# ASTRA_STEP_LOOP_PROJECT (Wren for Jasper, 1 Dec 2026; default on, needs ASTRA_STEP_LOOP; "0" = as before).
# Until now only curiosity questions walked this loop. A project EXPERIMENT (the fractal work) ran as one whole
# command and the project moved on; nothing asked what the run actually showed, and no chain was ever saved.
# Now, after her EXPERIMENT has run exactly as she wrote it (its receipt and claim binding untouched), she keeps
# going from its real result one step at a time with the same REVIEW (KEEP / UNSUPPORTED digs further /
# UNFALSIFIABLE is an honest stop). Each further COMPUTE runs as its own named EXPERIMENT (<name>_step<k>) through
# her normal executor, so it is sealed and bound like any run and she can RECORD it by name. Nothing is recorded
# for her; the chain's summary goes into her project history for her next step.

def project_on() -> bool:
    return on() and os.environ.get("ASTRA_STEP_LOOP_PROJECT", "1") != "0"


def experiment_name(command: str) -> str:
    head = str(command or "").split("|", 1)[0]
    head = re.sub(r"(?i)^\s*EXPERIMENT\s*:\s*", "", head).strip()
    head = head.split("@", 1)[0].strip()          # "name @C7" binds a claim; the name is before it
    return re.sub(r"\W+", "_", head).strip("_")[:40] or "exp"


def experiment_imports(command: str) -> str:
    """The imports my own experiment used, so a further COMPUTE reaches the same tools (dry run 1 Dec 20:2x: with
    no hint I guessed 'my_project.fractals', a module that does not exist)."""
    body = str(command or "").split("|", 1)[1] if "|" in str(command or "") else ""
    parts = [p.strip() for line in body.splitlines() for p in line.split(";")]
    imps = [p for p in parts if re.match(r"^(from\s+[\w.]+\s+import\s+.+|import\s+[\w., ]+)$", p)]
    return ("For COMPUTE, the imports my experiment used: " + "; ".join(dict.fromkeys(imps))) if imps else ""


def project_question(title: str, name: str, thought: str) -> str:
    t = " ".join(str(thought or "").split())[:400]
    return (f'My project "{str(title or "")[:120]}": my experiment {name} just ran. '
            + (f"What I expected or was testing: {t} " if t else "")
            + "What does its result actually show, and does it support what I expected?")


def history_note(rec: Dict[str, Any]) -> str:
    mine = [s for s in rec.get("steps") or [] if not s.get("seed")]
    lines = [f"[MY STEPS AFTER THIS EXPERIMENT] chain {rec.get('id', '')}: {len(mine)} step(s), ended {rec.get('end')}"]
    for s in mine:
        lines.append(f"{s['verb']}: {_trim(s.get('arg') or '', 160)} -> {_trim(s.get('result') or '', 300)}")
    review = next((t.get("review") for t in reversed(rec.get("turns") or []) if t.get("verb") == "REVIEW"), "")
    if rec.get("answer"):
        lines.append(("ANSWER (grounded" + (f", review {review}" if review else "") + "): " if rec.get("grounded")
                      else "ANSWER (not grounded" + (f", review {review}" if review else "") + "): ")
                     + _trim(str(rec["answer"]), 400))
    if rec.get("end") == "unfalsifiable":
        lines.append("REVIEW: unfalsifiable -- an honest stop, the data cannot settle it.")
    return "\n".join(lines)


def run_project(sub: Any, project: Dict[str, Any], command: str, result: str, thought: str = "",
                log: Optional[Callable[[str], None]] = None) -> Optional[Dict[str, Any]]:
    """dream._advance_project, after a project EXPERIMENT ran: her steps from its real result."""
    brain = getattr(sub, "brain", None)
    if brain is None or not project_on():
        return None
    name = experiment_name(command)
    title = str((project or {}).get("title") or "")
    question = project_question(title, name, thought)

    def ask(system: str, prompt: str) -> str:
        r = str(brain.query_lm(prompt, system=system, temp=0.4) or "").strip()
        if not r or sub._is_offline(r) or sub._assistant_leak(r):
            return ""
        return r

    def do_search(q: str) -> str:
        try:
            import literature as _lit  # noqa: PLC0415
            res = _lit.ask(q, limit=3)
            if res.get("papers"):
                return _lit.format_for_prompt(res, cap=1400).strip()
        except Exception:  # noqa: BLE001 -- the web is the fallback
            pass
        return str(brain.artificer.web_search(q, limit=3) or "").strip()

    def do_read(a: str) -> str:
        a = a.strip().strip("<>")
        if re.match(r"(?i)^https?://", a):
            import url_tools as _ut  # noqa: PLC0415
            r = _ut.read_url(a)
            if isinstance(r, dict):
                return (str(r.get("title") or "") + "\n" + str(r.get("text") or "")).strip()
            return str(r or "")
        return str(brain.artificer.read_document(a) or "")

    def do_compute(code: str, k: int) -> str:
        step_name = f"{name}_step{k}"
        raw = str(sub._execute_command_chain(f"EXPERIMENT: {step_name} | {code}") or "")
        try:
            raw = str(sub._curio_fix_once(step_name, code, raw) or raw)
        except Exception:  # noqa: BLE001
            pass
        return raw

    seed = [{"verb": "COMPUTE", "arg": f"(my project experiment {name}, run as I wrote it)",
             "result": compute_result(str(result or "")),
             "ok": not (compute_failed(str(result or "")) if strict() else
                        str(result or "").lstrip().upper().startswith(("ERROR", "BLOCKED")))}]
    help_text = experiment_imports(command)
    try:
        from astra_tools.body import computation_help  # noqa: PLC0415
        help_text = (help_text + "\n" if help_text else "") + (
            "For COMPUTE, my own records: `from astra_tools import body` -- " + str(computation_help()))
    except Exception:  # noqa: BLE001
        pass
    stop = getattr(sub, "_conversation_yield", None)
    rec = run(question, str(thought or "")[:800], ask=ask, do_search=do_search, do_read=do_read,
              do_compute=do_compute, seed=seed, help_text=help_text, log=log, origin="project",
              qid=f"{title[:40]}:{name}", should_stop=stop if callable(stop) else None)
    rec["steps_taken"] = len([s for s in rec["steps"] if not s.get("seed")])
    rec["history_note"] = history_note(rec)
    return rec
