"""
local_architect.py -- P5.5 Option A: an in-process, LoRA-ADAPTABLE backend for
the ARCHITECT (command-writing) model, so weight-level self-improvement can reach
the skill that actually matters -- clean EXPERIMENT:/PATCH: command emission. A
4-bit / QLoRA load keeps a 7B tractable on a single consumer GPU.

DEFAULT ON (local-first). llm.py routes here when ASTRA_ARCHITECT_LOCAL=1; otherwise the
LM Studio OpenAI path is entirely unchanged. Heavy deps (torch / transformers /
bitsandbytes / peft) are imported lazily inside the loader, so importing this
module costs nothing and the routing/fallback logic is unit-testable without a
GPU. It NEVER raises to the caller: on any failure `generate` returns None and the
caller falls back to LM Studio -- the neural interface can't be broken by this.

Trust: a trusted `command_emission` adapter (adapter_ledger_io.latest_trusted) is
merged at load via merge_and_unload -- the SAME gate + sign-off path as the 1.5B.
Base weights are never written. Reversible: flag=0, or delete the adapter/ledger,
and the architect is served by LM Studio exactly as before.

Status 2026-07-21 (Run 83): built standalone + guarded; NOT yet wired into llm.py
(that wiring + a live boot verify is P5.5's next, dedicated run, after P5.4 is
live-verified). Nothing imports this module until then.
"""
from __future__ import annotations

import os
import threading
from typing import Dict, List, Optional

from log import get_logger

log = get_logger("ARCHITECT_LOCAL")

_MODEL_PATH_ENV = "ASTRA_ARCHITECT_MODEL_PATH"

# prompt-types that should be served by the (adaptable) local architect when the
# flag is on. Command emission is the architect's job; everything else (oracle,
# jurist, persona, vision...) stays on LM Studio unless ARCHITECT_LOCAL_ALL=1.
_LOCAL_PROMPT_TYPES = frozenset({"architect"})


def architect_local_enabled() -> bool:
    if os.environ.get("ASTRA_ARCHITECT_LOCAL", "0") == "1":
        return True
    # LOCAL_ONLY also means "use disk model"
    return os.environ.get("ASTRA_LLM_LOCAL_ONLY", "0") == "1"


def should_route_local(prompt_type: str) -> bool:
    """Pure routing decision (unit-testable). True iff the local architect is
    enabled AND this prompt-type is one we serve locally (architect by default,
    or everything if ASTRA_ARCHITECT_LOCAL_ALL=1 / ASTRA_LLM_LOCAL_ONLY=1)."""
    if not architect_local_enabled():
        # LOCAL_ONLY still implies we want the disk model — treat as enabled
        if os.environ.get("ASTRA_LLM_LOCAL_ONLY", "0") != "1":
            return False
    if os.environ.get("ASTRA_ARCHITECT_LOCAL_ALL", "0") == "1":
        return True
    if os.environ.get("ASTRA_LLM_LOCAL_ONLY", "0") == "1":
        return True
    return (prompt_type or "").lower() in _LOCAL_PROMPT_TYPES



def _log_vram(tag: str) -> None:
    try:
        import torch
        if not (getattr(torch, "cuda", None) and torch.cuda.is_available()):
            return
        free, total = torch.cuda.mem_get_info()
        log.info(f"[ARCHITECT_LOCAL] VRAM {tag}: free={free/1e9:.2f}G total={total/1e9:.2f}G")
    except Exception as _e:  # noqa: BLE001
        log.debug(f"[ARCHITECT_LOCAL] VRAM probe ({tag}) unavailable: {_e} - torch/CUDA "
                  f"missing or busy; this line only narrates VRAM, it never changes it.")


