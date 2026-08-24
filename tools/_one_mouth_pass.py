"""One mouth, one ledger (plan: humming-churning-raccoon).

speech_early gains plan_delivery -- the single decision about what the
mouth may REPLAY after streaming. app._deliver_reply uses it. mouth
breathes at clause joins: short inhale after a comma, full after a
stop. The streamed voice and the breath-continue are untouched.
"""
import io
import py_compile

# ---------------- speech_early.py: the delivery planner ---------------------
src = io.open("speech_early.py", encoding="utf-8-sig").read()
planner = '''

def _walk(full: str, head: str):
    """Whitespace-tolerant prefix walk. Returns (status, i, j) where i
    is the index into `full` where the match ended, j into the
    normalized head: status is "diverged", "head_exhausted" (prefix
    fully inside full; full[i:] is the unspoken tail) or
    "full_exhausted" (the stream ran PAST the final text; the overhang
    is the head's remainder)."""
    text = str(full or "").strip()
    h = " ".join(str(head or "").split())
    i = j = 0
    while i < len(text) and j < len(h):
        a, b = text[i], h[j]
        if a.isspace():
            while i < len(text) and text[i].isspace():
                i += 1
            if b == " ":
                j += 1
            continue
        if b == " ":
            j += 1
            continue
        if a != b:
            return "diverged", i, j
        i += 1
        j += 1
    if j >= len(h):
        return "head_exhausted", i, j
    return "full_exhausted", i, j


def plan_delivery(final_text: str, streamed_prefix: str, extra: str,
                  streaming_on: bool):
    """What the mouth may REPLAY after clause streaming, and what the
    chat log must show. One ledger; never a re-read; the log carries at
    least everything the voice said (Jasper, 2026-08-24).

    Returns (to_play, speak_extra, chat_text, note).
    """
    text = str(final_text or "").strip()
    head = str(streamed_prefix or "").strip()
    ex = str(extra or "").strip()
    if not streaming_on or not head:
        return text, bool(ex), text, "no-stream"
    status, i, j = _walk(text, head)
    norm_head = " ".join(head.split()).lower()
    norm_ex = " ".join(ex.split()).lower()
    speak_extra = bool(ex) and norm_ex not in norm_head
    if status == "head_exhausted":
        tail = text[i:].strip()
        return tail, speak_extra, text, (f"stream covered {i} chars; "
                                         f"tail {len(tail)}")
    if status == "full_exhausted":
        overhang = head[j:].strip()
        chat = (text + " " + overhang).strip() if overhang else text
        return "", speak_extra, chat, (f"stream overran the text by "
                                       f"{len(overhang)} chars; log keeps them")
    # diverged: the voice already told the story its own way. Silence
    # over repetition -- a missed clause costs less than a triple read.
    return "", speak_extra, text, f"diverged at {i}; not re-reading"
'''
assert "def plan_delivery" not in src
io.open("speech_early.py", "w", encoding="utf-8", newline="\n").write(
    src.rstrip("\n") + "\n" + planner)
py_compile.compile("speech_early.py", doraise=True)
print("speech_early: planner in")

# ---------------- app.py: deliver uses the planner --------------------------
src = io.open("app.py", encoding="utf-8-sig").read()
old = ('    text = str(response or "").strip()\n'
       '    _record_utterance(text, as_chat=True, lipsync=False)\n'
       '    rest = ""\n'
       '    if early and text.startswith(early):\n'
       '        rest = _rest_after(text, early)\n'
       '        to_play = rest\n'
       '    else:\n'
       '        to_play = text\n'
       '    if not to_play or len(to_play) < 2:\n'
       '        return\n')
assert src.count(old) == 1, "deliver decision anchor"
new = ('    text = str(response or "").strip()\n'
       '    # One ledger (2026-08-24): the exact-startswith gate here meant the\n'
       '    # tolerant walker almost never ran, so nearly every streamed turn\n'
       '    # was RE-READ in full. plan_delivery decides once: tail, silence,\n'
       '    # or (only with streaming off) the full text -- and the chat log\n'
       '    # carries at least everything the voice said.\n'
       '    try:\n'
       '        import speech_early as _se_plan  # noqa: PLC0415\n'
       '        _extra_pre = str(getattr(brain, "_after_breath", "") or "").strip()\n'
       '        _streaming = bool(getattr(brain, "_stream_speech", False)) and bool(early)\n'
       '        to_play, _speak_extra, _chat_text, _plan_note = _se_plan.plan_delivery(\n'
       '            text, early, _extra_pre, _streaming)\n'
       '        if _plan_note != "no-stream":\n'
       '            log.info("[SPEECH] " + _plan_note)\n'
       '    except Exception as _pde:  # noqa: BLE001\n'
       '        log.warning(f"[SPEECH] planner failed, legacy path: {_pde}")\n'
       '        to_play, _speak_extra, _chat_text = text, True, text\n'
       '    _record_utterance(_chat_text, as_chat=True, lipsync=False)\n'
       '    if not to_play or len(to_play) < 2:\n'
       '        to_play = ""\n')
src = src.replace(old, new)

# extra: honor the planner's decision instead of always speaking it
old = ('        if extra:\n'
       '            try:\n'
       '                time.sleep(0.45)\n'
       '            except Exception:\n'
       '                pass\n'
       '            d2 = mouth.speak(extra) or 0.0\n')
