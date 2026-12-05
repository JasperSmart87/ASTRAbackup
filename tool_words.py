"""tool_words.py -- Wren, 18 Nov 2026, from Astra's own answers (notes\\ASTRA_PLAN_ANSWERS.md).

Plain words used to put tools in front of her, or to start things, even when nobody meant it. Every function here is
behind its own switch (default off); with a switch off the caller keeps its old behaviour word for word.

  ASTRA_TOOL_WHY_LOG                 T1  one [TOOL_WHY] log line per chat turn: which rule offered which tool, on which words
  ASTRA_TOOL_MENTION_FILTER          T2  quotes, `backticks` and reported speech ("you said ...") are not read for tool words;
                                         a tool's literal name or a painting word offers it only when it is USED
                                         ("use X", "let's paint", "can you draw"), not when it is talked about
  ASTRA_CAMERA_FIRE_COMMAND_ONLY     T3  the room view runs by itself only for command wording ("look at my face", "can you see me")
  ASTRA_BODY_DECISION_COMMAND_ONLY   T3  the forced rest question only for a sentence that opens with the decision ask
  ASTRA_WEB_ASK_ANCHORED             T4  the bare word search / look up / google / browse counts only in a clear ask
  ASTRA_LIFT_UPPERCASE_VERB          T6  command_model.lift_bare_verb_command lifts a "VERB:" line only when the verb is written in capitals
"""
from __future__ import annotations

import os
import re
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

_ON = ("1", "on", "yes", "true")


def _flag(name: str) -> bool:
    return os.environ.get(name, "0").strip().lower() in _ON


def why_log_on() -> bool: return _flag("ASTRA_TOOL_WHY_LOG")
def mention_filter_on() -> bool: return _flag("ASTRA_TOOL_MENTION_FILTER")
def camera_cmd_only() -> bool: return _flag("ASTRA_CAMERA_FIRE_COMMAND_ONLY")
def body_decision_cmd_only() -> bool: return _flag("ASTRA_BODY_DECISION_COMMAND_ONLY")
def web_anchored() -> bool: return _flag("ASTRA_WEB_ASK_ANCHORED")
def lift_uppercase() -> bool: return _flag("ASTRA_LIFT_UPPERCASE_VERB")


# ---------------------------------------------------------------- T2: mention versus use
_REPORT = re.compile(
    r"\b(?:you|astra|she|he|they|i|we|jasper|wren|someone|people)\s+(?:(?:had|have|just|also|once|already)\s+)?"
    r"(?:said|told|called|wrote|mentioned|asked|replied|answered|described|quoted|named|typed|put\s+it)\b", re.I)
_USE_SPAN = re.compile(
    r"\b((?:use|using|call|calling|run|running|try|trying|load|open|select|pick)\s+(?:the\s+|your\s+|my\s+|a\s+)?)"
    r"[`\"\u201c']?([A-Za-z_][\w.\-]*)[`\"\u201d']?", re.I)
_BACKTICK = re.compile(r"`[^`\n]{1,200}`")
_QUOTED = re.compile(r"\"[^\"\n]{1,300}\"|\u201c[^\u201d\n]{1,300}\u201d")
_SENT_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+")

LITERAL_NAMES = ("body_choice", "look_at_myself", "my_feelings_about", "probe_myself", "read_activity_history",
                 "use_my_tool", "astra_tools")
