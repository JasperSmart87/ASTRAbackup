"""Native tool calls for the dream architect (ASTRA_DREAM_NATIVE_TOOLS).

The model was trained to emit tool calls; the dream loop needs one
command per cycle. This module is the whole bridge: schemas() renders
the cycle's LEGAL verbs as OpenAI tool definitions, and
calls_to_command() reconstructs the exact "VERB: a | b | c" string
(chains joined " >> ") that the existing pipeline -- preflight,
verifier, arbiter, executor -- consumes byte-identically.

Verb authority is imported from command_model, never copied.
"""
from __future__ import annotations

import json
import os
from typing import Any, Dict, List, Optional, Tuple

from command_model import KNOWN_VERBS, canonicalize_verb, split_command_chain
from experiment_receipts import escape_record_field

# param order == pipe order. (name, required, description)
_P = Tuple[str, bool, str]
_SPECS: Dict[str, List[_P]] = {
    "WRITE": [("file", True, "workspace-relative path"),
              ("content", True, "full file content")],
    "PATCH": [("file", True, "file to patch"),
              ("old", True, "exact text to replace"),
              ("new", True, "exact replacement text")],
    "FORGE": [("file", True, "astra_tools/<module>.py"),
              ("source", True, "full module source")],
    "EXECUTE_TOOL": [("script", True, "tool script path"),
                     ("args", False, "arguments")],
    "GREP": [("pattern", True, "search pattern"),
             ("glob", False, "file glob, default *.py")],
    "EXPERIMENT": [("name", True, "experiment name; append @C7 to bind a specific open claim"),
                   ("code", True, "Python source or existing relative .py path; print named metric=value measurements")],
    "RECORD": [("claim_id", True, "open claim id, e.g. C1"),
               ("result", True, "one-line real result"),
               ("kind", False, "experiment | literature | reasoning"),
               ("artifact_ref", False, "experiment RESULT_REF path or RUN_ID UUID; selects one claim-bound run")],
    "CITE": [("claim_id", True, "claim id"),
             ("source", True, "the source")],
    "DRAFT": [("section", True, "section name"),
              ("prose", True, "the prose")],
    "DISTILL": [("topic", True, "topic"),
                ("summary", True, "summary")],
    "SELF_IMPROVE": [("target", True,
                      "target file, or --post/--rollback/--status"),
                     ("description", False, "concrete bug description")],
    "GENERATE_CANDIDATES": [("target", True, "target file"),
                            ("problem", True, "problem statement"),
                            ("n", False, "candidate count")],
    "PROPOSE_VERB": [("name", True, "VERB_NAME"),
                     ("description", True, "what it does"),
                     ("sketch", True, "handler sketch")],
    "RESTORE": [("source", True, "archive source"),
                ("target", False, "restore target")],
    "NOTEBOOK": [("state", True, "trying | ruled out | done"),
             ("text", True, "what I am trying / ruled out, or n:<id> for done"),
             ("why", False, "why it is ruled out")],
    "ASK_JASPER": [("question", True, "one short clear question for Jasper, or --resolved q:<id> / --list"),
            ("blocked_on", False, "what only he can provide (library, file, access)")],
}
# everything else in KNOWN_VERBS takes a single payload
_SINGLE_DESC: Dict[str, str] = {
    "READ": "path to read (no pipe, no content)",
    "RUN": "workspace script to run",
    "PYTHON": "python code or script path",
    "VIEW": "path to view", "LINT": "path to lint",
    "DEBUG": "path to debug", "DOCS": "symbol or library",
    "TEST": "path to test", "SEARCH": "web query",
    "RESEARCH": "web query with a genuinely new concept",
    "HYPOTHESIZE": "a falsifiable claim",
    "VERIFY": "claim id to verify",
    "GOAL": "the goal text", "REFLECT": "reflection prose",
    "ENSHRINE": "the lesson", "CONCEIVE": "the topic",
    "WHISPER": "note to Jasper", "WANT": "the desire",
    "SYNTHESIZE": "connection prose",
    "SLEEP": "note to my waking self",
    "DELETE": "path to delete", "INSTALL": "package name",
    "CONTINUITY": "status", "STEER": "status | on | off | report",
}


def _spec_for(verb: str) -> List[_P]:
    if verb in _SPECS:
        return _SPECS[verb]
    desc = _SINGLE_DESC.get(verb, "the payload")
    required = verb not in ("CONTINUITY", "STEER",
                            "GENERATE_SI_CANDIDATES")
    return [("payload", required, desc)]


def schemas(allowed_verbs) -> List[dict]:
    """OpenAI tool definitions for the cycle's legal verbs only --
    schemas cost real context; the legal set is usually 6-12."""
    out = []
    seen = set()
    for raw in (allowed_verbs or []):
        verb = canonicalize_verb(str(raw or "").strip())
        if not verb or verb not in KNOWN_VERBS or verb in seen:
            continue
        seen.add(verb)
        spec = _spec_for(verb)
        props = {n: {"type": "string", "description": d}
                 for n, _req, d in spec}
        req = [n for n, r, _d in spec if r]
        out.append({"type": "function", "function": {
            "name": verb,
            "description": " | ".join(d for _n, _r, d in spec)[:120],
            "parameters": {"type": "object", "properties": props,
                           "required": req, "additionalProperties": False}}})
    return out


