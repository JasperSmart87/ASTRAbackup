"""WAK-44 voice id: sound gate, voice check, strangers, notes, remember-with-a-yes, addressing feed.

Runs on the box only, against copies, with the exported ONNX models and LibriSpeech / ESC-50 fixtures
(WAK44_FIXTURES). Never against her live people book or voice prints."""
import base64
import io
import json
import os
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

import numpy as np

FIX = Path(os.environ.get("WAK44_FIXTURES", "/workspace/wak44/fixtures"))
MODELS = Path(__file__).resolve().parents[1] / "models" / "voice_id"
HAVE = FIX.exists() and (MODELS / "ecapa_voxceleb.onnx").exists() and (MODELS / "yamnet.onnx").exists()


def read(name):
    with wave.open(str(FIX / name), "rb") as w:
        return np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).copy()


class Seg:
    def __init__(self, uid, pcm, start):
        self.user_id, self.pcm16k, self.start, self.end = uid, pcm, start, start + pcm.size / 16000
        self.level_dbfs = None


@unittest.skipUnless(HAVE, "box fixtures / models absent")
class EarsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from astra_voice import voice_id
        cls.v = voice_id
        voice_id.Models.reset()
        a = [voice_id.embed(read("1320_%d.wav" % i).astype(np.float32) / 32768) for i in range(3)]
        c = np.mean(a, axis=0)
        cls.centroid = c / np.linalg.norm(c)

    def setUp(self):
        self.v.forget_cache()
        p = patch.object(self.v, "_saved_prints", lambda ttl=20.0: [("Jasper", self.centroid)])
        p.start(); self.addCleanup(p.stop)
        self.sent = []
        self.ears = self.v.CallEars(expected_fn=lambda uid: "Jasper" if uid == "1" else None,
                                    label_fn=lambda uid: {"1": "Jaspie", "2": "chrissy"}.get(uid, "someone"))
        self.addCleanup(self.ears.close)
        self.submit = self.ears.gate(lambda seg: self.sent.append(seg) or True)

    def hear(self, uid, name, start):
        seg = Seg(uid, read(name), start)
        self.submit(seg)
        return self.ears.result_for(uid, start, wait_s=10)

    def test_judge_rules(self):
        j = self.v.judge
        self.assertEqual(j(None, [(0.8, "A")], False)["how"], "sure")
        self.assertEqual(j(None, [(0.5, "A")], False)["how"], "maybe")
        self.assertEqual(j(None, [(0.3, "A")], False)["how"], "unknown")
        self.assertEqual(j(None, [(0.7, "A"), (0.66, "B")], False)["how"], "overlap")
        self.assertEqual(j(None, [], False)["how"], "unknown")

    def test_owner_voice_says_nothing_and_is_owner(self):
        r = self.hear("1", "1320_4.wav", 1.0)
        self.assertEqual(r["how"], "sure")
        self.assertEqual(r["note"], "")
        self.assertEqual(r["heard_as"], "owner")
        self.assertEqual(len(self.sent), 1)

    def test_first_unknown_voice_is_new_then_same_voice_number(self):
        r1 = self.hear("1", "8230_0.wav", 1.0)
        self.assertIn("a voice I don't know (voice 1, new in this call)", r1["note"])
        self.assertEqual(r1["heard_as"], "other")       # Jasper's account has a saved voice; this is not it
        r2 = self.hear("1", "8230_1.wav", 9.0)
        self.assertEqual(r2["note"], "a voice I don't know (voice 1)")
        r3 = self.hear("2", "2830_0.wav", 20.0)
        self.assertIn("voice 2, new in this call", r3["note"])
        self.assertIsNone(r3["heard_as"])               # an account with no saved voice: unknown, not 'other'

    def test_dog_is_not_sent_to_whisper_and_is_a_percept(self):
        seg = Seg("1", read("dog.wav"), 3.0)
        self.submit(seg)
        self.assertEqual(self.sent, [])
        heard = self.ears.take_percepts()
        self.assertTrue(heard and "a dog barking" in heard[0] and "confidence" in heard[0], heard)
        self.assertEqual(self.ears.take_percepts(), [])

    def test_quiet_speech_still_reaches_whisper(self):
        pcm = (read("1320_5.wav").astype(np.float32) * 10 ** (-35 / 20)).astype(np.int16)
        self.submit(Seg("1", pcm, 4.0))
        self.assertEqual(len(self.sent), 1)

    def test_unsaved_audio_kept_per_voice_and_forgotten_at_close(self):
        self.hear("1", "8230_0.wav", 1.0)
        self.hear("1", "1320_4.wav", 9.0)          # Jasper: not kept
        wav = self.ears.wav_for("voice 1")
        self.assertIsNotNone(wav)
        with wave.open(io.BytesIO(wav)) as w:
            self.assertGreaterEqual(w.getnframes() / w.getframerate(), 3.0)
        self.assertIsNone(self.ears.wav_for("voice 2"))
        self.ears.close()
        self.assertIsNone(self.ears.wav_for("voice 1"))
        self.assertEqual(self.ears._strangers, [])

    def test_arrival_once_per_person(self):
        self.ears.arrival("1", "Jasper")
        self.hear("1", "1320_4.wav", 1.0)
        self.assertEqual(self.ears.take_arrivals(), ["Jasper"])
        self.ears.arrival("1", "Jasper")
        self.assertEqual(self.ears.take_arrivals(), [])

    def test_overlapping_known_voices_on_one_mic_never_one_wrong_name(self):
        b = [self.v.embed(read("8230_%d.wav" % i).astype(np.float32) / 32768) for i in range(3)]
        cb = np.mean(b, axis=0); cb /= np.linalg.norm(cb)
        with patch.object(self.v, "_saved_prints", lambda ttl=20.0: [("Jasper", self.centroid), ("Chrissy", cb)]):
            a, c = read("1320_4.wav").astype(np.float32), read("8230_3.wav").astype(np.float32)
            n = min(a.size, c.size)
            mix = np.clip((a[:n] + c[:n]) * 0.6, -32768, 32767).astype(np.int16)
            self.submit(Seg("1", mix, 1.0))
            r = self.ears.result_for("1", 1.0, wait_s=10)
        # whatever it says, it never names someone who was not speaking
        self.assertNotIn("2830", r["note"])
        if r.get("who"):
            self.assertIn(r["who"], ("Jasper", "Chrissy"))

    def test_switch_off_passes_straight_through(self):
        with patch.dict(os.environ, {"ASTRA_VOICE_ID": "0"}):
            self.submit(Seg("1", read("dog.wav"), 2.0))
        self.assertEqual(len(self.sent), 1)


