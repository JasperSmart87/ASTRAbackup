"""Bounded audio context for Watch; no extra capture wait or model instance."""
import time
import os
import numpy as np


REEMIT_S = float(os.environ.get('ASTRA_WATCH_ASR_REEMIT_S', '1.25'))


class RollingWatchASR:
    def __init__(self, ears):
        self.ears = ears
        self.reset()

    def reset(self):
        self.audio = None
        self.key = None
        self.start = self.end = 0.0

    def transcribe_pcm(self, pcm, rate=16000):
        if (os.environ.get('ASTRA_WATCH_MUSIC_SENSE', '0') == '1' and rate == 16000   # watch_music_pkg
                and hasattr(self.ears, '_ensure_ready') and getattr(self.ears, '_stt_lock', None) is not None):
            if not self.ears._ensure_ready():
                return None
            import music_sense as _ms
            return _ms.gated_transcribe(self.ears.model, pcm, lock=self.ears._stt_lock, label='base')
        return self.ears.transcribe_pcm(pcm, rate=rate)

    def transcribe_watch_pcm(self, pcm, *, rate, captured_at, source, capture=None, source_changed_at=None):
        if rate != 16000 or not capture or capture.get('rate',0) <= 0:
            self.reset()
            return self.transcribe_pcm(pcm,rate=rate)
        x = np.asarray(pcm,dtype=np.float32).reshape(-1)
        start = capture['start']/capture['rate']
        end = capture['end']/capture['rate']
        if end <= start or abs((end-start)-len(x)/rate) > 0.01:
            self.reset()
            return self.transcribe_pcm(pcm,rate=rate)
        source = source or {}
        key = (capture['id'], capture['rate'], source_changed_at,
               *(source.get(k) for k in ('root_pid','pid','created','mode')))
        crosses_source = source_changed_at is not None and captured_at-(end-start) < source_changed_at
        contiguous = (self.audio is not None and key == self.key and not crosses_source
                      and self.start <= start <= self.end and end > self.end)
        previous_end = self.end if contiguous else None
        if contiguous:
            # Offsets come from captured samples, not wall-clock scheduling.
            prefix = self.audio[:round((start-self.start)*rate)]
            combined = np.concatenate((prefix,x))
        else:
            combined = x
        combined = combined[-8*rate:]
        combined_start = end-len(combined)/rate
        cutoff = previous_end-combined_start if previous_end is not None else -1.0
        started = time.perf_counter()
        _msk = {}
        if os.environ.get('ASTRA_WATCH_MUSIC_SENSE', '0') == '1':   # watch_music_pkg: confidence gate per segment
            import music_sense as _ms
            _msk = _ms.whisper_kwargs()
        with self.ears._stt_lock:
            segments, _info = self.ears.model.transcribe(combined,language='en',beam_size=1,
                condition_on_previous_text=False,vad_filter=True,word_timestamps=True,**_msk)
            if _msk:
                segments = _ms.keep_segments(segments, 'base')
            # Re-decode a short tail of the previous window. The first pass
            # can end on a partial word or omit the next few tokens while its
            # context is still growing; the narrative assembler removes this
            # deliberate overlap before saving the record.
            emit_after = cutoff - max(0.0, REEMIT_S)
            words = [str(word.word or "") for segment in segments
                     for word in (segment.words or [])
                     if word.end > emit_after+0.02]
            # faster-whisper normally includes a leading space in each word,
            # but some model/runtime combinations do not.  Joining those raw
            # tokens directly turns a whole clip into one token, which then
            # looks like weak ASR and gets lost downstream.
            text = ''.join(words).strip()
            if len(words) > 1 and len(text.split()) <= 1:
                text = ' '.join(word.strip() for word in words if word.strip())
            text = text.strip()
        from response_timing import record
        record('watch.asr',time.perf_counter()-started,context_s=len(combined)/rate,
               new_clip_s=end-start,decoder='rolling_base')
        if crosses_source:
            self.reset()
        else:
            self.audio = combined.copy()
            self.start, self.end, self.key = combined_start, end, key
        return text or None
