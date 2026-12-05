"""body_labels.py -- controller_primary_pkg (29 Oct 2026), ASTRA_BODY_LABELS (only "1"; unset or 0 = never used).

Four provenance labels the body page already writes (or now writes) were coerced to 'unknown' on the way in
(static/js/astra_action_sources.mjs and world_state.py). On, they are kept:
  pad            her controller inputs              -> her choice
  pad_goal       walking toward her own pad goal    -> her choice
  checkin_yield  a move run on her yield to a body check-in -> her choice
  pointer        Jasper's mouse (double-click)      -> not hers, not automatic
"""
from __future__ import annotations

import os

BASE = ('astra_choice', 'body_automatic', 'external_command', 'unknown')
EXTRA = {
    'pad': 'her controller inputs',
    'pad_goal': 'walking toward her own pad goal',
    'checkin_yield': 'a move run on her yield to a body check-in',
    'pointer': "Jasper's mouse (a double-click on the page)",
}
HERS = ('astra_choice', 'pad', 'pad_goal', 'checkin_yield')


def on() -> bool:
    return os.environ.get('ASTRA_BODY_LABELS', '0') == '1'


def accepted() -> tuple:
    return BASE + tuple(EXTRA) if on() else BASE


def deliberate(source):
    """read_body's deliberate_model_choice: None for unknown, True for her own, False otherwise."""
    if source == 'unknown':
        return None
    return source in (HERS if on() else ('astra_choice',))


def interpretation() -> str:
    """Added to read_body's interpretation when on; '' when off."""
    if not on():
        return ''
    return (' pad, pad_goal and checkin_yield are her own choices (controller inputs, her pad goal, and a move run on '
            "her yield to a body check-in); pointer is Jasper's mouse.")


def actor(source):
    """grounded_present._actor for the extra labels; None for anything else or when off."""
    if not on() or source not in EXTRA:
        return None
    return ("Jasper (mouse double-click), not a native choice" if source == 'pointer'
            else f'Astra ({EXTRA[source]})')
