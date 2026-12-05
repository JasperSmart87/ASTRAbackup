"""voice_notes (voice_start_sleep_r22_pkg, Wren, 2 Nov 2026) - Discord voice notes, in and out.

IN  (ASTRA_DISCORD_VOICE_NOTES_IN, only "1"): a Discord voice note has an empty message body and one
    audio/ogg attachment, so astra_discord.row_from dropped it as "no text". With this switch on the
    bridge downloads the note, transcribes it on CPU with the Whisper model she already hears with
    (astra_voice.stt.resolve_whisper_model: local only, never a download), and mirrors it as an
    ordinary row whose text is a plain fact: "[voice note from Jaspie, 12 s, transcribed]: <words>".
    The model is loaded for the note and released after it, and is not loaded at all when the machine
    has less free memory than MIN_FREE_MB; then the row says so ("not transcribed: ...").
OUT (ASTRA_DISCORD_VOICE_NOTES_OUT, only "1"): a reply, post or private message whose text begins
    with "[voice note]" is spoken in her own Piper voice (astra_voice.tts_source) and sent as a Discord
    voice message (OGG/Opus, voice flag, waveform). If Discord refuses that, it goes as a plain audio
    attachment; if the audio cannot be made, as the same words in text. Text with no marker goes
    exactly as before. Nothing here picks for her: the marker is hers to write or not.
Off = nothing in this module runs; astra_discord and app.py behave byte-for-byte as before.
"""
from __future__ import annotations

import base64
import gc
import io
import os
import re
import sys
import threading
import time
from typing import Any, Optional, Tuple

IN_VAR = 'ASTRA_DISCORD_VOICE_NOTES_IN'
OUT_VAR = 'ASTRA_DISCORD_VOICE_NOTES_OUT'
MIN_FREE_MB = 600          # whisper base int8 on CPU peaks near 300 MB; the rest is margin for her
MAX_NOTE_BYTES = 8 * 1024 * 1024
MAX_NOTE_S = 600.0         # longer notes: the first 10 minutes are transcribed, and the row says so
TEXT_CAP = 1800
SPEAK_CAP = 1500           # characters spoken in one voice note
MARK_RE = re.compile(r'^\s*\[\s*voice[ _-]?note\s*\]\s*[:\-\u2013\u2014]?\s*', re.I)
OFFER_FACT = ('My Discord replies, posts and private messages go as text; one that begins with [voice note] '
              'is spoken in my Piper voice and sent as a Discord voice message instead.')
FLAG_VOICE = 8192

_LOCK = threading.Lock()   # one transcription or one rendering at a time: bounded memory


def in_on() -> bool:
    return os.environ.get(IN_VAR, '0') == '1'


def out_on() -> bool:
    return os.environ.get(OUT_VAR, '0') == '1'


HINT_VAR = 'ASTRA_DISCORD_VOICE_NOTES_HINT'   # r22b: where and how the reply-as-voice-note fact is shown


def hint_on() -> bool:
    """ASTRA_DISCORD_VOICE_NOTES_HINT ('1' only), and only with VOICE_NOTES_OUT on: the fact is true only then."""
    return out_on() and os.environ.get(HINT_VAR, '0') == '1'


def hint_fact(voice_in: bool = False, private: bool = False) -> str:
    """One plain fact, placed before the quoted Discord room (not inside it). Says what is possible, never what to do.
    2 Nov 2026 16:01: told only 'replies go as text; [voice note] ...' at the end of the quoted room, she said a spoken
    reply had to wait until she was connected to the voice channel."""
    where = 'here in this DM' if private else 'here in this channel'
    first = 'Fact: this message reached me as a voice note, transcribed. ' if voice_in else 'Fact: '
    return (first + f'I can answer {where} as a Discord voice message in my own voice, no voice room needed: '
            'a reply that begins with [voice note] is spoken and sent that way. Text is the usual way; which one is my choice.')


