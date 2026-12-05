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
        self._shared = False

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
            from local_runtime import prepare_dependencies, load_model
            prepare_dependencies()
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
            import gpu_vendor as _gpu_vendor  # ASTRA_LOCAL_QUANT: full weights on a ROCm torch
            _four_bit = _gpu_vendor.use_4bit(torch)
        except Exception:  # noqa: BLE001
            _four_bit = True
        try:
            self._processor = AutoProcessor.from_pretrained(self._model_path, trust_remote_code=True,
                                                           local_files_only=True, fix_mistral_regex=True)
            # Text and sight use the same multimodal checkpoint on this laptop.
            # Borrow its resident model instead of unloading and rereading 8 GB.
            if self._share_architect():
                import local_architect
                architect = local_architect.LocalArchitect.instance()
                if not architect.available:
                    return False
                self._model = architect._model
                self._shared = True
                log.info("[VISION_LOCAL] sharing the resident local text/vision model.")
                return True
            if _keep_warm() and not _evict_architect_enabled():
                # Load conversation first. Its startup memory guard must not
                # mistake the already-resident eyes for another application.
                from local_architect import LocalArchitect, architect_local_enabled
                if architect_local_enabled() and not LocalArchitect.instance().available:
                    return False
            if device == "cuda" and _four_bit:
                bnb = BitsAndBytesConfig(
                    load_in_4bit=True, bnb_4bit_quant_type="nf4",
                    bnb_4bit_compute_dtype=torch.bfloat16,
                    bnb_4bit_use_double_quant=True)
                log.info(f"[VISION_LOCAL] loading 4-bit vision model from {self._model_path} …")
                # device_map={"":0} forces the whole (small ~2B) model onto the GPU:
                # no CPU/disk offload, so none of the meta-device/shape corruption a
                # too-large model hit. The architect is evicted first to make room.
                self._model = load_model(
                    self._model_path, quantization_config=bnb,
                    dtype=torch.bfloat16,
                    device_map={"": 0}, trust_remote_code=True, local_files_only=True)
            elif device == "cuda":
                log.info(f"[VISION_LOCAL] loading bf16 vision model on the GPU from {self._model_path} …")
                self._model = load_model(
                    self._model_path, dtype=torch.bfloat16,
                    device_map={"": 0}, trust_remote_code=True, local_files_only=True)
            else:
                # CPU: 4-bit isn't supported; load in the model's native dtype. Heavy
                # on RAM for a multi-B model -- only sensible with KEEP_WARM + lots of RAM.
                log.info(f"[VISION_LOCAL] loading vision model on CPU from {self._model_path} …")
                self._model = load_model(
                    self._model_path, dtype=torch.float32,
                    trust_remote_code=True, local_files_only=True)
            self._model.eval()
            from vision_runtime import optimise_patch_embedding
            if optimise_patch_embedding(self._model):
                log.info('[VISION_LOCAL] using equivalent linear image patch projection.')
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

    def _share_architect(self) -> bool:
        if os.environ.get("ASTRA_VISION_SHARE_MODEL", "1") != "1":
            return False
        from local_architect import LocalArchitect, architect_local_enabled
        return bool(architect_local_enabled() and self._model_path
                    and os.path.normcase(os.path.realpath(self._model_path)) ==
                    os.path.normcase(os.path.realpath(LocalArchitect._resolve_model_path())))

    def _free(self) -> None:
        # Always drop refs first so GC can reclaim even if CUDA is sticky.
        self._model = None
        self._processor = None
        self._shared = False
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
    def _generate(self, prompt: str, image_b64: str | dict, max_tokens: int) -> Optional[str]:
        import torch
        # The torch/torchvision reinstalls left a broken cuDNN symbol
        # (cudnnGetLibConfig) that hard-crashes the process (0xC0000409) when the
        # ViT runs a conv. Disable cuDNN so convs use the native kernel; the text
        # models never touch cuDNN, so nothing else is affected.
        torch.backends.cudnn.enabled = False
        from vision_frames import images
        frames = images(image_b64)
        content = []
        detail_index = image_b64.get('detail_index') if isinstance(image_b64, dict) else None
        for i, img in enumerate(frames):
            if len(frames) > 1:
                count = len(frames)-(1 if detail_index is not None else 0)
                label = ' (newest)' if i == count-1 else ' (earlier)'
                caption = (f'Frame {i+1} of {count}{label}:' if i != detail_index else
                           'Detail crop of the SAME newest frame, not another moment:')
                content.append({'type':'text', 'text':caption})
            content.append({'type':'image', 'image':img})
        content.append({'type':'text', 'text':prompt})
        messages = [{'role':'user', 'content':content}]
        enc = self._processor.apply_chat_template(
            messages, add_generation_prompt=True, tokenize=True,
            return_dict=True, return_tensors="pt")
        dev = next(self._model.parameters()).device
        enc = {k: (v.to(dev) if hasattr(v, "to") else v) for k, v in enc.items()}
        input_len = enc["input_ids"].shape[1]
        reasoning_tokens = max(0, min(2048, int(os.environ.get('ASTRA_LOCAL_REASONING_TOKENS', '0')))) if self._shared else 0
        from transformers import StoppingCriteriaList
        from vision_runtime import GenerationDeadline
        deadline = GenerationDeadline()
        extra = {'stopping_criteria': StoppingCriteriaList([deadline])}
        yield_to_text = None
        if isinstance(image_b64, dict) and image_b64.get('max_sentences'):
            from transformers import StoppingCriteriaList
            from vision_runtime import CaptionStop
            extra['stopping_criteria'].append(
                CaptionStop(self._processor.tokenizer, input_len, image_b64['max_sentences']))
        if isinstance(image_b64, dict) and image_b64.get('background'):
            from transformers import StoppingCriteriaList
            from vision_runtime import YieldToText
            yield_to_text = YieldToText()
            extra.setdefault('stopping_criteria', StoppingCriteriaList()).append(yield_to_text)
        reasoning_overhead = 0
        if reasoning_tokens:
            from transformers import LogitsProcessorList
            from local_runtime import ReasoningBudget
            reasoner = ReasoningBudget(self._processor.tokenizer, input_len, reasoning_tokens)
            reasoning_overhead = reasoning_tokens + reasoner.marker_tokens
            extra['logits_processor'] = LogitsProcessorList([reasoner])
        with torch.no_grad():
            out = self._model.generate(
                **enc, max_new_tokens=max_tokens + reasoning_overhead,
                do_sample=False, **extra)
        if deadline.expired:
            log.warn('[VISION_LOCAL] generation reached its time limit; partial observation discarded.')
            return None
        text = self._processor.decode(out[0][input_len:], skip_special_tokens=True)
        if yield_to_text is not None and yield_to_text.interrupted:
            return yield_to_text.result(text)
        if reasoning_tokens:
            from local_runtime import final_content
            raw = self._processor.decode(out[0][input_len:], skip_special_tokens=False)
            text = final_content(raw).removesuffix(self._processor.tokenizer.eos_token or '</s>')
        return text.strip() or None


    def describe(self, prompt: str, image_b64: str | dict, *, max_tokens: int = 256) -> Optional[str]:
        """Describe one base64 image or a bounded image sequence. Returns text, or None so llm.vision()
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
            if _gpu_slot.is_foreground() and isinstance(image_b64,dict):
                image_b64={**image_b64,'background':False}
            with _gpu_slot.hold("vision") as _got:
                if not _got:
                    log.warn("[VISION_LOCAL] GPU slot busy — skip SEE this cycle")
                    return None
                return self._describe_locked(prompt, image_b64, max_tokens=max_tokens)
        return self._describe_locked(prompt, image_b64, max_tokens=max_tokens)

    def _describe_locked(self, prompt: str, image_b64: str, *, max_tokens: int = 256) -> Optional[str]:
        try:
            # Always try to free architect on 8GB before vision load (default ON).
            if _evict_architect_enabled() and not _keep_warm() and not self._share_architect():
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
            else:
                from local_runtime import release_inference_cache
                release_inference_cache('after_vision')

def describe(prompt: str, image_b64: str, *, max_tokens: int = 256) -> Optional[str]:
    """Module-level convenience over the singleton. None => caller falls back."""
    try:
        return LocalVision.instance().describe(prompt, image_b64, max_tokens=max_tokens)
    except Exception as e:  # noqa: BLE001
        log.warn(f"[VISION_LOCAL] top-level describe suppressed: {e}")
        return None
