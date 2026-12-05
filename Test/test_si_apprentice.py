"""
test_si_apprentice.py -- pins Run 37 (Jasper's option B, 2026-07-12): the
apprentice self-improve queue.

The 7B cannot COMPOSE a self-patch from a vague wish, so no SELF_IMPROVE
arc has ever completed. tools/self_improve_queue.json holds tiny,
human-pre-approved, fully concrete fixes in already-whitelisted files.
Pinned arc: (1) when idle, the banner OFFERS the head task with the exact
election command; (2) electing the task's target attaches id + exact
old_text + instruction to the snapshot and the result teaches the bytes;
(3) while in flight, the banner carries the exact bytes every prompt;
(4) a successful --post retires the task; (5) stale tasks retire
themselves and the next task surfaces.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest.mock import MagicMock
import pytest

@pytest.fixture(autouse=True)
def _fix175_gate_off(monkeypatch):
    """fix175: this file tests the legacy write path itself; the self-edit gate (ASTRA_SELF_EDIT_GATE,
    default on) holds these writes for Jasper and is covered by tests/test_fix175.py."""
    monkeypatch.setenv("ASTRA_SELF_EDIT_GATE", "0")


def _repo_root():
    """Repo root, regardless of where this test file lives (suite moved into
    Test/ on 2026-08-03, so dirname(__file__) is no longer the root)."""
    import os as _o
    _d = _o.path.dirname(_o.path.abspath(__file__))
    while not _o.path.exists(_o.path.join(_d, "pytest.ini")) and _o.path.dirname(_d) != _d:
        _d = _o.path.dirname(_d)
    return _d


HERE = _repo_root()
# repo-root walk-up (suite moved into Test/ 2026-08-03)
# Paths below are authored relative to the REPO ROOT, which is where this
# file used to live. pytest.ini marks the root and is absent from Test/.
while not os.path.exists(os.path.join(HERE, "pytest.ini")) and os.path.dirname(HERE) != HERE:
    HERE = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from dream_exec import ChainExecutorMixin  # noqa: E402

# A checkpoint dummy that actually writes the snapshot on --pre and
# succeeds on --post (the real tool's observable contract for this arc).
SNAP_CKPT = """#!/usr/bin/env python3
import json, os, sys, datetime, base64, hashlib
here = os.path.dirname(os.path.abspath(__file__))
if "--pre" in sys.argv:
    tgt = sys.argv[sys.argv.index("--file") + 1] if "--file" in sys.argv else "?"
    data = open(os.path.join(os.path.dirname(here), tgt), "rb").read()
    digest = hashlib.sha256(data).hexdigest()
    with open(os.path.join(here, ".self_mod_snapshot.json"), "w", encoding="utf-8") as fh:
        json.dump({"description": sys.argv[2], "target_file": tgt,
                   "pre_score": 1.0, "pre_commit": "abc",
                   "timestamp": datetime.datetime.now().isoformat(timespec="seconds"),
                   "source_snapshot": {"version":1, "target":tgt,
                     "before_base64":base64.b64encode(data).decode(),
                     "before_sha256":digest, "owned_sha256":digest}}, fh)
    print("[ckpt] pre ok")
elif "--post" in sys.argv:
    print("[ckpt] post ok: committed")
