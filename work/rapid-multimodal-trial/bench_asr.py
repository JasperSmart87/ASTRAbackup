"""Isolated CPU ASR comparison on existing synthetic held-out WAV fixtures."""

from __future__ import annotations

import json
import re
import sys
import time
import wave
from pathlib import Path

import numpy as np


ROOT = Path(__file__).resolve().parents[2]
TRIAL = Path(__file__).resolve().parent
sys.path.insert(0, str(TRIAL / "deps"))


def words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+(?:'[a-z]+)?", text.lower())


def errors(reference: str, hypothesis: str) -> int:
    want, got = words(reference), words(hypothesis)
    row = list(range(len(got) + 1))
    for i, expected in enumerate(want, 1):
        next_row = [i]
        for j, actual in enumerate(got, 1):
            next_row.append(min(row[j] + 1, next_row[-1] + 1,
                                row[j - 1] + (expected != actual)))
        row = next_row
    return row[-1]


def load_pcm(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as source:
        assert source.getnchannels() == 1 and source.getsampwidth() == 2
        rate = source.getframerate()
        pcm = np.frombuffer(source.readframes(source.getnframes()), dtype=np.int16).astype(np.float32) / 32768
    if rate == 16000:
        return pcm
    # Use one identical 16 kHz buffer for both models.
    n = round(len(pcm) * 16000 / rate)
    return np.interp(np.linspace(0, 1, n), np.linspace(0, 1, len(pcm)), pcm).astype(np.float32)


def main() -> None:
    from faster_whisper import WhisperModel
    from moonshine_voice import ModelArch, Transcriber, get_model_for_language

    fixtures = ROOT / "work" / "watch-grounding-20260908" / "known-speech"
    cases = []
    for path in sorted(fixtures.glob("heldout*.wav")):
        reference = json.loads(path.with_suffix(".json").read_text(encoding="utf-8"))["text"]
        cases.append((path.stem, reference, load_pcm(path)))

    output = {"fixture_kind": "Piper synthetic held-out speech; not Jasper or live YouTube audio",
              "models": {}, "cases": []}

    start = time.perf_counter()
    whisper = WhisperModel("base", device="cpu", compute_type="int8", cpu_threads=2,
                           local_files_only=True)
    output["models"]["faster_whisper_base_cpu_int8_load_s"] = time.perf_counter() - start
    for name, reference, pcm in cases:
        start = time.perf_counter()
        segments, _ = whisper.transcribe(pcm, language="en", beam_size=1,
                                          condition_on_previous_text=False, vad_filter=True)
        hypothesis = " ".join(segment.text for segment in segments).strip()
        output["cases"].append({"name": name, "reference": reference,
                                "audio_s": len(pcm) / 16000,
                                "faster_whisper": {"text": hypothesis,
                                                   "decode_s": time.perf_counter() - start,
                                                   "word_errors": errors(reference, hypothesis),
                                                   "reference_words": len(words(reference))}})
        print(f"whisper {name}: {hypothesis}", flush=True)

    start = time.perf_counter()
    model_path, arch = get_model_for_language("en", ModelArch.SMALL_STREAMING,
                                             cache_root=TRIAL / "model-cache")
    output["models"]["moonshine_small_streaming_download_s"] = time.perf_counter() - start
    output["models"]["moonshine_model_arch"] = str(arch)
    start = time.perf_counter()
    with Transcriber(model_path, arch) as moonshine:
        output["models"]["moonshine_small_streaming_load_s"] = time.perf_counter() - start
        for row, (_, reference, pcm) in zip(output["cases"], cases):
            start = time.perf_counter()
            transcript = moonshine.transcribe_without_streaming(pcm.tolist(), sample_rate=16000)
            hypothesis = " ".join(line.text for line in transcript.lines).strip()
            row["moonshine"] = {"text": hypothesis,
                                "decode_s": time.perf_counter() - start,
                                "word_errors": errors(reference, hypothesis),
                                "reference_words": len(words(reference))}
            print(f"moonshine {row['name']}: {hypothesis}", flush=True)

    for model in ("faster_whisper", "moonshine"):
        total_errors = sum(row[model]["word_errors"] for row in output["cases"])
        total_words = sum(row[model]["reference_words"] for row in output["cases"])
        output["models"][model + "_wer"] = total_errors / total_words
        output["models"][model + "_total_decode_s"] = sum(row[model]["decode_s"] for row in output["cases"])
    (TRIAL / "bench_asr.json").write_text(json.dumps(output, indent=2), encoding="utf-8")
    print(json.dumps(output["models"], indent=2), flush=True)


if __name__ == "__main__":
    main()