ABILITY_LINE = (' Voice notes: a reply, post or private message of mine that begins with [voice note] is spoken in my own '
                'voice and sent as a Discord voice message right there in the text chat or DM; that needs no voice room.')
VOICE_ROOM_NOTE = ' (the voice room is for talking live; a voice note needs no voice room)'


# ------------------------------------------------------------------ IN
def voice_attachment(message: Any) -> Any:
    """The voice-note attachment of a message with no text, or None."""
    if str(getattr(message, 'content', '') or '').strip():
        return None
    flags = getattr(message, 'flags', None)
    flagged = bool(getattr(flags, 'voice', False))
    for att in list(getattr(message, 'attachments', None) or []):
        is_voice = False
        try:
            is_voice = bool(att.is_voice_message())
        except Exception:  # noqa: BLE001 - older/fake attachment: decide from the fields
            is_voice = getattr(att, 'waveform', None) is not None and getattr(att, 'duration', None) is not None
        ctype = str(getattr(att, 'content_type', '') or '').lower()
        if is_voice or (flagged and ctype.startswith('audio/')):
            return att
    return None


def free_mb() -> Optional[float]:
    """Free physical memory in MB, or None when it cannot be read."""
    try:
        if sys.platform == 'win32':
            import ctypes  # noqa: PLC0415

            class _MS(ctypes.Structure):
                _fields_ = [('dwLength', ctypes.c_ulong), ('dwMemoryLoad', ctypes.c_ulong),
                            ('ullTotalPhys', ctypes.c_ulonglong), ('ullAvailPhys', ctypes.c_ulonglong),
                            ('ullTotalPageFile', ctypes.c_ulonglong), ('ullAvailPageFile', ctypes.c_ulonglong),
                            ('ullTotalVirtual', ctypes.c_ulonglong), ('ullAvailVirtual', ctypes.c_ulonglong),
                            ('ullAvailExtendedVirtual', ctypes.c_ulonglong)]
            st = _MS()
            st.dwLength = ctypes.sizeof(_MS)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
                return st.ullAvailPhys / 1048576.0
            return None
        with open('/proc/meminfo', encoding='ascii') as fh:
            for ln in fh:
                if ln.startswith('MemAvailable:'):
                    return int(ln.split()[1]) / 1024.0
    except Exception:  # noqa: BLE001
        return None
    return None


def decode_16k(data: bytes):
    """float32 mono 16 kHz samples of an audio file's bytes (PyAV, through faster-whisper)."""
    from faster_whisper.audio import decode_audio  # noqa: PLC0415
    return decode_audio(io.BytesIO(data), sampling_rate=16000)


def transcribe(data: bytes, model=None, names=()) -> Tuple[str, float, str]:
    """(text, seconds, problem). problem is '' when transcribed; text is '' when nothing was heard."""
    if not data:
        return '', 0.0, 'the audio file was empty'
    if len(data) > MAX_NOTE_BYTES:
        return '', 0.0, f'the file is {len(data) // 1048576} MB, over the {MAX_NOTE_BYTES // 1048576} MB limit'
    with _LOCK:
        try:
            audio = decode_16k(data)
        except Exception as e:  # noqa: BLE001
            return '', 0.0, f'the audio could not be decoded ({type(e).__name__})'
        seconds = float(len(audio)) / 16000.0
        cut = ''
        if seconds > MAX_NOTE_S:
            audio = audio[:int(MAX_NOTE_S * 16000)]
            cut = f'; only the first {int(MAX_NOTE_S // 60)} min transcribed'
        own = model is None
        if own:
            mb = free_mb()
            if mb is not None and mb < MIN_FREE_MB:
                return '', seconds, f'{int(mb)} MB of memory free, {MIN_FREE_MB} MB needed'
            try:
                from astra_voice.stt import resolve_whisper_model  # noqa: PLC0415
                from faster_whisper import WhisperModel  # noqa: PLC0415
                model = WhisperModel(resolve_whisper_model(), device='cpu', compute_type='int8',
                                     cpu_threads=2, num_workers=1, local_files_only=True)
            except Exception as e:  # noqa: BLE001
                return '', seconds, f'the speech model could not be loaded ({type(e).__name__}: {str(e)[:80]})'
        try:
            prompt = None
            try:   # the prompt she hears calls with ("Hey Astra. Hey Jasper."), plus the sender's name
                from astra_voice.stt import build_prompt  # noqa: PLC0415
                prompt = build_prompt([n for n in names if n]) or None
            except Exception:  # noqa: BLE001
                prompt = None
            it, _info = model.transcribe(audio, language='en', beam_size=1, vad_filter=True,
                                         condition_on_previous_text=False, initial_prompt=prompt)
            text = ' '.join(' '.join(str(s.text or '').split()) for s in it).strip()
        except Exception as e:  # noqa: BLE001
            return '', seconds, f'transcription failed ({type(e).__name__})'
        finally:
            if own:
                model = None
                gc.collect()
        return text[:TEXT_CAP], seconds, cut.lstrip('; ') if cut else ''


