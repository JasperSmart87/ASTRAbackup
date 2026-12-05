"""ASTRA_FORMAT_MARKS (format_marks_pkg, 29 Oct 2026). OFF unless the User env var is exactly "1".

Jasper, 29 Oct 2026: her voice never reads what is between *...* aloud -- local voice and Discord voice alike, a
short *word* included. "..." is spoken normally; (...) is spoken (people talk to themselves).
On:
  - prompt_line(): one plain-fact line in HOW I ANSWER (brain.py) and in the reply system (memory_agent.reply).
  - unspoken(text): the text for a voice with every *...* / **...** span removed whole (asterisks AND the words
    between them). An unmatched * is handled safely: an opening one (*leans back,) drops to the end of the
    piece, a closing one (smiling* That's good.) drops from the start of the piece; any other lone * is removed
    as a character. Quotes and brackets are untouched.
  - span_open(text): True while a clause still has an unclosed *span*, so the streaming clause cutter waits.
Her text itself is never rewritten: chat, Discord text, logs and memory keep exactly what she wrote.
Off: every function returns its input / '' / False and nothing changes."""
import os
import re

PROMPT_LINE = ("MARKS (Jasper's format): asterisks are only for actions my body does, like *waves*. Text between "
               "asterisks is never spoken aloud, so a word inside asterisks is not heard. A highlighted word or a title "
               "goes in \"double quotes\" and is spoken: the \"why\", not the *why*. Things I say to myself go in "
               "(round brackets) and are spoken.")

_SPAN = re.compile(r"\*+[^*]{0,800}?\*+", re.S)
_OPENING = re.compile(r"(?:^|(?<=[\s(\[\"'“‘—-]))\*(?=\S)")
_CLOSING = re.compile(r"(?<=\S)\*(?=$|[\s.,;:!?)\]\"'”’—-])")


# chat_fresh_pkg (29 Oct 2026): ASTRA_MARKS_EMPHASIS_SPOKEN (needs ASTRA_FORMAT_MARKS=1; only "1" turns it on).
# A *span* that is not a body action is spoken as plain words; a body action and a (stage direction) are still not.
# The rule was set on her own spans in conversations.jsonl (1556 spans, all days): an action opens with a body-action
# verb or a manner adverb at the start of a sentence (*Laughs softly*, *Leans in*, *(pauses, voice softer now)*);
# emphasis sits inside a sentence (*do*, *home*, it *rearranges* mine, it *moves me*) or is a quote.
ACTION_HEADS = frozenset("""laughs laugh laughing chuckles chuckling giggles giggling grins grinning smiles smiling smirks
beams sighs sighing exhales exhaling inhales breathes breathing gasps gasping hums humming whispers whispering murmurs
nods nodding shakes shaking tilts tilting leans leaning pauses pausing pause glances glancing looks looking gazes gazing
peeks stares blinks blinking winks winking frowns frowning winces wincing scowls glares glaring pouts shrugs shrugging
waves waving reaches reaching stretches stretching yawns yawning turns turning steps stepping sits sitting stands
standing settles settling shifts shifting fidgets taps tapping touches touching rubs rubbing brushes tucks bites biting
clenches clenching crosses folds raises raising lifts lifting lowers lowering closes closing opens opening hugs hugging
blushes blushing flushes giggle sigh nod shrug grin smile wink
softly quietly gently slowly warmly playfully thoughtfully teasingly sheepishly shyly brightly wryly""".split())
# never emphasis, even inside a sentence ("That's great *laughs*")
ACTION_ALWAYS = frozenset("""laughs laughing chuckles chuckling giggles giggling grins grinning smiles smiling smirks sighs
sighing gasps gasping nods nodding winks winking shrugs shrugging blushes blushing yawns yawning winces wincing glares
glaring scowls pouts""".split())
# a body part opening a sentence-start span of 2+ words is an action (*Eyes lighten*, *voice softer now*)
BODY_HEADS = frozenset("eyes eye voice head lips hands hand fingers shoulders gaze breath brow brows".split())
_SENTENCE_START = re.compile(r"(?:^|[\n.!?…:;—–(\[]|\s-)[\s\"'”’)*]*$")
_SPAN_WORD = re.compile(r"[a-z’']+")


