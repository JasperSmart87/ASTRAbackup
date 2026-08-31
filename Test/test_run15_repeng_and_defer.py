# -*- coding: utf-8 -*-
"""ADVICE_FOR_GROK_RUN15: RepEng hard-disable, deadline, handoff deferral."""
from __future__ import annotations

import re
from pathlib import Path


def test_repeng_hard_disable_in_steering_and_direct():
    ste = Path("steering_engine.py").read_text(encoding="utf-8")
    dm = Path("direct_model.py").read_text(encoding="utf-8")
    assert "hard-disable" in ste.lower() or "hard-disable" in ste
    assert "_repeng_gen_disabled" in ste
    assert "skip prime+reflect" in ste
    assert "CPU reflection gen" in ste
    assert "ASTRA_REPENG_PROBE" in ste
    assert "_repeng_gen_disabled" in dm
    assert "HARD-DISABLE: gen <1 tok/s" in dm or "gen <1 tok/s" in dm
    assert "profile gen_start" in dm
    assert "profile gen_done" in dm
    assert "max_time" in dm
    assert "_AbsDeadline" in dm


def test_handoff_deferral_wired():
    act = Path("activate.py").read_text(encoding="utf-8")
    dream = Path("dream.py").read_text(encoding="utf-8")
    assert "_deferred_handoff_cmd" in act
    assert "deferred pre-empted command" in act
    assert "DEFERRED COMMAND" in dream
    assert "offered deferred handoff command" in dream


def test_deferred_offer_format():
    """Surface text matches run15 advice shape."""
    dream = Path("dream.py").read_text(encoding="utf-8")
    assert "handoff pre-empted this" in dream
    # dream.py:7237 says '...if I still want it': the banner is addressed
    # to herself, like the rest of her surface copy. The invariant is that
    # the pre-empted command is handed back WITH the offer to re-issue it,
    # so match the offer and leave the pronoun free.
    assert re.search(r"re-issue if \w+ still want it", dream)


def test_static_listcomp_still_ok_run14():
    """Regression: run14 listcomp must still parse."""
    import ast
    body = (
        "from astra_tools.fractals import sierpinski, box_count_dimension; "
        "sizes = (10000, 20000, 40000); "
        "results = [box_count_dimension(sierpinski(n)) for n in sizes]; "
        "print(results)"
    )
    ast.parse(body)
