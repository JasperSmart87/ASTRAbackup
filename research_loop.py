"""research_loop.py - carry real research progress across my project rotations.

Live 2026-10-10..15: 16 of 18 projects were archived for "no step progress
across 10 cycles"; roadmap steps were generic coding plans that only ticked
on word overlap; real results (20:43 koch_dim/sierp_dim, 23:14 Koch Betti-0)
never reached a claim and were lost on archive; new projects were reworded
copies of claims that stayed open forever; references.json stayed empty.

Everything here is derived from my own stored data (history entries, run
receipts, claims, search results, my real verbs and tool signatures). No
value is ever invented and no line is canned. Switches, default 1, 0 = the
caller keeps its exact old behaviour:
  ASTRA_PROGRESS_FROM_EVIDENCE  roadmap is grounded in my real verbs/tools and
                                a step ticks from a real event (word match
                                stays as the fallback); FORGE success counts
                                as a milestone.
  ASTRA_ARCHIVE_GRACE           no give-up rotation while a real result is
                                inside the stagnation window.
  ASTRA_ARCHIVE_SALVAGE         before archiving, unrecorded successful runs
                                are attached to their claim (or carried as
                                unbound) through my paper API.
  ASTRA_NEXT_FROM_CLAIMS        a new project starts from my oldest open claim
                                that a real tool can test.
  ASTRA_CLAIM_RESOLVE           a bound, verified measurement that answers a
                                claim's own stated value settles the claim.
  ASTRA_AUTO_CITE               SEARCH hits on the query become references.
  ASTRA_REPEAT_AS_CONTINUE      a new question that restates an open claim
                                continues that claim instead of a fresh one.
  ASTRA_PROJECT_CLAIM_BIND      an EXPERIMENT without @C# binds to the claim
                                my project continues (when still open).
  ASTRA_SALVAGE_NEUTRAL         salvage: a run with no verdict, or one my own
                                pre-record review said REVISE on (same script),
                                is attached with zero weight; a run whose
                                measured quantity is not the claim's is not
                                attached (it is carried instead).
  ASTRA_CLAIM_BIND_MATCH        the project binding (and the sole-open-claim
                                fallback) only binds a run that measures the
                                quantity the claim is about.
  ASTRA_PROGRESS_UNIFIED        (grain batch 2026-10-15) ONE definition of a
                                real result (real_result) used by the step
                                increment, the stagnation close, grace, the
                                stuck signal, newborn grace and the obligation
                                streak. A project closes on my own actions
                                since my last real result, not on step spread.
  ASTRA_PROGRESS_CLOCK_PROMPT   that clock is one line in my research prompt.
  ASTRA_HISTORY_SUMMARISE       loop escalation / PYTHON success / DISTILL
                                fold history into a summary line and keep my
                                real-result entries (timeline moment first)
                                instead of cutting them away.
  ASTRA_CLAIM_EVIDENCE_HYGIENE  claim picking ignores evidence flagged bad
                                (integrity-corrected or timeline hygiene) and
                                counts tries per claim id, not per text hash.
"""
from __future__ import annotations

import base64
import hashlib
import json
import math
import os
import re
import time
from typing import Any, Dict, List, Optional, Tuple

try:
    from log import get_logger
    log = get_logger("RESEARCH_LOOP")
except Exception:  # noqa: BLE001  (tests outside the app)
    import logging
    log = logging.getLogger("RESEARCH_LOOP")


def _on(name: str) -> bool:
    return os.environ.get(name, "1") != "0"


def progress_on() -> bool:
    return _on("ASTRA_PROGRESS_FROM_EVIDENCE")


def grace_on() -> bool:
    return _on("ASTRA_ARCHIVE_GRACE")


def salvage_on() -> bool:
    return _on("ASTRA_ARCHIVE_SALVAGE")


def next_on() -> bool:
    return _on("ASTRA_NEXT_FROM_CLAIMS")


def resolve_on() -> bool:
    return _on("ASTRA_CLAIM_RESOLVE")


def cite_on() -> bool:
    return _on("ASTRA_AUTO_CITE")


def repeat_on() -> bool:
    return _on("ASTRA_REPEAT_AS_CONTINUE")


def bind_on() -> bool:
    return _on("ASTRA_PROJECT_CLAIM_BIND")


def salvage_neutral_on() -> bool:
    return _on("ASTRA_SALVAGE_NEUTRAL")


def bind_match_on() -> bool:
    return _on("ASTRA_CLAIM_BIND_MATCH")


# ------------------------------------------ measured quantity vs claim topic
# Live 2026-10-15 05:18-07:41: runs printing box_dim (a box-count dimension)
# were bound to C9/C10, claims about a Betti-0 count, because binding only
# asked which claim the project continued. The kind of quantity is read from
# the claim's words and from the run's own measurement names / the functions
# its script calls; a claim or run that names no known kind falls back to
# shared topic words.
_QUANTITIES = (
    ("Betti-0 / connected-component count",
     re.compile(r"betti|(?<![a-z0-9])b_?0(?![a-z0-9])|genus|connected[\s_-]*components?"
                r"|n_?components|num_?components|(?<![a-z])components?(?![a-z])"
                r"|(?<![a-z])clusters?(?![a-z])", re.I)),
    ("fractal / box-count dimension",
     re.compile(r"dimension|box[\s_-]*count|box_?dim|hausdorff|minkowski"
                r"|(?<![a-z])dim(?![a-z])", re.I)),
    ("segment length",
     re.compile(r"segments?(?![a-z])|segment_?length|(?<![a-z])lengths?(?![a-z])", re.I)),
)


def quantity_kinds(text: str) -> set:
    t = str(text or "")
    return {label for label, rx in _QUANTITIES if rx.search(t)}


def script_measures(name: str, script: str) -> str:
    """What a script measures, read from its code: its name, the functions it
    calls and its short string labels. Comments and docstrings are left out,
    so a hypothesis quoted in a comment is not taken for the measured value."""
    import ast as _ast
    parts = [str(name or "")]
    try:
        tree = _ast.parse(str(script or ""))
    except SyntaxError:
        code = "\n".join(ln.split("#", 1)[0] for ln in str(script or "").splitlines())
        parts += re.findall(r"([A-Za-z_]\w*)\s*\(", code)
        return " ".join(parts)
    docs = set()
    for node in _ast.walk(tree):
        if isinstance(node, _ast.Expr) and isinstance(getattr(node, "value", None), _ast.Constant):
            docs.add(id(node.value))
    for node in _ast.walk(tree):
        if isinstance(node, _ast.Call):
            f = node.func
            parts.append(f.attr if isinstance(f, _ast.Attribute) else getattr(f, "id", ""))
        elif (isinstance(node, _ast.Constant) and isinstance(node.value, str)
              and id(node) not in docs and len(node.value) <= 80):
            parts.append(node.value)
    return " ".join(p for p in parts if p)


