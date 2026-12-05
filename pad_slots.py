"""repeat_fix_r17 (Grok Bot for Jasper, 1 Nov 2026; t1016u "Give it a try, see what happens").

ASTRA_PAD_SLOT_NAMES (User env; only "1" turns it on; unset or anything else = every text exactly as before).

Seen 1 Nov 2026 (01:24-13:25 GMT): 66 of her pad commands carried 'ls x y for <n> s' word for word; the grammar
she reads writes the stick as 'LS x y', and x and y are names there, not numbers. On:
  * every pad grammar text she reads names its slots by what they hold and their range, e.g.
    'ls <sideways -1..1> <forward -1..1> for <seconds>', with one plain line saying that words in angle brackets
    are placeholders. No example value is given anywhere, so there is nothing to copy.
  * an input whose slot was typed as the placeholder itself (x, y, N, amount, seconds, <...>, -1..1) gets one plain
    fact: that it was placeholder text, and what each slot of that control holds and its range. Nothing in that
    input is sent (as before for 'ls x y'); every other input runs exactly as before. No value is chosen for her.
"""
import os
import re
from typing import List, Optional

SLOT_LINE = ("Words in angle brackets are placeholders: they name what goes in that place and its range; the bracketed "
             "words themselves are not read. The values that go in their place are mine to pick, each time.")

SIDE = '<sideways -1..1>'
FWD = '<forward -1..1>'
TURN = '<turn -1..1>'
LOOKY = '<look up/down -1..1>'
UPDN = '<up/down -1..1>'
AMT = '<amount 0..1>'
SECS = '<seconds>'
DEG = '<degrees>'

# (old, new): exact phrases of the live texts (body_pad CONTROL_FACTS / MOTION_FACTS / SELF_STROKE_FACT / SUMMARY /
# tool examples, pad_words.grammar_facts, mind_beat tool lines). A phrase that is not there changes nothing.
_SUBS = (
    # LS
    ("LS x y | LS forward|back|left|right [amount]: left stick. y forward (+) or back (-), x strafe right (+) or left (-), -1 to 1;",
     f"LS {SIDE} {FWD} | LS forward|back|left|right [{AMT}]: left stick. {FWD} is forward (+) or back (-), {SIDE} is strafe right (+) or left (-);"),
    ("'for N s' holds it N seconds", f"'for {SECS}' holds it that many seconds"),
    ("Steps follow the left stick: back (y -) steps backwards, x steps sideways.",
     f"Steps follow the left stick: {FWD} below 0 steps backwards, {SIDE} steps sideways."),
    # R2 / L2
    ("R2 amount: right trigger, 0 to 1, held until release r2 ('for N s' to time it).",
     f"R2 {AMT}: right trigger, 0 (released) to 1 (fully pressed), held until release r2 ('for {SECS}' times it)."),
    ("L2 amount: lean and bend down toward the floor, 0 to 1 (0 straightens).",
     f"L2 {AMT}: lean and bend down toward the floor, 0 (straight) to 1 (fully bent)."),
    # RS
    ("RS x y | RS left|right [N degrees]: right stick. x turns the body right (+) or left (-), 1 = 120 degrees a second; y looks up (+) or down (-).",
     f"RS {TURN} {LOOKY} | RS left|right [{DEG}]: right stick. {TURN} turns the body right (+) or left (-), 1 = 120 degrees a second; {LOOKY} looks up (+) or down (-)."),
    ("with N degrees it lets go after turning that far", f"with {DEG} it lets go after turning that far"),
    ("; with degrees it goes straight to that angle.", f"; with {DEG} it goes straight to that angle."),
    # look
    ("look x y (or r3+rs x y | r3+rs left 30 degrees): head and eyes look right (+) or left (-) up to 60 degrees and up (+) or down (-) up to 35 degrees,",
     f"look {SIDE} {UPDN} (or r3+rs {SIDE} {UPDN} | r3+rs left|right {DEG}): head and eyes; {SIDE} looks right (+) or left (-), up to 60 degrees; {UPDN} looks up (+) or down (-), up to 35 degrees;"),
    # touch / grab / use
    ("X [thing | self part] [left|right]:", "X [<thing> | self <part>] [left|right]:"),
    ("R1 [thing]: grab.", "R1 [<thing>]: grab."),
    ("SQ [thing]: use the thing", "SQ [<thing>]: use the thing"),
    ("hold L1 [seconds]:", f"hold L1 [for {SECS}]:"),
    ("Combos with +: l1+x thing (crouch, then touch low), r2+ls x y s (run), l2+x thing (bend, then touch).",
     f"Combos with +: l1+x <thing> (crouch, then touch low), r2+ls {SIDE} {FWD} [for {SECS}] (run), l2+x <thing> (bend, then touch)."),
    ("[to|because|so ... reason]", "[to|because|so <reason>]"),
    # self stroke
    ("X self <part> stroke|pat [N]:", f"X self <part> stroke|pat [{SECS}]:"),
    ("For N s (4 s with no N); awake only.", f"For {SECS} (4 s when none is given); awake only."),
    # pad_words grammar lines
    ("go <thing> <action> works without 'and' (go tree4 pick); a distance written in a name (19.1m) is left out;",
     "go <thing> <action> works without 'and'; a distance written in a name (its metres) is left out;"),
    ("Times: 'for 3 s', 'for 3s' or '3s' on an input times it, and it lets go by itself.",
     f"Times: 'for {SECS}' on an input (the number with s, sec or nothing after it) times it, and it lets go by itself."),
    ("LS left|right N degrees turns the body N degrees (as RS);", f"LS left|right {DEG} turns the body that many degrees (as RS);"),
    # SUMMARY
    ("LS x y move (held until changed; for N s; until near X), RS x y s turn and look, look x y s head and eyes,",
     f"LS {SIDE} {FWD} move (held until changed; for {SECS}; until near <thing>), RS {TURN} {LOOKY} [for {SECS}] turn and look, "
     f"look {SIDE} {UPDN} [for {SECS}] head and eyes,"),
    # tool examples (with or without ASTRA_PAD_EXAMPLES_PLAIN applied first)
    ("'go window to look outside', 'go crystal5 and pick it up'", "'go <thing or place> [reason]', 'go <thing> and pick it up'"),
    ("'go outside to look at the sky'", "'go <thing or place> [reason]'"),
    ("'ls forward 0.6 until near door'", f"'ls forward {AMT} until near <thing>'"),
    ("'ls forward 0.6 until near <thing>'", f"'ls forward {AMT} until near <thing>'"),
    ("'ls forward 0.6 for 2 s'", f"'ls forward {AMT} for {SECS}'"),
    ("'rs left 30 degrees'", f"'rs left|right {DEG}'"),
    ("'hold r2 for 3 s'", f"'hold r2 for {SECS}'"),
    ("x crystal5", "x <thing>"),
    ("e.g. 'go <thing or place> [reason]'", "in these forms: 'go <thing or place> [reason]'"),
    # mind_beat tool lines
    ("ls x y [for N s | until near <thing>], ", f"ls {SIDE} {FWD} [for {SECS} | until near <thing>], "),
    ("rs left|right N degrees, look x y, ", f"rs left|right {DEG}, look {SIDE} {UPDN}, "),
    ('"how":"<x y | left N degrees | right N degrees | ', f'"how":"{SIDE} {UPDN} | left {DEG} | right {DEG} | '),
    ('closely>"}', 'closely"}'),
)


