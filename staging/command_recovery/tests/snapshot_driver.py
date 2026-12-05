"""Fresh-interpreter differential run under one switch snapshot.

The parent sets the snapshot on the environment and ASTRA_RECOVERY_KEEP_SWITCHES=1
before starting this process. This file does not read any other ASTRA_* values
as history.
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_ROOT))
sys.path.insert(0, str(_ROOT / "tests"))

from astra_recovery.exact import load_exact  # noqa: E402
from astra_recovery.switches import CALL_TIME_NAMES, load_snapshot  # noqa: E402
from support import compare, run_both  # noqa: E402


def _frame(command: str) -> str:
    return (
        "CANDIDATE ACTIONS:\n"
        "1. EXPERIMENT: heat | print(1)\n"
        "FINAL COMMAND: " + command + "\n"
    )


def main(argv: list[str]) -> int:
    snapshot = load_snapshot(argv[1])
    mods = load_exact()
    baseline = {name: snapshot.switches[name] for name in CALL_TIME_NAMES}
    workspace = Path(tempfile.mkdtemp(prefix="astra-snap-"))
    (workspace / "notes.txt").write_text("lab\n", encoding="utf-8")
    root = str(workspace)
    report: dict[str, object] = {
        "self_model": "SELF_MODEL" in mods["command_model"].KNOWN_VERBS,
        "prose_first_enabled": snapshot.effective()["ASTRA_ARCH_PROSE_FIRST"]["enabled"],
        "json_shapes_enabled": snapshot.effective()["ASTRA_JSON_CMD_SHAPES"]["enabled"],
        "record_soft_enabled": snapshot.effective()["ASTRA_RECORD_PARSE_SOFT"]["enabled"],
        "her_way_prose_first": mods["her_way"].on("ASTRA_ARCH_PROSE_FIRST"),
        "cases": {},
    }
    cases = {
        "name_only": dict(
            name="snap_name_only",
            workspace=root,
            baseline=baseline,
            raw=_frame("EXPERIMENT: heat"),
        ),
        "true_facts": dict(
            name="snap_true_facts",
            workspace=root,
            baseline=baseline,
            raw=_frame("EXPERIMENT: heat | print(1)"),
        ),
        "record_missing": dict(
            name="snap_record_missing",
            workspace=root,
            baseline=baseline,
            raw="FINAL COMMAND: RECORD: C1\n",
        ),
        "json_before_lift": dict(
            name="snap_json",
            workspace=root,
            baseline=baseline,
            raw=(
                'EXPERIMENT: decoy | print("decoy")\n'
                'note FINAL COMMAND: {"verb":"EXPERIMENT","arguments":'
                '{"name":"real","code":"print(\'real\')"}}\n'
            ),
        ),
    }
    results = {}
    for key, case in cases.items():
        left, right, _a, _b = run_both(case)
        compare(left, right)
        results[key] = {
            "kind": right["kind"],
            "command": right.get("command"),
            "error_type": right.get("error_type"),
            "candidates": right.get("candidates"),
        }
    report["cases"] = results
    print(json.dumps(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
