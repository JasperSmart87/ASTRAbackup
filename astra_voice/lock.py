"""lock.py -- one voice process at a time (the bridge's kernel-lock idiom).

Two voice processes on one bot token would both join the channel, both
transcribe it, and both answer: the same reason astra_discord.py holds
bridge.lock (two bridges post every reply twice). Same method, and the same
reasons it beats a pid or heartbeat file:

- the lock is KERNEL-ENFORCED and released by the kernel on any death, a hard
  kill included, so there is no stale file to clean and no window between two
  launches (a pid file has both: two starts within half a second both read
  "nobody here", and a recycled pid reads as alive);
- `held_by_other` takes the lock and lets it go again, so `--check` can ask
  "is a voice process running?" without becoming one.

The holder also writes its pid at byte 8 of the file (the lock covers byte 0
only, so other processes can still read it). The pid is a courtesy for the
message "already running (pid N)"; the lock is the fact.
"""
from __future__ import annotations

import os
from typing import Optional

_PID_OFFSET = 8
_PID_WIDTH = 16


def lock_path(directory: str) -> str:
    return os.path.join(str(directory), "voice.lock")


def try_lock(path: str) -> Optional[int]:
    """Take the lock without waiting: the fd, or None if another process (or
    another handle in this one) holds it. Keep the fd for your whole life."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0))
    try:
        if os.name == "nt":
            import msvcrt  # noqa: PLC0415
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl  # noqa: PLC0415
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return None
    try:
        os.lseek(fd, _PID_OFFSET, os.SEEK_SET)
        os.write(fd, ("%-*d" % (_PID_WIDTH, os.getpid())).encode("ascii"))
    except OSError:
        pass                                          # the pid is a courtesy
    return fd


def unlock(fd: int) -> None:
    try:
        if os.name == "nt":
            import msvcrt  # noqa: PLC0415
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        else:
            import fcntl  # noqa: PLC0415
            fcntl.flock(fd, fcntl.LOCK_UN)
    except OSError:
        pass
    try:
        os.close(fd)
    except OSError:
        pass


def holder_pid(path: str) -> Optional[int]:
    """The pid the holder wrote, or None. Only meaningful while the lock is
    held: a hard kill leaves the number behind."""
    try:
        with open(path, "rb") as fh:
            fh.seek(_PID_OFFSET)
            raw = fh.read(_PID_WIDTH).decode("ascii", "replace").strip()
        return int(raw) if raw.isdigit() else None
    except OSError:
        return None


def held_by_other(path: str) -> bool:
    """Is another voice process holding the lock right now? Takes the lock and
    gives it straight back. Storage errors propagate so preflight reports
    unknown readiness instead of claiming that an inaccessible lock is free."""
    fd = try_lock(path)
    if fd is None:
        return True
    unlock(fd)
    return False
