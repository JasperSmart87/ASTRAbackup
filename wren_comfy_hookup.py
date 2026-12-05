"""
wren_comfy_hookup.py - points Astra's image tool at the ComfyUI install in
astra_comfy/ComfyUI_windows_portable and makes the hookup survive ComfyUI
starting after she does.

Switch: ASTRA_COMFY_HOOKUP=1 turns this on. Off (unset/0) = comfy_tool.py
behaves exactly as before.

Knobs (all optional):
  ASTRA_COMFY_ROOT          portable folder (default <astra>/astra_comfy/ComfyUI_windows_portable)
  ASTRA_COMFY_WORKFLOW_DIR  API-format templates (default <ROOT>/astra_workflows,
                            falls back to <astra>/comfy_workflows if ROOT has none)
  ASTRA_COMFY_VRAM_POLICY   warn (default) | refuse | off
  ASTRA_COMFY_MIN_FREE_MB   free VRAM wanted before a job (default 2048)
  ASTRA_COMFY_FREE_AFTER    1 (default) = POST /free after each job so ComfyUI
                            hands VRAM back to llama-server
  ASTRA_COMFY_HOOKUP_TIMEOUT seconds per image (default 600)
  ASTRA_COMFY_ONDEMAND      1 (default) = when an image is requested and the
                            generator is down, start it and wait for readiness
                            (about 90 s). 0 disables. Never starts at boot.

Read-only toward ComfyUI except: POST /prompt (her own job, existing path) and
POST /free (only when ASTRA_COMFY_FREE_AFTER=1). On-demand start launches the
local AMD launcher when she (or the generate-image button) asks for an image.
"""
from __future__ import annotations

import json
import os
import subprocess
import threading
import time
import urllib.request
from typing import Any, Callable, Dict, List, Optional

try:
    from log import get_logger
    log = get_logger("COMFY_HOOKUP")
except Exception:  # noqa: BLE001
    import logging
    log = logging.getLogger("COMFY_HOOKUP")

_HERE = os.path.dirname(os.path.abspath(__file__))
_NUMERIC_KEYS = {"seed", "steps", "cfg", "width", "height", "batch_size", "denoise"}
_state = {"was_reachable": None}
_start_lock = threading.Lock()

# Windows: new process group + no window, so the launcher does not steal this console.
_CREATE_NEW_PROCESS_GROUP = 0x00000200
_CREATE_NO_WINDOW = 0x08000000

_OFF = ("0", "off", "no", "false")
_ON = ("1", "on", "yes", "true")


def enabled() -> bool:
    return os.environ.get("ASTRA_COMFY_HOOKUP", "0").strip().lower() in _ON


def ondemand_on() -> bool:
    """Default on. 0 / off / no / false disables. Does not start anything by itself."""
    return os.environ.get("ASTRA_COMFY_ONDEMAND", "1").strip().lower() not in _OFF


def ondemand_timeout() -> float:
    try:
        return float(os.environ.get("ASTRA_COMFY_ONDEMAND_TIMEOUT", "90"))
    except ValueError:
        return 90.0


def root() -> str:
    return os.environ.get("ASTRA_COMFY_ROOT") or os.path.join(_HERE, "astra_comfy", "ComfyUI_windows_portable")


def comfy_dir() -> str:
    r = root()
    inner = os.path.join(r, "ComfyUI")
    return inner if os.path.isdir(inner) else r


def output_dir() -> str:
    return os.path.join(comfy_dir(), "output")


def workflow_dir() -> str:
    env = os.environ.get("ASTRA_COMFY_WORKFLOW_DIR")
    if env:
        return env
    primary = os.path.join(root(), "astra_workflows")
    if os.path.isfile(os.path.join(primary, "_manifest.json")):
        return primary
    return os.path.join(_HERE, "comfy_workflows")


def timeout() -> float:
    try:
        return float(os.environ.get("ASTRA_COMFY_HOOKUP_TIMEOUT", "600"))
    except ValueError:
        return 600.0


def launcher_bat() -> str:
    return os.path.join(root(), "run_amd_gpu.bat")


def launch_log_path() -> str:
    return os.path.join(_HERE, "logs", "comfy_ondemand.log")


def _get(base_url: str, path: str, t: float = 5.0) -> Any:
    with urllib.request.urlopen(base_url + path, timeout=t) as r:
        return json.loads(r.read() or b"null")


