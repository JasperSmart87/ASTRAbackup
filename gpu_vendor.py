"""Vendor-neutral GPU helpers (build 82, AMD readiness). Nothing here runs unless a caller asks.

ASTRA_LOCAL_QUANT   auto (default) | nf4 | bf16
    auto: 4-bit nf4 (bitsandbytes) on an NVIDIA/CUDA torch, exactly as before; full bf16 weights on a ROCm torch
    (AMD), where bitsandbytes is unverified. nf4 / bf16 force one choice on any card.
ASTRA_GPU_NEUTRAL   1 (default) | 0
    1: when nvidia-smi gives no number, ask torch for free VRAM, only if torch is already running CUDA/HIP in this
    process (it never starts a GPU context). 0: the old behaviour, no number.
"""
import os
import sys


def neutral_on():
    return os.environ.get("ASTRA_GPU_NEUTRAL", "1").strip() != "0"


def backend(torch_mod=None):
    """'cuda' (NVIDIA build), 'rocm' (AMD HIP build), 'cpu' (torch without a GPU build) or 'unknown' (no torch)."""
    mod = torch_mod if torch_mod is not None else sys.modules.get("torch")
    if mod is None:
        return "unknown"
    version = getattr(mod, "version", None)
    if getattr(version, "hip", None):
        return "rocm"
    if getattr(version, "cuda", None):
        return "cuda"
    return "cpu"


def quant_mode(torch_mod=None):
    raw = os.environ.get("ASTRA_LOCAL_QUANT", "auto").strip().lower()
    if raw in ("nf4", "4bit", "4-bit"):
        return "nf4"
    if raw in ("bf16", "none", "off", "full"):
        return "bf16"
    if not neutral_on():
        return "nf4"
    return "bf16" if backend(torch_mod) == "rocm" else "nf4"


def use_4bit(torch_mod=None):
    return quant_mode(torch_mod) == "nf4"


def torch_free_mb(torch_mod=None):
    """Free MiB on GPU 0 from torch, only when torch already has a live GPU context here; else None."""
    mod = torch_mod if torch_mod is not None else sys.modules.get("torch")
    if mod is None:
        return None
    try:
        if not (mod.cuda.is_available() and mod.cuda.is_initialized()):
            return None
        free, _total = mod.cuda.mem_get_info()
        return int(free // (1024 * 1024))
    except Exception:  # noqa: BLE001
        return None


def fallback_free_mb(torch_mod=None):
    """What to use when nvidia-smi gave nothing (AMD, or no NVIDIA driver)."""
    return torch_free_mb(torch_mod) if neutral_on() else None