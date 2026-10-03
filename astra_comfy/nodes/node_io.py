"""node_io.py — User I/O, text display, and state visualiser nodes."""
from __future__ import annotations
import json
from astra_comfy.types import USER_MESSAGE, AFFECT_STATE, CONVERSATION_HISTORY


class ASTRAUserInput:
    """Entry point for user messages into the cognitive pipeline."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "message": ("STRING", {"multiline": True, "default": "Hello Astra."}),
            },
            "optional": {
                "prepend_tag": ("STRING", {"default": ""}),
            },
        }

    RETURN_TYPES = (USER_MESSAGE,)
    RETURN_NAMES = ("user_message",)
    FUNCTION = "emit"
    CATEGORY = "ASTRA/IO"

    def emit(self, message, prepend_tag=""):
        text = f"[{prepend_tag}] {message}" if prepend_tag else message
        return (text,)


class ASTRATextDisplay:
    """
    Display node — renders a string result in the ComfyUI canvas.
    Wire to any STRING output (LLM response, tool result, verdict, etc.)
    """

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {"text": ("STRING", {"forceInput": True})},
            "optional": {"label": ("STRING", {"default": "Output"})},
        }

    # Return the text as a STRING so ComfyUI 0.24 renders it in the node preview
    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("text",)
    FUNCTION = "display"
    CATEGORY = "ASTRA/IO"
    OUTPUT_NODE = True

    def display(self, text, label="Output"):
        out = f"[{label}]\n{text}"
        print(f"\n{'─'*60}\n{out}\n{'─'*60}")
        return {"ui": {"text": [str(text)]}, "result": (text,)}


class ASTRAStateDisplay:
    """
    Multi-field state inspector. Wire to AFFECT_STATE or CONVERSATION_HISTORY
    to see live values on the canvas. Uses ComfyUI's ui dict for display.
    """

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {},
            "optional": {
                "affect_state": (AFFECT_STATE,),
                "history":      (CONVERSATION_HISTORY,),
                "json_blob":    ("STRING", {"forceInput": True}),
                "label":        ("STRING", {"default": "State"}),
            },
        }

    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("summary",)
    FUNCTION = "display"
    CATEGORY = "ASTRA/IO"
    OUTPUT_NODE = True

    def display(self, affect_state=None, history=None, json_blob="", label="State"):
        parts = []
        if affect_state:
            v = affect_state.get("valence", 0.0)
            a = affect_state.get("arousal", 0.0)
            c = affect_state.get("curiosity", 0.35)
            mood = "buoyant" if v > 0.3 else ("melancholic" if v < -0.2 else "neutral")
            parts.append(
                f"Affect: valence={v:.2f}  arousal={a:.2f}  curiosity={c:.2f}  → {mood}"
            )
        if history:
            turns = len(history) // 2
            last = history[-1]["content"][:120] if history else ""
            parts.append(f"History: {turns} turns | last: {last}…")
        if json_blob:
            try:
                parsed = json.loads(json_blob)
                parts.append(json.dumps(parsed, indent=2)[:400])
            except Exception:
                parts.append(json_blob[:400])
        summary = "\n".join(parts) if parts else "(no state connected)"
        return {"ui": {"text": [f"[{label}]\n{summary}"]}, "result": (summary,)}


NODE_CLASS_MAPPINGS = {
    "ASTRAUserInput":   ASTRAUserInput,
    "ASTRATextDisplay": ASTRATextDisplay,
    "ASTRAStateDisplay": ASTRAStateDisplay,
}
