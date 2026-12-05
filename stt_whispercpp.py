"""Whisper.cpp Vulkan STT backend for AstraEars.

Starts a local whisper-server on 127.0.0.1, pinned to a discrete GPU
(never the iGPU unless there is no other device), and presents the same
.transcribe() shape faster-whisper uses so ears.py can swap backends.

The old faster-whisper path stays the fallback when this backend cannot
start. This module never records from the microphone and never downloads
models.
"""
from __future__ import annotations

import atexit
import io
import json
import os
import re
import subprocess
import threading
import time
import urllib.error
import urllib.request
import wave
from dataclasses import dataclass, field
from typing import Any, List, Optional, Sequence, Tuple

DEFAULT_DIR = r"C:\Astra\whisper.cpp"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 18711
DEFAULT_MODEL_NAME = "large-v3-turbo"
DEFAULT_MODEL_FILE = "ggml-large-v3-turbo-q8_0.bin"
IGPU_NAME_HINTS = ("radeon(tm) graphics", "amd radeon(tm) graphics")
DISCRETE_NAME_HINTS = ("r9700", "ai pro", "radeon rx", "radeon pro", "geforce", "rtx ")


@dataclass
class Word:
    word: str
    start: float = 0.0
    end: float = 0.0
    probability: float = 0.0


@dataclass
class Segment:
    text: str
    start: float = 0.0
    end: float = 0.0
    avg_logprob: float = 0.0
    no_speech_prob: float = 0.0
    words: List[Word] = field(default_factory=list)


@dataclass
class TranscriptInfo:
    language: str = "en"
    language_probability: float = 1.0
    duration: Optional[float] = None
    duration_after_vad: Optional[float] = None


def _env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


def parse_vulkaninfo_devices(text: str) -> List[dict]:
    """Parse `vulkaninfo --summary` (or similar) into [{index, name, type}]."""
    devices: List[dict] = []
    current = None
    for raw in (text or "").splitlines():
        line = raw.strip()
        m = re.match(r"^GPU(\d+)\s*:", line)
        if m:
            if current:
                devices.append(current)
            current = {"index": int(m.group(1)), "name": "", "type": ""}
            continue
        if current is None:
            continue
        m = re.match(r"deviceName\s*=\s*(.+)$", line)
        if m:
            current["name"] = m.group(1).strip()
            continue
        m = re.match(r"deviceType\s*=\s*(.+)$", line)
        if m:
            current["type"] = m.group(1).strip()
    if current:
        devices.append(current)
    return devices


def is_integrated(dev: dict) -> bool:
    typ = (dev.get("type") or "").upper()
    name = (dev.get("name") or "").casefold()
    if "INTEGRATED" in typ:
        return True
    if "DISCRETE" in typ:
        return False
    return any(h in name for h in IGPU_NAME_HINTS)


def is_discrete(dev: dict) -> bool:
    typ = (dev.get("type") or "").upper()
    name = (dev.get("name") or "").casefold()
    if "DISCRETE" in typ:
        return True
    if "INTEGRATED" in typ:
        return False
    return any(h in name for h in DISCRETE_NAME_HINTS)


def pick_stt_device(devices: Sequence[dict], requested: str = "auto") -> dict:
    """Choose a Vulkan device. Auto prefers a discrete GPU and skips the iGPU."""
    req = (requested or "auto").strip().lower()
    if req not in ("", "auto"):
        try:
            idx = int(req)
        except ValueError:
            raise RuntimeError("ASTRA_STT_GPU must be 'auto' or a device index, not %r" % requested)
        for dev in devices:
            if int(dev["index"]) == idx:
                if is_integrated(dev) and _env("ASTRA_STT_ALLOW_IGPU", "0") != "1":
                    raise RuntimeError("refusing iGPU device %s (%s); set ASTRA_STT_ALLOW_IGPU=1 to override" % (idx, dev.get("name")))
                return dev
        raise RuntimeError("Vulkan device %s is not in the device list" % idx)
    discrete = [d for d in devices if is_discrete(d)]
    # Prefer a named R9700 / AI PRO if several discrete cards exist.
    for hint in ("r9700", "ai pro"):
        for d in discrete:
            if hint in (d.get("name") or "").casefold():
                return d
    if discrete:
        return discrete[0]
    if _env("ASTRA_STT_ALLOW_IGPU", "0") == "1" and devices:
        return devices[0]
    raise RuntimeError("no discrete Vulkan GPU found for STT (refusing the iGPU)")


