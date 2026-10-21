"""
wren_comfy_swap.py - pause-and-reload of her language model around one ComfyUI image job.

Switch: ASTRA_COMFY_LLM_SWAP=1 (needs ASTRA_COMFY_HOOKUP=1 too). Off = the hookup's warn/refuse VRAM
policy as before. Only used when her app owns llama-server (model_server.booted()); otherwise the
hookup's old path runs.

One image job, in order:
  1. gate     - refuse, as a fact, if: a Discord voice call is live; a person spoke within
                ASTRA_COMFY_SWAP_QUIET_S (120); a human turn is waiting or being answered
                (chat_priority.human_active); ComfyUI is down; she is shutting down; or
                ASTRA_COMFY_SWAP_MAX_PER_HOUR (4) swaps already ran this hour.
  2. hold     - new model calls (all of llm.py's HTTP, through wren_gate_transport) wait; in-flight
                calls get ASTRA_COMFY_SWAP_DRAIN_S (60) to finish, else the swap is called off.
  3. pause    - model_server's watchdog is stopped and joined first (so it cannot "rescue" the
                server mid-job), then model_server.stop() - the same taskkill her shutdown uses.
  4. job      - the staged ComfyUI workflow.
  5. finally  - POST /free (unload_models, free_memory), model_server.start() - the same command()
                as boot - wait for /health up to ASTRA_COMFY_SWAP_RELOAD_S (180), restart the
                watchdog thread, release the hold. A failed reload is logged
                "[COMFY_SWAP] reload failed" and the restarted watchdog's crash recovery takes over.
Every phase is logged [COMFY_SWAP] with seconds.
"""
from __future__ import annotations

import collections
import os
import sys
import threading
import time
from typing import Any, Callable, List, Optional, Tuple

try:
    from log import get_logger
    log = get_logger("COMFY_SWAP")
except Exception:  # noqa: BLE001
    import logging
    log = logging.getLogger("COMFY_SWAP")

IMAGE_FACT = "I'm making an image, back in a moment."

_cond = threading.Condition()
_paused = [False]
_inflight = [0]
_swap_lock = threading.Lock()
_swaps = collections.deque()          # monotonic start times, this process only
_told_waiting = [False]


def _f(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, str(default)))
    except ValueError:
        return float(default)


def enabled() -> bool:
    return os.environ.get("ASTRA_COMFY_LLM_SWAP", "0").strip().lower() in ("1", "on", "yes", "true")


def paused() -> bool:
    return _paused[0]


# ---------------------------------------------------------------- hold (llm.py side)

def wren_enter() -> None:
    """Called before every model HTTP request. Waits while a swap holds the model."""
    with _cond:
        if _paused[0]:
            hold = _f("ASTRA_COMFY_SWAP_HOLD_S", 900)
            t0 = time.monotonic()
            log.info(f"[COMFY_SWAP] a model call waits: {IMAGE_FACT}")
            while _paused[0] and time.monotonic() - t0 < hold:
                _cond.wait(1.0)
            if _paused[0]:
                log.warning(f"[COMFY_SWAP] a model call waited {hold:.0f}s and goes ahead without the model")
            else:
                log.info(f"[COMFY_SWAP] a held model call resumes after {time.monotonic() - t0:.1f}s")
        _inflight[0] += 1


def wren_leave() -> None:
    with _cond:
        _inflight[0] = max(0, _inflight[0] - 1)
        _cond.notify_all()


try:
    import httpx as _httpx

    class _WrenStream(_httpx.SyncByteStream):
        def __init__(self, inner):
            self._inner, self._done = inner, False

        def __iter__(self):
            yield from self._inner

        def close(self):
            try:
                self._inner.close()
            finally:
                if not self._done:
                    self._done = True
                    wren_leave()

    class WrenGateTransport(_httpx.BaseTransport):
        """httpx transport that holds requests during a swap and counts in-flight ones."""
        def __init__(self, inner=None):
            self._inner = inner or _httpx.HTTPTransport()

        def handle_request(self, request):
            wren_enter()
            try:
                resp = self._inner.handle_request(request)
            except BaseException:
                wren_leave()
                raise
            resp.stream = _WrenStream(resp.stream)
            return resp

        def close(self):
            self._inner.close()

    def wren_http_client(timeout) -> Optional["_httpx.Client"]:
        """httpx.Client for llm.py, or None when the swap switch is off (llm.py then builds its own as before)."""
        if not enabled():
            return None
        return _httpx.Client(timeout=timeout, transport=WrenGateTransport())
