# -*- coding: utf-8 -*-
"""The spike's rails, added after the three reviews of 2026-10-05 (the spike is the one part that runs live):

  - a run that only ever received PLAINTEXT frames is INCONCLUSIVE, not a pass (it never proved DAVE)
  - --seconds is capped (the recorder keeps every speaker in RAM), and a low-RAM run is cut short and says so
  - a channel named 'general' is refused; a public or crowded channel is a visible warning
  - --out inside a git work tree is refused, and the default is outside every tree
  - she waits for the E2EE session instead of giving it one look at --speak-at
  - a receiver that died while the voice client still says 'connected' is reported when it happens
  - the gateway error line carries type and message, never a repr that could hold a request header
  - SPIKE_RUNBOOK.txt (what Jasper reads) names only options and exit codes the code really has
"""
import asyncio
import json
import os
import re
import types

import discord
import pytest

import astra_voice.spike.dave_receive_spike as spike
from astra_voice.tests.test_spike import (  # noqa: F401  (world is a fixture)
    SENTINEL_TOKEN, FakeMember, run, stats, world)


# ------------------------------------------------------------------ the verdict needs DAVE to have been exercised

def plain_only_stats():
    s = stats()
    s["guard"]["post_warmup"] = {"ok": 0, "plain": 400, "fail": 0, "not_ready": 0, "decode_fail": 0}
    s["guard"]["voiced_success_rate"] = 1.0
    s["dave_protocol_version"] = 1
    return s


def test_a_call_that_stayed_in_the_plaintext_phase_is_inconclusive_not_a_pass():
    overall, rows = spike.verdict(plain_only_stats())
    assert overall == "INCONCLUSIVE"
    dave = [r for r in rows if r[0].startswith("davey decrypted")][0]
    assert dave[1] == "INCONCLUSIVE" and "not proven" in dave[2] and "plain 400" in dave[2]
    # the old rows alone would have said PASS: that is exactly the gap this row closes
    assert [r for r in rows if r[0].startswith("voiced frames")][0][1] == "PASS"


def test_enough_davey_frames_pass_the_dave_row():
    overall, rows = spike.verdict(stats())
    assert overall == "PASS"
    assert [r for r in rows if r[0].startswith("davey decrypted")][0][1] == "PASS"


def test_exactly_the_minimum_counts_and_one_less_does_not():
    s = stats()
    s["guard"]["post_warmup"]["ok"] = spike.MIN_DAVE_FRAMES
    assert spike.verdict(s)[0] == "PASS"
    s["guard"]["post_warmup"]["ok"] = spike.MIN_DAVE_FRAMES - 1
    assert spike.verdict(s)[0] == "INCONCLUSIVE"


# ------------------------------------------------------------------ limits and refusals before any connection

def test_seconds_are_capped_at_the_soak_length():
    ok = spike.parse_args(["--channel", "x", "--seconds", str(int(spike.MAX_SECONDS))])
    assert spike.preconditions(ok, free_gb=2, token_present=True, lock_free=True) == []
    over = spike.parse_args(["--channel", "x", "--seconds", str(int(spike.MAX_SECONDS) + 1)])
    bad = spike.preconditions(over, free_gb=2, token_present=True, lock_free=True)
    assert len(bad) == 1 and "--seconds" in bad[0]


def test_in_git_tree_finds_a_dot_git_in_any_parent(tmp_path):
    (tmp_path / "repo" / ".git").mkdir(parents=True)
    (tmp_path / "repo" / "deep" / "er").mkdir(parents=True)
    (tmp_path / "plain").mkdir()
    assert spike.in_git_tree(str(tmp_path / "repo" / "deep" / "er" / "run1")) is True
    assert spike.in_git_tree(str(tmp_path / "plain" / "run1")) is False
    # a git WORKTREE has a .git FILE, not a folder
    (tmp_path / "wt").mkdir()
    (tmp_path / "wt" / ".git").write_text("gitdir: elsewhere\n")
    assert spike.in_git_tree(str(tmp_path / "wt" / "x")) is True


