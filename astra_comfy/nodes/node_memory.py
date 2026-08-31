"""node_memory.py — Vessel (ChromaDB) memory nodes: store, retrieve, init."""
from __future__ import annotations
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from astra_comfy.types import ASTRA_CONFIG, MEMORY_STORE, MEMORY_BUNDLE, LLM_CLIENT

_VESSEL_CACHE: dict = {}


class ASTRAVesselInit:
    """
    Open the Vessel (ChromaDB memory store).
    Wire once; pass the MEMORY_STORE handle to Store and Retrieve nodes.
    All of ASTRA's episodic memory lives here.
    """

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {"config": (ASTRA_CONFIG,)},
            "optional": {
                "collection_name": ("STRING", {"default": "thought_ledger"}),
                "force_reinit": ("BOOLEAN", {"default": False}),
            },
        }

    RETURN_TYPES = (MEMORY_STORE,)
    RETURN_NAMES = ("vessel",)
    FUNCTION = "init"
    CATEGORY = "ASTRA/Memory"

    def init(self, config, collection_name="thought_ledger", force_reinit=False):
        key = getattr(config.memory if hasattr(config, "memory") else config, "chroma_path",
                      "astra_memories") + collection_name
        if force_reinit and key in _VESSEL_CACHE:
            del _VESSEL_CACHE[key]
        if key not in _VESSEL_CACHE:
            try:
                from vessel import Vessel
                v = Vessel(cfg=config)
                _VESSEL_CACHE[key] = v
            except Exception as e:
                # Lightweight in-memory fallback for when ChromaDB isn't installed
                from types import SimpleNamespace
                _store: list = []
                def _remember(text, tags=None, salience=1.0):
                    _store.append({"text": text, "tags": tags or [], "salience": salience})
                    return text
                def _recall(query, n=5):
                    # Simple keyword match fallback
                    q = query.lower().split()
                    scored = [(sum(w in t["text"].lower() for w in q), t) for t in _store]
                    scored.sort(key=lambda x: -x[0])
                    return [t["text"] for _, t in scored[:n]]
                ns = SimpleNamespace(remember=_remember, recall=_recall, _store=_store)
                ns.store = _remember  # alias
                _VESSEL_CACHE[key] = ns
        return (_VESSEL_CACHE[key],)


class ASTRAMemoryStore:
    """
    Store a thought, observation, or fact into long-term memory.
    Salience controls how strongly this memory is weighted in future retrieval.
    High salience = surprising or important; low = routine.
    """

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "vessel": (MEMORY_STORE,),
                "text": ("STRING", {"multiline": True, "forceInput": True}),
            },
            "optional": {
                "salience": ("FLOAT", {"default": 1.0, "min": 0.05, "max": 3.0, "step": 0.05}),
                "tags": ("STRING", {"default": ""}),
            },
        }

    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("stored_text",)
    FUNCTION = "store"
    CATEGORY = "ASTRA/Memory"

    def store(self, vessel, text, salience=1.0, tags=""):
        tag_list = [t.strip() for t in tags.split(",") if t.strip()] if tags else []
        try:
            if hasattr(vessel, "remember"):
                vessel.remember(text, tags=tag_list, salience=salience)
            elif hasattr(vessel, "store"):
                vessel.store(text, tags=tag_list)
        except Exception as e:
            return (f"[MEMORY STORE ERROR: {e}] {text}",)
        return (text,)


class ASTRAMemoryRetrieve:
    """
    Retrieve relevant memories for a given query.
    Returns a MEMORY_BUNDLE — a formatted string ready to inject into a prompt.
    The 'n' most relevant memories are returned, ranked by semantic similarity.
    """

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "vessel": (MEMORY_STORE,),
                "query": ("STRING", {"multiline": False, "forceInput": True}),
            },
            "optional": {
                "n_results": ("INT", {"default": 5, "min": 1, "max": 20}),
                "min_salience": ("FLOAT", {"default": 0.05, "min": 0.0, "max": 3.0, "step": 0.05}),
                "prefix": ("STRING", {"default": "RELEVANT MEMORIES:"}),
            },
        }

    RETURN_TYPES = (MEMORY_BUNDLE, "STRING")
    RETURN_NAMES = ("memory_bundle", "raw_memories")
    FUNCTION = "retrieve"
    CATEGORY = "ASTRA/Memory"

    def retrieve(self, vessel, query, n_results=5, min_salience=0.05, prefix="RELEVANT MEMORIES:"):
        try:
            if hasattr(vessel, "recall"):
                results = vessel.recall(query, n=n_results)
            elif hasattr(vessel, "retrieve"):
                results = vessel.retrieve(query, n=n_results)
            else:
                results = []
        except Exception as e:
            results = [f"[RETRIEVAL ERROR: {e}]"]

        if not results:
            bundle = f"{prefix}\n(no relevant memories found)"
        else:
            formatted = "\n".join(f"  • {r}" for r in results)
            bundle = f"{prefix}\n{formatted}"

        raw = "\n".join(str(r) for r in results)
        return (bundle, raw)


NODE_CLASS_MAPPINGS = {
    "ASTRAVesselInit":     ASTRAVesselInit,
    "ASTRAMemoryStore":    ASTRAMemoryStore,
    "ASTRAMemoryRetrieve": ASTRAMemoryRetrieve,
}
