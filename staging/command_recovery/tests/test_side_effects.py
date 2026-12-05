"""Importing and resolving must not open the network or write outside scratch."""

from __future__ import annotations

import importlib
import os
import sys
import unittest
from pathlib import Path

from support import WriteGuard, scratch_dir


class SideEffectTests(unittest.TestCase):
    def test_import_and_resolve_do_not_write_or_connect(self) -> None:
        sys.dont_write_bytecode = True
        from astra_recovery.exact import load_exact
        mods = load_exact()
        scratch = scratch_dir("side")
        workspace = scratch / "ws"
        workspace.mkdir()
        (workspace / "notes.txt").write_text("lab\n", encoding="utf-8")
        # Drop cached package modules so the import itself is what we watch.
        for name in list(sys.modules):
            if name == "astra_recovery" or name.startswith("astra_recovery."):
                if name != "astra_recovery.exact":
                    sys.modules.pop(name, None)
        with WriteGuard() as guard:
            import astra_recovery
            import astra_recovery.resolve
            import astra_recovery.capture
            import astra_recovery.replay
            importlib.reload(astra_recovery.resolve)
            recovery = astra_recovery.resolve_final_command(
                "FINAL COMMAND: READ: notes.txt\n",
                workspace=str(workspace),
                history=[],
                flags={"ASTRA_FINAL_COMMAND_RUNS": "1", "ASTRA_ACTOR_COUPLING": "0"},
                actor_select=lambda _raw, command: command,
                project_step=1,
                project_title="lab",
                after_thought=lambda _thought: "...",
                parse_thought_frame=mods["thought_frame"].parse_thought_frame,
                pick_last_legal_command=mods["thought_frame"]._pick_last_legal_command,
                lift_bare_verb_command=mods["command_model"].lift_bare_verb_command,
                json_command=mods["forge_facts"].json_command,
                json_experiment=mods["command_model"].json_experiment,
                reconstruct=mods["command_tools"].reconstruct,
                refused_tool_history=mods["command_tools"].refused_tool_history,
                own_code_command=mods["exp_name_only"].own_code_command,
                preflight_command=mods["command_model"].preflight_command,
            )
        self.assertEqual(guard.writes, [])
        self.assertEqual(guard.connects, [])
        self.assertEqual(recovery.command, "READ: notes.txt")
        self.assertIsNone(recovery.early)
        # Capture stays off and does not create a file.
        os.environ.pop("ASTRA_CAPTURE_RAW_ANSWERS", None)
        os.environ.pop("ASTRA_RAW_ANSWER_PATH", None)
        self.assertIsNone(astra_recovery.capture.capture_raw_answer(
            raw_response="raw",
            prompt="prompt",
            system="system",
            temperature=0.4,
            max_tokens=32,
            path=str(scratch / "should-not-exist.jsonl"),
        ))
        self.assertFalse((scratch / "should-not-exist.jsonl").exists())

    def test_capture_writes_full_text_only_when_enabled(self) -> None:
        scratch = scratch_dir("capture")
        target = scratch / "raw.jsonl"
        os.environ["ASTRA_CAPTURE_RAW_ANSWERS"] = "1"
        os.environ.pop("ASTRA_RAW_ANSWER_PATH", None)
        try:
            with self.assertRaises(RuntimeError):
                from astra_recovery.capture import capture_raw_answer
                capture_raw_answer(
                    raw_response="the raw answer",
                    prompt="the full prompt",
                    system="the system",
                    temperature=0.4,
                    max_tokens=8192,
                )
            self.assertFalse(target.exists())
            os.environ["ASTRA_RAW_ANSWER_PATH"] = str(target)
            written = capture_raw_answer(
                raw_response="the raw answer",
                prompt="the fitted prompt",
                unfitted_prompt="the step prompt",
                system="the system",
                temperature=0.4,
                max_tokens=8192,
                tools=[{"type": "function", "function": {"name": "READ"}}],
                request_kind="tools",
            )
        finally:
            os.environ.pop("ASTRA_CAPTURE_RAW_ANSWERS", None)
            os.environ.pop("ASTRA_RAW_ANSWER_PATH", None)
        self.assertEqual(written, str(target))
        text = target.read_text(encoding="utf-8")
        self.assertIn("the raw answer", text)
        self.assertIn("the fitted prompt", text)
        self.assertIn("the step prompt", text)
        self.assertIn("the system", text)
        self.assertIn('"name": "READ"', text)
        self.assertIn("Hashes alone are not replayable", text)

    def test_no_code_execution_of_a_recovered_experiment(self) -> None:
        scratch = scratch_dir("noexec")
        marker = scratch / "executed.txt"
        raw = (
            "FINAL COMMAND: EXPERIMENT: heat | "
            "open(r'%s','w').write('ran')\n" % marker
        )
        from astra_recovery.exact import load_exact
        from astra_recovery.resolve import resolve_final_command
        mods = load_exact()
        recovery = resolve_final_command(
            raw,
            workspace=str(scratch),
            flags={"ASTRA_ACTOR_COUPLING": "0"},
            actor_select=lambda _raw, command: command,
            project_step=1,
            project_title="lab",
            after_thought=lambda _thought: "...",
            parse_thought_frame=mods["thought_frame"].parse_thought_frame,
            lift_bare_verb_command=mods["command_model"].lift_bare_verb_command,
            json_command=mods["forge_facts"].json_command,
            json_experiment=mods["command_model"].json_experiment,
            preflight_command=mods["command_model"].preflight_command,
            own_code_command=mods["exp_name_only"].own_code_command,
        )
        self.assertIn("open(", recovery.command or "")
        self.assertFalse(marker.exists())


if __name__ == "__main__":
    unittest.main()
