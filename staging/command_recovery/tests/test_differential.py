"""Differential tests: verbatim dream.py slice versus the staged resolver.

Expectations that name a command were checked against that slice. Where a
flag drops a multiline body, the test records the drop instead of treating
the kept body as unconditional.
"""

from __future__ import annotations

import ast
import os
import tempfile
import unittest
from pathlib import Path

from support import Critic, RaisingCritic, compare, load_exact, run_both

ROOT = Path(__file__).resolve().parents[1]


def _ws(files: dict[str, str] | None = None) -> str:
    path = Path(tempfile.mkdtemp(prefix="astra-recover-"))
    for rel, text in (files or {}).items():
        target = path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    return str(path)


def _frame(command: str, candidates: str = "1. RECORD: C1 | x=0.5 | experiment | ref") -> str:
    return (
        "OBSERVATION: the sealed run printed x=0.5 under that name\n"
        "HYPOTHESIS: the ratio stays below 1\n"
        "KNOWN FACTS: claim C1 is open and names x\n"
        "BLOCKER: none\n"
        "CANDIDATE ACTIONS:\n"
        f"{candidates}\n"
        "EXPECTED OUTCOME: the claim stores the named measurement\n"
        f"FINAL COMMAND: {command}\n"
    )


class DifferentialTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.mods = load_exact()
        cls.with_file = _ws({"notes.txt": "lab\n"})
        cls.empty = _ws()

    def _check(self, case: dict) -> dict:
        left, right, _a, _b = run_both(case)
        try:
            compare(left, right)
        except AssertionError as exc:
            raise AssertionError(f"{case['name']}: {exc}") from exc
        command = right.get("command") or ""
        for snippet in case.get("contains", ()):
            self.assertIn(snippet, command, case["name"])
        for snippet in case.get("excludes", ()):
            self.assertNotIn(snippet, command, case["name"])
        if "preflight_ok" in case and right["kind"] == "command":
            self.assertEqual(right["preflight"]["ok"], case["preflight_ok"], case["name"])
        if case.get("early_kind"):
            self.assertEqual(right.get("early_kind"), case["early_kind"], case["name"])
        if case.get("error_type"):
            self.assertEqual(right.get("error_type"), case["error_type"], case["name"])
        if case["name"] == "markdown_off":
            parsed = self.mods["command_model"].parse_command(command)
            self.assertEqual(parsed.verb, "HYPOTHESIZE")
        return right

    def test_verbatim_slices_match_dream_bytes(self) -> None:
        lines = (ROOT / "vendor/exact_src/dream.py").read_text(encoding="utf-8").splitlines()
        block1, block2 = self.mods["block1"], self.mods["block2"]
        self.assertEqual(block1.splitlines(), [line[8:] for line in lines[10197:10333]])
        self.assertEqual(block2.splitlines(), [line[8:] for line in lines[10621:10649]])
        actor = (ROOT / "astra_recovery/exact.py").read_text(encoding="utf-8")
        self.assertIn("def actor_source", actor)
        ast.parse(self.mods["block1"])
        ast.parse(self.mods["block2"])

    def test_matrix_and_flags(self) -> None:
        empty = self.empty
        noted = self.with_file
        cases = [
            dict(name="prose_record", workspace=empty, raw=_frame("RECORD: C1 | x=0.5 | experiment | ref"),
                 contains=("RECORD: C1 | x=0.5 | experiment | ref",), preflight_ok=True),
            dict(name="bold_final", workspace=empty,
                 raw="**FINAL COMMAND**: EXPERIMENT: heat | print(1)\n",
                 contains=("EXPERIMENT: heat | print(1)",), preflight_ok=True),
            dict(name="multiline_off", workspace=empty, flags={"ASTRA_CMD_PIPED_BODY": "0"},
                 raw="FINAL COMMAND:\nEXPERIMENT: heat |\nprint(1)\nprint(2)\n",
                 contains=("EXPERIMENT: heat |",), excludes=("print(2)",)),
            dict(name="multiline_on", workspace=empty, flags={"ASTRA_CMD_PIPED_BODY": "1"},
                 raw="FINAL COMMAND:\nEXPERIMENT: heat |\nprint(1)\nprint(2)\n",
                 contains=("print(1)", "print(2)"), preflight_ok=True),
            dict(name="name_only_off", workspace=empty,
                 raw=("CANDIDATE ACTIONS:\n1. EXPERIMENT: heat | print(1)\n"
                      "FINAL COMMAND: EXPERIMENT: heat\n"),
                 contains=("EXPERIMENT: heat",), excludes=("print(1)",), preflight_ok=False),
            dict(name="name_only_on", workspace=empty, flags={"ASTRA_EXP_NAME_ONLY_OWN_CODE": "1"},
                 raw=("CANDIDATE ACTIONS:\n1. EXPERIMENT: heat | print(1)\n"
                      "FINAL COMMAND: EXPERIMENT: heat\n"),
                 contains=("EXPERIMENT: heat | print(1)",), preflight_ok=True),
            dict(name="json_name_code", workspace=empty,
                 raw='FINAL COMMAND:\n{"name": "heat", "code": "print(1)"}\n',
                 contains=("EXPERIMENT: heat | print(1)",), preflight_ok=True),
            # json_command runs before json_experiment, so turning off the
            # lift/json_experiment switch does not drop a {"name","code"} object
            # the JSON bridge can already read.
            dict(name="json_name_code_lift_off", workspace=empty, flags={"ASTRA_LIFT_SKIP_HEADINGS": "0"},
                 raw='FINAL COMMAND:\n{"name": "heat", "code": "print(1)"}\n',
                 contains=("EXPERIMENT: heat | print(1)",), preflight_ok=True),
            dict(name="json_shapes_before_lift", workspace=empty, flags={"ASTRA_JSON_CMD_SHAPES": "1"},
                 raw=('EXPERIMENT: decoy | print("decoy")\n'
                      'note FINAL COMMAND: {"verb":"EXPERIMENT","arguments":{"name":"real","code":"print(\'real\')"}}\n'),
                 contains=("real",), excludes=("decoy",)),
            dict(name="json_shapes_off_lifts_decoy", workspace=empty, flags={"ASTRA_JSON_CMD_SHAPES": "0"},
                 raw=('EXPERIMENT: decoy | print("decoy")\n'
                      'note FINAL COMMAND: {"verb":"EXPERIMENT","arguments":{"name":"real","code":"print(\'real\')"}}\n'),
                 contains=("decoy",), excludes=("real",)),
            dict(name="bare_verb", workspace=noted,
                 raw="I am reasoning in prose.\nREAD: notes.txt\n",
                 contains=("READ: notes.txt",), preflight_ok=True),
            dict(name="template_then_real", workspace=empty,
                 raw=("FINAL COMMAND: VERB: payload\n"
                      "FINAL COMMAND: RECORD: C1 | x=0 | experiment | ref\n"),
                 contains=("RECORD: C1 | x=0 | experiment | ref",), preflight_ok=True),
            dict(name="markdown_on", workspace=empty, flags={"ASTRA_FRAME_MD_HEADINGS": "1"},
                 raw=("HYPOTHESIS: the dimension is 1.5\n"
                      "### FINAL COMMAND\n"
                      "RECORD: C1 | x=0.5 | experiment | ref\n"),
                 contains=("RECORD: C1 | x=0.5 | experiment | ref",)),
            # Heading switch off: lift takes the HYPOTHESIS line. parse_command
            # canonicalizes the verb internally and does not rewrite the string.
            dict(name="markdown_off", workspace=empty, flags={"ASTRA_FRAME_MD_HEADINGS": "0"},
                 raw=("HYPOTHESIS: the dimension is 1.5\n"
                      "### FINAL COMMAND\n"
                      "RECORD: C1 | x=0.5 | experiment | ref\n"),
                 contains=("HYPOTHESIS: the dimension is 1.5",), excludes=("RECORD:",),
                 preflight_ok=True),
            dict(name="prose_only", workspace=empty, raw="There is no command in this paragraph.\n",
                 early_kind="parse_failure"),
            dict(name="unknown_verb", workspace=empty, raw=_frame("FROBNICATE: sideways"),
                 preflight_ok=False),
            dict(name="record_missing_raises", workspace=empty, raw=_frame("RECORD: C1"),
                 error_type="ReceiptError"),
            dict(name="record_missing_soft", workspace=empty,
                 flags={"ASTRA_RECORD_PARSE_SOFT": "1"}, raw=_frame("RECORD: C1"),
                 preflight_ok=False),
            dict(name="tool_override", workspace=noted,
                 raw=_frame("READ: missing.txt"),
                 tool_calls=[{"name": "READ", "arguments": {"payload": "notes.txt"}}],
                 contains=("READ: notes.txt",), excludes=("missing.txt",), preflight_ok=True),
            dict(name="tool_refusal", workspace=empty, raw="OBSERVATION: nothing\n",
                 tool_calls=[{"name": "NOT_A_VERB", "arguments": {}}],
                 early_kind="tool_refusal"),
            dict(name="empty_monologue_tool", workspace=noted, raw="",
                 tool_calls=[{"name": "READ", "arguments": {"payload": "notes.txt"}}],
                 contains=("READ: notes.txt",)),
            dict(name="lift_skips_empty_heading", workspace=noted, flags={"ASTRA_LIFT_SKIP_HEADINGS": "1"},
                 raw="HYPOTHESIS:\nREAD: notes.txt\n", contains=("READ: notes.txt",), excludes=("HYPOTHESIS:",)),
            dict(name="lift_keeps_empty_heading_when_off", workspace=empty,
                 flags={"ASTRA_LIFT_SKIP_HEADINGS": "0"},
                 raw="HYPOTHESIS:\nREAD: notes.txt\n", contains=("HYPOTHESIS:",), excludes=("READ:",)),
            dict(name="preflight_arrow_normalize", workspace=empty,
                 raw=_frame("EXPERIMENT: heat -> print(1)"),
                 contains=("EXPERIMENT: heat | print(1)",), preflight_ok=True),
            dict(name="read_ok", workspace=noted, raw=_frame("READ: notes.txt"), preflight_ok=True,
                 contains=("READ: notes.txt",)),
            dict(name="patch_missing", workspace=empty,
                 raw=_frame("PATCH: missing.py | old | new"), preflight_ok=False),
            dict(name="actor_final_runs", workspace=empty,
                 raw=_frame("EXPERIMENT: heat | print(1)", "1. READ: other.txt\n2. EXPERIMENT: heat | print(1)"),
                 critic=lambda: Critic({"READ": 0.99, "EXPERIMENT": 0.01}),
                 contains=("EXPERIMENT: heat | print(1)",), excludes=("READ:",)),
            dict(name="actor_coupling_off", workspace=empty, flags={"ASTRA_ACTOR_COUPLING": "0"},
                 raw=_frame("EXPERIMENT: heat | print(1)", "1. READ: other.txt"),
                 contains=("EXPERIMENT: heat | print(1)",)),
            dict(name="actor_no_critic", workspace=empty,
                 flags={"ASTRA_FINAL_COMMAND_RUNS": "0"},
                 raw=_frame("EXPERIMENT: heat | print(1)", "1. READ: other.txt\n2. EXPERIMENT: heat | print(1)"),
                 contains=("EXPERIMENT: heat | print(1)",)),
            dict(name="actor_margin_keep", workspace=empty,
                 flags={"ASTRA_FINAL_COMMAND_RUNS": "0"},
                 critic=lambda: Critic({"EXPERIMENT": 0.40, "READ": 0.45}),
                 raw=_frame("EXPERIMENT: heat | print(1)", "1. READ: other.txt\n2. EXPERIMENT: heat | print(1)"),
                 contains=("EXPERIMENT: heat | print(1)",)),
            dict(name="actor_margin_override", workspace=noted,
                 flags={"ASTRA_FINAL_COMMAND_RUNS": "0"},
                 critic=lambda: Critic({"READ": 0.95, "EXPERIMENT": 0.10}),
                 raw=_frame("EXPERIMENT: heat | print(1)", "1. READ: notes.txt\n2. EXPERIMENT: heat | print(1)"),
                 contains=("READ: notes.txt",), excludes=("print(1)",)),
            dict(name="actor_patch_phantom", workspace=empty,
                 flags={"ASTRA_FINAL_COMMAND_RUNS": "0"},
                 critic=lambda: Critic({"PATCH": 0.99, "EXPERIMENT": 0.10}),
                 raw=_frame("EXPERIMENT: heat | print(1)",
                            "1. PATCH: ghost.py | old | new\n2. EXPERIMENT: heat | print(1)"),
                 contains=("EXPERIMENT: heat | print(1)",), excludes=("PATCH:",)),
            dict(name="actor_experiment_name_dropped", workspace=empty,
                 flags={"ASTRA_FINAL_COMMAND_RUNS": "0", "ASTRA_ACTOR_EXPERIMENT_FEASIBLE": "1"},
                 critic=lambda: Critic({"EXPERIMENT": 0.99, "READ": 0.10}),
                 raw=("CANDIDATE ACTIONS:\n1. EXPERIMENT: onlyname\n2. READ: notes.txt\n"
                      "FINAL COMMAND: READ: notes.txt\n"),
                 contains=("READ: notes.txt",)),
            dict(name="actor_experiment_name_kept_when_off", workspace=noted,
                 flags={"ASTRA_FINAL_COMMAND_RUNS": "0", "ASTRA_ACTOR_EXPERIMENT_FEASIBLE": "0"},
                 critic=lambda: Critic({"EXPERIMENT": 0.99, "READ": 0.10}),
                 raw=("CANDIDATE ACTIONS:\n1. EXPERIMENT: onlyname\n2. READ: notes.txt\n"
                      "FINAL COMMAND: READ: notes.txt\n"),
                 contains=("EXPERIMENT: onlyname",)),
            dict(name="actor_si_vague_dropped", workspace=empty,
                 flags={"ASTRA_FINAL_COMMAND_RUNS": "0"},
                 critic=lambda: Critic({"SELF_IMPROVE": 0.99, "READ": 0.2}),
                 raw=("CANDIDATE ACTIONS:\n1. SELF_IMPROVE: foo.py | improve the efficiency of parsing\n"
                      "2. READ: notes.txt\nFINAL COMMAND: READ: notes.txt\n"),
                 contains=("READ: notes.txt",)),
            dict(name="actor_si_closed", workspace=empty,
                 flags={"ASTRA_FINAL_COMMAND_RUNS": "0", "ASTRA_SELF_EDIT_OPEN": "0"},
                 critic=lambda: Critic({"SELF_IMPROVE": 0.99, "READ": 0.2}),
                 raw=("CANDIDATE ACTIONS:\n"
                      "1. SELF_IMPROVE: foo.py | NameError on line 12 in the parser\n"
                      "2. READ: notes.txt\nFINAL COMMAND: READ: notes.txt\n"),
                 contains=("READ: notes.txt",), excludes=("SELF_IMPROVE:",)),
            dict(name="actor_si_open", workspace=empty,
                 flags={"ASTRA_FINAL_COMMAND_RUNS": "0", "ASTRA_SELF_EDIT_OPEN": "1"},
                 critic=lambda: Critic({"SELF_IMPROVE": 0.99, "READ": 0.2}),
                 raw=("CANDIDATE ACTIONS:\n"
                      "1. SELF_IMPROVE: foo.py | NameError on line 12 in the parser\n"
                      "2. READ: notes.txt\nFINAL COMMAND: READ: notes.txt\n"),
                 contains=("SELF_IMPROVE: foo.py | NameError on line 12 in the parser",)),
            dict(name="actor_predict_raises", workspace=empty,
                 flags={"ASTRA_FINAL_COMMAND_RUNS": "0"},
                 critic=lambda: RaisingCritic({}),
                 raw=_frame("EXPERIMENT: heat | print(1)", "1. READ: other.txt\n2. EXPERIMENT: heat | print(1)"),
                 contains=("EXPERIMENT: heat | print(1)",)),
            dict(name="actor_true_facts", workspace=empty, flags={"ASTRA_EXP_TRUE_FACTS": "1"},
                 raw=_frame("EXPERIMENT: heat | print(1)", "1. EXPERIMENT: later\n2. EXPERIMENT: heat | print(1)"),
                 contains=("EXPERIMENT: heat | print(1)",)),
            dict(name="actor_history_unreadable", workspace=empty,
                 flags={"ASTRA_FINAL_COMMAND_RUNS": "0"}, load_raises=True,
                 critic=lambda: Critic({"READ": 0.2, "EXPERIMENT": 0.8}),
                 raw=_frame("EXPERIMENT: heat | print(1)", "1. READ: other.txt\n2. EXPERIMENT: heat | print(1)"),
                 contains=("EXPERIMENT: heat | print(1)",)),
            dict(name="repeat_warning_when_her_way_off", workspace=noted,
                 flags={"ASTRA_NO_PREFLIGHT_REPEAT_WARN": "0"},
                 history=["READ: notes.txt", "READ: notes.txt", "READ: notes.txt"],
                 raw=_frame("READ: notes.txt"), preflight_ok=True),
            dict(name="malformed_json_final", workspace=empty,
                 raw="FINAL COMMAND:\n{not json\n", preflight_ok=False),
            dict(name="no_data", workspace=empty, raw="", early_kind="parse_failure"),
            dict(name="refutation_record", workspace=empty,
                 raw=_frame("RECORD: C1 | refuted | reasoning"), preflight_ok=True,
                 contains=("RECORD: C1 | refuted | reasoning",)),
            dict(name="valid_zero_record", workspace=empty,
                 raw=_frame("RECORD: C1 | x=0 | experiment | ref"), preflight_ok=True,
                 contains=("x=0",)),
        ]
        seen = []
        for case in cases:
            with self.subTest(case["name"]):
                self._check(case)
                seen.append(case["name"])
        required = {case["name"] for case in cases}
        self.assertEqual(set(seen), required)
        self.assertGreaterEqual(len(seen), 40)

    def test_pick_exception_uses_original_regex(self) -> None:
        frame = self.mods["thought_frame"]
        real = frame._pick_last_legal_command
        calls = {"n": 0}

        def pick(raw: str) -> str:
            calls["n"] += 1
            if calls["n"] % 2 == 0:
                raise RuntimeError("second pick")
            return ""

        frame._pick_last_legal_command = pick
        try:
            result = self._check(dict(
                name="pick_raises_regex",
                workspace=self.with_file,
                raw="see FINAL COMMAND: READ: notes.txt\n",
                contains=("READ: notes.txt",),
                preflight_ok=True,
            ))
        finally:
            frame._pick_last_legal_command = real
        self.assertGreaterEqual(calls["n"], 4)
        self.assertIn("READ: notes.txt", result["command"])

    def test_json_command_exception_falls_through(self) -> None:
        facts = self.mods["forge_facts"]
        real = facts.json_command

        def boom(_command: str, _raw: str) -> str:
            raise RuntimeError("json bridge down")

        facts.json_command = boom
        try:
            self._check(dict(
                name="json_raises",
                workspace=self.with_file,
                raw="READ: notes.txt\n",
                contains=("READ: notes.txt",),
                preflight_ok=True,
            ))
        finally:
            facts.json_command = real

    def test_own_code_exception_keeps_command(self) -> None:
        module = self.mods["exp_name_only"]
        real = module.own_code_command

        def boom(_command: str, _raw: str) -> tuple[str, str]:
            raise RuntimeError("name repair down")

        module.own_code_command = boom
        try:
            self._check(dict(
                name="own_code_raises",
                workspace=self.empty,
                flags={"ASTRA_EXP_NAME_ONLY_OWN_CODE": "1"},
                raw="FINAL COMMAND: EXPERIMENT: heat\n",
                contains=("EXPERIMENT: heat",),
                excludes=("print(",),
                preflight_ok=False,
            ))
        finally:
            module.own_code_command = real

    def test_actor_workspaces_are_not_the_cycle_workspace(self) -> None:
        """Feasibility reads the artificer workspace, not the cycle path."""
        cycle = self.with_file
        actor_root = self.empty
        self._check(dict(
            name="actor_workspace_split",
            workspace=cycle,
            actor_workspace=actor_root,
            flags={"ASTRA_FINAL_COMMAND_RUNS": "0"},
            critic=lambda: Critic({"PATCH": 0.99, "READ": 0.1}),
            raw=("CANDIDATE ACTIONS:\n1. PATCH: notes.txt | lab | LAB\n2. READ: notes.txt\n"
                 "FINAL COMMAND: READ: notes.txt\n"),
            contains=("READ: notes.txt",),
            excludes=("PATCH:",),
        ))


if __name__ == "__main__":
    unittest.main()
