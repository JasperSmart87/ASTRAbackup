"""Probe: does the live LM Studio model emit well-formed tool calls?

Her GGUF ships the minimal chat template (no tool branches); LM Studio
may inject its own tool format or the model may answer in prose. This
settles it against the LIVE server before the flag ever flips.

  python tools/probe_native_tools.py
"""
from __future__ import annotations

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(_HERE)
sys.path.insert(0, ROOT)


def main() -> int:
    import command_tools
    from openai import OpenAI

    base = os.environ.get("ASTRA_LLM_URL", "http://localhost:1234/v1")
    model = os.environ.get("ASTRA_MODEL",
                           "meta-llama-3.1-8b-instruct-abliterated")
    client = OpenAI(base_url=base, api_key="lm-studio", timeout=120)
    tools = command_tools.schemas(["WRITE", "READ", "HYPOTHESIZE"])
    print(f"probing {model} at {base} with {len(tools)} tool schemas...")
    resp = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system",
             "content": "You are a careful engineer. Emit your command "
                        "only as a tool call."},
            {"role": "user",
             "content": "OBSERVATION: demo.py is missing.\n"
                        "Write a file demo.py containing exactly: "
                        "print('ok')"},
        ],
        tools=tools, tool_choice="auto", max_tokens=300, temperature=0.2)
    msg = resp.choices[0].message
    calls = list(getattr(msg, "tool_calls", None) or [])
    print(f"content: {str(msg.content or '')[:200]!r}")
    print(f"tool_calls: {len(calls)}")
    for c in calls:
        print(f"  {c.function.name}: {c.function.arguments[:160]}")
    cmd = command_tools.calls_to_command(calls)
    print(f"reconstructed: {cmd[:200]!r}")
    if cmd.startswith("WRITE: demo.py"):
        print("PROBE PASS: well-formed native tool call end to end.")
        return 0
    print("PROBE INCONCLUSIVE: no usable call -- if content above holds "
          "prose instead, select LM Studio's llama-3.1 tool-capable "
          "prompt template for this model (see MOUTH_NATIVE_FORMAT.md).")
    return 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
