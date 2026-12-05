"""One truthy parser for opt-in ASTRA_* switches (default off).

astra_voice.runtime._flag and discord_voice_api._switch already treated
1 / on / yes / true as on. learned_social.addressee_on / speak_on required
an exact "1", so a value the voice bridge would accept could still leave
the learners off. All three now use switch_on().

Default-on voice batch switches (_voice_switch) stay as they are: unset
means on, and only 0 / off / no / false turn them off.
"""
from __future__ import annotations

import os
from typing import Mapping, Optional

TRUTHY = ("1", "on", "yes", "true")


def truthy(value, default: str = "0") -> bool:
    """True iff the value (or default, when value is None) is 1/on/yes/true, any case, trimmed."""
    raw = default if value is None else value
    return str(raw).strip().lower() in TRUTHY


def switch_on(name: str, default: str = "0", environ: Optional[Mapping[str, str]] = None) -> bool:
    """Opt-in ASTRA_* flag: unset uses default (normally off)."""
    env = os.environ if environ is None else environ
    return truthy(env.get(name, default), default=default)