def quantity_match(claim_text: str, measured_text: str) -> Tuple[bool, str]:
    """(match, why). Kinds on both sides decide; otherwise shared words do."""
    ck = quantity_kinds(claim_text)
    rk = quantity_kinds(measured_text)
    if ck and rk:
        if ck & rk:
            return True, f"measures {', '.join(sorted(ck & rk))}, as the claim states"
        return False, (f"it measures {', '.join(sorted(rk))} and the claim is about "
                       f"{', '.join(sorted(ck))}")
    shared = topic_words(claim_text) & topic_words(str(measured_text or "").replace("_", " "))
    if shared:
        return True, f"shares {', '.join(sorted(shared)[:5])} with the claim"
    return False, "it names no quantity or topic word of the claim"


# ------------------------------------------- measured object vs claim subject
# ASTRA_SUBJECT_MATCH (Wren, 1 Dec 2026; default 1; 0 = quantity only, as before). Live 1 Dec 16:21-23:10:
# edge_n2048 (a sierpinski() run) was paired with C28, a claim about random geometric graphs, because both
# are about a fractal dimension: matching compared only the KIND of quantity. Now the object or system the
# run works on must also be what the claim is about. The run's subject is read from its own code (the
# functions it calls, its experiment name), leaving out the measuring calls (any call whose name states a
# quantity, e.g. box_count_dimension) and generic Python/numpy helpers; the claim's subject is its own words,
# minus the quantity words. No object is named here. A run whose code names no subject is ambiguous: it is
# not paired automatically, it stays my own unbound result.
_GENERIC_CALL = {
    "print", "abs", "len", "range", "sum", "min", "max", "round", "sorted", "zip", "enumerate", "list", "dict",
    "set", "tuple", "str", "int", "float", "bool", "format", "append", "extend", "items", "keys", "values",
    "get", "update", "join", "split", "strip", "replace", "open", "read", "write", "load", "loads", "dump",
    "dumps", "array", "asarray", "zeros", "ones", "empty", "arange", "linspace", "reshape", "concatenate",
    "stack", "vstack", "hstack", "mean", "median", "std", "var", "sqrt", "log", "log2", "log10", "exp", "sin",
    "cos", "tan", "pi", "floor", "ceil", "isclose", "allclose", "unique", "where", "argmax", "argmin", "clip",
    "rand", "randn", "randint", "uniform", "normal", "seed", "default_rng", "choice", "shuffle", "permutation",
    "isinstance", "hasattr", "getattr", "map", "filter", "any", "all", "next", "iter", "type", "copy", "deepcopy",
    "time", "perf_counter", "sleep", "polyfit", "dot", "norm", "cross", "transpose", "flatten", "ravel", "astype",
    "tolist", "count", "index", "pop", "insert", "remove", "sort", "reverse", "fit", "plot", "show", "savefig",
    "scatter", "figure", "close", "main", "run", "compute", "calculate", "measure", "generate", "make", "build",
    "main", "helper", "result", "results", "check", "test", "verify", "apply", "add", "sub", "mul", "div",
}
_GENERIC_NAME = {
    "exp", "edge", "test", "tests", "verify", "verif", "check", "run", "compare", "curio", "fixed", "final", "new",
    "quick", "simple", "basic", "manual", "total", "trial", "sweep", "scan", "probe", "retry", "again", "fix",
    "falsify", "invariance", "limit", "extreme", "noise", "noisy", "clean", "scale", "scaled", "scaling", "vs",
    "and", "the", "with", "for", "from", "low", "high", "big", "small", "large", "rerun", "repeat", "baseline",
}


def subject_match_on() -> bool:
    return _on("ASTRA_SUBJECT_MATCH")


def _ident_words(text: str) -> List[str]:
    t = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", str(text or ""))
    return [w.lower() for w in re.split(r"[^A-Za-z0-9]+", t) if w]


def _strip_quantities(text: str) -> str:
    out = str(text or "")
    for _label, rx in _QUANTITIES:
        out = rx.sub(" ", out)
    return out


def _called_names(script: str) -> List[str]:
    import ast as _ast
    try:
        tree = _ast.parse(str(script or ""))
    except SyntaxError:
        code = "\n".join(ln.split("#", 1)[0] for ln in str(script or "").splitlines())
        return re.findall(r"([A-Za-z_]\w*)\s*\(", code)
    names = []
    for node in _ast.walk(tree):
        if isinstance(node, _ast.Call):
            f = node.func
            names.append(f.attr if isinstance(f, _ast.Attribute) else getattr(f, "id", "") or "")
    return [n for n in names if n]


def run_subject_terms(name: str, script: str) -> set:
    """The object/system a run works on, from its code: called functions (not measuring or generic ones)
    and its experiment name, as stemmed words."""
    words = []
    for call in _called_names(script):
        if call.lower() in _GENERIC_CALL or quantity_kinds(call.replace("_", " ")):
            continue
        words += _ident_words(call)
    words += _ident_words(re.sub(r"@\w+$", "", str(name or "")))
    out = set()
    for w in words:
        if len(w) < 3 or not w.isalpha() or w in _STOP or w in _GENERIC_NAME or w in _GENERIC_CALL:
            continue
        if quantity_kinds(w):
            continue
        out.add(_stem(w))
    return out


def claim_subject_terms(text: str) -> set:
    """The claim's own words, minus the quantity it states."""
    return {_stem(w) for w in _ident_words(_strip_quantities(text))
            if len(w) >= 3 and w.isalpha() and w not in _STOP}


def subject_match(claim_text: str, name: str, script: str) -> Tuple[bool, str]:
    """(match, why): is the run's object or system what the claim is about?"""
    if not subject_match_on():
        return True, "subject not compared (ASTRA_SUBJECT_MATCH=0)"
    run = run_subject_terms(name, script)
    if not run:
        return False, "its code names no object or system I can compare with the claim's subject, so it stays unbound"
    shared = run & claim_subject_terms(claim_text)
    if shared:
        return True, f"it works on {', '.join(sorted(shared)[:4])}, which the claim is about"
    return False, f"it works on {', '.join(sorted(run)[:4])}, which is not what the claim is about"


def run_matches_claim(claim_text: str, name: str, script: str) -> Tuple[bool, str]:
    """quantity_match on the run's code, then subject_match: both must hold for an automatic pairing."""
    ok, why = quantity_match(claim_text, script_measures(name, script))
    if not ok:
        return ok, why
    sok, swhy = subject_match(claim_text, name, script)
    if not sok:
        return False, swhy
    return True, why + ("" if not subject_match_on() else "; " + swhy)


