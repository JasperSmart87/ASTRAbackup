"""Own a local Chroma server outside Astra's Python execution lock.

The database path is unchanged. Failed writes are never replayed here: a
transport timeout can mean that the server committed without returning a reply.
"""
import atexit
import os
from pathlib import Path
import queue
import socket
import subprocess
import sys
import threading
import time
import urllib.request

import chromadb
from chromadb.config import Settings
from filelock import FileLock
import httpx

_runtimes = {}
_lock = threading.RLock()


class ChromaEmbeddingAdapter:
    """Normalize vectors at the Chroma boundary; keep other embedder APIs intact."""
    def __init__(self, embedder):
        self.embedder=embedder

    def __getattr__(self, name):
        return getattr(self.embedder,name)

    def __call__(self, input):
        from chromadb.api.types import normalize_embeddings
        return normalize_embeddings(self.embedder(input))

    def embed_query(self, input):
        from chromadb.api.types import normalize_embeddings
        return normalize_embeddings(self.embedder.embed_query(input=input))


class ChromaRuntime:
    def __init__(self, path, startup_timeout=30, request_timeout=10):
        self.path = Path(path).resolve()
        self.path.mkdir(parents=True, exist_ok=True)
        self.process = self.job = self.log = self.client = None
        self._closing = False
        self._close_lock = threading.RLock()
        self.ownership = FileLock(str(self.path / '.astra-service.lock'))
        self.ownership.acquire(timeout=0)
        try:
            executable = Path(sys.executable).parent / ('chroma.exe' if os.name == 'nt' else 'chroma')
            if not executable.is_file():
                raise RuntimeError(f'Chroma CLI is missing: {executable}')
            with socket.socket() as probe:
                probe.bind(('127.0.0.1', 0))
                self.port = probe.getsockname()[1]
            self.log = (self.path / 'astra-service.log').open('ab')
            self.process = subprocess.Popen(
                [str(executable), 'run', '--path', str(self.path), '--host', '127.0.0.1', '--port', str(self.port)],
                stdout=self.log, stderr=subprocess.STDOUT,
                env={**os.environ, 'ANONYMIZED_TELEMETRY':'False'},
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
            if os.name == 'nt':
                # Closing this parent-owned handle also kills CLI descendants,
                # including when Astra is force-stopped or crashes.
                import win32api
                import win32job
                self.job = win32job.CreateJobObject(None, '')
                limits = win32job.QueryInformationJobObject(self.job, win32job.JobObjectExtendedLimitInformation)
                limits['BasicLimitInformation']['LimitFlags'] |= win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
                win32job.SetInformationJobObject(self.job, win32job.JobObjectExtendedLimitInformation, limits)
                handle = win32api.OpenProcess(0x0100 | 0x0001, False, self.process.pid)
                try:
                    win32job.AssignProcessToJobObject(self.job, handle)
                finally:
                    handle.Close()
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            deadline = time.monotonic() + startup_timeout
            while True:
                if self.process.poll() is not None:
                    raise RuntimeError(f'Chroma service exited; see {self.path / "astra-service.log"}')
                try:
                    with opener.open(f'http://127.0.0.1:{self.port}/api/v2/heartbeat', timeout=.5) as response:
                        if response.status == 200:
                            break
                except OSError:
                    pass
                if time.monotonic() >= deadline:
                    raise TimeoutError('Chroma service did not become ready.')
                time.sleep(.1)
            # Chroma 1.5.9 constructs an HTTP session without timeouts. Bound
            # client setup too, then set its session timeout before real work.
            ready = queue.Queue(maxsize=1)
            def connect():
                try:
                    client = chromadb.HttpClient(host='127.0.0.1', port=self.port,
                        settings=Settings(anonymized_telemetry=False))
                    client._server._session.timeout = httpx.Timeout(request_timeout)
                    with self._close_lock:
                        if self._closing:
                            client.close()
                        else:
                            ready.put((client, None))
                except Exception as error:
                    ready.put((None, error))
            threading.Thread(target=connect, daemon=True, name='chroma-client-connect').start()
            self.client, error = ready.get(timeout=request_timeout)
            if error:
                raise error
        except BaseException:
            try:
                self.close()
            except BaseException:
                pass  # Preserve the startup failure after attempting all cleanup.
            raise

    def close(self):
        with getattr(self, '_close_lock', _lock):
            self._closing = True
            errors = []
            def attempt(operation):
                try:
                    operation()
                    return True
                except BaseException as error:
                    errors.append(error)
                    return False
            if self.job is not None:
                if attempt(self.job.Close):
                    self.job = None
            if self.process is not None:
                try:
                    alive = self.process.poll() is None
                except BaseException as error:
                    errors.append(error)
                    alive = True
                if alive:
                    terminated = attempt(self.process.terminate)
                    waited = False
                    if terminated:
                        try:
                            self.process.wait(timeout=5)
                            waited = True
                        except subprocess.TimeoutExpired:
                            pass  # Normal escalation to kill, not a cleanup failure.
                        except BaseException as error:
                            errors.append(error)
                    if not waited:
                        attempt(self.process.kill)
                        attempt(lambda: self.process.wait(timeout=5))
            if self.client is not None:
                if attempt(self.client.close):
                    self.client = None
            if self.log is not None:
                if attempt(self.log.close):
                    self.log = None
            attempt(self.ownership.release)
            if errors:
                raise errors[0]


def create_client(path):
    key = str(Path(path).resolve())
    with _lock:
        runtime = _runtimes.get(key)
        if runtime is None:
            runtime = ChromaRuntime(key)
            _runtimes[key] = runtime
            atexit.register(runtime.close)
        elif runtime.process.poll() is not None:
            raise RuntimeError('Chroma service stopped; no write was retried. Restart Astra to reconnect.')
        return runtime.client
