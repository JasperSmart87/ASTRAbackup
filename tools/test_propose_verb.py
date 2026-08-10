#!/usr/bin/env python3
"""
test_propose_verb.py — Integration test for the PROPOSE_VERB cognitive verb.

Tests the full propose → pending_verbs.json path and all guard clauses:
  - valid proposal writes an entry to pending_verbs.json
  - trust gate blocks at trust level < 2
  - duplicate verb name is rejected
  - malformed verb name is rejected

Standalone (no pytest):  python3 tools/test_propose_verb.py
Pytest-discoverable:     pytest tools/test_propose_verb.py
"""
from __future__ import annotations
import json
import sys
import tempfile
import unittest
from pathlib import Path

# ---------------------------------------------------------------------------
# Path setup
# ---------------------------------------------------------------------------
_TOOLS = Path(__file__).parent
_ROOT  = _TOOLS.parent
for p in (str(_ROOT), str(_TOOLS)):
    if p not in sys.path:
        sys.path.insert(0, p)


# ---------------------------------------------------------------------------
# Minimal stub that exposes _execute_architect_command without importing
# the full dream.py / Subconscious stack (which requires LM Studio, etc.)
# PROPOSE_VERB only reads self._root — nothing else from the mixin.
# ---------------------------------------------------------------------------
from dream_exec import ChainExecutorMixin  # noqa: E402


class _Stub(ChainExecutorMixin):
    """Bare-minimum host for ChainExecutorMixin in isolation."""

    def __init__(self, root: str):
        self._root = root
        # Silence any other attribute look-ups that might fire on init
        self.brain = None  # type: ignore[assignment]

    def exec(self, command: str) -> str:
        return self._execute_architect_command(command)


def _make_stub(tmp: Path, n_successful: int = 0) -> _Stub:
    """Return a stub with self_mod_history populated."""
    tools = tmp / "tools"
    tools.mkdir(exist_ok=True)
    if n_successful > 0:
        history = [{"file": "brain.py", "delta": 0.05}] * n_successful
        (tools / "self_mod_history.json").write_text(
            json.dumps(history), encoding="utf-8"
        )
    return _Stub(str(tmp))


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestProposeVerbTrustGate(unittest.TestCase):
    """PROPOSE_VERB must be blocked until trust level 2 (≥6 successful mods)."""

    def test_blocked_at_trust_0_no_history(self):
        with tempfile.TemporaryDirectory() as td:
            s = _make_stub(Path(td), n_successful=0)
            r = s.exec("PROPOSE_VERB: TEST_VERB | does something | sketch")
            self.assertIn("BLOCKED", r.upper(), f"expected BLOCKED, got: {r!r}")

    def test_blocked_at_trust_1_five_mods(self):
        # 5 mods → trust = 5 // 3 = 1 → still blocked
        with tempfile.TemporaryDirectory() as td:
            s = _make_stub(Path(td), n_successful=5)
            r = s.exec("PROPOSE_VERB: TEST_VERB | does something | sketch")
            self.assertIn("BLOCKED", r.upper(),
                          "5 successful mods → trust 1 → should still be blocked")

    def test_allowed_at_trust_2_six_mods(self):
        # 6 mods → trust = 6 // 3 = 2 → unlocked
        with tempfile.TemporaryDirectory() as td:
            s = _make_stub(Path(td), n_successful=6)
            r = s.exec(
                "PROPOSE_VERB: SHIMMER | emit a gentle resonance observation | "
                "paper.add_note(payload)"
            )
            self.assertIn("SUCCESS", r.upper(),
                          f"6 mods should unlock trust 2, got: {r!r}")

    def test_blocked_message_includes_trust_level(self):
        with tempfile.TemporaryDirectory() as td:
            s = _make_stub(Path(td), n_successful=0)
            r = s.exec("PROPOSE_VERB: GLOW | test | sketch")
            self.assertIn("trust", r.lower())
            self.assertIn("0", r)  # current trust shown


