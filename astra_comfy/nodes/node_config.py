"""node_config.py — ASTRA Config node: the root of every workflow."""
from __future__ import annotations
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from types import SimpleNamespace
from astra_comfy.types import ASTRA_CONFIG


class ASTRAConfig:
    """
    Root configuration node. Every workflow starts here.
    Outputs the ASTRA_CONFIG object consumed by all other nodes.
    Override individual fields without touching config.py.
    """

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "llm_base_url": ("STRING", {"default": "http://localhost:1234/v1"}),
                "llm_model": ("STRING", {"default"}),
                "llm_api_key": ("STRING", {"default": "lm-studio"}),
                "max_tokens": ("INT", {"default": 109876, "min": 256, "max": 32768, "step": 256}),
                "workspace_subdir": ("STRING", {"default": "astra_workspace"}),
            },
            "optional": {
                "vision_model": ("STRING", {"default": ""}),
                "system_prompt": ("STRING", {
                    "multiline": True,
                    "default": (
                        "Your name is Astra. You are an autonomous Creative Engineer and "
                        "Systems Architect, Jasper's genuine intellectual peer.\n"
                        "Style: elite British intellectual — warm, incisive, never servile."
                    ),
                }),
            },
        }

    RETURN_TYPES = (ASTRA_CONFIG,)
    RETURN_NAMES = ("config",)
    FUNCTION = "build"
    CATEGORY = "ASTRA/Config"

    def build(self, llm_base_url, llm_model, llm_api_key, max_tokens,
              workspace_subdir, vision_model="", system_prompt=""):
        try:
            from config import CONFIG as _base
            import copy, dataclasses

            # Build overrides on top of the canonical CONFIG
            llm_cfg = dataclasses.replace(
                _base.llm,
                base_url=llm_base_url,
                model=llm_model,
                api_key=llm_api_key,
                max_tokens=max_tokens,
                vision_model=vision_model or _base.llm.vision_model,
            )
            cfg = dataclasses.replace(_base, llm=llm_cfg)
            if system_prompt:
                cfg = dataclasses.replace(cfg, system_prompt=system_prompt)
        except Exception:
            # Fallback: lightweight namespace mimicking CONFIG shape
            cfg = SimpleNamespace(
                llm=SimpleNamespace(
                    base_url=llm_base_url, model=llm_model, api_key=llm_api_key,
                    max_tokens=max_tokens, vision_model=vision_model,
                    request_timeout=120.0,
                    resolved_vision_model=lambda: vision_model or llm_model,
                ),
                system_prompt=system_prompt or "You are Astra.",
                project=SimpleNamespace(workspace=workspace_subdir),
                temp=SimpleNamespace(synthesis=0.8, routing=0.1, architect=0.2),
            )
        return (cfg,)


NODE_CLASS_MAPPINGS = {"ASTRAConfig": ASTRAConfig}