def _secs(seconds: float) -> str:
    s = int(round(max(0.0, float(seconds or 0))))
    return f'{s} s' if s < 120 else f'{s // 60} min {s % 60} s'


def row_text(name: str, seconds: float, text: str, problem: str) -> str:
    """The plain fact that stands for a voice note in her mirror."""
    who = ' '.join(str(name or '?').split())[:40]
    if text and (not problem or problem.startswith('only the first')):
        extra = f'; {problem}' if problem else ''
        return f'[voice note from {who}, {_secs(seconds)}, transcribed{extra}]: {text}'
    if not problem:
        return f'[voice note from {who}, {_secs(seconds)}, transcribed: no words were heard]'
    return f'[voice note from {who}, {_secs(seconds)}; not transcribed: {problem}]'


# ------------------------------------------------------------------ OUT
def split_marker(text: Any) -> Tuple[bool, str]:
    """(asks for a voice note, the words without the marker). With ASTRA_DISCORD_VOICE_NOTE_ANYWHERE a marker
    later in the text counts too, and the words are the ones to speak (split_parts)."""
    s = str(text or '')
    m = MARK_RE.match(s)
    if m:
        return True, s[m.end():].strip()
    if anywhere_on():
        found, _before, spoken = split_parts(s)
        if found:
            return True, spoken
    return False, s


ANYWHERE_VAR = 'ASTRA_DISCORD_VOICE_NOTE_ANYWHERE'   # r22c
ANY_RE = re.compile(r'\[\s*voice[ _-]?note\s*\]\s*[:\-\u2013\u2014]?\s*', re.I)
# a speaker label she writes after the marker, e.g. '*Astra's voice*:' or '(my voice):' -- a label, not words to say
LABEL_RE = re.compile(r'^\s*(?:\*{1,2}[^*\n]{1,40}\*{1,2}|_[^_\n]{1,40}_|\([^)\n]{1,40}\)|\[[^\]\n]{1,40}\])\s*:\s*')
_QUOTES = {'"': '"', '\u201c': '\u201d'}   # double quotes only: a single one may be an apostrophe


def anywhere_on() -> bool:
    """ASTRA_DISCORD_VOICE_NOTE_ANYWHERE ('1' only), and only with VOICE_NOTES_OUT on."""
    return out_on() and os.environ.get(ANYWHERE_VAR, '0') == '1'


def _unquote(t: str) -> str:
    """Quotes around the whole spoken part come off ("Got it." -> Got it.); quotes inside it stay."""
    t = t.strip()
    close = _QUOTES.get(t[:1])
    if close and len(t) >= 2 and t.endswith(close) and close not in t[1:-1] and t[0] not in t[1:-1]:
        return t[1:-1].strip()
    return t


