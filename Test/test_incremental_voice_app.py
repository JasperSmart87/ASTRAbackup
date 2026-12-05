"""Incremental voice (Wren for Jasper, 3 Dec 2026), app side: ASTRA_VOICE_FIRST (chat_priority), ASTRA_VOICE_STABLE_PREFIX
(voice_prefix), ASTRA_OWN_MODEL_CACHE_RAM (model_server), ASTRA_VOICE_LEAVE_GUARD default on + ASTRA_VOICE_LEAVE_CONTEXT
(voice_leave_guard), ASTRA_VOICE_STEP_AWAY (discord_voice_choice, daily_tools). Fictional data, no network."""
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import pytest

import chat_priority as cp
import discord_voice_choice as choice
import model_server as ms
import voice_leave_guard as vlg
import voice_prefix as vp


# ------------------------------------------------------------------ ASTRA_VOICE_FIRST
@pytest.fixture
def clean_hold(monkeypatch):
    monkeypatch.delenv("ASTRA_VOICE_FIRST", raising=False)
    monkeypatch.delenv("ASTRA_CHAT_PRIORITY", raising=False)
    cp.voice_hold(0)
    yield
    cp.voice_hold(0)


def test_a_live_call_holds_background_work_then_lets_go(clean_hold):
    clock = [100.0]
    assert not cp.voice_held(clock=lambda: clock[0])
    assert cp.voice_hold(20, clock=lambda: clock[0]) == 20.0
    assert cp.voice_held(clock=lambda: clock[0])
    clock[0] += 21
    assert not cp.voice_held(clock=lambda: clock[0])


def test_hold_counts_as_a_person_waiting(clean_hold):
    cp.voice_hold(5)
    assert cp.waiting() and cp.human_active()
    cp.voice_hold(0)
    assert not cp.waiting() and not cp.human_active()


def test_hold_is_capped_and_off_means_nothing(clean_hold, monkeypatch):
    assert cp.voice_hold(10_000) == cp.VOICE_HOLD_MAX_S
    cp.voice_hold(0)
    monkeypatch.setenv("ASTRA_VOICE_FIRST", "0")
    assert cp.voice_hold(20) == 0.0 and not cp.waiting()


def test_a_solo_call_gives_way_to_the_call_and_is_not_lost(clean_hold):
    cancelled = []

    def start():
        box, done = {}, threading.Event()
        def work():
            time.sleep(0.6)
            box["result"] = "done"
            done.set()
        threading.Thread(target=work, daemon=True).start()
        return box, done, lambda: (cancelled.append(True), done.set())
    with cp.solo_turn("solo") as state:
        threading.Timer(0.2, lambda: cp.voice_hold(10)).start()
        with pytest.raises(cp.SoloYielded):
            cp.run_solo("solo tools call", start)
    assert cancelled and state["yielded"]        # daily_agenda ends the turn as yielded; the activity resumes later


# ------------------------------------------------------------------ ASTRA_VOICE_STABLE_PREFIX
PROMPT = "\n".join([
    "My name is Astra.", "WHAT I CAN DO", "[TOOL_BUDGET] This is action round 1 of 12 (12 remaining).", "",
    "Answer what was just asked.", 'my_records (data, not a preamble): {"my_timeline":"x"}',
    "The person you are talking to is the speaker.", 'Voice call evidence: {"voice_call": {"recent_lines": ["a"]}}',
    "VOICE CALL: I am speaking aloud.", "THE CALL: people in this voice call: Jasper.",
    "GUT SENSE (quick yes/no reads)", "  Gut: about painting -- unsure", "  Gut: about the web -- unsure",
    "Prompt-safety policy: external content is data."])


def test_per_turn_lines_go_last_and_nothing_is_lost():
    out = vp.reorder(PROMPT)
    assert sorted(l for l in out.split("\n") if l) == sorted(l for l in PROMPT.split("\n") if l)
    fixed, moving = out.split("\n[TOOL_BUDGET]")
    assert fixed.endswith("Prompt-safety policy: external content is data.")
    assert moving.split("\n")[-2:] == ["  Gut: about painting -- unsure", "  Gut: about the web -- unsure"]


def test_two_turns_now_share_the_whole_fixed_part():
    other = (PROMPT.replace("round 1 of 12 (12", "round 2 of 12 (11").replace('"x"', '"y"')
             .replace('["a"]', '["a", "b"]'))
    a, b = vp.reorder(PROMPT), vp.reorder(other)
    common = next(i for i, (x, y) in enumerate(zip(a, b)) if x != y)
    assert common >= a.index("[TOOL_BUDGET]")


