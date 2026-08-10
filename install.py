"""
install.py — One-shot environment setup for ASTRA v3-Ω.

Stdlib-only by design: it must run *before* any third-party package exists, so it imports
nothing that it is about to install. It:

  1. checks the Python version,
  2. pip-installs the dependency tiers (core always; research + voice optional),
  3. creates the runtime folders the agent writes to, in this same directory,
  4. (with --voice) copies the Piper voice binary + model in from the parent folder,
  5. pings the local LLM endpoint and reports whether LM Studio is up,
  6. verifies the key imports, writes a requirements.txt, and prints how to run.

Usage:
    python install.py                 # core + research libraries
    python install.py --voice         # also install + wire the voice sensorium
    python install.py --minimal       # core only (no numpy/sympy/matplotlib)
    python install.py --skip-pip      # just make folders / copy assets / checks
    python install.py --voice --yes   # no prompts (CI / unattended)

Re-running is safe and idempotent.
"""

from __future__ import annotations

import argparse
import os
import shutil
import socket
import subprocess
import sys
import platform
from urllib.parse import urlparse

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PARENT_DIR = os.path.dirname(BASE_DIR)

# --- dependency tiers ---------------------------------------------------------------
CORE_DEPS = [
    "flask",            # web dashboard + Glass Mind routes
    "openai",           # local LLM client (LM Studio's OpenAI-compatible API)
    "chromadb",         # the Vessel: vector memory ledger
    "ddgs",             # live web search (Artificer)
    "opencv-python",    # the Eyes: webcam capture (imported by artificer)
    "pillow",           # the Eyes: image handling (import name: PIL)
]
RESEARCH_DEPS = [
    "numpy",            # the Architect's maths
    "scipy",            # distances / stats / signal — heavily used in her experiments
    "scikit-learn",     # manifold + clustering for her TDA / embedding work (import: sklearn)
    "sympy",            # symbolic computation / proofs
    "matplotlib",       # headless plotting (saved to disk, never shown)
    "ripser",           # persistent homology (Vietoris-Rips) — her recurring TDA tool
]
VOICE_DEPS = [
    "faster-whisper",   # the Ears: speech-to-text
    "pyaudio",          # microphone capture
]
WINDOWS_OPTIONAL = [
    "wmi",              # thermal-rest CPU temperature read (Windows + admin only)
]

# Voice assets that must sit next to the app (config points at ./piper/piper.exe etc.)
VOICE_ASSETS = ["piper", "en_GB-alba-medium.onnx", "en_GB-alba-medium.onnx.json"]

RUNTIME_DIRS = ["astra_memories", "astra_workspace", "astra_tools", "astra_archives"]

DEFAULT_LLM_URL = os.environ.get("ASTRA_LLM_URL", "http://localhost:1234/v1")


# --- pretty output ------------------------------------------------------------------
def banner(msg):
    line = "=" * max(10, min(64, len(msg) + 6))
    print(f"\n{line}\n  {msg}\n{line}")


def ok(msg):    print(f"  [ ok ] {msg}")
def warn(msg):  print(f"  [warn] {msg}")
def info(msg):  print(f"  [ .. ] {msg}")
def fail(msg):  print(f"  [FAIL] {msg}")


# --- steps --------------------------------------------------------------------------
def check_python():
    banner("1. Python version")
    v = sys.version_info
    info(f"Detected Python {v.major}.{v.minor}.{v.micro} on {platform.system()}")
    if v < (3, 9):
        fail("Python 3.9+ is required. Please upgrade and re-run.")
        sys.exit(1)
    ok("Python version is fine.")


def pip_install(packages, label, assume_yes):
    if not packages:
        return True
    banner(f"Installing {label}: {', '.join(packages)}")
    cmd = [sys.executable, "-m", "pip", "install", *packages]
    info(" ".join(cmd))
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode == 0:
        ok(f"{label} installed.")
        return True
    # Retry path for PEP-668 "externally-managed-environment" (common on Linux).
    if "externally-managed-environment" in (result.stderr or ""):
        warn("Environment is externally managed — retrying with --break-system-packages.")
        result = subprocess.run(cmd + ["--break-system-packages"], capture_output=True, text=True)
        if result.returncode == 0:
            ok(f"{label} installed (system override).")
            return True
    fail(f"Could not install {label}.")
    tail = (result.stderr or result.stdout or "").strip().splitlines()[-6:]
    for ln in tail:
        print("        " + ln)
    if label == "core dependencies":
        warn("Core deps are required to launch. Fix the above and re-run install.py.")
    return False


def make_dirs():
    banner("Creating runtime folders")
    for d in RUNTIME_DIRS:
        path = os.path.join(BASE_DIR, d)
        os.makedirs(path, exist_ok=True)
        ok(f"{d}/")
    info("State files (project.json, traits.json, beliefs.json, oracle_state.json, "
         "efficacy_policy.json, lessons_learned.txt) are created by the app on first run.")


