"""Lift the her-voice gate; certified files overlay every build.

Jasper, 2026-08-25 morning: breaths certified, gasp_11 + gasp_12
locked as his her-voice picks, and "the rest just use the originals,
they frankly sound better." His gate, his call to lift it.
"""
import io
import py_compile

p = "tools/sound_assets.py"
s = io.open(p, encoding="utf-8-sig").read()

old = '''# Picks he liked except for the voice (his only issue, 2026-08-24):
# they stage in assets/sounds_pending, which the mouth never reads, and
# reach the cast only through rvc_convert + his A/B -- in HER voice.
RVC_ONLY = {"hmm_various.mp3", "gasp_surprised_set.mp3",
            "gasp_high_pitched.mp3"}
'''
assert s.count(old) == 1, "gate anchor"
s = s.replace(old, '''# The her-voice gate is LIFTED (Jasper, 2026-08-25 morning): after the
# RVC and built rounds, "the rest just use the originals, they frankly
# sound better." Originals ship for everything; his two locked
# her-voice picks live in assets/sounds_certified/cast and overlay the
# build below. Nothing stages in pending any more.
RVC_ONLY = set()
''')

NL = chr(92) + "n"
old = ('    io.open(os.path.join(OUT, "README.md"), "w", encoding="utf-8",\n'
       '            newline="' + NL + '").write("' + NL + '".join(lines) + "' + NL + '")\n')
assert s.count(old) == 1, "readme anchor"
s = s.replace(old, (
    '    # his locked choices overlay whatever was just built: certified\n'
    '    # files are frozen ground and always win (2026-08-25).\n'
    '    cert_cast = os.path.join(ROOT, "assets", "sounds_certified", "cast")\n'
    '    if os.path.isdir(cert_cast):\n'
    '        for cf in sorted(glob.glob(os.path.join(cert_cast, "*.wav"))):\n'
    '            shutil.copy2(cf, os.path.join(OUT, os.path.basename(cf)))\n'
    '            lines.append(f"- **{os.path.basename(cf)}** -- CERTIFIED "\n'
    '                         "(his locked her-voice pick; overlays the build)")\n'
    '            print(f"[sound_assets] certified overlay: {os.path.basename(cf)}")\n'
    + old))

io.open(p, "w", encoding="utf-8", newline="\n").write(s)
py_compile.compile(p, doraise=True)
print("gate lifted, certified overlay in")