def on() -> bool:
    return os.environ.get('ASTRA_PAD_SLOT_NAMES', '0') == '1'


def rewrite(text: str) -> str:
    """The same text with self-describing slots (unchanged when off)."""
    if not on() or not isinstance(text, str):
        return text
    for a, b in _SUBS:
        if a in text:
            text = text.replace(a, b)
    return text


def facts(lines: List[str]) -> List[str]:
    """control_facts() lines, rewritten, plus SLOT_LINE (unchanged when off)."""
    if not on():
        return lines
    return [rewrite(l) for l in lines] + [SLOT_LINE]


# ------------------------------------------------------------------ placeholder typed as a value
_SEC_SLOT = f"{SECS} is a number of seconds, up to 10 in one pad command"
_DEG_SLOT = f"{DEG} is a number of degrees, up to 360"
_MEANING = {
    'LS': (f"{SIDE} is a number from -1 (left) to 1 (right); {FWD} is a number from -1 (back) to 1 (forward); "
           f"the size is the speed; or a direction word (forward, back, left, right) with [{AMT}], the speed, "
           f"from 0 to 1"),
    'RS': (f"{TURN} is a number from -1 (turn left) to 1 (turn right); {LOOKY} is a number from -1 (down) to 1 (up); "
           f"or left|right with [{DEG}]; {_DEG_SLOT}"),
    'LOOK': (f"{SIDE} is a number from -1 (left) to 1 (right), up to 60 degrees; {UPDN} is a number from -1 (down) "
             f"to 1 (up), up to 35 degrees; or left|right|up|down with [{DEG}]; {_DEG_SLOT}"),
    'TRIG': f"{AMT} is a number from 0 (released) to 1 (fully pressed)",
    'THING': "<thing> is the name of a thing or place in the room report; <part> is one of my own body parts",
}
_BRACKET = re.compile(r'<[^<>]*>?|[^<>\s]*>')
_RANGE = re.compile(r'^[-+]?\d*\.?\d*\.\.[-+]?\d*\.?\d*$')
_NUM = re.compile(r'^[-+]?(\d+\.?\d*|\.\d+)(s|sec|secs)?$', re.I)
_STICK_PH = {'x', 'y', 'n', 'amount', 'sideways', 'turn', 'up/down'}
_TRIG_PH = {'n', 'amount'}
_UNIT_W = {'s', 'sec', 'secs', 'second', 'seconds'}
_DEG_W = {'deg', 'degs', 'degree', 'degrees', '\u00b0'}


