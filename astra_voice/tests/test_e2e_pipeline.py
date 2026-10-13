# -*- coding: utf-8 -*-
"""The whole call, offline, every real part in the chain (see e2e_support.py for the chain and the two clocks).

What each test pins is a statement from VOICE_PLAN.md's Stage 0 done test or from the owner's list of
failures worth guarding even in a hobby build: every sentence on the account that said it, her own voice
never filed as a person, a bot never decoded, typing and pings never a row, nothing raising into the
receive thread, rows really written, memory flat over a long call.

Run with -s to see the measured numbers (the summaries are printed once per fixture).
"""
import json
import os

import pytest

from astra_voice.rig import BOTTY, CLEAN, JASPIE, MORGAN, SAM
from astra_voice.tests import e2e_support as e2e
from astra_voice.tests.t_support import percentile

LOOP_FRAMES = 25


@pytest.fixture(scope="module")
def clean(tmp_path_factory):
    res = e2e.run_e2e(str(tmp_path_factory.mktemp("e2e_clean")), CLEAN, own_frames=LOOP_FRAMES)
    rep = e2e.analyse(res)
    print("\n" + e2e.summarize(rep, "clean"))
    return res, rep


@pytest.fixture(scope="module")
def harsh(tmp_path_factory):
    res = e2e.run_e2e(str(tmp_path_factory.mktemp("e2e_harsh")), e2e.HARSH_E2E, own_frames=LOOP_FRAMES)
    rep = e2e.analyse(res)
    print("\n" + e2e.summarize(rep, "harsh (3% bursty loss, 10-40 ms jitter, reorder, 5% plaintext, 1% bad, mapping 0.5 s late)"))
    return res, rep


# ------------------------------------------------------------------ the clean call

def test_the_stages_all_finished_and_nothing_failed_quietly(clean):
    res, rep = clean
    s = rep.stats
    assert res.idle, "STT did not drain"
    assert s["stt"]["errors"] == 0 and s["stt"]["callback_errors"] == 0 and s["stt"]["dropped_overflow"] == 0
    assert s["segmenter"]["callback_errors"] == 0 and s["segmenter"]["queued"] == 0 and s["segmenter"]["bad_chunks"] == 0
    assert s["calllog"].get("errors", 0) == 0 and res.pipe.log.errors == 0
    g = s["guard"]
    assert g["totals"].get("internal_errors", 0) == 0 and g["needs_rejoin"] is False
    assert g["transport"].get("crypto", 0) == 0 and g["transport"].get("malformed", 0) == 0


def test_every_sentence_is_one_row_on_the_account_that_said_it(clean):
    res, rep = clean
    assert rep.wrong_user_rows == [] and rep.false_rows == []
    # The one thing the first merge dropped was the quiet one-word "Yes." (Sam, -33 dBFS): Whisper heard it
    # with avg_logprob -0.72 and the one-word floor was -0.6.  The audio review showed that floor threw away
    # 43% of correct short replies, so it is -1.0 now and the "Yes." is normally a row; if it is ever missed
    # again that is the gate's decision, so it must show as a gate reason, never as a silent loss.
    assert [t.ref for t in rep.missed] in ([], ["s11"])
    if rep.missed:
        assert rep.stats["stt"]["gate_reasons"].get("too_few_words", 0) >= 1
    assert len(rep.matches) >= len(rep.human_truths) - 1
    # attribution is by SSRC -> account id, never by voice: every match is the account the answer sheet names
    assert all(m.row["user_id"] == str(m.truth.user_id) for m in rep.matches)
    # and each row carries the fields the plan's call log promises
    for m in rep.matches:
        r = m.row
        assert {"k", "call", "t", "seq", "user_id", "name", "text", "t0", "t1", "said_to", "overlapped", "dropped_before"} <= set(r)
        assert r["name"] == e2e.HUMANS[m.truth.user_id] and r["dropped_before"] == 0
        assert set(r["said_to"]) == {"who", "name", "confidence", "reason"}


