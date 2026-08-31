"""First live boot of the sound organ: his three findings, fixed.

1. The breath-continue re-spoke the clipped overlap (the repeat).
   speech_early gains novel_tail(); the brain's clause emitter speaks
   only what the ledger has not heard.
2. The continue's text reached history but never the live bubble --
   the extra now gets its own push_event, so her follow-on thoughts
   show in chat as they are spoken.
3. (laughs) parentheses now work -- she invented that convention while
   explaining the module, so the module makes her right. And every
   played sound logs its variant file, so a laugh that sounds like a
   sigh can be named and banished (EXCLUDE.txt respected by the
   builder).
"""
import io
import py_compile


def edit(p, pairs):
    s = io.open(p, encoding="utf-8-sig").read()
    for old, new in pairs:
        assert s.count(old) == 1, f"{p}: anchor not unique: {old[:60]!r}"
        s = s.replace(old, new)
    io.open(p, "w", encoding="utf-8", newline="\n").write(s)
    py_compile.compile(p, doraise=True)
    print(f"{p}: ok")


# ---------------- speech_early: the novel-tail helper -----------------------
edit("speech_early.py", [(
    "\ndef _walk(full: str, head: str):",
    '''
def novel_tail(spoken: str, clause: str, min_overlap: int = 12) -> str:
    """What of `clause` the voice has NOT already said.

    The breath-continue regenerates from the clip point and its stream
    re-spoke a sentence the main stream had already said (live
    2026-08-25 11:21, the repeat). Find the longest suffix of the
    spoken ledger that prefixes this clause (whitespace/case
    tolerant); if it is substantial, speak only the remainder from
    the next word boundary. Returns "" when nothing new remains.
    """
    sp = " ".join(str(spoken or "").split()).lower()
    cl = " ".join(str(clause or "").split()).lower()
    if not sp or not cl:
        return str(clause or "").strip()
    best = 0
    limit = min(len(sp), len(cl))
    for k in range(limit, min_overlap - 1, -1):
        if sp.endswith(cl[:k]):
            best = k
            break
    if not best:
        return str(clause or "").strip()
    raw = str(clause or "").strip()
    # map the normalized overlap length back onto the raw clause by
    # walking raw and counting normalized characters
    cnt = i = 0
    prev_space = True
    while i < len(raw) and cnt < best:
        ch = raw[i]
        if ch.isspace():
            if not prev_space:
                cnt += 1
            prev_space = True
        else:
            cnt += 1
            prev_space = False
        i += 1
    rest = raw[i:].lstrip()
    if 0 < len(rest) and not rest[0].isalnum():
        rest = rest.lstrip("'\\").,;:!?- ")
    if len(rest) < 3:
        return ""
    # advance to a word boundary so no clause starts mid-word
    if i > 0 and i < len(raw) and not raw[i - 1].isspace():
        sp_i = rest.find(" ")
        if 0 <= sp_i < 20:
            rest = rest[sp_i + 1:]
    return rest.strip()


def _walk(full: str, head: str):''')])

# ---------------- brain: the emitter speaks only the novel tail -------------
edit("brain.py", [(
    """    def _emit_early_sentence(self, sentence: str) -> None:
""",
    """    def _emit_early_sentence(self, sentence: str) -> None:
        # the ledger rules the voice: never re-speak what the stream
        # already said (the continue's overlap, live 2026-08-25 11:21)
        try:
            if self._early_spoken and getattr(self, "_stream_speech", False):
                import speech_early as _se_nt  # noqa: PLC0415
                _tail = _se_nt.novel_tail(self._early_spoken, sentence)
                if _tail != str(sentence or "").strip():
                    log.info("[SPEECH] continue overlap trimmed: "
                             + (_tail[:60] if _tail else "(all heard)"))
                if not _tail:
                    return
                sentence = _tail
        except Exception:  # noqa: BLE001
            pass
""")])

# ---------------- app: the extra reaches the live bubble --------------------
edit("app.py", [
    ("""        if extra and not _speak_extra:
            log.info("[SPEECH] continue already streamed; heard once")
            try:
                append_chat("astra", extra)
            except Exception:  # noqa: BLE001
                pass
            extra = ""
""",
     """        if extra and not _speak_extra:
            log.info("[SPEECH] continue already streamed; heard once")
            try:
                append_chat("astra", extra)
                push_event("message", {"sender": "astra",
                                       "text": _chat_display(extra)})
            except Exception:  # noqa: BLE001
                pass
            extra = ""
"""),
    ("""            d2 = mouth.speak(extra) or 0.0
            _mute_ears(float(d2) + 0.8)
            try:
                append_chat("astra", extra)
            except Exception:
                # The bubble echo is cosmetic; conversation_log already holds the
                # line and the mouth has already spoken it. A failed append_chat or
                # push_event must not swallow the continuation she just said out loud.
                pass
""",
     """            d2 = mouth.speak(extra) or 0.0
            _mute_ears(float(d2) + 0.8)
            try:
                append_chat("astra", extra)
                push_event("message", {"sender": "astra",
                                       "text": _chat_display(extra)})
            except Exception:
                # The bubble echo is cosmetic; conversation_log already holds the
                # line and the mouth has already spoken it. A failed append_chat or
                # push_event must not swallow the continuation she just said out loud.
                pass
"""),
])