_LITERAL = re.compile(r"\b(" + "|".join(LITERAL_NAMES) + r")\b", re.I)
_PAINT_WORDS = re.compile(r"\b(?:art|artwork|painting|paintings|paint|painted|canvas|picture|drawing|sketch|easel|brush)\b", re.I)
_PAINT_USE = re.compile(
    r"\b(?:let['\u2019]?s|let\s+us|shall\s+we|i(?:['\u2019]ll|\s+will|\s+want\s+to|\s+would\s+like\s+to|['\u2019]d\s+like\s+to|"
    r"\s+wanna|\s+am\s+going\s+to|['\u2019]m\s+going\s+to)|(?:can|could|would|will)\s+you|please|go\s+ahead\s+and|"
    r"time\s+to|you\s+can|you\s+could|do\s+a|make\s+a)\s+(?:\w+\s+){0,2}?(?:paint|draw|sketch|brush|doodle|"
    r"open\s+(?:a|the|your)\s+canvas|start\s+(?:a|the|another)\s+(?:painting|canvas|drawing|sketch)|"
    r"(?:a\s+)?(?:new\s+)?(?:painting|drawing|sketch))\b"
    r"|\b(?:create|make|start|begin|open|do|draw|paint|finish|continue)\s+(?:\w+\s+){0,6}?(?:painting|drawing|canvas|sketch|picture|artwork)\b"
    r"|\b(?:do|would)\s+you\s+(?:want|like)\s+to\s+(?:paint|draw|sketch)\b|\bwhat\s+(?:do|would)\s+you\s+(?:want|like)\s+to\s+(?:paint|draw)\b"
    r"|\b(?:use|using)\s+(?:the\s+|your\s+)?(?:paint|brush)\b"
    r"|\b(?:can|could|would|will)\s+you\s+(?:\w+\s+){0,2}?(?:see|look\s+at|view|show|read)\s+(?:\w+\s+){0,3}?(?:painting|picture|canvas|drawing|artwork|art)\b"
    r"|(?:^|[.!?;]\s*)\s*(?:look\s+at|read|check|inspect|continue|restore|show|view)\s+[^.!?]{0,60}?\b(?:paint|canvas|painting|picture|drawing|easel)\b"
    r"|(?:^|[.!?;]\s*)\s*(?:paint|draw|sketch|open\s+(?:a|the)\s+canvas|save\s+(?:the\s+|your\s+)?(?:\w+\s+){0,2}?(?:canvas|painting|picture|drawing)|"
    r"look\s+at\s+(?:the\s+|your\s+)?(?:canvas|painting))\b", re.I)


def _canvas_open() -> bool:
    try:
        import brush_state  # noqa: PLC0415
        return bool(brush_state.is_open())
    except Exception:  # noqa: BLE001
        return False


def intent_text(text: Any) -> str:
    """The text the tool-word matchers should read. Removed: the rest of a sentence after reported speech
    ("you said ...", "I told you ..."), `backtick` spans and "quoted" spans -- except a span right after a use verb
    ("use `echo_tool`", "run the 'x'"), which is kept as plain words. Triple-fenced code blocks are left alone."""
    raw = str(text or "")
    if not raw:
        return ""
    parts: List[str] = []
    for chunk in re.split(r"(```.*?```)", raw, flags=re.S):
        if chunk.startswith("```"):
            parts.append(chunk)
            continue
        out: List[str] = []
        for sent in _SENT_SPLIT.split(chunk):
            m = _REPORT.search(sent)
            if m:
                sent = sent[:m.start()]
            out.append(sent)
        c = " ".join(s for s in out if s.strip())
        c = _USE_SPAN.sub(lambda m: (m.group(1) + m.group(2).strip("`\"\u201c\u201d'")) if re.search("[`\"\u201c\u201d']", m.group(0)) else m.group(0), c)
        c = _BACKTICK.sub(" ", c)
        c = _QUOTED.sub(" ", c)
        parts.append(re.sub(r"[ \t]+", " ", c))
    return " ".join(p for p in parts if p.strip()).strip()


def _neutralise_literals(t: str) -> str:
    """A literal tool name is kept only right after a use verb (use/call/run/try/load/open/select/pick)."""
    def one(m: "re.Match[str]") -> str:
        before = t[max(0, m.start() - 24):m.start()]
        if re.search(r"\b(?:use|using|call|calling|run|running|try|trying|load|open|select|pick)\s+(?:the\s+|your\s+|my\s+|a\s+)?$", before, re.I):
            return m.group(0)
        return "that tool"
    return _LITERAL.sub(one, t)


def _neutralise_paint(t: str, canvas_open: Optional[bool] = None) -> str:
    """Painting words offer the paint tool only when a canvas is open or the wording is a use (a plan or a request)."""
    if not _PAINT_WORDS.search(t):
        return t
    # Image-generator wording is not a paint request, even if it says "picture".
    if making_images(t) and not _PAINT_USE.search(t):
        return _PAINT_WORDS.sub("that", t)
    if _PAINT_USE.search(t):
        return t
    if (_canvas_open() if canvas_open is None else canvas_open):
        return t
    return _PAINT_WORDS.sub("that", t)