except Exception:  # noqa: BLE001  -- no httpx: the hold is unavailable, so the gate refuses swaps
    _httpx = None

    def wren_http_client(timeout):
        return None


# ---------------------------------------------------------------- gate

def _app():
    return sys.modules.get("app")


def _voice_busy() -> bool:
    a = _app()
    fn = getattr(a, "_discord_voice_busy", None) if a else None
    if callable(fn):
        return bool(fn())
    return False


def _last_human() -> float:
    a = _app()
    return float(getattr(a, "last_human_time", 0.0) or 0.0) if a else 0.0


def _human_active() -> bool:
    try:
        import chat_priority as _cp
        return bool(_cp.human_active() or _cp.waiting())
    except Exception:  # noqa: BLE001
        return False


def _ms():
    import model_server
    return model_server


def _swaps_last_hour() -> int:
    now = time.monotonic()
    while _swaps and now - _swaps[0] > 3600:
        _swaps.popleft()
    return len(_swaps)


def gate(bridge: Any, jasper_request: bool = False) -> Tuple[str, str]:
    """('ok', '') | ('refuse', fact) | ('fallback', why) - fallback = no swap possible, use the old policy.

    jasper_request=True (ASTRA_WEB_IMAGE_BUTTON, Jasper asked from my chat page): skips ONLY the quiet window
    and the hourly cap, and waits up to ASTRA_IMAGE_BUTTON_TURN_WAIT_S (60) for an in-flight turn instead of
    refusing at once. The voice-call, shutdown, ComfyUI and hold checks are the same."""
    try:
        ms = _ms()
        if not ms.booted():
            return "fallback", "my app does not own the model server"
    except Exception as e:  # noqa: BLE001
        return "fallback", f"model_server unavailable ({e})"
    if _httpx is None:
        return "refuse", "The model hold is unavailable (httpx missing), so I am not making an image."
    a = _app()
    if a is not None and getattr(a, "_shutting_down", False):
        return "refuse", "I am shutting down, so I am not making an image."
    if _voice_busy():
        return "refuse", "I am in a Discord voice call, so making an image waits until the call ends."
    if not jasper_request:
        quiet = _f("ASTRA_COMFY_SWAP_QUIET_S", 120)
        ago = time.time() - _last_human()
        if ago < quiet:
            return "refuse", f"Someone spoke with me {ago:.0f}s ago; making an image waits for {quiet:.0f}s of quiet."
    if _human_active():
        if not jasper_request:
            return "refuse", "A conversation turn is in flight, so making an image waits for it to finish."
        wait_s = _f("ASTRA_IMAGE_BUTTON_TURN_WAIT_S", 60)
        end = time.monotonic() + wait_s
        while _human_active() and time.monotonic() < end:
            time.sleep(0.5)
        if _human_active():
            return "refuse", f"A conversation turn was still in flight after {wait_s:.0f}s, so the image was not made."
        if _voice_busy():
            return "refuse", "I am in a Discord voice call, so making an image waits until the call ends."
    from wren_comfy_hookup import reachable
    if not reachable(bridge):
        return "refuse", "ComfyUI is not running, so I cannot make an image right now."
    cap = int(_f("ASTRA_COMFY_SWAP_MAX_PER_HOUR", 4))
    n = _swaps_last_hour()
    if n >= cap and not jasper_request:
        return "refuse", f"I have made {n} images this hour, which is my cap of {cap}."
    return "ok", ""


# ---------------------------------------------------------------- swap

def _push(phase: str, text: str) -> None:
    a = _app()
    fn = getattr(a, "push_event", None) if a else None
    if callable(fn):
        try:
            fn("status", {"source": "comfy_swap", "phase": phase, "text": text})
        except Exception:  # noqa: BLE001
            pass


def _release() -> None:
    with _cond:
        _paused[0] = False
        _cond.notify_all()


def _stop_watchdog(ms) -> bool:
    ms._watch_stop.set()
    w = getattr(ms, "_watch", None)
    if w is not None and w.is_alive() and w is not threading.current_thread():
        w.join(_f("ASTRA_COMFY_SWAP_WATCHDOG_JOIN_S", 15))
        if w.is_alive():
            return False
    return True


