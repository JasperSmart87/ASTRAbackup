"""
direct_model.py — Layer 2 Activation Steering via Representation Engineering

Pure-PyTorch RepE implementation — no repeng library required.

The mechanism:
  1. Feed positive / negative sentence pairs through the model, collect hidden
     states at each target layer.
  2. Compute the principal direction of (pos − neg) differences via SVD.
  3. Inject that direction as a forward hook during generation — every token
     prediction is nudged along the axis that separates the two cognitive poles.

REQUIREMENTS:
    pip install torch transformers accelerate

    Set ASTRA_REPENG_MODEL_PATH to a LOCAL HuggingFace-format model directory.
    Example (Windows CMD, run BEFORE starting ASTRA):
        set ASTRA_REPENG_MODEL_PATH=C:\\Users\\Jaspe\\hf_models\\qwen2.5-1.5b

    Model must be HF (PyTorch) format, NOT .gguf.
    Download Qwen2.5-1.5B:
        huggingface-cli download Qwen/Qwen2.5-1.5B-Instruct --local-dir <path>
"""

from __future__ import annotations

import json
import math
import os
import time
from contextlib import contextmanager
from functools import wraps
from threading import RLock
from typing import Dict, List, Optional, Tuple

from log import get_logger


def _resolve_repeng_device(override: str, cuda_available: bool) -> str:
    """Pure device pick for the RepE steerer.

    ASTRA_REPENG_DEVICE=cpu pins it off the GPU (vital on ~8GB cards where the
    4-bit local architect owns VRAM). =cuda forces GPU (falls back to cpu if
    none). =auto: prefer CPU when the local 7B architect is enabled or free
    VRAM is under ~3.5GB so we never stack 7B+1.5B and OOM.
    """
    o = (override or "auto").strip().lower()
    if o == "cpu":
        return "cpu"
    if o == "cuda":
        return "cuda" if cuda_available else "cpu"
    # auto
    if not cuda_available:
        return "cpu"
    local_arch = (
        os.environ.get("ASTRA_ARCHITECT_LOCAL", "0") == "1"
        or os.environ.get("ASTRA_LLM_LOCAL_ONLY", "0") == "1"
    )
    if local_arch:
        # HOTFIX 2026-08-03: never co-locate 1.5B repeng with local 7B on ~8GB.
        # Log: CUDA OOM mid-chat then empty_cache poisoned; neural link severed.
        return "cpu"
    return "cuda"

log = get_logger("REPENG")


def _engine_locked(method):
    """Serialize model, cache and hook access on this engine only."""
    @wraps(method)
    def locked(self, *args, **kwargs):
        with self._lock:
            return method(self, *args, **kwargs)
    return locked

_MODEL_PATH_ENV = "ASTRA_REPENG_MODEL_PATH"
_DEFAULT_COEFF  = 1.5
# Control-vector cache TTL (seconds). Prefer CONFIG; env override.
try:
    from config import CONFIG as _CFG_TTL
    _CACHE_TTL_S = float(getattr(
        getattr(_CFG_TTL, "security", None),
        "repeng_vector_ttl_s", 3600) or 3600)
except Exception:
    try:
        _CACHE_TTL_S = float(__import__("os").environ.get(
            "ASTRA_REPENG_VECTOR_TTL_S", "3600"))
    except Exception:
        _CACHE_TTL_S = 3600.0


# ── path detection ────────────────────────────────────────────────────────────

# ── architecture registry ────────────────────────────────────────────────────
# Maps a config.json "model_type" string to the (module path, class name) of
# the text-only causal-LM class to import directly.  Direct import (rather
# than AutoModelForCausalLM) means any hidden failure in the import chain
# surfaces with a real traceback instead of a generic "class not found".
_ARCH_MODEL_CLASS: Dict[str, Tuple[str, str]] = {
    "qwen2":          ("transformers.models.qwen2.modeling_qwen2", "Qwen2ForCausalLM"),
    "gemma3n":        ("transformers.models.gemma3n.modeling_gemma3n", "Gemma3nForCausalLM"),
    "gemma3n_text":   ("transformers.models.gemma3n.modeling_gemma3n", "Gemma3nForCausalLM"),
    "gemma3":         ("transformers.models.gemma3.modeling_gemma3", "Gemma3ForCausalLM"),
    "llama":          ("transformers.models.llama.modeling_llama", "LlamaForCausalLM"),
}


def _resolve_num_layers(cfg: dict) -> int:
    """
    Read num_hidden_layers, checking nested text_config first (composite
    multimodal checkpoints like Gemma3n store it there, not at top level).
    """
    text_cfg = cfg.get("text_config")
    if isinstance(text_cfg, dict) and "num_hidden_layers" in text_cfg:
        return int(text_cfg["num_hidden_layers"])
    return int(cfg.get("num_hidden_layers", 24))