assert src.count(old) == 1, "extra speak anchor"
new = ('        if extra and not _speak_extra:\n'
       '            log.info("[SPEECH] continue already streamed; heard once")\n'
       '            try:\n'
       '                append_chat("astra", extra)\n'
       '            except Exception:  # noqa: BLE001\n'
       '                pass\n'
       '            extra = ""\n'
       '        if extra:\n'
       '            try:\n'
       '                time.sleep(0.45)\n'
       '            except Exception:\n'
       '                pass\n'
       '            d2 = mouth.speak(extra) or 0.0\n')
src = src.replace(old, new)

# the mouth-speak gate must tolerate empty to_play but still handle extra
old = ('    if vocal and mouth is not None:\n'
       '        d = mouth.speak(to_play) or 0.0\n'
       '        _mute_ears(float(d) + 0.8)\n')
assert src.count(old) == 1, "vocal gate anchor"
new = ('    if vocal and mouth is not None:\n'
       '        d = (mouth.speak(to_play) or 0.0) if to_play else 0.0\n'
       '        if to_play:\n'
       '            _mute_ears(float(d) + 0.8)\n')
src = src.replace(old, new)
io.open("app.py", "w", encoding="utf-8", newline="\n").write(src)
py_compile.compile("app.py", doraise=True)
print("app: deliver on the planner")

# ---------------- mouth.py: breaths at the joins ----------------------------
src = io.open("mouth.py", encoding="utf-8-sig").read()
old = "    def _clean_text(self, text):\n"
assert src.count(old) == 1
new = '''    # She breathes between streamed clauses (Jasper, 2026-08-24):
    # short inhale after a comma-ended clause, full inhale after a stop.
    # Synthesized once in scipy -- band-passed noise under a soft
    # envelope, quiet beneath her speech. ASTRA_MOUTH_BREATH=0 kills it.
    _JOIN_GAP_S = 4.0

    @staticmethod
    def _breath_pcm(kind: str, sr: int):
        import numpy as np
        from scipy import signal as sps
        dur = 0.35 if kind == "full" else 0.18
        n = max(64, int(sr * dur))
        rng = np.random.default_rng(7 if kind == "full" else 11)
        x = rng.standard_normal(n).astype(np.float32)
        lo, hi = 300.0 / (sr / 2), min(0.95, 2000.0 / (sr / 2))
        b, a = sps.butter(2, [lo, hi], btype="band")
        x = sps.lfilter(b, a, x).astype(np.float32)
        rise = int(n * 0.45)
        env = np.concatenate([
            np.hanning(rise * 2)[:rise],
            np.hanning((n - rise) * 2)[n - rise:]]).astype(np.float32)
        x = x * env
        peak = float(np.max(np.abs(x)) or 1.0)
        return (x / peak * 0.07).astype(np.float32)

    def _prepend_breath(self, path, kind):
        import wave

        import numpy as np
        with wave.open(path, "rb") as fh:
            nch, sw, sr, nfr = (fh.getnchannels(), fh.getsampwidth(),
                                fh.getframerate(), fh.getnframes())
            raw = fh.readframes(nfr)
        if nch != 1 or sw != 2 or nfr == 0:
            return
        breath = (self._breath_pcm(kind, sr) * 32767.0).astype(np.int16)
        with wave.open(path, "wb") as fh:
            fh.setnchannels(1)
            fh.setsampwidth(2)
            fh.setframerate(sr)
            fh.writeframes(breath.tobytes() + raw)

    def _clean_text(self, text):
'''
src = src.replace(old, new)

old = ('        t0 = time.time()\n'
       '        self._speak_file(clean_text)\n'
       '        _st = float(getattr(self, "_pitch_now", 0.0) or 0.0)\n')
assert src.count(old) == 1, "speak_locked anchor"
new = ('        t0 = time.time()\n'
       '        self._speak_file(clean_text)\n'
       '        # a join = this clause follows the last one closely; breathe\n'
       '        # by how the LAST one ended. Never on a fresh utterance.\n'
       '        try:\n'
       '            if (os.environ.get("ASTRA_MOUTH_BREATH", "1") != "0"\n'
       '                    and (t0 - float(getattr(self, "_last_end_t", 0.0))\n'
       '                         < self._JOIN_GAP_S)):\n'
       '                _kind = getattr(self, "_last_end_kind", "")\n'
       '                if _kind:\n'
       '                    self._prepend_breath(self.output_file, _kind)\n'
       '        except Exception as _bre:  # noqa: BLE001\n'
       '            print(f"[MOUTH] breath skipped: {_bre}", flush=True)\n'
       '        _st = float(getattr(self, "_pitch_now", 0.0) or 0.0)\n')
src = src.replace(old, new)

old = ('        print(f"[MOUTH]: wav "\n'
       '              f"{round((time.time() - t0) * 1000, 1)} ms "\n'
       '              f"{\'played\' if dur else \'written\'}")\n'
       '        return float(dur or 0.0)\n')
assert src.count(old) == 1, "speak tail anchor"
new = ('        print(f"[MOUTH]: wav "\n'
       '              f"{round((time.time() - t0) * 1000, 1)} ms "\n'
       '              f"{\'played\' if dur else \'written\'}")\n'
       '        self._last_end_t = time.time()\n'
       '        _tail = clean_text.rstrip()[-1:] if clean_text.rstrip() else ""\n'
       '        self._last_end_kind = ("full" if _tail in ".!?" else\n'
       '                               ("short" if _tail == "," else ""))\n'
       '        return float(dur or 0.0)\n')
src = src.replace(old, new)
io.open("mouth.py", "w", encoding="utf-8", newline="\n").write(src)
py_compile.compile("mouth.py", doraise=True)
print("mouth: breathes at the joins")
