"""portrait_avatar.py -- a Discord person's own avatar, fetched ONLY after that person's recorded yes (build 161).

(ASTRA_PORTRAIT_AVATAR, Wren for Jasper, 29 Nov 2026.)  Part of the ASTRA_PORTRAIT_CONSENT flow, not a second one:
portrait_consent.on_granted calls the callable this module builds (env['avatar']) and nothing else does.  So
  * nothing is downloaded on a request, an offer, a no, an unclear answer, in shadow mode, or with the switch off;
  * what may be downloaded is bound to the person who said yes: the URL must be Discord's own CDN, https, and its path must
    carry that person's recorded Discord account id (a link to anyone else's avatar, or to any other host, is refused);
  * a Discord default avatar (no picture of their own) is not a picture of them and is never kept.

The bridge (astra_discord.row_from) mirrors the avatar URL of each speaker into the inbox row when ASTRA_PORTRAIT_AVATAR=1.
A URL is a pointer, not an image: it is only followed here.  The bytes go back to portrait_consent._from_avatar, which crops
to the face when exactly one is found, and saves one re-encoded JPEG (no metadata) as portrait.jpg, same as the camera path.

Switch ASTRA_PORTRAIT_AVATAR: unset/0 = off (env['avatar'] is not supplied, a yes on Discord ends honestly as no_image_source).
"""
from __future__ import annotations

import os
import re
import urllib.parse
import urllib.request
from typing import Any, Callable, Dict, Iterable, List, Optional

SWITCH = "ASTRA_PORTRAIT_AVATAR"
MAX_BYTES = 8_000_000
TIMEOUT_S = 8.0
HOSTS = ("cdn.discordapp.com", "media.discordapp.net")
LOOKBACK_ROWS = 4000                       # newest inbox rows looked at for a speaker's avatar URL
_ID_RE = re.compile(r"[1-9][0-9]{0,19}")

last_refusal: Optional[str] = None          # why the last fetch gave nothing (for the log / the outcome detail)


def on() -> bool:
    return os.environ.get(SWITCH, "0").strip().lower() in ("1", "on", "yes", "true")


def url_belongs_to(url: Any, uid: Any) -> bool:
    """True only for an https URL on Discord's CDN whose path is that account's own avatar (user or server avatar).
    Pure.  Default avatars (/embed/avatars/) and every other host or account are refused."""
    uid = str(uid or "")
    if not _ID_RE.fullmatch(uid):
        return False
    try:
        u = urllib.parse.urlsplit(str(url or ""))
    except ValueError:
        return False
    if u.scheme != "https" or (u.hostname or "").lower() not in HOSTS or u.port not in (None, 443) or u.username or u.password:
        return False
    path = urllib.parse.unquote(u.path)
    return bool(re.match(r"^/avatars/" + uid + r"/[A-Za-z0-9_]+\.(?:png|jpg|jpeg|webp|gif)$", path)
                or re.match(r"^/guilds/[0-9]{1,20}/users/" + uid + r"/avatars/[A-Za-z0-9_]+\.(?:png|jpg|jpeg|webp|gif)$", path))


def discord_ids(person: Dict[str, Any], book: Optional[Dict[str, Any]] = None) -> List[str]:
    """Every Discord account id recorded for this person: their own entry and any entry linked to it (same_as)."""
    if book is None:
        try:
            import consent_core as core  # noqa: PLC0415
            book = core._people_mod().load_store()
        except Exception:  # noqa: BLE001
            return []
    key = str(person.get("key") or "")
    out: List[str] = []
    for k, e in (book or {}).items():
        if not isinstance(e, dict):
            continue
        if k == key or str(e.get("same_as") or "") == key:
            uid = str(((e.get("platform_ids") or {}).get("discord")) or "")
            if _ID_RE.fullmatch(uid) and uid not in out:
                out.append(uid)
    return out


def newest_avatar_url(ids: Iterable[str], rows: List[Dict[str, Any]]) -> Optional[str]:
    """The newest mirrored message from one of these accounts that carries a URL belonging to that account."""
    want = {str(i) for i in ids}
    for r in reversed(rows[-LOOKBACK_ROWS:]):
        if not isinstance(r, dict):
            continue
        uid = str(r.get("author_id") or "")
        if uid in want and url_belongs_to(r.get("avatar_url"), uid):
            return str(r["avatar_url"])
    return None


def _open(url: str, timeout: float) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "Astra-portrait/1 (avatar kept after a yes)", "Accept": "image/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:      # noqa: S310  (https + CDN host checked above)
        ctype = str(r.headers.get("Content-Type") or "").lower()
        if ctype and not ctype.startswith("image/"):
            return b""
        return r.read(MAX_BYTES + 1)


def make_fetcher(inbox: Optional[Callable[[], List[Dict[str, Any]]]] = None, opener: Optional[Callable[[str, float], bytes]] = None,
                 book: Optional[Dict[str, Any]] = None) -> Callable[[Dict[str, Any]], Optional[bytes]]:
    """env['avatar']: person -> the bytes of their own Discord avatar, or None.  Called only from on_granted (a recorded yes)."""
    def fetch(person: Dict[str, Any]) -> Optional[bytes]:
        global last_refusal
        last_refusal = None
        ids = discord_ids(person, book)
        if not ids:
            last_refusal = "no Discord account on record for this person"
            return None
        try:
            if inbox is None:
                import discord_state as ds  # noqa: PLC0415
                rows = ds.inbox()
            else:
                rows = inbox()
        except Exception as exc:  # noqa: BLE001
            last_refusal = "inbox unreadable: " + type(exc).__name__
            return None
        url = newest_avatar_url(ids, rows)
        if not url:
            last_refusal = "no avatar of their own is known (a default avatar is not kept)"
            return None
        try:
            raw = (opener or _open)(url, TIMEOUT_S)
        except Exception as exc:  # noqa: BLE001
            last_refusal = "download failed: " + type(exc).__name__
            return None
        if not raw or len(raw) > MAX_BYTES:
            last_refusal = "download empty or too large"
            return None
        return raw
    return fetch


def bridge_avatar_url(author: Any) -> str:
    """For astra_discord.row_from: the CDN URL of the speaker's own avatar (256 px png), '' if none/default/switch off."""
    if not on():
        return ""
    try:
        if getattr(author, "avatar", None) is None and getattr(author, "guild_avatar", None) is None:
            return ""                                    # a Discord default avatar is not a picture of them
        asset = getattr(author, "display_avatar", None)
        if asset is None:
            return ""
        url = str(asset.replace(size=256, format="png"))
        return url if url_belongs_to(url, getattr(author, "id", "")) else ""
    except Exception:  # noqa: BLE001
        return ""