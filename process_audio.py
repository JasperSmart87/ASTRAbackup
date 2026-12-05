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


# watch_audio_pid_pkg (ASTRA_WATCH_AUDIO_PID_FIX, only "1"). Store-app windows (Media Player,
# Photos ...) are owned by ApplicationFrameHost.exe, which never plays the app's sound; the app's
# own process owns the CoreWindow child of that frame.  Off: none of this is called.
FRAME_HOSTS = ('applicationframehost.exe',)
SILENT_S = float(os.environ.get('ASTRA_WATCH_AUDIO_SILENT_S', '16') or 16)


def pid_fix_on():
    return os.environ.get('ASTRA_WATCH_AUDIO_PID_FIX', '0') == '1'


def hosted_pids(hwnd, root):
    """Processes, other than the frame host, that own child windows of this window (CoreWindow first)."""
    from ctypes import wintypes
    user = ctypes.WinDLL('user32', use_last_error=True)
    visit_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user.EnumChildWindows.argtypes = [wintypes.HWND, visit_type, wintypes.LPARAM]
    user.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user.GetWindowThreadProcessId.restype = wintypes.DWORD
    user.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    core, other = [], []
    def visit(child, _param):
        pid = wintypes.DWORD()
        user.GetWindowThreadProcessId(child, ctypes.byref(pid))
        if pid.value and pid.value != root and pid.value not in core and pid.value not in other:
            name = ctypes.create_unicode_buffer(256)
            user.GetClassNameW(child, name, 256)
            (core if name.value == 'Windows.UI.Core.CoreWindow' else other).append(pid.value)
        return True
    callback = visit_type(visit)
    user.EnumChildWindows(wintypes.HWND(int(hwnd)), callback, 0)
    return core + other


def audio_candidates(root, root_name, hosted, parents, active):
    """Ordered (tree_pid, capture_pid) pairs. A frame host's own tree is used only when it hosts nothing."""
    frame = str(root_name).lower() in FRAME_HOSTS
    roots = [p for p in hosted if p != root] if frame else []
    if not roots:
        roots = [root]
    out = []
    for tree in roots:
        pair = (tree, audio_target(tree, parents, active))
        if pair not in out:
            out.append(pair)
    return frame, out


def _tree_snapshot():
    import psutil
    import comtypes
    from pycaw.pycaw import AudioUtilities
    parents = {p.info['pid']:p.info['ppid'] for p in psutil.process_iter(['pid', 'ppid'])}
    comtypes.CoInitialize()
    try:
        active = [s.ProcessId for s in AudioUtilities.GetAllSessions() if s.State == 1]
    finally:
        comtypes.CoUninitialize()
    return parents, active


def _proc(pid):
    import psutil
    return psutil.Process(pid)


def _selected_candidate(hwnd, candidate):
    root = window_pid(hwnd)
    parents, active = _tree_snapshot()
    name = _proc(root).name()
    hosted = hosted_pids(hwnd, root) if str(name).lower() in FRAME_HOSTS else []
    frame, options = audio_candidates(root, name, hosted, parents, active)
    if candidate >= len(options):
        raise OSError('No further audio process for the selected window.')
    tree, target = options[candidate]
    process = _proc(target)
    if target != tree and tree not in [p.pid for p in process.parents()]:
        raise OSError('The selected audio process changed.')
    own_tree = audio_target(tree, parents, [os.getpid()]) == os.getpid()
    return {'root_pid':root, 'pid':target, 'process_name':process.name(),
            'created':process.create_time(), 'excludes_astra':not own_tree,
            'tree_pid':tree, 'candidate':candidate, 'candidates':len(options),
            'frame_hosted':frame, 'window_process':name}


def selected_process(hwnd, candidate=None):
    if candidate is not None:
        return _selected_candidate(hwnd, candidate)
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

    def __init__(self, hwnd, stopped=None, candidate=None):
        self.hwnd = int(hwnd)
        self.candidate, self.silent, self.heard_at, self.silence_limit = candidate, False, time.monotonic(), 0
        self.source = selected_process(hwnd) if candidate is None else selected_process(hwnd, candidate)
        if candidate is not None and (self.source['candidate']+1 < self.source['candidates'] or self.source['frame_hosted']):
            self.silence_limit = SILENT_S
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
                current = selected_process(self.hwnd) if self.candidate is None else selected_process(self.hwnd, self.candidate)
                self.checked_at = time.monotonic()
                if any(current[k] != self.source[k] for k in ('root_pid', 'pid', 'created')):
                    raise OSError('Selected application audio changed; reconnecting.')
            if self.silence_limit and time.monotonic()-self.heard_at > self.silence_limit:
                self.silent = True
                raise OSError(f'Selected application audio was digital silence for {self.silence_limit:g} s.')
            try:
                block = self.pending.get(timeout=.25)
            except queue.Empty:
                if self.process.poll() is not None:
                    raise OSError('Application audio helper exited.')
                continue
            if block is None:
                detail = self.process.stderr.read(1200).decode(errors='replace')
                raise OSError(detail or 'Application audio capture ended.')
            if self.silence_limit and block.strip(b'\x00'):
                self.heard_at = time.monotonic()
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
