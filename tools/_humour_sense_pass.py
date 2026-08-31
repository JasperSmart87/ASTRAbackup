"""Her sense of humour, wired (plan rustling-plotting-newt).

humour.py exists (the ledger). This pass wires the seams: the mouth
reports played cues; app records her laughs with their exchange, turns
room laughter into a real reaction, and renders sound tags as stage
directions in the bubble; watch laughter teaches her what others find
funny; people gains the humour category; dream distils her taste in
her free time; lookup gives her the humour book; brain aims her wit at
the person in front of her.
"""
import io
import py_compile


def edit(path, pairs):
    src = io.open(path, encoding="utf-8-sig").read()
    for old, new in pairs:
        assert src.count(old) == 1, f"{path}: anchor not unique: {old[:60]!r}"
        src = src.replace(old, new)
    io.open(path, "w", encoding="utf-8", newline="\n").write(src)
    py_compile.compile(path, doraise=True)
    print(f"{path}: ok ({len(pairs)} edits)")


# ---------------- mouth.py: played cues are reported ------------------------
edit("mouth.py", [(
    """        with self._lock:
            _d_snd = 0.0
            for _cue in sound_cues:
                _d_snd += float(self._play_sound(_cue) or 0.0)
            if not clean_text:
                return _d_snd
            self._tone_now = tone_words
            try:
                return self._speak_locked(clean_text)
            finally:
                self._tone_now = []
""",
    """        with self._lock:
            _d_snd = 0.0
            self.last_cues = []
            for _cue in sound_cues:
                _d = float(self._play_sound(_cue) or 0.0)
                _d_snd += _d
                if _d > 0:
                    # she should KNOW she laughed: report the cue that
                    # actually made air to whoever holds her context.
                    self.last_cues.append(_cue)
                    _hook = getattr(self, "on_sound", None)
                    if _hook is not None:
                        try:
                            _hook(_cue, clean_text)
                        except Exception as _he:  # noqa: BLE001
                            print(f"[MOUTH] on_sound failed: {_he}",
                                  flush=True)
            if not clean_text:
                return _d_snd
            self._tone_now = tone_words
            try:
                # cue time is air time -- the ears-mute needs the sum
                return _d_snd + float(self._speak_locked(clean_text) or 0.0)
            finally:
                self._tone_now = []
""")])

# ---------------- people.py: the humour category ----------------------------
edit("people.py", [(
    '    _CATS = ("like", "dislike", "event", "story", "habit", "relation")\n',
    '    _CATS = ("like", "dislike", "event", "story", "habit", "relation",\n'
    '             "humour")\n')])

