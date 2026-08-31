"""node_persona.py — Persona (trait system) node."""
from __future__ import annotations
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from astra_comfy.types import ASTRA_CONFIG, PERSONA_STATE, PERSONA_MODULE

_PERSONA_CACHE: dict = {}


class ASTRAPersonaLoad:
    """
    Load ASTRA's personality trait system.
    Outputs both a PERSONA_MODULE (live object) and a PERSONA_STATE snapshot
    (dict of active trait names → scores) for prompt injection.
    """

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {"config": (ASTRA_CONFIG,)},
            "optional": {
                "top_n_traits": ("INT", {"default": 6, "min": 1, "max": 20}),
            },
        }

    RETURN_TYPES = (PERSONA_MODULE, PERSONA_STATE, "STRING")
    RETURN_NAMES = ("persona_module", "persona_state", "traits_text")
    FUNCTION = "load"
    CATEGORY = "ASTRA/Persona"

    def load(self, config, top_n_traits=6):
        cfg_key = id(config)
        if cfg_key not in _PERSONA_CACHE:
            try:
                from persona import Persona
                _PERSONA_CACHE[cfg_key] = Persona(cfg=config)
            except Exception:
                import json
                from types import SimpleNamespace
                traits_path = getattr(getattr(config, "persona", None), "traits_path", "traits.json")
                try:
                    with open(traits_path) as f:
                        raw = json.load(f)
                except Exception:
                    raw = {}
                ns = SimpleNamespace(
                    _traits=raw,
                    get_active_traits=lambda n=10: list(raw.items())[:n],
                )
                _PERSONA_CACHE[cfg_key] = ns

        persona = _PERSONA_CACHE[cfg_key]
        try:
            active = persona.get_active_traits(top_n_traits)
            state = {k: v for k, v in active}
            traits_text = "ASTRA's active traits: " + ", ".join(
                f"{k} ({v})" for k, v in sorted(state.items(), key=lambda x: -x[1])
            )
        except Exception:
            state = {}
            traits_text = "(traits unavailable)"

        return (persona, state, traits_text)


NODE_CLASS_MAPPINGS = {"ASTRAPersonaLoad": ASTRAPersonaLoad}
