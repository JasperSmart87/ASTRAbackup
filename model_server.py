"""Astra's own model server: stock llama.cpp llama-server, no LM Studio app.

ASTRA_OWN_MODEL_SERVER (default 1, Jasper 2026-10-13). In api mode the app starts
(or re-attaches to) a pinned official llama.cpp build serving the same
Ministral-3-3B GGUF + mmproj that LM Studio served, on 127.0.0.1:8089, and points
ASTRA_LLM_URL at it before config is imported. 0 = exactly the old behaviour:
nothing is started and ASTRA_LLM_URL is untouched (LM Studio on :1234).

Decisions (Jasper): official llama.cpp download; the server keeps running across
Astra restarts and stops on a final shutdown/sleep; context 16384; LM Studio's
sampling copied and pinned; he closes LM Studio himself.

Server flags: -c 16384, --parallel 1, --ctx-checkpoints 0, all GPU layers,
flash-attn on, no --mlock, --cache-ram 0 (no host-RAM prompt cache: the PC runs
near 1 GB free), --alias mistralai/ministral-3-3b.

Sampling pinned from LM Studio (read-only, 2026-10-13): the per-model config
(.lmstudio/.internal/user-concrete-model-default-config/mistralai/ministral-3-3b.json)
has no operation fields, there is no preset, and model.yaml sets no sampling, so
LM Studio used its built-in defaults: temperature 0.8, top-k 40, top-p 0.95,
min-p 0.05, repeat penalty 1.1. llama-server's own repeat-penalty default is
1.0, so all five are passed explicitly. Astra still sends temperature per request.

ASTRA_OWN_MODEL_8B (default 1, batch 20261013-1925-model8b): serve Ministral 3 8B Instruct 2512
Q4_K_M + mmproj-F16 from C:\\Astra\\models\\ministral-3-8b (unsloth GGUF) with a q8_0 KV cache
(-ctk q8_0 -ctv q8_0; flash-attn is already on). Files missing -> logged, the 3B is served.
The alias stays mistralai/ministral-3-3b so config.py's model ids need no change.
0 = exactly the 3B command as before.
ASTRA_OWN_MODEL_SAMPLING (default 1): with the 8B, the server default temperature follows
Mistral's model card ("a temperature below 0.1 for daily-driver and production") -> 0.05; the
card gives no top-k/top-p/min-p/repeat values, so the pinned ones stay. Astra still sends her
own per-request temperatures, which override this default. 0 = the LM Studio pins.
ASTRA_OWN_MODEL_MMPROJ_CPU_FALLBACK (default 1): if llama-server exits out of memory while
loading, it is started once more with --no-mmproj-offload (vision encoder on the CPU).
0 = no retry.
ASTRA_OWN_MODEL_NO_MMAP (default 0, package 20261019-2359-model-ram-trim): 1 adds --load-mode none.
With mmap (the default) Windows llama.cpp keeps the whole GGUF mapped and its pages in the server's working set
(unmap_fragment is a no-op on Windows), ~3.8 GB of RAM that the free-RAM voice gate counts as used even though
every layer is on the GPU. Without mmap the weights are read straight into VRAM and only the CPU-side tensors
(token embeddings) stay in RAM. Changing it changes command(), so start() replaces a running server at boot.

Overrides: ASTRA_OWN_MODEL_PORT, ASTRA_OWN_MODEL_CTX, ASTRA_LLAMA_CPP_DIR,
ASTRA_OWN_MODEL_GGUF, ASTRA_OWN_MODEL_MMPROJ, ASTRA_LLAMA_DEVICE.
ASTRA_LLAMA_DEVICE (Vulkan builds only): --device, and --mmproj-device when the projector is
offloaded. Unset or "auto" = pick the discrete Vulkan device with the most VRAM from
--list-devices (iGPU names are skipped: they often advertise shared system RAM as VRAM, which
would otherwise beat a 32 GB card). If none remain, most VRAM among Vulkan devices. "none"/
"off"/"cpu" = no device flags. Any other value is passed through (e.g. Vulkan1). If
--list-devices fails, no flag is added. CUDA builds (no ggml-vulkan.dll beside the exe) never
get these flags, so pointing LLAMA_BUILD back at b11580 keeps the old command.
CLI: python model_server.py status|start|stop|smoke
"""
from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import threading
import time
import urllib.request

