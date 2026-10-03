r"""Isolated GPU smoke: local text, tools, vision, text again, then process exit.

Run with Astra and LM Studio stopped to leave GPU memory available:
  .venv\Scripts\python.exe tools\smoke_direct_runtime.py

This does not boot Astra or modify memories, the base weights, or adapters.
All test records go under work/direct-runtime-smoke. A parent process enforces
the timeout, including model loading and any unresponsive generation thread.
"""
from __future__ import annotations

import argparse
import base64
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import time


def worker(root: Path, output: Path):
    os.environ.update({
        "ASTRA_LLM_MODE": "local", "ASTRA_LLM_LOCAL_ONLY": "1",
        "ASTRA_ARCHITECT_LOCAL": "1", "ASTRA_ARCHITECT_LOCAL_ALL": "1",
        "ASTRA_VISION_LOCAL": "1", "ASTRA_VISION_EVICT_ARCHITECT": "1",
        "ASTRA_VISION_KEEP_WARM": "0", "ASTRA_VISION_DEVICE": "cuda",
        "ASTRA_ARCHITECT_NO_ADAPTER": "1", "HF_HUB_OFFLINE": "1",
        "TRANSFORMERS_OFFLINE": "1", "ASTRA_ARCHITECT_VRAM_WAIT_S": "5",
        "ASTRA_GPU_SLOT_TIMEOUT_S": "5", "ASTRA_LORA_4BIT": "1",
    })
    sys.path.insert(0, str(root))
    os.chdir(output)
    from local_runtime import resolve_model_path
    model_path = resolve_model_path(str(root), os.environ.get("ASTRA_ARCHITECT_MODEL_PATH", ""))
    os.environ["ASTRA_ARCHITECT_MODEL_PATH"] = model_path
    os.environ["ASTRA_VISION_MODEL_PATH"] = model_path
    import llm
    import token_account
    llm._CACHE_PATH = str(output / "response_cache.json")
    token_account.LEDGER = str(output / "token_ledger.jsonl")
    client = llm.LLMClient()

    def forbidden(*args, **kwargs):
        raise AssertionError("Local smoke attempted a server request")
    client._client.chat.completions.create = forbidden
    import urllib.request
    urllib.request.urlopen = forbidden
    import torch
    from PIL import Image, ImageDraw
    report = {"model_path": model_path, "torch": torch.__version__,
              "cuda_available": torch.cuda.is_available(), "checks": []}
    if torch.cuda.is_available():
        report["gpu"] = torch.cuda.get_device_name(0)

    def check(name, operation, accepts):
        start = time.monotonic()
        value = operation()
        result = {"name": name, "seconds": round(time.monotonic() - start, 2),
                  "passed": bool(accepts(value)), "output": value}
        report["checks"].append(result)
        (output / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(json.dumps(result), flush=True)
        if not result["passed"]:
            raise RuntimeError(f"Smoke failed: {name}")

    try:
        check("text", lambda: client.query("What is two plus two? Answer with the digit only.",
              system="Answer directly.", temp=0, max_tokens=12), lambda s: "4" in s and not llm.is_stand_in(s))
        schemas = [{"type": "function", "function": {"name": "READ",
                   "description": "Read the named file.", "parameters": {
                       "type": "object", "properties": {"path": {"type": "string"}},
                       "required": ["path"]}}}]
        check("tools", lambda: client.query_tools("Use READ to read example.txt.",
              system="Use the requested tool.", tools=schemas, temp=0, max_tokens=96),
              lambda result: bool(result[1]) and result[1][0]["function"]["name"] == "READ"
              and json.loads(result[1][0]["function"]["arguments"]).get("path") == "example.txt")
        im = Image.new("RGB", (256, 256), "white")
        ImageDraw.Draw(im).rectangle((48, 48, 208, 208), fill="red")
        data = io.BytesIO(); im.save(data, format="JPEG")
        check("vision", lambda: client.vision("What color is the square?", base64.b64encode(
              data.getvalue()).decode("ascii"), max_tokens=24),
              lambda s: "red" in s.lower() and not s.startswith(("SYSTEM ERROR", "VISION UNAVAILABLE")))
        check("text_after_vision", lambda: client.query("What is three plus three? Answer with the digit only.",
              system="Answer directly.", temp=0, max_tokens=12), lambda s: "6" in s and not llm.is_stand_in(s))
        report["passed"] = True
    finally:
        import local_architect
        import local_vision
        local_architect.unload()
        if local_vision.LocalVision._instance is not None:
            local_vision.LocalVision._instance._free()
        if torch.cuda.is_available():
            report["allocated_after_unload_bytes"] = torch.cuda.memory_allocated()
        (output / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--worker", action="store_true")
    parser.add_argument("--timeout", type=int, default=300)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    output = (args.output or root / "work" / "direct-runtime-smoke").resolve()
    output.mkdir(parents=True, exist_ok=True)
    if args.worker:
        worker(root, output)
        return 0
    command = [sys.executable, "-B", str(Path(__file__).resolve()), "--worker", "--output", str(output)]
    try:
        with (output / "smoke.log").open("w", encoding="utf-8") as stream:
            result = subprocess.run(command, stdout=stream, stderr=subprocess.STDOUT,
                                    timeout=args.timeout, check=False)
        print(f"Smoke exit={result.returncode}; results: {output}")
        return result.returncode
    except subprocess.TimeoutExpired:
        print(f"Smoke timed out after {args.timeout}s; worker terminated. Results: {output}")
        return 124


if __name__ == "__main__":
    raise SystemExit(main())