def test_an_out_folder_inside_a_git_tree_is_refused_but_checking_is_not():
    a = spike.parse_args(["--channel", "x", "--out", "somewhere"])
    bad = spike.preconditions(a, free_gb=2, token_present=True, lock_free=True, out_in_git=True)
    assert len(bad) == 1 and "git work tree" in bad[0]
    c = spike.parse_args(["--check"])
    assert spike.preconditions(c, free_gb=2, token_present=True, lock_free=True, out_in_git=True) == []


def test_the_default_out_folder_is_under_the_fixed_root_not_the_cwd():
    a = spike.parse_args(["--channel", "x"])
    assert a.out.startswith(spike.DEFAULT_OUT_ROOT) and not a.out.startswith(os.getcwd() + os.sep + "spike_out")
    assert not spike.in_git_tree(spike.DEFAULT_OUT_ROOT)   # on the owner's machine C:\Astra has no .git


def test_main_refuses_an_out_folder_inside_a_git_tree_without_connecting(monkeypatch, capsys, tmp_path):
    import psutil
    (tmp_path / "repo" / ".git").mkdir(parents=True)
    monkeypatch.setattr(spike, "LOCK_PATH", str(tmp_path / "l.lock"))
    monkeypatch.setenv(spike.TOKEN_ENV, SENTINEL_TOKEN)
    monkeypatch.setattr(psutil, "virtual_memory", lambda: types.SimpleNamespace(available=4e9))

    async def never(args, token):
        raise AssertionError("must not connect")

    monkeypatch.setattr(spike, "run", never)
    assert spike.main(["--channel", "x", "--out", str(tmp_path / "repo" / "out")]) == 2
    out = capsys.readouterr().out
    assert "git work tree" in out and SENTINEL_TOKEN not in out


# ------------------------------------------------------------------ the channel

def test_a_channel_named_general_is_refused_without_joining(world, capsys):
    world.chan.name = "General"
    code = run(world, "--channel", "General", "--seconds", "20")
    out = capsys.readouterr().out
    assert code == 5 and "public room" in out and not world.vc.disconnected and world.closed
    assert not hasattr(world.chan, "connected_with")           # never connected


def test_allow_public_lets_general_through(world):
    world.chan.name = "General"
    world.talk()
    code = run(world, "--channel", "General", "--seconds", "30", "--allow-public")
    assert code == 0 and world.chan.connected_with[0] == "VoiceRecvClient"


def test_a_public_or_crowded_channel_is_a_visible_note_not_a_refusal(world, capsys):
    perms = types.SimpleNamespace(connect=True, speak=True, view_channel=True)
    world.chan._perms = perms
    world.chan.guild.default_role = object()
    world.chan.members = [FakeMember(False), FakeMember(False), FakeMember(True)]
    world.talk()
    code = run(world, "--seconds", "30")
    out = capsys.readouterr().out
    assert code == 0
    assert "visible to @everyone" in out and "2 people are in #astra-voice-test" in out


def test_a_private_empty_channel_prints_no_note(world, capsys):
    world.talk()
    run(world, "--seconds", "12", "--no-speak")
    assert "NOTE:" not in capsys.readouterr().out


def test_the_privacy_note_never_raises_on_a_half_cached_guild():
    class Broken:
        name = "x"

        def permissions_for(self, who):
            raise RuntimeError("no cache")

        @property
        def members(self):
            raise RuntimeError("no cache")

        guild = types.SimpleNamespace()
    assert spike.channel_privacy_note(Broken()) == ""


# ------------------------------------------------------------------ she waits for the handshake

def test_a_slow_handshake_makes_her_speak_late_not_never(world, capsys):
    world.vc._connection.can_encrypt = False
    world.talk(until=38.0)                                    # he keeps talking until the end of the 40 s run
    inner = world.clock.on_tick

    def on_tick(now):
        inner(now)
        if now > 5000.0 + 14.0:                               # the MLS welcome arrives 4 s after --speak-at
            world.vc._connection.can_encrypt = True

    world.clock.on_tick = on_tick
    code = run(world, "--seconds", "40")
    out = capsys.readouterr().out
    s = json.load(open(os.path.join(world.out, "stats.json")))
    assert code == 0, out
    assert s["spoke"]["can_encrypt_before"] is True and s["spoke"]["played"] is True and len(world.vc.played) == 1
    assert "waiting for the E2EE session" in out and out.count("she is speaking now") == 1