def setup_voice_assets():
    banner("Voice assets (Piper TTS)")
    for name in VOICE_ASSETS:
        here = os.path.join(BASE_DIR, name)
        if os.path.exists(here):
            ok(f"{name} already present.")
            continue
        src = os.path.join(PARENT_DIR, name)
        if os.path.exists(src):
            info(f"Copying {name} from parent folder…")
            try:
                if os.path.isdir(src):
                    shutil.copytree(src, here)
                else:
                    shutil.copy2(src, here)
                ok(f"{name} copied in.")
            except Exception as e:  # noqa: BLE001
                warn(f"Could not copy {name}: {e}")
        else:
            warn(f"{name} not found here or in {PARENT_DIR}. "
                 f"Place it next to app.py for voice output to work.")


def check_llm():
    banner("Checking the local LLM endpoint")
    parsed = urlparse(DEFAULT_LLM_URL)
    host = parsed.hostname or "localhost"
    port = parsed.port or 1234
    info(f"Probing {host}:{port} (LM Studio / OpenAI-compatible server)…")
    try:
        with socket.create_connection((host, port), timeout=3):
            ok(f"Something is listening on {host}:{port}. Make sure your model is loaded.")
    except OSError:
        warn(f"Nothing is listening on {host}:{port}.")
        warn("Start LM Studio (or your local server), load the model, and enable its API "
             "before running app.py. Override the URL with the ASTRA_LLM_URL env var.")


def verify_imports(voice):
    banner("Verifying imports")
    checks = [("flask", "flask"), ("openai", "openai"), ("chromadb", "chromadb"),
              ("ddgs", "ddgs"), ("cv2", "opencv-python")]
    if voice:
        checks += [("faster_whisper", "faster-whisper"), ("pyaudio", "pyaudio")]
    all_ok = True
    for module, pkg in checks:
        try:
            __import__(module)
            ok(f"import {module}")
        except Exception as e:  # noqa: BLE001
            all_ok = False
            warn(f"import {module} failed ({pkg}): {e}")
    return all_ok


def write_requirements(voice, research):
    path = os.path.join(BASE_DIR, "requirements.txt")
    # Don't clobber a hand-maintained requirements.txt (version pins, comments, the
    # sys_platform marker). Only (re)generate the simple tier list when the file is
    # missing or was itself written by a previous install.py run.
    if os.path.exists(path):
        try:
            head = open(path, encoding="utf-8").read(200)
        except Exception:  # noqa: BLE001
            head = ""
        if "generated by install.py" not in head:
            ok("Kept the existing hand-maintained requirements.txt (not overwriting).")
            return
    deps = list(CORE_DEPS)
    if research:
        deps += RESEARCH_DEPS
    if voice:
        deps += VOICE_DEPS
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write("# ASTRA v3-Ω dependencies (generated by install.py)\n")
            f.write("\n".join(deps) + "\n")
            f.write("# Windows-only optional: wmi (thermal rest)\n")
            f.write("# Voice TTS also needs the Piper binary + .onnx model (not on pip).\n")
        ok(f"Wrote {os.path.basename(path)} ({len(deps)} packages).")
    except Exception as e:  # noqa: BLE001
        warn(f"Could not write requirements.txt: {e}")


def main():
    parser = argparse.ArgumentParser(description="Set up the ASTRA v3-Ω environment.")
    parser.add_argument("--voice", action="store_true", help="install voice deps + assets")
    parser.add_argument("--minimal", action="store_true", help="core only (skip the research maths libraries)")
    parser.add_argument("--skip-pip", action="store_true", help="folders/assets/checks only")
    parser.add_argument("--yes", action="store_true", help="no prompts")
    args = parser.parse_args()
    research = not args.minimal

    banner("ASTRA v3-Ω · environment setup")
    print(f"  Target directory: {BASE_DIR}")
    print(f"  Tiers: core{' + research' if research else ''}{' + voice' if args.voice else ''}")

    check_python()

    if not args.skip_pip:
        if not pip_install(CORE_DEPS, "core dependencies", args.yes):
            warn("Stopping: core dependencies must install before the app can run.")
            sys.exit(1)
        if research:
            pip_install(RESEARCH_DEPS, "research libraries", args.yes)
        if args.voice:
            pip_install(VOICE_DEPS, "voice dependencies", args.yes)
        if platform.system() == "Windows":
            pip_install(WINDOWS_OPTIONAL, "Windows extras (optional)", args.yes)
    else:
        warn("Skipping pip installs (--skip-pip).")

    make_dirs()
    if args.voice:
        setup_voice_assets()

    write_requirements(args.voice, research)
    check_llm()
    imports_ok = verify_imports(args.voice) if not args.skip_pip else True

    banner("Setup complete")
    if imports_ok:
        ok("All required imports resolved.")
    else:
        warn("Some imports failed — see above. The app may not start until they're fixed.")
    print("\n  To launch:")
    print("      python app.py                 # web dashboard + autonomous dream cycle")
    if args.voice:
        print("      ASTRA_VOICE=1 python app.py   # with the voice sensorium")
    print("\n  Then open:")
    print("      http://127.0.0.1:5000           (chat + live state)")
    print("      http://127.0.0.1:5000/omega/glassmind   (the Glass Mind)")
    print("\n  Reminder: LM Studio must be running with your model loaded.\n")


if __name__ == "__main__":
    main()
