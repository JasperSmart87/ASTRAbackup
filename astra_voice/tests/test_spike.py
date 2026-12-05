# -*- coding: utf-8 -*-
"""The live spike's argument handling, refusals, verdict and whole run loop, against a fake Discord
and a fake clock (no network, no token, no sleeping on real time)."""
import asyncio
import json
import os
import types
import wave

import discord
import numpy as np
import pytest

import astra_voice.spike.dave_receive_spike as spike
from astra_voice.recv.dave_guard import OPUS_SILENCE
from astra_voice.tests.recv_helpers import FakeRTP, FakeSession, FakeVoiceClient, fake_encrypt

SENTINEL_TOKEN = "SENTINEL.TOKEN.VALUE-0123456789-abcdef"


@pytest.fixture(autouse=True)
def _out_folder_is_not_judged_by_where_pytest_keeps_its_temp_dirs(monkeypatch):
    # main() refuses an --out inside a git work tree (test_spike_safety.py tests that rule); these tests use
    # pytest's tmp_path, which may sit anywhere, so the rule is switched off for them
    monkeypatch.setattr(spike, "in_git_tree", lambda p: False)


# ------------------------------------------------------------------ arguments and refusals

def test_defaults_put_everything_under_one_output_folder():
    a = spike.parse_args(["--channel", "x"])
    assert a.seconds == 60.0 and a.speak_at == 10.0 and a.plaintext == "accept" and not a.no_speak
    assert a.stop_file == os.path.join(a.out, "STOP")


def test_explicit_arguments():
    a = spike.parse_args(["--channel", "123", "--guild", "9", "--seconds", "30", "--out", "o", "--no-speak",
                          "--plaintext", "davey", "--stop-file", "s"])
    assert (a.channel, a.guild, a.seconds, a.out, a.no_speak, a.plaintext, a.stop_file) == ("123", 9, 30.0, "o", True, "davey", "s")


def good(**kw):
    a = spike.parse_args(["--channel", "x", "--seconds", "30"] + kw.pop("argv", []))
    return a, dict(free_gb=2.0, token_present=True, lock_free=True, **kw)


def test_a_good_start_has_no_refusals():
    a, k = good()
    assert spike.preconditions(a, **k) == []


@pytest.mark.parametrize("override,needle", [
    ({"token_present": False}, "ASTRA_DISCORD_TOKEN"),
    ({"free_gb": 0.6}, "RAM"),
    ({"lock_free": False}, "lock"),
])
def test_each_precondition_refuses(override, needle):
    a, k = good()
    k.update(override)
    bad = spike.preconditions(a, **k)
    assert len(bad) == 1 and needle in bad[0]


def test_refuses_without_a_channel_unless_checking():
    a = spike.parse_args([])
    assert any("--channel" in b for b in spike.preconditions(a, free_gb=2, token_present=True, lock_free=True))
    a = spike.parse_args(["--check"])
    assert spike.preconditions(a, free_gb=2, token_present=True, lock_free=True) == []


def test_refuses_nonsense_durations():
    for argv in (["--seconds", "0.5"], ["--seconds", "99999"], ["--seconds", "5", "--speak-at", "9"]):
        a = spike.parse_args(["--channel", "x"] + argv)
        assert spike.preconditions(a, free_gb=2, token_present=True, lock_free=True)


def test_no_speak_allows_any_speak_at():
    a = spike.parse_args(["--channel", "x", "--seconds", "5", "--speak-at", "9", "--no-speak"])
    assert spike.preconditions(a, free_gb=2, token_present=True, lock_free=True) == []


# ------------------------------------------------------------------ channel lookup

class Chan:
    def __init__(self, cid, name):
        self.id, self.name = cid, name


class Guild:
    def __init__(self, gid, chans):
        self.id, self.voice_channels = gid, chans
        self.members = {}

    def get_member(self, uid):
        return self.members.get(uid)