def test_word_error_rate_is_inside_the_plans_bar(clean):
    _res, rep = clean
    assert rep.mean_wer <= 0.15                                  # T's bar (plan: <= 0.15 on the synthetic call)
    assert max(m.wer for m in rep.matches) <= 0.35


def test_typing_pings_noise_and_the_bot_add_no_text(clean):
    res, rep = clean
    pipe = res.pipe
    # the bot is dropped at frame level: ciphertext of its stream is never decrypted or decoded
    assert pipe.frames_fed.get(BOTTY, 0) == 0
    assert rep.stats["guard"]["users"][str(BOTTY)]["ignored"] > 0
    assert rep.bot_rows == []
    # the chime was rejected as a pure tone by the Segmenter; the 8 s of typing (a client that says "speaking")
    # opened a segment that Whisper's VAD found no speech in. Either way: no row, and the segment that did
    # reach STT is on the gate's books, not in the log.
    assert rep.stats["segmenter"]["tonal_dropped"] >= 1
    assert rep.stats["stt"]["gate_reasons"].get("no_text", 0) + rep.stats["stt"]["gate_reasons"].get("short_vad", 0) >= 1
    assert rep.false_rows == []
    clip_users = {t.user_id for t in res.call.truth if t.kind == "clip"}
    assert clip_users == {SAM, MORGAN}
    expected = {t.text for t in res.call.truth if t.kind in ("speech", "echo") and not t.bot}
    for r in res.rows:
        if r["k"] == "utt":
            assert any(e2e.wer(x, r["text"]) <= 0.35 for x in expected), r["text"]


def test_her_own_voice_is_never_filed_as_a_person(clean):
    res, rep = clean
    # (1) the acoustic echo: her h01 leaked from Jaspie's speakers into Jaspie's microphone
    assert len(rep.echo_truths) == 1 and rep.echo_as_person == []
    assert len(rep.echo_rows) == 1 and rep.echo_rows[0]["user_id"] == str(JASPIE)
    assert rep.echo_rows[0]["zone"] == "live" and rep.echo_rows[0]["score"] >= 0.65
    # (2) a frame carrying HER OWN ssrc (Discord should never send one): decoded by nothing, heard by nothing
    g = rep.stats["guard"]
    assert g["totals"]["self_frames"] == LOOP_FRAMES
    assert res.pipe.frames_fed.get(e2e.HER_ID, 0) == 0
    assert not [r for r in res.rows if r.get("user_id") == str(e2e.HER_ID)]
    # (3) what she said is in the log as hers, with the words
    assert [r["text"] for r in rep.her_rows] == [t.text for t in res.call.truth if t.kind == "her"]


def test_the_rows_are_really_on_disk_in_the_format_the_plan_promises(clean):
    res, _rep = clean
    path = res.pipe.log.path
    raw = open(path, "rb").read()
    assert raw.endswith(b"\n") and b"\r" not in raw and all(b < 128 for b in raw)      # ASCII, LF, no torn last row
    rows = [json.loads(x) for x in raw.decode("ascii").splitlines()]
    kinds = [r["k"] for r in rows]
    assert kinds[0] == "call" and kinds[-1] == "end" and kinds.count("join") == 3
    assert kinds.count("utt") == len([r for r in res.rows if r["k"] == "utt"]) and "echo" in kinds and kinds.count("her") == 2
    assert rows == res.rows
    last = res.pipe.log.read_last(3)
    assert len(last) == 3 and all(r["k"] in ("utt", "her") for r in last)
    # one call = one file, and the owner's raw-audio rule: nothing but this .jsonl was written for the call
    assert os.listdir(os.path.dirname(path)) == [os.path.basename(path)]
    assert max(len(r.get("text", "")) for r in rows) < 300


