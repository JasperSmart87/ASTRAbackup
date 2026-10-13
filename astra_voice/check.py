"""check.py -- `python -m astra_voice --check`: what is ready and what is not.

The idiom of astra_discord.check(): one line per fact, "yes" or "NO" with the
fix beside every NO, no network, nothing started, and the exit code says the
result: 0 all yes, 2 something is NO, 3 another voice process already holds the
lock. Written so that the first live session fails HERE, in plain words, and
not twenty minutes into a call:

- the voice venv's imports, with the versions the plan pins. discord.py,
  davey and PyNaCl are pinned HARD (a mismatch is a NO): the receive patch
  reaches into private APIs of discord.py 2.7.1 and davey 0.1.6, and a newer
  pair is not "probably fine", it is untested. The rest are shown with their
  pin but a different version is only a note;
- libopus loads (discord.py ships the DLL; a failed load is a silent send/
  receive failure otherwise);
- the Whisper model is on disk (HF_HUB_OFFLINE=1 is how she runs, so a model
  that would need a download is a NO, not a surprise) and the Piper voice and
  its .json are where her own mouth reads them;
- ASTRA_DISCORD_TOKEN is PRESENT. A boolean, nothing else: the token is never
  read into a message, printed, logged or compared.
- free RAM against the join threshold (1.5 GB, plan Stage 1): the box had 2.2 GB
  free and the voice process wants about 0.9 GB, so a low number here is a real
  reason not to join, and the process says so instead of stuttering;
- no other voice process (the kernel lock, lock.py);
- every part of the package (recv, segment, stt, tts_source, calllog, addressing,
  echo, consent, lock) must import: absent or broken is a NO;
- the private discord.py and davey APIs the receive path reaches into
  (recv/apicheck.py) are still where the code expects them.

Everything the check reads from the world (environment, importer, free RAM,
directories, output) is a parameter, so tests run it with fakes and a fake
token that must never appear in the output.
"""
from __future__ import annotations

import importlib
import math
import os
import sys
import time
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from . import JOIN_MIN_FREE_BYTES, __version__, repo_root, voice_dir
from . import lock as _lock

# (module, distribution, pinned version, a mismatch is a NO)
IMPORTS: Tuple[Tuple[str, str, str, bool], ...] = (
    ("discord", "discord.py", "2.7.1", True),
    ("davey", "davey", "0.1.6", True),
    ("nacl", "PyNaCl", "1.5.0", True),
    ("faster_whisper", "faster-whisper", "1.2.1", False),
    ("piper", "piper-tts", "1.7.0", False),
    ("numpy", "numpy", "1.26.4", False),
    ("scipy", "scipy", "1.15.3", False),
)
OPTIONAL_IMPORTS: Tuple[Tuple[str, str], ...] = (("psutil", "psutil"),)

# Every part of the package is required: absent or broken is a NO. (Before the four builders' trees
# were merged, recv/segment/stt/tts_source were "not built yet" and tolerated; the merged package has
# all of them, and a part that vanished must fail the check, not be shrugged off as unbuilt.)
PARTS_PENDING: Tuple[str, ...] = ()
PARTS_OWN: Tuple[str, ...] = ("calllog", "addressing", "echo", "consent", "lock",
                              "recv", "segment", "stt", "tts_source", "runtime")

DEFAULT_STT_MODEL = "base"          # her own: CONFIG.voice.whisper_model
DEFAULT_PIPER_FILE = "en_GB-alba-medium.onnx"
VENV_PYTHON = "C:\\Astra\\venv-voice\\Scripts\\python.exe"


def _log(msg: str, out: Optional[Callable[[str], None]] = None) -> None:
    line = "[VOICE] " + msg
    if out is not None:
        out(line)
        return
    try:
        sys.stdout.write(time.strftime("[%H:%M:%S] ") + line + "\n")
        sys.stdout.flush()
    except Exception:  # noqa: BLE001 -- a closed or redirected stdout is not a reason to stop
        pass


