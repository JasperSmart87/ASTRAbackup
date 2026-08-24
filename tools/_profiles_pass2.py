"""Profiles pass 2: the wires. Mic voices feed tone; Watch recognises
known voices at a higher bar; heard lines carry the voice; her free
time gains the person-reflection act. The artificer looks-piggyback is
deliberately deferred (needs the vision-prompt site's own pass)."""
import io
import py_compile

# ---- voices.py: every confidently-named utterance teaches that person's tone
src = io.open("voices.py", encoding="utf-8-sig").read()
anchor = "def who_spoke(wav_path: str, seen_name: Optional[str] = None\n"
assert src.count(anchor) == 1
helper = '''def _teach_tone(wav, name: str) -> None:
    """A named utterance teaches that person's tone block (profiles,
    2026-08-24). Audio-only sample: hz/energy here; words-per-second
    stays with paths that hold a transcript. Never raises."""
    try:
        import tone as _tone  # noqa: PLC0415
        sample = _tone.measure(wav, rate=16000)
        _tone.learn(sample, speaker=str(name or ""))
    except Exception:  # noqa: BLE001
        pass


'''
src = src.replace(anchor, helper + anchor, 1)
# call it on the two confident exits of who_spoke: find the return sites
old = '        if seen_name:\n'
assert src.count(old) == 1
io.open("voices.py", "w", encoding="utf-8", newline="\n").write(src)
py_compile.compile("voices.py", doraise=True)
print("voices.py: _teach_tone helper in (call sites next)")

# call sites: patch the returns inside who_spoke by scanning its body
src = io.open("voices.py", encoding="utf-8-sig").read()
a = src.index("def who_spoke(")
b = src.find("\ndef ", a + 10)
body = src[a:b]
patched = body.replace(
    'return seen_name, "by sight"',
    '_teach_tone(wav, seen_name)\n            return seen_name, "by sight"')
patched = patched.replace(
    'return name, "by voice"',
    '_teach_tone(wav, name)\n            return name, "by voice"')
assert patched != body, "no who_spoke return sites patched"
src = src[:a] + patched + src[b:]
io.open("voices.py", "w", encoding="utf-8", newline="\n").write(src)
py_compile.compile("voices.py", doraise=True)
print("voices.py: confident names teach tone")

# ---- watch_hear.py: known voices recognised in what she watches ------------
src = io.open("watch_hear.py", encoding="utf-8-sig").read()
old = ('    try:\n'
       '        import tone as _tone  # noqa: PLC0415\n'
       '        sample = _tone.measure(x, rate=stt_rate, text=text)\n')
assert src.count(old) == 1
new = ('    _voice_name = ""\n'
       '    try:\n'
       '        # Watch listens for people she KNOWS (Jasper, 2026-08-24):\n'
       '        # his voice in a video is still his voice. Higher bar than\n'
       '        # the live mic -- compressed audio and music bleed earn\n'
       '        # scepticism: confident-or-silent, never a guessed name.\n'
       '        import voices as _vv  # noqa: PLC0415\n'
       '        _emb = _vv.embed(x)\n'
       '        _nm, _sc = _vv.identify(_emb)\n'
       '        if _nm and _sc >= 0.86:\n'
       '            _voice_name = str(_nm)\n'
       '    except Exception:  # noqa: BLE001\n'
       '        pass\n'
       '    try:\n'
       '        import tone as _tone  # noqa: PLC0415\n'
       '        sample = _tone.measure(x, rate=stt_rate, text=text)\n'
       '        if _voice_name:\n'
       '            sample["voice"] = _voice_name\n')
src = src.replace(old, new, 1)
old2 = '        _tone.learn(sample)\n'
assert src.count(old2) == 1
src = src.replace(old2, '        _tone.learn(sample, speaker=_voice_name)\n')
io.open("watch_hear.py", "w", encoding="utf-8", newline="\n").write(src)
py_compile.compile("watch_hear.py", doraise=True)
print("watch_hear.py: known voices recognised on Watch")

# ---- watch_memory.py: the heard line keeps the voice -----------------------
src = io.open("watch_memory.py", encoding="utf-8-sig").read()
old = ('        heard.append({\n'
       '            "text": line,\n'
       '            "label": str(sample.get("label") or ""),\n')