def test_she_never_speaks_into_an_unready_session_even_after_waiting(world):
    world.vc._connection.can_encrypt = False
    world.talk()
    run(world, "--seconds", "40")
    s = json.load(open(os.path.join(world.out, "stats.json")))
    assert world.vc.played == [] and s["spoke"]["can_encrypt_before"] is False and "stayed silent" in s["spoke"]["note"]


def test_the_wait_ends_before_the_run_does_even_for_a_short_run(world):
    world.vc._connection.can_encrypt = False
    world.talk(until=15.0)
    run(world, "--seconds", "20")                             # speak-at 10, deadline 15: the note must exist
    s = json.load(open(os.path.join(world.out, "stats.json")))
    assert "stayed silent" in s["spoke"]["note"]


# ------------------------------------------------------------------ RAM and a dead receiver

def test_a_low_ram_run_is_cut_short_says_so_and_still_leaves_and_writes(world, monkeypatch, capsys):
    world.talk()
    monkeypatch.setattr(spike, "_FREE_GB", lambda: 0.3)
    code = run(world, "--seconds", "60", "--no-speak")
    out = capsys.readouterr().out
    s = json.load(open(os.path.join(world.out, "stats.json")))
    assert code == 4 and "ABORTING" in out and s["aborted"].startswith("low_ram")
    assert s["elapsed_s"] < 8 and world.vc.disconnected and world.vc.stopped_listening and world.closed
    assert os.path.exists(os.path.join(world.out, "user_42.wav"))        # what was recorded is kept
    assert "ABORTED" in out


def test_ram_that_cannot_be_read_does_not_abort(world, monkeypatch):
    world.talk()
    monkeypatch.setattr(spike, "_FREE_GB", lambda: None)
    assert run(world, "--seconds", "30") == 0


def test_enough_ram_does_not_abort(world, monkeypatch):
    world.talk()
    monkeypatch.setattr(spike, "_FREE_GB", lambda: 2.0)
    assert run(world, "--seconds", "30") == 0


def test_a_receiver_that_dies_while_connected_is_reported_when_it_happens(world, capsys):
    world.talk()
    inner = world.clock.on_tick

    def on_tick(now):
        inner(now)
        if now > 5000.0 + 8:
            world.vc._reader._liveness = lambda: "discord.py voice websocket poller task has ended"

    world.clock.on_tick = on_tick
    code = run(world, "--seconds", "30", "--no-speak")
    out = capsys.readouterr().out
    s = json.load(open(os.path.join(world.out, "stats.json")))
    assert "RECEIVER DEAD" in out and "poller task has ended" in out and out.count("RECEIVER DEAD") == 1
    assert 8 <= s["receiver_died_at_s"] <= 9.5 and "poller" in s["receiver_died_why"]
    assert code == 1 and s["receiver_alive_at_end"] is False                 # and it is a failed check


# ------------------------------------------------------------------ the audio source and the error line

def test_once_source_is_a_real_audio_source_with_exact_frames():
    src = spike.once_source(b"\x01\x00" * 1920 * 3)
    assert isinstance(src, discord.AudioSource) and src.is_opus() is False
    frames = []
    while True:
        f = src.read()
        if not f:
            break
        frames.append(f)
    assert len(frames) == 3 and all(len(f) == 3840 for f in frames)


class _HeaderCarrier(Exception):
    """Like aiohttp's ClientResponseError: __str__ is harmless, __repr__ carries the request headers."""

    def __str__(self):
        return "401 Unauthorized"

    def __repr__(self):
        return "HeaderCarrier(headers={'Authorization': 'Bot %s'})" % SENTINEL_TOKEN


def test_a_gateway_failure_prints_type_and_message_never_the_repr(world, capsys):
    world.connect_error = _HeaderCarrier()
    code = run(world, "--seconds", "20")
    out = capsys.readouterr().out
    assert code == 5 and "_HeaderCarrier: 401 Unauthorized" in out
    assert SENTINEL_TOKEN not in out and "Authorization" not in out


# ------------------------------------------------------------------ the runbook says what the code does

RUNBOOK = os.path.join(os.path.dirname(spike.__file__), "SPIKE_RUNBOOK.txt")


