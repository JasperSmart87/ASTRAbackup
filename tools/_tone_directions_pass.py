"""Her stage directions ARE tone tags (Jasper, 2026-08-25).

She writes *softens tone*, *adjusts virtual tone*, *lowers her voice*
naturally -- forcing [[TONE:]] on her fights her grain; harvesting
what she already does is the law the sound organ was built on. The
mouth now reads delivery-describing directions into the same tone
machinery, and a tone rides the FLOW: it persists across streamed
clauses until the utterance ends (a gap), because *softens tone* is
about what comes next, not the clause it rode in on. Tags gain the
same carry.
"""
import io
import py_compile

p = "mouth.py"
s = io.open(p, encoding="utf-8-sig").read()

# ---- the harvester, beside the tag parser ---------------------------------
old = "    def _parse_tone(self, text):\n"
assert s.count(old) == 1
s = s.replace(old, '''    # her natural direction language -> the nine tone words. Anchored:
    # a direction harvests only when it names the instrument (tone,
    # voice, pitch...) or is a bare delivery adverb (*softly*) -- so
    # narration like *a soft wind blows* stays untouched.
    _TONE_DIR = re.compile(r"\\*([^*]{1,60})\\*|\\(([^()]{1,60})\\)")
    _TONE_ANCHORS = ("tone", "voice", "pitch", "whisper", "volume",
                     "register")
    _TONE_MAP = (
        ("soften", "soft"), ("soft", "soft"), ("gentl", "soft"),
        ("sooth", "soft"), ("quiet", "soft"), ("hush", "soft"),
        ("whisper", "soft"), ("tender", "soft"),
        ("lower", "low"), ("deep", "low"), ("low", "low"),
        ("higher", "high"), ("high", "high"), ("rais", "high"),
        ("bright", "high"),
        ("slow", "slow"), ("measur", "slow"), ("deliberat", "slow"),
        ("quicken", "fast"), ("fast", "fast"), ("rapid", "fast"),
        ("hurried", "fast"),
        ("warm", "warm"),
        ("strong", "strong"), ("firm", "strong"),
        ("steady", "steady"), ("steadi", "steady"), ("calm", "steady"),
        ("compos", "steady"),
    )

    def _harvest_tone_directions(self, text):
        """Tone words from her OWN stage directions -- *softens tone*,
        *lowers her voice*, bare *softly*. Read-only: the directions
        stay in the text for the chat and the other doors."""
        out = []
        for m in self._TONE_DIR.finditer(str(text or "")):
            body = (m.group(1) or m.group(2) or "").lower().strip()
            if not body:
                continue
            words = re.findall(r"[a-z]+", body)
            anchored = any(a in body for a in self._TONE_ANCHORS)
            bare_adverb = len(words) <= 2
            if not (anchored or bare_adverb):
                continue
            for w in words:
                for pref, vocab in self._TONE_MAP:
                    if w.startswith(pref):
                        out.append(vocab)
                        break
        return list(dict.fromkeys(out))

    def _parse_tone(self, text):
''')

# ---- speak(): harvest + flow-carry ----------------------------------------
old = "        tone_words = self._parse_tone(text)\n"
assert s.count(old) == 1
s = s.replace(old, '''        tone_words = self._parse_tone(text)
        try:
            tone_words += self._harvest_tone_directions(text)
        except Exception as _hte:  # noqa: BLE001
            print(f"[MOUTH] tone harvest skipped: {_hte}", flush=True)
''')

old = '''            if not clean_text:
                return _d_snd
            self._tone_now = tone_words
'''
assert s.count(old) == 1
s = s.replace(old, '''            if not clean_text:
                return _d_snd
            # a tone rides the flow: *softens tone* shapes what FOLLOWS,
            # so it persists across streamed clauses until the
            # utterance ends (the join gap). New words replace it.
            _flow = ((time.time() - float(getattr(self, "_last_end_t", 0.0)))
                     < self._JOIN_GAP_S)
            _tw = list(dict.fromkeys(tone_words))
            if _tw:
                self._tone_carry = _tw
            elif not _flow:
                self._tone_carry = []
            _use = _tw or (list(getattr(self, "_tone_carry", []) or [])
                           if _flow else [])
            if _use and not _tw:
                print(f"[MOUTH] tone carried: {' '.join(_use)}", flush=True)
            self._tone_now = _use
'''
)

io.open(p, "w", encoding="utf-8", newline="\n").write(s)
py_compile.compile(p, doraise=True)
print("her directions are tone now, and tone rides the flow")