def _resolve_text_config_dict(cfg: dict) -> dict:
    """Return the nested text_config dict if present, else cfg itself."""
    text_cfg = cfg.get("text_config")
    return text_cfg if isinstance(text_cfg, dict) else cfg


def _find_model_path() -> Optional[str]:
    candidates: List[str] = []

    # Repo-local models/ FIRST so a stale shell env (e.g. C:\Astra\csm\…)
    # cannot shadow the virgin worktree layout.
    _here = os.path.dirname(os.path.abspath(__file__))
    for _rel in (
        os.path.join("models", "qwen2.5-1.5b"),
        os.path.join("models", "qwen2.5-1.5b-instruct"),
        "qwen2.5-1.5b",
    ):
        candidates.append(os.path.join(_here, _rel))

    env = os.environ.get(_MODEL_PATH_ENV, "").strip()
    if env:
        log.info(f"[REPENG] {_MODEL_PATH_ENV}={env!r}")
        candidates.append(env)
    else:
        log.info(
            f"[REPENG] {_MODEL_PATH_ENV} not set. "
            "Set it to enable Layer 2 activation steering."
        )

    home = os.path.expanduser("~")
    lms_base = os.path.join(home, ".lmstudio", "models")
    if os.path.isdir(lms_base):
        for root, dirs, files in os.walk(lms_base):
            if "config.json" in files and "tokenizer.json" in files:
                candidates.append(root)
                if len(candidates) > 5:
                    break

    for path in candidates:
        if os.path.isfile(os.path.join(path, "config.json")):
            log.info(f"[REPENG] Found model at: {path}")
            return path
        else:
            log.warn(
                f"[REPENG] Candidate {path!r} has no config.json — "
                "download may be incomplete."
            )

    log.warn(
        f"[REPENG] No valid HF-format model found. "
        f"Fix: set {_MODEL_PATH_ENV}=<path> and restart."
    )
    return None