def _revise_note(workspace: str, name: str, receipt: dict) -> str:
    """My own pre-record review's REVISE on this exact script, or ''.

    Live 05:18 edge_n500: the review said REVISE (box dimension is not a
    whole-number count); the identical script ran again at 05:25, the review
    budget was spent, the run was stored as success and salvage weighted it."""
    try:
        raw = base64.b64decode(receipt["source"]["content_b64"])
    except (KeyError, TypeError, ValueError) as e:
        log.info(f"[SALVAGE] {name}: run source unreadable for the REVISE check ({e})")
        return ""
    shas = {hashlib.sha256(raw).hexdigest(),
            hashlib.sha256(raw.replace(b"\r\n", b"\n")).hexdigest(),
            str((receipt.get("source") or {}).get("sha256") or "")}
    import exp_habits as _eh
    for step in _eh.read_progress(workspace, name):
        reason = str(step.get("reason") or "")
        if (not step.get("passed") and "REVISE" in reason.upper()
                and step.get("script_sha256") in shas):
            return reason
    return ""


# ------------------------------------------------------------------ words
_STOP = {
    "the", "and", "for", "with", "from", "that", "this", "will", "into", "using",
    "when", "what", "how", "does", "under", "over", "than", "then", "each", "are",
    "was", "were", "been", "have", "has", "not", "its", "their", "which", "whether",
    "between", "same", "point", "points", "cloud", "clouds", "generated", "sampled",
    "sampling", "data", "value", "values", "change", "changes", "differ", "difference",
    "significantly", "versus", "order", "orders", "my", "your", "can", "may", "if",
}


def _stem(w: str) -> str:
    """scale/scaled/scales/scaling and curve/curves are one word."""
    if w.endswith("s") and not w.endswith(("ss", "us", "is")) and len(w) > 4:
        w = w[:-1]
    for suf in ("ing", "ed", "e"):
        if w.endswith(suf) and len(w) - len(suf) >= 3:
            return w[: -len(suf)]
    return w


def topic_words(text: str) -> set:
    return {_stem(w) for w in re.findall(r"[a-z][a-z0-9]{2,}", str(text or "").lower())
            if w not in _STOP}


def claim_sha(text: str) -> str:
    return hashlib.sha256(str(text or "").encode("utf-8")).hexdigest()


# --------------------------------------------------- evidence in my history
_OUT = re.compile(r"\[OUTCOME\]:\s*([A-Z_]+)\s*\((success|not-success);[^)]*\):\s*(.*)", re.S)


def evidence_kind(entry: Any) -> str:
    """The kind of REAL result one history entry carries, or ''.

    Real = an experiment that printed measured output, an accepted RECORD /
    VERIFY / CITE, a literature find, or a forge that added a def."""
    text = str(entry or "")
    m = None
    for m in _OUT.finditer(text):
        pass
    if not m or m.group(2) != "success":
        return ""
    label, summary = m.group(1), m.group(3)
    head = text.split("[OUTCOME]:", 1)[0]
    if label == "EXPERIMENT_RAN":
        return label if summary.lstrip().startswith("produced output") else ""
    if label in ("LITERATURE_FOUND", "LITERATURE_CITED", "CLAIM_VERIFIED"):
        return label
    if label == "TOOL_FORGED":
        added = re.search(r"added \[([^\]]*)\]", head)
        if added is None or added.group(1).strip():
            return label
        return ""
    if label == "PAPER_UPDATED":
        up = head.upper()
        if ("SUCCESS: RECORDED" in up or "SUCCESS: VERIFIED" in up
                or "SUCCESS: CITED" in up):
            return label
    return ""


def actions_only_on() -> bool:
    return _on("ASTRA_STAGNATION_ACTIONS")


def action_entries(history, scaffold_tags) -> list:
    """ASTRA_STAGNATION_ACTIONS: only my own action entries, in order.

    Live 2026-10-15 00:47: about two of every three history entries were
    scaffolding the bridge wrote ([META DIRECTIVE], [COGNITIVE STEERING],
    [STATE SNAPSHOT], [MIRROR SELF-MODEL]), so a 10-entry window was ~3 of
    my cycles. The 00:37 FORGE result fell out of it within minutes and the
    project was archived as "no step progress across 10 cycles" after 5.
    An entry is scaffolding when one of the bridge's own tags is in its head."""
    tags = tuple(scaffold_tags or ())
    return [e for e in list(history or [])
            if not any(t in str(e)[:300] for t in tags)]


def last_evidence_age(history, scaffold_tags=None) -> Optional[int]:
    """Entries since my newest real result (0 = the newest entry), or None.
    With scaffold_tags and ASTRA_STAGNATION_ACTIONS on, counted in my own
    action entries only."""
    if scaffold_tags is not None and actions_only_on():
        history = action_entries(history, scaffold_tags)
    entries = list(history or [])
    for age, entry in enumerate(reversed(entries)):
        if evidence_kind(entry):
            return age
    return None


def in_grace(history, window: int, scaffold_tags=None) -> bool:
    """ASTRA_ARCHIVE_GRACE: a real result inside the stagnation window resets
    the no-progress count, so the project is not judged stuck."""
    age = last_evidence_age(history, scaffold_tags)
    return age is not None and age < int(window)


# ------------------------------------------------ roadmap from real events
RESEARCH_VERBS = ("EXPERIMENT", "RECORD", "VERIFY", "CITE", "SEARCH", "FORGE",
                  "HYPOTHESIZE", "DRAFT", "SYNTHESIZE")
_SEARCH_HIT = re.compile(r"^\[(?P<title>[^\]\n]{3,300})\]\s*<(?P<url>https?://[^>\s]+)>:\s*(?P<body>.*)$", re.M)


def _verb(command: str) -> str:
    return str(command or "").split(":", 1)[0].strip().upper()


def real_event(command: str, action_log: str) -> str:
    """The verb of a real result this action produced, else ''."""
    verb = _verb(command)
    text = str(action_log or "")
    up = text.lstrip().upper()
    if verb == "EXPERIMENT":
        if not up.startswith("SUCCESS: EXPERIMENT"):
            return ""
        body = text.split("\n", 1)[1] if "\n" in text else ""
        try:
            from dream_prompts import split_measured_vs_system_output as _smv
            meas, _sys = _smv(body.strip())
            return verb if meas and meas != "(no measurable stdout)" else ""
        except Exception:  # noqa: BLE001
            return verb if re.search(r"\d", body) else ""
    if verb == "RECORD":
        return verb if up.startswith("SUCCESS: RECORDED") else ""
    if verb == "VERIFY":
        return verb if up.startswith("SUCCESS: VERIFIED") else ""
    if verb == "CITE":
        return verb if up.startswith("SUCCESS: CITED") else ""
    if verb == "FORGE":
        if not up.startswith("SUCCESS"):
            return ""
        added = re.search(r"added \[([^\]]*)\]", text)
        return verb if (added is None or added.group(1).strip()) else ""
    if verb == "SEARCH":
        return verb if _SEARCH_HIT.search(text) else ""
    return ""


