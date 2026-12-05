"""tools/voice_reenrol.py -- WAK-44: build ECAPA voice prints from the voice samples people already consented to.

Before WAK-44 her voice prints were Resemblyzer centroids (voices.json); ECAPA prints (voices_ecapa.json) cannot be
compared with them. Her app does this by itself once per start (ASTRA_VOICES_ECAPA_MIGRATE, voices._migrate_once) for
anyone missing; this tool is the by-hand version, and --all rebuilds everyone's ECAPA print.

    python tools/voice_reenrol.py                 # dry run: who would be re-enrolled, from how many samples
    python tools/voice_reenrol.py --apply [--all] # write voices_ecapa.json

Only samples whose person still has voice consent are read; voices.json is left as it was. A person with consent but
no saved sample re-enrols by recording 10 s on the People page, or by saying yes when she asks in a call.
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    import voices
    if voices.backend() != "ecapa":
        print("ECAPA is not available (ASTRA_VOICES_ECAPA=0 or models/voice_id/ecapa_voxceleb.onnx missing); nothing done.")
        return 2
    rows = voices.reenrol_from_samples(apply="--apply" in argv, only_missing="--all" not in argv)
    for name, ok, n in rows:
        print("%s: %d of %d consented sample(s) usable%s%s" % (
            name, ok, n, "" if "--apply" in argv else " (dry run)",
            "" if n else "; record 10 s on the People page or say yes in a call"))
    if not rows:
        print("Nobody with voice consent is missing an ECAPA print.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