def _restart_watchdog(ms) -> None:
    ms._watch_stop.clear()
    w = getattr(ms, "_watch", None)
    if w is not None and w.is_alive():
        return
    t = threading.Thread(target=ms._watchdog, name="astra-model-server", daemon=True)
    ms._watch = t
    t.start()


def run_swapped(bridge: Any, job: Callable[[], Tuple[str, List[bytes]]],
                jasper_request: bool = False) -> Tuple[str, List[bytes]]:
    """Run job() with her model paused. Returns job()'s (prompt_id, images) or ('COMFY ERROR: <fact>', []).
    jasper_request: see gate(); his requests are not counted toward her hourly cap."""
    from wren_comfy_hookup import free_after, system_stats
    if not _swap_lock.acquire(blocking=False):
        return "COMFY ERROR: another image is already being made.", []
    t_all = time.monotonic()
    ms = _ms()
    stopped = False
    try:
        kind, why = gate(bridge, jasper_request)       # re-check right before pausing
        if kind != "ok":
            return f"COMFY ERROR: {why}", []
        t = time.monotonic()
        with _cond:
            _paused[0] = True
            _told_waiting[0] = False
            drain = _f("ASTRA_COMFY_SWAP_DRAIN_S", 60)
            end = time.monotonic() + drain
            while _inflight[0] > 0 and time.monotonic() < end:
                _cond.wait(0.5)
            busy = _inflight[0]
        if busy:
            _release()
            log.info(f"[COMFY_SWAP] called off: {busy} model call(s) still running after {drain:.0f}s")
            return "COMFY ERROR: a model call was still running, so I did not pause my model.", []
        log.info(f"[COMFY_SWAP] hold on, drained in {time.monotonic() - t:.1f}s")
        _push("making_image", IMAGE_FACT)
        t = time.monotonic()
        if not _stop_watchdog(ms):
            _restart_watchdog(ms)
            _release()
            log.warning("[COMFY_SWAP] called off: the model watchdog did not stop within the join timeout")
            return "COMFY ERROR: my model watchdog was busy, so I did not pause my model.", []
        ms.stop("comfy swap: making an image")
        stopped = True
        if not jasper_request:
            _swaps.append(time.monotonic())
        log.info(f"[COMFY_SWAP] model paused in {time.monotonic() - t:.1f}s")
        t = time.monotonic()
        try:
            result = job()
        except Exception as e:  # noqa: BLE001
            log.error(f"[COMFY_SWAP] ComfyUI job raised {type(e).__name__}: {e}")
            result = (f"COMFY ERROR: {e}", [])
        ok = bool(result[1])
        log.info(f"[COMFY_SWAP] ComfyUI job {'done' if ok else 'failed'} in {time.monotonic() - t:.1f}s")
        return result
    finally:
        if stopped:
            t = time.monotonic()
            free_after(bridge, force=True)
            st = system_stats(bridge) or {}
            devs = st.get("devices") or [{}]
            log.info(f"[COMFY_SWAP] ComfyUI freed in {time.monotonic() - t:.1f}s; GPU free now "
                     f"{int(devs[0].get('vram_free', 0)) // 1048576} MiB")
            t = time.monotonic()
            reload_s = _f("ASTRA_COMFY_SWAP_RELOAD_S", 180)
            healthy = False
            try:
                ms.start(wait_s=reload_s)
                end = t + reload_s
                healthy = ms.healthy()
                while not healthy and time.monotonic() < end:
                    time.sleep(1.0)
                    healthy = ms.healthy()
            except Exception as e:  # noqa: BLE001
                log.error(f"[COMFY_SWAP] reload failed: {type(e).__name__}: {e}")
            if healthy:
                log.info(f"[COMFY_SWAP] model reloaded and healthy in {time.monotonic() - t:.1f}s")
            else:
                log.error(f"[COMFY_SWAP] reload failed: no /health after {time.monotonic() - t:.0f}s; "
                          f"the model server watchdog takes over recovery")
            _restart_watchdog(ms)
            _release()
            _push("back", "I'm back." if healthy else "My model is still coming back.")
            log.info(f"[COMFY_SWAP] swap total {time.monotonic() - t_all:.1f}s (model "
                     f"{'healthy' if healthy else 'NOT healthy'})")
        _swap_lock.release()