def _found(seg: str, main: str, withs: List[str], rest: List[str]) -> List[str]:
    seen: List[str] = [m.group(0) for m in _BRACKET.finditer(' '.join(rest)) if m.group(0).strip()]
    words = [t.lower() for t in rest]
    has_num = False   # a number given as a stick value (a time after 'for', 3s, or degrees is not one)
    for k, t in enumerate(words):
        if _NUM.match(t) and not t[-1:].isalpha() and (k == 0 or words[k - 1] != 'for') \
                and not (k + 1 < len(words) and (words[k + 1] in _UNIT_W or words[k + 1] in _DEG_W)):
            has_num = True
    for k, t in enumerate(words):
        prev = words[k - 1] if k else ''
        if '<' in t or '>' in t:
            continue
        if _RANGE.match(t) and '..' in t:
            seen.append(t)
        elif t in ('seconds', 'second', 'secs') and not _NUM.match(prev):
            seen.append(t)
        elif t == 'n' and main not in ('X', 'R1', 'SQ'):
            seen.append(t)
        elif main in ('LS', 'RS') and t in _STICK_PH and not (has_num and t in ('x', 'y')):
            seen.append(t)   # 'ls x 1.00 y 0.60' has numbers: sent as before
        elif main in ('L2', 'R2') and t in _TRIG_PH:
            seen.append(t)
    out: List[str] = []
    for s in seen:
        if s not in out:
            out.append(s)
    return out


def slot_fact(seg: str, main: str, withs: List[str], rest: List[str]) -> Optional[str]:
    """None when off or no placeholder was typed as a value; else one plain fact (the input is not sent)."""
    if not on():
        return None
    got = _found(seg, main, withs, rest)
    if not got:
        return None
    look = main == 'RS' and 'R3' in (withs or [])
    if look:
        key, name = 'LOOK', 'look'
    elif main in ('LS', 'RS'):
        key, name = main, main
    elif main in ('L2', 'R2'):
        key, name = 'TRIG', main
    elif main in ('X', 'R1', 'SQ'):
        key, name = 'THING', main
    else:
        key, name = '', main
    parts = [_MEANING[key]] if key else []
    if key != 'THING' or any('second' in g or g == 'n' for g in got):
        parts.append(_SEC_SLOT)
    if key != 'THING' and any(('thing' in g or 'part' in g) for g in got):
        parts.append(_MEANING['THING'])
    shown = ', '.join(got)
    return (f"'{seg.strip()}': that was placeholder text ({shown}), not values; nothing in this input was sent. "
            f"For {name}: " + '; '.join(parts) + ". The values are mine to pick")


_STICK_IN_LINE = re.compile(r'\b(ls|rs|look|r3\+rs|r2\+ls|move)\s+(x\s+y\b|<[^>]*>)', re.I)


def line_note(src: str, notes: List[str]) -> Optional[str]:
    """One note when a placeholder sits inside a part the goal reader took (no note already says so); else None.
    Only says what was typed and what the slots hold; nothing is sent, held back or changed."""
    if not on() or any('placeholder text' in str(n) for n in notes or []):
        return None
    m = _STICK_IN_LINE.search(str(src or ''))
    brackets = [b for b in re.findall(r'<[^<>]*>', str(src or ''))]
    if not m and not brackets:
        return None
    if m:
        verb = m.group(1).lower()
        key = 'LOOK' if verb in ('look', 'r3+rs') else ('RS' if verb == 'rs' else 'LS')
        name = {'LOOK': 'look', 'RS': 'RS', 'LS': 'LS'}[key]
        return (f"in '{' '.join(str(src).split())}', '{m.group(0).strip()}' was placeholder text, not values. "
                f"For {name}: {_MEANING[key]}; {_SEC_SLOT}. The values are mine to pick")
    return (f"in '{' '.join(str(src).split())}', {', '.join(dict.fromkeys(brackets))} was placeholder text, not values; "
            f"{_MEANING['THING']}. The values are mine to pick")
