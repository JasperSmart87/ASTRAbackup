"""One live Astra dashboard/cognition process per checkout on Windows.

The supervisor may be started more than once. A named kernel mutex is held by
the actual ``python app.py`` process, so a second supervisor cannot start a
second cognitive loop or open the same memory databases. The kernel releases
the mutex even if that process crashes or is killed.
"""

from __future__ import annotations

import ctypes
import hashlib
import os
from ctypes import wintypes


_instance_mutex_handle = None


def _mutex_name(root: str) -> str:
    canonical = os.path.normcase(os.path.realpath(root))
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:32]
    return "Global\\AstraApp_" + digest


def acquire_app_instance(
    root: str, *, handoff_from_pid: str | None = None, handoff_timeout_ms: int = 15_000
) -> bool:
    """Keep the checkout's mutex for this process lifetime.

    Return ``False`` immediately for an ordinary duplicate. A successor
    launched by ``/api/restart`` carries a one-time predecessor PID and may
    wait briefly for that predecessor to finish its clean shutdown. The PID is
    scoped to that private child environment, then removed by the supervisor;
    Windows does not provide a documented mutex-owner PID query. No memory or
    application imports should happen before this function returns True.
    """
    global _instance_mutex_handle
    if _instance_mutex_handle is not None:
        return True
    if os.name != "nt":
        raise RuntimeError("Astra's app instance guard requires Windows")

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    create_mutex = kernel32.CreateMutexW
    create_mutex.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR)
    create_mutex.restype = wintypes.HANDLE
    close_handle = kernel32.CloseHandle
    close_handle.argtypes = (wintypes.HANDLE,)
    close_handle.restype = wintypes.BOOL
    wait_for_single_object = kernel32.WaitForSingleObject
    wait_for_single_object.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    wait_for_single_object.restype = wintypes.DWORD

    ctypes.set_last_error(0)
    handle = create_mutex(None, True, _mutex_name(root))
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())

    already_exists = ctypes.get_last_error() == 183  # ERROR_ALREADY_EXISTS
    if already_exists:
        try:
            predecessor_pid = int(handoff_from_pid or "0")
        except (TypeError, ValueError):
            predecessor_pid = 0
        if predecessor_pid <= 0 or predecessor_pid == os.getpid():
            close_handle(handle)
            return False
        # Only an intentionally spawned restart gets this bounded handoff.
        # WAIT_ABANDONED is expected when the predecessor uses os._exit(0).
        outcome = wait_for_single_object(handle, max(0, int(handoff_timeout_ms)))
        if outcome not in (0, 0x80):  # WAIT_OBJECT_0, WAIT_ABANDONED_0
            close_handle(handle)
            if outcome == 258:  # WAIT_TIMEOUT
                return False
            raise ctypes.WinError(ctypes.get_last_error())

    _instance_mutex_handle = handle
    return True
