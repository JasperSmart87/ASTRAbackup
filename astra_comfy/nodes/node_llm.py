"""node_llm.py — LLM Client and Query nodes: the neural interface."""
from __future__ import annotations
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from astra_comfy.types import ASTRA_CONFIG, LLM_CLIENT, CONVERSATION_HISTORY

# Module-level cache so the expensive OpenAI client is built once
_CLIENT_CACHE: dict = {}


class ASTRALLMClient:
    """
    Initialise the shared LLM client from config.
    Wire this once and pass it to every node that needs LLM access —
    there is exactly one connection to the inference server.
    """

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"config": (ASTRA_CONFIG,)}}

    RETURN_TYPES = (LLM_CLIENT,)
    RETURN_NAMES = ("llm_client",)
    FUNCTION = "init"
    CATEGORY = "ASTRA/Core"

    def init(self, config):
        key = (config.llm.base_url, config.llm.model)
        if key not in _CLIENT_CACHE:
            try:
                from llm import LLMClient
                _CLIENT_CACHE[key] = LLMClient(cfg=config)
            except Exception:
                # Pure stdlib fallback — no openai package required
                import json, urllib.request, urllib.error
                from types import SimpleNamespace

                base_url = config.llm.base_url.rstrip("/")
                api_key  = config.llm.api_key
                model    = config.llm.model
                max_tok  = config.llm.max_tokens
                sys_prompt = getattr(config, "system_prompt", "You are Astra.")
                timeout  = int(getattr(getattr(config, "llm", None), "request_timeout", 120))

                def _query(prompt, system=None, temp=0.7, history=None, max_tokens=None):
                    msgs = [{"role": "system", "content": system or sys_prompt}]
                    if history:
                        msgs.extend(history)
                    msgs.append({"role": "user", "content": prompt})

                    payload = json.dumps({
                        "model": model,
                        "messages": msgs,
                        "temperature": temp,
                        "max_tokens": max_tokens or max_tok,
                    }).encode()

                    req = urllib.request.Request(
                        f"{base_url}/chat/completions",
                        data=payload,
                        headers={
                            "Content-Type":  "application/json",
                            "Authorization": f"Bearer {api_key}",
                        },
                        method="POST",
                    )
                    try:
                        with urllib.request.urlopen(req, timeout=timeout) as resp:
                            data = json.loads(resp.read())
                        return data["choices"][0]["message"]["content"] or ""
                    except urllib.error.URLError as e:
                        raise ConnectionError(
                            f"Cannot reach LLM at {base_url} — is the server running?\n"
                            f"Detail: {e}"
                        ) from e

                ns = SimpleNamespace(query=_query, cfg=config)
                ns.vision = lambda prompt, b64: "Vision unavailable in stdlib shim mode."
                _CLIENT_CACHE[key] = ns
        return (_CLIENT_CACHE[key],)


class ASTRALLMQuery:
    """
    Single LLM inference call.
    The core atom of the cognitive loop — every thought is one of these.
    Pass history to maintain multi-turn context.
    """

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "llm_client": (LLM_CLIENT,),
                "prompt": ("STRING", {"multiline": True, "default": ""}),
                "temperature": ("FLOAT", {"default": 0.7, "min": 0.0, "max": 2.0, "step": 0.05}),
            },
            "optional": {
                "system_prompt": ("STRING", {"multiline": True, "default": ""}),
                "history": (CONVERSATION_HISTORY,),
                "max_tokens": ("INT", {"default": 0, "min": 0, "max": 32768}),
            },
        }

    RETURN_TYPES = ("STRING", CONVERSATION_HISTORY)
    RETURN_NAMES = ("response", "updated_history")
    FUNCTION = "query"
    CATEGORY = "ASTRA/Core"

    def query(self, llm_client, prompt, temperature,
              system_prompt="", history=None, max_tokens=0):
        hist = list(history) if history else []
        try:
            response = llm_client.query(
                prompt,
                system=system_prompt or None,
                temp=temperature,
                history=hist if hist else None,
                max_tokens=max_tokens or None,
            )
        except Exception as e:
            cfg = getattr(llm_client, "cfg", None)
            url = getattr(getattr(cfg, "llm", None), "base_url", "unknown URL")
            model = getattr(getattr(cfg, "llm", None), "model", "unknown model")
            response = (
                f"[ASTRA LLM ERROR]\n"
                f"Could not reach the LLM server.\n\n"
                f"URL:   {url}\n"
                f"Model: {model}\n\n"
                f"Error: {e}\n\n"
                f"Check:\n"
                f"  • Is your LLM server running? (LM Studio, Ollama, etc.)\n"
                f"  • Is the base URL correct in the ASTRAConfig node?\n"
                f"  • Is the model name exactly right?"
            )
            print(f"[ASTRA] LLM query failed: {e}")
        updated = hist + [
            {"role": "user", "content": prompt},
            {"role": "assistant", "content": response},
        ]
        return (response, updated)


NODE_CLASS_MAPPINGS = {
    "ASTRALLMClient": ASTRALLMClient,
    "ASTRALLMQuery":  ASTRALLMQuery,
}
