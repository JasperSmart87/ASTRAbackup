# -*- coding: utf-8 -*-
"""Receive stack: discord-ext-voice-recv (vendored, see NOTICE) plus the hardened DAVE layer.

Nothing in her app imports this package.  `dave_guard` is importable without discord.py (it
only needs davey for a constant); the rest needs the voice venv (discord.py 2.7.1, davey,
PyNaCl).  Typical use:

    vc = await channel.connect(cls=VoiceRecvClient)
    vc.listen(CallbackSink(on_pcm))          # a DaveGuard is built from the live connection
    ...
    vc.guard.snapshot()                      # counters, onset loss, needs_rejoin
"""

from .dave_guard import DaveGuard, GuardConfig, OPUS_SILENCE, strip_rtp_padding, classify_decrypt_error
from .opus import VoiceData
from .sinks import AudioSink, BasicSink, CallbackSink
from .reader import AudioReader, UserRef
from .voice_client import VoiceRecvClient
from .apicheck import check_private_apis

__title__ = 'astra_voice.recv'
__license__ = 'MIT (vendored part), see LICENSE'
__upstream__ = 'https://github.com/imayhaveborkedit/discord-ext-voice-recv @ ac04ea7b0941112e83767cf1c1469b408fa06748'
