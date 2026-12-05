# -*- coding: utf-8 -*-
#
# Vendored from discord-ext-voice-recv @ ac04ea7b0941112e83767cf1c1469b408fa06748 (MIT; see
# LICENSE and NOTICE in this folder).  LOCAL CHANGES:
#   * The hook cannot raise.  discord.py awaits it inside DiscordVoiceWebSocket.received_message,
#     and an exception there ends the voice-ws poll task (`_poll_voice_ws` only handles
#     ConnectionClosed/TimeoutError): no more op 5 mappings, no more DAVE transitions, silently.
#   * The own SSRC is registered with vc.user.id (always known) instead of vc.guild.me.id (needs
#     the member cache).
#   * op 4 hands the reader the new key AND mode (voice-recv issue #59).
#   * op 5 and op 12 tell the DaveGuard who an SSRC is (it releases held frames at once) and
#     op 5 tells it who is speaking (watchdog: a speaking op with no audio frame is a dead path).
#   * Ops 18 (flags) and 20 (platform) and the video stream objects are dropped: not needed.

from __future__ import annotations

import logging

from discord.enums import SpeakingState, try_enum

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from typing import Dict, Any

    from discord.gateway import DiscordVoiceWebSocket
    from .voice_client import VoiceRecvClient

log = logging.getLogger(__name__)


# fmt: off
IDENTIFY                  = 0
SELECT_PROTOCOL           = 1
READY                     = 2
HEARTBEAT                 = 3
SESSION_DESCRIPTION       = 4  # (aka SELECT_PROTOCOL_ACK)
SPEAKING                  = 5
HEARTBEAT_ACK             = 6
RESUME                    = 7
HELLO                     = 8
RESUMED                   = 9
CLIENT_CONNECT            = 11
VIDEO                     = 12
CLIENT_DISCONNECT         = 13
# fmt: on


async def hook(self: DiscordVoiceWebSocket, msg: Dict[str, Any]):
    try:
        await _hook(self, msg)
    except Exception:
        log.exception("Error in the voice websocket hook (ignored, op=%r)", msg.get('op') if isinstance(msg, dict) else None)


async def _hook(self: DiscordVoiceWebSocket, msg: Dict[str, Any]):
    op: int = msg['op']
    data: Dict[str, Any] = msg.get('d') or {}
    vc: VoiceRecvClient = self._connection.voice_client  # type: ignore

    if op == self.READY:
        vc._add_ssrc(vc.user.id, data['ssrc'])

    elif op == self.SESSION_DESCRIPTION:
        if vc._reader:
            # TODO: remove bytes cast once type is fixed in dpy
            vc._reader.update_crypto(self._connection.mode, bytes(self.secret_key))  # type: ignore

    elif op == self.SPEAKING:
        # this event refers to the speaking MODE, e.g. priority speaker
        # it also sends the user's ssrc
        uid = int(data['user_id'])
        ssrc = data['ssrc']
        vc._add_ssrc(uid, ssrc)
        if vc._reader:
            vc._reader.guard.note_speaking(uid, ssrc, int(data.get('speaking') or 0))
        member = vc.guild.get_member(uid)
        state = try_enum(SpeakingState, data['speaking'])
        vc.dispatch("voice_member_speaking_state", member, ssrc, state)

    elif op == CLIENT_CONNECT:
        uids = [int(uid) for uid in data['user_ids']]

        # Multiple user IDs means this is the initial member list
        for uid in uids:
            member = vc.guild.get_member(uid)
            vc.dispatch("voice_member_connect", member)

    elif op == VIDEO:
        # op 12 also carries the user's AUDIO ssrc, which is why it matters here
        uid = int(data['user_id'])
        if data.get('audio_ssrc'):
            vc._add_ssrc(uid, data['audio_ssrc'])

    elif op == CLIENT_DISCONNECT:
        uid = int(data['user_id'])
        ssrc = vc._get_ssrc_from_id(uid)

        if vc._reader and ssrc is not None:
            log.debug("Destroying decoder for %s, ssrc=%s", uid, ssrc)
            vc._reader.packet_router.destroy_decoder(ssrc)

        vc._remove_ssrc(user_id=uid)
        member = vc.guild.get_member(uid)
        vc.dispatch("voice_member_disconnect", member, ssrc)
