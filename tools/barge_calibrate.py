"""tools/barge_calibrate.py -- what level means "someone is talking over her".

Barge-in stops her mouth when the microphone goes over CONFIG.voice.barge_rms
for barge_min_s. The trouble is that her own voice comes back into the
microphone through the room, so a bar set too low makes her interrupt
herself, and one set too high means nobody can reach her.

The number is different in every room, at every volume, with every
microphone. So measure it here, in two goes, with the same reading the ears
take (16 kHz mono, 1024-frame chunks, RMS of the int16 samples):

    .venv\\Scripts\\python.exe -m tools.barge_calibrate

  1. HER. Play something through her speakers at your normal volume, say
     nothing yourself. This is the bleed: the loudest her own voice gets
     back into the microphone.
  2. YOU. Speak over it the way you would if you wanted her to stop.

The bar goes between them, nearer yours. If they overlap, the room is
telling you barge-in will misfire; the tool says so rather than pretending
a number exists. Headphones, or a quieter speaker, fix it.

Writes nothing. It prints the line to put in run_astra.bat.
"""
from __future__ import annotations

import argparse
import struct
import sys
import time
from typing import List, Tuple

RATE, CHUNK, CHANNELS = 16000, 1024, 1


def _rms(data: bytes) -> float:
    """The ears' own reading, so the number here is the number there."""
    count = len(data) / 2
    shorts = struct.unpack("%dh" % count, data)
    return (sum(s * s for s in shorts) / count) ** 0.5


def listen(seconds: float, label: str) -> List[float]:
    """Read the microphone for a while, printing a meter. Returns the RMS
    of every chunk."""
    import pyaudio  # noqa: PLC0415
    pa = pyaudio.PyAudio()
    stream = pa.open(format=pyaudio.paInt16, channels=CHANNELS, rate=RATE,
                     input=True, frames_per_buffer=CHUNK)
    out: List[float] = []
    t_end = time.time() + float(seconds)
    peak = 0.0
    try:
        while time.time() < t_end:
            r = _rms(stream.read(CHUNK, exception_on_overflow=False))
            out.append(r)
            peak = max(peak, r)
            bar = "#" * min(50, int(r / 100))
            left = max(0.0, t_end - time.time())
            sys.stdout.write("\r  {:5s} |{:50s}| {:6.0f}   peak {:6.0f}   {:3.0f}s ".format(
                label, bar, r, peak, left))
            sys.stdout.flush()
    finally:
        stream.stop_stream()
        stream.close()
        pa.terminate()
    sys.stdout.write("\n")
    return out


def quantile(xs: List[float], q: float) -> float:
    if not xs:
        return 0.0
    s = sorted(xs)
    i = min(len(s) - 1, max(0, int(round(q * (len(s) - 1)))))
    return s[i]


def recommend(her: List[float], you: List[float]) -> Tuple[float, str]:
    """A bar above almost all of her bleed and below most of your voice.

    Her 95th percentile is the loudest she realistically gets back; your
    50th is what a normal interruption looks like. A bar just over hers
    only works if it is comfortably under yours.
    """
    her_hi = quantile(her, 0.95)
    you_mid = quantile(you, 0.50)
    if you_mid <= her_hi * 1.2:
        return 0.0, (
            "Your voice ({:.0f}) is not clearly louder than her bleed ({:.0f}) "
            "in this room.\n  Barge-in would misfire: her own speech would stop "
            "her.\n  Try headphones, or turn her speakers down, and measure "
            "again.".format(you_mid, her_hi))
    bar = her_hi + (you_mid - her_hi) * 0.4
    return round(bar), (
        "Her bleed reaches about {:.0f}; your voice sits about {:.0f}.\n"
        "  A bar of {:.0f} is above hers and well under yours.".format(
            her_hi, you_mid, bar))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="find the barge-in level for this room")
    ap.add_argument("--seconds", type=float, default=8.0, help="each measurement, in seconds")
    a = ap.parse_args(argv)
    try:
        import pyaudio  # noqa: F401,PLC0415
    except ImportError:
        sys.stdout.write("pyaudio is not installed; the ears need it too.\n")
        return 2

    sys.stdout.write(__doc__.split("\n\n")[2] + "\n\n")
    sys.stdout.write("1/2  HER VOICE, through the room.\n"
                     "     Start her talking (or play anything at her volume) and stay quiet.\n")
    input("     Press Enter when she is talking... ")
    her = listen(a.seconds, "her")

    sys.stdout.write("\n2/2  YOUR VOICE.\n"
                     "     Talk over her, the way you would to stop her.\n")
    input("     Press Enter when you are ready to talk... ")
    you = listen(a.seconds, "you")

    bar, why = recommend(her, you)
    sys.stdout.write("\n" + why + "\n")
    if not bar:
        return 1
    sys.stdout.write(
        "\nPut this in run_astra.bat, beside the other flags:\n"
        '  set "ASTRA_BARGE_RMS={:.0f}"\n'
        '  set "ASTRA_BARGE_IN=1"\n'
        "\nOr set CONFIG.voice.barge_rms to {:.0f} in config.py.\n"
        "Then restart her, talk over her, and watch for [MOUTH] cancelled.\n".format(bar, bar))
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