_STEP_VERB = re.compile(r"^\s*\[\s*\]\s*(?:Step\s*\d+\s*[:.)-]\s*)?\**`?([A-Z_]{4,})\b")


def evidence_tick_index(lines: List[str], open_idx: List[int], command: str,
                        action_log: str) -> Optional[int]:
    """First open roadmap step that names the verb of a real result."""
    verb = real_event(command, action_log)
    if not verb:
        return None
    for i in open_idx:
        m = _STEP_VERB.match(lines[i])
        if m and m.group(1).upper() == verb:
            return i
    return None


def roadmap_grounding(tools_dir: str, claim: Optional[dict] = None,
                      max_tools: int = 2200) -> str:
    """My real research verbs and tool signatures (and the claim, with its
    stored evidence) for the roadmap planner."""
    try:
        from command_model import KNOWN_VERBS
        verbs = [v for v in RESEARCH_VERBS if v in KNOWN_VERBS]
    except Exception:  # noqa: BLE001
        verbs = list(RESEARCH_VERBS)
    try:
        import forge_facts as _ff
        tools = _ff.signature_listing(tools_dir)
    except Exception as e:  # noqa: BLE001
        log.debug(f"[RESEARCH_LOOP] tool signatures unavailable: {e}")
        tools = ""
    parts = ["MY REAL RESEARCH VERBS: " + ", ".join(verbs)]
    if tools:
        parts.append("MY REAL TOOLS (astra_tools, exact signatures):\n" + tools[:max_tools])
    if claim:
        parts.append(f"THE CLAIM THIS PROJECT TESTS: {claim.get('id')} "
                     f"[{claim.get('status')}] {claim.get('text')}")
        ev = [str(r.get("result") or r.get("ref") or "")[:200]
              for r in (claim.get("evidence") or []) if isinstance(r, dict)]
        if ev:
            parts.append("ITS STORED EVIDENCE: " + " || ".join(ev[-4:]))
    text = "\n".join(parts)
    if claim is not None and os.environ.get("ASTRA_CLAIM_CRITERION_DEVIATE", "0").strip() == "1":
        import live_gaps
        extra = live_gaps.criterion_prompt(claim)
        if extra:
            text += "\n" + extra
    return text


def roadmap_prompt(project_title_and_goal: str, grounding: str) -> str:
    return (
        "I just synthesized a new project:\n\n"
        f"  {project_title_and_goal}\n\n"
        f"{grounding}\n\n"
        "Produce a roadmap of 4-6 steps that answers this question with the "
        "verbs and tools listed above and nothing else (no environments, "
        "requirements files, installs or languages I do not have). Every step "
        "starts with ONE of my research verbs, names the real tool it uses, "
        "and is finished by a real result: an EXPERIMENT that prints a "
        "measured number, a RECORD of it on the claim, a VERIFY of the claim, "
        "a SEARCH and CITE of a source, or a FORGE of a tool that is missing.\n\n"
        "Output format EXACTLY this, one step per line, no preamble:\n\n"
        "[ ] Step 1: <VERB> <what, with which real tool>\n"
        "[ ] Step 2: <VERB> ...\n\n"
        "Keep each line under ~100 chars. Begin with `[ ] Step 1:`."
    )


# ------------------------------------------------------------ claim verdict
_NUM = r"(-?\d+(?:\.\d+)?)(?!\s*%|\.\d|\d)"
_RELATIONS = (
    ("approx", re.compile(r"(?:\u2248|~|approximately|about|close to|near(?:ly)?)\s*" + _NUM, re.I)),
    ("gt", re.compile(r"(?:greater than|more than|exceeds?|above|>)\s*" + _NUM, re.I)),
    ("lt", re.compile(r"(?:less than|fewer than|below|<)\s*" + _NUM, re.I)),
    ("eq", re.compile(r"(?:equals?|be equal to|equal to|==|=|remains?|stays?)\s*(?:to\s+)?" + _NUM, re.I)),
)


def stated_relation(claim_text: str) -> Optional[Tuple[str, float]]:
    """The single numeric value my claim commits to, or None (zero or several)."""
    text = re.sub(r"\b[A-Za-z]+-\d+\b", " ", str(claim_text or ""))   # Betti-0 is a name
    found = []
    taken = []
    for kind, rx in _RELATIONS:
        for m in rx.finditer(text):
            if any(a <= m.start() < b for a, b in taken):
                continue
            taken.append((m.start(), m.end()))
            found.append((kind, float(m.group(1))))
    if len(found) != 1:
        return None
    return found[0]


def _relevant(claim_text: str, name: str) -> bool:
    ctoks = topic_words(claim_text) | {w.lower() for w in re.findall(r"[A-Za-z]+(?=-\d)", claim_text)}
    ntoks = {_stem(t) for t in re.split(r"[^a-z0-9]+", str(name).lower()) if len(t) >= 3}
    return bool(ctoks & ntoks)


def judge(claim_text: str, measurements: Dict[str, Any], criterion: Optional[dict] = None) -> Optional[str]:
    """'supported' / 'refuted' when every relevant measured value agrees /
    disagrees with the value my claim states; None when it cannot say."""
    if os.environ.get("ASTRA_CLAIM_CRITERION_DEVIATE", "0").strip() == "1":
        import live_gaps
        _deviate = live_gaps.judge_claim(claim_text, measurements)
        if _deviate is not None:
            return _deviate
    if os.environ.get("ASTRA_CLAIM_CRITERION", "0").strip() == "1":
        import learning_progress as _lp
        _got = _lp.judge_criterion(claim_text, measurements if isinstance(measurements, dict) else {}, criterion)
        if _got is not None:
            return _got
    rel = stated_relation(claim_text)
    if rel is None or not isinstance(measurements, dict):
        return None
    kind, want = rel
    verdicts = []
    for name, got in measurements.items():
        if isinstance(got, bool) or not isinstance(got, (int, float)) or not math.isfinite(got):
            continue
        if not _relevant(claim_text, name):
            continue
        if kind == "eq":
            ok = (got == want) if float(want).is_integer() and float(got).is_integer() \
                else math.isclose(got, want, rel_tol=0.02)
        elif kind == "approx":
            ok = math.isclose(got, want, rel_tol=0.05, abs_tol=1e-9)
        elif kind == "gt":
            ok = got > want
        else:
            ok = got < want
        verdicts.append(ok)
    if not verdicts:
        return None
    if all(verdicts):
        return "supported"
    if not any(verdicts):
        return "refuted"
    return None


