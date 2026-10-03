import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import activities
import activity_evidence
from flask import Flask
from people_api import blueprint
import activity_api  # noqa: F401 - registers routes on the shared blueprint


class ActivityEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = patch("activities.PATH", Path(self.temp.name) / "activities.sqlite3")
        self.path.start()
        self.addCleanup(self.path.stop)

    def test_trace_keeps_recorded_outcome_separate_from_verification(self):
        item = activities.create("Notebook", "Test a flow", notebook="Observed artifact",
                                 next_step="Review result")
        done = activities.change(item["id"], 1, "finish", outcome="It appeared to work")
        report = activity_evidence.trace(done["id"])
        self.assertEqual(report["final_state"], "completed")
        self.assertEqual(report["outcome"], "It appeared to work")
        self.assertEqual(report["evidence_status"]["recorded_outcome"], "present")
        self.assertEqual(report["evidence_status"]["independent_outcome_verification"], "missing")

    def test_tool_exposes_the_same_trace(self):
        item = activities.create("Tool flow", "Inspect", notebook="Artifact")
        activities.change(item["id"], 1, "finish", outcome="Recorded result")
        import json
        report = json.loads(activities.tool("evidence", item["id"]))
        self.assertEqual(report["activity_id"], item["id"])
        self.assertEqual(report["evidence_status"]["independent_outcome_verification"], "missing")


if __name__ == "__main__":
    unittest.main()