def split_parts(text: Any) -> Tuple[bool, str, str]:
    """(marker found anywhere, text before it, words to speak). Her words only: the marker, a leading speaker label
    and quotes around the whole spoken part are taken off; nothing is added. Nothing after the marker -> the part
    before is spoken and no text is sent."""
    s = str(text or '')
    m = ANY_RE.search(s)
    if not m:
        return False, s, ''
    before = s[:m.start()].strip()
    after = ' '.join(ANY_RE.sub(' ', s[m.end():]).split())   # a second marker is not spoken
    after = _unquote(LABEL_RE.sub('', after, count=1))
    if not after.strip():
        return True, '', before
    return True, before, after


def encode_ogg_opus(pcm48k_mono: bytes) -> bytes:
    """48 kHz mono s16le -> OGG/Opus bytes (PyAV libopus, voip, 32 kbps)."""
    import av  # noqa: PLC0415
    import numpy as np  # noqa: PLC0415
    samples = np.frombuffer(pcm48k_mono, dtype=np.int16)
    buf = io.BytesIO()
    out = av.open(buf, mode='w', format='ogg')
    try:
        st = out.add_stream('libopus', rate=48000)
        st.layout = 'mono'
        st.bit_rate = 32000
        step = 960
        for i in range(0, len(samples), step):
            chunk = samples[i:i + step]
            if len(chunk) < step:
                chunk = np.concatenate([chunk, np.zeros(step - len(chunk), dtype=np.int16)])
            fr = av.AudioFrame.from_ndarray(chunk.reshape(1, -1), format='s16', layout='mono')
            fr.sample_rate = 48000
            fr.pts = i
            for pkt in st.encode(fr):
                out.mux(pkt)
        for pkt in st.encode(None):
            out.mux(pkt)
    finally:
        out.close()
    return buf.getvalue()


def waveform(pcm48k_mono: bytes, points: int = 64) -> bytes:
    """Up to `points` loudness bytes (0-255) over the clip, the shape Discord draws."""
    import numpy as np  # noqa: PLC0415
    x = np.frombuffer(pcm48k_mono, dtype=np.int16).astype(np.float32) / 32768.0
    if x.size == 0:
        return bytes(points)
    n = max(1, min(points, x.size))
    parts = np.array_split(np.abs(x), n)
    peaks = np.array([float(p.max()) if p.size else 0.0 for p in parts])
    top = float(peaks.max()) or 1.0
    return bytes(int(round(255 * v / top)) for v in peaks)


def render(text: str) -> Tuple[bytes, float, bytes]:
    """(ogg bytes, seconds, waveform) for her words in her Piper voice. Raises when it cannot."""
    import numpy as np  # noqa: PLC0415
    from astra_voice.tts_source import synthesize_to_pcm48k  # noqa: PLC0415
    words = ' '.join(str(text or '').split())[:SPEAK_CAP]
    if not words:
        raise ValueError('nothing to speak')
    with _LOCK:
        st = synthesize_to_pcm48k(words)
        if not st:
            raise ValueError('nothing to speak after cleaning the text')
        mono = np.frombuffer(st, dtype=np.int16)[0::2].copy().tobytes()   # left channel = the voice
        secs = len(mono) / 2 / 48000.0
        return encode_ogg_opus(mono), secs, waveform(mono)


def _file(ogg: bytes, filename: str = 'voice-message.ogg'):
    import discord  # noqa: PLC0415
    return discord.File(io.BytesIO(ogg), filename=filename)