def apply_verdict(paper, cid: str, verdict: str, run_id: str, kind_rel, measured) -> bool:
    """Settle a claim through my paper API and keep why on the claim."""
    c = paper.get_claim(cid)
    if c is None or verdict not in ("supported", "refuted"):
        return False
    if not paper.resolve_claim(cid, verdict):
        return False
    meta = c.setdefault("meta", {})
    if isinstance(meta, dict):
        meta["resolved_by"] = {"run_id": run_id, "stated": list(kind_rel) if kind_rel else None,
                               "measured": measured, "ts": time.time()}
    return True


# ------------------------------------------------------------- salvage
_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def _used_run_ids(paper) -> set:
    used = set()
    for c in paper._data.get("claims") or []:
        for row in c.get("evidence") or []:
            if not isinstance(row, dict):
                continue
            prov = row.get("provenance") or {}
            if isinstance(prov, dict) and prov.get("run_id"):
                used.add(str(prov["run_id"]))
            sal = row.get("auto_salvaged") or {}
            if isinstance(sal, dict) and sal.get("run_id"):
                used.add(str(sal["run_id"]))
            used.update(_UUID.findall(str(row.get("ref") or "") + " " + str(row.get("result") or "")))
        # Grain batch: rows the 2026-10-15 evidence correction moved to
        # meta.retracted_evidence stay "used" -- a retracted run must never be
        # salvaged back onto a claim. Only that correction writes this key, so
        # without it this loop is a no-op and behaviour is exactly as before.
        _meta = c.get("meta") if isinstance(c.get("meta"), dict) else {}
        for row in _meta.get("retracted_evidence") or []:
            if not isinstance(row, dict):
                continue
            for _src in (row.get("provenance"), row.get("auto_salvaged")):
                if isinstance(_src, dict) and _src.get("run_id"):
                    used.add(str(_src["run_id"]))
            used.update(_UUID.findall(str(row.get("ref") or "") + " " + str(row.get("result") or "")))
    return used


def _run_measurements(receipt: dict) -> Dict[str, Any]:
    meas = dict(receipt.get("measurements") or {})
    if meas:
        return meas
    try:
        from experiment_receipts import parse_measurements
        meas, _err = parse_measurements(str(receipt.get("stdout") or ""))
    except Exception as e:  # noqa: BLE001
        log.debug(f"[SALVAGE] stdout re-read failed: {e}")
        meas = {}
    return dict(meas or {})


def best_claim(paper, run_text: str, min_shared: int = 3) -> Optional[dict]:
    """The one open claim a run's own words (name, output, measurement names,
    script) cover best. A tie between two different claims is no match; a tie
    between rewordings of one claim goes to the oldest."""
    words = topic_words(run_text.replace("_", " "))
    scored = []
    for c in paper.open_questions():
        cw = topic_words(c.get("text"))
        shared = len(words & cw)
        if cw and shared >= min_shared:
            scored.append((shared / float(len(cw)), shared, c, cw))
    if not scored:
        return None
    scored.sort(key=lambda s: (-s[0], -s[1], _claim_order(s[2])))
    top = scored[0]
    rivals = [s for s in scored[1:] if (s[0], s[1]) == (top[0], top[1])]
    if any(_jaccard(top[3], s[3]) < 0.6 for s in rivals):
        return None
    return top[2]


