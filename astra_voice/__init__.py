"""astra_voice -- Astra in a Discord voice call.

The combined Discord text/voice bridge runs in its existing separate venv
(C:\\Astra\\venv-voice). The app imports only the light IPC/API modules and
shares its actual Brain through authenticated local turns. An owner-account
!voice join command opens the call after a visible transcript notice.
Transcripts keep account identity and a labelled addressee guess; the runtime
does not save raw audio. Call epochs suppress work from stopped calls.

THIS FILE STAYS LIGHT. Every module of the package imports it, so it holds only
the standard library and a few constants and path rules: no numpy, no discord,
no side effects at import.

    python -m astra_voice --check      what is ready and what is not
"""
from __future__ import annotations

import os

__version__ = "0.1.0"

HER_NAME = "Astra"

# The bar for a join, from the plan (section 2, Stage 1): the voice process is
# about 0.9 GB with Whisper loaded and this machine had 2.2 GB free at the recon
# snapshot. Below 1.5 GB free the process refuses to join and says why -- a join
# that pushes the box into swap stutters the 20 ms player thread, and the 3B
# chat model must keep its memory. ASTRA_VOICE_MIN_FREE_GB moves it.
JOIN_MIN_FREE_GB = 1.5
JOIN_MIN_FREE_BYTES = int(JOIN_MIN_FREE_GB * 1024 ** 3)

# Where her own tree normally lives, used ONLY to find her model files (read).
_DEFAULT_REPO = "C:\\Astra\\ASTRA-main"


def package_root() -> str:
    """The folder that holds the astra_voice package. In production that is her
    repo (C:\\Astra\\ASTRA-main\\astra_voice); in a scratch tree it is the
    scratch tree, which is why runtime state defaults to here and not to her
    repo: a test run from a scratch tree must never write into her folder."""
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def repo_root(env=None) -> str:
    """Her repo, for reading her model files (Piper voice). ASTRA_VOICE_REPO if
    set; else the package's own parent when it is her repo (astra_discord.py
    beside it); else C:\\Astra\\ASTRA-main when that exists; else the parent."""
    env = os.environ if env is None else env
    forced = str(env.get("ASTRA_VOICE_REPO", "") or "").strip()
    if forced:
        return forced
    here = package_root()
    if os.path.isfile(os.path.join(here, "astra_discord.py")):
        return here
    if os.path.isdir(_DEFAULT_REPO):
        return _DEFAULT_REPO
    return here


def voice_dir(env=None) -> str:
    """Where the voice process keeps what it writes: call logs, the lock, the
    status file. ASTRA_VOICE_DIR if set, else <package_root>/astra_workspace/
    discord/voice (git-ignored in her repo, the plan's path). Never the repo
    from a scratch tree: see package_root."""
    env = os.environ if env is None else env
    forced = str(env.get("ASTRA_VOICE_DIR", "") or "").strip()
    if forced:
        return forced
    return os.path.join(package_root(), "astra_workspace", "discord", "voice")