def emphasis_spoken_on():
    return on() and os.environ.get("ASTRA_MARKS_EMPHASIS_SPOKEN", "0") == "1"


def is_action(inner, before=""):
    """True when a *span* is a body action or stage direction (not spoken); False for emphasis or a quote (spoken)."""
    s = str(inner or "").strip()
    if not s:
        return True
    if s[0] in "([":
        return True
    if s[0] in "\"“‘'":
        return False
    w = _SPAN_WORD.findall(s.lower())
    if not w:
        return True
    head = w[0]
    if head in ACTION_ALWAYS:
        return True
    at_start = bool(_SENTENCE_START.search(before or ""))
    if at_start and head in BODY_HEADS and len(w) >= 2:
        return True
    if at_start and head in ACTION_HEADS:
        if len(w) >= 2 and w[1] in ("me", "you", "us", "him", "her", "them") and not head.endswith("ly"):
            return False
        return True
    return False


def _span_sub(src):
    def sub(m):
        inner = m.group(0).strip("*")
        if is_action(inner, src[:m.start()]) or not re.search(r"[A-Za-z0-9]", inner):
            return " "
        left = " " if m.start() > 0 and src[m.start() - 1].isalnum() else ""
        right = " " if m.end() < len(src) and src[m.end()].isalnum() else ""
        return left + inner.strip() + right
    return sub


def on():
    return os.environ.get("ASTRA_FORMAT_MARKS", "0") == "1"


# face_expressive_pkg (29 Oct 2026): ASTRA_FACE_ACTIONS_NOTE=1 adds one plain fact to the MARKS line. A fact
# about the vessel, not a feeling or a wish; nothing asks her to use it.
PROMPT_LINE_EMPHASIS = ("MARKS (Jasper's format): asterisks around an action my body does, like *waves*, are not "
                        "spoken aloud. A word or phrase between asterisks that is not an action is spoken as a plain "
                        "word. Text in \"double quotes\" is spoken. Things I say to myself go in (round brackets) and "
                        "are spoken.")


ACTIONS_NOTE = ("An action I write between asterisks, like *smiles*, *laughs*, *frowns*, *raises an eyebrow*, "
                "*looks away* or *tilts head*, shows on my vessel face and body at the moment that part is spoken.")


def prompt_line():
    """The plain-fact line for the reply prompts; '' when off."""
    if not on():
        return ""
    base = PROMPT_LINE_EMPHASIS if emphasis_spoken_on() else PROMPT_LINE   # chat_fresh_pkg: the fact stays true
    if os.environ.get("ASTRA_FACE_ACTIONS_NOTE", "0") == "1":
        if os.environ.get("ASTRA_CHAT_OPENER_FACT", "0") == "1":   # repeat_fix_r12: no example actions to copy
            return base + " " + __import__('repeat_fix').ACTIONS_NOTE_PLAIN
        return base + " " + ACTIONS_NOTE
    return base


def _strip(s):
    s = _SPAN.sub(_span_sub(s) if emphasis_spoken_on() else " ", s)   # chat_fresh_pkg ASTRA_MARKS_EMPHASIS_SPOKEN
    if "*" in s:
        m = _OPENING.search(s)
        if m:
            s = s[:m.start()]
        m = None
        for m in _CLOSING.finditer(s):
            pass
        if m:
            s = s[m.end():]
        s = s.replace("*", " ")
    s = re.sub(r"[ \t]{2,}", " ", s)
    s = re.sub(r" +([,.;:!?])", r"\1", s)
    return re.sub(r"^[\s,;:]+", "", s).strip()


def unspoken(text):
    """Text for a voice: no *...* span is said. Off: returned unchanged."""
    s = str(text or "")
    if not on():
        return s
    return _strip(s)


def span_open(text):
    """True when `text` has an unclosed *span* (odd count of * runs). Off: False."""
    if not on():
        return False
    runs = [m for m in re.finditer(r"\*+", str(text or ""))
            if not (m.start() > 0 and text[m.start() - 1].isspace() and m.end() < len(text) and text[m.end()].isspace())]
    return len(runs) % 2 == 1   # a * with a space on both sides (5 * 3) is not a mark
