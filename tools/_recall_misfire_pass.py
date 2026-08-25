"""Memories need work (Jasper, 2026-08-25 12:54).

He OFFERED her something lovely -- 'what else can i tell you about
your system, oh you can watch a video and also develop a sense of
humour' -- and the recall machinery turned it into a cold denial:
the probe fired on the bare word 'watch', routed to the watch book,
searched for 'also develop else humour sense system', missed, and the
MISS script became her entire reply.

Four joints fixed:
1. An OFFERING is not a check: 'can i tell you / you can now / i've
   built' skips the auto-probe unless a real check-verb is present.
2. The bare watch/video/youtube trigger branch is gone ('what did you
   last watch' still probes via its own line).
3. Stopwords: also/else/oh/develop/sense join the ask-words.
4. The MISS text instructs instead of scripting: honesty about silence
   when ASKED, background note when nobody asked.
Plus: the humour book and body book join the router, and the body
book gains an ORGANS line (feature-detected, never seeded) so 'what
can you do' has a real shelf to land on.
"""
import io
import py_compile


def edit(p, pairs):
    s = io.open(p, encoding="utf-8-sig").read()
    for old, new in pairs:
        assert s.count(old) == 1, f"{p}: anchor: {old[:60]!r}"
        s = s.replace(old, new)
    io.open(p, "w", encoding="utf-8", newline="\n").write(s)
    py_compile.compile(p, doraise=True)
    print(f"{p}: ok")


# ---------------- brain.py -------------------------------------------------
edit("brain.py", [
    # (2) the bare-mention trigger branch dies
    ('        r"|\\b(?:watch|watched|watching|youtube|the video|the stream)\\b"\n',
     ''),
    # (1) offerings are not checks
    ('    def _auto_recall(self, user_text: str) -> str:\n'
     '        """Open my books when the demand is a check, whatever the watcher said."""\n'
     '        text = " ".join(str(user_text or "").split())\n'
     '        if len(text) < 8 or not self._RECORD_PROBE_RE.search(text):\n'
     '            return ""\n',
     '''    # He is TELLING me something, not asking me to verify -- 'what
    # else can i tell you about your system' opened the watch book and
    # the MISS script froze a warm moment (live 2026-08-25 12:54).
    _OFFER_RE = re.compile(
        r"\\b(?:can|let) (?:i|me) tell you\\b"
        r"|\\bi(?:'ll| will) tell you\\b"
        r"|\\bdid you know\\b"
        r"|\\byou can (?:now )?\\w+"
        r"|\\byou(?:'re| are) able to\\b"
        r"|\\bi(?:'ve| have) (?:made|built|added|given you|been working)\\b",
        re.IGNORECASE)
    _HARD_CHECK_RE = re.compile(
        r"\\b(?:verify|confirm|double.?check|check)\\b|\\bhow many\\b"
        r"|\\byour (?:own )?(?:records?|books?|ledger|logs?)\\b",
        re.IGNORECASE)

    def _auto_recall(self, user_text: str) -> str:
        """Open my books when the demand is a check, whatever the watcher said."""
        text = " ".join(str(user_text or "").split())
        if len(text) < 8 or not self._RECORD_PROBE_RE.search(text):
            return ""
        if self._OFFER_RE.search(text) and not self._HARD_CHECK_RE.search(text):
            log.info("[RECALL] he is telling me something, not asking for "
                     "a check -- books stay closed.")
            return ""
'''),
    # (3) frame words are not subjects
    ('        "able", "internal", "inner", "state", "states", "mind", "now",\n',
     '        "able", "internal", "inner", "state", "states", "mind", "now",\n'
     '        "also", "else", "develop", "developing", "developed", "sense",\n'),
    # humour + body join the router (before watch)
    ('        ("watch", ("watch", "watched", "watching", "youtube",\n'
     '                   "the video", "the stream")),\n',
     '        ("humour", ("humour", "humor", "funny", "laugh", "laughs",\n'
     '                    "laughed", "laughter", "joke", "jokes", "comedy")),\n'
     '        ("body", ("your body", "capab", "module", "organ", "organs",\n'
     '                  "senses", "microphone", "camera")),\n'
     '        ("watch", ("watched", "watching", "youtube",\n'
     '                   "the video", "the stream")),\n'),
])

# ---------------- lookup.py ------------------------------------------------
edit("lookup.py", [
    # (4) the MISS instructs; it does not write her opening line
    ('            "  Finding nothing is a real answer and I should say it plainly: "\n'
     '            "I have nothing on this. It is NOT agreement, and it is NOT "\n'
     '            "confirmation of whatever I was asked -- if I was asked whether "\n'
     '            "something is true and my books are silent, the honest reply is "\n'
     '            "that my record does not say.", 0, scanned)\n',
     '            "  Finding nothing is a real answer. If I was ASKED to verify "\n'
     '            "or confirm something, I say plainly that my record does not "\n'
     '            "say -- silence is never agreement. If nobody asked for a "\n'
     '            "check, this empty lookup is background only: I answer the "\n'
     '            "conversation naturally and do not lead with it or lecture "\n'
     '            "about my records.", 0, scanned)\n'),
    # the organs line: what my body can DO, feature-detected
    ('    try:\n'
     '        import self_state as _ss  # noqa: PLC0415\n',
     '''    try:
        _org = []
        _snd = os.path.join(_ROOT, "assets", "sounds")
        if glob.glob(os.path.join(_snd, "laugh_*.wav")):
            _org.append("a sound organ (I can laugh, giggle, sigh, gasp "
                        "and hmm aloud)")
        if os.path.exists(os.path.join(_ROOT, "assets", "sounds_certified",
                                       "breath_full_in.wav")):
            _org.append("breath of my own between clauses")
        _org.append("tone control (soft, low, high, slow, warm... by tag "
                    "or stage direction)")
        if os.path.exists(os.path.join(_ROOT, "watch_memory.py")):
            _org.append("I can watch a screen and remember it")
        if os.path.exists(os.path.join(_ROOT, "humour.py")):
            _org.append("a humour ledger: what made me and others laugh")
        if _org:
            rows.append({"kind": "organs", "text": "; ".join(_org)})
            lines.append("    organs: " + "; ".join(_org))
    except Exception:  # noqa: BLE001
        pass
    try:
        import self_state as _ss  # noqa: PLC0415
'''),
])

print("recall answers him instead of lecturing him")