def _runbook() -> str:
    with open(RUNBOOK, "r", encoding="ascii") as fh:
        return fh.read()


def test_the_runbook_is_ascii_and_names_only_options_the_parser_has():
    text = _runbook()
    assert all(ord(c) < 128 for c in text)
    holder = set(spike.build_parser()._option_string_actions)
    mentioned = set(re.findall(r"(?<![\w-])(--[a-z][a-z-]+)", text))
    unknown = sorted(m for m in mentioned if m not in holder)
    assert unknown == [], "the runbook names options the spike does not have: %s" % unknown
    # and it names every option an operator needs to know about
    for needed in ("--channel", "--seconds", "--out", "--check", "--no-speak", "--allow-public", "--stop-file"):
        assert needed in mentioned, needed


def test_the_runbook_exit_codes_match_the_code():
    text = _runbook()
    for code, word in ((0, "every automatic check"), (1, "one failed"), (2, "refused"), (3, "lock"),
                       (4, "hard timeout"), (5, "could not join"), (6, "not enough speech")):
        assert re.search(r"\b%d\b[^\n]*%s" % (code, word), text), (code, word)


def test_the_runbook_names_the_real_default_out_root_and_the_real_caps():
    text = _runbook()
    assert spike.DEFAULT_OUT_ROOT in text
    assert str(int(spike.MAX_SECONDS)) in text and "%.1f" % spike.ABORT_FREE_RAM_GB in text
    assert str(spike.PERMISSIONS) in text and spike.SENTENCE in text


def test_the_runbook_reads_only_stats_fields_that_exist(world):
    world.talk()
    assert run(world, "--seconds", "30") == 0
    s = json.load(open(os.path.join(world.out, "stats.json")))
    text = _runbook()
    sec = text[text.index("5. HOW TO READ stats.json"):text.index("6. IF IT DOES NOT PASS")]
    for name in re.findall(r"guard\.([a-z_0-9]+)", sec):
        assert name in s["guard"], "runbook reads guard.%s, which stats.json does not have" % name
    for name in re.findall(r"spoke\.([a-z_]+)", sec):
        assert name in s["spoke"] or name == "note", name
    user = s["guard"]["users"]["42"]
    for name in ("ok", "silence", "plain", "fail", "unmapped", "not_ready", "decode_fail", "fail_reasons", "plain_sizes"):
        assert name in user, name
    for name in ("dave_protocol_version", "receiver_alive_at_end", "last_voiced_age_s", "audio_seconds",
                 "voiced_frames", "verdict"):
        assert name in s and name in sec, name
    for name in ("max_onset_loss_s", "max_onset_loss_after_warmup_s"):
        assert name in s["guard"] and name in sec
    # keys that exist only when the thing happened must still be spelled as the code spells them
    for name in ("receiver_died_at_s", "receiver_died_why", "aborted", "disconnected_at_s"):
        assert name in sec and ('"%s"' % name) in open(spike.__file__, encoding="utf-8").read(), name


def test_the_runbook_names_the_watchdog_reasons_the_guard_really_raises():
    import inspect
    from astra_voice.recv.dave_guard import DaveGuard
    from astra_voice.recv.reader import AudioReader
    src = inspect.getsource(DaveGuard._tick)
    sec = _runbook()
    sec = sec[sec.index("guard.needs_rejoin / rejoin_reason"):sec.index("spoke.can_encrypt_before / played")]
    for reason in ("decrypt_storm", "transport_crypto_storm", "silent_stop", "udp_silent", "no_delivery", "receiver_dead"):
        assert reason in sec and reason in src, reason
    assert "poller" in inspect.getsource(AudioReader._liveness)


def test_the_runbooks_table_points_at_the_verdict_rows_it_names():
    overall, rows = spike.verdict(stats())
    names = [r[0] for r in rows]
    assert names[0].startswith("voiced frames") and names[1].startswith("davey decrypted")
    assert names[2].startswith("speech-onset") and names[3].startswith("no 10 s window")
    assert names[4].startswith("receiver still delivering") and names[5].startswith("no rejoin")
    assert names[6].startswith("she was encrypted") and [r[1] for r in rows[7:]] == ["MANUAL", "MANUAL"]
    text = _runbook()
    for needle in ("summary row 1;", "summary row 2;", "summary row 3;", "summary row 4;", "summary row 5;", "summary row 7;"):
        assert needle in text, needle


