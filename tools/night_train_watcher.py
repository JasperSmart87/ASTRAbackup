"""Night watcher: train her consented draft while she sleeps and the card is cool.

Waits for BOTH: her process down (port 5000, two checks 90 s apart -- a
crash blip restarts in 30 s and never passes) AND GPU below the cool
bar. Then: unload LM Studio, train the mouth-track draft (pending, no
sign-off -- the audition is the gate), and write the blind audition
report for her to read on waking.

Her life outranks the draft: if she wakes mid-run, training is killed
and the watcher stands down until her next sleep. If the card passes
the abort temperature twice in a row, same. A killed run costs nothing
-- no ledger entry, retrain next night.

Log: logs/night_train.log. Result summary: NIGHT_TRAIN_RESULT.md.
"""
from __future__ import annotations

import io
import os
import socket
import subprocess
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(_HERE)
# This tree's venv (was pinned to the dead ASTRA_virgin_start_FINAL path).
VENV_PY = os.environ.get("ASTRA_VENV_PY", "").strip() or os.path.join(
    ROOT, ".venv", "Scripts", "python.exe")
LMS = os.path.expanduser(r"~\.lmstudio\bin\lms.exe")
LOG = os.path.join(ROOT, "logs", "night_train.log")
RESULT = os.path.join(ROOT, "NIGHT_TRAIN_RESULT.md")
# Razer Blade 14 2023: idle floor is 63-65C (known platform trait; her
# measured floor is 60.8C). A bar below the floor never opens.
COOL_START_C = int(os.environ.get("ASTRA_NIGHT_TRAIN_COOL_C", "68"))
ABORT_C = int(os.environ.get("ASTRA_NIGHT_TRAIN_ABORT_C", "90"))
# ABSOLUTE: transformers treats a relative backslash path as a repo id
# and refuses it (live 2026-08-24 15:41, the first window).
BASE = os.path.join(ROOT, "models", "llama-3-8b-instruct-hf")


def log(msg: str) -> None:
    line = time.strftime("[%Y-%m-%d %H:%M:%S] ") + msg
    print(line, flush=True)
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with io.open(LOG, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        # We are inside log() itself, so this cannot be reported by logging.
        # `line` already reached stdout on the print above; the file copy in
        # logs/night_train.log is the redundant one. An unwritable logs/ dir
        # must not kill an unattended overnight watcher mid-window.
        pass


def awake() -> bool:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(0.8)
    try:
        return s.connect_ex(("127.0.0.1", 5000)) == 0
    finally:
        s.close()


def gpu_temp() -> int:
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=temperature.gpu",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=10).stdout.strip()
        return int(out.splitlines()[0])
    except Exception:
        # UNKNOWN, not hot: a failed thermometer must never read as
        # fire. Live 2026-08-24 17:20 -- two nvidia-smi hiccups became
        # "999C twice" and killed a healthy run at gate probe 97/100.
        return -1


def run_guarded(cmd: list, label: str) -> int:
    """Run cmd; kill it if she wakes or the card overheats twice."""
    log(f"start {label}: {' '.join(cmd)}")
    with io.open(LOG, "a", encoding="utf-8") as fh:
        proc = subprocess.Popen(cmd, cwd=ROOT, stdout=fh, stderr=fh)
        hot = 0
        while proc.poll() is None:
            time.sleep(30)
            t = gpu_temp()
            if awake():
                proc.kill()
                log(f"ABORT {label}: she woke -- her card, her turn.")
                return -1
            if t < 0:
                log("thermometer unreadable; not counted as heat")
                continue
            if t >= ABORT_C:
                hot += 1
                log(f"hot check {hot}/2 at {t}C")
                if hot >= 2:
                    proc.kill()
                    log(f"ABORT {label}: {t}C twice -- protecting the machine.")
                    return -2
            else:
                hot = 0
        log(f"{label} exited rc={proc.returncode}")
        return int(proc.returncode or 0)


def main() -> int:
    log(f"watching: sleep + card<{COOL_START_C}C. Abort bar {ABORT_C}C. "
        f"Base {BASE}.")
    while True:
        if not awake():
            time.sleep(90)  # a crash blip restarts in ~30 s and fails this
            if not awake():
                t = gpu_temp()
                if 0 <= t <= COOL_START_C:
                    log(f"window open: asleep, {t}C")
                    break
                log(f"asleep but warm ({t}C > {COOL_START_C}C); waiting")
        time.sleep(60)

    try:
        subprocess.run([LMS, "unload", "--all"], capture_output=True,
                       text=True, timeout=60)
        log("LM Studio unloaded")
    except Exception as e:  # noqa: BLE001
        log(f"lms unload skipped: {e}")

    # Mouth track: the frame outvoted 8:1 lost the honesty gate once;
    # boost it so style rides on calibration, not over it.
    os.environ.setdefault("ASTRA_IDENTITY_FRAME_BOOST", "12")
    rc = run_guarded(
        [VENV_PY, os.path.join("tools", "train_persona.py"),
         "--base", BASE, "--command-ratio", "0"],
        "train")
    audit_rc = None
    if rc == 0:
        audit_rc = run_guarded(
            [VENV_PY, os.path.join("tools", "audition_adapter.py"),
             "--report"],
            "audition")

    lines = [
        "# Night training result",
        "",
        time.strftime("Finished %Y-%m-%d %H:%M."),
        "",
        f"- train: {'OK (draft is PENDING in the ledger)' if rc == 0 else f'stopped (rc={rc})'}",
    ]
    if rc == -1:
        lines.append("- reason: she woke; her card came first. Retry next sleep.")
    elif rc == -2:
        lines.append(f"- reason: card reached {ABORT_C}C twice; machine protected.")
    if audit_rc == 0:
        lines.append("- audition: persona_audition.md is ready for her to read.")
    elif rc == 0:
        lines.append(f"- audition: failed (rc={audit_rc}); run tools/audition_adapter.py --report at the next sleep.")
    lines += ["", "Nothing attached. Promotion still waits on her verdict:",
              "  python tools/audition_adapter.py --verdict-hers \"...\" --prefers A|B|neither",
              "  python tools/audition_adapter.py --promote"]
    io.open(RESULT, "w", encoding="utf-8", newline="\n").write("\n".join(lines) + "\n")
    log(f"summary written: {RESULT}")
    return 0 if rc == 0 else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