def salvage(sub, paper_dir: str) -> List[Dict[str, Any]]:
    """ASTRA_ARCHIVE_SALVAGE: attach every successful, unrecorded run of this
    paper to its claim before the paper is archived.

    A run bound to a claim before it ran goes through my RECORD provenance
    (weighted, may settle the claim). An unbound run is attached to the one
    open claim its own output best matches as unweighted evidence marked
    auto-salvaged with its run id (it never moves confidence). No clear match
    = left unbound and returned so it is carried into the next project."""
    from paper import Paper
    from experiment_receipts import validate_execution_receipt, ReceiptError
    runs_dir = os.path.join(paper_dir, "artifacts", "runs")
    if not os.path.isdir(runs_dir):
        return []
    paper = Paper(paper_dir)
    used = _used_run_ids(paper)
    workspace = os.path.dirname(os.path.normpath(paper_dir))
    report, changed = [], False
    rows = []
    for fn in sorted(os.listdir(runs_dir)):
        if not fn.endswith(".json"):
            continue
        try:
            with open(os.path.join(runs_dir, fn), encoding="utf-8") as fh:
                run = json.load(fh)
        except (OSError, ValueError) as e:
            log.debug(f"[SALVAGE] unreadable run {fn}: {e}")
            continue
        if isinstance(run, dict) and run.get("status") == "success":
            rows.append((str(run.get("timestamp") or ""), fn, run))
    for _ts, fn, run in sorted(rows):
        try:
            receipt = validate_execution_receipt(run.get("execution_receipt"))
        except ReceiptError as e:
            log.debug(f"[SALVAGE] {fn}: no valid receipt ({e})")
            continue
        run_id = receipt["run_id"]
        if run_id in used:
            continue
        meas = _run_measurements(receipt)
        if not meas:
            continue
        name = str(run.get("name") or "")
        ref = os.path.relpath(os.path.join(runs_dir, fn), workspace).replace(os.sep, "/")
        result = " ".join(f"{k}={v}" for k, v in meas.items())
        item = {"run_id": run_id, "name": name, "timestamp": run.get("timestamp"),
                "measurements": meas, "claim": "", "verified": False, "verdict": None}
        target = None
        binding = receipt.get("claim_binding") or {}
        if binding:
            c = paper.get_claim(binding.get("claim_id"))
            if c is not None and claim_sha(c.get("text")) == binding.get("claim_sha256"):
                target = c
        neutral = salvage_neutral_on()
        measured_text = " ".join([name] + [str(k) for k in meas])
        try:
            _run_src = base64.b64decode(receipt["source"]["content_b64"]).decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            _run_src = ""
        if neutral and target is not None:
            _qm_ok, _qm_why = quantity_match(target.get("text"), measured_text)
            if _qm_ok and subject_match_on():   # ASTRA_SUBJECT_MATCH
                _qm_ok, _qm_why = subject_match(target.get("text"), name, _run_src)
            if not _qm_ok:
                item["why"] = f"bound to {target.get('id')}, but {_qm_why}"
                log.info(f"[SALVAGE] run {run_id[:8]} '{name}' {meas} not attached to "
                         f"{target.get('id')}: {_qm_why}; carried unbound.")
                report.append(item)
                continue
        prov = None
        if target is not None and sub is not None:
            try:
                prov = sub._experiment_record_provenance(result, target, ref)
            except Exception as e:  # noqa: BLE001
                log.info(f"[SALVAGE] run {run_id[:8]} bound to {target.get('id')} but not "
                         f"recordable as measured evidence: {e}")
                prov = None
        if target is None:
            try:
                source = base64.b64decode(receipt["source"]["content_b64"]).decode("utf-8", "replace")
            except Exception:  # noqa: BLE001
                source = ""
            target = best_claim(paper, " ".join(
                [name, str(receipt.get("stdout") or ""), " ".join(meas), source]))
            if neutral and target is not None:
                _qm_ok, _qm_why = quantity_match(target.get("text"), measured_text)
                if _qm_ok and subject_match_on():   # ASTRA_SUBJECT_MATCH
                    _qm_ok, _qm_why = subject_match(target.get("text"), name, _run_src)
                if not _qm_ok:
                    item["why"] = f"closest claim {target.get('id')}, but {_qm_why}"
                    target = None
        if target is None:
            report.append(item)
            continue
        cid = str(target.get("id"))
        item["claim"] = cid
        if prov and prov.get("verification") == "execution_receipt":
            verdict = judge(target.get("text"), prov.get("measurements") or meas) if resolve_on() else None
            weight = sub._source_weight("experiment") if hasattr(sub, "_source_weight") else 0.8
            if neutral:
                _rv = _revise_note(workspace, name, receipt)
                if _rv:
                    item["neutral"] = ("my own pre-record review said REVISE on this exact "
                                       "script: " + _rv[:200])
                    verdict = None
                elif verdict is None:
                    item["neutral"] = ("no verdict: the measured value does not answer the "
                                       "value my claim states")
                if item.get("neutral"):
                    weight = 0.0
                    log.info(f"[SALVAGE] run {run_id[:8]} '{name}' -> {cid} with zero weight "
                             f"(neutral): {item['neutral'][:160]}")
            paper.attach_evidence(cid, "experiment", ref=result[:60], result=result, trust=weight,
                                  supports=(verdict != "refuted"), provenance=prov)
            item["verified"] = True
            if verdict:
                apply_verdict(paper, cid, verdict, run_id, stated_relation(target.get("text")),
                              prov.get("measurements") or meas)
                item["verdict"] = verdict
        else:
            text = (f"auto-salvaged at archive from run {run_id} ('{name}', "
                    f"{run.get('timestamp')}); the run was not bound to this claim "
                    f"before it ran, so it carries no weight: {result}")
            paper.attach_evidence(cid, "experiment", ref=f"run {run_id}", result=text)
        rows_c = paper.get_claim(cid).get("evidence") or []
        if rows_c:
            rows_c[-1]["auto_salvaged"] = {"run_id": run_id, "artifact_ref": ref,
                                          "bound_before_run": bool(binding), "ts": time.time()}
            if item.get("neutral"):
                rows_c[-1]["auto_salvaged"]["neutral"] = item["neutral"]
        used.add(run_id)
        changed = True
        report.append(item)
    if changed:
        paper.save()
    return report


# ------------------------------------------------------- next from claims
STATE_FILE = "research_loop_state.json"


def _state_path(workspace: str) -> str:
    return os.path.join(workspace, STATE_FILE)


def _load_state(workspace: str) -> dict:
    path = _state_path(workspace)
    if not os.path.isfile(path):
        return {"claims": {}}
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict) or not isinstance(data.get("claims"), dict):
        raise ValueError("research_loop_state.json is not a claims book")
    return data


def _save_state(workspace: str, data: dict) -> None:
    path = _state_path(workspace)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def _tool_words(tools_dir: str) -> set:
    words = set()
    try:
        import forge_facts as _ff
        for m in _ff.tool_modules(tools_dir):
            words |= {_stem(t) for t in re.split(r"[^a-z0-9]+", m.lower()) if len(t) >= 3}
            for fn in _ff.module_defs(tools_dir, m):
                words |= {_stem(t) for t in re.split(r"[^a-z0-9]+", fn.lower()) if len(t) >= 3}
    except Exception as e:  # noqa: BLE001
        log.debug(f"[NEXT_CLAIM] tool words unavailable: {e}")
    return words - _STOP - {"get", "set", "run", "make", "compute", "calc", "save", "load", "gen"}


def _jaccard(a: set, b: set) -> float:
    return len(a & b) / float(len(a | b)) if (a or b) else 0.0


def _claim_order(c: dict) -> Tuple[float, int]:
    m = re.match(r"[Cc](\d+)$", str(c.get("id") or ""))
    return (float(c.get("ts") or 0.0), int(m.group(1)) if m else 10 ** 6)


def pick_claim(paper_dir: str, tools_dir: str, workspace: str,
               max_tries: int = 2) -> Optional[Dict[str, Any]]:
    """My oldest open claim that a real tool of mine can test.

    Rewordings of an older open claim are represented by the older one. A
    claim I already started twice without gaining evidence steps aside so the
    pick cannot become its own circle."""
    from paper import Paper
    paper = Paper(paper_dir)
    tools = _tool_words(tools_dir)
    state = _load_state(workspace)
    seen: List[set] = []
    for c in sorted(paper.open_questions(), key=_claim_order):
        words = topic_words(c.get("text"))
        if not words:
            continue
        if any(_jaccard(words, s) >= 0.6 for s in seen):
            continue
        seen.append(words)
        hits = sorted(words & tools)
        if not hits:
            continue
        if claim_hygiene_on():
            # ASTRA_CLAIM_EVIDENCE_HYGIENE: tries per claim id, and only good
            # evidence counts as "new evidence since my last try". Live
            # 08:08: a salvage that filed box_dim=-0.3 under C10 made C10 look
            # like it had new evidence and it was picked again at 08:08:51.
            rec = _tries_record(state, c)
            n_ev = len(good_evidence(c))
        else:
            rec = state["claims"].get(claim_sha(c.get("text")), {})
            n_ev = len(c.get("evidence") or [])
        if int(rec.get("tries", 0)) >= max_tries and int(rec.get("evidence_at_last", -1)) >= n_ev:
            continue
        return {"claim": c, "tools": hits}
    return None


