"""node_dream.py — Architect and Dream Cycle nodes."""
from __future__ import annotations
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from astra_comfy.types import (
    ASTRA_CONFIG, LLM_CLIENT, MEMORY_STORE, AFFECT_STATE,
    PROJECT_STATE, ARCHITECT_PLAN, COMMAND_LIST, TOOL_RESULT, ORACLE_MODULE
)


class ASTRAArchitectPlan:
    """
    The Architect — ASTRA's autonomous planning mind.
    Given the current project state, recent history, and active memories,
    the Architect produces the next action plan as a chain of [[COMMANDS]].
    This is the 'dream loop' planning step: no user in the loop.
    """

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "llm_client":    (LLM_CLIENT,),
                "config":        (ASTRA_CONFIG,),
            },
            "optional": {
                "project_state": (PROJECT_STATE,),
                "memory_bundle": ("STRING", {"multiline": True, "default": ""}),
                "affect_state":  (AFFECT_STATE,),
                "tool_results":  (TOOL_RESULT,),
                "reasoner_directive": ("STRING", {"default": ""}),
                "temperature":   ("FLOAT", {"default": 0.2, "min": 0.0, "max": 1.0, "step": 0.05}),
            },
        }

    RETURN_TYPES = (ARCHITECT_PLAN, COMMAND_LIST, "STRING")
    RETURN_NAMES = ("architect_plan", "commands", "plan_text")
    FUNCTION = "plan"
    CATEGORY = "ASTRA/Dream"

    def plan(self, llm_client, config, project_state=None, memory_bundle="",
             affect_state=None, tool_results="", reasoner_directive="", temperature=0.2):

        # Build architect context
        ctx_parts = []
        if project_state:
            title = project_state.get("title", "Unknown")
            step = project_state.get("step", 0)
            goal = project_state.get("goal", "")
            history = project_state.get("history", [])[-5:]
            ctx_parts.append(f"PROJECT: {title} (step {step})\nGOAL: {goal}")
            if history:
                ctx_parts.append("RECENT HISTORY:\n" + "\n".join(str(h) for h in history))

        if memory_bundle:
            ctx_parts.append(memory_bundle)

        if affect_state:
            v = affect_state.get("valence", 0.15)
            c = affect_state.get("curiosity", 0.35)
            ctx_parts.append(f"Mood: valence={v:.2f}, curiosity={c:.2f}")

        if tool_results:
            ctx_parts.append(f"LAST ACTION RESULT:\n{tool_results[:600]}")

        if reasoner_directive:
            ctx_parts.append(f"META DIRECTIVE: {reasoner_directive}")

        context = "\n\n".join(ctx_parts)

        system = (
            "You are ASTRA's Architect — her autonomous planning mind. "
            "Study the project state and decide ONE concrete next action. "
            "Output your reasoning briefly, then end with exactly one command line using [[TAG: arg]] syntax.\n"
            "Available commands: [[RUN: filename.py]] [[READ: filename]] [[WRITE: filename|content]] "
            "[[SCRAWL: query]] [[WORKSPACE]] [[GENERATE_IMAGE: description]] [[DISTILL: topic|summary]]\n"
            "Be decisive. Move the project forward."
        )

        plan_text = llm_client.query(context, system=system, temp=temperature)

        # Parse commands from the plan
        import re
        cmd_re = re.compile(r"\[\[([A-Z_]+)(?::\s*(.*?))?\]\]", re.DOTALL)
        commands = [
            {"tag": m.group(1), "arg": (m.group(2) or "").strip(), "raw": m.group(0)}
            for m in cmd_re.finditer(plan_text)
        ]

        return (plan_text, commands, plan_text)


class ASTRADreamCycle:
    """
    Packages the full dream cycle state for inspection.
    Connect this to ASTRAStateDisplay to see what happened each cycle:
      plan → commands → results → surprise → mood shift

    This node is primarily a visual aggregator — wire all the dream cycle
    outputs into it and use the canvas to see the full cognitive loop.
    """

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {},
            "optional": {
                "architect_plan":    (ARCHITECT_PLAN,),
                "tool_result":       (TOOL_RESULT,),
                "surprise_score":    ("FLOAT", {"forceInput": True, "default": 0.0}),
                "affect_state":      (AFFECT_STATE,),
                "cycle_number":      ("INT", {"default": 1, "min": 1, "max": 9999}),
            },
        }

    RETURN_TYPES = ("STRING", "STRING")
    RETURN_NAMES = ("cycle_summary", "cycle_json")
    FUNCTION = "summarise"
    CATEGORY = "ASTRA/Dream"
    OUTPUT_NODE = True

    def summarise(self, architect_plan="", tool_result="",
                  surprise_score=0.0, affect_state=None, cycle_number=1):
        import json
        mood_str = ""
        if affect_state:
            v = affect_state.get("valence", 0.15)
            a = affect_state.get("arousal", 0.0)
            mood_str = f"valence={v:.2f}, arousal={a:.2f}"

        summary_parts = [
            f"═══ Dream Cycle #{cycle_number} ═══",
            f"Plan:     {(architect_plan or '')[:200]}",
            f"Result:   {(tool_result or '')[:200]}",
            f"Surprise: {surprise_score:.3f}",
            f"Mood:     {mood_str or 'N/A'}",
        ]
        summary = "\n".join(summary_parts)

        cycle_data = {
            "cycle": cycle_number,
            "plan_preview": (architect_plan or "")[:200],
            "result_preview": (tool_result or "")[:200],
            "surprise_score": surprise_score,
            "affect": affect_state or {},
        }

        print(f"\n{summary}\n")
        return {"ui": {"text": [summary]}, "result": (summary, json.dumps(cycle_data, indent=2))}


NODE_CLASS_MAPPINGS = {
    "ASTRAArchitectPlan": ASTRAArchitectPlan,
    "ASTRADreamCycle":    ASTRADreamCycle,
}
