"""
astra_comfy/__init__.py — ComfyUI custom node pack for ASTRA v3-Ω.

Loads all node modules by absolute path so this pack works regardless of
how ComfyUI's import machinery loads it (avoids relative-import failures).
"""

from __future__ import annotations
import os, sys, importlib.util

# ── Paths ──────────────────────────────────────────────────────────────────────
_PACK_DIR   = os.path.dirname(os.path.abspath(__file__))
_NODES_DIR  = os.path.join(_PACK_DIR, "nodes")
_ASTRA_ROOT = os.path.dirname(_PACK_DIR)

# Add csm/ to sys.path so node files can import brain.py, affect.py, etc.
if _ASTRA_ROOT not in sys.path:
    sys.path.insert(0, _ASTRA_ROOT)

# Ensure this module is registered as a package (some ComfyUI loaders skip this)
_self = sys.modules.get(__name__)
if _self is not None and not hasattr(_self, "__path__"):
    _self.__path__ = [_PACK_DIR]

# ── Pre-load helper ─────────────────────────────────────────────────────────────
def _load(dotted_name: str, file_path: str):
    """Load a module by absolute path and register it in sys.modules."""
    if dotted_name in sys.modules:
        return sys.modules[dotted_name]
    spec = importlib.util.spec_from_file_location(dotted_name, file_path)
    mod  = importlib.util.module_from_spec(spec)
    sys.modules[dotted_name] = mod
    spec.loader.exec_module(mod)
    return mod

# Pre-load types.py so node files can do `from astra_comfy.types import …`
_load("astra_comfy.types", os.path.join(_PACK_DIR, "types.py"))

# ── Load node modules ───────────────────────────────────────────────────────────
_NODE_FILES = [
    "node_config",
    "node_llm",
    "node_memory",
    "node_affect",
    "node_persona",
    "node_oracle",
    "node_brain",
    "node_artificer",
    "node_dream",
    "node_jurist",
    "node_reasoner",
    "node_loom",
    "node_io",
    "node_glue",
]

NODE_CLASS_MAPPINGS: dict = {}

for _nf in _NODE_FILES:
    try:
        _mod = _load(
            f"astra_comfy.nodes.{_nf}",
            os.path.join(_NODES_DIR, f"{_nf}.py"),
        )
        _mappings = getattr(_mod, "NODE_CLASS_MAPPINGS", {})
        NODE_CLASS_MAPPINGS.update(_mappings)
        print(f"[ASTRA] ✓ {_nf}  ({len(_mappings)} nodes)")
    except Exception as _e:
        print(f"[ASTRA] ✗ {_nf}: {_e}")

print(f"[ASTRA] Registered {len(NODE_CLASS_MAPPINGS)} nodes total.")

# ── Display names ───────────────────────────────────────────────────────────────
NODE_DISPLAY_NAME_MAPPINGS: dict = {
    # Config
    "ASTRAConfig":              "⚙ ASTRA Config",
    # LLM
    "ASTRALLMClient":           "🧠 LLM Client",
    "ASTRALLMQuery":            "💬 LLM Query",
    # Memory
    "ASTRAVesselInit":          "🗄 Vessel (Memory Store)",
    "ASTRAMemoryStore":         "📥 Memory Store",
    "ASTRAMemoryRetrieve":      "📤 Memory Retrieve",
    # Affect
    "ASTRAAffectLoad":          "😶 Affect Load",
    "ASTRAAffectUpdate":        "💥 Affect Update",
    "ASTRAAffectDisplay":       "📊 Affect Display",
    # Persona
    "ASTRAPersonaLoad":         "🎭 Persona Load",
    # Oracle
    "ASTRAOracleInit":          "🔮 Oracle Init",
    "ASTRAOraclePredict":       "🎯 Oracle Predict",
    "ASTRAOracleReconcile":     "⚖ Oracle Reconcile",
    # Brain
    "ASTRAContextAssembly":     "🧩 Context Assembly",
    "ASTRAResponseSynthesis":   "✨ Response Synthesis",
    "ASTRACommandParser":       "🔍 Command Parser",
    # Artificer
    "ASTRAArtificerInit":       "🔧 Artificer Init",
    "ASTRAToolDispatch":        "⚡ Tool Dispatch",
    # Dream
    "ASTRAArchitectPlan":       "📐 Architect Plan",
    "ASTRADreamCycle":          "🌙 Dream Cycle",
    # Jurist
    "ASTRAJuristTrial":         "⚖ Jurist Trial",
    # Reasoner
    "ASTRAReasonerDirective":   "🧭 Reasoner Directive",
    # Loom
    "ASTRALoomWeave":           "🕸 Loom Weave",
    # IO
    "ASTRAUserInput":           "💬 User Input",
    "ASTRATextDisplay":         "📺 Text Display",
    "ASTRAStateDisplay":        "📋 State Display",
    # Glue
    "ASTRAClaimExtractor":      "🔗 Claim Extractor",
    "ASTRASurpriseMerge":       "🔀 Surprise Merge",
    "ASTRAHistoryPersist":      "💾 History Persist",
    "ASTRAResultMerge":         "🔀 Result Merge",
    "ASTRADreamTrigger":        "🌙 Dream Trigger",
}

__all__ = ["NODE_CLASS_MAPPINGS", "NODE_DISPLAY_NAME_MAPPINGS"]
