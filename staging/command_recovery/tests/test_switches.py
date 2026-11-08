"""Hermetic defaults and the observed jaspie switch snapshot.

The isolated suite must not read inherited ASTRA_* values. The snapshot suite
runs in a fresh interpreter whose environment was built from the snapshot,
so import-time flags such as ASTRA_SELF_MODEL are real.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from support import compare, run_both

from astra_recovery.replay import ReplayError, replay_record
from astra_recovery.switches import (
    code_defaults,
    jaspie_observed,
    load_snapshot,
    mismatches,
)

_ROOT = Path(__file__).resolve().parents[1]
_DEFAULTS = _ROOT / "snapshots" / "code-defaults.json"
_JASPIE = _ROOT / "snapshots" / "jaspie-observed-2026-11-08.json"


class SwitchSnapshotTests(unittest.TestCase):
    def test_files_match_the_builders_and_keep_unset_distinct(self) -> None:
        defaults = code_defaults()
        jaspie = jaspie_observed()
        self.assertEqual(load_snapshot(_DEFAULTS).sha256(), defaults.sha256())
        self.assertEqual(load_snapshot(_JASPIE).sha256(), jaspie.sha256())
        self.assertNotEqual(defaults.sha256(), jaspie.sha256())
        observed = jaspie.effective()
        self.assertTrue(observed["ASTRA_SELF_MODEL"]["enabled"])
        self.assertEqual(observed["ASTRA_SELF_MODEL"]["raw"], "1")
        self.assertTrue(observed["ASTRA_EXP_NAME_ONLY_OWN_CODE"]["enabled"])
        self.assertTrue(observed["ASTRA_EXP_TRUE_FACTS"]["enabled"])
        for name in (
            "ASTRA_RESOLVE_FINAL_COMMAND",
            "ASTRA_CAPTURE_RAW_ANSWERS",
            "ASTRA_JSON_CMD_SHAPES",
            "ASTRA_ARCH_PROSE_FIRST",
            "ASTRA_RECORD_PARSE_SOFT",
        ):
            self.assertTrue(observed[name]["unset"], name)
            self.assertIsNone(observed[name]["raw"], name)
        # Unset is not one shared boolean. These readers disagree on the default.
        self.assertTrue(observed["ASTRA_ARCH_PROSE_FIRST"]["enabled"])
        self.assertTrue(observed["ASTRA_JSON_CMD_SHAPES"]["enabled"])
        self.assertFalse(observed["ASTRA_RECORD_PARSE_SOFT"]["enabled"])
        self.assertFalse(observed["ASTRA_RESOLVE_FINAL_COMMAND"]["enabled"])
        self.assertFalse(observed["ASTRA_CAPTURE_RAW_ANSWERS"]["enabled"])
        self.assertFalse(code_defaults().effective()["ASTRA_SELF_MODEL"]["enabled"])

    def test_snapshot_rejects_unknown_or_incomplete_keys(self) -> None:
        document = json.loads(_DEFAULTS.read_text(encoding="utf-8"))
        document["switches"]["ASTRA_NOT_A_RECOVERY_SWITCH"] = "1"
        path = Path(tempfile.mkdtemp()) / "extra.json"
        path.write_text(json.dumps(document), encoding="utf-8")
        with self.assertRaises(ValueError):
            load_snapshot(path)
        del document["switches"]["ASTRA_NOT_A_RECOVERY_SWITCH"]
        del document["switches"]["ASTRA_SELF_MODEL"]
        path.write_text(json.dumps(document), encoding="utf-8")
        with self.assertRaises(ValueError):
            load_snapshot(path)

    def test_inherited_call_time_switches_do_not_change_isolated_cases(self) -> None:
        workspace = tempfile.mkdtemp(prefix="astra-hermetic-")
        os.environ["ASTRA_RECORD_PARSE_SOFT"] = "1"
        os.environ["ASTRA_EXP_NAME_ONLY_OWN_CODE"] = "1"
        os.environ["ASTRA_EXP_TRUE_FACTS"] = "1"
        try:
            name_only = dict(
                name="hermetic_name_only",
                workspace=workspace,
                raw="CANDIDATE ACTIONS:\n1. EXPERIMENT: heat | print(1)\nFINAL COMMAND: EXPERIMENT: heat\n",
            )
            left, right, _a, _b = run_both(name_only)
            compare(left, right)
            self.assertNotIn("print(1)", right["command"])
            missing = dict(
                name="hermetic_record",
                workspace=workspace,
                raw="FINAL COMMAND: RECORD: C1\n",
            )
            left, right, _a, _b = run_both(missing)
            compare(left, right)
            self.assertEqual(right["error_type"], "ReceiptError")
            plain = dict(
                name="hermetic_plain",
                workspace=workspace,
                raw="FINAL COMMAND: READ: notes.txt\n",
            )
            _left, right, _a, _b = run_both(plain)
            self.assertEqual(right["candidates"], [])
        finally:
            os.environ.pop("ASTRA_RECORD_PARSE_SOFT", None)
            os.environ.pop("ASTRA_EXP_NAME_ONLY_OWN_CODE", None)
            os.environ.pop("ASTRA_EXP_TRUE_FACTS", None)

    def test_replay_refuses_inherited_mismatch_and_records_a_replacement(self) -> None:
        workspace = Path(tempfile.mkdtemp(prefix="astra-switch-replay-"))
        (workspace / "notes.txt").write_text("lab\n", encoding="utf-8")
        record = {
            "prompt": "FINAL COMMAND: READ: notes.txt\n",
            "system": "system",
            "temperature": 0.0,
            "max_tokens": 8,
        }
        os.environ["ASTRA_RECORD_PARSE_SOFT"] = "1"
        try:
            with self.assertRaises(ReplayError) as raised:
                replay_record(
                    record,
                    server="http://127.0.0.1:9/v1/chat/completions",
                    switches=code_defaults(),
                    workspace=workspace,
                    response={"choices": [{"message": {"content": "READ: notes.txt"}}]},
                )
            self.assertIn("ASTRA_RECORD_PARSE_SOFT", str(raised.exception))
            self.assertIn("process='1'", str(raised.exception))
            self.assertIn("snapshot=None", str(raised.exception))
            result = replay_record(
                record,
                server="http://127.0.0.1:9/v1/chat/completions",
                switches=code_defaults(),
                workspace=workspace,
                replace_inherited=True,
                response={"choices": [{"message": {"content": "FINAL COMMAND: READ: notes.txt\n"}}]},
            )
            # The replacement is restored when replay returns.
            self.assertEqual(os.environ.get("ASTRA_RECORD_PARSE_SOFT"), "1")
        finally:
            os.environ.pop("ASTRA_RECORD_PARSE_SOFT", None)
        self.assertTrue(result["switches"]["replaced_inherited"])
        self.assertTrue(any("ASTRA_RECORD_PARSE_SOFT" in row for row in result["switches"]["inherited_mismatches"]))
        self.assertEqual(result["switches"]["file_sha256"], code_defaults().sha256())
        self.assertEqual(result["command"], "READ: notes.txt")
        self.assertFalse(result["dispatched"])

    def test_import_time_cache_is_not_rewritten(self) -> None:
        script = (
            "import os, sys\n"
            "sys.path.insert(0, sys.argv[1])\n"
            "os.environ['ASTRA_RECOVERY_KEEP_SWITCHES'] = '1'\n"
            "os.environ.pop('ASTRA_SELF_MODEL', None)\n"
            "from astra_recovery.exact import load_exact\n"
            "from astra_recovery.replay import ReplayError, ensure_vendored\n"
            "from astra_recovery.switches import jaspie_observed\n"
            "load_exact()\n"
            "os.environ['ASTRA_SELF_MODEL'] = '1'\n"
            "try:\n"
            "    ensure_vendored(jaspie_observed().import_time())\n"
            "except ReplayError as exc:\n"
            "    print('refused')\n"
            "    print('ASTRA_SELF_MODEL' in str(exc))\n"
            "else:\n"
            "    print('accepted')\n"
        )
        env = os.environ.copy()
        for key in list(env):
            if key.startswith("ASTRA_"):
                env.pop(key, None)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        ran = subprocess.run(
            [sys.executable, "-c", script, str(_ROOT)],
            cwd=_ROOT,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(ran.returncode, 0, ran.stderr)
        self.assertEqual(ran.stdout.splitlines(), ["refused", "True"])

    def test_jaspie_snapshot_in_a_fresh_interpreter(self) -> None:
        env = os.environ.copy()
        for key in list(env):
            if key.startswith("ASTRA_"):
                env.pop(key, None)
        snapshot = jaspie_observed()
        for key, value in snapshot.switches.items():
            if value is not None:
                env[key] = value
        env["ASTRA_RECOVERY_KEEP_SWITCHES"] = "1"
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        ran = subprocess.run(
            [sys.executable, str(_ROOT / "tests" / "snapshot_driver.py"), str(_JASPIE)],
            cwd=_ROOT,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(ran.returncode, 0, ran.stderr)
        report = json.loads(ran.stdout)
        self.assertTrue(report["self_model"])
        self.assertTrue(report["her_way_prose_first"])
        self.assertTrue(report["prose_first_enabled"])
        self.assertTrue(report["json_shapes_enabled"])
        self.assertFalse(report["record_soft_enabled"])
        self.assertIn("print(1)", report["cases"]["name_only"]["command"])
        self.assertTrue(report["cases"]["true_facts"]["candidates"])
        self.assertEqual(report["cases"]["record_missing"]["error_type"], "ReceiptError")
        self.assertIn("real", report["cases"]["json_before_lift"]["command"])
        self.assertNotIn("decoy", report["cases"]["json_before_lift"]["command"])
        self.assertEqual(mismatches(snapshot, {name: snapshot.switches[name] for name in snapshot.switches}), [])


if __name__ == "__main__":
    unittest.main()