def read_vulkan_devices(vulkaninfo_cmd: Optional[Sequence[str]] = None, text: Optional[str] = None) -> List[dict]:
    if text is None:
        cmd = list(vulkaninfo_cmd or ("vulkaninfo", "--summary"))
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
        text = (proc.stdout or "") + "\n" + (proc.stderr or "")
        if not parse_vulkaninfo_devices(text) and proc.returncode:
            raise RuntimeError("vulkaninfo failed (exit %s)" % proc.returncode)
    return parse_vulkaninfo_devices(text)


def resolve_install_dir() -> str:
    return _env("ASTRA_WHISPER_CPP_DIR") or DEFAULT_DIR


def resolve_exe(install_dir: Optional[str] = None) -> str:
    d = install_dir or resolve_install_dir()
    explicit = _env("ASTRA_WHISPER_CPP_EXE")
    path = explicit or os.path.join(d, "whisper-server.exe")
    return path


def resolve_model_path(install_dir: Optional[str] = None, model_name: str = DEFAULT_MODEL_NAME) -> str:
    explicit = _env("ASTRA_STT_MODEL_PATH")
    if explicit:
        return explicit
    d = install_dir or resolve_install_dir()
    models = os.path.join(d, "models")
    name = (model_name or DEFAULT_MODEL_NAME).strip()
    candidates = [
        os.path.join(models, DEFAULT_MODEL_FILE),
        os.path.join(models, "ggml-%s-q8_0.bin" % name),
        os.path.join(models, "ggml-%s-q5_0.bin" % name),
        os.path.join(models, "ggml-%s.bin" % name),
    ]
    for path in candidates:
        if os.path.isfile(path):
            return path
    if os.path.isdir(models):
        hits = []
        key = name.replace("large-v3-turbo", "large-v3-turbo")
        for fn in os.listdir(models):
            if fn.startswith("ggml-") and "turbo" in fn and fn.endswith(".bin"):
                hits.append(os.path.join(models, fn))
        if hits:
            hits.sort()
            # Prefer q8_0 over q5_0 over f16
            hits.sort(key=lambda p: (0 if "q8_0" in p else 1 if "q5_0" in p else 2, p))
            return hits[0]
    return os.path.join(models, DEFAULT_MODEL_FILE)