class AddressingTests(unittest.TestCase):
    def test_other_voice_does_not_ride_a_follow_up(self):
        from astra_voice.addressing import guess_addressee, HER
        recent = [{"who": HER, "t0": 0.0, "t1": 2.0, "to": "1"}]
        parts = {"1": "Jaspie", "9": "Astra"}
        base = guess_addressee("what do you think about that?", "1", parts, last_speakers=recent, t=3.0, her_id="9")
        self.assertEqual(base[0], HER)
        other = guess_addressee("what do you think about that?", "1", parts, last_speakers=recent, t=3.0, her_id="9",
                                heard_as="other")
        self.assertEqual(other, (None, 0.2, "other_voice_on_mic"))
        named = guess_addressee("Astra, what do you think?", "1", parts, last_speakers=recent, t=3.0, her_id="9",
                                heard_as="other")
        self.assertEqual(named[0], HER)

    def test_calllog_passes_heard_as_only_when_known(self):
        from astra_voice import calllog
        seen = {}
        def guess(text, uid, people, aliases, recent, **kw):
            seen.update(kw)
            return None, 0.0, "x"
        with tempfile.TemporaryDirectory() as d:
            log = calllog.CallLog(d, guesser=guess)
            log.open_call(1, 2, 3)
            log.add({"user_id": 5, "text": "hello there", "start": 1.0, "end": 2.0})
            self.assertNotIn("heard_as", seen)
            row = log.add({"user_id": 5, "text": "hello again", "start": 3.0, "end": 4.0, "heard_as": "other"})
            self.assertEqual(seen.get("heard_as"), "other")
            self.assertEqual(row["heard_as"], "other")
            log.close_call("t")