_IMAGE_GEN_USE = re.compile(
    r"\b(?:generate(?:[- ]an?)?(?:[- ]me)?[- ](?:an?[- ])?(?:image|picture)s?"
    r"|image[- ]generator|GENERATE_IMAGE|text[- ]to[- ]image|txt2img"
    r"|(?:make|create)\s+(?:me\s+)?(?:an?\s+)?(?:image|picture)s?)\b",
    re.I,
)


def making_images(text: Any) -> bool:
    """True when the wording asks for the image generator, not the brush/canvas."""
    return bool(_IMAGE_GEN_USE.search(str(text or "")))


def mention_free(text: Any, canvas_open: Optional[bool] = None) -> str:
    """intent_text plus the literal-name and painting-word rules. This is what requested_tool_names reads with T2 on."""
    return _neutralise_paint(_neutralise_literals(intent_text(text)), canvas_open)


# ---------------------------------------------------------------- T3 / T4: command wording
_CMD_PRE = (r"(?:^|[.!?;:]\s*|\bplease\s+|\b(?:can|could|would|will)\s+you\s+|\bgo\s+ahead\s+and\s+|\bnow\s+|\bthen\s+|\bjust\s+|"
            r"\bi\s+(?:want|need|would\s+like)\s+you\s+to\s+)")
_CAMERA_CMD = re.compile(
    _CMD_PRE + r"(?:take\s+a\s+)?(?:look(?:\s+at|\s+through)?|see|inspect|describe|use|check)\b"
    r"|\b(?:can|could|do|are\s+you\s+able\s+to)\s+you\s+see\b|\bwhat\s+(?:can|do)\s+you\s+see\b|\bwhere\s+are\s+you\b.{0,40}\bsee\b", re.I)
_WEB_WORD = r"(?:search|look\s+up|look\s+it\s+up|google|browse)"
_WEB_CMD = re.compile(_CMD_PRE + r"(?:run\s+a\s+|do\s+a\s+|make\s+a\s+)?" + _WEB_WORD + r"\b|\b(?:run|do|make)\s+a\s+search\b", re.I)


def camera_fire_ok(text: Any) -> bool:
    """T3: with the switch off, True (the old behaviour). On: the room view runs by itself only for a command or a direct
    'can you see' question; 'what do you think happens when you look at me' only offers it."""
    if not camera_cmd_only():
        return True
    t = intent_text(text) if mention_filter_on() else str(text or "")
    return bool(_CAMERA_CMD.search(t))


def body_decision_ok(pattern: "re.Pattern[str]", text: Any) -> bool:
    """T3: the forced rest question. Off: pattern.search(text). On: a SENTENCE must open with the ask
    ('Decide whether to rest', 'Please decide ...', 'Can you decide ...'), not carry it mid-sentence or inside quotes."""
    s = str(text or "")
    if not body_decision_cmd_only():
        return bool(pattern.search(s))
    lead = re.compile(r"^\s*(?:(?:please|now|then|and|so|ok(?:ay)?)[,\s]+)*(?:(?:can|could|would|will)\s+you\s+)?"
                      r"(?:decide|choose)\b[^.!?;]{0,80}?\brest\b", re.I)
    for sent in _SENT_SPLIT.split(intent_text(s)):
        for clause in re.split(r"(?:,\s*then\s+|\band\s+then\s+|\bthen\s+|;\s*)", sent):
            if lead.match(clause):
                return True
    return False


def web_word_ok(text: Any) -> bool:
    """T4: replaces `re.search(r'\\b(?:search|look up|look it up|google|browse)\\b', text)`. Off: that exact test. On: the word
    must sit in an ask (sentence start, please, can you ..., run a search)."""
    s = str(text or "")
    if not web_anchored():
        return bool(re.search(r"\b" + _WEB_WORD + r"\b", s, re.I))
    t = intent_text(s) if mention_filter_on() else s
    return bool(_WEB_CMD.search(t))


