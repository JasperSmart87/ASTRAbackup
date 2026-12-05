"""
command_model.py - Typed Architect command parsing and deterministic preflight.

The Artificer still performs the authoritative safety checks. This layer catches
formatting and planning mistakes before a command burns a dream cycle.
"""

from __future__ import annotations

import os
import json
import re
import difflib
from dataclasses import dataclass
from typing import Iterable, List, Optional
from experiment_receipts import split_record_payload, ReceiptError


KNOWN_VERBS = frozenset({
    "WRITE", "PATCH", "FORGE", "DELETE", "RESTORE", "INSTALL",
    "RUN", "PYTHON", "EXECUTE_TOOL", "MYTOOL", "GOAL",
    "CONTINUITY",
    "REFLECT", "ENSHRINE", "DISTILL", "CONCEIVE", "WHISPER", "WANT",
    "SKILL_GOAL",
    "READ", "GREP", "LINT", "DOCS", "SEARCH",
    "RESEARCH", "TEST", "VIEW", "DEBUG",
    "EXPERIMENT", "HYPOTHESIZE", "RECORD", "CITE", "VERIFY",
    "DRAFT", "SYNTHESIZE",
    # Dream-layer self-improvement verbs (handled in dream_exec.py). Without these
    # the preflight parser rejected them as "Unknown command verb" BEFORE the
    # executor could run, which silently blocked the entire autonomous SELF_IMPROVE
    # path. Found live by the engineered-B1 drill (2026-06-28).
    "SELF_IMPROVE", "PROPOSE_VERB", "PROPOSE_MODULE", "SHADOW_MERGE",
    "PROMOTE_VERB", "GENERATE_CANDIDATES", "GENERATE_SI_CANDIDATES", "APPROVE_WHITELIST",
    # Self-restart with continuity (Jasper, 2026-07-09): SLEEP writes a waking
    # note + sleep_ledger.jsonl entry, then app.py exits 42 for the supervisor.
    "SLEEP",
    # STEER: read and set my own cognitive steering. Handled in dream_exec.py
    # and listed in its _ALL_VERBS for chain splitting, but never added here --
    # so preflight rejected it as an unknown verb before the executor could
    # run, the same way it once blocked the whole SELF_IMPROVE path above.
    "STEER",
}) | frozenset(
    # ASTRA_TIMELINE_NOTEBOOK / ASTRA_TIMELINE_ASK (default 1; 0 = unknown verbs,
    # as before): NOTEBOOK writes my notebook, ASK_JASPER leaves Jasper one question.
    (("NOTEBOOK",) if os.environ.get("ASTRA_TIMELINE_NOTEBOOK", "1") != "0" else ())
    + (("ASK_JASPER",) if os.environ.get("ASTRA_TIMELINE_ASK", "1") != "0" else ())
    + (("PROCEED",) if os.environ.get("ASTRA_OPEN_TOOLS", "1") != "0"
       and os.environ.get("ASTRA_SELF_JUDGMENT", "1") != "0" else ())
    # ASTRA_SELF_MODEL (batch 20261015-1708, default 0 = unknown verb, as before)
    + (("SELF_MODEL",) if os.environ.get("ASTRA_SELF_MODEL", "0") == "1" else ())
)
SCRIPT_ALIAS_VERBS = frozenset({
    "WRITE_COMPLETE_SCRIPT",
    "WRITE_SCRIPT",
    "CREATE_SCRIPT",
    "IMPLEMENT_SCRIPT",
    "WRITE_CODE",
})
_COMMAND_START_VERBS = KNOWN_VERBS | SCRIPT_ALIAS_VERBS

# Near-miss verb synonyms. Reasoning models (DeepSeek-R1-distill, etc.) reliably
# emit the noun/British form of a verb — HYPOTHESIS for the action HYPOTHESIZE,
# SYNTHESISE for SYNTHESIZE — and the hard preflight rejected them as "Unknown
# command verb", burning the whole cycle on a one-letter miss (observed live
# 2026-07-08 with R1-distill-7B). Mapped here to their canonical KNOWN_VERBS so a
# correct intent isn't lost to spelling. Conservative on purpose: only unambiguous
# morphological/spelling variants of an existing verb, never a semantic guess.
VERB_SYNONYMS = {
    "HYPOTHESIS": "HYPOTHESIZE",
    "HYPOTHESISE": "HYPOTHESIZE",
    "HYPOTHESISED": "HYPOTHESIZE",
    "SYNTHESISE": "SYNTHESIZE",
    "SYNTHESIS": "SYNTHESIZE",
    "CITATION": "CITE",
    "EXPERIMENTATION": "EXPERIMENT",
    "VERIFICATION": "VERIFY",
}

# U4-1 (PLAN_BEYOND_AASI_2026-07-30): ONE function for both predicted and actual
# verb labels. Markdown bold ("** EXPERIMENT"), backticks, leading junk, and
# near-miss synonyms all collapse to a KNOWN_VERBS token. Without this,
# prediction_log / Mirror compare different spellings of the same verb forever
# (accuracy 0.000 on thousands of rows; `** EXPERIMENT` is the smoking gun).
_MD_NOISE_RE = re.compile(r"[*`#>\[\]()\"'~]+")  # no underscore: keeps SELF_IMPROVE / EXECUTE_TOOL
_NON_IDENT_RE = re.compile(r"[^A-Za-z0-9_]+")


def canonicalize_verb(raw: str, *, known: Optional[Iterable[str]] = None) -> str:
    """Return a canonical Architect verb token, or "" if unidentifiable.

    Steps (order is load-bearing):
      1. Take command head if `VERB: payload` form (split on first colon).
      2. Keep last line (markdown labels often sit above the real verb).
      3. Strip markdown/noise chars, collapse whitespace.
      4. Take first token, uppercase, drop non-identifier debris.
      5. Map VERB_SYNONYMS / SCRIPT_ALIAS_VERBS -> KNOWN_VERBS.
      6. If `known` given, only accept tokens in that vocabulary.

    Both sides of every predicted-vs-actual comparison MUST pass through this.
    """
    s = str(raw or "").strip()
    if not s:
        return ""
    head = s.split(":", 1)[0]
    if "\n" in head:
        head = head.rsplit("\n", 1)[-1]
    # Bracketed step tags: "Step 1 [EXPERIMENT]" / "[EXPERIMENT]"
    bracket = re.search(r"\[\s*([A-Za-z][A-Za-z0-9_]*)\s*\]", head)
    if bracket:
        head = bracket.group(1)
    head = _MD_NOISE_RE.sub(" ", head)
    head = " ".join(head.split())
    if not head:
        return ""
    # Slash compounds: FORGE/EXECUTE_TOOL -> first known piece
    if "/" in head:
        for piece in head.split("/"):
            cand = canonicalize_verb(piece, known=known)
            if cand:
                return cand
    token = head.split()[0]
    token = _NON_IDENT_RE.sub("", token).upper()
    if not token:
        return ""
    if token in VERB_SYNONYMS:
        token = VERB_SYNONYMS[token]
    if token in SCRIPT_ALIAS_VERBS:
        token = "EXPERIMENT"
    if known is not None:
        vocab = {str(v).upper() for v in known}
    else:
        vocab = set(KNOWN_VERBS)
    if token in vocab:
        return token
    if len(token) >= 5 and vocab:
        close = difflib.get_close_matches(token, list(vocab), n=1, cutoff=0.82)
        if close:
            return close[0]
    return ""


def verbs_share_enum(a: str, b: str, *, known: Optional[Iterable[str]] = None) -> bool:
    """True when both labels canonicalize into the shared known vocabulary."""
    ca = canonicalize_verb(a, known=known)
    cb = canonicalize_verb(b, known=known)
    if not ca or not cb:
        return False
    vocab = {str(v).upper() for v in (known if known is not None else KNOWN_VERBS)}
    return ca in vocab and cb in vocab



