"""intero_async.py -- Fix C (Wren, 25 Nov 2026).

ASTRA_INTERO_ASYNC=1: POST /vessel/interoception keeps admission and the
freshness/lease write on the request thread and answers at once. The accepted
side-effect chain (interoception.record and the work after it) runs on one
background worker, in order. A single pending slot coalesces to the latest
snapshot if the worker is busy, so posts do not pile up. Receipts and
action_sources from every packet are kept, in order, and stored losslessly
before the latest snapshot is processed.

Off (any value other than exactly "1"): this module is unused; the handler
does what it did before.
"""
from __future__ import annotations

import os
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

try:
    from log import get_logger
    log = get_logger("APP")
except ImportError:
    # Unit tests that import this module outside her tree.
    import logging
    log = logging.getLogger("APP")

_LOCK = threading.Lock()
_CV = threading.Condition(_LOCK)
_pending: Optional[Dict[str, Any]] = None
_worker: Optional[threading.Thread] = None
_work: Optional[Callable[[Dict[str, Any], Dict[str, Any]], Dict[str, Any]]] = None
_store_receipts: Optional[Callable[[Dict[str, Any], Dict[str, Any]], None]] = None
_extras: Dict[str, Any] = {}
_last_timing_log = 0.0
_TIMING_EVERY_S = 5.0
_TIMING_SLOW_S = 0.5


def async_on() -> bool:
    return os.environ.get("ASTRA_INTERO_ASYNC", "0") == "1"


def set_work(fn: Callable[[Dict[str, Any], Dict[str, Any]], Dict[str, Any]]) -> None:
    global _work
    _work = fn


def set_store_receipts(fn: Callable[[Dict[str, Any], Dict[str, Any]], None]) -> None:
    global _store_receipts
    _store_receipts = fn


def reply_extras() -> Dict[str, Any]:
    with _LOCK:
        return dict(_extras)


class StepTimer:
    """Per-step timings for one accepted post. Log with a one-argument f-string."""

    def __init__(self) -> None:
        self.times: List[Tuple[str, float]] = []

    def add(self, name: str, dt: float) -> None:
        self.times.append((str(name), float(dt)))

    def run(self, name: str, fn: Callable[[], Any]) -> Any:
        t0 = time.perf_counter()
        try:
            return fn()
        finally:
            self.add(name, time.perf_counter() - t0)

    def slowest(self) -> Optional[Tuple[str, float]]:
        if not self.times:
            return None
        return max(self.times, key=lambda row: row[1])

    def log_if_due(self) -> None:
        global _last_timing_log
        slow = self.slowest()
        if slow is None:
            return
        now = time.time()
        if not (slow[1] >= _TIMING_SLOW_S or now - _last_timing_log >= _TIMING_EVERY_S):
            return
        _last_timing_log = now
        parts = ",".join(f"{n}={dt*1000:.0f}ms" for n, dt in self.times)
        # One-argument f-string only (no extra logger args, no % formatting).
        msg = f"[intero_async] slowest={slow[0]} {slow[1]*1000:.0f}ms steps={parts}"
        log.info(msg)


def _receipt_packet(packet: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """A compact packet that still carries every action_sources / receipts field."""
    if not isinstance(packet, dict):
        return None
    out: Dict[str, Any] = {}
    if packet.get("publisher") is not None:
        out["publisher"] = packet["publisher"]
    if packet.get("publisher_id") is not None:
        out["publisher_id"] = packet["publisher_id"]
    sources = packet.get("action_sources")
    if sources:
        out["action_sources"] = list(sources) if isinstance(sources, list) else sources
    if packet.get("receipts") is not None:
        out["receipts"] = packet["receipts"]
    wb = packet.get("world_body")
    if isinstance(wb, dict):
        wb_out: Dict[str, Any] = {}
        if wb.get("publisher") is not None:
            wb_out["publisher"] = wb["publisher"]
        if wb.get("publisher_id") is not None:
            wb_out["publisher_id"] = wb["publisher_id"]
        wb_src = wb.get("action_sources")
        if wb_src:
            wb_out["action_sources"] = list(wb_src) if isinstance(wb_src, list) else wb_src
        if wb.get("receipts") is not None:
            wb_out["receipts"] = wb["receipts"]
        if wb_out:
            out["world_body"] = wb_out
    if "action_sources" in out or "receipts" in out or "world_body" in out:
        return out
    return None


def _store_one(packet: Dict[str, Any], admission: Dict[str, Any]) -> None:
    fn = _store_receipts
    if fn is None:
        return
    rec = _receipt_packet(packet)
    if rec is None:
        return
    fn(rec, admission)


def _ensure_worker() -> None:
    global _worker
    if _worker is not None and _worker.is_alive():
        return
    t = threading.Thread(target=_loop, name="intero_async", daemon=True)
    _worker = t
    t.start()


def submit(data: Dict[str, Any], admission: Dict[str, Any]) -> None:
    """Queue an accepted post. Coalesce to the latest snapshot if one is already pending."""
    if not isinstance(data, dict):
        data = {}
    if not isinstance(admission, dict):
        admission = {}
    rec = _receipt_packet(data)
    with _CV:
        global _pending
        if _pending is None:
            _pending = {
                "snapshot": data,
                "admission": admission,
                "predecessors": [],
            }
        else:
            # Keep the previous snapshot's receipts, then replace the snapshot.
            prev = _pending["snapshot"]
            prev_rec = _receipt_packet(prev)
            if prev_rec is not None:
                _pending["predecessors"].append(prev_rec)
            if rec is not None and prev_rec is None:
                # current snapshot had no receipts; still a no-op append
                pass
            _pending["snapshot"] = data
            _pending["admission"] = admission
        _ensure_worker()
        _CV.notify()


def _loop() -> None:
    global _pending
    while True:
        with _CV:
            while _pending is None:
                _CV.wait()
            job = _pending
            _pending = None
        _process(job)


def _process(job: Dict[str, Any]) -> None:
    timer = StepTimer()
    admission = job.get("admission") or {}
    snapshot = job.get("snapshot") or {}
    for prev in job.get("predecessors") or []:
        try:
            timer.run("store_receipts", lambda p=prev: _store_one(p, admission))
        except Exception as err:  # noqa: BLE001
            msg = f"[intero_async] predecessor receipts failed: {type(err).__name__}"
            log.warning(msg)
    work = _work
    extras: Dict[str, Any] = {}
    if work is not None:
        try:
            extras = work(snapshot, admission, timer) or {}
        except Exception as err:  # noqa: BLE001
            msg = f"[intero_async] accepted chain failed: {type(err).__name__}"
            log.warning(msg)
    timer.log_if_due()
    if isinstance(extras, dict) and extras:
        with _LOCK:
            global _extras
            _extras = extras


# Reset helper for tests (does not stop a running worker mid-job).
def _reset_for_tests() -> None:
    global _pending, _extras, _last_timing_log, _work, _store_receipts
    with _CV:
        _pending = None
        _extras = {}
        _last_timing_log = 0.0
        _CV.notify_all()