# ------------------------------------------------------------ what is on disk
def hf_cache_roots(env: Mapping[str, str], home: Optional[str] = None) -> List[str]:
    """Where the Hugging Face hub cache may be, most specific first."""
    roots: List[str] = []
    for var in ("HF_HUB_CACHE", "HUGGINGFACE_HUB_CACHE"):
        v = str(env.get(var, "") or "").strip()
        if v:
            roots.append(v)
    hf_home = str(env.get("HF_HOME", "") or "").strip()
    if hf_home:
        roots.append(os.path.join(hf_home, "hub"))
    roots.append(os.path.join(home if home is not None else os.path.expanduser("~"), ".cache", "huggingface", "hub"))
    return roots


def _model_dir_ok(d: str) -> bool:
    try:
        return all(os.path.getsize(os.path.join(d, f)) > 0 for f in ("model.bin", "config.json"))
    except OSError:
        return False


def find_stt_model(env: Mapping[str, str], home: Optional[str] = None) -> Tuple[Optional[str], str]:
    """(folder, detail) of the faster-whisper model, or (None, why).

    ASTRA_VOICE_STT_MODEL is a folder, a repo id ('Systran/faster-whisper-base')
    or a size name ('base', her own setting; the default). A size name is looked
    up the way faster-whisper looks it up OFFLINE: models--Systran--faster-
    whisper-<size> in the hub cache. Needs model.bin and config.json."""
    spec = str(env.get("ASTRA_VOICE_STT_MODEL", "") or "").strip() or DEFAULT_STT_MODEL
    if os.path.isdir(spec):
        return (spec, spec) if _model_dir_ok(spec) else (None, "{} has no model.bin and config.json".format(spec))
    if "/" in spec or "\\" in spec:
        if os.path.isabs(spec) or spec.startswith("."):
            return None, "{} is not a folder".format(spec)
        org, _, name = spec.partition("/")
    else:
        org, name = "Systran", "faster-whisper-" + spec
    folder = "models--{}--{}".format(org, name)
    tried = []
    for root in hf_cache_roots(env, home):
        snaps = os.path.join(root, folder, "snapshots")
        tried.append(snaps)
        try:
            cands = [os.path.join(snaps, d) for d in os.listdir(snaps)]
        except OSError:
            continue
        cands = [c for c in cands if _model_dir_ok(c)]
        if cands:
            best = max(cands, key=lambda c: os.path.getmtime(c))
            return best, best
    return None, "no {} in the hub cache (looked in {})".format(folder, "; ".join(tried))


def find_piper_voice(env: Mapping[str, str], repo: Optional[str] = None) -> Tuple[Optional[str], str]:
    """(.onnx path, detail) of her Piper voice, or (None, why). Her own file,
    read in place (CONFIG.voice.piper_model): ASTRA_VOICE_PIPER_VOICE overrides.
    Piper needs the .onnx.json beside it."""
    repo = repo_root(env) if repo is None else repo
    spec = str(env.get("ASTRA_VOICE_PIPER_VOICE", "") or "").strip() or os.path.join(repo, DEFAULT_PIPER_FILE)
    if not os.path.isabs(spec):
        spec = os.path.join(repo, spec)
    try:
        if os.path.getsize(spec) <= 0:
            return None, "{} is empty".format(spec)
    except OSError:
        return None, "{} is missing".format(spec)
    try:
        if os.path.getsize(spec + ".json") <= 0:
            return None, "{}.json is empty".format(spec)
    except OSError:
        return None, "{}.json is missing".format(spec)
    return spec, spec


# ------------------------------------------------------------ what is in memory
def free_ram_bytes() -> Optional[int]:
    """Available RAM in bytes (psutil, else the Windows API), None if unknown."""
    try:
        import psutil  # noqa: PLC0415
        return int(psutil.virtual_memory().available)
    except Exception:  # noqa: BLE001
        pass
    if os.name == "nt":
        try:
            import ctypes  # noqa: PLC0415

            class _MS(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("sullAvailExtendedVirtual", ctypes.c_ulonglong)]
            ms = _MS()
            ms.dwLength = ctypes.sizeof(_MS)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ms)):
                return int(ms.ullAvailPhys)
        except Exception:  # noqa: BLE001
            pass
    return None