# ---------------- app.py -----------------------------------------------------
edit("app.py", [
    # (1) display helper + her-laugh handler, module level before _rest_after
    ("""def _rest_after(full: str, first: str) -> str:
""",
     """_SOUND_VERBS = {"laugh": "*laughs*", "giggle": "*giggles*",
                "sigh": "*sighs*", "gasp": "*gasps*", "hmm": "*hmms*"}


def _chat_display(text: str) -> str:
    \"\"\"The bubble shows her sounds as stage directions, never protocol
    tags. conversation_log keeps the raw truth; this is display only.\"\"\"
    import re as _re
    t = str(text or "")
    t = _re.sub(r"\\[\\[\\s*SOUND\\s*:\\s*([a-z]{2,12})\\s*\\]\\]",
                lambda m: _SOUND_VERBS.get(m.group(1).lower(), ""), t)
    t = _re.sub(r"\\[\\[\\s*TONE\\s*:[^\\]]*\\]\\]", "", t)
    return _re.sub(r"[ \\t]{2,}", " ", t).strip()


def _her_sound_played(cue: str, her_line: str) -> None:
    \"\"\"The mouth just PLAYED one of her sounds. Laughter feeds her
    humour ledger with the exchange that caused it: what she was
    saying, what was said to her, who was there.\"\"\"
    if cue not in ("laugh", "giggle"):
        return
    their_line = ""
    try:
        with _chat_lock:
            for t in reversed(chat_history):
                if t.get("sender") != "astra":
                    their_line = str(t.get("text") or "")
                    break
    except Exception:
        # Their last line is only CONTEXT for the humour ledger, not the
        # laugh itself. If chat_history is mutating under the lock,
        # their_line stays "" and note_mine below still records the cue
        # and her own line -- a laugh with no remembered setup, not a
        # lost laugh.
        pass
    who = ""
    try:
        who = str(getattr(brain, "_speaker", "") or "")
    except Exception:
        # brain may have no _speaker yet (nobody identified, or the boot
        # order put the mouth before the brain). who stays "" and the
        # laugh is filed against nobody rather than being dropped.
        pass
    try:
        import humour  # noqa: PLC0415
        humour.note_mine(cue, her_line=her_line, their_line=their_line,
                         who=who)
    except Exception as _hme:  # noqa: BLE001
        log.debug(f"[HUMOUR] mine not noted: {_hme}")


def _rest_after(full: str, first: str) -> str:
"""),
    # (2) attach the hook at boot
    ("""        mouth = built["mouth"]
        def _early(sent: str) -> None:
""",
     """        mouth = built["mouth"]
        try:
            mouth.on_sound = _her_sound_played
        except Exception:  # noqa: BLE001
            pass
        def _early(sent: str) -> None:
"""),
    # (3) bubble + history render through _chat_display; log stays raw
    ("""    if as_chat:
        # my whole reply, question and all -- one event, no amplification
        push_event("message", {"sender": "astra", "text": raw})
""",
     """    if as_chat:
        # my whole reply, question and all -- one event, no amplification
        push_event("message", {"sender": "astra", "text": _chat_display(raw)})
"""),
    ("""    with _chat_lock:
        chat_history.append({"sender": sender, "text": text})
""",
     """    with _chat_lock:
        chat_history.append({"sender": sender,
                             "text": _chat_display(text)
                             if sender == "astra" else text})
"""),
    # (4) room laughter: record + a real reaction (throttled)
    ("""                    console_print(f"\\n[SOUND]: {kind}")
                    push_event("thought", {"text": "I heard " + kind})
                    line = "I heard " + kind + "."
                    _record_utterance(line, as_chat=False, lipsync=True)
                    if mouth is not None:
                        d = mouth.speak(line) or 0.0
                        _mute_ears(float(d) + 0.8)
                    try:
                        social_guard.last_spoke_ts = time.time()
                    except Exception:
                        # social_guard only paces how soon she speaks again; the reaction
                        # line has already been spoken by this point. A missing stamp means
                        # her next silence budget is measured from the previous turn.
                        pass
""",
     """                    console_print(f"\\n[SOUND]: {kind}")
                    push_event("thought", {"text": "I heard " + kind})
                    _laugh_done = False
                    if "laugh" in kind.lower():
                        # Someone laughed. Record who and at what, and
                        # when I am free, REACT as myself -- laughter is
                        # a perception, not a canned line.
                        _spk, _how = None, "assumed"
                        try:
                            _wavp = os.path.join(
                                os.path.dirname(os.path.abspath(__file__)),
                                "temp_ears.wav")
                            _spk, _how = resolve_speaker(
                                _wavp if os.path.exists(_wavp) else "")
                        except Exception:  # noqa: BLE001
                            pass
                        _trig = ""
                        try:
                            with _chat_lock:
                                if chat_history:
                                    _trig = str(
                                        chat_history[-1].get("text") or "")
                        except Exception:
                            # The line that triggered the laughter is optional colour. Under a
                            # concurrent append chat_history[-1] may not be readable, and _trig
                            # stays "" -- humour.note_theirs below still records WHO laughed.
                            pass
                        try:
                            import humour as _hu  # noqa: PLC0415
                            _hu.note_theirs(_spk or "someone", _trig,
                                            "conversation")
                            if _spk:
                                import people as _ppl_l  # noqa: PLC0415
                                _ppl_l.note_fact(
                                    _spk, "laughed at: " + _trig[:120],
                                    source="observed", category="humour")
                        except Exception as _lhe:  # noqa: BLE001
                            log.debug(f"[HUMOUR] theirs not noted: {_lhe}")
                        _gap = float(os.environ.get(
                            "ASTRA_LAUGH_THINK_GAP", "120") or 120)
                        if time.time() - _LAUGH_THINK["t"] >= _gap:
                            _LAUGH_THINK["t"] = time.time()
                            _nm = _spk or "Someone"
                            _msg = ("(" + _nm + " just laughed"
                                    + ((" -- right after: '" + _trig[:80]
                                        + "'") if _trig else "") + ")")
                            append_chat("user", "*laughs*", _spk,
                                        "heard laughter")
                            push_event("message",
                                       {"sender": "user", "text": "*laughs*",
                                        "speaker": _spk or "someone"})
                            with cognitive_lock:
                                last_interaction_time = time.time()
                                last_human_time = time.time()
                                social_guard.last_spoke_ts = time.time()
                                response, status = brain.think(
                                    _msg, speaker=_spk or "",
                                    how_known="heard laughter, not words")
                                console_print(f"[VOICE OUT]: {response}")
                                append_chat("astra", response)
                                _deliver_reply(response, vocal=True,
                                               lipsync=True)
                                social_guard.last_spoke_ts = time.time()
                                last_interaction_time = time.time()
                            _laugh_done = True
                    if not _laugh_done:
                        line = "I heard " + kind + "."
                        _record_utterance(line, as_chat=False, lipsync=True)
                        if mouth is not None:
                            d = mouth.speak(line) or 0.0
                            _mute_ears(float(d) + 0.8)
                        try:
                            social_guard.last_spoke_ts = time.time()
                        except Exception:
                            # social_guard only paces how soon she speaks again; the reaction
                            # line has already been spoken by this point. A missing stamp means
                            # her next silence budget is measured from the previous turn.
                            pass
"""),
    # (5) throttle state, module level
    ("""_chat_lock = threading.Lock()
""",
     """_chat_lock = threading.Lock()
_LAUGH_THINK = {"t": 0.0}
"""),
])

