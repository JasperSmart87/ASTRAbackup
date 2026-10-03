"""She said "asterisk" out loud, and three threads shared one model.

Both found by an adversarial panel over her overnight log, both reproduced
here before anything was changed.

SHE SPEAKS MARKDOWN. mouth._clean_text ends with re.sub(r"\\*.*?\\*", "") --
a PAIRED stage-direction eraser (`*she smiles*` -> nothing), not a markdown
stripper, and the only asterisk handling anywhere on the speech path.
speech_early cuts clauses on . ! ? and , so an emphasis span is routinely
split across the cut and an ODD asterisk reaches piper, which voices it as
the word "asterisk". Live 2026-09-02 21:36, her own clauses.

A verifier measured which markers piper actually says, with her own
piper.exe and en_GB-alba-medium: * # ~ are audible (1.440 s against
1.022 s for one stray asterisk); backtick, pipe, underscore, --- and "- "
are silent. So the strip is only those three -- a wider one would change
her speech for no audible gain.

THE EMBEDDER RACE. embed() called self._local_model.encode() with no mutual
exclusion while _probe holds the same lock for a ~15s model load. Every
caller that asks during the load blocks, is released together, and enters
encode() concurrently on one SentenceTransformer: "size of tensor a (48)
must match the size of tensor b (4)". Three fired inside one second at boot
on 2026-09-02, each falling back to a hash, silently degrading that lookup.
The 03:09 boot did not race and had no error.
"""
from __future__ import annotations

import io
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

mouth_mod = pytest.importorskip("mouth")
AstraMouth = mouth_mod.AstraMouth


def clean(s):
    """_clean_text reads only class-level state, so no device is needed."""
    return AstraMouth._clean_text(AstraMouth, s)


# ------------------------------------------------ nothing piper says survives
LIVE = [
    "*\n*Why might someone call that wrong?* And why would you,",
    "*How does it feel?* *What's your strategy for making it true?",
    "**The Test**: If a person asks,",
    "# Heading here",
    "1. **Bold item** and *stress*",
]


@pytest.mark.parametrize("said", LIVE)
def test_no_marker_piper_voices_reaches_the_voice(said):
    assert not re.search(r"[*#~]", clean(said)), said


def test_the_two_clauses_from_the_live_log():
    assert clean("*\n*Why might someone call that wrong?* And why would you,") \
        == "And why would you,"
    assert clean("*How does it feel?* *What's your strategy for making it true?") \
        == "What's your strategy for making it true?"


def test_the_paired_eraser_still_erases_stage_directions():
    """The vocal cues and the paired rule run BEFORE the new line, so they
    are untouched. This is the regression guard."""
    assert clean("*laughs* that is good") == "Haha! that is good"
    assert clean("*she softens her voice* I hear you.") == "I hear you."
    assert clean("[[TONE: soft]] hello there") == "hello there"


def test_the_silent_markers_are_left_alone():
    """Measured with her piper: backtick, pipe, underscore and --- render
    identical to silence, so stripping them would change her speech for no
    audible gain."""
    assert "---" in clean("--- hello")
    assert "`" in clean("use the `speak` call")
    assert "_" in clean("snake_case matters")


def test_plain_speech_is_untouched():
    for said in ("Hello there.", "I am warm, restless in good ways.",
                 "Yes. Always."):
        assert clean(said) == said


def test_nothing_raises_on_the_shapes_that_come_off_a_stream():
    for said in ("", "*", "**", "***", "#", "~~~", "*unclosed",
                 "a * b * c * d"):
        assert isinstance(clean(said), str)


# --------------------------------------------------- one model, many threads
def test_encode_is_serialised_on_the_lock_probe_already_holds():
    src = io.open(mouth_mod.__file__.replace("mouth.py", "embedder.py"),
                  encoding="utf-8").read()
    seg = src[src.index('if self._mode == "local":'):][:1200]
    assert "with self._lock:" in seg
    assert seg.index("with self._lock:") < seg.index("self._local_model.encode(")


def test_the_lock_cannot_deadlock_on_itself():
    """threading.Lock is not re-entrant, so the ONE caller of _probe must
    not already hold it. _probe is called at embed() line ~147, outside and
    before the new `with`, and releases on the way out; _try_load_local
    touches neither embed() nor the lock."""
    src = io.open(mouth_mod.__file__.replace("mouth.py", "embedder.py"),
                  encoding="utf-8").read()
    assert src.count("self._probe(") == 1, "one caller, or re-check this"
    body = src[src.index("def _try_load_local"):]
    body = body[:body.index("\n    def ", 10)]
    assert "self._lock" not in body and "self.embed(" not in body, (
        "a re-entrancy path would hang her at boot")
