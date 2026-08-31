"""P0 completion: clause-streamed speech, stage clocks, reflex tier (dark).

One generation, incremental speech; four wall-time numbers per turn;
a small always-warm ack model behind ASTRA_REFLEX_MODEL (default off).
Read -> assert-unique -> replace -> py_compile, per protocol.
"""
import io
import py_compile

# ---------------- speech_early.py: ClauseSpeech + is_interjection ------------
src = io.open("speech_early.py", encoding="utf-8-sig").read()
add = '''

def is_interjection(text: str) -> bool:
    """A hello is a hello: short social beats a reflex may answer."""
    t = " ".join(str(text or "").lower().split())
    if not t or len(t) > 28:
        return False
    return bool(re.match(
        r"^(hi|hiya|hey|hello|yo|good (morning|evening|night|afternoon)|"
        r"thanks|thank you|ty|ok(ay)?|nice|cool|lol|haha+|wow|night|"
        r"goodnight|bye|see ya|brb|back|im back|i'm back)[.!?~ ]*$", t))


class ClauseSpeech(EarlySpeech):
    """Every closed clause is spoken as it lands, up to a chars budget.

    One generation, incremental speech -- waiting for the whole reply is
    how a statue talks (P0, 2026-08-24). The spoken prefix is deduped
    against the final text in _deliver_reply. Indexing is on the RAW
    buffer (stable across feeds); tags are stripped per clause instead.
    """

    def __init__(self, emit, budget_chars: int = 640):
        super().__init__(emit)
        self.clauses = []
        self.budget = max(80, int(budget_chars))
        self.consumed = 0  # chars of self.buf already turned into speech

    def feed(self, delta: str) -> None:
        if self.dead or not delta:
            return
        self.buf += delta
        if self.buf.lstrip().startswith("CALL:"):
            self.dead = True
            return
        if _CHANNEL.search(self.buf) and not re.search(r"answer", self.buf, re.I):
            return
        try:
            from calling import is_scaffold_text as _scaf  # noqa: PLC0415
            from calling import strip_breath_meta as _sbm  # noqa: PLC0415
        except Exception:
            def _scaf(_s):
                return False

            def _sbm(_s):
                return _s
        while True:
            rest = self.buf[self.consumed:].lstrip()
            pad = len(self.buf) - self.consumed - len(rest)
            if _OPEN_TAG.search(rest):
                return  # a tag is still open; wait for it to close
            end, sent = _clause(rest)
            if not sent:
                return
            if sum(len(c) for c in self.clauses) >= self.budget:
                self.dead = True  # voice budget spent; the text carries on
                return
            self.consumed += pad + end
            clean = _sbm(_TAG.sub("", sent).strip())
            if not clean or _scaf(clean) or clean.upper().startswith("BREATH:"):
                continue
            self.clauses.append(clean)
            self.said = True
            self.spoken = (self.spoken + " " + clean).strip() if self.spoken else clean
            try:
                self.emit(clean)
            except Exception:
                # emit() is the mouth callback for one clause. If speaking this
                # clause fails, the loop must keep consuming self.buf -- the full
                # text reply is delivered separately by _deliver_reply, so the
                # worst case is a silent clause, not a stalled stream.
                pass
'''
assert "class ClauseSpeech" not in src
io.open("speech_early.py", "w", encoding="utf-8", newline="\n").write(src.rstrip("\n") + "\n" + add)
py_compile.compile("speech_early.py", doraise=True)
print("speech_early.py OK")

# ---------------- token_account.py: the turn clock ---------------------------
src = io.open("token_account.py", encoding="utf-8-sig").read()
add = '''

# ---- the turn clock (P0): four numbers, not a feeling -----------------------
_TURN_T = {"t0": 0.0, "marks": {}}


def turn_start() -> None:
    """Wall-clock zero for this turn's stage marks."""
    _TURN_T["t0"] = time.monotonic()
    _TURN_T["marks"] = {}


def mark(stage: str) -> None:
    """First occurrence per turn wins; repeats are the same organ again."""
    if not _TURN_T["t0"]:
        return
    _TURN_T["marks"].setdefault(str(stage), time.monotonic() - _TURN_T["t0"])


def turn_report() -> str:
    m = _TURN_T["marks"]
    if not m:
        return ""
    return " ".join(
        k + "=" + str(int(v * 1000)) + "ms"
        for k, v in sorted(m.items(), key=lambda kv: kv[1]))
'''
assert "def turn_start" not in src
io.open("token_account.py", "w", encoding="utf-8", newline="\n").write(src.rstrip("\n") + "\n" + add)
py_compile.compile("token_account.py", doraise=True)
print("token_account.py OK")

