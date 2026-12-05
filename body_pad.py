"""body_pad.py -- body_controller_pkg (Wren, 29 Oct 2026). Her own game controller, server side.

Jasper, 29 Oct 2026 12:11-12:17 GMT: a full controller she drives herself (sticks, d-pad, face buttons,
shoulders and triggers, press/hold/release, combos); X is touch; hold L1 crouches; a first-person HUD in
her own-eyes view.

OFF unless ASTRA_BODY_PAD == "1" (HUD: ASTRA_BODY_PAD_HUD == "1" as well). Off, every function here
answers "off" and nothing is sent or added to any prompt or tool.

The grammar mirrors static/js/astra_body_pad.mjs parsePad exactly (tests check both on the same text).
The page plays the inputs; this module only parses, applies the existing awake-only touch rule, and
sends one op through the same paths her other moves use. Nothing here chooses for her or refuses an
input except the awake-only touch rule, which is stated as the plain fact it already is.

v2 (29 Oct 2026 12:51 GMT, Jasper: "We need to also finish the later list"): 'look x y [s]' (= r3+rs) moves
head and eyes without turning the body; TOUCHPAD / look_closely sends one own-eyes picture to her own vision
model when ASTRA_BODY_PAD_VISION=1 (body_pad_vision.py); ASTRA_BODY_PAD_MOTION=1 changes the crouch, hop and
step lines (control_facts) because the page then crouch-walks, back-steps, side-steps and leg-flex jumps.
"""
import json
import os
import re
import time
from pathlib import Path
from collections import Counter   # repeat_fix_r13
from typing import Any, Dict, List, Optional, Tuple


def _pw():   # pad_words_pkg (Wren, 30 Oct 2026): each use below checks its own switch; all off = as before
    import pad_words  # noqa: PLC0415
    return pad_words


_PW_NOTES: List[str] = []   # pad_words_pkg: the names the pad used for her words, said back in the reply


def _bd():   # body package unit 1 (ASTRA_BODY_DONE_FAILED); off = as before
    import body_done  # noqa: PLC0415
    return body_done


def finish(res: Any) -> Any:
    """ASTRA_BODY_DONE_FAILED: done / failed / not done first, the body's words under 'details'. Off: res as it is."""
    return _bd().finish(res)


def _pa():   # pad_after_goal_pkg (Wren, 30 Oct 2026): each use below checks its own switch; all off = as before
    import pad_after  # noqa: PLC0415
    return pad_after


_PA: Dict[str, Any] = {'after': None}   # pad_after_goal_pkg (ASTRA_PAD_AFTER_GOAL): inputs written after a goal

LIMITS = {'max_inputs': 12, 'max_seconds': 10.0, 'max_hold_seconds': 10.0}
AWAKE_ONLY_FACT = 'Touch is available while awake.'

ALIAS = {
    'ls': 'LS', 'left_stick': 'LS', 'lstick': 'LS', 'move': 'LS',
    'rs': 'RS', 'right_stick': 'RS', 'rstick': 'RS',
    'x': 'X', 'cross': 'X', 'o': 'O', 'circle': 'O', 'stop': 'O', 'sq': 'SQ', 'square': 'SQ', 'tri': 'TRI', 'triangle': 'TRI',
    'l1': 'L1', 'r1': 'R1', 'l2': 'L2', 'r2': 'R2', 'l3': 'L3', 'r3': 'R3',
    'up': 'UP', 'down': 'DOWN', 'left': 'LEFT', 'right': 'RIGHT',
    'dpad_up': 'UP', 'dpad_down': 'DOWN', 'dpad_left': 'LEFT', 'dpad_right': 'RIGHT',
    'du': 'UP', 'dd': 'DOWN', 'dl': 'LEFT', 'dr': 'RIGHT',
    'start': 'START', 'options': 'START', 'select': 'SELECT', 'share': 'SELECT',
    'put_down': 'PUTDOWN', 'putdown': 'PUTDOWN',
    'touchpad': 'TOUCHPAD', 'tp': 'TOUCHPAD', 'look_closely': 'TOUCHPAD',
}
SHORTHAND = {'look': 'r3+rs'}   # 'look' is written for r3+rs (head and eyes, not the body)
STICKS = {'LS', 'RS'}
TRIGGERS = {'L2', 'R2'}
TARGETED = {'X', 'R1', 'SQ'}
# Verb echoes after X/R1/SQ ("R1 grab", "X touch", "SQ use") are not thing names.
# "R1 grab ball" names the ball; "R1 grab" has no name and uses the reticle.
BUTTON_VERBS = {
    'R1': frozenset({'grab', 'pick', 'take', 'reach', 'lift', 'carry'}),
    'X': frozenset({'touch'}),
    'SQ': frozenset({'use'}),
}


def is_button_verb(main, withs, word) -> bool:
    """True when `word` is an action verb (or a token of one), not a thing name."""
    return is_action_verb(main, withs, word)


# Action verbs are derived from the pad's own vocabulary: BUTTON_VERBS,
# mode words, underscored verb-like aliases (put_down -> "put down"),
# and CONTROL_FACTS (e.g. "release r1: let go (drop)" yields "let go"
# and "drop" as release verbs for R1). Phrases are not hand-listed.
_MODES = ("hold", "press", "tap", "release")
_VERB_PARTICLES = frozenset({"of", "the", "a", "an", "my"})
_TAKE_VERBS = None
_RELEASE_VERBS = None


def _add_phrase(store, key, phrase):
    ph = " ".join(str(phrase or "").lower().replace("_", " ").split())
    if not ph:
        return
    store.setdefault(key, set()).add(ph)


def _derive_action_verbs():
    take, rel = {}, {}
    for k, vs in BUTTON_VERBS.items():
        for v in vs:
            _add_phrase(take, k, v)
    for m in _MODES:
        _add_phrase(take, "*", m)
    _add_phrase(rel, "*", "release")
    for alias, dest in ALIAS.items():
        if "_" not in alias or alias.startswith("dpad_") or "stick" in alias:
            continue
        phrase = alias.replace("_", " ")
        _add_phrase(take, "*", phrase)
        if dest == "PUTDOWN":
            _add_phrase(rel, "*", phrase)
            _add_phrase(rel, "R1", phrase)
            _add_phrase(take, "R1", phrase)
    release_pat = re.compile(
        r"\brelease\s+([a-z0-9+]+)\s*:\s*([a-z]+(?:\s+[a-z]+){0,2})"
        r"(?:\s*\(([a-z]+(?:\s+[a-z]+){0,2})\))?",
        re.I,
    )
    use_pat = re.compile(r"\bfirst use:\s*([a-z][a-z, ]+)", re.I)
    for line in CONTROL_FACTS:
        head = re.match(r"^([A-Za-z0-9]+)\b", line)
        ctrl = None
        if head:
            tok = head.group(1)
            ctrl = ALIAS.get(tok.lower()) or (tok.upper() if tok.upper() in { "X","R1","SQ","L1","O","TRI"} else None)
        for m in release_pat.finditer(line):
            c = ALIAS.get(m.group(1).lower()) or m.group(1).upper()
            for ph in (m.group(2), m.group(3)):
                if ph:
                    _add_phrase(take, c, ph)
                    _add_phrase(rel, c, ph)
                    _add_phrase(take, "*", ph)
                    _add_phrase(rel, "*", ph)
        if ctrl and use_pat.search(line):
            for part in use_pat.search(line).group(1).split(","):
                ph = part.strip()
                if ph:
                    _add_phrase(take, ctrl, ph)
    return take, rel


def action_verb_sets():
    global _TAKE_VERBS, _RELEASE_VERBS
    if _TAKE_VERBS is None:
        _TAKE_VERBS, _RELEASE_VERBS = _derive_action_verbs()
    return _TAKE_VERBS, _RELEASE_VERBS


def _phrases_for(store, main, withs):
    keys = [main, "*", *(withs or [])]
    out = set()
    for k in keys:
        out.update(store.get(k, ()))
    return out


def is_action_verb(main, withs, word) -> bool:
    w = " ".join(str(word or "").lower().replace("_", " ").split())
    if not w:
        return False
    take, _rel = action_verb_sets()
    phrases = _phrases_for(take, main, withs)
    if w in phrases:
        return True
    # A leftover token of a multi-word verb (e.g. "let" from "let go") is not a target.
    return any(w in ph.split() for ph in phrases if " " in ph)


def _longest_verb_prefix(words, phrases):
    best = None
    maxn = min(3, len(words))
    for n in range(maxn, 0, -1):
        cand = " ".join(words[:n])
        if cand in phrases:
            return cand, n
    return best, 0


_LOCATIVE = frozenset({"on", "onto", "in", "into", "at"})
_OFFSET_PREPS = (("next", "to"), ("near",), ("beside",), ("alongside",), ("by",))
_FLOOR_SURFACES = frozenset({"floor", "ground", "grass"})
_SURFACE_WORDS = _FLOOR_SURFACES | frozenset({
    "desk", "table", "shelf", "shelves", "counter", "nightstand", "bedside",
    "dresser", "cabinet", "cupboard", "worktop", "windowsill", "sill",
    "bed", "sofa", "couch", "bench", "stool", "chair",
})


def _offset_at(words: list[str]) -> tuple[int, str] | tuple[int, None]:
    """Index and preposition of the first landmark offset, or (-1, None)."""
    for i, w in enumerate(words):
        if w == "next" and i + 1 < len(words) and words[i + 1] == "to":
            return i, "next to"
        for prep in _OFFSET_PREPS:
            if prep[0] == "next":
                continue
            if w == prep[0]:
                return i, prep[0]
    return -1, None


def parse_locative_dest(text: Any, held_id: str | None = None) -> dict[str, str]:
    """Strip a held object from a dest, then a surface plus a landmark offset.

    'floor near the bed', 'by the bed', 'ball near bed' (when holding the ball)
    become a floor (or furniture) surface with a landmark. A bare furniture
    name is left as the surface, with no default to the floor.
    """
    raw = _strip_det(str(text or "").replace("_", " "))
    words = [w for w in raw.split() if w and w not in {"the", "a", "an", "my"}]
    held = [w for w in _strip_det(str(held_id or "").replace("_", " ")).split() if w]
    if held:
        words = [w for w in words if w not in held]
    at, prep = _offset_at(words)
    surface = ""
    landmark = ""
    offset = ""
    obj = ""
    if at >= 0:
        offset = prep or ""
        skip = 2 if prep == "next to" else 1
        pre = _strip_det(" ".join(words[:at]))
        landmark = _strip_det(" ".join(words[at + skip:]))
        if not pre or pre in _PRONOUNS or pre in {"this", "that"}:
            surface = "floor"
        elif pre in _FLOOR_SURFACES or pre.split()[0] in _FLOOR_SURFACES:
            surface = "floor"
        elif pre in _SURFACE_WORDS or any(w in _SURFACE_WORDS for w in pre.split()):
            surface = pre
        else:
            # A leaked object name is not a surface; the dest is the floor near the landmark.
            surface = "floor"
            obj = pre
        if not surface and landmark:
            surface = "floor"
    else:
        surface = _strip_det(" ".join(words))
        if surface in _PRONOUNS or surface in {"this", "that"}:
            surface = ""
    if surface in _FLOOR_SURFACES:
        surface = "floor"
    target = ""
    if surface and landmark and offset:
        target = f"{surface} {offset} {landmark}"
    elif surface:
        target = surface
    elif landmark:
        target = landmark
    out = {"surface": surface, "landmark": landmark, "offset": offset, "target": target}
    if obj:
        out["object"] = obj
    return out




def _is_ident_token(word) -> bool:
    return bool(_IDENT.match(str(word or "")))


def _placement_or_verb_head(words, take_ph) -> bool:
    """True when the first leftover token is a verb to consume, not a target.

    Covers a derived multi-word-verb head followed by an object ('put ball'),
    and the general locative frame V X on Y ('put/place ball on desk').
    An incomplete head of a release phrase is a placement verb, not a release.
    """
    if not words:
        return False
    head = words[0]
    rest = list(words[1:])
    while rest and rest[0] in _VERB_PARTICLES:
        rest = rest[1:]
    heads = {ph.split()[0] for ph in take_ph if " " in ph}
    if head in heads and rest:
        return True
    if len(rest) >= 2 and _is_ident_token(rest[0]) and rest[1] in _LOCATIVE:
        k = 2
        while k < len(rest) and rest[k] in _VERB_PARTICLES:
            k += 1
        if k < len(rest) and _is_ident_token(rest[k]):
            return True
    return False


def _strip_locative_tail(words):
    """Leave the object; drop a trailing 'on the desk' complement."""
    leftover = list(words or [])
    if len(leftover) >= 2 and leftover[1] in _LOCATIVE:
        return leftover[:1]
    return leftover


def strip_action_verbs(words, main, withs):
    """Consume leading action-verb phrases; remaining words may name a target.

    Multi-word verbs are taken longest-first. A verb-phrase head that is
    not a complete phrase, when followed by a thing name (and optionally
    a locative 'on Y'), is consumed as a verb, not as the target.
    Particles (of/the/a/an/my) after a verb are not targets. Release
    mode is set only when a complete release-class phrase was consumed,
    not when only its head was used as a placement verb ('put ball on desk').
    """
    take, rel = action_verb_sets()
    take_ph = _phrases_for(take, main, withs)
    rel_ph = _phrases_for(rel, main, withs)
    leftover = [str(x).lower() for x in (words or [])]
    released = False
    while leftover:
        ph, n = _longest_verb_prefix(leftover, take_ph)
        if n:
            if ph in rel_ph:
                released = True
            leftover = leftover[n:]
            while leftover and leftover[0] in _VERB_PARTICLES:
                leftover = leftover[1:]
            continue
        # A bare release-phrase head with no object ('R1 let') is a release.
        # A head followed by an object ('put ball on desk') is placement, not release.
        rel_heads = {r.split()[0] for r in rel_ph if " " in r}
        if leftover[0] in rel_heads:
            rest = leftover[1:]
            while rest and rest[0] in _VERB_PARTICLES:
                rest = rest[1:]
            if not rest:
                released = True
                leftover = []
                break
        if _placement_or_verb_head(leftover, take_ph):
            leftover = leftover[1:]
            while leftover and leftover[0] in _VERB_PARTICLES:
                leftover = leftover[1:]
            continue
        break
    leftover = _strip_locative_tail(leftover)
    return leftover, released

PAD_WORDS = ('pad', 'controller', 'gamepad')


def _pad_words(text):
    """The words she gave the pad, without a leading pad/controller/gamepad label. Empty if none."""
    src = str("" if text is None else text).strip()
    return re.sub(r"^\s*(?:pad|controller|gamepad)\b[:\s]*", "", src, flags=re.I).strip()


CONTROL_FACTS = (
    "LS x y | LS forward|back|left|right [amount]: left stick. y forward (+) or back (-), x strafe right (+) or left (-), -1 to 1; the size is the speed (1 = 1.4 m/s walk). It stays held until I change it, release ls, O, or another body action; 'for N s' holds it N seconds; 'until near <thing>' lets go within 1 m of it.",
    "R2 amount: right trigger, 0 to 1, held until release r2 ('for N s' to time it). Held with the left stick (r2+ls) it raises top speed toward 3.0 m/s (a run).",
    "RS x y | RS left|right [N degrees]: right stick. x turns the body right (+) or left (-), 1 = 120 degrees a second; y looks up (+) or down (-). Held until changed or released; with N degrees it lets go after turning that far.",
    "look x y (or r3+rs x y | r3+rs left 30 degrees): head and eyes look right (+) or left (-) up to 60 degrees and up (+) or down (-) up to 35 degrees, 1 = 90 degrees a second; with degrees it goes straight to that angle. The body does not turn. The look stays until R3 or O.",
    "X [thing | self part] [left|right]: touch. With no name, the thing at the centre of my view. Through hand_contact / touch_self; awake only.",
    "R1 [thing]: grab. Picks the thing up if it can be carried, otherwise reaches for it. release r1: let go (drop).",
    "SQ [thing]: use the thing (its first use: sit, lie, open, close, switch, read, write, push, use).",
    "TRI: jump (a small hop, about 16 cm, standing only).",
    "O (or stop): stop. Movement stops, every held stick and trigger lets go, a goal ends, the current reach or walk ends, look and bend reset.",
    "hold L1 [seconds]: crouch low (the kneel pose) until release l1. Sticks only turn while low.",
    "L2 amount: lean and bend down toward the floor, 0 to 1 (0 straightens).",
    "UP wave, DOWN nod, LEFT point, RIGHT bow (d-pad).",
    "L3: sit down on the floor. START: stand up. R3: look straight ahead.",
    "SELECT: save one picture of my own-eyes view with its HUD.",
    "Combos with +: l1+x thing (crouch, then touch low), r2+ls x y s (run), l2+x thing (bend, then touch).",
    "TOUCHPAD (or look_closely): one own-eyes picture to my own vision model, when that switch is on.",
    "go|walk|head|run <thing or place> [to|because|so ... reason] [and pick|touch|sit|open... it]: a goal. The body walks there by itself (around furniture, through the door), slows, stops, then does the action. The goal and my reason stay shown, in my own words, with metres left, until arrival or until I drop it. Any stick input takes over at once ('go resume' continues, 'drop goal' ends it). Places: outside, garden, door, bedroom, or any thing's name. Things noticed on the way are told without stopping.",
    "Inputs run in order, separated by commas or 'then'; up to 12 inputs and 10 s of timed inputs per pad command. Held inputs are set at once and stay.",
    "While I hold the controller (from my first input until put_down, or 2 minutes without an input) my body moves only on my inputs, and any other body action I choose takes over from it at once; only the idle animation runs by itself.",
)

MOTION_FACTS = {
    'TRI': "TRI: jump: knees bend, push off, about 20 cm up, land on bent knees (standing only).",
    'L1': "hold L1 [seconds]: crouch low until release l1. With the left stick while low: crouch-walk, up to 0.6 m/s.",
    'STEPS': "Steps follow the left stick: back (y -) steps backwards, x steps sideways.",
}
VISION_FACT = ("TOUCHPAD (or look_closely): one own-eyes picture goes to my own vision model (my llama-server); its plain "
               "description comes back as a fact a few seconds later, at most one every 20 s.")

_IDENT = re.compile(r'^[a-z][a-z0-9_]{0,39}$', re.I)
_SPLIT = re.compile(r'\s*(?:,|;|\bthen\b)\s*', re.I)


def on() -> bool:
    return os.environ.get('ASTRA_BODY_PAD', '0') == '1'


def hud_on() -> bool:
    return on() and os.environ.get('ASTRA_BODY_PAD_HUD', '0') == '1'


def motion_on() -> bool:
    return on() and os.environ.get('ASTRA_BODY_PAD_MOTION', '0') == '1'


def vision_on() -> bool:
    return hud_on() and os.environ.get('ASTRA_BODY_PAD_VISION', '0') == '1'


def first_person_on() -> bool:
    return hud_on() and os.environ.get('ASTRA_BODY_PAD_FIRST_PERSON', '0') == '1'


def self_stroke_on() -> bool:   # affective_touch_pkg: ASTRA_SELF_STROKE; "X self <part> stroke|pat"
    return os.environ.get('ASTRA_SELF_STROKE', '0') == '1'


SELF_STROKE_FACT = ("X self <part> stroke|pat [N]: touch_self with a motion. stroke: the hand moves slowly back and forth "
                    "along the part; pat: the hand lifts and lands on it again, about once a second. For N s (4 s with no N); awake only.")


R16_FACT = ("touch my <part> (or touch own <part>, X self <part>; pat or stroke instead of touch): my hand to that part of "
            "my own body, through touch_self, the same as the touch_self action; awake only. 'go <thing> touch my face' walks "
            "there first, then touches (at once when already there). Parts: forehead, cheek, chin, neck, chest, belly, hip, "
            "thigh, knee, upper arm, forearm, hand, palm; left or right picks the side.")


def r16b_on() -> bool:
    """repeat_fix_r16b (ASTRA_PAD_AFTER_FIX, only "1"): the after-a-go fact line, and the chat pad path's walk-then-touch."""
    return os.environ.get('ASTRA_PAD_AFTER_FIX', '0') == '1'


R16B_OLD_AFTER = "inputs written after a go are not sent (a stick input during the walk pauses it)."
R16B_NEW_AFTER = ("inputs written after a go wait and are sent when the goal arrives, or at once when I am already "
                  "there (a touch of my own body, a touch, a grab, a look, any input). They are still not sent when a "
                  "new pad command comes before arrival, when the goal is dropped, replaced or stopped (O), when it "
                  "has not arrived after 180 s (a stick input during the walk pauses it and the wait goes on), or when "
                  "a part after the go is not valid input (then the walk still starts, nothing after the go is sent, "
                  "and the reply says why). In a [[MOVE: pad ...]] line only a touch of my own body right after a go is "
                  "kept (sent on arrival, or at once when already there); other inputs after a go there are not sent, "
                  "and a go written after other inputs there is not read.")


