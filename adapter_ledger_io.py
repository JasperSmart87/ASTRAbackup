"""
adapter_ledger_io.py -- P5.4 dependency-free trust ledger + request markers for
LoRA adapters. STDLIB ONLY (json/os/time/tempfile). This module is imported by
BOTH the trainer (tools/adapter_train.py) and the live boot path
(direct_model.py); keeping it free of torch/peft/command_model means loading a
trusted adapter at boot costs nothing and drags in no heavy/circular imports.

Trust model (P5.4): an adapter directory becomes TRUSTED only via a ledger
record with kept==True AND signed_off==True. The sleep-triggered proposal path
writes a PENDING record (pending==True, signed_off==False) and KEEPS the adapter
dir on disk, but boot NEVER loads a merely-pending adapter -- Jasper promotes
pending -> trusted by hand (promote()), which is the human sign-off gate. A
revoked==True record retires an adapter. Everything is human-inspectable JSONL
and deletable without harming ASTRA (delete the ledger -> nothing loads).
"""
from __future__ import annotations

import json
import os
import tempfile
import threading
import time
from typing import Any, Dict, Iterator, List, Optional
from atomic_io import replace_with_retry as _durable_replace  # WinError 5 race: see atomic_io

DEFAULT_LEDGER = "adapter_ledger.json"
DEFAULT_REQUEST = "adapter_train_request.json"
DEFAULT_WATERMARK = "adapter_corpus_watermark.json"
# Shared by ledger instances: replacing atomically alone does not protect a
# read/append/write transaction from another thread's read of the same file.
_LEDGER_LOCK = threading.RLock()


def _atomic_write_text(path: str, text: str) -> None:
    d = os.path.dirname(os.path.abspath(path)) or "."
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".ledgerio_", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        _durable_replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass




def adapter_matches_base(adapter_dir: str, host_base_dir: str) -> tuple:
    """Return (ok, reason). Prevents loading a 1.5B LoRA onto a 7B host.

    Live 2026-07-27: architect (qwen2.5-coder-7b, hidden=3584) tried to load
    command_emission trained on qwen2.5-1.5b (hidden=1536) -> size mismatch spam.
    REPeng 1.5B path correctly merges the same adapter.
    """
    adapter_dir = str(adapter_dir or "")
    host_base_dir = str(host_base_dir or "")
    if not adapter_dir or not os.path.isdir(adapter_dir):
        return False, "adapter dir missing"
    cfg_path = os.path.join(adapter_dir, "adapter_config.json")
    adapter_base = ""
    if os.path.isfile(cfg_path):
        try:
            with open(cfg_path, encoding="utf-8", errors="replace") as fh:
                data = json.load(fh)
            if isinstance(data, dict):
                adapter_base = str(data.get("base_model_name_or_path") or "")
        except (OSError, json.JSONDecodeError):
            adapter_base = ""
    a = os.path.normpath(adapter_base).replace("\\", "/").lower()
    b = os.path.normpath(host_base_dir).replace("\\", "/").lower()
    ab = os.path.basename(a.rstrip("/\\")) if a else ""
    bb = os.path.basename(b.rstrip("/\\")) if b else ""

    def _size_tag(s: str) -> str:
        s = (s or "").lower()
        if "1.5b" in s or "1_5b" in s or "1-5b" in s:
            return "1.5b"
        if "7b" in s:
            return "7b"
        if "0.5b" in s or "0_5b" in s:
            return "0.5b"
        if "3b" in s and "1.5" not in s:
            return "3b"
        return ""

    ta = _size_tag(a) or _size_tag(adapter_dir)
    tb = _size_tag(b) or _size_tag(host_base_dir)
    if ta and tb and ta != tb:
        return False, f"base size mismatch: adapter trained on {ta}, host is {tb}"
    if ab and bb and ab == bb:
        return True, "basename match"
    if ta and tb and ta == tb:
        return True, f"size tag match ({ta})"
    # Different basenames without size tags — refuse rather than size-mismatch crash
    if ab and bb and ab != bb:
        return False, f"base path mismatch: adapter={ab!r} host={bb!r}"
    return True, "no conflict detected"