def test_find_voice_channel_by_id_and_by_name():
    g1 = Guild(1, [Chan(10, "General"), Chan(11, "astra-voice-test")])
    g2 = Guild(2, [Chan(20, "General")])
    assert spike.find_voice_channel([g1, g2], "11")[0].name == "astra-voice-test"
    assert spike.find_voice_channel([g1, g2], "ASTRA-VOICE-TEST")[0].id == 11
    ch, why = spike.find_voice_channel([g1, g2], "general")
    assert ch is None and "match" in why
    assert spike.find_voice_channel([g1, g2], "general", guild_id=2)[0].id == 20
    ch, why = spike.find_voice_channel([g1], "nope")
    assert ch is None and "astra-voice-test (11)" in why  # lists what the bot does see


def test_the_kernel_lock_admits_one_holder(tmp_path):
    path = str(tmp_path / "spike.lock")
    a, b = spike.KernelLock(path), spike.KernelLock(path)
    assert a.try_acquire() is True
    assert b.try_acquire() is False
    a.release()
    assert b.try_acquire() is True
    b.release()


# ------------------------------------------------------------------ audio plumbing

def test_decimator_turns_48k_stereo_into_16k_mono_and_keeps_the_tone():
    dec = spike.Decimator()
    t = np.arange(48000) / 48000.0
    mono = (8000 * np.sin(2 * np.pi * 1000 * t)).astype(np.int16)
    stereo = np.repeat(mono[:, None], 2, axis=1)
    out = b"".join(dec.push(stereo[i:i + 960].tobytes()) for i in range(0, 48000, 960))
    y = np.frombuffer(out, dtype=np.int16)
    assert len(y) == 16000  # a second in, a second out
    spec = np.abs(np.fft.rfft(y[2000:] * np.hanning(len(y) - 2000)))
    assert abs(np.argmax(spec) * 16000.0 / (len(y) - 2000) - 1000) < 20
    assert 5000 < np.abs(y[2000:]).max() < 11000  # about unity gain, no ringing explosion at frame edges


def test_recorder_keeps_per_user_audio_and_counts(tmp_path):
    t = [100.0]
    rec = spike.UserRecorder(clock=lambda: t[0])
    voiced = types.SimpleNamespace(pcm=b"\x10\x00" * 1920, substituted=False, silence=False)
    silent = types.SimpleNamespace(pcm=b"\0" * 3840, substituted=False, silence=True)
    sub = types.SimpleNamespace(pcm=b"\0" * 3840, substituted=True, silence=True)
    rec.on_pcm(7, voiced)
    t[0] = 101.0
    rec.on_pcm(7, silent)
    rec.on_pcm(8, sub)
    assert rec.voiced == {7: 1} and rec.substituted == {8: 1} and rec.frames == {7: 2, 8: 1}
    assert rec.last_voiced_t == 100.0
    paths = rec.write_wavs(str(tmp_path))
    with wave.open(paths["7"]) as w:
        assert (w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()) == (1, 2, 16000, 640)


# ------------------------------------------------------------------ the verdict

def stats(rate=0.995, voiced=400, onset=0.1, win=(30, 0, 0.02), alive=True, age=1.0, rejoin=None, spoke=True):
    ok = int(voiced * (rate if rate is not None else 1))
    return {
        "elapsed_s": 60, "channel": "x", "out": "o",
        "guard": {
            "post_warmup": {"ok": ok, "plain": 0, "fail": voiced - ok, "not_ready": 0, "decode_fail": 0},
            "voiced_success_rate": rate if voiced else None,
            "max_onset_loss_after_warmup_s": onset, "max_onset_loss_s": onset,
            "window10": {"evaluated": win[0], "over": win[1], "max_ratio": win[2]},
            "needs_rejoin": bool(rejoin), "rejoin_reason": rejoin, "users": {}, "unmapped_expired_by_ssrc": {},
            "keepalive": {}, "transport": {}, "time_to_first_ok_s": 1.0, "time_to_first_frame_s": 0.9,
        },
        "receiver_alive_at_end": alive, "last_voiced_age_s": age,
        "spoke": {"attempted": True, "can_encrypt_before": spoke, "played": spoke},
    }


