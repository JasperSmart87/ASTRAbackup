"""Process-wide GPU slot for local HF models (8GB laptop reality).

Vision (qwen2-vl-2b) and architect (qwen2.5-coder-7b 4-bit) cannot co-reside.
Live FAIL 2026-08-05: concurrent loads → architect "dispatched on CPU" soft-fail,
then mid-load process death / neural link severed.

All heavy CUDA load/generate paths should:
  with gpu_slot.hold("architect"|"vision"):
      ...

RLock so available() → _load() → generate() can nest on the same thread.
"""
from __future__ import annotations

import os
import math
import threading
import time
from contextlib import contextmanager
from typing import Iterator, Optional

from log import get_logger

log = get_logger("GPU_SLOT")

_lock = threading.RLock()
_holder: Optional[str] = None
_holder_since: float = 0.0
_waiters_lock = threading.Lock()
_waiters = {}
_thread = threading.local()
_foreground_count = 0


def foreground_requested():
    with _waiters_lock:
        return _foreground_count > 0


def is_foreground():
    return bool(getattr(_thread, 'foreground', False))


@contextmanager
def foreground(enabled=True):
    global _foreground_count
    previous = is_foreground()
    if not enabled or previous:
        yield
        return
    _thread.foreground = True
    with _waiters_lock:
        _foreground_count += 1
    try:
        yield
    finally:
        with _waiters_lock:
            _foreground_count -= 1
        _thread.foreground = previous



def waiting(who: str) -> bool:
    """Whether another request is waiting for the current GPU operation."""
    with _waiters_lock:
        return _waiters.get(who, 0) > 0


def holder() -> Optional[str]:
    return _holder


def free_vram_gb() -> float:
    try:
        import torch
        if not (getattr(torch, "cuda", None) and torch.cuda.is_available()):
            return 0.0
        free, _tot = torch.cuda.mem_get_info()
        return float(free) / 1e9
    except Exception:
        return 0.0


def vram_measurable() -> bool:
    """True when torch can see a CUDA/ROCm device, so free_vram_gb() is a reading.

    On a machine whose text model runs in a separate llama-server (Vulkan on the AMD card) and whose torch
    is CPU-only, free_vram_gb() returns 0.0 because it cannot look, not because nothing is free. A gate
    that reads that 0.0 as "no room" blocks forever. See gate_blocks_on_vram().
    """
    try:
        import torch
        return bool(getattr(torch, "cuda", None) and torch.cuda.is_available())
    except Exception:
        return False


def gate_blocks_on_vram() -> bool:
    """False when free VRAM cannot be read (ASTRA_GPU_GATE_UNMEASURABLE_OPEN=0 restores: always block on 0.0)."""
    if os.environ.get("ASTRA_GPU_GATE_UNMEASURABLE_OPEN", "1") == "0":
        return True
    return vram_measurable()


def wait_free_gb(min_gb: float, *, timeout_s: float = 90.0, tag: str = "") -> bool:
    """Poll until free VRAM >= min_gb or timeout. Returns True if enough free."""
    min_gb = _finite_number(min_gb, 'min_gb', positive=True)
    timeout_s = _finite_number(timeout_s, 'timeout_s')
    deadline = time.monotonic() + timeout_s
    last_log = 0.0
    while True:
        free = free_vram_gb()
        if free >= min_gb:
            if tag:
                log.info(f"[GPU_SLOT] {tag}: free VRAM {free:.2f}G >= {min_gb:.2f}G")
            return True
        now = time.monotonic()
        if now >= deadline:
            log.warn(
                f"[GPU_SLOT] {tag or 'wait'}: only {free:.2f}G free "
                f"(need {min_gb:.2f}G) after {timeout_s:.0f}s"
            )
            return False
        if now - last_log >= 5.0:
            log.info(
                f"[GPU_SLOT] {tag or 'wait'}: waiting for VRAM "
                f"(free={free:.2f}G need={min_gb:.2f}G holder={_holder!r})"
            )
            last_log = now
        time.sleep(min(0.4, max(0.0, deadline - now)))


def _finite_number(value, name, *, positive=False):
    try:
        if isinstance(value, bool):
            raise ValueError
        result = float(value)
        if not math.isfinite(result) or result < 0 or (positive and result == 0):
            raise ValueError
        return result
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f'{name} must be finite and {"positive" if positive else "nonnegative"}') from exc


@contextmanager
def hold(who: str, *, timeout_s: Optional[float] = None) -> Iterator[bool]:
    """Acquire the GPU slot. Yields True if acquired, False if timed out.

    timeout_s default: ASTRA_GPU_SLOT_TIMEOUT_S (120) or 120.
    """
    global _holder, _holder_since
    if timeout_s is None:
        try:
            timeout_s = _finite_number(os.environ.get("ASTRA_GPU_SLOT_TIMEOUT_S", "120") or "120", 'timeout_s')
        except ValueError:
            timeout_s = 120.0
    else:
        timeout_s = _finite_number(timeout_s, 'timeout_s')
    started = time.perf_counter()
    with _waiters_lock:
        _waiters[who] = _waiters.get(who, 0) + 1
    try:
        deadline = time.monotonic() + timeout_s
        got = False
        nested = bool(getattr(_thread, 'depth', 0))
        while True:
            remaining = max(0.0, deadline - time.monotonic())
            if not nested and not is_foreground() and foreground_requested():
                if remaining == 0:
                    break
                time.sleep(min(0.02, remaining))
                continue
            got = _lock.acquire(timeout=min(0.05, remaining))
            if got:
                if not nested and not is_foreground() and foreground_requested():
                    _lock.release()
                    got = False
                    if time.monotonic() >= deadline:
                        break
                    continue
                break
            if time.monotonic() >= deadline:
                break
    finally:
        with _waiters_lock:
            _waiters[who] -= 1
    # Diagnostics cannot own a slot or prevent its release.
    try:
        from response_timing import record
        record('gpu.queue_wait', time.perf_counter() - started, worker=who, acquired=got)
    except Exception:
        pass
    if not got:
        log.warn(f"[GPU_SLOT] {who} timed out waiting for slot (held by {_holder!r})")
        yield False
        return
    prev = _holder
    prev_since = _holder_since
    _thread.depth = getattr(_thread, "depth", 0) + 1
    _holder = who
    _holder_since = time.time()
    try:
        if prev and prev != who:
            log.info(f"[GPU_SLOT] {who} took slot (was {prev})")
        yield True
    finally:
        _holder = prev
        _holder_since = prev_since
        _thread.depth -= 1
        try:
            _lock.release()
        except RuntimeError:
            pass
