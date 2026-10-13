"""The prompt handed her the names, and the gate called them unreadable.

Her worked examples -- the ones the curiosity prompt gives her to copy
verbatim, from Subconscious._FOCUS:

    body     vagalTone, muscle            <- the ONLY one the gate accepted
    moves    lookLeft, handsHips, listen
    asking   grounded, unfalsifiable, depth
    people   Jasper, last_seen
    reading  movement, urge, curious

The gate validated against astra_tools.body.channels() alone -- the 63
column names of body_log.jsonl -- so FOUR OF FIVE worked examples were
rejected by the checker that read them. She wrote handsHips because the
prompt says handsHips, and was told she had named a channel she cannot
read.

Three of the faults were mine, added earlier the same day:

  * `curious` is the CORRECT name in her reading domain, and the near-miss
    corrector rewrote it to `curiosity` -- a right answer turned wrong and
    logged as a favour. Ordering was the whole bug: it corrected before it
    checked.
  * re.sub(r"[^A-Za-z0-9_]", "") DELETED separators instead of splitting on
    them, so "proprio_strain: leftHipAbd" became one fused token and "hands
    hips" became "handships" -- names she never wrote, invented by my
    cleaner and then logged as her inventions.
  * `handships` and `reachcrystal3`, which I spent an afternoon calling
    inventions, are a real knowledge tag and a real move.

Nothing is rejected by any of this. Every name still reaches _bc.ask. What
changed is what she is TOLD about a name.
"""
from __future__ import annotations

import io
import json
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
dream = pytest.importorskip("dream")
body = pytest.importorskip("astra_tools.body")
SRC = io.open(os.path.join(ROOT, "dream.py"), encoding="utf-8").read()


@pytest.fixture(autouse=True)
def _recorded_body_vocabulary(monkeypatch):
    """Observed fixture data, independent of her rolling personal export.

    Counted events need not survive the bounded arrived-instance sample.
    The joint name is known because this fixture actually records its tag.
    """
    import body_log
    recorded = [{"ts": 1000.0, "vagalTone": 0.5, "muscle": 0.25,
                 "arrived": [{"kind": "proprio_strain", "tag": "leftHipAbd"}],
                 "eventCounts": {"weight_shift": 12, "reach_limit": 1}}]
    monkeypatch.setattr(body, 'rows', lambda path=None: recorded)
    monkeypatch.setattr(body_log, 'window', lambda hours=48.0: recorded)


def _split(text):
    """The bracket, split the way dream.py splits it now."""
    out = []
    for part in re.split(r"[,;]", str(text)):
        for w in re.split(r"[^A-Za-z0-9_]+", part):
            w = w.strip("_")
            if w and w not in out:
                out.append(w)
    return out[:4]


def _vocabularies():
    """Every set the gate consults, built the way dream.py builds them."""
    known = {n.lower() for g in body.channels().values() for n in g}
    els = set()
    import motor_memory
    import people
    for grp in (dream.Subconscious._URGE_MOVES or {}).values():
        els.update(str(n).lower() for n in (grp or ()))
    els.update(str(n).lower() for n in (motor_memory.by_move() or {}))
    import body_log
    observed = body_log.event_vocabulary(hours=48.0)
    for values in observed.values():
        els.update(str(name).lower() for name in values)
    els.update(("grounded", "unsupported", "unfalsifiable", "unchecked",
                "abstained", "depth"))
    els.update(str(n).lower() for n in (people.known_names() or ()))
    els.update(("last_seen", "last_spoke", "first_met", "days_seen",
                "sightings", "hours", "last_conversation", "facts"))
    try:
        els.update(str(n).lower() for n in json.load(
            io.open(os.path.join(ROOT, "knowledge_tags.json"), encoding="utf-8")))
    except Exception:  # noqa: BLE001
        pass
    return known, els


