"""Ordered sentence playback. Superseded queued sentences are skipped."""
import contextvars
import queue
import threading
import time
from response_timing import record, span


class SpeechQueue:
    def __init__(self, play):
        self.play = play
        self.pending = queue.Queue()
        threading.Thread(target=self._work, name='astra-sentence-playback', daemon=True).start()

    def submit(self, sentence, cancelled=None):
        self.pending.put((sentence, cancelled, contextvars.copy_context(), time.perf_counter()))

    def _work(self):
        while True:
            sentence, cancelled, context, started = self.pending.get()
            try:
                def run():
                    if cancelled and cancelled():
                        record('speech.skipped', completion='interrupted')
                        return
                    record('speech.queue_wait', time.perf_counter() - started)
                    with span('speech.play_sentence'):
                        self.play(sentence)
                context.run(run)
            except Exception as error:
                context.run(record, 'speech.failed', error=type(error).__name__)
            finally:
                self.pending.task_done()