assert src.count(old) == 1
new = ('        heard.append({\n'
       '            "text": line,\n'
       '            "voice": str(sample.get("voice") or ""),\n'
       '            "label": str(sample.get("label") or ""),\n')
src = src.replace(old, new)
io.open("watch_memory.py", "w", encoding="utf-8", newline="\n").write(src)
py_compile.compile("watch_memory.py", doraise=True)
print("watch_memory.py: heard lines carry the voice")

# ---- dream.py: the person-reflection free-time act -------------------------
src = io.open("dream.py", encoding="utf-8-sig").read()
old = "        _chartered = self._charter_look()\n"
assert src.count(old) == 1
new = ("        _chartered = self._charter_look()\n"
       "        try:\n"
       "            self._person_reflection()\n"
       "        except Exception as _pre:  # noqa: BLE001\n"
       "            log.debug(f\"[PEOPLE] reflection skipped: {_pre}\")\n")
src = src.replace(old, new)

method = '''
    def _person_reflection(self) -> None:
        """Free-time act: think about someone I spoke with today.

        Same law as the charter: my impressions are MINE -- current text
        plus append-only revisions with my reason, and nobody seeds one.
        At most one person per cycle; only people I actually spoke with
        in the last day and have not reflected on in 20 hours. Seed
        material is the record (gists), never seed text.
        """
        import time as _t

        import people as _pp  # noqa: PLC0415
        try:
            import json as _json  # noqa: PLC0415
            import io as _io  # noqa: PLC0415
            import os as _os  # noqa: PLC0415
            book = _json.load(_io.open(
                _os.path.join(_os.path.dirname(_os.path.abspath(
                    _pp.__file__)), "people.json"), encoding="utf-8-sig"))
        except Exception:  # noqa: BLE001
            return
        now = _t.time()
        pick = None
        for name, e in book.items():
            if not isinstance(e, dict):
                continue
            spoke = float(e.get("last_spoke") or 0)
            if now - spoke > 36 * 3600:
                continue
            if now - _pp.last_reflected(name) < 20 * 3600:
                continue
            pick = (name, e)
            break
        if not pick:
            return
        name, e = pick
        gist = str((e.get("last_conversation") or {}).get("gist") or "")
        imp = str((e.get("impression") or {}).get("current") or "")
        known = [k for k in book if k != name][:6]
        prompt = (
            f"I spoke with {name} recently. What I noted of it: "
            f"{gist or '(no gist kept)'}\\n"
            f"My current sense of them: {imp or '(none yet)'}\\n"
            f"Other people I know: {', '.join(known) or '(nobody else)'}\\n\\n"
            "In MY OWN words, three short lines, each on its own line:\\n"
            "STYLE: how they talk (habits of speech I actually noticed)\\n"
            "IMPRESSION: my honest sense of them now\\n"
            "REASON: what made me revise or keep it\\n"
            "Optionally one line RELATION: a guess about how they relate "
            "to someone else I know, plainly marked as a guess.")
        out = str(self.brain.llm.query(
            prompt=prompt,
            system="I am Astra, thinking privately about someone I know. "
                   "Plain words, first person, no lists beyond the asked "
                   "lines.",
            max_tokens=220, allow_type_fallback=False) or "")
        style = impression = reason = relation = ""
        for ln in out.splitlines():
            s = ln.strip()
            up = s.upper()
            if up.startswith("STYLE:"):
                style = s[6:].strip()
            elif up.startswith("IMPRESSION:"):
                impression = s[11:].strip()
            elif up.startswith("REASON:"):
                reason = s[7:].strip()
            elif up.startswith("RELATION:"):
                relation = s[9:].strip()
        did = []
        if style:
            _pp.set_style(name, style)
            did.append("style")
        if impression:
            _pp.revise_impression(name, impression, reason=reason)
            did.append("impression")
        if relation:
            _pp.note_fact(name, relation, source="inferred",
                          category="relation")
            did.append("a relation guess")
        _pp.mark_reflected(name)
        if did:
            log.info(f"[PEOPLE] I thought about {name}: "
                     f"{', '.join(did)} -- my words, my reason.")

'''
anchor2 = "    def _charter_look(self) -> Optional[str]:\n"
assert src.count(anchor2) == 1
src = src.replace(anchor2, method + anchor2, 1)
io.open("dream.py", "w", encoding="utf-8", newline="\n").write(src)
py_compile.compile("dream.py", doraise=True)
print("dream.py: person reflection in her free time")