def control_facts(motion: Optional[bool] = None, vision: Optional[bool] = None) -> List[str]:
    """CONTROL_FACTS with the lines for the switches on now (same as the page's controlFacts)."""
    motion = motion_on() if motion is None else motion
    vision = vision_on() if vision is None else vision
    out: List[str] = []
    for line in CONTROL_FACTS:
        if motion and line.startswith('TRI:'):
            out.append(MOTION_FACTS['TRI'])
        elif motion and line.startswith('hold L1'):
            out.append(MOTION_FACTS['L1'])
        elif vision and line.startswith('TOUCHPAD'):
            out.append(VISION_FACT)
        else:
            out.append(line)
        if motion and line.startswith('LS '):
            out.append(MOTION_FACTS['STEPS'])
    out.extend(_pw().grammar_facts())   # pad_words_pkg: one plain line per switch that is "1"; [] when all are off
    if self_stroke_on():
        out.append(SELF_STROKE_FACT)   # affective_touch_pkg
    if self_touch_on():
        out.append(R16_FACT)   # repeat_fix_r16
    if r16b_on() and _pa().after_on():   # repeat_fix_r16b: the after-a-go line says what really happens
        out = [l.replace(R16B_OLD_AFTER, R16B_NEW_AFTER) if R16B_OLD_AFTER in l else l for l in out]
    return __import__('pad_slots').facts(out)   # repeat_fix_r17 (ASTRA_PAD_SLOT_NAMES): self-describing slots; unchanged when off


def _num(s: str) -> Optional[float]:
    try:
        v = float(s)
    except (TypeError, ValueError):
        return None
    return v if v == v and v not in (float('inf'), float('-inf')) else None


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


# ---------------------------------------------------------------- command chains (fix35)
# Verbs are derived from the pad vocabulary (BUTTON_VERBS, aliases, CONTROL_FACTS).
# Chained commands split on and/then/commas; "it" resolves to the last named target.
# An unknown verb is a failed parse receipt, never a silent null action.
_PRONOUNS = frozenset({"it", "them", "that", "this"})
_GO_WORDS = frozenset({"go", "walk", "head", "run", "move"})
_TAKE_STEMS = frozenset(BUTTON_VERBS.get("R1") or ())
_TRAIL_PARTICLES = frozenset({"up", "down", "off"})
_CHAIN_SPLIT = re.compile(r"\s*(?:,|;|\bthen\b|\band\b)\s*", re.I)
_PARSE_FAILS: list[str] = []


def command_verb_phrases() -> set[str]:
    """Every action-verb phrase implied by the pad's own vocabulary."""
    take, rel = action_verb_sets()
    out: set[str] = set()
    for store in (take, rel):
        for phrases in store.values():
            out.update(phrases)
    extra: set[str] = set()
    for ph in out:
        if " " not in ph and ph in {"pick", "lift", "take", "grab"}:
            extra.add(ph + " up")
    out |= extra
    # Placement verbs already canonicalized by normalize_command_action.
    out.update({"place", "put"})
    return out


def _phrase_list() -> list[str]:
    return sorted(command_verb_phrases(), key=lambda p: (-len(p.split()), -len(p)))


def _in_verb_store(store, phrase: str) -> bool:
    return any(phrase in phrases for phrases in store.values())


def _drop_fact_phrases() -> set[str]:
    """Drop / let-go wording derived from CONTROL_FACTS, not a hand list."""
    out = {"release"}
    pat = re.compile(
        r"\brelease\s+([a-z0-9+]+)\s*:\s*([a-z]+(?:\s+[a-z]+){0,2})(?:\s*\(([a-z]+(?:\s+[a-z]+){0,2})\))?",
        re.I,
    )
    for line in CONTROL_FACTS:
        for m in pat.finditer(line):
            for ph in (m.group(2), m.group(3)):
                if ph:
                    out.add(" ".join(ph.lower().replace("_", " ").split()))
    return out


def _canon_phrase(phrase: str) -> str:
    return " ".join(str(phrase or "").lower().replace("_", " ").split())


def is_canonical_drop_phrase(phrase: str) -> bool:
    ph = _canon_phrase(phrase)
    return bool(ph) and ph in _drop_fact_phrases()




def expand_put_down_words(text: str) -> str:
    """put_down / putdown tokens become the words 'put down', so they parse as a drop."""
    out = []
    for w in str(text or "").replace("_", " ").split():
        if ALIAS.get(w.lower()) == "PUTDOWN":
            out.extend(["put", "down"])
        else:
            out.append(w)
    return " ".join(out)



def is_controller_or_body_part(named) -> bool:
    """True when a drop/put_down name is the controller or a body part, not a world thing."""
    n = re.sub(r"_", " ", str(named or "")).strip().lower()
    n = re.sub(r"^(?:the|a|an|my)\s+", "", n)
    if not n:
        return False
    parts = {
        "it", "this", "that", "them", "one", "controller", "pad", "gamepad",
        "hand", "hands", "arm", "arms", "head", "body", "myself", "me",
        "right hand", "left hand", "right arm", "left arm",
    }
    return n in parts or "controller" in n or "gamepad" in n


def drop_held_id(named, held_id):
    """A put_down or drop always names the held-slot ID, never the controller or a body part."""
    slot = ""
    if held_id is not None and not isinstance(held_id, (int, float, bool)):
        if isinstance(held_id, dict):
            slot = str(held_id.get("id") or held_id.get("heldId") or "").strip()
        else:
            slot = str(held_id).strip()
            if slot.lower() in {"null", "none", "nothing", "undefined"}:
                slot = ""
    n = re.sub(r"_", " ", str(named or "")).replace("the ", "").strip().lower()
    if n.startswith("a "):
        n = n[2:].strip()
    if n.startswith("an "):
        n = n[3:].strip()
    if n.startswith("my "):
        n = n[3:].strip()
    parts = {
        "it", "this", "that", "them", "one", "controller", "pad", "gamepad",
        "hand", "hands", "arm", "arms", "head", "body", "myself", "me",
        "right hand", "left hand", "right arm", "left arm",
    }
    if (not n) or n in parts or "controller" in n or "gamepad" in n:
        return slot
    return slot or n


def step_needs_held(action) -> bool:
    a = str(action or "").lower().replace(" ", "_")
    return a in {"drop", "place", "put_down", "putdown"}


def arrival_action_needs_body(action) -> bool:
    """Place, drop and pick/take must run on the body page.

    They are not pad SQ uses of the furniture. The already-there short
    circuit must not swallow them as 'not a use of bed' with no send
    and no terminal receipt.
    """
    a = str(action or "").lower().replace(" ", "_")
    return a in ("place", "drop", "put_down", "putdown", "pick", "take", "grab")



def hand_dependency_gate(*, want=None, held_id=None, take_pending=False, take_given_up=False) -> dict:
    """One hand-dependency gate (same policy as astra_body_pad.handDependencyGate).

    A drop/place/put_down runs only when the live slot holds the target,
    waits while a take is pending, and honestly fails if the take gave up
    or never started — never "done" with empty hands.
    """
    held = ""
    if held_id is not None and not isinstance(held_id, (int, float, bool)):
        if isinstance(held_id, dict):
            held = str(held_id.get("id") or held_id.get("heldId") or "").strip()
        else:
            held = str(held_id).strip()
            if held.lower() in {"null", "none", "nothing", "undefined"}:
                held = ""
    raw = "" if want is None else str(want).strip()
    if (not raw) or raw == "it" or raw.lower() in {"this", "that", "them", "one"}:
        need = held or raw
    else:
        need = raw
        if need.lower().startswith("the "):
            need = need[4:]
        need = need.replace(" ", "_")
    if held and ((not need) or need == "it" or held == need or held == raw
                 or held.replace("_", " ") == raw.replace("_", " ")):
        return {"run": True, "wait": False, "fail": False, "reason": "holding", "heldId": held}
    if take_pending and not take_given_up:
        return {"run": False, "wait": True, "fail": False, "reason": "taking first", "heldId": held}
    why = ("the take did not leave it in the hands; nothing is in the hands"
           if take_given_up else "nothing is in the hands")
    return {"run": False, "wait": False, "fail": True, "reason": why, "heldId": held}



def is_placement_release_phrase(phrase: str) -> bool:
    """Put/place or trail-down release that can mean locative place at a surface dest."""
    ph = _canon_phrase(phrase)
    if not ph or is_canonical_drop_phrase(ph):
        return False
    if ph in {"put", "place"}:
        return True
    take, rel = action_verb_sets()
    if ph.endswith(" down"):
        head = ph[:-5].strip()
        if not head or is_canonical_drop_phrase(head):
            return False
        if _in_verb_store(take, head) and not _in_verb_store(rel, head) and head not in {"put", "place"}:
            return False
        return True
    if _in_verb_store(rel, ph):
        return True
    return False


def dest_kind_allows_place(info: Any) -> bool:
    """Furniture, or a non-handheld thing with a raised top. No per-name list."""
    if not isinstance(info, dict):
        return False
    if info.get("namedFloor") is True:
        return False
    if info.get("kind") == "furniture":
        return True
    top = info.get("topH")
    try:
        top_n = float(top)
    except (TypeError, ValueError):
        top_n = None
    has_top = info.get("hasTop") is True or (top_n is not None and top_n > 0.2)
    try:
        kg = float(info["weightKg"]) if info.get("weightKg") is not None else None
    except (TypeError, ValueError):
        kg = None
    handheld = kg is not None and kg <= 5 and not info.get("rooted") and info.get("kind") != "furniture"
    if handheld:
        return False
    return bool(has_top)


def arrival_place_action(parsed_action: str, dest_info: Any) -> str:
    if parsed_action != "place":
        return parsed_action
    if not isinstance(dest_info, dict):
        return "place"
    known = (
        dest_info.get("namedFloor") is True
        or dest_info.get("kind") is not None
        or dest_info.get("hasTop") is not None
        or dest_info.get("topH") is not None
        or dest_info.get("weightKg") is not None
        or dest_info.get("rooted") is not None
    )
    if not known:
        return "place"
    return "place" if dest_kind_allows_place(dest_info) else "drop"


def _match_trail_placement(words: list[str]) -> tuple[str, int] | tuple[None, int]:
    if not words:
        return None, 0
    if len(words) >= 2 and words[1] == "down":
        ph = words[0] + " down"
        if is_placement_release_phrase(ph):
            return ph, 2
    if words[-1] == "down":
        head = words[0]
        if is_placement_release_phrase(head + " down"):
            return head, 1
    return None, 0


def normalize_command_action(phrase: str, *, locative: bool = False) -> str:
    ph = " ".join(str(phrase or "").lower().replace("_", " ").split())
    if locative or ph in {"put", "place"}:
        return "place"
    # A placement-release phrase with no dest is a floor drop; with a dest,
    # locative is already set and this stays place.
    if is_placement_release_phrase(ph) and not locative:
        return "drop"
    take, rel = action_verb_sets()
    stem = ph[:-3] if ph.endswith(" up") else ph
    if (_in_verb_store(rel, ph) or _in_verb_store(rel, stem)) and not locative:
        return "drop"
    if ph in {"touch", "feel"}:
        return "touch"
    if ph == "look":
        return "look"
    if stem in _TAKE_STEMS or ph in _TAKE_STEMS:
        return "pick"
    return ph


def split_command_segments(text: Any) -> list[str]:
    src = re.sub(r"^\s*(?:pad|controller|gamepad)\b[:\s]*", "", str("" if text is None else text).strip(), flags=re.I)
    return [s.strip() for s in _CHAIN_SPLIT.split(src) if s and s.strip()]


def _strip_det(name: str) -> str:
    return re.sub(r"[.!?]+$", "", re.sub(r"^(?:the|my|a|an)\s+", "", str(name or "").lower())).strip()


def _match_verb_prefix(words: list[str]) -> tuple[str, int] | tuple[None, int]:
    if not words:
        return None, 0
    joined = " ".join(words)
    for ph in _phrase_list():
        n = len(ph.split())
        if " ".join(words[:n]) == ph:
            return ph, n
    # Locative frame: a bare verb head + object + on/onto/in/into/at + place
    if len(words) >= 3 and words[1] in _PRONOUNS | _VERB_PARTICLES or (words and _is_ident_token(words[0])):
        # handled in parse_verb_segment
        pass
    return None, 0


def parse_verb_segment(seg: str, last_target: str | None = None, last_dest: str | None = None) -> dict[str, Any]:
    """A verb-headed segment -> action, target, optional dest; or a failed parse."""
    raw = str(seg or "").strip()
    # Underscored and glued verbs (put_down, putdown) are the same words as "put down".
    words = [w.lower() for w in re.sub(r"[.!?]+$", "", expand_put_down_words(raw)).split() if w]
    # drop leading particles
    while words and words[0] in _VERB_PARTICLES:
        words = words[1:]
    if not words:
        return {"words": raw, "error": f"parse failed: empty command segment", "action": "failed"}
    if words[0] in _GO_WORDS:
        g = parse_goal(raw)
        if g is None:
            return {"words": raw, "error": f"parse failed: '{raw}' is not a goal", "action": "failed"}
        if g.get("control"):
            return {**g, "words": raw}
        if g.get("action") == "failed":
            return g
        return g
    ph, n = _match_verb_prefix(words)
    if not ph:
        tph, tn = _match_trail_placement(words)
        if tph:
            ph, n = tph, tn
    locative = False
    dest = None
    obj_words: list[str]
    if ph:
        rest = words[n:]
        while rest and rest[0] in _VERB_PARTICLES:
            rest = rest[1:]
        # optional trailing particle already in phrase ('pick up')
        obj_words = list(rest)
    else:
        # General locative frame V (it|name) on Y, even if V is only used that way ('place').
        if len(words) >= 3 and any(w in _LOCATIVE for w in words):
            ph = words[0]
            obj_words = words[1:]
            locative = True
        else:
            return {
                "words": raw,
                "error": f"parse failed: '{words[0]}' is not a pad or goal action",
                "action": "failed",
                "target": None,
            }
    # "pick it up": a trailing particle belongs to the verb, not the name.
    if obj_words and obj_words[-1] in _TRAIL_PARTICLES:
        if ph and (ph.split()[-1] != obj_words[-1]):
            ph = (ph + " " + obj_words[-1]).strip()
        obj_words = obj_words[:-1]
    # Split locative tail: (object) on (dest)
    dest = None
    obj = None
    for i, w in enumerate(obj_words):
        if w in _LOCATIVE:
            obj = _strip_det(" ".join(obj_words[:i]))
            dest = _strip_det(" ".join(obj_words[i + 1:]))
            locative = True
            break
    if dest is None:
        obj = _strip_det(" ".join(obj_words))
    if obj in _PRONOUNS:
        obj = last_target or ""
    if dest in _PRONOUNS:
        dest = last_dest or last_target
    if dest in {"here", "there"}:
        dest = last_dest or last_target
    loc = None
    dest_src = dest if dest else (" ".join(obj_words) if obj_words else "")
    if dest_src:
        loc = parse_locative_dest(dest_src, last_target or obj)
        if loc and loc.get("offset") and loc.get("target"):
            dest = loc["target"]
            locative = True
            if loc.get("object") and (not obj or obj in _PRONOUNS or dest in (obj or "")):
                obj = loc["object"]
            # If the dest leaked into the object ('it near the bed'), keep the held name.
            if obj and (dest in obj or loc.get("offset") in obj.split()):
                head = obj
                for marker in (" next to ", " alongside ", " beside ", " near ", " by "):
                    if marker in f" {head} ":
                        head = head.split(marker.strip())[0].strip()
                        break
                obj = last_target if (not head or head in _PRONOUNS) else _strip_det(head)
    # Placement-release at a known go-target is locative place, like "place it there".
    # A bare drop / let go stays a drop. last_target (a held object) is not a dest.
    if not dest and last_dest and is_placement_release_phrase(ph) and not is_canonical_drop_phrase(ph):
        dest = last_dest
    if dest and is_placement_release_phrase(ph) and not is_canonical_drop_phrase(ph):
        locative = True
    # A go-target like "near bed" is already a floor offset. Re-parse it so a
    # following bare "place" stays on the floor, not on the landmark furniture.
    # Bare furniture names ("bed", "window_right") are not offset phrases.
    dest_words = str(dest or "").replace("_", " ").split()
    if dest and (not loc or not loc.get("offset")) and _offset_at(dest_words)[0] >= 0:
        loc2 = parse_locative_dest(dest, last_target or obj)
        if loc2 and loc2.get("offset") and loc2.get("target"):
            loc = loc2
            dest = loc2["target"]
            locative = True
    action = normalize_command_action(ph, locative=locative)
    if locative and dest:
        out = {"words": raw, "target": dest, "action": "place", "object": obj or last_target, "reason": None}
        if loc:
            if loc.get("surface"):
                out["surface"] = loc["surface"]
            if loc.get("landmark"):
                out["landmark"] = loc["landmark"]
            if loc.get("offset"):
                out["offset"] = loc["offset"]
            if loc.get("surface") in _FLOOR_SURFACES or loc.get("surface") == "floor":
                out["action"] = "drop"
        return out
    if not obj and action != "drop":
        # A release can be bare ('let go'); a pick/touch needs a target.
        if action in {"pick", "touch", "look"} and last_target:
            obj = last_target
        elif action not in {"drop"}:
            return {"words": raw, "action": action, "target": last_target or "", "reason": None}
    # A bare drop has no target of its own; the go-goal keeps the destination.
    target = obj or ("" if action == "drop" else (last_target or ""))
    if action == "drop" and is_controller_or_body_part(target):
        target = ""
    if action == "place" and dest:
        return {"words": raw, "target": dest, "action": "place", "object": target, "reason": None}
    return {"words": raw, "target": target, "action": action, "reason": None}


# ASTRA_PAD_BUTTON_VERBS: "hold l1", "press r2", "hold r2 for 2 s" are pad inputs (a mode word plus a button name), not
# goals. The verb-chain parser took the mode word as the verb and the button as its thing, so a button hold became a
# failed goal. Words that are also plain English (up, left, stop, look...) are not counted as buttons here.
_BTN_MODE_WORDS = frozenset(_MODES)
_BTN_WORDS_NOT = frozenset({"up", "down", "left", "right", "stop", "put_down", "putdown", "look_closely", "options",
                            "share", "start", "select", "tp"})


def _btn_hold_text(text: Any) -> bool:
    if os.environ.get("ASTRA_PAD_BUTTON_VERBS", "0").strip() != "1":
        return False
    w = str("" if text is None else text).lower().split()
    if len(w) < 2 or w[0] not in _BTN_MODE_WORDS:
        return False
    if w[1] not in ALIAS or w[1] in _BTN_WORDS_NOT:
        return False
    rest = " ".join(w[2:])
    return not rest or re.fullmatch(r"for [0-9.]+ ?(s|sec|secs|second|seconds)?", rest) is not None


def parse_command_chain(text: Any) -> dict[str, Any]:
    """Split a body command into ordered goals (and leftover pad inputs).

    Each segment has a real action and target. Pronouns resolve to the last
    named target. A segment with an unknown verb is a failed parse receipt.
    """
    src = str("" if text is None else text).strip()
    segs = split_command_segments(src)
    goals: list[dict[str, Any]] = []
    errors: list[str] = []
    last = ""
    last_place = ""
    failed: list[dict[str, Any]] = []
    i = 0
    while i < len(segs):
        seg = segs[i]
        # put_down / putdown is a drop of the held slot, never the PUTDOWN control.
        # A leading pad control (R1, X, ...) stays a pad input.
        canon = expand_put_down_words(seg)
        head = (canon.split() or [""])[0].lower()
        is_go = head in _GO_WORDS
        ph, _n = _match_verb_prefix([w.lower() for w in canon.split()])
        is_verb = bool(ph) or (
            len(canon.split()) >= 3 and any(w.lower() in _LOCATIVE for w in canon.split())
        )
        orig_head = (seg.split() or [""])[0].lower()
        alias = ALIAS.get(orig_head)
        if _btn_hold_text(seg):
            i += 1   # a button hold/press: left for the pad parse (ASTRA_PAD_BUTTON_VERBS)
            continue
        if alias == "PUTDOWN":
            is_verb = True
        if alias and alias != "PUTDOWN" and not is_go and not is_verb:
            # leftover pad inputs collected later
            i += 1
            continue
        # ASTRA_PAD_CHAIN_SHORTHAND (2 Dec 2026, default on, 0 = off): 'look' is the pad shorthand for r3+rs
        # (head and eyes), not a chain verb. Live 16:36-16:44 GMT: 'look ball' produced the look inputs (R3+RS, notes
        # named the ball) and also logged "parse failed: 'look' is not a pad or goal action", so she kept repeating it.
        # 'look closely' stays a verb phrase and is unchanged.
        if (os.environ.get("ASTRA_PAD_CHAIN_SHORTHAND", "1").strip() != "0"
                and orig_head in SHORTHAND and not is_go and not is_verb):
            i += 1
            continue
        g = parse_verb_segment(seg, last_target=last, last_dest=last_place or None)
        if g.get("control"):
            goals.append(g)
            i += 1
            continue
        if g.get("action") == "failed" or g.get("error"):
            errors.append(g.get("error") or f"parse failed: '{seg}'")
            failed.append(g)
            i += 1
            continue
        if is_go and g.get("target") and g["target"] not in _PRONOUNS:
            last_place = g["target"]
        elif g.get("action") == "place" and g.get("target") and g["target"] not in _PRONOUNS:
            last_place = g["target"]
        if g.get("action") == "pick" and g.get("target") and g["target"] not in _PRONOUNS:
            last = g["target"]
        elif g.get("object") and g["object"] not in _PRONOUNS:
            last = g["object"] or last
        elif g.get("target") and g["target"] not in _PRONOUNS and g.get("action") and g["action"] != "place" and not is_go:
            last = g["target"]
        # Fold a following verb that refers to this go-target ('go ball' + 'drop it').
        if g.get("target") and (not g.get("action") or g.get("action") is None) and i + 1 < len(segs):
            # last is the held thing; the go-target is the dest for a place,
            # the thing only for pick/touch/look. Do not pass the dest as last_target.
            nxt = parse_verb_segment(segs[i + 1], last_target=last or None, last_dest=last_place or g["target"])
            if nxt.get("action") in {"pick", "touch", "look"} and (
                not nxt.get("target") or nxt["target"] in _PRONOUNS
            ):
                nxt = parse_verb_segment(
                    segs[i + 1], last_target=last or g["target"], last_dest=last_place or g["target"]
                )
            if nxt.get("action") == "place":
                dest_n = str(nxt.get("target") or "").replace("_", " ").strip().lower()
                obj_n = str(nxt.get("object") or "").replace("_", " ").strip().lower()
                if not obj_n or obj_n == dest_n:
                    nxt = dict(nxt)
                    nxt["object"] = last or None
            if nxt.get("action") and nxt.get("action") != "failed" and not nxt.get("control"):
                same = (not nxt.get("target") or nxt["target"] in _PRONOUNS or nxt["target"] == g["target"]
                        or nxt.get("object") in {g["target"], None, ""})
                # 'put it on the desk' after 'go ball' is a NEW goal (dest != ball)
                if nxt.get("action") == "place" and nxt.get("target") and nxt["target"] != g["target"]:
                    goals.append(g)
                    if nxt.get("object"):
                        last = nxt["object"]
                    goals.append(nxt)
                    i += 2
                    continue
                if same or nxt.get("action") in {"drop", "pick", "touch", "look"} and (
                    not nxt.get("target") or nxt["target"] in _PRONOUNS or nxt["target"] == g["target"]
                ):
                    g = dict(g)
                    g["action"] = nxt["action"]
                    if nxt.get("object"):
                        g["object"] = nxt["object"]
                    if nxt.get("action") == "place":
                        g["target"] = nxt["target"]
                        g["object"] = nxt.get("object") or g.get("object") or last or None
                    g["words"] = (g.get("words") or seg) + " and " + segs[i + 1]
                    goals.append(g)
                    if g.get("action") == "place":
                        if g.get("object") and g["object"] not in _PRONOUNS:
                            last = g["object"]
                    elif g.get("target") and g["target"] not in _PRONOUNS:
                        last = g["target"]
                    i += 2
                    continue
        # A bare verb with a named target and no go-head is still a walk-then-act goal.
        if not is_go and g.get("action") and g.get("action") != "failed":
            if not g.get("target") and last:
                g = dict(g)
                g["target"] = last
            if g.get("target"):
                last = g.get("object") or g["target"]
        goals.append(g)
        i += 1
    return {"goals": goals, "errors": errors, "failed": failed, "segments": segs, "words": src}