class TestProposeVerbValidation(unittest.TestCase):
    """Malformed verb names and payloads must be rejected before writing anything."""

    def _stub(self, td: str) -> _Stub:
        return _make_stub(Path(td), n_successful=6)

    def test_missing_pipe_returns_format_error(self):
        with tempfile.TemporaryDirectory() as td:
            r = self._stub(td).exec("PROPOSE_VERB: SOMEVERB")
            self.assertIn("ERROR", r.upper())
            self.assertIn("format", r.lower())

    def test_digit_starting_name_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            r = self._stub(td).exec("PROPOSE_VERB: 1BADNAME | description | sketch")
            self.assertIn("ERROR", r.upper(),
                          "digit-starting name must be rejected")

    def test_lowercase_name_normalised_to_uppercase(self):
        # The handler does .upper() so lowercase becomes a valid uppercase name
        with tempfile.TemporaryDirectory() as td:
            r = self._stub(td).exec("PROPOSE_VERB: shimmer | description | sketch")
            # After .upper() it becomes SHIMMER which is valid → SUCCESS
            self.assertIn("SUCCESS", r.upper(),
                          f"lowercase should be normalised to SHIMMER, got: {r!r}")

    def test_too_long_name_rejected(self):
        # Max 25 chars — construct a 26-char uppercase name
        long_name = "A" * 26
        with tempfile.TemporaryDirectory() as td:
            r = self._stub(td).exec(f"PROPOSE_VERB: {long_name} | desc | sketch")
            self.assertIn("ERROR", r.upper(),
                          f"26-char name should be rejected, got: {r!r}")

    def test_valid_name_with_digits_and_underscores(self):
        with tempfile.TemporaryDirectory() as td:
            r = self._stub(td).exec("PROPOSE_VERB: VERB_2_TEST | description | sketch")
            self.assertIn("SUCCESS", r.upper(),
                          f"VERB_2_TEST is a valid name, got: {r!r}")


class TestProposeVerbPersistence(unittest.TestCase):
    """Accepted proposals must write a well-formed entry to pending_verbs.json."""

    def test_creates_pending_verbs_json(self):
        with tempfile.TemporaryDirectory() as td:
            _make_stub(Path(td), n_successful=6).exec(
                "PROPOSE_VERB: GLIMMER | surface a subtle pattern | paper.add_note(payload)"
            )
            pv = Path(td) / "tools" / "pending_verbs.json"
            self.assertTrue(pv.exists(), "pending_verbs.json must be created")
            entries = json.loads(pv.read_text())
            self.assertEqual(len(entries), 1)
            self.assertEqual(entries[0]["name"], "GLIMMER")

    def test_entry_has_required_fields(self):
        with tempfile.TemporaryDirectory() as td:
            _make_stub(Path(td), n_successful=6).exec(
                "PROPOSE_VERB: RESONATE | express alignment | sketch here"
            )
            entry = json.loads(
                (Path(td) / "tools" / "pending_verbs.json").read_text()
            )[0]
            self.assertEqual(entry["status"], "pending")
            self.assertIsNone(entry["eval_test"])
            for field in ("name", "description", "handler_sketch", "proposed_at"):
                self.assertIn(field, entry, f"missing field: {field}")

    def test_duplicate_name_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            s = _make_stub(Path(td), n_successful=6)
            r1 = s.exec("PROPOSE_VERB: FLICKER | first | sketch")
            self.assertIn("SUCCESS", r1.upper())
            r2 = s.exec("PROPOSE_VERB: FLICKER | second attempt | sketch2")
            # Duplicate must not produce SUCCESS
            self.assertNotIn("SUCCESS", r2.upper(),
                             "duplicate verb should be rejected")
            self.assertIn("FLICKER", r2)
            # File must still have only one entry
            entries = json.loads(
                (Path(td) / "tools" / "pending_verbs.json").read_text()
            )
            self.assertEqual(len(entries), 1)

    def test_multiple_proposals_accumulate(self):
        with tempfile.TemporaryDirectory() as td:
            s = _make_stub(Path(td), n_successful=9)
            s.exec("PROPOSE_VERB: ALPHA | first verb | sketch")
            s.exec("PROPOSE_VERB: BETA | second verb | sketch")
            entries = json.loads(
                (Path(td) / "tools" / "pending_verbs.json").read_text()
            )
            names = [e["name"] for e in entries]
            self.assertIn("ALPHA", names)
            self.assertIn("BETA", names)
            self.assertEqual(len(entries), 2)

    def test_success_message_guides_next_steps(self):
        """Success response must direct ASTRA toward writing an eval test."""
        with tempfile.TemporaryDirectory() as td:
            r = _make_stub(Path(td), n_successful=6).exec(
                "PROPOSE_VERB: BEACON | highlight key finding | sketch"
            )
            self.assertIn("self_eval_astra_ext", r,
                          "must reference self_eval_astra_ext.json")
            self.assertIn("pending_verbs.json", r,
                          "must reference pending_verbs.json")
            self.assertIn("BEACON", r)


# ---------------------------------------------------------------------------
# Standalone runner
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()
    for cls in [
        TestProposeVerbTrustGate,
        TestProposeVerbValidation,
        TestProposeVerbPersistence,
    ]:
        suite.addTests(loader.loadTestsFromTestCase(cls))
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    sys.exit(0 if result.wasSuccessful() else 1)