class LocalArchitect:
    """Lazy singleton wrapping a 4-bit local causal-LM with an optional trusted
    LoRA merged in. Guarded end to end; degrades to unavailable, never raises."""

    _instance: Optional["LocalArchitect"] = None
    _lock = threading.Lock()

    def __init__(self, model_path: Optional[str] = None):
        # `None` means "not specified, go and resolve one". An explicit ""
        # means "deliberately NO model path" and must be honoured.
        #
        # `or` conflated the two: passing "" fell through to the resolver and
        # picked up whatever real model the environment points at. The suite
        # died on it -- test_no_model_path_unavailable, whose whole job is to
        # assert the empty path is unavailable, instead loaded a 7B model
        # through transformers and took the interpreter down with a native
        # abort, so no test after it ran.
        self._model_path = (
            LocalArchitect._resolve_model_path() if model_path is None else model_path
        )
        self._model = None
        self._tokenizer = None
        self._available: Optional[bool] = None
        self._retry_after: float = 0.0

    @staticmethod
    def _resolve_model_path() -> str:
        """Prefer <repo>/models/ministral-3-3b over stale env absolutes.

        2026-08-30: the architect is ministral-3-3b, the same weights the
        mouth and the eyes use. The qwen dirs stay last in the list so an
        older checkout that still has them on disk keeps working.
        """
        root = os.path.dirname(os.path.abspath(__file__))
        cands = []
        for rel in (
            os.path.join("models", "ministral-3-3b"),
            os.path.join("models", "Ministral-3-3B-Instruct-2512"),
            os.path.join("models", "qwen2.5-coder-7b"),
            os.path.join("models", "qwen2.5-coder-7b-instruct"),
        ):
            cands.append(os.path.join(root, rel))
        env = (os.environ.get(_MODEL_PATH_ENV) or "").strip()
        if env:
            cands.append(env)
        for p in cands:
            if p and os.path.isfile(os.path.join(p, "config.json")):
                return p
        return env or (cands[0] if cands else "")

    @classmethod
    def instance(cls) -> "LocalArchitect":
        with cls._lock:
            if cls._instance is None:
                cls._instance = cls()
            return cls._instance

    @property
    def available(self) -> bool:
        # A load can fail transiently (VRAM briefly held by the vision model during
        # a SEE). NEVER cache that failure forever -- retry after a cooldown, so a
        # blip cannot strand my offline for hours (live 2026-07-23: 5h outage).
        import time
        if self._available is True:
            return True
        if self._available is None:
            self._available = self._load()
            if not self._available:
                self._retry_after = time.time() + float(
                    os.environ.get("ASTRA_ARCHITECT_RETRY_S", "45"))
            return self._available
        # cached False: allow a fresh attempt once the cooldown has elapsed
        if time.time() >= self._retry_after:
            self._available = None
            return self.available
        return False

    def _load(self) -> bool:
        try:
            import gpu_slot as _gpu_slot
            # Re-entrant if generate already holds the slot.
            with _gpu_slot.hold("architect") as _got:
                if not _got:
                    return False
                return self._load_body()
        except Exception as _gs:
            log.warn(f"[ARCHITECT_LOCAL] gpu_slot unavailable ({_gs}); load without slot")
            return self._load_body()

    def _load_body(self) -> bool:
        if not self._model_path:
            log.info(f"[ARCHITECT_LOCAL] {_MODEL_PATH_ENV} not set — local architect "
                     "unavailable; LM Studio remains the architect.")
            return False
        if not os.path.isdir(self._model_path):
            log.warn(f"[ARCHITECT_LOCAL] model path not a directory: {self._model_path!r} "
                     "— staying on LM Studio.")
            return False
        try:
            import torch
            from transformers import AutoModelForCausalLM, AutoTokenizer
        except Exception as e:  # noqa: BLE001
            log.warn(f"[ARCHITECT_LOCAL] deps missing (need torch/transformers): {e} "
                     "— staying on LM Studio.")
            return False
        try:
            self._tokenizer = AutoTokenizer.from_pretrained(self._model_path, trust_remote_code=True)
            if self._tokenizer.pad_token is None:
                self._tokenizer.pad_token = self._tokenizer.eos_token
            has_cuda = bool(getattr(torch, "cuda", None) and torch.cuda.is_available())
            if not has_cuda:
                log.warn("[ARCHITECT_LOCAL] no CUDA visible — cannot load 7B locally. "
                         "Install CUDA torch or free a GPU.")
                return False

            import gc
            gc.collect()
            # HOTFIX 2026-08-03: after CUDA OOM, empty_cache itself can raise
            # and block reload forever (log: load failed on empty_cache).
            try:
                torch.cuda.empty_cache()
            except Exception as _ce:  # noqa: BLE001
                log.warn(f"[ARCHITECT_LOCAL] empty_cache failed ({_ce}); "
                         "continuing load attempt")

            # 8GB: never start 7B load while vision (or a half-load) holds VRAM.
            # Live FAIL 2026-08-05: concurrent SEE + chat → CPU-dispatch fail + death.
            try:
                import gpu_slot as _gpu_slot
                min_gb = float(os.environ.get("ASTRA_ARCHITECT_MIN_FREE_GB", "5.5") or "5.5")
                wait_s = float(os.environ.get("ASTRA_ARCHITECT_VRAM_WAIT_S", "90") or "90")
                if not _gpu_slot.wait_free_gb(min_gb, timeout_s=wait_s, tag="architect_load"):
                    log.warn(
                        f"[ARCHITECT_LOCAL] defer load — need {min_gb:.1f}G free VRAM "
                        f"(vision/other still resident)."
                    )
                    return False
            except Exception as _vw:  # noqa: BLE001
                log.warn(f"[ARCHITECT_LOCAL] VRAM wait skipped: {_vw}")

            want_4bit = os.environ.get("ASTRA_LORA_4BIT", "1") == "1"
            bnb_ok = False
            if want_4bit:
                try:
                    import bitsandbytes  # noqa: F401
                    from transformers import BitsAndBytesConfig
                    bnb_ok = True
                except Exception as _be:  # noqa: BLE001
                    log.warn(
                        f"[ARCHITECT_LOCAL] bitsandbytes unavailable ({_be}); "
                        "falling back to bf16 full weights. "
                        "Optional: pip install -U bitsandbytes>=0.46.1"
                    )
                    bnb_ok = False

            if want_4bit and bnb_ok:
                try:
                    # device_map={"": 0} only — "auto" offloads to CPU when VRAM is
                    # partial and bitsandbytes then aborts (live log 2026-08-05:
                    # "modules are dispatched on the CPU or the disk").
                    # Wait-for-free above must leave ~5.5G+ so the whole 4-bit 7B fits.
                    bnb = BitsAndBytesConfig(
                        load_in_4bit=True, bnb_4bit_quant_type="nf4",
                        bnb_4bit_compute_dtype=torch.float16,
                        bnb_4bit_use_double_quant=True)
                    log.info(f"[ARCHITECT_LOCAL] loading 4-bit architect from {self._model_path} …")
                    self._model = AutoModelForCausalLM.from_pretrained(
                        self._model_path, quantization_config=bnb,
                        device_map={"": 0}, trust_remote_code=True,
                        low_cpu_mem_usage=True,
                    )
                except Exception as _qe:  # noqa: BLE001
                    err = str(_qe)
                    log.warn(
                        f"[ARCHITECT_LOCAL] 4-bit load failed ({_qe}); "
                        "not trying full weights on small GPU"
                    )
                    self._model = None
                    # VRAM contention → short retry, not "unavailable this boot" forever
                    if (
                        "dispatched on the CPU" in err
                        or "GPU RAM" in err
                        or "out of memory" in err.lower()
                    ):
                        import time as _t
                        self._retry_after = _t.time() + float(
                            os.environ.get("ASTRA_ARCHITECT_RETRY_S", "30") or "30"
                        )
                        log.warn(
                            "[ARCHITECT_LOCAL] VRAM contention — will retry after cooldown"
                        )
                        return False

            if self._model is None:
                # Full bf16 7B needs ~14GB VRAM — on 8GB cards this native-aborts the
                # whole process. Prefer soft fail → LM Studio / None over suicide.
                try:
                    free_v, total_v = torch.cuda.mem_get_info()
                except Exception:
                    free_v, total_v = 0, 0
                total_gb = (total_v or 0) / 1e9
                if total_gb and total_gb < 12.0:
                    log.warn(
                        f"[ARCHITECT_LOCAL] skip bf16 fallback on {total_gb:.1f}GB GPU "
                        f"(need ~14GB); local architect unavailable this boot."
                    )
                    return False
                dtype = torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16
                log.info(
                    f"[ARCHITECT_LOCAL] loading {dtype} architect from {self._model_path} …"
                )
                self._model = AutoModelForCausalLM.from_pretrained(
                    self._model_path,
                    torch_dtype=dtype,
                    device_map={"": 0},
                    trust_remote_code=True,
                    low_cpu_mem_usage=True,
                )

            self._maybe_merge_trusted_adapter()
            self._model.eval()
            log.info("[ARCHITECT_LOCAL] local adaptable architect ONLINE.")
            _log_vram("after_load")
            return True
        except Exception as e:  # noqa: BLE001
            import traceback
            log.warn(f"[ARCHITECT_LOCAL] load failed ({type(e).__name__}: {e}) — LM Studio serves.")
            log.warn(traceback.format_exc())
            self._model = None
            self._tokenizer = None
            return False

    def _maybe_merge_trusted_adapter(self) -> None:
        """Merge a trusted command_emission adapter, if one exists, exactly like
        the 1.5B path. Guarded: a bad adapter leaves the base architect intact."""
        # PLAN_BONSAI §2.2: cold base score without LoRA
        if os.environ.get("ASTRA_ARCHITECT_NO_ADAPTER", "0") == "1":
            log.info(
                "[ARCHITECT_LOCAL] ASTRA_ARCHITECT_NO_ADAPTER=1 — skipping "
                "trusted adapter (base-only eval)."
            )
            return
        try:
            import adapter_ledger_io
        except Exception as e:  # noqa: BLE001
            log.warn(f"[ARCHITECT_LOCAL] ledger module unimportable: {e} — base architect.")
            return
        ledger_path = os.environ.get("ASTRA_ADAPTER_LEDGER", adapter_ledger_io.DEFAULT_LEDGER)
        # Architect emits FINAL COMMAND: default is command_emission only.
        # Identity is for self-description (1.5B / repeng path), not monologue
        # routing — only attach extra categories if explicitly listed.
        _cat_env = os.environ.get("ASTRA_ARCHITECT_ADAPTER_CATEGORY", "command_emission")
        categories = [c.strip() for c in _cat_env.split(",") if c.strip()]
        try:
            _led = adapter_ledger_io.AdapterLedger(ledger_path)
        except Exception as e:  # noqa: BLE001
            log.warn(f"[ARCHITECT_LOCAL] trust-ledger read failed: {e} — base architect.")
            return
        _host = str(getattr(self, "_model_path", None) or
                    os.environ.get("ASTRA_ARCHITECT_MODEL_PATH", "") or "")
        adapters = []
        for _cat in categories:
            try:
                # Host-matched pick: 7B architect gets 7B LoRA even when a
                # newer 1.5B entry is not relevant (and vice versa).
                _d = _led.latest_trusted_for_base(_host, _cat)
            except Exception:  # noqa: BLE001
                _d = None
            if _d and _d not in adapters:
                adapters.append(_d)
        if not adapters:
            log.info(
                "[ARCHITECT_LOCAL] no trusted adapter matching this 7B base "
                f"({os.path.basename(_host) or 'unknown'}) — base architect."
            )
            return
        try:
            from peft import PeftModel
            # Attach first only (4-bit QLoRA). Multi-adapter set_adapter is a
            # later upgrade; virgin path loads command_emission alone by default.
            adapter_dir = adapters[0]
            _ok, _why = adapter_ledger_io.adapter_matches_base(adapter_dir, _host)
            if not _ok:
                log.info(
                    f"[ARCHITECT_LOCAL] skip adapter {os.path.basename(adapter_dir)}: "
                    f"{_why}"
                )
                return
            log.info(
                f"[ARCHITECT_LOCAL] attaching TRUSTED architect adapter: "
                f"{adapter_dir} ({_why})"
            )
            self._model = PeftModel.from_pretrained(self._model, adapter_dir)
            if len(adapters) > 1:
                log.info(
                    "[ARCHITECT_LOCAL] additional trusted adapters present but not "
                    "stacked on 4-bit path (command_emission only): %s"
                    % [os.path.basename(x) for x in adapters[1:]]
                )
            log.info(
                "[ARCHITECT_LOCAL] architect adapter ATTACHED (4-bit base kept) — I "
                "writes commands with my own gate-verified experience."
            )
        except Exception as e:  # noqa: BLE001
            log.warn(
                f"[ARCHITECT_LOCAL] architect adapter merge failed "
                f"({type(e).__name__}: {e}) — base architect retained."
            )

    def generate(self, messages: List[Dict[str, str]], *, temp: float = 0.7,
                 max_tokens: int = 512) -> Optional[str]:
        """Chat-template generate. Returns text, or None on ANY problem so the
        caller falls back to LM Studio. Never raises."""
        try:
            import gpu_slot as _gpu_slot
        except Exception:
            _gpu_slot = None
        if _gpu_slot is not None:
            with _gpu_slot.hold("architect") as _got:
                if not _got:
                    return None
                return self._generate_locked(messages, temp=temp, max_tokens=max_tokens)
        return self._generate_locked(messages, temp=temp, max_tokens=max_tokens)

    def _generate_locked(self, messages: List[Dict[str, str]], *, temp: float = 0.7,
                         max_tokens: int = 512) -> Optional[str]:
        if not self.available:
            return None
        try:
            import torch
            # Soft guard: if free VRAM is near-zero, empty cache once before prefill.
            try:
                if torch.cuda.is_available():
                    free, _tot = torch.cuda.mem_get_info()
                    if free < 0.35e9:
                        import gc as _gc
                        _gc.collect()
                        torch.cuda.empty_cache()
            except Exception as _e:  # noqa: BLE001
                log.debug(f"[ARCHITECT_LOCAL] pre-prefill VRAM reclaim skipped: {_e} - this "
                          f"is a rescue for a near-full card, not a precondition; generate() "
                          f"below still runs and a genuine OOM lands in its own handler.")
            # transformers 5.x: apply_chat_template returns a BatchEncoding (dict),
            # not a bare tensor -- enc.shape then raised a *bare* AttributeError
            # (empty message). Ask for the dict explicitly, move each tensor to the
            # model's device, and feed generate() via **enc so input_ids AND
            # attention_mask both go through. Robust across transformers versions.
            enc = self._tokenizer.apply_chat_template(
                messages, add_generation_prompt=True,
                return_tensors="pt", return_dict=True)
            dev = next(self._model.parameters()).device
            ids = enc["input_ids"]
            # Hard-cap the prompt length: attention prefill is ~O(seq^2), so a
            # runaway context (memory dumps can push the architect prompt past 10k
            # tokens) tries to allocate >8GB and OOMs the 4060. Keep the TAIL, where
            # the operative HARD CONSTRAINT + FINAL COMMAND instructions live.
            max_in = int(os.environ.get("ASTRA_ARCHITECT_MAX_INPUT_TOKENS", "2048"))
            if ids.shape[1] > max_in:
                ids = ids[:, -max_in:]
            ids = ids.to(dev)
            input_len = ids.shape[1]
            do_sample = temp is not None and temp > 0
            gen_kwargs = dict(
                max_new_tokens=max_tokens, do_sample=do_sample,
                pad_token_id=(self._tokenizer.pad_token_id or self._tokenizer.eos_token_id))
            if do_sample:
                gen_kwargs["temperature"] = temp
            # Single ungapped sequence (batch=1): omit attention_mask so SDPA takes
            # the memory-efficient causal path, not a seq x seq materialised bias.
            with torch.no_grad():
                out = self._model.generate(input_ids=ids, **gen_kwargs)
            text = self._tokenizer.decode(out[0][input_len:], skip_special_tokens=True)
            # Hand the KV cache back to the DRIVER, not just to torch's pool.
            #
            # There was already an empty_cache above, but only when free VRAM had
            # fallen under 0.35G -- by which point it is a rescue, not hygiene.
            # On this box the architect's weights leave 1.71G of headroom as the
            # normal state (5.74G resident of 8.59G, measured 2026-08-06), and
            # bitsandbytes does its own raw cudaMalloc outside torch's pool: any
            # block torch is merely CACHING is invisible to it. Freeing after
            # every generation is what keeps the driver able to answer, and it
            # costs a few milliseconds against a multi-second generate.
            #
            # This is prevention, not recovery. The live crash was
            # `Error out of memory at line 93 in .../bitsandbytes/csrc/ops.cu`,
            # which fprintf()s and calls exit() from C++ -- there is no Python
            # exception, so the handler below never gets a chance to run.
            del out, ids, enc
            try:
                if torch.cuda.is_available():
                    torch.cuda.empty_cache()
            except Exception as _ec:  # noqa: BLE001
                log.warn(f"[ARCHITECT_LOCAL] post-generate empty_cache failed: {_ec}")
            return text.strip() or None
        except Exception as e:  # noqa: BLE001
            import traceback
            log.warn(f"[ARCHITECT_LOCAL] generate failed ({type(e).__name__}: {e}) — fallback.")
            log.warn(traceback.format_exc())
            err_s = f"{type(e).__name__}: {e}".lower()
            cuda_poison = any(
                k in err_s
                for k in (
                    "out of memory",
                    "cuda error",
                    "cublas",
                    "cudnn",
                    "device-side assert",
                )
            )
            try:
                import gc
                gc.collect()
                import torch
                if getattr(torch, "cuda", None) and torch.cuda.is_available():
                    try:
                        torch.cuda.synchronize()
                    except Exception as _se:  # noqa: BLE001
                        log.debug(f"[ARCHITECT_LOCAL] synchronize after a failed generate "
                                  f"skipped: {_se} - a context already poisoned by the OOM/"
                                  f"CUBLAS fault above commonly refuses it, and the "
                                  f"unload+retry_after branch below is the real recovery.")
                    torch.cuda.empty_cache()
                _log_vram("after_generate_fail")
            except Exception as _ce:  # noqa: BLE001
                log.debug(f"[ARCHITECT_LOCAL] post-failure VRAM cleanup skipped: {_ce} - "
                          f"generate has already failed and we return None to fall back to "
                          f"LM Studio; the cuda_poison branch below still drops the weights.")
            # After CUDA OOM / CUBLAS poison the resident weights are unsafe.
            # Drop them so the next call reloads clean (or fails soft).
            if cuda_poison:
                try:
                    import time as _t
                    log.warn(
                        "[ARCHITECT_LOCAL] CUDA fault — unloading architect for "
                        "clean reload (check: repeng must not share GPU with 7B)."
                    )
                    self.unload()
                    self._available = False
                    # HOTFIX 2026-08-03: poisoned CUDA needs process recycle;
                    # do not hammer reload every 20s (log: offline 40 cycles).
                    self._retry_after = _t.time() + float(
                        os.environ.get("ASTRA_ARCHITECT_RETRY_S", "120")
                    )
                except Exception as _ue:  # noqa: BLE001
                    log.warn(f"[ARCHITECT_LOCAL] post-OOM unload suppressed: {_ue}")
            return None

    def unload(self) -> None:
        """Free the architect model off the GPU so another model (e.g. the local
        vision model during a SEE) can borrow the VRAM on an 8GB card. The next
        call to `available` lazily reloads it. Guarded; never raises."""
        # Drop weights first — even if CUDA is poisoned after a SEE/OOM.
        self._model = None
        self._available = None
        try:
            import gc
            gc.collect()
            import torch
            if getattr(torch, "cuda", None) and torch.cuda.is_available():
                try:
                    torch.cuda.synchronize()
                except Exception as _e:  # noqa: BLE001
                    log.debug(f"[ARCHITECT_LOCAL] synchronize during unload skipped: {_e} - "
                              f"unload also runs on already-poisoned contexts (post-OOM, and "
                              f"before a SEE borrows the card), where it is expected to fail; "
                              f"self._model was dereferenced before this try either way.")
                try:
                    torch.cuda.empty_cache()
                except Exception as _e:  # noqa: BLE001
                    log.debug(f"[ARCHITECT_LOCAL] empty_cache during unload skipped: {_e} - "
                              f"the 7B's blocks stay cached in torch, so the vision model "
                              f"borrowing this GPU may find too little and return None "
                              f"rather than take the process down.")
                try:
                    torch.cuda.ipc_collect()
                except Exception as _e:  # noqa: BLE001
                    log.debug(f"[ARCHITECT_LOCAL] ipc_collect during unload skipped: {_e} - "
                              f"it reclaims cross-process handles this single-process load "
                              f"never makes; the weights are already dereferenced above.")
            log.info("[ARCHITECT_LOCAL] architect unloaded (GPU freed); will reload on next use.")
            _log_vram("after_unload")
        except Exception as e:  # noqa: BLE001
            log.warn(f"[ARCHITECT_LOCAL] unload cleanup suppressed: {e}")


def unload() -> None:
    """Module-level: free the singleton architect off the GPU if it exists."""
    inst = LocalArchitect._instance
    if inst is not None:
        inst.unload()


def generate(messages: List[Dict[str, str]], *, temp: float = 0.7,
             max_tokens: int = 512) -> Optional[str]:
    """Module-level convenience over the singleton. None => caller falls back."""
    try:
        return LocalArchitect.instance().generate(messages, temp=temp, max_tokens=max_tokens)
    except Exception as e:  # noqa: BLE001
        log.warn(f"[ARCHITECT_LOCAL] top-level generate suppressed: {e}")
        return None