def _read_model_config(model_path: str) -> dict:
    try:
        with open(os.path.join(model_path, "config.json"), "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _stub_torchvision() -> None:
    """
    Replace a broken torchvision installation with a comprehensive stub.

    transformers (4.50+) imports torchvision unconditionally in image_utils.py
    AND conditionally throughout many other files when PIL is installed.
    A broken torchvision (version-mismatched with torch) causes the entire
    Qwen2 model class to silently disappear from the auto-registry.

    Strategy: module-level __getattr__ returns a dummy callable/class for ANY
    attribute access, so ALL `from torchvision.x import Y` statements succeed
    regardless of which symbols are requested.  We only need text generation —
    no real vision ops are ever called.
    """
    import sys
    import types

    # ── InterpolationMode: must be a real enum-like class ────────────────
    class _InterpolationMode:
        """
        Mirrors torchvision.transforms.InterpolationMode (PIL resampling int codes).
        Uses __init_subclass__ trick to catch any future missing attribute gracefully.
        """
        NEAREST       = 0
        LANCZOS       = 1
        BILINEAR      = 2
        BICUBIC       = 3
        BOX           = 4
        HAMMING       = 5
        NEAREST_EXACT = 8   # added in torchvision 0.17 — needed by transformers image_utils
        ANTIALIAS     = 1   # alias for LANCZOS

        def __class_getitem__(cls, item):
            return item

        @classmethod
        def _missing_(cls, value):
            return value  # return raw int for any unknown member

    def _dummy(*args, **kwargs):
        """Callable that accepts anything and returns None."""
        return None

    class _DummyClass:
        """Generic dummy class — instantiates and calls without error."""
        def __init__(self, *a, **kw): pass
        def __call__(self, *a, **kw): return self
        def __repr__(self): return "<torchvision_stub>"

    import importlib.machinery as _machinery

    def _make_submodule(name: str) -> types.ModuleType:
        """Build a stub sub-module whose attributes are always _DummyClass."""
        mod = types.ModuleType(name)
        # Give the stub a REAL ModuleSpec. types.ModuleType defaults __spec__ to
        # None, and transformers 4.50+ calls importlib.util.find_spec("torchvision")
        # which raises `ValueError: torchvision.__spec__ is None` on a None spec —
        # that aborted Layer 2 init even with the model present. (live 2026-06-28)
        mod.__spec__ = _machinery.ModuleSpec(name, loader=None)
        mod.__path__ = []   # mark as a package so submodule imports resolve

        def _mod_getattr(attr):
            # Dunder attrs must raise AttributeError — never return a module/class
            if attr.startswith("__") and attr.endswith("__"):
                raise AttributeError(f"torchvision stub module has no attribute {attr!r}")
            if attr == "InterpolationMode":
                return _InterpolationMode
            return _DummyClass

        mod.__getattr__ = _mod_getattr
        return mod

    # ── torchvision.transforms ────────────────────────────────────────────
    tv_transforms = _make_submodule("torchvision.transforms")
    tv_transforms.InterpolationMode = _InterpolationMode  # explicit fast path

    # ── torchvision itself ────────────────────────────────────────────────
    tv = _make_submodule("torchvision")
    tv.transforms   = tv_transforms
    tv.__version__  = "0.0.0+stub"
    tv._has_ops     = False          # guard used by some transformers checks

    def _tv_getattr(name: str):
        # Dunder attributes (like __file__, __spec__, __path__, __loader__)
        # must raise AttributeError so Python uses its own fallbacks — never
        # return a module object for them or path operations will TypeError.
        if name.startswith("__") and name.endswith("__"):
            raise AttributeError(f"torchvision stub has no attribute {name!r}")
        if name == "transforms":
            return tv_transforms
        # Return a stub sub-module for anything else (ops, models, io, etc.)
        sub = _make_submodule(f"torchvision.{name}")
        sys.modules[f"torchvision.{name}"] = sub
        return sub

    tv.__getattr__ = _tv_getattr

    # ── install ───────────────────────────────────────────────────────────
    # Replace whatever is in sys.modules (even partial failed imports)
    for key in list(sys.modules.keys()):
        if key == "torchvision" or key.startswith("torchvision."):
            del sys.modules[key]

    tv_io = _make_submodule("torchvision.io")
    tv.io = tv_io
    # transformers reaches one level DEEPER than attribute access:
    # `from torchvision.transforms.functional import pil_to_tensor`
    # (image_utils.py, transformers 4.5x) is a MODULE import of
    # torchvision.transforms.functional -- parent __getattr__ never runs, and
    # with no finder for it the whole Qwen2 arch import died (live 2026-07-09
    # 11:45, Layer 2 RepE lost). Explicit entry for the known case:
    tv_tf_functional = _make_submodule("torchvision.transforms.functional")
    tv_transforms.functional = tv_tf_functional
    sys.modules["torchvision"]            = tv
    sys.modules["torchvision.transforms"] = tv_transforms
    sys.modules["torchvision.io"]         = tv_io
    sys.modules["torchvision.transforms.functional"] = tv_tf_functional

    # ...and a meta-path finder so ANY future `import torchvision.<x>.<y>`
    # fabricates a stub submodule instead of ModuleNotFoundError. This makes
    # the stub robust to whatever transformers imports next release.
    import importlib.abc as _ilabc
    import importlib.util as _ilutil

    class _TVStubFinder(_ilabc.MetaPathFinder, _ilabc.Loader):
        def find_spec(self, fullname, path=None, target=None):
            if fullname == "torchvision" or fullname.startswith("torchvision."):
                return _ilutil.spec_from_loader(fullname, self, is_package=True)
            return None

        def create_module(self, spec):
            mod = _make_submodule(spec.name)
            sys.modules[spec.name] = mod
            return mod

        def exec_module(self, module):
            pass

    if not any(type(f).__name__ == "_TVStubFinder" for f in sys.meta_path):
        sys.meta_path.append(_TVStubFinder())



# ── control vector ────────────────────────────────────────────────────────────

class ControlVector:
    """
    Per-layer steering directions computed from positive / negative sentence pairs.
    Stored as unit vectors; injection coefficient is applied at hook time.
    """

    def __init__(self, directions: Dict[int, torch.Tensor]):
        self.directions = directions  # layer_idx -> unit vector (hidden_size,)

    @classmethod
    def train(
        cls,
        model,
        tokenizer,
        positives: List[str],
        negatives: List[str],
        target_layers: List[int],
    ) -> "ControlVector":
        import torch
        if not positives or len(positives) != len(negatives):
            raise ValueError("Control vectors require nonempty, paired contrasts")
        model.eval()
        device = next(model.parameters()).device

        pos_states = _collect_hidden_states(model, tokenizer, positives, target_layers, device)
        neg_states = _collect_hidden_states(model, tokenizer, negatives, target_layers, device)

        directions: Dict[int, torch.Tensor] = {}
        for layer in target_layers:
            diff = pos_states[layer].float() - neg_states[layer].float()
            directions[layer] = _principal_direction(diff)

        return cls(directions)


def _collect_hidden_states(
    model,
    tokenizer,
    texts: List[str],
    layers: List[int],
    device,
) -> Dict[int, torch.Tensor]:
    """Return {layer: tensor(n_texts, hidden_size)} averaged over token positions."""
    accumulator: Dict[int, List[torch.Tensor]] = {l: [] for l in layers}

    import torch
    for text in texts:
        enc = tokenizer(
            text,
            return_tensors="pt",
            truncation=True,
            max_length=128,
            padding=False,
        )
        enc = {k: v.to(device) for k, v in enc.items()}

        with torch.inference_mode():
            out = model(**enc, output_hidden_states=True)
            # Reduce inside inference mode too; never retain an autograd graph.
            for l in layers:
                hs = out.hidden_states[l + 1]
                while hs.dim() > 3:
                    hs = hs[0]
                hs = hs[0]
                accumulator[l].append(hs.mean(dim=0).cpu())
        # hidden_states: tuple of (1, seq_len, hidden) — one per layer incl. embedding.
        # Standard transformers contract: always the single active-stream tensor,
        # even for AltUp architectures (Gemma3n's model class extracts the active
        # stream before populating this tuple, to preserve the public API contract).
        # Defensive squeeze in case any architecture leaks an extra leading dim.

    return {l: torch.stack(accumulator[l]) for l in layers}


def _principal_direction(diff) -> "torch.Tensor":
    """
    Extract the principal axis of variation from a (n, hidden) difference matrix.
    SVD has arbitrary sign: orient its axis toward the labeled mean contrast.
    Degenerate or orthogonal axes fall back to that contrast. This is a steering
    heuristic, not a measurement of cognition or consciousness.
    """
    import torch
    mean = diff.mean(dim=0)
    mean_norm = float(mean.norm().item())
    if not bool(torch.isfinite(mean).all().item()) or not math.isfinite(mean_norm) or mean_norm <= 0:
        raise ValueError("No finite, nonzero labeled contrast for steering")
    try:
        centered = diff - diff.mean(dim=0, keepdim=True)
        _, singular, Vh = torch.linalg.svd(centered, full_matrices=False)
        if float(singular[0].item()) <= 0:
            raise ValueError("Degenerate contrast axis")
        direction = Vh[0]
        alignment = float(torch.dot(direction, mean).item())
        if not bool(torch.isfinite(direction).all().item()) or abs(alignment) <= 1e-8 * mean_norm:
            direction = mean
        elif alignment < 0:
            direction = -direction
    except Exception:
        direction = mean

    norm = direction.norm()
    return direction / norm


# ── steering hooks ────────────────────────────────────────────────────────────

def _find_decoder_layers(model) -> list:
    """
    Return the list of transformer decoder layer modules for the given model.
    Supports Qwen2, Llama-style (model.layers), and GPT2-style (transformer.h).
    """
    if hasattr(model, "model") and hasattr(model.model, "layers"):
        return list(model.model.layers)
    if hasattr(model, "transformer") and hasattr(model.transformer, "h"):
        return list(model.transformer.h)
    raise ValueError(
        "Unsupported model architecture — cannot find decoder layers. "
        "Expected model.model.layers (Qwen2/Llama) or model.transformer.h (GPT2)."
    )


def _injection_module(layer):
    """
    Return the submodule whose OUTPUT is the single-stream hidden state we
    should steer.

    Most decoder architectures (Qwen2, Llama, Gemma3) return a plain
    (batch, seq, hidden) tensor (or a tuple with that as element 0) from the
    layer's forward() — hooking the layer itself is correct.

    Gemma3n uses AltUp: each decoder layer internally maintains
    `altup_num_inputs` (4) parallel hidden-state streams and its forward()
    returns `corrected_predictions`, a STACK of all 4 streams — not a single
    tensor. Adding a steering vector to that stack directly would either
    shape-mismatch or corrupt AltUp's cross-stream correction math. Detected
    via duck-typing (`hasattr(layer, "altup")`), so it doesn't need explicit
    per-architecture wiring beyond this one check.

    Instead, hook `layer.input_layernorm`: its output (`active_prediction_normed`
    in the Gemma3n source) is the single active-stream tensor that feeds
    self-attention — semantically the same injection point as steering the
    Qwen2 layer's residual stream, just one step earlier, before AltUp's
    multi-stream logic ever sees it.
    """
    if hasattr(layer, "altup") and hasattr(layer, "input_layernorm"):
        return layer.input_layernorm
    return layer


class SteeringHookSet:
    """Manages a set of forward hooks that inject a ControlVector's directions."""

    def __init__(self):
        self._hooks: List = []

    def apply(self, model, vector: ControlVector, coeff: float) -> None:
        self.remove()
        layers = _find_decoder_layers(model)
        for layer_idx, direction in vector.directions.items():
            if layer_idx >= len(layers):
                continue
            target = _injection_module(layers[layer_idx])
            hook = target.register_forward_hook(
                _make_injection_hook(direction, coeff)
            )
            self._hooks.append(hook)

    def remove(self) -> None:
        for h in self._hooks:
            try:
                h.remove()
            except Exception as _e:  # noqa: BLE001
                log.debug(f"[REPENG] hook detach skipped ({_e}) - its layer "
                          "was most likely already torn down")
        self._hooks.clear()


def _make_injection_hook(direction, coeff: float):
    """Return a forward hook that adds coeff * direction to the layer's output."""
    def hook(module, module_input, module_output):
        # module_output may be a tensor or a tuple (hidden, ...)
        if isinstance(module_output, tuple):
            hidden = module_output[0]
        else:
            hidden = module_output

        d = direction.to(device=hidden.device, dtype=hidden.dtype)
        hidden = hidden + coeff * d  # broadcast over (batch, seq, hidden)

        if isinstance(module_output, tuple):
            return (hidden,) + module_output[1:]
        return hidden

    return hook


# ── main engine ───────────────────────────────────────────────────────────────

class RepEngEngine:
    """
    RepE activation-steering engine.  No repeng library required.

    .available  — True once model is loaded.
    .prime(pos, neg, mode)  — train + cache + apply a steering vector.
    .reset()    — remove all hooks (return model to neutral).
    """

    def __init__(self, model_path: Optional[str] = None, coeff: float = _DEFAULT_COEFF):
        self._lock = RLock()
        self.coeff = coeff
        self._model_path = model_path or _find_model_path()
        self._available: Optional[bool] = None
        self._model = None
        self._tokenizer = None
        self._target_layers: List[int] = []
        self._hooks = SteeringHookSet()
        self._cache: Dict[tuple, Tuple["ControlVector", float]] = {}

    @property
    @_engine_locked
    def available(self) -> bool:
        if self._available is None:
            self._available = self._load()
        return self._available

    @contextmanager
    def steering_session(self):
        """Keep one caller's prime/generate/reset sequence indivisible."""
        with self._lock:
            try:
                yield self
            finally:
                self.reset()

    @_engine_locked
    def prime(self, positive: str, negative: str, mode: str = "default") -> None:
        if not self.available:
            return

        self.reset()
        key = (mode, positive, negative, tuple(self._target_layers))
        try:
            if key in self._cache:
                vec, ts = self._cache[key]
                if time.time() - ts < _CACHE_TTL_S:
                    log.debug(f"[REPENG] Using cached vector for mode='{mode}'")
                    self._hooks.apply(self._model, vec, self.coeff)
                    return
            log.info(f"[REPENG] Training control vector for mode='{mode}' …")
            t0 = time.time()
            positives = _expand_sentences(positive)
            negatives = _expand_sentences(negative)
            vec = ControlVector.train(
                self._model, self._tokenizer,
                positives, negatives,
                self._target_layers,
            )
            elapsed = time.time() - t0
            self._cache[key] = (vec, time.time())
            log.info(f"[REPENG] Vector trained in {elapsed:.1f}s — applying coeff={self.coeff}")
            self._hooks.apply(self._model, vec, self.coeff)
        except BaseException as e:
            import traceback
            self.reset()
            if not isinstance(e, Exception):
                raise
            log.warn(f"[REPENG] Training failed: {e}\n{traceback.format_exc()}")

    @_engine_locked
    def reset(self) -> None:
        self._hooks.remove()
        log.debug("[REPENG] Hooks removed — model at neutral.")

    @_engine_locked
    def _maybe_attach_trusted_adapter(self, device: str) -> None:
        """P5.4: if ASTRA_ADAPTER_LOAD=1 and the trust ledger names a TRUSTED
        (gate-passed + signed-off) adapter for the target skill, merge it into the
        loaded weights. merge_and_unload() folds the LoRA in and returns a plain
        model of the original class, so model.model.layers stays intact and the
        steering hooks are unaffected -- the adapter becomes part of my weights
        for this boot. Attachment can mutate weights before raising. Once it
        starts, any failure discards the entire engine model; partial weights
        must never be advertised as an un-adapted base or used for inference."""
        if os.environ.get("ASTRA_ADAPTER_LOAD", "0") != "1":
            log.info("[REPENG] ASTRA_ADAPTER_LOAD!=1 — adapters not loaded "
                     "(set to 1 to load TRUSTED ledger adapters).")
            return
        try:
            import adapter_ledger_io
        except Exception as e:  # noqa: BLE001
            log.warn(f"[REPENG] ASTRA_ADAPTER_LOAD=1 but ledger module unimportable: {e}")
            return
        ledger_path = os.environ.get("ASTRA_ADAPTER_LEDGER", adapter_ledger_io.DEFAULT_LEDGER)
        # Dual-category load (P6): command_emission first (hands), then identity
        # (self-model). Single ASTRA_ADAPTER_CATEGORY still wins if set to a
        # non-default explicit override other than the comma-list.
        _cat_env = os.environ.get("ASTRA_ADAPTER_CATEGORY", "command_emission,identity")
        categories = [c.strip() for c in _cat_env.split(",") if c.strip()]
        try:
            _led = adapter_ledger_io.AdapterLedger(ledger_path)
        except Exception as e:  # noqa: BLE001
            log.warn(f"[REPENG] trust-ledger read failed: {e}")
            return
        _host = str(getattr(self, "_model_path", None) or
                    os.environ.get("ASTRA_REPENG_MODEL_PATH", "") or "")
        adapters = []
        for _cat in categories:
            try:
                # Host-matched: 1.5B REPeng keeps its LoRA even if a newer 7B
                # architect adapter is latest_trusted overall.
                _d = _led.latest_trusted_for_base(_host, _cat)
            except Exception:  # noqa: BLE001
                _d = None
            if _d and _d not in adapters:
                adapters.append(_d)
        if not adapters:
            log.info(
                "[REPENG] ASTRA_ADAPTER_LOAD=1 but no trusted adapter matching "
                f"this base ({os.path.basename(_host) or 'unknown'}) — base only."
            )
            return
        try:
            from peft import PeftModel
        except ImportError as e:
            log.warn(f"[REPENG] Adapter loader unavailable; base remains unchanged: {e}")
            return
        mutation_started = False
        try:
            for adapter_dir in adapters:
                _ok, _why = adapter_ledger_io.adapter_matches_base(adapter_dir, _host)
                if not _ok:
                    log.info(
                        f"[REPENG] skip adapter {os.path.basename(adapter_dir)}: {_why}"
                    )
                    continue
                log.info(
                    f"[REPENG] Attaching TRUSTED adapter: {adapter_dir} ({_why})"
                )
                mutation_started = True
                peft_model = PeftModel.from_pretrained(self._model, adapter_dir)
                self._model = peft_model.merge_and_unload()
                log.info(
                    f"[REPENG] Adapter merged into live weights "
                    f"({os.path.basename(adapter_dir)}). "
                    "Trust-ledger eligibility is a policy gate; it does not verify scientific claims."
                )
        except BaseException as e:
            import traceback
            if mutation_started:
                self._available = False
                self._model = None
                self._tokenizer = None
                self._cache.clear()
                self._hooks.remove()
            log.warn(
                f"[REPENG] Adapter attach FAILED ({type(e).__name__}: {e}); "
                "engine disabled and partial weights discarded."
            )
            log.warn(traceback.format_exc())
            if not isinstance(e, Exception):
                raise
            raise RuntimeError("Adapter attachment failed; model discarded") from e

    # ── private ───────────────────────────────────────────────────────────────

    @_engine_locked
    def _load(self) -> bool:
        if self._model_path is None:
            return False

        # Guard: stub out torchvision if it's broken (version mismatch with torch).
        # transformers.image_utils imports torchvision unconditionally; if torchvision
        # raises RuntimeError on import, the model class chain fails entirely.
        import sys
        if "torchvision" not in sys.modules:
            try:
                import torchvision  # noqa: F401
            except Exception:
                _stub_torchvision()
                log.info(
                    "[REPENG] torchvision stubbed (version mismatch with torch — "
                    "text-only mode, vision ops not needed)."
                )

        try:
            from transformers import AutoConfig, AutoTokenizer
        except ImportError as e:
            log.warn(f"[REPENG] transformers not available: {e}")
            return False

        cfg = _read_model_config(self._model_path)
        model_type = str(cfg.get("model_type", "")).lower()
        num_layers = _resolve_num_layers(cfg)
        # Steer middle 60 % of layers — skip embedding-adjacent and final layers
        first = max(1, num_layers // 5)
        last  = num_layers - 2
        self._target_layers = list(range(first, last))
        log.info(
            f"[REPENG] model_type='{model_type}', {num_layers} layers; "
            f"steering layers {first}–{last-1} ({len(self._target_layers)} total)."
        )

        # ── Resolve the text-only causal-LM class for this architecture ──────
        # AutoModelForCausalLM hides real import errors behind a generic
        # "class not found" message, and for composite multimodal checkpoints
        # (e.g. Gemma3n) it may resolve to the wrong (multimodal) class entirely.
        # Direct import + explicit text-config override avoids both problems.
        if model_type not in _ARCH_MODEL_CLASS:
            log.warn(
                f"[REPENG] Unrecognized model_type '{model_type}' — "
                f"known architectures: {list(_ARCH_MODEL_CLASS)}. "
                "Add an entry to _ARCH_MODEL_CLASS in direct_model.py to support it."
            )
            return False

        module_path, class_name = _ARCH_MODEL_CLASS[model_type]
        try:
            import importlib
            log.info(f"[REPENG] Importing {module_path}.{class_name} …")
            arch_mod = importlib.import_module(module_path)
            ModelClass = getattr(arch_mod, class_name)
            log.info(f"[REPENG] {class_name} resolved: {ModelClass}")
        except Exception as e:
            import traceback
            log.warn(
                f"[REPENG] {module_path} direct import failed: "
                f"{type(e).__name__}: {e}"
            )
            log.warn(traceback.format_exc())
            return False

        try:
            log.info(f"[REPENG] Loading tokenizer …")
            self._tokenizer = AutoTokenizer.from_pretrained(
                self._model_path, trust_remote_code=True
            )
            if self._tokenizer.pad_token is None:
                self._tokenizer.pad_token = self._tokenizer.eos_token

            import torch
            device = _resolve_repeng_device(
                os.environ.get("ASTRA_REPENG_DEVICE", "auto"), torch.cuda.is_available())
            log.info(f"[REPENG] Loading model on {device} (may take 30–90s on CPU, "
                      f"longer for larger models) …")

            # For composite multimodal checkpoints (Gemma3n: model_type="gemma3n"
            # with nested text_config), build the TEXT-only config explicitly and
            # pass it via config= so from_pretrained loads only the text decoder
            # weights (model.*, lm_head.*) and discards vision/audio tower keys
            # with a warning, instead of trying to instantiate the full multimodal
            # class or erroring on a config-class mismatch.
            full_cfg = AutoConfig.from_pretrained(self._model_path, trust_remote_code=True)
            text_cfg = getattr(full_cfg, "text_config", None) or full_cfg

            # bfloat16 is the right dtype for GPU (where it's natively accelerated)
            # but most consumer CPUs lack efficient BF16 GEMM kernels in PyTorch's
            # CPU backend (requires AVX512-BF16, only on recent server-class chips) —
            # it silently falls back to a much slower emulated path. float32 is the
            # well-optimized standard for CPU inference via MKL/oneDNN.
            _dtype = torch.bfloat16 if device == "cuda" else torch.float32
            log.info(f"[REPENG] Using dtype={_dtype} for device={device}.")
            self._model = ModelClass.from_pretrained(
                self._model_path,
                config=text_cfg,
                dtype=_dtype,
                device_map=device,
                trust_remote_code=True,
            )
            try:
                # ADVICE_FOR_GROK_RUN10 §1: default 8 (run-6 speed). Cap of 2
                # made vector train 200s and generation 0 tok/s. CONFIG/env.
                import os as _os_th
                _want = 8
                try:
                    from config import CONFIG as _CFG_TH
                    _want = int(getattr(
                        getattr(_CFG_TH, "security", None),
                        "repeng_cpu_threads", 8) or 8)
                except Exception:
                    _want = int(_os_th.environ.get("ASTRA_REPENG_THREADS", "8"))
                _want = max(1, min(int(_want), 16))
                torch.set_num_threads(_want)
                _n_threads = torch.get_num_threads()
                log.info(f"[REPENG] torch CPU threads: {_n_threads}")
            except Exception as _e:  # noqa: BLE001
                log.debug(f"[REPENG] CPU thread-count tuning skipped ({_e}) "
                          "- torch keeps its own default, generation may be "
                          "slower than the run-6 baseline")
            self._maybe_attach_trusted_adapter(device)
            self._model.eval()
            log.info(
                f"[REPENG] Model loaded on {device}. "
                "Layer 2 activation steering ONLINE."
            )
            return True

        except BaseException as e:
            import traceback
            self._hooks.remove()
            self._cache.clear()
            self._model = None
            self._tokenizer = None
            self._available = False
            log.warn(f"[REPENG] Model load failed: {type(e).__name__}: {e}")
            log.warn(traceback.format_exc())
            if not isinstance(e, Exception):
                raise
            return False


def _expand_sentences(base: str) -> List[str]:
    return [
        base,
        f"Acting with {base.lower()}",
        f"Thinking with {base.lower()}",
        f"Cognitive mode: {base.lower()}",
    ]


# ── DirectModelClient (future integration point) ─────────────────────────────

class DirectModelClient:
    """
    Drop-in for LLMClient.query() — runs the local HF model with the current
    steering vector active.  For use on the Architect's inner monologue only.
    """

    def __init__(self, engine: Optional[RepEngEngine] = None):
        self._engine = engine or RepEngEngine()

    @property
    def available(self) -> bool:
        return self._engine.available

    def query(
        self,
        prompt: str,
        system: Optional[str] = None,
        mode: str = "default",
        max_tokens: int = 1024,
        temp: float = 0.7,
        max_time_s: float = 60.0,
    ) -> str:
        with self._engine._lock:
            return self._query_locked(prompt, system, mode, max_tokens, temp, max_time_s)

    def _query_locked(
        self, prompt: str, system: Optional[str], mode: str,
        max_tokens: int, temp: float, max_time_s: float,
    ) -> str:
        """
        Generate with the current steering vector active.

        max_time_s is a HARD wall-clock ceiling on generation, enforced via
        transformers' built-in MaxTimeCriteria — it checks elapsed time inside
        generate()'s own per-token loop and returns whatever was produced so
        far once the limit is hit, rather than raising or hanging. This exists
        because raw `transformers` CPU generation is far slower per-token than
        LM Studio's quantized llama.cpp backend; without this, a generous
        max_tokens budget (carried over from the LM Studio call's 8192) can
        silently run for many minutes with zero console output, looking
        identical to a genuine hang from the caller's side.
        """
        if not self.available:
            return "DirectModelClient unavailable."

        engine = self._engine
        try:
            import time
            import torch
            from transformers import StoppingCriteriaList
            from transformers.generation.stopping_criteria import MaxTimeCriteria

            full_prompt = f"{system}\n\n{prompt}" if system else prompt
            # 8192 covers the Architect's full inner-monologue prompt (history +
            # continuity ledger + instructions) without silently truncating it —
            # the same class of bug Jasper hunted down for the LM Studio path.
            inputs = engine._tokenizer(
                full_prompt, return_tensors="pt", truncation=True, max_length=8192
            )
            device = next(engine._model.parameters()).device
            inputs = {k: v.to(device) for k, v in inputs.items()}

            _prompt_tokens = inputs["input_ids"].shape[1]
            log.info(
                f"[REPENG] Generating (mode={mode}, prompt_tokens={_prompt_tokens}, "
                f"max_tokens={max_tokens}, max_time_s={max_time_s}) — "
                "this may take a while on CPU …"
            )
            t0 = time.time()
            # ADVICE_FOR_GROK_RUN15 §3: MaxTimeCriteria only checks BETWEEN
            # tokens; a slow prefill + slow first tokens overshot 45→71s.
            # Absolute deadline StoppingCriteria + generate(max_time=) +
            # hard post-check. Cap new tokens on CPU so one cycle cannot burn
            # a minute for four empty tokens.
            _deadline = t0 + float(max_time_s)
            _dev = str(device)
            _cap_tok = int(max_tokens)
            if "cpu" in _dev.lower():
                _cap_tok = min(_cap_tok, 24)

            try:
                from transformers.generation.stopping_criteria import (
                    StoppingCriteria as _SC,
                )
            except Exception:
                _SC = object  # type: ignore[misc, assignment]

            class _AbsDeadline(_SC):  # type: ignore[misc, valid-type]
                """Stop when wall clock hits absolute deadline (run15)."""

                def __call__(self, input_ids, scores, **kwargs):
                    import torch as _torch
                    hit = time.time() >= _deadline
                    try:
                        bs = int(input_ids.shape[0])
                        return _torch.full((bs,), hit, dtype=_torch.bool,
                                           device=input_ids.device)
                    except Exception:
                        return hit

            stopping = StoppingCriteriaList([
                MaxTimeCriteria(max_time=float(max_time_s)),
                _AbsDeadline(),
            ])
            log.info(
                f"[REPENG] profile gen_start device={_dev} "
                f"prompt_tokens={_prompt_tokens} max_new={_cap_tok} "
                f"deadline_s={max_time_s:.1f}"
            )

            _gen_kwargs = dict(
                max_new_tokens=_cap_tok,
                temperature=temp,
                do_sample=temp > 0,
                pad_token_id=engine._tokenizer.eos_token_id,
                stopping_criteria=stopping,
            )
            # HF generate max_time (seconds) — belt alongside StoppingCriteria
            try:
                _gen_kwargs["max_time"] = float(max_time_s)
            except Exception as _e:  # noqa: BLE001
                log.debug(f"[REPENG] max_time kwarg not set ({_e}) - the "
                          "MaxTimeCriteria/_AbsDeadline pair above still "
                          "bounds this generation")

            with torch.inference_mode():
                out = engine._model.generate(**inputs, **_gen_kwargs)

            elapsed = time.time() - t0
            new_tokens = out[0][inputs["input_ids"].shape[1]:]
            result = engine._tokenizer.decode(new_tokens, skip_special_tokens=True)
            n_tok = int(new_tokens.shape[0])
            _tps = (n_tok / elapsed) if elapsed > 0 else 0.0
            _over = elapsed > (float(max_time_s) + 1.0)
            try:
                engine._last_gen_tok_s = _tps
                engine._last_gen_n = n_tok
                engine._last_gen_elapsed_s = elapsed
                # ADVICE_FOR_GROK_RUN15 §1: hard-disable until gen > 1 tok/s
                if _tps < 1.0 or _over:
                    engine._repeng_gen_disabled = True
                    engine._repeng_gen_disable_reason = (
                        f"tps={_tps:.2f} elapsed={elapsed:.1f}s "
                        f"n={n_tok} limit={max_time_s:.0f}s"
                    )
            except Exception as _e:  # noqa: BLE001
                log.debug(f"[REPENG] gen telemetry not recorded ({_e}) - the "
                          "slow-generation auto-disable is not armed from "
                          "this call")
            _hit = elapsed >= float(max_time_s) - 1 or _over
            log.info(
                f"[REPENG] profile gen_done n_tok={n_tok} elapsed_s={elapsed:.1f} "
                f"tok_s={_tps:.2f} device={_dev}"
                + (" [TIME LIMIT HIT — response may be incomplete]" if _hit else "")
                + (" [HARD-DISABLE: gen <1 tok/s]" if _tps < 1.0 else "")
            )
            if not result.strip():
                return "DirectModelClient error: empty generation (time limit hit before any tokens?)"
            return result.strip()

        except Exception as e:
            import traceback
            log.warn(f"[REPENG] query failed: {type(e).__name__}: {e}")
            log.debug(traceback.format_exc())
            return f"DirectModelClient error: {e}"
        finally:
            engine.reset()
