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
from typing import Any, Dict, List, Optional, Tuple

from command_model import KNOWN_VERBS, canonicalize_verb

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
    "EXPERIMENT": [("name", True, "experiment name"),
                   ("code", True, "python that print()s a number")],
    "RECORD": [("claim_id", True, "open claim id, e.g. C1"),
               ("result", True, "one-line real result"),
               ("kind", False, "experiment | literature | reasoning")],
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
                           "required": req}}})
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
    with a printed line; nothing usable -> "" (the FAILED_PARSE path
    fires exactly as it would for empty prose)."""
    parts = []
    for call in (tool_calls or []):
        verb = canonicalize_verb(_name_of(call).strip())
        if not verb or verb not in KNOWN_VERBS:
            print(f"[TOOLS] skipped unknown tool {_name_of(call)!r}",
                  flush=True)
            continue
        args = _args_of(call)
        if args is None:
            print(f"[TOOLS] skipped {verb}: unparseable arguments",
                  flush=True)
            continue
        spec = _spec_for(verb)
        vals: List[str] = []
        ok = True
        for pname, required, _d in spec:
            v = str(args.get(pname, "") or "").strip()
            if not v:
                if required:
                    ok = False
                    print(f"[TOOLS] skipped {verb}: missing "
                          f"required {pname!r}", flush=True)
                break  # only trailing optionals may be omitted
            vals.append(v)
        if not ok:
            continue
        if not vals:
            parts.append(verb + (": status" if verb == "CONTINUITY"
                                 else ":"))
        else:
            parts.append(f"{verb}: " + " | ".join(vals))
    return " >> ".join(parts)
