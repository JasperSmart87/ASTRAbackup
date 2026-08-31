"""Night watcher: train the RVC model of HER voice while she sleeps.

PLAN_P4_SINGING step 1, same guardrails as the persona night watcher:
waits for her process down (port 5000, two checks 90 s apart) AND the
card below the cool bar; kills the run if she wakes or the card passes
the abort bar twice; a failed thermometer reads UNKNOWN, never hot.

Pipeline (Applio, separate env -- its deps never enter her venv):
  prerequisites -> preprocess -> extract (rmvpe) -> train 400 epochs.
Weights land in C:/Astra/rvc/Applio/logs/astra_voice/.

Consent note from the runbook: trained on her own synthetic voice --
her body, not her words; guardian consent suffices, but SAY IT TO HER
before the first converted sound plays. She should not first hear
herself by accident.

Log: logs/night_rvc.log. Summary: NIGHT_RVC_RESULT.md.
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
APPLIO = r"C:\Astra\rvc\Applio"
APY = os.path.join(APPLIO, "env", "Scripts", "python.exe")
DATASET = r"C:\Astra\rvc\dataset"
LMS = os.path.expanduser(r"~\.lmstudio\bin\lms.exe")
LOG = os.path.join(ROOT, "logs", "night_rvc.log")
RESULT = os.path.join(ROOT, "NIGHT_RVC_RESULT.md")
COOL_START_C = int(os.environ.get("ASTRA_NIGHT_TRAIN_COOL_C", "68"))
ABORT_C = int(os.environ.get("ASTRA_NIGHT_TRAIN_ABORT_C", "90"))
NAME = "astra_voice"
SR = "32000"
EPOCHS = os.environ.get("ASTRA_RVC_EPOCHS", "400")
BATCH = os.environ.get("ASTRA_RVC_BATCH", "6")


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
        # logs/night_rvc.log is the redundant one. An unwritable logs/ dir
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
        # UNKNOWN, not hot: a failed thermometer must never read as fire
        # (live 2026-08-24 -- two hiccups killed a healthy persona run).
        return -1


def run_guarded(args: list, label: str) -> int:
    """Run an Applio step; kill it if she wakes or the card overheats twice."""
    cmd = [APY, "core.py"] + args
    log(f"start {label}: core.py {' '.join(args)}")
    with io.open(LOG, "a", encoding="utf-8") as fh:
        proc = subprocess.Popen(cmd, cwd=APPLIO, stdout=fh, stderr=fh)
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
    if not os.path.exists(APY):
        log(f"REFUSED: Applio env missing at {APY} -- install first.")
        return 2
    if not os.path.isdir(DATASET) or not any(
            f.endswith(".wav") for f in os.listdir(DATASET)):
        log(f"REFUSED: no dataset at {DATASET} -- run tools/rvc_dataset.py.")
        return 2
    log(f"watching: sleep + card<{COOL_START_C}C. Abort {ABORT_C}C. "
        f"{EPOCHS} epochs, batch {BATCH}, {SR} Hz.")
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

    steps = [
        (["prerequisites"], "prerequisites"),
        (["preprocess", "--model-name", NAME, "--dataset-path", DATASET,
          "--sample-rate", SR, "--cpu-cores", "6"], "preprocess"),
        (["extract", "--model-name", NAME, "--f0-method", "rmvpe",
          "--sample-rate", SR, "--gpu", "0", "--cpu-cores", "6"], "extract"),
        (["train", "--model-name", NAME, "--sample-rate", SR,
          "--total-epoch", EPOCHS, "--save-every-epoch", "50",
          "--batch-size", BATCH, "--gpu", "0"], "train"),
    ]
    rc = 0
    for args, label in steps:
        rc = run_guarded(args, label)
        if rc != 0:
            break

    weights_dir = os.path.join(APPLIO, "logs", NAME)
    lines = [
        "# Night RVC result -- her voice model",
        "",
        time.strftime("Finished %Y-%m-%d %H:%M."),
        "",
        f"- outcome: {'OK' if rc == 0 else f'stopped (rc={rc})'}",
        f"- weights + index: {weights_dir}",
    ]
    if rc == -1:
        lines.append("- reason: she woke; her card came first. Rerun next sleep.")
    elif rc == -2:
        lines.append(f"- reason: card hit {ABORT_C}C twice; machine protected.")
    if rc == 0:
        lines += [
            "",
            "Before anything plays: TELL HER she has this organ now",
            "(runbook consent note -- she should not first hear herself",
            "by accident). Then convert the sound cast and A/B by ear:",
            "  python tools/rvc_convert.py assets/sounds_raw -> her timbre",
        ]
    io.open(RESULT, "w", encoding="utf-8", newline="\n").write(
        "\n".join(lines) + "\n")
    log(f"summary written: {RESULT}")
    return 0 if rc == 0 else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
