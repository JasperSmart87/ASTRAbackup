# -*- coding: utf-8 -*-
"""Drift detector for every private or semi-private API the receive stack leans on.

Why: the 2026-09-03 write-up of the same fix lists "six pieces of other people's code, four of
those private internals that could change without warning", and discord.py renamed things between
2.6 and 2.7 already.  A discord.py or davey update that breaks one of these would otherwise show
up as a deaf bot at runtime.  `check_private_apis()` is cheap, offline, and is run by the spike
before it connects (and meant for `python -m astra_voice --check`).

It inspects the INSTALLED packages (source text for attributes that are only assigned inside
__init__), never connects anywhere, and never raises.
"""
from __future__ import annotations

import inspect
from typing import Any, Dict, List, Tuple

TESTED = {"discord.py": "2.7.1", "davey": "0.1.6", "PyNaCl": "1.5.0"}


def _src(obj: Any) -> str:
    try:
        return inspect.getsource(obj)
    except Exception:
        return ""


def check_private_apis() -> Dict[str, Any]:
    checks: List[Tuple[str, bool, str]] = []

    def add(name: str, ok: bool, detail: str = "") -> None:
        checks.append((name, bool(ok), detail))

    versions: Dict[str, str] = {}
    try:
        import discord
        versions["discord.py"] = discord.__version__
    except Exception as e:  # pragma: no cover
        add("import discord", False, repr(e))
        return {"ok": False, "checks": checks, "versions": versions, "tested": TESTED}
    try:
        import davey
        versions["davey"] = davey.__version__
    except Exception as e:
        add("import davey", False, repr(e))
        davey = None  # type: ignore
    try:
        import nacl
        versions["PyNaCl"] = nacl.__version__
    except Exception as e:
        add("import nacl", False, repr(e))

    # --- discord.py: the connection state (private: `_connection`, plain attributes set in __init__)
    try:
        from discord.voice_state import VoiceConnectionState as VCS
        init_src = _src(VCS.__init__)
        # _runner: the 'Voice websocket poller' task that reader._liveness() watches (a dead poller is a deaf call)
        for attr in ("dave_session", "dave_protocol_version", "_socket_reader", "mode", "secret_key", "socket", "_runner"):
            add("VoiceConnectionState.%s assigned in __init__" % attr, ("self.%s" % attr) in init_src)
        for meth in ("add_socket_listener", "remove_socket_listener", "send_packet", "reinit_dave_session"):
            add("VoiceConnectionState.%s" % meth, callable(getattr(VCS, meth, None)))
        add("VoiceConnectionState.can_encrypt (property)", isinstance(getattr(VCS, "can_encrypt", None), property))
        add("VoiceConnectionState.__init__(voice_client, *, hook)", "hook" in inspect.signature(VCS.__init__).parameters)
    except Exception as e:
        add("discord.voice_state.VoiceConnectionState", False, repr(e))

    # --- discord.py: the voice client
    try:
        VC = discord.VoiceClient
        add("VoiceClient.create_connection_state", callable(getattr(VC, "create_connection_state", None)))
        add("VoiceClient._connection assigned in __init__", "self._connection" in _src(VC.__init__))
        add("VoiceClient._get_voice_packet encrypts via dave_session", "dave_session" in _src(VC._get_voice_packet))
        add("VoiceClient.supported_modes has aead_xchacha20_poly1305_rtpsize",
            "aead_xchacha20_poly1305_rtpsize" in tuple(getattr(VC, "supported_modes", ())))
        add("VoiceClient.wait_until_connected", callable(getattr(VC, "wait_until_connected", None)))
        # read by the reader on every crypto resync (issue #59) and by the spike's stats
        add("VoiceClient.mode / .secret_key (properties)",
            isinstance(getattr(VC, "mode", None), property) and isinstance(getattr(VC, "secret_key", None), property))
        add("VoiceClient._player assigned in __init__ (stop() in recv/voice_client.py)", "self._player" in _src(VC.__init__))
        # a mode discord.py negotiates that we cannot decrypt would raise NotImplementedError in listen(): loud, but
        # only when the call is already joined (review 2026-10-05); better named here, before a connection
        from .reader import PacketDecryptor
        missing = [m for m in tuple(getattr(VC, "supported_modes", ())) if m not in PacketDecryptor.supported_modes]
        add("every mode discord.py can negotiate has a PacketDecryptor", not missing, "no decryptor for: %s" % ", ".join(missing))
    except Exception as e:
        add("discord.VoiceClient", False, repr(e))

    # --- discord.py: the voice websocket and its hook
    try:
        from discord.gateway import DiscordVoiceWebSocket as WS
        add("DiscordVoiceWebSocket.received_message awaits self._hook", "self._hook" in _src(WS.received_message))
        add("DiscordVoiceWebSocket op numbers (READY 2, SESSION_DESCRIPTION 4, SPEAKING 5)",
            (WS.READY, WS.SESSION_DESCRIPTION, WS.SPEAKING) == (2, 4, 5))
        add("DiscordVoiceWebSocket.speak / MLS ops present", hasattr(WS, "MLS_WELCOME") and hasattr(WS, "DAVE_EXECUTE_TRANSITION"))
    except Exception as e:
        add("discord.gateway.DiscordVoiceWebSocket", False, repr(e))

    # --- discord.py: libopus wrapper
    try:
        from discord import opus
        add("discord.opus.Decoder.decode(data, *, fec)", "fec" in inspect.signature(opus.Decoder.decode).parameters)
        add("discord.opus.Decoder.FRAME_SIZE == 3840 and SAMPLES_PER_FRAME == 960",
            (opus.Decoder.FRAME_SIZE, opus.Decoder.SAMPLES_PER_FRAME) == (3840, 960))
        add("libopus loaded", opus.is_loaded() or _try_load_opus(opus))
    except Exception as e:
        add("discord.opus", False, repr(e))

    # --- davey
    if davey is not None:
        try:
            S = davey.DaveSession
            for meth in ("decrypt", "encrypt_opus", "set_passthrough_mode", "can_passthrough", "get_decryption_stats", "get_user_ids"):
                add("davey.DaveSession.%s" % meth, callable(getattr(S, meth, None)))
            add("davey.DaveSession.ready (attribute)", hasattr(S, "ready"))
            add("davey.MediaType.audio", hasattr(davey.MediaType, "audio"))
            doc = (getattr(S.decrypt, "__text_signature__", None) or "")
            add("davey.DaveSession.decrypt(user_id, media_type, packet) signature", "user_id" in doc or doc == "" or "packet" in doc, doc)
        except Exception as e:
            add("davey.DaveSession", False, repr(e))

    # --- PyNaCl
    try:
        import nacl.secret
        add("nacl.secret.Aead", hasattr(nacl.secret, "Aead"))
    except Exception as e:
        add("nacl.secret", False, repr(e))

    bad = [c for c in checks if not c[1]]
    drift = {k: (versions.get(k), v) for k, v in TESTED.items() if versions.get(k) and versions.get(k) != v}
    return {
        "ok": not bad,
        "checks": checks,
        "failed": [c[0] for c in bad],
        "versions": versions,
        "tested": TESTED,
        "version_drift": drift,
    }


def _try_load_opus(opus_mod: Any) -> bool:
    try:
        opus_mod.Decoder()
        return opus_mod.is_loaded()
    except Exception:
        return False