_PLACEHOLDER_RE = re.compile(
    r"(<[A-Z][A-Za-z0-9_]*\s+[^>]{0,80}>"
    r"|<[A-Z][A-Z0-9_]{1,30}>"
    r"|(?i:<[A-Za-z][^=>\n]{0,80}\s+[^=>\n]{0,100}>)"
    r"|<\.{3,}>"
    r"|(?i:<\s*(?:(?:one\s+)?(?:complete\s*,?\s*)?(?:self-contained\s+)?python\s+script|script|code|full\s+content|implementation|old\s+text|new\s+text|actual\s+python\s+script)\s*>)"
    r"|(?i:\b(?:file_path|filename|your_file|your_script|my_tool|placeholder)\b))",
)
_ANGLE_PLACEHOLDER_RE = re.compile(
    r"(<[A-Z][A-Za-z0-9_]*\s+[^>]{0,80}>"
    r"|<[A-Z][A-Z0-9_]{1,30}>"
    r"|(?i:<[A-Za-z][^=>\n]{0,80}\s+[^=>\n]{0,100}>)"
    r"|<\.{3,}>"
    r"|(?i:<\s*(?:(?:one\s+)?(?:complete\s*,?\s*)?(?:self-contained\s+)?python\s+script|script|code|full\s+content|implementation|old\s+text|new\s+text|actual\s+python\s+script)\s*>))",
)
_PATCH_OMISSION_WORDS = frozenset({
    "rest", "remainder", "remaining", "unchanged", "same", "omitted",
    "rest of file", "rest of the file", "rest of code", "rest of the code",
    "rest of content", "rest of the content", "rest of body",
    "rest of the body", "remaining file", "remaining code",
    "remaining content", "remaining body", "the rest", "the remainder",
    "the remaining content",
})
_EVIDENCE_PLACEHOLDER_RE = re.compile(
    r"(?i)\b("
    r"actual\s+(?:result|source|finding|evidence)"
    r"|latest\s+(?:experiment|research)"
    r"|source\s+or\s+finding"
    r"|what\s+the\s+evidence\s+showed"
    r")\b"
)
# Run 71 (live 2026-07-21 01:33): the 7B copied the help-text TEMPLATE back as
# its answer -- `DRAFT | claim_id | what the evidence showed | experiment` and
# `RECORD: C1 | evidence from literature search | experiment` -- and the critic
# paid the biggest advantage in the whole episode (+0.45) for it. These are the
# literal placeholder tokens from the command help; a pipe FIELD that is EXACTLY
# one of them is never real content. Field-exact match (not substring) so real
# prose that merely mentions "experiment" is untouched.
_TEMPLATE_FIELD_TOKENS = frozenset({
    "claim_id", "claim id", "cid", "new_cid",
    "what the evidence showed", "evidence from literature search",
    "grounded prose from resolved claims",
    "old_text", "new_text",
})
_CHAIN_SEPARATOR_RE = re.compile(
    r"\s*>>\s*(?=(?:" + "|".join(sorted(_COMMAND_START_VERBS)) + r")\s*(?::|\||\s))",
    re.IGNORECASE,
)
_PIPE_AS_COLON_RE = re.compile(
    r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*\|\s*(.+?)\s*$",
    re.DOTALL,
)
_SPACE_AS_COLON_RE = re.compile(
    r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s+(.+?)\s*$",
    re.DOTALL,
)

_FILE_VERBS = {"READ", "RUN", "DEBUG", "LINT", "VIEW", "DELETE"}
_FILE_FIRST_ARG_VERBS = _FILE_VERBS | {"PATCH"}
_PIPE_REQUIRED_VERBS = {"WRITE", "PATCH", "FORGE", "EXPERIMENT", "RECORD", "CITE", "DRAFT"}
# Single-argument verbs that take only a filename/identifier and must NEVER carry a
# pipe-separated payload. The 9B intermittently confuses these with EXPERIMENT's
# `name | code` shape (live 2026-06-07: `READ: foo.json | python ...` failed the
# path lookup; `READ with error handling | python ...` had the verb itself become
# unparseable). Hard-rejecting at preflight gives a clear diagnostic before the
# path resolver or verb parser produces a confusing downstream error.
_NO_PIPE_VERBS = {"READ", "VIEW", "LINT", "DEBUG", "DOCS", "TEST", "VERIFY"}


@dataclass(frozen=True)
class Command:
    raw: str
    verb: str
    payload: str
    args: List[str]


@dataclass(frozen=True)
class PreflightResult:
    ok: bool
    reason: str = ""
    replacement: Optional[str] = None
    warnings: List[str] | None = None

    def brief(self) -> str:
        bits = []
        if self.reason:
            bits.append(self.reason)
        if self.warnings:
            bits.extend(self.warnings)
        return " | ".join(bits)


_WALK_SKIP_DIRS = {".venv", "venv", ".git", "__pycache__", "paper_archive",
                   "node_modules", ".pytest_cache", "astra_memories",
                   "Backup", "astra_release"}  # stale drifted forks - never patch-target these


def parse_command(raw: str) -> Optional[Command]:
    text = str(raw or "").strip()
    if ":" not in text:
        return None
    verb, payload = text.split(":", 1)
    # U4-1: single canonicalize path (markdown, synonyms, slash compounds).
    # Falls back to uppercased head if canonicalize cannot map (preflight
    # still rejects unknown verbs).
    _canon = canonicalize_verb(verb)
    if _canon:
        verb = _canon
    else:
        verb = verb.strip()
        if "\n" in verb:
            verb = verb.rsplit("\n", 1)[-1]
        verb = verb.strip().strip("*`'\"_").strip().upper()
        if "/" in verb:
            for _piece in verb.split("/"):
                _piece = _piece.strip()
                if _piece in KNOWN_VERBS:
                    verb = _piece
                    break
    payload = payload.strip()
    # PATCH: file | old | new — cap at 2 splits so `|` inside code bodies
    # (bitwise-or, math notation like P(x|z)) never inflates the arg count.
    _maxsplit = 2 if verb == "PATCH" else 1 if verb in ('WRITE', 'FORGE', 'EXPERIMENT', 'DRAFT', 'CITE', 'DISTILL') else 999
    if verb == 'RECORD':
        claim, result, kind, reference = split_record_payload(payload)
        args = [claim, result]
        if kind or reference:
            args.append(kind)
        if reference:
            args.append(reference)
    else:
        args = [part.strip() for part in payload.split("|", _maxsplit)]
    return Command(raw=text, verb=verb, payload=payload, args=args)


def split_command_chain(raw: str) -> List[str]:
    text = str(raw or "").strip()
    if not text:
        return []
    if ">>" not in text:
        return [text]
    parts = [part.strip() for part in _CHAIN_SEPARATOR_RE.split(text) if part.strip()]
    return parts or [text]


def preflight_command(
    raw: str,
    *,
    workspace: str,
    history: Iterable[object] = (),
) -> PreflightResult:
    segments = split_command_chain(raw)
    if len(segments) > 1:
        warnings: List[str] = []
        replacements: List[str] = []
        changed = False
        for index, segment in enumerate(segments, 1):
            result = _preflight_single_command(
                segment,
                workspace=workspace,
                history=history,
            )
            if not result.ok and not result.replacement:
                reason = result.reason or result.brief()
                return PreflightResult(False, f"Step {index}: {reason}")
            if result.warnings:
                warnings.extend(f"Step {index}: {warning}" for warning in result.warnings)
            if result.replacement:
                replacements.append(result.replacement)
                changed = True
            else:
                replacements.append(segment)
        repeated = _recent_exact_repetitions(str(raw).strip(), history)
        # ASTRA_NO_PREFLIGHT_REPEAT_WARN (Jasper, 23 Oct 2026; default 1, 0 = the
        # "appears N times in recent history" warning as before): no count of
        # her repeats is added to the preflight warnings.
        import her_way as _hw_pf
        if repeated >= 2 and not _hw_pf.on("ASTRA_NO_PREFLIGHT_REPEAT_WARN"):
            warnings.append(f"This exact command chain appears {repeated} times in recent history.")
        return PreflightResult(
            True,
            replacement=(" >> ".join(replacements) if changed else None),
            warnings=warnings or None,
        )

    return _preflight_single_command(raw, workspace=workspace, history=history)