# ---------------- mouth: (laughs) + variant logging -------------------------
edit("mouth.py", [
    ("""        for pat, name in (
                (re.compile(r"\\*[^*]*(?:chuckl|giggl)[^*]*\\*", re.I), "giggle"),
                (re.compile(r"\\*[^*]*laugh[^*]*\\*", re.I), "laugh"),
                (re.compile(r"\\*[^*]*sigh[^*]*\\*", re.I), "sigh"),
                (re.compile(r"\\*[^*]*gasp[^*]*\\*", re.I), "gasp")):
""",
     """        for pat, name in (
                (re.compile(r"\\*[^*]*(?:chuckl|giggl)[^*]*\\*", re.I), "giggle"),
                (re.compile(r"\\*[^*]*laugh[^*]*\\*", re.I), "laugh"),
                (re.compile(r"\\*[^*]*sigh[^*]*\\*", re.I), "sigh"),
                (re.compile(r"\\*[^*]*gasp[^*]*\\*", re.I), "gasp"),
                # she TAUGHT Jasper "(laughs)" while explaining the
                # module (live 2026-08-25 11:35) -- so it works now.
                # Exact-word parentheticals only; prose parens survive.
                (re.compile(r"\\(\\s*(?:chuckles?|giggles?)\\s*\\)", re.I),
                 "giggle"),
                (re.compile(r"\\(\\s*laughs?\\s*\\)", re.I), "laugh"),
                (re.compile(r"\\(\\s*sighs?\\s*\\)", re.I), "sigh"),
                (re.compile(r"\\(\\s*gasps?\\s*\\)", re.I), "gasp"),
                (re.compile(r"\\(\\s*hmm+\\s*\\)", re.I), "hmm")):
"""),
    ("""        out = []
        try:
            import glob as _g
            import wave
            for p in sorted(_g.glob(os.path.join(self._sound_dir(),
                                                 name + "_*.wav"))):
                with wave.open(p, "rb") as fh:
                    if fh.getnchannels() != 1 or fh.getsampwidth() != 2:
                        continue
                    sr = fh.getframerate()
                    raw = fh.readframes(fh.getnframes())
                if raw:
                    out.append((np.frombuffer(raw, dtype=np.int16)
                                .astype(np.float32) / 32768.0, sr))
""",
     """        out = []
        names = []
        try:
            import glob as _g
            import wave
            for p in sorted(_g.glob(os.path.join(self._sound_dir(),
                                                 name + "_*.wav"))):
                with wave.open(p, "rb") as fh:
                    if fh.getnchannels() != 1 or fh.getsampwidth() != 2:
                        continue
                    sr = fh.getframerate()
                    raw = fh.readframes(fh.getnframes())
                if raw:
                    out.append((np.frombuffer(raw, dtype=np.int16)
                                .astype(np.float32) / 32768.0, sr))
                    names.append(os.path.basename(p))
"""),
    ("""        if out:
            cache[name] = out
            return out
""",
     """        if out:
            cache[name] = out
            cache[name + "/files"] = names
            return out
"""),
    ("""    def _sound_pcm(self, name):
        got = self._sound_variants(name)
        if not got:
            return None
        if len(got) == 1:
            return got[0]
        import random
        return random.choice(got)
""",
     """    def _sound_pcm(self, name):
        got = self._sound_variants(name)
        if not got:
            return None
        import random
        idx = 0 if len(got) == 1 else random.randrange(len(got))
        files = (getattr(self, "_sound_cache", {}) or {}).get(
            name + "/files") or []
        # a wrong-sounding variant must be nameable to be banished
        print(f"[SOUND] {name} -> "
              + (files[idx] if idx < len(files) else "(built recipe)"),
              flush=True)
        return got[idx]
"""),
])

# ---------------- sound_assets: EXCLUDE.txt banishment ----------------------
edit("tools/sound_assets.py", [(
    """    # his locked choices overlay whatever was just built: certified
""",
    """    # banished variants stay banished across rebuilds: one filename per
    # line in assets/sounds_certified/EXCLUDE.txt (his ear names them
    # from the [SOUND] log line).
    _exc = os.path.join(ROOT, "assets", "sounds_certified", "EXCLUDE.txt")
    if os.path.exists(_exc):
        for ln in io.open(_exc, encoding="utf-8-sig").read().splitlines():
            ln = ln.strip()
            tgt = os.path.join(OUT, ln)
            if ln and os.path.exists(tgt):
                os.unlink(tgt)
                lines.append(f"- {ln} -- BANISHED (EXCLUDE.txt)")
                print(f"[sound_assets] banished: {ln}")
    # his locked choices overlay whatever was just built: certified
""")])

print("all four organs patched")