class AdapterLedger:
    """Append-only JSONL record of adapter decisions (kept/discarded/pending/
    promoted/revoked), atomic. Pure stdlib."""

    def __init__(self, path: str = DEFAULT_LEDGER):
        self.path = path

    # ---- write ----------------------------------------------------------
    def record(self, entry: Dict[str, Any]) -> None:
        entry = dict(entry)
        entry.setdefault("ts", round(time.time(), 3))
        with _LEDGER_LOCK:
            try:
                with open(self.path, encoding="utf-8") as fh:
                    existing = fh.read()
            except FileNotFoundError:
                existing = ""
            # Permission/IO/decoding failures must hold the existing evidence.
            if existing and not existing.endswith("\n"):
                existing += "\n"
            data = existing + json.dumps(entry, ensure_ascii=False) + "\n"
            _atomic_write_text(self.path, data)

    def record_pending(self, adapter_dir: str, *, category: str = "command_emission",
                       verdict: Optional[Dict[str, Any]] = None,
                       n_pairs: Optional[int] = None) -> None:
        """A proposal that PASSED the gate but is NOT signed off. The adapter dir
        is kept on disk; boot will not load it until promote()."""
        self.record({"kept": False, "pending": True, "signed_off": False,
                     "category": category, "adapter": adapter_dir,
                     "verdict": verdict, "n_pairs": n_pairs})

    def promote(self, adapter_dir: str, *, category: str = "command_emission",
                verdict: Optional[Dict[str, Any]] = None) -> None:
        """Human sign-off: flip a pending adapter to trusted."""
        self.record({"kept": True, "signed_off": True, "promoted": True,
                     "category": category, "adapter": adapter_dir,
                     "verdict": verdict})

    def revoke(self, adapter_dir: str, *, category: str = "command_emission",
               reason: str = "") -> None:
        self.record({"kept": False, "revoked": True, "category": category,
                     "adapter": adapter_dir, "reason": reason})

    # ---- read -----------------------------------------------------------
    def _iter(self) -> Iterator[Dict[str, Any]]:
        if not os.path.isfile(self.path):
            return
        try:
            with open(self.path, encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        yield json.loads(line)
                    except json.JSONDecodeError:
                        continue
        except OSError:
            return

    def kept_count(self, category: Optional[str] = None) -> int:
        n = 0
        for e in self._iter():
            if e.get("kept") and (category is None or e.get("category") == category):
                n += 1
        return n

    def list_trusted(self, category: Optional[str] = None) -> List[tuple]:
        """Trusted adapters as (dir, ts) newest first. Dir must still exist."""
        status: Dict[str, tuple] = {}   # adapter -> (trusted_bool, ts)
        for e in self._iter():
            adp = e.get("adapter")
            if not adp:
                continue
            if category is not None and e.get("category") != category:
                continue
            ts = float(e.get("ts", 0) or 0)
            if e.get("revoked"):
                status[adp] = (False, ts)
            elif e.get("kept") and e.get("signed_off"):
                status[adp] = (True, ts)
        trusted = [(adp, ts) for adp, (ok, ts) in status.items()
                   if ok and os.path.isdir(adp)]
        trusted.sort(key=lambda x: x[1], reverse=True)
        return trusted

    def latest_trusted(self, category: Optional[str] = None) -> Optional[str]:
        """Newest adapter dir that is kept+signed_off, not later revoked, and
        still present on disk (any base size). Prefer latest_trusted_for_base
        at boot so 1.5B and 7B hosts each get a matching LoRA."""
        items = self.list_trusted(category)
        return items[0][0] if items else None

    def latest_trusted_for_base(
        self,
        host_base_dir: str,
        category: Optional[str] = None,
    ) -> Optional[str]:
        """Newest trusted adapter compatible with host_base_dir.

        Live 2026-07-28: after a 7B architect train, latest_trusted pointed only
        at the 7B LoRA; REPeng (1.5B) skipped it and lost its older matching
        adapter. Each host must pick the newest trusted dir that
        adapter_matches_base allows.
        """
        host = str(host_base_dir or "")
        for adp, _ts in self.list_trusted(category):
            ok, _why = adapter_matches_base(adp, host)
            if ok:
                return adp
        return None

    def latest_pending(self, category: Optional[str] = None) -> Optional[str]:
        """Newest pending adapter not since promoted or revoked, dir present."""
        pend: Dict[str, float] = {}
        resolved = set()
        for e in self._iter():
            adp = e.get("adapter")
            if not adp:
                continue
            if category is not None and e.get("category") != category:
                continue
            ts = float(e.get("ts", 0) or 0)
            if e.get("pending"):
                pend[adp] = ts
            if (e.get("kept") and e.get("signed_off")) or e.get("revoked"):
                resolved.add(adp)
        cands = [(adp, ts) for adp, ts in pend.items()
                 if adp not in resolved and os.path.isdir(adp)]
        cands.sort(key=lambda x: x[1])
        return cands[-1][0] if cands else None


# ---- request / watermark markers (sleep-triggered proposal handshake) -------
def read_json(path: str) -> Optional[Dict[str, Any]]:
    if not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def write_json(path: str, obj: Dict[str, Any]) -> None:
    _atomic_write_text(path, json.dumps(obj, ensure_ascii=False, indent=2) + "\n")


def clear_file(path: str) -> None:
    try:
        if os.path.isfile(path):
            os.remove(path)
    except OSError:
        pass


def read_watermark(path: str = DEFAULT_WATERMARK) -> int:
    d = read_json(path) or {}
    try:
        return int(d.get("corpus_count", 0))
    except (TypeError, ValueError):
        return 0


def write_watermark(count: int, path: str = DEFAULT_WATERMARK) -> None:
    write_json(path, {"corpus_count": int(count), "ts": round(time.time(), 3)})
