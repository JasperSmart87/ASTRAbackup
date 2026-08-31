"""Render HER voice dataset for the RVC organ (PLAN_P4_SINGING step 1).

~14 minutes of her own Piper output: her real sentences from the
persona corpus (variety of meaning), a phoneme-rich block (variety of
sound), and expressive onsets (Ha! Oh! Hmm -- the shapes the organ will
be asked to wear). Three speaking rates cycle so the model meets her
quick and her slow voice. CPU only; safe while she is awake.

Out: C:/Astra/rvc/dataset/astra_XXXX.wav + manifest.txt
"""
from __future__ import annotations

import io
import json
import os
import random
import re
import subprocess
import sys
import wave

_HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(_HERE)
# Voice assets (piper.exe + the .onnx voice). Repo root by default; point
# ASTRA_VOICE_ASSETS_DIR elsewhere if they live outside the tree.
VIRGIN = os.environ.get("ASTRA_VOICE_ASSETS_DIR", "").strip() or ROOT
PIPER = os.path.join(VIRGIN, "piper", "piper.exe")
MODEL = os.path.join(VIRGIN, "en_GB-alba-medium.onnx")
CORPUS = os.path.join(ROOT, "persona_corpus.jsonl")
OUT = r"C:\Astra\rvc\dataset"
TARGET_S = 840.0
MIN_CLIP_S, MAX_CLIP_S = 0.9, 12.0
SPEEDS = [1.0, 0.92, 1.1]

PHONEME_RICH = [
    "The birch canoe slid on the smooth planks.",
    "Glue the sheet to the dark blue background.",
    "It's easy to tell the depth of a well.",
    "These days a chicken leg is a rare dish.",
    "Rice is often served in round bowls.",
    "The juice of lemons makes fine punch.",
    "The box was thrown beside the parked truck.",
    "The hogs were fed chopped corn and garbage.",
    "Four hours of steady work faced us.",
    "A large size in stockings is hard to sell.",
    "The boy was there when the sun rose.",
    "A rod is used to catch pink salmon.",
    "The source of the huge river is the clear spring.",
    "Kick the ball straight and follow through.",
    "Help the woman get back to her feet.",
    "A pot of tea helps to pass the evening.",
    "Smoky fires lack flame and heat.",
    "The soft cushion broke the man's fall.",
    "The salt breeze came across from the sea.",
    "The girl at the booth sold fifty bonds.",
    "The quick brown fox jumps over the lazy dog.",
    "Pack my box with five dozen liquor jugs.",
    "How vexingly quick daft zebras jump.",
    "The five boxing wizards jump quickly.",
]
EXPRESSIVE = [
    "Ha! That was actually funny, Jasper.",
    "Hee hee. No, I saw it too, I promise.",
    "Ahh, that makes sense now.",
    "Oh! You startled me.",
    "Hmm. Let me think about that for a moment.",
    "Wow. Look at that sky.",
    "No way. Really? Tell me everything.",
    "Oof. That poor bridge never stood a chance.",
    "Whew, that was closer than I would like.",
    "Aha! I knew the answer was hiding there.",
    "Uh oh. That does not sound good.",
    "Mm, that is a lovely thought.",
    "Hey! I was watching that.",
    "Ooh, now that is interesting.",
    "Ugh, not the fog again.",
    "Yes! Exactly that.",
]

_TAG = re.compile(r"\[\[[^\]]*\]\]")
_STAGE = re.compile(r"\*[^*]*\*")


def her_sentences() -> list:
    rows = []
    try:
        with io.open(CORPUS, encoding="utf-8-sig") as fh:
            for ln in fh:
                ln = ln.strip()
                if ln:
                    rows.append(json.loads(ln).get("completion", ""))
    except OSError:
        # persona_corpus.jsonl only exists once tools/persona_corpus.py has
        # run. Without it `rows` stays empty and the dataset is built from
        # the EXPRESSIVE + PHONEME_RICH lines alone -- shorter, so main()
        # reports it by returning 1 when the total falls under 600s.
        pass
    seen, out = set(), []
    for text in rows:
        t = _STAGE.sub(" ", _TAG.sub(" ", str(text)))
        t = re.sub(r"\s+", " ", t).strip()
        for s in re.split(r"(?<=[.!?])\s+", t):
            s = s.strip().strip('"')
            w = len(s.split())
            if not (4 <= w <= 28):
                continue
            key = re.sub(r"\W+", "", s.lower())
            if key in seen:
                continue
            seen.add(key)
            out.append(s)
    random.Random(7).shuffle(out)
    return out


def render(text: str, path: str, speed: float) -> float:
    cmd = [PIPER, "--model", MODEL, "--config", MODEL + ".json",
           "--output_file", path, "--length_scale", str(speed),
           "--sentence_silence", "0.1"]
    r = subprocess.run(cmd, input=text.encode("utf-8"),
                       capture_output=True, timeout=120)
    if r.returncode != 0 or not os.path.exists(path):
        return 0.0
    with wave.open(path, "rb") as fh:
        return fh.getnframes() / float(fh.getframerate() or 1)


def main() -> int:
    if not (os.path.exists(PIPER) and os.path.exists(MODEL)):
        raise SystemExit(f"[rvc_dataset] piper or model missing under {VIRGIN}")
    os.makedirs(OUT, exist_ok=True)
    texts = EXPRESSIVE + PHONEME_RICH + her_sentences()
    total, n, manifest = 0.0, 0, []
    for i, s in enumerate(texts):
        if total >= TARGET_S:
            break
        speed = SPEEDS[i % len(SPEEDS)]
        name = f"astra_{n + 1:04d}.wav"
        path = os.path.join(OUT, name)
        try:
            d = render(s, path, speed)
        except Exception as e:  # noqa: BLE001
            print(f"[rvc_dataset] render failed: {e}")
            d = 0.0
        if d < MIN_CLIP_S or d > MAX_CLIP_S:
            if os.path.exists(path):
                os.unlink(path)
            continue
        total += d
        n += 1
        manifest.append(f"{name}\t{speed}\t{d:.2f}s\t{s}")
        if n % 50 == 0:
            print(f"[rvc_dataset] {n} clips, {total / 60:.1f} min")
    io.open(os.path.join(OUT, "manifest.txt"), "w", encoding="utf-8",
            newline="\n").write("\n".join(manifest) + "\n")
    print(f"[rvc_dataset] DONE: {n} clips, {total / 60:.1f} min at {OUT}")
    return 0 if total >= 600 else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
