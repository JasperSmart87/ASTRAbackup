"""Segmenter against the synthetic call: attribution, coverage, boundaries, overlap, damage.

The Stage-0 offline done-test: "a synthetic three-speaker call ... every segment attributed to the
right user id ... no text from the 8 non-speech clips, overlapping speech gives two rows". Everything
here goes through real libopus at 64 kbps and the modelled receive path. (WER needs the STT; that is
builder T's half of the same test and uses the same rig.)
"""
import collections

import numpy as np
import pytest

from astra_voice.rig import (BOTTY, CLEAN, HARSH, JASPIE, MORGAN, SAM, Impairments, Participant, Scenario, render, score,
                             segment_call, three_speakers)


run = segment_call


@pytest.fixture(scope="module")
def clean_call():
    return render(three_speakers(), CLEAN)


@pytest.fixture(scope="module")
def harsh_call():
    return render(three_speakers(), HARSH)


def human_truth(call):
    return [t for t in call.truth if t.kind == "speech" and not t.bot]


# ---------------------------------------------------------------- the clean three-speaker call

def test_clean_call_every_sentence_is_one_segment_on_the_right_account(clean_call):
    segs, seg = run(clean_call, time_mode="arrival")
    s = score(clean_call.truth, segs, offset_s=clean_call.offset_s("arrival"))
    assert len(human_truth(clean_call)) == 10
    assert len(segs) == 10 and len(s.matches) == 10
    assert not s.missed and not s.false_segments and not s.wrong_user and not s.merged and not s.split
    # the sentence-by-sentence attribution, spelled out
    for m in s.matches:
        assert m.segment.user_id == m.truth.user_id
    assert collections.Counter(x.user_id for x in segs) == collections.Counter(t.user_id for t in human_truth(clean_call))
    assert BOTTY not in {x.user_id for x in segs}                         # the bot never reaches the segmenter


def test_clean_call_boundary_errors_in_milliseconds(clean_call):
    segs, _ = run(clean_call, time_mode="arrival")
    s = score(clean_call.truth, segs, offset_s=clean_call.offset_s("arrival"))
    st, en = np.array(s.start_err_ms), np.array(s.end_err_ms)
    # start: the segment begins at the first block above the gate, a little after the faintest sound
    assert 0 <= st.mean() < 50 and np.abs(st).max() < 100, st
    # end: it stops at the last voiced block; soft tails fall under the gate, so it ends slightly early
    assert np.abs(en).mean() < 60 and np.abs(en).max() < 120, en


def test_clean_call_overlap_is_flagged_on_exactly_the_two_overlapping_utterances(clean_call):
    segs, _ = run(clean_call, time_mode="arrival")
    flagged = sorted((x.user_id, round(x.start - clean_call.base_delay_s - 0.02)) for x in segs if x.overlapped)
    truth = {(t.user_id, t.ref): t for t in clean_call.truth}
    assert [u for u, _ in flagged] == [JASPIE, MORGAN]
    jas, mor = truth[(JASPIE, "s08")], truth[(MORGAN, "s07")]
    assert mor.t0 < jas.t1 - 1.0                                          # they really do overlap by over a second
    by = {x.user_id: x for x in segs if x.overlapped}
    assert by[JASPIE].start < by[MORGAN].start < by[JASPIE].end           # two rows, overlapping spans, not merged
    assert sum(1 for x in segs if not x.overlapped) == 8


def test_hints_do_not_change_what_is_heard_only_how_early(clean_call):
    a, _ = run(clean_call, hints=False, time_mode="capture")
    b, _ = run(clean_call, hints=True, time_mode="capture")
    assert [(x.user_id, x.overlapped) for x in a] == [(x.user_id, x.overlapped) for x in b]
    off = clean_call.offset_s("capture")
    sa = score(clean_call.truth, a, offset_s=off)
    sb = score(clean_call.truth, b, offset_s=off)
    assert np.mean(np.abs(sb.start_err_ms)) <= np.mean(np.abs(sa.start_err_ms)) + 1.0
    assert np.mean(np.abs(sb.end_err_ms)) < 40


# ---------------------------------------------------------------- the hostile call

@pytest.mark.parametrize("hints", [False, True])
def test_harsh_call_with_capture_times_loses_nothing_and_misattributes_nothing(harsh_call, hints):
    # loss 3% in bursts, 10-40 ms jitter, reordering, 5% plaintext, 1% undecryptable, an unmapped first
    # second per user, a bot: the guard's job is to hand over clean frames with capture times
    segs, seg = run(harsh_call, hints=hints, time_mode="capture", plaintext="accept", bad="silence")
    s = score(harsh_call.truth, segs, offset_s=harsh_call.offset_s("capture"))
    assert len(s.matches) == 10 and not s.missed and not s.wrong_user and not s.false_segments
    assert np.abs(s.start_err_ms).max() < 150 and np.abs(s.end_err_ms).max() < 250
    assert seg.stats()["callback_errors"] == 0


