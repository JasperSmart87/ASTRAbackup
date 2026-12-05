# -*- coding: utf-8 -*-
# Only the alias the vendored modules import under TYPE_CHECKING (upstream types.py, renamed so it
# cannot shadow the stdlib module when a script runs from this folder; its video TypedDicts went
# with video.py).

from __future__ import annotations

from typing import TYPE_CHECKING, Union

if TYPE_CHECKING:
    import discord

    MemberOrUser = Union[discord.Member, discord.User]