# ------------------------------------------------------------------ the wait for the handshake has a sane deadline

@pytest.mark.parametrize("seconds,speak_at,expected", [(60, 10, 25.0), (20, 10, 14.0), (12, 10, 10.0), (300, 10, 25.0)])
def test_the_speak_deadline_is_fifteen_seconds_after_speak_at_but_never_near_the_end(world, monkeypatch, seconds, speak_at, expected):
    # The E2EE session never becomes ready.  The loop reads can_encrypt on every pass from --speak-at until it
    # gives up, so the time of the LAST read is the deadline (to within one 0.25 s pass).
    reads = []
    cls = type(world.vc._connection)

    def get(self):
        reads.append(world.clock.t - 5000.0)
        return False

    monkeypatch.setattr(cls, "can_encrypt", property(get, lambda self, v: None), raising=False)
    world.talk(until=seconds - 1.0)
    run(world, "--seconds", str(seconds), "--speak-at", str(speak_at))
    stats_json = json.load(open(os.path.join(world.out, "stats.json")))
    assert "stayed silent" in stats_json["spoke"]["note"] and world.vc.played == []
    assert reads and min(reads) >= speak_at - 0.01                      # never asked before --speak-at
    assert expected - 0.01 <= max(reads) <= expected + 0.26, (expected, max(reads))
    assert max(reads) <= max(seconds - 5.0, speak_at)                   # and never so late that no sentence could fit


# ------------------------------------------------------------------ Ctrl+C and the priority switch

def test_cancelling_a_run_mid_loop_still_leaves_the_channel_and_writes_stats(world):
    world.talk()
    args = world.args("--seconds", "60", "--no-speak")

    async def go():
        t = asyncio.ensure_future(spike.run(args, SENTINEL_TOKEN))
        for _ in range(40):
            await asyncio.sleep(0)
        assert world.vc.sink is not None and not t.done()          # it is inside the loop
        t.cancel()                                                 # what Ctrl+C does to the main task
        with pytest.raises(asyncio.CancelledError):
            await t

    asyncio.run(go())
    assert world.vc.stopped_listening and world.vc.disconnected and world.closed
    assert os.path.exists(os.path.join(world.out, "stats.json"))


def test_raise_priority_asks_psutil_for_above_normal_and_never_raises(monkeypatch):
    import psutil
    calls = []

    class P:
        def nice(self, flag):
            calls.append(flag)

    monkeypatch.setattr(psutil, "Process", lambda: P())
    monkeypatch.setattr(psutil, "ABOVE_NORMAL_PRIORITY_CLASS", 32768, raising=False)
    assert "above normal" in spike.raise_priority() and calls == [32768]

    class Denied:
        def nice(self, flag):
            raise PermissionError("no")

    monkeypatch.setattr(psutil, "Process", lambda: Denied())
    assert "could not" in spike.raise_priority()
    monkeypatch.delattr(psutil, "ABOVE_NORMAL_PRIORITY_CLASS", raising=False)
    assert "not available" in spike.raise_priority()


def test_main_raises_the_priority_only_when_asked(monkeypatch, capsys, tmp_path):
    import psutil
    monkeypatch.setattr(spike, "LOCK_PATH", str(tmp_path / "l.lock"))
    monkeypatch.setattr(spike, "in_git_tree", lambda p: False)
    monkeypatch.setenv(spike.TOKEN_ENV, SENTINEL_TOKEN)
    monkeypatch.setattr(psutil, "virtual_memory", lambda: types.SimpleNamespace(available=4e9))
    monkeypatch.setattr(spike, "run", lambda a, t: asyncio.sleep(0, result=0))
    called = []
    monkeypatch.setattr(spike, "raise_priority", lambda: called.append(1) or "priority raised")
    assert spike.main(["--channel", "x", "--out", str(tmp_path / "o")]) == 0 and called == []
    assert spike.main(["--channel", "x", "--out", str(tmp_path / "o"), "--above-normal"]) == 0 and called == [1]
    assert "priority raised" in capsys.readouterr().out
