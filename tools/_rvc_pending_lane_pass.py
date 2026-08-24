"""Pending lane: samples approved ONLY as her voice (Jasper, 2026-08-24).

Three picks he liked except for the throat they came through (the hmms
and two gasps) go to assets/sounds_pending -- the mouth never reads
that dir. rvc_convert's default sweep includes it, so they reach
assets/sounds only through the trained organ + his A/B.
"""
import io
import py_compile

# ---------------- tools/sound_assets.py ------------------------------------
p = "tools/sound_assets.py"
src = io.open(p, encoding="utf-8-sig").read()

old = 'OUT = os.path.join(ROOT, "assets", "sounds")\n'
assert src.count(old) == 1
src = src.replace(old, old + 'PENDING = os.path.join(ROOT, "assets", "sounds_pending")\n')

old = '''# raw file -> (sound name, pixabay page, credit)
SOURCES = {
'''
assert src.count(old) == 1
new = '''# Picks he liked except for the voice (his only issue, 2026-08-24):
# they stage in assets/sounds_pending, which the mouth never reads, and
# reach the cast only through rvc_convert + his A/B -- in HER voice.
RVC_ONLY = {"hmm_various.mp3", "gasp_surprised_set.mp3",
            "gasp_high_pitched.mp3"}

# raw file -> (sound name, pixabay page, credit)
SOURCES = {
    "hmm_various.mp3": (
        "hmm",
        "https://pixabay.com/sound-effects/people-hmms-various-1-7175/",
        "freesound_community"),
    "gasp_surprised_set.mp3": (
        "gasp",
        "https://pixabay.com/sound-effects/people-surprised-gasps-104925/",
        "freesound_community"),
    "gasp_high_pitched.mp3": (
        "gasp",
        "https://pixabay.com/sound-effects/people-high-pitched-gasp-95671/",
        "freesound_community"),
'''
src = src.replace(old, new)

old = '''def main() -> int:
    os.makedirs(OUT, exist_ok=True)
    for old in glob.glob(os.path.join(OUT, "*.wav")):
        os.unlink(old)
'''
assert src.count(old) == 1
new = '''def main() -> int:
    os.makedirs(OUT, exist_ok=True)
    os.makedirs(PENDING, exist_ok=True)
    for d in (OUT, PENDING):
        for old in glob.glob(os.path.join(d, "*.wav")):
            os.unlink(old)
'''
src = src.replace(old, new)

old = '''        kept = []
        for seg in segs:
            counts[sound] = counts.get(sound, 0) + 1
            name = f"{sound}_{counts[sound]}.wav"
            _write_wav(os.path.join(OUT, name), _finish(seg))
            kept.append((name, seg.size / SR))
'''
assert src.count(old) == 1
new = '''        dest = PENDING if fname in RVC_ONLY else OUT
        kept = []
        for seg in segs:
            counts[sound] = counts.get(sound, 0) + 1
            name = f"{sound}_{counts[sound]}.wav"
            _write_wav(os.path.join(dest, name), _finish(seg))
            kept.append((name, seg.size / SR))
'''
src = src.replace(old, new)

old = '''        lines.append(f"- **{fname}** ({credit}) -> " + ", ".join(
            f"{n} ({d:.2f}s)" for n, d in kept))
'''
assert src.count(old) == 1
new = '''        lane = " [PENDING: arrives only as her voice]" if fname in RVC_ONLY else ""
        lines.append(f"- **{fname}** ({credit}){lane} -> " + ", ".join(
            f"{n} ({d:.2f}s)" for n, d in kept))
'''
src = src.replace(old, new)

old = '''"`python tools/sound_assets.py` from assets/sounds_raw.",
        "",
'''
assert src.count(old) == 1
new = '''"`python tools/sound_assets.py` from assets/sounds_raw.",
        "",
        "Sources marked PENDING stage in assets/sounds_pending (the mouth",
        "never reads it) and join the cast only via tools/rvc_convert.py",
        "+ the A/B. NOTE: rebuilding after an RVC promotion overwrites",
        "her-voice files with the original voices -- rerun rvc_convert",
        "and --promote after any rebuild.",
        "",
'''
src = src.replace(old, new)

io.open(p, "w", encoding="utf-8", newline="\n").write(src)
py_compile.compile(p, doraise=True)
print("sound_assets: pending lane in")

# ---------------- tools/rvc_convert.py -------------------------------------
p = "tools/rvc_convert.py"
src = io.open(p, encoding="utf-8-sig").read()

old = 'SOUNDS = os.path.join(ROOT, "assets", "sounds")\n'
assert src.count(old) == 1
src = src.replace(old, old + 'PENDING = os.path.join(ROOT, "assets", "sounds_pending")\n')

old = '    for inp in (a.inputs or [SOUNDS]):\n'
assert src.count(old) == 1
src = src.replace(old, '    for inp in (a.inputs or [SOUNDS, PENDING]):\n')

io.open(p, "w", encoding="utf-8", newline="\n").write(src)
py_compile.compile(p, doraise=True)
print("rvc_convert: sweeps the pending lane")