class _LazyLog:
    """Astra's logger, fetched on first use: log.py reads config lazily, and boot()
    must set ASTRA_LLM_URL before anything imports config."""
    def __getattr__(self, name):
        try:
            from log import get_logger  # noqa: PLC0415
            target = get_logger("MODEL_SERVER")
        except Exception:  # noqa: BLE001 -- the CLI outside the app tree
            target = logging.getLogger("MODEL_SERVER")
        fn = getattr(target, name)
        # Astra's logger takes one preformatted message; format %-style args here.
        return lambda msg, *args: fn((msg % args) if args else msg)


log = _LazyLog()

LLAMA_BUILD = "b11580-vulkan"
HOME = r"C:\Astra\llama.cpp"
ALIAS = "mistralai/ministral-3-3b"
_LMS_MODELS = os.path.join(os.path.expanduser("~"), ".lmstudio", "models", "lmstudio-community",
                           "Ministral-3-3B-Instruct-2512-GGUF")
M8_DIR = r"C:\Astra\models\ministral-3-8b"
M8_GGUF = "Ministral-3-8B-Instruct-2512-Q4_K_M.gguf"
M8_MMPROJ = "mmproj-F16.gguf"
M8_TEMP = "0.05"     # Mistral model card: "a temperature below 0.1 for daily-driver and production"
_OOM = ("out of memory", "failed to allocate", "cudamalloc failed", "unable to allocate")
_warned_missing = False
SAMPLING = {"--temp": "0.8", "--top-k": "40", "--top-p": "0.95", "--min-p": "0.05", "--repeat-penalty": "1.1"}
BACKOFF = (5, 10, 20, 40, 80, 160, 300)
HEALTHY_RESET_S = 600
_watch = None
_booted = False
_watch_stop = threading.Event()


def enabled():
    return os.environ.get("ASTRA_OWN_MODEL_SERVER", "1").strip().lower() not in ("0", "off", "no", "false")


def port():
    return int(os.environ.get("ASTRA_OWN_MODEL_PORT", "8089"))


def ctx():
    return int(os.environ.get("ASTRA_OWN_MODEL_CTX", "16384"))


def base_url():
    return "http://127.0.0.1:%d/v1" % port()


def owns(url):
    """True when url points at this server (used by the context probe)."""
    u = str(url or "").rstrip("/")
    return enabled() and u in (base_url(), base_url().replace("127.0.0.1", "localhost"))


def exe():
    return os.path.join(os.environ.get("ASTRA_LLAMA_CPP_DIR") or os.path.join(HOME, LLAMA_BUILD), "llama-server.exe")

def _is_vulkan_build():
    """True when the resolved llama-server folder ships ggml-vulkan.dll (Windows Vulkan build)."""
    return os.path.isfile(os.path.join(os.path.dirname(exe()), "ggml-vulkan.dll"))


def _looks_like_igpu(name):
    n = " ".join(name.lower().replace("(tm)", " ").replace("(r)", " ").split())
    if "radeon graphics" in n and "rx " not in n and "ai pro" not in n:
        return True
    return any(s in n for s in (
        "uhd graphics", "iris xe", "iris plus", "intel graphics",
        "basic render driver", "llvmpipe", "swiftshader",
    ))


def _parse_list_devices(text):
    """Parse `llama-server --list-devices` into [{id, name, mib, free_mib}, ...]."""
    import re
    out = []
    pat = re.compile(
        r"^\s*(\S+):\s*(.+?)\s*\((\d+)\s*MiB(?:\s*,\s*(\d+)\s*MiB free)?\)\s*$",
        re.I,
    )
    for line in (text or "").splitlines():
        m = pat.match(line)
        if not m:
            continue
        out.append({
            "id": m.group(1),
            "name": m.group(2).strip(),
            "mib": int(m.group(3)),
            "free_mib": int(m.group(4)) if m.group(4) else None,
        })
    return out


def pick_vulkan_device(listing):
    """Prefer a discrete Vulkan device with the most VRAM; see ASTRA_LLAMA_DEVICE notes."""
    vulkan = [d for d in _parse_list_devices(listing) if d["id"].lower().startswith("vulkan")]
    if not vulkan:
        return None
    discrete = [d for d in vulkan if not _looks_like_igpu(d["name"])]
    pool = discrete if discrete else vulkan
    best = max(pool, key=lambda d: d["mib"])
    return best["id"]