def system_stats(bridge: Any) -> Optional[Dict]:
    try:
        return _get(bridge.base_url, "/system_stats")
    except Exception:  # noqa: BLE001
        return None


def reachable(bridge: Any) -> bool:
    """Lazy reconnect check via /system_stats; logs once on each change."""
    ok = system_stats(bridge) is not None
    prev = _state["was_reachable"]
    if ok != prev:
        if ok:
            log.info(f"ComfyUI reachable at {bridge.base_url} (root {root()}) - visual cortex awake.")
        else:
            log.info(f"ComfyUI not reachable at {bridge.base_url} - will retry on next image request.")
        _state["was_reachable"] = ok
    return ok


def _announce(status: Optional[Callable[[str], None]], line: str) -> None:
    """A plain line she can see. No backend product name."""
    try:
        log.info(line)
    except Exception:  # noqa: BLE001
        pass
    if status is None:
        return
    try:
        status(line)
    except Exception:  # noqa: BLE001
        log.debug("image-generator status callback failed", exc_info=True)


def _creationflags() -> int:
    if os.name != "nt":
        return 0
    return _CREATE_NEW_PROCESS_GROUP | _CREATE_NO_WINDOW


def _launch_detached() -> None:
    """Start the AMD image-generator launcher in the background. No console steal."""
    bat = launcher_bat()
    if not os.path.isfile(bat):
        raise FileNotFoundError("image generator launcher is missing")
    cwd = os.path.dirname(bat)
    log_path = launch_log_path()
    os.makedirs(os.path.dirname(log_path), exist_ok=True)
    logf = open(log_path, "a", encoding="utf-8")
    try:
        logf.write("\n--- launch %s ---\n" % time.strftime("%Y-%m-%d %H:%M:%S"))
        logf.flush()
        kwargs: Dict[str, Any] = dict(
            args=["cmd.exe", "/c", bat] if os.name == "nt" else ["bash", bat],
            cwd=cwd,
            stdin=subprocess.DEVNULL,
            stdout=logf,
            stderr=subprocess.STDOUT,
            close_fds=False,
        )
        flags = _creationflags()
        if flags:
            kwargs["creationflags"] = flags
            si = subprocess.STARTUPINFO()
            si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            si.wShowWindow = 0  # SW_HIDE
            kwargs["startupinfo"] = si
        subprocess.Popen(**kwargs)
    except Exception:
        logf.close()
        raise
    else:
        # The child keeps the handle; this end can close.
        logf.close()


def ensure_ready(bridge: Any, status: Optional[Callable[[str], None]] = None,
                 timeout: Optional[float] = None) -> Optional[str]:
    """If the image generator is down and on-demand is on, start it and wait.

    Call only from an image request, never at boot.
    None = ready to run the job. A string = the plain reason to stop.
    A lock prevents two launches at once; a second request waits on the first.
    """
    if reachable(bridge):
        return None
    if not ondemand_on():
        return "The image generator is not running."
    wait_s = ondemand_timeout() if timeout is None else float(timeout)
    with _start_lock:
        if reachable(bridge):
            return None
        _announce(status, "image generator starting (about 30 s)")
        try:
            _launch_detached()
        except Exception as e:  # noqa: BLE001
            log.warning("image generator launch failed: %s", e)
            return "The image generator could not be started."
        deadline = time.time() + wait_s
        while time.time() < deadline:
            if system_stats(bridge) is not None:
                _state["was_reachable"] = True
                _announce(status, "image generator ready")
                return None
            time.sleep(1.0)
        return "The image generator did not become ready in time (waited about 90 s)."


def vram_gate(bridge: Any) -> Optional[str]:
    """None = go ahead. A string = refuse with this message."""
    policy = os.environ.get("ASTRA_COMFY_VRAM_POLICY", "warn").strip().lower()
    if policy == "off":
        return None
    stats = system_stats(bridge) or {}
    devs = stats.get("devices") or []
    if not devs:
        return None
    free_mb = int(devs[0].get("vram_free", 0)) // (1024 * 1024)
    try:
        want = int(os.environ.get("ASTRA_COMFY_MIN_FREE_MB", "2048"))
    except ValueError:
        want = 2048
    _state["vram_fact"] = ""
    if free_mb >= want:
        return None
    msg = (f"GPU has {free_mb} MiB free, under the {want} MiB wanted for an image "
           f"(llama-server shares this card).")
    _state["vram_fact"] = msg + " The image went ahead; ComfyUI offloads to RAM and runs slower."   # audit F4
    if policy == "refuse":
        return "VISUAL CORTEX BUSY: " + msg + " Try again when the GPU is freer."
    log.warning(msg + " Going ahead; ComfyUI will offload to RAM and run slower.")
    return None


