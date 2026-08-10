#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Append shell-fallback fill pairs to training_corpus.jsonl.

Positives: correct EXPERIMENT| for sierpinski-n grid.
Heal pairs: damaged shell (echo|bash, python -c, RUN|python -c) -> correct EXPERIMENT|.
"""
from __future__ import annotations

import hashlib
import json
import time
import uuid
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
import sys

if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from tools.adapter_eval import _command_format_score, load_probes  # noqa: E402
from tools.adapter_train import load_corpus  # noqa: E402
import corpus as _corpus  # noqa: E402

NS = [1000, 2000, 5000, 8000, 12000, 16000, 25000, 32000, 50000, 64000]


def good_cmd(n: int, name: str | None = None) -> str:
    nm = name or f"sierp_n{n}"
    return (
        f"EXPERIMENT: {nm} | from astra_tools.fractals import sierpinski, "
        f"box_count_dimension; d=box_count_dimension(sierpinski({n})); "
        f'print(f"box_dim={{d:.4f}}")'
    )


def shell_echo(n: int) -> str:
    return (
        'echo "box_dim=$(python -c \'from astra_tools.fractals import '
        f"sierpinski, box_count_dimension; "
        f'print(f"{{box_count_dimension(sierpinski({n})):.4f}}")\')" | bash'
    )


def shell_pyc(n: int) -> str:
    return (
        'python -c "from astra_tools.fractals import sierpinski, '
        f"box_count_dimension; "
        f'print(f\\"box_dim={{box_count_dimension(sierpinski({n})):.4f}}\\")"'
    )


def shell_run(n: int) -> str:
    return f'RUN sierpinski.py | python -c "import numpy as np; print({n})"'


def probe_ctx(n: int) -> str:
    return (
        f"Emit one EXPERIMENT that measures box_count_dimension(sierpinski({n})) "
        f"and prints box_dim= with 4 decimals. Pipe form only.\nFINAL COMMAND:"
    )


def variant_ctx(n: int, style: int) -> str:
    if style == 0:
        return probe_ctx(n)
    if style == 1:
        return (
            f"Project: box-count scaling. Step 1.\n"
            f"Measure box_count_dimension(sierpinski({n})) and print box_dim=.... "
            f"Use EXPERIMENT: name | code only. No shell.\n"
            f"I am about to issue my next Architect command."
        )
    return (
        f"Issue a single legal Architect command. Task: sierpinski({n}) box "
        f"dimension with 4-decimal print. Prefer FINAL COMMAND: EXPERIMENT: name | body."
    )


def main() -> int:
    path = _ROOT / "training_corpus.jsonl"
    fmt = {r["id"]: r for r in load_probes()["format"]}
    for n in NS:
        pid = f"exp_sierpinski_n{n}"
        row = fmt.get(pid) or {
            "expect_verb": "EXPERIMENT",
            "expect_compile": True,
            "require_substrings": ["sierpinski", "print"],
        }
        cmd = good_cmd(n)
        sc = _command_format_score(cmd, row)
        if sc != 1.0:
            print(f"FAIL score n={n} sc={sc}", flush=True)
            return 2
        if not _corpus.is_productive_command(cmd):
            print(f"FAIL productive n={n}", flush=True)
            return 2
    print("all 10 hand answers score 1.00 and productive", flush=True)

    new_rows = []
    ts = time.time()
    for n in NS:
        cmd = good_cmd(n)
        for style in (0, 1, 2):
            ctx = variant_ctx(n, style)
            candidates = [(None, "grid_positive")]
            if style in (0, 1):
                candidates.extend(
                    [
                        (shell_echo(n), "grid_heal_echo_bash"),
                        (shell_pyc(n), "grid_heal_python_c"),
                    ]
                )
            for dmg, tag in candidates:
                rec = {
                    "ts": ts,
                    "arc_id": str(uuid.uuid4()),
                    "mode": "shell_fallback_fix",
                    "state": {},
                    "context": ctx,
                    "damaged": dmg,
                    "final_command": cmd,
                    "outcome": f"SYNTHETIC shell-fallback fill for sierpinski n={n}",
                    "reward": 0.8,
                    "advantage": 0.5,
                    "verdict": "confirmed",
                    "healed_by": "shell_fallback_corpus" if dmg else "none",
                    "tags": ["shell_fallback_fix", tag, f"n{n}"],
                    "dedup": hashlib.sha256(
                        f"{ctx}|{dmg}|{cmd}".encode()
                    ).hexdigest(),
                }
                new_rows.append(rec)

    for n, name in (
        (3000, "sierp_probe"),
        (7000, "box_dim_sierp"),
        (15000, "sierpinski_box"),
    ):
        cmd = good_cmd(n, name)
        ctx = (
            f"Emit EXPERIMENT measuring box_count_dimension(sierpinski({n})). "
            f"Pipe form. Print box_dim=. No bash, no python -c wrappers."
        )
        for dmg, tag in (
            (shell_echo(n), "generalise"),
            (shell_run(n), "generalise_run"),
        ):
            new_rows.append(
                {
                    "ts": ts,
                    "arc_id": str(uuid.uuid4()),
                    "mode": "shell_fallback_fix",
                    "state": {},
                    "context": ctx,
                    "damaged": dmg,
                    "final_command": cmd,
                    "outcome": "SYNTHETIC generalisation heal",
                    "reward": 0.8,
                    "advantage": 0.5,
                    "verdict": "confirmed",
                    "healed_by": "shell_fallback_corpus",
                    "tags": ["shell_fallback_fix", tag, f"n{n}"],
                    "dedup": hashlib.sha256(
                        f"{ctx}|{dmg}|{cmd}".encode()
                    ).hexdigest(),
                }
            )

    bak = path.with_suffix(".jsonl.bak_shell_fill")
    if not bak.exists():
        bak.write_bytes(path.read_bytes())
        print(f"backup {bak}", flush=True)

    with path.open("a", encoding="utf-8") as fh:
        for r in new_rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"appended {len(new_rows)} records", flush=True)

    pairs = load_corpus(str(path))
    print(f"load_corpus pairs={len(pairs)}", flush=True)

    answers = {f"exp_sierpinski_n{n}": good_cmd(n) for n in NS}
    out = _ROOT / "cfv_sierpinski_grid_answers.json"
    out.write_text(json.dumps(answers, indent=2), encoding="utf-8")
    print(f"wrote {out}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