def _list_devices_text():
    try:
        flags = 0
        if sys.platform == "win32":
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.run(
            [exe(), "--list-devices"],
            capture_output=True,
            text=True,
            timeout=30,
            cwd=os.path.dirname(exe()) or None,
            creationflags=flags,
        )
        return (proc.stdout or "") + (proc.stderr or "")
    except Exception as exc:  # noqa: BLE001 -- fallback is "no --device flag"
        log.warning("[MODEL_SERVER] --list-devices failed (%s); starting without --device", exc)
        return ""


def resolve_llama_device():
    raw = os.environ.get("ASTRA_LLAMA_DEVICE", "").strip()
    low = raw.lower()
    if low in ("none", "off", "cpu"):
        return None
    if raw and low not in ("auto", "on"):
        return raw
    return pick_vulkan_device(_list_devices_text())


def vulkan_device_flags(mmproj_offload=True):
    """Extra argv for a Vulkan build, or [] (CUDA path, no device, or list-devices failed)."""
    if not _is_vulkan_build():
        return []
    dev = resolve_llama_device()
    if not dev:
        return []
    flags = ["--device", dev]
    if mmproj_offload:
        flags += ["--mmproj-device", dev]
    return flags

def _switch(name, default="1"):
    return os.environ.get(name, default).strip().lower() not in ("0", "off", "no", "false")


def use_8b():
    """ASTRA_OWN_MODEL_8B on and both 8B files present. Missing files are logged once; the 3B is served."""
    global _warned_missing
    if not _switch("ASTRA_OWN_MODEL_8B"):
        return False
    missing = [p for p in (os.path.join(M8_DIR, M8_GGUF), os.path.join(M8_DIR, M8_MMPROJ)) if not os.path.isfile(p)]
    if missing:
        if not _warned_missing:
            log.warning("[MODEL_SERVER] ASTRA_OWN_MODEL_8B=1 but %s missing; serving the 3B", ", ".join(missing))
            _warned_missing = True
        return False
    return True


def gguf():
    if os.environ.get("ASTRA_OWN_MODEL_GGUF"):
        return os.environ["ASTRA_OWN_MODEL_GGUF"]
    if use_8b():
        return os.path.join(M8_DIR, M8_GGUF)
    return os.path.join(_LMS_MODELS, "Ministral-3-3B-Instruct-2512-Q4_K_M.gguf")


def mmproj():
    if os.environ.get("ASTRA_OWN_MODEL_MMPROJ"):
        return os.environ["ASTRA_OWN_MODEL_MMPROJ"]
    if use_8b():
        return os.path.join(M8_DIR, M8_MMPROJ)
    return os.path.join(_LMS_MODELS, "mmproj-Ministral-3-3B-Instruct-2512-F16.gguf")


def sampling():
    s = dict(SAMPLING)
    if use_8b() and _switch("ASTRA_OWN_MODEL_SAMPLING"):
        s["--temp"] = M8_TEMP
    return s


CACHE_RAM_MIB = 8192


def cache_ram_mib() -> int:
    """ASTRA_OWN_MODEL_CACHE_RAM (Wren for Jasper, 3 Dec 2026; default on = 8192 MiB; 0 = --cache-ram 0 as before;
    a number above 1 = that many MiB, at most 32768). llama-server's host-RAM prompt cache: when her voice reply and
    tool prompts (and a solo turn) take turns on slot 0, the one coming back is restored from RAM instead of being
    computed again from the start. --cache-ram 0 was chosen when the PC ran near 1 GB free (the laptop); the
    tower has tens of GB free."""
    raw = os.environ.get("ASTRA_OWN_MODEL_CACHE_RAM", "1").strip().lower()
    if raw in ("0", "off", "no", "false"):
        return 0
    if raw in ("", "1", "on", "yes", "true"):
        return CACHE_RAM_MIB
    try:
        return max(0, min(32768, int(float(raw))))
    except ValueError:
        return CACHE_RAM_MIB


