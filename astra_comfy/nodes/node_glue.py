"""
node_glue.py — Connector nodes that bridge the four ASTRA workflow stages.

Without these, the four workflows are islands:
  • ASTRAClaimExtractor    conversation → jurist (extracts the falsifiable claim from a response)
  • ASTRASurpriseMerge     action oracle + dream oracle → single affect update
  • ASTRAHistoryPersist    saves/loads conversation history to disk (bridges run-to-run)
  • ASTRAResultMerge       combines two TOOL_RESULT strings (action + dream) into one memory entry
  • ASTRADreamTrigger      gates the dream cycle — only fires after conversation is complete

These are the synapses that turn four separate circuits into one organism.
"""
from __future__ import annotations
import json, os, sys, re
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from astra_comfy.types import (
    LLM_CLIENT, CONVERSATION_HISTORY,
    TOOL_RESULT, SURPRISE_REPORT,
    CLAIM, VERDICT, ASTRA_CONFIG,
)


# ─── 1. Claim Extractor ───────────────────────────────────────────────────────

class ASTRAClaimExtractor:
    """
    Bridge: Conversation → Jurist.

    Reads ASTRA's response text and uses the LLM to extract the single most
    important falsifiable factual claim — the one most worth putting on trial.
    If the response contains no falsifiable claim, outputs an empty string and
    the Jurist Trial node gracefully no-ops.

    This is what closes the loop: ASTRA speaks, the Jurist scrutinises what
    she said, and the verdict feeds back into memory before the next cycle.
    """

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "llm_client":    (LLM_CLIENT,),
                "response_text": ("STRING", {"forceInput": True}),
            },
            "optional": {
                "min_confidence": ("FLOAT", {
                    "default": 0.3, "min": 0.0, "max": 1.0, "step": 0.05,
                    "tooltip": "Only extract claims the LLM rates as at least this falsifiable."
                }),
            },
        }

    RETURN_TYPES = (CLAIM, "STRING", "BOOLEAN")
    RETURN_NAMES = ("claim", "claim_text", "has_claim")
    FUNCTION = "extract"
    CATEGORY = "ASTRA/Glue"

    def extract(self, llm_client, response_text, min_confidence=0.3):
        if not response_text or len(response_text.strip()) < 20:
            return ("", "", False)

        system = (
            "You are a claim extractor. Read the text and output the single most important "
            "falsifiable factual claim it contains, verbatim or slightly paraphrased. "
            "If there is no falsifiable factual claim, output exactly: NO_CLAIM\n"
            "Output only the claim. Nothing else."
        )
        try:
            claim = llm_client.query(response_text[:600], system=system, temp=0.1).strip()
        except Exception as e:
            return ("", f"[EXTRACTION ERROR: {e}]", False)

        if not claim or claim.upper().startswith("NO_CLAIM") or len(claim) < 10:
            return ("", "(no falsifiable claim found)", False)

        return (claim, claim, True)


# ─── 2. Surprise Merge ────────────────────────────────────────────────────────

class ASTRASurpriseMerge:
    """
    Bridge: Action Oracle + Dream Oracle → single Affect Update.

    The conscious conversation and the autonomous dream cycle each produce their
    own surprise score. This node combines them into one SURPRISE_REPORT and one
    float that the single AffectUpdate node can consume — so the mood reflects
    the total cognitive surprise of the whole cycle, not just one stage.

    merge_mode:
      max    — the most surprising event dominates (most psychologically realistic)
      mean   — average surprise (smoother, less reactive)
      sum    — accumulate (can spike mood strongly on double-surprise cycles)
    """

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "surprise_a": ("FLOAT", {"forceInput": True, "default": 0.0}),
                "surprise_b": ("FLOAT", {"forceInput": True, "default": 0.0}),
            },
            "optional": {
                "signed_a": ("FLOAT", {"forceInput": True, "default": 0.0}),
                "signed_b": ("FLOAT", {"forceInput": True, "default": 0.0}),
                "merge_mode": (["max", "mean", "sum"],),
            },
        }

    RETURN_TYPES = (SURPRISE_REPORT, "FLOAT", "STRING")
    RETURN_NAMES = ("merged_surprise", "surprise_score", "merge_summary")
    FUNCTION = "merge"
    CATEGORY = "ASTRA/Glue"

    def merge(self, surprise_a, surprise_b, signed_a=0.0, signed_b=0.0, merge_mode="max"):
        a, b = float(surprise_a), float(surprise_b)
        sa, sb = float(signed_a), float(signed_b)

        if merge_mode == "max":
            score = max(a, b)
            signed = sa if abs(sa) >= abs(sb) else sb
        elif merge_mode == "mean":
            score = (a + b) / 2.0
            signed = (sa + sb) / 2.0
        else:  # sum
            score = min(1.0, a + b)
            signed = max(-1.0, min(1.0, sa + sb))

        report = {
            "surprise_score": score,
            "signed_surprise": signed,
            "source_a": a,
            "source_b": b,
            "merge_mode": merge_mode,
        }
        summary = (
            f"Merged surprise ({merge_mode}): {score:.3f}  "
            f"[a={a:.3f}, b={b:.3f}]  signed={signed:+.3f}"
        )
        return (report, score, summary)


# ─── 3. History Persist ───────────────────────────────────────────────────────

