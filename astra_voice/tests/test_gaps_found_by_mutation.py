# -*- coding: utf-8 -*-
"""Rules the existing tests did not pin (hygiene review: each of these mutants survived its own module's tests).

  sil04  silence frames feeding the failure window  -> a quiet call would flag a decrypt storm and ask for a rejoin
  hold05 the per-SSRC cap on held ciphertext        -> a flood of unmapped frames inside one second is unbounded
  echo11 an internal error in the echo check       -> files a PERSON as her echo (drops a person)
  own03  an unset owner id matching an unset author -> anyone could stop her
  cap05  one failing poll() in the segmenter timer  -> the timer thread dies and segments never close"""
import threading
import time

from astra_voice import echo
from astra_voice.consent import parse_owner_command
from astra_voice.recv.dave_guard import OPUS_SILENCE
from astra_voice.segment import Segmenter
from astra_voice.tests.recv_helpers import FakeRTP, FakeSession
from astra_voice.tests.test_dave_guard import frame, make


def test_a_long_run_of_silence_frames_is_never_a_decrypt_storm():
    g, clk, *_ = make(FakeSession(), mapping={5: 42})
    for i in range(300):                               # 6 s of the client's trailing silence frames
        g.admit(FakeRTP(5, i, OPUS_SILENCE))
        clk.advance(0.02)
    g.tick()
    snap = g.snapshot()
    assert g.needs_rejoin is False and g.rejoin_reason is None
    assert snap["post_warmup"]["fail"] == 0 and snap["users"]["42"]["silence"] == 300


def test_unmapped_frames_are_capped_per_ssrc_even_inside_the_hold_time():
    g, *_ = make(FakeSession())                        # nobody is mapped, the clock does not move
    for i in range(500):
        g.admit(frame(7, i, 42, b"x"))
    assert g.snapshot()["held_now"] <= 80              # GuardConfig.hold_max_frames
    assert g.totals["held_expired"] == 500 - g.snapshot()["held_now"]


def test_an_error_inside_the_echo_check_never_files_a_person_as_her_echo(monkeypatch):
    g = echo.EchoGuard(clock=lambda: 100.0)
    g.she_spoke("I liked the ending best", 100.0, 104.0)
    assert g.is_echo("I liked the ending best", 100.5) is True      # the check works when nothing is wrong
    monkeypatch.setattr(echo, "score", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("bug")))
    assert g.is_echo("I liked the ending best", 100.5) is False     # a bug means 'a person said it'


def test_an_unset_owner_id_never_matches_an_unset_author_id():
    for unset in (None, "", "0", 0, "None", "  "):
        c = parse_owner_command("!voice stop", unset, unset)
        assert c.action == "stop" and c.allowed is False, repr(unset)


def test_one_failing_poll_does_not_kill_the_segmenter_timer_thread():
    seg = Segmenter(lambda s: None)
    calls = []

    def flaky(now=None):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("one bad poll")
        return 0
    seg.poll = flaky
    seg.start(interval_s=0.01)
    try:
        deadline = time.time() + 3.0                   # real time, bounded: a thread cannot be driven by a fake clock
        while len(calls) < 4 and time.time() < deadline:
            time.sleep(0.01)
        assert len(calls) >= 4 and seg._timer.is_alive()
    finally:
        seg.close()