def command(mmproj_cpu=False):
    cmd = [exe(), "-m", gguf(), "--mmproj", mmproj(), "--host", "127.0.0.1", "--port", str(port()),
           "-c", str(ctx()), "--parallel", "1", "--ctx-checkpoints", "0", "-ngl", "all", "-fa", "on",
           "--cache-ram", str(cache_ram_mib()), "--alias", ALIAS, "--jinja", "--no-webui"]
    try:   # ASTRA_SLOT_PIN (Wren, 27 Oct 2026; default off): 2 slots, hers pinned to 0, the yes/no helper's to 1
        import slot_pin as _slot_pin  # noqa: PLC0415
        if _slot_pin.on():
            i = cmd.index("-c")
            cmd[i:i + 4] = _slot_pin.server_args(ctx())   # replaces "-c", ctx, "--parallel", "1"
    except Exception as exc:  # noqa: BLE001 -- any doubt: the single-slot command as before
        log.warning("[MODEL_SERVER] slot pin skipped (%s); single slot as before", exc)
    if use_8b():
        cmd += ["-ctk", "q8_0", "-ctv", "q8_0"]
    if mmproj_cpu:
        cmd += ["--no-mmproj-offload"]
    if _switch("ASTRA_OWN_MODEL_NO_MMAP", "0"):
        cmd += ["--load-mode", "none"]   # read weights into VRAM; no 5 GB file mapping left in RAM
    for k, v in sampling().items():
        cmd += [k, v]
    if use_8b() and os.environ.get("ASTRA_VOICE_LORA_LIVE", "0").strip() == "1":
        # voice_tool_lora (Wren, 27 Oct 2026; default off): the 8B tool-call LoRA, only once its gate passed AND
        # Jasper signed it off (tools/voice_tool_lora_attach.py). Any doubt -> no adapter. A change here changes
        # command(), so start() replaces the server at her next boot; unset/0 = exactly the old command.
        try:
            from tools import voice_tool_lora_attach as _vtla
            cmd += _vtla.server_args(gguf(), log)
        except Exception as exc:  # noqa: BLE001
            log.warning("[MODEL_SERVER] voice tool-call LoRA check failed (%s); serving without it", exc)
    if os.environ.get("ASTRA_SLEEP_LORA_LIVE", "0") == "1":
        # sleep_lora_live (Wren, 29 Oct 2026; Jasper approved t906u; default off): her sleep-trained 8B LoRA at the
        # scale in sleep_lora_live.json (0.5) or ASTRA_SLEEP_LORA_SCALE. sleep_lora_live.check() verifies the pinned
        # sha256 and that it was trained for the base served now; any doubt -> no adapter, one [SLEEP_LORA] line.
        # Only an exact "1" enters here; unset/0 = exactly the old command.
        try:
            import sleep_lora_live as _sll  # noqa: PLC0415
            cmd += _sll.server_args(gguf(), log, cwd=os.path.dirname(exe()))
        except Exception as exc:  # noqa: BLE001
            log.warning("[SLEEP_LORA] sleep adapter check failed (%s); starting without it", exc)
    cmd += vulkan_device_flags(mmproj_offload=not mmproj_cpu)
    return cmd


def _out_of_memory(logpath):
    try:
        with open(logpath, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 65536))
            tail = f.read().decode("utf-8", "replace").lower()
    except OSError as exc:
        log.warning("[MODEL_SERVER] could not read %s to check for out-of-memory: %s", logpath, exc)
        return False
    return any(k in tail for k in _OOM)


def _state_path():
    return os.path.join(HOME, "server-state.json")


def _read_state():
    try:
        with open(_state_path(), encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}
    except Exception as exc:  # noqa: BLE001
        log.warning("[MODEL_SERVER] state file unreadable (%s: %s); treating as no server", type(exc).__name__, exc)
        return {}


def _write_state(state):
    os.makedirs(HOME, exist_ok=True)
    tmp = _state_path() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=1)
    os.replace(tmp, _state_path())


def _get(path, timeout=3.0):
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
            "http://127.0.0.1:%d%s" % (port(), path), timeout=timeout) as r:
        return r.status, r.read()


def healthy(timeout=3.0):
    try:
        return _get("/health", timeout)[0] == 200
    except Exception:  # noqa: BLE001 -- "not healthy" is the answer, not an error
        return False


def props():
    status, raw = _get("/props", 3.0)
    return json.loads(raw.decode("utf-8", "replace"))