def _preflight_single_command(
    raw: str,
    *,
    workspace: str,
    history: Iterable[object] = (),
) -> PreflightResult:
    try:
        cmd = parse_command(raw)
    except ReceiptError as _rec_e:
        # ASTRA_RECORD_PARSE_SOFT (Wren, 21 Oct 2026; Jasper approved 08:38 BST): a RECORD with no '|'
        # fields raised out of preflight and crashed the whole dream cycle (live 15 Oct 10:50 and
        # 21 Oct 07:23). On: a normal preflight rejection, so the cycle ends as ABORTED BY PREFLIGHT
        # and the reason reaches her next prompt. Off (default): the old raise.
        if os.environ.get("ASTRA_RECORD_PARSE_SOFT", "0") != "1":
            raise
        return PreflightResult(False, (
            f"RECORD not run, nothing recorded: {_rec_e}. The format RECORD reads is "
            "RECORD: <claim_id> | <result> | <kind>, where <kind> is experiment, reasoning or literature "
            "(reasoning when it is left out) and an optional | <artifact_ref> can follow <kind>."))
    if cmd is None:
        replacement = _script_alias_replacement(raw)
        if replacement:
            return PreflightResult(
                True,
                replacement=replacement,
                warnings=["Normalized invented script-writing verb to EXPERIMENT:."],
            )
        replacement = _pipe_as_colon_replacement(raw)
        if replacement:
            return PreflightResult(
                True,
                replacement=replacement,
                warnings=[f"Normalized common syntax slip to '{replacement.split(':', 1)[0]}:'."],
            )
        # Bare known verb with no colon — common Gemma chain-prefix pattern, e.g.
        # "CONTINUITY >> DRAFT: ..." where "CONTINUITY" is the first segment but
        # has no colon. Normalising to "VERB: " lets the chain proceed; downstream
        # will still enforce whether that verb needs a payload.
        stripped_upper = str(raw or "").strip().upper()
        if stripped_upper in KNOWN_VERBS:
            return PreflightResult(
                True,
                replacement=f"{stripped_upper}: ",
                warnings=[
                    f"Bare '{stripped_upper}' (no colon) normalised to "
                    f"'{stripped_upper}: ' so the chain can continue."
                ],
            )
        return PreflightResult(False, "Command must use 'VERB: payload' format.")
    # Gap fix 1: SELF_IMPROVE always names a csm-root file; a PATCH reaches the root only
    # through an in-flight self-improve session. Both refused for boot-protected targets.
    if cmd.verb in ("SELF_IMPROVE", "PATCH"):
        _bp_head = str(cmd.payload or "").split("|", 1)[0].strip()
        if _bp_head and not _bp_head.startswith("--") and (
                cmd.verb == "SELF_IMPROVE" or _si_inflight_target(_bp_head)):
            _bp_why = _boot_protected_target(_bp_head)
            if _bp_why:
                return PreflightResult(False, f"{cmd.verb} refused: {_bp_why}.")
    if cmd.verb not in KNOWN_VERBS:
        # Near-miss synonym remap FIRST (HYPOTHESIS -> HYPOTHESIZE, etc.): rebuild
        # the command with the canonical verb and re-run so the real handler sees it.
        _syn = VERB_SYNONYMS.get(str(cmd.verb).strip().upper())
        if _syn:
            _raw_str = str(raw or "")
            _rest = _raw_str.split(":", 1)[1] if ":" in _raw_str else ""
            return PreflightResult(
                True,
                replacement=f"{_syn}:{_rest}",
                warnings=[f"Remapped near-miss verb '{cmd.verb}' -> '{_syn}'."],
            )
        # Typo fallback: an unknown verb within a small edit distance of a real one
        # is almost always a fat-finger (EXPERTIMENT -> EXPERIMENT). Remap the closest
        # match so a single wrong letter doesn't burn the whole cycle. Length>=5 and a
        # high cutoff keep short tokens from mis-snapping to an unintended verb.
        _vu = str(cmd.verb).strip().upper()
        if len(_vu) >= 5:
            _close = difflib.get_close_matches(_vu, list(KNOWN_VERBS), n=1, cutoff=0.82)
            if _close and _close[0] != _vu:
                _raw_str = str(raw or "")
                _rest = _raw_str.split(":", 1)[1] if ":" in _raw_str else ""
                return PreflightResult(
                    True,
                    replacement=f"{_close[0]}:{_rest}",
                    warnings=[f"Fuzzy-remapped typo verb '{cmd.verb}' -> '{_close[0]}'."],
                )
        replacement = _script_alias_replacement(raw)
        if replacement:
            return PreflightResult(
                True,
                replacement=replacement,
                warnings=["Normalized invented script-writing verb to EXPERIMENT:."],
            )
        # Missing-colon fallback: I wrote `RECORD C26 | ...` (space instead
        # of colon after the verb) AND the body contains a colon further in.
        # parse_command split on THAT colon and got a garbage verb. The
        # existing `_space_as_colon_replacement` only fires when parse_command
        # returns None (no colon anywhere) — so it can't help here. Live
        # 2026-06-09 20:50 / 20:53: two consecutive cycles burned on
        # "Unknown command verb 'RECORD C26 | EMPIRICAL DATA ... DISTINCT
        # REGIMES'" before project rotation.
        replacement = _verb_missing_colon_replacement(raw)
        if replacement:
            return PreflightResult(
                True,
                replacement=replacement,
                warnings=[
                    f"Inserted missing `:` after verb "
                    f"'{replacement.split(':', 1)[0]}'."
                ],
            )
        # Final fallback: cmd.verb looks like "KNOWN_VERB | Section: body" —
        # the pipe came immediately after the verb with no chars between, so
        # _verb_missing_colon_replacement's [^:|]+ couldn't match. Extract
        # the leading word, verify it's known, rebuild as VERB: rest.
        _leading = cmd.verb.split()[0].upper() if cmd.verb.split() else ""
        if _leading in KNOWN_VERBS:
            # Reconstruct the command from the raw text: everything after the
            # leading verb word becomes the payload, joined with the original
            # colon-split payload.
            _raw_str = str(raw or "")
            _after_verb = _raw_str[len(_leading):].lstrip()
            # _after_verb is like "| SECTION 4.2: body" or "| payload"
            # Rewrite as "VERB: | SECTION 4.2: body" so DRAFT/RECORD/etc
            # sees a proper pipe-separated structure downstream.
            _rebuilt = f"{_leading}: {_after_verb}"
            return PreflightResult(
                True,
                replacement=_rebuilt,
                warnings=[
                    f"Rebuilt '{_leading}: …' from garbled verb+pipe shape."
                ],
            )
        return PreflightResult(False, f"Unknown command verb '{cmd.verb}'.")
    if cmd.verb in ("RESEARCH", "SEARCH"):
        # Second skin (live 2026-07-08 20:59-21:24): I repeatedly WEB-SEARCHED
        # my own scripts ("How does the current implementation of the feedback
        # loop in `exp_simple_feedback_loop.py` compute entropy?") -- the answer
        # is on disk, one READ away; the web has never seen the file and can only
        # return noise (this stretch it returned segfault/ltrace pages that were
        # then confabulated into KNOWN FACTS). If the query names a .py file that
        # exists in the workspace, translate the intention to READ that file.
        for _name in re.findall(r"[A-Za-z0-9_./\\-]*[A-Za-z0-9_-]\.py\b", cmd.payload or ""):
            _rel = _name.replace("\\", "/").lstrip("./")
            if os.path.isfile(os.path.join(workspace, *_rel.split("/"))):
                _hit = _rel
            else:
                _hit = _resolve_bare_path(workspace, os.path.basename(_rel))
            if _hit:
                return PreflightResult(
                    True,
                    replacement=f"READ: {_hit}",
                    warnings=[
                        f"{cmd.verb} asked the web about the local file '{_hit}' -- "
                        "its real content is on disk, so this was translated to "
                        "READ. Web search cannot see my workspace."
                    ],
                )
    if cmd.verb == "EXPERIMENT":
        replacement = _experiment_body_replacement(cmd)
        if replacement:
            return PreflightResult(
                True,
                replacement=replacement,
                warnings=["Extracted real Python body from experiment wrapper text."],
            )
        replacement = _experiment_existing_run_replacement(cmd, workspace)
        if replacement:
            return PreflightResult(
                True,
                replacement=replacement,
                warnings=["Resolved experiment name to an existing script run."],
            )
    if _contains_placeholder(cmd):
        _ph_msg = (
            "Command still contains placeholder text; replace examples with real arguments."
        )
        # Live 19:56: apprentice banner taught PATCH with <the replacement line
        # from the instruction>; under SI noop tasks the correct move is --post.
        if str(getattr(cmd, "verb", "") or "").upper() == "PATCH":
            _ph_msg += (
                " If a SELF_IMPROVE arc is in flight and the instruction says the "
                "file is already correct (or I have no real new bytes), issue "
                "SELF_IMPROVE: --post instead of a placeholder PATCH."
            )
        return PreflightResult(False, _ph_msg)
    if _contains_evidence_placeholder(cmd):
        return PreflightResult(
            False,
            f"{cmd.verb} must contain concrete evidence text, not a placeholder.",
        )
    _tmpl_field = _has_template_field(cmd)
    if _tmpl_field is not None:
        return PreflightResult(
            False,
            (
                f"{cmd.verb} field {_tmpl_field!r} is the literal help-text "
                f"placeholder, not real content -- handing the template back "
                f"earns nothing and teaches nothing. Replace EVERY field with "
                f"real values: a real claim id (C1), the real result/prose, and "
                f"the real experiment filename (exp_*.py). No result yet? Run the "
                f"EXPERIMENT that produces the number first, then RECORD it."
            ),
        )
    if cmd.verb == "CONCEIVE" and len(cmd.payload.strip()) < 5:
        return PreflightResult(False, "CONCEIVE needs a real project topic because it resets workspace state.")
    # Live 2026-06-16 17:47: Gemma emits "DRAFT: SectionName" with no prose body.
    # Preflight aborted the cycle entirely. Instead, rescue with a minimal stub
    # so the section is at least created and the continuity obligation can close.
    # I can overwrite it with a richer DRAFT on the very next cycle.
    if cmd.verb == "DRAFT" and "|" not in cmd.payload:
        section_name = cmd.payload.strip()
        if section_name:
            stub = (
                "[Stub — needs expansion] Synthesise all recorded experimental "
                "evidence for this section into a coherent paper argument, "
                "citing experiments by name and connecting findings to the "
                "paper's theoretical framework."
            )
            return PreflightResult(
                True,
                replacement=f"DRAFT: {section_name} | {stub}",
                warnings=[
                    "DRAFT body was missing — injected a stub prose body. "
                    "Expand this section with real evidence in the next DRAFT."
                ],
            )
    if cmd.verb in {"PATCH", "EXPERIMENT", "RECORD", "CITE", "DRAFT"} and "|" not in cmd.payload:
        # Live 2026-07-31: model echoes history shape
        #   EXPERIMENT: name -> code
        # instead of pipe form. Normalize only for EXPERIMENT (body verb).
        if cmd.verb == "EXPERIMENT" and "->" in (cmd.payload or ""):
            _left, _sep, _right = cmd.payload.partition("->")
            if _left.strip() and _right.strip():
                return PreflightResult(
                    True,
                    replacement=(
                        f"EXPERIMENT: {_left.strip()} | {_right.strip()}"
                    ),
                    warnings=[
                        "Normalized EXPERIMENT `->` to `|` "
                        "(history-echo shape, not a pipe)."
                    ],
                )
        # ASTRA_EXP_NAME_ONLY_FACT (exp_preflight_fix_pkg; only "1"): a name-only EXPERIMENT that found no
        # same-named candidate and no experiment file gets one plain fact, not the pipe-count line.
        if cmd.verb == "EXPERIMENT" and os.environ.get("ASTRA_EXP_NAME_ONLY_FACT") == "1":
            try:
                import exp_name_only as _xno_f  # noqa: PLC0415
                return PreflightResult(False, _xno_f.no_code_fact(cmd.payload, workspace))
            except Exception:  # noqa: BLE001 -- the old line if the fact cannot be built
                pass
        return PreflightResult(False, f"{cmd.verb} requires pipe-separated arguments.")
    # ADVICE_FOR_GROK_RUN12 §4.1: refuse multi-experiment batch shells
    if cmd.verb == "EXPERIMENT":
        _pl = cmd.payload or ""
        _pl_l = _pl.lower()
        if "| next:" in _pl_l or "|next:" in _pl_l or " | tee " in _pl_l or "| tee " in _pl_l:
            return PreflightResult(
                False,
                "one EXPERIMENT per command; do not chain with `| next:` or "
                "`| tee`. Run the first experiment this cycle; the next cycle "
                "can run the second.",
            )
        # ADVICE_FOR_GROK_RUN16: batch all static EXPERIMENT diagnostics
        # (`; for`, undefined names, syntax) into one refusal — not one
        # bug per cycle.
        _exp_body = _pl.split("|", 1)[1].strip() if "|" in _pl else _pl
        # ASTRA_EXP_PATH_NOT_CODE (exp_preflight_fix_pkg; only "1"): a body that is a path or a run line
        # ("paper/experiments/exp_x.py") names a file to run; it is not parsed as Python here. Live
        # 29 Oct 16:28:03: the path was read as code and 'paper', 'experiments', 'exp_verify_n_2048'
        # were reported undefined.
        _xno_path = False
        if os.environ.get("ASTRA_EXP_PATH_NOT_CODE") == "1":
            try:
                import exp_name_only as _xno_p  # noqa: PLC0415
                _xno_path = _xno_p.is_run_body(_exp_body)
            except Exception:  # noqa: BLE001
                _xno_path = False
        if _exp_body and len(_exp_body) > 8 and not _xno_path:
            try:
                from dream_exec import (
                    collect_experiment_static_issues as _batch_iss,
                    format_experiment_static_batch as _batch_fmt,
                )
                _iss = _batch_iss(_exp_body)
                if _iss and "|" in _pl:   # ASTRA_EXP_AUTO_REPAIR: a mechanical slip is repaired, not refused
                    try:
                        import exp_auto_repair as _ear  # noqa: PLC0415
                        _fixed, _notes = _ear.repair(_exp_body, _batch_iss)
                        if _notes:
                            return PreflightResult(
                                True,
                                replacement="EXPERIMENT: " + _pl.split("|", 1)[0].strip() + " | " + _fixed,
                                warnings=["EXPERIMENT repaired before running: " + "; ".join(_notes)])
                    except Exception:  # noqa: BLE001 -- the refusal below stands
                        pass
                if _iss:
                    if os.environ.get("ASTRA_EXP_HELP_RELEVANT") == "1":
                        return PreflightResult(False, _batch_fmt(_iss, body=_exp_body))
                    return PreflightResult(False, _batch_fmt(_iss))
            except Exception:
                # Fallback: keep the run13 `; for` guard alone
                if re.search(r";\s*(for|while)\b", _pl):
                    return PreflightResult(
                        False,
                        "Python does not allow `for`/`while` after `;` on one line. "
                        "Use a list comprehension, e.g. "
                        "dims = [box_count_dimension(sierpinski(n)) for n in "
                        "(10000, 20000, 40000)]; print(dims)  "
                        "— or put real newlines in the EXPERIMENT body "
                        "(for-loop on its own line).",
                    )
    if cmd.verb in _NO_PIPE_VERBS and "|" in cmd.payload:
        return PreflightResult(
            False,
            (
                f"{cmd.verb} takes a single argument and does NOT accept a pipe "
                f"payload (you wrote: {cmd.payload[:80]!r}). "
                f"Use {cmd.verb}: <single-arg> with no `|`. "
                f"If I wanted to write+run code, use EXPERIMENT: name | actual Python code instead."
            ),
        )
    _placeholder_hit = _patch_has_prose_placeholder(cmd)
    if _placeholder_hit is not None:
        return PreflightResult(
            False,
            (
                f"PATCH old/new text appears to be a template placeholder "
                f"({_placeholder_hit!r}) rather than literal bytes copied from "
                f"the file. PATCH does exact-byte matching — paste the offending "
                f"line as it appears in the file (use READ first if I need to "
                f"see it). Examples of placeholders that fail: "
                f"`exact old failing line`, `fixed line`, `[corrected code]`, "
                f"`[read file first]`."
            ),
        )
    _excess_pipes = _patch_excess_pipes_count(cmd)
    if _excess_pipes is not None:
        # Run 69: a multi-pipe PATCH to a file that does NOT exist is
        # unambiguously a CREATE with the code split across pipes -- there is
        # nothing on disk to corrupt. Reconstruct the body (every field after
        # the filename, with internal pipes turned into newlines) and convert
        # to EXPERIMENT, which creates + runs + heals -- same philosophy as
        # Run 55's ghost-file PATCH->EXPERIMENT converter, extended to the
        # multi-pipe shape. A multi-pipe PATCH to an EXISTING file stays a
        # teaching abort: there it is genuinely ambiguous (could be a surgical
        # old|new) and a blind rewrite could destroy work.
        _pt = cmd.args[0].strip() if cmd.args else ""
        if (_pt and not _file_exists(workspace, _pt)
                and not _closest_workspace_file(workspace, _pt)):
            _stem = os.path.splitext(os.path.basename(
                _pt.replace("\\", "/")))[0]
            if _stem.startswith("exp_"):
                _stem = _stem[4:]
            _body = "\n".join(
                s.strip() for f in cmd.args[1:] for s in str(f).split("|")
                if s.strip())
            if _stem and _body:
                return PreflightResult(
                    True, replacement=f"EXPERIMENT: {_stem} | {_body}",
                    warnings=["Multi-pipe PATCH to a file that does not exist "
                              "-> converted to EXPERIMENT (creates AND runs; "
                              "use real newlines, not | , inside code)."])
        return PreflightResult(
            False,
            (
                f"PATCH has too many `|` separators (got {_excess_pipes}, "
                f"expected 2). PATCH uses exactly two pipes: "
                f"`PATCH: file | old_text | new_text`. Don't use `|` to separate "
                f"code lines — use real newlines inside old/new text. The "
                f"ellipsis wildcard (`...`) goes INSIDE the old-text field "
                f"(`head ... tail`), not as its own field."
            ),
        )
    if cmd.verb == "PATCH":
        # NATIVE REGISTER (Jasper, 2026-07-21): when I want to change code I
        # writes the WHOLE new body -- `PATCH: file | def f(): ...` -- which is one
        # pipe (file | body). The surgical old|new grammar rejects that ("got 1"),
        # so PATCH is unusable to a 7B that never holds the file's exact bytes.
        # Treat a one-pipe PATCH whose body is REAL code as a whole-file rewrite
        # (route to ALL), healed downstream like an EXPERIMENT body. Guarded so a
        # stub/placeholder body still falls through to the teaching abort and can
        # never clobber a file. Kill-switch: ASTRA_PATCH_WHOLEFILE=0.
        if (os.environ.get("ASTRA_PATCH_WHOLEFILE", "1") != "0"
                and len(cmd.args) == 2):
            _wf_file = cmd.args[0].strip()
            _wf_body = cmd.args[1].strip()
            if (_wf_file and _wf_body and _wf_body.upper() != "ALL"
                    and _patch_wholefile_ok(_wf_body)):
                # Resolve a bare basename to its real deeper path (e.g.
                # exp_x.py -> paper/experiments/exp_x.py) BEFORE emitting the
                # ALL rewrite -- returning early here would otherwise skip the
                # path-resolver the surgical path gets, and the rewrite would
                # fail "does not exist" on a file that lives in a subdir
                # (regression fix, live 2026-07-21 14:34).
                _wf_target = _resolve_bare_path(workspace, _wf_file) or _wf_file
                return PreflightResult(
                    True,
                    replacement=f"PATCH: {_wf_target} | ALL | {_wf_body}",
                    warnings=["One-pipe PATCH (file | body) read as a whole-file "
                              "rewrite (ALL) -- my native register: full body, "
                              "not a surgical old|new diff."])
        _patch_path_replacement = _patch_existing_path_replacement(cmd, workspace)
        if _patch_path_replacement is not None:
            return PreflightResult(
                True,
                replacement=_patch_path_replacement,
                warnings=[
                    f"PATCH target '{cmd.args[0]}' resolved to existing path "
                    f"'{_patch_path_replacement.split(':', 1)[1].split('|', 1)[0].strip()}'."
                ],
            )
        # Phantom-file guard: PATCH edits files that already exist. If the target
        # neither exists nor has any close match in the workspace, it was almost
        # certainly never written (a prior EXPERIMENT that would have created it
        # failed pre-write). Without this, a 7B loops trying to PATCH the ghost and
        # the coder verifier keeps rejecting it. Redirect to the CREATE path instead
        # of burning cycles. Only fires when there is NO close candidate, so genuine
        # name/extension slips still reach the downstream fuzzy resolver.
        if cmd.args:
            _pt = cmd.args[0]
            if (_pt and not _file_exists(workspace, _pt)
                    and not _closest_workspace_file(workspace, _pt)
                    and not _si_inflight_target(_pt)):
                _root_rel = _root_file_of(_pt) if os.environ.get("ASTRA_ROOT_PATCH_TRUE", "0") == "1" else ""
                if _root_rel:   # root_patch_msg (ASTRA_ROOT_PATCH_TRUE): her own root file, not a phantom
                    _why = cmd.args[1].strip() if len(cmd.args) > 1 and cmd.args[1].strip() else "<what is wrong>"
                    return PreflightResult(
                        False,
                        f"PATCH target '{_pt}' is one of my own root files ({_root_rel}); "
                        f"PATCH edits files in my sandbox workspace, and there is no "
                        f"sandbox copy of it. To change my own file, use: "
                        f"SELF_IMPROVE: {_root_rel} | {_why}",
                    )
                return PreflightResult(
                    False,
                    f"PATCH target '{_pt}' does not exist and has no close match — "
                    f"PATCH only edits files that already exist. It was likely never "
                    f"created (a prior EXPERIMENT may have failed before saving). To "
                    f"CREATE it, use EXPERIMENT: <name> | <full python that prints a "
                    f"result>, or WRITE: {_pt} | <full file content>.",
                )

    warnings: List[str] = []
    if cmd.verb in _FILE_FIRST_ARG_VERBS and cmd.args:
        target = cmd.args[0]
        if (target and not _file_exists(workspace, target)
                and not _si_inflight_target(target)):
            warnings.append(
                f"Target '{target}' is not present in the active workspace; "
                "the coder may still find a fuzzy match, but verify the filename."
            )

    _stale = _web_query_novelty_block(cmd, history)
    if _stale is not None and not __import__("choice_runs").on("ASTRA_GATES_LET_RUN"):  # her-choice-runs item 8
        return PreflightResult(
            False,
            f"This {cmd.verb} contains NO new concepts -- nearly every content "
            f"word ({', '.join(_stale[:8])}) already appeared in my recent web "
            f"queries. Rephrasing the same idea returns the same knowledge. "
            f"Either search ONE genuinely new concept (a concrete library "
            f"name like 'ripser' or 'gudhi', a function, a dataset), or stop "
            f"gathering and use what I have: HYPOTHESIZE a testable claim, "
            f"EXPERIMENT to produce a number, or DOCS an installed library.",
        )

    repeated = _recent_exact_repetitions(cmd.raw, history)
    if repeated >= 2 and cmd.verb in ("RESEARCH", "SEARCH"):
        # Identical web queries are deterministic: the third run returns the
        # same snippets as the first and burns the whole inference cycle
        # (live 2026-07-09 12:42-12:53: the same scholarly query re-issued
        # ~8x in 12 minutes, partly via the duplicate-hypothesis fallback).
        # Two repeats earn a warning; the third earns a prescriptive stop.
        return PreflightResult(
            False,
            f"This exact {cmd.verb} already ran {repeated} times -- the web "
            f"will return the SAME snippets again. The knowledge I sought "
            f"is already in my paper/context. Either (a) change the query "
            f"MATERIALLY (different concepts, not rephrasing), or (b) stop "
            f"gathering and use what I have: HYPOTHESIZE a testable claim "
            f"from the snippets, or EXPERIMENT to produce a number.",
        )
    if repeated >= 2 and cmd.verb == "HYPOTHESIZE":
        # 2026-07-27: same HYPOTHESIZE thrice while C29 already existed.
        # Soft warning did not stop the loop. Hard abort: RECORD or measure.
        return PreflightResult(
            False,
            f"This exact HYPOTHESIZE already appears {repeated} times. "
            f"Restating the same claim is not progress. "
            f"Required: RECORD: <claim_id> | <result from latest EXPERIMENT> | experiment "
            f"OR EXPERIMENT: <new_name> | <code that prints a new number "
            f"(e.g. compute_betti on sierpinski points)>.",
        )
    # ASTRA_NO_PREFLIGHT_REPEAT_WARN (Jasper, 23 Oct 2026; default 1, 0 = old): see above.
    import her_way as _hw_pf
    if repeated >= 2 and not _hw_pf.on("ASTRA_NO_PREFLIGHT_REPEAT_WARN"):
        warnings.append(f"This exact command appears {repeated} times in recent history.")

    return PreflightResult(True, warnings=warnings or None)


