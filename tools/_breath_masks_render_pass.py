"""The breath IS the pause (Jasper, 2026-08-25 morning).

Before: the inhale was appended to the tail of the clause just spoken,
and THEN the next clause's piper render added its own silence on top --
'inhaling then pausing just sounds dramatic'. Now the breath plays
WHILE the next clause renders: speak() notes how each clause ended;
the next speak() starts piper in a thread and plays the breath over
it. Gap = max(breath, render), no silent remainder after the intake.
"""
import io
import py_compile

p = "mouth.py"
s = io.open(p, encoding="utf-8-sig").read()
assert "_JOIN_GAP_S" in s, "join gap constant missing"

old = '''        t0 = time.time()
        self._speak_file(clean_text)
        # The breath ends the phrase she just said -- it FILLS the pause
        # while the next clause is still being made, instead of arriving
        # late stitched to the front of it (Jasper, 2026-08-24 22:28:
        # "breaths are used WITH the silence, not instead of it").
        # Comma -> short inhale; full stop -> full inhale; a settling
        # breath after the last sentence is human enough to keep.
        try:
            if os.environ.get("ASTRA_MOUTH_BREATH", "1") != "0":
                _tail = clean_text.rstrip()[-1:]
                _kind = ("full" if _tail in ".!?" else
                         ("short" if _tail == "," else ""))
                if _kind:
                    self._append_breath(self.output_file, _kind)
        except Exception as _bre:  # noqa: BLE001
            print(f"[MOUTH] breath skipped: {_bre}", flush=True)
        _st = float(getattr(self, "_pitch_now", 0.0) or 0.0)
'''
assert s.count(old) == 1, "speak_locked anchor"
new = '''        t0 = time.time()
        # The breath IS the pause (Jasper, 2026-08-25): when this clause
        # closely follows one that ended on a comma or stop, the intake
        # plays WHILE piper renders these words -- the render latency
        # hides inside the breath instead of following it as dead air.
        _owed = ""
        try:
            if (os.environ.get("ASTRA_MOUTH_BREATH", "1") != "0"
                    and (t0 - float(getattr(self, "_last_end_t", 0.0))
                         < self._JOIN_GAP_S)):
                _owed = str(getattr(self, "_last_end_kind", "") or "")
        except Exception:  # noqa: BLE001
            _owed = ""
        if _owed:
            import threading as _th
            _t = _th.Thread(target=self._speak_file, args=(clean_text,),
                            daemon=True)
            _t.start()
            try:
                self._play_breath_file(_owed)
            except Exception as _bre:  # noqa: BLE001
                print(f"[MOUTH] breath skipped: {_bre}", flush=True)
            _t.join()
        else:
            self._speak_file(clean_text)
        _st = float(getattr(self, "_pitch_now", 0.0) or 0.0)
'''
s = s.replace(old, new)

old = '''        dur = self._play_wav(self.output_file)
        print(f"[MOUTH]: wav "
              f"{round((time.time() - t0) * 1000, 1)} ms "
              f"{'played' if dur else 'written'}")
        return float(dur or 0.0)
'''
assert s.count(old) == 1, "play tail anchor"
new = '''        dur = self._play_wav(self.output_file)
        print(f"[MOUTH]: wav "
              f"{round((time.time() - t0) * 1000, 1)} ms "
              f"{'played' if dur else 'written'}")
        # remember how this clause ended: the NEXT one breathes by it
        self._last_end_t = time.time()
        _tail = clean_text.rstrip()[-1:] if clean_text.rstrip() else ""
        self._last_end_kind = ("full" if _tail in ".!?" else
                               ("short" if _tail == "," else ""))
        return float(dur or 0.0)
'''
s = s.replace(old, new)

# the breath file player: certified bytes written once, played per join
old = "    def _speak_file(self, clean_text):\n"
idx = s.index(old)
new_method = '''    def _play_breath_file(self, kind):
        """Play her certified intake as its own wav, blocking for its
        real duration -- it stands in for the render gap. Written once
        per session from _breath_pcm (certified file first)."""
        import wave as _wv

        import numpy as np
        cache = getattr(self, "_breath_files", None)
        if cache is None:
            cache = self._breath_files = {}
        path = cache.get(kind)
        if not path:
            pcm = self._breath_pcm(kind, self._rate)
            if pcm is None or not len(pcm):
                return 0.0
            path = os.path.join(self.base_path, f"astra_breath_{kind}.wav")
            with _wv.open(path, "wb") as fh:
                fh.setnchannels(1)
                fh.setsampwidth(2)
                fh.setframerate(self._rate)
                fh.writeframes((np.clip(pcm, -1, 1) * 32767.0)
                               .astype(np.int16).tobytes())
            cache[kind] = path
        return self._play_wav(path)

'''
s = s[:idx] + new_method + s[idx:]
io.open(p, "w", encoding="utf-8", newline="\n").write(s)
py_compile.compile(p, doraise=True)
print("mouth: the breath masks the render")
