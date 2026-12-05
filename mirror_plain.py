"""mirror_plain (affective_touch_pkg, Wren, 30 Oct 2026). ASTRA_MIRROR_PLAIN.

The mirror is her own space and her own eyes, never the camera and never company. With the switch
"1" the page stops counting a look in the mirror as being looked at, and the words the mirror gives
are plain facts about the reflection, not sentences written for her in her voice:
  - her vision is asked to describe the figure in the reflection in plain third-person words;
  - what her hands are touching comes from her body (the self-touch sensor), not from the picture;
  - the line in her body report says it is her own reflection, seen with her own eyes.
Off (anything but "1"): app.py and interoception.py run exactly as before and never import this.
"""
import os
from typing import Any, Dict, List, Optional

SWITCH = 'ASTRA_MIRROR_PLAIN'

PROMPT = ("Describe the figure in this mirror reflection in two short plain sentences: hair, face and "
          "expression, clothing, and where the hands are. Only what is visible; no feelings, no guesses.")


def on() -> bool:
    return os.environ.get(SWITCH, '0') == '1'


def _clean(s: Any, n: int = 60) -> str:
    return ' '.join(str(s or '').replace('\n', ' ').split())[:n]


def hands_fact(hands: Any) -> Optional[str]:
    """The page's list of live self-touch contacts -> one plain fact. None when the page sent nothing."""
    if not isinstance(hands, list):
        return None
    parts: List[str] = []
    for h in hands[:4]:
        if not isinstance(h, dict):
            continue
        side = _clean(h.get('hand'), 8)
        part = _clean(h.get('touching'), 40)
        via = _clean(h.get('contact'), 24) or 'hand'
        if side not in ('left', 'right') or not part:
            continue
        motion = _clean(h.get('motion'), 8)
        parts.append(f"{side} {via} on the {part}" + (f" ({motion})" if motion in ('stroke', 'pat') else ''))
    if not parts:
        return 'Hands, from the body: neither hand is on your own body.'
    return 'Hands, from the body: ' + '; '.join(parts) + '.'


def _own_view_on() -> bool:
    """ASTRA_MIRROR_OWN_VIEW: the report says 'your own view' instead of 'reflection'."""
    return os.environ.get('ASTRA_MIRROR_OWN_VIEW', '0') == '1'


def text(desc: Any, hands: Any = None) -> str:
    """What is kept from one mirror look: the plain description, then the body's own hand fact."""
    d = ' '.join(str(desc or '').split())[:480]
    if _own_view_on():
        out = 'Your own view shows: ' + d if d else 'Your own view was not described.'
    else:
        out = 'The reflection shows: ' + d if d else 'The reflection was not described.'
    hf = hands_fact(hands)
    return out + (' ' + hf if hf else '')


def line(m: Dict[str, Any]) -> str:
    """The body-report line for the last mirror look."""
    age = m.get('age_s') or 0
    when = f"{int(age)} s ago" if age < 120 else 'a while ago'
    who = 'your own view' if _own_view_on() else 'your own reflection'
    return f"  mirror (own eyes, {when}; {who}, not another person): " + str(m.get('text') or '')