def min_free_bytes(env: Mapping[str, str]) -> int:
    """The join threshold: 1.5 GB, or ASTRA_VOICE_MIN_FREE_GB."""
    raw = str(env.get("ASTRA_VOICE_MIN_FREE_GB", "") or "").strip()
    if raw:
        try:
            gb = float(raw)
            size = gb * 1024 ** 3
            if gb >= 0 and math.isfinite(size):
                return int(size)
        except (ValueError, OverflowError):
            pass
    return JOIN_MIN_FREE_BYTES


def _gb(n: Optional[int]) -> str:
    return "?" if n is None else "{:.2f} GB".format(n / 1024 ** 3)


def _dist_version(dist: str) -> str:
    try:
        from importlib import metadata  # noqa: PLC0415
        return metadata.version(dist)
    except Exception:  # noqa: BLE001
        return ""


def real_api_check() -> Dict[str, Any]:
    """recv/apicheck.check_private_apis(): the private discord.py and davey names the receive path reaches
    into (offline, nothing connects). Imported here, not at module level, so a venv without discord.py
    gets a NO line from check() and not a traceback."""
    from .recv.apicheck import check_private_apis  # noqa: PLC0415
    return check_private_apis()


def load_opus(import_module: Callable[[str], Any]) -> Tuple[bool, str]:
    """Does libopus load? discord.py ships libopus-0.x64.dll in discord/bin and
    loads it on first use; this forces that now, so a missing or blocked DLL
    shows up as a NO and not as a call that joins and hears nothing."""
    try:
        opus = import_module("discord.opus")
    except Exception as e:  # noqa: BLE001
        return False, "discord.opus did not import ({})".format(type(e).__name__)
    try:
        if opus.is_loaded():
            return True, "already loaded"
        loader = getattr(opus, "_load_default", None)
        if callable(loader) and loader() and opus.is_loaded():
            return True, "loaded the DLL that ships with discord.py"
    except Exception as e:  # noqa: BLE001
        return False, "{}: {}".format(type(e).__name__, str(e)[:100])
    return False, "libopus did not load"