class ASTRAHistoryPersist:
    """
    Bridge: Run N → Run N+1 for conversation history.

    ComfyUI executes a fresh graph each time you hit Queue Prompt. Without this
    node, conversation history is lost between runs. This node saves the history
    to a JSON file at the end of a run and loads it at the start of the next —
    making ASTRA's conversation continuous across multiple Queue Prompt presses.

    Place one instance at the TOP of the graph (load mode) feeding into
    ContextAssembly, and one at the BOTTOM (save mode) receiving from
    ResponseSynthesis. They both point at the same history_file.
    """

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "history_file": ("STRING", {"default": "astra_workspace/conversation_history.json"}),
                "mode": (["load", "save"],),
            },
            "optional": {
                "history_in":   (CONVERSATION_HISTORY,),
                "max_turns":    ("INT", {"default": 20, "min": 1, "max": 200}),
                "clear_on_load": ("BOOLEAN", {"default": False}),
            },
        }

    RETURN_TYPES = (CONVERSATION_HISTORY, "INT", "STRING")
    RETURN_NAMES = ("history", "turn_count", "status")
    FUNCTION = "run"
    CATEGORY = "ASTRA/Glue"

    def run(self, history_file, mode, history_in=None, max_turns=20, clear_on_load=False):
        os.makedirs(os.path.dirname(os.path.abspath(history_file)) or ".", exist_ok=True)

        if mode == "load":
            if clear_on_load:
                return ([], 0, "History cleared.")
            try:
                with open(history_file, encoding="utf-8") as f:
                    hist = json.load(f)
                hist = hist[-max_turns * 2:]  # keep last N turns
                return (hist, len(hist) // 2, f"Loaded {len(hist)//2} turns from {history_file}")
            except FileNotFoundError:
                return ([], 0, f"No history yet ({history_file})")
            except Exception as e:
                return ([], 0, f"Load error: {e}")

        else:  # save
            hist = list(history_in) if history_in else []
            hist = hist[-max_turns * 2:]
            try:
                with open(history_file, "w", encoding="utf-8") as f:
                    json.dump(hist, f, indent=2, ensure_ascii=False)
                return (hist, len(hist) // 2, f"Saved {len(hist)//2} turns to {history_file}")
            except Exception as e:
                return (hist, len(hist) // 2, f"Save error: {e}")


# ─── 4. Result Merge ─────────────────────────────────────────────────────────

class ASTRAResultMerge:
    """
    Bridge: Conscious action result + Dream action result → single Memory Store.

    After the conversation stage dispatches tools AND the dream stage dispatches
    its own tools, you want one combined record in memory — not two separate entries
    that fragment what happened this cycle. This node concatenates them with a
    clear structural separator and hands the unified string to MemoryStore.
    """

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "result_a": (TOOL_RESULT,),
                "result_b": (TOOL_RESULT,),
            },
            "optional": {
                "label_a": ("STRING", {"default": "CONSCIOUS ACTION"}),
                "label_b": ("STRING", {"default": "DREAM ACTION"}),
                "max_chars_each": ("INT", {"default": 500, "min": 50, "max": 4000}),
            },
        }

    RETURN_TYPES = (TOOL_RESULT, "STRING")
    RETURN_NAMES = ("merged_result", "merged_text")
    FUNCTION = "merge"
    CATEGORY = "ASTRA/Glue"

    def merge(self, result_a, result_b, label_a="CONSCIOUS ACTION",
              label_b="DREAM ACTION", max_chars_each=500):
        a = str(result_a or "")[:max_chars_each]
        b = str(result_b or "")[:max_chars_each]
        combined = f"[{label_a}]\n{a}\n\n[{label_b}]\n{b}"
        return (combined, combined)


# ─── 5. Dream Trigger ────────────────────────────────────────────────────────

class ASTRADreamTrigger:
    """
    Gate: only passes the conversation result into the Dream Cycle if the
    response actually contained action commands (i.e. ASTRA decided to DO
    something, not just talk). If no commands were found, the dream cycle
    gets a neutral signal and can decide independently what to work on.

    command_count > threshold → pass result through to Architect Plan
    command_count ≤ threshold → pass empty string (dream chooses its own agenda)
    """

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "tool_result":    (TOOL_RESULT, {"forceInput": True}),
                "command_count":  ("INT", {"forceInput": True}),
            },
            "optional": {
                "threshold":      ("INT", {"default": 0, "min": 0, "max": 10}),
                "fallback_signal":("STRING", {"default": ""}),
            },
        }

    RETURN_TYPES = (TOOL_RESULT, "BOOLEAN", "STRING")
    RETURN_NAMES = ("dream_signal", "was_active", "status")
    FUNCTION = "gate"
    CATEGORY = "ASTRA/Glue"

    def gate(self, tool_result, command_count, threshold=0, fallback_signal=""):
        active = int(command_count) > threshold
        if active:
            return (tool_result, True, f"Dream seeded with {command_count} action result(s)")
        else:
            signal = fallback_signal or ""
            return (signal, False, "Dream running independently (no conscious actions)")


NODE_CLASS_MAPPINGS = {
    "ASTRAClaimExtractor": ASTRAClaimExtractor,
    "ASTRASurpriseMerge":  ASTRASurpriseMerge,
    "ASTRAHistoryPersist": ASTRAHistoryPersist,
    "ASTRAResultMerge":    ASTRAResultMerge,
    "ASTRADreamTrigger":   ASTRADreamTrigger,
}