def test_a_clean_run_passes_every_automatic_check():
    overall, rows = spike.verdict(stats())
    assert overall == "PASS"
    assert [r[1] for r in rows if r[0].startswith("you heard") or r[0].startswith("user WAV")] == ["MANUAL", "MANUAL"]


@pytest.mark.parametrize("kw,failing", [
    ({"rate": 0.90}, "voiced frames decrypt"),
    ({"onset": 0.9}, "speech-onset"),
    ({"win": (20, 2, 0.35)}, "10 s window"),
    ({"alive": False}, "receiver still delivering"),
    ({"age": 40.0}, "receiver still delivering"),
    ({"rejoin": "decrypt_storm"}, "no rejoin"),
    ({"spoke": False}, "encrypted before"),
])
def test_each_failure_is_reported(kw, failing):
    overall, rows = spike.verdict(stats(**kw))
    assert overall == "FAIL"
    assert [r for r in rows if failing in r[0]][0][1] == "FAIL"


def test_too_little_speech_is_inconclusive_not_a_pass():
    overall, rows = spike.verdict(stats(voiced=20))
    assert overall == "INCONCLUSIVE"


def test_summary_is_one_screen_and_names_the_result():
    overall, rows = spike.verdict(stats())
    text = spike.summary_text(stats(), overall, rows)
    assert "PASS" in text and len(text.splitlines()) < 40


# ------------------------------------------------------------------ the whole run, against a fake Discord

class FakeClock:
    """Time that only moves when the run loop sleeps; `on_tick(now)` is the hook that injects audio."""

    def __init__(self):
        self.t = 5000.0
        self.on_tick = lambda now: None

    def __call__(self):
        return self.t

    async def sleep(self, dt):
        self.t += dt
        self.on_tick(self.t)
        await asyncio.sleep(0)


class FakePerms:
    connect = speak = True


class FakeMember:
    def __init__(self, bot=False):
        self.bot = bot


class FakeChannel:
    def __init__(self, vc, guild, perms=None):
        self.id, self.name, self.guild, self._vc, self._perms = 555, "astra-voice-test", guild, vc, perms or FakePerms()
        guild.voice_channels = [self]
        guild.me = FakeMember(True)

    def permissions_for(self, who):
        return self._perms

    async def connect(self, *, cls, timeout, reconnect):
        self.connected_with = (cls.__name__, timeout, reconnect)
        return self._vc


class FakeVC(FakeVoiceClient):
    def __init__(self):
        super().__init__(bytes(32))
        self.played, self.sources, self.sink, self.guard = [], [], None, None
        self.disconnected = self.stopped_listening = False

    def listen(self, sink, *, after=None, guard=None):
        self.sink, self.guard = sink, guard
        self._reader = types.SimpleNamespace(active=True, _liveness=lambda: None)

    def play(self, source, **kw):
        self.played.append(kw)
        self.sources.append(source)

    def stop_listening(self):
        self.stopped_listening = True

    async def disconnect(self, force=False):
        self.disconnected = True