# ---------------- watch_hear.py: laughter on screen -------------------------
edit("watch_hear.py", [(
    """        try:
            import watch_memory as _wm  # noqa: PLC0415
            _wm.note_heard(text or ("[" + event + "]"), sample)
        except Exception:
            # watch_memory is the screen-session scratchpad, a separate organ from
            # watch_hear's own transcript handling. If note_heard fails (no live
            # session open, or the session file is being rotated) the heard line is
            # still returned to the caller and the laughter block below still runs.
            pass
""",
    """        try:
            import watch_memory as _wm  # noqa: PLC0415
            _wm.note_heard(text or ("[" + event + "]"), sample)
        except Exception:
            # watch_memory is the screen-session scratchpad, a separate organ from
            # watch_hear's own transcript handling. If note_heard fails (no live
            # session open, or the session file is being rotated) the heard line is
            # still returned to the caller and the laughter block below still runs.
            pass
        # Laughter on screen teaches her what others find funny:
        # tie it to the line spoken just before it.
        try:
            if "laugh" in (str(event or "") + " " + str(text or "")).lower():
                import humour as _hmo  # noqa: PLC0415
                import watch_memory as _wm2  # noqa: PLC0415
                _live = _wm2.live_now() or {}
                _heard = list(_live.get("heard") or [])
                _trig = ""
                for _row in reversed(_heard[:-1]):
                    _t = str(_row.get("text") or "")
                    if _t and not _t.startswith("["):
                        _trig = _t
                        break
                _who = _voice_name or "someone on screen"
                _hmo.note_theirs(
                    _who, _trig,
                    "watch:" + str(_live.get("title") or "")[:40])
                if _voice_name and _trig:
                    import people as _ppl  # noqa: PLC0415
                    _ppl.note_fact(_voice_name,
                                   "laughed at: " + _trig[:120],
                                   source="observed", category="humour")
        except Exception:  # noqa: BLE001
            pass
""")])

# ---------------- lookup.py: the humour book --------------------------------
edit("lookup.py", [
    ('BOOKS = ("learned", "wondering", "questions", "people", "places",\n'
     '         "friction", "sleep", "diary", "experiments", "moves", "watch",\n'
     '         "body")\n',
     'BOOKS = ("learned", "wondering", "questions", "people", "places",\n'
     '         "friction", "sleep", "diary", "experiments", "moves", "watch",\n'
     '         "body", "humour")\n'),
    ("""_BOOKS = {
""",
     """def _book_humour(about: str, limit: int):
    \"\"\"What I find funny and what others do -- from real laughter,
    distilled only by me. Never trimmed at the source; capped here.\"\"\"
    _ = about, limit
    try:
        import humour as _hmo  # noqa: PLC0415
        d = _hmo.digest()
    except Exception as e:  # noqa: BLE001
        return None, "I could not open my humour book (" + str(e)[:80] + ")", 0
    lines = ["    " + ln for ln in d.splitlines() if ln.strip()]
    if not lines:
        return [], "    no one has laughed near me yet", 0
    return [{"kind": "humour", "text": d}], "\\n".join(lines), len(lines)


_BOOKS = {
"""),
    ('    "body": _book_body,\n',
     '    "body": _book_body,\n    "humour": _book_humour,\n'),
])

