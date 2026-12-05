"""Voice presence: the room snapshot counts people from the voice-state cache, and every silent path now speaks (3 Dec 2026).

Run: venv-voice python -m pytest Test\test_voice_presence_logging.py
TEST_TREE (optional) points at a copy of her files; default is this repo. Fake guild/members only; no Discord login.
"""
import os
import sys
import types
import unittest
from pathlib import Path

TREE = Path(os.environ.get("TEST_TREE") or Path(__file__).resolve().parents[1])
sys.path.insert(0, str(TREE))

from astra_voice import presence_fix as pf  # noqa: E402
from astra_voice import runtime as rt  # noqa: E402


class Member:
    def __init__(self, uid, name, bot=False):
        self.id, self.display_name, self.bot = uid, name, bot


class Channel:
    def __init__(self, cid, name, guild):
        self.id, self.name, self.guild = cid, name, guild
        self.members = []          # the OLD path: empty, because the member cache dropped everyone

    def permissions_for(self, _me):
        return types.SimpleNamespace(view_channel=True, connect=True, speak=True, send_messages=True)


class State:
    def __init__(self, channel):
        self.channel = channel


class Guild:
    def __init__(self):
        self.id = 77
        self.me = object()
        self._voice_states = {}
        self.cached = {}
        self.voice_channels = []

    def get_member(self, uid):
        return self.cached.get(uid)


def world(in_watched=(), in_other=()):
    g = Guild()
    room, other = Channel(1, "Voice chat", g), Channel(2, "General", g)
    g.voice_channels = [room, other]
    for uid in in_watched:
        g._voice_states[uid] = State(room)       # in the voice-state cache, NOT in the member cache
    for uid in in_other:
        g._voice_states[uid] = State(other)
    return g, room, other


class PresenceTests(unittest.TestCase):
    def setUp(self):
        self.lines = []
        self._old = rt._bridge_log
        rt._bridge_log = self.lines.append
        self._vc = rt.discord.VoiceChannel
        rt.discord.VoiceChannel = Channel
        import discord_voice_choice as choice
        self.choice = choice
        self._pub = choice.publish
        choice.publish = lambda snapshot, **k: snapshot
        os.environ.pop("ASTRA_VOICE_PRESENCE_FIX", None)   # the default must now be ON

    def tearDown(self):
        rt._bridge_log = self._old
        rt.discord.VoiceChannel = self._vc
        self.choice.publish = self._pub

    def runtime(self, guild):
        client = types.SimpleNamespace(guilds=[guild], user=None)
        r = rt.VoiceRuntime(client)
        r._choice_instance = "0" * 32
        r._choice_guild_ids = {"77"}
        return r

    def test_default_is_on_and_counts_uncached_members(self):
        self.assertTrue(pf.presence_fix_on())
        g, room, _ = world(in_watched=(11, 12))
        self.assertEqual([r["id"] for r in pf.human_rows_for_channel(room)], ["11", "12"])
        self.assertEqual(pf.human_rows_from_members(room), [])       # the old path saw nobody

    def test_snapshot_has_the_humans(self):
        g, room, _ = world(in_watched=(11, 12))
        snap, ch = self.runtime(g)._room_snapshot()
        self.assertIs(ch, room)
        self.assertEqual(len(snap["humans"]), 2)

    def test_zero_humans_but_people_elsewhere_is_said_once(self):
        g, _, _ = world(in_other=(21,))
        r = self.runtime(g)
        snap, _ = r._room_snapshot()
        r._note_empty_room_elsewhere(snap)
        r._note_empty_room_elsewhere(snap)
        said = [l for l in self.lines if "has 0 humans, but people are in other voice channels" in l]
        self.assertEqual(len(said), 1, self.lines)
        self.assertIn("General(1", said[0])

    def test_join_and_leave_of_any_channel_are_logged_and_say_if_watched(self):
        g, room, other = world(in_watched=(11,))
        r = self.runtime(g)
        m = Member(11, "Chrissy")
        r._log_voice_activity(m, types.SimpleNamespace(channel=None), types.SimpleNamespace(channel=room))
        r._log_voice_activity(Member(21, "Jasper"), types.SimpleNamespace(channel=None), types.SimpleNamespace(channel=other))
        r._log_voice_activity(Member(99, "Bot", bot=True), types.SimpleNamespace(channel=None), types.SimpleNamespace(channel=other))
        self.assertEqual(len(self.lines), 2, self.lines)
        self.assertIn("Chrissy joined voice channel 'Voice chat' (the room she watches)", self.lines[0])
        self.assertIn("Jasper joined voice channel 'General' (NOT the room she watches)", self.lines[1])

    def test_failure_in_presence_line_is_logged_not_swallowed(self):
        import asyncio
        g, room, _ = world(in_watched=(11,))
        r = self.runtime(g)
        def boom(*a, **k):
            raise RuntimeError("boom")
        r._log_watched_presence = boom
        r._log_voice_activity = boom
        asyncio.run(r.voice_state(Member(11, "Chrissy"), types.SimpleNamespace(channel=None), types.SimpleNamespace(channel=room)))
        silent = [l for l in self.lines if l.startswith("[SILENT] voice presence")]
        self.assertEqual(len(silent), 2, self.lines)

    def test_overview_lists_every_channel_at_ready(self):
        g, _, _ = world(in_watched=(11,), in_other=(21, 22))
        r = self.runtime(g)
        r._log_guild_voice_channels("ready")
        self.assertIn("Voice chat(1", self.lines[0])
        self.assertIn("General(2", self.lines[0])


if __name__ == "__main__":
    unittest.main()