_VERB_MISSING_COLON_RE = re.compile(
    r"^\s*([A-Za-z_]+)(\s+)([^:|]+?)\s*(\||$)",
    re.DOTALL,
)


def _verb_missing_colon_replacement(raw: str) -> Optional[str]:
    """Catch `VERB rest | ...` shape where `parse_command` was fooled by a
    colon later in the body. We require:
      • leading token (the would-be verb) is a known verb
      • no colon between the verb and the first `|` (or end-of-string)
    If both hold, insert `: ` after the verb so subsequent preflight sees a
    well-formed command. Returns the rewritten command or None."""
    text = str(raw or "")
    m = _VERB_MISSING_COLON_RE.match(text)
    if not m:
        return None
    verb = m.group(1).upper()
    if verb not in KNOWN_VERBS:
        return None
    # text from end-of-verb-token onward; trim the whitespace, prepend `: `.
    rest = text[m.end(1):].lstrip()
    if not rest:
        return None
    return f"{verb}: {rest}"


def _pipe_as_colon_replacement(raw: str) -> Optional[str]:
    text = str(raw or "")
    match = _PIPE_AS_COLON_RE.match(text)
    if not match:
        match = _SPACE_AS_COLON_RE.match(text)
    if not match:
        return None
    verb = match.group(1).strip().upper()
    payload = match.group(2).strip()
    if verb not in KNOWN_VERBS:
        return None
    return f"{verb}: {payload}"


