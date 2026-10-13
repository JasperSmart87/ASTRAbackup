"""Bounded per-account decoder scheduling with fake Whisper and metadata-only losses."""
import threading

import pytest

from astra_voice.stt import Transcriber
from astra_voice.tests.t_support import FakeWhisper, tone_seg


def blocked(**kw):
    hold = threading.Event()
    model = FakeWhisper(hold=hold)
    got = []
    decoder = Transcriber("base", got.append, model=model, fair_queue=True, **kw)
    decoder.start()
    assert decoder.submit(tone_seg(1))
    assert model.entered.wait(2)
    return decoder, model, got, hold


def finish(decoder, hold):
    hold.set()
    assert decoder.wait_idle(2)
    assert decoder.stop(2)


def test_round_robin_keeps_each_accounts_order_and_prevents_one_speaker_hogging():
    decoder, model, got, hold = blocked()
    try:
        for uid, tag in [(10, .11), (10, .12), (10, .13), (20, .21), (30, .31), (20, .22)]:
            assert decoder.submit(tone_seg(uid, tag=tag))
        finish(decoder, hold)
    finally:
        hold.set()
        decoder.stop(2)
    assert [tr.user_id for tr in got] == [1, 10, 20, 30, 10, 20, 10]
    assert [call["first"] for call in model.calls[1:]] == pytest.approx([.11, .21, .31, .12, .22, .13], abs=.001)
    assert decoder.stats()["queue_policy"] == "per_account_round_robin"


def test_new_account_can_take_excess_capacity_but_never_anothers_first_waiting_segment():
    losses = []
    decoder, model, got, hold = blocked(max_queue=4, on_drop=losses.append)
    try:
        for tag in (.11, .12, .13, .14): assert decoder.submit(tone_seg(10, tag=tag))
        assert decoder.submit(tone_seg(20, tag=.21))
        assert decoder.submit(tone_seg(30, tag=.31))
        assert decoder.submit(tone_seg(40, tag=.41))
        assert decoder.submit(tone_seg(50, tag=.51)) is False
        assert decoder.stats()["queue_len"] == 4
        finish(decoder, hold)
    finally:
        hold.set()
        decoder.stop(2)
    assert [tr.user_id for tr in got] == [1, 10, 20, 30, 40]
    assert model.calls[1]["first"] == pytest.approx(.11, abs=.001)
    assert [loss["user_id"] for loss in losses] == ["10", "10", "10", "50"]
    assert [loss["reason"] for loss in losses] == ["fair_share_replaced"] * 3 + ["queue_full_refused"]
    assert all(set(loss) == {"user_id", "start", "end", "reason"} for loss in losses)
    stats = decoder.stats()
    assert stats["dropped_by_user"] == {"10": 3, "50": 1}
    assert stats["dropped_overflow"] == 4 and stats["rejected_overflow"] == 1
    assert sum(tr.dropped_before for tr in got) == 4


def test_chatty_account_overflow_preserves_others_admitted_audio():
    losses = []
    decoder, _, got, hold = blocked(max_queue=3, on_drop=losses.append)
    try:
        assert decoder.submit(tone_seg(10))
        assert decoder.submit(tone_seg(20))
        assert decoder.submit(tone_seg(10))
        assert decoder.submit(tone_seg(10)) is False
        assert losses[-1]["user_id"] == "10" and losses[-1]["reason"] == "queue_full_refused"
        finish(decoder, hold)
    finally:
        hold.set()
        decoder.stop(2)
    assert [tr.user_id for tr in got] == [1, 10, 20, 10]


def test_loss_callback_can_inspect_stats_and_raising_callback_does_not_kill_decoder():
    seen = []
    decoder, _, got, hold = blocked(max_queue=1)
    def loss(record):
        # If the callback were inside the condition, a consumer could deadlock.
        ready = threading.Event()
        reader = threading.Thread(target=lambda: (seen.append(decoder.stats()), ready.set()))
        reader.start()
        assert ready.wait(1)
        reader.join(1)
        raise ValueError("fixture callback failure")
    decoder._on_drop = loss
    try:
        assert decoder.submit(tone_seg(10))
        assert not decoder.submit(tone_seg(20))
        assert seen and decoder.stats()["drop_callback_errors"] == 1
        finish(decoder, hold)
    finally:
        hold.set()
        decoder.stop(2)
    assert [tr.user_id for tr in got] == [1, 10]


def test_stop_clears_scheduler_and_restart_cannot_resurrect_old_accounts():
    decoder, _, got, hold = blocked(max_queue=3)
    try:
        for uid in (10, 20, 30): assert decoder.submit(tone_seg(uid))
        assert decoder.stop(.01) is False
        assert not decoder._fair_users and decoder.stats()["queue_len"] == 0
        hold.set()
        decoder.start()
        assert decoder.submit(tone_seg(40))
        assert decoder.wait_idle(2)
    finally:
        hold.set()
        decoder.stop(2)
    assert [tr.user_id for tr in got] == [40]