class LeanAndHeardTests(unittest.TestCase):
    def test_voice_note_kept_and_bad_refused(self):
        import voice_lean
        out = voice_lean.clean_lines([{"who": "him", "name": "Jaspie", "text": "hi", "voice": "a voice I don't know (voice 1, new in this call)"}])
        self.assertEqual(out[0]["voice"], "a voice I don't know (voice 1, new in this call)")
        with self.assertRaises(ValueError):
            voice_lean.clean_lines([{"who": "him", "name": "J", "text": "hi", "voice": "x" * 500}])
        with patch.dict(os.environ, {"ASTRA_VOICE_PERCEPTS": "0"}):
            out = voice_lean.clean_lines([{"who": "him", "name": "J", "text": "hi", "voice": "maybe X"}])
            self.assertNotIn("voice", out[0])

    def test_evidence_and_prompt(self):
        import voice_heard, voice_lean
        v = {"call_lines": [{"who": "him", "name": "J", "text": "hi", "voice": "a voice I don't know (voice 1, new in this call)"}],
             "heard": ["a doorbell, on J's mic (2 s ago; confidence 0.80)"], "arrived": [{"who": "Chrissy"}],
             "session": "abc", "own": ""}
        ev = voice_lean.evidence_item(v)
        self.assertEqual(ev["heard_since_my_last_turn"], v["heard"])
        self.assertEqual(ev["arrived_in_the_call"], [{"who": "Chrissy"}])
        line = voice_heard.prompt_line(v)
        self.assertIn("WHAT I HEARD", line); self.assertIn("ARRIVED", line); self.assertIn("remember_voice", line)
        for bad in ("should", "must", "greet them"):
            self.assertNotIn(bad, voice_heard.HEARD_LINE)
        self.assertEqual(voice_heard.prompt_line({"call_lines": [{"who": "him", "name": "J", "text": "hi"}]}), "")
        self.assertEqual(voice_heard.clean_heard(["x"] * 9), ["x"] * 4)


class RememberTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        for target, value in (("people.STATE_PATH", str(root / "people.json")), ("people.BASE", str(root)),
                              ("person_memory.MEDIA_ROOT", root / "media"),
                              ("voices.STATE_PATH", str(root / "voices.json"))):
            p = patch(target, value); p.start(); self.addCleanup(p.stop)
        self.root = root
        import voice_heard
        self.vh = voice_heard
        self.lines = [{"who": "him", "name": "Jaspie", "text": "this is Rory", "voice": "a voice I don't know (voice 1, new in this call)"},
                      {"who": "her", "name": "Astra", "text": "Hi Rory! Would you like me to remember your voice?"},
                      {"who": "him", "name": "Jaspie", "text": "Yeah sure, you can", "voice": "a voice I don't know (voice 1)"}]

    def ctx(self, lines):
        import voice_lean
        return voice_lean.use({"call_lines": lines, "session": "sess1", "lean": True})

    def test_needs_their_own_yes_after_she_asked(self):
        with self.ctx(self.lines):
            self.assertTrue(self.vh.remember_available())
            with self.assertRaises(ValueError):
                self.vh.remember_tool({"voice": "voice 1", "name": "Rory", "their_yes": "no thanks"})
            with self.assertRaises(ValueError):
                self.vh.remember_tool({"voice": "voice 2", "name": "Rory", "their_yes": "Yeah sure"})
        lines = [self.lines[0], {"who": "him", "name": "Jaspie", "text": "yes", "voice": "a voice I don't know (voice 1)"}]
        with self.ctx(lines):
            with self.assertRaises(ValueError):    # nobody asked: no line of hers before it
                self.vh.remember_tool({"voice": "voice 1", "name": "Rory", "their_yes": "yes"})
        lines = list(self.lines[:2]) + [{"who": "him", "name": "Jaspie", "text": "yeah sure", "voice": "Jasper's voice"}]
        with self.ctx(lines):
            with self.assertRaises(ValueError):    # a yes in another voice is not theirs
                self.vh.remember_tool({"voice": "voice 1", "name": "Rory", "their_yes": "yeah sure"})
        import people
        self.assertNotIn("Rory", people._load())

    @unittest.skipUnless(HAVE, "box fixtures / models absent")
    def test_yes_records_consent_then_audio_saves_ecapa_print(self):
        import people, person_memory, voices
        with self.ctx(self.lines):
            out = self.vh.remember_tool({"voice": "voice 1", "name": "Rory", "their_yes": "Yeah sure"})
        self.assertEqual(out["status"], "consent_recorded")
        e = people._load()["Rory"]
        self.assertTrue(e["biometric_consent"]["voice"])
        self.assertIn("said yes in a Discord voice call", e["consent_history"][-1]["source"])
        reqs = self.vh.take_requests("sess1")
        self.assertEqual(len(reqs), 1)
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000); w.writeframes(read("8230_0.wav").tobytes())
        res = self.vh.redeem("sess1", reqs[0]["ticket"], "voice 1", buf.getvalue())
        self.assertEqual(res["status"], "saved", res)
        self.assertEqual(len(voices.store_for("ecapa")["Rory"]["centroid"]), 192)
        self.assertFalse((self.root / "voices.json").exists())        # the old store untouched
        self.assertEqual(self.vh.redeem("sess1", reqs[0]["ticket"], "voice 1", buf.getvalue())["status"], "refused")
        person_memory.consent("Rory", "voice", False)                 # withdrawn: gone from both stores
        self.assertNotIn("Rory", voices.store_for("ecapa"))

    def test_threads_from_voice_skip_other_voice(self):
        with patch("threads.note", return_value=[{"id": "x"}]) as note:
            self.assertEqual(self.vh.note_threads("Jaspie", "on Discord voice", "I'm watching anime with Rory", "other"), 0)
            note.assert_not_called()
            self.assertEqual(self.vh.note_threads("Jaspie", "on Discord voice", "I'm watching anime with Rory", "owner"), 1)


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(HAVE, "box fixtures / models absent")
class ReenrolTests(unittest.TestCase):
    def test_consented_samples_become_ecapa_prints_and_delete_clears_both(self):
        import people, person_memory, voices
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            with patch("people.STATE_PATH", str(root / "people.json")), patch("people.BASE", str(root)), \
                    patch("person_memory.MEDIA_ROOT", root / "media"), patch("voices.STATE_PATH", str(root / "voices.json")):
                person_memory.introduce("Alex") if hasattr(person_memory, "introduce") else None
                if "Alex" not in people._load():
                    with people._LOCK:
                        dd = people._load(); people._ensure(dd, "Alex"); people._save(dd)
                person_memory.consent("Alex", "voice", True)
                buf = io.BytesIO()
                with wave.open(buf, "wb") as w:
                    w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000); w.writeframes(read("1320_0.wav").tobytes())
                person_memory.enroll_voice("Alex", buf.getvalue())
                with voices._LOCK:
                    voices._save({}, "ecapa")                         # as if enrolled before ECAPA
                rows = voices.reenrol_from_samples(apply=True)
                self.assertEqual(rows, [("Alex", 1, 1)])
                self.assertEqual(len(voices.store_for("ecapa")["Alex"]["centroid"]), 192)
                Path(root / "voices.json").write_text(json.dumps({"Alex": {"centroid": [0.1] * 256, "n": 1}}))
                pid = person_memory.profile("Alex")["person_id"]
                person_memory.delete_profile("Alex", pid)
                self.assertNotIn("Alex", voices.store_for("ecapa"))
                self.assertNotIn("Alex", voices.store_for("resemblyzer"))


class ExpectedTests(unittest.TestCase):
    def test_no_saved_print_means_no_expected_voice(self):
        from astra_voice import voice_id
        with patch.object(voice_id, "person_for_account", lambda uid: "Jasper"):
            with patch.object(voice_id, "_saved_prints", lambda ttl=20.0: []):
                self.assertIsNone(voice_id.expected_person("1"))
            with patch.object(voice_id, "_saved_prints", lambda ttl=20.0: [("Jasper", np.ones(192, np.float32))]):
                self.assertEqual(voice_id.expected_person("1"), "Jasper")
