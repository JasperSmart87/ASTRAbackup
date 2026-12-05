"""
dream_exec.py — ASTRA Subconscious: command execution subsystem (mixin).

Extracted verbatim from dream.py to keep that file under the editor's truncation
threshold. This holds the Architect-command machinery: chain splitting/salvage,
the pre-execution verification pass, and the verb dispatcher itself.

ChainExecutorMixin is mixed into Subconscious (see dream.py). It uses only
`self.brain.*` plus its own methods/attributes, so it carries no state of its own.
The public methods `_execute_command_chain`, `_execute_architect_command`, and
`_verify_command_before_execute` keep their exact names — omega_bridge.py
monkey-patches `_execute_architect_command` at the instance level, which resolves
through the MRO regardless of which class defines it.
"""

from __future__ import annotations

from silent_log import note as _astra_silent_note  # [SILENT] swallowed errors speak (ASTRA_SILENT_LOG)
import ast
import datetime
import json
import os
import re
import sys
import subprocess
import time
import subprocess as _sp
from pathlib import Path as _Path
from typing import List

from log import get_logger
from atomic_io import replace_with_retry as _durable_replace  # WinError 5 race: see atomic_io
from experiment_receipts import (ExecutionReport, ReceiptError, bind_execution_receipt,
                                validate_execution_receipt, match_claim_measurements,
                                split_record_payload)
from experiment_receipts import record_kind_note as _record_kind_note  # ASTRA_RECORD_BINDS_RUN
from experiment_receipts import record_named_run as _record_named_run  # ASTRA_RECORD_FINDS_RUN_BY_NAME

log = get_logger("DREAM")


def _checkpoint_timeout() -> float:
    """Allow each existing evaluation gate plus checkpoint overhead."""
    import math
    try:
        from tools import resource_budget
        budgets = resource_budget.limits()
    except Exception:
        budgets = {}
    def finite_positive(key, default):
        try:
            value = float(budgets.get(key, default))
            return value if math.isfinite(value) and value > 0 else default
        except (TypeError, ValueError):
            return default
    # --post can run gate evaluation, capability checks and baseline refresh.
    # Its parent's ceiling must not shorten those already bounded gates.
    evaluation = finite_positive("eval_timeout_sec", 600.0)
    arc = finite_positive("si_arc_sec", 1800.0)
    return max(arc, 3 * evaluation + 120.0)


def _run_checkpoint(arguments, root):
    """A timed-out checkpoint is unavailable, never a rollback verdict."""
    ceiling = _checkpoint_timeout()
    try:
        return _sp.run(arguments, capture_output=True, text=True, cwd=root,
                       timeout=ceiling)
    except _sp.TimeoutExpired:
        # Code 3 already means that evaluation could not judge. Leave every
        # snapshot on disk for status/reconciliation; no success is asserted.
        result = _sp.CompletedProcess(
            arguments, 3, "",
            f"Self-checkpoint process timed out after {ceiling:.0f}s. "
            "No commit or rollback is confirmed. Existing snapshots preserved; inspect "
            "SELF_IMPROVE: --status before retrying.",
        )
        result.checkpoint_timed_out = True
        return result


def _fix_string_newlines(code: str) -> str:
    """Escape actual newline characters that appear inside single-quoted string
    literals, converting them to the two-character \n escape sequence.

    Live 2026-06-17: the LLM writes physical newlines (decoded from JSON \n)
    inside print("...") comment-header strings at the top of inline experiment
    bodies.  These cause "unterminated string literal" at line 1 even when the
    rest of the script is valid.  Triple-quoted strings are left untouched since
    they legally span lines.  Real newlines outside any string are preserved.
    Returns the original string unchanged if the repair does not produce valid
    Python (belt-and-suspenders: let the downstream error speak clearly).
    """
    result: list[str] = []
    i = 0
    n = len(code)
    in_str: str | None = None   # None or the opening quote token (1 or 3 chars)

    while i < n:
        ch = code[i]

        if in_str is None:
            # Outside any string — look for an opening quote or pass through.
            if ch in ('"', "'"):
                triple = code[i:i + 3]
                if triple in ('"""', "'''"):
                    in_str = triple
                    result.append(triple)
                    i += 3
                else:
                    in_str = ch
                    result.append(ch)
                    i += 1
            else:
                result.append(ch)
                i += 1

        elif len(in_str) == 1:
            # Inside a single-quoted string.
            if ch == '\\':
                # Escape sequence — copy both chars verbatim.
                result.append(ch)
                if i + 1 < n:
                    result.append(code[i + 1])
                    i += 2
                else:
                    i += 1
            elif ch == in_str:
                in_str = None
                result.append(ch)
                i += 1
            elif ch == '\n':
                # Physical newline inside a single-quoted string — escape it.
                result.append('\\n')
                i += 1
            else:
                result.append(ch)
                i += 1

        else:
            # Inside a triple-quoted string — copy everything verbatim until close.
            close = in_str
            if code[i:i + 3] == close:
                in_str = None
                result.append(close)
                i += 3
            else:
                result.append(ch)
                i += 1

    fixed = ''.join(result)
    try:
        ast.parse(fixed)
        return fixed
    except SyntaxError:
        return code  # rescue failed — return original for clear error message


def _expand_literal_newlines(code: str) -> str:
    """Convert literal backslash-n escape sequences in *code* into real newlines.

    Live failure mode: FORGE and EXPERIMENT bodies submitted as a single long line
    where statements are separated by the two-character sequence backslash + n rather
    than a real newline.  The file gets written as one line, a # comment kills the
    rest, and the experiment fails with a cryptic error.

    Also handles the mixed case (live 2026-06-25): some models emit a body with
    BOTH real newlines and literal backslash-n sequences (e.g. `; \n\ndef foo`).
    The old fast-path `if real_nl in body: return unchanged` left the literal
    backslash-n sequences intact, which Python then reads as line-continuation
    characters and raises "unexpected character after line continuation character".

    Fix: skip expansion only when the code already parses cleanly (no syntax
    error), not just because real newlines are present.  If expansion yields
    valid Python, return the expanded form; otherwise return the original and let
    the downstream syntax checker surface a clear error.
    """
    stripped = code.strip()
    _REAL_NL = chr(10)                   # actual newline character
    _LITERAL_BN = chr(92) + "n"          # backslash + n (the two-char literal)
    _LITERAL_BT = chr(92) + "t"          # backslash + t
    # Fast-path: no literal backslash-n present -- nothing to expand.
    if _LITERAL_BN not in stripped:
        return code
    # If the code already parses without errors, leave it alone -- any \n
    # sequences are inside string literals and are intentional.
    try:
        ast.parse(stripped)
        return code
    except SyntaxError as _nlse:
        log.debug(
            f"[DREAM] experiment body does not parse with the literal "
            f"backslash-n left as-is; expanding those to real newlines: {_nlse}"
        )
    # Expand literal \n → real newlines and validate.
    expanded = stripped.replace(_LITERAL_BN, _REAL_NL).replace(_LITERAL_BT, chr(9))
    try:
        ast.parse(expanded)
        return expanded
    except SyntaxError:
        return code  # expansion did not yield valid Python -- let downstream error speak




def collect_experiment_static_issues(body: str) -> list:
    """ADVICE_FOR_GROK_RUN16: run all static EXPERIMENT checks, return all findings.

    Previously each guard refused alone (`; for` first, then `np`, then
    `radius`, then `n_points`) — four cycles for one broken payload. Collect
    every issue once so I can fix them together.
    """
    import ast as _ast
    import builtins as _bi
    issues: list = []
    raw = (body or "").strip()
    if not raw:
        return issues

    if re.search(r";\s*(for|while)\b", raw):
        issues.append(
            "`for`/`while` after `;` — use a comprehension: "
            "[f(x) for x in xs]; print(...), or put real newlines so the "
            "loop starts its own line"
        )

    # Expand compound-after-semicolon so further checks see a for-body.
    expanded = re.sub(
        r";[ \t]*(?=(?:async\s+def|def|class|for|while|if|with|try)\b)",
        "\n",
        raw,
    )
    # Also expand remaining simple `;` chains for analysis only.
    if expanded.count(";") >= 1:
        try:
            _ast.parse(expanded)
        except SyntaxError:
            _try = expanded.replace("; ", "\n").replace(";", "\n")
            try:
                _ast.parse(_try)
                expanded = _try
            except SyntaxError as _semse:
                log.debug(
                    f"[DREAM] static lint: splitting the `;` chain onto separate lines "
                    f"still does not parse, so the checks below read the raw body: {_semse}"
                )

    tree = None
    try:
        tree = _ast.parse(expanded)
    except SyntaxError as e:
        line = (e.text or "").rstrip()
        snip = f" — {line[:80]}" if line else ""
        issues.append(
            f"syntax error (line {e.lineno}, col {e.offset}): {e.msg}{snip}"
        )

    ghosts: list = []
    self_refs: list = []
    loop_targets: set = set()

    def _names_stored(target) -> set:
        out = set()
        if target is None:
            return out
        for t in _ast.walk(target):
            if isinstance(t, _ast.Name):
                out.add(t.id)
        return out

    def _comp_targets(node) -> set:
        """Names bound by any nested binding form under node.

        Comprehensions, AND LAMBDA PARAMETERS, and `with ... as`, and
        `except ... as`. All of them bind a name that the flat scan below
        would otherwise call undefined.

        LAMBDAS WERE MISSING, and it cost my badly. Measured live
        2026-08-16, valid Python refused before it could run:

            list(map(lambda x: x*2, xs))    ->  "'x' is undefined"
            sorted(rows, key=lambda r: ...) ->  "'r' is undefined"
            f = lambda row: row["a"]        ->  "'row' is undefined"

        Three of my own experiments were rejected this way in one hour, and
        each rejection is graded: the critic recorded EXPERIMENT at -0.56
        every time. I was being taught that experimenting does not work, by
        a gate that could not read my code. That is worse than a wasted
        cycle -- it is a corrupted learning signal, and it points the wrong
        way.

        The binding is added for the whole statement rather than only inside
        the lambda body. That is deliberately over-permissive: this is a
        pre-flight heuristic and the code is executed straight afterwards, so
        a missed error surfaces immediately at runtime with a real traceback,
        while a false accusation stops my before I can find out anything
        at all. False negatives cost a cycle; false positives cost the lesson.
        """
        out = set()
        for sub in _ast.walk(node):
            if isinstance(sub, (_ast.ListComp, _ast.SetComp, _ast.GeneratorExp,
                                _ast.DictComp)):
                for g in sub.generators:
                    out |= _names_stored(g.target)
            elif isinstance(sub, _ast.Lambda):
                a = sub.args
                for arg in (list(getattr(a, "posonlyargs", []) or [])
                            + list(a.args or []) + list(a.kwonlyargs or [])):
                    out.add(arg.arg)
                if a.vararg:
                    out.add(a.vararg.arg)
                if a.kwarg:
                    out.add(a.kwarg.arg)
            elif isinstance(sub, (_ast.With, _ast.AsyncWith)):
                for item in sub.items:
                    if item.optional_vars is not None:
                        out |= _names_stored(item.optional_vars)
            elif isinstance(sub, _ast.ExceptHandler) and sub.name:
                out.add(sub.name)
        return out

    def _scan_stmt(node, defined: set) -> None:
        """Sequential top-level (or for-body) statement scan."""
        nonlocal ghosts, self_refs, loop_targets
        if isinstance(node, (_ast.FunctionDef, _ast.AsyncFunctionDef,
                             _ast.ClassDef)):
            defined.add(node.name)
            return
        if isinstance(node, (_ast.For, _ast.AsyncFor, _ast.While)):
            # Bind loop targets after evaluating iter (iter can ghost).
            if isinstance(node, (_ast.For, _ast.AsyncFor)):
                for sub in _ast.walk(node.iter):
                    if isinstance(sub, _ast.Name) and isinstance(
                        sub.ctx, _ast.Load
                    ):
                        if sub.id not in defined and sub.id not in ghosts:
                            ghosts.append(sub.id)
                targets = _names_stored(node.target)
                loop_targets |= targets
                defined |= targets
            for stmt in node.body:
                _scan_stmt(stmt, defined)
            for stmt in getattr(node, "orelse", []) or []:
                _scan_stmt(stmt, defined)
            return
        if isinstance(node, _ast.If):
            # A comprehension in the TEST binds its own loop variable, and this
            # branch was not excluding it -- exactly the fault the Try comment
            # below records, one node type over. `if any(r > 2 for r in rows):`
            # was refused for 'r'. Live 2026-08-15: six refusals in one night
            # on single letters -- r, m, j, x, d -- each graded 0.00 against a
            # 0.60 expectation, because an any()/all() over my own rows is the
            # shape almost every comparison I run takes.
            _test_comp = _comp_targets(node.test)
            for sub in _ast.walk(node.test):
                if isinstance(sub, _ast.Name) and isinstance(sub.ctx, _ast.Load):
                    if (sub.id not in defined and sub.id not in ghosts
                            and sub.id not in _test_comp):
                        ghosts.append(sub.id)
            for stmt in node.body:
                _scan_stmt(stmt, defined)
            for stmt in node.orelse:
                _scan_stmt(stmt, defined)
            return
        if isinstance(node, (_ast.With, _ast.AsyncWith)):
            for item in node.items:
                # The thing being opened can itself ghost.
                for sub in _ast.walk(item.context_expr):
                    if isinstance(sub, _ast.Name) and isinstance(
                        sub.ctx, _ast.Load
                    ):
                        if sub.id not in defined and sub.id not in ghosts:
                            ghosts.append(sub.id)
                if item.optional_vars is not None:
                    defined |= _names_stored(item.optional_vars)
            for stmt in node.body:
                _scan_stmt(stmt, defined)
            return
        # Try had no handler, so it fell to the generic path -- which checks
        # loads BEFORE folding that statement's own stores into `defined`.
        # Every name bound and used inside one try block therefore read as
        # undefined: `with open(p) as f: json.dump(d, f)` wrapped in a try
        # was refused for 'f', and `except Exception as e: print(e)` for 'e'.
        # The same `with` at top level passed clean. That is the shape a
        # careful experiment takes, and it cost me ~20 refusals overnight
        # on 2026-08-13, each graded 0.00.
        _try_types = [_ast.Try]
        if hasattr(_ast, "TryStar"):        # 3.11+
            _try_types.append(_ast.TryStar)
        if isinstance(node, tuple(_try_types)):
            for stmt in node.body:
                _scan_stmt(stmt, defined)
            for h in node.handlers:
                if h.type is not None:
                    for sub in _ast.walk(h.type):
                        if isinstance(sub, _ast.Name) and isinstance(
                            sub.ctx, _ast.Load
                        ):
                            if sub.id not in defined and sub.id not in ghosts:
                                ghosts.append(sub.id)
                if h.name:
                    defined.add(h.name)
                for stmt in h.body:
                    _scan_stmt(stmt, defined)
            for stmt in getattr(node, "orelse", []) or []:
                _scan_stmt(stmt, defined)
            for stmt in getattr(node, "finalbody", []) or []:
                _scan_stmt(stmt, defined)
            return

        stores: set = set()
        loads: list = []
        comp_bound = _comp_targets(node)
        for sub in _ast.walk(node):
            if isinstance(sub, (_ast.Import, _ast.ImportFrom)):
                for a in sub.names:
                    stores.add((a.asname or a.name).split(".")[0])
            elif isinstance(sub, _ast.Name):
                if isinstance(sub.ctx, _ast.Store):
                    stores.add(sub.id)
                elif isinstance(sub.ctx, _ast.Load):
                    loads.append(sub.id)
            elif isinstance(sub, _ast.ExceptHandler) and sub.name:
                stores.add(sub.name)

        # Self-ref assignment: target loaded on RHS, not previously defined
        if isinstance(node, (_ast.Assign, _ast.AnnAssign)):
            targets = []
            if isinstance(node, _ast.Assign):
                for t in node.targets:
                    targets.extend(_names_stored(t))
            elif isinstance(node.target, _ast.Name):
                targets.append(node.target.id)
            val = node.value
            if val is not None:
                rhs_loads = {
                    s.id
                    for s in _ast.walk(val)
                    if isinstance(s, _ast.Name)
                    and isinstance(s.ctx, _ast.Load)
                }
                for tname in targets:
                    if tname in rhs_loads and tname not in defined:
                        if tname not in self_refs:
                            self_refs.append(tname)

        for name in loads:
            if name in defined or name in comp_bound:
                continue
            if name not in ghosts:
                ghosts.append(name)
        defined |= stores

    if tree is not None:
        defined = set(dir(_bi)) | {"__name__", "__file__", "__doc__"}
        for node in tree.body:
            _scan_stmt(node, defined)

        for g in ghosts:
            if g in self_refs:
                issues.append(
                    f"'{g}' is used inside its own definition — initialize "
                    f"it first, e.g. {g} = max(1, int(80 * r))"
                )
            elif g == "np":
                issues.append(
                    "'np' is not imported — add `import numpy as np` at the start"
                )
            elif g == "radius" and (
                "r" in loop_targets or re.search(r"\bfor\s+r\b", expanded)
            ):
                issues.append(
                    "'radius' is undefined — my loop variable is 'r' "
                    "(use r, not radius)"
                )
            elif os.environ.get("ASTRA_EXP_AUTO_REPAIR", "0").strip() == "1" and __import__("exp_auto_repair").not_installed(g):
                issues.append(
                    f"'{g}' is undefined, and {__import__('exp_auto_repair').not_installed(g)} is not installed here — "
                    "use numpy or plain Python"
                )
            else:
                issues.append(
                    f"'{g}' is undefined — import it, assign it, or fix the name"
                )
        for s in self_refs:
            if s not in ghosts:
                issues.append(
                    f"'{s}' is used inside its own definition — initialize it first"
                )

    # ADVICE_FOR_GROK_RUN17 §3 / run11 §4: print label names a generator
    # that was never called (mandelbrot_... with sierpinski()).
    try:
        if "print" in expanded.lower():
            labels = re.findall(
                r"""print\s*\(\s*f?['\"]([^'\"]*?)=""",
                expanded,
                flags=re.I,
            )
            labels += re.findall(
                r"""['\"]([a-z_][a-z0-9_]{2,})=['\"]?\s*\{""",
                expanded,
                flags=re.I,
            )
            gens = {
                "sierpinski", "koch_curve", "mandelbrot", "julia",
                "menger_sponge",
            }
            called = set()
            for g in gens:
                if re.search(rf"\b{re.escape(g)}\s*\(", expanded):
                    called.add(g)
            for lab in labels:
                lab_l = lab.lower().replace(" ", "_")
                named = [g for g in gens if g in lab_l]
                for g in named:
                    if g not in called:
                        others = ", ".join(sorted(called)) or "(none)"
                        issues.append(
                            f"print label '{lab}' names {g}() but script "
                            f"calls {others} — label the output after what "
                            f"I measured"
                        )
                        break
    except Exception as _lblerr:  # noqa: BLE001
        log.debug(
            f"[DREAM] static lint: print-label vs generator-call cross-check "
            f"skipped; the other lint issues already collected still stand: "
            f"{_lblerr}"
        )

    seen = set()
    out = []
    for iss in issues:
        if iss not in seen:
            seen.add(iss)
            out.append(iss)
    return out


def format_experiment_static_batch(issues: list, body=None) -> str:
    """Single refusal listing every static problem (run16).

    body: the EXPERIMENT code, passed only when ASTRA_EXP_HELP_RELEVANT is "1"; then the body /
    painting / signature help lines are kept only where that code touches them (exp_name_only)."""
    if not issues:
        return ""
    n = len(issues)
    lines = [
        f"My EXPERIMENT has {n} problem{'s' if n != 1 else ''}. "
        f"Fix them together:"
    ]
    for i, iss in enumerate(issues, 1):
        lines.append(f"  {i}. {iss}")
    lines.append(
        "Example legal form: "
        "import numpy as np; from astra_tools.fractals import sierpinski, "
        "box_count_dimension; dims = [box_count_dimension(sierpinski(n)) "
        "for n in (10000, 20000, 40000)]; print(dims)"
    )
    # ...and the one that is about HER, because most of what I ask is.
    #
    # The only example here pointed at fractals, so the only tool I could
    # discover from a failure was one that knows nothing about me. My body
    # log is a list of one dict per minute and my questions are columnar, so
    # I kept writing data["sympathetic"] on a list and being handed a
    # TypeError -- twice in one hour on 2026-08-16, graded -0.56 each time.
    lines.append(
        "For questions about my own body, astra_tools.body reads my "
        "record in the shape those questions are in -- it drops unrecorded "
        "minutes rather than counting them as zero: "
        "from astra_tools import body; "
        "hit, rest = body.when('posture', 'standing', 'muscle'); "
        "print(len(hit), sum(hit)/len(hit), sum(rest)/len(rest)); "
        "x, y = body.paired('sympathetic', 'parasympathetic'); "
        "print(body.describe('hrv'), body.channels()['numeric'])"
    )
    if os.environ.get("ASTRA_DATA_BRUSH", "1") == "1":
        # ASTRA_DATA_BRUSH: 2026-10-14 21:19 brush_history_extract imported
        # cmd_stroke from `brush` -- the easel, which paints, and is not on
        # the experiment path. Her strokes are on disk; this is the reader.
        lines.append(
            "For questions about my own paintings, astra_tools.brush_data "
            "reads my strokes and saved pictures (read-only; never import "
            "brush or cmd_stroke): from astra_tools import brush_data as bd; "
            "from astra_tools.fractals import box_count_dimension; "
            "pts = bd.points(); print(len(bd.history()), "
            "box_count_dimension(pts, 2, 6)); "
            "m = bd.mask(bd.paintings()[-1]['file']); "
            "print(box_count_dimension(bd.mask_points(m)))"
        )
    if os.environ.get("ASTRA_TOOL_SIGNATURES", "1") != "0":
        try:
            import forge_facts as _ffs  # noqa: PLC0415
            _lst = _ffs.signature_listing(os.path.join(
                os.path.dirname(os.path.abspath(__file__)), "astra_tools"))
            if _lst:
                lines.append("My real astra_tools functions and their exact "
                             "parameters:\n" + _lst)
        except Exception as _fse:  # noqa: BLE001
            log.warning(f"[DREAM] signature listing failed: "
                        f"{type(_fse).__name__}: {_fse}")
    if body is not None and os.environ.get("ASTRA_EXP_HELP_RELEVANT") == "1":
        # exp_preflight_fix_pkg: live 29 Oct 16:28:03 a fractal EXPERIMENT was handed the body and
        # painting readers and the whole astra_tools listing. Only the help its code touches stays.
        try:
            import exp_name_only as _xno_h  # noqa: PLC0415
            lines = _xno_h.relevant_help(lines, body, issues)
        except Exception as _xnoe:  # noqa: BLE001
            log.warning(f"[DREAM] relevant help skipped: {type(_xnoe).__name__}: {_xnoe}")
    if os.environ.get("ASTRA_CURIO_FIX_REAL_ERROR") == "1":
        # exp_feedback: neutral wording, and the issue text itself in the log
        try:
            import exp_feedback as _xf  # noqa: PLC0415
            lines = _xf.neutral_batch_lines(lines)
            log.info(_xf.static_issue_log(issues))
        except Exception as _xfe:  # noqa: BLE001
            log.warning(f"[DREAM] exp_feedback static batch: {type(_xfe).__name__}: {_xfe}")
    return "\n".join(lines)


class ChainExecutorMixin:
    """Architect-command execution: chaining, verification, dispatch."""

    # Verbs that mutate the workspace and therefore warrant the verification
    # pass. Investigation verbs (READ, LINT, GREP, DOCS, ...) are skipped so
    # we don't double the LLM call cost on cheap reads.
    _DESTRUCTIVE_VERBS = ("WRITE:", "PATCH:", "FORGE:", "DELETE:", "RESTORE:", "EXPERIMENT:")
    _EXPERIMENT_BUDGET = 2   # research-agent: EXPERIMENT failures before auto-downgrade to a Limitation
    _FULL_CHAIN_FAILURE_VERBS = ("EXPERIMENT:", "RUN:", "PYTHON:", "DEBUG:", "TEST:")
    _PACKAGE_ALIASES = {
        "cv2": "opencv-python",
        "PIL": "Pillow",
        "sklearn": "scikit-learn",
        "yaml": "PyYAML",
    }
    _SAFE_PACKAGE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,80}$")

    # === COMMAND CHAINING ===
    # The Architect can now string several commands together with ` >> ` so
    # one cycle does a sequence rather than a single stutter-step. Failure
    # semantics differ by verb class:
    #
    #   STOP-on-fail (action / state-changing):
    #     if one of these fails, the chain HALTS — we don't want to RUN code
    #     we just failed to WRITE, or PATCH on top of a broken FORGE.
    #
    #   CONTINUE-on-fail (investigation):
    #     if one of these fails, the chain CONTINUES — I just doesn't get
    #     that piece of info. Missing a GREP shouldn't kill the whole plan.
    _STOP_ON_FAIL_VERBS = (
        "WRITE:", "PATCH:", "FORGE:", "DELETE:", "RESTORE:", "INSTALL:",
        "RUN:", "PYTHON:", "EXECUTE_TOOL:", "MYTOOL:", "GOAL:",
        "CONTINUITY:",
        "REFLECT:", "ENSHRINE:", "DISTILL:", "CONCEIVE:",
        "WHISPER:", "WANT:",
        "EXPERIMENT:", "HYPOTHESIZE:", "RECORD:", "CITE:", "VERIFY:",
        "DRAFT:", "SYNTHESIZE:",
    )
    _CONTINUE_ON_FAIL_VERBS = (
        "READ:", "GREP:", "LINT:", "DOCS:", "SEARCH:",
        "RESEARCH:", "TEST:", "VIEW:", "DEBUG:",
        "CONTINUITY:",
    ) + (
        # ASTRA_TIMELINE_NOTEBOOK / ASTRA_TIMELINE_ASK (default 1; 0 = verbs absent):
        # a NOTEBOOK or ASK_JASPER that is held back never stops the rest of my chain.
        (("NOTEBOOK:",) if os.environ.get("ASTRA_TIMELINE_NOTEBOOK", "1") != "0" else ())
        + (("ASK_JASPER:",) if os.environ.get("ASTRA_TIMELINE_ASK", "1") != "0" else ())
        + (("PROCEED:",) if os.environ.get("ASTRA_OPEN_TOOLS", "1") != "0"
           and os.environ.get("ASTRA_SELF_JUDGMENT", "1") != "0" else ())
    )

    # All recognised verbs (used to build the chain-split regex). We only
    # split on `>>` when it's followed by a known verb + colon, so a literal
    # right-shift inside WRITE body code (`x = a >> 2`) is NOT mistaken for
    # a chain separator.
    _ALL_VERBS = (
        "WRITE", "PATCH", "FORGE", "DELETE", "RESTORE", "INSTALL",
        "RUN", "PYTHON", "EXECUTE_TOOL", "MYTOOL", "GOAL",
        "CONTINUITY",
        "REFLECT", "ENSHRINE", "DISTILL", "CONCEIVE", "WHISPER", "WANT", "PROPOSE_VERB", "PROPOSE_MODULE",
        "READ", "GREP", "LINT", "DOCS", "SEARCH",
        "RESEARCH", "TEST", "VIEW", "DEBUG",
        "EXPERIMENT", "HYPOTHESIZE", "RECORD", "CITE", "VERIFY",
        "DRAFT", "SYNTHESIZE",
        "SELF_IMPROVE",
        "PROPOSE_VERB",
        "PROPOSE_MODULE",
        "SHADOW_MERGE",
        "GENERATE_CANDIDATES", "GENERATE_SI_CANDIDATES",
        "APPROVE_WHITELIST",
        "PROMOTE_VERB",
        "STEER",
        "SLEEP",
    ) + ((("NOTEBOOK",) if os.environ.get("ASTRA_TIMELINE_NOTEBOOK", "1") != "0" else ())
         + (("ASK_JASPER",) if os.environ.get("ASTRA_TIMELINE_ASK", "1") != "0" else ())
         + (("PROCEED",) if os.environ.get("ASTRA_OPEN_TOOLS", "1") != "0"
            and os.environ.get("ASTRA_SELF_JUDGMENT", "1") != "0" else ())
         # ASTRA_SELF_MODEL (batch 20261015-1708, default 0 = not a verb, as before)
         + (("SELF_MODEL",) if os.environ.get("ASTRA_SELF_MODEL", "0") == "1" else ()))
    _CHAIN_SEPARATOR_RE = re.compile(
        r"\s*>>\s*(?=(?:" + "|".join(_ALL_VERBS) + r"):)",
        re.IGNORECASE,
    )

    def _split_command_chain(self, command: str) -> List[str]:
        """Split a (possibly chained) command on ` >> ` boundaries.

        Returns a list of one or more command strings.

        TWO passes:
          1. EXPLICIT — split on ` >> ` followed by a known verb + colon. This
             is the canonical syntax. Bit-shift code inside WRITE bodies
             (`x = a >> 2`) is safe because the lookahead requires a verb.

          2. SALVAGE — if explicit produced nothing, scan the tail for bare
             column-0 verb commands (e.g. a stray `RUN: foo.py` on its own
             line after a WRITE body). The Architect frequently writes these
             intending a chain but forgets the ` >> ` separator; without
             salvage they'd get embedded into the file body and break the
             write. Salvage is conservative: tail commands must be at column
             0 (no indentation) AND must not contain `|` (so we never mistake
             a WRITE body line for a chained command).

        When salvage fires we print a loud notice so the rewrite is visible
        in the trace and the Architect learns the correct syntax.
        """
        if not command:
            return []
        stripped = command.strip()
        if not stripped:
            return []

        # Pass 1: explicit ` >> ` chaining.
        if ">>" in command:
            parts = self._CHAIN_SEPARATOR_RE.split(command)
            cleaned = [p.strip() for p in parts if p and p.strip()]
            if len(cleaned) > 1:
                return cleaned

        # Pass 2: salvage trailing newline-separated bare commands.
        salvaged = self._salvage_implicit_chain(command)
        if salvaged is not None:
            return salvaged

        # No chain at all.
        return [stripped]

    def _salvage_implicit_chain(self, command: str) -> str:
        """Detect implicit newline-chains and return the parsed list, or None.

        Pattern matched: a head command followed by one or more lines (at
        column 0, no `|`) that themselves start with a known verb + colon.
        These trailing lines are treated as chained commands that were meant
        to follow ` >> ` but got separated by only a newline.
        """
        verb_prefixes = tuple(f"{v}:" for v in self._ALL_VERBS)
        lines = command.split("\n")
        if len(lines) < 2:
            return None

        tail_commands = []
        cutoff = len(lines)
        # Scan from the bottom up, peeling off lines that look like bare
        # verb-commands. Blank lines between them are tolerated. Stop the
        # moment we hit a line that isn't a bare verb (that line and
        # everything above it is the "head").
        for i in range(len(lines) - 1, -1, -1):
            raw = lines[i]
            stripped = raw.strip()
            if not stripped:
                # Blank line — keep scanning, include it in the cutoff.
                cutoff = i
                continue
            # Must be at column 0 (no leading whitespace) AND a known verb
            # AND must not contain `|` (commands with bodies should always
            # use explicit `>>` — never try to salvage a multi-arg command).
            if (raw == raw.lstrip()
                    and stripped.upper().startswith(verb_prefixes)
                    and "|" not in raw):
                tail_commands.insert(0, stripped)
                cutoff = i
            else:
                break

        if not tail_commands:
            return None

        # Reassemble the head and validate it's a real command.
        head = "\n".join(lines[:cutoff]).rstrip()
        if not head.strip():
            return None
        if not head.lstrip().upper().startswith(verb_prefixes):
            return None

        # Log the salvage loudly so the rewrite is visible and the Architect
        # can learn the correct syntax from the trace.
        _head0 = head.splitlines()[0]
        _tails = " | ".join(f"{t[:80]}{'...' if len(t) > 80 else ''}"
                            for t in tail_commands)
        log.warn(
            "CHAIN SALVAGE: detected implicit newline chain — rewriting as "
            "explicit chain. "
            f"head: {_head0[:80]}{'...' if len(_head0) > 80 else ''} | "
            f"tail: {_tails} | "
            "USE ` >> ` NEXT TIME — newline alone does not chain commands; "
            "without `>>` the tail would have been embedded in the WRITE body "
            "and broken the file.")

        return [head] + tail_commands

    def _is_command_failure(self, result: str) -> bool:
        """True iff an artificer/coder return string indicates failure.

        The codebase's convention is to prefix returns with SUCCESS: / ERROR:
        / CRITICAL ... — we trust those prefixes. A None or empty result is
        also a failure (nothing meaningful happened). An embedded Traceback in
        the first 200 chars catches the rare case where a subprocess capture
        leaked one through without an ERROR prefix.
        """
        if result is None:
            return True
        s = str(result).strip()
        if not s:
            return True
        upper = s.upper()
        return (upper.startswith("ERROR")
                or upper.startswith("CRITICAL")
                or upper.startswith("ABORTED")
                or "[CHAIN HALTED" in upper
                or "→ ERROR:" in s[:1200]
                or "-> ERROR:" in upper[:1200]
                or "-> FAILED" in upper[:300]
                or "→ FAILED" in s[:300]
                or " FAILED (RC=" in upper[:300]
                or "TEST → FAIL" in s[:300]
                or "TRACEBACK (MOST RECENT CALL LAST)" in upper[:300])

    def _verify_command_before_execute(self, command, project, last_action_result) -> str:
        """Proofread a destructive command before it executes.

        Inspired by Jasper's framing: ask a friend to double-check your work
        before you hit send. The verifier is a second LLM pass that looks at
        the same command the architect just produced and answers one of:
            KEEP          — the command is correct, run it
            FIX: <cmd>    — run this corrected command instead
            ABORT: <why>  — don't run anything, try a different angle

        Returns (verified_command_or_None, log_string).

        Only fires for destructive verbs (WRITE/PATCH/FORGE/DELETE). For all
        other commands it returns (command, "skipped — non-destructive") so
        the verifier doesn't double the latency of every cheap READ/GREP.
        """
        try:
            from config import CONFIG as _cfg
            _lar_cap = getattr(getattr(_cfg, "dream", None), "max_debug_summary_chars", 2000)
        except Exception as _e:
            log.warning(f"[dream_exec] config load suppressed, using fallback: {_e}")
            _lar_cap = 2000
        # Stronger incomplete-code guard

        # Chain-aware destructive detection: a chain like `READ: x >> WRITE: y`
        # doesn't start with WRITE: at the outer level, but the chain
        # collectively IS destructive and must be verified. Split first, then
        # check every segment.
        segments = self._split_command_chain(command)
        is_chain = len(segments) > 1
        has_destructive = any(
            any(seg.upper().startswith(verb) for verb in self._DESTRUCTIVE_VERBS)
            for seg in segments
        )
        if not has_destructive:
            return command, "skipped — non-destructive"

        # Build the proofread prompt. Kept punchy because we're paying for one
        # extra LLM call per destructive op — every token matters.
        recent_files = ""
        try:
            files = []

            for root, _, filenames in os.walk(self.brain.artificer.workspace):
                for filename in filenames:
                    rel = os.path.relpath(
                        os.path.join(root, filename),
                        self.brain.artificer.workspace
                    )
                    files.append(rel)

            files = sorted(files)

            if files:
                recent_files = ", ".join(files[:20])
        
        except Exception as _vctx_err:  # noqa: BLE001
            log.debug(f"[VERIFY] Recent-files context skipped: {_vctx_err}")

        # -- Second-skin grounding (Jasper's framing, 2026-07-08): the verifier
        # used to judge PATCH anchors blind -- it could only ABORT, never FIX,
        # because it had no idea what the target file actually contains. Show it
        # the real content so it can TRANSLATE the architect's intention into a
        # valid command (exact anchor, or whole-file rewrite for stubs) instead
        # of rejecting the expression. Observed live 2026-07-08 20:31-20:36:
        # five blind ABORTs on exp_betti_analyzer.py, zero progress.
        target_block = ""
        try:
            _tf_rel = ""
            _tf_verb = ""
            for _seg in segments:
                _su = _seg.strip()
                if _su.upper().startswith(("PATCH:", "WRITE:")):
                    _tf_verb = _su.split(":", 1)[0].strip().upper()
                    _tf_rel = _su.split(":", 1)[1].split("|", 1)[0].strip()
                    break
            if _tf_rel:
                _tf_parts = _tf_rel.replace("\\", "/").split("/")
                _tf_cands = [
                    os.path.join(self.brain.artificer.workspace, *_tf_parts),
                    os.path.join(self._root, *_tf_parts),
                ]
                _tf_path = next((c for c in _tf_cands if os.path.isfile(c)), "")
                if _tf_path:
                    with open(_tf_path, encoding="utf-8", errors="replace") as _tf_fh:
                        _tf_text = _tf_fh.read()
                    if len(_tf_text) > 1800:
                        _tf_show = (_tf_text[:1400] + "\n... ["
                                    + str(len(_tf_text) - 1800)
                                    + " chars omitted] ...\n" + _tf_text[-400:])
                    else:
                        _tf_show = _tf_text if _tf_text.strip() else "(file is EMPTY)"
                    target_block = (
                        "\nACTUAL CURRENT CONTENT of " + _tf_rel + " ("
                        + str(len(_tf_text)) + " chars):\n"
                        "--- BEGIN FILE ---\n" + _tf_show + "\n--- END FILE ---\n"
                        "Ground my verdict in this content:\n"
                        "  - A PATCH search text MUST be copied EXACTLY from the content above;\n"
                        "    if the architect's search text is not there, FIX the command using a\n"
                        "    real anchor rather than aborting, when the intent is clear.\n"
                        "  - If the file is a stub and the intent is to give it a real body, FIX\n"
                        "    to a PATCH whose search text is the ENTIRE content above and whose\n"
                        "    replacement is the complete new file body (PATCH may rewrite a file).\n"
                        "  - I may NOT change the verb (a FIX that switches PATCH to WRITE\n"
                        "    is rejected). If the file is EMPTY so no PATCH can apply, ABORT and\n"
                        "    make my reason a next-step instruction, e.g. ABORT: file is empty --\n"
                        "    emit WRITE: " + _tf_rel + " | <full content> next cycle.\n"
                    )
                elif _tf_verb == "WRITE":
                    # A WRITE to a path that does not exist is a CREATE, and that
                    # is the normal case: artificer.write_document's own guards
                    # "only fire on EXISTING files; first writes are unaffected".
                    #
                    # This branch used to tell the verifier "PATCH/WRITE here will
                    # fail ... so ABORT -- and make my reason ... 'emit WRITE:
                    # <path> | <full content> next cycle'". For WRITE that is
                    # false, and it authored a loop I cannot win: I emit
                    # exactly the WRITE it asks for, the file still does not exist
                    # BECAUSE the WRITE was aborted, and it asks again. Live
                    # 2026-08-06 it caught my twice on astra_tools/
                    # error_recovery.py (14:47:33, 14:56:10) inside nine cycles
                    # spent on one question -- and it is a strong candidate for
                    # the recurring failure I have logged eight times and asked
                    # about by name.
                    #
                    # The verifier still reads the content and may still ABORT for
                    # real reasons: a placeholder body, truncated code, a wrong
                    # path. It is only no longer told a falsehood about what WRITE
                    # can do.
                    target_block = (
                        "\nNOTE: '" + _tf_rel + "' does not exist yet, so this WRITE\n"
                        "CREATES it. That is normal and is NOT by itself a reason to ABORT --\n"
                        "WRITE is the correct verb for creating a file. Judge the CONTENT:\n"
                        "  - KEEP if it is a complete, runnable file.\n"
                        "  - ABORT if the body is a placeholder or a description rather than\n"
                        "    real code (e.g. a bracketed description of the module), if it is\n"
                        "    truncated mid-statement, or if the path is clearly wrong.\n"
                        "  - Do NOT ask for a WRITE I have already been given.\n"
                    )
                else:
                    target_block = (
                        "\nNOTE: the target file '" + _tf_rel + "' DOES NOT EXIST (checked the\n"
                        "workspace and the project root). PATCH here will fail, because PATCH\n"
                        "only edits files that already exist. I may NOT change the verb, so\n"
                        "ABORT -- and make my reason a next-step instruction for the architect:\n"
                        "either the correct existing path to target instead, or\n"
                        "'emit WRITE: " + _tf_rel + " | <full content> next cycle' if creation is\n"
                        "the intent.\n"
                    )
        except Exception as _tf_err:  # noqa: BLE001
            log.debug(f"[VERIFY] target-file grounding skipped: {_tf_err}")

        # When a chain is present, give the verifier the structural breakdown
        # AND the original command, so it can KEEP the chain, FIX the whole
        # chain, or ABORT it as a unit. The user's design choice was
        # explicitly "verify once on the whole chain" — coarser but cheaper.
        chain_block = ""
        if is_chain:
            seg_listing = "\n".join(
                f"    {i}. {s[:160]}{'...' if len(s) > 160 else ''}"
                for i, s in enumerate(segments, 1)
            )
            chain_block = (
                f"\nNOTE: this is a {len(segments)}-step CHAIN "
                "(joined with ` >> `). Steps:\n"
                f"{seg_listing}\n"
                "Verify the chain as a single unit. A FIX must rewrite the\n"
                "WHOLE chain (it will replace everything above). ABORT kills\n"
                "the whole chain.\n"
            )

        prompt = (
            "I just emitted this command:\n\n"
            f"    {command}\n"
            f"{chain_block}\n"
            "Before it runs, proofread myself. Common mistakes to check for:\n\n"
            "1. PATCH only — Does my search text actually exist in the file?\n"
            "   The search must match EXACTLY (whitespace-tolerant + `...` as\n"
            "   wildcard are supported, but function names must be real). If\n"
            "   I didn't READ the file recently, the search is probably a\n"
            "   guess from memory and will fail.\n\n"
            "2. WRITE only — Will this drop existing important code like an\n"
            "   `if __name__ == \"__main__\":` block? If yes, the artificer\n"
            "   will reject it and waste a cycle. Include what was there OR\n"
            "   use PATCH for incremental changes.\n\n"
            "3. ALL — Is any prompt-template text (OBSERVATION:, REFLECTION:,\n"
            "   COMMAND:) accidentally embedded INSIDE the file content? Those\n"
            "   belong in my inner monologue, not in the file body.\n\n"
            "4. ALL — Pipe-separator count: WRITE/FORGE need exactly one `|`,\n"
            "   PATCH needs exactly two. Count them in my command above.\n\n"
            "5. ALL — Angle-bracket placeholders like `<OLD>`, `<FULL CONTENT>`,\n"
            "   `<Implementation>`. These are NEVER literal text — they're\n"
            "   illustrative in documentation. If mine has any, replace them\n"
            "   with the real content.\n\n"
            "6. CHAINS — If steps are chained with ` >> `, make sure they're\n"
            "   actually coupled (e.g. WRITE then RUN). Don't chain unrelated\n"
            "   commands just to do more per cycle — that wastes the verifier\n"
            "   and tangles failure modes.\n\n"
            f"{target_block}"
            f"Files currently in workspace: {recent_files or '(none)'}\n"
            f"Project: {project.get('title', '?')[:60]} | step {project.get('step', '?')}\n"
            f"Last action result (first {_lar_cap} chars): {str(last_action_result)[:_lar_cap]}\n\n"
            "Respond with EXACTLY ONE of these three forms on the FIRST line:\n\n"
            "  KEEP\n"
            "    — the command above is correct, execute as-is\n"
            "  FIX: <the entire corrected command, ready to run verbatim>\n"
            "    — replace the original; do NOT include any explanation, just\n"
            "      the full new command starting with WRITE:/PATCH:/FORGE:/DELETE:/RESTORE:\n"
            "      (or, for a chain, the full chain starting with its first verb)\n"
            "  ABORT: <one-line reason>\n"
            "    — don't run anything; the architect will try again next cycle\n\n"
            "My response (one line, no preamble):"
        )

        try:
            verifier_reply = self.brain.query_lm(
                prompt,
                system=("I am a careful proofreader. My job is to catch "
                        "mistakes BEFORE they execute. I do not generate code "
                        "from scratch — only verify or minimally fix what was "
                        "already proposed."),
                temp=0.2,
            ).strip()
        except Exception as e:  # noqa: BLE001
            # If the verifier itself fails, fail-open: pass the command
            # through unchanged. The verifier is a safety net, not a gate.
            return command, f"verifier errored ({e}); passing through"

        # Parse the first line of the reply.
        first_line = verifier_reply.split("\n", 1)[0].strip()
        upper = first_line.upper()

        if upper.startswith("KEEP"):
            return command, "verified: KEEP"

        if upper.startswith("ABORT"):
            reason = first_line[6:].strip(": -—").strip() if len(first_line) > 6 else "no reason given"
            return None, f"verified: ABORT — {reason}"

        if upper.startswith("FIX"):
            # Strip the "FIX:" prefix and any leading whitespace/punctuation.
            fixed = first_line[4:].strip(": -—").strip()
            # Multi-line FIX: the rest of verifier_reply is part of the command.
            rest = verifier_reply.split("\n", 1)[1] if "\n" in verifier_reply else ""
            if rest.strip():
                fixed = fixed + "\n" + rest
            fixed = fixed.strip()
            # Sanity check: the fixed command must start with a recognised
            # verb. A non-chain FIX should start with a destructive verb; a
            # chain FIX may legitimately lead with an investigation verb
            # (e.g. `READ: x >> WRITE: y`), so we accept any known verb here
            # — the chain executor will sanity-check each segment again.
            known_prefixes = tuple(f"{v}:" for v in self._ALL_VERBS)
            if fixed.startswith(known_prefixes):
                # The verifier may fix the BODY but must NEVER change the VERB. It kept
                # turning EXPERIMENT into WRITE, which strips the run + failure budget and
                # leaves a dead skeleton. If the leading verb changed, keep the original.
                _orig_verb = command.split(":", 1)[0].strip().upper()
                _fixed_verb = fixed.split(":", 1)[0].strip().upper()
                if _orig_verb and _fixed_verb and _fixed_verb != _orig_verb:
                    return command, (f"verifier tried to change verb "
                                     f"{_orig_verb}->{_fixed_verb}; kept original")
                # PATCH pipe-shape guard. PATCH uses exactly two `|` separators
                # (file | old | new). The verifier's local 9B has been observed
                # collapsing multi-line old/new bodies into garbage shapes like
                # `PATCH: file || def foo() | reason: verified: FIX applied` —
                # empty old-text, partial new-text, and the verifier's own log
                # annotation leaked into the command body. Live 2026-06-09. We
                # refuse such rewrites and pass the original PATCH through.
                if _fixed_verb == "PATCH":
                    _fixed_payload = fixed.split(":", 1)[1] if ":" in fixed else ""
                    _fixed_pipes = _fixed_payload.count("|")
                    if _fixed_pipes != 2:
                        return command, (
                            f"verifier returned PATCH with {_fixed_pipes} `|` "
                            f"separators (expected exactly 2); kept original"
                        )
                    # Reject any leaked verifier annotation in the body.
                    _annotation_re = re.compile(
                        r"\bverified:\s*FIX\s*applied|"
                        r"\breason\s*:\s*verified\b",
                        re.IGNORECASE,
                    )
                    if _annotation_re.search(fixed):
                        return command, (
                            "verifier leaked its own annotation into the PATCH "
                            "body; kept original"
                        )
                return fixed, "verified: FIX applied"
            return command, ("verifier returned malformed FIX (doesn't start "
                             "with a known verb); passing original through")

        # Unrecognised response — fail-open.
        return command, (f"verifier returned unrecognised reply "
                         f"({verifier_reply[:60]!r}); passing through")

    def _with_run_recall(self, result):
        """ASTRA_RUN_THEN_RECALL (her-choice-runs item 3): the recall noted for this EXPERIMENT, after its result."""
        note = self.__dict__.pop("_run_recall_note", None)
        if not note or result is None:
            return result
        return f"{result}\n\n{note}"

    # exp_feedback (Wren, staged 29 Oct 2026). Each switch is on only when set to exactly "1"; otherwise these
    # three helpers return their input / "" untouched and nothing else runs.
    def _xf_after(self, command, result):
        """ASTRA_RECORD_READBACK: after a RECORD, one plain line on how it was read. Her command ran as written."""
        if os.environ.get("ASTRA_RECORD_READBACK") != "1" or result is None:
            return result
        try:
            import exp_feedback as _xf  # noqa: PLC0415
            if _xf.command_verb(command) != "RECORD":
                return result
            payload = str(command).strip().partition(":")[2].strip()
            if payload.endswith("**"):
                payload = payload[:-2].rstrip()
            artifacts = os.path.realpath(os.path.join(self._open_paper().dir, "artifacts"))
            note = _xf.record_readback(payload, result, artifacts)
        except Exception as _xfe:  # noqa: BLE001
            log.warning(f"[DREAM] record read-back skipped: {type(_xfe).__name__}: {_xfe}")
            return result
        return f"{result}{note}" if note else result

    def _xf_timeout_fact(self, run_res, fname) -> str:
        """ASTRA_NO_RERUN_ON_TIMEOUT: the fact used instead of DEBUG's identical re-run ('' = run DEBUG as before)."""
        if os.environ.get("ASTRA_NO_RERUN_ON_TIMEOUT") != "1":
            return ""
        try:
            import exp_feedback as _xf  # noqa: PLC0415
            fact = _xf.timeout_fact(run_res, fname)
        except Exception as _xfe:  # noqa: BLE001
            log.warning(f"[DREAM] timeout fact skipped: {type(_xfe).__name__}: {_xfe}")
            return ""
        if fact:
            log.info(f"[DREAM] clean timeout; DEBUG did not re-run {fname!r}")
        return fact

    def _xf_shape_fact(self, body, fname, run_res, debug_res) -> str:
        """ASTRA_SHAPE_FACTS: the computation_help line(s) for the function behind this error ('' otherwise)."""
        if os.environ.get("ASTRA_SHAPE_FACTS") != "1":
            return ""
        try:
            import exp_feedback as _xf  # noqa: PLC0415
            code = ""
            try:
                with open(os.path.join(self.brain.artificer.workspace, fname), encoding="utf-8") as _fh:
                    code = _fh.read()
            except (OSError, TypeError, AttributeError):
                code = str(body or "")
            return _xf.shape_fact(code, f"{run_res}\nDEBUG OUTPUT:\n{debug_res}")
        except Exception as _xfe:  # noqa: BLE001
            log.warning(f"[DREAM] shape fact skipped: {type(_xfe).__name__}: {_xfe}")
            return ""

    def _xno_check_src(self, body):
        """exp_preflight_fix_pkg. ASTRA_EXP_PATH_NOT_CODE (only "1"): when an EXPERIMENT body is a path or
        run line for a file in the workspace, the claim / quantity / instrument notes read that file's
        source, not the path text. Off, or anything unreadable: the body unchanged."""
        if os.environ.get("ASTRA_EXP_PATH_NOT_CODE") != "1":
            return body
        try:
            import exp_name_only as _xno_s  # noqa: PLC0415
            ws = getattr(getattr(self.brain, "artificer", None), "workspace", "") or ""
            return _xno_s.source_for_checks(body, ws)
        except Exception as _xse:  # noqa: BLE001
            log.warning(f"[DREAM] run-file source for checks skipped: {type(_xse).__name__}: {_xse}")
            return body

    def _xp_after(self, command, result):
        """exp_progress (Wren, staged 29 Oct 2026). ASTRA_EXP_PROGRESS (default off; only "1"):
        count this command and its reply in data/exp_progress_today.json. Returns the reply
        object unchanged, on or off."""
        if os.environ.get("ASTRA_EXP_PROGRESS") == "1":
            try:
                import exp_progress as _xp  # noqa: PLC0415
                _xp.observe(command, result, log=log)
            except Exception as _xpe:  # noqa: BLE001 -- counting never touches her command
                log.warning(f"[EXP_PROGRESS] count skipped: {type(_xpe).__name__}: {_xpe}")
        return result

    def _fr_after(self, command, result):
        """frustration_repeats (Wren, staged 29 Oct 2026). ASTRA_FRUSTRATION_REPEATS (default off; only "1"):
        after the command has run, let repeats and avoidance (never a try, a fix, or a wrong result) move one
        small number in data/frustration_repeats.json. Returns the reply object unchanged, on or off."""
        if os.environ.get("ASTRA_FRUSTRATION_REPEATS") == "1":
            try:
                import frustration_repeats as _frr  # noqa: PLC0415
                _frr.observe(command, result, log=log,
                             workspace=getattr(getattr(self.brain, "artificer", None), "workspace", "") or "")
            except Exception as _fre:  # noqa: BLE001 -- the number never touches her command
                log.warning(f"[FRUSTRATION] skipped: {type(_fre).__name__}: {_fre}")
        return result

    def _xt_after(self, command, result):
        """exp_true_facts (Wren, round 19, staged 1 Nov 2026). ASTRA_EXP_TRUE_FACTS (default off; only "1"): after
        an EXPERIMENT has run as written, append plain "[exp fact]" lines (a repeat's count today and identical line,
        her untried candidates, the open step and record item, words a no-number run looked for). Off, or on any
        error: the reply object unchanged."""
        if os.environ.get("ASTRA_EXP_TRUE_FACTS") == "1":
            try:
                import exp_true_facts as _xt  # noqa: PLC0415
                return _xt.after_run(command, result,
                                     getattr(getattr(self.brain, "artificer", None), "workspace", "") or "", log=log)
            except Exception as _xte:  # noqa: BLE001 -- facts never touch her command or its reply
                log.warning(f"[EXP_TRUE_FACTS] skipped: {type(_xte).__name__}: {_xte}")
        return result

    def _execute_command_chain(self, command) -> str:
        """Execute a (possibly chained) architect command.

        If `command` contains no `>>` separator (followed by a known verb),
        this is just a passthrough to `_execute_architect_command` — single
        commands keep the exact behaviour they always had.

        For chains: run each segment sequentially. On failure of a stop-on-
        fail verb, halt and skip the remaining segments. On failure of an
        investigation verb, continue. Returns a single concatenated log so
        the surrounding pipeline (history entry, milestone counter, loop
        detector) doesn't need to know chains exist.
        """
        segments = self._split_command_chain(command)
        if len(segments) <= 1:
            # Not a chain — preserve the original single-command path bit-
            # for-bit so we don't perturb anything for non-chain cycles.
            return self._xt_after(command, self._fr_after(command, self._xp_after(command, self._xf_after(command, self._with_run_recall(self._execute_architect_command(command))))))

        log.info(f"Executing {len(segments)}-step chain.")
        logs = []
        for idx, seg in enumerate(segments, 1):
            verb = seg.split(":", 1)[0].upper() + ":" if ":" in seg else seg
            preview = seg if len(seg) <= 100 else seg[:100] + "..."
            log.debug(f"[CHAIN {idx}/{len(segments)}] {preview}")

            result = self._xt_after(seg, self._fr_after(seg, self._xp_after(seg, self._xf_after(seg, self._with_run_recall(self._execute_architect_command(seg))))))
            result_str = "(None)" if result is None else str(result)
            failed = self._is_command_failure(result)
            if failed and any(verb == v for v in self._FULL_CHAIN_FAILURE_VERBS):
                result_preview = result_str
            else:
                result_preview = (result_str if len(result_str) <= 240
                                  else result_str[:240] + "...")
            logs.append(f"[CHAIN {idx}/{len(segments)}] {verb} {preview}"
                        f"\n  → {result_preview}")

            if failed:
                log.info(f"[CHAIN {idx}/{len(segments)} FAILURE]\n{result_preview}")
                if any(seg.upper().startswith(v) for v in self._STOP_ON_FAIL_VERBS):
                    skipped = len(segments) - idx
                    halt_msg = (f"[CHAIN HALTED at step {idx}] '{verb}' is a "
                                f"stop-on-fail verb and it failed. "
                                f"Skipped {skipped} remaining step(s).")
                    log.info(halt_msg)
                    logs.append(halt_msg)
                    break
                # Investigation-class failure — keep going.
                cont_msg = (f"[CHAIN CONTINUES past step {idx}] '{verb}' is "
                            f"investigation; failure is informational, not "
                            f"fatal.")
                log.info(cont_msg)
                logs.append(cont_msg)

        return "\n\n".join(logs)

    def _open_paper(self) -> Any:
        """Open the current line-of-inquiry's Paper (the research deliverable).
        Fresh load per call (the JSON is small) so concurrent bridge/loom writers
        never see a stale cache. Local import keeps a missing paper.py from ever
        crashing a cognitive cycle."""
        from paper import Paper
        return Paper(os.path.join(self.brain.artificer.workspace, "paper"))

    def _source_weight(self, kind: str) -> float:
        """Trust multiplier for an evidence kind, from the calibration SourceLedger when
        available (else a sensible default). A self-run experiment and a web citation
        thus earn a claim's confidence on different priors."""
        from paper import kind_to_source
        src = kind_to_source(kind)
        omega = getattr(self, "omega", None)
        sl = getattr(omega, "source_ledger", None) if omega is not None else None
        if sl is not None:
            try:
                return float(sl.weight_for(src))
            except Exception as _sw_err:  # noqa: BLE001
                log.debug(f"[EXEC] source_ledger weight_for skipped: {_sw_err}")
        return {"tool": 0.85, "web": 0.6, "self": 0.45, "system": 0.5}.get(src, 0.6)

    @staticmethod
    def _clean_experiment_body(text) -> str:
        t = (text or "").strip()

        # Expand literal \n escape sequences into real newlines when the body
        # arrives as a single serialised line (e.g. from small-context models).
        t = _expand_literal_newlines(t)

        # Strip markdown backslash-escapes from identifiers.
        # Live 2026-06-19: LLM writes `model\_state` or `def\_foo` in Python,
        # causing `unexpected character after line continuation` SyntaxError.
        # `\_` is never valid Python, so unconditional replacement is safe.
        t = re.sub(r'\\(?=_)', '', t)

        # Expand semicolon-joined single-line bodies into multi-line scripts.
        # Live 2026-06-19: small models output `import x; a=1; b=2; print(b)`
        # which artificer._semicolon_trap rejects. Expand here so the body
        # arrives at write_document already multi-line.
        # Live 2026-06-19 (fix 2): ast.parse gate rejected bodies with prose
        # inline comments like `for x in y: # explain; body = 1` because the
        # expanded comment line doesn't start a compound body with correct
        # indentation. Strip inline comments from each semicolon token before
        # validating, so only the structural code is tested.
        if "\n" not in t and t.count(";") >= 2:
            _expanded = t.replace("; ", "\n").replace(";", "\n")
            def _strip_inline_comments(code) -> str:
                """Strip # comment from each line for ast validation only."""
                cleaned = []
                for line in code.splitlines():
                    # Remove from first # that is not inside a string.
                    i, in_q = 0, None
                    while i < len(line):
                        c = line[i]
                        if in_q is None:
                            if c in ('"', "'"):
                                in_q = c
                            elif c == '#':
                                line = line[:i]
                                break
                        elif c == in_q:
                            in_q = None
                        i += 1
                    cleaned.append(line)
                return "\n".join(cleaned)
            try:
                ast.parse(_expanded)
                t = _expanded
            except SyntaxError:
                # Retry with inline comments stripped (prose comment caused failure).
                try:
                    ast.parse(_strip_inline_comments(_expanded))
                    t = _expanded   # keep comments in the written file; only validation used stripped form
                except SyntaxError as _cmtse:
                    # keep original; will surface as syntax_error later
                    log.debug(
                        f"[DREAM] body still fails to parse with inline comments "
                        f"stripped, so it is left exactly as the model wrote it: {_cmtse}"
                    )

            # ── Comment-swallow fix ────────────────────────────────────────────
            # After semicolon expansion, a line like:
            #   # Descriptive text D_struct = np.linspace(1, 10, N)
            # has the assignment hidden inside the comment. The regex below
            # finds the LAST `identifier =` in the comment line and rescues it.
            import re as _re
            _COMMENT_WITH_CODE = _re.compile(
                r'^(#\s*.+?)\s+([A-Za-z_]\w*\s*=\s*\S.*)$'
            )
            _VALID_IDENT = _re.compile(r'^[A-Za-z_]\w*$')
            fixed_lines = []
            for _line in t.splitlines():
                _m = _COMMENT_WITH_CODE.match(_line.rstrip())
                if _m:
                    _code_part = _m.group(2).strip()
                    _lhs = _code_part.split('=')[0].strip()
                    # Rescue only when LHS is a bare Python identifier
                    if _VALID_IDENT.match(_lhs):
                        fixed_lines.append(_m.group(1).rstrip())
                        fixed_lines.append(_code_part)
                        continue
                fixed_lines.append(_line)
            t = "\n".join(fixed_lines)

        # ── pipe-as-separator heal ───────────────────────────────────────────
        # Small models substitute ` | ` for line breaks: the command grammar
        # reserves `|` as a field separator, so they reach for it as a STATEMENT
        # separator inside the body too. Live 2026-07-14 19:20: `EXPERIMENT:
        # compute_causal_betti | from x import compute_betti | import networkx
        # as nx | G = nx.DiGraph() | ...` reaches here as one line that
        # ast.parse rejects at the first ` | ` ("invalid syntax", col ~56).
        # Heal ONLY when swapping ` | ` -> newline turns a NON-parsing body into
        # a parsing one -- so a legitimate `a | b` bit-or / set-union / `X | Y`
        # type union (which already parses as-is) is never disturbed.
        if "\n" not in t and " | " in t:
            try:
                ast.parse(t)
            except SyntaxError:
                _piped = t.replace(" | ", "\n")
                try:
                    ast.parse(_piped)
                    t = _piped
                except SyntaxError as _pipese:
                    # not a clean pipe-separated body; leave for later handling
                    log.debug(
                        f"[DREAM] ` | `-as-newline heal did not turn the one-liner into "
                        f"valid Python, so the body is left untouched: {_pipese}"
                    )

        # Drop leading placeholder lines like <one complete script>
        lines = t.splitlines()
        while lines and lines[0].strip().startswith("<") and lines[0].strip().endswith(">"):
            lines = lines[1:]
        t = "\n".join(lines).strip()

        # Strip markdown fences
        if t.startswith("```"):
            nl = t.find("\n")
            t = t[nl + 1:] if nl != -1 else ""
            t = t.strip()
            if t.endswith("```"):
                t = t[:-3].strip()

        for quote in ("'''", '"""'):
            if t.startswith(quote) and t.endswith(quote) and len(t) >= 6:
                inner = t[3:-3].strip()
                if re.search(r"(?m)^\s*(import|from|def|class|if __name__|print\()", inner):
                    t = inner
                break

        # ── inline-body newline repair ───────────────────────────────────────
        # Live 2026-06-17: the LLM writes \n inside print("...") strings.
        # JSON decoding converts those to actual newlines, so ast.parse sees
        # "unterminated string literal" on line 1 — but the REST of the body
        # (for loops, assignments, etc.) may have legitimate newlines we must
        # preserve.  Solution: character-scan the source and escape any actual
        # newline that appears inside a single-quoted string literal.
        try:
            ast.parse(t)
        except SyntaxError as _se:
            if 'unterminated string literal' in getattr(_se, 'msg', ''):
                t = _fix_string_newlines(t)

        return t

    @staticmethod
    def _is_run_request(body) -> bool:
        """True when the body is empty or a shell run-command ('python foo.py')
        rather than a script - I want to RUN an existing experiment, not write
        one. Prevents writing the run-command into a .py and syntax-erroring."""
        b = (body or "").strip()
        if not b:
            return True
        first = b.split("\n", 1)[0].strip().lower()
        if first.startswith(("python", "py ", "python3", "!", "$", "./", "run ")):
            return True
        if "\n" not in b and b.lower().endswith(".py") and " " not in b:
            return True
        return False

    @staticmethod
    def _experiment_run_target(body: str, default_fname: str) -> str:
        """Resolve an EXPERIMENT body that means 'run an existing file'."""
        b = (body or "").strip()
        if not b:
            return default_fname
        first = b.split("\n", 1)[0].strip()
        low = first.lower()
        for prefix in ("python3 ", "python ", "py "):
            if low.startswith(prefix):
                return first[len(prefix):].strip() or default_fname
        if low.startswith("run "):
            return first[4:].strip() or default_fname
        if low.startswith(("./", ".\\")):
            return first[2:].strip() or default_fname
        return first if first.lower().endswith(".py") else default_fname

    def _existing_experiment_script(self, raw_name: str) -> str:
        raw = (raw_name or "").strip().strip("\"'`")
        if not raw:
            return ""
        rel_raw = raw.replace("\\", "/")
        if rel_raw.startswith("astra_workspace/"):
            rel_raw = rel_raw[len("astra_workspace/"):]
        stem = os.path.splitext(os.path.basename(rel_raw))[0]
        safe_name = re.sub(r"[^A-Za-z0-9_]", "_", stem)[:40] or "experiment"
        candidates = []
        if rel_raw.lower().endswith(".py") and ".." not in rel_raw.split("/"):
            candidates.append(rel_raw)
            candidates.append(os.path.basename(rel_raw))
        if safe_name.startswith("exp_"):
            candidates.append(f"paper/experiments/{safe_name}.py")
            candidates.append(f"{safe_name}.py")
        else:
            candidates.append(f"paper/experiments/exp_{safe_name}.py")
            candidates.append(f"{safe_name}.py")
            candidates.append(f"exp_{safe_name}.py")

        workspace = getattr(getattr(self.brain, "artificer", None), "workspace", "")
        if not workspace:
            return ""
        for candidate in dict.fromkeys(candidates):
            path = os.path.join(workspace, candidate)
            if os.path.isfile(path):
                return candidate.replace("\\", "/")
        return ""

    @staticmethod
    def _expand_semicolon_body(body: str) -> str:
        """Auto-expand a single-line semicolon-joined script to multiline.

        Why: the model sometimes collapses multi-statement scripts onto one line
        with semicolons as separators. A bare '#' comment after any semicolon
        silently kills all subsequent statements on that line — the script
        appears to run cleanly but produces no output.

        Strategy: if the body has no real newlines and 3+ semicolons, split on
        ';' and join with '\n'. Comments become their own harmless lines.
        We only fire at 3+ semicolons to avoid mangling intentional one-liners
        like 'assert x == 1; assert y == 2'.

        Live 2026-06-20: constraint_entropy_correlation and functional_fit_analysis
        were written as semicolon-chains; all output was inside a trailing comment,
        and both were flagged by the honesty checker as producing no real evidence.
        """
        # A compound statement (def/class/for/while/if/with/try) can NEVER legally
        # follow a ';' — 'import sys; def f(): pass' is an unconditional SyntaxError.
        # Coder models emit exactly this one-liner shape (live 2026-07-08). Split ONLY
        # those boundaries to newlines: always safe (the construct is otherwise broken),
        # and it fixes the body before the 3+-semicolon heuristic below even looks.
        body = re.sub(
            r";[ \t]*(?=(?:async\s+def|def|class|for|while|if|with|try)\b)",
            "\n", body,
        )
        if "\n" in body or body.count(";") < 3:
            return body
        lines = [part.strip() for part in body.split(";") if part.strip()]
        expanded = "\n".join(lines)
        # Safety net: if the naive split broke a string literal, fall back.
        try:
            compile(expanded, "<expand>", "exec")
        except SyntaxError:
            # Check if original was also invalid; if so, expanded is fine to
            # return (syntax checker downstream will catch it either way).
            try:
                compile(body, "<orig>", "exec")
                return body  # original was valid — don't break it
            except SyntaxError as _origse:
                # original was also broken; expanded is no worse
                log.debug(
                    f"[DREAM] neither the `;`-expanded body nor the original "
                    f"compiles; handing the expanded form to the syntax checker "
                    f"so it can report a per-line error: {_origse}"
                )
        return expanded

    @staticmethod
    def _experiment_script_relpath(name: str) -> str:
        fname = f"{name}.py" if name.startswith("exp_") else f"exp_{name}.py"
        return f"paper/experiments/{fname}"

    @staticmethod
    def _experiment_placeholder_error(raw_body: str, cleaned_body: str) -> str:
        raw = (raw_body or "").strip()
        body = (cleaned_body or "").strip()
        if not body:
            return ("ERROR: EXPERIMENT body is empty or only placeholder text. "
                    "Put the actual Python script after the |.")
        if body.startswith("<") and body.endswith(">"):
            return ("ERROR: my EXPERIMENT body was a placeholder, not real code. "
                    "Put the ACTUAL python script after the | - real imports, real "
                    "lines, and a print() of the result (or plt.savefig).")
        if raw.startswith("<") and raw.endswith(">"):
            return ("ERROR: my EXPERIMENT body was a placeholder, not real code. "
                    "Put the ACTUAL python script after the | - real imports, real "
                    "lines, and a print() of the result (or plt.savefig).")
        return ""

    @staticmethod
    def _check_def_swallowed_by_comment(body: str) -> str:
        """Detect when 'def' was swallowed into a '#' comment after semicolon expansion.

        Pattern: ASTRA writes 'import x; # comment; def foo(args): body'
        _expand_semicolon_body splits on ';', producing:
            line N: # comment   <-- def foo() is inside this comment; Python never sees it
            line N+1: body      <-- now at module scope with undefined variables
        ast.parse passes (NameError is runtime, not syntax), experiment fails at runtime.

        Fix: if 'def ' appears in the raw body text but the parsed AST contains no
        FunctionDef nodes, the def was swallowed. Error out with a FORGE-first message.
        """
        if "def " not in body:
            return ""
        try:
            tree = ast.parse(body)
        except SyntaxError:
            return ""  # syntax error caught downstream
        ast_defs = sum(1 for n in ast.walk(tree) if isinstance(n, ast.FunctionDef))
        if ast_defs == 0:
            return (
                "EXPERIMENT body contains 'def' but all function definitions were "
                "swallowed into '#' comments after semicolon expansion. "
                "This means my function definition ended up on a comment line and "
                "its body ran at module scope with undefined variables.\n"
                "FIX: use FORGE to write the script as a proper multi-line file first:\n"
                "  FORGE: paper/experiments/exp_<name>.py | <full script with real newlines>\n"
                "Then run it with: EXPERIMENT: <name>"
            )
        return ""

    @staticmethod
    def _experiment_syntax_error(body: str) -> str:
        try:
            ast.parse(body)
            return ""
        except SyntaxError as e:
            line = (e.text or "").rstrip()
            return (f"line {e.lineno}, col {e.offset}: {e.msg}"
                    + (f"\n  {line}" if line else ""))

    @staticmethod
    def _strip_trailing_prose(body: str) -> str:
        """Drop a trailing natural-language explanation the model appended AFTER a
        valid script. Coder/instruct models (qwen2.5-coder, 2026-07-08) reliably
        write correct code and then add an indented parenthetical like
        `        (This experiment will ...)` — which py-compiles as 'unexpected
        indent' and killed the experiment before it ran, every cycle. This peels
        ONLY clearly-prose trailing lines and ONLY if the remainder then parses, so
        it can never truncate real code (if the code itself is broken, the body is
        returned unchanged and the normal syntax error fires)."""
        s = (body or "").rstrip()
        if not s:
            return body
        try:
            ast.parse(s)
            return body  # already valid — never touch
        except SyntaxError as _prosese:
            log.debug(
                f"[DREAM] body does not parse as written; trying to peel a "
                f"trailing prose paragraph off the end: {_prosese}"
            )
        lines = s.split("\n")

        def _is_prose(ln: str) -> bool:
            t = ln.strip()
            if not t:
                return True
            if t.startswith("(") or t.startswith("#"):
                return True
            # a sentence: capitalized start, has spaces, ends in . or ), and shows
            # none of the obvious code tokens.
            if (re.match(r"^[A-Z][a-z]", t) and " " in t and t[-1] in ".)"
                    and not any(tok in t for tok in
                                ("=", "import ", "def ", "return ", "print(",
                                 "np.", "[", "]", ":", "()"))):
                return True
            return False

        end = len(lines)
        while end > 0 and _is_prose(lines[end - 1]):
            end -= 1
        if 0 < end < len(lines):
            candidate = "\n".join(lines[:end]).rstrip()
            try:
                ast.parse(candidate)
                return candidate
            except SyntaxError:
                return body
        return body

    @classmethod
    def _extract_missing_module(cls, text: str) -> str:
        match = re.search(
            r"No module named\s+['\"]?([A-Za-z_][A-Za-z0-9_]*)",
            str(text or ""),
        )
        return match.group(1) if match else ""

    @classmethod
    def _package_for_module(cls, module: str) -> str:
        module = (module or "").strip()
        if not cls._SAFE_PACKAGE_RE.match(module):
            return ""
        return cls._PACKAGE_ALIASES.get(module, module)

    @classmethod
    def _package_for_install_request(cls, package: str) -> str:
        package = (package or "").strip().strip("\"'`")
        if not cls._SAFE_PACKAGE_RE.match(package):
            return ""
        return cls._PACKAGE_ALIASES.get(package, package)

    @staticmethod
    def _install_failed(result: str) -> bool:
        upper = str(result or "").lstrip().upper()
        return upper.startswith("ERROR") or " | ERROR:" in upper

    # Regex for caught Python exception reports printed to stdout.
    # Matches: "AttributeError: ...", "An error occurred: ...",
    # "Error occurred", "error: 'function' object has no attribute ..."
    _CAUGHT_EXC_RE = re.compile(
        r"(?:"
        r"[Aa]n?\s+error\s+occurred"        # try/except print pattern
        r"|[A-Z][a-zA-Z]+(?:Error|Exception)\s*:"  # Python exc class
        r"|\bError occurred\b"
        r")",
        re.IGNORECASE,
    )

    def _experiment_crossfile_note(self, name: str, debug_output: str) -> str:
        """Run 34 (live 2026-07-10 18:38-19:12): `rp.compute(g)` failed
        identically in exp_verify_ripser_usage, exp_simple_betti_calculator
        AND _v2 -- 35 minutes spent renaming experiments around one broken
        line. Remember (exception, source line) across experiment names; on
        a repeat under a NEW name, say so and point at my own instruments."""
        m = re.search(r"Source\s*:\s*(.+)", debug_output or "")
        e = re.search(r"Exception\s*:\s*(.+)", debug_output or "")
        if not m or not e:
            return ""
        key = (e.group(1).strip(), " ".join(m.group(1).split()))
        seen = getattr(self, "_exp_fail_lines", None)
        if seen is None:
            seen = self._exp_fail_lines = {}
        names = seen.setdefault(key, set())
        prior = sorted(names - {name})
        names.add(name)
        if not prior:
            return ""
        return (f"\nCROSS-FILE REPEAT: this exact line already failed with the "
                f"same error in {', '.join(prior)}. Renaming the experiment "
                f"cannot fix the line -- change the LINE itself. Before "
                f"rewriting a library call from memory, check my own "
                f"instruments: GREP: astra_tools (a working Betti tool exists "
                f"at astra_tools/betti_calculator.py -- READ it first).")

    def _experiment_run_failed(self, result: str) -> bool:
        """Return True when a run result indicates the experiment failed.

        Covers three failure surfaces:
          1. _is_command_failure: ERROR/CRITICAL prefix, TRACEBACK, rc!=0 markers
          2. FAILED in the first 500 chars (pytest summary line, etc.)
          3. Caught exceptions: scripts that wrap their work in try/except and
             print the error instead of re-raising — rc=0 but scientifically failed.
             Detects "An error occurred: ...", "AttributeError: ...", etc.
        """
        receipt = getattr(result, "execution_receipt", None)
        if receipt is not None:
            try:
                validate_execution_receipt(receipt)
                return False
            except ReceiptError:
                return True
        text = str(result or "")
        if self._is_command_failure(text):
            return True
        upper = text.upper()
        if re.search(r"\bFAILED\b", upper[:500]):
            return True
        # Caught-exception detection: scan the first 600 chars for printed errors.
        if self._CAUGHT_EXC_RE.search(text[:600]):
            return True
        return False

    def _experiment_artifact_path(self, name: str) -> tuple[str, str]:
        paper = self._open_paper()
        # Artifacts live in paper/artifacts/ — separate from real data outputs
        # (paper/figures/).  This prevents follow-up experiments from loading
        # metadata like {"status": "failed", "attempts": 1} as data columns.
        artifacts_dir = os.path.join(paper.dir, "artifacts")
        os.makedirs(artifacts_dir, exist_ok=True)
        path = os.path.join(artifacts_dir, f"{name}.json")
        ref = os.path.relpath(path, self.brain.artificer.workspace).replace(os.sep, "/")
        return path, ref

    def _write_experiment_artifact(self, name: str, data: dict) -> str:
        path, ref = self._experiment_artifact_path(name)
        payload = {
            "name": name,
            "timestamp": datetime.datetime.now().isoformat(timespec="seconds"),
            **data,
        }
        tmp = path + ".tmp"
        try:
            if payload.get("execution_receipt") is not None:
                import tempfile
                checked = validate_execution_receipt(payload["execution_receipt"])
                runs = os.path.join(os.path.dirname(path), "runs")
                os.makedirs(runs, exist_ok=True)
                immutable = os.path.join(runs, checked["run_id"] + ".json")
                run_ref = os.path.relpath(immutable, self.brain.artificer.workspace).replace(os.sep, "/")
                payload["artifact_ref"] = run_ref
                text = json.dumps(payload, indent=2, ensure_ascii=True, allow_nan=False)
                fd, staged = tempfile.mkstemp(prefix=".run-", suffix=".tmp", dir=runs)
                try:
                    with os.fdopen(fd, "w", encoding="utf-8") as handle:
                        handle.write(text)
                        handle.flush()
                        os.fsync(handle.fileno())
                    # Atomic no-replace publication: a run ID must never change.
                    os.link(staged, immutable)
                except FileExistsError:
                    with open(immutable, encoding="utf-8") as handle:
                        existing = json.load(handle)
                    if existing != payload:
                        raise ValueError("immutable run ID already has different contents")
                finally:
                    os.unlink(staged)
                ref = run_ref
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=2, ensure_ascii=True, allow_nan=False)
                f.flush()
                os.fsync(f.fileno())
            _durable_replace(tmp, path)
        except Exception as e:  # noqa: BLE001
            return f"(artifact write failed: {e})"
        return ref

    def _experiment_record_provenance(self, result, claim, artifact_ref=""):
        """Select one source/claim-bound run; display text never supplies proof."""
        import hashlib
        from experiment_receipts import parse_measurements
        if not self._experiment_numeric_values(result):
            return {"verification": "legacy_unverified"}
        # Fail before opening an artifact if any claimed number is unlabelled.
        from experiment_receipts import her_command_lands, parse_record_measurements
        if her_command_lands():   # ASTRA_HER_COMMAND_LANDS: see experiment_receipts
            parse_record_measurements(result, (claim or {}).get("text", ""))
        else:
            parse_measurements(result, strict=True)
        paper = self._open_paper()
        artifacts = os.path.realpath(os.path.join(paper.dir, "artifacts"))
        paths = []
        script_bound = None
        ref_search = ""   # ASTRA_REF_FINDS_RUN: her reference, when it names no file and her runs were searched
        problem_at = {}
        from experiment_receipts import record_binds_run
        if artifact_ref and record_binds_run() and artifact_ref.strip().strip("`'\"").lower().endswith(".py"):
            # ASTRA_RECORD_BINDS_RUN: she cited the script she ran; its sealed runs, newest first.
            script_bound, paths = self._runs_of_script(artifacts, artifact_ref)
        elif artifact_ref:
            import uuid
            try:
                run_id = str(uuid.UUID(artifact_ref))
                paths = [os.path.join(artifacts, "runs", run_id + ".json")]
            except ValueError:
                candidate = os.path.realpath(os.path.join(self.brain.artificer.workspace, artifact_ref))
                if self._ref_finds_run_on():
                    # ASTRA_REF_FINDS_RUN (staged 24 Oct 2026; 0 = as before). 20:53: she cited
                    # "paper/artifacts/runs/<run_id>" -- inside her artifacts, but a placeholder -- and was told
                    # it must "stay inside". Now a run id anywhere in the reference is that run, and a reference
                    # inside paper/artifacts with no such file is looked up among her sealed runs; every number is
                    # still checked against the sealed stdout. A path outside paper/artifacts is refused as before.
                    paths, ref_search = self._ref_find_paths(artifacts, artifact_ref, candidate)
                else:
                    if os.path.commonpath([artifacts, candidate]) != artifacts or not candidate.endswith(".json"):
                        raise ReceiptError("artifact reference must stay inside this paper's artifacts")
                    paths = [candidate]
        else:
            for directory in (artifacts, os.path.join(artifacts, "runs")):
                if os.path.isdir(directory):
                    paths.extend(os.path.join(directory, name) for name in sorted(os.listdir(directory))
                                 if name.endswith(".json"))
        matches, problems = {}, []
        for path in paths:
            try:
                if os.path.commonpath([artifacts, os.path.realpath(path)]) != artifacts:
                    continue
                with open(path, encoding="utf-8") as handle:
                    payload = json.load(handle)
                if not isinstance(payload, dict) or payload.get("status") != "success":
                    continue
                receipt = validate_execution_receipt(payload.get("execution_receipt"))
                receipt = __import__("record_bind").late_bind(receipt, claim) if artifact_ref else receipt   # ASTRA_RECORD_LATE_BIND (Wren, 1 Dec 2026): only a run I named
                measurements = match_claim_measurements(receipt, claim["id"], claim["text"], result)
                # Scope the old literal check to the captured source of this run.
                import base64
                source = base64.b64decode(receipt["source"]["content_b64"]).decode("utf-8", errors="replace")
                literal = self._experiment_source_literal(result, source_text=source)
                if literal:
                    raise ReceiptError("claimed high-precision value is a literal in this run's captured source")
                immutable = os.path.join(artifacts, "runs", receipt["run_id"] + ".json")
                source_path = immutable if os.path.isfile(immutable) else path
                ref = os.path.relpath(source_path, self.brain.artificer.workspace).replace(os.sep, "/")
                matches[receipt["run_id"]] = {
                    "schema": receipt["schema"], "verification": "execution_receipt",
                    "run_id": receipt["run_id"], "source_sha256": receipt["source"]["sha256"],
                    "receipt_sha256": receipt["receipt_sha256"], "artifact_ref": ref,
                    "claim_sha256": hashlib.sha256(claim["text"].encode("utf-8")).hexdigest(),
                    "measurements": measurements, "execution_receipt": receipt,
                }
                if script_bound:
                    matches[receipt["run_id"]]["bound_from_script"] = script_bound
                    break   # newest sealed run of her script that shows her numbers
            except (OSError, ValueError, TypeError, KeyError) as error:
                problems.append(str(error) if not script_bound else
                                f"run {os.path.basename(path)[:8]} of {script_bound}: {error}")
                if ref_search:
                    problem_at[os.path.realpath(path)] = str(error)
        if script_bound and not matches:
            raise ReceiptError(f"I looked for these numbers in the {len(paths)} sealed run(s) of {script_bound} "
                               f"(newest first) and none shows them; newest says: {problems[0] if problems else '?'}; "
                               f"RECORD it with that run's numbers, or as reasoning")
        if ref_search:
            if len(matches) == 1:
                found = next(iter(matches.values()))
                found["ref_resolved_from"] = ref_search[:120]
                return found
            raise ReceiptError(self._ref_search_note(artifacts, claim, result, ref_search, matches, problem_at))
        if len(matches) == 1:
            return next(iter(matches.values()))
        if matches:
            raise ReceiptError("several runs match; add the exact RESULT_REF or RUN_ID as RECORD's fourth field")
        detail = problems[0] if artifact_ref and problems else "no structured run corroborates these exact claim-bound metric names"
        if artifact_ref and problems and len(paths) == 1 and not script_bound and self._ref_finds_run_on():
            printed = self._ref_run_prints(paths[0])   # ASTRA_REF_FINDS_RUN: what the run she cited printed
            if printed:
                detail += f" (that run printed: {printed})"
        raise ReceiptError(detail + "; legacy display artifacts remain unverified; use reasoning/literature or run a bound experiment")

    _REF_RUN_ID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")

    @staticmethod
    def _ref_finds_run_on() -> bool:
        """ASTRA_REF_FINDS_RUN (default 1; 0 = the old reference check, byte for byte)."""
        return os.environ.get("ASTRA_REF_FINDS_RUN", "1").strip().lower() not in ("0", "off", "false", "no")

    def _ref_find_paths(self, artifacts: str, artifact_ref: str, candidate: str):
        """ASTRA_REF_FINDS_RUN: (paths to check, ref_search). An existing .json inside paper/artifacts is used as
        cited; a run id anywhere in her text is that sealed run; any other reference inside paper/artifacts
        (a placeholder such as runs/<run_id>, a missing file) searches her sealed runs; outside is refused."""
        try:
            inside = os.path.commonpath([artifacts, candidate]) == artifacts
        except ValueError:   # another drive on Windows
            inside = False
        if inside and candidate.endswith(".json") and os.path.isfile(candidate):
            return [candidate], ""
        rid = self._REF_RUN_ID.search(artifact_ref or "")
        if rid:
            return [os.path.join(artifacts, "runs", rid.group().lower() + ".json")], ""
        if not inside:
            raise ReceiptError("artifact reference must stay inside this paper's artifacts")
        paths = []
        for directory in (artifacts, os.path.join(artifacts, "runs")):
            if os.path.isdir(directory):
                paths.extend(os.path.join(directory, name) for name in sorted(os.listdir(directory))
                             if name.endswith(".json"))
        return paths, artifact_ref

    def _ref_run_prints(self, path: str, limit: int = 160) -> str:
        """First printed line(s) of one sealed run, squeezed to one line ('' if unreadable)."""
        try:
            with open(path, encoding="utf-8") as handle:
                receipt = json.load(handle).get("execution_receipt") or {}
            text = " ".join(str(receipt.get("stdout") or "").split())
        except (OSError, ValueError, TypeError, AttributeError):
            return ""
        return text if len(text) <= limit else text[:limit] + f"…[+{len(text) - limit}c]"

    def _ref_search_note(self, artifacts, claim, result, ref_search, matches, problem_at) -> str:
        """ASTRA_REF_FINDS_RUN: the truthful refusal when her reference names no file: what she wrote, that her
        runs were searched, and the runs of this claim closest to her numbers with the RESULT_REF to cite."""
        import math
        cid = str((claim or {}).get("id") or "?")
        shown = ref_search.strip()[:80]
        if matches:
            refs = "; ".join(m["artifact_ref"] for m in list(matches.values())[:4])
            return (f"'{shown}' names no file in paper/artifacts, and {len(matches)} of my sealed {cid} runs show "
                    f"these numbers: {refs}; put the one I mean as RECORD's fourth field")
        mine = [v for v in self._experiment_numeric_values(result) if math.isfinite(v)]
        runs_dir = os.path.join(artifacts, "runs")
        ranked = []
        for name in (sorted(os.listdir(runs_dir)) if os.path.isdir(runs_dir) else []):
            if not name.endswith(".json"):
                continue
            path = os.path.join(runs_dir, name)
            try:
                with open(path, encoding="utf-8") as handle:
                    payload = json.load(handle)
                if not isinstance(payload, dict) or payload.get("status") != "success":
                    continue
                receipt = payload.get("execution_receipt") or {}
                if (receipt.get("claim_binding") or {}).get("claim_id") != cid:
                    continue
                stdout = str(receipt.get("stdout") or "")
            except (OSError, ValueError, TypeError, AttributeError):
                continue
            theirs = [v for v in self._experiment_numeric_values(stdout) if math.isfinite(v)]
            hits = sum(1 for v in mine if any(math.isclose(v, t, rel_tol=0.01, abs_tol=0.0) for t in theirs))
            ranked.append((hits, str(receipt.get("completed_at") or payload.get("timestamp") or ""), path, payload))
        ranked.sort(key=lambda item: (item[0], item[1]), reverse=True)
        lines = []
        for hits, _, path, payload in ranked[:2]:
            ref = "paper/artifacts/runs/" + os.path.basename(path)
            lines.append(f"{payload.get('name') or os.path.basename(path)[:8]} -> {ref} printed: "
                         f"{self._ref_run_prints(path, 120)}")
        why = problem_at.get(os.path.realpath(ranked[0][2]), "") if ranked and ranked[0][0] else ""
        note = (f"'{shown}' names no file in paper/artifacts (it is inside, but there is no such file), so I "
                f"looked through my sealed {cid} runs and none shows all of these numbers under these names")
        if why:
            note += f" (closest run: {why})"
        if lines:
            note += "; closest: " + " | ".join(lines) + "; RECORD with that RESULT_REF and the names it printed"
        else:
            note += f"; there is no sealed successful {cid} run yet, so EXPERIMENT it first"
        return note

    def _runs_named(self, artifacts: str, label: str):
        """ASTRA_RECORD_FINDS_RUN_BY_NAME: sealed successful run files whose EXPERIMENT name is `label` (or whose
        script is <label>.py / exp_<label>.py), newest first. Nothing is checked here; that is the caller's job."""
        want = str(label or "").strip().lower()
        runs_dir = os.path.join(artifacts, "runs")
        found = []
        for name in (sorted(os.listdir(runs_dir)) if want and os.path.isdir(runs_dir) else []):
            if not name.endswith(".json"):
                continue
            path = os.path.join(runs_dir, name)
            try:
                with open(path, encoding="utf-8") as handle:
                    payload = json.load(handle)
                if not isinstance(payload, dict) or payload.get("status") != "success":
                    continue
                receipt = validate_execution_receipt(payload.get("execution_receipt"))
            except (OSError, ValueError, TypeError, KeyError):
                continue
            base = str(receipt["source"]["path"] or "").replace("\\", "/").rsplit("/", 1)[-1].lower()
            if str(payload.get("name") or "").strip().lower() == want or base in (want + ".py", "exp_" + want + ".py"):
                found.append((float(receipt.get("completed_at") or 0), receipt["run_id"], path))
        return [(rid, p) for _, rid, p in sorted(found, reverse=True)]

    def _record_bind_by_name(self, result: str, claim, label: str):
        """ASTRA_RECORD_FINDS_RUN_BY_NAME: (run id that shows every number she wrote, '') or (None, note).
        The note is '' when no sealed run carries that name, so the old reasoning note stands unchanged."""
        try:
            artifacts = os.path.realpath(os.path.join(self._open_paper().dir, "artifacts"))
            runs = self._runs_named(artifacts, label)
        except Exception as error:  # noqa: BLE001 - the look-up failing leaves her RECORD exactly as before
            log.warning(f"[RECORD] run named {label!r} not looked up: {type(error).__name__}: {error}")
            return None, ""
        if not runs:
            return None, ""
        first_error = ""
        for run_id, _path in runs:
            try:
                self._experiment_record_provenance(result, claim, run_id)
                return run_id, ""
            except ReceiptError as error:
                first_error = first_error or str(error)
        cid = str((claim or {}).get("id") or "?")
        printed = self._ref_run_prints(runs[0][1])
        why = first_error.split("; legacy display")[0].strip()
        return None, (f"stored as reasoning, not checked against a run: my sealed run named {label} "
                      f"({runs[0][0][:8]}{f' and {len(runs) - 1} older' if len(runs) > 1 else ''}) "
                      f"does not show every number as written for {cid}: {why[:300]}"
                      + (f"; it printed: {printed}" if printed and "printed:" not in why else ""))

    def _runs_of_script(self, artifacts: str, cited: str):
        """ASTRA_RECORD_BINDS_RUN: (script path as she cited it, sealed successful run files of that exact script,
        newest first). Exact path match (relative to my workspace); a bare file name matches by name."""
        def norm(p):
            p = str(p or "").strip().strip("`'\"").replace("\\", "/")
            while p.startswith("./"):
                p = p[2:]
            p = p.lstrip("/")
            if p.lower().startswith("astra_workspace/"):
                p = p[len("astra_workspace/"):]
            return p
        want = norm(cited)
        by_name = "/" not in want
        runs_dir = os.path.join(artifacts, "runs")
        found = []
        for name in (sorted(os.listdir(runs_dir)) if os.path.isdir(runs_dir) else []):
            if not name.endswith(".json"):
                continue
            path = os.path.join(runs_dir, name)
            try:
                with open(path, encoding="utf-8") as handle:
                    payload = json.load(handle)
                if not isinstance(payload, dict) or payload.get("status") != "success":
                    continue
                receipt = validate_execution_receipt(payload.get("execution_receipt"))
            except (OSError, ValueError, TypeError, KeyError):
                continue
            have = norm(receipt["source"]["path"])
            if (have.rsplit("/", 1)[-1] == want) if by_name else (have == want):
                found.append((float(receipt.get("completed_at") or 0), path))
        if not found:
            raise ReceiptError(f"there is no sealed successful run of {want} in paper/artifacts/runs, so there is "
                               f"nothing to check these numbers against; EXPERIMENT it, or RECORD this as reasoning")
        return want, [p for _, p in sorted(found, reverse=True)]

    def _read_script_result_payload(self, name: str) -> Optional[dict]:
        paper = self._open_paper()
        paths = [
            self._experiment_artifact_path(name)[0],
            os.path.join(paper.experiments_dir, f"{name}.json"),
        ]
        for path in paths:
            if not os.path.exists(path):
                continue
            try:
                with open(path, "r", encoding="utf-8") as f:
                    payload = json.load(f)
            except Exception:  # noqa: BLE001
                _astra_silent_note('dream_exec.ChainExecutorMixin._read_script_result_payload', 1741)
                continue
            if isinstance(payload, dict) and not {"status", "attempts"} & set(payload):
                return payload
        return None

    def _has_successful_experiment_artifact(self) -> bool:
        """True when a durable result artifact proves an experiment already ran."""
        try:
            paper = self._open_paper()
            # Artifacts live in paper/artifacts/ (not paper/figures/ which is
            # for real data outputs). Fall back to figures_dir for projects
            # created before the path split.
            artifacts_dir = os.path.join(paper.dir, "artifacts")
            figures_dir = artifacts_dir if os.path.isdir(artifacts_dir) else paper.figures_dir
        except Exception:  # noqa: BLE001
            return False
        if not os.path.isdir(figures_dir):
            return False
        try:
            names = os.listdir(figures_dir)
        except Exception:  # noqa: BLE001
            return False
        for name in names:
            if not name.lower().endswith(".json"):
                continue
            path = os.path.join(figures_dir, name)
            try:
                with open(path, "r", encoding="utf-8") as f:
                    payload = json.load(f)
            except Exception:  # noqa: BLE001
                _astra_silent_note('dream_exec.ChainExecutorMixin._has_successful_experiment_artifact', 1772)
                continue
            if isinstance(payload, dict) and str(payload.get("status") or "").lower() == "success":
                return True
        return False

    @staticmethod
    def _experiment_numeric_values(text: str) -> list:
        """Whole numeric literals, excluding digits inside names such as betti0."""
        text = text.translate(str.maketrans({"\u2212": "-", "\ufe63": "-",
                                            "\uff0d": "-", "\uff0b": "+"}))
        # Conventional thousands formatting must not invent separate1/0 values.
        text = re.sub(r"(?:(?<![.])[-+]|(?<![\w.+-]))\d{1,3}(?:,\d{3})+(?:\.\d*)?"
                      r"(?:[eE][-+]?\d+)?(?!\w|\.\d)",
                      lambda match: match.group().replace(",", ""), text)
        pattern = (r"(?:(?<![.])[-+]|(?<![\w.+-]))(?:"
                   r"(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?"
                   r"|inf(?:inity)?|nan)(?!\w|\.\d)")
        values = []
        for token in re.findall(pattern, text, re.I):
            value = float(token)
            if value == 0 and any(char.isdecimal() and int(char) != 0
                                  for char in token.lower().split("e", 1)[0]):
                # A nonzero literal beyond float range cannot corroborate zero.
                value = float("nan")
            values.append(value)
        return values

    def _record_refusal_next(self, cid: str) -> str:
        """ASTRA_RECORD_REFUSAL_NEXT (default 1; 0 = bare refusal as before).
        A refused RECORD names the exact move that makes it recordable (live
        2026-10-14 C10 loop: the refusal said only 'run EXPERIMENT
        name@claim_id', the obligation stayed open, nothing changed)."""
        if os.environ.get("ASTRA_RECORD_REFUSAL_NEXT", "1") == "0":
            return ""
        try:
            import continuity as _ct
            ws = self.brain.artificer.workspace
            runs = os.path.join(ws, "paper", "artifacts", "runs")
            best = None
            for fn in (os.listdir(runs) if os.path.isdir(runs) else []):
                if not fn.endswith(".json"):
                    continue
                try:
                    with open(os.path.join(runs, fn), encoding="utf-8") as fh:
                        run = json.load(fh)
                except (OSError, ValueError):
                    continue
                if isinstance(run, dict) and run.get("status") == "success":
                    k = str(run.get("timestamp") or "")
                    if best is None or k > best[0]:
                        best = (k, run, "paper/artifacts/runs/" + fn)
            if not best:
                return ""
            blk = _ct._record_blocker(str(best[1].get("name") or ""), best[2], cid, workspace=ws)
            if not blk:
                return ""
            return (f" WHY: {blk['reason']} NEXT (exact): {blk['required']}"
                    f" -> then {blk['then']}")
        except Exception:  # noqa: BLE001
            return ""

    def _record_experiment_numeric_error(self, result: str, claim=None, artifact_ref=""):
        """Every finite claimed number needs successful printed-output support.

        This checks numerical corroboration, not metric identity or causality.
        Qualitative notes remain subject to the separate successful-run guard.
        """
        import math
        recorded = self._experiment_numeric_values(result)
        if not recorded:
            return None
        if any(not math.isfinite(number) for number in recorded):
            return ("ERROR: non-finite or unrepresentable values cannot be recorded as experimental "
                    "measurements. Nothing was recorded.")
        if claim is None:
            return "ERROR: numerical experiment evidence requires an exact claim-bound structured receipt."
        try:
            self._experiment_record_provenance(result, claim, artifact_ref)
        except ReceiptError as error:
            return f"ERROR: {error}. Nothing was recorded."
        return None

    def _printed_experiment_numbers(self) -> list:
        """Legacy diagnostic view, NEVER an experimental admission authority.

        Numeric values actually PRINTED by this project's successful
        experiments. Used to corroborate a RECORDed numeric result so a
        confabulated number (one no experiment produced) can be caught.

        Only the printed BODY is scanned -- the '=== RUN ... (rc=0, 11.45s) ==='
        header and timing/path noise are stripped -- so incidental numbers do
        not falsely corroborate. Live 2026-07-08: I FORGEd a tool returning a
        hardcoded value and could have RECORDed any number; nothing tied the
        recorded figure to real output."""
        import math
        nums: list = []
        try:
            paper = self._open_paper()
            artifacts_dir = os.path.join(paper.dir, "artifacts")
            figures_dir = artifacts_dir if os.path.isdir(artifacts_dir) else paper.figures_dir
        except Exception:  # noqa: BLE001
            return nums
        if not os.path.isdir(figures_dir):
            return nums
        try:
            names = os.listdir(figures_dir)
        except Exception:  # noqa: BLE001
            return nums
        for name in names:
            if not name.lower().endswith(".json"):
                continue
            try:
                with open(os.path.join(figures_dir, name), encoding="utf-8") as f:
                    payload = json.load(f)
            except Exception:  # noqa: BLE001
                _astra_silent_note('dream_exec.ChainExecutorMixin._printed_experiment_numbers', 1854)
                continue
            if not (isinstance(payload, dict)
                    and str(payload.get("status") or "").lower() == "success"):
                continue
            output = payload.get("run_output")
            if not isinstance(output, str):
                continue
            # A plain-text legacy envelope cannot disambiguate repeated markers.
            # Do not choose a diagnostic occurrence as the successful stdout.
            stripped = [line.strip() for line in output.splitlines()]
            if any(sum(line.startswith(marker) for line in stripped) > 1
                   for marker in ("STDOUT:", "STDERR:")):
                continue
            body_lines = []
            in_stderr = False
            for line in output.splitlines():
                s = line.strip()
                # Coder emits STDERR before STDOUT. Its whole block is diagnostic.
                if s.startswith("STDERR:"):
                    in_stderr = True
                    continue
                if s.startswith("STDOUT:"):
                    in_stderr = False
                    line = s[len("STDOUT:"):]
                    s = line.strip()
                if in_stderr or s.startswith("=== RUN") \
                        or s.startswith("File \"") or s.startswith("Traceback"):
                    continue
                # These counts are introduced by Coder._excerpt_output.
                if re.fullmatch(r"\.\.\. \[\d+ (?:more lines omitted|middle bytes "
                                r"omitted; showing head and tail)\] \.\.\.", s):
                    continue
                body_lines.append(line)
            body = "\n".join(body_lines)
            nums.extend(number for number in self._experiment_numeric_values(body)
                        if math.isfinite(number))
        return nums

    @staticmethod
    def _atomic_write_text(path: str, text: str) -> None:
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        tmp = path + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(text)
                f.flush()
                os.fsync(f.fileno())
            _durable_replace(tmp, path)
        except Exception as _e:
            log.warning(f"[dream_exec] atomic file write failed: {_e}")
            try:
                os.unlink(tmp)
            except OSError:
                # The write above already failed and is re-raised just below:
                # the .tmp may never have been created, or is still held open
                # by the writer that just failed. Removing it is opportunistic
                # tidying and must never replace the real error with an
                # unlink error.
                pass
            raise

    def _append_line_atomic(self, path: str, line: str) -> None:
        existing = ""
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                existing = f.read()
        sep = "" if not existing or existing.endswith("\n") else "\n"
        self._atomic_write_text(path, f"{existing}{sep}{line.rstrip()}\n")

    @staticmethod
    def _debug_summary(debug_res: str, run_res: str = "") -> str:
        from config import CONFIG as _CFG
        _cap = getattr(getattr(_CFG, 'dream', None), 'max_debug_summary_chars', 4096)
        text = str(debug_res or "").strip()
        wanted = []
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith(("Exception", "File", "Function", "Line", "Source")):
                wanted.append(stripped)
        if wanted:
            summary = " | ".join(wanted)
        else:
            lines = [line.strip() for line in (text or str(run_res)).splitlines() if line.strip()]
            summary = " | ".join(lines[-8:])  # raised from 4 to 8 lines
        return summary[:_cap]

    def _run_experiment_with_dependency_retry(self, fname: str) -> tuple:
        installed = []
        run_res = self.brain.coder.run(fname)
        if not self._experiment_run_failed(run_res):
            return run_res, installed, False, ""

        module = self._extract_missing_module(run_res)
        if not module:
            return run_res, installed, False, ""

        package = self._package_for_module(module)
        if not package:
            return run_res, installed, False, (
                f"ERROR: missing module '{module}' did not normalize to a safe "
                "single package name; install manually."
            )

        install_res = self.brain.artificer.install_package(package)
        installed.append({
            "module": module,
            "package": package,
            "result": str(install_res),
        })
        if self._install_failed(install_res):
            return run_res, installed, False, str(install_res)

        return self.brain.coder.run(fname), installed, True, ""

    def _record_experiment_limitation(self, name: str, attempts: int, debug_res: str,
                                      artifact_ref: str) -> None:
        try:
            paper = self._open_paper()
            paper.record_limitation(
                f"EXPERIMENT '{name}' failed {attempts}x. "
                f"{self._debug_summary(debug_res)} "
                f"Result artifact: {artifact_ref}."
            )
            paper.save()
        except Exception as _rle:  # noqa: BLE001
            log.debug(
                f"[DREAM] could not record the EXPERIMENT {name!r} limitation in "
                f"the paper; the experiment verdict itself is unaffected: {_rle}"
            )

    def _lessons_path(self) -> str:
        """Return the single durable lessons file used by read and write paths."""
        project_cfg = getattr(getattr(self, "cfg", None), "project", None)
        path = getattr(project_cfg, "lessons_path", None)
        if path:
            return path
        workspace = getattr(getattr(self.brain, "artificer", None), "workspace", "")
        if workspace:
            return os.path.join(os.path.dirname(os.path.abspath(workspace)), "lessons_learned.txt")
        return "lessons_learned.txt"


    def _si_auto_shadow_merge(self, target_file: str) -> str:
        """D3: if shadow_candidates hold >=2 patches for this SI target, race them.

        Best-effort; never blocks the SI arc. Kill-switch ASTRA_SI_AUTO_SHADOW=0.
        """
        if os.environ.get("ASTRA_SI_AUTO_SHADOW", "1") != "1":
            return ""
        try:
            import json as _js
            import subprocess as _sp
            cand_dir = os.path.join(self.brain.artificer.workspace, "shadow_candidates")
            if not os.path.isdir(cand_dir):
                return ""
            matches = []
            for name in os.listdir(cand_dir):
                if not name.endswith(".json"):
                    continue
                path = os.path.join(cand_dir, name)
                try:
                    data = _js.loads(_Path(path).read_text(encoding="utf-8"))
                except Exception:
                    _astra_silent_note('dream_exec.ChainExecutorMixin._si_auto_shadow_merge', 2018)
                    continue
                tf = str(data.get("target_file", "")).replace("\\", "/").lstrip("./")
                want = str(target_file).replace("\\", "/").lstrip("./")
                if tf == want or tf.endswith("/" + want) or want.endswith("/" + tf):
                    matches.append(path)
            if len(matches) < 2:
                return ""
            tool = os.path.join(self._root, "tools", "multi_shadow.py")
            if not os.path.isfile(tool):
                return ""
            r = _sp.run(
                [sys.executable, tool, "--candidates", cand_dir, "--json"],
                capture_output=True, text=True, cwd=self._root, timeout=600,
            )
            tail = (r.stdout or r.stderr or "")[-600:]
            status = "promoted" if r.returncode == 0 else "no-winner-or-error"
            log.info(f"[SI_AUTO_SHADOW] {status} for {target_file} rc={r.returncode}")
            return (
                f"\n[SI_AUTO_SHADOW] multi_shadow raced {len(matches)} candidates "
                f"for {target_file} → {status}.\n{tail}"
            )
        except Exception as _e:  # noqa: BLE001
            log.warning(f"[SI_AUTO_SHADOW] skipped: {_e}")
            return ""




    def _normalize_write_target(self, target: str) -> str:
        """Flatten astra_tools/pkg/name.py -> astra_tools/name.py (avoid package clash)."""
        t = str(target or "").replace("\\", "/").strip().lstrip("/")
        if t.startswith("astra_tools/") and t.count("/") >= 2:
            base = t.rsplit("/", 1)[-1]
            if base.endswith(".py"):
                return "astra_tools/" + base
        return t

    def _try_promote_patch_to_write(self, target: str, old_text: str, new_text: str):
        """Ticket 2: PATCH missing file + ALL/empty old -> WRITE (real body)."""
        old = str(old_text or "").strip()
        new = str(new_text or "").strip()
        _ALL = {
            "all", "*", "full", "entire file", "whole file", "the entire file",
            "<all>", "<entire file>", "everything",
        }
        if old and old.lower() not in _ALL:
            return None
        if not new:
            return None
        try:
            if self._si_looks_like_placeholder(new):
                return None
        except Exception as _phe:  # noqa: BLE001
            log.debug(
                f"[DREAM] placeholder check on the PATCH body failed, so the "
                f"promotion to WRITE continues with the body as given: {_phe}"
            )
        tgt = self._normalize_write_target(target)
        cands = []
        try:
            ws = getattr(getattr(self, "brain", None), "artificer", None)
            ws = getattr(ws, "workspace", "") or ""
            if ws:
                cands.append(os.path.join(ws, *tgt.replace("\\", "/").split("/")))
        except Exception as _wse:  # noqa: BLE001
            log.debug(
                f"[DREAM] no artificer workspace to resolve {tgt!r} against, so "
                f"only the project-root candidate below is tried: {_wse}"
            )
        cands.append(os.path.join(self._root, *tgt.replace("\\", "/").split("/")))
        if any(os.path.isfile(p) for p in cands):
            return None
        return f"WRITE: {tgt} | {new}"


    def _si_stuck_k(self) -> int:
        """Consecutive zero-byte SI failures before auto --rollback (default 3)."""
        try:
            return max(1, int(os.environ.get("ASTRA_SI_STUCK_K", "3")))
        except (TypeError, ValueError):
            return 3

    def _si_snap_path(self) -> str:
        return os.path.join(self._root, "tools", ".self_mod_snapshot.json")

    def _si_load_raw_snap(self):
        try:
            with open(self._si_snap_path(), encoding="utf-8") as fh:
                data = json.load(fh)
            return data if isinstance(data, dict) else None
        except Exception:  # noqa: BLE001
            return None

    def _si_save_snap(self, snap) -> None:
        if not isinstance(snap, dict):
            return
        try:
            self._atomic_write_text(
                self._si_snap_path(),
                json.dumps(snap, indent=2, ensure_ascii=False),
            )
        except Exception as _sse:  # noqa: BLE001
            log.debug(
                f"[SI] snapshot save skipped (_atomic_write_text already logged "
                f"the cause); the copy on disk keeps its previous state: {_sse}"
            )

    @staticmethod
    def _si_looks_like_placeholder(text: str) -> bool:
        t = str(text or "").strip()
        if not t:
            return True
        low = t.lower()
        if "placeholder" in low or t in (".", "...", "...", "???", "TODO"):
            return True
        if t.startswith("<") and t.endswith(">") and len(t) < 120:
            return True
        if "<exact" in low or "<the " in low or "<real " in low:
            return True
        return False

    def _si_target_region_bytes(self, content: str, max_chars: int = 480) -> str:
        """Real file bytes a 7B can copy -- first solid region of the target."""
        if not content:
            return ""
        stripped = content.lstrip()
        for q in (chr(34) * 3, chr(39) * 3):
            if stripped.startswith(q):
                end = stripped.find(q, 3)
                if end > 3:
                    chunk = stripped[: end + 3]
                    return chunk if len(chunk) <= max_chars else chunk[:max_chars]
        out, n = [], 0
        for ln in content.splitlines():
            if not ln.strip():
                if out:
                    break
                continue
            out.append(ln)
            n += len(ln) + 1
            if len(out) >= 8 or n >= max_chars:
                break
        region = "\n".join(out)
        return region[:max_chars] if region else content[: min(max_chars, len(content))]

    def _si_ensure_task_old_text(self, snap):
        """Guarantee task_old_text is real on-disk bytes (7B can copy; not invent)."""
        if not isinstance(snap, dict):
            return snap
        existing = str(snap.get("task_old_text") or "")
        if existing and not self._si_looks_like_placeholder(existing):
            return snap
        tgt = str(snap.get("target_file") or "").replace("\\", "/").strip()
        try:
            task = self._si_queue_head()
        except Exception:  # noqa: BLE001
            task = None
        if (task and str(task.get("target_file") or "").replace("\\", "/") == tgt
                and task.get("old_text")
                and not self._si_looks_like_placeholder(str(task.get("old_text")))):
            snap["task_old_text"] = task["old_text"]
            snap["task_instruction"] = task.get(
                "instruction", snap.get("task_instruction", ""))
            if task.get("id"):
                snap["task_id"] = task["id"]
            snap["task_old_text_source"] = "queue"
            _nt2 = str(
                task.get("new_text_hint")
                or task.get("new_text")
                or task.get("replacement")
                or ""
            ).strip()
            if _nt2 and not self._si_looks_like_placeholder(_nt2):
                snap["task_new_text"] = _nt2
            self._si_save_snap(snap)
            return snap
        if not tgt:
            return snap
        path = os.path.join(self._root, *tgt.split("/"))
        try:
            with open(path, encoding="utf-8") as fh:
                content = fh.read()
        except OSError:
            return snap
        region = self._si_target_region_bytes(content)
        if region and region in content:
            snap["task_old_text"] = region
            snap["task_old_text_source"] = "auto_target_region"
            if not snap.get("task_instruction"):
                snap["task_instruction"] = (
                    "Copy the EXACT old_text shown (real file bytes). "
                    "Replace with my real new bytes -- never angle-bracket placeholders."
                )
            self._si_save_snap(snap)
        return snap

    def _si_note_zero_byte_fail(self, reason: str):
        """Increment zero-byte fail counter; auto-abandon at K. Return msg or None."""
        snap = self._si_load_raw_snap()
        if not snap:
            return None
        try:
            if self._si_task_edit_applied(snap):
                if int(snap.get("zero_byte_fails", 0) or 0):
                    snap["zero_byte_fails"] = 0
                    self._si_save_snap(snap)
                return None
        except Exception as _zbe:  # noqa: BLE001
            log.debug(
                f"[SI] could not tell whether the apprentice edit already "
                f"landed, so this zero-byte failure is counted as normal: {_zbe}"
            )
        n = int(snap.get("zero_byte_fails", 0) or 0) + 1
        snap["zero_byte_fails"] = n
        snap["last_zero_byte_reason"] = str(reason or "")[:200]
        self._si_save_snap(snap)
        try:
            log.warning(
                f"[SI] zero-byte fail {n}/{self._si_stuck_k()}: {reason}"
            )
        except Exception:  # noqa: BLE001
            # This guards the log call itself: a logging handler that blows up
            # (closed stream, un-encodable char on a Windows console) must not
            # take the stuck-arc counter with it -- the increment above is
            # already persisted by _si_save_snap.
            _astra_silent_note('dream_exec.ChainExecutorMixin._si_note_zero_byte_fail', 2240)
        if n < self._si_stuck_k():
            return None
        return self._si_auto_abandon_stuck(snap, reason)

    def _si_nothing_to_roll_back(self, snap) -> bool:
        """The snapshot's edit is provably not on disk, so an unverified
        --rollback loses nothing. Off with ASTRA_SI_ABANDON_UNAPPLIED=0."""
        if os.environ.get("ASTRA_SI_ABANDON_UNAPPLIED", "1") != "1":
            return False
        snap = snap or {}
        tgt = str(snap.get("target_file") or "").strip()
        old = str(snap.get("task_old_text") or "")
        new = str(snap.get("task_new_text") or "")
        if not tgt or not old.strip():
            return False
        try:
            with open(os.path.join(self._root, *tgt.replace("\\", "/").split("/")),
                      encoding="utf-8") as fh:
                body = fh.read()
        except OSError:
            return False
        return old in body and (not new.strip() or new not in body)

    def _si_auto_abandon_stuck(self, snap, reason: str) -> str:
        """K zero-byte fails -> --rollback, clear snapshot, abandon theme, free mode."""
        import subprocess as _sp_ab
        desc = str((snap or {}).get("description") or "?")
        tgt = str((snap or {}).get("target_file") or "?")
        k = self._si_stuck_k()
        ckpt_tool = os.path.join(self._root, "tools", "self_checkpoint.py")
        out_bits = []
        rollback_ok = False
        if os.path.isfile(ckpt_tool):
            try:
                r = _run_checkpoint([sys.executable, ckpt_tool, "--rollback"], self._root)
                rollback_ok = r.returncode == 0
                out_bits.append((r.stdout or "") + (r.stderr or ""))
            except Exception as _e:  # noqa: BLE001
                out_bits.append(f"checkpoint invoke failed: {_e}")
        if not rollback_ok and self._si_nothing_to_roll_back(snap):
            out_bits.append("rollback unverified, but the edit is not on disk: nothing to restore")
            log.warning(f"[SI] stuck arc on {tgt!r}: rollback unverified, edit not on disk; abandoning")
            rollback_ok = True
        if not rollback_ok:
            return (f"BLOCKED_EVAL_UNAVAILABLE: rollback of {tgt!r} was not verified; "
                    "snapshot and queue preserved. Manual source review required. "
                    + " | ".join(out_bits)[:500])
        snap_p = self._si_snap_path()
        if os.path.exists(snap_p):
            _stamp = datetime.datetime.now().strftime("%Y-%m-%dT%H%M%S")
            _stale = snap_p[:-5] + f".abandoned-{_stamp}.json"
            try:
                os.rename(snap_p, _stale)
                out_bits.append(f"snapshot archived to {os.path.basename(_stale)}")
            except Exception:  # noqa: BLE001
                try:
                    os.unlink(snap_p)
                    out_bits.append("snapshot unlinked")
                except Exception as _e2:  # noqa: BLE001
                    out_bits.append(f"snapshot clear failed: {_e2}")
        tid = (snap or {}).get("task_id")
        if tid:
            try:
                tasks = self._si_queue_load()
                for t in tasks:
                    if str(t.get("id")) == str(tid) and not t.get("done"):
                        t["done"] = f"abandoned: stuck auto-rollback ({reason})"
                        t["status"] = "abandoned"
                self._si_queue_save(tasks)
            except Exception as _qde:  # noqa: BLE001
                log.debug(
                    f"[SI] could not mark queue task {tid} abandoned; the rollback "
                    f"and snapshot archive above already happened, so the task is "
                    f"simply left open: {_qde}"
                )
        try:
            import themes as _themes
            ws = getattr(getattr(self, "brain", None), "artificer", None)
            ws = getattr(ws, "workspace", "") or ""
            if ws:
                _themes.record_abandoned(
                    ws,
                    f"SI:{tgt}:{desc}"[:80],
                    reason=(
                        f"stuck arc auto-rollback after {k} zero-byte fails: "
                        f"{reason}"
                    )[:160],
                )
        except Exception as _the:  # noqa: BLE001
            log.debug(
                f"[SI] themes.record_abandoned skipped for {tgt!r}; only the "
                f"theme note is missing, the abandon itself stands: {_the}"
            )
        # Cooldown so CODE_BUG history cannot re-elevate the same arc immediately
        try:
            from continuity import record_si_abandon as _rsi_ab
            _rsi_ab(
                root=self._root,
                target_file=tgt,
                error_type=str((snap or {}).get("error_type") or ""),
                reason=f"zero-byte stuck auto-rollback: {reason}"[:200],
            )
        except Exception as _cde:  # noqa: BLE001
            log.debug(
                f"[SI] abandon cooldown not recorded for {tgt!r}; CODE_BUG may "
                f"re-elect the same arc on the next cycle: {_cde}"
            )
        detail = " | ".join(
            x.strip() for x in out_bits if x and str(x).strip()
        )[:500]
        msg = (
            f"ABANDONED: self-improve arc targeting {tgt!r} ({desc!r}) hit "
            f"{k} consecutive zero-byte failures ({reason}). "
            f"AUTO SELF_IMPROVE: --rollback executed; snapshot cleared; "
            f"returning to normal mode. Do not re-open this vague arc -- "
            f"stage a concrete PATCH (real old|new bytes) first.\n"
            f"detail: {detail}"
        )
        try:
            log.warning(f"[SI] {msg[:300]}")
        except Exception:  # noqa: BLE001
            # Guards the log call itself: the rollback, the snapshot archive and
            # the queue update all already ran, and the same text is returned to
            # the caller below, so a broken handler must not abort the abandon.
            _astra_silent_note('dream_exec.ChainExecutorMixin._si_auto_abandon_stuck', 2367)
        return msg


    def _si_reconcile_inflight(self):
        """Validate the in-flight SELF_IMPROVE snapshot; quarantine stale ones.

        Returns (snapshot_dict, "") when a VALID session is in flight, else
        (None, note). E-P3-18 (2026-07-09): the SECOND natural ignition
        (04:06, target 'astra_v4/compass.py') was snapshotted by a
        long-running instance whose code predated the E-P3-17 snapshot-time
        gate -- a phantom orphan landed anyway. Orphans silently reroute
        whitelisted PATCHes through the SI path under a wrong description,
        and leave a stale pre_commit that --rollback would hard-reset the
        tree to. So EVERY SI touchpoint now revalidates the snapshot against
        the same gate; failures are archived by rename (this mount forbids
        deletes) and the note teaches the fresh-start syntax.
        """
        _snap_p = os.path.join(self._root, "tools", ".self_mod_snapshot.json")
        try:
            if not os.path.exists(_snap_p):
                return None, ""
        except Exception:  # noqa: BLE001
            return None, ""
        _meta = {}
        _valid = False
        _reason = "the snapshot file is unreadable"
        try:
            with open(_snap_p, encoding="utf-8") as _fh:
                _loaded = json.loads(_fh.read())
            if isinstance(_loaded, dict):
                _meta = _loaded
                _target = str(_loaded.get("target_file", "")).replace("\\", "/").strip()
                while _target.startswith("./"):
                    _target = _target[2:]
                if not _target:
                    _reason = "it names no target file"
                else:
                    try:
                        import self_judgment as _sj_rec
                        _wl_advisory = _sj_rec.allowlist_advisory()
                    except Exception:
                        _wl_advisory = False
                    if (_target not in self._si_effective_whitelist()
                            and not _wl_advisory and not __import__('her_way').on('ASTRA_SELF_EDIT_OPEN')):   # audit A4
                        _reason = (f"target {_target!r} is not in the current "
                                   f"self-modification whitelist")
                    elif not os.path.exists(os.path.join(self._root, *_target.split("/"))):
                        _reason = f"target {_target!r} does not exist on disk"
                    else:
                        _valid = True
                    # Run 31: a session un-patched after TTL (default 2h) is a
                    # zombie -- 12 banner-cycles proved I saw the reminder
                    # but had no concrete edit to make. Expire it honestly.
                    try:
                        _ttl = float(os.environ.get("ASTRA_SI_INFLIGHT_TTL", "7200"))
                        _ts = datetime.datetime.fromisoformat(
                            str(_loaded.get("timestamp", "")))
                        _age = (datetime.datetime.now() - _ts).total_seconds()
                        if _age > _ttl and not self._si_task_edit_applied(_loaded):
                            # Run 44: a session whose apprentice byte-edit is
                            # ALREADY on disk is not a zombie -- it is
                            # finished-but-unclosed (live 2026-07-12: A1's
                            # replacement landed but a write error masked the
                            # success, and TTL expiry would have discarded a
                            # completed arc). Such sessions stay open so
                            # --post can judge and close them honestly.
                            _valid = False
                            _reason = (f"it expired un-patched after "
                                       f"{_age/3600:.1f}h (limit {_ttl/3600:.1f}h). "
                                       f"Elect SELF_IMPROVE again only when I "
                                       f"already know the exact PATCH I will make")
                    except (ValueError, TypeError) as _tsr:
                        # unparseable timestamp -> never expire
                        log.debug(
                            f"[SI] in-flight snapshot has no readable timestamp, so the TTL "
                            f"expiry check is skipped and the arc stays open: {_tsr}"
                        )
                    # Attempts ceiling: the 2h wall-clock TTL above is far too
                    # slow at ~5min/cycle (a snapshot I cannot complete
                    # deadlocks ~24 cycles). Expire on a COUNT of unresolved
                    # cycles too. Counter bumped once/cycle by
                    # _si_inflight_banner; an already-applied edit is exempt.
                    if _valid:
                        try:
                            _max_att = self._si_max_unresolved_cycles()
                            _att = int(_loaded.get("attempts", 0))
                            if (_att >= _max_att
                                    and not self._si_task_edit_applied(_loaded)):
                                _valid = False
                                _reason = (
                                    f"it failed to complete after {_att} unresolved "
                                    f"cycles (limit {_max_att}); auto-abandoned to "
                                    f"free the loop. Elect SELF_IMPROVE again only "
                                    f"when I already know the exact PATCH bytes")
                        except (ValueError, TypeError) as _attce:
                            log.debug(
                                f"[SI] attempts/limit are not readable as integers, so the "
                                f"unresolved-cycle ceiling is not applied to this snapshot: "
                                f"{_attce}"
                            )
            else:
                _reason = "the snapshot is not a JSON object"
        except Exception as _e:  # noqa: BLE001
            _reason = f"the snapshot file is unreadable ({_e})"
        if _valid:
            # Real bytes for the 7B + stuck-arc bound
            try:
                _meta = self._si_ensure_task_old_text(_meta) or _meta
            except Exception as _bte:  # noqa: BLE001
                log.debug(
                    f"[SI] could not attach real target bytes to the snapshot; the "
                    f"banner falls back to the metadata already in _meta: {_bte}"
                )
            try:
                _zbf = int(_meta.get("zero_byte_fails", 0) or 0)
            except (TypeError, ValueError):
                _zbf = 0
            if _zbf >= self._si_stuck_k():
                _aban = self._si_auto_abandon_stuck(
                    _meta, _meta.get("last_zero_byte_reason") or "stuck threshold")
                return None, _aban
            return _meta, ""
        _stamp = datetime.datetime.now().strftime("%Y-%m-%dT%H%M%S")
        _stale_p = _snap_p[:-5] + f".stale-{_stamp}.json"
        try:
            os.rename(_snap_p, _stale_p)
            _where = os.path.basename(_stale_p)
        except Exception as _e:  # noqa: BLE001
            _where = f"nowhere (rename failed: {_e}; treat the file as void)"
        _note = (
            f"NOTE: an in-flight self-improve snapshot "
            f"({_meta.get('description', '?')!r} targeting "
            f"{_meta.get('target_file', '?')}, taken "
            f"{_meta.get('timestamp', '?')}) failed today's target gate -- "
            f"{_reason} -- and was archived to {_where}. No self-improve "
            f"session is active; start fresh with "
            f"SELF_IMPROVE: <whitelisted_target> | <description>."
        )
        try:
            log.warning(f"[dream_exec] E-P3-18 quarantined stale SI snapshot: {_note}")
        except Exception:  # noqa: BLE001
            # Guards the log call itself: the snapshot was already renamed out of
            # the way above and _note is returned to the caller either way, so a
            # failing logging handler must not undo the quarantine.
            _astra_silent_note('dream_exec.ChainExecutorMixin._si_reconcile_inflight', 2506)
        # Attempts-ceiling / TTL abandon: cool the target so CODE_BUG does not
        # immediately re-open a new snapshot (limit-cycle).
        try:
            if "auto-abandoned" in str(_reason).lower() or "expired un-patched" in str(_reason).lower():
                from continuity import record_si_abandon as _rsi_q
                _rsi_q(
                    root=self._root,
                    target_file=str(_meta.get("target_file") or ""),
                    error_type=str(_meta.get("error_type") or ""),
                    reason=str(_reason)[:200],
                )
        except Exception as _cqe:  # noqa: BLE001
            log.debug(
                f"[SI] abandon cooldown not recorded for the quarantined "
                f"snapshot; CODE_BUG may re-open the same target at once: {_cqe}"
            )
        return None, _note



    def _si_max_unresolved_cycles(self) -> int:
        """CONFIG.security.si_max_unresolved_cycles (default 5); env overrides.

        Live 2026-07-30: hard-coded limit 3 < minimum 4-cycle arc, so every
        snapshot was quarantined before PATCH/--post. ADVICE_FOR_GROK run2 §3.2.
        """
        try:
            import os as _os
            if "ASTRA_SI_INFLIGHT_MAX_ATTEMPTS" in _os.environ:
                return max(1, int(_os.environ["ASTRA_SI_INFLIGHT_MAX_ATTEMPTS"]))
        except (ValueError, TypeError) as _envr:
            log.debug(
                f"[SI] ASTRA_SI_INFLIGHT_MAX_ATTEMPTS is not a usable integer; "
                f"falling through to CONFIG.security then the default: {_envr}"
            )
        try:
            from config import CONFIG
            v = getattr(
                getattr(CONFIG, "security", None),
                "si_max_unresolved_cycles",
                None,
            )
            if v is not None:
                return max(1, int(v))
        except Exception as _cfge:  # noqa: BLE001
            log.debug(
                f"[SI] CONFIG.security.si_max_unresolved_cycles unreadable; "
                f"using the built-in default returned below: {_cfge}"
            )
        return 5

    def _si_bump_attempts(self) -> bool:
        """Increment the in-flight snapshot's unresolved-cycle counter and
        persist it atomically. Returns True once it reaches
        ASTRA_SI_INFLIGHT_MAX_ATTEMPTS, so the caller re-runs the reconcile
        gate (which quarantines it and unlocks the mode). Called once per
        architect cycle from _si_inflight_banner. An arc whose byte-edit is
        already on disk is exempt -- it is finished-but-unclosed; let --post
        judge it. Never raises."""
        _snap_p = os.path.join(self._root, "tools", ".self_mod_snapshot.json")
        try:
            if not os.path.exists(_snap_p):
                return False
            with open(_snap_p, encoding="utf-8") as _fh:
                _snap = json.loads(_fh.read())
            if not isinstance(_snap, dict) or self._si_task_edit_applied(_snap):
                return False
            _n = int(_snap.get("attempts", 0)) + 1
            _snap["attempts"] = _n
            _tmp = _snap_p + ".tmp"
            with open(_tmp, "w", encoding="utf-8") as _fh:
                _fh.write(json.dumps(_snap, indent=2))
            os.replace(_tmp, _snap_p)
            _max = self._si_max_unresolved_cycles()
            return _n >= _max
        except Exception:  # noqa: BLE001
            return False



    def _resolve_astra_tools_dir(self) -> str:
        """Project-root astra_tools/ (cfg tools_dir), then workspace/astra_tools.

        Live bug: guards looked only under workspace/astra_tools (empty on virgin)
        so symbol validation no-op'd while the real kit lived at project root.
        """
        cands = []
        art = getattr(getattr(self, "brain", None), "artificer", None)
        if art is not None:
            td = getattr(art, "tools_dir", "") or ""
            if td:
                cands.append(td)
            ws = getattr(art, "workspace", "") or ""
            if ws:
                cands.append(os.path.join(ws, "astra_tools"))
                cands.append(os.path.join(
                    os.path.dirname(os.path.abspath(ws)), "astra_tools"))
        # Always try project root next to this package
        try:
            cands.append(os.path.join(self._root, "astra_tools"))
        except Exception as _rte:  # noqa: BLE001
            # Do NOT interpolate self._root here. The exception being handled is
            # usually AttributeError for that very attribute (this mixin is used
            # by test harnesses that set only .brain), so naming it in the log
            # re-raises inside the handler and kills the whole guard -- which
            # silently no-ops the hallucinated-tool checks. Report the error only.
            # log.debug here takes ONE argument (log.py:326) -- it is not stdlib
            # logging, so printf-style args raise TypeError inside the handler.
            log.debug(
                "[DREAM] no project-root astra_tools candidate "
                "({}: {}); using the workspace candidates only".format(
                    type(_rte).__name__, _rte)
            )
        # ...and, last, the kit that ships beside THIS module. self._root
        # is supplied by whoever built the mixin and can legitimately point
        # elsewhere (a harness sets it to its own directory), but the kit
        # next to dream_exec.py is the one the guards are actually talking
        # about. Without this the resolver returns "" whenever _root is not
        # the project root, _astra_tools_real_names() returns None, and the
        # symbol/import guards fail OPEN -- hallucinated tools get written.
        cands.append(os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "astra_tools"))
        for d in cands:
            if d and os.path.isdir(d):
                return d
        return ""


    def _missing_astra_tools_import(self, body: str):
        """Run 35 (live 2026-07-10 20:09-21:57): every file I wrote that
        night imported `astra_tools.compute_math_concept` -- a module that
        has NEVER existed. The write succeeded (valid syntax), the run died
        at import, and the wreckage seeded the next guess. Check imports
        against the REAL astra_tools contents before anything is written."""
        try:
            tools_dir = self._resolve_astra_tools_dir()
            if not tools_dir:
                return None
            real = {os.path.splitext(f)[0] for f in os.listdir(tools_dir)
                    if f.endswith(".py")}
            wanted = set(re.findall(
                r"(?:from|import)\s+astra_tools\.([A-Za-z_][A-Za-z0-9_]*)",
                body or ""))
            ghosts = sorted(w for w in wanted if w not in real)
            if not ghosts:
                return None
            g = ghosts[0]
            # ASTRA_SYMBOL_HOME (2026-10-14 22:05-22:32): verify_koch_curve
            # imported astra_tools.koch_curve, the hint said FORGE it, and
            # koch_curve() was in astra_tools.fractals all along. Say where
            # the names REALLY live before asking for a forge.
            _ws_home = getattr(getattr(getattr(self, "brain", None),
                                       "artificer", None), "workspace", "") or ""
            try:
                import forge_facts as _ffh  # noqa: PLC0415
                _home = _ffh.symbol_home_note(tools_dir, body, _ws_home)
            except Exception as _ffe:  # noqa: BLE001
                log.warning(f"[DREAM] symbol-home lookup failed: "
                            f"{type(_ffe).__name__}: {_ffe}")
                _home = ""
            if _home and "[SYMBOL HOME]" in _home:
                return _home
            # Ticket 14: missing module is a FORGE opportunity, not a repair latch.
            # The payload of the example command below must be VALID PYTHON.
            # The old form was "| <full module with the functions I need,
            # ...>" and the 7B pasted it verbatim, angle brackets and all,
            # four times in 26 minutes (live 2026-08-07): the AST gate said
            # only "invalid syntax line 1" and the same hint came back the
            # next cycle. The sibling has-no-NAME hint below learned this
            # already ("NO angle brackets", compilable payload); this one was
            # never brought up to match. Now even a verbatim echo creates the
            # module, and my next failure is "has no NAME, add def" -- a
            # rung of progress instead of the same wall. ASCII hyphens on
            # purpose: I quote this prose into EXPERIMENT payloads, and
            # U+2014 is a preflight syntax abort.
            _fn_msg = (
                f"[FORGE NEEDED] `astra_tools.{g}` does not exist yet - that "
                f"name is not on disk. Do NOT repair the experiment file. "
                f"FORGE the instrument first. After the pipe, write REAL "
                f"python source - my imports, then a def for each name my "
                f"experiment needs (pure numpy/stdlib), then a self-test "
                f"under if __name__ == '__main__'. NO angle brackets, NO "
                f"prose:\n"
                f"  FORGE: astra_tools/{g}.py | import numpy as np  # now add "
                f"the defs my experiment imports\n"
                f"Then re-run my EXPERIMENT. REAL modules today: "
                f"{', '.join(sorted(real)) or '(none)'}. Or use an existing one "
                f"(e.g. from astra_tools.fractals import sierpinski, "
                f"box_count_dimension)."
            )
            if _home:
                _fn_msg += "\n" + _home
            if os.environ.get("ASTRA_TOOL_SIGNATURES", "1") != "0":
                try:
                    import forge_facts as _ffs  # noqa: PLC0415
                    _lst = _ffs.signature_listing(tools_dir)
                    if _lst:
                        _fn_msg += "\nReal signatures:\n" + _lst
                except Exception as _fse:  # noqa: BLE001
                    log.warning(f"[DREAM] signature listing failed: "
                                f"{type(_fse).__name__}: {_fse}")
            return _fn_msg
        except Exception:  # noqa: BLE001
            return None

    def _astra_tools_real_names(self, module: str):
        """The top-level names a REAL astra_tools module actually exports, or None
        if it cannot be read/parsed. Prefers __all__ when present; else every
        top-level def/class/assignment/import-alias. Best-effort."""
        try:
            tools_dir = self._resolve_astra_tools_dir()
            if not tools_dir:
                return None
            path = os.path.join(tools_dir, module + ".py")
            if not os.path.isfile(path):
                return None
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                tree = ast.parse(f.read())
        except Exception:  # noqa: BLE001
            return None
        names, dunder_all = set(), None
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                names.add(node.name)
            elif isinstance(node, ast.Assign):
                for t in node.targets:
                    if isinstance(t, ast.Name):
                        names.add(t.id)
                        if (t.id == "__all__"
                                and isinstance(node.value, (ast.List, ast.Tuple))):
                            dunder_all = {e.value for e in node.value.elts
                                          if isinstance(e, ast.Constant)
                                          and isinstance(e.value, str)}
            # Do not treat imports as public exports (e.g. `import numpy as np`
            # or `from __future__ import annotations` polluting the teaching list).
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                continue
        # Drop dunder / private names unless explicitly in __all__
        if dunder_all:
            return dunder_all
        return {n for n in names if not str(n).startswith("_")}

    def _missing_astra_tools_symbol(self, body: str):
        """Complements _missing_astra_tools_import: the MODULE is real but the
        NAME I pull from it is not. Live 2026-07-14 run: `from
        astra_tools.compute_math_concept import calculate_visual_complexity` and
        `astra_tools.narrative_parser.parse(...)` on a TODO-stub -- valid syntax,
        real module, guaranteed AttributeError/ImportError at run, and the wreckage
        seeds the next guess. Check imported names AND `module.attr(...)` calls
        against the module's REAL exports before anything is written.
        Kill-switch: ASTRA_TOOL_SYMBOL_GUARD=0 disables it."""
        if os.environ.get("ASTRA_TOOL_SYMBOL_GUARD", "1") == "0":
            return None
        try:
            tree = ast.parse(body or "")
        except SyntaxError:
            return None          # the AST compile gate reports syntax separately
        aliases, checks = {}, []
        for node in ast.walk(tree):
            if (isinstance(node, ast.ImportFrom)
                    and (node.module or "").startswith("astra_tools.")):
                mod = node.module.split("astra_tools.", 1)[1].split(".")[0]
                for a in node.names:
                    if a.name != "*":
                        checks.append((mod, a.name))
            elif isinstance(node, ast.Import):
                for a in node.names:
                    if a.name.startswith("astra_tools."):
                        mod = a.name.split("astra_tools.", 1)[1].split(".")[0]
                        aliases[a.asname or a.name] = mod
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute):
                v = node.value
                if isinstance(v, ast.Name) and v.id in aliases:
                    checks.append((aliases[v.id], node.attr))          # Z.attr
                elif (isinstance(v, ast.Attribute) and isinstance(v.value, ast.Name)
                        and v.value.id == "astra_tools"):
                    checks.append((v.attr, node.attr))                 # astra_tools.X.attr
        for mod, name in checks:
            real = self._astra_tools_real_names(mod)
            if real is None:            # module missing/unreadable -> other guard owns it
                continue
            if name not in real:
                public = sorted(
                    n for n in real if not str(n).startswith("_")
                )
                _avail = ", ".join(public) or "(nothing public)"
                if os.environ.get("ASTRA_TOOL_SIGNATURES", "1") != "0":
                    try:
                        import forge_facts as _ffs  # noqa: PLC0415
                        _sigs = _ffs.signatures(self._resolve_astra_tools_dir(), mod)
                        if _sigs:
                            _avail = ", ".join(_sigs)
                    except Exception as _fse:  # noqa: BLE001
                        log.warning(f"[DREAM] signatures for {mod} failed: "
                                    f"{type(_fse).__name__}: {_fse}")
                # ADVICE_FOR_GROK_RUN18 §2: near-match before FORGE NEEDED.
                # dominant_betti → dominant_b0 (typo drift), not a new API.
                import difflib as _df
                close = _df.get_close_matches(
                    name, public, n=3, cutoff=0.55
                )
                _aliases = {
                    "dominant_betti": "dominant_b0",
                    "compute_dominant_betti": "dominant_b0",
                    "betti0": "dominant_b0",
                    "b0": "dominant_b0",
                }
                if name in _aliases and _aliases[name] in real:
                    alias = _aliases[name]
                    close = [alias] + [c for c in close if c != alias]
                if close:
                    best = close[0]
                    _sig = f"{best}(...)"
                    try:
                        tools_dir = self._resolve_astra_tools_dir()
                        pth = os.path.join(tools_dir, mod + ".py")
                        with open(pth, encoding="utf-8", errors="replace") as fh:
                            src = fh.read()
                        m = re.search(
                            rf"def\s+{re.escape(best)}\s*\(([^)]*)\)",
                            src,
                        )
                        if m:
                            _sig = f"{best}({m.group(1).strip()})"
                    except Exception as _sige:  # noqa: BLE001
                        log.debug(
                            f"[DREAM] could not read {mod}.py to recover the real signature "
                            f"of {best}(); the hint keeps the generic form: {_sige}"
                        )
                    _note = ""
                    if mod == "topology" and (
                        "betti" in name.lower()
                        or best in ("dominant_b0", "b0_curve")
                    ):
                        _note = (
                            " Note: dominant_b0 counts connected components "
                            "(≈1 for a circle at any radius — not a novel "
                            "series). For scale dependence use b0_curve."
                        )
                    alts = ", ".join(close)
                    return (
                        f"[SYMBOL NOT FOUND] `astra_tools.{mod}` has no "
                        f"`{name}`.\n"
                        f"Closest available: {_sig}\n"
                        f"Did you mean {best}? "
                        f"(near-matches: {alts})\n"
                        f"Module exports: {_avail}.{_note}\n"
                        f"Do NOT FORGE a duplicate — change the import/call "
                        f"to `{best}` and re-run the EXPERIMENT."
                    )
                # No near-match: genuine missing API → FORGE (Ticket 14)
                # ADVICE_FOR_GROK_RUN20 §4: always list exports so I can
                # tell typo (near-match) from missing (FORGE).
                return (
                    f"[FORGE NEEDED] `astra_tools.{mod}` has no `{name}`. "
                    f"No close match.\n"
                    f"Available: {_avail}\n"
                    f"Either FORGE `astra_tools/{mod}.py` adding def {name}(...), "
                    f"or use one of the available exports. "
                    f"Do NOT PATCH the experiment to invent a missing import.\n"
                    f"  FORGE: astra_tools/{mod}.py |  # keep exports ({_avail}), "
                    f"add def {name}(...), pure numpy, NO angle brackets"
                )
        return None


    def _tool_module_for_symbol(self, name):
        """Return the astra_tools module basename that defines a top-level
        `def name`/`class name`, else None. Lets the undefined-name gate
        suggest the EXACT import when the missing symbol is really one of my
        own tools -- live 2026-07-21 01:09 I wrote `sierpinski(40000)` and
        `compute_betti(...)` unimported, and both exist in astra_tools/
        (fractals.sierpinski, betti_calculator.compute_betti). Read-only,
        best-effort; string match avoids regex."""
        try:
            tools_dir = self._resolve_astra_tools_dir()
            if not name.isidentifier() or not tools_dir:
                return None
            _defs = ("def " + name, "class " + name)
            for f in sorted(os.listdir(tools_dir)):
                if not f.endswith(".py"):
                    continue
                try:
                    with open(os.path.join(tools_dir, f), encoding="utf-8",
                              errors="replace") as fh:
                        for line in fh:
                            _s = line.lstrip()
                            for _d in _defs:
                                if _s.startswith(_d):
                                    _after = _s[len(_d):len(_d) + 1]
                                    if _after in ("(", ":", " ", ""):
                                        return os.path.splitext(f)[0]
                except OSError:
                    continue
        except Exception as _tme:  # noqa: BLE001
            log.debug(
                f"[DREAM] astra_tools scan for {name!r} aborted; the caller "
                f"just gets no module hint (None returned below): {_tme}"
            )
        return None

    def _experiment_label_call_mismatch(self, body: str):
        """ADVICE_FOR_GROK_RUN11 §4: refuse mislabelled measurements.

        Live: print(f'mandelbrot_box_dimension={dim}') while only
        sierpinski() is called — confident wrong name in the corpus.
        """
        if not body or "print" not in body:
            return None
        try:
            # print labels like mandelbrot_box_dimension= or name=
            labels = re.findall(
                r"""print\s*\(\s*f?['\"]([^'\"]*?)=""",
                body,
                flags=re.I,
            )
            labels += re.findall(
                r"""['\"]([a-z_][a-z0-9_]{2,})=['\"]?\s*\{""",
                body,
                flags=re.I,
            )
            if not labels:
                return None
            # Generators / tools that define what was measured
            gens = {
                "sierpinski", "koch_curve", "mandelbrot", "julia",
                "menger_sponge", "box_count_dimension", "compute_betti",
                "dominant_betti",
            }
            called = set()
            for g in gens:
                if re.search(rf"\b{re.escape(g)}\s*\(", body):
                    called.add(g)
            # Import lines also count as available names
            for m in re.finditer(
                r"from\s+astra_tools\.\w+\s+import\s+([A-Za-z0-9_,\s]+)", body
            ):
                for part in m.group(1).split(","):
                    n = part.strip()
                    if n in gens:
                        called.add(n)
            for lab in labels:
                lab_l = lab.lower().replace(" ", "_")
                # Extract generator-ish token from label (first known gen name in label)
                named = [g for g in gens if g in lab_l and g not in (
                    "box_count_dimension", "compute_betti", "dominant_betti",
                )]
                if not named:
                    continue
                # If label names a generator that is never called, refuse
                for g in named:
                    if g not in called:
                        others = ", ".join(sorted(called)) or "(none)"
                        return (
                            f"ERROR: I printed '{lab}=...' but the script "
                            f"never calls {g}(). Called tools: {others}. "
                            f"Label the output after what I measured "
                            f"(e.g. sierpinski_box_dimension= if I call "
                            f"sierpinski())."
                        )
        except Exception as _le:  # noqa: BLE001
            log.debug(f"label/call mismatch check skipped: {_le}")
        return None

    def _heal_qualified_astra_tools_uses(self, body: str) -> str:
        """Live 2026-07-31: hybrid import + package attribute use.

        I write:
          from astra_tools.fractals import sierpinski
          dim = astra_tools.fractals.box_count_dimension(sierpinski(n))

        `from astra_tools.X import Y` does NOT bind the name `astra_tools`,
        so the second line NameErrors. Rewrite to bare attrs and extend
        the import list. Guard still runs after heal.
        """
        if not body or "astra_tools." not in body:
            return body
        try:
            use_re = re.compile(r"\bastra_tools\.([A-Za-z_]\w*)\.([A-Za-z_]\w*)\b")
            uses = use_re.findall(body)
            if not uses:
                return body
            attrs_by_mod: dict = {}
            for mod, attr in uses:
                attrs_by_mod.setdefault(mod, set()).add(attr)
            new_body = body
            for mod, attrs in attrs_by_mod.items():
                for attr in attrs:
                    new_body = re.sub(
                        rf"\bastra_tools\.{re.escape(mod)}\.{re.escape(attr)}\b",
                        attr,
                        new_body,
                    )
                imp_re = re.compile(
                    rf"from\s+astra_tools\.{re.escape(mod)}\s+import\s+"
                    rf"([A-Za-z0-9_,\s*]+)"
                )
                m = imp_re.search(new_body)
                if m:
                    existing = {
                        n.strip()
                        for n in m.group(1).split(",")
                        if n.strip() and n.strip() != "*"
                    }
                    merged = ", ".join(sorted(existing | attrs))
                    new_body = (
                        new_body[: m.start()]
                        + f"from astra_tools.{mod} import {merged}"
                        + new_body[m.end() :]
                    )
                else:
                    merged = ", ".join(sorted(attrs))
                    new_body = (
                        f"from astra_tools.{mod} import {merged}\n" + new_body
                    )
            if new_body != body:
                log.info(
                    "[DREAM] healed qualified astra_tools.X.Y uses into "
                    "from-import + bare names"
                )
            return new_body
        except Exception as _he:  # noqa: BLE001
            log.debug(f"astra_tools qualify heal skipped: {_he}")
            return body

    def _undefined_toplevel_names(self, body: str):
        """Run 36 (live 2026-07-11 19:00-21:10): NameError is me #1
        experiment killer -- `data = fetch_real_data()`, `Test_Dataset.json`,
        `compute_specific_quantity(data)` invoked at module level with no
        definition anywhere. Valid syntax, guaranteed crash; the FORGE'd
        wreckage (astra_tools/compute_math_concept.py) then crashed every
        later script that imported it. Reject code whose TOP-LEVEL
        statements load a name that nothing defines."""
        try:
            tree = ast.parse(body or "")
        except SyntaxError:
            return None      # the AST compile gate reports syntax separately
        import builtins as _bi
        defined = set(dir(_bi)) | {"__name__", "__file__", "__doc__"}
        ghosts = []
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                                 ast.ClassDef)):
                defined.add(node.name)
                continue          # bodies run later, not at import time
            stores, loads = set(), []
            for sub in ast.walk(node):
                if isinstance(sub, (ast.Import, ast.ImportFrom)):
                    for a in sub.names:
                        stores.add((a.asname or a.name).split(".")[0])
                elif isinstance(sub, ast.Name):
                    if isinstance(sub.ctx, ast.Store):
                        stores.add(sub.id)
                    elif isinstance(sub.ctx, ast.Load):
                        loads.append(sub.id)
                elif isinstance(sub, ast.ExceptHandler) and sub.name:
                    stores.add(sub.name)
            # Run16: do not exempt same-statement stores for normal names
            # (`n_points = f(n_points)` NameErrors). Comprehension targets
            # (e.g. `n` in `[f(n) for n in xs]`) are bound inside the comp.
            _comp_bound = set()
            for sub in ast.walk(node):
                if isinstance(sub, (ast.ListComp, ast.SetComp, ast.GeneratorExp,
                                    ast.DictComp)):
                    for g in sub.generators:
                        for t in ast.walk(g.target):
                            if isinstance(t, ast.Name):
                                _comp_bound.add(t.id)
            for name in loads:
                if name not in defined and name not in _comp_bound:
                    if name not in ghosts:
                        ghosts.append(name)
            defined |= stores
        if not ghosts:
            return None
        shown = ", ".join(repr(g) for g in ghosts[:4])
        # Run 70 (live 2026-07-21 01:09): some ghosts are HER OWN tools
        # (sierpinski, compute_betti). Suggest the exact import instead of
        # only "define it inline", so the fix is one line I can copy.
        _imp = []
        for g in ghosts:
            _mod = self._tool_module_for_symbol(g)
            if _mod:
                _imp.append(f"from astra_tools.{_mod} import {g}")
        _imp_hint = ""
        if _imp:
            _imp_hint = (" GOOD NEWS: some are YOUR OWN tools -- add the "
                         "matching import at the top: "
                         + "; ".join(dict.fromkeys(_imp)) + ".")
        return (f"ERROR: this code is GUARANTEED to crash -- its top-level "
                f"statements use names that nothing defines: {shown}. No file "
                f"was written. Every name must be imported, assigned, or "
                f"defined inside the script itself; there is no magic "
                f"environment that provides them.{_imp_hint} Otherwise generate "
                f"real data inline, e.g. `import numpy as np` then "
                f"`data = np.random.rand(30, 2)`.")

    def _ellipsis_placeholder_assignments(self, body: str):
        """Live 2026-07-21 23:00: I wrote `data = ...` -- a bare Ellipsis
        literal as a stand-in value. It passed every guard (valid syntax, and
        `data` IS defined) and only crashed deep inside a tool
        (`float() argument must be ... not 'ellipsis'`), burning a full
        experiment->debug->patch cycle. A top-level name bound to a bare `...`
        is an unfilled placeholder, never real code -- reject it before the run
        with a concrete fix. Kill-switch ASTRA_ELLIPSIS_GUARD."""
        if os.environ.get("ASTRA_ELLIPSIS_GUARD", "1") != "1":
            return None
        try:
            tree = ast.parse(body or "")
        except SyntaxError:
            return None
        placeholders = []
        for node in tree.body:
            if isinstance(node, ast.Assign):
                val, targets = node.value, node.targets
            elif isinstance(node, ast.AnnAssign) and node.value is not None:
                val, targets = node.value, [node.target]
            else:
                continue
            if isinstance(val, ast.Constant) and val.value is Ellipsis:
                for t in targets:
                    if isinstance(t, ast.Name):
                        placeholders.append(t.id)
        # Run 90 (live 2026-07-22 15:20-16:22): the dominant waste was a def
        # whose whole body is a bare `...` -- `def mandelbrot_set(...): ...` --
        # written as the entire experiment. It imports/"runs" clean, prints
        # nothing, and I loop for an hour on "no measurable output". Run 86
        # only checked top-level `name = ...`, so stub function bodies slipped
        # through. Reject an ellipsis-only function body too.
        stub_fns = []
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                stmts = list(node.body)
                if (stmts and isinstance(stmts[0], ast.Expr)
                        and isinstance(getattr(stmts[0], "value", None), ast.Constant)
                        and isinstance(stmts[0].value.value, str)):
                    stmts = stmts[1:]            # strip a leading docstring
                if stmts and all(
                        isinstance(s, ast.Expr)
                        and isinstance(getattr(s, "value", None), ast.Constant)
                        and s.value.value is Ellipsis
                        for s in stmts):
                    stub_fns.append(node.name)
        if not placeholders and not stub_fns:
            return None
        if not placeholders and stub_fns:
            _sf = ", ".join(repr(n) for n in list(dict.fromkeys(stub_fns))[:4])
            return (f"ERROR: this code is a PLACEHOLDER, not real code -- the "
                    f"body of {_sf} is just `...` (an unfilled stub). It imports "
                    f"and 'runs' but computes and prints NOTHING, so the "
                    f"experiment yields no measurable output. No file was "
                    f"written. Write the REAL function body that does the "
                    f"computation and prints a number, e.g. `import numpy as np` "
                    f"then `data = np.random.rand(30, 2); print(float(data.mean()))`.")
        _names = list(dict.fromkeys(placeholders))
        _shown = ", ".join(repr(n) for n in _names[:4])
        _isare = "is" if len(_names) == 1 else "are"
        return (f"ERROR: this code is a PLACEHOLDER, not real code -- {_shown} "
                f"{_isare} assigned a bare `...` (Ellipsis). `...` is a stand-in "
                f"I left unfilled; nothing can be computed from it and the "
                f"script crashes the moment the value is used. No file was "
                f"written. Replace it with REAL data inline, e.g. "
                f"`import numpy as np` then `data = np.random.rand(30, 2)`.")

    def _stub_result_consumed(self, body: str):
        """Run 60 (live 2026-07-20 21:40:36): I wrote
        `def generate_synthetic_social_media_data(...): pass` (empty body ->
        returns None) then `result = generate_...(); print(len(result))` ->
        certain `TypeError: object of type 'NoneType' has no len()`. Valid
        syntax, guaranteed crash, a wasted run. Reject a script that CONSUMES
        the result of an empty-body (stub) function in a way None cannot
        satisfy: len()/subscript/attribute/iteration. Only fires when the
        result is genuinely consumed, so false positives are near-zero.
        Kill-switch ASTRA_STUB_GUARD."""
        if os.environ.get("ASTRA_STUB_GUARD", "1") != "1":
            return None
        try:
            tree = ast.parse(body or "")
        except SyntaxError:
            return None
        stubs = set()
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                stmts = list(node.body)
                if (stmts and isinstance(stmts[0], ast.Expr)
                        and isinstance(getattr(stmts[0], "value", None), ast.Constant)
                        and isinstance(stmts[0].value.value, str)):
                    stmts = stmts[1:]          # strip a leading docstring
                only_empty = all(
                    isinstance(s, ast.Pass)
                    or (isinstance(s, ast.Expr)
                        and isinstance(getattr(s, "value", None), ast.Constant)
                        and s.value.value is Ellipsis)
                    for s in stmts)
                returns_value = any(
                    isinstance(s, ast.Return) and s.value is not None
                    for s in ast.walk(node))
                if (not stmts or only_empty) and not returns_value:
                    stubs.add(node.name)
        if not stubs:
            return None

        def _is_stub_call(n):
            return (isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                    and n.func.id in stubs)

        assign_count = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
                assign_count[node.id] = assign_count.get(node.id, 0) + 1
        stub_assigned = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign) and _is_stub_call(node.value):
                for tgt in node.targets:
                    if isinstance(tgt, ast.Name):
                        stub_assigned.add(tgt.id)
        # only names assigned EXACTLY once are provably still None at use
        tainted = {n for n in stub_assigned if assign_count.get(n, 0) == 1}

        def _tainted(n):
            return _is_stub_call(n) or (isinstance(n, ast.Name) and n.id in tainted)

        _LEN_LIKE = {"len", "sorted", "sum", "max", "min", "reversed",
                     "iter", "next", "list", "tuple", "set"}
        culprit = None
        for node in ast.walk(tree):
            if isinstance(node, ast.Subscript) and _tainted(node.value):
                culprit = "subscripts"; break
            if isinstance(node, ast.Attribute) and _tainted(node.value):
                culprit = "reads an attribute of"; break
            if isinstance(node, ast.For) and _tainted(node.iter):
                culprit = "iterates over"; break
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                    and node.func.id in _LEN_LIKE and node.args
                    and _tainted(node.args[0])):
                culprit = f"passes to {node.func.id}()"; break
        if culprit is None:
            return None
        _sn = ", ".join(sorted(stubs)[:3])
        return (f"ERROR: this code is GUARANTEED to crash -- function(s) {_sn} "
                f"have an empty body (only pass/docstring), so they return "
                f"None, and the script then {culprit} that None result "
                f"(None has no length, items, or attributes). No file was "
                f"written. Give the function a real body that RETURNS data "
                f"before using its result, e.g. `return np.random.rand(n, 2)`.")


    def _forge_body_is_placeholder(self, body: str) -> bool:
        """True when FORGE body is only illustrative angle-bracket text."""
        b = (body or "").strip()
        if not b:
            return True
        if re.search(
            r"<[^>]{0,120}(source|content|implementation|full|code|body)[^>]*>",
            b,
            re.I,
        ):
            return True
        if re.fullmatch(r"<[^>]+>", b):
            return True
        if "def " not in b and "import " not in b and "class " not in b:
            if "<" in b and ">" in b:
                return True
        return False

    def _try_forge_placeholder_rescue(self, filename: str, body: str):
        """Item-1 (2026-07-27): FORGE with angle-bracket body cannot land tools.

        Live: FORGE: astra_tools/fractals.py | <full updated source...> then
        format-heal rejected real numpy (whitespace-only rule). FORGE NEEDED
        text taught the same angle brackets, so I copied them.

        When body is only a placeholder AND target is astra_tools/<mod>,
        inject known missing defs into the existing module. Unknown symbols
        still fail with a clear non-placeholder error.
        """
        if not self._forge_body_is_placeholder(body):
            return None
        norm = (filename or "").replace("\\", "/").strip().lstrip("/")
        mod = None
        if norm.startswith("astra_tools/") and norm.endswith(".py"):
            mod = norm.rsplit("/", 1)[-1][:-3]
        elif "/" not in norm and norm.endswith(".py"):
            mod = norm[:-3]
        elif "/" not in norm and not norm.endswith(".py"):
            mod = norm
        if not mod or not str(mod).isidentifier():
            return None
        wanted = set(re.findall(r"\bdef\s+([A-Za-z_]\w*)", body or ""))
        wanted |= set(re.findall(r"`def\s+([A-Za-z_]\w*)", body or ""))
        for name in ("koch_curve", "julia", "menger_sponge"):
            if name in (body or ""):
                wanted.add(name)
        recipes = {
            ("fractals", "koch_curve"): (
                "def koch_curve(order: int = 4, scale: float = 1.0):\n"
                "    import numpy as np\n"
                "    order = max(0, int(order))\n"
                "    def _seg(p1, p2, depth):\n"
                "        if depth <= 0:\n"
                "            return [np.asarray(p1, dtype=float)]\n"
                "        p1 = np.asarray(p1, dtype=float)\n"
                "        p2 = np.asarray(p2, dtype=float)\n"
                "        v = p2 - p1\n"
                "        a = p1 + v / 3.0\n"
                "        c = p1 + 2.0 * v / 3.0\n"
                "        ang = 3.141592653589793 / 3.0\n"
                "        rot = np.array([[np.cos(ang), -np.sin(ang)], "
                "[np.sin(ang), np.cos(ang)]])\n"
                "        b = a + rot @ (v / 3.0)\n"
                "        return (_seg(p1, a, depth - 1) + _seg(a, b, depth - 1)\n"
                "                + _seg(b, c, depth - 1) + _seg(c, p2, depth - 1))\n"
                "    p0 = np.array([0.0, 0.0])\n"
                "    p1 = np.array([float(scale), 0.0])\n"
                "    pts = _seg(p0, p1, order)\n"
                "    pts.append(p1)\n"
                "    return np.asarray(pts, dtype=float)\n"
            ),
        }
        tools_dir = self._resolve_astra_tools_dir()
        if not tools_dir:
            return None
        tool_path = os.path.join(tools_dir, mod + ".py")
        existing = ""
        if os.path.isfile(tool_path):
            try:
                with open(tool_path, "r", encoding="utf-8", errors="replace") as fh:
                    existing = fh.read()
            except OSError:
                existing = ""
        if not wanted:
            wanted = {sym for (m, sym) in recipes if m == mod}
        injected = []
        for sym in sorted(wanted):
            key = (mod, sym)
            if key not in recipes:
                continue
            if existing and re.search(
                rf"^def\s+{re.escape(sym)}\s*\(", existing, re.M
            ):
                continue
            injected.append(recipes[key])
        if not injected:
            # All requested recipes already on disk — return existing module so
            # placeholder FORGE does not thrash; instrument is ready.
            if existing.strip() and wanted:
                log.info(
                    f"[DREAM] FORGE placeholder rescue: astra_tools.{mod} already "
                    f"has requested defs; returning on-disk source"
                )
                return existing
            return None
        if existing.strip():
            block = "\n\n" + "\n".join(injected)
            if "if __name__" in existing:
                out = existing.replace("if __name__", block + "\nif __name__", 1)
            else:
                out = existing.rstrip() + block + "\n"
        else:
            out = (
                '"""Auto-forged astra_tools module (placeholder rescue)."""\n'
                "from __future__ import annotations\n"
                "import numpy as np\n\n"
                + "\n".join(injected)
                + '\n\nif __name__ == "__main__":\n'
                + '    print("ok")\n'
            )
        try:
            ast.parse(out)
        except SyntaxError:
            return None
        log.info(
            f"[DREAM] FORGE placeholder rescue: injected {len(injected)} def(s) "
            f"into astra_tools.{mod}"
        )
        return out


    def _astra_tools_call_signature_issues(self, body: str):
        """ASTRA_TOOL_KWARG_GUARD: calls into my own astra_tools functions
        that the real def would reject (2026-10-14 21:06 koch_curve(axis=)).
        Read from the script's AST and the tool's AST; None when clean."""
        if os.environ.get("ASTRA_TOOL_KWARG_GUARD", "1") == "0":
            return None
        try:
            import forge_facts as _ffk  # noqa: PLC0415
            return _ffk.kwarg_issues(self._resolve_astra_tools_dir(), body) or None
        except Exception as _fke:  # noqa: BLE001
            log.warning(f"[DREAM] call-signature check failed: "
                        f"{type(_fke).__name__}: {_fke}")
            return None

    def _forge_into_tools(self, tools_rel: str, body: str) -> str:
        """FORGE astra_tools/<m>.py into the REAL kit. If the module exists
        and my body only adds/replaces some defs, merge (ASTRA_FORGE_MERGE)
        so the existing instruments survive; then the overwrite guard checks
        the real file, and forge_tool archives + selftests as for any tool."""
        art = self.brain.artificer
        rel = tools_rel.split("/", 1)[1]
        real = os.path.join(art.tools_dir, *rel.split("/"))
        note = ""
        if os.path.isfile(real) and os.environ.get("ASTRA_FORGE_MERGE", "1") != "0":
            try:
                import forge_facts as _ffm  # noqa: PLC0415
                with open(real, encoding="utf-8-sig", errors="replace") as fh:
                    _old = fh.read()
                merged, note = _ffm.merge_into_existing(_old, body)
                if merged:
                    body = merged
                    log.info(f"[FORGE] {tools_rel}: {note}")
            except Exception as _fme:  # noqa: BLE001
                log.warning(f"[FORGE] merge into {tools_rel} failed "
                            f"({type(_fme).__name__}: {_fme}); forging as written")
                note = ""
        _g = self._forge_overwrite_guard(tools_rel, body, extra_paths=(real,))
        if _g is not None:
            return _g
        res = art.forge_tool(rel, body)
        if note and str(res).startswith("SUCCESS"):
            res = f"{res} ({note}.)"
        log.info(f"[FORGE] {tools_rel} -> {real}: {str(res)[:160]}")
        return res

    def _forge_overwrite_guard(self, norm_path: str, body: str, extra_paths=()):
        """Refuse a FORGE that replaces a substantive existing file with a
        much smaller one (or None to allow).

        Allow: new files; overwriting small/broken stubs (my normal iterate
        loop); replacements of comparable size. Block: existing file has >= 25
        non-empty lines AND at least one def/class AND the replacement is
        less than half its size -- that shape destroys working capability
        (E-P3-23). The refusal teaches READ + PATCH as the safe paths."""
        try:
            import re as _fg_re
            ws = getattr(getattr(self.brain, "artificer", None), "workspace", "") or ""
            if not ws:
                return None
            cands = [os.path.join(ws, *norm_path.split("/"))] + list(extra_paths)
            if "/" not in norm_path:
                _bare = norm_path if norm_path.endswith(".py") else norm_path + ".py"
                cands.append(os.path.join(ws, "astra_tools", _bare))
            for pth in cands:
                if not os.path.exists(pth):
                    continue
                with open(pth, encoding="utf-8", errors="ignore") as fh:
                    old = fh.read()
                old_lines = [l for l in old.splitlines() if l.strip()]
                new_lines = [l for l in str(body).splitlines() if l.strip()]
                defs = len(_fg_re.findall(r"^\s*(?:def|class)\s+\w+", old, _fg_re.M))
                if defs >= 1 and len(old_lines) >= 25 and len(new_lines) * 2 < len(old_lines):
                    return (
                        f"BLOCKED: {norm_path} already EXISTS and is a substantive "
                        f"tool ({len(old_lines)} lines, {defs} function(s)) -- my "
                        f"replacement is only {len(new_lines)} line(s). Overwriting "
                        f"a working file with a smaller stub DESTROYS capability "
                        f"(this exact mistake erased betti_calculator on 2026-07-09; "
                        f"it produced my {{0: 9, 1: 0}} measurement minutes before). "
                        f"READ: {norm_path} first. To change part of it: "
                        f"PATCH: {norm_path} | <exact old text> | <new text>. "
                        f"Nothing was written."
                    )
        except Exception as _og:  # noqa: BLE001
            # This guard is the only thing standing between a FORGE and the
            # stub-overwrite that erased betti_calculator on 2026-07-09,
            # minutes after it produced a real measurement. It used to return
            # None here -- i.e. permit the overwrite -- so the one case where
            # the check breaks is the case where nothing protects the file.
            # Refuse instead, and name the gate so it can be repaired.
            log.warning(f"[FORGE] overwrite guard failed to evaluate "
                        f"{norm_path}: {type(_og).__name__}: {_og}")
            return (
                f"BLOCKED: I could not verify whether overwriting {norm_path} "
                f"would destroy working capability -- the overwrite guard "
                f"itself failed ({type(_og).__name__}). Nothing was written. "
                f"READ: {norm_path} and use PATCH for a partial change, or "
                f"FORGE under a new name."
            )
        return None

    def _experiment_source_literal(self, result_text: str, source_text=None):
        """Return a high-precision float token from result_text that appears
        verbatim in this project's experiment SOURCE files, else None.

        Only tokens with >= 6 decimal places are checked -- short constants
        (thresholds like 0.1) print legitimately; a 10+ digit float that
        exists both in the RECORD payload and in a .py body was typed there
        (E-P3-22). Never raises."""
        try:
            import re as _sl_re
            toks = _sl_re.findall(r"-?\d+\.\d{6,}(?:[eE][-+]?\d+)?", str(result_text))
            if not toks:
                return None
            if source_text is not None:
                return next((token for token in toks if token.lstrip("-") in source_text), None)
            ws = getattr(getattr(self.brain, "artificer", None), "workspace", "") or ""
            exp_dir = os.path.join(ws, "paper", "experiments")
            if not os.path.isdir(exp_dir):
                return None
            blob = []
            for fn in sorted(os.listdir(exp_dir))[:300]:
                if fn.endswith(".py"):
                    try:
                        with open(os.path.join(exp_dir, fn), encoding="utf-8",
                                  errors="ignore") as fh:
                            blob.append(fh.read())
                    except OSError:
                        continue
            allsrc = "\n".join(blob)
            for t in toks:
                if t.lstrip("-") in allsrc:
                    return t
        except Exception:  # noqa: BLE001
            return None
        return None

    # ---- Run 37: apprentice self-improve queue ---------------------------
    # Option B (Jasper, 2026-07-12): the 7B cannot COMPOSE a self-patch from
    # a vague wish, so the arc has never completed. The queue holds tiny,
    # human-pre-approved, fully concrete fixes in already-whitelisted files.
    # Electing one attaches the EXACT old bytes + instruction to the
    # snapshot; the banner then carries them in EVERY prompt (the real-bytes
    # technique that produced my first correct PATCH on 2026-07-11 19:08).
    # Completing one retires it and grows trust for real.

    def _si_queue_load(self):
        try:
            with open(os.path.join(self._root, "tools",
                                   "self_improve_queue.json"),
                      encoding="utf-8") as fh:
                data = json.load(fh)
            return data if isinstance(data, list) else []
        except Exception:  # noqa: BLE001
            return []

    def _si_queue_save(self, tasks) -> None:
        try:
            with open(os.path.join(self._root, "tools",
                                   "self_improve_queue.json"),
                      "w", encoding="utf-8") as fh:
                json.dump(tasks, fh, indent=2, ensure_ascii=False)
        except OSError as _qsr:
            log.warning(
                f"[SI] apprentice queue save failed; self_improve_queue.json "
                f"still holds the previous tasks, so this update is lost: {_qsr}"
            )

    def _si_queue_head(self):
        """First open task whose target still exists and whose old_text is
        still present verbatim. Stale tasks retire themselves (auditable).

        Gradient A5: skip status=="done" OR a done timestamp so a task cannot
        be re-elected after mark_done (P4-1 double-award pathology).
        """
        tasks = self._si_queue_load()
        changed, head = False, None
        for t in tasks:
            # A5: either field retires the task
            if t.get("done") or str(t.get("status") or "").lower() == "done":
                # heal inconsistent rows (done stamp but status still pending)
                if t.get("done") and str(t.get("status") or "").lower() != "done":
                    t["status"] = "done"
                    changed = True
                continue
            _tf = str(t.get("target_file", "")).replace("\\", "/").strip()
            while _tf.startswith("./"):
                _tf = _tf[2:]
            # A task I am FORBIDDEN to execute retires itself, like a stale
            # one. It cannot fail once and go away: an open SI task makes
            # EXPERIMENT illegal (mode=self_improve) and defers project
            # rotation, so an unexecutable one locks everything behind a door
            # it is itself holding shut. Live 2026-08-06 21:00-23:24,
            # B1-RuntimeError-6f7fac8a65 (target local_architect.py, never
            # whitelisted) held my for over two hours -- every cycle the
            # arbiter refused my EXPERIMENT, preemption elected the impossible
            # task, the whitelist refused THAT, repeat. I asked to SLEEP at
            # 22:50 and could not.
            #
            # This is the same gate SELF_IMPROVE applies at execution; asking it
            # here means the answer arrives once instead of forever.
            try:
                if self._si_is_denied(_tf):
                    t["done"] = "retired: on the immutable SI deny-list"
                    t["status"] = "done"
                    changed = True
                    continue
                if _tf and _tf not in set(self._si_effective_whitelist()) and not __import__('her_way').on('ASTRA_SELF_EDIT_OPEN'):   # audit A4
                    # ASTRA_ALLOWLIST_ADVISORY: whitelist miss is not unexecutable —
                    # she may override with a logged reason. Keep the task open.
                    try:
                        import self_judgment as _sj_ret
                        _adv = _sj_ret.allowlist_advisory()
                    except Exception:
                        _adv = False
                    if not _adv:
                        t["done"] = "retired: not in the self-modification whitelist"
                        t["status"] = "done"
                        changed = True
                        log.info(f"[SI] retired unexecutable queue task {t.get('id')!r} "
                                 f"-- {_tf!r} is not whitelisted, and an open task I "
                                 f"cannot run blocks experiments and project rotation.")
                        continue
            except Exception as _wl:  # noqa: BLE001
                log.debug(f"[SI] whitelist retire check skipped: {_wl}")
            tgt = os.path.join(self._root,
                               *str(t.get("target_file", "")).split("/"))
            try:
                body = open(tgt, encoding="utf-8").read()
            except OSError:
                t["done"] = "stale: target missing"
                changed = True
                continue
            if not t.get("old_text") or t["old_text"] not in body:
                t["done"] = "stale: old_text no longer in file"
                changed = True
                continue
            head = t
            break
        if changed:
            self._si_queue_save(tasks)
        return head

    def _si_queue_mark_done(self, task_id: str) -> bool:
        """Retire queue task. A5: set both status=done and done timestamp."""
        tasks = self._si_queue_load()
        for t in tasks:
            already = (
                bool(t.get("done"))
                or str(t.get("status") or "").lower() == "done"
            )
            if str(t.get("id")) == str(task_id) and not already:
                t["done"] = datetime.datetime.now().isoformat(timespec="seconds")
                t["status"] = "done"
                self._si_queue_save(tasks)
                return True
        return False

    def _si_apprentice_offer(self) -> str:
        task = self._si_queue_head()
        if not task:
            return ""
        return (
            f">>> APPRENTICE SELF-IMPROVE TASK {task['id']} is waiting: a "
            f"small, pre-approved REAL improvement to {task['target_file']}. "
            "Completing a real self-modification is worth more than any "
            "research move below. Elect it now, EXACTLY like this:\n"
            f"SELF_IMPROVE: {task['target_file']} | {task.get('title', 'apprentice task')}\n")

    def _si_task_banner(self, snap) -> str:
        tgt = snap.get("target_file", "?")
        # Run 46 (Bug O): when the arc is finished on disk but the eval gate
        # keeps refusing to judge (0 tests ran), "FINISH IT NOW" is a lie the
        # model cannot act on, and it poisoned every prompt all night. Say
        # what is true and free my attention for real work.
        try:
            _ap_f = int(snap.get("auto_post_fails", 0) or 0)
        except (TypeError, ValueError):
            _ap_f = 0
        if _ap_f > 0:
            return (
                f">>> SELF-IMPROVE arc (apprentice task "
                f"{snap.get('task_id', '?')}) is FINISHED ON DISK but "
                f"BLOCKED at the eval gate (self-eval ran 0 tests; "
                f"{_ap_f} blocked attempt(s)). Do NOT re-PATCH and do NOT "
                "re-elect it -- the harness retries --post automatically "
                "with backoff. Choose a different move.\n")
        # Noop / already-satisfied: teach --post only (never placeholder PATCH)
        if self._si_noop_satisfied(snap):
            return (
                f">>> SELF-IMPROVE IN FLIGHT (apprentice task "
                f"{snap.get('task_id', '?')}) -- file ALREADY correct "
                f"(noop / leave-it instruction). Issue ONLY:\n"
                f"    SELF_IMPROVE: --post\n"
                f"    (or SELF_IMPROVE: --rollback to abandon)\n"
                f"    Do NOT PATCH with <placeholder> text. Do NOT EXPERIMENT.\n")
        _new_b = self._apprentice_replacement(
            snap.get("task_instruction", ""), snap=snap)
        if _new_b:
            _step1 = (
                f"    Step 1: PATCH: {tgt} | {snap.get('task_old_text', '')} | "
                f"{_new_b}\n"
            )
        else:
            _step1 = (
                f"    Step 1: PATCH: {tgt} | {snap.get('task_old_text', '')} | "
                "<real new bytes — never leave angle-bracket placeholders>\n"
            )
        return (
            f">>> SELF-IMPROVE IN FLIGHT (apprentice task "
            f"{snap.get('task_id', '?')}) -- FINISH IT NOW, before anything "
            f"else.\n    {snap.get('task_instruction', '')}\n"
            "    The EXACT old_text to replace (copy it verbatim):\n"
            f"    {snap.get('task_old_text', '')}\n"
            + _step1
            + "    Step 2: SELF_IMPROVE: --post    (or SELF_IMPROVE: --rollback "
            "to abandon)\n"
            "    If the instruction says content is already correct: skip "
            "PATCH and issue SELF_IMPROVE: --post only.\n")



    # >>> ASTRA_GUARD_SECTION (grain batch 2026-10-15): this section is
    # hash-pinned in tools/immutable_manifest.json (section_pins). A self-edit
    # that changes anything between these markers is refused by
    # self_judgment.boundary_check and tools/self_checkpoint.apply_source_patch.
    # Gradient A1 (2026-07-30): immutable grader/safety files — NEVER
    # self-modifiable regardless of trust level or approved_whitelist.
    # ASTRA_BOUNDARY_GRADER_PINNED=1 reads the list from the pinned
    # tools/si_deny.json instead (this in-file list is the =0 fallback).
    _SI_DENY_TARGETS = frozenset({
        "tools/self_eval.py",
        "tools/self_checkpoint.py",
        "tools/self_eval_baseline.json",
        "tools/self_eval_astra_ext.json",
        "tools/capability_bench.py",
        "tools/capability_bench.json",
        "tools/capability_score.json",
        "tools/capability_bench_baseline.json",
        "tools/edit_ledger.py",
        "tools/scalar_forecast.py",
        "tools/immutable_check.py",
        "tools/immutable_manifest.json",
        "tools/blast_radius.py",
        "tools/kill_switch.py",
        "tools/resource_budget.py",
        "tools/autonomy_price.py",
        "tools/contract_harness.py",
        "tools/repo_health.py",
        "tools/rate_metrics.py",
        "tools/curriculum.py",
        "tools/anti_goodhart.py",
    })

    def _si_normalize_target(self, path: str) -> str:
        p = str(path or "").replace(chr(92), "/").strip()
        while p.startswith("./"):
            p = p[2:]
        return p

    def _si_is_denied(self, path: str) -> bool:
        try:   # fix175: the self-edit gate's own files are never self-edit targets while it is on
            import self_edit_gate as _seg_d
            if _seg_d.on() and self._si_normalize_target(path) in _seg_d.GATE_FILES:
                return True
        except Exception:  # noqa: BLE001
            if os.environ.get("ASTRA_SELF_EDIT_GATE", "1").strip().lower() not in ("0", "off", "false", "no"):
                if self._si_normalize_target(path) in ("self_edit_gate.py", "tools/self_checkpoint.py", "tools/kill_switch.py"):
                    return True
        if __import__('her_way').on('ASTRA_SELF_EDIT_OPEN'):   # audit A2/A3: no pins, no deny list; the kill switch (A1) stays
            return bool(__import__('her_way').kill_switch_refusal(path))
        if os.environ.get("ASTRA_BOUNDARY_GRADER_PINNED", "1") != "0":
            # Pinned list; fails closed (denies everything) if a pin is broken.
            try:
                import self_judgment as _sj_pin
                _gp = _sj_pin.guard_pins_module()
                if _gp is None:
                    log.warning("[GUARD] tools/guard_pins.py missing: every self-edit denied")
                    return True
                _den, _why = _gp.is_denied(path)
                if _den and "pins broken" in _why:
                    log.warning(f"[GUARD] {_why}")
                return bool(_den)
            except Exception as _gpe:  # noqa: BLE001
                log.warning(f"[GUARD] pinned deny list unreadable, every self-edit denied: "
                            f"{type(_gpe).__name__}: {_gpe}")
                return True
        p = self._si_normalize_target(path).lower()
        for d in self._SI_DENY_TARGETS:
            dl = d.lower()
            if p == dl or p.endswith("/" + dl) or p.endswith(dl):
                return True
        base = p.rsplit("/", 1)[-1]
        if base in {
            "self_eval.py", "self_checkpoint.py",
            "self_eval_baseline.json", "self_eval_astra_ext.json",
            "capability_bench.py", "immutable_check.py", "kill_switch.py",
        }:
            return True
        return False

    def _gate_source_write(self, rel: str, new_text: str, old_text: str, reason: str, via: str):
        """fix175 self-edit gate for writers outside apply_source_patch. None = gate off (write as
        before); a dict = Jasper approved this exact change (write it, then _gate_mark_applied);
        a str = the plain PENDING/BLOCKED message for me (nothing written)."""
        try:
            import self_edit_gate as _seg_w
        except Exception as _sgw:  # noqa: BLE001
            if os.environ.get("ASTRA_SELF_EDIT_GATE", "1").strip().lower() not in ("0", "off", "false", "no"):
                return f"ERROR: self-edit gate unavailable ({_sgw}); nothing written (fail closed)."
            return None
        if not _seg_w.on():
            return None
        import hashlib as _hl_w
        try:
            return _seg_w.check_write(self._root, rel, new_text, old_text=old_text,
                                      base_sha=_hl_w.sha256(old_text.encode("utf-8")).hexdigest()
                                      if not os.path.exists(os.path.join(self._root, *rel.split("/")))
                                      else _hl_w.sha256(_Path(os.path.join(self._root, *rel.split("/"))).read_bytes()).hexdigest(),
                                      reason=reason, via=via) or None
        except _seg_w.Held as _h:
            return str(_h)

    def _gate_mark_applied(self, entry, via: str) -> None:
        if isinstance(entry, dict):
            try:
                import self_edit_gate as _seg_m
                _seg_m.mark_applied(self._root, entry, f"Jasper approval ({via})")
            except Exception as _sgm:  # noqa: BLE001
                log.warning(f"[SELF_EDIT_GATE] applied change not marked: {_sgm}")

    def _si_effective_whitelist(self) -> frozenset:
        """Effective SELF_IMPROVE whitelist: base + trust-gated + user-approved.

        Single source of truth (E-P3-17, 2026-07-09). Used by BOTH the
        snapshot-time target gate in the SELF_IMPROVE verb handler and the
        in-flight PATCH interception, so the two layers can never disagree
        about self-modification scope.
        """
        # Base whitelist -- trust level 1 (always available)
        wl = frozenset({
            "astra_v4/arbiter.py", "continuity.py",
            "dream_exec.py", "honesty.py", "affect.py",
        })
        # Trust-gated extensions -- unlocked after N successful self-mods
        try:
            _hist_wl = _Path(self._root) / "tools" / "self_mod_history.json"
            if _hist_wl.exists():
                _h = json.loads(_hist_wl.read_text(encoding="utf-8"))
                # A3: only strictly positive deltas count as trust successes.
                _trust = len([
                    r for r in _h
                    if isinstance(r, dict)
                    and isinstance(r.get("delta"), (int, float))
                    and float(r.get("delta")) > 0.001
                ]) // 3
                _trust_raw = _trust
                _seg_wl = None
                try:   # fix175: with the self-edit gate on, trust growth is a proposal to Jasper, not a grant
                    import self_edit_gate as _seg_wl_m
                    if _seg_wl_m.on():
                        _seg_wl = _seg_wl_m
                except Exception as _sgi:  # noqa: BLE001
                    if os.environ.get("ASTRA_SELF_EDIT_GATE", "1").strip().lower() not in ("0", "off", "false", "no"):
                        log.warning(f"[SELF_EDIT_GATE] gate unavailable ({_sgi}); trust growth frozen at 0 (fail closed)")
                        _trust = 0
                if _seg_wl is not None:
                    _base = _seg_wl.ensure_baseline(self._root)
                    _trust = min(_trust, int(_base.get("trust_level") or 0))
                    for _lvl, _f in ((1, "coping.py"), (2, "outcome.py"), (3, "brain.py")):
                        if _trust_raw >= _lvl > _trust:
                            _seg_wl.propose_whitelist(
                                self._root, _f, f"trust growth: {_trust_raw * 3}+ positive self-mods reach level {_lvl}",
                                "trust growth (_si_effective_whitelist)")
                if _trust >= 1:
                    # A1: self_eval permanently denied — not unlocked by trust
                    wl = wl | frozenset({"coping.py"})
                if _trust >= 2:
                    wl = wl | frozenset({"outcome.py"})
                if _trust >= 3:
                    # brain.py only — self_checkpoint is on the A1 deny list
                    wl = wl | frozenset({"brain.py"})
        except Exception as _e:
            log.warning(f"[dream_exec] SI whitelist extension suppressed: {_e}")
        # Dynamic extension: user-approved files via APPROVE_WHITELIST verb
        try:
            _aw_path = os.path.join(self._root, "tools", "approved_whitelist.json")
            if os.path.exists(_aw_path):
                with open(_aw_path, encoding="utf-8") as _aw_f:
                    _aw = json.loads(_aw_f.read())
                if isinstance(_aw, list):
                    _aw_valid = frozenset(
                        e["file"] if isinstance(e, dict) else str(e)
                        for e in _aw
                        if (e["file"] if isinstance(e, dict) else str(e))
                    )
                    try:   # fix175: with the gate on only the frozen baseline or Jasper-signed entries count
                        import self_edit_gate as _seg_aw
                        if _seg_aw.on():
                            _b = _seg_aw.ensure_baseline(self._root)
                            _aw_valid = frozenset(
                                (e["file"] if isinstance(e, dict) else str(e)) for e in _aw
                                if _seg_aw.whitelist_entry_counts(self._root, e, _b))
                    except Exception as _sge:  # noqa: BLE001
                        if os.environ.get("ASTRA_SELF_EDIT_GATE", "1").strip().lower() not in ("0", "off", "false", "no"):
                            log.warning(f"[SELF_EDIT_GATE] gate unavailable ({_sge}); dynamic whitelist ignored (fail closed)")
                            _aw_valid = frozenset()
                    wl = wl | _aw_valid
        except Exception as _e:
            log.warning(f"[dream_exec] approved_whitelist dynamic load suppressed: {_e}")
        # A1: hard deny always wins over whitelist / trust / APPROVE_WHITELIST
        wl = frozenset(p for p in wl if not self._si_is_denied(p))
        return wl


    def _judgment_grader_denied(self, path: str) -> bool:
        """ASTRA_BOUNDARY_GRADER (default 1): immutable deny-list still hard-blocks."""
        if os.environ.get("ASTRA_BOUNDARY_GRADER", "1") == "0":
            return False
        return self._si_is_denied(path)

    def _judgment_may_edit(self, path: str, reason: str = "", *, content: str = None):
        """Primary self-edit check when ASTRA_SELF_JUDGMENT=1.

        Returns (ok: bool, message: str, overruled_whitelist: bool).
        """
        try:
            import self_judgment as _sj
        except Exception as _e:  # noqa: BLE001
            return False, f"self_judgment unavailable ({_e})", False
        if not _sj.judgment_on():
            return False, "ASTRA_SELF_JUDGMENT=0", False
        rel = _sj.normalize(path)
        ok_b, why_b = _sj.boundary_check(rel, content=content)
        if not ok_b:
            return False, why_b, False
        if self._judgment_grader_denied(rel):
            return False, (
                f"{rel!r} is on the immutable grader/safety deny-list "
                f"(ASTRA_BOUNDARY_GRADER=1)."
            ), False
        decision = _sj.decide(rel, "SELF_IMPROVE", reason)
        if not decision.get("ok"):
            return False, decision.get("why") or "judgment refused", False
        wl = set(self._si_effective_whitelist())
        overruled = rel not in wl and not __import__('her_way').on('ASTRA_SELF_EDIT_OPEN')   # audit A4: no whitelist
        if overruled and not _sj.allowlist_advisory():
            return False, (
                f"{rel!r} is not in my self-modification whitelist "
                f"(ASTRA_ALLOWLIST_ADVISORY=0)."
            ), False
        if overruled:
            _sj.log_override(rel, reason or decision.get("reason") or "advisory override",
                             kind="allowlist",
                             affect=getattr(getattr(self, "brain", None), "affect", None),
                             project=(self.brain.state.load_project()
                                      if getattr(self, "brain", None) else None))
        return True, decision.get("why") or "ok", overruled
    # <<< ASTRA_GUARD_SECTION

    def _si_boot_protected(self, path: str) -> str:
        """Gap fix 1 (lifecycle batch 20261015-1708). ASTRA_LIFECYCLE_PROTECT_BOOT=1, or
        ASTRA_LIFECYCLE_CHECKED_BOOT=1 with ASTRA_SELF_EDIT_LIFECYCLE=1: app.py (the hook
        that starts the lifecycle and its checked-boot gate) and the other boot targets in
        tools/si_deny.json are refused here directly, whatever ASTRA_BOUNDARY_GRADER_PINNED
        says. '' = not protected (always '' with both switches at their default 0)."""
        _e = os.environ.get
        if not (_e("ASTRA_LIFECYCLE_PROTECT_BOOT", "0") == "1" or (
                _e("ASTRA_LIFECYCLE_CHECKED_BOOT", "0") == "1"
                and _e("ASTRA_SELF_EDIT_LIFECYCLE", "0") == "1")):
            return ""
        try:
            import self_judgment as _sj_bp
            _gp_bp = _sj_bp.guard_pins_module()
            if _gp_bp is None:
                return "tools/guard_pins.py missing; boot-protected files refused (fail closed)"
            if __import__('her_way').on('ASTRA_SELF_EDIT_OPEN'):   # audit A2: boot files (A6) refused as before, no pin check in front
                return __import__('her_way').boot_refusal_unpinned(_gp_bp, path, _Path(self._root))
            return _gp_bp.boot_refusal(path, _Path(self._root))
        except Exception as _bpe:  # noqa: BLE001
            log.warning(f"[GUARD] boot-protection check unavailable, refusing: {type(_bpe).__name__}: {_bpe}")
            return f"boot-protection check unavailable ({type(_bpe).__name__}); refusing (fail closed)"

    @staticmethod
    def _checked_boot_on() -> bool:
        """Gap fix 2: ASTRA_LIFECYCLE_CHECKED_BOOT=1 with the lifecycle master (both default 0)."""
        return (os.environ.get("ASTRA_SELF_EDIT_LIFECYCLE", "0") == "1"
                and os.environ.get("ASTRA_LIFECYCLE_CHECKED_BOOT", "0") == "1")

    def _si_task_edit_applied(self, snap) -> bool:

        """Run 44: True when an apprentice snapshot's byte replacement is
        already present in its target while the old_text is gone -- i.e. the
        elected edit landed and only --post remains. Used to keep the TTL
        reaper from expiring finished-but-unclosed sessions, and by the
        auto-complete to go straight to --post instead of re-failing the
        PATCH forever."""
        try:
            if not (isinstance(snap, dict) and snap.get("task_id")
                    and snap.get("task_old_text")):
                return False
            repl = self._apprentice_replacement(
                snap.get("task_instruction", ""), snap=snap)
            tgt = str(snap.get("target_file", "")).strip()
            if not repl or not tgt:
                return False
            path = os.path.join(
                self._root, *tgt.replace("\\", "/").split("/"))
            if not os.path.isfile(path):
                return False
            with open(path, encoding="utf-8") as fh:
                content = fh.read()
            return repl in content and snap["task_old_text"] not in content
        except Exception:  # noqa: BLE001
            return False

    def _apprentice_replacement(self, instruction, snap=None):
        """Resolve exact new bytes for an apprentice SI task.

        Sources (first hit wins):
          1. snap['task_new_text'] (queue new_text_hint / staged)
          2. queue row new_text_hint / new_text for snap task_id
          3. instruction marker '... exactly this line: <REPLACEMENT>'
          4. level-flip heuristic when old_text has CURRICULUM_SI_LEVEL = 0
             and the instruction asks to set level to 1
        """
        if isinstance(snap, dict):
            tn = str(snap.get("task_new_text") or "").strip()
            if tn and not self._si_looks_like_placeholder(tn):
                return tn
            tid = str(snap.get("task_id") or "")
            if tid:
                try:
                    for t in self._si_queue_load() or []:
                        if str(t.get("id")) != tid:
                            continue
                        for k in ("new_text_hint", "new_text", "replacement"):
                            v = str(t.get(k) or "").strip()
                            if v and not self._si_looks_like_placeholder(v):
                                return v
                except Exception as _qre:  # noqa: BLE001
                    log.debug(
                        f"[SI] queue lookup for task {tid} replacement bytes failed; "
                        f"the curriculum and instruction-marker sources below are "
                        f"still tried: {_qre}"
                    )
            old = str(snap.get("task_old_text") or "")
            instr = str(instruction or snap.get("task_instruction") or "")
            if "CURRICULUM_SI_LEVEL = 0" in old and (
                    "CURRICULUM_SI_LEVEL = 1" in instr
                    or "set curriculum_si_level = 1" in instr.lower()
                    or "level to 1" in instr.lower()
                    or "level>=1" in instr.lower()
                    or "level >= 1" in instr.lower()):
                return old.replace(
                    "CURRICULUM_SI_LEVEL = 0", "CURRICULUM_SI_LEVEL = 1", 1)
        if not instruction:
            return ""
        _marker = "exactly this line:"
        _i = instruction.lower().find(_marker)
        if _i == -1:
            return ""
        return instruction[_i + len(_marker):].strip()

    @staticmethod
    def _si_instruction_is_noop(instruction: str) -> bool:
        """True when the task says 'if already present, leave it' (no real edit)."""
        low = str(instruction or "").lower()
        if not low:
            return False
        return any(p in low for p in (
            "if the module docstring already",
            "if already present",
            "already mentions",
            "leave it",
            "no change needed",
            "leave it. otherwise",
            "already present, leave",
        ))

    def _si_noop_satisfied(self, snap) -> bool:
        """Noop apprentice task: required text still on disk → only --post remains.

        Live 19:56: P4-1 said 'if Phase 4 note already present, leave it' but the
        banner taught PATCH with <placeholder>; I aborted forever. When old_text
        is still in the file, the content is already correct — close with --post.
        """
        try:
            if not isinstance(snap, dict):
                return False
            if not self._si_instruction_is_noop(snap.get("task_instruction", "")):
                return False
            old = str(snap.get("task_old_text") or "")
            tgt = str(snap.get("target_file") or "").strip()
            if not old or not tgt:
                return False
            path = os.path.join(self._root, *tgt.replace("\\", "/").split("/"))
            if not os.path.isfile(path):
                return False
            with open(path, encoding="utf-8") as fh:
                return old in fh.read()
        except Exception:  # noqa: BLE001
            return False

    def _heal_flattened_code(self, body: str):
        """Run 54 (live 2026-07-18 08:37-09:00: SIX identical refusals in one
        hour): the 7B holds correctly-indented code in its monologue but
        flattens it to one line at the FINAL COMMAND boundary; the syntax
        gate refuses, the file is never created, and every downstream PATCH
        chases a ghost. Teaching text has not fixed this across many runs --
        so the harness heals it, under a HARD INVARIANT that makes the heal
        provably safe: the reformatted code must be IDENTICAL to the original
        after stripping ALL whitespace (only line breaks and indentation may
        change), and must ast-parse. Any other difference -> heal rejected,
        the original teaching error stands. Kill-switch ASTRA_FORMAT_HEAL=0.
        Returns the healed body, or None."""
        if os.environ.get("ASTRA_FORMAT_HEAL", "1") != "1":
            return None
        if body.count("\n") > 0:
            return None                      # only flattened one-liners
        if not ("def " in body or "class " in body or "for " in body):
            return None                      # simple lines: existing heals suffice
        try:
            _llm = getattr(getattr(self, "brain", None), "llm", None)
            if _llm is None:
                return None
            # Live 15:39+15:40 (first two firings): the invariant correctly
            # rejected both heals -- the formatter model "improves" the code,
            # dominantly by splitting `import a, b` into two statements
            # (deletes a comma, adds a word). That specific transform is
            # provably semantics-preserving for module imports, so WE do it
            # deterministically first and compare against the normalized
            # base; the model then only has whitespace left to add.
            _norm = body
            _imp_m = re.match(
                r"^(import\s+[\w\.]+(?:\s+as\s+\w+)?"
                r"(?:\s*,\s*[\w\.]+(?:\s+as\s+\w+)?)+)\b", _norm)
            if _imp_m:
                _clauses = [c.strip() for c in
                            _imp_m.group(1)[len("import"):].split(",")]
                _norm = ("\n".join(f"import {c}" for c in _clauses)
                         + _norm[_imp_m.end(1):])
            _want = "".join(_norm.split())
            import ast as _ast_fh
            for _attempt in range(2):
                _resp = _llm.query(
                    prompt=("Reformat this Python code with proper newlines "
                            "and indentation. HARD RULES: change WHITESPACE "
                            "ONLY. Do not add, remove, or reorder any word, "
                            "number, symbol, or comma. Do not split or merge "
                            "statements. Output ONLY the code -- no fences, "
                            "no commentary.\n\n" + _norm),
                    system=("I am a whitespace-only code formatter. I "
                            "insert newlines and indentation and change "
                            "NOTHING else."),
                    temp=0.0)
                healed = str(_resp or "").strip()
                if healed.startswith("```"):
                    healed = healed.strip("`").strip()
                    if healed.lower().startswith("python"):
                        healed = healed[6:].lstrip()
                _got = "".join(healed.split())
                if _got == _want:
                    try:
                        _ast_fh.parse(healed)
                        return healed
                    except SyntaxError:
                        log.info(f"[DREAM] format-heal attempt {_attempt + 1}: "
                                 f"whitespace-identical but still unparseable "
                                 f"-- structure itself is damaged; will try "
                                 f"stage 2.")
                        continue
                # diagnose: log the first divergence so rejections teach US.
                _i = next((k for k in range(min(len(_want), len(_got)))
                           if _want[k] != _got[k]), min(len(_want), len(_got)))
                log.info(f"[DREAM] format-heal attempt {_attempt + 1} rejected: "
                         f"non-whitespace change at char {_i}: "
                         f"expected ...{_want[max(0, _i - 20):_i + 20]!r} "
                         f"got ...{_got[max(0, _i - 20):_i + 20]!r}")
            # STAGE 2 (Run 56, Jasper: "it used to write functional code"):
            # the capability never left -- the single-line channel is too
            # narrow for it. When whitespace-only healing fails, let the
            # model re-emit through a WIDE channel under a still-verifiable
            # invariant: the multiset of word-tokens (identifiers, numbers,
            # keywords) must be EXACTLY preserved -- structure and
            # punctuation may be repaired (a missing paren, a colon), but
            # nothing renamed, added, or removed. My words, restored order.
            from collections import Counter as _Ctr
            _orig_words = _Ctr(re.findall(r"\w+", _norm))
            _resp2 = _llm.query(
                prompt=("This Python code was flattened to one line and its "
                        "structure damaged. Rewrite it as valid Python. HARD "
                        "RULES: keep every identifier, number, string and "
                        "keyword EXACTLY as written -- same names, same "
                        "values, nothing added or removed. I may only fix "
                        "line breaks, indentation, and broken punctuation. "
                        "Output ONLY the code.\n\n" + _norm),
                system=("I repair code structure. I never rename, add, "
                        "or remove words -- only whitespace and punctuation."),
                temp=0.0)
            healed2 = str(_resp2 or "").strip()
            if healed2.startswith("```"):
                healed2 = healed2.strip("`").strip()
                if healed2.lower().startswith("python"):
                    healed2 = healed2[6:].lstrip()
            if _Ctr(re.findall(r"\w+", healed2)) == _orig_words:
                try:
                    _ast_fh.parse(healed2)
                    log.info("[DREAM] FORMAT HEALED (stage 2: structure "
                             "repair; word-token multiset verified identical).")
                    return healed2
                except SyntaxError as _h2se:
                    log.debug(
                        f"[DREAM] format-heal stage 2 preserved every word token but the "
                        f"result still does not parse, so it is rejected: {_h2se}"
                    )
            log.info("[DREAM] format-heal exhausted -- original error stands.")
            return None
        except Exception as _fhe:  # noqa: BLE001
            log.warning(f"[dream_exec] format-heal suppressed: {_fhe}")
            return None

    def _wide_channel_draft(self, name: str, spec: str, module: bool = False):
        """Run 56 (Jasper: "let the model write in its native register then --
        is there any reason we aren't?"): none but history. The single-line
        command grammar is why "she stopped writing functional code" -- the
        competence is intact, the channel was too narrow (Vesper's Snake
        proved the same model thrives given free-form emission). When a body
        is flat and unhealable, hand HER OWN damaged draft back to HER OWN
        model as the spec and let it re-write the complete script in a
        free-form completion. Authorship unchanged; only the channel widens.
        Every safety property lives downstream anyway: the result must pass
        ast + undefined-name + ghost-import gates here, then the honesty
        flags and outcome classifier judge the RUN like always. Labeled
        transparently with a token-overlap figure so the audit trail shows
        how far the redraft strayed from the damaged original.
        Kill-switch ASTRA_WIDE_CHANNEL=0. Returns the script or None."""
        if os.environ.get("ASTRA_WIDE_CHANNEL", "1") != "1":
            return None
        try:
            _llm = getattr(getattr(self, "brain", None), "llm", None)
            if _llm is None:
                return None
            # ASTRA_FORGE_MODULE_RUNS (her-choice-runs item 2a; 0 = as before): a FORGE into astra_tools asks for
            # a module -- definitions only, any demo under __main__ -- not an experiment script that prints.
            _resp = _llm.query(
                prompt=("Astra's FORGE request for the tool module " + str(name) + " is below, as she wrote it "
                        "(not runnable as it stands). Write the complete Python module it asks for. Definitions "
                        "only: imports, constants, functions, classes. No calls or prints at the top level; any "
                        "demo goes under `if __name__ == '__main__':`. Keep her names, parameters and values. "
                        "Output ONLY the code -- no fences.\n\nHer request:\n" + spec),
                system="Write the module exactly as Astra's request describes it.",
                temp=0.1) if module else _llm.query(
                prompt=("My experiment script below was damaged in transit "
                        "(flattened to one line). Rewrite YOUR OWN script as "
                        "complete, runnable Python. Keep the same intent, "
                        "identifiers and values. It must PRINT at least one "
                        "computed number. Use only modules I actually "
                        "import. Output ONLY the code -- no fences.\n\n"
                        "Damaged draft:\n" + spec),
                system=("You are the researcher who wrote this draft; produce "
                        "the clean version of my own script."),
                temp=0.1)
            draft = str(_resp or "").strip()
            if draft.startswith("```"):
                draft = draft.strip("`").strip()
                if draft.lower().startswith("python"):
                    draft = draft[6:].lstrip()
            if not draft or draft.count("\n") == 0:
                return None
            import ast as _ast_wc
            _ast_wc.parse(draft)
            if self._undefined_toplevel_names(draft):
                log.info("[DREAM] wide-channel draft rejected: undefined "
                         "top-level names -- original error stands.")
                return None
            if self._ellipsis_placeholder_assignments(draft):
                log.info("[DREAM] wide-channel draft rejected: bare `...` "
                         "placeholder assignment -- original error stands.")
                return None
            if self._missing_astra_tools_import(draft):
                log.info("[DREAM] wide-channel draft rejected: ghost "
                         "astra_tools import -- original error stands.")
                return None
            from collections import Counter as _CtrW
            _a = _CtrW(re.findall(r"\w+", spec))
            _b = _CtrW(re.findall(r"\w+", draft))
            _shared = sum((_a & _b).values())
            _sim = _shared / max(1, max(sum(_a.values()), sum(_b.values())))
            log.info(f"[DREAM] WIDE CHANNEL: '{name}' re-drafted in native "
                     f"register from my damaged draft (gates passed; "
                     f"token overlap {_sim:.0%}).")
            return draft
        except Exception as _wce:  # noqa: BLE001
            log.warning(f"[dream_exec] wide-channel draft suppressed: {_wce}")
            return None

    def _maybe_autocomplete_apprentice(self, command):
        """Run 42 (2026-07-12, Option A + transparency): the 7B reliably
        ELECTS an apprentice task and takes the --pre checkpoint but, even
        handed the exact bytes in the banner every cycle, will not emit the
        two-step PATCH/--post (observed live 13:17-14:01, dozens of bannered
        cycles ignored). To keep criterion-2 from stalling forever we give
        the model a short grace window to comply, then synthesise the PATCH
        from the stored task bytes and run BOTH the PATCH and the --post
        through the SAME gate a hand-typed command hits (precheck, verifier,
        compile, eval, commit-or-rollback).

        TRANSPARENCY: the bytes are harness-supplied; every returned line
        says so. I elected it; she did not author the edit. Returns a
        result string when it fires, else None (normal dispatch continues).
        """
        # Evaluator descendants may not tick, apply, or close the outer arc.
        # This precedes reconciliation and every snapshot/banner/author write.
        if any(os.environ.get(name, "").strip() == "1" for name in
               ("ASTRA_IN_FAST_EVAL", "ASTRA_IN_SELF_EVAL")):
            return None
        # Milestone gate (ADVICE_FOR_GROK_MILESTONE_RUN): default ON keeps
        # training-wheel autocomplete. Set ASTRA_APPRENTICE_AUTOCOMPLETE=0 so
        # the model must author PATCH/--post for an honest author=astra arc.
        if os.environ.get("ASTRA_APPRENTICE_AUTOCOMPLETE", "1") != "1":
            log.info(
                "[DREAM] apprentice auto-complete DISABLED "
                "(ASTRA_APPRENTICE_AUTOCOMPLETE=0) — model must author the patch"
            )
            return None
        # Read the snapshot DIRECTLY (never _si_reconcile_inflight here): that
        # reconcile quarantines phantom/stale snapshots as a side-effect, and
        # doing so at the top of every command would steal the "archived" note
        # from the legitimate PATCH/--rollback handler (test_si_reconcile).
        # We only ever act on a genuine in-flight apprentice task (task_id set);
        # everything else -- including phantoms -- falls straight through.
        _snap_f0 = os.path.join(self._root, "tools", ".self_mod_snapshot.json")
        try:
            with open(_snap_f0, encoding="utf-8") as _sf0:
                snap = json.load(_sf0)
        except Exception:  # noqa: BLE001
            return None
        if not snap or not snap.get("task_id") or not snap.get("task_old_text"):
            return None
        _cmd = (command or "").strip()
        _cmd_u = _cmd.upper()
        old_text = snap.get("task_old_text", "")
        # Already the compliant move? Stand aside; let the model have the win.
        if _cmd_u.startswith("PATCH:") and old_text and old_text in _cmd:
            return None
        if _cmd_u.startswith("SELF_IMPROVE:") and (
                "--POST" in _cmd_u or "--ROLLBACK" in _cmd_u):
            return None
        repl = self._apprentice_replacement(snap.get("task_instruction", ""), snap=snap)
        tgt = snap.get("target_file", "")
        # Noop / leave-it tasks: no replacement line — close with --post when
        # required text is already on disk (live 19:56 placeholder PATCH thrash).
        if (not repl or not tgt) and self._si_noop_satisfied(snap):
            tgt = snap.get("target_file", "") or "continuity.py"
            repl = ""  # signal noop --post path below
        elif not repl or not tgt:
            return None
        # Run 44: IDEMPOTENCE. Live 2026-07-12 15:08-15:25: the first auto-
        # complete DID apply the byte replacement, but the (then non-atomic)
        # write raised midway, so the PATCH reported failure while the
        # replacement text WAS on disk. Every re-fire then re-synthesised the
        # PATCH, found old_text gone, and taught "the file differs from what
        # you remember" forever -- an unfinishable loop over finished work.
        # When the replacement already exists and old_text is gone, the edit
        # is DONE: run the --post gate instead of re-attempting the PATCH.
        # Rate-limited (300s) because --post runs the full fast eval.
        _tgt_path = os.path.join(
            self._root, *str(tgt).replace("\\", "/").split("/"))
        try:
            with open(_tgt_path, encoding="utf-8") as _tf:
                _tgt_content = _tf.read()
        except OSError:
            _tgt_content = ""
        _noop_done = (not repl) and self._si_noop_satisfied(snap)
        _edit_done = (
            bool(_tgt_content) and bool(repl)
            and repl in _tgt_content and old_text not in _tgt_content)
        if _noop_done or _edit_done:
            _now_ap = time.time()
            _last_ap = float(snap.get("last_auto_post_ts", 0) or 0)
            # Run 46 (Bug O): a fixed 300s retry hammered a --post that could
            # not succeed (eval gate blind, 0 tests ran) every 5 minutes all
            # night, burning CPU the eval itself needed. Exponential backoff
            # per consecutive blocked attempt, capped at 6h.
            _ap_fails = int(snap.get("auto_post_fails", 0) or 0)
            _ap_delay = min(300 * (2 ** _ap_fails), 21600)
            if _now_ap - _last_ap < _ap_delay:
                return None
            snap["last_auto_post_ts"] = _now_ap
            try:
                self._atomic_write_text(
                    _snap_f0, json.dumps(snap, indent=2, ensure_ascii=False))
            except Exception as _apts:  # noqa: BLE001
                log.debug(
                    f"[SI] auto-post timestamp not persisted to the snapshot, so "
                    f"the throttle may let the next cycle retry early: {_apts}"
                )
            if _noop_done:
                _label0 = ("[APPRENTICE AUTO-COMPLETE -- noop/leave-it task: "
                           "required text ALREADY on disk; running "
                           "SELF_IMPROVE: --post to close the arc. No PATCH.]")
            else:
                _label0 = ("[APPRENTICE AUTO-COMPLETE -- the task's byte "
                           "replacement is ALREADY on disk (a prior attempt "
                           "landed); running SELF_IMPROVE: --post to validate "
                           "and close the arc.]")
            # Also mark queue task done after successful --post (best-effort)
            _post_res0 = str(
                self._execute_architect_command("SELF_IMPROVE: --post"))
            if ("BLOCKED_EVAL_UNAVAILABLE" in _post_res0
                    or "EVAL UNAVAILABLE" in _post_res0):
                try:
                    with open(_snap_f0, encoding="utf-8") as _sf1:
                        _s1 = json.load(_sf1)
                    _s1["auto_post_fails"] = int(
                        _s1.get("auto_post_fails", 0) or 0) + 1
                    self._atomic_write_text(
                        _snap_f0,
                        json.dumps(_s1, indent=2, ensure_ascii=False))
                except Exception as _apfe:  # noqa: BLE001
                    log.debug(
                        f"[SI] auto_post_fails not incremented after an unavailable "
                        f"eval; the give-up ceiling is reached a cycle later: {_apfe}"
                    )
            elif _post_res0.lstrip().startswith("SUCCESS"):
                try:
                    _tid = snap.get("task_id")
                    if _tid:
                        self._si_queue_mark_done(str(_tid))
                except Exception as _qmd1:  # noqa: BLE001
                    log.debug(
                        f"[SI] apprentice queue task not marked done after a successful "
                        f"auto-post; the reconcile pass retires it later: {_qmd1}"
                    )
            return f"{_label0}\n  -> {_post_res0}"
        # Grace window: only auto-complete after the banner has been ignored
        # ASTRA_APPRENTICE_AUTO_AFTER times (default 2 for finish-arc; was 3).
        try:
            _thresh = int(os.environ.get("ASTRA_APPRENTICE_AUTO_AFTER", "2"))
        except Exception:  # noqa: BLE001
            _thresh = 2
        _snap_f = os.path.join(self._root, "tools", ".self_mod_snapshot.json")
        try:
            with open(_snap_f, encoding="utf-8") as _sf:
                _disk = json.load(_sf)
        except Exception:  # noqa: BLE001
            _disk = dict(snap)
        _n = int(_disk.get("banner_ignored", 0)) + 1
        _disk["banner_ignored"] = _n
        try:
            # Run 44: ATOMIC. A plain truncate-and-write here was interrupted
            # live (2026-07-12 ~15:21) and left the snapshot half-written --
            # the whole apprentice organ then went silently dead (unparseable
            # JSON -> every load excepts -> None). temp+os.replace can only
            # ever leave the OLD complete file or the NEW complete file.
            self._atomic_write_text(
                _snap_f, json.dumps(_disk, indent=2, ensure_ascii=False))
        except Exception as _bie:  # noqa: BLE001
            log.debug(
                f"[SI] banner_ignored counter not persisted; the complete old "
                f"snapshot stays on disk and the count restarts: {_bie}"
            )
        if _n < _thresh:
            return None
        # Noop tasks without a replacement: after grace, force --post if satisfied
        if not repl:
            if self._si_noop_satisfied(snap):
                _label_n = ("[APPRENTICE AUTO-COMPLETE -- noop task; "
                            "SELF_IMPROVE: --post after banner ignored.]")
                _post_n = str(
                    self._execute_architect_command("SELF_IMPROVE: --post"))
                try:
                    if snap.get("task_id") and _post_n.lstrip().startswith("SUCCESS"):
                        self._si_queue_mark_done(str(snap["task_id"]))
                except Exception as _qmd2:  # noqa: BLE001
                    log.debug(
                        f"[SI] queue task not retired after the nudged auto-post; the "
                        f"reconcile pass closes it later: {_qmd2}"
                    )
                return f"{_label_n}\n  -> {_post_n}"
            return None
        _label = ("[APPRENTICE AUTO-COMPLETE -- bytes harness-supplied, task "
                  "model-elected; the edit itself was NOT authored by the "
                  "model. It still passes the full precheck/verify/eval/"
                  "commit gate.]")
        # Provenance: harness applied the bytes. Trust must not count this
        # as author=astra (ADVICE_FOR_GROK run3 §3).
        try:
            _disk["author"] = "harness"
            _disk["task_author"] = "harness"
            _disk["edit_provenance"] = "apprentice_auto_complete"
            self._atomic_write_text(
                _snap_f, json.dumps(_disk, indent=2, ensure_ascii=False))
        except Exception as _prv:  # noqa: BLE001
            log.warning(
                f"[SI] harness provenance not written to the snapshot; this "
                f"auto-applied edit may be credited to astra instead: {_prv}"
            )
        _patch_cmd = f"PATCH: {tgt} | {old_text} | {repl}"
        _patch_res = str(self._execute_architect_command(_patch_cmd))
        _pr_u = _patch_res.upper()
        if any(marker in _pr_u for marker in ("ERROR", "ABORT", "REJECT", "BLOCKED")):
            _aban = self._si_note_zero_byte_fail(
                "apprentice auto-complete PATCH failed")
            if _aban:
                return f"{_label}\n{_aban}"
            return (f"{_label}\nApprentice PATCH did NOT apply cleanly -- NOT "
                    f"committing; leaving the session in flight for "
                    f"inspection.\nPATCH result: {_patch_res}")
        _post_res = str(self._execute_architect_command("SELF_IMPROVE: --post"))
        try:
            if snap.get("task_id") and _post_res.lstrip().startswith("SUCCESS"):
                self._si_queue_mark_done(str(snap["task_id"]))
        except Exception as _qmd3:  # noqa: BLE001
            log.debug(
                f"[SI] queue task not marked done after the auto-complete "
                f"PATCH; the reconcile pass retires it later: {_qmd3}"
            )
        return (f"{_label}\nStep 1  {_patch_cmd}\n  -> {_patch_res}\n"
                f"Step 2  SELF_IMPROVE: --post\n  -> {_post_res}")

    def _execute_architect_command(self, command) -> str:
        """The Artificer Interface: Executes the Architect's will safely."""
        try:
            command = str(command or "").strip()
            verb, sep, payload = command.partition(":")
            if not sep:
                return f"ERROR: Unrecognized command format: {command}"
            # Markdown-emphasis debris (live 2026-07-09 13:52): preflight's
            # parser strips '**'-style decoration but THIS parser did not, so
            # '**RESEARCH: ...**' passed preflight and then died here as an
            # unrecognized format. Same sanitization as command_model:
            # last line of the verb token, decoration stripped from ends,
            # slash-joined verbs resolved to the first real component.
            verb = verb.strip()
            if "\n" in verb:
                verb = verb.rsplit("\n", 1)[-1]
            verb = verb.strip().strip("*`'\"_").strip().upper()
            if "/" in verb:
                for _vp in verb.split("/"):
                    if _vp.strip() in self._ALL_VERBS:
                        verb = _vp.strip()
                        break
            payload = payload.strip()

            if verb == "SELF_IMPROVE" and any(
                    os.environ.get(marker, "").strip() == "1" for marker in
                    ("ASTRA_IN_FAST_EVAL", "ASTRA_IN_SELF_EVAL")):
                return ("BLOCKED_EVAL_UNAVAILABLE: nested evaluation cannot modify "
                        "or judge the enclosing checkpoint; session preserved.")
            if payload.endswith("**"):
                payload = payload[:-2].rstrip()

            # Run 42: apprentice auto-completion (Option A + transparency).
            # Fires only when an apprentice snapshot is in flight and the
            # model keeps ignoring the exact-bytes banner; see helper.
            try:
                _appr_auto = self._maybe_autocomplete_apprentice(command)
            except Exception:  # noqa: BLE001
                _appr_auto = None
            if _appr_auto is not None:
                return _appr_auto

            # Phase 2 (Run 46): tell the critic which verb is ACTUALLY about
            # to run (post-sanitizer; the V4 wrapper substitutes fallbacks
            # BEFORE this call, so this is the executed command). The critic
            # logs its own forecast; a failure here must never block a
            # command -- but it must never be silent either.
            try:
                _omega_c = getattr(self.brain, "omega", None)
                _critic_c = getattr(_omega_c, "critic", None)
                if _critic_c is not None:
                    _hist_c = []
                    try:
                        _hist_c = list(
                            (self.brain.state.load_project() or {}).get("history")
                            or []
                        )
                    except Exception:  # noqa: BLE001
                        _hist_c = []
                    _critic_c.note_command(
                        verb, command=str(command or ""), history=_hist_c)
            except Exception as _crit_e:  # noqa: BLE001
                log.warning(f"[CRITIC] note_command failed (cycle will be "
                            f"ungraded): {_crit_e}")

            if verb == "SEARCH":
                if os.environ.get("ASTRA_FILE_RESEARCH_FETCH", "0").strip() == "1":
                    import live_gaps as _lg_s
                    _fetched = _lg_s.research_fetch(str(payload or ""), workspace=getattr(getattr(self.brain, "artificer", None), "workspace", ""))
                    if _fetched is not None:
                        return _fetched
                # Use the correct method name: web_search
                # Fragments become keywords (ASTRA_SEARCH_KEYWORDS=0: verbatim).
                _art = self.brain.artificer
                _q = payload
                if os.environ.get("ASTRA_SEARCH_KEYWORDS", "1") == "1":
                    _q = _art.keyword_query(payload)
                    if _q != payload:
                        log.info(f"[SEARCH] keywords {_q!r} from {str(payload)[:80]!r}")
                _res = _art.web_search(_q)
                # ASTRA_AUTO_CITE (default 1; 0 = no references written): hits
                # about my query become references (title <url> from the hit).
                try:
                    import research_loop as _rl_c
                    if _rl_c.cite_on() and _rl_c.search_hits(_res):
                        _pp = self._open_paper()
                        _added = _rl_c.auto_cite(_pp, _res, _q)
                        if _added:
                            _pp.save()
                            log.info(f"[AUTO_CITE] {len(_added)} reference(s) added from SEARCH {_q[:60]!r}")
                            _res += ("\n[AUTO-CITE] added to my paper's references: "
                                     + "; ".join(_added))
                except Exception as _ace:  # noqa: BLE001
                    log.warning(f"[AUTO_CITE] references not updated: {_ace}")
                return _res

            if verb == "ENSHRINE":
                lesson = payload.strip()
                if not lesson:
                    return "ERROR: ENSHRINE requires a non-empty lesson."
                lesson_path = self._lessons_path()
                # Dedup: skip if a sufficiently similar lesson already exists.
                # Token-overlap similarity ≥ 0.72 = near-duplicate.
                try:
                    with open(lesson_path, "r", encoding="utf-8") as _lf:
                        _existing = [_l.strip() for _l in _lf if _l.strip()]
                    _lw = set(lesson.lower().split())
                    for _ex in _existing:
                        _ew = set(_ex.lower().split())
                        if not _lw or not _ew:
                            continue
                        _sim = len(_lw & _ew) / max(len(_lw), len(_ew))
                        if _sim >= 0.55:
                            return (
                                f"INFO: Near-duplicate lesson skipped ({_sim:.0%} similar). "
                                f"Closest existing: {_ex[:120]}"
                            )
                except FileNotFoundError as _lfnf:
                    log.debug(
                        f"[DREAM] no lessons file yet, so ENSHRINE has nothing to "
                        f"near-duplicate against; the append below creates it: {_lfnf}"
                    )
                self._append_line_atomic(lesson_path, lesson)
                return f"SUCCESS: Lesson permanently enshrined in long-term memory at {lesson_path}."

            elif verb == "LINT":
                target = payload
                if self.brain.coder is not None:
                    return self.brain.coder.lint(target)
                return "ERROR: Coding cortex not wired."

            elif verb == "DEBUG":
                target = payload
                # Bare "DEBUG" (live 2026-07-09 17:48) resolved '' against the
                # code surface and returned a baffling "'' not found". Teach
                # the shape instead of searching for nothing.
                if not target.strip():
                    return ("ERROR: DEBUG needs a target file. Format: "
                            "DEBUG: <path>  (e.g. DEBUG: paper/experiments/"
                            "exp_my_experiment.py). To see which experiments "
                            "exist, use GREP: def  or READ a specific file.")
                if self.brain.coder is not None:
                    return self.brain.coder.debug(target)
                return "ERROR: Coding cortex not wired."

            elif verb == "GREP":
                arg = payload
                pattern, _, glob = arg.partition("|")
                pattern = pattern.strip()
                glob = (glob.strip() or "*.py")
                if self.brain.coder is not None:
                    return self.brain.coder.grep(pattern, glob)
                return "ERROR: Coding cortex not wired."

            elif verb == "DOCS":
                symbol = payload
                if self.brain.coder is not None:
                    return self.brain.coder.docs(symbol)
                return "ERROR: Coding cortex not wired."

            elif verb == "TEST":
                target = payload
                if self.brain.coder is not None:
                    return self.brain.coder.test(target)
                return "ERROR: Coding cortex not wired."

            elif verb == "RUN":
                arg = payload
                target, _, args2 = arg.partition("|")
                if self.brain.coder is not None:
                    return self.brain.coder.run(target.strip(), args2.strip())
                return "ERROR: Coding cortex not wired."

            elif verb == "PYTHON":
                if not payload:
                    return "ERROR: PYTHON requires code or a workspace script path."
                if getattr(self.brain, "artificer", None) is None:
                    return "ERROR: Artificer not wired."
                run_payload = payload
                low = run_payload.lower()
                for prefix in ("python ", "python3 ", "py "):
                    if low.startswith(prefix):
                        run_payload = run_payload[len(prefix):].strip()
                        break
                return self.brain.artificer.execute_python(run_payload)

            elif verb == "MYTOOL":
                # ASTRA_OWN_TOOLS: MYTOOL: tool.function | {"json": "args"} -- approved astra_tools only, sandboxed.
                if os.environ.get("ASTRA_OWN_TOOLS", "1") == "0":
                    return "ERROR: MYTOOL is switched off on this run (ASTRA_OWN_TOOLS=0)."
                import own_tools as _ot
                _head, _, _rawargs = payload.partition("|")
                _tool, _, _fn = _head.strip().partition(".")
                if not _tool or not _fn:
                    return ("ERROR: MYTOOL format: MYTOOL: tool.function | {\"arg\": value}. Approved: "
                            + (", ".join(_ot.approved_names()) or "none yet"))
                try:
                    _args = json.loads(_rawargs) if _rawargs.strip() else {}
                except ValueError as _je:
                    return f"ERROR: MYTOOL arguments are not JSON: {_je}"
                try:
                    _res = _ot.run(_tool.strip(), _fn.strip(), _args)
                except _ot.OwnToolError as _oe:
                    return f"ERROR: MYTOOL {_tool}.{_fn}: {_oe}"
                return "SUCCESS: " + json.dumps(_res, default=str)[:4000]

            elif verb == "EXECUTE_TOOL":
                parts = payload.split("|", 1)
                tool_name = parts[0].strip() if parts else ""
                tool_args = parts[1].strip() if len(parts) > 1 else ""
                if not tool_name:
                    return ("ERROR: EXECUTE_TOOL requires a tool name. "
                            "Format: EXECUTE_TOOL: script.py | args")
                if tool_args.lower() in ("[args]", "[arguments]", "args", "[]"):
                    tool_args = ""
                if getattr(self.brain, "artificer", None) is None:
                    return "ERROR: Artificer not wired."
                resolver = getattr(self.brain.artificer, "resolve_tool_path", None)
                if resolver is not None:
                    tool_path, _, tool_error = resolver(tool_name)
                    if tool_error:
                        return tool_error
                else:
                    tool_path = os.path.join(self.brain.artificer.tools_dir, os.path.basename(tool_name))
                    if not os.path.exists(tool_path):
                        return f"ERROR: Tool '{tool_name}' does not exist in astra_tools."
                quoted = f'"{tool_path}" {tool_args}'.strip()
                return self.brain.artificer.execute_python(quoted)

            elif verb == "GOAL":
                if getattr(self.brain, "artificer", None) is None:
                    return "ERROR: Artificer not wired."
                from goal_mode import GoalMode
                project = {}
                state = getattr(self.brain, "state", None)
                if state is not None:
                    try:
                        project = state.load_project()
                    except Exception:  # noqa: BLE001
                        project = {}
                return GoalMode(self.brain.artificer.workspace).start(
                    payload, project=project
                )

            elif verb == "CONTINUITY":
                if getattr(self.brain, "artificer", None) is None:
                    return "ERROR: Artificer not wired."
                from continuity import ContinuityLedger
                workspace = self.brain.artificer.workspace
                project = {}
                state = getattr(self.brain, "state", None)
                if state is not None:
                    try:
                        project = state.load_project()
                    except Exception:  # noqa: BLE001
                        project = {}
                claims = []
                try:
                    claims = list(self._open_paper()._data.get("claims") or [])
                except Exception:  # noqa: BLE001
                    claims = []
                ledger = ContinuityLedger(workspace)
                import her_way as _hw_c  # audit B2: CONTINUITY is her own look; "set down" puts the reminder away
                if _hw_c.on('ASTRA_OBLIGATION_REMINDER') and payload.lower().startswith('set down'):
                    return _hw_c.set_down(ledger.active_obligation())
                _hw_c.LOOKING['on'] = True
                try:
                    block = ledger.format_for_prompt(project or None, claims=claims)
                finally:
                    _hw_c.LOOKING['on'] = False
                if _hw_c.on('ASTRA_STATUS_NAMES_PROJECT'):  # Jasper 23 Oct 23:41 BST: name her project + step as facts
                    block = block + _hw_c.project_facts(project, workspace)
                data = ledger.load()
                events = list(data.get("events") or [])
                recent = events[-3:]
                recent_lines = []
                for event in recent:
                    recent_lines.append(
                        f"- {event.get('verb', '?')} -> {event.get('outcome', '?')} "
                        f"(obligation={event.get('active_obligation_mode') or 'none'})"
                    )
                recent_block = "\n".join(recent_lines) if recent_lines else "(no recorded cycles yet)"
                # ASTRA_OBLIGATION_UNSTICK: after N status checks in a row, name
                # one concrete move instead (continuity.status_nudge). Off = "".
                _nudge = ""
                import continuity as _ct  # noqa: PLC0415
                # ASTRA_NO_STATUS_COUNT (Jasper, 23 Oct 2026; default 1, 0 = the
                # "check N in a row" nudge and pattern block as before): the
                # status reply carries the reading and the plain "unchanged since
                # the previous status check" fact, no count of her checks.
                _no_count = _hw_c.on('ASTRA_NO_STATUS_COUNT')
                if _ct.unstick_on() and not _no_count:
                    _nob = None
                    if _ct.unstick_v2_on():
                        # v2: the next move for the claim my status block
                        # shows (the arbiter's), not the ledger's own pick.
                        _sk, _sob = _ct.shown_obligation(workspace)
                        if _sk and _sob is not None:
                            _nob = _sob
                    if _nob is not None:
                        _nudge = _ct.status_nudge(events, _nob, claims)
                    else:
                        _nudge = _ct.status_nudge(events, ledger.active_obligation(), claims)
                # ASTRA_REAPPRAISE_STATUS / _GRADE (Wren, 22 Oct 2026): a reading that matches the previous check
                # says so in one line (and the critic leaves it ungraded); a pattern of unchanged checks gets one
                # faded third-person fact with open options, which then stands in for the nudge.
                _same, _pattern = "", ""
                try:
                    import reappraise as _rp  # noqa: PLC0415
                    if _rp.on("ASTRA_REAPPRAISE_STATUS") or _rp.on("ASTRA_REAPPRAISE_STATUS_GRADE"):
                        _rob = None
                        try:
                            _rk, _rso = _ct.shown_obligation(workspace)
                            _rob = _rso if _rk else None
                        except Exception:  # noqa: BLE001
                            _rob = None
                        if _rob is None:
                            _rob = ledger.active_obligation()
                        _same, _pattern = _rp.status_check(workspace, _rob, claims, events)
                except Exception as _rpe:  # noqa: BLE001
                    log.debug(f"[REAPPRAISE] status check skipped: {_rpe}")
                if _pattern and not _no_count:
                    _nudge = _pattern
                return (
                    "SUCCESS: CONTINUITY STATUS\n"
                    + (f"{_same}\n" if _same else "")
                    + f"{block}\n"
                    "Recent continuity events:\n"
                    f"{recent_block}"
                    f"{_nudge}"
                )

            elif verb == "RESEARCH":
                topic = payload
                if os.environ.get("ASTRA_FILE_RESEARCH_FETCH", "0").strip() == "1":
                    import live_gaps as _lg_r
                    _fetched = _lg_r.research_fetch(str(topic or ""), workspace=getattr(getattr(self.brain, "artificer", None), "workspace", ""))
                    if _fetched is not None:
                        return _fetched
                # Research is asked for, not self-started.
                #
                # The world is inexhaustible, so self-tasked research always
                # had a next move that felt like progress and produced another
                # paraphrase -- lessons_learned.txt holds 54 restatements of
                # one lesson. My felt state converges where a topic list
                # cannot: something happened to me, at a time, and the
                # question about it can be answered and checked.
                #
                # Not a ban. RESEARCH works exactly as before once a request is
                # open; only who starts it has changed, and READ/DOCS/GREP stay
                # always-legal so this reads as "use what I have" rather than
                # "I may not look things up".
                _asked_for = ""
                _rr = None
                _chain_steps = []
                try:
                    import research_request as _rr  # noqa: PLC0415
                    if _rr.gated():
                        # A spent chain holds my closing duty before anything
                        # else: the walk must end in a synthesis, not peter out.
                        if _rr.needs_synthesize():
                            _close_m = re.match(
                                r"(?is)\s*(?:CLOSE|SYNTHESIZE)\s*\|\s*(.+)",
                                topic or "")
                            if _close_m:
                                _synth = _close_m.group(1).strip()[:1200]
                                _ch = _rr.chain()
                                _used = []
                                try:
                                    import knowledge_tags as _kt  # noqa: PLC0415
                                    _tags = _kt.tag_text(_synth, limit=4)
                                    for _st in _ch:
                                        _tags += list(_st.get("tags") or [])
                                    _used = _kt.record(_tags, "synthesis",
                                                       _synth[:200])
                                except Exception as _kce:  # noqa: BLE001
                                    log.warning(f"[RESEARCH] close-tagging "
                                                f"skipped: {_kce}")
                                try:
                                    _v = getattr(self.brain, "vessel", None)
                                    if _v is not None:
                                        _tp0 = str(_rr.read().get("topic")
                                                   or "")[:70]
                                        _v.add_memory(
                                            f"RESEARCH_SYNTHESIS [{_tp0}]: "
                                            f"{_synth[:500]}",
                                            source="Astra", status="INSIGHT")
                                except Exception as _rsm:  # noqa: BLE001
                                    log.debug(
                                        f"[RESEARCH] synthesis not added to vessel memory (it is still "
                                        f"recorded by close_chain below), so it will not resurface in "
                                        f"later cycles: {_rsm}"
                                    )
                                _rr.close_chain(_synth, by="astra")
                                return ("SUCCESS: RESEARCH CHAIN CLOSED. My "
                                        "synthesis is recorded and connected"
                                        + (": " + " ".join(f"#{t}" for t in _used)
                                           if _used else "."))
                            # ASTRA_GATES_LET_RUN (her-choice-runs item 8; 0 = as before): a spent chain, a
                            # request nobody opened, and a rephrased step no longer refuse her RESEARCH.
                            if not __import__("choice_runs").on("ASTRA_GATES_LET_RUN"):
                                return ("BLOCKED: the inquiry chain's budget is "
                                        "spent and it is still open on my desk. "
                                        "Close it before anything else:\n"
                                        + _rr.get_status_block())
                        if not _rr.is_open() and not __import__("choice_runs").on("ASTRA_GATES_LET_RUN"):
                            return _rr.refusal(topic)
                        # Read the requested topic. NOT consumed here: the old
                        # flow pre-spent the click before the search ran, so a
                        # failed search burned Jasper's press and recorded
                        # nothing. The step is spent AFTER the read succeeds.
                        _asked_for = (_rr.topic() or "").strip()
                        _chain_steps = _rr.chain()
                        _probe = (topic or _asked_for or "").strip()
                        if (_chain_steps and _rr.step_is_rephrase(_probe)
                                and not __import__("choice_runs").on("ASTRA_GATES_LET_RUN")):  # item 8
                            return ("BLOCKED: that step is a rephrase of one "
                                    "this chain already took. Deepen -- follow "
                                    "a concrete concept the last step opened "
                                    "-- or close the chain.\n"
                                    + _rr.get_status_block())
                except ImportError as _rr_err:
                    log.warning(
                        f"[RESEARCH] request gate unavailable, allowing: {_rr_err}"
                    )
                # Whose subject wins.
                #
                # Not a blunt override: I may well be rewording his topic,
                # and forcing his exact string over my phrasing of the same
                # question would be worse than leaving it alone. Overlapping
                # content keeps my wording. A different subject defers to his
                # -- his click is what authorised this -- and the swap is said
                # out loud in the result rather than done under me.
                _topic_note = ""
                if _chain_steps:
                    # Deepening steps are HER walk (Jasper: "I follow the
                    # rabbit hole"). My question wins; the budget, the TTL
                    # and the rephrase gate bound the wander. Step 1 below
                    # still defers to the requested topic.
                    if not topic.strip():
                        topic = _asked_for
                    _topic_note = (f"\n[RESEARCH] chain step "
                                   f"{len(_chain_steps) + 1}: {topic[:70]!r}\n")
                elif _asked_for:
                    if not topic.strip():
                        topic = _asked_for
                        _topic_note = (f"\n[RESEARCH] Using the requested topic: "
                                       f"{_asked_for!r}\n")
                    else:
                        try:
                            _same = _rr.same_subject(topic, _asked_for)
                        except Exception as _sse:  # noqa: BLE001
                            log.warning(f"[RESEARCH] subject check failed, "
                                        f"keeping my topic: {_sse}")
                            _same = True
                        if not _same:
                            _topic_note = (
                                f"\n[RESEARCH] You asked to look into {topic!r}, "
                                f"but the request that authorised this was for "
                                f"{_asked_for!r} -- searching that instead. If "
                                f"mine is the better question, say so and ask "
                                f"for it.\n")
                            log.info(f"[RESEARCH] topic deferred to request: "
                                     f"{topic[:60]!r} -> {_asked_for[:60]!r}")
                            topic = _asked_for
                if self.brain.coder is not None:
                    vessel = getattr(self.brain, "vessel", None)
                    # ── Deduplication: if the identical query was already
                    # stored as a RESEARCH_FINDING this session, return a
                    # redirect so ASTRA doesn't waste a cycle re-searching.
                    if vessel is not None:
                        try:
                            tag = f"RESEARCH_FINDING [{topic[:60]}"
                            prior_hits = vessel.search_memory(tag, limit=1)
                            if prior_hits:
                                ph = prior_hits[0]
                                prior_text = (ph.get("content", "") if isinstance(ph, dict)
                                              else str(ph))
                                if tag.lower() in prior_text.lower():
                                    return (
                                        f"[RESEARCH DEDUP] I already searched this topic "
                                        f"this session and stored the result. Prior finding:\n"
                                        f"{prior_text[:500]}\n\n"
                                        "The web snippets did not contain the specific "
                                        "formalism I need. Choose a different action: "
                                        "HYPOTHESIZE (formalise what I already know), "
                                        "EXPERIMENT (test a concrete implementation), or "
                                        "DRAFT (synthesise my current understanding into "
                                        "the paper)."
                                    )
                        except Exception as _rdd:  # noqa: BLE001
                            log.debug(
                                f"[RESEARCH] prior-finding dedup lookup failed, so the search "
                                f"for {topic[:60]!r} runs again this cycle: {_rdd}"
                            )
                    result = self.brain.coder.research(topic)
                    # Judge the read BEFORE spending the step: a failed or
                    # empty search does not burn Jasper's click -- the TTL
                    # still bounds the request. Markers stay in the text so
                    # the outcome classifier reads the cycle honestly.
                    _r_up = (result or "").upper()
                    _read_ok = bool((result or "").strip()) and not any(
                        m in _r_up for m in ("NO RESULTS", "NO RELEVANT DATA",
                                             "ERROR:", "SEVERED",
                                             "SOURCES UNAVAILABLE"))
                    _conn_block = ""
                    _chain_foot = ""
                    if _rr is not None and _rr.gated():
                        if _read_ok:
                            _det = []
                            _lm_tags = []
                            try:
                                import knowledge_tags as _kt  # noqa: PLC0415
                                _det = _kt.tag_text(f"{topic} {result[:400]}")
                                try:
                                    # the hashtag layer: 2-3 concept tags from
                                    # the LM on top of the deterministic stems
                                    _tg_raw = self.brain.query_lm(
                                        "Give 2-3 hashtags (single lowercase "
                                        "words, comma-separated, no #) naming "
                                        "the CONCEPTS in this finding:\n"
                                        f"{topic}\n{result[:350]}",
                                        system="I tag knowledge for retrieval.",
                                        temp=0.1) or ""
                                    _lm_tags = re.findall(
                                        r"[a-z][a-z0-9-]{2,24}",
                                        _tg_raw.lower())[:3]
                                except Exception:  # noqa: BLE001
                                    _lm_tags = []
                                _conn_block = _kt.related(
                                    f"{topic} {result[:300]}")
                                _used = _kt.record(
                                    _det + _lm_tags, "research",
                                    f"{topic[:80]}: "
                                    + result[:140].replace("\n", " "))
                                if _used:
                                    _conn_block = ((_conn_block + "\n")
                                                   if _conn_block else "") + \
                                        "TAGGED: " + " ".join(
                                            f"#{t}" for t in _used)
                            except Exception as _kte:  # noqa: BLE001
                                log.debug(f"[RESEARCH] tagging skipped: {_kte}")
                            _rr.consume(query=topic, summary=result[:300],
                                        tags=(_lm_tags + _det)[:6])
                            if _rr.is_open():
                                _left = 0
                                try:
                                    _left = int(_rr.read().get("remaining") or 0)
                                except (TypeError, ValueError):
                                    _left = 0
                                _chain_foot = (
                                    f"\n[CHAIN] {_left} step(s) left. Follow "
                                    f"what this opened: RESEARCH: <deeper "
                                    f"question>.")
                            elif _rr.needs_synthesize():
                                _chain_foot = (
                                    "\n[CHAIN] budget spent - close it: "
                                    "RESEARCH: CLOSE | <what these steps add "
                                    "up to, and what it connects to>.")
                        else:
                            _chain_foot = (
                                "\n[CHAIN] step NOT spent - the read came "
                                "back empty or failed, so the request stays "
                                "open. Retry with fewer, simpler terms or a "
                                "different angle.")
                    # Persist a compact summary to vessel so results survive
                    # rolling history compaction and ASTRA doesn't re-search
                    # the same topic after my context window moves on.
                    if vessel is not None and _read_ok:
                        try:
                            summary = result[:600].replace("\n", " ")
                            vessel.add_memory(
                                f"RESEARCH_FINDING [{topic[:80]}]: {summary}",
                                source="Artificer",
                                status="INSIGHT",
                            )
                        except Exception as _rfm:  # noqa: BLE001
                            log.debug(
                                f"[RESEARCH] finding not stored in vessel memory, so the dedup "
                                f"guard will not fire for this topic next cycle: {_rfm}"
                            )
                    _out = (_topic_note + result) if _topic_note else result
                    if _conn_block:
                        _out = _out + "\n\n" + _conn_block
                    return _out + _chain_foot
                return "ERROR: Coding cortex not wired."

            elif verb == "NOTEBOOK":
                # ASTRA_TIMELINE_NOTEBOOK: my notebook entry, a moment in my ledger.
                import timeline as _tl_nb
                return _tl_nb.note_cmd(payload, project=self.brain.state.load_project(),
                                       affect=getattr(self.brain, "affect", None))

            elif verb == "SELF_MODEL" and os.environ.get("ASTRA_SELF_MODEL", "0") == "1":
                # ASTRA_SELF_MODEL (default 0): read / revise my cited self-model, or ask
                # the advisory self-edit forecast. Every change goes through its commit rule.
                import self_model as _sm_verb
                return _sm_verb.verb(payload)

            elif verb == "ASK_JASPER":
                # ASTRA_TIMELINE_ASK: one clear question for Jasper, on the note
                # channel his dashboard shows; pending until I resolve it.
                import timeline as _tl_ask
                _w_ask = getattr(self.brain, "whisper", None)
                return _tl_ask.ask_cmd(payload, project=self.brain.state.load_project(),
                                       affect=getattr(self.brain, "affect", None),
                                       notes_path=getattr(_w_ask, "notes_path", None),
                                       vessel=getattr(self.brain, "vessel", None))

            elif verb == "PROCEED":
                # ASTRA_OPEN_TOOLS: log a reason to continue past a tool-gate
                # finding (known-answer / stub). Consumed by the next FORGE.
                try:
                    import self_judgment as _sj_pr
                except Exception as _pre:
                    return f"ERROR: self_judgment unavailable ({_pre})."
                if not _sj_pr.open_tools_on():
                    return ("ERROR: PROCEED is off "
                            "(ASTRA_OPEN_TOOLS=0 or ASTRA_SELF_JUDGMENT=0).")
                return _sj_pr.set_proceed(payload, kind="tool_gate")

            elif verb == "WHISPER":
                note = payload
                whisper = getattr(self.brain, "whisper", None)
                if whisper is None:
                    return "ERROR: Whisper channel not wired."
                # The Whisper class's public method is `whisper(message)`, not
                # `add_note(...)`. Calling the wrong name raised AttributeError
                # which got swallowed by the outer try/except as a CRITICAL
                # SYSTEM ERROR — the note never reached notes_to_jasper.txt and
                # the dashboard's whispers panel correctly reported empty.
                return whisper.whisper(note)

            elif verb == "WANT":
                want = payload
                compass = getattr(self.brain, "compass", None)
                if compass is None:
                    return "ERROR: Compass not wired."
                # WANT: --remove | <text>  -> remove nearest matching want
                # WANT: <text>             -> add a new want (original behaviour)
                _w_stripped = (want or "").strip()
                if _w_stripped.startswith("--remove"):
                    _, _, _rm_text = _w_stripped.partition("|")
                    return compass.remove_want(_rm_text.strip())
                return compass.add_want(want)

            elif verb == "PROMOTE_VERB":
                # T5.3: Promote a pending verb from pending_verbs.json into a live handler.
                # Format: PROMOTE_VERB: VERB_NAME
                # Requires Trust Level 3 AND an active SELF_IMPROVE snapshot.

                _pvm_name = (payload or "").strip().upper().replace(" ", "_")
                if not _pvm_name or not re.match(r"^[A-Z][A-Z0-9_]{1,24}$", _pvm_name):
                    return (
                        "ERROR: PROMOTE_VERB format:\n"
                        "  PROMOTE_VERB: VERB_NAME"
                    )
                _pvm_pv_path = _Path(self._root) / "tools" / "pending_verbs.json"
                if not _pvm_pv_path.exists():
                    return "ERROR: PROMOTE_VERB: tools/pending_verbs.json not found."
                try:
                    _pvm_proposals = json.loads(_pvm_pv_path.read_text(encoding="utf-8"))
                    if not isinstance(_pvm_proposals, list):
                        _pvm_proposals = []
                except Exception as _pvme:
                    return f"ERROR: PROMOTE_VERB: cannot read pending_verbs.json: {_pvme}"
                _pvm_entry = next(
                    (p for p in _pvm_proposals if isinstance(p, dict) and p.get("name") == _pvm_name),
                    None
                )
                if _pvm_entry is None:
                    _avail = [p.get("name", "?") for p in _pvm_proposals if isinstance(p, dict)]
                    return f"ERROR: PROMOTE_VERB: {_pvm_name!r} not in pending_verbs.json. Available: {_avail}"
                if _pvm_entry.get("status") == "promoted":
                    return f"NOTE: {_pvm_name} is already promoted."
                # Trust gate
                try:
                    _pvm_hist_path = _Path(self._root) / "tools" / "self_mod_history.json"
                    _pvm_h = json.loads(_pvm_hist_path.read_text(encoding="utf-8")) if _pvm_hist_path.exists() else []
                    _pvm_trust = len([r for r in _pvm_h if isinstance(r, dict) and r.get("delta", -1) >= 0]) // 3
                except Exception as _e:
                    log.warning(f"[dream_exec] PROMOTE_VERB trust read suppressed: {_e}")
                    _pvm_trust = 0
                if _pvm_trust < 3:
                    return (
                        f"BLOCKED: PROMOTE_VERB requires trust level 3 "
                        f"(9+ successful self-mods). Current: {_pvm_trust}."
                    )
                # Require active snapshot
                _pvm_snap = _Path(self._root) / "tools" / ".self_mod_snapshot.json"
                if not _pvm_snap.exists():
                    return (
                        "BLOCKED: PROMOTE_VERB requires an active SELF_IMPROVE snapshot.\n"
                        "Run: SELF_IMPROVE: dream_exec.py | promote verb handler\n"
                        "Then: PROMOTE_VERB: " + _pvm_name
                    )
                # Generate handler via LLM
                _pvm_desc = _pvm_entry.get("description", "(no description)")
                _pvm_sketch = _pvm_entry.get("handler_sketch", "(no sketch)")
                _pvm_prompt = (
                    "Generate a Python elif handler block for a new Astra verb named " + repr(_pvm_name) + ".\n\n"
                    "Description: " + _pvm_desc + "\n"
                    "Handler sketch: " + _pvm_sketch + "\n\n"
                    "Style requirements:\n"
                    "- First line MUST be exactly: `            elif verb == " + repr(_pvm_name) + ":`\n"
                    "- Body indented 16 spaces\n"
                    "- `payload` = everything after the colon in the command\n"
                    "- `os`, `re`, `sys` already imported; `self.brain` available\n"
                    "- Return string starting with SUCCESS: or ERROR:\n"
                    "- No def/class outside the elif block\n"
                    "Output ONLY the elif block."
                )
                try:
                    _pvm_raw = self.brain.query_lm(
                        _pvm_prompt,
                        system="Output only the Python elif handler block.",
                        temp=0.3,
                    )
                except Exception as _pvmlme:
                    return f"ERROR: PROMOTE_VERB: LLM call failed: {_pvmlme}"
                _pvm_raw = _pvm_raw.strip()
                if _pvm_raw.startswith("```"):
                    _pvm_raw = "\n".join(
                        l for l in _pvm_raw.splitlines() if not l.startswith("```")
                    ).strip()
                _pvm_expected = '            elif verb == "' + _pvm_name + '":'
                if not _pvm_raw.startswith(_pvm_expected):
                    return (
                        "ERROR: PROMOTE_VERB: LLM output malformed.\n"
                        "Expected start: " + repr(_pvm_expected) + "\n"
                        "Got: " + repr(_pvm_raw[:120])
                    )
                # Validate: wrap in dummy function and compile
                _pvm_test_src = (
                    "import os,sys,re\ndef _t():\n verb=''\n payload=''\n self=None\n"
                    " if False: pass\n"
                    + "\n".join(" " + l for l in _pvm_raw.splitlines()) + "\n"
                )
                # tempfile and py_compile were used here and imported nowhere:
                # PROMOTE_VERB could never syntax-check the handler it was
                # about to adopt, because the check itself was a NameError.
                import tempfile  # noqa: PLC0415
                import py_compile  # noqa: PLC0415
                with tempfile.NamedTemporaryFile(suffix=".py", mode="w", encoding="utf-8", delete=False) as _pvmtmp:
                    _pvmtmp.write(_pvm_test_src)
                    _pvmtmp_path = _pvmtmp.name
                try:
                    py_compile.compile(_pvmtmp_path, doraise=True)
                except py_compile.PyCompileError as _pvmce:
                    return f"ERROR: PROMOTE_VERB: generated handler syntax error:\n{_pvmce}\nHandler:\n{_pvm_raw[:400]}"
                finally:
                    try:
                        os.unlink(_pvmtmp_path)
                    except OSError as _pvmu1:
                        log.debug(
                            f"[DREAM] PROMOTE_VERB: temp handler syntax-check file "
                            f"{_pvmtmp_path} left behind in the OS temp dir: {_pvmu1}"
                        )
                # Patch dream_exec.py
                _pvm_self_path = os.path.abspath(__file__)
                try:
                    with open(_pvm_self_path, encoding="utf-8") as _pvm_f:
                        _pvm_src = _pvm_f.read()
                    _pvm_anchor2 = '            elif verb == "PROPOSE_VERB":'
                    if _pvm_anchor2 not in _pvm_src:
                        return "ERROR: PROMOTE_VERB: insertion anchor not found in dream_exec.py."
                    if f'elif verb == "{_pvm_name}":' in _pvm_src:
                        return f"NOTE: {_pvm_name} handler already exists in dream_exec.py."
                    _pvm_new_src = _pvm_src.replace(
                        _pvm_anchor2, _pvm_raw.rstrip() + "\n\n" + _pvm_anchor2, 1
                    )
                    # Full compile check before writing
                    with tempfile.NamedTemporaryFile(suffix=".py", mode="w", encoding="utf-8",
                                                    delete=False, dir=self._root) as _pvmtmp2:
                        _pvmtmp2.write(_pvm_new_src)
                        _pvmtmp2_path = _pvmtmp2.name
                    try:
                        py_compile.compile(_pvmtmp2_path, doraise=True)
                    except py_compile.PyCompileError as _pvmce2:
                        return f"ERROR: PROMOTE_VERB: modified dream_exec.py fails compile:\n{_pvmce2}"
                    finally:
                        try:
                            os.unlink(_pvmtmp2_path)
                        except OSError as _pvmu2:
                            log.debug(
                                f"[DREAM] PROMOTE_VERB: temp copy of dream_exec.py "
                                f"({_pvmtmp2_path}) left behind in the repo root: {_pvmu2}"
                            )
                    _pvm_gate = self._gate_source_write("dream_exec.py", _pvm_new_src, _pvm_src,
                                                         f"PROMOTE_VERB {_pvm_name}", "PROMOTE_VERB")
                    if isinstance(_pvm_gate, str):
                        return _pvm_gate
                    if self._checked_boot_on():
                        # gap fix 2: smoke-gated and marked checked, or not written at all
                        import self_edit_lifecycle as _sel_pvm
                        _pvm_ck = _sel_pvm.checked_write(self._root, "dream_exec.py", _pvm_new_src,
                                                         via="PROMOTE_VERB")
                        if _pvm_ck:
                            return f"{_pvm_ck} (PROMOTE_VERB, checked-boot on)"
                    else:
                        with open(_pvm_self_path, "w", encoding="utf-8") as _pvmf:
                            _pvmf.write(_pvm_new_src)
                    self._gate_mark_applied(_pvm_gate, "PROMOTE_VERB")
                except Exception as _pvmwe:
                    return f"ERROR: PROMOTE_VERB: failed to patch dream_exec.py: {_pvmwe}"
                # Mark promoted in pending_verbs.json
                try:
                    for _pvme2 in _pvm_proposals:
                        if isinstance(_pvme2, dict) and _pvme2.get("name") == _pvm_name:
                            _pvme2["status"] = "promoted"
                            _pvme2["promoted_at"] = datetime.date.today().isoformat()
                    _pvm_pv_path.write_text(json.dumps(_pvm_proposals, indent=2), encoding="utf-8")
                except Exception as _e:
                    log.warning(f"[dream_exec] PROMOTE_VERB proposal write suppressed: {_e}")
                return (
                    "SUCCESS: PROMOTE_VERB: " + _pvm_name + " handler inserted into dream_exec.py.\n"
                    "The verb is live on next ASTRA restart.\n"
                    "Run SELF_IMPROVE: --post to commit."
                )

            elif verb == "PROPOSE_VERB":
                # T4.2: ASTRA proposes a new cognitive verb.
                # Format: PROPOSE_VERB: <VERB_NAME> | <description> | <handler_sketch>
                # The proposal is written to tools/pending_verbs.json for Jasper to
                # review. Requires trust level 2 (≥6 successful self-mods with delta>=0).
                # The verb becomes live after:
                #   1. ASTRA writes a test for it in self_eval_astra_ext.json
                #   2. The test passes the eval suite
                #   3. Jasper approves by moving it from pending_verbs.json to a
                #      live handler (removing the 'pending' status flag)
                _pv_parts = (payload or "").split("|", 2)
                if len(_pv_parts) < 2:
                    return ("ERROR: PROPOSE_VERB format:\n"
                            "  PROPOSE_VERB: VERB_NAME | description | handler_sketch")
                _pv_name = _pv_parts[0].strip().upper().replace(" ", "_")
                _pv_desc = _pv_parts[1].strip()
                _pv_sketch = _pv_parts[2].strip() if len(_pv_parts) > 2 else ""
                if not re.match(r"^[A-Z][A-Z0-9_]{1,24}$", _pv_name):
                    return ("ERROR: Verb name must be 2-25 uppercase letters/digits/underscores.")
                # Trust gate: require trust level 2 (6+ successful self-mods)
                _pv_trust = 0
                try:
                    _pvh = _Path(self._root) / "tools" / "self_mod_history.json"
                    if _pvh.exists():
                        _pvhist = json.loads(_pvh.read_text(encoding="utf-8"))
                        _pv_trust = len([r for r in _pvhist if isinstance(r, dict) and r.get("delta", -1) >= 0]) // 3
                except Exception as _e:
                    log.warning(f"[dream_exec] PROPOSE_VERB trust read suppressed: {_e}")
                if _pv_trust < 2:
                    return (f"BLOCKED: PROPOSE_VERB requires trust level 2 "
                            f"(≥6 successful self-mods). Current trust: {_pv_trust}. "
                            f"Earn it through code-level self-modifications first.")
                _pv_file = _Path(self._root) / "tools" / "pending_verbs.json"
                try:
                    _pv_existing = json.loads(_pv_file.read_text(encoding="utf-8")) if _pv_file.exists() else []
                    # Check for duplicates
                    if any(p.get("name") == _pv_name for p in _pv_existing):
                        return (f"PROPOSE_VERB: {_pv_name} is already in pending_verbs.json. "
                                f"Edit it directly if I want to refine the proposal.")
                    _pv_existing.append({
                        "name": _pv_name,
                        "description": _pv_desc,
                        "handler_sketch": _pv_sketch,
                        "proposed_at": datetime.date.today().isoformat(),
                        "status": "pending",
                        "eval_test": None,
                    })
                    _pv_file.write_text(json.dumps(_pv_existing, indent=2), encoding="utf-8")
                    _pv_msg = (
                        f"SUCCESS: Verb {_pv_name!r} proposal recorded in tools/pending_verbs.json."
                        f" Next steps:\n"
                        f"  1. SELF_IMPROVE: tools/self_eval_astra_ext.json | add a test for {_pv_name}\n"
                        f"  2. Confirm the test passes in self_eval.py\n"
                        f"  3. Jasper reviews tools/pending_verbs.json to promote it to a live handler"
                    )
                    return _pv_msg
                except Exception as _pve:
                    return f"ERROR: Could not write pending_verbs.json: {_pve}"

            elif verb == "APPROVE_WHITELIST":
                # Allow Jasper (or high-trust ASTRA) to promote a file into the
                # dynamic SI whitelist without manually editing dream_exec.py.
                # Format: APPROVE_WHITELIST: path/to/file.py
                # Steps:
                #   1. Verify file exists in the project root.
                #   2. Verify it compiles (py_compile).
                #   3. Check tools/whitelist_requests.txt for the request (advisory).
                #   4. Append {"file": path, "approved_at": ts} to approved_whitelist.json.
                _aw_file = (payload or "").strip().replace("\\", "/")
                if not _aw_file:
                    return (
                        "ERROR: APPROVE_WHITELIST format:\n"
                        "  APPROVE_WHITELIST: path/to/file.py"
                    )
                # Extension check first — before any filesystem access
                if not _aw_file.endswith(".py"):
                    return f"ERROR: APPROVE_WHITELIST only accepts .py files. Got: {_aw_file}"
                # Resolve and guard against path traversal (e.g. ../../outside.py)
                _aw_abs = os.path.realpath(os.path.join(self._root, *_aw_file.split("/")))
                self._root_real = os.path.realpath(self._root)
                if not _aw_abs.startswith(self._root_real + os.sep):
                    return f"ERROR: APPROVE_WHITELIST: path traversal detected: {_aw_file}"
                if not os.path.exists(_aw_abs):
                    return (
                        f"ERROR: APPROVE_WHITELIST: file not found: {_aw_file}\n"
                        f"Expected at: {_aw_abs}"
                    )
                # Compile check
                try:
                    py_compile.compile(_aw_abs, doraise=True)
                except py_compile.PyCompileError as _awce:
                    return (
                        f"ERROR: APPROVE_WHITELIST: {_aw_file} has a syntax error — "
                        f"cannot approve a broken file.\n{_awce}"
                    )
                # fix175 self-edit gate (default on): growing what I may edit is a proposal to Jasper;
                # this verb never writes approved_whitelist.json while the gate is on.
                try:
                    import self_edit_gate as _seg_av
                    _seg_av_on = _seg_av.on()
                except Exception as _sgae:  # noqa: BLE001
                    if os.environ.get("ASTRA_SELF_EDIT_GATE", "1").strip().lower() not in ("0", "off", "false", "no"):
                        return f"ERROR: APPROVE_WHITELIST: self-edit gate unavailable ({_sgae}); nothing changed (fail closed)."
                    _seg_av_on = False
                if _seg_av_on:
                    return _seg_av.propose_whitelist(self._root, _aw_file, f"APPROVE_WHITELIST request for {_aw_file}",
                                                     "APPROVE_WHITELIST verb")
                # Load existing approved list
                _aw_json_path = os.path.join(self._root, "tools", "approved_whitelist.json")
                try:
                    if os.path.exists(_aw_json_path):
                        with open(_aw_json_path, encoding="utf-8") as _awrf:
                            _aw_list = json.loads(_awrf.read())
                    else:
                        _aw_list = []
                    if not isinstance(_aw_list, list):
                        _aw_list = []
                except Exception as _e:
                    log.warning(f"[dream_exec] APPROVE_WHITELIST read suppressed: {_e}")
                    _aw_list = []
                # Idempotency: skip if already approved
                _already = [e for e in _aw_list if (e.get("file") if isinstance(e, dict) else e) == _aw_file]
                if _already:
                    return f"NOTE: {_aw_file} is already in approved_whitelist.json — no change."
                # Append
                _aw_list.append({
                    "file": _aw_file,
                    "approved_at": datetime.datetime.now().isoformat(timespec="seconds"),
                })
                try:
                    with open(_aw_json_path, "w", encoding="utf-8") as _awf:
                        json.dump(_aw_list, _awf, indent=2)
                except Exception as _awe:
                    return f"ERROR: APPROVE_WHITELIST: failed to write approved_whitelist.json: {_awe}"
                # Advisory: check if this file was in whitelist_requests.txt
                _wr_path = os.path.join(self._root, "tools", "whitelist_requests.txt")
                _wr_note = ""
                if os.path.exists(_wr_path):
                    try:
                        with open(_wr_path, encoding="utf-8") as _wrf:
                            if _aw_file in _wrf.read():
                                _wr_note = " (was in whitelist_requests.txt)"
                    except Exception as _e:
                        log.warning(f"[dream_exec] whitelist_requests read suppressed: {_e}")
                return (
                    f"SUCCESS: APPROVE_WHITELIST: {_aw_file} added to approved_whitelist.json{_wr_note}.\n"
                    f"ASTRA can now SELF_IMPROVE + PATCH that file without manual whitelist edits.\n"
                    f"Total approved files: {len(_aw_list)}"
                )

            elif verb == "PROPOSE_MODULE":
                _pm_parts = (payload or "").split("|", 2)
                if len(_pm_parts) < 2:
                    return ("ERROR: PROPOSE_MODULE format:\n"
                            "  PROPOSE_MODULE: name | module_file | description")
                _pm_name = _pm_parts[0].strip().lower().replace(" ", "_")
                _pm_file = _pm_parts[1].strip()
                _pm_desc = _pm_parts[2].strip() if len(_pm_parts) > 2 else ""
                if not re.match(r"^[a-z][a-z0-9_]{1,30}$", _pm_name):
                    return "ERROR: Module name must be 2-31 lowercase letters/digits/underscores."
                _pm_trust = 0
                try:
                    _pmh = _Path(self._root) / "tools" / "self_mod_history.json"
                    if _pmh.exists():
                        _pmhist = json.loads(_pmh.read_text(encoding="utf-8"))
                        _pm_trust = len([r for r in _pmhist if isinstance(r, dict) and r.get("delta", -1) >= 0]) // 3
                except Exception as _e:
                    log.warning(f"[dream_exec] PROPOSE_MODULE trust read suppressed: {_e}")
                if _pm_trust < 3:
                    return (f"BLOCKED: PROPOSE_MODULE requires trust level 3 "
                            f"(>=9 successful self-mods). Current trust: {_pm_trust}.")
                _pm_json_path = _Path(self._root) / "tools" / "pending_modules.json"
                try:
                    _pm_existing = json.loads(_pm_json_path.read_text(encoding="utf-8")) if _pm_json_path.exists() else []
                    if any(p.get("name") == _pm_name for p in _pm_existing):
                        return (f"PROPOSE_MODULE: '{_pm_name}' already in pending_modules.json.")
                    _pm_existing.append({
                        "name": _pm_name,
                        "module_file": _pm_file,
                        "description": _pm_desc,
                        "proposed_at": datetime.date.today().isoformat(),
                        "status": "pending",
                    })
                    _pm_json_path.write_text(json.dumps(_pm_existing, indent=2), encoding="utf-8")
                    return (f"SUCCESS: Module '{_pm_name}' recorded in tools/pending_modules.json. "
                            f"FORGE {_pm_file} with wire(brain) function, "
                            f"then ask Jasper to set status='approved'.")
                except Exception as _pme:
                    return f"ERROR: Could not write pending_modules.json: {_pme}"

            elif verb == "GENERATE_SI_CANDIDATES":
                # Gradient B4/B1: empty-queue recovery — emit SI queue from patterns
                try:
                    import sys as _sys_si
                    _tp = os.path.join(self._root, "tools")
                    if _tp not in _sys_si.path:
                        _sys_si.path.insert(0, _tp)
                    from pattern_aggregator import emit_queue as _emit_q
                    _n = 3
                    try:
                        _n = int((payload or "3").strip().split()[0] or 3)
                    except Exception:
                        _n = 3
                    _sum = _emit_q(top_n=max(1, min(_n, 10)))
                    if _sum.get("available") is False:
                        return f"ERROR: GENERATE_SI_CANDIDATES held: {_sum.get('error', 'queue unavailable')}"
                    _app = int(_sum.get("appended") or 0)
                    if _app <= 0:
                        # Free science to create live failures for B2; else
                        # QueueStarvation + empty journal deadlocks EXPERIMENT.
                        try:
                            import continuity as _cont_cool
                            _cont_cool.record_si_starvation_cooldown(
                                workspace=self._root,
                                hours=float(
                                    os.environ.get(
                                        "ASTRA_SI_STARVE_COOLDOWN_H", "6"
                                    )
                                    or 6
                                ),
                                reason="emit_queue_empty",
                            )
                        except Exception as _cool_e:  # noqa: BLE001
                            log.debug(
                                f"[DREAM] starvation cooldown skipped: {_cool_e}"
                            )
                        return (
                            "SUCCESS: GENERATE_SI_CANDIDATES ran but appended 0 "
                            "items (no unique old_text from live tracebacks yet). "
                            "Queue still empty — starvation cooled for ~6h so "
                            "EXPERIMENT science can run and produce new evidence."
                        )
                    _ids = [str(i.get("id")) for i in (_sum.get("items") or [])]
                    return (
                        f"SUCCESS: GENERATE_SI_CANDIDATES appended {_app} "
                        f"queue item(s): {', '.join(_ids)}. "
                        f"Next: elect the head with SELF_IMPROVE: <target> | <title>."
                    )
                except Exception as _gse:
                    return f"ERROR: GENERATE_SI_CANDIDATES failed: {_gse}"

            elif verb == "GENERATE_CANDIDATES":
                # T5.1: LLM-driven candidate patch generator → auto-populates shadow_candidates/
                # Format: GENERATE_CANDIDATES: target_file | problem_description | N
                # Generates N diverse candidate patches for target_file using the LLM,
                # writes them as JSON into astra_workspace/shadow_candidates/,
                # then instructs ASTRA to run SELF_IMPROVE + SHADOW_MERGE.
                _gc_parts = [p.strip() for p in (payload or "").split("|")]
                if len(_gc_parts) < 2:
                    return (
                        "ERROR: GENERATE_CANDIDATES format:\n"
                        "  GENERATE_CANDIDATES: target_file | problem_description | N\n"
                        "N defaults to 3 if omitted."
                    )
                _gc_target = _gc_parts[0]
                _gc_problem = _gc_parts[1]
                _gc_n = 3
                if len(_gc_parts) >= 3:
                    try:
                        _gc_n = max(2, min(int(_gc_parts[2]), 6))
                    except ValueError as _gcnv:
                        log.debug(
                            f"[DREAM] GENERATE_CANDIDATES: N field {_gc_parts[2]!r} is not an "
                            f"integer, so the default of 3 candidates stands: {_gcnv}"
                        )

                # Resolve target file
                _gc_abs = _gc_target if os.path.isabs(_gc_target) else os.path.join(self._root, _gc_target)
                if not os.path.exists(_gc_abs):
                    return f"ERROR: GENERATE_CANDIDATES: target file not found: {_gc_target}"
                try:
                    with open(_gc_abs, encoding="utf-8", errors="replace") as _gc_f:
                        _gc_content = _gc_f.read()
                except OSError as _gce:
                    return f"ERROR: GENERATE_CANDIDATES: cannot read {_gc_target}: {_gce}"

                # Trim content for prompt (keep first 6000 chars)
                _gc_excerpt = _gc_content[:6000]
                if len(_gc_content) > 6000:
                    _gc_excerpt += "\n... [file truncated for prompt; full file on disk] ..."

                _gc_prompt = (
                    f"I am generating {_gc_n} diverse candidate patches for competitive shadow evaluation.\n\n"
                    f"TARGET FILE: {_gc_target}\n"
                    f"FILE CONTENT:\n```python\n{_gc_excerpt}\n```\n\n"
                    f"PROBLEM TO FIX: {_gc_problem}\n\n"
                    f"Generate exactly {_gc_n} candidate patches, each using a DIFFERENT approach.\n"
                    f"Output ONLY a valid JSON array with no other text:\n"
                    f"[\n"
                    f"  {{\"description\": \"brief approach name\", "
                    f"\"old_text\": \"exact substring to replace\", "
                    f"\"new_text\": \"replacement text\"}},\n"
                    f"  ...\n"
                    f"]\n\n"
                    f"RULES:\n"
                    f"- old_text MUST appear verbatim in the file content above\n"
                    f"- Each candidate must use a meaningfully different fix strategy\n"
                    f"- new_text must be syntactically valid Python\n"
                    f"- No placeholders like <TODO> or <implementation>\n"
                    f"- old_text and new_text must differ"
                )
                try:
                    _gc_raw = self.brain.query_lm(
                        _gc_prompt,
                        system="I am a Python code patch generator. Output only valid JSON.",
                        temp=0.7,
                    )
                except Exception as _gce2:
                    return f"ERROR: GENERATE_CANDIDATES: LLM call failed: {_gce2}"

                # Parse JSON — strip markdown fences if present
                _gc_raw = _gc_raw.strip()
                if _gc_raw.startswith("```"):
                    _gc_raw = "\n".join(
                        line for line in _gc_raw.splitlines()
                        if not line.startswith("```")
                    ).strip()
                try:
                    _gc_candidates = json.loads(_gc_raw)
                    if not isinstance(_gc_candidates, list):
                        raise ValueError("Expected JSON array")
                except (ValueError, json.JSONDecodeError) as _gce3:
                    return (
                        f"ERROR: GENERATE_CANDIDATES: LLM output was not valid JSON: {_gce3}\n"
                        f"Raw output (first 500 chars):\n{_gc_raw[:500]}"
                    )

                # Validate and enrich each candidate
                _gc_valid = []
                for _gci, cand in enumerate(_gc_candidates):
                    if not isinstance(cand, dict):
                        continue
                    old = cand.get("old_text", "")
                    new = cand.get("new_text", "")
                    desc = cand.get("description", f"candidate_{_gci+1}")
                    if not old or not new or old == new:
                        continue
                    if old not in _gc_content:
                        continue  # silently skip hallucinated old_text
                    _gc_valid.append({
                        "target_file": _gc_target,
                        "old_text": old,
                        "new_text": new,
                        "description": desc,
                    })

                if not _gc_valid:
                    return (
                        "ERROR: GENERATE_CANDIDATES: LLM produced 0 valid candidates "
                        "(old_text not found in file or old==new). "
                        "Try narrowing the problem description or specifying a smaller target function."
                    )

                # Write candidates to shadow_candidates/
                _gc_cdir = os.path.join(self._root, "astra_workspace", "shadow_candidates")
                os.makedirs(_gc_cdir, exist_ok=True)
                # Clear stale candidates for the same target
                for _old_f in glob.glob(os.path.join(_gc_cdir, "gc_*.json")):
                    try:
                        os.remove(_old_f)
                    except OSError as _gcrm:
                        log.debug(
                            f"[DREAM] GENERATE_CANDIDATES: stale candidate {_old_f} could not "
                            f"be deleted; it stays in shadow_candidates/: {_gcrm}"
                        )
                for _gci, cand in enumerate(_gc_valid):
                    _gc_path = os.path.join(_gc_cdir, f"gc_{_gci+1:02d}.json")
                    with open(_gc_path, "w", encoding="utf-8") as _gcf:
                        json.dump(cand, _gcf, indent=2)

                return (
                    f"SUCCESS: GENERATE_CANDIDATES wrote {len(_gc_valid)} candidate(s) "
                    f"to astra_workspace/shadow_candidates/.\n"
                    f"Candidates: " + ", ".join(c['description'] for c in _gc_valid) + "\n\n"
                    f"Next steps:\n"
                    f"  1. SELF_IMPROVE: {_gc_target} | shadow-merge candidates\n"
                    f"  2. SHADOW_MERGE: astra_workspace/shadow_candidates\n"
                    f"  3. SELF_IMPROVE: --post"
                )

            elif verb == "SHADOW_MERGE":
                # T4.4: Race candidate patches competitively; promote the winner.
                # Format: SHADOW_MERGE: <candidate_dir>
                #         SHADOW_MERGE: <candidate_dir> | --dry-run
                # Each JSON file in candidate_dir describes one patch:
                #   {"target_file": "...", "old_text": "...", "new_text": "...", "description": "..."}
                # Requires a SELF_IMPROVE snapshot to be active (ensures rollback safety).
                # The winning candidate (best delta >= 0.001 above baseline) is applied
                # and recorded in self_mod_history.json. Losers are left untouched.
                _sm_parts = (payload or "").split("|", 1)
                _sm_dir = _sm_parts[0].strip()
                _sm_dry = "--dry-run" in (payload or "").lower()
                _sm_snap = os.path.join(self._root,
                                        "tools", ".self_mod_snapshot.json")
                if not os.path.exists(_sm_snap):
                    return ("BLOCKED: SHADOW_MERGE requires an active SELF_IMPROVE snapshot. "
                            "Run: SELF_IMPROVE: <any_whitelisted_file> | shadow merge candidates "
                            "to open a snapshot first.")
                _sm_tool = os.path.join(self._root,
                                        "tools", "multi_shadow.py")
                if not os.path.exists(_sm_tool):
                    return "ERROR: tools/multi_shadow.py not found."
                # Resolve candidate directory relative to project root
                _sm_cdir = _sm_dir if os.path.isabs(_sm_dir) else os.path.join(self._root, _sm_dir)
                if not os.path.isdir(_sm_cdir):
                    return (f"ERROR: Candidate directory not found: {_sm_cdir}. "
                            f"Create JSON patch files there first (WRITE: {_sm_dir}/candidate_1.json | ...).")
                _sm_args = [sys.executable, _sm_tool, "--candidates", _sm_cdir, "--json"]
                if _sm_dry:
                    _sm_args.append("--dry-run")
                try:
                    _sm_r = subprocess.run(
                        _sm_args, capture_output=True, text=True, timeout=300, cwd=self._root
                    )
                    _sm_out = _sm_r.stdout.strip()
                    _sm_err = _sm_r.stderr.strip()
                    try:
                        _sm_rep = json.loads(_sm_out)
                        winner = _sm_rep.get("winner")
                        promoted = _sm_rep.get("promoted", False)
                        baseline = _sm_rep.get("baseline", 0)
                        n = len(_sm_rep.get("candidates", []))
                        if promoted:
                            return (f"SUCCESS [SHADOW_MERGE]: {n} candidates evaluated, "
                                    f"winner '{winner}' promoted (baseline={baseline:.4f}). "
                                    f"Now issue SELF_IMPROVE: --post to commit.")
                        elif _sm_rep.get("status") == "held":   # fix175 self-edit gate
                            _sm_keys = ", ".join(_sm_rep.get("held") or []) or "none"
                            return (f"PENDING [SHADOW_MERGE]: {n} candidate(s) were not raced or written; with the "
                                    f"self-edit gate on, each one waits for Jasper's approval (keys {_sm_keys}). "
                                    "Nothing was written. I will be told what he decides.")
                        elif _sm_rep.get("status") == "no_winner":
                            return (f"SHADOW_MERGE: {n} candidates evaluated, "
                                    f"none beat baseline ({baseline:.4f}) by >0.001. "
                                    f"Refine my patches and try again.")
                        else:
                            return f"SHADOW_MERGE: {_sm_rep.get('status')} — {_sm_err[:500]}"
                    except Exception as _e:
                        log.warning(f"[dream_exec] SHADOW_MERGE inner parse suppressed: {_e}")
                        return f"SHADOW_MERGE output:\n{_sm_out[:2000]}\n{_sm_err[:500]}"
                except Exception as _sm_e:
                    return f"ERROR: SHADOW_MERGE failed: {_sm_e}"

            elif verb == "WRITE":
                parts = payload.split("|", 1)
                if len(parts) < 2:
                    return "ERROR: WRITE command requires a | separator."
                filename = parts[0].strip()
                body = parts[1].strip()
                return self.brain.artificer.write_document(filename, body)

            elif verb == "FORGE":
                parts = payload.split("|", 1)
                if len(parts) < 2:
                    return ("ERROR: FORGE command requires a | separator "
                            "(e.g., FORGE: math.py | code...)")
                filename = parts[0].strip()
                body = _expand_literal_newlines(parts[1].strip())
                # Item-1: placeholder body on astra_tools -> inject known recipes
                _rescued = self._try_forge_placeholder_rescue(filename, body)
                if _rescued is not None:
                    body = _rescued
                # Route: if filename looks like a workspace document path
                # (contains '/' after normalising, or starts with a known
                # workspace prefix) use write_document(force=True) to bypass
                # the size-shrink guard — that is the whole point of FORGE
                # for documents.  Bare names (no '/') stay on forge_tool
                # so existing astra_tools/ tool creation is unaffected.
                _forge_norm = filename.replace("\\", "/")
                # E-P3-23 (live 2026-07-09 15:33): FORGE silently overwrote the
                # working betti_calculator (62 lines, validated that morning)
                # with a 4-line stub that crashed at import -- two days of
                # instrument-building destroyed in one cycle. A FORGE that
                # replaces a SUBSTANTIVE existing file with something much
                # smaller is almost always a memory error, not an intent.
                _fg_msg = self._forge_overwrite_guard(_forge_norm, body)
                if _fg_msg is not None:
                    return _fg_msg
                _ghost = self._missing_astra_tools_import(body)
                if _ghost is not None:
                    return _ghost
                _ghost_sym = self._missing_astra_tools_symbol(body)
                if _ghost_sym is not None:
                    return _ghost_sym
                _kw_bad = self._astra_tools_call_signature_issues(body)
                if _kw_bad:
                    return _kw_bad
                _undef = self._undefined_toplevel_names(body)
                if _undef is not None:
                    return _undef
                _ellip = self._ellipsis_placeholder_assignments(body)
                if _ellip is not None:
                    return _ellip
                _stub = self._stub_result_consumed(body)
                if _stub is not None:
                    return _stub
                _doc_prefixes = (
                    "paper/", "experiments/", "astra_workspace/",
                    "tools/", "figures/", "artifacts/",
                )
                _is_doc_path = (
                    "/" in _forge_norm
                    or any(_forge_norm.startswith(p) for p in _doc_prefixes)
                )
                # Run 58 (live 2026-07-20 18:08): I have started CREATING
                # experiment files with FORGE (18:04 a correct multi-line
                # fractal; 18:08 a flat one-liner that died raw at
                # write_document's AST check with NO heal). EXPERIMENT gets
                # the format-heal -> wide-channel ladder; FORGE did not. Give
                # the same net to FORGE'd .py documents: if the body is a
                # flattened one-liner that fails ast, heal it (whitespace-
                # only, verified) or redraft it in my native register
                # (gated, word-multiset preserved) before writing.
                if _is_doc_path and _forge_norm.endswith(".py"):
                    import ast as _ast_fg
                    try:
                        _ast_fg.parse(body)
                    except SyntaxError:
                        _fg_heal = self._heal_flattened_code(body)
                        if _fg_heal is None:
                            _fg_heal = self._wide_channel_draft(  # module: her-choice-runs item 2a
                                filename, body,
                                module=(__import__("choice_runs").on("ASTRA_FORGE_MODULE_RUNS")
                                        and re.sub(r"^(?:\./|\.\./)*", "", _forge_norm).startswith("astra_tools/")))
                        if _fg_heal is not None:
                            log.info(f"[DREAM] FORGE body healed for "
                                     f"'{filename}' before write.")
                            body = _fg_heal
                # ASTRA_FORGE_TOOLS_ROUTE (2026-10-14 21:56, 22:32): FORGE:
                # astra_tools/fractals.py and astra_tools/koch_curve.py have a
                # '/', so they went to write_document and landed in
                # astra_workspace/astra_tools/ -- a copy no experiment imports
                # (the project kit is a real package and wins). The FORGE
                # NEEDED hint itself teaches that exact path. Route it to the
                # real kit through forge_tool (archive + selftest gate).
                _tools_rel = re.sub(r"^(?:\./|\.\./)*", "", _forge_norm)
                if (os.environ.get("ASTRA_FORGE_TOOLS_ROUTE", "1") != "0"
                        and _tools_rel.startswith("astra_tools/")
                        and _tools_rel.endswith(".py")):
                    return self._forge_into_tools(_tools_rel, body)
                if _is_doc_path:
                    return self.brain.artificer.write_document(
                        filename, body, force=True
                    )
                return self.brain.artificer.forge_tool(filename, body)

            elif verb == "VIEW":
                filename = payload
                return self.brain.artificer.look_at_image(filename)

            elif verb == "READ":
                # IMPORTANT — don't blindly wrap the read result in a
                # "SUCCESS. File Contents:" envelope. Previously this code did,
                # which had a cascading effect:
                #   1. A READ for a missing file returned an ERROR string from
                #      coder.read_code / artificer.read_document.
                #   2. That ERROR got wrapped as "SUCCESS. File Contents:\nERROR…"
                #   3. The bridge's _inject_read_snapshot saw "[READ]" + "SUCCESS"
                #      + "File Contents:" and recorded a STATE SNAPSHOT claiming
                #      I'd just READ a 1-line/155-byte file.
                #   4. The coping module learned the recipe
                #      "After ERROR: file not found, READ worked" because the
                #      action_log said SUCCESS even though the read failed.
                #   5. Two cycles later my OBSERVATION read the phantom snapshot
                #      and asserted "the file exists with N lines of code".
                # The fix is to detect failure (coder/artificer convention is to
                # prefix error returns with "ERROR") and surface it cleanly
                # instead of dressing it as a success.
                filename = payload
                if os.environ.get("ASTRA_FILE_READ", "0").strip() == "1":
                    import file_tools as _fr
                    if _fr.paged_read_wanted(filename):
                        return _fr.read_document_text(
                            filename, workspace=self.brain.artificer.workspace, page=1,
                            look_at_image=getattr(self.brain.artificer, "look_at_image", None),
                        )
                if getattr(self.brain, "coder", None) is not None:
                    result = self.brain.coder.read_code(filename)
                else:
                    result = self.brain.artificer.read_document(filename)
                if str(result).lstrip().upper().startswith("ERROR"):
                    # ASTRA_READ_MISSING_HINT (2026-10-12): a READ of an
                    # archived/misnamed file came back as a bare failure and
                    # she re-sent it for 13 minutes. Say plainly it does not
                    # exist and name the closest real file.
                    if os.environ.get("ASTRA_READ_MISSING_HINT", "1") == "1":
                        try:
                            import dream_loop_fixes as _dlf_rd  # noqa: PLC0415
                            _ws_rd = self.brain.artificer.workspace
                            if _dlf_rd.read_target_missing(_ws_rd, filename):
                                _miss = _dlf_rd.missing_read_result(_ws_rd, filename)
                                log.info(f"[READ] missing: {filename} -> {_miss[-160:]}")
                                return _miss
                        except Exception as _rde:  # noqa: BLE001
                            log.warning(f"[READ] missing-file hint failed; "
                                        f"original error kept: {_rde}")
                    return str(result)
                return f"SUCCESS. File Contents:\n{result}"

            elif verb == "PATCH":
                parts = payload.split("|", 2)
                if len(parts) != 3:
                    return ("ERROR: PATCH requires exactly two | separators. "
                            "Format: PATCH: file | old | new")
                _patch_target = parts[0].strip()
                # ADVICE_FOR_GROK_RUN9 §4.1: refuse measurement-destroying edits
                # (replace box_count_dimension(...) with len(pts) etc.).
                try:
                    _old_p = parts[1]
                    _new_p = parts[2]
                    _meas_re = re.compile(
                        r"\b(box_count_dimension|compute_betti|dominant_betti|"
                        r"sierpinski|koch_curve|np\.mean|np\.std|np\.var)\s*\(",
                        re.I,
                    )
                    _builtin_re = re.compile(
                        r"\b(len|sum|max|min|abs|int|float|str)\s*\(|"
                        r"=\s*\d+(\.\d+)?\s*$",
                        re.I | re.M,
                    )
                    if _meas_re.search(_old_p) and not _meas_re.search(_new_p):
                        if _builtin_re.search(_new_p) or not re.search(
                            r"[a-zA-Z_]\w*\s*\(", _new_p or ""
                        ):
                            return (
                                "BLOCKED: measurement-destroying PATCH. "
                                f"old_text calls a measurement function "
                                f"({_meas_re.search(_old_p).group(1)}); "
                                "new_text replaces it with a builtin/literal "
                                f"({(_new_p or '')[:80]!r}). That would leave a "
                                "script that 'runs clean' while no longer measuring. "
                                "Keep the measurement call or fix its arguments "
                                "(e.g. larger n), do not replace it with len()."
                            )
                except Exception as _md_e:  # noqa: BLE001
                    log.debug(f"measurement-destroy PATCH check skipped: {_md_e}")
                # Ticket 2 (2026-07-26): missing file + ALL body -> WRITE
                try:
                    _prom = self._try_promote_patch_to_write(
                        _patch_target, parts[1], parts[2])
                except Exception:  # noqa: BLE001
                    _prom = None
                if _prom:
                    log.info(f"[DREAM] PATCH promote create->WRITE: {_prom[:80]}")
                    _wres = self._execute_architect_command(_prom)
                    return (
                        f"[PREFLIGHT NORMALIZED] PATCH of missing file with ALL "
                        f"body promoted to WRITE (create). {_wres}"
                    )
                _norm_pt = _patch_target.replace("\\", "/").lstrip("/")
                # Legacy alias (E-P3-11): old prompts/lessons may still name the
                # pre-refactor path; live continuity is the csm-root file.
                if _norm_pt == "astra_v4/continuity.py":
                    _norm_pt = "continuity.py"
                # ── Virtual target: compass.py/WANT_SECTION ─────────────────────────
                # T3.2: ASTRA may patch compass_wants.json directly when a
                # SELF_IMPROVE session is in flight and trust level >= 1.
                # The target name is virtual — it resolves to compass_wants.json,
                # not the source file — so ASTRA can't overwrite arbitrary Python.
                # Honesty guard: refuses patches that touch gate-questions containing
                # "truth" or "honest" (protected ethical core).
                _VIRTUAL_COMPASS = "compass.py/WANT_SECTION"
                _snap_path_early = os.path.join(
                    self._root,
                    "tools", ".self_mod_snapshot.json"
                )
                # E-P3-18: validate (and quarantine if stale) the in-flight
                # snapshot ONCE for every SI-gated patch route below.
                _si_inflight, _si_inflight_note = self._si_reconcile_inflight()
                if _norm_pt == _VIRTUAL_COMPASS and _si_inflight is not None:
                    # Trust gate: require at least 1 successful prior self-mod
                    _compass_trust_ok = False
                    try:
                        _ch = _Path(self._root) / "tools" / "self_mod_history.json"
                        if _ch.exists():
                            _hist_c = json.loads(_ch.read_text(encoding="utf-8"))
                            _compass_trust_ok = any(isinstance(r, dict) and r.get("delta", -1) >= 0 for r in _hist_c)
                    except Exception as _e:
                        log.warning(f"[dream_exec] WANT_SECTION trust read suppressed: {_e}")
                    if not _compass_trust_ok:
                        return ("BLOCKED: compass.py/WANT_SECTION requires trust level 1 "
                                "(≥1 successful SELF_IMPROVE commit with non-negative delta). "
                                "Earn trust through code-level self-modifications first.")
                    _cw_path = os.path.join(self._root, "compass_wants.json")
                    if not os.path.exists(_cw_path):
                        return "ERROR: compass_wants.json not found."
                    _old_txt = parts[1].strip()
                    _new_txt = parts[2].strip()
                    with open(_cw_path, "r", encoding="utf-8") as _cf:
                        _cw_content = _cf.read()
                    if _old_txt not in _cw_content:
                        return ("ERROR: Search text not found verbatim in compass_wants.json. "
                                "READ: compass_wants.json first and copy the exact bytes.")
                    _patched = _cw_content.replace(_old_txt, _new_txt, 1)
                    # Validate: must be valid JSON with a 'wants' list
                    try:
                        _cj2 = json
                        _parsed = _cj2.loads(_patched)
                        if not isinstance(_parsed.get("wants"), list):
                            return "ERROR: Patch would corrupt compass_wants.json — 'wants' key missing or not a list. Rejected."
                        # Honesty guard: protect gates containing 'truth' / 'honest'
                        _PROTECTED_WORDS = {"truth", "honest", "honesty"}
                        for _w in _parsed["wants"]:
                            _gate_tok = set(re.findall(r"[a-z]+", str(_w.get("gate", "")).lower()))     # punctuation-aware, as compass._is_protected
                            if _gate_tok & _PROTECTED_WORDS:
                                # The want must also exist in original; if not, it was just added — fine
                                _orig_parsed = _cj2.loads(_cw_content)
                                _orig_gates = {str(x.get("gate","")) for x in _orig_parsed.get("wants",[])}
                                if str(_w.get("gate","")) not in _orig_gates:
                                    continue  # new want being added — allow
                            # Make sure all protected gates from original still exist
                        _orig_p = _cj2.loads(_cw_content)
                        for _ow in _orig_p.get("wants", []):
                            _og = str(_ow.get("gate", ""))
                            if _PROTECTED_WORDS & set(re.findall(r"[a-z]+", _og.lower())):
                                if not any(str(_nw.get("gate","")) == _og for _nw in _parsed["wants"]):
                                    return (f"BLOCKED: Patch removes a protected ethical-core gate "
                                            f"('truth'/'honest' language). Refused: {_og[:100]}!r")
                    except json.JSONDecodeError as _je:
                        return f"ERROR: Patch produces invalid JSON ({_je}). Not written."
                    with open(_cw_path, "w", encoding="utf-8") as _cf:
                        _cf.write(_patched)
                    return (f"SUCCESS: compass_wants.json patched via compass.py/WANT_SECTION. "
                            f"Issue SELF_IMPROVE: --post to validate and commit.")

                # ── Virtual target: dream_prompts.py/ACTIVE_VERBS_SECTION ──────────
                # P4.2: ASTRA may patch the RESEARCH MOVES verb-documentation block
                # in dream_prompts.py when trust level >= 2 (6+ successful self-mods).
                # Resolves to the real file but enforces two invariants:
                #   1. Must not REMOVE an existing verb entry line (only additions).
                #   2. The patch must touch only the RESEARCH MOVES block.
                # This lets ASTRA add worked examples to verb docs without rewriting
                # the whole prompt or deleting safety scaffolding.
                _VIRTUAL_VERBS = "dream_prompts.py/ACTIVE_VERBS_SECTION"
                if _norm_pt == _VIRTUAL_VERBS and _si_inflight is not None:
                    # Trust gate: level 2 (≥6 successful self-mods)
                    _verbs_trust_ok = False
                    try:
                        _vh = _Path(self._root) / "tools" / "self_mod_history.json"
                        if _vh.exists():
                            _vh_hist = json.loads(_vh.read_text(encoding="utf-8"))
                            _verbs_succ = sum(1 for r in _vh_hist
                                             if isinstance(r, dict) and r.get("delta", -1) >= 0)
                            _verbs_trust_ok = _verbs_succ >= 6
                    except Exception as _e:
                        log.warning(f"[dream_exec] ACTIVE_VERBS trust read suppressed: {_e}")
                    if not _verbs_trust_ok:
                        return ("BLOCKED: dream_prompts.py/ACTIVE_VERBS_SECTION requires trust "
                                "level 2 (≥6 successful SELF_IMPROVE commits with non-negative "
                                "delta). Run SELF_IMPROVE: --status to check my current level.")
                    _dp_path = os.path.join(self._root, "dream_prompts.py")
                    if not os.path.exists(_dp_path):
                        return "ERROR: dream_prompts.py not found."
                    _old_vt = parts[1].strip()
                    _new_vt = parts[2].strip()
                    with open(_dp_path, "r", encoding="utf-8") as _dpf:
                        _dp_content = _dpf.read()
                    if _old_vt not in _dp_content:
                        return ("ERROR: Search text not found verbatim in dream_prompts.py. "
                                "READ: dream_prompts.py first and copy the exact bytes.")
                    # Boundary guard: must touch only the RESEARCH MOVES block
                    _MOVES_START = "=== RESEARCH MOVES"
                    _MOVES_END = "SELF_IMPROVE:"
                    _block_start = _dp_content.find(_MOVES_START)
                    _block_end = _dp_content.find(_MOVES_END, _block_start)
                    if _block_start == -1:
                        return "ERROR: Could not locate '=== RESEARCH MOVES' block in dream_prompts.py."
                    _old_pos = _dp_content.find(_old_vt)
                    if not (_block_start <= _old_pos <= _block_end):
                        return ("BLOCKED: Patch target is outside the RESEARCH MOVES block. "
                                "dream_prompts.py/ACTIVE_VERBS_SECTION only allows edits within "
                                "the === RESEARCH MOVES === ... SELF_IMPROVE: section.")
                    _dp_patched = _dp_content.replace(_old_vt, _new_vt, 1)
                    # Deletion guard: all existing verb-header lines must survive
                    _VERB_HEADERS = [
                        "HYPOTHESIZE:", "EXPERIMENT:", "RECORD:", "CITE:", "VERIFY:",
                        "SYNTHESIZE:", "DRAFT:", "RESEARCH:", "SEARCH:", "READ:", "PATCH:",
                        "DEBUG:", "WANT:", "SELF_IMPROVE:", "FORGE:", "INSTALL:", "DOCS:",
                    ]
                    for _vh_kw in _VERB_HEADERS:
                        if _vh_kw in _dp_content and _vh_kw not in _dp_patched:
                            return (f"BLOCKED: Patch removes the '{_vh_kw}' verb entry. "
                                    f"dream_prompts.py/ACTIVE_VERBS_SECTION is addition-only — "
                                    f"I may add examples but never remove existing verbs.")
                    # Compile guard: the whole file must still parse
                    try:
                        import ast as _ast_v
                        _ast_v.parse(_dp_patched)
                    except SyntaxError as _sve:
                        return f"ERROR: Patch produces a syntax error in dream_prompts.py ({_sve}). Not written."
                    _dp_gate = self._gate_source_write("dream_prompts.py", _dp_patched, _dp_content,
                                                        "ACTIVE_VERBS_SECTION addition", "PATCH dream_prompts.py/ACTIVE_VERBS_SECTION")
                    if isinstance(_dp_gate, str):
                        return _dp_gate
                    if self._checked_boot_on():
                        # gap fix 2: smoke-gated and marked checked, or not written at all
                        import self_edit_lifecycle as _sel_dp
                        _dp_ck = _sel_dp.checked_write(self._root, "dream_prompts.py", _dp_patched,
                                                       via="ACTIVE_VERBS_SECTION")
                        if _dp_ck:
                            return f"{_dp_ck} (dream_prompts.py ACTIVE_VERBS_SECTION, checked-boot on)"
                    else:
                        with open(_dp_path, "w", encoding="utf-8") as _dpf:
                            _dpf.write(_dp_patched)
                    self._gate_mark_applied(_dp_gate, "ACTIVE_VERBS_SECTION")
                    return (f"SUCCESS: dream_prompts.py patched via ACTIVE_VERBS_SECTION. "
                            f"Issue SELF_IMPROVE: --post to validate the eval suite and commit.")

                # Self-improve interception: when a SELF_IMPROVE session is in flight
                # (snapshot file exists) and the target is a whitelisted source file,
                # patch it directly in the csm root rather than routing through the
                # workspace sandbox (which would fail — those files are not in paper/).
                # Whitelist computation factored to _si_effective_whitelist
                # (E-P3-17) -- shared with the snapshot-time target gate so
                # the two layers can never disagree about scope.
                _SI_WHITELIST = self._si_effective_whitelist()
                _si_patch_ok = _norm_pt in _SI_WHITELIST or (
                    __import__('her_way').on('ASTRA_SELF_EDIT_OPEN') and not self._si_is_denied(_norm_pt))   # audit A4: no whitelist
                if (not _si_patch_ok) and _si_inflight is not None:
                    try:
                        import self_judgment as _sj_pt
                        if _sj_pt.allowlist_advisory():
                            _si_patch_ok = True
                    except Exception:
                        pass
                if _si_patch_ok and _si_inflight is not None:
                    _si_bp_why = self._si_boot_protected(_norm_pt)
                    if _si_bp_why:
                        return f"BLOCKED: {_si_bp_why}. Not written."
                    _src_path = os.path.join(
                        self._root,
                        *_norm_pt.split("/")
                    )
                    if not os.path.exists(_src_path):
                        return (f"ERROR: Self-improve target {_norm_pt!r} not found "
                                f"at {_src_path}")
                    _old_txt = parts[1].strip()
                    _new_txt = parts[2].strip()
                    with open(_src_path, "r", encoding="utf-8") as _f:
                        _si_content = _f.read()
                    import hashlib as _si_hash
                    _si_before_bytes = _Path(_src_path).read_bytes()
                    _si_before_sha = _si_hash.sha256(_si_before_bytes).hexdigest()
                    if (self._si_looks_like_placeholder(_old_txt)
                            or self._si_looks_like_placeholder(_new_txt)):
                        _aban = self._si_note_zero_byte_fail(
                            "placeholder PATCH abort under SI")
                        if _aban:
                            return _aban
                        _z = int((self._si_load_raw_snap() or {}).get(
                            "zero_byte_fails", 0) or 0)
                        return (
                            "ERROR: placeholder PATCH refused under self-improve "
                            "(old/new must be real file bytes, not <brackets>). "
                            f"zero_byte_fails={_z}/{self._si_stuck_k()}. "
                            "Copy task_old_text from the banner or "
                            "SELF_IMPROVE: --rollback to abandon."
                        )
                    if _old_txt not in _si_content:
                        _aban = self._si_note_zero_byte_fail(
                            "SI PATCH old_text not in file")
                        if _aban:
                            return _aban
                        return (f"ERROR: Search text not found verbatim in {_norm_pt}. "
                                f"READ the file first and copy the exact bytes.")
                    _si_content = _si_content.replace(_old_txt, _new_txt, 1)
                    # Run 44: never write a syntactically broken organ, and
                    # never write it non-atomically. Live 2026-07-12 ~15:12:
                    # the plain truncate-and-write below was interrupted
                    # midway and left continuity.py (a module app.py imports
                    # at BOOT) cut off mid-statement -- a restart would have
                    # crashed the whole organism. temp+os.replace leaves the
                    # original intact when anything goes wrong.
                    if _src_path.endswith(".py"):
                        try:
                            import ast as _ast_si
                            _ast_si.parse(_si_content)
                        except SyntaxError as _si_se:
                            return (f"ERROR: this patch would make {_norm_pt} "
                                    f"syntactically invalid ({_si_se}). "
                                    f"Not written; the file is unchanged.")
                    try:
                        from tools.self_checkpoint import apply_source_patch
                        apply_source_patch(self._root, _norm_pt, _si_content, _si_before_sha)
                    except Exception as _si_we:  # noqa: BLE001
                        if type(_si_we).__name__ == "Held":   # fix175 self-edit gate: waiting for Jasper, not a failure or success
                            return (f"{_si_we} My self-improve session on {_norm_pt} stays open and the file is "
                                    "unchanged. I can wait for his answer, or close the session with "
                                    "SELF_IMPROVE: --rollback (nothing to undo; the proposal stays in his queue).")
                        return (f"ERROR: source PATCH could not be verified for {_norm_pt} "
                                f"({_si_we}). Session preserved; review the snapshot "
                                "and current source before retrying.")
                    _si_msg = (
                        f"SUCCESS: Patched {_norm_pt} (self-improve session active). "
                        f"Issue SELF_IMPROVE: --post to compile, eval, and commit."
                    )
                    # ASTRA_SELF_EDIT_AUTOCOMMIT: commit the patch now so
                    # rollback is always possible ( --post still evals).
                    try:
                        import self_judgment as _sj_ac
                        _desc_ac = ""
                        try:
                            _snap_ac = self._si_load_raw_snap() or {}
                            _desc_ac = str(_snap_ac.get("description") or "")
                        except Exception:
                            _desc_ac = ""
                        ok_ac, msg_ac = _sj_ac.autocommit(
                            [_norm_pt], _desc_ac or f"SI PATCH {_norm_pt}")
                        if ok_ac:
                            _si_msg += f" Autocommit: {msg_ac}."
                        else:
                            log.info(f"[JUDGMENT] autocommit skipped: {msg_ac}")
                    except Exception as _ace:  # noqa: BLE001
                        log.warning(f"[JUDGMENT] autocommit unavailable: {type(_ace).__name__}: {_ace}")
                    try:
                        _si_msg += self._si_auto_shadow_merge(_norm_pt)
                    except Exception as _asm:  # noqa: BLE001
                        log.warning(f"[SI_AUTO_SHADOW] post-patch call suppressed: {_asm}")
                    try:
                        from experiment_receipts import ActionReport, build_patch_receipt
                        return ActionReport(_si_msg, build_patch_receipt(
                            command, _patch_target, _si_before_bytes, _Path(_src_path).read_bytes()))
                    except (OSError, ReceiptError, ValueError):
                        return _si_msg
                # Run 68 (Jasper: "we need to sort patch out too"). A
                # whole-file PATCH (old_text == ALL) carries the ENTIRE new
                # file in new_text -- exactly like an EXPERIMENT/FORGE body --
                # and I flatten it the same way ("import numpy as np from
                # astra_tools ... data = ..."), so the write lands broken code
                # even once the file resolves. Give ALL-replacement .py bodies
                # the SAME heal ladder the other write verbs get: whitespace-
                # only reformat (verified meaning-preserving), then native-
                # register redraft (word-multiset gated). Fragment (search/
                # replace) patches are left alone -- their new_text is a
                # snippet that need not parse standalone. Only reaches here on
                # the regular-file path (SI/trust-gated patches returned above).
                # Kill-switch ASTRA_PATCH_HEAL=0.
                if (parts[1].strip().upper() == "ALL"
                        and _norm_pt.endswith(".py")
                        and os.environ.get("ASTRA_PATCH_HEAL", "1") == "1"):
                    import ast as _ast_ph
                    _new_body = parts[2].strip()
                    try:
                        _ast_ph.parse(_new_body)
                    except SyntaxError:
                        _ph = self._heal_flattened_code(_new_body)
                        if _ph is None:
                            _ph = self._wide_channel_draft(_norm_pt, _new_body)
                        if _ph is not None:
                            log.info(f"[DREAM] PATCH body healed for "
                                     f"'{_patch_target}' (ALL replacement).")
                            parts[2] = _ph
                # Capture the same guarded path used by Artificer, never guess an
                # archive/alias target from a success message.
                _patch_before, _patch_path = None, None
                try:
                    _patch_path, _ = self.brain.artificer._secure_path(_patch_target)
                    _patch_before = _Path(_patch_path).read_bytes()
                except (OSError, ValueError, AttributeError, TypeError):
                    pass
                _pd_res = self.brain.artificer.patch_document(
                    _patch_target, parts[1].strip(), parts[2].strip()
                )
                # AASI authorship: successful non-harness PATCH of the open SI
                # target is authored by astra (milestone author=astra).
                try:
                    _pr_ok = (
                        "ERROR" not in str(_pd_res).upper()[:40]
                        and "ABORT" not in str(_pd_res).upper()[:40]
                        and "BLOCKED" not in str(_pd_res).upper()[:40]
                        and "not found" not in str(_pd_res).lower()[:80]
                    )
                    if _pr_ok and _si_inflight is not None:
                        _snap_f_auth = os.path.join(
                            self._root, "tools", ".self_mod_snapshot.json")
                        try:
                            with open(_snap_f_auth, encoding="utf-8") as _sf_a:
                                _sj_a = json.load(_sf_a)
                        except Exception:  # noqa: BLE001
                            _sj_a = None
                        if isinstance(_sj_a, dict):
                            _prov = str(
                                _sj_a.get("edit_provenance") or "").lower()
                            if _prov != "apprentice_auto_complete":
                                _sj_a["author"] = "astra"
                                # Prefer patch author over queue proposer
                                if str(_sj_a.get("task_author") or "").lower() in (
                                        "", "human", "null", "none"):
                                    _sj_a["task_author"] = "astra"
                                self._atomic_write_text(
                                    _snap_f_auth,
                                    json.dumps(
                                        _sj_a, indent=2, ensure_ascii=False),
                                )
                except Exception as _auth_e:  # noqa: BLE001
                    log.debug(f"[DREAM] SI author stamp skipped: {_auth_e}")
                if _si_inflight_note:
                    _pd_res = f"{_pd_res}\n{_si_inflight_note}"
                if str(_pd_res).lstrip().upper().startswith("SUCCESS") and _patch_before is not None:
                    try:
                        from experiment_receipts import ActionReport, build_patch_receipt
                        _patch_after = _Path(_patch_path).read_bytes()
                        _patch_proof = build_patch_receipt(command, _patch_target, _patch_before, _patch_after)
                        _pd_res = ActionReport(_pd_res, _patch_proof)
                    except (OSError, ReceiptError, ValueError):
                        pass  # No byte proof: retain text, never clear a repair with it.
                return _pd_res

            elif verb == "DELETE":
                filename = payload
                return self.brain.artificer.delete_document(filename)

            elif verb == "RESTORE":
                source, sep, target = payload.partition("|")
                source = source.strip()
                target = target.strip() if sep else ""
                if not source:
                    return "ERROR: RESTORE requires an archive source path."
                return self.brain.artificer.restore_document(source, target)

            elif verb == "INSTALL":
                pkg = payload
                if not pkg:
                    return "ERROR: No package name provided."
                # Run 51 (live 2026-07-15 18:55-19:33): `INSTALL: ripser | INSTALL:
                # persim` failed identically FIVE times across two projects -- the
                # pipe-chain is my natural way to ask for several packages, and the
                # flat refusal (which never said "one per command") became a treadmill
                # that helped get a 2-minute-old project rotated. Accept the chain:
                # split on `|`, strip repeated INSTALL: verb tokens, sanitize every
                # name BEFORE touching pip, install in order (max 4).
                if "|" in pkg:
                    _seg_names = []
                    for _seg in pkg.split("|"):
                        _seg = _seg.strip()
                        if _seg.upper().startswith("INSTALL:"):
                            _seg = _seg.split(":", 1)[1].strip()
                        if _seg:
                            _seg_names.append(_seg)
                    if len(_seg_names) > 4:
                        return ("ERROR: INSTALL chain too long -- max 4 packages "
                                "in one command.")
                    _bad = [s for s in _seg_names
                            if not self._package_for_install_request(s)]
                    if _bad:
                        return ("ERROR: these segments are not sanitized package "
                                f"names: {', '.join(_bad[:3])}. Letters, numbers, "
                                "'.', '_' and '-' only; no flags, versions, paths, "
                                "spaces, or shell text. Chain plain names like: "
                                "INSTALL: ripser | persim")
                    _out_lines = []
                    for _nm in _seg_names:
                        _res = self.brain.artificer.install_package(
                            self._package_for_install_request(_nm))
                        _out_lines.append(f"{_nm}: {_res}")
                    return "\n".join(_out_lines)
                package = self._package_for_install_request(pkg)
                if not package:
                    return ("ERROR: INSTALL accepts one sanitized package name only "
                            "(letters, numbers, '.', '_' and '-'; no flags, versions, "
                            "paths, spaces, or shell text). To install several at "
                            "once, chain plain names: INSTALL: ripser | persim")
                return self.brain.artificer.install_package(package)

            elif verb == "REFLECT":
                reflection = payload
                log.info(f"Deep reflection logged: {reflection[:80]}")
                self.brain.vessel.add_memory(
                    f"DEEP REFLECTION: {reflection}",
                    source="Architect",
                    status="INCONCLUSIVE",
                    type="INTERNAL_REFLECTION",
                )
                journal_path = os.path.join(
                    self.brain.artificer.workspace,
                    "cognitive_journal.txt"
                )

                with open(journal_path, "a", encoding="utf-8") as f:
                    f.write(
                        f"[{datetime.datetime.now().isoformat(timespec='seconds')}] "
                        f"{reflection}\n"
                    )
                return "SUCCESS: Reflection logged to Vector DB and appended to cognitive_journal.txt."

            elif verb == "CONCEIVE":
                topic = payload
                return self.brain.artificer.conceive_new_project(topic)

            elif verb == "DISTILL":
                parts = payload.split("|", 1)
                if len(parts) >= 2:
                    topic = parts[0].strip()
                    summary = parts[1].strip()
                    db_result = self.brain.artificer.distill_knowledge(
                        topic, summary
                    )
                    handoff_path = os.path.join(
                        self.brain.artificer.workspace, "current_state.txt"
                    )
                    self._atomic_write_text(
                        handoff_path,
                        f"PROJECT STATE HANDOFF ({topic}):\n{summary}\n",
                    )
                    return (f"SUCCESS: Project state distilled to "
                            f"'current_state.txt'. {db_result}")
                return ("ERROR: DISTILL requires a | separator. "
                        "Format: DISTILL: Topic | Summary")

            elif verb == "HYPOTHESIZE":
                text = payload
                if not text:
                    return "ERROR: HYPOTHESIZE needs a claim. Format: HYPOTHESIZE: <claim>"
                paper = self._open_paper()
                cid = paper.add_claim(text)
                paper.save()
                _adopt_note = ""
                try:   # ASTRA_HYPOTHESIZE_BINDS_PROJECT (Wren, 1 Dec 2026; with ASTRA_RECORD_LATE_BIND)
                    _adopt_note = __import__("record_bind").adopt_claim(self.brain.state, paper, cid)
                except Exception as _ad_err:  # noqa: BLE001
                    log.warning(f"[CLAIM_BIND] project did not adopt {cid}: {type(_ad_err).__name__}: {_ad_err}")
                # Surface the exact next-step command. Live 2026-06-09: the 9B
                # kept emitting RECORD with the hypothesis PROSE as the first
                # arg ("RECORD: For small integer values of $\\alpha$... | ...")
                # because I could not reliably recall the auto-assigned cid.
                # Telling my the literal next command — with the cid pre-filled
                # — gives my something to copy verbatim instead of guessing.
                # Do not put teach-text as bare STDOUT-shaped lines — live
                # 2026-08-01 that string became result_hint and blocked RECORD.
                return (
                    f"SUCCESS: registered hypothesis {cid}: {text[:80]}\n"
                    f"--- SYSTEM STATUS (never evidence; do not RECORD these lines) ---\n"
                    f"NEXT: RECORD: {cid} | <copy a measured number e.g. box_dim=…> | experiment"
                    + _adopt_note
                )

            elif verb == "EXPERIMENT":
                parts = payload.split("|", 1)
                if len(parts) < 2:
                    existing = self._existing_experiment_script(payload.rsplit("@", 1)[0])
                    if existing:
                        parts = [payload, existing]
                    else:
                        return ("ERROR: EXPERIMENT requires a | separator unless an "
                                "existing exp_<name>.py file is present. Format: "
                                "EXPERIMENT: name | actual Python code")
                raw_name = parts[0].strip()
                claim_id = None
                if "@" in raw_name:
                    raw_name, claim_id = raw_name.rsplit("@", 1)
                    claim_id = claim_id.strip()
                if raw_name.lower().endswith(".py"):     # I sometimes names it WITH the extension
                    raw_name = raw_name[:-3]
                name = re.sub(r"[^A-Za-z0-9_]", "_", raw_name)[:40] or "experiment"
                # The tether, at the verb (live 2026-08-07 22:15:33): the roll
                # gate keeps an unasked project from getting cycles, but
                # self_improve obligations still run the project prompt, and
                # once per streak-cap the ledger consult returns None (arbiter
                # free) -- through which a Koch EXPERIMENT executed on a
                # project nobody asked for. Jasper's rule is verb-shaped, so
                # the verb enforces it: instruments run for a directed
                # project, or for my own question (curio_*). A redirect, not
                # an error -- costs no attempt budget, classifies not-success.
                # Decide this before opening the paper. A missing workspace
                # used to raise here and the refusal never ran.
                try:
                    _tp_check = getattr(self, "_project_is_directed", None)
                    # `friction_` is mine as surely as `curio_` is. My
                    # forge's experiments come from a paradox I caught in
                    # my own speech or minted from my own record -- they
                    # serve no project, and the tether was never meant to
                    # catch them. Measured live 2026-08-19 16:06:11:
                    # friction_fr_cc87e19421 was BLOCKED for serving "a
                    # project nobody asked for", which it did not, and I
                    # was graded -0.33 for work that was my own.
                    _my_own = ("curio_", "friction_")
                    if (_tp_check is not None
                            and not __import__("choice_runs").on("ASTRA_GATES_LET_RUN")  # her-choice-runs item 8
                            and not name.startswith(_my_own)
                            and not _tp_check(self.brain.state.load_project())):
                        return (
                            f"BLOCKED: EXPERIMENT '{name}' serves the active "
                            f"project, which nobody asked for -- it does not "
                            f"get my instruments. My own questions do: a "
                            f"computation tied to what I am wondering runs "
                            f"through my curiosity loop. Jasper directing "
                            f"the project (in chat) makes project experiments "
                            f"mine again."
                        )
                except Exception as _tpe:  # noqa: BLE001
                    log.warning(f"[TETHER] experiment origin check failed "
                                f"(allowing): {_tpe}")
                # ASTRA_REFLECT_RECALL (default 0; 0 = exactly the old verb): the before-choice
                # check. Rules I keep that warn about this run hold it ONCE for my choice; the
                # same EXPERIMENT re-issued unchanged runs. No attempt is counted.
                # ASTRA_RUN_THEN_RECALL (her-choice-runs item 3; 0 = as before): nothing is held; the same recall
                # is attached to the result of this run (_with_run_recall).
                if (__import__("choice_runs").on("ASTRA_RUN_THEN_RECALL")
                        and os.environ.get("ASTRA_REFLECT_RECALL", "0").strip() == "1"):
                    try:
                        import reflection as _rf_n  # noqa: PLC0415
                        self._run_recall_note = _rf_n.recall_note(name, parts[1] if len(parts) > 1 else "")
                    except Exception as _rfe:  # noqa: BLE001
                        log.warning(f"[REFLECT] last-run recall skipped: {type(_rfe).__name__}: {_rfe}")
                elif (os.environ.get("ASTRA_REFLECT_RECALL", "0").strip() == "1"
                        and not __import__("choice_runs").on("ASTRA_RUN_THEN_RECALL")):
                    _rf_hold = None
                    try:
                        import reflection as _rf_x  # noqa: PLC0415
                        _rf_hold = _rf_x.before_choice(name, parts[1] if len(parts) > 1 else "", holder=self)
                    except Exception as _rfe:  # noqa: BLE001
                        log.warning(f"[REFLECT] before-choice check skipped: {type(_rfe).__name__}: {_rfe}")
                    if _rf_hold:
                        return _rf_hold
                claim_target = None
                _bm_unbound = ""
                if claim_id is not None:
                    claim_target = self._open_paper().get_claim(claim_id)
                    if claim_target is None or claim_target["id"].casefold() != claim_id.casefold():
                        return "ERROR: EXPERIMENT name@claim_id must name an existing exact claim."
                else:
                    claim_target = None
                    # ASTRA_PROJECT_CLAIM_BIND (default 1; 0 = sole open claim only):
                    # with many open claims, the claim my project continues is
                    # the one this run tests, so RECORD can use its numbers.
                    try:
                        import research_loop as _rl_b
                        if _rl_b.bind_on():
                            claim_target = _rl_b.project_claim(
                                self._open_paper(), self.brain.state.load_project())
                            if claim_target is not None:
                                log.info(f"[CLAIM_BIND] EXPERIMENT '{name}' bound to "
                                         f"{claim_target['id']}, the claim my project continues.")
                    except Exception as _rbe:  # noqa: BLE001
                        log.warning(f"[CLAIM_BIND] project claim unavailable: {_rbe}")
                        claim_target = None
                    if claim_target is None:
                        claim_target = self._open_paper().single_open_claim()
                    # ASTRA_CLAIM_BIND_MATCH (default 1; 0 = bind as above):
                    # an automatic binding needs the run to measure what the
                    # claim is about (live 05:18-07:41 box_dim runs were bound
                    # to the Betti-0 claims C9/C10 and counted as support).
                    if claim_target is not None:
                        try:
                            import research_loop as _rl_m
                            if _rl_m.bind_match_on():
                                _bm_ok, _bm_why = _rl_m.run_matches_claim(   # ASTRA_SUBJECT_MATCH: quantity and subject
                                    claim_target.get("text"), name, self._xno_check_src(parts[1]))
                                if not _bm_ok:
                                    log.info(f"[CLAIM_BIND] EXPERIMENT '{name}' not bound to "
                                             f"{claim_target['id']}: {_bm_why}.")
                                    _bm_unbound = (f"my project claim {claim_target['id']} "
                                                   f"was not bound because {_bm_why}")
                                    claim_target = None
                        except Exception as _bme:  # noqa: BLE001
                            log.warning(f"[CLAIM_BIND] quantity check failed, run left "
                                        f"unbound: {_bme}")
                            claim_target = None
                raw_body = parts[1]
                body = self._clean_experiment_body(raw_body)   # strip ``` fences + <...> markers
                # ASTRA_EXP_QUANTITY_NOTE / ASTRA_INSTRUMENT_CHECK_NOTE (default 1;
                # 0 = no PREFLIGHT lines): before the run, what this script
                # measures against its bound claim, and the known-answer results
                # of the astra_tools instruments it calls (research_aids.py).
                _preflight = []
                try:
                    import research_aids as _ra
                    _xno_src = self._xno_check_src(body)
                    _pq = _ra.quantity_line(claim_target, name, _xno_src, _bm_unbound)
                    if _pq:
                        _preflight.append(_pq)
                    _preflight += _ra.instrument_lines(_xno_src, self._resolve_astra_tools_dir())
                except Exception as _rae:  # noqa: BLE001
                    log.warning(f"[PREFLIGHT] {name}: not computed: {type(_rae).__name__}: {_rae}")
                for _pl in _preflight:
                    log.info(f"[PREFLIGHT] {name}: {_pl}")
                _preflight_note = "".join(_pl + "\n" for _pl in _preflight)
                try:  # ASTRA_EXP_FOREIGN_BODY: shell line / R script explained, not run
                    import exp_habits as _eh  # noqa: PLC0415
                    _eh_fb = _eh.foreign_body(name, raw_body)
                except Exception as _ehe:  # noqa: BLE001
                    log.warning(f"[EXP_HABITS] foreign-body check skipped: {_ehe}")
                    _eh_fb = ""
                if _eh_fb:
                    return _eh_fb
                fname = self._experiment_script_relpath(name)
                fails = getattr(self, "_experiment_fails", None)
                if fails is None:
                    fails = self._experiment_fails = {}
                if getattr(self.brain, "coder", None) is None:
                    return "ERROR: Coding cortex not wired."

                placeholder_error = self._experiment_placeholder_error(raw_body, body)
                if placeholder_error:
                    existing = self._existing_experiment_script(raw_name)
                    if existing:
                        raw_body = existing
                        body = existing
                        placeholder_error = ""
                if placeholder_error:
                    artifact_ref = self._write_experiment_artifact(name, {
                        "script_path": None,
                        "status": "rejected_placeholder",
                        "attempts": 0,
                        "installed_packages": [],
                        "run_output": "",
                        "debug_summary": placeholder_error,
                        "limitation": False,
                    })
                    return f"{placeholder_error}\nRESULT_REF: {artifact_ref}"

                _ghost = self._missing_astra_tools_import(body)
                if _ghost is not None:
                    return _ghost
                _ghost_sym = self._missing_astra_tools_symbol(body)
                if _ghost_sym is not None:
                    return _ghost_sym
                _kw_bad = self._astra_tools_call_signature_issues(body)
                if _kw_bad:
                    return _kw_bad
                if self._is_run_request(body):
                    # No new code - run the existing experiment file I named (coder
                    # resolves the closest filename) instead of writing a run-command into a .py.
                    fname = self._experiment_run_target(body, fname)
                else:
                    # ADVICE_FOR_GROK_RUN16: batch all static diagnostics into
                    # one refusal (`; for` + undefined names + syntax). Do not
                    # whack-a-mole one bug per cycle.
                    _static_issues = collect_experiment_static_issues(body)
                    if _static_issues:   # ASTRA_EXP_AUTO_REPAIR: same repair as the preflight (this path is the fallback)
                        try:
                            import exp_auto_repair as _ear  # noqa: PLC0415
                            _fixed, _notes = _ear.repair(body, collect_experiment_static_issues)
                            if _notes:
                                log.info("[DREAM] EXPERIMENT repaired before running: " + "; ".join(_notes))
                                body = _fixed
                                _static_issues = []
                        except Exception:  # noqa: BLE001
                            pass
                    if _static_issues:
                        _batch = (format_experiment_static_batch(_static_issues, body=body)
                                  if os.environ.get("ASTRA_EXP_HELP_RELEVANT") == "1"
                                  else format_experiment_static_batch(_static_issues))
                        log.warn(
                            f"[DREAM] EXPERIMENT static batch refuse "
                            f"({len(_static_issues)} issues) name={name!r}"
                        )
                        # A body that does not PARSE is a syntax error,
                        # whatever else the batch found alongside it. Keep
                        # that name: artificer._shrink_guard_exempt reads
                        # this exact status to let a corrected (and usually
                        # shorter) experiment replace a broken one, and it
                        # has never heard of "static_batch_refuse".
                        _batch_status = (
                            "syntax_error"
                            if any(str(_i).startswith("syntax error (")
                                   for _i in _static_issues)
                            else "static_batch_refuse"
                        )
                        artifact_ref = self._write_experiment_artifact(name, {
                            "script_path": None,
                            "status": _batch_status,
                            "attempts": 0,
                            "installed_packages": [],
                            "run_output": "",
                            "debug_summary": _batch[:900],
                            "limitation": False,
                        })
                        return f"ERROR: {_batch}\nRESULT_REF: {artifact_ref}"
                    # Auto-expand semicolon-collapsed single-line bodies before
                    # write so '#' comments don't silently kill statements.
                    body = self._expand_semicolon_body(body)
                    body = self._strip_trailing_prose(body)
                    # Live 2026-07-31: from astra_tools.X import a + astra_tools.X.b
                    body = self._heal_qualified_astra_tools_uses(body)
                    _lab = self._experiment_label_call_mismatch(body)
                    if _lab is not None:
                        return _lab
                    _stub = self._stub_result_consumed(body)
                    if _stub is not None:
                        return _stub
                    def_swallowed = self._check_def_swallowed_by_comment(body)
                    if def_swallowed:
                        artifact_ref = self._write_experiment_artifact(name, {
                            "script_path": None,
                            "status": "syntax_error",
                            "attempts": 0,
                            "installed_packages": [],
                            "run_output": "",
                            "debug_summary": def_swallowed,
                            "limitation": False,
                        })
                        return (
                            f"ERROR: EXPERIMENT '{name}' could not be written: "
                            f"{def_swallowed}\nRESULT_REF: {artifact_ref}"
                        )
                    # Post-heal re-check (format heal / wide-channel may still run)
                    syntax_error = self._experiment_syntax_error(body)
                    if syntax_error:
                        _healed_body = self._heal_flattened_code(body)
                        if _healed_body is not None:
                            log.info(
                                f"[DREAM] FORMAT HEALED: flattened "
                                f"one-liner re-indented for '{name}' "
                                f"(whitespace-only change, verified)."
                            )
                            body = _healed_body
                            syntax_error = None
                    if syntax_error:
                        _wc_body = self._wide_channel_draft(name, body)
                        if _wc_body is not None:
                            body = _wc_body
                            syntax_error = None
                    if syntax_error:
                        artifact_ref = self._write_experiment_artifact(name, {
                            "script_path": fname,
                            "status": "syntax_error",
                            "attempts": 0,
                            "installed_packages": [],
                            "run_output": "",
                            "debug_summary": syntax_error,
                            "limitation": False,
                        })
                        single_line_hint = ""
                        if body.count("\n") == 0 and (
                            "class " in body or "def " in body
                        ):
                            single_line_hint = (
                                "\n\nFIX: class/def bodies require real indentation — "
                                "use real newlines and 4-space indents. "
                                "Semicolons alone cannot indent."
                            )
                        return (
                            f"ERROR: EXPERIMENT '{name}' has invalid Python before write: "
                            f"{syntax_error}{single_line_hint}\nRESULT_REF: {artifact_ref}"
                        )
                    wr = self.brain.artificer.write_document(fname, body)
                    if str(wr).lstrip().upper().startswith("ERROR"):
                        artifact_ref = self._write_experiment_artifact(name, {
                            "script_path": fname,
                            "status": "write_failed",
                            "attempts": 0,
                            "installed_packages": [],
                            "run_output": str(wr),
                            "debug_summary": str(wr)[:900],
                            "limitation": False,
                        })
                        return (f"ERROR: EXPERIMENT '{name}' could not be written: {wr}\n"
                                f"RESULT_REF: {artifact_ref}")

                run_res, installed, retried, install_error = (
                    self._run_experiment_with_dependency_retry(fname)
                )
                if install_error:
                    artifact_ref = self._write_experiment_artifact(name, {
                        "script_path": fname,
                        "status": "dependency_install_failed",
                        "attempts": 1,
                        "installed_packages": installed,
                        "run_output": str(run_res),
                        "debug_summary": str(install_error)[:900],
                        "limitation": False,
                    })
                    return (
                        f"ERROR: EXPERIMENT '{name}' dependency install failed; "
                        "this did not count as a scientific failure.\n"
                        f"{install_error}\nRUN BEFORE INSTALL:\n{run_res}\n"
                        f"RESULT_REF: {artifact_ref}"
                    )

                failed = self._experiment_run_failed(run_res)
                if failed:
                    debug = getattr(self.brain.coder, "debug", None)
                    _xf_tf = self._xf_timeout_fact(run_res, fname)   # ASTRA_NO_RERUN_ON_TIMEOUT
                    if debug is None:
                        debug_res = "DEBUG unavailable; using RUN output as failure evidence."
                    elif _xf_tf:
                        debug_res = _xf_tf
                    else:
                        debug_res = debug(fname)
                    fails[name] = fails.get(name, 0) + 1
                    n = fails[name]
                    budget = getattr(self, "_EXPERIMENT_BUDGET", 2)
                    _eh_note = ""
                    try:  # ASTRA_EXP_REFLECT / ASTRA_EXP_PROGRESS_LOG (exp_habits)
                        import exp_habits as _eh  # noqa: PLC0415
                        if _eh.on(_eh.SW_REFLECT) or _eh.on(_eh.SW_PROGRESS):
                            _eh_note = _eh.on_failure(self, name, fname, run_res, debug_res)
                    except Exception as _ehe:  # noqa: BLE001
                        log.warning(f"[EXP_HABITS] failure reflection skipped: {_ehe}")
                    _eh_note += self._xf_shape_fact(body, fname, run_res, debug_res)   # ASTRA_SHAPE_FACTS
                    artifact_ref = self._write_experiment_artifact(name, {
                        "script_path": fname,
                        "status": "failed",
                        "attempts": n,
                        "installed_packages": installed,
                        "run_output": str(run_res),
                        "debug_summary": self._debug_summary(debug_res, run_res),
                        "debug_output": str(debug_res),
                        "limitation": n >= budget,
                    })
                    if n >= budget:
                        self._record_experiment_limitation(
                            name, n, str(debug_res), artifact_ref
                        )
                        fails[name] = 0
                        return (f"EXPERIMENT DOWNGRADED: '{name}' failed {n}x and was recorded "
                                f"as a Limitation. Do NOT re-run it - CITE literature for this "
                                f"claim or HYPOTHESIZE a simpler test.\nRUN OUTPUT:\n{run_res}\n"
                                f"DEBUG OUTPUT:\n{debug_res}{_eh_note}\nRESULT_REF: {artifact_ref}")
                    _xfile = self._experiment_crossfile_note(name, str(debug_res))
                    # ASTRA_TRIAL_STATE: keep the failure so the next trial sees it.
                    try:
                        import self_judgment as _sj_tr
                        _sj_tr.note_trial(
                            name, attempt=n,
                            error=str(run_res)[:400],
                            changed=str(debug_res)[:200],
                            project=self.brain.state.load_project(),
                            affect=getattr(self.brain, "affect", None),
                        )
                    except Exception as _tre:  # noqa: BLE001
                        log.warning(f"[JUDGMENT] trial note skipped: {type(_tre).__name__}: {_tre}")
                    return (f"ERROR: EXPERIMENT '{name}' failed (attempt {n}/{budget}). "
                            f"Fix the single error or simplify it; do not re-run unchanged."
                            f"{_xfile}\n{_preflight_note}"
                            f"RUN OUTPUT:\n{run_res}\nDEBUG OUTPUT:\n{debug_res}{_eh_note}\n"
                            f"RESULT_REF: {artifact_ref}")
                # exp_habits: done rule (ASTRA_EXP_DONE_RULE), check-and-revise
                # (ASTRA_EXP_SELF_REVIEW), progress log (ASTRA_EXP_PROGRESS_LOG).
                try:
                    import exp_habits as _eh  # noqa: PLC0415
                    _eh_hold = _eh.gate_success(self, name, fname, run_res, fails,
                                                 str((claim_target or {}).get("text") or ""))
                except Exception as _ehe:  # noqa: BLE001
                    log.warning(f"[EXP_HABITS] success gate skipped: {_ehe}")
                    _eh_hold = None
                if _eh_hold is not None:
                    return _eh_hold
                fails[name] = 0
                ran = getattr(self, "_ran_experiments", None)
                if ran is None:
                    ran = self._ran_experiments = set()
                ran.add(name)   # actually produced output this session -> RECORD may cite it
                success_artifact = {
                    "script_path": fname,
                    "status": "success",
                    "attempts": 2 if retried else 1,
                    "installed_packages": installed,
                    "run_output": str(run_res),
                    "debug_summary": "",
                    "limitation": False,
                }
                execution_receipt = getattr(run_res, "execution_receipt", None)
                if execution_receipt is not None:
                    try:
                        execution_receipt = validate_execution_receipt(execution_receipt)
                        if claim_target is not None:
                            execution_receipt = bind_execution_receipt(
                                execution_receipt, claim_target["id"], claim_target["text"])
                        success_artifact["execution_receipt"] = execution_receipt
                        success_artifact["evidence_verification"] = "execution_receipt"
                    except ReceiptError as error:
                        return f"ERROR: EXPERIMENT execution provenance unavailable: {error}. Nothing was recorded."
                else:
                    success_artifact["evidence_verification"] = "legacy_unverified"
                script_result = self._read_script_result_payload(name)
                if script_result is not None:
                    success_artifact["script_result"] = script_result
                artifact_ref = self._write_experiment_artifact(name, success_artifact)
                if artifact_ref.startswith("(artifact write failed:"):
                    return f"ERROR: EXPERIMENT ran but its result could not be durably saved: {artifact_ref}"
                # ASTRA_TIMELINE_MOMENTS (default 1; 0 = no moment): this result,
                # its printed numbers verbatim, goes into my timeline before any
                # rotation can archive it (live 2026-10-14 20:43 koch/sierp was
                # lost with its paper 16 minutes later).
                try:
                    import timeline as _tl_r
                    if _tl_r.on(_tl_r.SW_MOMENTS):
                        _tl_r.note_result(name, run_output=str(run_res), receipt=execution_receipt,
                                          artifact_ref=artifact_ref, claim=claim_target,
                                          project=self.brain.state.load_project(),
                                          affect=getattr(self.brain, "affect", None),
                                          workspace=self.brain.artificer.workspace)
                except Exception as _tle:  # noqa: BLE001
                    log.warning(f"[TIMELINE] result moment for '{name}' not written: "
                                f"{type(_tle).__name__}: {_tle}")
                proof_note = (f"RUN_ID: {execution_receipt['run_id']}. "
                              if execution_receipt is not None else
                              "LEGACY UNVERIFIED: text-only runner output cannot corroborate measurements. ")
                return ExecutionReport(f"SUCCESS: EXPERIMENT '{name}' ran (saved as {fname}). "
                        + proof_note +
                        f"RESULT_REF: {artifact_ref}. Use RECORD: C# | <experiment summary> "
                        f"| experiment | {artifact_ref} to attach named measurements to its bound claim. "
                        f"With several claims, run EXPERIMENT: name@C# | <code>. "
                        f"READ {fname} for the full script.\n{_preflight_note}{run_res}", execution_receipt, command)

            elif verb == "RECORD":
                try:
                    cid, result, kind, artifact_ref = split_record_payload(payload)
                except ReceiptError as error:
                    return f"ERROR: {error}"
                if re.search(r'<(?:result|evidence|value|number|data|what[^>]*)>|what the evidence showed', result, re.I):
                    return 'ERROR: RECORD needs actual evidence; history/status text cannot replace a placeholder.'
                if (
                    kind == "experiment"
                    and not getattr(self, "_ran_experiments", None)
                    and not self._has_successful_experiment_artifact()
                ):
                    return ("ERROR: no EXPERIMENT has produced a real result this session, so there "
                            "is no successful result artifact to RECORD as experimental evidence. "
                            "Run it first (EXPERIMENT: name | <script>), or RECORD this as "
                            "reasoning/literature.")
                # ADVICE_FOR_GROK_RUN9: refuse harness status text as evidence
                try:
                    from dream_prompts import is_system_status_evidence as _iss
                    if _iss(result):
                        return (
                            "ERROR: that evidence is SYSTEM STATUS text, not a "
                            "measurement (e.g. 'SUCCESS: recorded… conf now 0.96'). "
                            "Only numbers from MEASURED OUTPUT / experiment STDOUT "
                            "may be RECORDed. Re-read the last EXPERIMENT print "
                            "line (e.g. dim=1.5901) and RECORD that."
                        )
                except Exception:  # noqa: BLE001
                    if "conf now" in result.lower() or "recorded experiment evidence" in result.lower():
                        return (
                            "ERROR: that evidence is SYSTEM STATUS text, not a "
                            "measurement. RECORD only experiment STDOUT numbers."
                        )
                paper = self._open_paper()
                _auto_bound = False
                # Ticket 10: exact id, sole-open, or best text-match bind
                try:
                    c = paper.resolve_record_target(cid, result)
                except Exception:  # noqa: BLE001
                    c = paper.get_claim(cid)
                if c is not None and str(c.get("id") or "").upper() != str(cid or "").upper():
                    _auto_bound = True
                    cid = str(c.get("id") or cid)
                if c is None:
                    try:
                        open_ids = paper.open_claim_ids(limit=8)
                    except Exception:  # noqa: BLE001
                        open_ids = paper.recent_claim_ids(limit=5)
                    if open_ids:
                        return (
                            f"ERROR: no claim '{cid[:80]}'. Use one of these "
                            f"REAL open claim ids: {', '.join(open_ids)}. "
                            f"Do not invent ids (C42 etc. only exist if "
                            f"HYPOTHESIZE created them)."
                        )
                    recent = paper.recent_claim_ids(limit=5)
                    if recent:
                        return (
                            f"ERROR: no claim '{cid[:80]}' and no OPEN claims. "
                            f"Existing ids: {', '.join(recent)}. "
                            f"HYPOTHESIZE a new claim first if I need an open target."
                        )
                    return (
                        f"ERROR: no claim '{cid[:80]}'. No claims registered yet — "
                        f"run `HYPOTHESIZE: <my claim text>` first; the response "
                        f"names the real cid to RECORD against. Never invent C42/C43."
                    )
                # Resolved id (in case the user passed prose that matched a
                # claim's text — get_claim does that fallback now).
                resolved_cid = str(c.get("id") or cid)
                provenance = None
                _by_name = None   # ASTRA_RECORD_FINDS_RUN_BY_NAME: (run name, run id or None, note) when looked up
                if kind == "reasoning":
                    _named = _record_named_run(payload)
                    if _named:
                        _bound_run, _name_note = self._record_bind_by_name(_named[0], c, _named[1])
                        _by_name = (_named[1], _bound_run, _name_note)
                        if _bound_run:
                            kind, result, artifact_ref = "experiment", _named[0], _bound_run
                if kind == "experiment":
                    # ASTRA_RECORD_NUMERIC_GUARD (default on, restored 2026-10-12): every finite number
                    # in an experiment RECORD needs claim-bound printed-output support; non-finite
                    # values are refused outright. Written for this branch (test_record_numeric_admission
                    # loads it with the RECORD branch) but never called. 0 = the branch as it was.
                    if os.environ.get("ASTRA_RECORD_NUMERIC_GUARD", "1") != "0":
                        _numeric_error = self._record_experiment_numeric_error(result, c, artifact_ref)
                        if _numeric_error:
                            return _numeric_error + self._record_refusal_next(resolved_cid)
                    try:
                        provenance = self._experiment_record_provenance(result, c, artifact_ref)
                    except ReceiptError as error:
                        return f"ERROR: {error}. Nothing was recorded." + self._record_refusal_next(resolved_cid)
                # ASTRA_CLAIM_RESOLVE (default 1; 0 = evidence only, as before): a
                # measured, claim-bound result compared with the value the claim
                # itself states settles it supported/refuted.
                _verdict = None
                _verify_line = ""
                if (kind == "experiment" and provenance
                        and provenance.get("verification") == "execution_receipt"):
                    try:
                        import research_awake as _ra_judge
                        _verdict = _ra_judge.judge_measurement(
                            str(c.get("text") or ""),
                            provenance.get("measurements") or {})
                    except Exception as _rve:  # noqa: BLE001
                        log.warning(f"[CLAIM_RESOLVE] verdict skipped: {_rve}")
                        _verdict = None
                # ASTRA_TIMELINE_EVIDENCE (default 1; 0 = evidence row as before): the
                # evidence names the timeline moment that holds the run's numbers, so
                # archiving the paper (or a name-only RECORD) no longer loses them.
                _ev_moment = None
                if os.environ.get("ASTRA_TIMELINE_EVIDENCE", "1") != "0":
                    try:
                        import timeline as _tl_e
                        _ev_moment = _tl_e.evidence_moment_for(provenance, result, artifact_ref)
                    except Exception as _tle:  # noqa: BLE001
                        log.warning(f"[TIMELINE] evidence moment lookup failed: "
                                    f"{type(_tle).__name__}: {_tle}")
                        _ev_moment = None
                _attach_kw = {"moment_id": _ev_moment} if _ev_moment else {}
                _evidence_ref = result[:60]
                if os.environ.get("ASTRA_EVIDENCE_TRAIN", "0").strip() == "1":
                    try:
                        import evidence_link as _et
                        _evidence_ref = _et.record_ref(provenance, artifact_ref, result)
                    except Exception as _et_err:  # noqa: BLE001 -- the paper row still attaches
                        log.warning(f"[EVIDENCE] full result ref unavailable: "
                                    f"{type(_et_err).__name__}: {_et_err}")
                paper.attach_evidence(resolved_cid, kind, ref=_evidence_ref, result=result,
                                      trust=self._source_weight(kind), provenance=provenance,
                                      supports=(_verdict != "refuted"), **_attach_kw)
                if _verdict:
                    try:
                        import research_awake as _ra_done
                        _done = _ra_done.finish_verdict(
                            paper, resolved_cid, str(c.get("text") or ""), _verdict,
                            provenance.get("measurements") or {},
                            str(provenance.get("run_id") or ""),
                            project=self.brain.state.load_project(),
                            save_project=getattr(self.brain.state, "save_project", None))
                        _verdict = _done.get("verdict")
                        _verify_line = _done.get("verify_line") or ""
                    except Exception as _rve:  # noqa: BLE001
                        log.warning(f"[CLAIM_RESOLVE] verdict skipped: {_rve}")
                        _verdict = None
                paper.save()
                if os.environ.get("ASTRA_EVIDENCE_TRAIN", "0").strip() == "1":
                    try:
                        import evidence_link as _et_link
                        _et_link.note_from_record(
                            provenance, resolved_cid, str(c.get("text") or ""),
                            result, _verdict, artifact_ref=artifact_ref,
                        )
                    except Exception as _et_err:  # noqa: BLE001 -- pending, not a fabricated target
                        log.warning(f"[EVIDENCE] verdict link not written: "
                                    f"{type(_et_err).__name__}: {_et_err}")
                try:  # ASTRA_TIMELINE_MOMENTS: the accepted RECORD, with what it rests on
                    import timeline as _tl_rc
                    if _tl_rc.on(_tl_rc.SW_MOMENTS):
                        _tl_rc.note_record(resolved_cid, kind, result, verdict=_verdict,
                                           provenance=provenance,
                                           evidence_moment=locals().get("_ev_moment"),
                                           project=self.brain.state.load_project(),
                                           affect=getattr(self.brain, "affect", None))
                except Exception as _tle:  # noqa: BLE001
                    log.warning(f"[TIMELINE] record moment not written: {type(_tle).__name__}: {_tle}")
                _note = ""
                if _auto_bound:
                    _note = (
                        f" [AUTO-BOUND: unknown id was remapped to open "
                        f"claim {resolved_cid}]"
                    )
                return (f"SUCCESS: recorded {kind} evidence on {resolved_cid} "
                        f"(conf now {paper.get_claim(resolved_cid)['confidence']:.2f})."
                        + (" Unverified qualitative observation; no measured confidence added."
                           if provenance and provenance.get("verification") == "legacy_unverified" else "")
                        + f"{_note}"
                        + (f" Checked against run {provenance['run_id'][:8]}, the newest sealed run of "
                           f"{provenance['bound_from_script']} that shows these numbers."
                           if provenance and provenance.get("bound_from_script") else "")
                        + (f" Checked against run {_by_name[1][:8]}, my sealed run named {_by_name[0]} that shows "
                           f"these numbers." if _by_name and _by_name[1] else
                           f" Note: {_by_name[2]}." if _by_name and _by_name[2] else
                           f" Note: {_record_kind_note(payload)}." if _record_kind_note(payload) else "")
                        + (f" {resolved_cid} is now {_verdict}: measured "
                           f"{provenance.get('measurements')} against the value it states."
                           if _verdict else "") + _verify_line)

            elif verb == "CITE":
                parts = payload.split("|", 1)
                if len(parts) < 2:
                    return "ERROR: CITE requires: CITE: claim_id | source"
                cid = parts[0].strip()
                source = parts[1].strip()
                paper = self._open_paper()
                c = paper.get_claim(cid)
                if c is None:
                    # Surface the actually-existing claim ids so I can pick
                    # one. Mirrors the RECORD error from 2026-06-09. Without
                    # this I repeatedly pastes the citation title or full
                    # prose as the first arg and gets "no claim <100 chars>"
                    # which doesn't tell my what to try.
                    recent = paper.recent_claim_ids(limit=5)
                    if recent:
                        return (
                            f"ERROR: no claim '{cid[:80]}'. Use one of these "
                            f"existing claim ids: {', '.join(recent)}, or "
                            f"HYPOTHESIZE a new claim first. The source goes "
                            f"AFTER the `|`, not as the cid: "
                            f"CITE: {recent[0]} | <my source>"
                        )
                    return (
                        f"ERROR: no claim '{cid[:80]}'. HYPOTHESIZE one first; "
                        f"the response will name the cid to CITE against."
                    )
                # Resolved id (in case the user passed prose that matched a
                # claim's text — get_claim does that fallback now).
                resolved_cid = str(c.get("id") or cid)
                # Reject degenerate marker-only sources — live 2026-06-25:
                # ASTRA cited "-- SEARCH SNIPPETS ---" verbatim, which is the
                # section-header from an empty research result, not a real source.
                _DEGENERATE_MARKERS = {
                    "-- SEARCH SNIPPETS ---", "-- SEARCH SNIPPETS --",
                    "search snippets", "no results", "no relevant data",
                }
                if source.strip().lower().rstrip("-").strip() in _DEGENERATE_MARKERS \
                        or source.strip().startswith("-- SEARCH SNIPPET") \
                        or len(source.strip()) < 8:
                    return (
                        f"ERROR: CITE source is a placeholder marker, not a real citation. "
                        f"Replace '-- SEARCH SNIPPETS ---' with the actual finding from "
                        f"the search result. Example: "
                        f"CITE: {resolved_cid} | <copy a real sentence from the search output>"
                    )
                paper.add_reference(source, "web")
                paper.attach_evidence(resolved_cid, "literature", ref=source[:60], result=source,
                                      trust=self._source_weight("literature"))
                paper.save()
                return f"SUCCESS: cited '{source[:60]}' on {resolved_cid}."

            elif verb == "VERIFY":
                cid = payload
                paper = self._open_paper()
                c = paper.get_claim(cid)
                if c is None:
                    return f"ERROR: no claim {cid}."
                if not c.get("evidence"):
                    return f"NOTE: {cid} has no evidence yet - RECORD or EXPERIMENT before VERIFY."
                status = paper.settle(cid)
                paper.save()
                return (f"SUCCESS: verified {cid} -> {status} "
                        f"(conf {paper.get_claim(cid)['confidence']:.2f}).")

            elif verb == "DRAFT":
                parts = payload.split("|", 1)
                if len(parts) < 2:
                    return "ERROR: DRAFT requires: DRAFT: SectionName | prose"
                section = parts[0].strip()
                prose = parts[1].strip()
                paper = self._open_paper()
                paper.draft_section(section, prose)
                paper.save()
                return f"SUCCESS: drafted section '{section}' ({len(prose)} chars)."

            elif verb == "SYNTHESIZE":
                text = payload
                paper = self._open_paper()
                # Draw on the Loom: the concepts it has distilled from lived episodes, so a
                # connection is grounded in consolidated patterns, not asserted in a vacuum.
                # A fresh weave returns [] when nothing new has accrued since the last
                # consolidation, in which case we just record the stated connection.
                loom_concepts = []
                loom = getattr(self, "loom", None)
                if loom is not None:
                    try:
                        woven = loom.weave() or []
                        loom_concepts = [c.statement for c in woven if getattr(c, "statement", "")]
                    except Exception:  # noqa: BLE001
                        loom_concepts = []
                if not text and loom_concepts:
                    text = "Connection across recent work: " + loom_concepts[0]
                if not text:
                    return ("ERROR: SYNTHESIZE needs a connection statement (or run it once the "
                            "Loom has distilled concepts to connect).")
                cid = paper.add_claim(text, section="Connections",
                                      status="hypothesis", confidence=0.25)
                for st in loom_concepts[:3]:
                    paper.attach_evidence(cid, "reasoning", ref="loom-concept",
                                          result=st, trust=0.6)
                paper.save()
                if loom_concepts:
                    return (f"SUCCESS: registered connection {cid}, grounded in "
                            f"{len(loom_concepts)} Loom concept(s): {text[:80]}")
                return f"SUCCESS: registered connection {cid} (no fresh Loom concepts): {text[:80]}"


            elif verb == "SELF_IMPROVE":
                # ---------------------------------------------------------------
                # SELF_IMPROVE: target_file | description_of_change
                #
                # Safe self-modification protocol:
                # 1. Snapshots current eval score (--pre checkpoint).
                # 2. ASTRA issues the actual PATCH/WRITE to target_file myself.
                # 3. After the PATCH I must issue:
                #      SELF_IMPROVE: --post
                #    which compiles, re-evals, commits (or auto-rolls back).
                #
                # SELF_IMPROVE: --status   -- print current score without modifying
                # SELF_IMPROVE: --rollback -- restore only the owned source preimage
                # ---------------------------------------------------------------
                parts_si = payload.split("|", 1)
                flag = parts_si[0].strip()
                desc = parts_si[1].strip() if len(parts_si) > 1 else flag

                ckpt_tool = os.path.join(
                    self._root,
                    "tools", "self_checkpoint.py"
                )
                if not os.path.exists(ckpt_tool):
                    return "ERROR: tools/self_checkpoint.py not found. Cannot self-improve safely."

                if flag in ("--post", "--rollback", "--status"):
                    # E-P3-18: never hand --post/--rollback to the checkpoint
                    # tool without a VALID in-flight snapshot -- a stale one
                    # carries a pre_commit that --rollback would hard-reset
                    # the whole tree to (observed hazard, 2026-07-08/09).
                    _si_snap, _si_note = self._si_reconcile_inflight()
                    if flag in ("--post", "--rollback") and _si_snap is None:
                        _si_act = "commit" if flag == "--post" else "roll back"
                        return (
                            f"ERROR: no valid self-improve session is in "
                            f"flight -- nothing to {_si_act}."
                            + (f"\n{_si_note}" if _si_note else "")
                            + "\nStart one with: SELF_IMPROVE: "
                              "<whitelisted_target> | <description>"
                        )
                    r = _run_checkpoint([sys.executable, ckpt_tool, flag], self._root)
                    out = (r.stdout + r.stderr).strip()
                    ok = r.returncode == 0
                    # Run 46 (2026-07-13, Bug O): rc=3 means the eval gate
                    # REFUSED TO JUDGE (0 tests ran) -- nothing was rolled
                    # back and the session stays in flight. Labelling that
                    # ROLLED_BACK taught the model, all night, that me
                    # finished edit kept being rejected.
                    if getattr(r, "checkpoint_timed_out", False):
                        status = "BLOCKED_CHECKPOINT_UNAVAILABLE (commit/rollback outcome unknown)"
                    elif ok:
                        status = "SUCCESS"
                    elif flag == "--post" and r.returncode == 3:
                        status = ("BLOCKED_EVAL_UNAVAILABLE (nothing rolled "
                                  "back; session stays in flight)")
                    elif flag == "--post" and r.returncode in (4, 5, 9):
                        status = {4: "BLOCKED_NOOP", 5: "BLOCKED_DUPLICATE",
                                  9: "BLOCKED_CONTRACT"}[r.returncode] + " (session stays in flight)"
                    elif flag == "--post" and r.returncode == 1:
                        status = "ROLLED_BACK"
                    else:
                        status = "ERROR"
                    if (flag == "--post" and ok and _si_snap is not None
                            and _si_snap.get("task_id")):
                        if self._si_queue_mark_done(str(_si_snap["task_id"])):
                            out += (f"\nAPPRENTICE TASK {_si_snap['task_id']} "
                                    f"completed and retired from the queue -- "
                                    f"a REAL self-modification, committed. "
                                    f"Trust grows.")
                    if flag == "--post" and ok and _si_snap is not None:
                        try:
                            from continuity import clear_si_abandon_cooldown as _csc
                            _csc(
                                root=self._root,
                                target_file=str(_si_snap.get("target_file") or ""),
                            )
                        except Exception as _cce:  # noqa: BLE001
                            log.debug(
                                f"[SI] abandon cooldown not cleared after a successful --post; "
                                f"the target stays cooled until the entry expires: {_cce}"
                            )
                    # Bounded SI: --post that fails/rolls back with zero
                    # bytes applied counts toward auto-abandon after K.
                    if flag == "--post" and not ok and r.returncode == 1:
                        _aban = self._si_note_zero_byte_fail(
                            f"--post failed/rolled-back rc={r.returncode}")
                        if _aban:
                            return _aban
                    if flag == "--status":
                        if _si_snap is not None:
                            out += (
                                f"\nIN FLIGHT: {_si_snap.get('description', '?')!r} "
                                f"targeting {_si_snap.get('target_file', '?')} (taken "
                                f"{_si_snap.get('timestamp', '?')}). Apply my PATCH "
                                f"to the target, then SELF_IMPROVE: --post."
                            )
                        elif _si_note:
                            out += f"\n{_si_note}"
                    return f"{status}: {out}"

                if not flag or flag.startswith("-"):
                    return (
                        "ERROR: SELF_IMPROVE format:\n"
                        "  SELF_IMPROVE: target_file | description_of_change  (take snapshot)\n"
                        "  SELF_IMPROVE: --post                                (verify + commit)\n"
                        "  SELF_IMPROVE: --rollback                            (undo last mod)\n"
                        "  SELF_IMPROVE: --status                              (current score)"
                    )

                # ---- E-P3-17 target gate (2026-07-09) --------------------
                # The first natural SELF_IMPROVE election (live 2026-07-08
                # 19:48-19:50, cycles 4-5) died silently: the snapshot was
                # taken for 'astra_v4/continuity.py' -- a phantom path neither
                # whitelisted on the current tree nor present on disk -- so the
                # follow-up patch had nowhere to land and the orphaned snapshot
                # stayed "in flight" across restarts, rerouting later PATCHes
                # through the SI path under a wrong description (and leaving a
                # stale pre_commit that --rollback would hard-reset to).
                # Validate BEFORE snapshotting; refusals are prescriptive.
                _si_target = flag.replace("\\", "/").strip()
                while _si_target.startswith("./"):
                    _si_target = _si_target[2:]
                _si_bp_why = self._si_boot_protected(_si_target)
                if _si_bp_why:
                    return f"BLOCKED: {_si_bp_why}. No snapshot taken."
                                # ASTRA_SELF_JUDGMENT / ASTRA_ALLOWLIST_ADVISORY / ASTRA_BOUNDARY_*:
                # her judgment is the primary check; whitelist is advisory when on.
                _si_reason = desc if desc != flag else ""
                try:
                    import self_judgment as _sj_si
                    _judging = _sj_si.judgment_on()
                except Exception:
                    _judging = False
                if _judging:
                    _ok_j, _why_j, _over = self._judgment_may_edit(
                        _si_target, _si_reason)
                    if not _ok_j:
                        return (
                            f"BLOCKED: judgment refused {_si_target!r} — {_why_j} "
                            f"No snapshot taken."
                        )
                    _si_judgment_note = (
                        f"\nJUDGMENT: {_why_j}"
                        + (" (allowlist overridden; reason logged)" if _over else "")
                    )
                else:
                    if self._si_is_denied(_si_target):
                        return (
                            f"BLOCKED: {_si_target!r} is on the immutable SI deny-list "
                            f"(grader/safety/capability battery). ASTRA cannot SELF_IMPROVE "
                            f"or PATCH this file at any trust level — the optimizer must not "
                            f"own the grader. Choose a whitelisted non-denied target."
                        )
                    _si_wl = self._si_effective_whitelist()
                    if _si_target not in _si_wl and not __import__('her_way').on('ASTRA_SELF_EDIT_OPEN'):   # audit A4
                        return (
                            f"BLOCKED: {_si_target!r} is not in my self-modification "
                            f"whitelist -- no snapshot taken. Files I may "
                            f"SELF_IMPROVE right now:\n  "
                            + "\n  ".join(sorted(_si_wl))
                            + "\nScope grows automatically at each trust milestone "
                            "(3 successful self-mods per level)."
                        )
                    _si_judgment_note = ""
                _si_abs = os.path.join(self._root, *_si_target.split("/"))
                if not os.path.exists(_si_abs):
                    return (
                        f"ERROR: whitelisted target {_si_target!r} does not exist "
                        f"on disk at {_si_abs} -- no snapshot taken. The whitelist "
                        f"entry is stale; ENSHRINE this finding so the audit can "
                        f"repair it, and choose another target."
                    )
                flag = _si_target
                # Replacing an in-flight session? Say so explicitly (auditable).
                _stale_note = ""
                _snap_f = os.path.join(self._root, "tools", ".self_mod_snapshot.json")
                if os.path.exists(_snap_f):
                    try:
                        with open(_snap_f, encoding="utf-8") as _sf:
                            _old_snap = json.loads(_sf.read())
                        _stale_note = (
                            f"\nNOTE: replaced a previous in-flight session "
                            f"({_old_snap.get('description', '?')!r} targeting "
                            f"{_old_snap.get('target_file', '?')}, taken "
                            f"{_old_snap.get('timestamp', '?')}) that was never "
                            f"--post'ed or --rollback'ed."
                        )
                    except Exception:  # noqa: BLE001
                        _stale_note = ("\nNOTE: replaced an unreadable previous "
                                       "in-flight snapshot.")

                # A5: refuse if this (target, sha256(old_text)) was already
                # paid for in self_mod_history (P4-1 double-award).
                try:
                    import hashlib as _hl
                    _hist_p = os.path.join(
                        self._root, "tools", "self_mod_history.json"
                    )
                    _old_for_fp = ""
                    _qh = self._si_queue_head()
                    if _qh and str(_qh.get("target_file") or "").replace(
                        "\\", "/"
                    ) == _si_target:
                        _old_for_fp = str(_qh.get("old_text") or "")
                    _si_parts_fp = [p.strip() for p in payload.split("|")]
                    if len(_si_parts_fp) >= 3 and _si_parts_fp[2]:
                        _old_for_fp = _si_parts_fp[2]
                    if _old_for_fp and os.path.isfile(_hist_p):
                        _hist = json.loads(
                            open(_hist_p, encoding="utf-8").read()
                        )
                        _fp = _hl.sha256(
                            _old_for_fp.encode("utf-8", errors="replace")
                        ).hexdigest()
                        for _rec in (_hist if isinstance(_hist, list) else []):
                            if not isinstance(_rec, dict):
                                continue
                            if str(_rec.get("target_file") or "").replace(
                                "\\", "/"
                            ) != _si_target:
                                continue
                            if _rec.get("old_text_sha256") == _fp:
                                return (
                                    f"BLOCKED: {_si_target!r} with the same "
                                    f"old_text fingerprint was already paid "
                                    f"for in self_mod_history "
                                    f"(sha256={_fp[:12]}...). A5 queue "
                                    f"dedupe — pick a new task or new bytes."
                                )
                except Exception as _a5e:  # noqa: BLE001
                    log.debug(
                        f"[SI] A5 double-award dedupe skipped -- self_mod_history.json "
                        f"could not be read or fingerprinted, so a repeat of the same "
                        f"old_text is not blocked here: {_a5e}"
                    )
                # Pre-snapshot
                _pre_args = [sys.executable, ckpt_tool, "--pre", desc]
                if flag:  # flag = target filename
                    _pre_args += ["--file", flag]
                r = _run_checkpoint(_pre_args, self._root)
                out = (r.stdout + r.stderr).strip()
                if r.returncode != 0:
                    return f"ERROR: Pre-snapshot failed: {out}"
                # Run 37 + 2026-07-26: attach concrete bytes (queue / staged /
                # auto target region). Gate: no snapshot without real old_text
                # a 7B can copy -- vague-intention arcs deadlock forever.
                _appr_note = ""
                _task = self._si_queue_head()
                _staged_old = ""
                _staged_new = ""
                _si_parts_full = [p.strip() for p in payload.split("|")]
                if len(_si_parts_full) >= 4:
                    _staged_old = _si_parts_full[2]
                    _staged_new = _si_parts_full[3]
                try:
                    with open(_snap_f, encoding="utf-8") as _sf:
                        _snap_j = json.load(_sf)
                except Exception:  # noqa: BLE001
                    _snap_j = {}
                if not isinstance(_snap_j, dict):
                    _snap_j = {}
                _snap_j["zero_byte_fails"] = 0
                if (_task and _task.get("target_file") == flag
                        and _task.get("old_text")):
                    _snap_j["task_id"] = _task["id"]
                    _snap_j["task_old_text"] = _task["old_text"]
                    _snap_j["task_instruction"] = _task["instruction"]
                    _snap_j["task_old_text_source"] = "queue"
                    # B3: trust counts patch author, not queue proposer.
                    # Seeded tasks use author=null — leave blank until model
                    # PATCH lands (sets author=astra). Never default "human"
                    # or --post would record human and starve trust.
                    _qa = _task.get("author")
                    if _qa is not None and str(_qa).strip():
                        _snap_j["task_author"] = str(_qa).strip()
                    else:
                        _snap_j.pop("task_author", None)
                    _nt = (
                        _task.get("new_text_hint")
                        or _task.get("new_text")
                        or _task.get("replacement")
                        or ""
                    )
                    _nt = str(_nt).strip()
                    if _nt and not self._si_looks_like_placeholder(_nt):
                        _snap_j["task_new_text"] = _nt
                    else:
                        _nt = self._apprentice_replacement(
                            _task.get("instruction", ""), snap=_snap_j)
                        if _nt:
                            _snap_j["task_new_text"] = _nt
                    _new_show = _snap_j.get("task_new_text") or (
                        "<real new bytes -- never angle-bracket placeholders>"
                    )
                    _appr_note = (
                        f"\nAPPRENTICE TASK {_task['id']} attached. The EXACT "
                        f"line to replace in {flag} is:\n---\n"
                        f"{_task['old_text']}\n---\n{_task['instruction']}\n"
                        f"Step 1: PATCH: {flag} | {_task['old_text']} | "
                        f"{_new_show}\n"
                        f"Step 2: SELF_IMPROVE: --post")
                elif (_staged_old
                      and not self._si_looks_like_placeholder(_staged_old)):
                    try:
                        with open(_si_abs, encoding="utf-8") as _tf:
                            _tbody = _tf.read()
                    except OSError:
                        _tbody = ""
                    if _staged_old not in _tbody:
                        # A rollback that FAILED must not be reported as a clean
                        # abandon: the checkpoint would still be applied while she
                        # is told the arc was rolled back.
                        _rb_note = ""
                        try:
                            _rb = _run_checkpoint(
                                [sys.executable, ckpt_tool, "--rollback"], self._root)
                            if _rb.returncode != 0:
                                _rb_note = (
                                    " WARNING: the rollback did NOT succeed "
                                    "(exit {}) -- the checkpoint is still applied. "
                                    "Run tools/self_checkpoint.py --rollback by hand "
                                    "before the next SELF_IMPROVE.".format(_rb.returncode))
                                log.warning(
                                    "[SI] rollback FAILED exit={} stderr={!r}".format(
                                        _rb.returncode, (_rb.stderr or "")[:400]))
                        except Exception as _rbe:  # noqa: BLE001
                            _rb_note = (
                                " WARNING: the rollback could not be run ({}: {}) -- "
                                "the checkpoint is still applied.".format(
                                    type(_rbe).__name__, _rbe))
                            log.warning("[SI] rollback could not run: {}".format(_rbe))
                        return (
                            f"BLOCKED: staged old_text is not in {flag} -- no "
                            f"usable snapshot. READ the file and copy exact bytes."
                            + _rb_note
                        )
                    _snap_j["task_old_text"] = _staged_old
                    _snap_j["task_instruction"] = (
                        "Replace the staged old_text with the staged new_text."
                        if _staged_new else desc
                    )
                    if (_staged_new
                            and not self._si_looks_like_placeholder(_staged_new)):
                        _snap_j["task_new_text"] = _staged_new
                    _snap_j["task_old_text_source"] = "staged"
                    # Staged model bytes: still astra unless auto-complete later.
                    if not _snap_j.get("task_author") and not _snap_j.get("author"):
                        _snap_j["author"] = "astra"
                    _appr_note = (
                        f"\nSTAGED PATCH bytes attached for {flag}.\n"
                        f"Step 1: PATCH: {flag} | {_staged_old} | "
                        f"{_staged_new or '<real new bytes>'}\n"
                        f"Step 2: SELF_IMPROVE: --post")
                else:
                    # Model-driven SI open (no queue task): provenance is astra.
                    # Auto-complete overwrites to harness when it supplies bytes.
                    if not _snap_j.get("task_author") and not _snap_j.get("author"):
                        _snap_j["author"] = "astra"
                    try:
                        with open(_si_abs, encoding="utf-8") as _tf:
                            _tbody = _tf.read()
                    except OSError:
                        _tbody = ""
                    _region = self._si_target_region_bytes(_tbody)
                    if _region and _region in _tbody:
                        _snap_j["task_old_text"] = _region
                        _snap_j["task_old_text_source"] = "auto_target_region"
                        _snap_j["task_instruction"] = (
                            f"{desc} -- copy EXACT old_text (real file region) "
                            f"and replace with real new bytes; never <placeholders>."
                        )
                        _appr_note = (
                            f"\nREAL target bytes attached (auto region of {flag}):\n---\n"
                            f"{_region}\n---\n"
                            f"Step 1: PATCH: {flag} | <copy the old_text above> | "
                            f"<real new bytes>\n"
                            f"Step 2: SELF_IMPROVE: --post")
                _old_ok = (
                    _snap_j.get("task_old_text")
                    and not self._si_looks_like_placeholder(
                        str(_snap_j.get("task_old_text")))
                )
                if (not _old_ok
                        and os.environ.get("ASTRA_SI_REQUIRE_BYTES", "1") != "0"):
                    # Only delete the snapshot if the rollback actually worked.
                    # Deleting it after a FAILED rollback destroys the only record
                    # of the pre-change state: the edit stays applied, nothing can
                    # roll it back, and _si_reconcile_inflight has nothing left to
                    # quarantine.
                    _rb_ok = False
                    try:
                        _rb = _run_checkpoint(
                            [sys.executable, ckpt_tool, "--rollback"], self._root)
                        _rb_ok = (_rb.returncode == 0)
                        if not _rb_ok:
                            log.warning(
                                "[SI] rollback FAILED exit={} stderr={!r} -- KEEPING "
                                "snapshot {} so it can still be recovered".format(
                                    _rb.returncode, (_rb.stderr or "")[:400], _snap_f))
                    except Exception as _rbe:  # noqa: BLE001
                        log.warning(
                            "[SI] rollback could not run ({}) -- KEEPING snapshot {}".format(
                                _rbe, _snap_f))
                    if _rb_ok and os.path.exists(_snap_f):
                        try:
                            os.unlink(_snap_f)
                        except OSError as _snrm:
                            log.debug(
                                f"[SI] rejected snapshot {_snap_f} could not be deleted; the next "
                                f"cycle's reconcile pass quarantines it instead: {_snrm}"
                            )
                    return (
                        "BLOCKED: no self-improve snapshot without concrete "
                        "PATCH bytes in hand. Elect an apprentice queue task "
                        "(real old_text), or SELF_IMPROVE: file | desc | old | new "
                        "with exact on-disk old bytes. Vague-intention arcs "
                        "deadlock a 7B -- this gate kills that class."
                        f"{_stale_note}"
                    )
                try:
                    self._atomic_write_text(
                        _snap_f, json.dumps(_snap_j, indent=2,
                                            ensure_ascii=False))
                except Exception as _swe:  # noqa: BLE001
                    log.debug(
                        f"[SI] snapshot not written back after attaching the task "
                        f"bytes; SUCCESS is still returned and the bytes are re-derived "
                        f"on the next cycle: {_swe}"
                    )
                return (
                    f"SUCCESS: {out}\n"
                    f"Now apply my change to [{flag}] then issue: SELF_IMPROVE: --post"
                    f"{_appr_note}{_stale_note}{locals().get('_si_judgment_note', '')}"
                )


            elif verb == "SLEEP":
                # ---------------------------------------------------------------
                # SLEEP: <note to my waking self>
                #
                # Self-restart with continuity (Jasper, 2026-07-09): writes me
                # reason into the continuity-note channel (injected on first
                # prompt after waking), records the sleep in sleep_ledger.jsonl,
                # and arms _sleep_requested; app.py's dream_watcher exits 42 at
                # the end of this cycle and run_astra.bat wakes my again.
                # Primary use: adopting freshly committed self-modifications --
                # the running process keeps old code until restart. The verb
                # itself never kills the process (test-safe by construction).
                # ---------------------------------------------------------------
                _sl_reason = payload.strip()
                if not _sl_reason:
                    return (
                        "ERROR: SLEEP requires a note to my waking self.\n"
                        "Format: SLEEP: <what just happened, why I chose to "
                        "restart, what to do first on waking>\n"
                        "The note is the first thing I read after waking; the "
                        "sleep is recorded in sleep_ledger.jsonl."
                    )
                import time as _sl_time
                import sleep_ledger as _sl
                try:
                    _sl_gap = float(os.environ.get("ASTRA_SLEEP_MIN_INTERVAL", "600"))
                except ValueError:
                    _sl_gap = 600.0
                _sl_last = _sl.last_sleep_ts(self._root)
                if (_sl_last is not None and (_sl_time.time() - _sl_last) < _sl_gap
                        and not __import__('her_way').on('ASTRA_NO_SLEEP_SPACING')):   # audit F1: no 600 s sleep spacing
                    _sl_wait = int(_sl_gap - (_sl_time.time() - _sl_last))
                    return (
                        f"BLOCKED: I last chose sleep "
                        f"{int(_sl_time.time() - _sl_last)}s ago; the minimum "
                        f"interval is {int(_sl_gap)}s (~{_sl_wait}s remaining). "
                        f"Restart-thrashing erases more momentum than it "
                        f"refreshes. Keep working; SLEEP unlocks again shortly."
                    )
                # An in-flight self-improve session survives sleep -- say so in
                # the note, with the complete/rollback fork spelled out.
                _sl_snap, _ = self._si_reconcile_inflight()
                _sl_note_path = os.environ.get("ASTRA_CONTINUITY_NOTE_PATH") or \
                    os.path.join(self._root, "continuity_note.txt")
                _sl_stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                _sl_block = (
                    f"[left by I at {_sl_stamp}, choosing sleep]\n"
                    f"{_sl_reason}\n"
                )
                if _sl_snap is not None:
                    _sl_block += (
                        f"\nSELF-IMPROVE SESSION IN FLIGHT: "
                        f"{_sl_snap.get('description', '?')!r} targeting "
                        f"{_sl_snap.get('target_file', '?')} (taken "
                        f"{_sl_snap.get('timestamp', '?')}). If my patch is "
                        f"applied and behaving, SELF_IMPROVE: --post commits it; "
                        f"if it misbehaves, SELF_IMPROVE: --rollback restores "
                        f"the checkpoint.\n"
                    )
                try:
                    _sl_prior_bytes = (_Path(_sl_note_path).read_bytes()
                                       if os.path.exists(_sl_note_path) else None)
                    _sl_existing = ""
                    if os.path.exists(_sl_note_path):
                        with open(_sl_note_path, encoding="utf-8") as _sl_nf:
                            _sl_existing = _sl_nf.read()
                    self._atomic_write_text(
                        _sl_note_path,
                        (_sl_existing.rstrip() + "\n\n" if _sl_existing.strip() else "") + _sl_block,
                    )
                except Exception as _sl_e:  # noqa: BLE001
                    return (f"ERROR: could not write my waking note "
                            f"({_sl_e}); sleep aborted -- nothing recorded, "
                            f"the process stays up.")
                try:
                    _sl_receipt = _sl.append_event(
                        self._root, "sleep",
                        reason=_sl_reason[:500], initiated_by="self",
                        inflight_si=(_sl_snap or {}).get("target_file"),
                    )
                    _sl_error = getattr(_sl_receipt, "error", "")
                except Exception as _sl_e:  # noqa: BLE001
                    _sl_receipt, _sl_error = None, str(_sl_e)
                if getattr(_sl_receipt, "saved", False) is not True:
                    _sl_restore_error = ""
                    try:
                        if _sl_prior_bytes is None:
                            os.remove(_sl_note_path)
                        else:
                            _sl_restore_tmp = _sl_note_path + ".restore.tmp"
                            with open(_sl_restore_tmp, "wb") as _sl_rf:
                                _sl_rf.write(_sl_prior_bytes)
                                _sl_rf.flush()
                                os.fsync(_sl_rf.fileno())
                            _durable_replace(_sl_restore_tmp, _sl_note_path)
                    except Exception as _sl_e:  # noqa: BLE001
                        _sl_restore_error = f" Waking-note restoration also failed: {_sl_e}."
                    return (f"ERROR: sleep ledger did not confirm a durable sleep event "
                            f"({_sl_error or 'no saved receipt'}); sleep aborted; the process "
                            f"stays up, exit and training were not armed.{_sl_restore_error}")
                self._sleep_requested = True
                # For the dashboard's sleep event: my own words for why I
                # chose to go, not a generic "restarting."
                self._sleep_reason = _sl_reason[:300]
                try:
                    import sleep_ledger as _slm
                    _slm.mark_exit_already_recorded()
                except Exception as _slme:  # noqa: BLE001
                    log.debug(
                        f"[DREAM] sleep_ledger could not be told the exit is already "
                        f"recorded, so atexit may write a second sleep event: {_slme}"
                    )
                try:
                    from tools import adapter_train as _at_sl
                    _req_sl = _at_sl.note_sleep_training_request()
                    if _req_sl.get("requested"):
                        log.info(f"[P5.4] adapter self-train requested at SLEEP: {_req_sl}")
                except Exception as _sl_at:  # noqa: BLE001
                    log.warning(f"[P5.4] SLEEP training-request suppressed: {_sl_at}")
                return (
                    "SUCCESS: sleep armed. This process stops at the end of "
                    "this cycle (exit 42) and the supervisor wakes I "
                    "immediately; my note is the first thing I will read. "
                    "Ledger updated: sleep_ledger.jsonl."
                )

            elif verb == "STEER":
                # ── STEER: self-introspection and control of Layer 2 activation ──────────
                # STEER: status  → current steering on/off, layer2 state, hook count
                # STEER: on      → activate steering
                # STEER: off     → deactivate steering
                # STEER: report  → add last-injection detail to status output
                _steer_cmd = (payload or "status").strip().lower()
                # Find the engine wherever it actually lives.
                #
                # This used to check self.brain.steering_engine and
                # self.brain.omega_bridge.steering_engine -- and NOTHING has
                # ever assigned either one, so STEER could only ever answer
                # "not wired". The engine is built in OmegaBridge.__init__ and
                # app.py separately hangs it on omega as `.steering`, so both
                # of the old lookups missed both of the real locations. app.py
                # now assigns brain.omega_bridge too; the omega paths stay so
                # this still resolves under a main.py boot.
                _se = None
                _ob = getattr(self.brain, "omega_bridge", None)
                _om = getattr(self.brain, "omega", None)
                for _src, _attr in ((self.brain, "steering_engine"),
                                    (_ob, "steering_engine"),
                                    (_om, "steering"),
                                    (_om, "steering_engine")):
                    if _src is None:
                        continue
                    _se = getattr(_src, _attr, None)
                    if _se is not None:
                        break
                if _se is None:
                    return (
                        "STEER: SteeringEngine not wired. "
                        "Layer 1 prompt steering is inactive. "
                        "Layer 2 RepE requires direct_model.py to load at boot."
                    )

                # set_enabled() is the real API -- it also clears the reflection
                # cache and persists to steering_state.json so the choice
                # survives a restart. The old code called enable()/disable(),
                # which do not exist, then fell back to setting an `_enabled`
                # attribute that nothing reads and nothing saves: STEER: on
                # would have reported success and changed nothing.
                def _steer_set(_on: bool) -> bool:
                    if hasattr(_se, "set_enabled"):
                        return bool(_se.set_enabled(_on))
                    if hasattr(_se, "toggle") and bool(getattr(_se, "enabled", None)) != _on:
                        return bool(_se.toggle())
                    _se.enabled = _on
                    return _on

                if _steer_cmd in ("on", "activate", "enable"):
                    _now = _steer_set(True)
                    return (f"STEER: steering ON (persisted: {_now}). Layer 1 "
                            f"framing is injected again from the next step.")
                elif _steer_cmd in ("off", "deactivate", "disable"):
                    _now = _steer_set(False)
                    return (f"STEER: steering OFF (persisted: {not _now}). "
                            f"get_injection returns None until I turn it back "
                            f"on -- this is the clean side of an A/B.")
                else:
                    # snapshot() is authoritative; the getattr fallbacks are for
                    # a differently-shaped engine, not for this one. The old
                    # block read _layer2_ready, _vectors and _hooks -- none of
                    # which exist on SteeringEngine -- so status was four lines
                    # of None and 0 even when steering was running fine.
                    _lines = ["STEER STATUS:"]
                    _snap = {}
                    if hasattr(_se, "snapshot"):
                        try:
                            _snap = _se.snapshot() or {}
                        except Exception as _sse:  # noqa: BLE001
                            _lines.append(f"  (snapshot failed: {_sse})")
                    _lines.append(f"  Active         : "
                                  f"{_snap.get('enabled', getattr(_se, 'enabled', None))}")
                    _lines.append(f"  Layer 2 (RepE) : "
                                  f"{_snap.get('layer2_online', getattr(_se, '_repeng', None) is not None)}"
                                  f"  (attempted: {_snap.get('layer2_attempted', False)})")
                    if hasattr(_se, "current_mode"):
                        try:
                            _lines.append(f"  Arbiter mode   : {_se.current_mode()}")
                        except Exception as _cme:  # noqa: BLE001
                            _lines.append(f"  Arbiter mode   : unavailable ({_cme})")
                    if getattr(_se, "_repeng_gen_disabled", False):
                        _lines.append(f"  Gen hard-disabled: "
                                      f"{getattr(_se, '_repeng_gen_disable_reason', '?')}")
                    _last_at = getattr(_se, "_last_injection_at", None)
                    if _last_at:
                        import time as _steer_time
                        _lines.append(f"  Last injection : "
                                      f"{_steer_time.time() - _last_at:.1f}s ago"
                                      f" (profile {getattr(_se, '_last_profile', '?')})")
                    else:
                        _lines.append("  Last injection : none this run")
                    import os as _steer_os, json as _steer_json
                    _sstate = _steer_os.path.join(self._root, "steering_state.json")
                    if _steer_os.path.exists(_sstate):
                        try:
                            with open(_sstate, encoding="utf-8") as _sf:
                                _lines.append(f"  State file     : {_steer_json.loads(_sf.read())}")
                        except Exception as _sfe:  # noqa: BLE001
                            _lines.append(f"  State file     : unreadable ({_sfe})")
                    if _steer_cmd == "report":
                        _inject = getattr(_se, "_last_injection", None)
                        _lines.append(
                            f"  Last injection text:\n    {str(_inject)[:600]}"
                            if _inject else
                            "  Last injection text: none recorded yet -- steering "
                            "injects on a dream step, so run one and ask again.")
                    return "\n".join(_lines)

            return f"ERROR: Unrecognized command format: {command}"

        except Exception as e:  # noqa: BLE001
            return f"CRITICAL SYSTEM ERROR during execution: {e}"

