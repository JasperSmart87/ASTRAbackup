"""Launcher must be loud when the Discord voice preflight fails (20261203).

Builds a throwaway Astra root whose fake astra_voice/astra_discord modules stand in for the real ones
(``python -m`` resolves from the launcher's working directory), so no real bot, model or credential is touched.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

LAUNCHER = Path(__file__).resolve().parents[1] / "tools" / "start_discord_bridge.ps1"


def _run(root: Path, voice_code: int, voice_line: str):
    (root / "astra_discord.py").write_text(
        "import sys\nsys.exit(0)\n", encoding="utf-8")
    pkg = root / "astra_voice"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    (pkg / "__main__.py").write_text(textwrap.dedent(f"""
        print({voice_line!r})
        raise SystemExit({voice_code})
    """), encoding="utf-8")
    env = dict(os.environ)
    env.update({"ASTRA_DISCORD": "1", "ASTRA_DISCORD_VOICE": "1", "ASTRA_DISCORD_CHANNELS": "general",
                "ASTRA_DISCORD_BOT_TOKEN": "test-not-real", "DISCORD_BOT_TOKEN": "test-not-real"})
    return subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(LAUNCHER),
         "-Root", str(root), "-MainPython", sys.executable, "-CheckOnly"],
        capture_output=True, text=True, env=env, timeout=120)


@unittest.skipUnless(sys.platform == "win32", "launcher is PowerShell on Windows")
class VoicePreflightLoudTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="voice_preflight_"))
        self.root = self.tmp / "ASTRA-main"
        self.root.mkdir()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_failed_preflight_logs_error_and_keeps_text_fallback(self):
        r = _run(self.root, 2, "NO STT model: no models--Systran--faster-whisper-base in the hub cache")
        log = (self.root / "logs" / "astra.log").read_text(encoding="utf-8")
        self.assertIn("ERROR", log)
        self.assertIn("[VOICE] preflight FAILED: NO STT model", log)
        self.assertIn("TEXT-ONLY", log)
        state = self.root / "astra_workspace" / "discord" / "VOICE_PREFLIGHT_FAILED.txt"
        self.assertTrue(state.exists())
        self.assertIn("faster-whisper-base", state.read_text(encoding="utf-8"))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)  # text fallback still starts
        self.assertIn("Ready: astra_discord", r.stdout)

    def test_passing_preflight_clears_the_failure_file(self):
        state = self.root / "astra_workspace" / "discord" / "VOICE_PREFLIGHT_FAILED.txt"
        state.parent.mkdir(parents=True)
        state.write_text("old failure", encoding="utf-8")
        r = _run(self.root, 0, "READY -- the voice stack is in place")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse(state.exists())
        self.assertIn("Ready: astra_voice", r.stdout)
        log = (self.root / "logs" / "astra.log").read_text(encoding="utf-8")
        self.assertIn("[VOICE] preflight OK", log)
        self.assertNotIn("preflight FAILED", log)


if __name__ == "__main__":
    unittest.main()