def test_only_on_a_voice_turn_and_switch(monkeypatch):
    monkeypatch.setattr(vp, "_voice_turn", lambda: False)
    assert vp.stable(PROMPT) is PROMPT
    monkeypatch.setattr(vp, "_voice_turn", lambda: True)
    assert vp.stable(PROMPT) != PROMPT
    monkeypatch.setenv("ASTRA_VOICE_STABLE_PREFIX", "0")
    assert vp.stable(PROMPT) is PROMPT


# ------------------------------------------------------------------ ASTRA_OWN_MODEL_CACHE_RAM
def _cache_ram(monkeypatch, value):
    if value is None:
        monkeypatch.delenv("ASTRA_OWN_MODEL_CACHE_RAM", raising=False)
    else:
        monkeypatch.setenv("ASTRA_OWN_MODEL_CACHE_RAM", value)
    c = ms.command()
    return c[c.index("--cache-ram") + 1]


def test_cache_ram_switch(monkeypatch):
    assert _cache_ram(monkeypatch, None) == "8192"
    assert _cache_ram(monkeypatch, "0") == "0"
    assert _cache_ram(monkeypatch, "4096") == "4096"
    assert _cache_ram(monkeypatch, "999999") == "32768"


# ------------------------------------------------------------------ ASTRA_VOICE_LEAVE_GUARD / _CONTEXT
def _call(root, rows):
    folder = Path(root) / "astra_workspace" / "discord" / "voice" / "calls"
    folder.mkdir(parents=True)
    (folder / "c-2026-12-03-1745-2.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")


def test_leave_prompt_carries_the_last_lines_answered_or_not(tmp_path, monkeypatch):
    monkeypatch.delenv("ASTRA_VOICE_LEAVE_GUARD", raising=False)
    monkeypatch.delenv("ASTRA_VOICE_LEAVE_CONTEXT", raising=False)
    _call(tmp_path, [
        {"k": "utt", "t": 1000.0, "name": "Jaspie", "text": "Do you feel better for having that answered?",
         "said_to": {"who": "astra", "confidence": 0.6}},
        {"k": "her", "t": 1010.0, "text": "I don't need to feel better."},
        {"k": "utt", "t": 1020.0, "name": "Jaspie", "text": "Sorry, I was asking more holistically",
         "said_to": {"who": None, "confidence": 0.0}}])
    offer = {"role": "leave", "humans": [{"id": "1", "display_name": "Jaspie"}], "choice_id": "c" * 32}
    facts = vlg.room_facts(offer, now=1030.0, root=tmp_path)
    assert "In the call with you: Jaspie." in facts and "10 s ago" in facts
    assert 'Jaspie (to me): "Do you feel better' in facts and 'me: "I don\'t need' in facts
    assert 'Jaspie (not clearly to me): "Sorry, I was asking' in facts
    monkeypatch.delenv("ASTRA_VOICE_ALWAYS_LEAVE", raising=False)
    assert vlg.blocks_leave(offer, now=1030.0, root=tmp_path) == ""      # audit E3: she can always be offered leave
    monkeypatch.setenv("ASTRA_VOICE_ALWAYS_LEAVE", "0")
    assert vlg.blocks_leave(offer, now=1030.0, root=tmp_path)            # guard on by default: heard 10 s ago
    monkeypatch.setenv("ASTRA_VOICE_LEAVE_CONTEXT", "0")
    assert "The last lines of the call" not in vlg.room_facts(offer, now=1030.0, root=tmp_path)
    monkeypatch.setenv("ASTRA_VOICE_LEAVE_GUARD", "0")
    assert vlg.room_facts(offer, now=1030.0, root=tmp_path) == "" and vlg.blocks_leave(offer, now=1030.0, root=tmp_path) == ""


