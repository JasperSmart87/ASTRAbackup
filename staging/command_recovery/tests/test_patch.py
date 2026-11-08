"""The integration copy syntax-checks and preserves the authoritative bytes."""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "integrate"))

from apply_staged_dream_patch import (  # noqa: E402
    PREIMAGE_SHA256,
    patched_bytes,
    syntax_check,
    unified_diff,
)

DREAM = ROOT / "vendor/exact_src/dream.py"


class PatchTests(unittest.TestCase):
    def test_preimage_and_syntax(self) -> None:
        original = DREAM.read_bytes()
        self.assertEqual(hashlib.sha256(original).hexdigest(), PREIMAGE_SHA256)
        self.assertFalse(original.startswith(b"\xef\xbb\xbf"))
        self.assertNotIn(b"\r\n", original)
        patched = patched_bytes(original)
        self.assertNotEqual(patched, original)
        self.assertFalse(patched.startswith(b"\xef\xbb\xbf"))
        self.assertNotIn(b"\r\n", patched)
        self.assertIn(b"ASTRA_RESOLVE_FINAL_COMMAND", patched)
        self.assertIn(b"ASTRA_CAPTURE_RAW_ANSWERS", patched)
        syntax_check(original)
        # The inline recovery remains, indented under the legacy branch.
        self.assertIn(b"thought_frame = parse_thought_frame(raw_response)", patched)
        self.assertIn(b'os.environ.get("ASTRA_EXP_NAME_ONLY_OWN_CODE")', patched)
        old_lines = original.decode("utf-8").splitlines()
        new_lines = patched.decode("utf-8").splitlines()
        self.assertEqual(new_lines[:10123], old_lines[:10123])
        self.assertEqual(new_lines[-20:], old_lines[-20:])
        self.assertIn("_astra_sent_prompt = _fit_architect_prompt(step_prompt, None)", patched.decode())
        self.assertIn("_astra_sent_tools = _schemas", patched.decode())
        self.assertIn("tools=_astra_sent_tools", patched.decode())
        self.assertIn("unfitted_prompt=step_prompt", patched.decode())
        for start, end in ((10198, 10333), (10622, 10649)):
            indented = [line if line.strip() == "" else "    " + line for line in old_lines[start - 1:end]]
            first = next(line for line in indented if line.strip())
            at = new_lines.index(first)
            self.assertEqual(new_lines[at:at + len(indented)], indented)

    def test_hash_guard_rejects_a_different_file(self) -> None:
        mutated = DREAM.read_bytes().replace(b"thought_frame", b"thought_framE", 1)
        with self.assertRaises(SystemExit):
            patched_bytes(mutated)

    def test_import_time_verb_flags_need_a_fresh_interpreter(self) -> None:
        vendor = ROOT / "vendor/exact_src"
        script = (
            "import os, command_model\n"
            "print('SELF_MODEL' in command_model.KNOWN_VERBS)\n"
            "print('NOTEBOOK' in command_model.KNOWN_VERBS)\n"
        )
        clean = os.environ.copy()
        clean["PYTHONPATH"] = str(vendor)
        clean["PYTHONDONTWRITEBYTECODE"] = "1"
        for key in ("ASTRA_SELF_MODEL", "ASTRA_TIMELINE_NOTEBOOK", "ASTRA_TIMELINE_ASK",
                    "ASTRA_OPEN_TOOLS", "ASTRA_SELF_JUDGMENT"):
            clean.pop(key, None)
        base = subprocess.run(
            [sys.executable, "-c", script],
            cwd=vendor,
            env=clean,
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(base.stdout.splitlines(), ["False", "True"])
        changed = subprocess.run(
            [sys.executable, "-c", script],
            cwd=vendor,
            env={
                **os.environ,
                "PYTHONPATH": str(vendor),
                "PYTHONDONTWRITEBYTECODE": "1",
                "ASTRA_SELF_MODEL": "1",
                "ASTRA_TIMELINE_NOTEBOOK": "0",
            },
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(changed.stdout.splitlines(), ["True", "False"])

    def test_committed_diff_matches_the_builder(self) -> None:
        diff_path = ROOT / "integrate/dream_resolve.patch"
        expected = unified_diff(DREAM.read_bytes())
        if not diff_path.exists():
            diff_path.write_text(expected, encoding="utf-8", newline="\n")
        self.assertEqual(diff_path.read_text(encoding="utf-8"), expected)


if __name__ == "__main__":
    unittest.main()
