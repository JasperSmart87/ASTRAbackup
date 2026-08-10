"""The aggregator's PRODUCTION evidence paths must point at real files.

Why this test exists
--------------------
tools/pattern_aggregator.py mines failure evidence from three sources. Two of
them silently resolved to nothing for weeks:

  * JOURNAL_PATH -> astra_workspace/cognitive_journal.txt, a file only the
    DEEP REFLECTION verb ever writes, and which does not exist here at all.
  * INTROSPECTION_PATH -> astra_workspace/introspection_log.jsonl, while
    omega_bridge writes it to the PROJECT ROOT and loom.py reads it from there.

With both dead, `_journal_blobs()` returned [], `propose()` could never build a
single SI proposal, and continuity._si_from_patterns — whose guard correctly
refuses to elevate anything without live journal evidence — could never elevate.
The visible symptom was the opposite of alarming: the report cheerfully printed
"(none found / journal empty)", which is indistinguishable from "no failures
happened", while ValueError was recurring 45 times in runs/*.log.

The existing suite could not catch this. test_aggregator_emits_queue.py
mock.patches JOURNAL_PATH and INTROSPECTION_PATH to a temp workspace, so it
verifies the parsing logic while being structurally blind to the paths actually
shipped. This test deliberately does NOT patch anything.
"""
from __future__ import annotations

import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
for _p in (_ROOT, os.path.join(_ROOT, "tools")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import pattern_aggregator as pa  # noqa: E402


class EvidencePathsAreReal(unittest.TestCase):
    def test_at_least_one_evidence_source_resolves(self):
        """Not every source must exist, but they cannot ALL be dead."""
        sources = {
            "journal": pa.JOURNAL_PATH.exists(),
            "introspection": pa.INTROSPECTION_PATH.exists(),
            "run_logs": bool(pa._run_log_paths()),
        }
        self.assertTrue(
            any(sources.values()),
            "every failure-evidence source is missing, so the recovery "
            f"pipeline is blind: {sources}",
        )

    def test_introspection_path_matches_where_it_is_written(self):
        """loom.py reads project root; omega_bridge writes project root."""
        self.assertEqual(
            pa.INTROSPECTION_PATH.parent.resolve(),
            pa.PROJECT.resolve(),
            "INTROSPECTION_PATH must sit at the project root, matching "
            "loom.py and omega_bridge; a workspace/ path never resolves",
        )

    def test_missing_sources_are_reported_not_swallowed(self):
        """A pipeline must distinguish 'no failures' from 'cannot see'."""
        self.assertTrue(
            hasattr(pa, "missing_sources"),
            "pattern_aggregator must expose missing_sources() so an absent "
            "evidence file is reported rather than read as an empty result",
        )
        self.assertIsInstance(pa.missing_sources(), list)

    def test_live_evidence_actually_yields_exceptions(self):
        """The end-to-end claim: real evidence reaches the miner.

        Guarded so a clean machine with no failure history does not fail the
        suite — it only asserts that IF evidence exists, it is being read.
        """
        if not pa._run_log_paths() and not pa.JOURNAL_PATH.exists():
            self.skipTest("no runtime evidence on this machine")
        found = pa._mine_journal(top_n=5)
        self.assertTrue(
            found,
            "evidence files exist but _mine_journal extracted nothing — the "
            "miner is not reading the sources it selected",
        )


if __name__ == "__main__":
    unittest.main()
