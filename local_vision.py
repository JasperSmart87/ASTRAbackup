"""
local_vision.py -- P5.6: an in-process LOCAL vision model (default: Gemma-3n-E4B)
so ASTRA gets my own eyes with no LM Studio and no external server. Text cognition
stays on the Qwen-Coder architect; this is the SEE path only.

8GB reality: the architect (Qwen 4-bit, ~4.5GB) already owns the GPU, and a second
multimodal model can't co-reside. So a look is a *borrow*: on ASTRA_VISION_LOCAL=1,
`describe()` (optionally) unloads the architect to free VRAM, loads Gemma in 4-bit,
generates the description, then frees Gemma again -- the architect lazily reloads on
its next command. Vision is occasional (observe-surroundings), so the load cost is
paid rarely. Set ASTRA_VISION_KEEP_WARM=1 (needs headroom, e.g. plenty of RAM +
CPU device) to keep it resident instead.

DEFAULT OFF. Heavy deps (torch/transformers/bitsandbytes/PIL) are imported lazily
inside the loader/generator, so importing this module costs nothing and the routing
logic is unit-testable without a GPU. NEVER raises to the caller: any failure returns
None and llm.vision() falls back to the LM Studio path exactly as before.
"""
from __future__ import annotations

import os
import threading
from typing import Optional

from log import get_logger

log = get_logger("VISION_LOCAL")

_VISION_PATH_ENV = "ASTRA_VISION_MODEL_PATH"


def vision_local_enabled() -> bool:
    return os.environ.get("ASTRA_VISION_LOCAL", "0") == "1"


def should_route_vision_local() -> bool:
    """Pure routing decision (unit-testable): True iff local vision is enabled AND a
    model path is configured. llm.vision() checks this before the LM Studio path."""
    return bool(vision_local_enabled() and os.environ.get(_VISION_PATH_ENV, "").strip())


def _keep_warm() -> bool:
    return os.environ.get("ASTRA_VISION_KEEP_WARM", "0") == "1"



def _log_vram(tag: str) -> None:
    """Best-effort free VRAM log (ADVICE run5 §6)."""
    try:
        import torch
        if not (getattr(torch, "cuda", None) and torch.cuda.is_available()):
            return
        free, total = torch.cuda.mem_get_info()
        import logging as _lg
        _lg.getLogger(__name__).info(
            f"[VISION_LOCAL] VRAM {tag}: free={free/1e9:.2f}G total={total/1e9:.2f}G"
        )
    except Exception as _e:  # noqa: BLE001
        log.debug(f"[VISION_LOCAL] VRAM probe ({tag}) unavailable: {_e} - torch/CUDA "
                  f"missing or mid-teardown; this line is telemetry, not a step.")


def _evict_architect_enabled() -> bool:
    return os.environ.get("ASTRA_VISION_EVICT_ARCHITECT", "0") == "1"