def loaded_ctx():
    """(n_ctx, n_ctx_train) from /props and /v1/models; 0 where unreported."""
    n = int(((props().get("default_generation_settings") or {}).get("n_ctx")) or 0)
    train = 0
    try:
        doc = json.loads(_get("/v1/models", 3.0)[1].decode("utf-8", "replace"))
        for m in doc.get("data") or []:
            train = int(((m.get("meta") or {}).get("n_ctx_train")) or 0) or train
    except Exception as exc:  # noqa: BLE001
        log.debug("[MODEL_SERVER] n_ctx_train unreported: %s", exc)
    return n, train


def _pid_alive(pid):
    if not pid:
        return False
    out = subprocess.run(["tasklist", "/FI", "PID eq %d" % int(pid), "/NH", "/FO", "CSV"],
                         capture_output=True, text=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return "llama-server" in (out.stdout or "")


def _lmstudio_running():
    if os.environ.get("ASTRA_NO_LMSTUDIO", "0") == "1":   # selfmap_r26: port 1234 is not asked at all
        return False
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open("http://127.0.0.1:1234/v1/models", timeout=1.5):
            return True
    except Exception:  # noqa: BLE001
        return False


def start(wait_s=120.0):
    """Start the server (or confirm the one already running). Returns its pid."""
    st = _read_state()
    if st.get("pid") and _pid_alive(st["pid"]):
        if st.get("command") in (command(), command(mmproj_cpu=True)):
            log.info("[MODEL_SERVER] re-attached to running llama-server pid %s on :%d (kept across restart)", st["pid"], port())
            end = time.monotonic() + wait_s
            while not healthy() and time.monotonic() < end:
                time.sleep(1.0)
            return st["pid"]
        log.info("[MODEL_SERVER] running server pid %s has different settings; replacing it", st["pid"])
        stop("settings changed")
        _watch_stop.clear()
    elif healthy():
        raise RuntimeError("port %d already answers but is not a llama-server this app started; refusing to start a second" % port())
    for path in (exe(), gguf(), mmproj()):
        if not os.path.isfile(path):
            raise FileNotFoundError("own model server needs " + path)
    return _launch(wait_s, mmproj_cpu=False)


def _launch(wait_s, mmproj_cpu):
    if _lmstudio_running():
        log.warning("[MODEL_SERVER] LM Studio's server is also answering on :1234 -- two copies of the model "
                    "would share the 8 GB GPU. Close LM Studio.")
    logs = os.path.join(HOME, "logs")
    os.makedirs(logs, exist_ok=True)
    logfile = open(os.path.join(logs, "llama-server-%s.log" % time.strftime("%Y%m%d-%H%M%S")), "ab")
    flags = (getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)
             | getattr(subprocess, "CREATE_NO_WINDOW", 0))
    cmd = command(mmproj_cpu=mmproj_cpu)
    proc = subprocess.Popen(cmd, stdout=logfile, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                            cwd=os.path.dirname(exe()), creationflags=flags, close_fds=True)
    logfile.close()
    _write_state({"pid": proc.pid, "command": cmd, "started": time.time(), "build": LLAMA_BUILD, "log": logfile.name})
    log.info("[MODEL_SERVER] started llama-server %s pid %d on :%d (ctx %d, model %s%s); log %s",
             LLAMA_BUILD, proc.pid, port(), ctx(), os.path.basename(gguf()),
             ", vision encoder on CPU" if mmproj_cpu else "", logfile.name)
    end = time.monotonic() + wait_s
    while time.monotonic() < end:
        if healthy():
            log.info("[MODEL_SERVER] healthy after %.1fs", wait_s - (end - time.monotonic()))
            return proc.pid
        if proc.poll() is not None:
            if (not mmproj_cpu and _switch("ASTRA_OWN_MODEL_MMPROJ_CPU_FALLBACK") and _out_of_memory(logfile.name)):
                log.warning("[MODEL_SERVER] llama-server ran out of memory at load (code %s); retrying once with "
                            "--no-mmproj-offload (vision encoder on the CPU)", proc.returncode)
                return _launch(max(30.0, end - time.monotonic()), mmproj_cpu=True)
            raise RuntimeError("llama-server exited with code %s during load; see %s" % (proc.returncode, logfile.name))
        time.sleep(1.0)
    if wait_s > 0:
        log.warning("[MODEL_SERVER] not healthy after %.0fs; still loading or stuck -- see %s", wait_s, logfile.name)
    return proc.pid