def _args_of(call: Any) -> Optional[Dict[str, Any]]:
    fn = getattr(call, "function", None)
    if fn is None and isinstance(call, dict):
        fn = call.get("function") or call
    raw = getattr(fn, "arguments", None) if not isinstance(fn, dict) \
        else fn.get("arguments")
    if isinstance(raw, dict):
        return raw
    try:
        d = json.loads(str(raw or "{}"))
        return d if isinstance(d, dict) else None
    except ValueError:
        return None


def _name_of(call: Any) -> str:
    fn = getattr(call, "function", None)
    if fn is None and isinstance(call, dict):
        fn = call.get("function") or call
    name = getattr(fn, "name", None) if not isinstance(fn, dict) \
        else fn.get("name")
    return str(name or "")


def calls_to_command(tool_calls) -> str:
    """Reconstruct the exact command string the pipeline speaks.

    One call -> "VERB: a | b"; several -> joined " >> " (the existing
    chain executor). Unknown names and unparseable args are skipped
    with a printed line; nothing usable -> "". A skipped call is not
    turned into a command. reconstruct() keeps the refusal text."""
    command, _reasons = reconstruct(tool_calls)
    return command


def reconstruct(tool_calls) -> Tuple[str, List[str]]:
    """Return (command, refusal reasons).

    The command is empty when every call was refused. Reasons name the
    refusal. A pipe in a non-body argument stays refused."""
    parts: List[str] = []
    reasons: List[str] = []

    def _skip(msg: str) -> None:
        reasons.append(msg)
        print(f"[TOOLS] skipped {msg}", flush=True)

    alias_map = os.environ.get("ASTRA_TOOL_VERB_ALIASES", "1") != "0"
    for call in (tool_calls or []):
        # ASTRA_TOOL_VERB_ALIASES (default on, restored 2026-10-12): a tool name passes through
        # canonicalize_verb (synonyms, script aliases, near-misses) as before 2026-10-10, with the
        # plain upper-cased name as the fallback. 0 = upper-case only.
        verb = ((canonicalize_verb(_name_of(call).strip()) if alias_map else "")
                or _name_of(call).strip().upper())
        if not verb or verb not in KNOWN_VERBS:
            _skip(f"unknown tool {_name_of(call)!r}")
            continue
        args = _args_of(call)
        if args is None:
            _skip(f"{verb}: unparseable arguments")
            continue
        spec = _spec_for(verb)
        allowed = {pname for pname, _required, _description in spec}
        if set(args) - allowed or any(not isinstance(value, str) for value in args.values()):
            _skip(f"{verb}: arguments must match its string-only schema")
            continue
        args = dict(args)
        if verb == 'RECORD' and args.get('artifact_ref') and not args.get('kind'):
            args['kind'] = 'experiment'
        vals: List[str] = []
        ok = True
        for pname, required, _d in spec:
            v = args.get(pname, "").strip()
            if not v:
                later = any(
                    args.get(name, "").strip()
                    for name, _req, _desc in spec[len(vals) + 1:]
                )
                if required:
                    ok = False
                    _skip(f"{verb}: missing required {pname!r}")
                elif later:
                    ok = False
                    _skip(f"{verb}: gap before a later argument")
                break  # only trailing optionals may be omitted
            if len(split_command_chain('READ: placeholder ' + v)) > 1:
                ok = False
                _skip(f"{verb}: argument contains a command-chain separator")
                break
            # Literal pipes in body fields are accepted by their first-split parser.
            # Other native argument slots cannot represent an extra separator safely.
            body_field = (verb in ('WRITE', 'FORGE', 'EXPERIMENT', 'DRAFT', 'CITE', 'DISTILL') and pname in ('content', 'source', 'code', 'prose', 'summary')) or (verb == 'PATCH' and pname == 'new')
            if verb != 'RECORD' and '|' in v and not body_field:
                ok = False
                _skip(f"{verb}: pipe in a non-body argument")
                break
            if verb == 'RECORD':
                if pname == 'kind' and v not in ('experiment', 'literature', 'reasoning'):
                    ok = False
                    _skip(f"{verb}: kind must be experiment, literature, or reasoning")
                    break
                v = escape_record_field(v)
            vals.append(v)
        if not ok:
            continue
        if not vals:
            parts.append(verb + (": status" if verb == "CONTINUITY"
                                 else ":"))
        else:
            parts.append(f"{verb}: " + " | ".join(vals))
    return " >> ".join(parts), reasons


def refused_tool_history(step: int, reasons: List[str]) -> Tuple[str, str]:
    """History line and action text for a cycle whose tool call was refused.

    The line carries [OUTCOME] so the next ground-truth header shows the
    refusal. The call is not executed, and the text does not send her to
    cognitive_journal.txt."""
    why = "; ".join(str(r).strip() for r in (reasons or []) if str(r).strip())[:500]
    if not why:
        why = "tool call did not match its schema"
    verb = why.split(":", 1)[0].strip().upper()
    if (
        not verb
        or not verb[0].isalpha()
        or any(ch not in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_" for ch in verb)
    ):
        verb = "TOOL"
    action = (
        "ERROR: tool call refused before it could run: "
        f"{why}. Reissue one tool call whose arguments match its schema. "
        "A vertical bar is allowed only inside a body field "
        "(code, content, source, prose, summary, or PATCH new)."
    )
    shown = f"{verb}: (refused before execution)"
    body = (
        f"{action}\n"
        "[OUTCOME]: COMMAND_FAILED (not-success; step unchanged): "
        "tool call refused before execution"
    )
    line = f"Step {step} [{verb}]: {shown} -> {body}"
    return line, action
