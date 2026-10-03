"""A second supervisor must not start a second Astra cognitive process."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
_CHILD = """
import sys
import time
from pathlib import Path
from app_instance import acquire_app_instance

root, status_path, mode, predecessor = sys.argv[1:5]
acquired = acquire_app_instance(root, handoff_from_pid=predecessor or None)
Path(status_path).write_text('acquired' if acquired else 'duplicate', encoding='ascii')
if acquired and mode == 'hold':
    time.sleep(30)
"""


def _launch(lock_root: Path, status_path: Path, *, mode: str, predecessor: int = 0):
    env = os.environ.copy()
    env.pop("ASTRA_RESTART_HANDOFF_PID", None)
    return subprocess.Popen(
        [sys.executable, "-u", "-c", _CHILD, str(lock_root), str(status_path),
         mode, str(predecessor) if predecessor else ""],
        cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True,
    )


def _status(path: Path, proc: subprocess.Popen, *, timeout: float = 6.0) -> str:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if path.exists():
            value = path.read_text(encoding="ascii")
            if value:
                return value
        if proc.poll() is not None:
            out, err = proc.communicate(timeout=1)
            pytest.fail(f"guard subprocess exited {proc.returncode}: {out} {err}")
        time.sleep(0.02)
    pytest.fail("guard subprocess did not return before timeout")


@pytest.mark.skipif(os.name != "nt", reason="Windows named mutex")
def test_duplicate_exits_and_crash_releases_mutex(tmp_path: Path):
    holder = _launch(tmp_path, tmp_path / "holder.txt", mode="hold")
    try:
        assert _status(tmp_path / "holder.txt", holder) == "acquired"
        duplicate = _launch(tmp_path, tmp_path / "duplicate.txt", mode="once")
        assert _status(tmp_path / "duplicate.txt", duplicate) == "duplicate"
        assert duplicate.wait(timeout=3) == 0

        holder.kill()  # Simulate a crash: the OS must release the mutex.
        holder.wait(timeout=3)
        successor = _launch(tmp_path, tmp_path / "successor.txt", mode="once")
        assert _status(tmp_path / "successor.txt", successor) == "acquired"
        assert successor.wait(timeout=3) == 0
    finally:
        if holder.poll() is None:
            holder.kill()
            holder.wait(timeout=3)


@pytest.mark.skipif(os.name != "nt", reason="Windows named mutex")
def test_deliberate_restart_waits_for_old_process(tmp_path: Path):
    holder = _launch(tmp_path, tmp_path / "holder.txt", mode="hold")
    successor = None
    try:
        assert _status(tmp_path / "holder.txt", holder) == "acquired"
        successor = _launch(
            tmp_path, tmp_path / "successor.txt", mode="once",
            predecessor=holder.pid,
        )
        time.sleep(0.2)
        assert successor.poll() is None
        assert not (tmp_path / "successor.txt").exists()
        unrelated = _launch(tmp_path, tmp_path / "unrelated.txt", mode="once")
        assert _status(tmp_path / "unrelated.txt", unrelated) == "duplicate"
        assert unrelated.wait(timeout=3) == 0

        holder.kill()
        holder.wait(timeout=3)
        assert _status(tmp_path / "successor.txt", successor) == "acquired"
        assert successor.wait(timeout=3) == 0
    finally:
        if holder.poll() is None:
            holder.kill()
            holder.wait(timeout=3)
        if successor is not None and successor.poll() is None:
            successor.kill()
            successor.wait(timeout=3)


def test_app_claims_guard_before_model_or_memory_setup():
    source = (ROOT / "app.py").read_text(encoding="utf-8")
    assert source.index("_acquire_app_instance(") < source.index("_pin_local_model_env(_ROOT)")
    assert source.index("_acquire_app_instance(") < source.index("from flask import Flask")
    assert "raise SystemExit(0)" in source
    assert "raise SystemExit(2)" in source


@pytest.mark.parametrize("guard_result,expected_exit", [("False", 0), ("raise", 2)])
def test_app_exits_before_imports_when_duplicate_or_guard_fails(guard_result, expected_exit):
    # A fake guard stops at app.py's first gate. Importing its other modules
    # here would touch the real checkout's models and databases.
    code = f"""
import runpy, sys, types
fake = types.ModuleType('app_instance')
def acquire(*args, **kwargs):
    {'raise OSError("mutex unavailable")' if guard_result == 'raise' else 'return False'}
fake.acquire_app_instance = acquire
sys.modules['app_instance'] = fake
runpy.run_path('app.py', run_name='__main__')
"""
    result = subprocess.run(
        [sys.executable, "-c", code], cwd=ROOT,
        capture_output=True, text=True, timeout=5,
    )
    assert result.returncode == expected_exit, result.stderr


def test_supervisor_consumes_handoff_after_one_app_attempt():
    source = (ROOT / "run_astra.bat").read_text(encoding="utf-8")
    assert source.index('set "RC=%errorlevel%"') < source.index(
        'set "ASTRA_RESTART_HANDOFF_PID="'
    ) < source.index("if %RC%==42")