def _contains_evidence_placeholder(cmd: Command) -> bool:
    if cmd.verb not in {"RECORD", "CITE"}:
        return False
    evidence_text = ""
    if cmd.verb == "RECORD" and len(cmd.args) >= 2:
        evidence_text = cmd.args[1]
    elif cmd.verb == "CITE" and len(cmd.args) >= 2:
        evidence_text = cmd.args[1]
    else:
        evidence_text = cmd.payload
    return bool(_EVIDENCE_PLACEHOLDER_RE.search(evidence_text or ""))


def _has_template_field(cmd: Command) -> Optional[str]:
    """Return the offending field if a content command's pipe FIELD is exactly a
    help-text placeholder token (Run 71). Content verbs only; multi-field only
    (single-field DRAFT is handled by the stub-rescue below). Field-exact so
    real filenames (exp_*.py) and real prose are never flagged.
    Kill-switch: ASTRA_TEMPLATE_FIELD_GUARD=0."""
    import os as _os
    if _os.environ.get("ASTRA_TEMPLATE_FIELD_GUARD", "1") == "0":
        return None
    if cmd.verb not in {"DRAFT", "RECORD", "CITE"}:
        return None
    if "|" not in cmd.payload:
        return None
    for field in (cmd.args or []):
        f = str(field).strip().strip("<> ").lower()
        if f in _TEMPLATE_FIELD_TOKENS:
            return str(field).strip()
    return None


def json_experiment(text) -> Optional[str]:
    """ASTRA_LIFT_SKIP_HEADINGS: a FINAL COMMAND written as JSON ({"name","code"} or
    {"command":{"verb":"EXPERIMENT","name","code"}}) becomes 'EXPERIMENT: name | code'.
    Returns None for anything else; preflight still validates the result."""
    if os.environ.get("ASTRA_LIFT_SKIP_HEADINGS", "1") == "0" or not text:
        return None
    s = str(text)
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", s, re.DOTALL)
    blob = m.group(1) if m else (s.strip() if s.strip().startswith("{") else None)
    if os.environ.get("ASTRA_JSON_CMD_LENIENT", "1") != "0":
        # The lazy match stops at the first "}" -- often a brace inside the code
        # (an f-string or dict). Take the whole fenced object instead.
        mg = re.search(r"```(?:json)?\s*(\{.*\})\s*```", s, re.DOTALL)
        if mg:
            blob = mg.group(1)
    if not blob:
        return None
    try:
        data = json.loads(blob)
    except ValueError:
        # ASTRA_JSON_CMD_LENIENT (default 1): models write the code value with real
        # line breaks inside the string ("Invalid control character"); read it anyway.
        # The result is still a plain EXPERIMENT string that preflight checks in full.
        if os.environ.get("ASTRA_JSON_CMD_LENIENT", "1") == "0":
            return None
        try:
            data = json.loads(blob, strict=False)
        except ValueError:
            return None
    if isinstance(data, dict) and isinstance(data.get("command"), dict):
        data = data["command"]
    if not isinstance(data, dict):
        return None
    verb = str(data.get("verb") or "EXPERIMENT").strip().upper()
    name, code = data.get("name"), data.get("code")
    if verb != "EXPERIMENT" or not isinstance(name, str) or not isinstance(code, str) or not name.strip() or not code.strip():
        return None
    return f"EXPERIMENT: {name.strip()} | {code.strip()}"