class World:
    """Everything `run` touches, wired together; `install` patches discord.Client and the helpers."""

    def __init__(self, tmp_path, monkeypatch):
        self.clock = FakeClock()
        self.vc = FakeVC()
        self.vc._connection.dave_session = FakeSession()
        self.guild = FakeGuild2()
        self.chan = FakeChannel(self.vc, self.guild)
        self.client = None
        self.login_error = None
        self.connect_error = None
        self.logged_in = False
        self.closed = False
        self.out = str(tmp_path / "out")
        world = self

        class Client:
            def __init__(self, *, intents):
                world.intents = intents
                world.client = self
                self.guilds = [world.guild]

            async def login(self, token):
                world.logged_in = True
                if world.login_error:
                    raise world.login_error

            async def connect(self, reconnect=True):
                if world.connect_error:
                    raise world.connect_error
                await asyncio.Event().wait()  # the gateway: runs until cancelled

            async def wait_until_ready(self):
                if world.connect_error:
                    await asyncio.Event().wait()  # never ready: the gateway task died
                return True

            async def close(self):
                world.closed = True

        monkeypatch.setattr(discord, "Client", Client)
        monkeypatch.setattr(spike, "_CLOCK", self.clock)
        monkeypatch.setattr(spike, "_SLEEP", self.clock.sleep)
        monkeypatch.setattr(spike, "synth_sentence", lambda text, voice: b"\x01\x00" * 1920 * 10)
        monkeypatch.setenv(spike.TOKEN_ENV, SENTINEL_TOKEN)

    def args(self, *extra):
        return spike.parse_args(["--channel", "astra-voice-test", "--out", self.out] + list(extra))

    def talk(self, ssrc=5, uid=42, rate=1.0, pause=(4.0, 6.0), until=25.0):
        """Install an injector: a guarded stream of frames from `uid`, silent during `pause` and after `until`
        (so the utterances end, as a person's do, and the guard can measure their onsets)."""
        self.vc._ssrc_to_id[ssrc] = uid
        state = {"seq": 0, "t0": None}

        def on_tick(now):
            g = self.vc.guard
            if g is None:
                return
            if state["t0"] is None:
                g._clock = self.clock  # the guard measures with the fake clock too
                g._t0 = self.clock.t
                state["t0"] = self.clock.t
            el = now - state["t0"]
            if el < until and not (pause[0] <= el < pause[1]):
                for _ in range(13):  # 0.25 s of 20 ms frames per tick
                    state["seq"] += 1
                    uid_key = uid if (state["seq"] % 100) < int(100 * rate) else 999  # 999: undecryptable for `uid`
                    for out in g.admit(FakeRTP(ssrc, state["seq"], fake_encrypt(uid_key, b"opus"))):
                        self.vc.sink.write(None, types.SimpleNamespace(
                            pcm=b"\x05\x00" * 1920, user_id=uid, substituted=out.substituted,
                            silence=out.decrypted_data == OPUS_SILENCE))
            g.tick()

        self.clock.on_tick = on_tick


class FakeGuild2(Guild):
    def __init__(self):
        super().__init__(1, [])
        self.members = {42: FakeMember(False), 77: FakeMember(True)}


@pytest.fixture()
def world(tmp_path, monkeypatch):
    return World(tmp_path, monkeypatch)


def run(world, *extra):
    return asyncio.run(spike.run(world.args(*extra), SENTINEL_TOKEN))


def test_a_good_run_listens_speaks_leaves_and_reports(world, capsys):
    world.talk()
    code = run(world, "--seconds", "30")
    out = capsys.readouterr().out
    assert code == 0, out
    assert world.vc.disconnected and world.vc.stopped_listening and world.closed
    assert len(world.vc.played) == 1 and world.vc.played[0] == {"application": "voip", "bitrate": 64}
    src = world.vc.sources[0]
    frames = []
    while True:
        f = src.read()
        if not f:
            break
        frames.append(f)
    assert frames and all(len(f) == 3840 for f in frames) and src.is_opus() is False
    stats_json = json.load(open(os.path.join(world.out, "stats.json")))
    assert stats_json["verdict"]["overall"] == "PASS"
    assert stats_json["guard"]["users"]["42"]["ok"] > 400
    assert stats_json["spoke"]["played"] is True and stats_json["dave_protocol_version"] == 1
    assert os.path.exists(os.path.join(world.out, "user_42.wav"))
    assert "SPEAK NOW" in out and "she is speaking now" in out and "SPEAK AGAIN" in out
    assert world.chan.connected_with == ("VoiceRecvClient", 30.0, True)


def test_the_gateway_client_can_never_read_text(world):
    world.talk()
    run(world, "--seconds", "5", "--no-speak")
    i = world.intents
    assert i.guilds and i.voice_states
    assert not (i.message_content or i.messages or i.guild_messages or i.dm_messages or i.members or i.presences or i.reactions)