class LocalVision:
    """Lazy singleton wrapping a local image-text-to-text model. Guarded end to end;
    degrades to unavailable (returns None), never raises."""

    _instance: Optional["LocalVision"] = None
    _lock = threading.Lock()

    def __init__(self, model_path: Optional[str] = None):
        self._model_path = model_path or os.environ.get(_VISION_PATH_ENV, "").strip()
        self._model = None
        self._processor = None

    @classmethod
    def instance(cls) -> "LocalVision":
        with cls._lock:
            if cls._instance is None:
                cls._instance = cls()
            return cls._instance

    # ------------------------------------------------------------------ load/free
    def _load(self) -> bool:
        if not self._model_path or not os.path.isdir(self._model_path):
            log.warn(f"[VISION_LOCAL] {_VISION_PATH_ENV} not a directory: "
                     f"{self._model_path!r} — staying on LM Studio for vision.")
            return False
        try:
            import torch
            from transformers import AutoProcessor, BitsAndBytesConfig
            try:
                from transformers import AutoModelForImageTextToText as _VLM
            except Exception:  # noqa: BLE001 - older/newer naming
                from transformers import AutoModelForCausalLM as _VLM
        except Exception as e:  # noqa: BLE001
            log.warn(f"[VISION_LOCAL] deps missing (torch/transformers/PIL): {e} — LM Studio vision.")
            return False
        # ADVICE_FOR_GROK_RUN13: default GPU (unload architect first). CPU hung.
        device = os.environ.get("ASTRA_VISION_DEVICE", "cuda").strip().lower() or "cuda"
        has_cuda = bool(getattr(torch, "cuda", None) and torch.cuda.is_available())
        if device == "cuda" and not has_cuda:
            device = "cpu"
        try:
            self._processor = AutoProcessor.from_pretrained(self._model_path, trust_remote_code=True)
            if device == "cuda":
                bnb = BitsAndBytesConfig(
                    load_in_4bit=True, bnb_4bit_quant_type="nf4",
                    bnb_4bit_compute_dtype=torch.bfloat16,
                    bnb_4bit_use_double_quant=True)
                log.info(f"[VISION_LOCAL] loading 4-bit vision model from {self._model_path} …")
                # device_map={"":0} forces the whole (small ~2B) model onto the GPU:
                # no CPU/disk offload, so none of the meta-device/shape corruption a
                # too-large model hit. The architect is evicted first to make room.
                self._model = _VLM.from_pretrained(
                    self._model_path, quantization_config=bnb,
                    device_map={"": 0}, trust_remote_code=True)
            else:
                # CPU: 4-bit isn't supported; load in the model's native dtype. Heavy
                # on RAM for a multi-B model -- only sensible with KEEP_WARM + lots of RAM.
                log.info(f"[VISION_LOCAL] loading vision model on CPU from {self._model_path} …")
                self._model = _VLM.from_pretrained(
                    self._model_path, torch_dtype=torch.float32,
                    trust_remote_code=True)
            self._model.eval()
            log.info("[VISION_LOCAL] local vision ONLINE.")
            _log_vram("after_vision_load")
            return True
        except Exception as e:  # noqa: BLE001
            import traceback
            log.warn(f"[VISION_LOCAL] load failed ({type(e).__name__}: {e}) — LM Studio vision.")
            log.warn(traceback.format_exc())
            self._model = None
            self._processor = None
            return False

    def _free(self) -> None:
        # Always drop refs first so GC can reclaim even if CUDA is sticky.
        self._model = None
        self._processor = None
        try:
            import gc
            gc.collect()
            import torch
            if getattr(torch, "cuda", None) and torch.cuda.is_available():
                try:
                    torch.cuda.synchronize()
                except Exception as _e:  # noqa: BLE001
                    log.debug(f"[VISION_LOCAL] synchronize before free skipped: {_e} - the "
                              f"VLM's last kernels may still be draining; the frees below "
                              f"still run and the model refs are already dropped.")
                try:
                    torch.cuda.empty_cache()
                except Exception as _e:  # noqa: BLE001
                    log.debug(f"[VISION_LOCAL] empty_cache skipped: {_e} - the VLM's blocks "
                              f"stay in torch's pool, so the architect's next reload may "
                              f"find less free VRAM and fall back to LM Studio.")
                try:
                    torch.cuda.ipc_collect()
                except Exception as _e:  # noqa: BLE001
                    log.debug(f"[VISION_LOCAL] ipc_collect skipped: {_e} - it only reclaims "
                              f"cross-process handles, which this in-process VLM never "
                              f"creates; nothing is leaked by not running it.")
            log.info("[VISION_LOCAL] vision model freed (VRAM returned to the architect).")
            _log_vram("after_vision_free_hard")
        except Exception as e:  # noqa: BLE001
            log.warn(f"[VISION_LOCAL] free suppressed: {e}")

    # ------------------------------------------------------------------ generate
    def _generate(self, prompt: str, image_b64: str, max_tokens: int) -> Optional[str]:
        import base64
        import io
        import torch
        # The torch/torchvision reinstalls left a broken cuDNN symbol
        # (cudnnGetLibConfig) that hard-crashes the process (0xC0000409) when the
        # ViT runs a conv. Disable cuDNN so convs use the native kernel; the text
        # models never touch cuDNN, so nothing else is affected.
        torch.backends.cudnn.enabled = False
        from PIL import Image
        img = Image.open(io.BytesIO(base64.b64decode(image_b64))).convert("RGB")
        messages = [{"role": "user", "content": [
            {"type": "image", "image": img},
            {"type": "text", "text": prompt}]}]
        enc = self._processor.apply_chat_template(
            messages, add_generation_prompt=True, tokenize=True,
            return_dict=True, return_tensors="pt")
        dev = next(self._model.parameters()).device
        enc = {k: (v.to(dev) if hasattr(v, "to") else v) for k, v in enc.items()}
        input_len = enc["input_ids"].shape[1]
        with torch.no_grad():
            out = self._model.generate(
                **enc, max_new_tokens=max_tokens, do_sample=False)
        text = self._processor.decode(out[0][input_len:], skip_special_tokens=True)
        return text.strip() or None


    def describe(self, prompt: str, image_b64: str, *, max_tokens: int = 256) -> Optional[str]:
        """Describe an image (base64 JPEG). Returns text, or None so llm.vision()
        falls back to LM Studio. Borrows the GPU from the architect for the call
        unless KEEP_WARM. Never raises."""
        if not vision_local_enabled():
            return None
        if not image_b64:
            return None
        # Serialize with architect load/generate (8GB: cannot co-reside).
        try:
            import gpu_slot as _gpu_slot
        except Exception:
            _gpu_slot = None
        if _gpu_slot is not None:
            with _gpu_slot.hold("vision") as _got:
                if not _got:
                    log.warn("[VISION_LOCAL] GPU slot busy — skip SEE this cycle")
                    return None
                return self._describe_locked(prompt, image_b64, max_tokens=max_tokens)
        return self._describe_locked(prompt, image_b64, max_tokens=max_tokens)

    def _describe_locked(self, prompt: str, image_b64: str, *, max_tokens: int = 256) -> Optional[str]:
        try:
            # Always try to free architect on 8GB before vision load (default ON).
            if _evict_architect_enabled() and not _keep_warm():
                try:
                    import local_architect
                    local_architect.unload()
                    _log_vram("after_architect_evict")
                except Exception as e:  # noqa: BLE001
                    log.debug(f"[VISION_LOCAL] architect evict skipped: {e}")
            if self._model is None or self._processor is None:
                if not self._load():
                    return None
            # Hard timeout so a slow VLM never hangs the dream loop.
            try:
                _tmo = float(os.environ.get("ASTRA_VISION_TIMEOUT_S", "60") or "60")
            except ValueError:
                _tmo = 60.0
            _tmo = max(10.0, min(_tmo, 180.0))
            try:
                from concurrent.futures import ThreadPoolExecutor, TimeoutError as _FutTO
                with ThreadPoolExecutor(max_workers=1) as _pool:
                    _fut = _pool.submit(
                        self._generate, prompt, image_b64, max_tokens
                    )
                    return _fut.result(timeout=_tmo)
            except _FutTO:
                log.warn(
                    f"[VISION_LOCAL] describe timed out after {_tmo:.0f}s — "
                    f"skipping this SEE (loop continues)."
                )
                return None
        except Exception as e:  # noqa: BLE001
            import traceback
            log.warn(f"[VISION_LOCAL] describe failed ({type(e).__name__}: {e}) — fallback.")
            log.warn(traceback.format_exc())
            return None
        finally:
            if not _keep_warm():
                self._free()
                _log_vram("after_vision_free")

def describe(prompt: str, image_b64: str, *, max_tokens: int = 256) -> Optional[str]:
    """Module-level convenience over the singleton. None => caller falls back."""
    try:
        return LocalVision.instance().describe(prompt, image_b64, max_tokens=max_tokens)
    except Exception as e:  # noqa: BLE001
        log.warn(f"[VISION_LOCAL] top-level describe suppressed: {e}")
        return None