# ---------------------------------------------------------------- T6
_VERB_HEAD = re.compile(r"^([A-Za-z][A-Za-z0-9_]{1,30})\s*:")


def lift_verb_written_ok(verb_as_written: str) -> bool:
    """T6: off, any case is lifted (as before). On: only a verb written in capitals ('TEST:', 'SELF_IMPROVE:'), so a prose
    line such as 'Test: this works because...' is not turned into a command."""
    if not lift_uppercase():
        return True
    return verb_as_written == verb_as_written.upper()


# ---------------------------------------------------------------- T1: why was it offered
_WHY_RULES: Tuple[Tuple[str, "re.Pattern[str]"], ...] = (
    ("learning", re.compile(r"\badapters?\b|\b(?:learning|training)\s+(?:status|results?|reports?|gates?)\b|\bqualification\b", re.I)),
    ("world", re.compile(r"\b(?:ball|palette)\b|\b(?:use|call)\s+world\b", re.I)),
    ("web_url", re.compile(r"https?://|\b(?:jurist|verify|fact.check|website|webpage)\b", re.I)),
    ("notebooks", re.compile(r"\bnotebooks?\b", re.I)),
    ("interests", re.compile(r"\b(?:interests?|curious|curiosity|hobb(?:y|ies))\b", re.I)),
    ("discord", re.compile(r"\bdiscord\b", re.I)),
    ("game", re.compile(r"\b(?:games?|sokoban|mastermind|wordle|memory_match|matching|pairs)\b", re.I)),
    ("rest", re.compile(r"\brest\b", re.I)),
    ("paint", _PAINT_WORDS),
    ("wake_state", re.compile(r"\b(?:wak(?:e|es|ing|ed)|woke|woken|asleep|sleep(?:ing)?|away|shut\s?down|restart(?:ed|ing)?|boot(?:ed|ing)?|reboot(?:ed)?)\b", re.I)),
    ("literal_name", _LITERAL),
    ("web_word", re.compile(r"\b" + _WEB_WORD + r"\b", re.I)),
    ("camera_wording", re.compile(r"\b(?:look at|see|inspect|describe)\s+(?:my|our|the)\s+(?:face|expression|clothes|shirt|room)\b|\b(?:use|check|look through)\s+(?:the |your )?camera\b", re.I)),
    ("own_tools", re.compile(r"\b(?:my|your|own)\s+(?:python\s+)?tools?\b|\buse_my_tool\b|\bastra_tools\b", re.I)),
    ("terminal", re.compile(r"\b(?:terminal|command[ -]?line|powershell|shell|curl|moltbook|run (?:a|the|this|that) command)\b", re.I)),
    ("code_files", re.compile(r"\b(?:sources?|sourcecode|codebase|code|repositories|repository|repos?|files?|folders?|directories|directory|implementation|python|module)\b", re.I)),
)


def why_line(text: Any, names: Iterable[str], seen_text: Any = None) -> str:
    """One log line: the tools offered, and for each offer rule the words in the person's message that matched it
    (rules matched on the text the matcher actually read, `seen_text`, when the filter changed it)."""
    raw = str(text or "")
    read = raw if seen_text is None else str(seen_text)
    hits: Dict[str, List[str]] = {}
    for rule, rx in _WHY_RULES:
        w = [m.group(0).lower() for m in rx.finditer(read)][:4]
        if w:
            hits[rule] = w
    dropped = []
    if seen_text is not None and seen_text != raw:
        for rule, rx in _WHY_RULES:
            if rx.search(raw) and not rx.search(read):
                dropped.append(rule)
    return "[TOOL_WHY] offered=" + ",".join(sorted(str(n) for n in names)) + " rules=" + repr(hits) + (
        " filtered_out=" + ",".join(dropped) if dropped else "") + " text=" + repr(" ".join(raw.split())[:80])


def log_why(text: Any, names: Iterable[str], seen_text: Any = None, log: Optional[Callable[[str], None]] = None) -> None:
    if not why_log_on():
        return
    try:
        line = why_line(text, names, seen_text)
        if log is None:
            from log import get_logger  # noqa: PLC0415
            get_logger("TOOL_WHY").info(line)
        else:
            log(line)
    except Exception:  # noqa: BLE001
        pass