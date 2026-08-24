"""Pass 2b: the real who_spoke return sites, then the rest of the wires."""
import io
import py_compile

src = io.open("voices.py", encoding="utf-8-sig").read()
a = src.index("def who_spoke(")
b = src.find("\ndef ", a + 10)
if b < 0:
    b = len(src)
body = src[a:b]
n0 = body
body = body.replace(
    'return seen_name, f"by sight (voice learned, {n} samples)"',
    '_teach_tone(wav, seen_name)\n'
    '            return seen_name, f"by sight (voice learned, {n} samples)"')
body = body.replace(
    'return who, f"by voice ({score:.2f})"',
    '_teach_tone(wav, who)\n'
    '            return who, f"by voice ({score:.2f})"')
assert body != n0, "no return sites matched"
src = src[:a] + body + src[b:]
io.open("voices.py", "w", encoding="utf-8", newline="\n").write(src)
py_compile.compile("voices.py", doraise=True)
print("voices.py: confident names teach tone")

# ---- watch_hear.py ---------------------------------------------------------
src = io.open("watch_hear.py", encoding="utf-8-sig").read()
old = ('    try:\n'
       '        import tone as _tone  # noqa: PLC0415\n'
       '        sample = _tone.measure(x, rate=stt_rate, text=text)\n')
assert src.count(old) == 1, "tone measure anchor"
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
assert src.count(old2) == 1, "tone learn anchor"
src = src.replace(old2, '        _tone.learn(sample, speaker=_voice_name)\n')
io.open("watch_hear.py", "w", encoding="utf-8", newline="\n").write(src)
py_compile.compile("watch_hear.py", doraise=True)
print("watch_hear.py: known voices recognised on Watch")

# ---- watch_memory.py -------------------------------------------------------
src = io.open("watch_memory.py", encoding="utf-8-sig").read()
old = ('        heard.append({\n'
       '            "text": line,\n'
       '            "label": str(sample.get("label") or ""),\n')
assert src.count(old) == 1, "note_heard anchor"
new = ('        heard.append({\n'
       '            "text": line,\n'
       '            "voice": str(sample.get("voice") or ""),\n'
       '            "label": str(sample.get("label") or ""),\n')
src = src.replace(old, new)
io.open("watch_memory.py", "w", encoding="utf-8", newline="\n").write(src)
py_compile.compile("watch_memory.py", doraise=True)
print("watch_memory.py: heard lines carry the voice")
