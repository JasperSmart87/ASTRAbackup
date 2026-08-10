"""node_artificer.py — Artificer init and tool dispatch nodes."""
from __future__ import annotations
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from astra_comfy.types import (
    ASTRA_CONFIG, LLM_CLIENT, MEMORY_STORE,
    ARTIFICER_MODULE, COMMAND_LIST, TOOL_RESULT
)

_ART_CACHE: dict = {}


class ASTRAArtificerInit:
    """
    Initialise the Artificer — ASTRA's hands: file ops, code execution, web search, vision.
    Wire once; pass the ARTIFICER_MODULE to ToolDispatch nodes.
    """

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "llm_client": (LLM_CLIENT,),
                "config":     (ASTRA_CONFIG,),
            },
            "optional": {
                "vessel": (MEMORY_STORE,),
            },
        }

    RETURN_TYPES = (ARTIFICER_MODULE,)
    RETURN_NAMES = ("artificer",)
    FUNCTION = "init"
    CATEGORY = "ASTRA/Action"

    def init(self, llm_client, config, vessel=None):
        key = id(llm_client)
        if key not in _ART_CACHE:
            try:
                from artificer import Artificer
                from state import State
                st = State(cfg=config)
                art = Artificer(llm=llm_client, vessel=vessel, state=st, cfg=config)
                _ART_CACHE[key] = art
            except Exception as e:
                # Lightweight stub
                from types import SimpleNamespace
                def _web_search(q, limit=3):
                    try:
                        from ddgs import DDGS
                        results = list(DDGS().text(q, max_results=limit))
                        return "\n".join(f"{r['title']}: {r['body']}" for r in results)
                    except Exception as ex:
                        return f"[WEB SEARCH UNAVAILABLE: {ex}]"
                def _read(fname):
                    try:
                        with open(fname, encoding="utf-8") as f:
                            return f.read()
                    except Exception as ex:
                        return f"[READ ERROR: {ex}]"
                def _write(fname, content):
                    try:
                        with open(fname, "w", encoding="utf-8") as f:
                            f.write(content)
                        return f"Written: {fname}"
                    except Exception as ex:
                        return f"[WRITE ERROR: {ex}]"
                ns = SimpleNamespace(
                    web_search=_web_search,
                    read_document=_read,
                    write_document=_write,
                    list_workspace=lambda: "[workspace listing unavailable in stub mode]",
                    execute_python=lambda code: "[execute_python unavailable in stub mode]",
                    check_vitals=lambda: "Vitals: stub mode",
                )
                _ART_CACHE[key] = ns
        return (_ART_CACHE[key],)


class ASTRAToolDispatch:
    """
    Execute tool commands from the COMMAND_LIST produced by ASTRACommandParser.
    Each [[TAG: arg]] command is dispatched to the Artificer.
    Outputs a TOOL_RESULT string (all results concatenated) ready to feed back
    into the next cycle's ContextAssembly node — closing the act → perceive loop.
    """

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "artificer": (ARTIFICER_MODULE,),
                "commands":  (COMMAND_LIST,),
            },
            "optional": {
                "llm_client": (LLM_CLIENT,),
                "max_commands": ("INT", {"default": 5, "min": 1, "max": 20}),
            },
        }

    RETURN_TYPES = (TOOL_RESULT, "STRING", "INT")
    RETURN_NAMES = ("tool_result", "result_text", "commands_executed")
    FUNCTION = "dispatch"
    CATEGORY = "ASTRA/Action"

    _DISPATCH = {
        "SCRAWL":    lambda a, arg: a.web_search(arg),
        "READ":      lambda a, arg: a.read_document(arg),
        "WRITE":     lambda a, arg: "[WRITE needs file|content format]",
        "WORKSPACE": lambda a, arg: a.list_workspace(),
        "TIME":      lambda a, arg: a.check_vitals(),
        "LOOK":      lambda a, arg: a.look_at_room(mode="LOOK") if hasattr(a, "look_at_room") else "[LOOK unavailable]",
        "SEE":       lambda a, arg: a.look_at_room(mode="SEE") if hasattr(a, "look_at_room") else "[SEE unavailable]",
        "RUN":       lambda a, arg: a.execute_python(arg) if hasattr(a, "execute_python") else "[RUN unavailable]",
        "GENERATE_IMAGE": lambda a, arg: a.generate_image(arg) if hasattr(a, "generate_image") else "[GENERATE_IMAGE unavailable]",
    }

    def dispatch(self, artificer, commands, llm_client=None, max_commands=5):
        if not commands:
            return ("", "(no commands to execute)", 0)

        results = []
        executed = 0
        for cmd in commands[:max_commands]:
            tag = cmd.get("tag", "").upper()
            arg = cmd.get("arg", "")
            handler = self._DISPATCH.get(tag)
            if handler:
                try:
                    result = handler(artificer, arg)
                    results.append(f"[{tag}: {arg[:60]}]\n{result}")
                    executed += 1
                except Exception as e:
                    results.append(f"[{tag}: {arg[:60]}]\nERROR: {e}")
            else:
                results.append(f"[{tag}] Unknown command — no handler registered.")

        combined = "\n\n".join(results)
        return (combined, combined, executed)


NODE_CLASS_MAPPINGS = {
    "ASTRAArtificerInit": ASTRAArtificerInit,
    "ASTRAToolDispatch":  ASTRAToolDispatch,
}