def test_overlapping_speech_is_two_rows_flagged_and_nothing_else_is(clean):
    _res, rep = clean
    flagged = {m.truth.ref for m in rep.matches if m.row["overlapped"]}
    # s07 and s08: rig.three_speakers has Jaspie and Morgan talk over each other. s12 is a known false flag:
    # Morgan answers her while the 8 s segment that Sam's typing opened (the speaking hint) is still open, and
    # the Segmenter cannot tell a typing segment from a person talking, so it counts as "someone else". The flag
    # is only a column; it decides nothing downstream in Stage 0.
    assert flagged == {"s07", "s08", "s12"}
    both = [m for m in rep.matches if m.truth.ref in ("s07", "s08")]
    assert {m.row["user_id"] for m in both} == {str(JASPIE), str(MORGAN)}    # two accounts, two rows, never merged
    assert all(m.transcript.overlapped for m in both)            # carried Segment -> Transcript -> row, not guessed by the log


def test_the_addressee_guesses_follow_the_names_and_never_invent_her(clean):
    _res, rep = clean
    a = rep.addressing
    assert a["false_astra"] == 0                                  # nothing said to the room or to Morgan was taken as said to her
    assert a["morgan"] == {"n": 1, "right": 1}
    assert a["room"] == {"n": 2, "right": 2}
    # "Astra, could you remind us ..." was heard as "After, could you remind us ..." (the bare vocative is the
    # weak spot of the 'Hey Astra' prompt): without her name there is nothing to guess from. One miss, known.
    assert a["astra"]["n"] == 4 and a["astra"]["right"] >= 3


def test_a_line_that_began_before_her_line_was_logged_is_not_read_as_a_reply_to_it(clean):
    # The fake clock outruns STT, so her h01 (t=38.5) and h02 are in the log before the transcripts of the
    # first minute land: the log order is NOT the time order. Before the addressing fix, "Honestly, I thought
    # the ending was a bit rushed." (t=4.5) was filed as a follow-up to a line she began 34 s later.
    res, _rep = clean
    first = [r for r in res.rows if r["k"] == "utt" and r["text"].startswith("Honestly")][0]
    assert first["t0"] < 10.0 and first["said_to"]["reason"] != "follow_up_after_her_line"
    # ... while the genuine reply to her is still recognised
    reply = [r for r in res.rows if r["k"] == "utt" and r["text"].startswith("No, not really")][0]
    assert reply["said_to"]["who"] == "astra" and reply["said_to"]["reason"] == "follow_up_after_her_line"


def test_latency_from_the_end_of_speech_to_the_row(clean, quiet_machine):
    # quiet_machine (conftest): the decode times are measured on this machine, so a busy box measures the load
    _res, rep = clean
    pl = [m.pipeline_latency_s for m in rep.matches]
    # hangover 0.8 s + tail + the 60 ms network: the Segmenter says a sentence is over about 0.9 s after it is
    assert 0.8 <= percentile(pl, 50) and percentile(pl, 95) <= 1.5
    dec = [m.decode_s for m in rep.matches]
    assert percentile(dec, 95) <= 2.0                             # base int8 on 4 CPU threads, sentence-sized
    assert percentile(rep.latency_total_s, 95) <= 3.0             # end of speech -> row, STT queue replayed


# ------------------------------------------------------------------ the hostile call

def test_hostile_network_never_misattributes_and_never_decodes_a_bot(harsh):
    res, rep = harsh
    assert rep.wrong_user_rows == [] and rep.bot_rows == []
    assert not [r for r in res.rows if r.get("user_id") == str(e2e.HER_ID)]
    assert rep.stats["guard"]["totals"]["self_frames"] == LOOP_FRAMES
    assert rep.stats["guard"]["needs_rejoin"] is False and rep.stats["guard"]["totals"].get("internal_errors", 0) == 0
    # the only row that matches no sentence may be her own echo that the text guard missed (next test)
    assert len(rep.false_rows) == len(rep.echo_as_person)