# ---------------- llm.py: mark first token -----------------------------------
src = io.open("llm.py", encoding="utf-8-sig").read()
old = '                log.info(f"[LLM] first token {round((time.time() - t0) * 1000, 1)} ms")\n'
new = ('                log.info(f"[LLM] first token {round((time.time() - t0) * 1000, 1)} ms")\n'
       '                try:\n'
       '                    import token_account as _ta_t  # noqa: PLC0415\n'
       '                    _ta_t.mark("first_token")\n'
       '                except Exception:\n'
       '                    pass\n')
assert src.count(old) == 1
io.open("llm.py", "w", encoding="utf-8", newline="\n").write(src.replace(old, new))
py_compile.compile("llm.py", doraise=True)
print("llm.py OK")

# ---------------- mouth.py: mark first wav at playback -----------------------
src = io.open("mouth.py", encoding="utf-8-sig").read()
old = "    def _play_wav(self, path):\n"
new = ("    def _play_wav(self, path):\n"
       "        try:\n"
       "            import token_account as _ta_w  # noqa: PLC0415\n"
       "            _ta_w.mark(\"first_wav\")\n"
       "        except Exception:\n"
       "            pass\n")
assert src.count(old) == 1
io.open("mouth.py", "w", encoding="utf-8", newline="\n").write(src.replace(old, new))
py_compile.compile("mouth.py", doraise=True)
print("mouth.py OK")

# ---------------- brain.py: stream mode, reflex, marks -----------------------
src = io.open("brain.py", encoding="utf-8-sig").read()

# (a) choose the streamer by env; remember the mode for the emit guard
old = ('        def _ask(_system: str, _user: str) -> str:\n'
       '            from speech_early import EarlySpeech as _ES  # noqa: PLC0415\n'
       '            _ev = _ES(self._emit_early_sentence) if speak_early else None\n')
new = ('        def _ask(_system: str, _user: str) -> str:\n'
       '            import os as _os_se  # noqa: PLC0415\n'
       '            from speech_early import ClauseSpeech as _CS  # noqa: PLC0415\n'
       '            from speech_early import EarlySpeech as _ES  # noqa: PLC0415\n'
       '            if not speak_early:\n'
       '                _ev = None\n'
       '            elif _os_se.environ.get("ASTRA_SPEAK_STREAM", "0") == "1":\n'
       '                try:\n'
       '                    import calling as _cl_se  # noqa: PLC0415\n'
       '                    _bud = int(_cl_se.BREATH_COST["brief"]) * 4\n'
       '                except Exception:  # noqa: BLE001\n'
       '                    _bud = 640\n'
       '                self._stream_speech = True\n'
       '                _ev = _CS(self._emit_early_sentence, budget_chars=_bud)\n'
       '            else:\n'
       '                _ev = _ES(self._emit_early_sentence)\n')
assert src.count(old) == 1, "ask streamer anchor"
src = src.replace(old, new)

# (b) emit guard: accumulate when streaming, single-shot otherwise
old = ('    def _emit_early_sentence(self, sentence: str) -> None:\n'
       '        if self._early_spoken or not sentence:\n'
       '            return\n'
       '        self._early_spoken = sentence\n'
       '        log.info(f"[BRAIN] first sentence while thinking: {sentence[:80]!r}")\n')
new = ('    def _emit_early_sentence(self, sentence: str) -> None:\n'
       '        if not sentence:\n'
       '            return\n'
       '        if self._early_spoken and not getattr(self, "_stream_speech", False):\n'
       '            return\n'
       '        self._early_spoken = ((self._early_spoken + " " + sentence).strip()\n'
       '                              if self._early_spoken else sentence)\n'
       '        log.info(f"[BRAIN] speaking while thinking: {sentence[:80]!r}")\n')
assert src.count(old) == 1, "emit guard anchor"
src = src.replace(old, new)

