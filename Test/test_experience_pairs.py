"""No live Astra records are opened or changed by these extractor tests."""
import json
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest

import experience_pairs as ep


class ExperiencePairsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.journal = Path(self.tmp.name) / "turns.sqlite3"
        self.activities = Path(self.tmp.name) / "activities.sqlite3"
        with closing(sqlite3.connect(self.journal)) as db, db:
            db.execute("CREATE TABLE turns (id TEXT PRIMARY KEY, at REAL, data TEXT)")
        with closing(sqlite3.connect(self.activities)) as db, db:
            db.execute("CREATE TABLE events (id TEXT PRIMARY KEY, activity TEXT, revision INTEGER, data TEXT)")

    def snapshot(self, revision, *, notebook="note", title="Drawing"):
        return {"id": "activity-1", "revision": revision, "title": title,
                "purpose": "Practice drawing", "notebook": notebook, "next_step": "Continue",
                "state": "active", "outcome": "", "created_at": 90.0,
                "updated_at": 99.0 + revision}

    def event(self, snapshot, action, at=100.0):
        event = {"id": f"event-{snapshot['revision']}", "activity": snapshot["id"],
                 "revision": snapshot["revision"], "action": action, "at": at,
                 "snapshot": snapshot}
        with closing(sqlite3.connect(self.activities)) as db, db:
            db.execute("INSERT INTO events VALUES (?,?,?,?)",
                       (event["id"], snapshot["id"], snapshot["revision"], json.dumps(event)))

    def turn(self, receipts, *, identity="turn-1", origin="human turn", completed=True):
        turn = {"id": identity, "at": 99.0, "updated_at": 110.0,
                "origin": origin, "completed": completed,
                "request": "Please keep working on the drawing.", "receipts": receipts}
        with closing(sqlite3.connect(self.journal)) as db, db:
            db.execute("INSERT INTO turns VALUES (?,?,?)", (identity, turn["at"], json.dumps(turn)))

    def pairs(self, **kwargs):
        return ep.extract_pairs(self.journal, self.activities, **kwargs)

    def test_create_requires_matching_persisted_event(self):
        snap = self.snapshot(1)
        self.event(snap, "created")
        receipt = {"arguments": {"action": "create_activity"},
                   "tool_arguments": {"title": "Drawing", "purpose": "Practice drawing"},
                   "success": True, "result": snap}
        self.turn([receipt])
        pairs = self.pairs()
        self.assertEqual(len(pairs), 1)
        self.assertEqual(pairs[0]["kind"], "adaptation")
        self.assertEqual(pairs[0]["evidence"]["event_id"], "event-1")
        self.assertTrue(ep.score_completion(pairs[0], pairs[0]["completion"])["exact"])
        self.assertFalse(ep.score_completion(pairs[0], '{"tool":"create_activity","arguments":{}}')["exact"])

    def test_success_flag_alone_or_wrong_snapshot_never_becomes_pair(self):
        snap = self.snapshot(1)
        self.event(snap, "created")
        receipt = {"arguments": {"action": "create_activity"},
                   "tool_arguments": {"title": "Drawing", "purpose": "Practice drawing"},
                   "success": True, "result": dict(snap, notebook="claim without saved evidence")}
        self.turn([receipt])
        self.assertEqual(self.pairs(), [])
        self.assertEqual(ep.extract_pairs(self.journal, Path(self.tmp.name) / "missing.sqlite3"), [])

    def test_update_needs_prior_verified_read_and_next_committed_revision(self):
        old, new = self.snapshot(1), self.snapshot(2, notebook="note\n\nnew mark")
        self.event(old, "created", at=90.0)
        self.event(new, "save", at=102.0)
        read = {"arguments": {"action": "read_activity"}, "tool_arguments": {"identity": "activity-1"},
                "success": True, "result": dict(old, current_revision=1, snapshot_kind="current")}
        change = {"arguments": {"action": "update_activity"},
                  "tool_arguments": {"identity": "activity-1", "revision": 1,
                                     "action": "append", "notebook": "new mark"},
                  "success": True, "result": new}
        self.turn([read, change])
        pairs = self.pairs()
        self.assertEqual(len(pairs), 1)
        self.assertEqual(json.loads(pairs[0]["completion"])["tool"], "update_activity")
        self.assertIn("prior_verified_activity", json.loads(pairs[0]["prompt"]))

    def test_no_update_without_prior_read_even_if_saved(self):
        old, new = self.snapshot(1), self.snapshot(2)
        self.event(old, "created", at=90.0)
        self.event(new, "save", at=102.0)
        self.turn([{"arguments": {"action": "update_activity"},
                    "tool_arguments": {"identity": "activity-1", "revision": 1, "action": "save"},
                    "success": True, "result": new}])
        self.assertEqual(self.pairs(), [])

    def test_failed_then_corrected_call_is_recovery_pair(self):
        old, new = self.snapshot(1), self.snapshot(2)
        self.event(old, "created", at=90.0)
        self.event(new, "save", at=102.0)
        read = {"arguments": {"action": "read_activity"}, "success": True, "result": old}
        failed = {"call": {"name": "update_activity", "arguments": json.dumps(
            {"identity": "activity-1", "revision": 0, "action": "save"})},
                  "success": False, "error": "The activity changed. Read the current version."}
        fixed = {"arguments": {"action": "update_activity"},
                 "tool_arguments": {"identity": "activity-1", "revision": 1, "action": "save"},
                 "success": True, "result": new}
        self.turn([read, failed, fixed])
        pair = self.pairs()[0]
        self.assertEqual(pair["subtype"], "recovery")
        self.assertIn("failed_attempt", json.loads(pair["prompt"]))

    def test_incomplete_or_solo_excluded_by_default(self):
        snap = self.snapshot(1)
        self.event(snap, "created")
        receipt = {"arguments": {"action": "create_activity"},
                   "tool_arguments": {"title": "Drawing", "purpose": "Practice drawing"},
                   "success": True, "result": snap}
        self.turn([receipt], identity="incomplete", completed=False)
        self.turn([receipt], identity="solo", origin="solo activity continuation")
        self.assertEqual(self.pairs(), [])
        self.assertEqual(len(self.pairs(include_solo=True)), 1)

    def test_split_holds_all_revisions_of_one_activity_together(self):
        base = {"kind": "adaptation", "evidence": {"activity_id": "same"}}
        one = dict(base, completion="1")
        two = dict(base, completion="2")
        train, held = ep.split_held_out([one, two], percent=50)
        self.assertIn(len(train), (0, 2))
        self.assertIn(len(held), (0, 2))
        self.assertEqual(len(train) + len(held), 2)


if __name__ == "__main__":
    unittest.main()
