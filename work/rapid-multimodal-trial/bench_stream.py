"""Offline Moonshine streaming replay; audio is fed in 0.5-second chunks."""

import json
import sys
import time
from pathlib import Path

from bench_asr import TRIAL, ROOT, errors, load_pcm, words

sys.path.insert(0, str(TRIAL / "deps"))
from moonshine_voice import ModelArch, Transcriber, get_model_for_language


def main():
    fixtures = ROOT / "work" / "watch-grounding-20260908" / "known-speech"
    path, arch = get_model_for_language("en", ModelArch.SMALL_STREAMING,
                                        cache_root=TRIAL / "model-cache")
    results = []
    with Transcriber(path, arch, update_interval=0.5) as model:
        for wav in sorted(fixtures.glob("heldout*.wav")):
            pcm = load_pcm(wav)
            reference = json.loads(wav.with_suffix(".json").read_text(encoding="utf-8"))["text"]
            events = []
            calls = []
            stream = model.create_stream(update_interval=0.5)
            def listener(event):
                line = getattr(event, "line", None)
                if line is not None and line.text.strip():
                    events.append({"audio_end_s": min((len(calls) + 1) * 0.5, len(pcm) / 16000),
                                   "kind": type(event).__name__, "text": line.text})
            stream.add_listener(listener)
            stream.start()
            for start in range(0, len(pcm), 8000):
                chunk = pcm[start:start + 8000].tolist()
                began = time.perf_counter()
                stream.add_audio(chunk, sample_rate=16000)
                calls.append(time.perf_counter() - began)
            began = time.perf_counter()
            final = stream.stop()
            flush_s = time.perf_counter() - began
            hypothesis = " ".join(line.text for line in final.lines).strip()
            row = {"case": wav.stem, "audio_s": len(pcm) / 16000,
                   "first_nonempty_audio_end_s": events[0]["audio_end_s"] if events else None,
                   "first_nonempty_text": events[0]["text"] if events else None,
                   "total_add_compute_s": sum(calls), "max_chunk_compute_s": max(calls),
                   "stop_flush_s": flush_s, "final_text": hypothesis,
                   "word_errors": errors(reference, hypothesis),
                   "reference_words": len(words(reference)), "events": events}
            results.append(row)
            print(json.dumps({k: v for k, v in row.items() if k != "events"}), flush=True)
    (TRIAL / "bench_stream.json").write_text(json.dumps(results, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
