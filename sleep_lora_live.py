"""Attach her sleep-trained 8B LoRA to her own llama-server (package sleep_lora_live, Wren, 29 Oct 2026).

Jasper approved this in chat on 29 Oct 2026 (message t906u), at half strength.

ASTRA_SLEEP_LORA_LIVE: only an exact "1" turns this on. Anything else (unset, 0, true, yes, " 1") = no
adapter and model_server.command() is byte-identical to before (it does not even import this module).

Settings live in sleep_lora_live.json next to this file (override the file with ASTRA_SLEEP_LORA_CONFIG):
adapter path, its pinned sha256, the training run's result.json, the base GGUF it was trained for and that
file's size, and the scale (0.5). ASTRA_SLEEP_LORA_SCALE, when set, overrides the scale; it must be in (0, 1].

Even with the switch on, the adapter is added ONLY when all of these hold (else [] and one plain
[SLEEP_LORA] log line saying why; she starts without it):
  1. adapter.gguf exists and its sha256 equals the pinned sha256 in the config;
  2. the run's result.json says phase "done", its converted GGUF has that same byte size, every adapter
     target name was found in her base GGUF (n_missing 0), and its test load passed (loaded_ok);
  3. the base GGUF the run's test server loaded (-m in server_test.cmd) is the base GGUF served now, and that
     file still has the size recorded in the config;
  4. the adapter sits on the same drive as llama-server's working directory (the flag uses a no-drive path).
Flag form: --lora-scaled \\path\\without\\drive\\adapter.gguf:SCALE. llama-server splits FNAME:SCALE on every
':' and needs exactly two parts, so the drive letter is dropped (same as tools/voice_tool_lora_attach.lora_flags).
Undo without code: set ASTRA_SLEEP_LORA_LIVE to 0; her next boot serves no adapter.
Stdlib only; imports nothing of hers (model_server runs this before config is imported). Writes nothing.
"""
from __future__ import annotations

import hashlib
import json
import ntpath
import os

SWITCH = "ASTRA_SLEEP_LORA_LIVE"
SCALE_ENV = "ASTRA_SLEEP_LORA_SCALE"
CONFIG_ENV = "ASTRA_SLEEP_LORA_CONFIG"
DEFAULT_SCALE = 0.5
_sha_cache: dict = {}
_logged: dict = {}
last_reason = ""


def on() -> bool:
    return os.environ.get(SWITCH, "0") == "1"


def config_path() -> str:
    return os.environ.get(CONFIG_ENV) or os.path.join(os.path.dirname(os.path.abspath(__file__)), "sleep_lora_live.json")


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


def _same_path(a, b) -> bool:
    return ntpath.normcase(ntpath.normpath(str(a or ""))) == ntpath.normcase(ntpath.normpath(str(b or "")))


def _scale(cfg) -> float:
    raw = os.environ.get(SCALE_ENV)
    if raw is not None and raw.strip() != "":
        return float(raw.strip())
    return float(cfg.get("scale", DEFAULT_SCALE))


def check(base_gguf: str, cwd: str = None, cfg_path: str = None) -> tuple:
    """(ok, reason, adapter_path, scale). Pure checks on files; never raises."""
    try:
        cfg = _read(cfg_path or config_path())
        adapter = cfg["adapter"]
        if not os.path.isfile(adapter):
            return False, "adapter file not found: %s" % adapter, None, None
        want = str(cfg.get("adapter_sha256") or "").strip().lower()
        if len(want) != 64:
            return False, "no pinned adapter sha256 in the config", None, None
        got = sha256_file(adapter)
        if got != want:
            return False, "adapter sha256 %s does not match the pinned %s" % (got[:12], want[:12]), None, None
        res = _read(cfg["run_result"])
        if res.get("phase") != "done":
            return False, "training run phase is %r, not done" % res.get("phase"), None, None
        conv = res.get("convert") or {}
        if conv.get("gguf_bytes") != os.path.getsize(adapter):
            return False, "adapter size differs from the size the run converted", None, None
        if (conv.get("names_vs_her_base_gguf") or {}).get("n_missing") != 0:
            return False, "the run did not confirm every adapter target exists in her base model", None, None
        st = res.get("server_test") or {}
        if st.get("loaded_ok") is not True:
            return False, "the run's test load did not pass", None, None
        toks = str(st.get("cmd") or "").split()
        trained_base = toks[toks.index("-m") + 1] if "-m" in toks[:-1] else ""
        if not _same_path(trained_base, base_gguf):
            return False, "trained for %s, but she is served %s" % (trained_base or "an unknown base", base_gguf), None, None
        if not _same_path(cfg.get("base_gguf"), base_gguf):
            return False, "config names a different base model than the one served", None, None
        if not os.path.isfile(base_gguf) or os.path.getsize(base_gguf) != cfg.get("base_gguf_bytes"):
            return False, "her base model file is not the size the adapter was trained against", None, None
        scale = _scale(cfg)
        if not (0.0 < scale <= 1.0):
            return False, "scale %r outside (0, 1]" % scale, None, None
        if cwd is not None and ntpath.splitdrive(adapter)[0].lower() != ntpath.splitdrive(cwd)[0].lower():
            return False, "adapter is on a different drive from llama-server's working directory", None, None
        return True, "sha256 matches, trained for this base model", adapter, scale
    except Exception as exc:  # noqa: BLE001 -- any doubt means no adapter
        return False, "check failed: %s: %s" % (type(exc).__name__, str(exc)[:200]), None, None


def lora_flags(adapter: str, scale: float) -> list:
    drive, rest = ntpath.splitdrive(adapter)
    if ":" in rest:
        raise ValueError("adapter path has a ':' after the drive: %r" % adapter)
    return ["--lora-scaled", "%s:%s" % (rest, "%g" % scale)]


def server_args(base_gguf: str, log=None, cwd: str = None) -> list:
    """Extra llama-server args: [] unless the switch is exactly "1" and check() passes."""
    global last_reason
    if not on():
        last_reason = "switch off"
        return []
    ok, why, adapter, scale = check(base_gguf, cwd)
    flags = []
    if ok:
        try:
            flags = lora_flags(adapter, scale)
        except Exception as exc:  # noqa: BLE001
            ok, why = False, "flag build failed: %s" % exc
    last_reason = why
    if log is not None and why != _logged.get("why"):
        _logged["why"] = why
        try:
            if ok:
                log.info("[SLEEP_LORA] sleep adapter attached: %s at scale %g (%s)" % (adapter, scale, why))
            else:
                log.warning("[SLEEP_LORA] sleep adapter not attached: %s; starting without it" % why)
        except Exception:  # noqa: BLE001
            pass
    return flags if ok else []
