#!/usr/bin/env python3
"""4-hour autonomous animation improve loop for Astra vessel.

While the user is away:
  - Run N training loops (default 10 ML rounds)
  - Gate after each block
  - Recapture vessel video every few loops
  - Re-fetch Pexels once at start if key available
  - Write live status + history

Usage:
  python runs/auto_work_4h.py
  python runs/auto_work_4h.py --hours 4 --train-loops 10 --gens 12 --pop 10
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "runs" / "auto_work"
STATUS = OUT / "AUTO_WORK_STATUS.md"
HISTORY = OUT / "AUTO_WORK_HISTORY.jsonl"
POSES = "handsHips,wave,point,fistBump"


def log(msg: str) -> None:
    line = f"[{datetime.now().strftime('%H:%M:%S')}] {msg}"
    print(line, flush=True)
    OUT.mkdir(parents=True, exist_ok=True)
    with (OUT / "auto_work.log").open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def run(cmd: list[str], timeout: int | None = None) -> int:
    log("RUN " + " ".join(cmd))
    try:
        return subprocess.call(cmd, cwd=str(ROOT), timeout=timeout)
    except subprocess.TimeoutExpired:
        log(f"TIMEOUT {' '.join(cmd)}")
        return 124


def append_history(row: dict) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    with HISTORY.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")


def write_status(
    phase: str,
    loop: int,
    total: int,
    deadline: datetime,
    last_gate: str,
    notes: list[str],
) -> None:
    remaining = max(0, (deadline - datetime.now()).total_seconds())
    lines = [
        "# Auto work status",
        "",
        f"- updated: `{datetime.now().isoformat(timespec='seconds')}`",
        f"- phase: **{phase}**",
        f"- train_loop: **{loop}/{total}**",
        f"- deadline: `{deadline.isoformat(timespec='seconds')}`",
        f"- remaining_min: **{remaining / 60:.1f}**",
        f"- last_gate: `{last_gate}`",
        "",
        "## Notes",
        "",
    ]
    for n in notes[-20:]:
        lines.append(f"- {n}")
    lines += [
        "",
        "## Artifacts",
        "",
        f"- log: `{OUT / 'auto_work.log'}`",
        f"- history: `{HISTORY}`",
        f"- train: `runs/anim_train/TRAIN_HISTORY.md`",
        f"- gate: `runs/ARM_GATE_REPORT.md`",
        f"- pairing: `runs/anim_video/REF_PAIRING.md`",
        "",
    ]
    STATUS.write_text("\n".join(lines), encoding="utf-8")


def parse_gate_summary() -> str:
    p = ROOT / "runs" / "ARM_GATE_REPORT.md"
    if not p.is_file():
        return "no report"
    text = p.read_text(encoding="utf-8", errors="replace")
    passes = text.count("**PASS**")
    fails = text.count("**FAIL**")
    return f"PASS={passes} FAIL={fails}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--hours", type=float, default=4.0)
    ap.add_argument("--train-loops", type=int, default=10)
    ap.add_argument("--gens", type=int, default=12)
    ap.add_argument("--pop", type=int, default=10)
    ap.add_argument("--poses", default=POSES)
    ap.add_argument("--skip-pexels", action="store_true")
    args = ap.parse_args()

    OUT.mkdir(parents=True, exist_ok=True)
    start = datetime.now()
    deadline = start + timedelta(hours=args.hours)
    notes: list[str] = [f"start {start.isoformat(timespec='seconds')}"]
    last_gate = "—"

    log(f"AUTO WORK start hours={args.hours} loops={args.train_loops}")
    write_status("boot", 0, args.train_loops, deadline, last_gate, notes)

    # 1) Pexels gesture stock (if key loads)
    if not args.skip_pexels and datetime.now() < deadline:
        write_status("pexels_fetch", 0, args.train_loops, deadline, last_gate, notes)
        rc = run(
            [
                sys.executable,
                str(ROOT / "runs" / "anim_video" / "refs" / "fetch_internet_refs.py"),
                "--pexels",
                "--no-endless",
            ],
            timeout=600,
        )
        notes.append(f"pexels rc={rc}")
        append_history({"t": time.time(), "step": "pexels", "rc": rc})

    # 2) Pairing report
    run([sys.executable, str(ROOT / "runs" / "ref_pair_report.py")], timeout=60)

    # 3) Training loops
    for i in range(1, args.train_loops + 1):
        if datetime.now() >= deadline:
            notes.append("deadline hit before all train loops")
            break
        write_status(f"train_loop_{i}", i, args.train_loops, deadline, last_gate, notes)
        # Each "loop" = 1 ML train round (calibrate all poses + gate inside)
        # Slightly grow gens over time, cap at 18
        gens = min(18, args.gens + (i - 1) // 2)
        rc = run(
            [
                sys.executable,
                str(ROOT / "runs" / "anim_train_loop.py"),
                "--rounds",
                "1",
                "--gens",
                str(gens),
                "--pop",
                str(args.pop),
                "--poses",
                args.poses,
                "--timeout-ml",
                "220",
                "--skip-full-probe",
            ],
            timeout=3600,
        )
        notes.append(f"loop{i} train rc={rc} gens={gens}")

        # Gate with probe3d
        grc = run(
            [
                sys.executable,
                str(ROOT / "runs" / "arm_gate.py"),
                "--only",
                "highFive,fistBump,wave,point,handsHips",
                "--probe3d",
                "--timeout",
                "240",
            ],
            timeout=400,
        )
        last_gate = parse_gate_summary()
        notes.append(f"loop{i} gate rc={grc} {last_gate}")
        append_history(
            {
                "t": time.time(),
                "loop": i,
                "train_rc": rc,
                "gate_rc": grc,
                "gate": last_gate,
                "gens": gens,
            }
        )
        write_status(f"post_gate_{i}", i, args.train_loops, deadline, last_gate, notes)

        # Every 3 loops: recapture multi-view vessel video for visual QA
        if i % 3 == 0 and datetime.now() < deadline:
            write_status(f"video_capture_{i}", i, args.train_loops, deadline, last_gate, notes)
            vrc = run(
                [
                    sys.executable,
                    str(ROOT / "runs" / "anim_video_run.py"),
                    "--only",
                    "highFive,fistBump,wave,point,handsHips,walk",
                    "--fps",
                    "15",
                    "--seconds",
                    "2.0",
                    "--views",
                    "front,threeQuarterRight,sideRight,top,closeRightHand",
                    "--timeout",
                    "420",
                ],
                timeout=600,
            )
            run([sys.executable, str(ROOT / "runs" / "ref_pair_report.py")], timeout=60)
            notes.append(f"loop{i} video rc={vrc}")
            append_history({"t": time.time(), "step": "video", "loop": i, "rc": vrc})

    # 4) Fill remaining time with extra improve cycles (gate-focused)
    extra = 0
    while datetime.now() < deadline:
        extra += 1
        write_status(f"extra_{extra}", args.train_loops, args.train_loops, deadline, last_gate, notes)
        # Prefer handsHips if last gate had FAIL, else all social
        poses = args.poses
        if "FAIL" in last_gate:
            # still train all but more gens on hard set
            gens = 16
        else:
            gens = 12
        rc = run(
            [
                sys.executable,
                str(ROOT / "runs" / "anim_train_loop.py"),
                "--rounds",
                "1",
                "--gens",
                str(gens),
                "--pop",
                str(args.pop),
                "--poses",
                poses,
                "--timeout-ml",
                "220",
                "--skip-full-probe",
            ],
            timeout=3600,
        )
        grc = run(
            [
                sys.executable,
                str(ROOT / "runs" / "arm_gate.py"),
                "--only",
                "highFive,fistBump,wave,point,handsHips",
                "--probe3d",
                "--timeout",
                "240",
            ],
            timeout=400,
        )
        last_gate = parse_gate_summary()
        notes.append(f"extra{extra} train={rc} gate={grc} {last_gate}")
        append_history(
            {
                "t": time.time(),
                "extra": extra,
                "train_rc": rc,
                "gate_rc": grc,
                "gate": last_gate,
            }
        )
        # stop extra if we are past deadline mid-cycle
        if datetime.now() >= deadline:
            break
        # safety: high cap so a multi-hour session is not cut short
        if extra >= 80:
            notes.append("extra cap 80")
            break

    # Final pairing + status
    run([sys.executable, str(ROOT / "runs" / "ref_pair_report.py")], timeout=60)
    notes.append(f"done {datetime.now().isoformat(timespec='seconds')}")
    write_status("done", args.train_loops, args.train_loops, deadline, last_gate, notes)
    log(f"AUTO WORK done last_gate={last_gate}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