async def send_voice(client, channel, ogg: bytes, seconds: float, wave: bytes, reference=None) -> str:
    """Post one Discord voice message (flag 8192, empty content, duration and waveform). The sent id."""
    import discord  # noqa: PLC0415
    from discord.http import handle_message_parameters  # noqa: PLC0415

    class _VoiceFile(discord.File):
        def to_dict(self, index):   # Discord reads these two fields to draw a voice message
            d = super().to_dict(index)
            d['duration_secs'] = round(float(seconds), 2)
            d['waveform'] = base64.b64encode(wave).decode('ascii')
            return d

    f = _VoiceFile(io.BytesIO(ogg), filename='voice-message.ogg')
    kw = {'file': f, 'flags': discord.MessageFlags(voice=True),
          'allowed_mentions': discord.AllowedMentions.none()}
    if reference is not None:
        kw['message_reference'] = (reference.to_message_reference_dict()
                                   if hasattr(reference, 'to_message_reference_dict') else reference)
    with handle_message_parameters(**kw) as params:
        mp = params.multipart
        if mp:
            for part in mp:   # Discord wants the voice file typed as audio
                if str(part.get('name', '')).startswith('files['):
                    part['content_type'] = 'audio/ogg'
        data = await client.http.send_message(channel.id, params=params)
    return str((data or {}).get('id') or '')


async def send_choice(client, channel, text: str, reference=None, log=None) -> Tuple[Any, str, str]:
    """Send `text` (her outbox words) to `channel`: as a voice note when she marked it so and the
    switch is on, else exactly channel.send(text[, reference]). Returns (sent message or None,
    sent id, how) where how is '' for an ordinary text send."""
    wants, words = split_marker(text) if out_on() else (False, text)
    if not wants:
        sent = (await channel.send(text, reference=reference)) if reference is not None else (await channel.send(text))
        return sent, str(getattr(sent, 'id', '') or ''), ''
    import asyncio  # noqa: PLC0415
    import discord  # noqa: PLC0415
    say = log or (lambda m: None)
    _before = ''
    if anywhere_on() and not MARK_RE.match(str(text or '')):
        # r22c ASTRA_DISCORD_VOICE_NOTE_ANYWHERE: her words before the marker go first, as text, as she wrote them
        _found, _before, words = split_parts(text)
    if _before:
        first = (await channel.send(_before, reference=reference)) if reference is not None else (await channel.send(_before))
        first_id = str(getattr(first, 'id', '') or '')
        try:
            _s, _sid, _how = await send_choice(client, channel, '[voice note] ' + words, None, log)
        except Exception as e:  # noqa: BLE001 -- the text is out: never let the record say it failed (no resend)
            say(f'voice part not sent ({type(e).__name__}: {str(e)[:80]}) after the text part')
            return first, first_id, f'sent as text ({len(_before)} characters); the voice part was not sent ({type(e).__name__})'
        return first, first_id, f'sent as text ({len(_before)} characters), then {_how.replace("sent as ", "", 1)}'
    try:
        ogg, secs, wave = await asyncio.to_thread(render, words)
    except Exception as e:  # noqa: BLE001
        say(f'voice note not made ({type(e).__name__}: {str(e)[:80]}); sending the words as text')
        sent = (await channel.send(words, reference=reference)) if reference is not None else (await channel.send(words))
        return sent, str(getattr(sent, 'id', '') or ''), f'sent as text; the voice note could not be made ({type(e).__name__})'
    try:
        sid = await send_voice(client, channel, ogg, secs, wave, reference)
        return None, sid, f'sent as a voice note, {_secs(secs)}'
    except discord.HTTPException as e:
        say(f'voice message refused ({getattr(e, "status", "?")} {getattr(e, "code", "")}); sending an audio file')
    f = _file(ogg, 'astra-voice-note.ogg')
    try:
        sent = (await channel.send(file=f, reference=reference)) if reference is not None else (await channel.send(file=f))
        return sent, str(getattr(sent, 'id', '') or ''), f'sent as an audio file, {_secs(secs)} (Discord refused the voice-message form)'
    except discord.HTTPException as e:
        say(f'audio file refused ({getattr(e, "status", "?")}); sending the words as text')
    sent = (await channel.send(words, reference=reference)) if reference is not None else (await channel.send(words))
    return sent, str(getattr(sent, 'id', '') or ''), 'sent as text; Discord refused the voice note and the audio file'
