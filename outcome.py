"""
outcome.py - Deterministic outcome labels for Astra's actions.

Omega currently learns from broad success/error strings. This module turns a raw
command result into stable labels such as FILE_PATCHED, TEST_FAILED, or NO_OUTPUT
so prompts, goal tracking, and policy rewards can reason over explicit state.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Dict, Optional


def _short(text: str, limit: int = 200) -> str:
    """Truncate summary text to keep Outcome labels compact."""
    s = str(text or "")
    return s if len(s) <= limit else s[:limit] + "…"


# ASTRA_VERDICT_SAYS_CUT (Wren, 24 Oct 2026; on unless set to 0; 0 = exactly as before). The outcome summary is the
# GROUND-TRUTH VERDICT she is told to trust over her own impression, and the LAST CLASSIFIED OUTCOME and goal-stack
# lines. _short() cut it at 200 chars with a bare "…". Live 16:48: her READ of exp_verify_sierpinski_implementation.py
# was shown whole in the action log, but the verdict ended "box_count_dimensi…", and from 16:51 she patched a typo
# that is not in the file. With the switch on a cut summary says it was cut, how much, and where the whole text is,
# and it never ends in a half line or word: the cut falls at the end of the last whole line (else word) that fits
# (cut_note.py, shared with goal_stack, her_step and exp_habits). It stays inside the
# old size (at most limit + 1 chars, as _short), because her prompts sit at the fitter's ceiling and every char
# added here would push a char of something else she sees into the trimmed middle. _short is kept (continuity.py).
def _verdict_cut_says_on() -> bool:
    return __import__("cut_note").on()


def _verdict_summary(text: str, command: str = "", limit: int = 200) -> str:
    """Whole if it fits; else whole lines up to the old size, then a plain marker (cut_note). Switch off: _short()."""
    s = str(text or "")
    if not _verdict_cut_says_on() or len(s) <= limit:
        return _short(s, limit)
    return __import__("cut_note").cut(s, limit, "action log", tail="…")


def command_verb(command: str) -> str:
    try:
        from command_model import canonicalize_verb
        c = canonicalize_verb(command)
        if c:
            return c
    except Exception:
        pass
    return (str(command or "").split(":", 1)[0].strip().upper() or "UNKNOWN")


@dataclass(frozen=True)
class Outcome:
    label: str
    success: bool
    command_verb: str
    summary: str
    step_advanced: bool = False
    flags: Dict[str, object] | None = None

    def line(self) -> str:
        flag_text = ""
        if self.flags:
            compact = ", ".join(f"{k}={v}" for k, v in sorted(self.flags.items()))
            flag_text = f" ({compact})"
        return f"{self.label}: {self.summary}{flag_text}"


def _status_receipt(text: str) -> Optional[bool]:
    """Parse executor status boundaries, never success words in payload prose.

    None means the text does not establish whether the action completed.
    This is execution status, not confirmation of an experiment's claim.
    """
    upper = str(text or "").strip().upper()
    # A status token, not the English word. "Error pattern:" is a field in a
    # continuity report; it is not the executor saying the command failed.
    if re.search(
        r"(?m)^\s*(?:\[CHECKPOINT\]\s*)?"
        r"(?:ERROR|CRITICAL|ABORTED|BLOCKED|FAILED|UNKNOWN|REJECTED|ROLLED BACK)"
        r"\s*(?::|$)",
        upper,
    ):
        return False
    if "[CHAIN HALTED" in upper or re.search(r"\[CHAIN[^\]]*FAILURE\]", upper):
        return False
    chain = re.findall(r"(?m)^\s*→\s*(SUCCESS|ERROR|CRITICAL|ABORTED|BLOCKED|FAILED)\b", upper)
    if chain:
        return all(value == "SUCCESS" for value in chain)
    tests = re.findall(r"(?m)^\s*TEST\s*→\s*(PASS|FAIL)\s*\(RC=(-?\d+)(?:,|\))", upper)
    if tests:
        return all(status == "PASS" and int(code) == 0 for status, code in tests)
    runs = re.findall(r"(?m)^\s*=== RUN [^\r\n]+?\s*(?:→|->)\s*(SUCCESS|FAIL(?:ED)?|ERROR)\s*\(RC=(-?\d+)(?:,|\))", upper)
    if runs:
        return all(status == "SUCCESS" and int(code) == 0 for status, code in runs)
    if re.search(r"(?m)^\s*\[CHECKPOINT\]\s*(?:SUCCESS[.:]|SNAPSHOT SAVED\.)", upper):
        return True
    if re.match(r"^(?:SUCCESS|PASS)(?:\s*\[[^\]\r\n]+\])?\s*[:.]", upper):
        return True
    return None


def _grep_code_first_on() -> bool:
    """ASTRA_GREP_CODE_FIRST: 1 = GREP outcomes come from whether matches were
    found. Unset or 0 = exactly the old labels. Read at call time."""
    import os  # noqa: PLC0415
    return os.environ.get("ASTRA_GREP_CODE_FIRST", "0").strip() == "1"


def _timeout_from_run_on() -> bool:
    """ASTRA_TIMEOUT_FROM_RUN (Wren, 29 Oct 2026): 1 = TIMEOUT only when a runner's
    own timeout message starts a line (behavior_guards.run_timed_out). Unset or
    0 = exactly the old word match. Read at call time."""
    import os  # noqa: PLC0415
    return os.environ.get("ASTRA_TIMEOUT_FROM_RUN", "0").strip() == "1"


_GREP_HIT = re.compile(r"^[^\s:][^\r\n]*?:\d+: ")
_GREP_HEAD = re.compile(r"^GREP /.*/ in .*: \d+ match\(es\) in \d+ file\(s\)")
_GREP_NONE = re.compile(r"^GREP /.*/ in .*: no matches")


def _grep_outcome(text: str) -> Optional[str]:
    """'matches', 'none', or None (not a plain grep result: an error, or anything else)."""
    body = str(text or "").strip()
    if body.startswith("Grep Result:"):
        body = body[len("Grep Result:"):].strip()
    if not body or body.upper().startswith("ERROR"):
        return None
    first = body.splitlines()[0]
    if _GREP_NONE.match(first):
        return "none"
    if _GREP_HEAD.match(first) or _GREP_HIT.match(first):
        return "matches"
    return None


def execution_completed(result: str) -> bool:
    """Admit only a final classified or anchored native completion receipt."""
    text = str(result or "")
    statuses = re.findall(r"(?m)^\s*\[OUTCOME\]:\s*[A-Z_]+\s*\((success|not-success);", text)
    if statuses:
        return statuses[-1] == "success"
    if "[OUTCOME]:" in text:
        return False
    return _status_receipt(text) is True


def classify_outcome(
    command: str,
    result: str,
    *,
    old_step: Optional[int] = None,
    new_step: Optional[int] = None,
) -> Outcome:
    verb = command_verb(command)
    text = str(result or "").strip()
    upper = text.upper()
    receipt = _status_receipt(text)
    succeeded = receipt is True
    step_advanced = (
        old_step is not None
        and new_step is not None
        and int(new_step) > int(old_step)
    )

    def out(label: str, success: bool, summary: str, **flags: object) -> Outcome:
        return Outcome(
            label=label,
            success=success,
            command_verb=verb,
            summary=_verdict_summary(summary, command),  # ASTRA_VERDICT_SAYS_CUT (0: _short as before)
            step_advanced=step_advanced,
            flags=flags or None,
        )

    if not text:
        return out("NO_OUTPUT", False, "Tool returned no text.")
    if upper.startswith("ABORTED BY PREFLIGHT"):
        return out("PREFLIGHT_ABORTED", False, text)
    if upper.startswith("ABORTED BY VERIFICATION"):
        return out("VERIFICATION_ABORTED", False, text)
    if verb == "GREP" and _grep_code_first_on():
        # ASTRA_GREP_CODE_FIRST: a search is judged by whether it found matches,
        # never by words ("failed", "Traceback", "timeout") inside matched lines.
        # Live 16:31: one journal line containing "failed" stamped a 224-match
        # search COMMAND_FAILED. A real tool error still fails below.
        _g = _grep_outcome(text)
        if _g == "matches":
            # FILE_READ: the label READ success and the oracle's GREP happy path use.
            return out("FILE_READ", True, text)
        if _g == "none":
            return out("GREP_NO_MATCHES", False, text)
    if upper.startswith("EXPERIMENT DOWNGRADED:"):
        return out("LIMITATION_RECORDED", True, text)
    if "NO MODULE NAMED" in upper:
        match = re.search(r"No module named\s+['\"]?([A-Za-z0-9_]+)", text)
        return out("IMPORT_FAILED", False, text, missing=(match.group(1) if match else "unknown"))
    if _timeout_from_run_on():
        # Live 28 Oct 23:17: a CONTINUITY status listing past "-> TIMEOUT"
        # events was itself graded TIMEOUT. Only a runner's own line counts.
        _timed_out = __import__("behavior_guards").run_timed_out(text)
    else:
        _timed_out = "TIMED OUT" in upper or "TIMEOUT" in upper
    if _timed_out:
        return out("TIMEOUT", False, text)
    # A crash is a Python traceback header. The word "tracebacks" inside a
    # SUCCESS explanation is the executor saying it looked and found none.
    crashed = "TRACEBACK (MOST RECENT CALL LAST)" in upper
    if crashed or receipt is False or (
        receipt is not True and (
            "TRACEBACK" in upper
            or upper.startswith("ERROR")
            or " FAILED" in upper
        )
    ):
        if verb == "TEST" or upper.startswith("TEST"):
            return out("TEST_FAILED", False, text)
        if verb in {"RUN", "PYTHON", "DEBUG", "EXPERIMENT"}:
            return out("RUNTIME_FAILED", False, text)
        return out("COMMAND_FAILED", False, text)
    if verb == "TEST" or upper.startswith("TEST"):
        return out("TEST_PASSED" if succeeded else "TEST_RESULT", succeeded, text, outcome_unknown=receipt is None)
    if verb == "CONTINUITY":
        return out("CONTINUITY_REPORTED", True, text)
    if verb in {"SEARCH", "RESEARCH"}:
        # The request-gate refusal is not literature (live 2026-08-07 22:13:
        # a refused RESEARCH was stamped LITERATURE_FOUND/success, the step
        # advanced, and the critic scored the refusal 0.70 -- refusals were
        # REWARDING the verb the gate exists to decline).
        if "WAS NOT REQUESTED" in upper or upper.startswith("BLOCKED"):
            return out("RESEARCH_NOT_REQUESTED", False, text)
        if "NO RELEVANT DATA" in upper or "NO RESULTS" in upper:
            return out("LITERATURE_NOT_FOUND", False, text)
        return out("LITERATURE_FOUND", True, text)
    # ADVICE_FOR_GROK_RUN10 §3.1: SI / checkpoint text is never an experiment.
    # Live 16:20: EXPERIMENT_RAN + "produced output -> [checkpoint] autonomy=…"
    if (
        "[CHECKPOINT]" in upper
        or "RUNNING SELF-EVAL" in upper
        or "APPRENTICE AUTO-COMPLETE" in upper
        or "PRE-MODIFY" in upper
        or "POST-MODIFY" in upper
        or "SELF_IMPROVE:" in upper
    ) and verb in {
        "SELF_IMPROVE", "PATCH", "SHADOW_MERGE", "EXPERIMENT", "WRITE", "",
    }:
        return out(
            "SELF_MOD_STATUS",
            succeeded,
            text,
        )
    if verb == "SELF_IMPROVE":
        if succeeded:
            return out("SELF_MOD_STATUS", True, text)
        if upper.startswith("ERROR") or "BLOCKED" in upper or "ROLLED" in upper:
            return out("SELF_MOD_FAILED", False, text)
        return out("SELF_MOD_STATUS", False, text)
    if verb == "EXPERIMENT" and succeeded:
        # Never stamp checkpoint/self-mod banners as EXPERIMENT_RAN.
        if (
            "[CHECKPOINT]" in upper
            or "AUTONOMY=" in upper
            or "APPRENTICE AUTO-COMPLETE" in upper
            or "RUNNING SELF-EVAL" in upper
        ):
            return out("SELF_MOD_STATUS", True, text)
        # Guard: "SUCCESS" alone would match "successfully" inside [ALREADY RAN]
        # and [OVERWRITE GUARD] messages, stamping them as EXPERIMENT_RAN and
        # corrupting _unrecorded_experiment's result_hint. Real experiment
        # success always starts "SUCCESS: EXPERIMENT '...' ran (saved as ...)".
        #
        # The summary feeds format_outcome_for_prompt -> the GROUND-TRUTH VERDICT
        # the architect is told to trust over my own impression (dream.py Run 39).
        # _short() keeps only the first ~200 chars, which for the success message
        # is ALL "ran (saved as ...)/RESULT_REF/Use RECORD" boilerplate -- the
        # actual printed output sits AFTER the first newline and was truncated
        # away. I then read a "success" verdict that showed NO output and
        # narrated 0.78-scoring runs as "produced no measurable output" (live
        # 2026-07-21 22:59-23:29), looping RESEARCH against a false premise. Lead
        # the summary with the real OUTPUT so the verdict shows what I COMPUTED
        # (or says plainly that nothing was printed). Label/success/step unchanged.
        _tail = text.split("\n", 1)
        _run_out = _tail[1].strip() if len(_tail) > 1 else ""
        # Drop system-status lines from the "produced output" lead-in
        try:
            from dream_prompts import split_measured_vs_system_output as _smv
            _meas, _sys = _smv(_run_out)
            if _meas and _meas != "(no measurable stdout)":
                _summary = f"produced output -> {_meas}"
            elif _sys and _sys != "(none)":
                _summary = (
                    "ran but MEASURED OUTPUT empty; SYSTEM STATUS only "
                    f"(do not RECORD): {_sys if _verdict_cut_says_on() else _sys[:180]}"  # ASTRA_VERDICT_SAYS_CUT: one cut, marked, by _verdict_summary
                )
            else:
                _summary = (
                    "ran but printed NOTHING measurable "
                    "(add a print of a computed value to gather evidence)."
                )
        except Exception:
            _summary = (f"produced output -> {_run_out}" if _run_out
                        else "ran but printed NOTHING measurable "
                             "(add a print of a computed value to gather evidence).")
        return out("EXPERIMENT_RAN", True, _summary)
    if verb == "READ" and succeeded:
        return out("FILE_READ", True, text)
    if verb in {"RUN", "PYTHON", "EXECUTE_TOOL"} and succeeded:
        return out("CODE_RAN", True, text)
    if verb == "DELETE" and succeeded and "ARCHIVED" in upper:
        return out("FILE_ARCHIVED", True, text)
    if verb == "RESTORE" and succeeded:
        return out("FILE_RESTORED", True, text)
    if verb == "INSTALL" and succeeded:
        return out("PACKAGE_INSTALLED", True, text)
    if verb == "WRITE" and succeeded:
        return out("FILE_WRITTEN", True, text)
    if verb == "PATCH" and succeeded:
        return out("FILE_PATCHED", True, text)
    if verb == "FORGE" and succeeded:
        return out("TOOL_FORGED", True, text)
    if verb == "CITE" and succeeded:
        return out("LITERATURE_CITED", True, text)
    if verb in {"HYPOTHESIZE", "RECORD", "CITE", "VERIFY", "DRAFT", "SYNTHESIZE"}:
        if upper.startswith("NOTE"):
            return out("PAPER_NEEDS_EVIDENCE", False, text)
        return out("PAPER_UPDATED" if succeeded else "OBSERVED", succeeded, text, outcome_unknown=receipt is None)
    if verb in {"RUN", "PYTHON", "DEBUG"} and "NO OUTPUT" in upper and succeeded:
        return out("NO_OUTPUT", True, text)
    if succeeded:
        return out("GOAL_ADVANCED" if step_advanced else "COMMAND_SUCCEEDED", True, text)
    return out("OBSERVED", False, text, outcome_unknown=receipt is None)


def unstick_on() -> bool:
    """ASTRA_OBLIGATION_UNSTICK: 1 enables the C1-loop fix (status re-checks
    are not progress, a nudge after repeated checks, stuck claims park, the
    RECORD hint names repeated metrics). Unset or 0 = exact old behaviour."""
    import os  # noqa: PLC0415
    return os.environ.get("ASTRA_OBLIGATION_UNSTICK", "0") == "1"


def unstick_v2_on() -> bool:
    """ASTRA_OBLIGATION_UNSTICK_V2: 1 (together with ASTRA_OBLIGATION_UNSTICK=1)
    turns on the v2 corrections: the re-check label reads the real dict-shaped
    history, stuck cycles are counted for the claim the arbiter shows me, and
    the status nudge names that claim's next move and logs that it was shown.
    Unset or 0 = exactly the v1 behaviour."""
    import os  # noqa: PLC0415
    return (unstick_on()
            and os.environ.get("ASTRA_OBLIGATION_UNSTICK_V2", "0") == "1")


def prior_label(item) -> str:
    """Label of one prior outcome. dream.py passes goal_stack recent_outcomes,
    which are dicts ({"label": ...}); ledger events carry "outcome". Outcome
    objects carry .label."""
    if isinstance(item, dict):
        return str(item.get("label") or item.get("outcome") or "")
    return str(getattr(item, "label", "") or "")


def format_outcome_for_prompt(outcome: Optional[Outcome]) -> str:
    if outcome is None:
        return "(no classified outcome yet)"
    status = "success" if outcome.success else "not-success"
    # ASTRA_STATUS_PLAIN_FACT neutral grade (Jasper, 23 Oct 2026 18:29 BST): only set below when the switch is on.
    if (outcome.flags or {}).get("grade") == "neutral":
        status = "neutral"
    step = "step advanced" if outcome.step_advanced else "step unchanged"
    return f"{outcome.label} ({status}; {step}): {outcome.summary}"

def classify_outcome_with_context(
    command: str,
    result: str,
    prior_outcomes: list,
    *,
    old_step: Optional[int] = None,
    new_step: Optional[int] = None,
) -> "Outcome":
    """Context-aware classify_outcome that can upgrade to CODE_BUG.

    Calls classify_outcome for the base label, then checks whether
    detect_code_bug_pattern fires across prior_outcomes + this new outcome.
    If the same Python exception class has appeared in >=2 consecutive failed
    outcomes (including this one), the label is upgraded to CODE_BUG so the
    continuity bridge and goal-stack machinery can track it as a distinct
    signal — not just a generic RUNTIME_FAILED.

    Backward-compatible: callers that don't have prior_outcomes can pass [].
    """
    base = classify_outcome(command, result, old_step=old_step, new_step=new_step)
    # ASTRA_OBLIGATION_UNSTICK (C1 loop, 2026-10-16; default 0 = exact old
    # behaviour). Live 16 Oct: 107 of ~190 research steps were CONTINUITY:
    # status, in streaks of up to 23, and every one was graded success, so the
    # critic paid the habit (expected 0.69, actual 1.00, advantage +0.31).
    # Looking once is honest; looking again when nothing has happened since
    # is not progress, so a status check straight after another status check
    # is labelled CONTINUITY_RECHECKED (not-success; step unchanged).
    # v1 read getattr(prior, "label") but the priors are goal_stack dicts, so
    # it never fired live (14:24-14:52: 11 checks, all CONTINUITY_REPORTED).
    # ASTRA_OBLIGATION_UNSTICK_V2=1 reads dicts and objects alike.
    # ASTRA_STATUS_PLAIN_FACT (Jasper, 23 Oct 2026; default 1, 0 = the
    # CONTINUITY_RECHECKED relabel above): a status check stays what it
    # reported -- "unchanged since the previous status check" -- with no
    # "This is not progress" verdict and no failed status beside it.
    import her_way as _hw_b
    if (base.label == "CONTINUITY_REPORTED" and unstick_on()
            and not _hw_b.on("ASTRA_STATUS_PLAIN_FACT")
            and prior_outcomes
            and (prior_label(prior_outcomes[-1]) if unstick_v2_on()
                 else getattr(prior_outcomes[-1], "label", "")) in
            ("CONTINUITY_REPORTED", "CONTINUITY_RECHECKED")):
        return Outcome(
            label="CONTINUITY_RECHECKED",
            success=False,
            command_verb=base.command_verb,
            summary=(_verdict_summary("Status checked again with nothing done since the "
                                      "last check; the obligation is unchanged. This is "
                                      "not progress. " + str(result or "").strip(), command)
                     if _verdict_cut_says_on() else  # ASTRA_VERDICT_SAYS_CUT: from the result, so one cut, marked
                     _short("Status checked again with nothing done since the "
                            "last check; the obligation is unchanged. This is "
                            "not progress. " + str(base.summary or ""))),
            step_advanced=False,
            flags=base.flags,
        )
    # ASTRA_STATUS_PLAIN_FACT neutral grade (Jasper, 23 Oct 2026 18:29 BST, his 22 Oct rule
    # "unchanged status checks are graded neutral"): a status check whose reply says it reads the same as
    # the previous status check is neither success nor not-success. The receipt reads "neutral"; the critic
    # leaves it ungraded through the existing reappraise.ungraded_status (ASTRA_REAPPRAISE_STATUS_GRADE).
    if (base.label == "CONTINUITY_REPORTED" and _hw_b.on("ASTRA_STATUS_PLAIN_FACT")
            and "UNCHANGED SINCE THE PREVIOUS STATUS CHECK" in str(result or "")):
        base = Outcome(
            label=base.label,
            success=False,
            command_verb=base.command_verb,
            summary=base.summary,
            step_advanced=base.step_advanced,
            flags={**(base.flags or {}), "grade": "neutral"},
        )
    window = list(prior_outcomes or []) + [base]
    bug_class = detect_code_bug_pattern(window)
    if bug_class is None:
        return base
    # Upgrade the label; keep all other fields (success=False already for fails)
    return Outcome(
        label="CODE_BUG",
        success=False,
        command_verb=base.command_verb,
        summary=f"[{bug_class} recurring] {base.summary}",
        step_advanced=base.step_advanced,
        flags={**(base.flags or {}), "bug_class": bug_class},
    )




# ---------------------------------------------------------------------------
# Code-bug pattern detector
# ---------------------------------------------------------------------------

def detect_code_bug_pattern(recent_outcomes: list) -> Optional[str]:
    """Scan the last N Outcome objects for a recurring error class.

    Returns the exception class name (e.g. 'TypeError') if the same Python
    exception class appears in >=2 consecutive RUNTIME_FAILED / COMMAND_FAILED
    / TEST_FAILED outcomes, signalling that the bug is likely in ASTRA's own
    code rather than the experiment.  Returns None otherwise.

    Args:
        recent_outcomes: list of Outcome objects (or None entries), newest last.
    """
    _EXC_RE = re.compile(r"\b([A-Z][a-zA-Z]+(?:Error|Exception))\b")
    _FAIL_LABELS = {"RUNTIME_FAILED", "COMMAND_FAILED", "TEST_FAILED"}
    consecutive_exc: list[str] = []
    for outcome in reversed(recent_outcomes or []):
        if outcome is None:
            break
        if getattr(outcome, "label", None) not in _FAIL_LABELS:
            break
        summary = getattr(outcome, "summary", "") or ""
        m = _EXC_RE.search(summary)
        if not m:
            break
        consecutive_exc.append(m.group(1))

    if len(consecutive_exc) < 2:
        return None
    # All consecutive failures have the same exception class?
    first = consecutive_exc[0]
    if all(e == first for e in consecutive_exc):
        return first
    return None