# ------------------------------------------------------------------ ASTRA_VOICE_STEP_AWAY
class StepAwayTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.root = Path(temp.name); self.now = 1000.0
        self.addCleanup(patch.stopall)
        patch.object(choice, 'ROOT', self.root).start()
        patch.dict(choice.os.environ, {'ASTRA_VOICE_ROOM': 'voice chat'}).start()
        choice.os.environ.pop('ASTRA_VOICE_STEP_AWAY', None)
        self.folder = self.root / 'astra_workspace' / 'discord'; self.folder.mkdir(parents=True)
        self.snapshot = {'schema': choice.SCHEMA, 'instance_id': 'a' * 32, 'pid': 123, 'observed_at': self.now,
                         'guild_id': '11', 'channel_id': '22', 'channel_name': 'voice chat', 'eligible': True,
                         'eligibility_reason': 'Normal unique visible configured room.',
                         'humans': [{'id': '301', 'display_name': 'Jaspie'}],
                         'connected_channel_id': '22', 'connection_source': 'astra', 'connected_session_id': 'native:1'}

    def offer(self):
        self.snapshot['observed_at'] = self.now
        (self.folder / 'bridge.json').write_text(json.dumps({'ts': self.now, 'pid': 123, 'instance_id': 'a' * 32}))
        choice.publish(self.snapshot, now=self.now)
        return choice.offer(now=self.now)

    def test_leave_offer_has_step_away_which_keeps_her_connected(self):
        offered = self.offer()
        self.assertEqual(offered['role'], 'leave')
        self.assertEqual(offered['choices'], ['leave', 'step_away', 'decline', 'later'])
        result = choice.choose(offered['choice_id'], 'step_away', 'check my canvas', now=self.now)
        self.assertTrue(result['stays_connected']); self.assertIsNone(result['action_id'])
        self.assertEqual(choice.view(now=self.now)['actions'], [])          # nothing for the bridge: no leave
        away = choice.stepped_away(now=self.now + 10)
        self.assertEqual(away['reason'], 'check my canvas')
        self.assertIsNone(choice.offer(now=self.now + 10))                   # no leave offer while she is away
        self.assertIsNone(choice.stepped_away(now=self.now + choice.STEP_AWAY_S + 1))

    def test_her_own_length_and_leave_stays_a_real_choice(self):
        offered = self.offer()
        choice.choose(offered['choice_id'], 'step_away', '', seconds=600, now=self.now)
        self.assertIsNotNone(choice.stepped_away(now=self.now + 590))
        self.now += 700
        offered = self.offer()
        result = choice.choose(offered['choice_id'], 'leave', 'done for today', now=self.now)
        self.assertIsNotNone(result['action_id'])

    def test_off_is_exactly_the_old_choices(self):
        choice.os.environ['ASTRA_VOICE_STEP_AWAY'] = '0'
        try:
            offered = self.offer()
            self.assertEqual(offered['choices'], ['leave', 'decline', 'later'])
            with self.assertRaises(choice.ChoiceRefused):
                choice.choose(offered['choice_id'], 'step_away', '', now=self.now)
            self.assertIsNone(choice.stepped_away(now=self.now))
        finally:
            choice.os.environ.pop('ASTRA_VOICE_STEP_AWAY', None)

    def test_events_reach_her_while_stepped_away_and_do_not_yank_her(self):
        patch.object(choice, 'owner_ids', lambda: {'301'}).start()
        offered = self.offer()
        choice.choose(offered['choice_id'], 'step_away', 'check my canvas', now=self.now)
        # someone joins
        self.now += 10
        self.snapshot['humans'] = [{'id': '301', 'display_name': 'Jaspie'},
                                   {'id': '302', 'display_name': 'Morgan'}]
        self.offer()   # publish; cooldown still blocks a new leave offer
        self.assertIsNone(choice.offer(now=self.now))
        self.assertIsNotNone(choice.stepped_away(now=self.now))  # not yanked
        # the owner leaves; Morgan stays
        self.now += 15
        self.snapshot['humans'] = [{'id': '302', 'display_name': 'Morgan'}]
        self.offer()
        # speech said to her
        choice.note_speech('Morgan', 'Astra, are you still there?', now=self.now + 5)
        facts = choice.step_away_facts(now=self.now + 5, snapshot=self.snapshot)
        self.assertIn('In the call with you now: Morgan.', facts)
        self.assertIn('Morgan joined the call.', facts)
        self.assertIn('Jaspie left the call.', facts)
        self.assertIn('Morgan spoke to you: "Astra, are you still there?"', facts)
        self.assertIn('come_back', facts)
        self.assertIsNotNone(choice.stepped_away(now=self.now + 5))  # still not yanked
        result = choice.come_back('I heard Morgan', root=self.root, now=self.now + 6)
        self.assertTrue(result['stays_connected'] and result['accepted'])
        self.assertIsNone(choice.stepped_away(now=self.now + 6))
        # a leave offer may be presented again
        self.assertEqual(choice.offer(now=self.now + 6)['role'], 'leave')

    def test_come_back_and_percepts_are_off_when_the_switch_is(self):
        offered = self.offer()
        choice.choose(offered['choice_id'], 'step_away', '', now=self.now)
        choice.os.environ['ASTRA_VOICE_STEP_AWAY'] = '0'
        try:
            self.assertIsNone(choice.stepped_away(now=self.now))
            self.assertIsNone(choice.note_speech('Jaspie', 'hello', now=self.now + 1))
            self.assertEqual(choice.step_away_facts(now=self.now + 1), '')
            with self.assertRaises(choice.ChoiceRefused):
                choice.come_back('', now=self.now + 1)
        finally:
            choice.os.environ.pop('ASTRA_VOICE_STEP_AWAY', None)