def current_turn_user_text() -> str:
    """The latest user chat line of this run, so a world touch can see hold intent."""
    path = Path(__file__).with_name("conversations.jsonl")
    last = ""
    try:
        with path.open(encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                if isinstance(d, dict) and str(d.get("sender") or "") == "user":
                    last = str(d.get("text") or "")
    except OSError:
        return last
    return last


def _hold_parse_candidates(text: Any) -> list[str]:
    """Full text, the part after a label colon, and the slice from the first take-class verb."""
    src = str("" if text is None else text).strip()
    out: list[str] = []
    if src:
        out.append(src)
    if ":" in src:
        tail = src.split(":", 1)[1].strip()
        if tail and tail not in out:
            out.append(tail)
    # Resume at the first take-class verb so a leading 'please' or name does not drop the pick.
    words = src.split()
    for i, w in enumerate(words):
        ph, _n = _match_verb_prefix([x.lower() for x in words[i:]])
        if ph and (ph in _TAKE_STEMS or ph in ("pick up", "pick")):
            frag = " ".join(words[i:])
            if frag and frag not in out:
                out.append(frag)
            break
    return out


def hold_intent_targets(text: Any = None) -> set[str]:
    """Thing ids this text asked to pick up / take / grab / lift / carry (pad take-class)."""
    if text is None:
        text = current_turn_user_text()
    found: set[str] = set()
    for cand in _hold_parse_candidates(text):
        chain = parse_command_chain(cand)
        for g in chain.get("goals") or []:
            if g.get("action") != "pick":
                continue
            t = g.get("target") or g.get("object")
            if t and t not in _PRONOUNS:
                found.add(str(t).strip().lower())
    return found


def _hold_object_words(target: str) -> list[str]:
    """The held thing's words, stopping at a locative (to / on / onto / ...)."""
    stop = _LOCATIVE | {"to", "toward", "towards", "from", "then"}
    skip = {"the", "a", "an"}
    out: list[str] = []
    for w in target.replace("_", " ").split():
        if w in stop:
            break
        if w in skip:
            continue
        out.append(w)
    return out


def turn_asks_hold(identity: Any, text: Any = None) -> bool:
    """True when this turn's take-class request is for this thing (word match, not a substring)."""
    tid = str(identity or "").strip().lower().replace("_", " ")
    if not tid:
        return False
    id_words = [w for w in tid.split() if w]
    for target in hold_intent_targets(text):
        words = _hold_object_words(target)
        if not words:
            continue
        t = " ".join(words)
        if tid == t or tid in words or t in {tid} or words[-1] == id_words[-1]:
            # last content word matches (wooden ball -> ball) without eating a dest
            if words[-1] == id_words[-1] or tid == t or tid in words:
                return True
    return False


def take_parse_failures() -> list[str]:
    out = list(_PARSE_FAILS)
    _PARSE_FAILS.clear()
    return out


# ---------------------------------------------------------------- goals (v2), same grammar as the page
_GOAL_HEAD = re.compile(r'^(?:go|walk|head|run|move)\b\s*', re.I)
_GOAL_LEAD = re.compile(r'^(?:(?:over|out|back|up|down|across)\s+)?(?:to|towards|toward|into|onto|at)\s+', re.I)
_GOAL_REASON = re.compile(r'\s(?:because|so|to|for|in order to)\s', re.I)
_GOAL_ACTION = re.compile(r'\b(?:and|then)\s+(pick|take|grab|touch|sit|lie|open|close|switch|read|write|push|use|look)\b', re.I)
# repeat_fix_r18 (ASTRA_PAD_TRUE_USE, only "1"; Jasper t1021u): sleep and fill are goal actions too, an 'and <word>' that is
# not one is said back, and 'rs right 90' turns 90 degrees. Off: the line above and everything below run as before.
_GOAL_ACTION_TU = re.compile(r'\b(?:and|then)\s+(pick|take|grab|touch|sit|lie|sleep|open|close|switch|read|write|push|use|look|fill)\b', re.I)
_GOAL_ANY_AND = re.compile(r'\b(and|then)\s+([a-z]+)', re.I)


def true_use_on() -> bool:
    return os.environ.get('ASTRA_PAD_TRUE_USE', '0') == '1'
_GOAL_STOP = re.compile(r'\s(?:and|then)\s|,', re.I)


def parse_goal(text: Any) -> Optional[Dict[str, Any]]:
    """Her goal words -> {words, target, action, reason} | {control} | None. Her words are kept exactly."""
    src = re.sub(r'^\s*(?:pad|controller|gamepad)\b[:\s]*', '', str('' if text is None else text).strip(), flags=re.I)
    if re.match(r'^(?:go\s+)?resume\b', src, re.I):
        return {'control': 'resume'}
    if re.match(r'^(?:drop|forget|cancel)\s+(?:the\s+|my\s+)?goal\b', src, re.I):
        return {'control': 'drop'}
    if not _GOAL_HEAD.match(src):
        return None
    words = src
    rest = _GOAL_LEAD.sub('', _GOAL_HEAD.sub('', src, count=1), count=1)
    reason = None
    rm = _GOAL_REASON.search(' ' + rest)
    if rm:
        reason = (' ' + rest)[rm.start() + 1:].strip()
        rest = (' ' + rest)[:rm.start()].strip()
    # Arrival action: the longest derived verb phrase after and/then, not a
    # hardcoded list (which used to miss drop / let go / put down / place).
    action = None
    object_ = None
    sm_pre = _GOAL_STOP.search(rest)
    go_rest = (rest[:sm_pre.start()] if sm_pre else rest)
    go_rest = re.sub(r'[.!?]+$', '', re.sub(r'^(?:the|my|a|an)\s+', '', go_rest.lower())).strip()
    and_m = re.search(r'\b(?:and|then)\s+(.+)$', rest + ' ' + (reason or ''), re.I)
    if and_m:
        tail = and_m.group(1).strip()
        parsed = parse_verb_segment(tail, last_target=None, last_dest=go_rest or None)
        if parsed.get("action") == "failed" or parsed.get("error"):
            err = parsed.get("error") or f"parse failed: '{tail}' is not a pad or goal action"
            _PW_NOTES.append(err)
            _PARSE_FAILS.append(err)
            action = "failed"
        else:
            action = parsed.get("action")
            object_ = parsed.get("object")
            # 'go desk and put it on the desk' / 'go ball and drop it': the
            # walk target stays the destination of a place, else the go-target.
            if action in {"place", "drop"} and parsed.get("target"):
                # Target of the walk is the place; the held object is 'object'.
                # parse_goal still cuts the go-target at and/then below.
                object_ = parsed.get("object")
                # Keep dest on the goal so a later chain can use it.
                dest_for_place = parsed.get("target")
                loc_fields = {k: parsed[k] for k in ("surface", "landmark", "offset") if parsed.get(k)}
            else:
                dest_for_place = None
                loc_fields = {}
    else:
        dest_for_place = None
        loc_fields = {}
    sm = _GOAL_STOP.search(rest)
    if sm:
        rest = rest[:sm.start()]
    target = re.sub(r'[.!?]+$', '', re.sub(r'^(?:the|my|a|an)\s+', '', rest.lower())).strip()
    if action in {"place", "drop"} and dest_for_place:
        # The walk target is the place; do not treat that place as the held object.
        if not object_ and target and target != dest_for_place:
            object_ = target
        elif not object_:
            object_ = None
        target = dest_for_place
    if _pw().goal_on():   # pad_words_pkg (ASTRA_PAD_GOAL_WORDS): 'go tree4 pick', 'go bed 19.1m and sit'
        target, _pw_act = _pw().goal_target(target)
        action = action or _pw_act
        if action in ('grab', 'take'):
            action = 'pick'
    if target and _pw().names_on():   # pad_words_pkg (ASTRA_PAD_NAME_MAP): 'garden door' -> door
        _pw_got, _pw_how = _pw().resolve(target)
        if _pw_got:
            _PW_NOTES.append(_pw().name_note(target, _pw_got, _pw_how))
            target = _pw_got
    if not target:
        return None
    if action in ('grab', 'take', 'pick up', 'lift', 'carry', 'reach'):
        action = 'pick'
    out = {'words': words, 'target': target, 'action': action, 'reason': reason}
    if object_:
        out['object'] = object_
    if loc_fields:
        out.update(loc_fields)
    return out


_UNITS = {'s', 'sec', 'secs', 'second', 'seconds'}
_DEGW = {'\u00b0', 'deg', 'degs', 'degree', 'degrees'}
_DIRS = {'forward': (0, 1), 'fwd': (0, 1), 'ahead': (0, 1), 'back': (0, -1), 'backward': (0, -1), 'backwards': (0, -1),
         'left': (-1, 0), 'right': (1, 0), 'up': (0, 1), 'down': (0, -1)}
_UNTIL_SKIP = {'near', 'at', 'reach', 'reaching', 'the', 'my', 'i', 'am', "i'm", 'to'}
_DEG_TOK = re.compile(r'^(-?\d+(?:\.\d+)?)(\u00b0|deg|degs|degrees)$')


def _read_tail(rest: List[str]) -> Dict[str, Any]:
    out: Dict[str, Any] = {'nums': [], 'words': [], 'for_t': None, 'until': None, 'angle': None, 'dirs': []}
    i = 0
    while i < len(rest):
        t = rest[i].lower()
        n = _num(t)
        if _pw().durations_on():   # pad_words_pkg (ASTRA_PAD_DURATIONS): '3s', 'for 3s', '3sec'
            _pw_tt = _pw().time_tok(rest[i + 1]) if (t == 'for' and i + 1 < len(rest)) else _pw().time_tok(t)
            if _pw_tt is not None:
                out['for_t'] = _pw_tt
                i += 2 if t == 'for' else 1
                continue
        if t == 'until' and _pw().names_on():   # pad_words_pkg (ASTRA_PAD_NAME_MAP): the whole name after 'until near'
            _pw_ws = ' '.join(x for x in rest[i + 1:] if x.lower() not in _UNTIL_SKIP)
            _pw_got, _pw_how = _pw().resolve(_pw_ws) if _pw_ws else (None, '')
            if _pw_got:
                _PW_NOTES.append(_pw().name_note(_pw_ws, _pw_got, _pw_how))
                out['until'] = {'near': _pw_got}
                break
        if t == 'for' and i + 1 < len(rest) and _num(rest[i + 1]) is not None:
            out['for_t'] = _num(rest[i + 1])
            i += 1
            if i + 1 < len(rest) and rest[i + 1].lower() in _UNITS:
                i += 1
            i += 1
            continue
        if t == 'until':
            ws = [x.lower() for x in rest[i + 1:] if x.lower() not in _UNTIL_SKIP]
            if ws:
                out['until'] = {'near': ws[0]}
            break
        dm = _DEG_TOK.match(t)
        if dm:
            out['angle'] = float(dm.group(1))
        elif n is not None and i + 1 < len(rest) and rest[i + 1].lower() in _DEGW:
            out['angle'] = n
            i += 1
        elif n is not None:
            out['nums'].append(n)
        elif t in _DIRS:
            out['dirs'].append(t)
        elif t not in _UNITS:
            out['words'].append(t)
        i += 1
    return out


# repeat_fix_r14 (Wren, 1 Nov 2026; Jasper t1010u). Seen 31 Oct - 1 Nov GMT: "pad look crystal0, touch diary" -> "'touch' is
# not a control on the pad", with no word of what is. ASTRA_PAD_SEEN_NAMES (ON only when exactly "1"): that reply also
# names the real controls, and for a body word (touch, pick, sit...) the control that does it. Plain facts; nothing is
# sent in its place and nothing else in the line changes. Off: '' and the reply is as before.
R14_CONTROLS = ('LS, RS, look, R2, X, R1, SQ, TRI, O (stop), L1, L2, L3, R3, UP, DOWN, LEFT, RIGHT, START, SELECT, '
                'TOUCHPAD, put_down')
R14_DOES = {'touch': 'X', 'feel': 'X', 'stroke': 'X', 'pat': 'X', 'poke': 'X', 'pet': 'X',
            'pick': 'R1', 'take': 'R1', 'grab': 'R1', 'carry': 'R1', 'lift': 'R1', 'drop': 'release r1',
            'sit': 'SQ', 'lie': 'SQ', 'open': 'SQ', 'close': 'SQ', 'switch': 'SQ', 'read': 'SQ', 'write': 'SQ',
            'push': 'SQ', 'use': 'SQ', 'jump': 'TRI', 'hop': 'TRI', 'crouch': 'hold L1', 'kneel': 'hold L1',
            'bend': 'L2', 'lean': 'L2', 'wave': 'UP', 'nod': 'DOWN', 'point': 'LEFT', 'bow': 'RIGHT', 'stand': 'START',
            'walk': 'LS forward', 'turn': 'RS left|right'}


def _not_control_fact(tok: str, rest: List[str]) -> str:
    if os.environ.get('ASTRA_PAD_SEEN_NAMES', '0') != '1':
        return ''
    ctl = R14_DOES.get(str(tok).lower())
    out = ' ('
    if ctl:
        thing = ' '.join(x for x in rest if x.lower() not in ('the', 'my', 'a', 'an', 'it', 'at', 'on'))
        if ctl in TARGETED:
            out += f"{tok} is {ctl} <thing>" + (f", here '{ctl} {thing}'" if thing else '')
            if _GOAL_VERB_ONLY.match(str(tok)):
                out += f"; 'go <thing> and {str(tok).lower()}' walks there first"
        else:
            out += f"{tok} is {ctl}"
        out += '; '
    if ctl == 'X' and self_touch_on():   # repeat_fix_r16: the own-body form too
        out += "my own body: 'touch my <part>' (X self <part>), e.g. 'touch my face'; "
    return out + 'the controls are ' + R14_CONTROLS + "; a goal is 'go <thing or place>')"


# repeat_fix_r16 (Grok Bot for Jasper, 1 Nov 2026; t1013u "Fix the pad for self touch"). Seen 1 Nov 01:27-01:30 GMT: "go mirror
# touch own face" 14 times; the goal reader found "mirror" inside the words, "touch own face" was dropped without a word, and
# each reply was only "already at mirror; no walk was started". The pad's own-body touch was written only as "X self <part>".
# ASTRA_PAD_SELF_TOUCH (ON only when exactly "1"): "touch my face", "touch own face", "touch myself on the arm", "pat my head",
# "stroke my left forearm" (and "X my face") become the existing "X self <part>" input, which the page sends to the same
# _touchSelf as the touch_self tool (same hold, same awake rule, the same eased touch need). After a go ("go mirror touch own
# face", "go mirror and touch my face") the go is the goal and the touch is written after it (sent on arrival, or at once
# when already there). A body word that is not a touchable part gets one plain line with the parts. The round-14 "touch is
# X <thing>" line also names the own-body form. Off: '' / None everywhere below and every line is read as before.
def self_touch_on() -> bool:
    return os.environ.get('ASTRA_PAD_SELF_TOUCH', '0') == '1'


R16_PARTS = ('forehead', 'cheek_left', 'cheek_right', 'chin', 'neck', 'chest', 'belly', 'hip_left', 'hip_right',
             'thigh_left', 'thigh_right', 'knee_left', 'knee_right', 'upper_arm_left', 'upper_arm_right',
             'forearm_left', 'forearm_right', 'hand_left', 'hand_right', 'palm_left', 'palm_right')   # astra_self_touch.mjs SELF_PARTS
R16_ALIAS = {'face': 'cheek_right', 'cheek': 'cheek_right', 'head': 'forehead', 'throat': 'neck', 'breast': 'chest',
             'stomach': 'belly', 'tummy': 'belly', 'hip': 'hip_right', 'thigh': 'thigh_right', 'knee': 'knee_right',
             'arm': 'forearm_left', 'forearm': 'forearm_left', 'hand': 'hand_left', 'palm': 'palm_left',
             'upper_arm': 'upper_arm_left', 'back_of_hand': 'hand_left'}   # PART_ALIASES there, and the plain two-word forms
R16_PARTS_LINE = ('the parts my hand can touch: forehead, cheek, chin, neck, chest, belly, hip, thigh, knee, upper arm, '
                  'forearm, hand (its back), palm; left or right picks the side (face = right cheek, arm = left forearm)')
R16_BODY_WORDS = {'nose', 'mouth', 'lips', 'lip', 'ear', 'ears', 'eye', 'eyes', 'eyebrow', 'hair', 'shoulder', 'shoulders',
                  'back', 'leg', 'legs', 'foot', 'feet', 'toe', 'toes', 'finger', 'fingers', 'wrist', 'elbow', 'lap',
                  'waist', 'side', 'body', 'skin', 'jaw', 'temple', 'collarbone', 'ribs', 'heart', 'shin', 'ankle'}
_R16_VERB = r'(?:touch|feel|stroke|pat|rub|caress|x)'
_R16_OWNER = r'(?:(?:my|her)\s+own|myself|my|own|self)'
_R16_SEG = re.compile(r'^(?:(?:hold|press|tap)\s+)?(' + _R16_VERB + r')\s+(?:on\s+|at\s+)?(' + _R16_OWNER + r')\b\s*(.*?)\s*[.!?]*$', re.I)
_R16_IN_GOAL = re.compile(r'\s(?:(?:and|then)\s+)?((?:touch|feel|stroke|pat|rub|caress)\s+(?:on\s+|at\s+)?' + _R16_OWNER + r'\b.*)$', re.I)


def r16_part(words: Any) -> Tuple[Optional[str], str]:
    """Her words for a part of her own body -> (SELF_PARTS key, '') or (None, the words she used)."""
    toks = [t for t in re.split(r'[\s_-]+', str(words or '').lower()) if t and t not in ('the', 'my', 'own', 'of', 'a')]
    side = next((t for t in toks if t in ('left', 'right')), None)
    toks = [t for t in toks if t not in ('left', 'right')]
    base = '_'.join(toks)
    if base not in R16_PARTS and base not in R16_ALIAS and base.endswith('s') and (base[:-1] in R16_ALIAS or base[:-1] in R16_PARTS):
        base = base[:-1]   # cheeks, arms, hands, knees
    key = None
    if side and base + '_' + side in R16_PARTS:
        key = base + '_' + side
    elif base in R16_PARTS:
        key = base
    elif base in R16_ALIAS:
        key = R16_ALIAS[base]
        if side and re.search(r'_(left|right)$', key):
            key = re.sub(r'_(left|right)$', '_' + side, key)
    return (key, '') if key else (None, ' '.join(([side] if side else []) + toks))


def r16_name(key: str) -> str:
    """'forearm_left' -> 'left forearm'."""
    m = re.match(r'^(.*)_(left|right)$', key)
    return (m.group(2) + ' ' + m.group(1).replace('_', ' ')) if m else key.replace('_', ' ')


# ASTRA_TOUCH_PART_ROUTE (Wren, 18 Nov 2026, planned with Astra; only "1" turns it on; needs ASTRA_PAD_SELF_TOUCH).
# A plain 'touch chest' / 'x left palm' / 'touch palms' names a part of her own body, not a thing in the room: it is read as
# 'touch my <part>' (touch_self). Her choices: a body-part word wins over a room thing of the same name (the thing is
# reached with hand_contact <id>); a part with no side takes the existing default side (the hand is the body's pick,
# else the nearer arm); she is told once per session. Off: none of this runs.
def part_route_on() -> bool:
    return os.environ.get('ASTRA_TOUCH_PART_ROUTE', '0') == '1'


_R16_ROUTE_SEG = re.compile(r'^((?:hold|press|tap)\s+)?(' + _R16_VERB + r')\s+(?:on\s+|at\s+)?(.+?)\s*[.!?]*$', re.I)
_ROUTE_GUT = re.compile(r'\b(?:gut|guts|abdomen)\b', re.I)
_ROUTE_FILLER = ('for', 's', 'sec', 'secs', 'second', 'seconds', 'on', 'at', 'gently', 'softly', 'lightly', 'stroke', 'pat', 'the')
_ROUTE_TOLD: List[bool] = [False]   # said once per server run


def route_key(words: Any) -> Optional[str]:
    """SELF_PARTS key for her plain words ('chest', 'left palm', 'palms', 'gut'), or None."""
    key, _ = r16_part(_ROUTE_GUT.sub('belly', str(words or '')))
    return key


def _route_convert(seg: str) -> Optional[str]:
    """'touch chest' -> 'touch my chest' when the words name a body part of hers; None otherwise (read as before)."""
    m = _R16_ROUTE_SEG.match(str(seg or '').strip())
    if not m:
        return None
    pre, verb, rest = m.group(1) or '', m.group(2), m.group(3)
    if re.match(r'^(?:my|her|own|self|myself)\b', rest, re.I):
        return None
    probe = re.sub(r'\bwith\s+(?:the\s+|my\s+)?(?:left|right)\s+hand\b', ' ', rest, flags=re.I)
    ws = [w for w in probe.split() if _num(w) is None and not re.match(r'^\d+(?:\.\d+)?(?:s|sec|secs)$', w, re.I)
          and w.lower() not in _ROUTE_FILLER]
    if not ws or route_key(' '.join(ws)) is None:
        return None
    return pre + verb + ' my ' + _ROUTE_GUT.sub('belly', rest)


def _route_side(key: str, hand: Optional[str], words: str) -> str:
    """A part she gave no side for goes to the side the named hand is not on; no hand named: the default stays."""
    said_side = any(t in ('left', 'right') for t in re.split(r'[\s_-]+', str(words or '').lower()))
    if hand in ('left', 'right') and not said_side and re.search(r'_(left|right)$', key):
        return re.sub(r'_(left|right)$', '_' + ('left' if hand == 'right' else 'right'), key)
    return key


def route_told(notes: Any) -> None:
    """The line is spent only when it is in a reply that goes out (fix1, 18 Nov 2026: the pad parse runs r16_seg several
    times per command, pre-checks included, and their notes are cleared)."""
    if any('was sent to my own body' in str(n) for n in (notes or [])):
        _ROUTE_TOLD[0] = True


def route_note(orig: str, key: str) -> str:
    """The one plain line, once per server run; '' afterwards."""
    if _ROUTE_TOLD[0]:
        return ''
    return (f"'{orig}' was sent to my own body, as a touch of my {r16_name(key)}: a body-part word goes to my own body "
            "first ('touch my <part>' says the same); a room thing with that name is reached with hand_contact <id>")


def r16_seg(seg: str) -> Tuple[Optional[str], Optional[str]]:
    """(the same input written 'x self <part> ...', None), (None, a plain line why nothing was sent), or (None, None) when
    the words are not a touch of her own body (they are then read exactly as before)."""
    if not self_touch_on():
        return None, None
    m = _R16_SEG.match(str(seg or '').strip())
    _routed = None
    if not m and part_route_on():   # ASTRA_TOUCH_PART_ROUTE: 'touch chest' is 'touch my chest'
        _rc = _route_convert(seg)
        if _rc:
            _routed = str(seg or '').strip()
            seg = _rc
            m = _R16_SEG.match(seg.strip())
    if not m:
        return None, None
    verb, owner, rest = m.group(1).lower(), m.group(2).lower(), m.group(3)
    hold = re.match(r'^(?:hold|press|tap)\s', seg.strip(), re.I)
    words = rest.split()
    hand = None
    hm = re.search(r'\bwith\s+(?:the\s+|my\s+)?(left|right)\s+hand\b', rest, re.I)
    if hm:
        hand = hm.group(1).lower()
        words = (rest[:hm.start()] + ' ' + rest[hm.end():]).split()
    nums = [w for w in words if _num(w) is not None or re.match(r'^\d+(?:\.\d+)?(?:s|sec|secs)$', w, re.I)]
    words = [w for w in words if w not in nums and w.lower() not in ('for', 's', 'sec', 'secs', 'second', 'seconds', 'on', 'at', 'gently', 'softly', 'lightly')]
    motion = verb if verb in ('stroke', 'pat') else None
    if words and words[-1].lower() in ('stroke', 'pat'):
        motion = words.pop().lower()
    if not words:
        return None, f"'{seg.strip()}': which part of my body was not said; " + R16_PARTS_LINE
    key, said = r16_part(' '.join(words))
    if key is None:
        if owner == 'my' and said not in R16_BODY_WORDS and verb != 'x':
            return None, None   # 'touch my diary': not her body; read as before
        return None, f"'{seg.strip()}': {said or 'that'} is not a part my hand can touch; nothing was sent; " + R16_PARTS_LINE
    if _routed:   # ASTRA_TOUCH_PART_ROUTE
        key = _route_side(key, hand, ' '.join(words))
        _rn = route_note(_routed, key)
        if _rn and _rn not in _PW_NOTES:
            _PW_NOTES.append(_rn)
    out = 'x self ' + key + (' ' + motion if motion and self_stroke_on() else '') + (' ' + hand if hand else '')
    if nums:
        out += ' ' + re.sub(r'(?i)(s|sec|secs)$', '', nums[0])
    if motion and not self_stroke_on():
        note = f"'{seg.strip()}': sent as a touch of my {r16_name(key)} ({motion} as a motion is not switched on on this run)"
        if note not in _PW_NOTES:
            _PW_NOTES.append(note)
    return (('hold ' if hold and hold.group(0).lower().startswith('hold') else '') + out), None


def r16_split_goal(segs: List[str]) -> Optional[str]:
    """'go mirror touch own face' -> ['go mirror', 'x self cheek_right'] in place; returns her words for the goal, or None."""
    if not self_touch_on():
        return None
    for k, sg in enumerate(segs):
        if not _GOAL_HEAD.match(sg):
            continue
        m = _R16_IN_GOAL.search(sg)
        if not m:
            continue
        head = sg[:m.start()].strip()
        after_go = _GOAL_LEAD.sub('', _GOAL_HEAD.sub('', head, count=1), count=1)
        if _GOAL_REASON.search(' ' + after_go + ' '):
            continue   # the touch words are part of her reason ('go mirror because I want to touch my face')
        conv, err = r16_seg(m.group(1))
        if conv is None and err is None:
            continue
        if not re.sub(r'(?i)^(?:go|walk|head|run|move)\b', '', head).strip():
            segs[k] = m.group(1)   # 'go touch my face': no place named; the touch alone
            return None
        segs[k:k + 1] = [head, m.group(1)]
        return sg
    return None


def _segment(seg: str) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    _r16_conv, _r16_err = r16_seg(seg)   # repeat_fix_r16 (ASTRA_PAD_SELF_TOUCH); (None, None) when off or not her own body
    if _r16_err:
        return None, _r16_err
    if _r16_conv:
        seg = _r16_conv
    w = seg.strip().split()
    mode = 'press'
    head0 = w[0].lower()
    if head0 in ('hold', 'press', 'tap', 'release'):
        mode = 'press' if head0 == 'tap' else head0
        w.pop(0)
    if not w:
        return None, f"'{seg}': no control named"
    tok = w[0].lower()
    parts = SHORTHAND.get(tok, tok).split('+')
    ctrls = [ALIAS.get(p) for p in parts]
    if any(c is None for c in ctrls):
        return None, f"'{w[0]}' is not a control on the pad" + _not_control_fact(tok, w[1:])   # repeat_fix_r14; '' when off
    main, withs = ctrls[-1], ctrls[:-1]
    inp: Dict[str, Any] = {'c': main, 'mode': mode, 'with': withs}
    _r22 = __import__('pad_start').fact(seg, main, withs, mode, w[1:])   # voice_start_sleep_r22_pkg (ASTRA_PAD_START_NO_STAND); None when off
    if _r22:
        return None, _r22
    _r17 = __import__('pad_slots').slot_fact(seg, main, withs, w[1:])   # repeat_fix_r17 (ASTRA_PAD_SLOT_NAMES); None when off
    if _r17:
        return None, _r17
    if main == 'RS' and 'R3' in withs and mode != 'release' and _pw().look_on():   # pad_words_pkg (ASTRA_PAD_LOOK_AT)
        _pw_lw = [x for x in w[1:] if x.lower() not in ('at', 'to', 'toward', 'towards', 'the', 'my', 'a', 'an')]
        if [x.lower() for x in _pw_lw] in (['closely'], ['close']):
            return {'c': 'TOUCHPAD', 'mode': 'press', 'with': []}, None
        if _pw_lw and not any(_num(x) is not None or x.lower() in _DIRS or x.lower() in _DEGW or x.lower() in _UNITS
                              or x.lower() in ('for', 'until') or _DEG_TOK.match(x.lower()) for x in _pw_lw):
            inp.update(mode='axis', x=0, y=0, t=None, look_at=' '.join(_pw_lw))
            return inp, None
    nums: List[float] = []
    words: List[str] = []
    for t in w[1:]:
        v = _num(t)
        if v is not None:
            nums.append(v)
        else:
            words.append(t.lower())
    # v2: a stick or trigger with no time stays HELD until changed, released, O, a condition or an angle
    if main in STICKS:
        if mode == 'release':
            inp['mode'] = 'release'
            return inp, None
        tl = _read_tail(w[1:])
        _ph = _placeholder_fact(seg, main, tl)   # pad_reach_pkg; None unless ASTRA_PAD_PLACEHOLDER is "1"
        if _ph:
            return None, _ph
        _r10_note = __import__('beat_plain').stick_place_note(seg, main, tl)   # round 10 (ASTRA_STICK_PLACE_NOTE)
        if _r10_note:
            return None, _r10_note
        if (true_use_on() and main == 'RS' and tl['angle'] is None and tl['dirs'] and set(tl['dirs']) <= {'left', 'right'}
                and tl['nums'] and abs(tl['nums'][0]) > 1):   # repeat_fix_r18: 'rs right 90' is 90 degrees, not a stick amount
            _deg = min(360.0, abs(tl['nums'].pop(0)))
            tl['angle'] = _deg
            _PW_NOTES.append(f"'{seg}': {_deg:g} after {tl['dirs'][0]} read as degrees: the body turns {_deg:g} degrees, then stops")
        inp['mode'] = 'axis'
        if tl['dirs']:
            mag = _clamp(abs(tl['nums'][0]) if tl['nums'] else 1, 0, 1)
            x = sum(_DIRS[d][0] for d in tl['dirs'])
            y = sum(_DIRS[d][1] for d in tl['dirs'])
            inp['x'] = _clamp(x * mag, -1, 1)
            inp['y'] = _clamp(y * mag, -1, 1)
        else:
            inp['x'] = _clamp(tl['nums'][0] if len(tl['nums']) > 0 else 0, -1, 1)
            inp['y'] = _clamp(tl['nums'][1] if len(tl['nums']) > 1 else 0, -1, 1)
        if tl['angle'] is not None and main == 'RS':
            if not tl['dirs'] and inp['x'] == 0 and inp['y'] == 0:
                inp['x'] = -1 if tl['angle'] < 0 else 1
            inp['angle'] = min(360.0, abs(tl['angle']))
        t = tl['for_t'] if tl['for_t'] is not None else (None if tl['dirs'] else (tl['nums'][2] if len(tl['nums']) > 2 else None))
        inp['t'] = None if t is None else _clamp(t, 0.1, LIMITS['max_seconds'])
        if _pw().durations_on():   # pad_words_pkg (ASTRA_PAD_DURATIONS): degrees turn the body; with a time, over that time
            if main == 'LS' and tl['angle'] is not None and inp['y'] == 0 and inp['x'] != 0:
                main = inp['c'] = 'RS'
                inp['angle'] = min(360.0, abs(tl['angle']))
            if inp.get('angle') is not None and inp.get('t') is not None:
                _pw_sx = None if 'R3' in withs else _pw().spread_turn(inp['angle'], inp['t'])
                if _pw_sx is not None:
                    inp['x'] = _pw_sx if inp['x'] >= 0 else -_pw_sx
                    inp.pop('angle')
                else:
                    inp['t'] = None
        if tl['until'] and _IDENT.match(tl['until']['near']):
            inp['until'] = {'near': tl['until']['near']}
    elif main in TRIGGERS:
        tl = _read_tail(w[1:])
        inp['mode'] = 'release' if mode == 'release' else 'axis'
        inp['v'] = 0 if mode == 'release' else _clamp(tl['nums'][0] if tl['nums'] else 1, 0, 1)
        t = tl['for_t'] if tl['for_t'] is not None else (tl['nums'][1] if len(tl['nums']) > 1 else None)
        inp['t'] = None if (mode == 'release' or t is None) else _clamp(t, 0.1, LIMITS['max_seconds'])
    else:
        if nums:
            inp['t'] = _clamp(nums[0], 0.1, LIMITS['max_hold_seconds'])
        if not nums and _pw().durations_on():   # pad_words_pkg (ASTRA_PAD_DURATIONS): 'hold l1 3s', 'hold l1 for 3s'
            _pw_tt = next((_pw().time_tok(x) for x in words if _pw().time_tok(x) is not None), None)
            if _pw_tt is not None:
                inp['t'] = _clamp(_pw_tt, 0.1, LIMITS['max_hold_seconds'])
                words = [x for x in words if x != 'for' and _pw().time_tok(x) is None]
        _r11_hs = __import__('pad_hold_stick').note(seg, main, withs, words)   # round 11 (ASTRA_HOLD_STICK_PLACE); None when off
        if _r11_hs:
            if _r11_hs not in _PW_NOTES:
                _PW_NOTES.append(_r11_hs)
            words = []   # this note stands for the not-read one; the button input is sent exactly as before
        if words and not (main in TARGETED or any(c in TARGETED for c in withs)):
            _xw_note(seg, main, words)   # pad_route_end_pkg; nothing unless ASTRA_PAD_EXTRA_WORDS is "1"
        if main in TARGETED or any(c in TARGETED for c in withs):
            hand = next((x for x in words if x in ('left', 'right')), None)
            if hand:
                inp['hand'] = hand
            others = [x for x in words if x not in ('left', 'right', 'either')]
            others, verb_release = strip_action_verbs(others, main, withs)
            if verb_release:
                inp['mode'] = 'release'
            if others and others[0] == 'self':
                if len(others) > 1 and _IDENT.match(others[1]):
                    inp['self'] = True
                    inp['part'] = others[1]
                    if self_touch_on():   # repeat_fix_r16: a part the page has no point for gets the parts list here
                        _r16_k, _r16_said = r16_part(others[1])
                        if _r16_k is None:
                            return None, f"'{seg.strip()}': {others[1]} is not a part my hand can touch; nothing was sent; " + R16_PARTS_LINE
                    if len(others) > 2 and others[2] in ('stroke', 'pat') and self_stroke_on():
                        inp['motion'] = others[2]   # affective_touch_pkg: ASTRA_SELF_STROKE
                else:
                    return None, f"'{seg}': self needs a body part"
            elif others and _pw().names_on() and _pw_thing(others):   # pad_words_pkg (ASTRA_PAD_NAME_MAP)
                inp['arg'] = _pw_thing(others)
            elif others:
                if not _IDENT.match(others[0]):
                    return None, f"'{others[0]}' is not a thing name"
                inp['arg'] = others[0]
    return inp, None


def _xw_note(seg: str, main: str, words: List[str]) -> None:
    """pad_route_end_pkg (ASTRA_PAD_EXTRA_WORDS, only "1"): words after a button that takes no thing name were not read.
    One plain fact in the reply; the input itself is sent exactly as before."""
    if os.environ.get('ASTRA_PAD_EXTRA_WORDS', '0') != '1':
        return
    words = [x for x in words if x not in _UNITS and x not in ('for', 'and', 'then')]
    if not words:
        return
    note = f"not read: '{' '.join(words)}' in '{seg.strip()}' ({main} takes no thing name; inputs are split by commas)"
    if note not in _PW_NOTES:
        _PW_NOTES.append(note)


def parse(text: Any) -> Dict[str, List[Any]]:
    """Her pad words -> {'inputs': [...], 'errors': [...]}. Never raises. Same grammar as the page."""
    src = str('' if text is None else text).strip()
    src = re.sub(r'^\s*(?:pad|controller|gamepad)\b[:\s]*', '', src, flags=re.I)
    segs = [s for s in _SPLIT.split(src) if s]
    inputs: List[Dict[str, Any]] = []
    errors: List[str] = []
    for seg in segs:
        if len(inputs) >= LIMITS['max_inputs']:
            errors.append(f"more than {LIMITS['max_inputs']} inputs; the rest were not read")
            break
        inp, err = _segment(seg)
        if err:
            errors.append(err)
        else:
            inputs.append(inp)
    if not segs:
        errors.append('no input given')
    return {'inputs': inputs, 'errors': errors}


def input_seconds(inp: Dict[str, Any]) -> float:
    if inp.get('mode') == 'axis':
        return 0.0 if inp.get('t') is None else float(inp['t'])   # held: set, then the sequence moves on
    if inp.get('mode') == 'release':
        return 0.25
    if inp.get('with'):
        if inp.get('t'):
            return float(inp['t'])
        return 5.5 if 'L1' in inp['with'] else (5.0 if 'L2' in inp['with'] else 1.0)
    if inp.get('mode') == 'hold':
        return float(inp.get('t') or 0.3)
    if inp['c'] in ('X', 'R1', 'SQ'):
        return 0.4
    if inp['c'] == 'TRI':
        return 0.9
    if inp['c'] in ('UP', 'DOWN', 'LEFT', 'RIGHT'):
        return 1.6
    return 0.3


def plan_seconds(inputs: List[Dict[str, Any]]) -> float:
    t = 0.0
    for inp in inputs[:LIMITS['max_inputs']]:
        t += input_seconds(inp)
        if t >= LIMITS['max_seconds']:
            return LIMITS['max_seconds']
    return t


def _touches(inp: Dict[str, Any]) -> bool:
    return inp.get('c') == 'X'


def _asleep() -> bool:
    try:
        import object_touch  # noqa: PLC0415
        return bool(object_touch.asleep_or_resting())
    except Exception:  # noqa: BLE001
        return False


_LIMB_PART = {'arm': 'arm', 'hand': 'arm', 'shoulder': 'arm', 'elbow': 'arm', 'leg': 'leg', 'foot': 'leg', 'knee': 'leg', 'hip': 'leg'}
_LIMBS = ['left arm', 'right arm', 'left leg', 'right leg', 'head', 'trunk']
LIMB_HOLD_HELP = ("hold left arm|right arm|left leg|right leg|head|trunk|pose: a named hold, kept where it is; "
                  "the stuck reflex never undoes it; let go <limb> ends it")


def hold_yield_on() -> bool:
    return os.environ.get('ASTRA_HOLD_YIELD_REHOLD', '0').strip() == '1'


def limb_hold_chain_on() -> bool:
    """ASTRA_LIMB_HOLD_CHAIN (Wren, 2 Dec 2026; default on, "0" = as before). Overnight 1-2 Dec 271 of 432 body
    commands failed: 'hold left arm pose: cradle' and 'hold right leg, look closely' were read as goals to walk to an
    object called 'left arm pose: cradle' / 'right leg' ("go: no thing or place called ..."). Live 2 Dec 11:01,
    'hold left arm put_down' still fell through (the underscored verb was a leftover after the limb) and was read as
    a walk to 'left arm put'. The help line 'hold left arm|...|trunk|pose: a named hold' reads as if
    '<limb> pose: <name>' were a form. On: a limb is never a walk target; a hold that names a limb is a limb hold
    wherever it sits in the line; a leftover tool or verb written with an underscore (put_down, look_closely, or the
    glued form already in ALIAS, e.g. putdown) is not a walk target either; a limb plus a pose name is refused
    plainly (there are no named poses); and the help says so."""
    return os.environ.get('ASTRA_LIMB_HOLD_CHAIN', '1').strip() != '0'


_LIMB_HOLD_CHAIN_HELP = ("hold left arm (or right arm, left leg, right leg, head, trunk; 'hold pose' means all of them): "
                         "keeps that limb exactly where it is now - there are no named poses to hold")


def limb_hold_help() -> str:
    """ASTRA_HOLD_YIELD_REHOLD widens the named-hold help; otherwise the original sentence."""
    if limb_hold_chain_on():   # ASTRA_LIMB_HOLD_CHAIN: no '|pose:' that reads like '<limb> pose: <name>'
        mid = ("if something pushes it, it yields and holds again where it ends up, or lets go if that place is not stable; "
               if hold_yield_on() else "")
        return _LIMB_HOLD_CHAIN_HELP + "; " + mid + "the stuck reflex never undoes it; let go <limb> ends it"
    if hold_yield_on():
        return ("hold left arm|right arm|left leg|right leg|head|trunk|pose: a named hold, kept where it is; "
                "if something pushes it, it yields and holds again where it ends up, or lets go if that place is not stable; "
                "the stuck reflex never undoes it; let go <limb> ends it")
    return LIMB_HOLD_HELP


def limb_hold_on() -> bool:
    return os.environ.get('ASTRA_REFLEX_STUCK_RELEASE', '0').strip() == '1'


def parse_limb_hold(text: Any) -> Optional[Dict[str, Any]]:
    """ASTRA_REFLEX_STUCK_RELEASE: 'hold left arm' / 'let go of my head' -> {'on', 'limbs'}; None for anything else
    ('hold l1' stays a button). The same words the page reads (astra_reflexes.parseLimbHold)."""
    t = re.sub(r'^\s*(?:pad|controller|gamepad)\b[:\s]*', '', str('' if text is None else text), flags=re.I)
    t = re.sub(r'\s+', ' ', t.strip().lower()).rstrip('.!')
    m = re.match(r'^(hold|keep|brace|let go(?: of)?|release|unhold|relax)\s+(?:my\s+|the\s+)?(.+)$', t)
    if not m:
        return None
    w = m.group(2)
    s = re.match(r'^(left|right)\s+(arm|hand|shoulder|elbow|leg|foot|knee|hip)$', w)
    if s:
        limbs = [s.group(1) + ' ' + _LIMB_PART[s.group(2)]]
    elif w in ('head', 'neck'):
        limbs = ['head']
    elif w in ('trunk', 'back', 'torso', 'body'):
        limbs = ['trunk']
    elif w in ('both arms', 'arms', 'hands', 'both hands'):
        limbs = ['left arm', 'right arm']
    elif w in ('both legs', 'legs'):
        limbs = ['left leg', 'right leg']
    elif w in ('pose', 'still', 'position', 'everything', 'all limbs'):
        limbs = list(_LIMBS)
    else:
        return None
    return {'on': m.group(1) in ('hold', 'keep', 'brace'), 'limbs': limbs}


_LIMB_SEG = re.compile(
    r'^(hold|keep|brace|let go(?: of)?|release|unhold|relax)\s+(?:my\s+|the\s+)?'
    r'((?:left|right)\s+(?:arm|hand|shoulder|elbow|wrist|forearm|leg|foot|knee|hip|thigh|shin|calf|ankle)'
    r'|both arms|both hands|both legs|arms|hands|legs|head|neck|trunk|back|torso|pose|still|position|everything|all limbs)'
    r'\b\s*(.*)$')
_SEG_SPLIT = re.compile(r'\s*(?:,|;|\bthen\b)\s*')
# 08:21-09:41 live: 'hold right arm hold left arm hold trunk' (no commas) and 'hold left thigh' still went to 'go'.
_VERB_AGAIN = re.compile(r'\s+(?=(?:hold|keep|brace|let go|release|unhold|relax)\s)')
_PART_TO_LIMB = re.compile(r'\b(?:(thigh|shin|calf|ankle)|(wrist|forearm))\b')


def _tail_is_underscore_tool(tail: str) -> bool:
    """True when leftover words after a named limb include a tool or verb written with an underscore.

    'put_down' and 'look_closely' are the live cases; any snake_case token is treated the same, and so is
    the glued spelling of an underscored alias already in ALIAS ('putdown' for 'put_down').
    """
    if not tail:
        return False
    for tok in re.findall(r"[A-Za-z0-9_]+", tail):
        low = tok.lower()
        if "_" in low:
            return True
        if any("_" in k and k.replace("_", "") == low for k in ALIAS):
            return True
    return False


def _br_on() -> bool:
    try:
        import body_release  # noqa: PLC0415
        return body_release.on()
    except Exception:  # noqa: BLE001
        return False


def _br_has_release(segs) -> bool:
    try:
        import body_release  # noqa: PLC0415
        return body_release.has_release(segs)
    except Exception:  # noqa: BLE001
        return False


def _limb_hold_chain(text: Any) -> Optional[Tuple[Optional[Dict[str, Any]], List[str]]]:
    """ASTRA_LIMB_HOLD_CHAIN: (op, notes) when the line holds or lets go of a named limb anywhere in it;
    None (unchanged path) when no part of it names a limb."""
    t = re.sub(r'^\s*(?:pad|controller|gamepad)\b[:\s]*', '', str('' if text is None else text), flags=re.I)
    t = re.sub(r'\s+', ' ', t.strip())
    segs = [y for x in _SEG_SPLIT.split(t) if x and x.strip() for y in _VERB_AGAIN.split(x.strip()) if y and y.strip()]
    holds, notes, rest = [], [], []
    for sg in segs:
        low = sg.strip().lower().rstrip('.!')
        m = _LIMB_SEG.match(low)
        if not m:
            rest.append(sg.strip())
            continue
        tail = m.group(3).strip()
        if tail.startswith('pose') or tail.startswith(':'):
            notes.append(f"'{sg.strip()}' was not done: a hold names only the limb (for example 'hold "
                         f"{m.group(2)}') and keeps it exactly where it is now; there are no named poses to hold")
            continue
        # Empty leftover, or a trailing underscored tool/verb (put_down, look_closely, ...): this is a limb hold.
        # A thigh is a leg and a wrist an arm for the hold (the page knows arms and legs).
        if (not tail) or _tail_is_underscore_tool(tail):
            limb_line = f"{m.group(1)} {m.group(2)}"
            lh = parse_limb_hold(_PART_TO_LIMB.sub(lambda mm: 'leg' if mm.group(1) else 'arm', limb_line))
            if lh is not None:
                holds.append((sg.strip(), lh))
                if tail:
                    rest.append(tail)
                continue
        rest.append(sg.strip())
    if not holds and not notes:
        return None
    if holds and rest and _br_on() and _br_has_release(rest):   # ASTRA_BODY_RELEASE: the let go is sent, the limb hold is the part not done
        op, more = op_from(', '.join(rest))
        if op is not None:
            note = (f"'{', '.join(sg for sg, _lh in holds)}' was not done: it came in the same line as a let go; "
                    f"say it on its own line")
            return op, notes + [note] + list(more)
    if holds and rest:
        notes.append(f"'{', '.join(rest)}' was not done: it came in the same line as a limb hold; "
                     f"say it on its own line")
    if not holds:
        if rest:   # only refused pose-holds plus ordinary words: the ordinary words go as before
            op, more = op_from(', '.join(rest))
            return op, notes + list(more)
        return None, notes
    inputs = []   # in her order; neighbouring holds (or releases) go as one input, as a single 'hold' line does
    for _sg, lh in holds:
        mode = 'hold' if lh['on'] else 'release'
        if inputs and inputs[-1]['mode'] == mode:
            inputs[-1]['limbs'] += [x for x in lh['limbs'] if x not in inputs[-1]['limbs']]
        else:
            inputs.append({'c': 'LIMB', 'mode': mode, 'with': [], 'limbs': list(lh['limbs'])})
    if len(inputs) > 1:   # the page takes a limb hold only as the line's one input (astra_vessel_glb: inputs.length === 1)
        k = 0
        while k < len(holds) and holds[k][1]['on'] == holds[0][1]['on']:
            k += 1
        later = [sg for sg, _lh in holds[k:]]
        notes.append(f"'{', '.join(later)}' was not done: holding and letting go go on separate lines; say it on its own line")
        inputs = inputs[:1]
    op = {'op': 'pad', 'inputs': inputs, 'hold': 0.3}
    log('command', {'text': str(text)[:300], 'inputs': inputs, 'limb_hold_chain': True, 'notes': notes[:4]})
    op['words'] = _pad_words(text)
    if notes:
        op['pad_notes'] = notes[:6]
    return op, notes


def op_from(text: Any) -> Tuple[Optional[Dict[str, Any]], List[str]]:
    """(op, notes). op is None when nothing valid is left. Touch inputs are left out while asleep or
    resting, with the existing awake-only fact; every other input goes."""
    if not on():
        return None, ['the controller is not switched on on this run']
    if limb_hold_on():   # ASTRA_REFLEX_STUCK_RELEASE: a named limb hold goes to the page as one LIMB input
        lh = parse_limb_hold(text)
        if lh is not None:
            op = {'op': 'pad', 'inputs': [{'c': 'LIMB', 'mode': 'hold' if lh['on'] else 'release', 'with': [], 'limbs': lh['limbs']}],
                  'hold': 0.3}
            log('command', {'text': str(text)[:300], 'inputs': op['inputs']})
            op['words'] = _pad_words(text)
            return op, []
        if limb_hold_chain_on():   # ASTRA_LIMB_HOLD_CHAIN: a named limb is never a walk target
            lc = _limb_hold_chain(text)
            if lc is not None:
                return lc
    chain = parse_command_chain(text)
    fails = list(chain.get('errors') or []) + take_parse_failures()
    for err in fails:
        if err:
            log('outcome', {'outcome': 'failed', 'said': err, 'action': 'parse', 'target': 'pad'})
            if err not in _PW_NOTES:
                _PW_NOTES.append(err)
    goals = [g for g in (chain.get('goals') or []) if g and not g.get('control') and g.get('action') != 'failed']
    controls = [g for g in (chain.get('goals') or []) if g and g.get('control')]
    if controls and not goals:
        g = controls[0]
        op = {'op': 'pad', 'inputs': [], 'goal': g, 'hold': 0.6}
        op['words'] = _pad_words(text)
        log('command', {'text': str(text)[:300], 'goal': g, 'words': op['words']})
        return op, list(fails)
    # A go-headed line, or a verb-headed chain ('pick up the ball then put it on the desk').
    if goals:
        g = goals[0]
        op = {'op': 'pad', 'inputs': [], 'goal': g, 'hold': 0.6}
        if len(goals) > 1:
            op['following'] = goals[1:]
            g = dict(g)
            g['following'] = goals[1:]
            op['goal'] = g
        op['words'] = _pad_words(text)
        rec = {'text': str(text)[:300], 'goal': {k: g[k] for k in g if k != 'following'}, 'words': op['words']}
        if op.get('following'):
            rec['following'] = [
                {k: x[k] for k in x if k != 'following'} for x in op['following']
            ]
        log('command', rec)
        return op, list(fails)
    g = None if _btn_hold_text(text) else parse_goal(text)
    if g is not None:
        if g.get('action') == 'failed':
            notes = list(fails) or list(_PW_NOTES)
            return None, notes or ["parse failed"]
        op = {'op': 'pad', 'inputs': [], 'goal': g, 'hold': 0.6}
        op['words'] = _pad_words(text)
        log('command', {'text': str(text)[:300], 'goal': g, 'words': op['words']})
        return op, list(fails)
    p = parse(text)
    inputs, notes = p['inputs'], list(p['errors'])
    if any(i.get('look_at') for i in inputs):   # pad_words_pkg (ASTRA_PAD_LOOK_AT): look <thing> -> turn and tilt
        inputs, notes = _pw_look(inputs, notes)
    if any(_touches(i) for i in inputs) and _asleep():
        inputs = [i for i in inputs if not _touches(i)]
        notes.append(AWAKE_ONLY_FACT + ' The X inputs were not sent.')
    if not inputs:
        return None, notes or ['no input given']
    hold = round(plan_seconds(inputs) + 0.3, 2)
    op = {'op': 'pad', 'inputs': inputs, 'hold': hold}
    op['words'] = _pad_words(text)
    log('command', {'text': str(text)[:300], 'inputs': inputs, 'notes': notes[:6], 'words': op['words']})
    if notes:
        op['pad_notes'] = notes[:6]
    return op, notes


def move_op(raw: Any) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """For app.astra_moves: (op, None) or (None, reason). Only for words that start with pad/controller/gamepad."""
    words = str(raw or '').strip().lower().split()
    if not words or words[0].rstrip(':') not in PAD_WORDS:
        return None, None
    _r16b = _r16b_move(raw)   # repeat_fix_r16b (ASTRA_PAD_AFTER_FIX + ASTRA_PAD_SELF_TOUCH); None when off or not a go + own-body touch
    if _r16b is not None:
        op, notes = _r16b
        if op is None:
            return None, '; '.join(notes)
        return op, None
    op, notes = op_from(raw)
    if op is None:
        return None, '; '.join(notes)
    return op, None


def _r16b_move(raw: Any) -> Optional[Tuple[Optional[Dict[str, Any]], List[str]]]:
    """[[MOVE: pad go mirror touch my face]]: the goal op (her words kept); the own-body touch is queued in the same
    after-goal queue the pad tool uses and sent through it on arrival, or returned at once when already there.
    'go touch my face' (no place): the touch alone. None (unchanged path) for everything else."""
    if not (r16b_on() and self_touch_on()):
        return None
    src = re.sub(r'^\s*(?:pad|controller|gamepad)\b[:\s]*', '', str('' if raw is None else raw).strip(), flags=re.I)
    segs = [x.strip() for x in _SPLIT.split(src) if x and x.strip()]
    if not segs:
        return None
    words = r16_split_goal(segs)
    gi = next((k for k, sg in enumerate(segs) if parse_goal(sg) is not None), None)
    if gi is None:
        if words is None and len(segs) == 1 and r16_seg(segs[0])[0] is not None and _GOAL_HEAD.match(src):
            return op_from(segs[0])   # 'go touch my face': no place; the touch alone, as the pad tool
        return None
    after = segs[gi + 1:]
    if gi != 0 or not after or not all(r16_seg(x)[0] is not None for x in after) or not _pa().after_on():
        return None
    del _PW_NOTES[:]
    op, notes = op_from(segs[0])
    if op is None or not op.get('goal'):
        return None
    g = op['goal']
    g['words'] = words if words is not None else src
    text = ', '.join(after)
    pa = _pa()
    pa.cancel('a new pad command came at ' + time.strftime('%H:%M:%S', time.gmtime()) + ' GMT')
    if getattr(pa, 'near_on', lambda: False)():
        nr = pa.near_at(g, pa.live_room())
        if nr is not None:   # already there: no walk, the touch at once (as the pad tool)
            op2, n2 = op_from(text)
            log('command', {'text': str(raw)[:300], 'r16b': 'already there', 'at': nr[1]})
            if op2 is not None:
                op2['pad_notes'] = ([pa.near_line(nr[1], nr[0]) + f"; sent at once: '{text}'"] + list(n2))[:6]
            return op2, [pa.near_line(nr[1], nr[0])] + list(n2)
    room0 = pa.live_room
    pa.queue(str(g.get('words')), text, _pa_send_text,
             at_fn=lambda pg, _g=g: _pa_arrive(_g, str(pg.get('target') or _g.get('target')), room0(), drop=True)[1] or None)
    op['pad_notes'] = (list(op.get('pad_notes') or []) + [f"queued: '{text}' (written after the goal; sent when the goal arrives)"])[:6]
    log('command', {'text': str(raw)[:300], 'r16b': 'queued', 'after': text})
    return op, []


def world_pad(text: Any) -> Dict[str, Any]:
    """daily_tools world tool, action pad. Same path as every native world-tool move
    (world_state.command -> action_outbox -> /vessel/command), and returns the body's own readback."""
    try:   # fix176 ASTRA_MOVE_INTENT: a [[MOVE: pad ... | intend: ... | expect: ...]] line keeps her words
        import move_intent as _mi  # noqa: PLC0415
        if _mi.on() and isinstance(text, str) and _mi.split(text)[1:] != (None, None):
            _cmd, _ii, _ee = _mi.split(text)
            with _mi.pending(_ii, _ee):
                return world_pad(_cmd)
    except Exception:  # noqa: BLE001
        pass
    if _pw().goal_on() or _pw().names_on() or _pw().look_on() or _pw().durations_on() or _pa().any_on():   # pad_words_pkg, pad_after_goal_pkg
        return _world_pad_words(text)
    import world_state  # noqa: PLC0415
    op, notes = op_from(text)
    if op is None:
        return {'queued': False, 'text': ('; '.join(notes) or 'no input given') + '. Nothing was sent.'}
    payload = {'inputs': op['inputs'], 'hold': op['hold']}
    if op.get('goal'):
        payload['goal'] = op['goal']
    if op.get('words'):
        payload['words'] = op['words']
    try:
        res = dict(world_state.command('pad', 'pad', payload=payload))
    except ValueError as exc:
        text = str(exc).split('\n', 1)[0][:400]
        if notes:
            text = text + ' Parse notes: ' + '; '.join(notes[:6])
        log('outcome', {'outcome': 'failed', 'said': text})
        return {'queued': False, 'completed': False, 'outcome': 'failed',
                'completion_status': 'failed', 'text': text}
    body = res.get('body_result') or {}
    said = body.get('said') or body.get('line') or (res.get('text') if res.get('outcome') == 'failed' else None)
    na = None if said else _no_answer(res, text)   # pad_reach_pkg; None unless ASTRA_PAD_NO_ANSWER is "1"
    if said or res.get('body_result'):
        _run_answered()   # repeat_fix_r13: an answer starts the no-answer count again
    if na:
        said = na
    if said and res.get('outcome') != 'failed':
        res['text'] = f"The body reported {res.get('outcome')}: {said}"
    if na:
        res['text'] = na[0].upper() + na[1:] + '.'
    if said and unknown_nearest_on() and res.get('outcome') != 'failed':
        res['text'] = (res.get('text') or '') + unknown_nearest(said)   # mind_beat_pkg
    if notes:
        res['text'] = (res.get('text') or '') + ' Parse notes: ' + '; '.join(notes[:6])
    log('outcome', {'outcome': res.get('outcome'), 'said': str(said or res.get('text') or '')[:400]})
    return res


# mind_beat_pkg (Wren, 29 Oct 2026). ASTRA_PAD_UNKNOWN_NEAREST (only "1"): a go/until target the page does not know
# gets one plain line naming the nearest things in the live room report, nearest first (the page's own list is the
# first 10 ids in report order). ASTRA_PAD_EXAMPLES_PLAIN (only "1"): the pad tool's examples use <thing> instead
# of real ids (at 22:49:59 GMT she wrote "go crystal5 and pick it up", the example word for word). Off: unchanged.
_UNKNOWN_RE = re.compile(r"no thing or place called '([^']+)' is known here|\b([\w-]+) is not known here")


def unknown_nearest_on() -> bool:
    return os.environ.get('ASTRA_PAD_UNKNOWN_NEAREST', '0') == '1'


def unknown_nearest(said: Any, room: Any = None, n: int = 5) -> str:
    """'' when `said` names no unknown target; else ' Not in the room report: X. Nearest in the room report now: ...'"""
    m = _UNKNOWN_RE.search(str(said or ''))
    if not m:
        return ''
    name = (m.group(1) or m.group(2) or '').strip()
    if room is None:
        try:
            import place_facts  # noqa: PLC0415
            room = place_facts.live_room()
        except Exception:  # noqa: BLE001
            room = None
    things = [t for t in ((room or {}).get('things') or [])
              if isinstance(t, dict) and t.get('id') and isinstance(t.get('distance_m'), (int, float))]
    things.sort(key=lambda t: t['distance_m'])
    if not things:
        return f' Not in the room report: {name}. No live room report to list what is near.'
    near = ', '.join(f"{t['id']} {float(t['distance_m']):.1f} m" for t in things[:n])
    return f' Not in the room report: {name}. Nearest in the room report now: {near}.'


def plain_examples(text: str) -> str:
    if os.environ.get('ASTRA_PAD_EXAMPLES_PLAIN', '0') != '1':
        return text
    for a, b in (("'go window to look outside', 'go crystal5 and pick it up'",
                  "'go <thing or place> [reason]', 'go <thing> and pick it up'"),
                 ("'go outside to look at the sky', 'ls forward 0.6 until near door'",
                  "'go <thing or place> [reason]', 'ls forward 0.6 until near <thing>'"),
                 ("x crystal5", "x <thing>")):
        text = text.replace(a, b)
    return text

def world_enum() -> List[str]:
    return ['pad'] if on() else []


SUMMARY = ('pad <inputs>: go <place|thing> [reason] walks there by itself, LS x y move (held until changed; for N s; until near X), RS x y s turn and look, look x y s head and eyes, X touch, R1 grab, release r1 let go, SQ use, '
           'TRI hop, O stop, hold L1 crouch, L2 bend, L3 sit, START stand, d-pad wave/nod/point/bow, '
           'SELECT own-eyes picture, TOUCHPAD look closely, put_down; combos with +; comma-separated, up to 12 inputs and 10 s.')


def summary() -> str:
    """SUMMARY; with ASTRA_PAD_SLOT_NAMES "1" its slots name what they hold (repeat_fix_r17)."""
    return __import__('pad_slots').rewrite(SUMMARY)


def world_props() -> Dict[str, Any]:
    if not on():
        return {}
    return {'inputs': {'type': 'string', 'description': __import__('pad_slots').rewrite(plain_examples("For pad: controller inputs, comma-separated, "
                       "e.g. 'go outside to look at the sky', 'ls forward 0.6 until near door', 'rs left 30 degrees', 'hold r2 for 3 s', 'x crystal5'. ") + ' '.join(control_facts()))}}   # repeat_fix_r17: rewrite unchanged when off


def world_desc() -> str:
    if not on():
        return ''
    return (' pad drives my body with my own game controller (sticks, buttons, triggers, combos) '
            'and returns what each input did.')


def facts_block() -> List[str]:
    """The control list, plain facts, for read_body / the HUD. [] when off."""
    return control_facts() if on() else []


# ---------------------------------------------------------------- own-eyes picture (SELECT), in memory only
_EYES: Dict[str, Any] = {}
EYES_MAX_BYTES = 400_000


def eyes_put(data: Any) -> Dict[str, Any]:
    if not hud_on():
        return {'ok': False, 'off': True}
    if not isinstance(data, dict):
        return {'ok': False, 'error': 'bad body'}
    img = data.get('image')
    if not isinstance(img, str) or not img.startswith('data:image/jpeg;base64,') or len(img) > EYES_MAX_BYTES:
        return {'ok': False, 'error': 'image must be a jpeg data URL under 400 kB'}
    hud = data.get('hud') if isinstance(data.get('hud'), list) else []
    hud = [str(x)[:180] for x in hud[:14]]
    seen = _EYES.get('seen')
    _EYES.clear()
    _EYES.update({'image': img, 'hud': hud, 'at': time.time(),
                  'label': 'with my own eyes (HUD in my own-eyes view; not my camera)'})
    if seen:
        _EYES['seen'] = seen   # the last look_closely result stays until the next one
    out = {'ok': True, 'at': _EYES['at']}
    if data.get('look') is True:   # v2 TOUCHPAD: ASTRA_BODY_PAD_VISION, her own llama-server only
        import body_pad_vision  # noqa: PLC0415
        out['look'] = body_pad_vision.start(img, _set_seen)
        _EYES['last_start'] = dict(out['look'], at=time.time())   # ASTRA_LOOK_CLOSE_REPLY: this press, sent or refused
    return out


def look_close_on() -> bool:
    """ASTRA_LOOK_CLOSE_REPLY (Astra's design, 16 Nov 2026): each look-closely press says at once, with the time,
    whether its picture was sent to her vision model or refused and why (a refusal carries the last description);
    descriptions end at a sentence, about 500 characters, marked [truncated] when cut."""
    return os.environ.get('ASTRA_LOOK_CLOSE_REPLY', '0').strip() == '1'


_CLOSE_WORDS = re.compile(r'^\s*(?:touchpad|look\s+closely|look\s+close|look_closely)\s*$', re.I)


def is_close_look(text: Any) -> bool:
    return bool(_CLOSE_WORDS.match(str(text or '')))


def _hms(ts: Any) -> str:
    try:
        return time.strftime('%H:%M:%S', time.gmtime(float(ts)))
    except (TypeError, ValueError):
        return '?'


def tidy_description(text: Any, cap: int = 500) -> str:
    """The description whole when it ends a sentence within cap; else cut at the last sentence end (or word) + [truncated]."""
    t = ' '.join(str(text or '').split())
    if not t:
        return ''
    if len(t) <= cap and re.search(r'[.!?]["\')\]]?$', t):
        return t
    cut = t[:cap]
    ends = [m.end() for m in re.finditer(r'[.!?]["\')\]]?(?=\s|$)', cut)]
    if ends and ends[-1] >= 40:
        return cut[:ends[-1]] + ' [truncated]'
    return cut.rsplit(' ', 1)[0].rstrip(',;:') + ' [truncated]'


def look_close_reply(since: float) -> Optional[str]:
    """One timestamped line for the look-closely press made at or after `since`, or None if none is recorded yet."""
    st = _EYES.get('last_start')
    if not st or float(st.get('at') or 0) < float(since) - 1:
        return None
    at = _hms(st.get('at'))
    if st.get('started'):
        return 'Sent at %s GMT: my own-eyes picture went to my own vision model; its description follows in a few seconds.' % at
    line = 'Refused at %s GMT: %s.' % (at, str(st.get('text') or 'not sent').rstrip('.'))
    seen = _EYES.get('seen')
    if seen and str(seen.get('text') or '').strip():
        line += ' Last description (%s GMT): %s' % (_hms(seen.get('at')), tidy_description(seen.get('text')))
    return line


def wait_close_reply(since: float, sleep=time.sleep, tries: int = 12) -> Optional[str]:
    for _ in range(tries):
        r = look_close_reply(since)
        if r:
            return r
        sleep(0.25)
    return None


def _set_seen(rec: Dict[str, Any]) -> None:
    _EYES['seen'] = rec


def seen_fact() -> Optional[Dict[str, Any]]:
    """The last look_closely description as a plain fact for her world batch, or None (off / none / older than 10 min)."""
    if not vision_on():
        return None
    rec = _EYES.get('seen')
    if not rec or time.time() - float(rec.get('at') or 0) > 600:
        return None
    return dict(rec)


def eyes_get() -> Dict[str, Any]:
    if not hud_on():
        return {'ok': False, 'off': True}
    if not _EYES:
        return {'ok': True, 'image': None}
    return {'ok': True, **_EYES}


# ---------------------------------------------------------------- controller log (ASTRA_BODY_PAD_LOG), jsonl
# Her controller and goal use as plain records: commands, goals with her reason verbatim, events, outcomes.
# For a later fast policy learned from her own use; nothing here reads it back.
_LOGGED_SEQ = {'n': 0}
# ubturnlook67: a page event is one fact. The watermark above resets to 0 whenever a report with a lower max seq
# arrives (a stale or racing snapshot, or a page reload), and the next full last-12 window then re-logged events that
# were already written (wr_ubs66_place1: seq 63-75 again at 09:34:38, 'placed the ball on the bed' twice, 3 min apart,
# the same seq 75). Each event is remembered by (seq, kind, text) with the page's wall time of that event; the same
# seq and text within WALL_SAME_S of a remembered wall is the same event and is never written again. A reload that
# reuses a seq has a different wall (or different text) and is a new event.
_LOGGED_KEYS: Dict[Any, List[float]] = {}
_WALL_SAME_S = 3.0
_LOGGED_KEYS_MAX = 400


def _event_seen(e: Dict[str, Any], seq: int) -> bool:
    """True when this very event was already logged; otherwise remember it and return False."""
    key = (seq, str(e.get('kind') or ''), str(e.get('text') or ''))
    wall = _event_wall(e)
    walls = _LOGGED_KEYS.get(key)
    if walls is not None:
        if not wall or not walls or any(abs(wall - w) <= _WALL_SAME_S for w in walls if w):
            return True
        walls.append(wall)
        return False
    _LOGGED_KEYS[key] = [wall]
    while len(_LOGGED_KEYS) > _LOGGED_KEYS_MAX:
        _LOGGED_KEYS.pop(next(iter(_LOGGED_KEYS)))
    return False


def log_on() -> bool:
    return on() and os.environ.get('ASTRA_BODY_PAD_LOG', '').strip() == '1'


def log_path() -> str:
    p = os.environ.get('ASTRA_BODY_PAD_LOG_PATH', '').strip()
    return p or os.path.join(os.path.dirname(os.path.abspath(__file__)), 'logs', 'body_pad_controller.jsonl')


def log(kind: str, rec: Dict[str, Any]) -> bool:
    """Append one record. Never raises; False when off or on any error."""
    if not log_on():
        return False
    try:
        import json  # noqa: PLC0415
        import time  # noqa: PLC0415
        path = log_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        row = {'at_gmt': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), 'kind': kind}
        row.update(rec)
        with open(path, 'a', encoding='utf-8') as f:
            f.write(json.dumps(row, ensure_ascii=False, default=str) + '\n')
        return True
    except Exception:  # noqa: BLE001
        return False