sys.exit(0)
"""


def _make_exec(root):
    class _T(ChainExecutorMixin):
        pass
    t = _T.__new__(_T)
    t._root = root
    t.brain = MagicMock()
    return t


def _permit_isolated_normal_autocomplete(case):
    """These unit cases mock commands in a temporary root, never the live arc."""
    assert os.path.commonpath([os.path.abspath(case.td), tempfile.gettempdir()]) == tempfile.gettempdir()
    names = ("ASTRA_IN_FAST_EVAL", "ASTRA_IN_SELF_EVAL", "ASTRA_APPRENTICE_AUTO_AFTER")
    saved = {name: os.environ.get(name) for name in names}
    for name in names[:2]:
        os.environ.pop(name, None)
    def restore():
        for name, value in saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
    case.addCleanup(restore)


class ApprenticeQueue(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.mkdtemp()
        _permit_isolated_normal_autocomplete(self)
        os.makedirs(os.path.join(self.td, "tools"))
        with open(os.path.join(self.td, "tools", "self_checkpoint.py"), "w",
                  encoding="utf-8") as fh:
            fh.write(SNAP_CKPT)
        with open(os.path.join(self.td, "continuity.py"), "w",
                  encoding="utf-8") as fh:
            fh.write('"""\ncontinuity.py - the ledger.\n"""\nX = 1\n')
        self.queue = os.path.join(self.td, "tools", "self_improve_queue.json")
        with open(self.queue, "w", encoding="utf-8") as fh:
            json.dump([{"id": "T1", "target_file": "continuity.py",
                        "old_text": "continuity.py - the ledger.",
                        "instruction": "Replace it with exactly this line: "
                                       "continuity.py - the durable ledger.",
                        "title": "clarify the ledger summary line",
                        "done": None}], fh)
        self.snap = os.path.join(self.td, "tools", ".self_mod_snapshot.json")

    def tearDown(self):
        shutil.rmtree(self.td, ignore_errors=True)

    def test_idle_offer_names_task_and_exact_election(self):
        t = _make_exec(self.td)
        offer = t._si_apprentice_offer()
        self.assertIn("APPRENTICE SELF-IMPROVE TASK T1", offer)
        self.assertIn("SELF_IMPROVE: continuity.py | clarify the ledger summary line",
                      offer)

    def test_election_attaches_task_and_teaches_exact_bytes(self):
        t = _make_exec(self.td)
        out = t._execute_architect_command(
            "SELF_IMPROVE: continuity.py | clarify the ledger summary line")
        self.assertTrue(out.startswith("SUCCESS"), out)
        self.assertIn("APPRENTICE TASK T1 attached", out)
        self.assertIn("continuity.py - the ledger.", out)   # the exact bytes
        with open(self.snap, encoding="utf-8") as fh:
            snap = json.load(fh)
        self.assertEqual(snap["task_id"], "T1")
        self.assertEqual(snap["task_old_text"], "continuity.py - the ledger.")

    def test_task_banner_carries_exact_bytes(self):
        t = _make_exec(self.td)
        t._execute_architect_command(
            "SELF_IMPROVE: continuity.py | clarify the ledger summary line")
        with open(self.snap, encoding="utf-8") as fh:
            snap = json.load(fh)
        banner = t._si_task_banner(snap)
        self.assertIn("SELF-IMPROVE IN FLIGHT (apprentice task T1)", banner)
        self.assertIn("continuity.py - the ledger.", banner)
        self.assertIn("--post", banner)
        self.assertIn("--rollback", banner)

    def test_successful_post_retires_task(self):
        t = _make_exec(self.td)
        t._execute_architect_command(
            "SELF_IMPROVE: continuity.py | clarify the ledger summary line")
        out = t._execute_architect_command("SELF_IMPROVE: --post")
        self.assertTrue(out.startswith("SUCCESS"), out)
        self.assertIn("APPRENTICE TASK T1 completed", out)
        with open(self.queue, encoding="utf-8") as fh:
            tasks = json.load(fh)
        self.assertTrue(tasks[0]["done"])
        self.assertEqual(t._si_apprentice_offer(), "")   # queue empty now

    def test_stale_task_retires_itself_and_next_surfaces(self):
        with open(self.queue, encoding="utf-8") as fh:
            tasks = json.load(fh)
        tasks[0]["old_text"] = "this text is not in the file"
        tasks.append({"id": "T2", "target_file": "continuity.py",
                      "old_text": "X = 1",
                      "instruction": "Replace it with exactly: X = 2",
                      "title": "bump X", "done": None})
        with open(self.queue, "w", encoding="utf-8") as fh:
            json.dump(tasks, fh)
        t = _make_exec(self.td)
        head = t._si_queue_head()
        self.assertEqual(head["id"], "T2")
        with open(self.queue, encoding="utf-8") as fh:
            tasks = json.load(fh)
        self.assertIn("stale", str(tasks[0]["done"]))

    def test_no_queue_file_offers_nothing(self):
        os.rename(self.queue, self.queue + ".off")
        t = _make_exec(self.td)
        self.assertEqual(t._si_apprentice_offer(), "")


if __name__ == "__main__":
    unittest.main()


class ApprenticePreemption(unittest.TestCase):
    """Run 38: the passive offer was ignored (live 2026-07-12 08:23, twice).
    A refused move is a free cycle -- the V4 executor now spends it electing
    the queued apprentice task instead of the required-move fallback."""

    def _core(self, root):
        from astra_v4.arbiter import Arbiter, Directive, _MODE_VERBS
        from astra_v4.activate import V4Core, _wrap_executor

        class _FakeLLM:
            def query(self, prompt, **k):
                raise RuntimeError("lm down")

        class _FakeDreamer:
            def __init__(self):
                self.executed = []
                self._execute_architect_command = self._exec

                class _State:
                    @staticmethod
                    def load_project():
                        return {"steps": [], "history": []}

                class _Artificer:
                    workspace = root

                class _Brain:
                    def __init__(s):
                        s.state = _State()
                        s.artificer = _Artificer()
                        s.llm = _FakeLLM()
                self.brain = _Brain()

            def _open_paper(self):
                return None

            def _exec(self, command, *a, **k):
                self.executed.append(command)
                return "SUCCESS: executed"

        dreamer = _FakeDreamer()
        core = V4Core(arbiter=Arbiter(root), workspace=root,
                      dreamer=dreamer, bridge=None)
        core.arbiter._current = Directive(
            mode="verify_claim", required="VERIFY: C1",
            allowed_verbs=_MODE_VERBS["verify_claim"])
        _wrap_executor(core)
        return core, dreamer

    def test_refused_cycle_elects_waiting_task(self):
        td = tempfile.mkdtemp()
        try:
            core, dreamer = self._core(td)
            dreamer._si_queue_head = lambda: {
                "id": "T1", "target_file": "continuity.py",
                "title": "clarify the ledger summary line"}
            dreamer._si_reconcile_inflight = lambda: (None, "")
            dreamer._execute_architect_command(
                "SYNTHESIZE: connect the findings")   # illegal in verify_claim
            self.assertEqual(
                dreamer.executed[-1],
                "SELF_IMPROVE: continuity.py | clarify the ledger summary line")
        finally:
            shutil.rmtree(td, ignore_errors=True)

    def test_no_preemption_while_session_open(self):
        td = tempfile.mkdtemp()
        try:
            core, dreamer = self._core(td)
            dreamer._si_queue_head = lambda: {
                "id": "T1", "target_file": "continuity.py", "title": "x"}
            dreamer._si_reconcile_inflight = lambda: ({"target_file":
                                                       "continuity.py"}, "")
            dreamer._execute_architect_command("SYNTHESIZE: connect")
            self.assertTrue(dreamer.executed[-1].startswith("VERIFY: C1"))
        finally:
            shutil.rmtree(td, ignore_errors=True)

    def test_no_queue_keeps_required_fallback(self):
        td = tempfile.mkdtemp()
        try:
            core, dreamer = self._core(td)
            dreamer._si_queue_head = lambda: None
            dreamer._si_reconcile_inflight = lambda: (None, "")
            dreamer._execute_architect_command("SYNTHESIZE: connect")
            self.assertTrue(dreamer.executed[-1].startswith("VERIFY: C1"))
        finally:
            shutil.rmtree(td, ignore_errors=True)


class Run44TtlSparesFinishedSessions(unittest.TestCase):
    """Run 44: the TTL reaper (Run 31) exists to expire idle zombie
    sessions. A session whose apprentice byte-edit is ALREADY applied is
    finished-but-unclosed -- expiring it would discard a completed arc
    (nearly happened live to A1). Pinned both ways: applied-edit sessions
    survive TTL; genuinely idle expired sessions are still reaped."""

    OLD = "continuity.py - the ledger."
    NEW = "continuity.py - the durable ledger."

    def setUp(self):
        import datetime as _dt
        self.td = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.td, "tools"))
        self.snap = os.path.join(self.td, "tools", ".self_mod_snapshot.json")
        self.expired_ts = (_dt.datetime.now()
                           - _dt.timedelta(hours=6)).isoformat()
        from unittest.mock import MagicMock
        class _T(ChainExecutorMixin):
            pass
        self.t = _T.__new__(_T)
        self.t._root = self.td
        self.t.brain = MagicMock()

    def tearDown(self):
        shutil.rmtree(self.td, ignore_errors=True)

    def _snapdict(self):
        return {"description": "d", "target_file": "continuity.py",
                "pre_score": 1.0, "pre_commit": "abc",
                "timestamp": self.expired_ts, "task_id": "T1",
                "task_old_text": self.OLD,
                "task_instruction":
                    f"Replace it with exactly this line: {self.NEW}"}

    def _write(self, snap, target_line):
        with open(self.snap, "w", encoding="utf-8") as fh:
            json.dump(snap, fh)
        with open(os.path.join(self.td, "continuity.py"), "w",
                  encoding="utf-8") as fh:
            fh.write(f'"""\n{target_line}\n"""\nX = 1\n')

    def test_applied_edit_survives_ttl(self):
        self._write(self._snapdict(), self.NEW)   # edit landed, old gone
        meta, note = self.t._si_reconcile_inflight()
        self.assertIsNotNone(meta, note)
        self.assertTrue(os.path.exists(self.snap))

    def test_idle_expired_session_still_reaped(self):
        self._write(self._snapdict(), self.OLD)   # nothing ever landed
        meta, note = self.t._si_reconcile_inflight()
        self.assertIsNone(meta)
        self.assertIn("expired un-patched", note)
        self.assertFalse(os.path.exists(self.snap))

    def test_helper_detects_applied_edit(self):
        self._write(self._snapdict(), self.NEW)
        self.assertTrue(self.t._si_task_edit_applied(self._snapdict()))
        self._write(self._snapdict(), self.OLD)
        self.assertFalse(self.t._si_task_edit_applied(self._snapdict()))


class Run44SiWriteGuards(unittest.TestCase):
    """Run 44: the SI patch route must never write a syntactically broken
    organ (live: continuity.py was left cut mid-statement -- a restart
    would have crashed the boot), and must write atomically."""

    def setUp(self):
        self.td = tempfile.mkdtemp()
        _permit_isolated_normal_autocomplete(self)
        os.makedirs(os.path.join(self.td, "tools"))
        with open(os.path.join(self.td, "tools", ".self_mod_snapshot.json"),
                  "w", encoding="utf-8") as fh:
            import datetime as _dt
            json.dump({"description": "d", "target_file": "continuity.py",
                       "pre_score": 1.0, "pre_commit": "abc",
                       "timestamp": _dt.datetime.now().isoformat()}, fh)
        self.target = os.path.join(self.td, "continuity.py")
        with open(self.target, "w", encoding="utf-8") as fh:
            fh.write('"""\nmod\n"""\nX = 1\n')
        from pathlib import Path
        from unittest.mock import patch
        from tools import self_checkpoint
        with patch.object(self_checkpoint, "PROJECT", Path(self.td)):
            source = self_checkpoint._capture_source("continuity.py", False)
        snap_path = Path(self.td) / "tools/.self_mod_snapshot.json"
        snap = json.loads(snap_path.read_text())
        snap["source_snapshot"] = source
        snap_path.write_text(json.dumps(snap))
        from unittest.mock import MagicMock
        class _T(ChainExecutorMixin):
            pass
        self.t = _T.__new__(_T)
        self.t._root = self.td
        self.t.brain = MagicMock()

    def tearDown(self):
        shutil.rmtree(self.td, ignore_errors=True)

    def test_syntax_breaking_patch_refused_file_untouched(self):
        out = self.t._execute_architect_command(
            "PATCH: continuity.py | X = 1 | X = (")
        self.assertIn("syntactically invalid", out)
        with open(self.target, encoding="utf-8") as fh:
            self.assertIn("X = 1", fh.read())   # unchanged

    def test_good_patch_applies_atomically(self):
        out = self.t._execute_architect_command(
            "PATCH: continuity.py | X = 1 | X = 2")
        self.assertIn("SUCCESS", out)
        with open(self.target, encoding="utf-8") as fh:
            self.assertIn("X = 2", fh.read())
        self.assertFalse(os.path.exists(self.target + ".tmp"))


class Run44IdempotenceAndAtomicity(unittest.TestCase):
    """Run 44 (live 2026-07-12 15:08-15:25): the first auto-complete applied
    the replacement but its non-atomic write raised midway -- the PATCH
    reported failure while the replacement WAS on disk (and continuity.py
    was left truncated mid-statement). Pinned: (a) replacement-already-on-
    disk goes straight to --post instead of re-failing the PATCH forever;
    (b) the retry is rate-limited; (c) old_text still present keeps the
    normal synthesise path."""

    OLD = "continuity.py - the ledger."
    NEW = "continuity.py - the durable ledger."

    def setUp(self):
        self.td = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.td, "tools"))
        self.snap = os.path.join(self.td, "tools", ".self_mod_snapshot.json")
        with open(self.snap, "w", encoding="utf-8") as fh:
            json.dump({
                "description": "d", "target_file": "continuity.py",
                "task_id": "T1", "task_old_text": self.OLD,
                "task_instruction":
                    f"Replace it with exactly this line: {self.NEW}",
                "banner_ignored": 99,   # far past any grace window
            }, fh)
        _permit_isolated_normal_autocomplete(self)

    def tearDown(self):
        shutil.rmtree(self.td, ignore_errors=True)

    def _write_target(self, line):
        with open(os.path.join(self.td, "continuity.py"), "w",
                  encoding="utf-8") as fh:
            fh.write(f'"""\n{line}\n"""\nX = 1\n')

    def _mixin(self):
        outer = self
        class _T(ChainExecutorMixin):
            def __init__(s):
                s._root = outer.td
                s.calls = []
            def _execute_architect_command(s, command, *a, **k):
                s.calls.append(str(command))
                return "SUCCESS"
        return _T()

    def test_already_applied_goes_straight_to_post(self):
        self._write_target(self.NEW)          # replacement on disk, old gone
        t = self._mixin()
        out = t._maybe_autocomplete_apprentice("RESEARCH: anything")
        self.assertIsNotNone(out)
        self.assertIn("ALREADY on disk", out)
        self.assertEqual(t.calls, ["SELF_IMPROVE: --post"])  # no PATCH retry

    def test_already_applied_retry_is_rate_limited(self):
        self._write_target(self.NEW)
        t = self._mixin()
        self.assertIsNotNone(t._maybe_autocomplete_apprentice("RESEARCH: x"))
        # immediately again: rate limit holds, no second --post
        self.assertIsNone(t._maybe_autocomplete_apprentice("RESEARCH: y"))
        self.assertEqual(t.calls, ["SELF_IMPROVE: --post"])

    def test_old_text_present_keeps_synthesise_path(self):
        self._write_target(self.OLD)          # not yet applied
        t = self._mixin()
        out = t._maybe_autocomplete_apprentice("RESEARCH: anything")
        self.assertIsNotNone(out)
        self.assertTrue(any(c.startswith("PATCH:") for c in t.calls), t.calls)

    def test_snapshot_stays_valid_json_after_ticks(self):
        # Run 44 atomicity: the banner tick rewrite must never leave a
        # half-written snapshot (that killed the organ live).
        self._write_target(self.OLD)
        with open(self.snap, "r+", encoding="utf-8") as fh:
            d = json.load(fh)
            d["banner_ignored"] = 0
            fh.seek(0); fh.truncate(); json.dump(d, fh)
        t = self._mixin()
        for _ in range(5):
            t._maybe_autocomplete_apprentice("RESEARCH: anything")
            with open(self.snap, encoding="utf-8") as fh:
                json.load(fh)   # must parse every time
        self.assertFalse(os.path.exists(self.snap + ".tmp"))


class ApprenticeAutoComplete(unittest.TestCase):
    """Run 42 (Option A + transparency): the 7B elects the task + takes the
    --pre checkpoint but never types the two-step PATCH/--post even when
    spoon-fed the exact bytes (live 13:17-14:01). After a grace window the
    harness synthesises the PATCH from the stored bytes and runs the PATCH
    and the --post through the real gate -- clearly labelled as harness-
    supplied / model-elected so the milestone can never be misread."""

    def setUp(self):
        self.td = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.td, "tools"))
        self.snap = os.path.join(self.td, "tools", ".self_mod_snapshot.json")
        self._write_snap({
            "description": "clarify the ledger summary line",
            "target_file": "continuity.py",
            "task_id": "T1",
            "task_old_text": "continuity.py - the ledger.",
            "task_instruction": ("Replace it with exactly this line: "
                                 "continuity.py - the durable ledger."),
        })
        _permit_isolated_normal_autocomplete(self)

    def tearDown(self):
        shutil.rmtree(self.td, ignore_errors=True)

    def _write_snap(self, d):
        with open(self.snap, "w", encoding="utf-8") as fh:
            json.dump(d, fh)

    def _exec(self, patch_result="SUCCESS: patched", post_result="SUCCESS: committed"):
        outer = self
        class _T(ChainExecutorMixin):
            def __init__(s):
                s._root = outer.td
                s.calls = []
            def _si_reconcile_inflight(s):
                with open(outer.snap, encoding="utf-8") as fh:
                    return json.load(fh), ""
            def _execute_architect_command(s, command, *a, **k):
                s.calls.append(command)
                return post_result if str(command).upper().startswith(
                    "SELF_IMPROVE:") else patch_result
        return _T()

    def test_replacement_parsed_exactly(self):
        t = self._exec()
        self.assertEqual(
            t._apprentice_replacement(
                "Replace it with exactly this line: continuity.py - the durable ledger."),
            "continuity.py - the durable ledger.")

    def test_stands_aside_for_compliant_patch(self):
        t = self._exec()
        r = t._maybe_autocomplete_apprentice(
            "PATCH: continuity.py | continuity.py - the ledger. | continuity.py - the durable ledger.")
        self.assertIsNone(r)
        self.assertEqual(t.calls, [])
        with open(self.snap, encoding="utf-8") as fh:
            self.assertNotIn("banner_ignored", json.load(fh))  # no penalty tick

    def test_stands_aside_for_post(self):
        t = self._exec()
        self.assertIsNone(t._maybe_autocomplete_apprentice("SELF_IMPROVE: --post"))
        self.assertEqual(t.calls, [])

    def test_no_autocomplete_without_task(self):
        self._write_snap({"description": "x", "target_file": "continuity.py"})
        t = self._exec()
        self.assertIsNone(t._maybe_autocomplete_apprentice("RESEARCH: foo"))

    def test_grace_window_then_autocompletes_through_the_gate(self):
        os.environ["ASTRA_APPRENTICE_AUTO_AFTER"] = "3"
        t = self._exec()
        self.assertIsNone(t._maybe_autocomplete_apprentice("RESEARCH: a"))  # 1
        self.assertIsNone(t._maybe_autocomplete_apprentice("HYPOTHESIZE: b"))  # 2
        out = t._maybe_autocomplete_apprentice("RESEARCH: c")               # 3 -> fires
        self.assertIsNotNone(out)
        self.assertIn("APPRENTICE AUTO-COMPLETE", out)
        self.assertIn("NOT authored by the model", out)
        self.assertEqual(t.calls, [
            "PATCH: continuity.py | continuity.py - the ledger. | continuity.py - the durable ledger.",
            "SELF_IMPROVE: --post",
        ])

    def test_bad_patch_does_not_commit(self):
        os.environ["ASTRA_APPRENTICE_AUTO_AFTER"] = "1"
        t = self._exec(patch_result="ERROR: anchor not found")
        out = t._maybe_autocomplete_apprentice("RESEARCH: a")  # fires immediately
        self.assertIsNotNone(out)
        self.assertIn("did NOT apply cleanly", out)
        self.assertEqual(t.calls, [
            "PATCH: continuity.py | continuity.py - the ledger. | continuity.py - the durable ledger."
        ])  # no --post attempted

    def test_failed_or_held_post_does_not_retire_task(self):
        os.environ["ASTRA_APPRENTICE_AUTO_AFTER"] = "1"
        for post in ("ROLLED_BACK: regression", "BLOCKED_NOOP: held",
                     "BLOCKED_EVAL_UNAVAILABLE: UNKNOWN"):
            self._write_snap({"task_id": "T1", "target_file": "continuity.py",
                              "task_old_text": "old", "task_new_text": "new"})
            t = self._exec(post_result=post)
            t._si_queue_mark_done = MagicMock()
            result = t._maybe_autocomplete_apprentice("RESEARCH: fixture")
            self.assertIn(post, result)
            t._si_queue_mark_done.assert_not_called()

    def test_embedded_success_in_failure_is_not_completion(self):
        os.environ["ASTRA_APPRENTICE_AUTO_AFTER"] = "1"
        self._write_snap({"task_id": "T1", "target_file": "continuity.py",
                          "task_old_text": "old", "task_new_text": "new"})
        t = self._exec(post_result="ERROR: previously said SUCCESS but failed")
        t._si_queue_mark_done = MagicMock()
        t._maybe_autocomplete_apprentice("RESEARCH: fixture")
        t._si_queue_mark_done.assert_not_called()