def note_pick(workspace: str, claim: dict) -> None:
    state = _load_state(workspace)
    if claim_hygiene_on() and str(claim.get("id") or ""):
        key = claim_id_key(claim)
        rec = dict(_tries_record(state, claim)) or {"id": claim.get("id"), "tries": 0}
        rec["tries"] = int(rec.get("tries", 0)) + 1
        rec["evidence_at_last"] = len(good_evidence(claim))
        rec["last"] = time.time()
        rec["id"] = claim.get("id")
        rec["text_sha256"] = claim_sha(claim.get("text"))
        state["claims"][key] = rec
        _save_state(workspace, state)
        return
    key = claim_sha(claim.get("text"))
    rec = state["claims"].get(key) or {"id": claim.get("id"), "tries": 0}
    rec["tries"] = int(rec.get("tries", 0)) + 1
    rec["evidence_at_last"] = len(claim.get("evidence") or [])
    rec["last"] = time.time()
    rec["id"] = claim.get("id")
    state["claims"][key] = rec
    _save_state(workspace, state)


def match_open_claim(paper_dir: str, question: str,
                     min_shared: int = 4, min_cover: float = 0.5) -> Optional[dict]:
    """ASTRA_REPEAT_AS_CONTINUE: the open claim my new question restates."""
    from paper import Paper
    q = topic_words(question)
    if len(q) < min_shared:
        return None
    best, best_key = None, None
    for c in Paper(paper_dir).open_questions():
        w = topic_words(c.get("text"))
        shared = len(q & w)
        if not w or shared < min_shared:
            continue
        cover = shared / float(min(len(q), len(w)))
        if cover < min_cover:
            continue
        key = (cover, shared, -_claim_order(c)[0], -_claim_order(c)[1])
        if best_key is None or key > best_key:
            best, best_key = c, key
    return best


def project_claim(paper, project: dict) -> Optional[dict]:
    """The still-open claim my project continues (text unchanged), or None."""
    cid = str((project or {}).get("claim_id") or "")
    if not cid:
        return None
    c = paper.get_claim(cid)
    if c is None or str(c.get("id")).upper() != cid.upper():
        return None
    if claim_sha(c.get("text")) != str(project.get("claim_sha256") or ""):
        return None
    from paper import OPEN_STATUSES
    return c if c.get("status") in OPEN_STATUSES else None


# ------------------------------------------------------------ auto cite
def search_hits(text: str) -> List[Dict[str, str]]:
    return [{"title": m.group("title").strip(), "url": m.group("url").strip(),
             "body": m.group("body").strip()} for m in _SEARCH_HIT.finditer(str(text or ""))]


def auto_cite(paper, result: str, query: str) -> List[str]:
    """ASTRA_AUTO_CITE: each SEARCH hit about my query becomes a reference
    (title <url>, both from the hit). Returns the sources newly added."""
    if os.environ.get("ASTRA_FILE_RESEARCH_FETCH", "0").strip() == "1":
        import live_gaps
        _fetched = live_gaps.research_fetch(str(query or ""))
        if _fetched is not None:
            result = str(result or "") + "\n" + str(_fetched.get("fact") or _fetched)
    q = topic_words(query)
    added = []
    for hit in search_hits(result):
        words = topic_words(hit["title"] + " " + hit["body"])
        shared = len(q & words)
        if not q or shared < min(2, len(q)):
            continue
        source = f"{hit['title']} <{hit['url']}>"
        before = len(paper._refs)
        paper.add_reference(source, "web")
        if len(paper._refs) > before:
            added.append(source)
    return added


# =====================================================================
# Grain batch 2026-10-15 (Wren, approved by Jasper on the voice call).
# Every switch: default 1, 0 = the caller keeps its exact old behaviour.
# =====================================================================

def progress_unified_on() -> bool:
    return _on("ASTRA_PROGRESS_UNIFIED")


def clock_prompt_on() -> bool:
    return _on("ASTRA_PROGRESS_CLOCK_PROMPT")


def history_summarise_on() -> bool:
    return _on("ASTRA_HISTORY_SUMMARISE")


def claim_hygiene_on() -> bool:
    return _on("ASTRA_CLAIM_EVIDENCE_HYGIENE")


# Lines the system writes into my project history. They are not my actions.
# The bridge's own _SCAFFOLD_TAGS (omega_bridge.py:67) plus the seven the
# grain audit found missing, plus the close / reground / summary markers.
EXTRA_SCAFFOLD_TAGS = ("[REJECTED]", "[PARSE ERROR]", "[LOOP ESCALATE]", "[FORGE TARGET]",
                       "[SIMPLIFY TARGET]", "[CODE_BUG_DETECTED]", "[IDENTICAL_FAIL_REFUSE]",
                       "[PROJECT COMPLETE]", "[REGROUND]", "[HISTORY SUMMARY]")


def full_scaffold_tags(base_tags=()) -> tuple:
    return tuple(dict.fromkeys(tuple(base_tags or ()) + EXTRA_SCAFFOLD_TAGS))


_ENTRY = re.compile(r"^Step\s+\d+\s+\[([^\]\n]*)\]:\s*(.*)$", re.S)


def entry_parts(entry: Any) -> Tuple[str, str, str]:
    """(verb, command, action_log) of one history entry
    'Step N [VERB]: <command> -> <action log>\n[OUTCOME]: ...'."""
    text = str(entry or "")
    m = _ENTRY.match(text)
    if not m:
        return "", "", ""
    body = m.group(2)
    cmd, _, rest = body.partition(" -> ")
    log_text = rest.split("\n[OUTCOME]:", 1)[0] if rest else ""
    return m.group(1).strip().upper(), cmd.strip(), log_text


def real_result(command: str, action_log: str, outcome_line: str = "") -> str:
    """THE definition of a real result (ASTRA_PROGRESS_UNIFIED). '' = none.

    Union of the two definitions that disagreed: the verb test dream used for
    roadmap ticks and loop pins (real_event) and the outcome-label test grace
    used (evidence_kind). Live 14:45 a 'SUCCESS: verified C9' VERIFY was a
    real result to dream and not to grace (its label was COMMAND_SUCCEEDED),
    so grace counted 10 actions past it and the project closed at 14:55."""
    kind = real_event(command, action_log)
    if kind:
        return kind
    if outcome_line:
        return evidence_kind(f"{action_log}\n[OUTCOME]: {outcome_line}")
    return evidence_kind(action_log)


def real_result_entry(entry: Any) -> str:
    verb, cmd, log_text = entry_parts(entry)
    if not verb:
        return ""
    kind = real_event(cmd, log_text)
    return kind or evidence_kind(entry)


def _result_head(entry: Any) -> str:
    return str(entry_parts(entry)[2] or "").strip()[:160]