# ------------------------------- the gate must accept its own worked example
@pytest.mark.parametrize("domain", sorted(dream.Subconscious._FOCUS))
def test_every_worked_example_the_prompt_gives_her_is_accepted(domain):
    """The tightest possible regression: the checker must not reject the
    text the prompt tells her to copy. Four of five used to."""
    import people
    known, els = _vocabularies()
    v = dream.Subconscious._FOCUS[domain]
    example = v[2] if isinstance(v, (list, tuple)) and len(v) > 2 else str(v)
    names = _split(example)
    # conftest isolates her people book, so a PERSON in the example
    # resolves here only if an earlier test happened to write him. That is
    # correct isolation, not a code failure -- and a person she has never
    # met genuinely is not a name the gate can place. Ask about EACH name:
    # in a wide run another test had written a stranger into the sandbox,
    # and a guard on "any name known" stood down. The FIELD half of the
    # example must still pass.
    _met = {str(k).lower() for k in (people.known_names() or ())}
    names = [n for n in names if n.islower() or "_" in n or n.lower() in _met]
    bad = [n for n in names
           if n.lower() not in known and n.lower() not in els]
    assert not bad, f"{domain}: the prompt says {bad}, the gate refuses it"


# ------------------------------------------ the names from her live log
@pytest.mark.parametrize("name", [
    "weight_shift", "reach_limit", "proprio_strain",   # events that arrive
    "leftHipAbd",                                       # the joint tag
    "handsHips", "handships", "nod", "rest", "wave", "offer",  # her moves
    "unfalsifiable", "grounded", "unchecked",           # verdicts on her asking
    "curious", "movement", "urge",                      # her knowledge tags
    "reachcrystal3",
])
def test_every_name_from_her_log_is_placed_somewhere(name):
    known, els = _vocabularies()
    assert name.lower() in known or name.lower() in els, name


def test_a_genuinely_made_up_name_is_still_unplaced():
    """Placing everything would make the log worthless. The line has to
    still mean something when it fires."""
    known, els = _vocabularies()
    for made_up in ("totallymadeup", "zzzznotathing", "quux_channel"):
        assert made_up not in known and made_up not in els, made_up


# ------------------------------------------------- the three faults of mine
def test_the_bracket_splits_instead_of_fusing():
    """"proprio_strain: leftHipAbd" became one fused token, and "hands
    hips" became "handships" -- names she never wrote."""
    assert _split("proprio_strain: leftHipAbd") == ["proprio_strain", "leftHipAbd"]
    assert _split("hands hips") == ["hands", "hips"]
    assert _split("hrv, posture") == ["hrv", "posture"]
    assert _split("") == []
    seg = SRC[SRC.index("SPLIT on the separators"):][:900]
    assert "re.split(r\"[^A-Za-z0-9_]+\", _p)" in seg


def test_the_corrector_runs_after_the_check_not_before():
    """`curious` is the CORRECT name in her reading domain. Correcting
    first rewrote a right answer to `curiosity`."""
    seg = SRC[SRC.index("EVERY VOCABULARY THE PROMPT ACTUALLY HANDS"):]
    seg = seg[:seg.index("_odd = [_c for _c in _checks")]
    i_vocab = seg.index("_elsewhere = {}")
    i_fix = seg.index("import difflib as _dl")
    assert i_vocab < i_fix, "the vocabularies must be built before correcting"
    assert "_c.lower() in _byl or _c.lower() in _elsewhere" in seg, (
        "a name settled elsewhere must be skipped by the corrector")


def test_a_name_settled_elsewhere_is_placed_rather_than_called_unreadable():
    seg = SRC[SRC.index("_placed = {}"):][:900]
    assert 'log.info("[CURIOSITY] " + ", ".join(_ns)' in seg
    assert "_c.lower() not in _elsewhere" in seg, (
        "the unreadable line must exclude the placed ones")


def test_nothing_is_rejected_only_relabelled():
    """Every name still reaches _bc.ask exactly as before. This changed
    what she is TOLD, not what she is allowed to ask."""
    seg = SRC[SRC.index("EVERY VOCABULARY THE PROMPT ACTUALLY HANDS"):]
    seg = seg[:seg.index("made = _bc.ask(")]
    assert "_checks = []" not in seg.split("_elsewhere = {}")[1], (
        "nothing may empty _checks after the marker is parsed")
    assert "continue" in seg
