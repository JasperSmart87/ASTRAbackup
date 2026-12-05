"""Attach the gated voice tool-call LoRA to her 8B llama-server (package voice_tool_lora, 27 Oct 2026).

ASTRA_VOICE_LORA_LIVE: only "1" turns this on. Anything else (unset, 0, true, yes) = no adapter, exactly the
command as before. model_server.command() calls server_args(); a changed command makes start() replace a running
server at her next boot ("different settings; replacing it"), so attaching or detaching takes effect at a boot,
never in the middle of a cycle.

Even with the switch on, the adapter is added ONLY when all of these hold (else [] and one log line why):
  1. <work>/gate_receipt.json says verdict "pass" for an adapter whose sha256 equals <work>/adapter.gguf now;
  2. <work>/SIGNED_OFF.json (written by Jasper with `python -m tools.voice_tool_lora --sign-off --confirm ...`)
     names that same adapter sha256 and the receipt's sha256;
  3. the base GGUF served now has the size recorded in the receipt (the adapter was gated against it).
Undo without code: set ASTRA_VOICE_LORA_LIVE to 0 (or delete SIGNED_OFF.json); her next boot serves no adapter.
Stdlib only; imports nothing of hers (model_server runs this before config is imported). Writes nothing.
"""
from __future__ import annotations

import hashlib
import json
import ntpath
import os

SWITCH = "ASTRA_VOICE_LORA_LIVE"
DEFAULT_WORK = r"C:\Astra\voice_tool_lora"
_sha_cache: dict = {}
_logged: dict = {}
last_reason = ""


def on() -> bool:
    return os.environ.get(SWITCH, "0").strip() == "1"


def work_dir() -> str:
    return os.environ.get("ASTRA_VOICE_LORA_DIR") or DEFAULT_WORK


def sha256_file(path: str) -> str:
    st = os.stat(path)
    key = (os.path.abspath(path), st.st_size, int(st.st_mtime))
    if key not in _sha_cache:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for block in iter(lambda: f.read(1 << 20), b""):
                h.update(block)
        _sha_cache[key] = h.hexdigest()
    return _sha_cache[key]


def _read(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def check(base_gguf: str, work: str = None) -> tuple:
    """(ok, reason, adapter_path, scale). Pure checks on files; never raises."""
    work = work or work_dir()
    adapter = os.path.join(work, "adapter.gguf")
    rpath = os.path.join(work, "gate_receipt.json")
    spath = os.path.join(work, "SIGNED_OFF.json")
    try:
        if not os.path.isfile(adapter):
            return False, "no adapter.gguf", None, None
        if not os.path.isfile(rpath):
            return False, "no gate_receipt.json", None, None
        rec = _read(rpath)
        if rec.get("verdict") != "pass":
            return False, "gate verdict is %r, not pass" % rec.get("verdict"), None, None
        a_sha = sha256_file(adapter)
        if rec.get("adapter_sha256") != a_sha:
            return False, "adapter.gguf is not the adapter the gate passed", None, None
        if not os.path.isfile(spath):
            return False, "gate passed but no SIGNED_OFF.json (Jasper's sign-off) yet", None, None
        so = _read(spath)
        if so.get("adapter_sha256") != a_sha:
            return False, "SIGNED_OFF.json names a different adapter", None, None
        if so.get("receipt_sha256") != sha256_file(rpath):
            return False, "SIGNED_OFF.json was given for a different gate receipt", None, None
        bsize = (rec.get("base_gguf") or {}).get("bytes")
        if not os.path.isfile(base_gguf) or os.path.getsize(base_gguf) != bsize:
            return False, "the served base GGUF is not the one the adapter was gated on", None, None
        scale = float(so.get("scale", rec.get("scale", 1.0)))
        if not (0.0 < scale <= 1.0):
            return False, "sign-off scale %r outside (0, 1]" % scale, None, None
        return True, "gated and signed off", adapter, scale
    except Exception as exc:  # noqa: BLE001 -- any doubt means no adapter
        return False, "check failed: %s: %s" % (type(exc).__name__, str(exc)[:200]), None, None


def server_args(base_gguf: str, log=None) -> list:
    """Extra llama-server args: [] unless the switch is "1" and check() passes."""
    global last_reason
    if not on():
        last_reason = "switch off"
        return []
    ok, why, adapter, scale = check(base_gguf)
    last_reason = why
    if log is not None and why != _logged.get("why"):
        _logged["why"] = why
        try:
            if ok:
                log.info("[MODEL_SERVER] voice tool-call LoRA attached: %s scale %s (%s)", adapter, scale, why)
            else:
                log.info("[MODEL_SERVER] voice tool-call LoRA not attached: %s", why)
        except Exception:  # noqa: BLE001
            pass
    if not ok:
        return []
    try:
        return lora_flags(adapter, scale)
    except Exception as exc:  # noqa: BLE001
        last_reason = "lora flags: %s" % exc
        return []


def lora_flags(adapter: str, scale: float) -> list:
    """llama-server splits --lora-scaled FNAME:SCALE on EVERY ':' and needs exactly two parts, so an absolute
    Windows path (C:\\...) cannot go there (checked in llama.cpp common/arg.cpp; it refuses to start).
    Scale 1 -> --lora <path> (scale 1 is --lora's default). Other scales -> --lora-scaled with the path
    written without its drive letter (\\Astra\\..., same drive as the server's working directory)."""
    if float(scale) == 1.0:
        return ["--lora", adapter]
    drive, rest = ntpath.splitdrive(adapter)
    if ":" in rest:
        raise ValueError("adapter path has a ':' after the drive: %r" % adapter)
    return ["--lora-scaled", "%s:%s" % (rest, "%g" % scale)]
