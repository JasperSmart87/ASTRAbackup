"""Bounded audio context for Watch; no extra capture wait or model instance."""
import time
import numpy as np


class RollingWatchASR:
    def __init__(self, ears):
        self.ears = ears
        self.reset()

    def reset(self):
        self.audio = None
        self.key = None
        self.start = self.end = 0.0

    def transcribe_pcm(self, pcm, rate=16000):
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
        with self.ears._stt_lock:
            segments, _info = self.ears.model.transcribe(combined,language='en',beam_size=1,
                condition_on_previous_text=False,vad_filter=True,word_timestamps=True)
            text = ''.join(word.word for segment in segments for word in (segment.words or [])
                           if word.end > cutoff+0.02).strip()
        from response_timing import record
        record('watch.asr',time.perf_counter()-started,context_s=len(combined)/rate,
               new_clip_s=end-start,decoder='rolling_base')
        if crosses_source:
            self.reset()
        else:
            self.audio = combined.copy()
            self.start, self.end, self.key = combined_start, end, key
        return text or None