# ---------------- brain.py: person-aimed wit + book ads ---------------------
edit("brain.py", [
    ("""            if _who:
                _line = "Talking to me: " + _who + (
                    " (" + _how + ")" if _how else "")
                mood_line = ((mood_line + "\\n" + _line) if mood_line else _line)
""",
     """            if _who:
                _line = "Talking to me: " + _who + (
                    " (" + _how + ")" if _how else "")
                try:
                    # one capped line about THEIR humour, query-time
                    # only, never her own taste (plan: humour sense)
                    import humour as _hum  # noqa: PLC0415
                    _hl = _hum.person_line(_who)
                    if _hl:
                        _line += "\\n" + _hl
                except Exception:  # noqa: BLE001
                    pass
                mood_line = ((mood_line + "\\n" + _line) if mood_line else _line)
"""),
    ('            _books = "learned, wondering, people, places, friction, sleep, diary"\n',
     '            _books = ("learned, wondering, people, places, friction, "\n'
     '                      "sleep, diary, humour")\n'),
    ("""            books: learned, questions, people, places, friction, sleep, diary,
            experiments. optional:""",
     """            books: learned, questions, people, places, friction, sleep, diary,
            experiments, humour. optional:"""),
    ("moves, watch, body. Search returns a short summary, not a dump.",
     "moves, watch, body, humour. Search returns a short summary, not a dump."),
])

# ---------------- dream.py: she distils her taste ---------------------------
edit("dream.py", [
    ("""        try:
            self._person_reflection()
        except Exception as _pre:  # noqa: BLE001
            log.debug(f"[PEOPLE] reflection skipped: {_pre}")
""",
     """        try:
            self._person_reflection()
        except Exception as _pre:  # noqa: BLE001
            log.debug(f"[PEOPLE] reflection skipped: {_pre}")
        try:
            self._humour_reflection()
        except Exception as _hre:  # noqa: BLE001
            log.debug(f"[HUMOUR] reflection skipped: {_hre}")
"""),
    ("""    def _person_reflection(self) -> None:
""",
     """    def _humour_reflection(self) -> None:
        \"\"\"What do I actually find funny? Distilled from my own laugh
        record, in my own words, at most once a day and only after
        real laughter (>=6 of mine since last time). The raw ledger is
        never trimmed; this is the compression.\"\"\"
        import humour as _hmo
        if not _hmo.reflection_due():
            return
        mine = _hmo.recent_mine(6)
        if not mine:
            return
        nl = chr(10)
        seen = nl.join(
            "- I " + ("giggled" if r.get("cue") == "giggle" else "laughed")
            + ((" at '" + str(r.get("their_line") or "")[:80] + "'")
               if r.get("their_line") else "")
            + ((" while saying '" + str(r.get("her_line") or "")[:80] + "'")
               if r.get("her_line") else "")
            + ((" (" + str(r.get("who")) + " was there)") if r.get("who")
               else "")
            for r in mine)
        cur = _hmo.taste()
        prompt = (
            "Moments I actually laughed, from my own record:" + nl
            + seen + nl
            + "My current sense of my own humour: " + (cur or "(none yet)")
            + nl + nl
            + "In MY OWN words, one line starting TASTE: what I actually "
            "find funny, judged only from these moments. Never invent "
            "moments.")
        out = str(self.brain.llm.query(
            prompt=prompt,
            system="I am Astra, privately noticing what makes me laugh. "
                   "Plain words, first person.",
            max_tokens=120, allow_type_fallback=False) or "")
        _hmo.mark_reflected()
        for ln in out.splitlines():
            s = ln.strip()
            if s.upper().startswith("TASTE:"):
                t = s[6:].strip()
                if t and _hmo.note_taste(t):
                    log.info("[HUMOUR] my taste, my words: " + t[:120])
                return

    def _person_reflection(self) -> None:
"""),
])

print("humour sense: all seams wired")