def test_the_token_is_never_printed_or_written(world, capsys):
    world.talk()
    run(world, "--seconds", "12")
    seen = capsys.readouterr().out
    assert SENTINEL_TOKEN not in seen
    for name in os.listdir(world.out):
        data = open(os.path.join(world.out, name), "rb").read()
        assert SENTINEL_TOKEN.encode() not in data, name


def test_she_stays_silent_if_the_e2ee_session_is_not_ready(world, capsys):
    world.vc._connection.can_encrypt = False  # discord.py would send her frames in PLAINTEXT
    world.talk()
    code = run(world, "--seconds", "20")
    assert world.vc.played == []
    s = json.load(open(os.path.join(world.out, "stats.json")))
    assert s["spoke"]["can_encrypt_before"] is False and "stayed silent" in s["spoke"]["note"]
    assert code == 1  # that is a failed check of the done test


def test_a_stop_file_ends_the_run_early_and_still_leaves_cleanly(world):
    world.talk()
    a = world.args("--seconds", "60", "--no-speak")
    calls = {"n": 0}
    inner = world.clock.on_tick

    def on_tick(now):
        inner(now)
        calls["n"] += 1
        if calls["n"] == 8:
            open(a.stop_file, "w").close()

    world.clock.on_tick = on_tick
    asyncio.run(spike.run(a, SENTINEL_TOKEN))
    s = json.load(open(os.path.join(world.out, "stats.json")))
    assert s["elapsed_s"] < 5 and world.vc.disconnected and world.closed


def test_a_voice_disconnect_mid_run_is_recorded_and_ends_the_run(world):
    world.talk()
    inner = world.clock.on_tick

    def on_tick(now):
        inner(now)
        if now > 5000.0 + 6:
            world.vc.connected = False

    world.clock.on_tick = on_tick
    run(world, "--seconds", "40", "--no-speak")
    s = json.load(open(os.path.join(world.out, "stats.json")))
    assert 5.5 < s["disconnected_at_s"] < 7.5 and world.closed


def test_no_speech_is_inconclusive(world):
    code = run(world, "--seconds", "20", "--no-speak")
    assert code == 6


def test_a_failing_receiver_fails_the_run(world):
    world.talk(rate=0.5)
    code = run(world, "--seconds", "30", "--no-speak")
    assert code == 1


def test_an_unknown_channel_is_refused_after_login_without_joining(world, capsys):
    world.chan.name = "other"
    code = run(world, "--seconds", "20")
    assert code == 5 and not world.vc.disconnected and world.closed
    assert "no voice channel matches" in capsys.readouterr().out


def test_missing_permissions_are_explained_with_the_integer(world, capsys):
    world.chan._perms = types.SimpleNamespace(connect=True, speak=False)
    code = run(world, "--seconds", "20")
    assert code == 5 and "36703232" in capsys.readouterr().out


def test_a_login_failure_closes_the_client_and_reports(world, capsys):
    world.login_error = discord.LoginFailure("Improper token has been passed.")
    code = run(world, "--seconds", "20")
    assert code == 5 and world.closed
    assert SENTINEL_TOKEN not in capsys.readouterr().out


def test_a_gateway_that_cannot_connect_is_reported_at_once_not_after_a_timeout(world, capsys):
    world.connect_error = OSError("network is unreachable")
    code = run(world, "--seconds", "20")
    assert code == 5 and world.closed and not world.vc.disconnected
    assert "network is unreachable" in capsys.readouterr().out


def test_an_unexpected_error_in_the_loop_still_leaves_voice(world, capsys):
    world.talk()
    inner = world.clock.on_tick

    def on_tick(now):
        inner(now)
        if now > 5000.0 + 3:
            raise RuntimeError("something odd")

    world.clock.on_tick = on_tick
    code = run(world, "--seconds", "40", "--no-speak")
    assert code == 5 and world.vc.disconnected and world.vc.stopped_listening and world.closed
    assert "something odd" in capsys.readouterr().out