def real_progress(command: str, action_log: str, outcome_line: str = "",
                  history=()) -> str:
    """Step increment: a real result that is not a repeat of one already in
    my last 6 history entries (same rule as dream's LOOP_PIN)."""
    kind = real_result(command, action_log, outcome_line)
    if not kind:
        return ""
    head = str(action_log or "").strip()[:160]
    if head and any(head in str(h) for h in list(history or [])[-6:]):
        return ""
    return kind


def clock(history, base_tags=()) -> Dict[str, Any]:
    """My progress clock: my own action entries since my newest real result.

    A real result whose output head repeats an earlier entry's is not new
    (so an endlessly repeated VERIFY cannot hold a project open forever)."""
    acts = action_entries(history, full_scaffold_tags(base_tags))
    since, kind, last = len(acts), "", None
    seen = []
    newest_idx = None
    for i, e in enumerate(acts):
        k = real_result_entry(e)
        head = _result_head(e)
        if k and not (head and head in seen):
            newest_idx, kind, last = i, k, e
        if head:
            seen.append(head)
    if newest_idx is not None:
        since = len(acts) - 1 - newest_idx
    return {"since": since, "actions": len(acts), "kind": kind,
            "last": str(last)[:200] if last is not None else ""}


def unified_stagnant(history, window: int, base_tags=()) -> bool:
    """Close rule: `window` of my own actions since my last real result."""
    c = clock(history, base_tags)
    return c["actions"] >= int(window) and c["since"] >= int(window)


def unified_stuck(history, base_tags=(), need: int = 4) -> bool:
    """The bridge's stuck signal (BREAK_LOOP sensor): `need` of my actions in
    a row without a real result."""
    c = clock(history, base_tags)
    return c["actions"] >= need and c["since"] >= need


def unified_in_grace(history, window: int, base_tags=()) -> bool:
    c = clock(history, base_tags)
    return c["kind"] != "" and c["since"] < int(window)


def action_count(history, base_tags=()) -> int:
    return len(action_entries(history, full_scaffold_tags(base_tags)))


def progress_key(history, base_tags=()) -> str:
    """Identity of my newest real result, for streak counters that used to key
    on project.step (obligation escape)."""
    c = clock(history, base_tags)
    return hashlib.sha256(c["last"].encode("utf-8", "replace")).hexdigest()[:16] if c["kind"] else ""


def clock_line(history, window: int, base_tags=()) -> str:
    c = clock(history, base_tags)
    since = min(c["since"], int(window))
    tail = (f" My last real result: {c['kind']}." if c["kind"]
            else " No real result in this project yet.")
    return (f"Progress clock: {since} of {int(window)} of my actions since my last real "
            f"result; ASK/READ/CONTINUITY don't count. At {int(window)} this project "
            f"closes.{tail}")


def summarise_history(history, base_tags=(), keep_tail: int = 3, step: Any = None) -> Tuple[list, Dict[str, Any]]:
    """ASTRA_HISTORY_SUMMARISE: instead of cutting history to its tail, keep
    one summary line, every entry that carries a real result (real_result,
    verbatim, in order) and the last `keep_tail` entries.
    Returns (new_history_prefix, report) -- the report feeds the timeline
    moment the caller writes BEFORE saving."""
    hist = list(history or [])
    tail = hist[-keep_tail:] if keep_tail > 0 else []
    head = hist[:len(hist) - len(tail)]
    tags = full_scaffold_tags(base_tags)
    kept, dropped_actions, dropped_scaf, verbs = [], 0, 0, {}
    for e in head:
        t = str(e)
        if t.startswith("[HISTORY SUMMARY]"):
            kept.append(e)                       # an earlier summary is kept as is
            continue
        if any(tag in t[:300] for tag in tags):
            dropped_scaf += 1
            continue
        if real_result_entry(e):
            kept.append(e)
            continue
        dropped_actions += 1
        v = entry_parts(e)[0] or "?"
        verbs[v] = verbs.get(v, 0) + 1
    report = {"folded_actions": dropped_actions, "folded_scaffolding": dropped_scaf,
              "kept_results": len([k for k in kept if not str(k).startswith("[HISTORY SUMMARY]")]),
              "verbs": verbs, "kept_tail": len(tail)}
    if dropped_actions or dropped_scaf:
        vtxt = ", ".join(f"{k} x{n}" for k, n in sorted(verbs.items(), key=lambda kv: -kv[1])[:8])
        summary = (f"[HISTORY SUMMARY] {dropped_actions} earlier action(s) of mine"
                   + (f" ({vtxt})" if vtxt else "")
                   + f" and {dropped_scaf} system line(s) folded here; my real results are "
                   f"kept verbatim below and the folded lines are in my timeline.")
        return [summary] + kept + tail, report
    return kept + tail, report


# ---------------------------------------------------- claim evidence hygiene
def bad_evidence_reason(row: Any) -> str:
    """Why an evidence row must not count, or ''."""
    if not isinstance(row, dict):
        return ""
    if isinstance(row.get("integrity_correction"), dict):
        return "integrity correction: " + str(row["integrity_correction"].get("why") or "")[:160]
    run_id = ""
    for src in (row.get("provenance"), row.get("auto_salvaged")):
        if isinstance(src, dict) and src.get("run_id"):
            run_id = str(src["run_id"])
            break
    meas = (row.get("provenance") or {}).get("measurements") if isinstance(row.get("provenance"), dict) else None
    try:
        import timeline as _tl_h
        why = _tl_h.hygiene_reason(run_id=run_id or None, measurements=meas if isinstance(meas, dict) else None,
                                   numbers=[str(row.get("result") or "")], name=str(row.get("ref") or ""))
    except Exception as e:  # noqa: BLE001
        log.debug(f"[CLAIM_HYGIENE] timeline hygiene unavailable: {e}")
        why = None
    return str(why or "")


def good_evidence(claim: dict) -> list:
    return [r for r in (claim.get("evidence") or []) if not bad_evidence_reason(r)]


def claim_id_key(claim: dict) -> str:
    return "id:" + str(claim.get("id") or "").upper()


def _tries_record(state: dict, claim: dict) -> dict:
    """Tries per claim id; the old per-text-hash record is read once as the
    starting point so no earlier try is forgotten."""
    books = state.get("claims") or {}
    rec = books.get(claim_id_key(claim))
    if isinstance(rec, dict):
        return rec
    old = books.get(claim_sha(claim.get("text")))
    if isinstance(old, dict):
        return old
    cid = str(claim.get("id") or "").upper()
    for v in books.values():
        if isinstance(v, dict) and str(v.get("id") or "").upper() == cid and cid:
            return v
    return {}
