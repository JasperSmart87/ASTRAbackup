"""consent.py -- a visible retention notice and account-checked controls.

The owner's decision of 2026-10-05, binding: this is a private hobby server and
being on it implies that an AI is taking in what is said. So consent here is a
notice that people can see and a stop switch that works, NOT the tiered opt-in,
per-person ledger and purge the study first proposed (VOICE_PLAN section 4).
Nothing here asks anyone for anything.

Two pure functions, no state, no Discord:

    notice_text(participants, owner)  -> the one-line join notice
    parse_owner_command(text, author_id, owner_id) -> VoiceCommand | None

THE PREFIX. Everything she posts about the call starts with "[voice notice]".
Her Discord mirror (discord_state) records what her account posts, and without
the prefix a notice would read as her own words in her dialogue; with it a
reader (and a filter) can tell a status line from something she said.

THE COMMAND PARSER. `!voice` was picked because the text bridge only puts a
message to her mind when her NAME is spoken to her (astra_discord.addressed);
"Astra, join voice" would reach her mind as ordinary chat and could not act.
So the commands are deterministic text, never her interpretation:

    !voice join      owner only   she joins the voice channel the owner is in
    !voice leave     owner only   she leaves
    !voice stop      owner only   leave AND stop listening now (the kill switch)
    !voice resume    owner only   release the choice pause; does not join
    !voice status    anyone       what she is doing

The prefix must be the very start of the message, as whole words: "please
!voice join", "!voices", "!voicejoin", a quoted line and a `code span` are not
commands. Case does not matter (a phone capitalises "!Voice Join"). A command
with extra words after it is NOT run -- "!voice stop talking about it" is not
a stop order; the answer tells the owner the usage. The owner check is on the
account id and fails CLOSED: with no owner id nobody may join, leave, stop or resume
her. (The incident this guards against is the other direction: the override
door of 2026-10-05, where a message that merely BEGAN with a tag was read as
Jasper's command. Here the author id is checked, never the text.)
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Iterable, List, Optional

from . import HER_NAME

NOTICE_PREFIX = "[voice notice]"
COMMAND_PREFIX = "!voice"
OWNER_ONLY = ("join", "leave", "stop", "resume")
OPEN_TO_ALL = ("status",)
KNOWN = OWNER_ONLY + OPEN_TO_ALL

MAX_NAMES = 12
_NAME_MAX_CHARS = 32
# What survives in a display name that is going to be pasted into a message the
# bot posts: letters, digits, space and -_.' -- NOT @ (a person named "@everyone"
# would make her post ping the whole server), not markdown, not newlines.
_NAME_BAD_RE = re.compile(r"[^A-Za-z0-9 _.'\-]")


@dataclass(frozen=True)
class VoiceCommand:
    """What a message meant. action is 'join', 'leave', 'stop', 'resume', 'status',
    'help' (a bare !voice) or 'unknown'. allowed says whether to DO it: False
    for a non-owner's owner-only command and for every 'unknown'; reason says
    why in a few fixed words (never echoes the sender's text, so a reply built
    from it cannot be turned into a message of the sender's choosing)."""
    action: str
    allowed: bool
    reason: str = ""


def clean_name(name: Any) -> str:
    """A display name made safe to paste into one line the bot posts."""
    s = _NAME_BAD_RE.sub("", str(name if name is not None else ""))
    s = " ".join(s.split())
    return s[:_NAME_MAX_CHARS].strip()


def _names(participants: Any) -> List[str]:
    if participants is None:
        return []
    if isinstance(participants, dict):
        raw: Iterable[Any] = participants.values()
    elif isinstance(participants, (str, bytes)):
        raw = [participants]
    else:
        try:
            raw = list(participants)
        except TypeError:
            return []
    out: List[str] = []
    seen = set()
    for n in raw:
        c = clean_name(n)
        if c and c.lower() not in seen:
            seen.add(c.lower())
            out.append(c)
    return out


def notice_text(participants: Any = None, owner: Any = None, *, her_name: str = HER_NAME,
                preparing: bool = False, chosen: bool = False) -> str:
    """The join notice: one line, ASCII, starting '[voice notice]'.

    Says what the people in the channel are owed and no more: she is there and
    listening, what is kept (text, who said it, a guess at who it was said to),
    what is not (audio), and how the owner ends it. `participants` is a dict
    {id: name}, a list of names or None; `owner` the owner's display name."""
    names = _names(participants)
    shown = names[:MAX_NAMES]
    here = ", ".join(shown)
    if len(names) > MAX_NAMES:
        here += " and {} more".format(len(names) - MAX_NAMES)
    who = clean_name(owner) or "the owner"
    name = clean_name(her_name) or HER_NAME
    opening = ("{} {} chooses to join this voice channel; preparing to listen.".format(NOTICE_PREFIX, name)
               if chosen else "{} {} is preparing to join this voice channel.".format(NOTICE_PREFIX, name))
    if not preparing:
        opening = "{} {} has joined this voice channel and is listening.".format(NOTICE_PREFIX, name)
    parts = [
        opening,
        "What is said is turned into text and kept: who said it, and a guess at who it was said to.",
        "Audio is not recorded.",
    ]
    if here:
        parts.append("In the channel now: {}.".format(here))
    parts.append("{} can end it any time with {} stop.".format(who, COMMAND_PREFIX))
    return " ".join(parts)


def listening_notice(*, her_name: str = HER_NAME) -> str:
    """Emitted only after receive transport and the call log are active."""
    return "{} {} has joined this voice channel and is listening.".format(
        NOTICE_PREFIX, clean_name(her_name) or HER_NAME)


def leave_notice(reason: str = "", *, her_name: str = HER_NAME) -> str:
    """The matching line when she leaves or stops. `reason` is a few words from
    the caller's own fixed set (never a user's text)."""
    r = clean_name(reason)
    return "{} {} has left the voice channel and stopped listening{}.".format(
        NOTICE_PREFIX, clean_name(her_name) or HER_NAME, (" ({})".format(r) if r else ""))


def usage_text(owner: Any = None) -> str:
    who = clean_name(owner) or "the owner"
    return "{} {} join | leave | stop | resume | status. join, leave, stop and resume are for {} only; status is for anyone.".format(
        NOTICE_PREFIX, COMMAND_PREFIX, who)


def is_notice(text: Any) -> bool:
    """Is this one of her own status lines? (For a filter that must not take
    them for her speech.)"""
    return isinstance(text, str) and text.lstrip().lower().startswith(NOTICE_PREFIX)


def _same_account(a: Any, b: Any) -> bool:
    if a is None or b is None:
        return False
    sa, sb = str(a).strip(), str(b).strip()
    return bool(sa) and sa not in ("0", "None") and sa == sb


def parse_owner_command(text: Any, author_id: Any, owner_id: Any) -> Optional[VoiceCommand]:
    """None if the message is not a !voice command at all; else what it meant
    and whether this author may run it. Pure."""
    if not isinstance(text, str):
        return None
    t = text.lstrip()
    if t[:len(COMMAND_PREFIX)].lower() != COMMAND_PREFIX:
        return None
    rest = t[len(COMMAND_PREFIX):]
    if rest and not rest[0].isspace():
        return None                                  # "!voices", "!voicejoin"
    parts = rest.split()
    if not parts:
        return VoiceCommand("help", True, "no subcommand")
    sub = parts[0].lower()
    if sub not in KNOWN:
        return VoiceCommand("unknown", False, "not a voice command")
    if len(parts) > 1:
        return VoiceCommand("unknown", False, "extra words after the command")
    if sub in OWNER_ONLY and not _same_account(author_id, owner_id):
        return VoiceCommand(sub, False, "owner only")
    return VoiceCommand(sub, True, "")
