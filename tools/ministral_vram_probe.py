#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Probe Ministral HF load VRAM with vision offload options.

Target: ≥2 GB free on 8.59 GB card after 4-bit language load.
Does not train. Unloads and exits.
"""
from __future__ import annotations

import argparse
import gc
import os
import sys
import time
from pathlib import Path


def _vram():
    try:
        import torch

        if not torch.cuda.is_available():
            return {"free_g": None, "total_g": None, "note": "no cuda"}
        free, total = torch.cuda.mem_get_info()
        return {
            "free_g": round(free / (1024**3), 2),
            "total_g": round(total / (1024**3), 2),
            "alloc_g": round(torch.cuda.memory_allocated() / (1024**3), 2),
            "reserved_g": round(torch.cuda.memory_reserved() / (1024**3), 2),
        }
    except Exception as e:  # noqa: BLE001
        return {"error": str(e)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--model-dir",
        default=os.environ.get(
            "ASTRA_MINISTRAL_HF",
            str(Path(__file__).resolve().parent.parent / "models" / "ministral-3-3b"),
        ),
    )
    ap.add_argument(
        "--mode",
        choices=("naive", "vision_cpu", "language_only"),
        default="vision_cpu",
        help="naive=full 4bit; vision_cpu=pin vision to CPU; language_only=try language_model only",
    )
    args = ap.parse_args()
    model_dir = Path(args.model_dir)
    print(f"[vram] model_dir={model_dir} exists={model_dir.is_dir()}", flush=True)
    print(f"[vram] mode={args.mode} before={_vram()}", flush=True)
    if not model_dir.is_dir():
        print("[vram] FAIL: model dir missing", flush=True)
        return 2

    import torch
    from transformers import AutoProcessor, BitsAndBytesConfig

    bnb = BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_quant_type="nf4",
        bnb_4bit_compute_dtype=torch.float16,
        bnb_4bit_use_double_quant=True,
    )

    t0 = time.time()
    model = None
    try:
        # Prefer Mistral3 class (multimodal wrapper)
        try:
            from transformers import Mistral3ForConditionalGeneration as MCls
        except Exception:
            from transformers import AutoModelForCausalLM as MCls

        if args.mode == "naive":
            model = MCls.from_pretrained(
                str(model_dir),
                quantization_config=bnb,
                device_map={"": 0},
                trust_remote_code=True,
            )
        elif args.mode == "vision_cpu":
            # Load 4-bit with max_memory so overflow goes to CPU; then move vision if present
            model = MCls.from_pretrained(
                str(model_dir),
                quantization_config=bnb,
                device_map="auto",
                max_memory={0: "6GiB", "cpu": "30GiB"},
                trust_remote_code=True,
            )
            # Explicitly pin known vision modules to CPU if present
            for name in (
                "vision_tower",
                "multi_modal_projector",
                "vision_model",
            ):
                mod = getattr(model, name, None)
                if mod is None and hasattr(model, "model"):
                    mod = getattr(model.model, name, None)
                if mod is not None:
                    try:
                        mod.to("cpu")
                        print(f"[vram] moved {name} -> cpu", flush=True)
                    except Exception as e:  # noqa: BLE001
                        print(f"[vram] could not move {name}: {e}", flush=True)
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        else:  # language_only
            # Load full then keep only language if structure allows
            model = MCls.from_pretrained(
                str(model_dir),
                quantization_config=bnb,
                device_map={"": 0},
                trust_remote_code=True,
            )
            lm = getattr(model, "language_model", None)
            if lm is not None:
                print(
                    f"[vram] language_model type={type(lm).__name__}",
                    flush=True,
                )
            for name in ("vision_tower", "multi_modal_projector", "vision_model"):
                if hasattr(model, name) and getattr(model, name) is not None:
                    try:
                        getattr(model, name).to("cpu")
                        print(f"[vram] moved {name} -> cpu", flush=True)
                    except Exception as e:  # noqa: BLE001
                        print(f"[vram] move fail {name}: {e}", flush=True)
            if torch.cuda.is_available():
                torch.cuda.empty_cache()

        after = _vram()
        print(f"[vram] after_load={after} elapsed_s={time.time()-t0:.1f}", flush=True)
        free = after.get("free_g")
        ok = free is not None and free >= 2.0
        print(
            f"[vram] TARGET_2GB={'PASS' if ok else 'FAIL'} free_g={free}",
            flush=True,
        )
        # Print top-level modules for PEFT targeting notes
        names = [n for n, _ in model.named_children()]
        print(f"[vram] top_modules={names}", flush=True)
        return 0 if ok else 1
    except Exception as e:  # noqa: BLE001
        print(f"[vram] LOAD_FAIL {type(e).__name__}: {e}", flush=True)
        print(f"[vram] after_fail={_vram()}", flush=True)
        return 3
    finally:
        try:
            del model
        except Exception:
            # `del model` drops the last reference, so the quantised model's own
            # teardown (accelerate/bitsandbytes hooks) runs here and can raise
            # while CUDA is already unwinding from a failed load. The probe's
            # exit code is settled; gc.collect() below still reclaims it.
            pass
        gc.collect()
        try:
            import torch

            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except Exception:
            # Best-effort VRAM release so after_unload= below reads true. On a
            # broken/absent CUDA context empty_cache raises, and the OS reclaims
            # the memory when this short-lived probe process exits anyway.
            pass
        print(f"[vram] after_unload={_vram()}", flush=True)


if __name__ == "__main__":
    raise SystemExit(main())
