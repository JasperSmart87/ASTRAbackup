"""Windows application audio capture, scoped to a selected native window's process tree."""
from __future__ import annotations
import ctypes
import hashlib
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading
import time

_build_lock = threading.Lock()


def audio_target(root, parents, active):
    """Choose the closest common owner of active audio processes inside this tree."""
    paths = []
    for pid in set(active):
        path, seen = [], set()
        while pid and pid not in seen:
            seen.add(pid); path.append(pid)
            if pid == root:
                paths.append(list(reversed(path)))
                break
            pid = parents.get(pid, 0)
    if not paths:
        return root
    common = root
    for level in zip(*paths):
        if len(set(level)) != 1:
            break
        common = level[0]
    return common


def window_pid(hwnd):
    if sys.platform != 'win32':
        raise OSError('Application audio capture requires Windows.')
    from ctypes import wintypes
    user = ctypes.WinDLL('user32', use_last_error=True)
    user.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user.GetWindowThreadProcessId.restype = wintypes.DWORD
    pid = wintypes.DWORD()
    if not user.GetWindowThreadProcessId(wintypes.HWND(int(hwnd)), ctypes.byref(pid)) or not pid.value:
        raise OSError('The selected window is unavailable.')
    return pid.value


def selected_process(hwnd):
    import psutil
    import comtypes
    from pycaw.pycaw import AudioUtilities
    root = window_pid(hwnd)
    parents = {p.info['pid']:p.info['ppid'] for p in psutil.process_iter(['pid', 'ppid'])}
    comtypes.CoInitialize()
    try:
        active = [s.ProcessId for s in AudioUtilities.GetAllSessions() if s.State == 1]
    finally:
        comtypes.CoUninitialize()
    target = audio_target(root, parents, active)
    process = psutil.Process(target)
    # The target must still be in this window's tree after session enumeration.
    if target != root and root not in [p.pid for p in process.parents()]:
        raise OSError('The selected audio process changed.')
    own_tree = audio_target(root, parents, [os.getpid()]) == os.getpid()
    return {'root_pid':root, 'pid':target, 'process_name':process.name(),
            'created':process.create_time(), 'excludes_astra':not own_tree}


def helper_path():
    root = Path(__file__).resolve().parent
    source = root/'tools/native/ProcessAudioCapture.cs'
    digest = hashlib.sha256(source.read_bytes()).hexdigest()[:16]
    output = root/'work/native_helpers'/('ProcessAudioCapture-'+digest+'.exe')
    with _build_lock:
        if not output.is_file():
            compiler = Path(os.environ.get('SystemRoot', r'C:\Windows'))/'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
            if not compiler.is_file():
                raise OSError('The Windows C# compiler is unavailable for application audio capture.')
            output.parent.mkdir(parents=True, exist_ok=True)
            result = subprocess.run([str(compiler), '/nologo', '/platform:x64', '/out:'+str(output), str(source)],
                capture_output=True, timeout=30, creationflags=subprocess.CREATE_NO_WINDOW)
            if result.returncode:
                raise OSError('Application audio helper build failed: '+result.stdout.decode(errors='replace')[-800:])
    return output


class ProcessAudioStream:
    rate, channels = 48000, 2

    def __init__(self, hwnd, stopped=None):
        self.hwnd = int(hwnd)
        self.source = selected_process(hwnd)
        self.pending = queue.Queue(maxsize=64)
        self.closed = threading.Event()
        self.stopped = stopped or threading.Event()
        self.checked_at = time.monotonic()
        self.process = subprocess.Popen([str(helper_path()), str(hwnd), str(self.source['pid'])],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            creationflags=subprocess.CREATE_NO_WINDOW)
        self.reader = threading.Thread(target=self._read, name='watch-process-pcm', daemon=True)
        self.reader.start()
        try:
            header = self.pending.get(timeout=12)
            expected = f"ASTRA_PROCESS_AUDIO 48000 2 {self.source['pid']}\n".encode()
            if header != expected:
                raise OSError('Application audio capture did not start: '+str(header)[:300])
        except Exception:
            self.close()
            raise

    def _put(self, item):
        while not self.closed.is_set() and not self.stopped.is_set():
            try:
                self.pending.put(item, timeout=.2)
                return
            except queue.Full:
                pass

    def _read(self):
        try:
            header = self.process.stdout.readline(128)
            self._put(header)
            if not header.startswith(b'ASTRA_PROCESS_AUDIO '):
                return
            while not self.closed.is_set():
                block = self.process.stdout.read(4096)
                if not block:
                    self._put(None)
                    return
                self._put(block)
        except (OSError, ValueError):
            self._put(None)

    def read(self, frames, exception_on_overflow=False):
        if frames != 1024:
            raise ValueError('Application audio uses 1024-frame blocks.')
        while not self.closed.is_set() and not self.stopped.is_set():
            if time.monotonic()-self.checked_at > 3:
                current = selected_process(self.hwnd)
                self.checked_at = time.monotonic()
                if any(current[k] != self.source[k] for k in ('root_pid', 'pid', 'created')):
                    raise OSError('Selected application audio changed; reconnecting.')
            try:
                block = self.pending.get(timeout=.25)
            except queue.Empty:
                if self.process.poll() is not None:
                    raise OSError('Application audio helper exited.')
                continue
            if block is None:
                detail = self.process.stderr.read(1200).decode(errors='replace')
                raise OSError(detail or 'Application audio capture ended.')
            return block
        raise OSError('Application audio capture stopped.')

    def close(self):
        self.closed.set()
        if self.process.poll() is None:
            try:
                self.process.stdin.write(b'stop\n'); self.process.stdin.flush()
                self.process.wait(timeout=2)
            except (OSError, subprocess.TimeoutExpired):
                self.process.kill(); self.process.wait(timeout=2)
        self.reader.join(timeout=1)
        for pipe in (self.process.stdin, self.process.stdout, self.process.stderr):
            pipe.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()