def lift_bare_verb_command(raw: str) -> Optional[str]:
    """Rescue a command that a reasoning model buried in prose.

    Models like DeepSeek-R1-distill often reason in paragraphs and emit their
    actual move as a bare `VERB: payload` line WITHOUT the `FINAL COMMAND:` tag the
    thought-frame parser keys on — so a perfectly good `CITE: ...` or `RESEARCH:
    ...` was thrown away as FAILED_PARSE (observed live 2026-07-08). Scan every
    line for the first that starts with a known verb (or a near-miss synonym) and
    lift it. Best-effort: whatever we lift still goes through preflight, which
    validates and normalizes it. Returns None if no verb-led line exists.
    """
    if not raw:
        return None
    strict = os.environ.get("ASTRA_LIFT_SKIP_HEADINGS", "1") != "0"
    if strict:
        lifted = json_experiment(raw)
        if lifted:
            return lifted
    for line in str(raw).splitlines():
        stripped = line.strip()
        m = re.match(r"^([A-Za-z][A-Za-z0-9_]{1,30})\s*:", stripped)
        if not m:
            continue
        if strict and not stripped[m.end():].strip(" *_`-"):
            continue        # ASTRA_LIFT_SKIP_HEADINGS: "HYPOTHESIS:" alone is a section heading, not a command
        verb = m.group(1).upper()
        if verb in KNOWN_VERBS or verb in VERB_SYNONYMS or verb in SCRIPT_ALIAS_VERBS:
            _tw = __import__("tool_words")   # ASTRA_LIFT_UPPERCASE_VERB (Wren, 18 Nov 2026; off = as before)
            if not _tw.lift_verb_written_ok(m.group(1)):
                continue
            if _tw.lift_uppercase():
                __import__("logging").getLogger("COMMAND_MODEL").info("[LIFT] lifted a bare command line: %r", stripped[:120])
            return stripped
    return None


def _script_alias_replacement(raw: str) -> Optional[str]:
    text = str(raw or "").strip()
    if not text:
        return None
    alias_pattern = "|".join(re.escape(v) for v in sorted(SCRIPT_ALIAS_VERBS, key=len, reverse=True))
    match = re.match(
        rf"^\s*({alias_pattern})\s*(?::|\|)\s*(.+)$",
        text,
        re.IGNORECASE | re.DOTALL,
    )
    if not match:
        return None

    rest = match.group(2).strip()
    if not rest:
        return None

    fenced = re.search(r"```(?:python|py)?\s*\n(.*?)```", rest, re.IGNORECASE | re.DOTALL)
    if fenced:
        body = fenced.group(1).strip()
        prefix = rest[:fenced.start()].strip()
        target = prefix.splitlines()[0].strip() if prefix.splitlines() else ""
    elif "|" in rest:
        target, body = rest.split("|", 1)
        target = target.strip()
        body = body.strip()
    else:
        lines = rest.splitlines()
        target = lines[0].strip() if lines else ""
        body = "\n".join(lines[1:]).strip()

    target = target.strip().strip("\"'`[]<>").split("#", 1)[0].strip()
    if not body:
        return None

    stem = os.path.splitext(os.path.basename(target))[0] if target else "experiment"
    name = re.sub(r"[^A-Za-z0-9_]", "_", stem)[:40] or "experiment"
    return f"EXPERIMENT: {name} | {body}"


def _experiment_body_replacement(cmd: Command) -> Optional[str]:
    if len(cmd.args) < 2:
        return None
    name = cmd.args[0].strip()
    body = "|".join(cmd.args[1:]).strip()
    extracted = _extract_python_body(body)
    if not extracted or extracted == body:
        return None
    return f"EXPERIMENT: {name} | {extracted}"


def _experiment_existing_run_replacement(cmd: Command, workspace: str) -> Optional[str]:
    if cmd.verb != "EXPERIMENT" or not cmd.args:
        return None
    raw_name = cmd.args[0].strip().strip("\"'`")
    if not raw_name:
        return None

    body = "|".join(cmd.args[1:]).strip() if len(cmd.args) >= 2 else ""
    if body and not _experiment_body_is_placeholder(body):
        return None

    rel_raw = raw_name.replace("\\", "/")
    if rel_raw.startswith("astra_workspace/"):
        rel_raw = rel_raw[len("astra_workspace/"):]
    stem = os.path.splitext(os.path.basename(rel_raw))[0]
    safe_name = re.sub(r"[^A-Za-z0-9_]", "_", stem)[:40] or "experiment"
    candidates: List[str] = []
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

    for candidate in dict.fromkeys(candidates):
        if _file_exists(workspace, candidate):
            return f"EXPERIMENT: {safe_name} | {candidate}"
    return None


def _experiment_body_is_placeholder(body: str) -> bool:
    text = str(body or "").strip()
    if not text:
        return True
    if _ANGLE_PLACEHOLDER_RE.fullmatch(text):
        return True
    return bool(_PLACEHOLDER_RE.search(text) and not _looks_like_python_script(text))


def _patch_omission_placeholder(text: str) -> bool:
    raw = str(text or "").strip()
    if not raw:
        return False
    normalized = raw.replace("…", "...").strip()
    if "..." not in normalized:
        return False
    without_dots = re.sub(r"\.{3,}", " ", normalized)
    without_dots = re.sub(r"[\[\]{}()<>`'\".,:;_-]+", " ", without_dots)
    words = " ".join(without_dots.lower().split())
    return not words or words in _PATCH_OMISSION_WORDS


def _extract_python_body(body: str) -> Optional[str]:
    text = str(body or "").strip()
    if not text:
        return None

    fenced = re.search(r"```(?:python|py)?\s*\n(.*?)```", text, re.IGNORECASE | re.DOTALL)
    if fenced:
        code = fenced.group(1).strip()
        return code or None

    lines = text.splitlines()
    while lines and _ANGLE_PLACEHOLDER_RE.fullmatch(lines[0].strip()):
        lines = lines[1:]
    stripped_leading_placeholder = "\n".join(lines).strip()
    if stripped_leading_placeholder and stripped_leading_placeholder != text:
        return stripped_leading_placeholder

    for quote in ("'''", '"""'):
        if text.startswith(quote) and text.endswith(quote) and len(text) >= 6:
            inner = text[3:-3].strip()
            if _looks_like_python_script(inner):
                return inner
    return None


def _looks_like_python_script(text: str) -> bool:
    probe = str(text or "")
    return bool(re.search(r"(?m)^\s*(import|from|def|class|if __name__|print\()", probe))


_PATCH_PROSE_PLACEHOLDER_RE = re.compile(
    # Whole-field prose placeholders copied from the prompt template's parameter
    # names rather than the file. Live 2026-06-09: I sent literal `exact old
    # failing line`, `fixed line`, `[corrected code]`, `[read file first]` — none
    # of which the PATCH literal-byte matcher can find, so the cycle wastes.
    r"^\s*(?:exact\s+)?(?:old|new|failing|fixed|corrected|original)\s+"
    r"(?:text|line|code|content)\s*$",
    re.IGNORECASE,
)
_PATCH_BRACKET_WRAP_RE = re.compile(r"^\s*\[[^\[\]]{1,80}\]\s*$")


def _patch_wholefile_ok(body: str) -> bool:
    """True if a one-pipe PATCH body is REAL, non-stub code safe to treat as a
    whole-file rewrite. My native register (2026-07-21): a 7B writes the WHOLE
    new body, not a surgical old|new diff. Rejects comment-only / pass / ellipsis
    / docstring-fence / TODO stubs and template placeholders so a one-pipe PATCH
    can never clobber a file with junk."""
    b = str(body or "").strip()
    if not b:
        return False
    if _PLACEHOLDER_RE.search(b) or _ANGLE_PLACEHOLDER_RE.search(b):
        return False
    for raw in b.replace(";", "\n").splitlines():
        st = raw.strip()
        if not st or st.startswith("#"):
            continue
        if st in ("pass", "..."):
            continue
        if set(st) <= {chr(34), chr(39)}:
            continue
        if st.upper().startswith("TODO"):
            continue
        return True
    return False


