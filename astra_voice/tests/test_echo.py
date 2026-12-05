"""echo.py: her own voice coming back through somebody's microphone."""
import threading

import pytest

from astra_voice.echo import (EchoGuard, LEAD_S, MUTE_TAIL_S, THR_LATE, THR_LIVE, THR_TAIL, score, tokens)
from astra_voice.tests.echo_corpus import HER_LINES, HUMAN_ORDINARY, HUMAN_PARROTS, LEVELS, echo_cases

LINE = "I liked the ending best, it felt earned."


def guard(**kw):
    clock = {"t": 1000.0}
    g = EchoGuard(clock=lambda: clock["t"], **kw)
    g.clock = clock
    return g


# ------------------------------------------------------------- the basics
def test_defaults_are_the_documented_ones():
    assert MUTE_TAIL_S == 1.5
    assert (THR_LIVE, THR_TAIL, THR_LATE) == (0.65, 0.70, 0.80)
    assert LEAD_S == 0.3


def test_her_exact_line_coming_back_while_she_plays_is_an_echo():
    g = guard()
    g.she_spoke(LINE, 100.0, 104.0)
    assert g.is_echo("I liked the ending best it felt earned", 100.4)
    assert g.is_echo("I liked the ending best it felt earned", 100.4, 105.0)


def test_nothing_said_by_her_means_nothing_is_an_echo():
    assert not guard().is_echo("I liked the ending best it felt earned", 100.0)


def test_unrelated_speech_over_her_line_is_a_person():
    g = guard()
    g.she_spoke(LINE, 100.0, 104.0)
    assert not g.is_echo("sorry can I stop you there", 101.0, 102.0)
    assert not g.is_echo("", 101.0)
    assert not g.is_echo(None, 101.0)


def test_the_mute_tail_is_one_and_a_half_seconds_by_default():
    g = guard()
    g.she_spoke(LINE, 100.0, 104.0)
    cut = "liked the ending best"                           # a fragment: run of 4 -> 4/4 = 1.0
    assert g.explain(cut, 105.4)["zone"] == "tail"
    assert g.explain(cut, 105.6)["zone"] == "late"
    assert g.explain(cut, 104.0 + 6.0)["zone"] == "late"
    assert g.explain(cut, 104.0 + 6.1)["zone"] is None
    assert g.is_echo(cut, 105.4) and g.is_echo(cut, 109.0) and not g.is_echo(cut, 110.5)
    # a middling copy passes in the tail (0.70) and not later (0.80)
    mid = "i liked the ending best uh felt earned wrong"    # runs 5 + 2 of 9 words -> 7/9 = 0.78
    s = score(tokens(mid), tokens(LINE))
    assert THR_TAIL <= s < THR_LATE, s
    assert g.is_echo(mid, 105.0) and not g.is_echo(mid, 106.0)


def test_a_transcript_that_starts_just_before_she_does_still_counts_by_overlap():
    g = guard()
    g.she_spoke(LINE, 100.0, 104.0)
    assert g.explain("liked the ending best", 99.0, 101.0)["zone"] == "live"          # overlaps her line
    assert g.explain("liked the ending best", 99.0, 99.5)["zone"] is None             # ended before she began
    assert g.explain("liked the ending best", 99.8, 99.95)["zone"] == "live"          # inside the 0.3 s lead


def test_a_persons_short_answer_is_not_eaten():
    g = guard()
    g.she_spoke("Yes, I can hear you fine.", 100.0, 102.0)
    for ans in ("yes", "fine", "okay", "you", "I can"):
        assert not g.is_echo(ans, 102.2), ans


def test_her_one_word_lines_are_matched_whole():
    g = guard()
    g.she_spoke("Hmm.", 100.0, 100.6)
    assert g.is_echo("hmm", 100.3)
    g.she_spoke("Hmm, okay.", 110.0, 111.0)
    assert g.is_echo("hmm okay", 110.3)
    assert not g.is_echo("okay", 110.3)


def test_a_segment_that_spans_two_of_her_clauses():
    g = guard()
    g.she_spoke("I liked the ending best.", 100.0, 102.0)
    g.she_spoke("It felt earned.", 102.4, 103.6)
    assert g.is_echo("i liked the ending best it felt earned", 100.3, 103.8)
    assert g.explain("i liked the ending best it felt earned", 100.3, 103.8)["score"] >= 0.9


def test_a_later_line_of_hers_is_judged_against_the_right_line():
    g = guard()
    g.she_spoke("The garden needs more flowers near the door.", 50.0, 53.0)
    g.she_spoke(LINE, 100.0, 104.0)
    ex = g.explain("garden needs more flowers", 101.0)
    assert not ex["echo"]                                   # that was her line, 50 s ago
    assert g.explain("liked the ending best", 101.0)["line"].startswith("I liked")


def test_is_muted_is_time_only():
    g = guard()
    g.she_spoke(LINE, 100.0, 104.0)
    assert g.is_muted(100.0) and g.is_muted(104.0) and g.is_muted(105.4)
    assert not g.is_muted(105.6) and not g.is_muted(99.0)
    assert g.is_muted(99.8)                                  # inside the lead