def _is_hold_or_place_text(text) -> bool:
    s = str(text or "").lower()
    return ("now holding" in s) or ("placed the" in s) or ("dropped the" in s)


def log_hold_place_line(text: str, event: str = "touch") -> bool:
    """Write a hold or place line to the pad jsonl if that wording is not already there."""
    s = str(text or "").strip()
    if not s or not _is_hold_or_place_text(s):
        return False
    try:
        path = log_path()
        recent = []
        if os.path.isfile(path):
            with open(path, encoding="utf-8", errors="replace") as f:
                f.seek(0, os.SEEK_END)
                size = f.tell()
                f.seek(max(0, size - 64_000), os.SEEK_SET)
                if size > 64_000:
                    f.readline()
                recent = f.read().splitlines()[-40:]
        if any(s[:160] in line for line in recent):
            return False
        return log("event", {"event": event or "touch", "text": s[:600], "source": "hold_place"})
    except Exception:  # noqa: BLE001
        return False


def _event_wall(event: Any) -> float:
    try:
        return float(event.get('wall') or 0)
    except (TypeError, ValueError):
        return 0.0


def _post_boot_events(evs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Events the page raised after this server start (by wall time)."""
    out = []
    for e in evs:
        wall = _event_wall(e)
        if wall and wall < _BOOT_AT:
            continue
        out.append(e)
    return out


def log_events(events: Any, goal: Any = None) -> int:
    """Log page events once each (by seq). Returns how many were new."""
    evs = [e for e in (events or []) if isinstance(e, dict)]
    try:
        last = max((int(e.get('seq') or 0) for e in evs), default=0)
    except Exception:  # noqa: BLE001
        return 0
    if evs and last < _LOGGED_SEQ['n']:   # the page reloaded and counts from 1 again
        _LOGGED_SEQ['n'] = 0
    n = 0
    old = _stale(evs, _LOGGED_SEQ['n'])   # pad_reach_pkg; [] unless ASTRA_PAD_STALE_FOLD is "1"
    if old:
        _LOGGED_SEQ['n'] = max(int(e.get('seq') or 0) for e in old)
        if log('event', {'seq': _LOGGED_SEQ['n'], 'event': 'earlier', 'text': _stale_line(old)}):
            n += 1
    # After a restart the last-8 window can mix pre-boot (high seq) events with
    # a freshly reset evSeq. Folding stale events used to raise the watermark
    # to the pre-boot max, so the first hold/place lines (low seq, wall after
    # boot) were skipped, then fell out of the window and never reached the
    # jsonl (wr_ubs49e_place1). Post-boot events are logged even if their seq
    # is below that stale max.
    post = _post_boot_events(evs)
    if post:
        try:
            last_post = max(int(e.get('seq') or 0) for e in post)
        except Exception:  # noqa: BLE001
            last_post = 0
        if last_post < _LOGGED_SEQ['n']:
            _LOGGED_SEQ['n'] = 0
    to_log = post if (_stale_on() and old) else evs
    for e in to_log:
        try:
            seq = int(e.get('seq') or 0)
        except Exception:  # noqa: BLE001
            continue
        if seq <= _LOGGED_SEQ['n']:
            continue
        _LOGGED_SEQ['n'] = seq
        if _event_seen(e, seq):   # ubturnlook67: a replayed event is not a new one
            continue
        rec = {'seq': seq, 'event': e.get('kind'), 'text': e.get('text')}
        if goal and e.get('kind') in ('arrived', 'goal', 'blocked'):
            rec['goal'] = {'words': goal.get('words'), 'reason': goal.get('reason'), 'state': goal.get('state')}
        if log('event', rec):
            n += 1
    return n


_STOPS_LOGGED: List[str] = []


def _ms_gmt(ms: Any) -> Optional[str]:
    try:
        v = float(ms)
    except (TypeError, ValueError):
        return None
    import time  # noqa: PLC0415
    return time.strftime('%H:%M:%S', time.gmtime(v / 1000.0)) + '.%03d' % (int(v) % 1000)


def log_stops(stops: Any) -> int:
    """ASTRA_STOP_LOG (16 Nov 2026): one 'stop' row per measured stop from the page, once each, times to the ms (GMT)."""
    n = 0
    for s in (stops or []):
        if not isinstance(s, dict):
            continue
        key = '%s|%s' % (s.get('id'), s.get('start_ms'))
        if key in _STOPS_LOGGED:
            continue
        _STOPS_LOGGED.append(key)
        del _STOPS_LOGGED[:-60]
        rec = {k: s.get(k) for k in ('id', 'by', 'goal', 'speed', 'buffer_ms', 'waited_ms', 'ease_planned_m', 'ease_m',
                                     'ease_ms', 'how', 'from', 'to')}
        for k in ('got_ms', 'start_ms', 'still_ms'):
            rec[k.replace('_ms', '_gmt')] = _ms_gmt(s.get(k))
        rec['text'] = ('stop from %s: got %s, buffer %s ms (waited %s ms), ease began %s at %s m/s, planned %s m, '
                       'measured %s m over %s ms, still at %s (%s)') % (
            rec['by'], rec['got_gmt'], rec['buffer_ms'], rec['waited_ms'], rec['start_gmt'], rec['speed'],
            rec['ease_planned_m'], rec['ease_m'], rec['ease_ms'], rec['still_gmt'], rec['how'])
        if log('stop', rec):
            n += 1
    return n


def goal_fact(goal: Any) -> Optional[Dict[str, Any]]:
    """Her goal for her text block: her words and reason exactly as she wrote them, progress as facts."""
    if not isinstance(goal, dict) or not goal.get('words'):
        return None
    out = {'your_goal': goal.get('words'), 'your_reason': goal.get('reason'), 'to': goal.get('target'),
           'state': goal.get('state')}
    if goal.get('left_m') is not None:
        out['metres_left'] = goal.get('left_m')
    if goal.get('eta_s') is not None:
        out['about_seconds_left'] = goal.get('eta_s')
    if goal.get('blocked'):
        out['blocked'] = True
    return out


_SHOWN_SEQ = {'n': 0}


def events_for_batch(events: Any, now: Optional[float] = None, keep_s: float = 600.0) -> List[Dict[str, Any]]:
    """The controller prompts for her text block: any she has not been shown yet, and any from the last
    10 minutes, newest last, at most 8, each with its GMT time. Plain facts from the page."""
    now = time.time() if now is None else now
    evs = [e for e in (events or []) if isinstance(e, dict)]
    try:
        last = max((int(e.get('seq') or 0) for e in evs), default=0)
    except Exception:  # noqa: BLE001
        return []
    if evs and last < _SHOWN_SEQ['n']:
        _SHOWN_SEQ['n'] = 0
    out = []
    old = _stale(evs, _SHOWN_SEQ['n'])   # pad_reach_pkg; [] unless ASTRA_PAD_STALE_FOLD is "1"
    if old:
        out.append({'at_gmt': None, 'what': 'earlier', 'fact': _stale_line(old)})
    old_seqs = {int(e.get('seq') or 0) for e in old}
    for e in evs:
        try:
            seq = int(e.get('seq') or 0)
            wall = float(e.get('wall') or 0)
        except Exception:  # noqa: BLE001
            continue
        if (_stale_on() and wall and wall < _BOOT_AT
                and (seq in old_seqs or seq <= _SHOWN_SEQ['n'])):   # pad_reach_pkg: from before this server start: said once
            continue
        if seq > _SHOWN_SEQ['n'] or (wall and now - wall <= keep_s):
            out.append({'at_gmt': time.strftime('%H:%M:%S', time.gmtime(wall)) if wall else None, 'what': e.get('kind'), 'fact': e.get('text')})
    if evs:
        _SHOWN_SEQ['n'] = max(_SHOWN_SEQ['n'], last)
    return out[-8:]


# ---------------------------------------------------------------------------
# controller_primary_pkg (29 Oct 2026; ASTRA_PAD_PRIMARY, only "1", and only with ASTRA_BODY_PAD; unset or 0 = every
# function below returns its empty value and nothing above changes). Jasper, 29 Oct 2026: "Yes I want the
# controller to be the primary mode of movement". On: the pad is its own tool, listed first; the world tool lists
# pad first and says the older shortcuts remain; the room report says how the body moves; the chat body context and
# the dream prompt give the pad form (EXECUTE_TOOL: pad.py | ...). The grammar, parser and body path are unchanged.
# ---------------------------------------------------------------------------
PRIMARY_DESC = ('The controller: the main way the body moves and handles things. One text of inputs, run in order. '
                'go <thing or place> [reason] walks there by itself (around furniture, through the door) and can do '
                'an action on arrival; LS/RS sticks walk and turn; X touch, R1 grab, SQ use, O stop. Returns what '
                'each input did. The world tool\'s approach, go_to_desk and sit_on_bed still work.')
PRIMARY_INPUTS = ("Controller inputs, comma-separated, e.g. 'go window to look outside', 'go crystal5 and pick it up', "
                  "'ls forward 0.6 for 2 s', 'rs left 30 degrees', 'x crystal5', 'o'. " + SUMMARY)
ROOM_FACT = ('the controller (the pad tool; [[MOVE: pad ...]] in chat; EXECUTE_TOOL: pad.py in dream cycles) is how the '
             'body moves; approach, go_to_desk and sit_on_bed are older shortcuts that still work')
# place_facts_pkg (29 Oct 2026; ASTRA_PAD_FACT_TRUE, only "1"; unset or 0 = ROOM_FACT above, word for word). ROOM_FACT
# says the body moves by "EXECUTE_TOOL: pad.py in dream cycles", but dream cycles run only while she is asleep
# (app.py dream loop) and dream_line() returns '' while asleep or resting, so that form is never offered there; and it
# leaves out that the body code still moves the body by itself (body_actions source body_automatic: goTo, seek, wander,
# settle since the 21:22 restart). ROOM_FACT_TRUE says what moves the body, with nothing it does not do.
ROOM_FACT_TRUE = ('the body moves when the controller is used (the pad tool in awake turns; [[MOVE: pad ...]] in chat), '
                  "when the world tool's approach, go_to_desk or sit_on_bed is used, when Jasper double-clicks a thing on "
                  'the page (labelled pointer), when a body check-in is answered yield (labelled checkin_yield), and when the body code moves it by itself (labelled body_automatic)')


def room_fact() -> str:
    return ROOM_FACT_TRUE if os.environ.get('ASTRA_PAD_FACT_TRUE', '0') == '1' else ROOM_FACT


PAD_REQUEST_MAX_AGE_S = 120.0
PAD_DREAM_EVERY_S = 1200.0
_PRIMARY = {'dream_at': 0.0, 'busy': False}


def primary_on() -> bool:
    return on() and os.environ.get('ASTRA_PAD_PRIMARY', '0') == '1'


def tool_schema() -> Optional[Dict[str, Any]]:
    """The top-level pad tool (daily_tools.SCHEMA, first). None when off."""
    if not primary_on():
        return None
    return {'type': 'function', 'function': {
        'name': 'pad', 'description': PRIMARY_DESC + ((' ' + limb_hold_help() + '.') if limb_hold_on() else ''),
        'parameters': {'type': 'object', 'properties': {'inputs': {'type': 'string', 'description': __import__('pad_slots').rewrite(plain_examples(PRIMARY_INPUTS))}},
                       'required': ['inputs'], 'additionalProperties': False}}}


def chat_line() -> str:
    """One plain line for the chat body context. '' when off."""
    if not primary_on():
        return ''
    return ('Body movement: [[MOVE: pad <inputs>]] is the controller, the main way the body moves, e.g. '
            '[[MOVE: pad go window to look outside]], [[MOVE: pad ls forward 0.5 for 2 s]], [[MOVE: pad o]] (stop). '
            'approach, go_to_desk and sit_on_bed still work.')


def dream_line(offer_waiting: bool = False, now: Optional[float] = None) -> str:
    """EXECUTE_TOOL forms for astra_tools/pad.py. '' when off, asleep or resting, or shown in the last 20 min and no
    check-in is waiting."""
    if not primary_on() or _asleep():
        return ''
    now = time.time() if now is None else now
    if not offer_waiting and now - _PRIMARY['dream_at'] < PAD_DREAM_EVERY_S:
        return ''
    _PRIMARY['dream_at'] = now
    return plain_examples('CONTROLLER (the main way the body moves; optional, any cycle; EXECUTE_TOOL is legal in every mode):\n'
            '    EXECUTE_TOOL: pad.py | go <thing or place> [to|because ... reason] [and pick|touch|sit|open it]\n'
            '    EXECUTE_TOOL: pad.py | <inputs>   (e.g. ls forward 0.5 for 2 s, rs left 30 degrees, x crystal5, o to stop)\n\n')


def _req_dir() -> str:
    return os.environ.get('ASTRA_PAD_REQUEST_DIR') or os.path.join(
        os.path.dirname(os.path.abspath(__file__)), 'data', 'body_pad_request')


def _write_json(path: str, obj: Any) -> None:
    import json  # noqa: PLC0415
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(obj, f)
    os.replace(tmp, path)


def take_file_request(now: Optional[float] = None, run_async: bool = True) -> Optional[Dict[str, Any]]:
    """Apply a pad command left by astra_tools/pad.py, once; the receipt follows when the body reports.
    None at once when ASTRA_PAD_PRIMARY is off or no request is waiting."""
    if not primary_on():
        return None
    import json  # noqa: PLC0415
    import threading  # noqa: PLC0415
    inbox = os.path.join(_req_dir(), 'request.json')
    if not os.path.exists(inbox):
        return None
    now = time.time() if now is None else now
    try:
        with open(inbox, encoding='utf-8') as f:
            d = json.load(f)
    except (OSError, ValueError) as e:
        d = {'_unreadable': f'{type(e).__name__}: {e}'}
    try:
        os.remove(inbox)
    except OSError:
        pass
    d = d if isinstance(d, dict) else {'_unreadable': 'not a JSON object'}
    token = d.get('token')

    def _receipt(text: str, done: bool, result: Optional[str] = None) -> Dict[str, Any]:
        r = {'token': token, 'at': time.time(), 'applied': done, 'text': text}
        if result is not None:   # ASTRA_BODY_DONE_FAILED: done / failed / not done
            r['result'] = result
        _write_json(os.path.join(_req_dir(), 'receipt.json'), r)
        return r

    if d.get('_unreadable'):
        return _receipt('The request file could not be read: ' + str(d['_unreadable']), False)
    try:
        age = now - float(d.get('at') or 0)
    except (TypeError, ValueError):
        age = 1e9
    if age > PAD_REQUEST_MAX_AGE_S:
        return _receipt(f'The pad inputs arrived {int(age)} s after they were given; too old to apply. Nothing moved.', False)
    text = str(d.get('text') or '')[:600]
    if _PRIMARY['busy']:
        return _receipt('A pad command from a dream cycle is still running; this one was not sent.', False)
    _PRIMARY['busy'] = True

    def _run():
        try:
            res = finish(world_pad(text))
            _receipt(str(res.get('text') or res.get('outcome') or 'sent'), bool(res.get('queued')), res.get('result'))
        except Exception as e:  # noqa: BLE001 -- the receipt says what happened
            _receipt(f'Not sent: {e}', False)
        finally:
            _PRIMARY['busy'] = False

    if run_async:
        threading.Thread(target=_run, name='pad-request', daemon=True).start()
        return {'token': token, 'started': True}
    _run()
    return {'token': token, 'started': True}


# pad_words_pkg (Wren, 30 Oct 2026). Every helper below runs only from a line that checks its own switch
# (ASTRA_PAD_NAME_MAP, ASTRA_PAD_GOAL_WORDS, ASTRA_PAD_LOOK_AT, ASTRA_PAD_DURATIONS; only "1" turns one on).
def _pw_thing(others: List[str]) -> Optional[str]:
    """X / R1 / SQ: the whole name she wrote, through the shared name map, when it is a thing in the room report."""
    words = ' '.join(others)
    got, how = _pw().resolve(words)
    if not got or not _IDENT.match(got):
        return None
    if how == 'place' and got not in {str(t.get('id')) for t in _pw().things(None)}:
        return None
    note = _pw().name_note(words, got, how)
    if note and note not in _PW_NOTES:
        _PW_NOTES.append(note)
    return got


def _pw_look(inputs: List[Dict[str, Any]], notes: List[str]) -> Tuple[List[Dict[str, Any]], List[str]]:
    """look <thing>: the marked input becomes R3 (head straight), RS held until the body faces it, and a head tilt."""
    out: List[Dict[str, Any]] = []
    notes = list(notes)
    for inp in inputs:
        if not inp.get('look_at'):
            out.append(inp)
            continue
        more, line = _pw().look_inputs(inp['look_at'])
        out.extend(more)
        notes.append(line)
    return out[:LIMITS['max_inputs']], notes


# pad_goal_verb_pkg (round 4, 30 Oct 2026). Seen 10:25:39 GMT: "go bookshelf, touch" -> one goal with action None;
# the bare ", touch" is not a pad input, so the whole text went to parse_goal, whose action needs "and/then <verb>",
# and the touch was dropped without a word. ASTRA_PAD_GOAL_VERB (ON only when exactly "1"): a bare goal verb written
# right after a goal (alone, or with it/that/there/this or the goal's own thing) is that goal's arrival action.
_GOAL_VERB_ONLY = re.compile(r'^(pick|take|grab|touch|sit|lie|open|close|switch|read|write|push|use|look)'
                             r'(?:\s+(?:on\s+|at\s+)?(?:the\s+|my\s+)?(.+?))?\s*[.!?]*$', re.I)


def _goal_verb_fold(segs: List[str], gi: Optional[int], src: str = '') -> Optional[str]:
    """Fold segs[gi + 1] into segs[gi] as '... and <verb>' when it is a bare verb for that goal; returns her original
    words for the goal ('go bookshelf, touch'), or None (nothing changed)."""
    if os.environ.get('ASTRA_PAD_GOAL_VERB', '0') != '1' or gi is None or gi + 1 >= len(segs):
        return None
    vm = _GOAL_VERB_ONLY.match(segs[gi + 1])
    if not vm:
        return None
    g0 = parse_goal(segs[gi])
    bad = _segment(segs[gi + 1])[1]
    del _PW_NOTES[:]
    if not g0 or g0.get('action') or g0.get('control') or bad is None:
        return None
    obj = (vm.group(2) or '').strip().lower()
    tgt = str(g0.get('target') or '').lower()
    if obj not in ('', 'it', 'that', 'there', 'this', tgt, tgt.replace('_', ' ')) and obj.replace(' ', '_') != tgt:
        return None
    m = re.search(re.escape(segs[gi]) + r'\s*(?:,|;|\bthen\b)\s*' + re.escape(segs[gi + 1]), src, re.I)
    words = m.group(0) if m else segs[gi] + ', ' + segs[gi + 1]   # her words exactly as written
    segs[gi:gi + 2] = [segs[gi] + ' and ' + vm.group(1).lower()]
    return words



# pad_look_verb_pkg (round 9, 30 Oct 2026; Jasper t978u/t979u 17:29 GMT). Seen 16:04:01-16:04:46 GMT: "look bed, sit" three
# times -> the look went, and "'sit' is not a control on the pad". ASTRA_PAD_LOOK_VERB (ON only when exactly "1"): a bare
# goal verb written right after "look <thing>" (alone, or with it/that/there/this or that thing) is read the way round 4
# reads one after a goal: the look is sent, then a goal to that thing with the verb as its arrival action ("go bed and
# sit"); the goal keeps her words. Only when the line has no goal of its own and ASTRA_PAD_GOAL_WORDS is on. Real
# controls, "look closely", a second look, and every other line are as before.
def _look_verb_fold(segs: List[str], gi: Optional[int], src: str = '') -> Optional[Tuple[int, str]]:
    if os.environ.get('ASTRA_PAD_LOOK_VERB', '0') != '1' or gi is not None or not _pw().goal_on():
        return None
    for k in range(len(segs) - 1):
        vm = _GOAL_VERB_ONLY.match(segs[k + 1])
        if not vm or vm.group(1).lower() == 'look' or not re.match(r'^look\b', segs[k], re.I):
            continue
        inp, err = _segment(segs[k])
        bad = _segment(segs[k + 1])[1]
        del _PW_NOTES[:]
        thing = str((inp or {}).get('look_at') or '').strip()
        if err or not thing or bad is None:
            continue
        obj = (vm.group(2) or '').strip().lower()
        if obj not in ('', 'it', 'that', 'there', 'this', thing.lower(), thing.lower().replace('_', ' ')) \
                and obj.replace(' ', '_') != thing.lower():
            continue
        g = parse_goal('go ' + thing + ' and ' + vm.group(1).lower())
        if not g or g.get('action') != vm.group(1).lower():
            continue
        m = re.search(re.escape(segs[k]) + r'\s*(?:,|;|\bthen\b)\s*' + re.escape(segs[k + 1]), src, re.I)
        words = m.group(0) if m else segs[k] + ', ' + segs[k + 1]   # her words exactly as written
        segs[k + 1] = 'go ' + thing + ' and ' + vm.group(1).lower()
        return k + 1, words
    return None


def _pw_ops(text: Any) -> Tuple[List[Dict[str, Any]], List[str]]:
    """repeat_fix_r17 (ASTRA_PAD_SLOT_NAMES): _pw_ops0, plus one note when a placeholder sat inside a part the goal
    reader took. Off: exactly _pw_ops0. Nothing sent is changed."""
    ops, notes = _pw_ops0(text)
    _r17_src = re.sub(r'^\s*(?:pad|controller|gamepad)\b[:\s]*', '', str('' if text is None else text).strip(), flags=re.I)
    _r17_n = __import__('pad_slots').line_note(_r17_src, notes)
    return ops, (list(notes) + [_r17_n]) if _r17_n else notes


def _pw_ops0(text: Any) -> Tuple[List[Dict[str, Any]], List[str]]:
    """(ops, notes). 'hold l1, go tree6': the inputs, then the goal (the page runs only the goal of a goal op).
    Inputs written after a goal are not sent: a stick input would take over from the goal walk at once."""
    del _PW_NOTES[:]
    _PA['after'] = None
    src = re.sub(r'^\s*(?:pad|controller|gamepad)\b[:\s]*', '', str('' if text is None else text).strip(), flags=re.I)
    segs = [s.strip() for s in _SPLIT.split(src) if s and s.strip()]
    _r16_words = r16_split_goal(segs)   # repeat_fix_r16 (ASTRA_PAD_SELF_TOUCH); None when off or no touch of her own body after a go
    if _r16_words is not None or (self_touch_on() and len(segs) == 1 and r16_seg(segs[0]) != (None, None)):
        text = ', '.join(segs)
    gi = next((k for k, sg in enumerate(segs) if parse_goal(sg) is not None), None)
    del _PW_NOTES[:]
    _gv_words = _goal_verb_fold(segs, gi, src)
    if _gv_words is None and _r16_words is not None:
        _gv_words = _r16_words   # the goal keeps her words   # pad_goal_verb_pkg; None unless ASTRA_PAD_GOAL_VERB is "1"
    if _gv_words is not None:
        text = ', '.join(segs)
    _lv = _look_verb_fold(segs, gi, src) if _gv_words is None else None   # pad_look_verb_pkg; None unless ASTRA_PAD_LOOK_VERB is "1"
    if _lv is not None:
        gi, _gv_words = _lv[0], _lv[1]
        text = ', '.join(segs)
    if _pw().goal_on() and gi is not None and len(segs) > 1:
        before, after = segs[:gi], segs[gi + 1:]
        if all(_segment(sg)[1] is None for sg in before + after):
            del _PW_NOTES[:]
            ops: List[Dict[str, Any]] = []
            notes: List[str] = []
            if before:
                op1, n1 = op_from(', '.join(before))
                notes += n1
                if op1 is not None:
                    ops.append(op1)
            op2, n2 = op_from(segs[gi])
            notes += n2
            if op2 is not None:
                if _gv_words is not None and op2.get('goal'):
                    op2['goal']['words'] = _gv_words
                ops.append(op2)
            if after and op2 is not None and _pa().after_on():   # pad_after_goal_pkg: kept, sent when the goal arrives
                _PA['after'] = ', '.join(after)
                notes.append(f"queued: '{', '.join(after)}' (written after the goal; sent when the goal arrives)")
            elif after:
                notes.append(f"not sent: '{', '.join(after)}' (written after the goal; a goal op runs only the goal, "
                             "and a stick input during the walk pauses it)")
            return ops, [n for n in _PW_NOTES if n] + notes
    op, notes = op_from(text)
    if op is not None and _gv_words is not None and op.get('goal'):
        op['goal']['words'] = _gv_words
    if op is not None and op.get('goal') and gi is not None and len(segs) > 1:
        notes = list(notes) + _unread_notes(segs, gi)   # pad_said_pkg; [] unless ASTRA_PAD_UNREAD_NOTE is "1"
    return ([op] if op is not None else []), [n for n in _PW_NOTES if n] + list(notes)


def _unread_notes(segs: List[str], gi: int) -> List[str]:
    """pad_said_pkg (ASTRA_PAD_UNREAD_NOTE, only "1"): the whole line went to the goal reader, so the other parts were
    not sent. One plain fact per part, with the reader's own reason. Nothing is sent, held back or changed."""
    if os.environ.get('ASTRA_PAD_UNREAD_NOTE', '0') != '1':
        return []
    keep = list(_PW_NOTES)
    out = []
    for k, sg in enumerate(segs):
        if k == gi:
            continue
        why = _segment(sg)[1]
        out.append(f"not sent: '{sg}' ({why})" if why else
                   f"not sent: '{sg}' (another part of the line is not a pad input, so only the goal was read)")
    _PW_NOTES[:] = keep
    return out


# pad_reach_pkg (Wren, 30 Oct 2026; round 8 of Jasper's loop; t971u 12:58 GMT "implement your suggestions"). Each switch is
# ON only when exactly "1"; off, nothing below runs and every reply, log row and text block is as before.
# ASTRA_PAD_NO_ANSWER: world_state.command waits 14 s for the page's readback; when none came (10:54:38, 11:26:54 GMT) the
#   reply had no words and the log said ''. Now one plain fact says so. Nothing is re-sent.
# ASTRA_PAD_PLACEHOLDER: 'ls x y for 30 s' (12:05:18) sent LS 0,0 for 10 s: x and y are the grammar's names, not numbers.
#   That part is not sent and the reply says why, in one grammar fact. Nothing else in the line changes.
# ASTRA_PAD_STALE_FOLD: after a server start the page's last events (seq 76-83, made before the restart) were logged again
#   and shown to her again at once (12:07:36: four 'goal dropped' lines). Events stamped before this server started are
#   said once, as one line with their count and the newest one.
_BOOT_AT = time.time()


def _no_answer(res: Dict[str, Any], label: Any = None) -> Optional[str]:
    if os.environ.get('ASTRA_PAD_NO_ANSWER', '0') != '1':
        return None
    if res.get('body_result') or res.get('outcome') is not None or not res.get('queued', True):
        return None
    run = _run_fact(res, label)   # repeat_fix_r13 ASTRA_PAD_NO_ANSWER_RUN; '' when off
    watched = late_watch(res, label)   # padlate_pkg (ASTRA_PAD_LATE_FOLLOWUP)
    _st = started_at(res.get('command')) if running_guard_on() else None
    if _st is not None:   # running_guard: started and still going is not 'no answer'
        return (f'the body page started it at {_gmt(_st, True)} and it had not finished when my {_answer_s()} s wait ended; '
                f'it is still running. Sending another body command now would stop it'
                + (run if run else '') + (('.' + late_note().rstrip('.')) if watched else ''))
    return (f'no answer from the body page within {_answer_s()} s (the inputs were delivered; what they did was not reported back)'
            + (run if run else '') + (('.' + late_note().rstrip('.')) if watched else ''))


# repeat_fix_r13 (Grok Bot for Jasper, 31 Oct 2026; t1007u). ASTRA_PAD_NO_ANSWER_RUN (only "1"): from 12:00 to 23:16 GMT
# on 31 Oct 133 of 151 pad commands got the no-answer line above, 'go bed' once a minute from 22:46, each reply the
# same. The body page DID answer each one, 55-59 s later (world.sqlite3 body_actions), past the 14 s wait. The no-answer
# reply now adds plain facts: how many commands in a row got no answer and since when (and how many of them were the
# same words), and, when the one before has since been answered, how long after it was sent. Nothing is re-sent,
# blocked or changed; an answered command starts the count again.
_NA_RUN: Dict[str, Any] = {'n': 0, 'since': None, 'labels': [], 'last': None}


def _run_on() -> bool:
    return os.environ.get('ASTRA_PAD_NO_ANSWER_RUN', '0') == '1'


def _run_answered() -> None:
    if _NA_RUN['n'] or _NA_RUN['last']:
        _NA_RUN.update(n=0, since=None, labels=[], last=None)


def _gmt(ts: float, secs: bool = False) -> str:
    return time.strftime('%H:%M:%S' if secs else '%H:%M', time.gmtime(ts)) + ' GMT'


def _label(op: Any) -> str:
    if isinstance(op, str):
        return ' '.join(op.split())[:60]
    if not isinstance(op, dict):
        return ''
    g = op.get('goal') if isinstance(op.get('goal'), dict) else {}
    if g.get('words'):
        return ' '.join(str(g['words']).split())[:60]
    ins = op.get('inputs') if isinstance(op.get('inputs'), list) else []
    return ', '.join(f"{i.get('mode', '')} {i.get('c', '')}".strip() for i in ins if isinstance(i, dict))[:60]


def _run_fact(res: Dict[str, Any], label: Any = None, now: Optional[float] = None) -> str:
    if not _run_on():
        return ''
    try:
        now = time.time() if now is None else now
        cmd = res.get('command') if isinstance(res.get('command'), dict) else {}
        late = ''
        prev = _NA_RUN['last']
        if prev and prev.get('id'):
            try:
                import world_state  # noqa: PLC0415
                rows = world_state.body_history(limit=10, command_id=prev['id'], since=prev['at'],
                                                publisher_id=prev.get('pub'))
                done = [float(r.get('at') or 0) for r in rows if r.get('action') == 'pad'
                        and r.get('outcome') not in (None, '', 'requested', 'dispatched')]
                if done:
                    late = (f'; the command before this one (sent at {_gmt(prev["at"], True)}) was answered '
                            f'{min(done) - prev["at"]:.0f} s after it was sent')
            except Exception:  # noqa: BLE001
                late = ''
        sent = float(cmd.get('requested_at') or now)
        _NA_RUN['n'] += 1
        _NA_RUN['since'] = _NA_RUN['since'] or sent
        _NA_RUN['labels'] = (_NA_RUN['labels'] + [_label(label)])[-50:]
        _NA_RUN['last'] = {'id': cmd.get('command_id'), 'at': sent, 'pub': cmd.get('publisher_id')}
        n = _NA_RUN['n']
        out = ''
        if n >= 2:
            same = Counter(x for x in _NA_RUN['labels'][-n:] if x).most_common(1)
            out = f'; the body page has not answered my last {n} commands since {_gmt(_NA_RUN["since"])}'
            if same and same[0][1] >= 2:
                out += f" ({same[0][1]} of them were '{same[0][0]}')"
        return out + late
    except Exception:  # noqa: BLE001 - the fact is extra; the reply never depends on it
        return ''


def _placeholder_fact(seg: str, main: str, tl: Dict[str, Any]) -> Optional[str]:
    if os.environ.get('ASTRA_PAD_PLACEHOLDER', '0') != '1':
        return None
    ph = [x for x in tl.get('words') or [] if x in ('x', 'y')]
    if not ph or tl.get('dirs') or tl.get('nums'):   # pad_reach_c_pkg: 'ls x 1.00 y 0.60' has numbers; it is sent as before
        return None
    return (f"'{seg.strip()}': {' and '.join(ph)} {'are names' if len(ph) > 1 else 'is a name'} in the grammar, not "
            f"{'numbers' if len(ph) > 1 else 'a number'}; {main} takes x (right) and y (forward) as numbers from -1 to 1, "
            "or a direction word; this part was not sent")


def _stale_on() -> bool:
    return os.environ.get('ASTRA_PAD_STALE_FOLD', '0') == '1'


def _stale(evs: List[Dict[str, Any]], mark: int) -> List[Dict[str, Any]]:
    """Not yet logged/shown events the page made before this server started (by their page wall time)."""
    if not _stale_on():
        return []
    out = []
    for e in evs:
        try:
            seq, wall = int(e.get('seq') or 0), float(e.get('wall') or 0)
        except (TypeError, ValueError):
            continue
        if seq > mark and wall and wall < _BOOT_AT:
            out.append(e)
    return out if len(out) > 1 else []


def _stale_line(old: List[Dict[str, Any]]) -> str:
    new = max(old, key=lambda e: int(e.get('seq') or 0))
    at = time.strftime('%H:%M:%S', time.gmtime(float(new.get('wall') or 0)))
    boot = time.strftime('%H:%M:%S', time.gmtime(_BOOT_AT))
    return (f"{len(old)} controller events from before the server start at {boot} GMT are not repeated here; "
            f"the newest, at {at} GMT: {' '.join(str(new.get('text') or '').split())[:200]}")


def _pw_send(op: Dict[str, Any]) -> Dict[str, Any]:
    import world_state  # noqa: PLC0415
    payload = {'inputs': op['inputs'], 'hold': op['hold']}
    if op.get('goal'):
        payload['goal'] = op['goal']
    if op.get('words'):
        payload['words'] = op['words']
    try:
        res = dict(world_state.command('pad', 'pad', payload=payload))
    except ValueError as exc:
        text = str(exc).split('\n', 1)[0][:400]
        log('outcome', {'outcome': 'failed', 'said': text})
        return {'queued': False, 'completed': False, 'outcome': 'failed',
                'completion_status': 'failed', 'text': text}
    body = res.get('body_result') or {}
    said = body.get('said') or body.get('line') or (res.get('text') if res.get('outcome') == 'failed' else None)
    na = None if said else _no_answer(res, op)   # pad_reach_pkg; None unless ASTRA_PAD_NO_ANSWER is "1"
    if said or res.get('body_result'):
        _run_answered()   # repeat_fix_r13: an answer starts the no-answer count again
    if na:
        said = na
    if said and res.get('outcome') != 'failed':
        res['text'] = f"The body reported {res.get('outcome')}: {said}"
    if na:
        res['text'] = na[0].upper() + na[1:] + '.'
    if said and unknown_nearest_on() and res.get('outcome') != 'failed':
        res['text'] = (res.get('text') or '') + unknown_nearest(said)
    log('outcome', {'outcome': res.get('outcome'), 'said': str(said or res.get('text') or '')[:400]})
    return res


def _world_pad_words(text: Any) -> Dict[str, Any]:
    """world_pad with the pad_words_pkg switches: same send path, one or two ops, names said back."""
    if _bd().on():
        _pw().take_ambiguity()
    ops, notes = _pw_ops(text)
    _amb = _pw().take_ambiguity() if _bd().on() else None
    if _amb:   # ASTRA_BODY_DONE_FAILED: pause rather than guess; nothing is sent
        return {'queued': False, 'ambiguous': True, 'ambiguity': _amb, 'text': f'Nothing was sent: {_amb}.'}
    route_told(notes)   # ASTRA_TOUCH_PART_ROUTE: the once-said line is in the reply from here on
    if _pa().after_on():   # pad_after_goal_pkg: a new pad command of hers; anything queued earlier is not sent
        _pa().cancel('a new pad command came at ' + time.strftime('%H:%M:%S', time.gmtime()) + ' GMT')
    if not ops:
        return {'queued': False, 'text': ('; '.join(notes) or 'no input given') + '. Nothing was sent.'}
    if _pa().any_on():
        return _pa_send_all(ops, notes, _PA.get('after') if _pa().after_on() else None)
    results = [_pw_send(op) for op in ops]
    res = dict(results[-1])
    texts = [r.get('text') for r in results if r.get('text')]
    if len(results) > 1:
        res['text'] = ' Then: '.join(texts) if texts else res.get('text')
        res['queued'] = all(bool(r.get('queued', True)) for r in results)
    if notes:
        res['text'] = (res.get('text') or '') + ' Parse notes: ' + '; '.join(notes[:6])
    return res


# pad_after_goal_pkg (Wren, 30 Oct 2026). Runs only when ASTRA_PAD_AT_GOAL, ASTRA_PAD_AFTER_GOAL or ASTRA_PAD_NOW_LINE
# is "1" (pad_after.py says what each does). The same send path (_pw_send -> world_state.command) as every pad op.
def _pa_send_text(text: str) -> Dict[str, Any]:
    op, notes = op_from(text)
    if op is None:
        return {'queued': False, 'text': ('; '.join(notes) or 'no input given') + '. Nothing was sent.'}
    r = _pw_send(op)
    if notes:
        r['text'] = (r.get('text') or '') + ' Parse notes: ' + '; '.join(notes[:6])
    return r


def _pa_arrive(goal: Dict[str, Any], label: str, room: Any, drop: bool) -> Tuple[List[Dict[str, Any]], str]:
    """Already there: drop the goal still trying (when `drop`), run the arrival action through the pad at once."""
    pa = _pa()
    out: List[Dict[str, Any]] = []
    if drop:
        d_op, _ = op_from('drop goal')
        if d_op is not None:
            out.append(_pw_send(d_op))
    acts, why = pa.action_inputs(goal.get('action'), label, room)
    if acts and os.environ.get('ASTRA_PAD_AT_FACE', '0') == '1':   # pad_result_pkg: face it first (the walk was not run)
        f_op, _ = op_from('look ' + str(label))
        if f_op is not None and not f_op.get('goal'):
            out.append(_pw_send(f_op))
    if acts:
        out.append(_pw_send({'op': 'pad', 'inputs': acts, 'hold': round(plan_seconds(acts) + 0.3, 2)}))
    return out, why


def _pa_use_needs_page(action: Any, label: Any, room: Any) -> bool:
    """bed_lie_fix: pad_after.use_needs_page, never raising (an older pad_after without it: False, as before)."""
    try:
        fn = getattr(_pa(), 'use_needs_page', None)
        return bool(fn and fn(action, str(label or ''), room))
    except Exception:  # noqa: BLE001
        return False


def _pa_wait_report(goal: Dict[str, Any], wait_s: float = 1.5) -> Any:
    """The room report once it shows this goal (live or arrived), up to wait_s; else the latest one."""
    t0 = time.time()
    room = _pa().live_room()
    while time.time() - t0 < wait_s:
        if _pa().same_goal(goal, _pa().goal_report(room)):
            return room
        time.sleep(0.25)
        room = _pa().live_room()
    return room


def _pa_terminal(outcome: str, said: str) -> Dict[str, Any]:
    """One terminal receipt for an accepted command that did not walk."""
    text = str(said or "").strip() or outcome
    log('outcome', {'outcome': outcome, 'said': text[:400]})
    return {
        'queued': False,
        'completed': True,
        'outcome': outcome,
        'completion_status': outcome,
        'text': text,
        'body_result': {'said': text, 'line': text},
    }


def _pa_already_handle(op: Dict[str, Any], goal: Dict[str, Any], label: str, room: Any,
                       line: str, drop: bool, pre: List[str]) -> List[Dict[str, Any]]:
    """Already there: run a page-owned arrival (place/drop/pick) by sending
    the original goal, or a pad-button arrival at once, or emit a terminal
    already-at receipt when there is nothing left to do. Never silently drop
    an accepted command.
    """
    action = (goal or {}).get('action')
    if arrival_action_needs_body(action):
        pre.append(line + '; the body will run the arrival itself')
        return [_pw_send(op)]
    if _pa_use_needs_page(action, label, room):   # bed_lie_fix: a use SQ cannot do (lie on the bed): the page runs it
        out: List[Dict[str, Any]] = []
        if drop:   # a goal still trying to the same place would be "kept" by the page and the use never run
            d_op, _ = op_from('drop goal')
            if d_op is not None:
                out.append(_pw_send(d_op))
        pre.append(line + f'; {action} goes to the body, which does it itself')
        out.append(_pw_send(op))
        return out
    rs, why = _pa_arrive(goal, label, room, drop=drop)
    said = line + (f'; {why}' if why else '')
    pre.append(said)
    if rs:
        return rs
    return [_pa_terminal('already_at', said)]


def _pa_send_all(ops: List[Dict[str, Any]], notes: List[str], after: Optional[str]) -> Dict[str, Any]:
    pa = _pa()
    pre: List[str] = []
    results: List[Dict[str, Any]] = []
    goal_op = next((o for o in ops if o.get('goal') and o['goal'].get('target')), None)
    there = False
    for op in ops:
        g = op.get('goal') if op is goal_op else None
        if g and pa.at_on():
            room = pa.live_room()
            at = pa.already_at(g, room)
            if at is not None:   # her goal to it is still trying, within AT_M of route: no new walk
                results += _pa_already_handle(op, g, at[1], room, pa.at_line(at[1], at[0], True), drop=True, pre=pre)
                there = True
                continue
        if g and getattr(pa, 'near_on', lambda: False)():   # pad_at_near_pkg: no goal running, already on / at it
            room = pa.live_room()
            nr = pa.near_at(g, room)
            if nr is not None:
                results += _pa_already_handle(op, g, nr[1], room, pa.near_line(nr[1], nr[0]), drop=False, pre=pre)
                there = True
                continue
        results.append(_pw_send(op))
        if g and pa.at_on():
            room = _pa_wait_report(g)
            pg = pa.goal_report(room)
            at = pa.already_at(g, room)
            if at is not None:   # just set and already within AT_M of route: the page would keep trying
                line = f"already at {at[1]}, {at[0]:.2f} m of route left; the goal just set was ended at once"
                # The walk already went to the page; if the arrival action needs
                # the body, do not also re-send. _pa_arrive still runs a button
                # action (touch/pick/use). Place/drop stay with the page goal.
                if arrival_action_needs_body(g.get('action')) or _pa_use_needs_page(g.get('action'), at[1], room):   # bed_lie_fix
                    pre.append(line)
                else:
                    rs, why = _pa_arrive(g, at[1], room, drop=True)
                    results += rs
                    pre.append(line + (f'; {why}' if why else ''))
                    if not rs:
                        results.append(_pa_terminal('already_at', line + (f'; {why}' if why else '')))
                there = True
            elif pa.same_goal(g, pg) and pg.get('state') == 'done':
                there = True
    if after and goal_op is not None:
        if there:
            results.append(_pa_send_text(after))
            notes = [('sent at once (already there): ' + n[len('queued: '):]) if n.startswith('queued: ') else n for n in notes]
        else:
            g = goal_op['goal']
            pa.queue(str(g.get('words')), after, _pa_send_text,
                     at_fn=lambda pg, _g=g: _pa_arrive(_g, str(pg.get('target') or _g.get('target')), pa.live_room(), drop=True)[1] or None)
    res = dict(results[-1]) if results else {'queued': False}
    texts = [r.get('text') for r in results if r.get('text')]
    if len(results) > 1:
        res['text'] = ' Then: '.join(texts) if texts else res.get('text')
        res['queued'] = all(bool(r.get('queued', True)) for r in results)
    if pre:
        res['text'] = '; '.join(pre) + '. ' + (res.get('text') or '')
    if notes:
        res['text'] = (res.get('text') or '') + ' Parse notes: ' + '; '.join(notes[:6])
    if pa.now_on():
        res['text'] = (res.get('text') or '') + pa.now_line(pa.live_room())
    return res


# padlate_pkg (Wren for Jasper, 16 Nov 2026; approved 17:14 GMT). The page takes about 14 s to pick a command up, and
# world_state.command waited only 14 s, so commands that ran were reported as "no answer" (her hold 16:33:55 and
# let-go 16:34:05 were both confirmed by the page). world_state now waits ASTRA_PAD_ANSWER_S (default 30).
# ASTRA_PAD_LATE_FOLLOWUP (default on; "0" = off): after a "no answer", the exact command_id is watched in the body's
# own record for up to ASTRA_PAD_LATE_WINDOW_S (default 120) seconds after it was sent. When the page's words arrive
# they are given to her once as a late body answer in her room facts ('late_body_answers'), worded as a correction
# of the earlier "no answer", not a new command. Nothing is re-sent. ASTRA_PAD_NO_ANSWER_RUN keeps its own count.
import threading as _pl_threading

LATE_NOTE = (' The page may still answer late: I will keep watching this command for up to %d s after it was sent '
             'and give you its words as a late body answer if they come.')
_LATE: Dict[str, Any] = {'watching': [], 'facts': [], 'threads': 0}
_LATE_LOCK = _pl_threading.Lock()


def _answer_s() -> int:
    try:
        import world_state  # noqa: PLC0415
        return int(round(world_state.pad_answer_s()))
    except Exception:  # noqa: BLE001
        return 14


def late_followup_on() -> bool:
    return os.environ.get('ASTRA_PAD_LATE_FOLLOWUP', '1').strip() != '0'


def late_window_s() -> float:
    try:
        return max(10.0, min(600.0, float(os.environ.get('ASTRA_PAD_LATE_WINDOW_S', '120'))))
    except ValueError:
        return 120.0


def late_note() -> str:
    return LATE_NOTE % int(late_window_s())


def late_watch(res: Any, label: Any = None, start: bool = True) -> bool:
    """Start watching one no-answer command (once per command_id). True when a watch is running for it."""
    if not late_followup_on() or not isinstance(res, dict):
        return False
    cmd = res.get('command') if isinstance(res.get('command'), dict) else None
    if not cmd or not cmd.get('command_id') or not cmd.get('requested_at'):
        return False
    cid = str(cmd['command_id'])
    with _LATE_LOCK:
        if cid in _LATE['watching']:
            return True
        if _LATE['threads'] >= 8:
            return False
        _LATE['watching'] = (_LATE['watching'] + [cid])[-200:]
        _LATE['threads'] += 1
    text = _label(label) or _label((cmd.get('payload') if isinstance(cmd.get('payload'), dict) else None)) or 'pad command'
    if start:
        _pl_threading.Thread(target=_late_loop, args=(dict(cmd), text), name='astra-pad-late', daemon=True).start()
    return True


def late_times_on() -> bool:
    """ASTRA_PAD_LATE_TIMES (Wren for Jasper, 16 Nov 2026; \"1\" = on): the late-answer fact gives when it was sent, when
    the page answered, and the real gap (and when the page took the command up). Off: the wording below, unchanged."""
    return os.environ.get('ASTRA_PAD_LATE_TIMES', '0').strip() == '1'


def late_resend_on() -> bool:
    """ASTRA_PAD_LATE_RESEND (default on): after no answer, re-send once to the live body driver."""
    return os.environ.get('ASTRA_PAD_LATE_RESEND', '1').strip() != '0'


# running_guard (Wren for Jasper, 1 Dec 2026; standing "fix what you find"). ASTRA_PAD_RUNNING_GUARD (default on; "0" =
# off). 16:29-16:36 GMT: every 'go ball' was taken up by the page ('started', 2 s after sending), but a walk takes longer
# than the 30 s answer wait, so the late follow-up re-sent it at 30 s; the re-send reached the page as a NEW command and
# stopped the walk ('stopped: go ball did not finish before a new command arrived'), and her next tool round sent it
# again: 11 rounds, a 448 s reply, never arrived. Now a command the page has started is never re-sent (it is running,
# not lost), and the no-answer line says it started and is still going, and that a new body command would stop it.
def running_guard_on() -> bool:
    return os.environ.get('ASTRA_PAD_RUNNING_GUARD', '1').strip() != '0'


def started_at(cmd: Any) -> Optional[float]:
    """When the body page itself reported starting this exact command (its 'started' / 'starting:' receipt), else None."""
    if not isinstance(cmd, dict) or not cmd.get('command_id'):
        return None
    try:
        import world_state  # noqa: PLC0415
        rows = world_state.body_history(limit=20, command_id=str(cmd['command_id']),
                                        since=float(cmd.get('requested_at') or 0))
    except Exception:  # noqa: BLE001
        return None
    ats = [float(r.get('at') or 0) for r in rows if isinstance(r, dict) and (
        r.get('outcome') == 'started' or str(r.get('said') or '').lower().startswith('starting:'))]
    ats = [a for a in ats if a > 0]
    return min(ats) if ats else None


def resend_once_to_body_driver(cmd: Dict[str, Any]) -> Dict[str, Any]:
    """Re-send one queued command to the live body driver only. Never to a viewer pane.
    Returns a small result dict: resent, reason, at."""
    import json  # noqa: PLC0415
    import urllib.request  # noqa: PLC0415
    try:
        import body_telemetry  # noqa: PLC0415
    except Exception as exc:  # noqa: BLE001
        return {'resent': False, 'reason': f'body telemetry unavailable: {exc}'}
    owner = body_telemetry.owner()
    if not owner:
        return {'resent': False, 'reason': body_telemetry.no_body_driver_reason()}
    action = cmd.get('action') or (cmd.get('payload') or {}).get('op')
    target = cmd.get('target') or cmd.get('id') or (cmd.get('payload') or {}).get('id')
    payload = dict(cmd.get('payload') or {})
    op = {**payload, 'op': payload.get('op') or action or 'pad'}
    if target and not op.get('id') and not op.get('target'):
        op['id'] = target
        op['target'] = target
    op['source'] = cmd.get('source') or 'pad_late_resend'
    op['resend'] = True
    if cmd.get('command_id'):
        op['command_id'] = cmd['command_id']
        op['original_command_id'] = cmd['command_id']
    try:
        req = urllib.request.Request(
            'http://127.0.0.1:5000/vessel/command',
            data=json.dumps({'ops': [op]}).encode(),
            headers={'Content-Type': 'application/json'},
        )
        with urllib.request.urlopen(req, timeout=5) as response:
            body = json.load(response)
        stored = (body.get('intents') or [{}])[0]
        if stored.get('recipient_publisher') and stored.get('recipient_publisher') != owner:
            return {'resent': False, 'reason': 'refused to send to a viewer pane', 'at': time.time()}
        return {'resent': True, 'reason': 'resent once to the live body driver', 'at': time.time(),
                'recipient_publisher': stored.get('recipient_publisher') or owner, 'intent': stored}
    except Exception as exc:  # noqa: BLE001
        return {'resent': False, 'reason': f'resend failed: {exc}', 'at': time.time()}


def late_fact(label: str, sent_at: float, said: Any, answered_at: Optional[float], started_at: Optional[float] = None, resend: Optional[Dict[str, Any]] = None) -> str:
    sent = _gmt(sent_at, True)
    if late_times_on():
        if answered_at is None:
            n = int(late_window_s())
            if resend and resend.get('resent'):
                when = _gmt(resend.get('at') or sent_at, True)
                return (f"Still no answer from the body page for your '{label}': sent at {sent}, resent once to the live body driver at {when}, "
                        f"nothing had come back by {_gmt(sent_at + n, True)} ({n} s after it was sent). I stopped watching it.")
            if resend and not resend.get('resent'):
                return (f"Still no answer from the body page for your '{label}': sent at {sent}, nothing had come back by "
                        f"{_gmt(sent_at + n, True)} ({n} s after it was sent). It was not resent: {resend.get('reason') or 'no live body driver'}. I stopped watching it.")
            return (f"Still no answer from the body page for your '{label}': sent at {sent}, nothing had come back by "
                    f"{_gmt(sent_at + n, True)} ({n} s after it was sent). I stopped watching it. Nothing was re-sent.")
        gap = max(0, int(round(answered_at - sent_at)))
        took = ''
        if isinstance(started_at, (int, float)) and sent_at <= started_at <= answered_at + 1 and started_at - sent_at >= 3:
            took = f"; the page took the command up at {_gmt(started_at, True)}, {int(round(started_at - sent_at))} s after it was sent"
        return (f"Late body answer, correcting the earlier 'no answer' (the same command, not a new one): your '{label}' was sent "
                f"at {sent}; the body page answered at {_gmt(answered_at, True)}, {gap} s after it was sent{took}: {said}")
    if answered_at is None:
        if resend and resend.get('resent'):
            when = _gmt(resend.get('at') or sent_at, True)
            return (f"Still no answer from the body page for your '{label}' sent at {sent}, "
                    f"resent once to the live body driver at {when}, "
                    f"{int(late_window_s())} s after it was sent; I stopped watching it.")
        if resend and not resend.get('resent'):
            return (f"Still no answer from the body page for your '{label}' sent at {sent}, "
                    f"{int(late_window_s())} s after it was sent; it was not resent: "
                    f"{resend.get('reason') or 'no live body driver'}. I stopped watching it.")
        return (f"Still no answer from the body page for your '{label}' sent at {sent}, "
                f"{int(late_window_s())} s after it was sent; I stopped watching it. Nothing was re-sent.")
    after = max(0, int(round(answered_at - sent_at)))
    return (f"Late body answer, correcting the earlier 'no answer' (the same command, not a new one): your '{label}' "
            f"sent at {sent} was answered by the body page {after} s after it was sent: {said}")


def _late_add(fact: str, cid: str, outcome: Any) -> None:
    now = time.time()
    with _LATE_LOCK:
        _LATE['facts'] = (_LATE['facts'] + [{'at': now, 'command_id': cid, 'fact': fact}])[-12:]
    log('late_answer', {'command_id': cid, 'outcome': outcome, 'text': fact[:400]})
    try:
        from log import get_logger  # noqa: PLC0415
        get_logger('BODY_PAD').info(f'[PAD_LATE] {fact[:300]}')
    except Exception:  # noqa: BLE001
        pass


def _late_loop(cmd: Dict[str, Any], label: str, sleep=time.sleep, clock=time.time) -> Optional[str]:
    cid = str(cmd.get('command_id'))
    sent_at = float(cmd.get('requested_at') or clock())
    resend_info = None
    try:
        import world_state  # noqa: PLC0415
        resend_at = sent_at + min(late_window_s() * 0.5, float(_answer_s()))
        while clock() < sent_at + late_window_s():
            try:
                world_state.wait_body_receipt(2.0)
            except Exception:
                sleep(2.0)
            try:
                r = world_state.command_outcome(cmd)
            except Exception:  # noqa: BLE001 - a busy read is tried again on the next pass
                continue
            if r.get('completion_status') != 'pending':
                body = r.get('body_result') or {}
                said = body.get('said') or body.get('line') or f"it reported {r.get('outcome')}"
                fact = late_fact(label, sent_at, said, float(body.get('at') or clock()), r.get('dispatched_at'), resend_info)
                _late_add(fact, cid, r.get('outcome'))
                return fact
            if resend_info is None and late_resend_on() and clock() >= resend_at:
                _st = started_at(cmd) if running_guard_on() else None
                if _st is not None:   # running_guard: the page is doing it; a re-send would stop it
                    resend_info = {'resent': False, 'reason': 'the body page had started it at %s, so it was still '
                                   'running, not lost' % _gmt(_st, True), 'at': clock()}
                else:
                    resend_info = resend_once_to_body_driver(cmd)
        fact = late_fact(label, sent_at, None, None, resend=resend_info)
        _late_add(fact, cid, None)
        return fact
    except Exception:  # noqa: BLE001 - the follow-up is extra; nothing depends on it
        return None
    finally:
        with _LATE_LOCK:
            _LATE['threads'] = max(0, _LATE['threads'] - 1)


def late_facts(now: Optional[float] = None, keep_s: float = 600.0) -> List[Dict[str, Any]]:
    """Late body answers from the last 10 minutes, oldest first, at most 4, each with its GMT time."""
    if not late_followup_on():
        return []
    now = time.time() if now is None else now
    with _LATE_LOCK:
        rows = [f for f in _LATE['facts'] if now - f['at'] <= keep_s]
    return [{'at_gmt': time.strftime('%H:%M:%S', time.gmtime(f['at'])), 'fact': f['fact']} for f in rows[-4:]]