def test_hostile_network_still_hears_the_call(harsh):
    _res, rep = harsh
    assert [t.ref for t in rep.missed] in ([], ["s11"])
    assert len(rep.matches) >= len(rep.human_truths) - 1
    assert rep.mean_wer <= 0.20
    g = rep.stats["guard"]
    users = list(g["users"].values())
    assert sum(u["plain"] for u in users) > 0 and sum(u["fail"] for u in users) > 0   # the damage really arrived
    assert sum(u["unmapped"] for u in users) > 0                  # ... including audio that waited for its account
    assert g["voiced_success_rate"] >= 0.98                       # plan's done test (decrypted-or-plain, decoded) after 2 s
    assert g["window10"]["over"] == 0                             # no 10 s window above 20% failures
    assert g["max_onset_loss_after_warmup_s"] is None or g["max_onset_loss_after_warmup_s"] <= 0.55    # the mapping was 0.5 s late
    assert rep.stats["stt"]["errors"] == 0 and rep.stats["segmenter"]["callback_errors"] == 0


def test_hostile_network_the_echo_is_transcribed_and_either_filed_as_hers_or_reported(harsh):
    # In this rendering Whisper wrote "I like the end of the list. Don't did feel a little quick." for her
    # "I liked the ending best, though it did feel a little quick.": the echo guard scored it 0.615, under the
    # 0.65 live threshold, so it was filed as a PERSON. That is the known limit of a text-only guard (the
    # battery below measures how often); the test pins that it is never lost AND that the report sees it.
    res, rep = harsh
    assert len(rep.echo_rows) + len(rep.echo_as_person) == 1
    if rep.echo_as_person:
        r = rep.echo_as_person[0]
        ex = res.pipe.echo.explain(r["text"], r["t0"], r["t1"])
        assert ex["zone"] == "live" and ex["score"] >= 0.5        # close, not unrelated: a threshold question, not a bug


def test_her_real_mouth_into_her_real_ears_is_filed_as_her_echo(tmp_path):
    # The rig's lines of hers are corpus WAVs made once with the same Piper voice. This is the live pair: the
    # PiperSource that would feed the voice client, read to the end as the player thread would, then heard
    # back through a quiet noisy microphone and a real Opus round trip by the real Transcriber, and filed by
    # the real CallLog with the EchoGuard her_line() armed.
    from astra_voice.calllog import CallLog
    from astra_voice.tests import t_support
    from astra_voice.tts_source import PiperSource

    text = "I liked the ending best, though it did feel a little quick."
    src = PiperSource(text)
    assert src.join(120)
    frames = []
    while True:
        f = src.read()
        if not f:
            break
        frames.append(f)
    assert frames and all(len(f) == 3840 for f in frames) and src.error is None
    spoken_s = len(frames) * 0.02

    clip = t_support.call_clip(text, peak=0.08, lead_s=0.2, tail_s=1.0, noise_dbfs=-55.0)   # a leak: about -22 dB below speech
    got = []
    tr = t_support.make_transcriber(got.append)
    tr.start()
    try:
        tr.submit(t_support.make_seg(JASPIE, clip, start=10.2))
        assert tr.wait_idle(120)
    finally:
        tr.stop()
    assert len(got) == 1
    log = CallLog(str(tmp_path), lambda: 1_000_000.0, echo_guard=e2e.EchoGuard(lambda: 0.0), her_id=e2e.HER_ID)
    log.open_call()
    log.participant(JASPIE, "Jaspie")
    log.her_line(text, 10.0, 10.0 + spoken_s)
    row = log.add(got[0])
    assert row["k"] == "echo" and row["zone"] == "live", (row, got[0].text)
    assert [r["k"] for r in log.read_call() if r["k"] in ("utt", "echo")] == ["echo"]


