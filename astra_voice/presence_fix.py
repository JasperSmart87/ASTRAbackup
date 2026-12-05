"""ASTRA_VOICE_PRESENCE_FIX helpers (default ON since 3 Dec 2026; 0 = the old channel.members path).

Count occupants from guild._voice_states for the matched channel and keep
users even when guild.get_member returns None. Also format a presence log
line for the watched room even when the bot is not connected.
"""
from __future__ import annotations

import os
from typing import Any, Callable, Optional


def presence_fix_on() -> bool:
    raw = os.environ.get("ASTRA_VOICE_PRESENCE_FIX", "1")
    return str(raw or "1").strip().lower() in ("1", "on", "yes", "true")


def _clean(name: Any, cleaner: Optional[Callable[[Any], str]] = None) -> str:
    if cleaner is not None:
        try:
            return (cleaner(name) or "").strip()
        except Exception:
            pass
    return " ".join(str(name or "").split())


def _is_bot(obj: Any) -> Optional[bool]:
    if obj is None:
        return None
    val = getattr(obj, "bot", None)
    if val is None:
        return None
    return bool(val)


def _row(user_id: int, display_name: str) -> dict:
    name = (display_name or "").strip() or ("user " + str(user_id))
    return {"id": str(user_id), "display_name": name}


def _display_name(user_id: int, member: Any, state: Any, cleaner: Optional[Callable[[Any], str]] = None) -> str:
    candidates = []
    for obj in (
        member,
        getattr(state, "member", None) if state is not None else None,
        getattr(state, "user", None) if state is not None else None,
    ):
        if obj is None:
            continue
        for attr in ("display_name", "global_name", "nick", "name"):
            val = getattr(obj, attr, None)
            if val:
                candidates.append(val)
                break
    for raw in candidates:
        name = _clean(raw, cleaner)
        if name:
            return name
    return "user " + str(user_id)


def human_rows_from_members(channel: Any, cleaner: Optional[Callable[[Any], str]] = None) -> list[dict]:
    """Pre-fix path: channel.members (drops occupants guild.get_member cannot see).

    Row shape matches the live snapshot: {'id': str, 'display_name': str}, sorted by id.
    """
    if channel is None:
        return []
    humans: list[dict] = []
    for member in getattr(channel, "members", None) or []:
        if getattr(member, "bot", False):
            continue
        mid = int(getattr(member, "id", 0) or 0)
        if mid <= 0:
            continue
        humans.append(_row(mid, _clean(getattr(member, "display_name", "") or "", cleaner)))
    return sorted(humans, key=lambda row: int(row["id"]))


def human_rows_from_voice_states(channel: Any, cleaner: Optional[Callable[[Any], str]] = None) -> list[dict]:
    """Fix path: count from guild._voice_states; keep users even if get_member is None."""
    if channel is None:
        return []
    guild = getattr(channel, "guild", None)
    channel_id = int(getattr(channel, "id", 0) or 0)
    states = getattr(guild, "_voice_states", None) if guild is not None else None
    if not states or channel_id <= 0:
        return human_rows_from_members(channel, cleaner)

    get_member = getattr(guild, "get_member", None)
    humans: list[dict] = []
    seen: set[int] = set()
    for user_id, state in list(states.items()):
        try:
            uid = int(user_id)
        except (TypeError, ValueError):
            continue
        if uid <= 0 or uid in seen:
            continue
        st_ch = getattr(state, "channel", None) if state is not None else None
        st_id = int(getattr(st_ch, "id", 0) or 0) if st_ch is not None else 0
        if st_id != channel_id:
            continue
        member = None
        if callable(get_member):
            try:
                member = get_member(uid)
            except Exception:
                member = None
        botness = _is_bot(member)
        if botness is None:
            botness = _is_bot(getattr(state, "member", None) if state is not None else None)
        if botness is None:
            botness = _is_bot(getattr(state, "user", None) if state is not None else None)
        if botness is True:
            continue
        seen.add(uid)
        humans.append(_row(uid, _display_name(uid, member, state, cleaner)))
    return sorted(humans, key=lambda row: int(row["id"]))


def human_rows_for_channel(
    channel: Any,
    *,
    use_fix: Optional[bool] = None,
    cleaner: Optional[Callable[[Any], str]] = None,
) -> list[dict]:
    if channel is None:
        return []
    if use_fix is None:
        use_fix = presence_fix_on()
    if use_fix:
        return human_rows_from_voice_states(channel, cleaner)
    return human_rows_from_members(channel, cleaner)


def _channel_id(obj: Any) -> int:
    if obj is None:
        return 0
    try:
        return int(getattr(obj, "id", 0) or 0)
    except (TypeError, ValueError):
        return 0


def _event_kind(before: Any, after: Any, watched_id: int) -> str:
    before_id = _channel_id(getattr(before, "channel", None) if before is not None else None)
    after_id = _channel_id(getattr(after, "channel", None) if after is not None else None)
    if after_id == watched_id and before_id != watched_id:
        return "joined"
    if before_id == watched_id and after_id != watched_id:
        return "left"
    return "updated"


def watched_presence_line(
    snapshot: dict | None,
    channel: Any,
    member: Any,
    before: Any,
    after: Any,
) -> Optional[str]:
    """Log line for a presence event on the watched room, or None if not relevant."""
    if channel is None:
        return None
    watched_id = _channel_id(channel)
    if watched_id <= 0:
        return None
    before_id = _channel_id(getattr(before, "channel", None) if before is not None else None)
    after_id = _channel_id(getattr(after, "channel", None) if after is not None else None)
    if before_id != watched_id and after_id != watched_id:
        return None
    kind = _event_kind(before, after, watched_id)
    mid = int(getattr(member, "id", 0) or 0) if member is not None else 0
    who = _display_name(mid, member, after or before)
    if mid:
        who = f"{who} ({mid})"
    humans = (snapshot or {}).get("humans") or []
    names = []
    for row in humans:
        if isinstance(row, dict):
            names.append(str(row.get("display_name") or row.get("id") or "?"))
        else:
            names.append(str(row))
    name_bit = ", ".join(names) if names else "none"
    ch_name = getattr(channel, "name", None) or "unknown"
    return (
        f"[VOICE] watched room {ch_name} id={watched_id}: {who} {kind}; "
        f"humans={len(humans)} [{name_bit}]"
    )


def guild_voice_overview(guild: Any, cleaner: Optional[Callable[[Any], str]] = None) -> list[dict]:
    """Every voice channel in the guild with the humans the voice-state cache holds in it.

    Rows: {'id': str, 'name': str, 'humans': [display names]}. Built from guild._voice_states
    (not channel.members) so a member the member cache dropped is still counted."""
    out: list[dict] = []
    if guild is None:
        return out
    channels = list(getattr(guild, "voice_channels", None) or [])
    for ch in channels:
        try:
            rows = human_rows_for_channel(ch, use_fix=True, cleaner=cleaner)
        except Exception:
            rows = []
        out.append({"id": str(getattr(ch, "id", "")), "name": str(getattr(ch, "name", "?")),
                    "humans": [str(r.get("display_name") or r.get("id") or "?") for r in rows]})
    return out


def overview_text(rows: list[dict], skip_id: str = "") -> str:
    """'Name(2: A, B); Other(0)' for the channels in rows, optionally without skip_id."""
    parts = []
    for row in rows:
        if skip_id and row.get("id") == skip_id:
            continue
        names = row.get("humans") or []
        parts.append("%s(%d%s)" % (row.get("name"), len(names), (": " + ", ".join(names)) if names else ""))
    return "; ".join(parts) if parts else "none"