def test_explain_says_why():
    g = guard()
    g.she_spoke(LINE, 100.0, 104.0)
    ex = g.explain("liked the ending best", 101.0)
    assert ex["echo"] is True and ex["zone"] == "live" and ex["threshold"] == THR_LIVE
    assert ex["score"] >= THR_LIVE and ex["line"] == LINE
    miss = g.explain("what a lovely day it is today", 101.0)
    assert miss["echo"] is False and miss["zone"] == "live" and miss["score"] < THR_LIVE


# ------------------------------------------------------------- inputs and the clock
def test_missing_times_use_the_injected_clock():
    g = guard()
    g.clock["t"] = 500.0
    g.she_spoke(LINE)                                        # t0 = clock, t1 estimated from the word count
    assert g.is_echo("liked the ending best")               # t = clock
    g.clock["t"] = 900.0
    assert not g.is_echo("liked the ending best")


def test_junk_never_raises():
    g = guard()
    for bad in (None, "", "   ", 5, object(), b"x", ["a"]):
        g.she_spoke(bad, 1.0, 2.0)
    g.she_spoke(LINE, "not a time", None)
    g.she_spoke(LINE, 10.0, 5.0)                             # t1 before t0: clamped
    for t in (None, "x", float("nan")):
        g.is_echo(LINE, t)
        g.explain(LINE, t, "y")
        g.is_muted(t)


def test_keep_limit_drops_the_oldest():
    g = guard(keep=2)
    g.she_spoke("alpha bravo charlie delta", 10.0, 12.0)
    g.she_spoke("echo foxtrot golf hotel", 20.0, 22.0)
    g.she_spoke("india juliet kilo lima", 30.0, 32.0)
    assert not g.is_echo("alpha bravo charlie delta", 11.0)
    assert g.is_echo("echo foxtrot golf hotel", 21.0)
    g.clear()
    assert not g.is_echo("echo foxtrot golf hotel", 21.0)


def test_tokens_fold_apostrophes_and_case():
    curly = "DON" + chr(0x2019) + "T"                        # a typed escape would be turned into the character
    assert tokens("Don't you " + curly) == ["dont", "you", "dont"]
    assert tokens("") == [] and tokens(None) == []
    assert score(tokens("dont"), tokens("don't")) == 1.0


def test_thread_safety():
    g = guard()
    stop = []

    def speak():
        for i in range(300):
            g.she_spoke("line number {} of hers goes on".format(i), 100.0 + i, 101.0 + i)

    def listen():
        for i in range(300):
            g.is_echo("number goes on", 100.0 + i)
            if stop:
                return

    ts = [threading.Thread(target=speak), threading.Thread(target=listen), threading.Thread(target=listen)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(timeout=20)
    assert not any(t.is_alive() for t in ts)


# ------------------------------------------------------------- the noise corpus
ZONE_T = {"live": 101.0, "tail": 105.0, "late": 108.5}          # her line plays 100.0 - 104.0


def _detect(level, zone):
    cases = echo_cases(level)
    hit = 0
    for i, txt in cases:
        g = guard()
        g.she_spoke(HER_LINES[i], 100.0, 104.0)
        hit += g.is_echo(txt, ZONE_T[zone], ZONE_T[zone] + 2.0)
    return hit / float(len(cases))


def _false_positives(lines, zone):
    n = bad = 0
    for h in lines:
        for l in HER_LINES:
            g = guard()
            g.she_spoke(l, 100.0, 104.0)
            n += 1
            bad += g.is_echo(h, ZONE_T[zone], ZONE_T[zone] + 1.0)
    return bad, n


def test_corpus_sizes():
    assert len(HER_LINES) == 20 and len(HUMAN_ORDINARY) == 30 and len(HUMAN_PARROTS) == 10
    assert len(echo_cases("light")) == 200


@pytest.mark.parametrize("zone", ["live", "tail", "late"])
def test_ordinary_human_speech_is_never_flagged(zone):
    bad, n = _false_positives(HUMAN_ORDINARY, zone)
    assert (bad, n) == (0, 600)


def test_a_person_repeating_her_words_is_flagged_and_that_is_the_known_limit():
    # text alone cannot tell a parrot from an echo; the time window is the only
    # separation. Inside the window it is flagged; a minute later it is not.
    g = guard()
    g.she_spoke("Thank you, that is kind of you to say.", 100.0, 103.0)
    assert g.is_echo("that is kind of you to say", 101.0)
    assert not g.is_echo("that is kind of you to say", 170.0)


@pytest.mark.parametrize("level,zone,floor", [
    ("light", "live", 0.99), ("medium", "live", 0.93), ("heavy", "live", 0.85),
    ("light", "tail", 0.98), ("medium", "tail", 0.92), ("heavy", "tail", 0.80),
    ("light", "late", 0.95), ("medium", "late", 0.85),
])
def test_noisy_copies_of_her_line_are_caught(level, zone, floor):
    assert _detect(level, zone) >= floor


def test_the_corpus_rates_for_the_report():
    # not an assertion about the future: it prints the table the docstring quotes
    rows = {lvl: {z: _detect(lvl, z) for z in ZONE_T} for lvl in LEVELS}
    for lvl in rows:
        print("echo detection", lvl, {z: round(v, 3) for z, v in rows[lvl].items()})
    assert rows["light"]["live"] >= rows["heavy"]["live"]


def test_module_source_is_ascii_and_lf():
    import astra_voice.echo as m
    with open(m.__file__, "rb") as fh:
        data = fh.read()
    data.decode("ascii")
    assert b"\r" not in data