def test_harsh_call_with_arrival_times_keeps_every_word_even_when_a_hold_is_released_as_a_burst(harsh_call):
    # Without capture times a released hold arrives as a burst: the TIMELINE of that one utterance is
    # compressed (documented: pass capture times) but its audio must be complete and correctly attributed.
    segs, _ = run(harsh_call, time_mode="arrival", plaintext="accept", bad="silence")
    truth = human_truth(harsh_call)
    for uid in (JASPIE, MORGAN, SAM):
        mine = [t for t in truth if t.user_id == uid]
        got = [x for x in segs if x.user_id == uid]
        assert len(got) == len(mine), uid
        heard = sum(len(x.pcm16k) / 16000.0 for x in got)
        said = sum(t.t1 - t.t0 for t in mine)
        assert heard >= 0.9 * said, (uid, heard, said)                    # audio complete (pre-roll and tail make it longer)
    # the later (not held) utterances are still on time
    s = score(harsh_call.truth, segs, offset_s=harsh_call.offset_s("arrival"))
    assert len(s.matches) >= 7


def test_without_a_guard_garbage_frames_become_false_segments_and_with_one_they_do_not():
    sc = Scenario([Participant(1, "u", vad="continuous")], seed=6)
    sc.duration_s = 120.0
    call = render(sc, Impairments(seed=3, bad=0.30), codec=True)
    naive, _ = run(call, time_mode="capture", bad="decode")
    guarded, _ = run(call, time_mode="capture", bad="silence")
    assert len(naive) >= 1                         # random bytes through libopus: loud noise bursts the gate cannot tell from voice
    assert guarded == []


# ---------------------------------------------------------------- echo of her own voice

def echo_scenario():
    people = [Participant(1, "Jaspie", vad="continuous"), Participant(2, "Morgan", gain_db=-4.0, vad="continuous")]
    sc = Scenario(people, seed=8)
    sc.say(2, "s04", 1.0)
    sc.her("h01", 8.0)
    sc.echo("Jaspie", "h01", 8.0, delay_s=0.2, gain_db=-14.0)             # leaks from Jaspie's speakers into her mic
    sc.say(2, "s06", 16.0)
    return sc


def test_her_echo_arrives_as_a_segment_on_the_leaking_account_which_only_the_echo_guard_can_drop():
    call = render(echo_scenario(), CLEAN)
    segs, _ = run(call, time_mode="capture")
    s = score(call.truth, segs, offset_s=call.offset_s("capture"))
    echo = s.by_kind["echo"]
    assert len(echo) == 1 and echo[0].user_id == 1                       # the segmenter cannot know: a person's mic
    assert len(s.matches) == 2 and not s.missed and not s.wrong_user     # Morgan's two sentences are fine
    assert echo[0] in s.false_segments                                    # ... and EchoGuard (builder U) must drop it by text
    own = [x for x in segs if x.user_id == 2]
    assert echo[0].level_dbfs < min(x.level_dbfs for x in own) - 6        # the echo is much quieter than live speech
    # the truth row carries what she said, so an EchoGuard test can compare transcripts
    row = [t for t in call.truth if t.kind == "echo"][0]
    assert row.text == "I liked the ending best, though it did feel a little quick."


# ---------------------------------------------------------------- non-speech in a live call, and the cap

def test_typing_and_a_ping_in_the_middle_of_a_conversation_add_nothing():
    sc = three_speakers()
    sc.clip(SAM, "keyboard_clicks", 40.0)
    sc.clip(MORGAN, "notification_chime", 41.0)
    sc.clip(JASPIE, "mouse_thumps", 42.0)
    sc.duration_s = 54.0
    call = render(sc, CLEAN)
    segs, _ = run(call, time_mode="capture")
    s = score(call.truth, segs, offset_s=call.offset_s("capture"))
    assert len(s.matches) == 10 and not s.false_segments and not s.missed


def test_a_monologue_longer_than_the_cap_is_cut_and_nothing_is_lost():
    sc = Scenario([Participant(1, "Jaspie")], seed=9)
    t_end = sc.say_seq(1, ["s02", "s04", "s07", "s08", "s09"], 1.0, gap_s=0.4)
    sc.duration_s = t_end + 3.0
    said = sum(t.t1 - t.t0 for t in sc.truth)
    assert t_end - 1.0 > 14.0
    call = render(sc, CLEAN)
    segs, _ = run(call, time_mode="capture", hints=True)
    assert len(segs) == 2 and segs[0].clipped and not segs[1].clipped
    assert all(x.pcm_end - x.pcm_start <= 12.0 + 0.021 for x in segs)
    assert sum(x.end - x.start for x in segs) > 0.95 * (t_end - 1.0)         # the whole monologue is covered by the two pieces
    # the cut is in a pause or a word gap, so each half starts and ends on speech, not on a clipped phoneme
    assert segs[1].start >= segs[0].end - 0.001


def test_same_call_twice_gives_identical_segments(clean_call):
    a, _ = run(clean_call, time_mode="arrival")
    b, _ = run(clean_call, time_mode="arrival")
    assert [(x.user_id, round(x.start, 6), round(x.end, 6), x.overlapped, len(x.pcm16k)) for x in a] == \
           [(x.user_id, round(x.start, 6), round(x.end, 6), x.overlapped, len(x.pcm16k)) for x in b]
    assert all(np.array_equal(x.pcm16k, y.pcm16k) for x, y in zip(a, b))