def _patch_has_prose_placeholder(cmd: Command) -> Optional[str]:
    """Detect PATCH commands whose old- or new-text field is a prose template
    placeholder (`exact old failing line`, `[corrected code]`, etc.) rather than
    literal bytes copied from the file. Returns the offending text on hit,
    else None. PATCH literal-byte matching can`t find these strings and the
    cycle wastes — better to reject at preflight with a clear error."""
    if cmd.verb != "PATCH":
        return None
    # PATCH payload shape: file | old | new   (3-arg) — also accepts the
    # `file | old | ... | new` ellipsis-wildcard shape; we check parts[1:] for
    # any prose-placeholder hit.
    if len(cmd.args) < 3:
        return None
    for idx in (1, 2):  # old and new
        field = cmd.args[idx] if idx < len(cmd.args) else ""
        if not field:
            continue
        if _PATCH_PROSE_PLACEHOLDER_RE.match(field) or _PATCH_BRACKET_WRAP_RE.match(field):
            return field
    return None


def _contains_placeholder(cmd: Command) -> bool:
    if cmd.verb in {"WRITE", "FORGE", "EXPERIMENT"} and len(cmd.args) >= 2:
        head = cmd.args[0]
        body = "|".join(cmd.args[1:])
        return bool(_PLACEHOLDER_RE.search(head) or _ANGLE_PLACEHOLDER_RE.search(body))
    if cmd.verb == "PATCH" and len(cmd.args) >= 3:
        return any(
            _PLACEHOLDER_RE.search(part)
            or _patch_omission_placeholder(part)
            for part in cmd.args[:3]
        )
    # Run 34 (live 2026-07-10 19:16-19:19): five straight HYPOTHESIZE cycles
    # about preventing "placeholder text" were blocked for CONTAINING the
    # words "placeholder text", spiralling into a memory-wiping cognitive
    # reset. Prose verbs may talk ABOUT placeholders; only template shapes
    # (<angle brackets>) count against them.
    if cmd.verb in {"HYPOTHESIZE", "RECORD", "SLEEP", "WHISPER", "CONTINUITY",
                    "SYNTHESIZE", "DRAFT", "CITE", "RESEARCH", "SEARCH", "NOTEBOOK", "ASK_JASPER", "PROCEED"}:
        return bool(_ANGLE_PLACEHOLDER_RE.search(cmd.payload))
    return bool(_PLACEHOLDER_RE.search(cmd.payload))


def _closest_workspace_file(workspace: str, target: str) -> Optional[str]:
    """Return the closest existing filename to `target`, or None if nothing is
    reasonably close. Used to tell a genuine phantom (never-written) file apart
    from a mere name/extension slip the downstream fuzzy resolver can fix."""
    base = os.path.basename(str(target or "").strip().strip("\"'`").replace("\\", "/"))
    if not base:
        return None
    names: List[str] = []
    for root, dirs, files in os.walk(workspace):
        dirs[:] = [d for d in dirs if d not in _WALK_SKIP_DIRS]
        names.extend(files)
    m = difflib.get_close_matches(base, names, n=1, cutoff=0.8)
    return m[0] if m else None


def _si_inflight_target(pt: str) -> bool:
    """Run 44 (live 2026-07-12 15:18 + 15:23): the model twice typed the
    EXACT correct apprentice PATCH and this preflight killed it -- the
    phantom-file guard resolves targets only under the sandbox workspace,
    while an in-flight self-improve target lives at the csm ROOT. Same law
    as arbiter._si_inflight_patch_ok, replicated here (no astra_v4 import
    to keep this module dependency-free): a snapshot is open, its target
    exists at the root, and `pt` names that target's basename."""
    try:
        root = (os.environ.get("ASTRA_SI_SNAPSHOT_ROOT")
                or os.path.dirname(os.path.abspath(__file__)))
        snap = os.path.join(root, "tools", ".self_mod_snapshot.json")
        if not os.path.isfile(snap):
            return False
        with open(snap, "r", encoding="utf-8") as fh:
            tgt = str(json.load(fh).get("target_file", "")).strip()
        if not tgt or not os.path.isfile(
                os.path.join(root, *tgt.replace("\\", "/").split("/"))):
            return False
        head = str(pt or "").strip().strip("'\"` ").replace("\\", "/")
        return bool(head) and os.path.basename(head) == os.path.basename(tgt)
    except Exception:  # noqa: BLE001
        return False


def _root_file_of(pt: str) -> str:
    """root_patch_msg (ASTRA_ROOT_PATCH_TRUE, default 0): the forward-slash path of `pt`
    when it names an existing file at the csm ROOT (same root as _si_inflight_target),
    else ''. Relative paths only; absolute paths and '..' are never resolved."""
    try:
        clean = str(pt or "").strip().strip("\"'` ").replace("\\", "/")
        if clean.startswith("./"):
            clean = clean[2:]
        if not clean or os.path.isabs(clean) or clean.startswith("/") or ":" in clean \
                or ".." in clean.split("/"):
            return ""
        root = (os.environ.get("ASTRA_SI_SNAPSHOT_ROOT")
                or os.path.dirname(os.path.abspath(__file__)))
        return clean if os.path.isfile(os.path.join(root, *clean.split("/"))) else ""
    except Exception:  # noqa: BLE001
        return ""


def _boot_protected_target(target: str) -> str:
    """Self-edit lifecycle gap fix 1 (ASTRA_LIFECYCLE_PROTECT_BOOT, or
    ASTRA_LIFECYCLE_CHECKED_BOOT with ASTRA_SELF_EDIT_LIFECYCLE; all default 0 = '' at
    once, exactly as before). '' or why a self-edit of this csm-root target is refused,
    answered by the pinned tools/guard_pins.py (loaded by path, stdlib only; fails closed)."""
    e = os.environ.get
    if not (e("ASTRA_LIFECYCLE_PROTECT_BOOT", "0") == "1" or (
            e("ASTRA_LIFECYCLE_CHECKED_BOOT", "0") == "1" and e("ASTRA_SELF_EDIT_LIFECYCLE", "0") == "1")):
        return ""
    try:
        import importlib.util as _ilu_bp
        root = (os.environ.get("ASTRA_SI_SNAPSHOT_ROOT")
                or os.path.dirname(os.path.abspath(__file__)))
        spec = _ilu_bp.spec_from_file_location("astra_guard_pins_cm", os.path.join(root, "tools", "guard_pins.py"))
        gp = _ilu_bp.module_from_spec(spec)
        spec.loader.exec_module(gp)
        if __import__('her_way').on('ASTRA_SELF_EDIT_OPEN'):   # audit A2: boot files (A6) as before, no pin check in front
            return __import__('her_way').boot_refusal_unpinned(gp, str(target or "").strip().strip("'\"` "), root)
        return gp.boot_refusal(str(target or "").strip().strip("'\"` "), root)
    except Exception as exc:  # noqa: BLE001
        return f"boot-protection check unavailable ({type(exc).__name__}: {exc}); refusing (fail closed)"


def _file_exists(workspace: str, target: str) -> bool:
    clean = target.strip().strip("\"'`")
    clean = clean.replace("\\", "/")
    if clean.startswith("astra_workspace/"):
        clean = clean[len("astra_workspace/"):]
    if not clean or os.path.isabs(clean) or ".." in clean.replace("\\", "/").split("/"):
        return False
    if os.path.exists(os.path.join(workspace, clean)):
        return True
    if "/" in clean:
        return False
    base = os.path.basename(clean)
    for root, dirs, files in os.walk(workspace):
        dirs[:] = [d for d in dirs if d not in _WALK_SKIP_DIRS]
        if base in files:
            return True
    return False


def _resolve_bare_path(workspace: str, target: str) -> Optional[str]:
    """If `target` is a bare basename that does NOT exist at the workspace root
    but DOES exist deeper (typically `paper/experiments/<basename>`), return the
    relative path of that match. Otherwise None.

    The artificer's `_secure_path` does a simple `os.path.join(workspace, target)`
    with no walk-match, so a bare basename passed to PATCH dies with
    "file does not exist" even when the file is sitting one directory deeper.
    Live 2026-06-09: `PATCH: exp_c7_toy_attention_barcode.py | ...` resolved to
    `<ws>/exp_c7_toy_attention_barcode.py` (absent) instead of
    `<ws>/paper/experiments/exp_c7_toy_attention_barcode.py` (present). Two
    project rotations burned. We resolve the basename here at preflight and
    rewrite the command to use the real relative path.
    """
    clean = str(target or "").strip().strip("\"'`")
    clean = clean.replace("\\", "/")
    if clean.startswith("astra_workspace/"):
        clean = clean[len("astra_workspace/"):]
    if not clean or os.path.isabs(clean) or ".." in clean.split("/"):
        return None
    if "/" in clean:
        return None
    if os.path.exists(os.path.join(workspace, clean)):
        return None
    base = os.path.basename(clean)
    for root, dirs, files in os.walk(workspace):
        dirs[:] = [d for d in dirs if d not in _WALK_SKIP_DIRS]
        if base in files:
            rel = os.path.relpath(os.path.join(root, base), workspace)
            return rel.replace("\\", "/")
    return None


