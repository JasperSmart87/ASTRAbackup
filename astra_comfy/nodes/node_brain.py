"""node_brain.py — Brain nodes: context assembly, response synthesis, command parsing."""
from __future__ import annotations
import os, re, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from astra_comfy.types import (
    ASTRA_CONFIG, LLM_CLIENT, MEMORY_BUNDLE, AFFECT_STATE, PERSONA_STATE,
    USER_MESSAGE, COGNITIVE_CONTEXT, CONVERSATION_HISTORY, COMMAND_LIST
)


class ASTRAContextAssembly:
    """
    Assemble the full cognitive context that the LLM will reason over.
    Combines: user message + retrieved memories + persona traits + mood state
    + conversation history + any special directives.

    This is the 'Perception' phase of Brain — gathering all signals before thought.
    The COGNITIVE_CONTEXT output is the single prompt string passed to LLMQuery.
    """

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "user_message": (USER_MESSAGE,),
                "config":       (ASTRA_CONFIG,),
            },
            "optional": {
                "memory_bundle":    (MEMORY_BUNDLE,),
                "affect_state":     (AFFECT_STATE,),
                "persona_state":    (PERSONA_STATE,),
                "history":          (CONVERSATION_HISTORY,),
                "extra_context":    ("STRING", {"multiline": True, "default": ""}),
                "tool_results":     ("STRING", {"multiline": True, "default": ""}),
            },
        }

    RETURN_TYPES = (COGNITIVE_CONTEXT, "STRING")
    RETURN_NAMES = ("cognitive_context", "system_prompt")
    FUNCTION = "assemble"
    CATEGORY = "ASTRA/Brain"

    def assemble(self, user_message, config, memory_bundle=None, affect_state=None,
                 persona_state=None, history=None, extra_context="", tool_results=""):

        parts = []

        # Memory
        if memory_bundle:
            parts.append(memory_bundle)

        # Affect / mood
        if affect_state:
            v = affect_state.get("valence", 0.15)
            a = affect_state.get("arousal", 0.0)
            c = affect_state.get("curiosity", 0.35)
            mood = ("buoyant" if v > 0.3 else "melancholic" if v < -0.2 else "calm")
            parts.append(f"ASTRA's current mood: {mood} (v={v:.2f}, a={a:.2f}, c={c:.2f})")

        # Persona traits
        if persona_state:
            top = sorted(persona_state.items(), key=lambda x: -x[1])[:5]
            parts.append("Active traits: " + ", ".join(k for k, _ in top))

        # Tool results from previous cycle
        if tool_results:
            parts.append(f"TOOL RESULTS FROM PREVIOUS ACTION:\n{tool_results}")

        # Extra context (reasoner directives, oracle reports, etc.)
        if extra_context:
            parts.append(extra_context)

        # Build final context string
        context_block = "\n\n".join(parts)
        if context_block:
            full_prompt = f"{context_block}\n\n---\nUSER: {user_message}"
        else:
            full_prompt = user_message

        system = getattr(config, "system_prompt",
                         "You are Astra, an autonomous AI agent. Reason carefully.")

        return (full_prompt, system)


class ASTRAResponseSynthesis:
    """
    Generate ASTRA's response. Takes the assembled cognitive context and
    produces a reply modulated by her current mood (affect raises temperature).
    Outputs both the raw response text and the updated conversation history.
    """

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "llm_client":       (LLM_CLIENT,),
                "cognitive_context":(COGNITIVE_CONTEXT,),
                "system_prompt":    ("STRING", {"multiline": True, "forceInput": True}),
            },
            "optional": {
                "affect_state": (AFFECT_STATE,),
                "history":      (CONVERSATION_HISTORY,),
                "base_temp":    ("FLOAT", {"default": 0.8, "min": 0.1, "max": 1.5, "step": 0.05}),
            },
        }

    RETURN_TYPES = ("STRING", CONVERSATION_HISTORY)
    RETURN_NAMES = ("response", "updated_history")
    FUNCTION = "synthesise"
    CATEGORY = "ASTRA/Brain"

    def synthesise(self, llm_client, cognitive_context, system_prompt,
                   affect_state=None, history=None, base_temp=0.8):

        # Mood-modulated temperature
        temp = base_temp
        if affect_state:
            a = affect_state.get("arousal", 0.0)
            c = affect_state.get("curiosity", 0.35)
            temp = min(1.2, max(0.4, base_temp + a * 0.15 + c * 0.1))

        hist = list(history) if history else []
        try:
            response = llm_client.query(
                cognitive_context,
                system=system_prompt,
                temp=temp,
                history=hist if hist else None,
            )
        except Exception as e:
            cfg = getattr(llm_client, "cfg", None)
            url = getattr(getattr(cfg, "llm", None), "base_url", "unknown URL")
            model = getattr(getattr(cfg, "llm", None), "model", "unknown model")
            response = (
                f"[ASTRA LLM ERROR]\n"
                f"ResponseSynthesis could not reach the LLM.\n\n"
                f"URL:   {url}\n"
                f"Model: {model}\n\n"
                f"Error: {e}\n\n"
                f"Check: Is your LLM server running and is the model loaded?"
            )
            print(f"[ASTRA] ResponseSynthesis failed: {e}")
        updated = hist + [
            {"role": "user", "content": cognitive_context},
            {"role": "assistant", "content": response},
        ]
        return (response, updated)


class ASTRACommandParser:
    """
    Extract [[TAG: arg]] commands from ASTRA's response text.
    These are the action tokens that drive the Artificer / tool dispatch layer.
    Outputs a COMMAND_LIST (list of {tag, arg} dicts) and the clean response
    with command tokens stripped out for display.
    """

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "response_text": ("STRING", {"forceInput": True}),
            },
            "optional": {
                "strip_commands_from_display": ("BOOLEAN", {"default": True}),
            },
        }

    RETURN_TYPES = (COMMAND_LIST, "STRING", "INT")
    RETURN_NAMES = ("commands", "clean_response", "command_count")
    FUNCTION = "parse"
    CATEGORY = "ASTRA/Brain"

    _CMD_RE = re.compile(r"\[\[([A-Z_]+)(?::\s*(.*?))?\]\]", re.DOTALL)

    def parse(self, response_text, strip_commands_from_display=True):
        commands = []
        for m in self._CMD_RE.finditer(response_text):
            tag = m.group(1).strip()
            arg = (m.group(2) or "").strip()
            commands.append({"tag": tag, "arg": arg, "raw": m.group(0)})

        clean = self._CMD_RE.sub("", response_text).strip() if strip_commands_from_display else response_text
        # Collapse multiple blank lines
        clean = re.sub(r"\n{3,}", "\n\n", clean)

        return (commands, clean, len(commands))


NODE_CLASS_MAPPINGS = {
    "ASTRAContextAssembly":   ASTRAContextAssembly,
    "ASTRAResponseSynthesis": ASTRAResponseSynthesis,
    "ASTRACommandParser":     ASTRACommandParser,
}
