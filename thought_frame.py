"""
thought_frame.py - Parse Astra's Architect reasoning into a structured frame.

The dream prompt asks the Architect to think before acting. This module makes that
thinking machine-readable without requiring the model to be perfect: old
OBSERVATION/HYPOTHESIS/MOVE responses still parse, while the richer frame gives
the bridge and goal stack cleaner material to inspect.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Dict, Optional


_SECTION_NAMES = (
    "OBSERVATION",
    "HYPOTHESIS",
    "KNOWN FACTS",
    "BLOCKER",
    "CANDIDATE ACTIONS",
    "EXPECTED OUTCOME",
    "FINAL COMMAND",
    "MOVE",
    "COMMAND",
)

_SECTION_RE = re.compile(
    r"(?im)^\s*("
    + "|".join(re.escape(name) for name in _SECTION_NAMES)
    + r")\s*:\s*"
)

# ASTRA_FRAME_MD_HEADINGS (default 1; 0 = plain/bold section names only):
# live 2026-10-14 20:57:56 I wrote `### FINAL COMMAND:` with the RECORD in a
# fence; no parser saw it, my HYPOTHESIS line became the command and was
# rewritten into a name-only RECORD on the wrong claim. Markdown headings
# (## to ######, names in capitals, colon optional) now count as sections.
# A single '#' and lower-case names never do, so code comments stay code.
_MD_SECTION_RE = re.compile(
    r"(?m)^[ \t]*#{2,6}[ \t]*(?:\*\*)?[ \t]*("
    + "|".join(re.escape(name) for name in _SECTION_NAMES)
    + r")[ \t]*(?:\*\*)?[ \t]*:?[ \t]*(?=\S|$)"
)


def _md_on() -> bool:
    import os
    return os.environ.get("ASTRA_FRAME_MD_HEADINGS", "1") != "0"


def _section_matches(text: str):
    found = list(_SECTION_RE.finditer(text))
    if not _md_on():
        return found
    starts = {m.start() for m in found}
    for m in _MD_SECTION_RE.finditer(text):
        if m.start() not in starts and not any(f.start() <= m.start() < f.end() for f in found):
            found.append(m)
    return sorted(found, key=lambda m: m.start())


_COMMAND_SECTION_KEYS = {"FINAL COMMAND", "MOVE", "COMMAND"}
_FRAME_START_KEY = "OBSERVATION"
_FRAME_CONTEXT_KEYS = {
    "HYPOTHESIS",
    "KNOWN FACTS",
    "BLOCKER",
    "CANDIDATE ACTIONS",
    "EXPECTED OUTCOME",
}


@dataclass(frozen=True)
class ThoughtFrame:
    raw: str
    sections: Dict[str, str]

    @property
    def observation(self) -> str:
        return self.sections.get("OBSERVATION", "")

    @property
    def hypothesis(self) -> str:
        return self.sections.get("HYPOTHESIS", "")

    @property
    def known_facts(self) -> str:
        return self.sections.get("KNOWN FACTS", "")

    @property
    def blocker(self) -> str:
        return self.sections.get("BLOCKER", "")

    @property
    def candidate_actions(self) -> str:
        return self.sections.get("CANDIDATE ACTIONS", "")

    @property
    def expected_outcome(self) -> str:
        return self.sections.get("EXPECTED OUTCOME", "")

    @property
    def command(self) -> str:
        command = (
            self.sections.get("FINAL COMMAND")
            or self.sections.get("MOVE")
            or self.sections.get("COMMAND")
            or ""
        )
        return _trim_repeated_frame_tail(command).strip()

    def summary(self, limit: int = 500, room: int = 0) -> str:
        parts = []
        if self.observation:
            parts.append(f"Observation: {self.observation}")
        if self.hypothesis:
            parts.append(f"Hypothesis: {self.hypothesis}")
        if self.blocker:
            parts.append(f"Blocker: {self.blocker}")
        if self.expected_outcome:
            parts.append(f"Expected: {self.expected_outcome}")
        out = " | ".join(parts) or self.raw.strip()
        # ASTRA_VERDICT_SAYS_CUT (cut_both.py; 0 = out[:limit] as before): a cut keeps head and tail and says how
        # much is gone; my whole reply is in astra.log (dream.py logs it there before it is parsed into this
        # frame). room: chars the caller gives back when it is cut (dream.py drops its "..." after a marker).
        if len(out) <= limit or not __import__("cut_note").on():
            return out[:limit]
        return __import__("cut_both").fit(out, limit + room, "astra.log (my inner monologue)", "astra.log")


def _looks_like_legal_command(line: str) -> bool:
    """True if line starts with VERB: payload for a known verb."""
    s = (line or "").strip()
    if not s or s.startswith("["):
        return False
    while s.startswith("*"):
        s = s.lstrip("*").strip()
    if ":" not in s:
        return False
    head = s.split(":", 1)[0].strip().upper().replace(" ", "_")
    if "LEGAL" in head or head in {"VERB", "ONE", "MOVE", "COMMAND", "FINAL"}:
        return False
    if "[ONE" in s.upper() or "LEGAL VERB" in s.upper():
        return False
    try:
        from command_model import KNOWN_VERBS, canonicalize_verb
        v = canonicalize_verb(s) or head
        return v in KNOWN_VERBS
    except Exception:
        return head in {
            "PATCH", "SELF_IMPROVE", "EXPERIMENT", "READ", "WRITE",
            "RESEARCH", "DEBUG", "FORGE", "RECORD", "HYPOTHESIZE",
            "GENERATE_SI_CANDIDATES", "GENERATE_CANDIDATES", "CITE",
        }


def _pick_last_legal_command(raw: str) -> str:
    """Scan FINAL COMMAND tags; return last legal VERB: payload.

    Live 2026-07-30 17:04:46: template echo then real command.
    """
    text = raw or ""
    # `(?:\s*\*\*)?` before the colon: live 2026-08-07 22:22:37, the model
    # wrote `**FINAL COMMAND**: EXPERIMENT: ...` (closing bold BEFORE the
    # colon) and every parser missed it -- a complete valid monologue died as
    # "failed to output a COMMAND tag" and the cycle was wasted.
    pattern = re.compile(
        r"(?im)^\s*(?:\*\*\s*)?(?:FINAL\s+COMMAND|MOVE|COMMAND)"
        r"(?:\s*\*\*)?\s*:\s*(.*)$"
    )
    header = re.compile(
        r"(?im)^\s*\*{0,2}\s*(?:"
        + "|".join(re.escape(name) for name in _SECTION_NAMES)
        + r")\s*\*{0,2}\s*:"
    )
    tags = list(pattern.finditer(text))
    if _md_on():
        md_tag = re.compile(r"(?m)^[ \t]*#{2,6}[ \t]*(?:\*\*)?[ \t]*(?:FINAL\s+COMMAND|MOVE|COMMAND)"
                            r"[ \t]*(?:\*\*)?[ \t]*:?[ \t]*(.*)$")
        tags = sorted(tags + list(md_tag.finditer(text)), key=lambda t: t.start())

        class _Hdr:
            @staticmethod
            def match(line):
                return header.match(line) or _MD_SECTION_RE.match(line)
        header_m = _Hdr
    else:
        header_m = header
    last = ""
    for m in tags:
        body = (m.group(1) or "").strip()
        # Markdown **Final Command:** leaves a trailing * before payload.
        body = body.lstrip("*").strip()
        first = body.splitlines()[0].strip() if body else ""
        first = first.strip("*").strip()
        if _looks_like_legal_command(first):
            last = first
            continue
        found = ""
        for ln in body.splitlines()[1:8]:
            ln = ln.strip().strip("*").strip()
            if _looks_like_legal_command(ln):
                found = ln
                break
        if not found:
            # Live 2026-10-10 12:13: the tag line was empty and both verbs
            # sat in a ``` fence underneath. The first line of that fence
            # was a placeholder FORGE; the experiment was the next line.
            # Take the last legal line in the block, and do not walk into
            # the next section.
            scanned = 0
            for ln in text[m.end():].splitlines():
                if header_m.match(ln):
                    break
                scanned += 1
                if scanned > 12:
                    break
                ln = ln.strip().strip("*").strip()
                if not ln or ln.startswith("```"):
                    continue
                if _looks_like_legal_command(ln):
                    found = ln
        if found:
            last = found
    if last and __import__("os").environ.get("ASTRA_CMD_PIPED_BODY", "0").strip() == "1":
        last = _with_piped_body(text, last, header_m)
    return last


def _with_piped_body(text: str, cmd: str, header_m) -> str:
    """ASTRA_CMD_PIPED_BODY (staged 25 Oct 2026, Wren; 0 = as before): a command whose line ends at the `|`
    takes the lines under it as its body.

    Live 25 Oct 11:08:16: her FINAL COMMAND was a ```python block whose first line was
    `EXPERIMENT: verify_sierpinski_dimension_n2048 |` and whose next 12 lines were the script. The picker
    above returns one line, so the command arrived as `... |` with nothing after the pipe and dream_exec
    answered "EXPERIMENT body is empty or only placeholder text". Here the body is the lines after that
    line: inside a fence, up to the closing fence; outside one, up to the next section heading, `---`, or
    the end. Nothing is added; a line with text after its `|` is returned unchanged.
    """
    line = (cmd or "").rstrip()
    if not line.endswith("|"):
        return cmd
    idx = text.rfind(line)
    if idx < 0:
        return cmd
    nl = text.find("\n", idx)
    if nl < 0:
        return cmd
    inside = text[:idx].count("```") % 2 == 1
    body = []
    for ln in text[nl + 1:].splitlines():
        s = ln.strip()
        if s.startswith("```"):
            if inside or body:
                break
            inside = True          # a fence opening right under the command line
            continue
        if not inside and (header_m.match(ln) or s == "---"):
            break
        body.append(ln.rstrip())
    while body and not body[-1].strip():
        body.pop()
    while body and not body[0].strip():
        body.pop(0)
    if not body:
        return cmd
    return line + "\n" + "\n".join(body)