# ------------------------------------------------------------ the check
def check(argv: Optional[Sequence[str]] = None, *,
          env: Optional[Mapping[str, str]] = None,
          import_module: Optional[Callable[[str], Any]] = None,
          version_of: Callable[[str], str] = _dist_version,
          free_ram: Callable[[], Optional[int]] = free_ram_bytes,
          directory: Optional[str] = None,
          repo: Optional[str] = None,
          home: Optional[str] = None,
          api_check: Optional[Callable[[], Dict[str, Any]]] = None,
          out: Optional[Callable[[str], None]] = None) -> int:
    """What is ready and what is not. No network; never prints the token."""
    env = os.environ if env is None else env
    imp = import_module or importlib.import_module
    ok = True
    locked = False

    def say(msg: str) -> None:
        _log(msg, out)

    def line(good: bool, name: str, fix: str = "") -> None:
        nonlocal ok
        ok = ok and good
        say(("  yes  " if good else "  NO   ") + name + (("   -> " + fix) if (fix and not good) else ""))

    def note(name: str, what: str) -> None:
        say("  --   {}   {}".format(name, what))

    say("astra_voice {} -- python {} at {}".format(__version__, sys.version.split()[0], sys.executable))

    # imports, with versions
    for mod, dist, pin, strict in IMPORTS:
        try:
            m = imp(mod)
        except Exception as e:  # noqa: BLE001
            line(False, "{} is installed".format(dist),
                 "run this check with the voice venv: {} -m astra_voice --check  ({})".format(VENV_PYTHON, type(e).__name__))
            continue
        ver = str(getattr(m, "__version__", "") or "") or version_of(dist)
        if strict and not ver:
            line(False, "{} (version unknown; pinned {})".format(dist, pin),
                 "the tested library version must be available before joining")
        elif ver and ver != pin:
            if strict:
                line(False, "{} {} (pinned {})".format(dist, ver, pin),
                     "the receive patch is written against {} {}; install exactly that into the voice venv".format(dist, pin))
            else:
                line(True, "{} {} (pinned {}; a different version is only a note)".format(dist, ver, pin))
        else:
            line(True, "{} {}".format(dist, ver or "(version unknown)"))
    for mod, dist in OPTIONAL_IMPORTS:
        try:
            imp(mod)
            line(True, "{} (optional; free RAM falls back to the Windows API without it)".format(dist))
        except Exception:  # noqa: BLE001
            note(dist, "not installed (optional)")

    # libopus
    good, detail = load_opus(imp)
    line(good, "libopus: " + detail,
         "discord/bin/libopus-0.x64.dll must be present in the voice venv's discord.py")

    # the private APIs of discord.py and davey that the receive path reaches into: a library update that
    # moved one is a deaf bot twenty minutes into a call, so it is a NO here, before anything connects
    try:
        api = (api_check or real_api_check)()
        failed = [str(x) for x in (api.get("failed") or [])]
        drift = api.get("version_drift") or {}  # computed by apicheck, printed nowhere until the 2026-10-05 review
        api_note = ("; versions differ from the tested ones: " + ", ".join(
            "{} {} (tested {})".format(k, v[0], v[1]) for k, v in sorted(drift.items()))) if drift else ""
        line(bool(api.get("ok")), "receive-path private APIs ({} checks{})".format(len(api.get("checks") or []), api_note),
             "moved or gone: {}{}; the receive patch is written against discord.py 2.7.1 and davey 0.1.6"
             .format("; ".join(failed[:4]), " ..." if len(failed) > 4 else ""))
    except Exception as e:  # noqa: BLE001
        line(False, "receive-path private APIs could be checked",
             "run this check with the voice venv ({}: {})".format(type(e).__name__, str(e)[:80]))

    # her ears and mouth, on disk
    stt, detail = find_stt_model(env, home)
    line(stt is not None, "STT model: " + detail,
         "the faster-whisper base model her ears use must be in the hub cache (HF_HUB_OFFLINE=1 downloads nothing); "
         "ASTRA_VOICE_STT_MODEL names a folder")
    piper, detail = find_piper_voice(env, repo)
    line(piper is not None, "Piper voice: " + detail,
         "her voice file lives in her repo (CONFIG.voice.piper_model); ASTRA_VOICE_PIPER_VOICE names another")

    # the token: present or not, nothing more
    line(bool(str(env.get("ASTRA_DISCORD_TOKEN", "") or "").strip()), "ASTRA_DISCORD_TOKEN is set in this shell",
         'PowerShell:  $env:ASTRA_DISCORD_TOKEN = "<the bot token>"')

    # memory
    free = free_ram()
    need = min_free_bytes(env)
    line(free is not None and free >= need,
         "free RAM {} (needs {} to join)".format(_gb(free), _gb(need)),
         "close something first: the voice process needs about 0.9 GB and the 3B model must keep its memory")

    # one voice process
    vdir = voice_dir(env) if directory is None else directory
    lpath = _lock.lock_path(vdir)
    try:
        locked = _lock.held_by_other(lpath)
    except Exception as e:  # noqa: BLE001
        locked = False
        line(False, "voice process lock could be checked",
             "could not test {} ({})".format(lpath, type(e).__name__))
    else:
        if locked:
            pid = _lock.holder_pid(lpath)
            line(False, "no other voice process (one IS running{})".format(" -- pid {}".format(pid) if pid else ""),
                 "two voice processes would both join and both answer; stop the other one first")
        else:
            line(True, "no other voice process")

    # the parts of the package
    for part in PARTS_OWN + PARTS_PENDING:
        full = "astra_voice." + part
        try:
            imp(full)
            line(True, full + " imports")
        except Exception as e:  # noqa: BLE001
            if part in PARTS_PENDING and isinstance(e, ModuleNotFoundError) and getattr(e, "name", None) == full:
                note(full, "not built yet")
            else:
                line(False, full + " imports", "{}: {}".format(type(e).__name__, str(e)[:100]))

    say("  voice dir: " + str(vdir))
    say("  her repo (read only, for her voice file): " + str(repo_root(env) if repo is None else repo))
    if ok:
        say("READY -- the voice stack is in place")
        return 0
    say("NOT READY -- fix the NO lines above")
    return 3 if locked else 2
