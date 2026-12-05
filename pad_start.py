"""pad_start (voice_start_sleep_r22_pkg, Wren, 2 Nov 2026). ASTRA_PAD_START_NO_STAND, only "1"; off = as before.

START has one documented job: "START: stand up". body_pad._segment read the FIRST word of an input as
the control and dropped the rest, so 'start sit' or 'start look bed closely' (start used as a verb)
stood the body up and the words after it were never read. With this on, START with other words does
nothing and the reply says so as a plain fact; START alone, or with stand words ('start', 'hold start',
'start stand up', 'start 2', 'hold l1, start') stands up exactly as before.
"""
from __future__ import annotations

import os
import re
from typing import List, Optional

STAND_WORDS = {'stand', 'standing', 'stands', 'up', 'stand_up', 'standup', 'now', 'please', 'again'}
_TIMEISH = re.compile(r'^(?:for|s|sec|secs|second|seconds|\d+(?:\.\d+)?(?:s|sec|secs)?)$', re.I)


def on() -> bool:
    return os.environ.get('ASTRA_PAD_START_NO_STAND', '0') == '1'


def fact(seg: str, main: str, withs: List[str], mode: str, rest: List[str]) -> Optional[str]:
    """None: read the input as before. A string: nothing is sent for this input, and this is why."""
    if not on() or main != 'START' or withs or mode == 'release':
        return None
    words = [str(x).strip().lower().strip('.,;:!') for x in rest]
    words = [x for x in words if x and not _TIMEISH.match(x)]
    if not words or set(words) <= STAND_WORDS:
        return None
    other = ' '.join(x for x in words if x not in STAND_WORDS)
    return (f"'{seg.strip()}': START only stands the body up and takes no other words, so nothing was sent "
            f"for this input; '{other}' was not read (inputs are split by commas)")