def parse_thought_frame(raw: str) -> ThoughtFrame:
    text = raw or ""
    matches = _section_matches(text)
    sections: Dict[str, str] = {}

    for index, match in enumerate(matches):
        key = match.group(1).upper()
        start = match.end()
        if key in _COMMAND_SECTION_KEYS:
            # Body until next section (or EOF). Last command key wins below.
            end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        else:
            end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        value = text[start:end].strip()
        if not value:
            continue
        # Narrative: first wins. Command sections: last wins (template echo).
        if key in _COMMAND_SECTION_KEYS:
            sections[key] = value
        elif key not in sections:
            sections[key] = value

    # Prefer last legal-verb payload among FINAL COMMAND / MOVE / COMMAND tags.
    best_cmd = _pick_last_legal_command(text)
    if best_cmd:
        sections["FINAL COMMAND"] = best_cmd

    return ThoughtFrame(raw=text, sections=sections)


def _trim_repeated_frame_tail(command: str) -> str:
    """Drop duplicated thought frames accidentally appended after a command."""
    text = command or ""
    for match in _SECTION_RE.finditer(text):
        if match.start() == 0:
            continue
        key = match.group(1).upper()
        if key != _FRAME_START_KEY:
            continue
        tail = text[match.start():]
        tail_keys = [m.group(1).upper() for m in _SECTION_RE.finditer(tail)]
        if (
            tail_keys
            and tail_keys[0] == _FRAME_START_KEY
            and any(k in _FRAME_CONTEXT_KEYS for k in tail_keys[1:])
            and any(k in _COMMAND_SECTION_KEYS for k in tail_keys[1:])
        ):
            return text[:match.start()].rstrip()
    return text


def extract_command(raw: str) -> Optional[str]:
    command = parse_thought_frame(raw).command
    return command or None


__all__ = ["ThoughtFrame", "parse_thought_frame", "extract_command", "_pick_last_legal_command", "_looks_like_legal_command"]