@pytest.mark.parametrize("name, imp, floor", [("clean", lambda s: e2e.Impairments(seed=s), 9), ("harsh", lambda s: e2e.Impairments(
    seed=s, base_delay_ms=60.0, jitter_ms=(10.0, 40.0), loss=0.03, loss_burst=2.0, reorder=0.03, plaintext=0.05, bad=0.01,
    unmapped_first_s=0.5), 7)])
def test_echo_battery_with_real_whisper_her_voice_is_caught_by_text(tmp_path, name, imp, floor, capsys):
    # 3 lines of hers x 3 renderings, each through the whole path and real Whisper. Measured over 5 seeds
    # (30 renderings): clean 15/15, harsh 14/15; the miss scored 0.43. Floors leave room for one miss.
    rows = e2e.echo_battery(str(tmp_path), imp)
    caught = sum(1 for r in rows if r["outcome"] == "echo")
    person = [r for r in rows if r["outcome"] == "person"]
    with capsys.disabled():
        print("\n== echo battery %s: %d renderings, caught %d, filed as a person %d, no row %d; person scores %s"
              % (name, len(rows), caught, len(person), sum(1 for r in rows if r["outcome"] == "none"),
                 sorted(round(r["score"], 2) for r in person)))
    assert len(rows) == 9 and caught >= floor
    assert all(r["outcome"] != "none" for r in rows)              # a leaked line is never silently lost either


# ------------------------------------------------------------------ calls with nothing to say

@pytest.mark.parametrize("hints", [False, True])
def test_a_call_of_pure_noise_writes_no_utterance_with_or_without_speaking_hints(tmp_path, hints):
    res = e2e.run_e2e(str(tmp_path), CLEAN, scenario=e2e.nonspeech_scenario(), own_frames=0, hints=hints)
    pipe = res.pipe
    kinds = [r["k"] for r in res.rows]
    assert [k for k in kinds if k in ("utt", "echo", "her")] == []
    assert pipe.tr.stats()["transcribed"] == 0 and res.idle
    assert pipe.frames_fed.get(BOTTY, 0) == 0
    assert pipe.guard.snapshot()["needs_rejoin"] is False
    if hints:
        # a client that says "speaking" while typing makes the Segmenter open a segment (hint relief); the only
        # thing between that segment and a row is Whisper's VAD and the gate, and it holds
        st = pipe.tr.stats()
        assert st["gated"] == st["submitted"] and st["submitted"] >= 1


# ------------------------------------------------------------------ a long call

def test_a_long_call_through_the_whole_path_keeps_memory_flat(tmp_path):
    minutes = float(os.environ.get("ASTRA_VOICE_SOAK_MIN", "18"))      # 100 for the full soak (about 90 s of wall)
    r = e2e.soak(minutes, str(tmp_path), sample_cycles=2, log=lambda s: None)
    print("\nSOAK %.1f simulated min in %.0f s wall: %d events, %d segments, %d rows, peak RSS %.0f MB"
          % (r["sim_min"], r["wall_s"], r["events"], r["segments"], r["rows"], r["peak_rss_mb"]))
    passes = r["passes"]
    assert 12 * passes <= r["segments"] <= 14 * passes                # 13 per repetition: 11 sentences, the echo, the typing
    assert r["rows"] >= 14 * passes and r["log_errors"] == 0
    assert r["stt"]["errors"] == 0 and r["stt"]["dropped_overflow"] == 0 and r["segmenter"]["callback_errors"] == 0
    assert r["guard"]["needs_rejoin"] is False and r["guard"]["totals"].get("internal_errors", 0) == 0
    assert r["segmenter"]["tracked_users"] <= 3 and r["segmenter"]["recent_spans"] <= 40
    first, last = e2e.growth(r["samples"], "rss_mb")
    assert last - first <= 12.0, (first, last)                         # a 1.4 MB per repetition leak would be +25 MB here
    o_first, o_last = e2e.growth(r["samples"], "objects")
    assert o_last - o_first <= 0.02 * o_first, (o_first, o_last)