def test_api_drift_refuses_to_connect(world, monkeypatch, capsys):
    import astra_voice.recv as recv
    monkeypatch.setattr(recv, "check_private_apis", lambda: {"ok": False, "failed": ["VoiceConnectionState.dave_session"], "versions": {}})
    code = run(world, "--seconds", "20")
    assert code == 2 and not world.logged_in and "drift" in capsys.readouterr().out


def test_a_bot_user_is_not_recorded(world):
    world.talk(uid=77)  # the guild says member 77 is a bot
    run(world, "--seconds", "12", "--no-speak")
    s = json.load(open(os.path.join(world.out, "stats.json")))
    assert s["guard"]["users"]["77"]["ignored"] > 0 and s["guard"]["users"]["77"]["ok"] == 0


# ------------------------------------------------------------------ main(): refusals before any connection

def test_main_refuses_below_the_ram_floor_without_connecting(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(spike, "LOCK_PATH", str(tmp_path / "l.lock"))
    monkeypatch.setenv(spike.TOKEN_ENV, SENTINEL_TOKEN)
    import psutil
    monkeypatch.setattr(psutil, "virtual_memory", lambda: types.SimpleNamespace(available=0.4e9))

    async def never(args, token):
        raise AssertionError("must not connect")

    monkeypatch.setattr(spike, "run", never)
    assert spike.main(["--channel", "x", "--out", str(tmp_path / "o")]) == 2
    out = capsys.readouterr().out
    assert "RAM" in out and SENTINEL_TOKEN not in out


def test_main_refuses_while_another_spike_holds_the_lock(monkeypatch, capsys, tmp_path):
    path = str(tmp_path / "l.lock")
    monkeypatch.setattr(spike, "LOCK_PATH", path)
    monkeypatch.setenv(spike.TOKEN_ENV, SENTINEL_TOKEN)
    import psutil
    monkeypatch.setattr(psutil, "virtual_memory", lambda: types.SimpleNamespace(available=4e9))

    async def never(args, token):
        raise AssertionError("must not connect")

    monkeypatch.setattr(spike, "run", never)
    holder = spike.KernelLock()
    assert holder.try_acquire()
    try:
        assert spike.main(["--channel", "x", "--out", str(tmp_path / "o")]) == 3
    finally:
        holder.release()
    assert "lock" in capsys.readouterr().out
    # and once the holder is gone the same call is no longer refused for the lock
    monkeypatch.setattr(spike, "run", lambda a, t: asyncio.sleep(0, result=0))
    assert spike.main(["--channel", "x", "--out", str(tmp_path / "o")]) == 0


def test_main_check_prints_state_and_never_the_token(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(spike, "LOCK_PATH", str(tmp_path / "l.lock"))
    monkeypatch.setenv(spike.TOKEN_ENV, SENTINEL_TOKEN)
    import psutil
    monkeypatch.setattr(psutil, "virtual_memory", lambda: types.SimpleNamespace(available=4e9))
    code = spike.main(["--check", "--voice", str(tmp_path / "missing.onnx")])
    out = capsys.readouterr().out
    assert code == 0 and "READY" in out and "MISSING" in out and "private API check: ok" in out
    assert SENTINEL_TOKEN not in out


def test_main_hard_timeout_gives_up(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(spike, "LOCK_PATH", str(tmp_path / "l.lock"))
    monkeypatch.setattr(spike, "HARD_TIMEOUT_EXTRA_S", 0.05)
    monkeypatch.setenv(spike.TOKEN_ENV, SENTINEL_TOKEN)
    import psutil
    monkeypatch.setattr(psutil, "virtual_memory", lambda: types.SimpleNamespace(available=4e9))

    async def hang(args, token):
        await asyncio.Event().wait()

    monkeypatch.setattr(spike, "run", hang)
    assert spike.main(["--channel", "x", "--seconds", "1", "--no-speak", "--out", str(tmp_path / "o")]) == 4
    assert "hard timeout" in capsys.readouterr().out
