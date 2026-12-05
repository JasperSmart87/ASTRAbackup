"""ASTRA_BODY_SIGNAL_PLAIN (staged 2026-10-28).

Off ("" or anything but "1"): every text and behaviour byte-identical to the shipped code.
On: only real people deplete quiet, the quiet timer resets on recovery, her yield performs the
appetite's action (quiet: turn away + a solitude period that feeds quiet) and is followed by the
same hold as not_now, and urge text is a plain body signal, never her voice.

The switch-off comparison needs the shipped files: BS_ORIG_DIR (default <root>/_bs_originals).
The browser checks need node; they are skipped without it.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import body_signal  # noqa: E402

_ORIG = os.environ.get("BS_ORIG_DIR") or os.path.join(_ROOT, "_bs_originals")
_PY = ("interoception.py", "waking_mind.py", "body_choice.py", "dream.py", "app.py")
_FIRST_PERSON = re.compile(r"\b(I|I'm|I've|me|my|mine|myself)\b")
_ON = {"ASTRA_BODY_SIGNAL_PLAIN": "1"}


def _src(rel, root=_ROOT):
    with open(os.path.join(root, rel), encoding="utf-8") as fh:
        return fh.read()


def _harness(overlay=None, plain=False):
    env = {k: v for k, v in os.environ.items() if k != "ASTRA_BODY_SIGNAL_PLAIN"}
    if plain:
        env["ASTRA_BODY_SIGNAL_PLAIN"] = "1"
    args = [sys.executable, os.path.join(_HERE, "body_signal_plain_harness.py"), _ROOT]
    if overlay:
        args.append(overlay)
    r = subprocess.run(args, capture_output=True, text=True, env=env, timeout=120)
    assert r.returncode == 0, r.stderr[-2000:]
    return json.loads(r.stdout)


def _node():
    return shutil.which("node")


def _node_check(with_old):
    args = [_node(), os.path.join(_HERE, "body_signal_plain_check.mjs"),
            os.path.join(_ROOT, "static", "js", "astra_impulse.mjs"),
            os.path.join(_ROOT, "static", "js", "astra_vessel_glb.mjs")]
    if with_old:
        args += [os.path.join(_ORIG, "static", "js", "astra_impulse.mjs"),
                 os.path.join(_ORIG, "static", "js", "astra_vessel_glb.mjs")]
    r = subprocess.run(args, capture_output=True, text=True, timeout=120)
    start = r.stdout.index("{\n")
    return json.loads(r.stdout[start:]), r


class SwitchOffIsIdentical(unittest.TestCase):
    def setUp(self):
        if not all(os.path.exists(os.path.join(_ORIG, f)) for f in _PY):
            self.skipTest(f"shipped originals not found in {_ORIG}")

    def test_server_text_and_behaviour_identical(self):
        with tempfile.TemporaryDirectory() as ov:
            for f in _PY:
                shutil.copy2(os.path.join(_ORIG, f), ov)
            old = _harness(overlay=ov)
        new = _harness()
        self.assertTrue(all(v.startswith("<orig>") for v in old.pop("files").values()))
        self.assertTrue(all(v.startswith("<root>") for v in new.pop("files").values()))
        self.assertEqual(new.pop("vessel_reply"), {}, "the interoception reply gains nothing when off")
        old.pop("vessel_reply")
        self.assertEqual(json.dumps(old, sort_keys=True), json.dumps(new, sort_keys=True))
        # the 27 Oct 21:54:39 re-offer, 46 s after a yield, still happens when off (unchanged)
        self.assertTrue(new["reoffer_46s_after_yield_pending"])

    def test_off_unless_exactly_1(self):
        for v in ("", "0", "true", "yes", " 1", "on"):
            with patch.dict(os.environ, {"ASTRA_BODY_SIGNAL_PLAIN": v}):
                self.assertFalse(body_signal.on(), v)
                self.assertEqual(body_signal.vessel_reply(), {})
        with patch.dict(os.environ, _ON):
            self.assertTrue(body_signal.on())

    def test_browser_identical_when_off(self):
        if not _node():
            self.skipTest("node not installed")
        if not os.path.exists(os.path.join(_ORIG, "static", "js", "astra_impulse.mjs")):
            self.skipTest("shipped js originals not found")
        out, r = _node_check(with_old=True)
        self.assertTrue(out["switch_off_identical_trace"]["ok"], r.stdout[-3000:])


class BrowserBodyWhenOn(unittest.TestCase):
    """Runs Test/body_signal_plain_check.mjs: the real impulse module, and the vessel's own
    world block and actOnUrge lifted out of astra_vessel_glb.mjs."""

    @classmethod
    def setUpClass(cls):
        if not _node():
            raise unittest.SkipTest("node not installed")
        cls.out, cls.r = _node_check(with_old=False)

    def _ok(self, name):
        self.assertTrue(self.out[name]["ok"], json.dumps(self.out[name], indent=1))

    def test_viewer_and_mirror_do_not_deplete_quiet_when_alone(self):
        self._ok("alone_viewer_mirror_do_not_deplete")
        self._ok("mirror_never_company")

    def test_a_real_person_still_depletes_quiet(self):
        self._ok("real_person_still_depletes")

    def test_quiet_timer_resets(self):
        self._ok("quiet_timer_resets")

    def test_yield_acts_feeds_quiet_and_no_immediate_reoffer(self):
        self._ok("yield_acts_feeds_quiet_no_immediate_reoffer")
        self._ok("act_on_yield")

    def test_no_first_person_in_browser_lines(self):
        self._ok("no_first_person_js")


class ServerWhenOn(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.on = _harness(plain=True)

    def test_yield_is_followed_by_the_not_now_hold(self):
        self.assertFalse(self.on["reoffer_46s_after_yield_pending"])
        self.assertEqual(self.on["prompt_46s_after_yield"], "")
        self.assertTrue(any("held: yield to the want to be left alone" in l for l in self.on["logs"]))

    def test_the_body_acting_is_logged(self):
        self.assertTrue(any("the body acted (turned away)" in l for l in self.on["logs"]))

    def test_plain_lines(self):
        self.assertTrue(self.on["beat_fresh"]["want"].startswith("Body: quiet need empty (wants fewer things"))
        self.assertIn("12 min since last quiet", self.on["beat_fresh"]["want"])
        self.assertTrue(self.on["prompt"].startswith("\nBody request (raised by the body code"))
        self.assertTrue(self.on["describe_fresh"].startswith("Body: quiet need empty"))
        self.assertIn("  body signal: Body: quiet need empty", self.on["report_fresh"])
        self.assertEqual(self.on["events"], ["body signal: quiet need empty, offered as a choice, 12 min since last quiet"])

    def test_stale_urge_text_is_dropped(self):
        self.assertEqual(self.on["beat_62s_later"]["want"], "")
        self.assertNotIn("Body: quiet need", self.on["describe_62s_later"].split(" - just now")[0])

    def test_no_first_person_anywhere_she_reads(self):
        texts = [self.on["prompt"], self.on["prompt_move"], self.on["beat_fresh"]["want"],
                 self.on["answer_yield"]["text"], self.on["answer_not_now"]["text"]]
        texts += self.on["events"] + self.on["logs"]
        for t in texts:
            self.assertIsNone(_FIRST_PERSON.search(t), t)


class LinesAndFreshness(unittest.TestCase):
    def test_every_urge_line_is_plain_and_not_first_person(self):
        seen = set()
        for appetite in ("move", "contact", "attention", "voice", "rest", "quiet"):
            for extra in ({}, {"insistence": 0.7}, {"offered": True, "insistence": 1.0},
                          {"involuntary": True, "insistence": 1.0}, {"chosen": True, "insistence": 1.0}):
                u = dict({"appetite": appetite, "want": "x", "without": 725, "pressure": 1.1,
                          "insistence": 0.2}, **extra)
                for t in (body_signal.line(u), body_signal.event(u)):
                    self.assertIsNone(_FIRST_PERSON.search(t), t)
                    seen.add(t)
                self.assertTrue(body_signal.line(u).startswith("Body: "))
        self.assertGreaterEqual(len(seen), 50)
        self.assertTrue(body_signal.line({"appetite": "quiet", "without": 725, "insistence": 0.3}).startswith(
            "Body: quiet need low (wants fewer things happening; 12 min since last quiet)"))
        self.assertIsNone(_FIRST_PERSON.search(body_signal.neutral_outcome(
            "the urge changed, someone saw me while I moved and my body eased")))

    def test_string_literals_in_body_signal_have_no_first_person(self):
        src = _src("body_signal.py")
        code = re.sub(r'"""[\s\S]*?"""', "", src)        # docstrings explain; they are not said
        code = "\n".join(l.split("#")[0] for l in code.splitlines())
        for lit in re.findall(r'"([^"\n]*)"', code):
            if lit in ("someone saw me", "while I moved", "my body eased"):
                continue   # the phrases neutral_outcome replaces
            self.assertIsNone(_FIRST_PERSON.search(lit), lit)

    def test_freshness(self):
        now = 1_800_000_000.0
        self.assertTrue(body_signal.fresh({"at": now - 44}, now))
        self.assertFalse(body_signal.fresh({"at": now - 46}, now))
        self.assertTrue(body_signal.fresh({}, now), "an old vessel without `at` stays fresh")
        offered = {"offered": True, "offer_id": 5, "at": now - 600}
        with patch("body_choice.pending", return_value={"seq": 5}):
            self.assertTrue(body_signal.fresh(offered, now))
            self.assertFalse(body_signal.fresh(dict(offered, at=now - 901), now))
        with patch("body_choice.pending", return_value=None):
            self.assertFalse(body_signal.fresh(offered, now), "an answered or lapsed offer is old news")
        with patch("body_choice.pending", return_value={"seq": 6}):
            self.assertFalse(body_signal.fresh(offered, now))


class RealPeople(unittest.TestCase):
    def test_presence_evidence(self):
        import types
        now = 1_800_000_000.0
        fake = types.SimpleNamespace(last_face_seen={}, last_human_time=0.0, _discord_inbound_ts=[])
        with patch.dict(sys.modules, {"app": fake}), patch("face_presence._history", []):
            self.assertEqual(body_signal.people_present(now)[0], False)
            fake.last_human_time = now - 100
            self.assertEqual(body_signal.people_present(now)[0], True)
            fake.last_human_time = now - 130
            self.assertEqual(body_signal.people_present(now)[0], False)
            fake._discord_inbound_ts = [now - 60]
            self.assertEqual(body_signal.people_present(now)[0], True)
            fake._discord_inbound_ts = []
            fake.last_face_seen = {"names": ["unfamiliar"], "at": now - 10}
            self.assertEqual(body_signal.people_present(now), (True, "face on camera"))
            fake.last_face_seen = {"names": ["unfamiliar"], "at": now - 40}
            self.assertEqual(body_signal.people_present(now)[0], False)
        with patch.dict(sys.modules, {"app": types.SimpleNamespace()}), \
                patch("face_presence._history", [(now - 5, ["Jasper"])]):
            self.assertEqual(body_signal.people_present(now), (True, "face on camera"))

    def test_app_reply_carries_it_only_when_on(self):
        src = _src("app.py")
        self.assertIn("_body_signal = _bsig_r.vessel_reply()", src)
        self.assertIn("**_body_signal,", src)


class DreamFraming(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import dream  # noqa: F401
        except Exception as e:  # noqa: BLE001
            raise unittest.SkipTest(f"dream not importable here: {e}")
        cls.dream = dream

    def test_wanted(self):
        with patch.dict(os.environ, {"ASTRA_BODY_SIGNAL_PLAIN": "0"}):
            self.assertEqual(self.dream._wanted("to move"), "I wanted to move.")
        with patch.dict(os.environ, _ON):
            self.assertEqual(self.dream._wanted("to move"), "Body signal: wanted to move.")

    def test_framing_changed(self):
        src = _src("dream.py")
        self.assertIn("body signals (generated by the body code, not her words)", src)
        self.assertIn('", in my own words: "', src, "the off text is kept")

    def test_urge_record_is_plain(self):
        """The line _act_on_urge returns is what knowledge_tags keeps."""
        import types
        import config
        import interoception
        import app
        from dream import Subconscious
        moved = []
        saved = (interoception.read, interoception.body_is_live, app.astra_moves)
        orig_settle = config.CONFIG.project.move_settle_sec
        object.__setattr__(config.CONFIG.project, "move_settle_sec", 0.05)
        try:
            interoception.body_is_live = lambda: True
            app.astra_moves = lambda what: (moved.append(what), {"ok": True, "id": 1})[1]
            before = {"urge": {"want": "to move", "kind": "shift"}, "quale": {"name": "attended"}}
            seq = iter([before, {"urge": {}, "quale": {"name": "eased"}}])

            def read(*a, **k):
                r = dict(next(seq, {"urge": {}, "quale": {"name": "eased"}}))
                r.update(present=True, publisher_id="urge-test-body", ts=time.time())
                return r
            interoception.read = read
            fake = types.SimpleNamespace(_URGE_MOVES=Subconscious._URGE_MOVES, _BE_STILL=Subconscious._BE_STILL,
                                         _last_move_ts=0.0, brain=types.SimpleNamespace(vessel=None))
            with patch.dict(os.environ, dict(_ON, ASTRA_BODY_HER_ANSWER="0")), \
                    patch("motor_memory.note"), patch("knowledge_tags.record") as kt, \
                    patch("preoccupations.record_movement"):
                line = Subconscious._act_on_urge(fake, before)
        finally:
            interoception.read, interoception.body_is_live, app.astra_moves = saved
            object.__setattr__(config.CONFIG.project, "move_settle_sec", orig_settle)
        self.assertTrue(line.startswith("Body signal: wanted to move. Move done: "), line)
        self.assertIsNone(_FIRST_PERSON.search(line), line)
        for c in kt.call_args_list:
            for a in list(c.args) + list(c.kwargs.values()):
                if isinstance(a, str) and "wanted" in a:
                    self.assertIsNone(_FIRST_PERSON.search(a), a)


if __name__ == "__main__":
    unittest.main()