def stop(reason="stop"):
    """Stop the server this app started. Used on a final shutdown/sleep, never on restart."""
    _watch_stop.set()
    st = _read_state()
    pid = st.get("pid")
    if not pid or not _pid_alive(pid):
        log.info("[MODEL_SERVER] nothing to stop (%s)", reason)
    else:
        subprocess.run(["taskkill", "/PID", str(int(pid)), "/T", "/F"], capture_output=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        log.info("[MODEL_SERVER] stopped llama-server pid %s (%s)", pid, reason)
    try:
        os.remove(_state_path())
    except FileNotFoundError:
        pass


def _watchdog():
    """Crash restart with backoff; the backoff resets after HEALTHY_RESET_S of health."""
    attempt, healthy_since = 0, time.monotonic()
    while not _watch_stop.wait(5.0):
        if healthy(timeout=5.0):
            if attempt and time.monotonic() - healthy_since > HEALTHY_RESET_S:
                attempt = 0
            continue
        st = _read_state()
        if st.get("pid") and _pid_alive(st["pid"]):
            continue  # alive but busy or still loading: health can lag under load
        delay = BACKOFF[min(attempt, len(BACKOFF) - 1)]
        log.error("[MODEL_SERVER] llama-server is gone; restarting in %ds (attempt %d)", delay, attempt + 1)
        if _watch_stop.wait(delay):
            return
        attempt += 1
        try:
            start(wait_s=120.0)
            healthy_since = time.monotonic()
        except Exception as exc:  # noqa: BLE001
            log.error("[MODEL_SERVER] restart failed: %s: %s", type(exc).__name__, exc)


def booted():
    """True once boot() put this app process on the own server (ASTRA_OWN_MODEL_SERVER on, api mode)."""
    return _booted


def boot(root=None):
    """Called by app.py before config is imported. Returns True when the own server is in use."""
    if not enabled():
        log.info("[MODEL_SERVER] ASTRA_OWN_MODEL_SERVER=0: using ASTRA_LLM_URL as before")
        return False
    if (os.environ.get("ASTRA_LLM_MODE") or "api").strip().lower() != "api":
        log.info("[MODEL_SERVER] ASTRA_LLM_MODE is not api; own server not started")
        return False
    global _booted
    _booted = True
    previous = os.environ.get("ASTRA_LLM_URL")
    os.environ["ASTRA_LLM_URL"] = base_url()
    log.info("[MODEL_SERVER] ASTRA_LLM_URL -> %s (was %s)", base_url(), previous or "unset/LM Studio default")
    global _watch
    def _bring_up():
        try:
            start(wait_s=180.0)
        except Exception as exc:  # noqa: BLE001
            log.error("[MODEL_SERVER] could not start: %s: %s", type(exc).__name__, exc)
        _watchdog()
    _watch_stop.clear()
    _watch = threading.Thread(target=_bring_up, name="astra-model-server", daemon=True)
    _watch.start()
    return True


def _smoke():
    import base64, struct, zlib
    t0 = time.monotonic()
    pid = start(wait_s=180.0)
    print("pid", pid, "healthy", healthy(), "load %.1fs" % (time.monotonic() - t0))
    print("/health", _get("/health")[0])
    print("ctx", loaded_ctx())
    def post(body):
        req = urllib.request.Request("http://127.0.0.1:%d/v1/chat/completions" % port(), data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        t = time.monotonic()
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=120) as r:
            doc = json.loads(r.read())
        return time.monotonic() - t, doc["choices"][0]["message"]["content"], doc.get("usage")
    print("chat", post({"model": ALIAS, "messages": [{"role": "user", "content": "In one short sentence, say hello to Jasper."}],
                        "max_tokens": 40, "temperature": 0}))
    w, h = 64, 64  # a solid red PNG
    raw = b"".join(b"\x00" + b"\xff\x00\x00" * w for _ in range(h))
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")
    url = "data:image/png;base64," + base64.b64encode(png).decode()
    print("vision", post({"model": ALIAS, "max_tokens": 30, "temperature": 0, "messages": [{"role": "user", "content": [
        {"type": "text", "text": "What colour fills this image? One word."}, {"type": "image_url", "image_url": {"url": url}}]}]}))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    what = (sys.argv[1:] or ["status"])[0]
    if what == "start":
        print(start())
    elif what == "stop":
        stop("cli")
    elif what == "smoke":
        _smoke()
    else:
        print(json.dumps({"enabled": enabled(), "healthy": healthy(), "state": _read_state(), "command": command()}, indent=1))