def _pcm16_wav_bytes(audio, rate: int = 16000) -> bytes:
    import numpy as np
    x = np.asarray(audio, dtype=np.float32).reshape(-1)
    peak = float(np.max(np.abs(x))) if x.size else 0.0
    if peak > 1.2:
        # int16 samples accidentally passed as floats
        x = x / 32768.0
        peak = float(np.max(np.abs(x))) if x.size else 0.0
    if peak > 1.0:
        x = x / peak
    pcm = (np.clip(x, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(int(rate))
        wf.writeframes(pcm)
    return buf.getvalue()


def _language_code(value: str) -> str:
    v = (value or "en").strip().lower()
    aliases = {"english": "en", "en-us": "en", "en-gb": "en"}
    return aliases.get(v, v[:8] or "en")


def parse_inference_json(obj: dict) -> Tuple[List[Segment], TranscriptInfo]:
    segs_out: List[Segment] = []
    for item in obj.get("segments") or []:
        if not isinstance(item, dict):
            continue
        words = []
        for w in item.get("words") or []:
            if not isinstance(w, dict):
                continue
            words.append(Word(
                word=str(w.get("word") or ""),
                start=float(w.get("start") or 0.0),
                end=float(w.get("end") or 0.0),
                probability=float(w.get("probability") or 0.0),
            ))
        segs_out.append(Segment(
            text=str(item.get("text") or ""),
            start=float(item.get("start") or 0.0),
            end=float(item.get("end") or 0.0),
            avg_logprob=float(item.get("avg_logprob") or 0.0),
            no_speech_prob=float(item.get("no_speech_prob") or 0.0),
            words=words,
        ))
    text = str(obj.get("text") or "").strip()
    if not segs_out and text:
        segs_out.append(Segment(text=text if text.startswith(" ") else " " + text if text else text))
    lang = _language_code(str(obj.get("language") or obj.get("detected_language") or "en"))
    prob = obj.get("detected_language_probability")
    if prob is None:
        prob = 1.0
    info = TranscriptInfo(
        language=lang,
        language_probability=float(prob),
        duration=float(obj["duration"]) if obj.get("duration") is not None else None,
        duration_after_vad=None,
    )
    return segs_out, info


def build_inference_body(wav_bytes: bytes, language: str = "en") -> Tuple[bytes, str]:
    boundary = "----AstraWhisper7f3"
    parts = []
    def add(name: str, value: bytes, filename: Optional[str] = None, ctype: Optional[str] = None):
        head = [("--%s" % boundary).encode("ascii"),
                ('Content-Disposition: form-data; name="%s"' % name).encode("ascii")]
        if filename:
            head[1] = ('Content-Disposition: form-data; name="%s"; filename="%s"' % (name, filename)).encode("ascii")
        if ctype:
            head.append(("Content-Type: %s" % ctype).encode("ascii"))
        parts.append(b"\r\n".join(head) + b"\r\n\r\n" + value + b"\r\n")
    add("file", wav_bytes, filename="utterance.wav", ctype="audio/wav")
    add("language", language.encode("ascii"))
    add("response_format", b"verbose_json")
    add("temperature", b"0.0")
    parts.append(("--%s--" % boundary).encode("ascii") + b"\r\n")
    return b"".join(parts), boundary


class WhisperCppServer:
    """One local whisper-server process and a transcribe() compatible with ears._decode."""

    def __init__(self, exe: str, model_path: str, host: str = DEFAULT_HOST, port: int = DEFAULT_PORT,
                 device: int = 1, device_name: str = "", log_path: Optional[str] = None):
        self.exe = exe
        self.model_path = model_path
        self.host = host
        self.port = int(port)
        self.device = int(device)
        self.device_name = device_name or ("Vulkan%d" % device)
        self.log_path = log_path
        self.proc: Optional[subprocess.Popen] = None
        self._lock = threading.Lock()

    @property
    def url(self) -> str:
        return "http://%s:%d/inference" % (self.host, self.port)

    def describe(self) -> str:
        return "large-v3-turbo on Vulkan%d (%s)" % (self.device, self.device_name or "GPU")

    def is_ready(self, timeout: float = 1.5) -> bool:
        try:
            req = urllib.request.Request("http://%s:%d/" % (self.host, self.port), method="GET")
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return 200 <= getattr(resp, "status", 200) < 500
        except Exception:
            return False

    def start(self, timeout: float = 40.0) -> None:
        if self.is_ready():
            return
        if not os.path.isfile(self.exe):
            raise FileNotFoundError("whisper-server.exe not found")
        if not os.path.isfile(self.model_path):
            raise FileNotFoundError("whisper.cpp model not found")
        os.makedirs(os.path.dirname(self.log_path) or ".", exist_ok=True)
        logf = open(self.log_path, "ab", buffering=0) if self.log_path else subprocess.DEVNULL
        args = [
            self.exe,
            "--model", self.model_path,
            "--host", self.host,
            "--port", str(self.port),
            "--language", "en",
            "--beam-size", "1",
            "--suppress-nst",
            "--threads", "4",
            "--device", str(self.device),
        ]
        flags = 0
        if os.name == "nt":
            flags = 0x08000000  # CREATE_NO_WINDOW
        self.proc = subprocess.Popen(
            args, stdout=logf, stderr=logf, stdin=subprocess.DEVNULL,
            creationflags=flags, close_fds=True,
        )
        deadline = time.time() + timeout
        last_err = None
        while time.time() < deadline:
            if self.proc.poll() is not None:
                raise RuntimeError("whisper-server exited early (code %s)" % self.proc.returncode)
            if self.is_ready():
                self._assert_device_from_log()
                return
            time.sleep(0.2)
        raise RuntimeError("whisper-server did not become ready on %s:%s (%s)" % (self.host, self.port, last_err))

    def _assert_device_from_log(self) -> None:
        if not self.log_path or not os.path.isfile(self.log_path):
            return
        try:
            with open(self.log_path, "r", encoding="utf-8", errors="replace") as fh:
                text = fh.read()[-12000:]
        except Exception:
            return
        used = re.search(r"using Vulkan(\d+) backend", text)
        if used and int(used.group(1)) != int(self.device):
            self.stop()
            raise RuntimeError("whisper-server used Vulkan%s, expected Vulkan%s" % (used.group(1), self.device))
        named = re.search(r"ggml_vulkan: %d = ([^\n|]+)" % int(self.device), text)
        if named and is_integrated({"name": named.group(1).strip(), "type": ""}) and _env("ASTRA_STT_ALLOW_IGPU", "0") != "1":
            self.stop()
            raise RuntimeError("whisper-server used the iGPU (%s)" % named.group(1).strip())

    def stop(self) -> None:
        proc = self.proc
        self.proc = None
        if proc is None or proc.poll() is not None:
            return
        try:
            proc.terminate()
            proc.wait(timeout=5)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass

    def transcribe(self, audio, language: str = "en", beam_size: int = 1,
                   condition_on_previous_text: bool = False, vad_filter: bool = False,
                   word_timestamps: bool = False, **kwargs):
        """faster-whisper-compatible transcribe(). Returns (segments, info)."""
        if isinstance(audio, (str, os.PathLike)):
            with open(audio, "rb") as f:
                wav_bytes = f.read()
        else:
            rate = int(kwargs.get("rate") or 16000)
            wav_bytes = _pcm16_wav_bytes(audio, rate)
        body, boundary = build_inference_body(wav_bytes, language=language or "en")
        req = urllib.request.Request(
            self.url, data=body, method="POST",
            headers={"Content-Type": "multipart/form-data; boundary=%s" % boundary},
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                raw = resp.read()
        except urllib.error.URLError as e:
            raise RuntimeError("whisper-server inference failed: %s" % e)
        obj = json.loads(raw.decode("utf-8"))
        if not isinstance(obj, dict):
            raise RuntimeError("whisper-server returned a non-object JSON body")
        return parse_inference_json(obj)


_CLIENT: Optional[WhisperCppServer] = None
_CLIENT_LOCK = threading.Lock()


def start_default() -> WhisperCppServer:
    """Start or reuse the configured Vulkan whisper-server. Raises on failure."""
    global _CLIENT
    with _CLIENT_LOCK:
        if _CLIENT is not None and _CLIENT.is_ready():
            return _CLIENT
        install = resolve_install_dir()
        exe = resolve_exe(install)
        model = resolve_model_path(install, _env("ASTRA_STT_MODEL") or DEFAULT_MODEL_NAME)
        host = _env("ASTRA_STT_HOST") or DEFAULT_HOST
        if host not in ("127.0.0.1", "localhost", "::1"):
            raise RuntimeError("refusing to bind whisper-server on %s (localhost only)" % host)
        port = int(_env("ASTRA_STT_PORT") or DEFAULT_PORT)
        devices = read_vulkan_devices()
        chosen = pick_stt_device(devices, _env("ASTRA_STT_GPU") or "auto")
        log_path = os.path.join(install, "whisper-server.log")
        client = WhisperCppServer(
            exe=exe, model_path=model, host=host, port=port,
            device=int(chosen["index"]), device_name=str(chosen.get("name") or ""),
            log_path=log_path,
        )
        client.start()
        _CLIENT = client
        atexit.register(_stop_atexit)
        return client


def _stop_atexit() -> None:
    client = _CLIENT
    if client is not None:
        try:
            client.stop()
        except Exception:
            pass



class LazyClient:
    """Start the Vulkan server on the first transcribe(), not at process boot."""

    def describe(self) -> str:
        if _CLIENT is not None and _CLIENT.is_ready():
            return _CLIENT.describe()
        return "large-v3-turbo on discrete Vulkan (starts on first listen)"

    def transcribe(self, *args, **kwargs):
        return start_default().transcribe(*args, **kwargs)


def backend_requested() -> str:
    return (_env("ASTRA_STT_BACKEND") or "faster_whisper").strip().lower()


def vulkan_requested() -> bool:
    return backend_requested() in ("whispercpp_vulkan", "whispercpp", "vulkan", "whisper-cpp")
