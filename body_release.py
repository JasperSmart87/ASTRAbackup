"""ASTRA_BODY_RELEASE (Wren, 4 Dec 2026; default on, "0" = as before).

Live 4 Dec 12:25-12:30 GMT she wrote 'release r1, hold left arm, r1 ball' and 'r1 ball release r1 hold left arm'
(6+ lines). body_pad._limb_hold_chain sent only the limb hold and dropped the let go ("was not done: it came in the
same line as a limb hold"), so the ball stayed in her hand. At 12:46-12:55 'go ball and pick it up' went out 12 times
while the ball was already in her hand (world_state.already_holding_identity only covers seek verbs, never a pad goal);
each walk took ~45 s and ended 'stopped'.

On: (1) a line that holds a limb AND lets go of the hand slot sends the let go; the limb hold is the part reported as
not done (the page takes a limb hold only as a line's one input). (2) a pad pick-up of the thing already in the hand
is answered with one plain fact and no walk. Nothing is decided for her; the state is reported.
"""
import os
import re
from typing import Any, Iterable, Optional

_RELEASE_SEG = re.compile(
    r'^\s*(?:release\s+r1|let(?:ting)?\s+go(?:\s+of)?\b(?!\s+(?:left|right)\s+(?:arm|leg))|drop\b|put[ _]?down\b|set\s+down\b)',
    re.I)
_TAKE_ACTIONS = frozenset({'pick', 'take', 'grab', 'lift', 'carry', 'pick_up', 'pickup'})


def on() -> bool:
    return os.environ.get('ASTRA_BODY_RELEASE', '1').strip() != '0'


def has_release(segments: Iterable[str]) -> bool:
    """True when any leftover segment of a line lets go of the hand slot (release r1, let go, drop, put down)."""
    return any(_RELEASE_SEG.match(str(s or '').strip().lower().rstrip('.!')) for s in segments)


def _norm(v: Any) -> str:
    if v is None or isinstance(v, (int, float, bool)):
        return ''
    if isinstance(v, dict):
        v = v.get('id') or v.get('heldId') or ''
    s = str(v or '').strip().lower().replace('_', ' ')
    if s in ('none', 'null', 'nothing', 'undefined'):
        return ''
    for det in ('the ', 'a ', 'an ', 'my '):
        if s.startswith(det):
            s = s[len(det):]
    return s.strip()


def _same(target: str, held: str) -> bool:
    return bool(target and held and (target == held or set(target.split()) <= set(held.split())))


def pad_already_holding(payload: Any, held: Any) -> Optional[str]:
    """Plain note when a pad pick-up (goal action pick/take/grab..., or 'R1 <thing>') targets what is already held."""
    if not on() or not isinstance(payload, dict):
        return None
    h = _norm(held)
    if not h:
        return None
    g = payload.get('goal')
    if isinstance(g, dict) and str(g.get('action') or '').strip().lower().replace(' ', '_') in _TAKE_ACTIONS \
            and not g.get('following') and _same(_norm(g.get('target')), h):
        return f'already holding the {h}. No walk or pick-up was started.'
    ins = payload.get('inputs') or []
    if not (isinstance(g, dict) and g) and len(ins) == 1 and isinstance(ins[0], dict) \
            and str(ins[0].get('c') or '').upper() == 'R1' and str(ins[0].get('mode') or 'press') in ('press', 'tap', 'hold') \
            and _same(_norm(ins[0].get('arg')), h):
        return f'already holding the {h}. No pick-up was started.'
    return None
