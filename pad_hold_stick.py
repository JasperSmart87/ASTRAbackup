"""pad_hold_stick.py -- round 11 (Wren, 31 Oct 2026; Jasper t999u).

ASTRA_HOLD_STICK_PLACE (ON only when exactly "1"; unset or anything else = nothing here runs).

Seen 31 Oct 03:50:32 GMT: "hold l1 ls bed 0.5" -> L1 held 0.5 s, and the note "not read: 'ls bed' in 'hold l1 ls bed
0.5' (L1 takes no thing name ...)". Round 10's ASTRA_STICK_PLACE_NOTE only looks at a segment whose control IS a
stick; here the stick was written inside a button's hold. On: when the words after a button (not X/R1/SQ, which take a
thing) name a stick and then a place or thing name, the round 10 place note is given for that stick part instead of
the not-read note. What is sent does not change: the button input goes exactly as before; the stick part was never
sent and still is not. One plain fact; nothing is refused or held back.
"""
from __future__ import annotations

import os
from typing import Iterable, List, Optional

_STICK_WORDS = {'ls': 'LS', 'left_stick': 'LS', 'lstick': 'LS', 'move': 'LS',
                'rs': 'RS', 'right_stick': 'RS', 'rstick': 'RS'}
_TARGETED = {'X', 'R1', 'SQ'}


def on() -> bool:
    return os.environ.get('ASTRA_HOLD_STICK_PLACE', '0') == '1'


def note(seg: str, main: str, withs: Iterable[str], words: List[str], names: Optional[set] = None) -> Optional[str]:
    if not on() or not words or main in _TARGETED or any(c in _TARGETED for c in withs):
        return None
    k = next((i for i, w in enumerate(words) if w in _STICK_WORDS), None)
    if k is None:
        return None
    import beat_plain as bp  # noqa: PLC0415
    stick = _STICK_WORDS[words[k]]
    rest = [w for w in words[k + 1:] if w not in bp._GRAMMAR]
    if 'until' in words[k + 1:]:
        rest = [w for w in words[k + 1:words.index('until', k + 1)] if w not in bp._GRAMMAR]
    known = (bp._room_names() if names is None else set(names)) | bp._PLACES
    hit = next((w for w in rest if w in known), None)
    if hit is None:
        return None
    return (f"'{seg.strip()}': the {main} part was sent; '{words[k]} {hit}' was not: '{hit}' is a place or thing name, "
            f"and {stick} takes x (right) and y (forward) as numbers from -1 to 1, or a direction word, so the numbers "
            f"were not guessed; 'go {hit}' walks there; inputs are split by commas")
