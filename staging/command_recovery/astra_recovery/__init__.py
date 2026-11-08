"""Staged final-command recovery. Importing this package does not import Astra,
does not open a log, and does not touch the live tree.

The live cycle should call ``recover_final_command`` and, after its own
gates, ``preflight_recovered_command``. Replay calls ``resolve_final_command``,
which runs those two steps back to back and does not dispatch.
"""

from astra_recovery.resolve import (
    EarlyExit,
    Recovery,
    preflight_recovered_command,
    recover_final_command,
    resolve_final_command,
)

__all__ = [
    "EarlyExit",
    "Recovery",
    "preflight_recovered_command",
    "recover_final_command",
    "resolve_final_command",
]
