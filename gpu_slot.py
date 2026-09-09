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


def wait_free_gb(min_gb: float, *, timeout_s: float = 90.0, tag: str = "") -> bool:
    """Poll until free VRAM >= min_gb or timeout. Returns True if enough free."""
    deadline = time.time() + max(1.0, timeout_s)
    last_log = 0.0
    while True:
        free = free_vram_gb()
        if free >= min_gb:
            if tag:
                log.info(f"[GPU_SLOT] {tag}: free VRAM {free:.2f}G >= {min_gb:.2f}G")
            return True
        now = time.time()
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
        time.sleep(0.4)


@contextmanager
def hold(who: str, *, timeout_s: Optional[float] = None) -> Iterator[bool]:
    """Acquire the GPU slot. Yields True if acquired, False if timed out.

    timeout_s default: ASTRA_GPU_SLOT_TIMEOUT_S (120) or 120.
    """
    global _holder, _holder_since
    if timeout_s is None:
        try:
            timeout_s = float(os.environ.get("ASTRA_GPU_SLOT_TIMEOUT_S", "120") or "120")
        except ValueError:
            timeout_s = 120.0
    started = time.perf_counter()
    with _waiters_lock:
        _waiters[who] = _waiters.get(who, 0) + 1
    try:
        got = _lock.acquire(timeout=max(1.0, timeout_s))
    finally:
        with _waiters_lock:
            _waiters[who] -= 1
    from response_timing import record
    record('gpu.queue_wait', time.perf_counter() - started, worker=who, acquired=got)
    if not got:
        log.warn(f"[GPU_SLOT] {who} timed out waiting for slot (held by {_holder!r})")
        yield False
        return
    prev = _holder
    _holder = who
    _holder_since = time.time()
    try:
        if prev and prev != who:
            log.info(f"[GPU_SLOT] {who} took slot (was {prev})")
        yield True
    finally:
        _holder = prev if prev and prev != who else None
        try:
            _lock.release()
        except RuntimeError:
            pass