def _patch_existing_path_replacement(cmd: Command, workspace: str) -> Optional[str]:
    """Rewrite a PATCH command whose bare-basename target only exists deeper
    in the workspace. See _resolve_bare_path for the live failure mode."""
    if cmd.verb != "PATCH" or not cmd.args:
        return None
    raw_name = cmd.args[0]
    resolved = _resolve_bare_path(workspace, raw_name)
    if not resolved:
        return None
    rest = "|".join(cmd.args[1:])
    if rest:
        return f"PATCH: {resolved} | {rest}"
    return f"PATCH: {resolved}"


def _patch_excess_pipes_count(cmd: Command) -> Optional[int]:
    """PATCH uses exactly two `|` separators: `file | old | new`. The `...`
    ellipsis wildcard lives INSIDE the old field (`head ... tail`), not as a
    separate field, so the canonical arg count is 3. Anything >=4 is the live
    2026-06-09 failure mode: 9B using `|` as a visual line separator inside
    the new-text body. Returns the offending pipe count (= len(args)-1) on
    hit, else None."""
    if cmd.verb != "PATCH":
        return None
    # parse_command splits PATCH with maxsplit=2, so len(args) can never exceed 3
    # even when the model used | as a line separator. Count the RAW pipes by
    # rejoining the args; >2 pipes = the 2026-06-09 excess-pipe failure. (audit 2026-06-28)
    _pipe_count = "|".join(cmd.args).count("|")
    if _pipe_count <= 2:
        return None
    return _pipe_count


# Query-glue words that carry no topical content: rephrasing swaps these
# around while the CONCEPTS stay identical (live 2026-07-09 12:53-13:11,
# ~15 near-identical scholarly queries in one hour, every one dodging the
# exact-match cap by rewording).
_WEB_QUERY_GLUE = frozenset({
    "the", "and", "that", "this", "with", "from", "using", "what", "how",
    "can", "which", "into", "for", "are", "been", "have", "will", "must",
    "need", "needs", "existing", "identify", "specific", "find", "used",
    "use", "any", "adapted", "effectively", "applied", "apply", "there",
    "tools", "tool", "libraries", "library", "methods", "method", "locally",
    "compute", "computing", "measure", "measuring", "their", "these",
    "those", "them", "than", "then", "when", "where", "also", "such",
})


def _web_query_tokens(payload) -> set:
    return {t for t in re.findall(r"[a-z]+", str(payload).lower())
            if len(t) > 3 and t not in _WEB_QUERY_GLUE}


def _web_query_novelty_block(cmd, history, limit: int = 20, min_prior: int = 3):
    """Return the current query's token list when it contains NOTHING new.

    A web query whose every content concept already appeared in recent web
    queries is a rephrase: the web will teach nothing it hasn't already
    taught. Returns None (allow) when the verb isn't a web verb, when fewer
    than `min_prior` recent web queries exist (fresh topic), or when at
    least one genuinely new concept token is present."""
    if cmd.verb not in ("RESEARCH", "SEARCH"):
        return None
    prior = []
    for item in list(history)[-limit:]:
        # History entries are stored as "Step N [VERB]: <summary> -> <log>",
        # so the query is EMBEDDED mid-string, not at the start. The old
        # anchored re.match found NOTHING for the entire live life of this
        # guard -- prior stayed empty, so it never fired and rephrased-research
        # loops ran unchecked (live 2026-07-21 22:59-23:29, ~10 near-duplicate
        # RESEARCH cycles across two projects). Use re.search and stop at the
        # " -> " result separator so we read the query I issued, not the log.
        m = re.search(r"(?:RESEARCH|SEARCH)\s*:\s*(.+?)(?:\s+->|$)",
                      str(item), re.IGNORECASE | re.DOTALL)
        if m:
            prior.append(m.group(1))
    if len(prior) < min_prior:
        return None
    seen: set = set()
    for p in prior:
        seen |= _web_query_tokens(p)
    current = _web_query_tokens(cmd.payload)
    if not current:
        return None
    novel = current - seen
    # Run 62 (live 2026-07-20 22:28-22:37): I evaded the exact-repeat guard
    # AND this 100%-overlap guard by re-issuing the same query with one or two
    # words swapped ("Identify A/THE/WHAT specific measurable quantity to
    # compute using persistent homology for fractal patterns") ~8x, each
    # paying ~0.69 with near-zero advantage while the project made no
    # progress. Treat a query that reuses >= ~75% of recently-searched
    # content words as a rephrase (the web returns the same snippets). A
    # query that introduces a genuinely different concept cluster (> ~25% of
    # its words new) still passes. Requires >= min_prior recent web queries,
    # so fresh topics are never blocked.
    if len(current) >= 4 and len(novel) <= max(0, len(current) // 4):
        return sorted(current)
    return None


# ---------------------------------------------------------------------------
# Experiment-relevance gate (E-P3-21, live 2026-07-09 Run 25).
# A kind=experiment RECORD must cite an experiment that actually MEASURED
# something the claim is about. Run 25: I recorded the Betti numbers of
# RANDOM points ({0:1,1:1}) as evidence for an empathy claim, VERIFY'd it, and
# the unfalsifiable question was promoted to a core value (strength 5.76).
# Every provenance guard passed honestly -- the experiment really printed that
# number. What was missing is RELEVANCE: no gate asked whether the experiment
# is ABOUT the claim. This gate is deterministic (content-token + domain-group
# overlap, no LLM) and deliberately CONSERVATIVE: it reports a gap ONLY on ZERO
# topical overlap, and the caller DOWNGRADES to demonstration weight rather than
# hard-blocking, so a legitimate-but-differently-worded experiment is never
# stranded. Missing experiment source only makes it MORE conservative.
# ---------------------------------------------------------------------------
_RELEVANCE_GLUE = _WEB_QUERY_GLUE | frozenset({
    "result", "results", "value", "values", "output", "outputs", "number",
    "numbers", "random", "rand", "test", "tests", "data", "print", "printed",
    "numpy", "array", "arrays", "true", "false", "none", "null", "score",
    "scores", "import", "return", "self", "main", "run", "runs", "code",
    "file", "files", "python", "script", "scripts", "success", "recorded",
    "evidence", "claim", "claims", "experiment", "experiments", "example",
    "assert", "assume", "assumption", "hardcoded", "placeholder",
})

# The topology/persistence machinery is an analysis METHOD, not a subject: it
# can be applied to ANY point cloud. Run 25's confound was exactly this -- the
# empathy claim itself said "topologically manipulated narrative", so it shares
# topology-method vocabulary with a betti experiment run on RANDOM points, yet
# the experiment measured nothing about narratives or empathy. So a shared
# METHOD word does NOT establish relevance by domain-bridge; only a shared
# SUBJECT domain (or a shared literal token) does. A literal token shared by
# both sides always counts -- if the claim itself says "betti", a betti
# experiment is on-topic.
_RELEVANCE_METHOD_GROUP = frozenset({
    "topology", "topological", "topologically", "homology", "homological",
    "betti", "ripser", "gudhi", "persistence", "persistent", "simplicial",
    "manifold", "vietoris", "rips", "diagram", "diagrams", "barcode",
})

# Subject domains: members of the same group count as topical overlap even
# when they share no literal token (empathy <-> cognitive, graph <-> network).
_RELEVANCE_SUBJECT_GROUPS = (
    frozenset({"embedding", "embeddings", "semantic", "semantics", "sentence",
               "sentences", "token", "tokens", "vector", "vectors", "corpus"}),
    frozenset({"empathy", "empathic", "cognitive", "cognition", "flexibility",
               "narrative", "narratives", "psychological", "behaviour",
               "behavior", "emotion", "emotional"}),
    frozenset({"entropy", "information", "complexity", "compression",
               "kolmogorov"}),
    frozenset({"graph", "graphs", "network", "networks", "edge", "edges",
               "node", "nodes", "adjacency"}),
    frozenset({"market", "markets", "financial", "finance", "price", "prices",
               "returns", "volatility", "stock", "stocks"}),
)


def _relevance_concepts(text) -> set:
    """Content concepts of a claim or experiment: lowercased alpha tokens over
    3 chars, minus query-glue and generic experiment-mechanics words."""
    return {t for t in re.findall(r"[a-z]+", str(text).lower())
            if len(t) > 3 and t not in _RELEVANCE_GLUE}


def experiment_supports_claim(claim_text, experiment_text) -> bool:
    """False ONLY when the experiment shares no content concept AND no domain
    group with the claim -- i.e. it measured something the claim is not about.

    Returns True (allow) whenever either side has no readable concept, so the
    gate can never strand a claim it cannot read. This is the conservative
    zero-overlap rule: any single shared concept or shared domain group passes.
    """
    claim_c = _relevance_concepts(claim_text)
    exp_c = _relevance_concepts(experiment_text)
    if not claim_c or not exp_c:
        return True
    if claim_c & exp_c:
        return True
    for group in _RELEVANCE_SUBJECT_GROUPS:
        if (claim_c & group) and (exp_c & group):
            return True
    return False


def _recent_exact_repetitions(command, history, limit: int = 10) -> int:
    """Count how many of the most recent `limit` history entries contain
    `command` verbatim. Used to warn about exact-repetition loops."""
    recent = list(history)[-limit:]
    needle = str(command).strip()
    return sum(1 for item in recent if needle and needle in str(item))