def mem_fact() -> str:
    """audit F4 (ASTRA_SWAP_MEM_TOLD): the 2 GB check's result for the last image, as a fact ('' when it passed)."""
    return str(_state.get("vram_fact") or "")


def free_after(bridge: Any, force: bool = False) -> bool:
    """POST /free. force=True (the LLM swap) frees even when ASTRA_COMFY_FREE_AFTER=0."""
    if not force and os.environ.get("ASTRA_COMFY_FREE_AFTER", "1").strip().lower() in ("0", "off", "no", "false"):
        return False
    try:
        body = json.dumps({"unload_models": True, "free_memory": True}).encode()
        req = urllib.request.Request(bridge.base_url + "/free", data=body,
                                     headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=10) as r:
            r.read()
        log.info("Asked ComfyUI to unload models and free VRAM after the job.")
        return True
    except Exception as e:  # noqa: BLE001
        log.warning(f"ComfyUI /free failed (non-fatal): {e}")
        return False


def workflow_model_kind(workflow: Any) -> str:
    """Which model list a Comfy API-format workflow should use: unet, checkpoint, or any."""
    unet = False
    ckpt = False
    if isinstance(workflow, dict):
        for node in workflow.values():
            if not isinstance(node, dict):
                continue
            ct = str(node.get("class_type") or "")
            if ct in ("UNETLoader", "UNETLoaderGGUF"):
                unet = True
            elif ct in ("CheckpointLoaderSimple", "CheckpointLoader", "CheckpointLoaderNF4"):
                ckpt = True
    if unet and not ckpt:
        return "unet"
    if ckpt and not unet:
        return "checkpoint"
    return "any"


def list_models(bridge: Any, kind: Optional[str] = None) -> List[str]:
    """Checkpoints and/or diffusion (UNET) models; disk listing if ComfyUI is down.

    kind: 'checkpoint', 'unet', or None/'any' for both (the old behaviour).
    """
    want = (kind or "any").strip().lower()
    names: List[str] = []
    loaders = []
    if want in ("any", "", "checkpoint"):
        loaders.append(("CheckpointLoaderSimple", "ckpt_name"))
    if want in ("any", "", "unet"):
        loaders.append(("UNETLoader", "unet_name"))
    for node, field in loaders:
        try:
            info = _get(bridge.base_url, f"/object_info/{node}")
            vals = info.get(node, {}).get("input", {}).get("required", {}).get(field, [[]])[0]
            names.extend(v for v in vals if isinstance(v, str) and v not in names)
        except Exception:  # noqa: BLE001
            pass
    if names:
        return names
    subs = []
    if want in ("any", "", "checkpoint"):
        subs.append("checkpoints")
    if want in ("any", "", "unet"):
        subs.extend(("diffusion_models", "unet"))
    for sub in subs:
        d = os.path.join(comfy_dir(), "models", sub)
        if os.path.isdir(d):
            names.extend(sorted(f for f in os.listdir(d) if f.endswith((".safetensors", ".ckpt", ".gguf"))))
    return names


def coerce_numbers(workflow: Dict[str, Any]) -> Dict[str, Any]:
    """After placeholder substitution, turn numeric strings back into numbers."""
    for node in workflow.values():
        inputs = node.get("inputs", {}) if isinstance(node, dict) else {}
        for k, v in list(inputs.items()):
            if k in _NUMERIC_KEYS and isinstance(v, str):
                try:
                    inputs[k] = int(v) if v.lstrip("-").isdigit() else float(v)
                except ValueError:
                    pass
    return workflow


def explain_failure(bridge: Any, prompt_id: str) -> str:
    """Pull ComfyUI's own error text for a failed prompt, if any."""
    if not prompt_id or prompt_id.startswith("COMFY ERROR"):
        return ""
    try:
        h = _get(bridge.base_url, f"/history/{prompt_id}")
        status = (h.get(prompt_id) or {}).get("status") or {}
        for kind, data in status.get("messages", []):
            if kind == "execution_error":
                return f"{data.get('node_type', '?')}: {data.get('exception_message', '')}".strip()[:300]
        return status.get("status_str", "") or ""
    except Exception:  # noqa: BLE001
        return ""