# (c) turn bookkeeping + reflex spawn at think() entry
old = ('        self._early_spoken = ""\n')
new = ('        self._early_spoken = ""\n'
       '        self._stream_speech = False\n'
       '        try:\n'
       '            import token_account as _ta_turn  # noqa: PLC0415\n'
       '            _ta_turn.turn_start()\n'
       '            _ta_turn.mark("in")\n'
       '        except Exception:  # noqa: BLE001\n'
       '            pass\n'
       '        _rx_model = os.environ.get("ASTRA_REFLEX_MODEL", "").strip()\n'
       '        if _rx_model and speak_early:\n'
       '            try:\n'
       '                from speech_early import is_interjection as _isj  # noqa: PLC0415\n'
       '                if _isj(user_text):\n'
       '                    threading.Thread(target=self._reflex_ack,\n'
       '                                     args=(_rx_model, user_text),\n'
       '                                     daemon=True).start()\n'
       '            except Exception as _rxe:  # noqa: BLE001\n'
       '                log.debug(f"[REFLEX] skipped: {_rxe}")\n')
assert src.count(old) == 1, "think entry anchor"
src = src.replace(old, new)

# (d) the reflex method, after _emit_early_sentence
old = ('        cb = getattr(self, "_on_early_sentence", None)\n')
n_old = src.count(old)
assert n_old == 1, f"cb anchor x{n_old}"
marker = ('        cb = getattr(self, "_on_early_sentence", None)\n')
idx = src.index(marker)
# find end of _emit_early_sentence method: the next "    def " after idx
next_def = src.index("\n    # ", idx)
reflex = '''
    def _reflex_ack(self, model: str, user_text: str) -> None:
        """Two-tier speech (P0): an always-warm small model answers an
        interjection while the main reply composes. Env
        ASTRA_REFLEX_MODEL, default off; loses the early slot to the
        main stream if that lands first."""
        try:
            import token_account as _ta_rx  # noqa: PLC0415
            r = self.llm._client.chat.completions.create(
                model=model,
                messages=[{"role": "system", "content":
                           "You are Astra's reflex: reply with one warm "
                           "spoken word or a tiny phrase. Nothing else."},
                          {"role": "user", "content": str(user_text)[:200]}],
                max_tokens=16, temperature=0.6)
            txt = str(r.choices[0].message.content or "").strip()
            if txt and not self._early_spoken:
                _ta_rx.mark("reflex")
                self._emit_early_sentence(txt[:80])
        except Exception as _e:  # noqa: BLE001
            log.debug(f"[REFLEX] failed: {_e}")
'''
src = src[:next_def] + "\n" + reflex + src[next_def:]
io.open("brain.py", "w", encoding="utf-8", newline="\n").write(src)
py_compile.compile("brain.py", doraise=True)
print("brain.py OK")

# ---------------- app.py: whitespace-tolerant dedup + the timing line --------
src = io.open("app.py", encoding="utf-8-sig").read()
old = ('def _rest_after(full: str, first: str) -> str:\n'
       '    text = str(full or "").strip()\n'
       '    head = str(first or "").strip()\n'
       '    if not head:\n'
       '        return text\n'
       '    if text.startswith(head):\n'
       '        return text[len(head):].strip()\n'
       '    return text\n')
new = ('def _rest_after(full: str, first: str) -> str:\n'
       '    """What the mouth still owes after the streamed prefix.\n'
       '    Whitespace-tolerant: streamed clauses join with single spaces\n'
       '    while the full text keeps its own layout (P0, 2026-08-24)."""\n'
       '    text = str(full or "").strip()\n'
       '    head = " ".join(str(first or "").split())\n'
       '    if not head:\n'
       '        return text\n'
       '    i = j = 0\n'
       '    while i < len(text) and j < len(head):\n'
       '        a, b = text[i], head[j]\n'
       '        if a.isspace():\n'
       '            while i < len(text) and text[i].isspace():\n'
       '                i += 1\n'
       '            if b == " ":\n'
       '                j += 1\n'
       '            continue\n'
       '        if a != b:\n'
       '            return text\n'
       '        i += 1\n'
       '        j += 1\n'
       '    if j < len(head):\n'
       '        return text\n'
       '    return text[i:].strip()\n')
assert src.count(old) == 1, "rest_after anchor"
src = src.replace(old, new)

old = ('    if (not extra) and vocal:\n')
new = ('    try:\n'
       '        import token_account as _ta_d  # noqa: PLC0415\n'
       '        _ta_d.mark("delivered")\n'
       '        _rep = _ta_d.turn_report()\n'
       '        if _rep:\n'
       '            log.info("[TIMING] " + _rep)\n'
       '    except Exception:  # noqa: BLE001\n'
       '        pass\n'
       '    if (not extra) and vocal:\n')
assert src.count(old) == 1, "deliver timing anchor"
src = src.replace(old, new)
io.open("app.py", "w", encoding="utf-8", newline="\n").write(src)
py_compile.compile("app.py", doraise=True)
print("app.py OK")
