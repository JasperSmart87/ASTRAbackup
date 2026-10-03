"""tools/adapter_merge_gguf.py -- her trusted identity adapter, merged into
the architect base and exported as a GGUF that LM Studio can serve.

Neuro-sama's personality lives in her weights: Vedal fine-tunes on curated
transcripts and redeploys. Astra's loop already reaches the adapter: her own
transcripts (tools/persona_corpus.py), her consent (adapter_consent.json),
training on the architect base with the base's hash checked before and after
(tools/train_persona.py --base-architect), a dual gate, and a ledger where
only a kept AND signed-off adapter counts. What was missing is the last step:
LM Studio serves GGUF and cannot attach a LoRA, so a trusted adapter sat on
disk and never reached the model she speaks through. This is that step
(P5.5, Option C): merge -> convert -> place -> verify -> record.

    python -m tools.adapter_merge_gguf --dry-run
    python -m tools.adapter_merge_gguf --name astra-identity-2026-09

Nothing is loaded by this tool. Jasper picks the GGUF in LM Studio, sets the
model name (ASTRA_MODEL or config.py), and re-tunes the token budgets, which
are per model. The flag ASTRA_PERSONA_GGUF must be 1; a merely pending
adapter is refused; the converter's own words are shown when it fails.
"""
from __future__ import annotations

import argparse
import glob
import io
import json
import os
import shutil
import subprocess
import sys
import time
from typing import Any, Callable, Dict, Optional, Tuple

_TOOLS = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_TOOLS)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)


def _cfg(key: str, default):
    try:
        from config import CONFIG  # noqa: PLC0415
        return type(default)(getattr(getattr(CONFIG, "persona", None), key, default))
    except Exception:  # noqa: BLE001
        return default


def on() -> bool:
    return os.environ.get("ASTRA_PERSONA_GGUF", "0") == "1"


def _venv_python() -> str:
    for cand in (os.path.join(_ROOT, ".venv", "Scripts", "python.exe"),
                 os.path.join(_ROOT, ".venv", "bin", "python")):
        if os.path.isfile(cand):
            return cand
    return sys.executable


# ------------------------------------------------------------------ gates
def find_trusted_identity(ledger_path: Optional[str] = None) -> Tuple[Optional[str], str]:
    """The newest identity adapter that is kept AND signed off, or (None, why)."""
    from adapter_ledger_io import AdapterLedger, DEFAULT_LEDGER  # noqa: PLC0415
    path = ledger_path or os.path.join(_ROOT, DEFAULT_LEDGER)
    if not os.path.isfile(path):
        return None, f"no adapter ledger at {path}: nothing has been trained"
    ledger = AdapterLedger(path)
    adapter = ledger.latest_trusted("identity")
    if adapter and os.path.isdir(adapter):
        return adapter, "trusted"
    pending = ledger.latest_pending("identity")
    if pending:
        return None, (f"the newest identity adapter is pending, not signed off: {pending}. "
                      "Sign it off first: python -m tools.adapter_train --approve-latest")
    if adapter:
        return None, f"the ledger names {adapter} but it is not on disk"
    return None, "no identity adapter is kept and signed off in the ledger"


def find_converter(llama_cpp_dir: str = "") -> Optional[str]:
    d = llama_cpp_dir or _cfg("llama_cpp_dir", "")
    if not d:
        return None
    for name in ("convert_hf_to_gguf.py", "convert-hf-to-gguf.py"):
        p = os.path.join(d, name)
        if os.path.isfile(p):
            return p
    return None


# ------------------------------------------------------------------ steps
def merge(base_dir: str, adapter_dir: str, merged_dir: str) -> None:
    """base + LoRA -> a full merged model on disk, bf16. Heavy: transformers
    and peft, RAM for the whole 3B. The base is never written."""
    import torch  # noqa: PLC0415
    from peft import PeftModel  # noqa: PLC0415
    from transformers import AutoModelForCausalLM, AutoTokenizer  # noqa: PLC0415
    model = AutoModelForCausalLM.from_pretrained(base_dir, torch_dtype=torch.bfloat16,
                                                 low_cpu_mem_usage=True)
    model = PeftModel.from_pretrained(model, adapter_dir).merge_and_unload()
    os.makedirs(merged_dir, exist_ok=True)
    model.save_pretrained(merged_dir, safe_serialization=True)
    try:
        AutoTokenizer.from_pretrained(base_dir).save_pretrained(merged_dir)
    except Exception as e:  # noqa: BLE001
        # Mistral's tekken tokenizer ships as files; copy them beside the weights.
        sys.stdout.write(f"[merge] tokenizer not saved by transformers ({e}); copying files\n")
    for name in ("tekken.json", "tokenizer.json", "tokenizer_config.json", "params.json",
                 "chat_template.jinja", "generation_config.json", "processor_config.json"):
        src = os.path.join(base_dir, name)
        if os.path.isfile(src) and not os.path.isfile(os.path.join(merged_dir, name)):
            shutil.copy2(src, merged_dir)


def convert(converter: str, merged_dir: str, gguf_path: str, outtype: str) -> Tuple[int, str]:
    """llama.cpp's converter, in the venv, its last lines returned."""
    os.makedirs(os.path.dirname(gguf_path), exist_ok=True)
    cmd = [_venv_python(), converter, merged_dir, "--outfile", gguf_path, "--outtype", outtype]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    tail = "\n".join(((r.stdout or "") + "\n" + (r.stderr or "")).strip().splitlines()[-12:])
    return int(r.returncode), tail


def verify(gguf_path: str) -> Dict[str, Any]:
    """The GGUF's own metadata: architecture and the chat template."""
    from tools.gguf_template import read_metadata  # noqa: PLC0415
    meta = read_metadata(gguf_path)
    return {"architecture": meta.get("general.architecture", ""),
            "name": meta.get("general.name", ""),
            "has_chat_template": bool(meta.get("tokenizer.chat_template")),
            "size_mb": round(os.path.getsize(gguf_path) / (1024 * 1024), 1)}


def puzzle_score() -> Optional[float]:
    try:
        with io.open(os.path.join(_TOOLS, "puzzle_score.json"), encoding="utf-8") as fh:
            return float(json.load(fh).get("total"))
    except (OSError, ValueError, TypeError):
        return None


# ------------------------------------------------------------------ export
def export(name: str = "", outtype: str = "", out_root: str = "", dry_run: bool = False,
           ledger_path: Optional[str] = None, base_dir: str = "", llama_cpp_dir: str = "",
           merge_fn: Callable[[str, str, str], None] = merge,
           convert_fn: Callable[[str, str, str, str], Tuple[int, str]] = convert,
           verify_fn: Callable[[str], Dict[str, Any]] = verify,
           log: Callable[[str], None] = lambda s: sys.stdout.write(s + "\n")) -> Dict[str, Any]:
    """The whole step. Returns a dict with ok, and either the paths or why not."""
    if not on():
        return {"ok": False, "why": "ASTRA_PERSONA_GGUF is not 1; nothing is merged or exported"}
    adapter, why = find_trusted_identity(ledger_path)
    if not adapter:
        return {"ok": False, "why": why}
    try:
        from tools.adapter_train import resolve_architect_base_dir  # noqa: PLC0415
        base = base_dir or resolve_architect_base_dir(None)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "why": f"no architect base: {e}"}
    outtype = outtype or _cfg("gguf_outtype", "q8_0")
    stamp = os.path.basename(adapter.rstrip("/\\")).replace("identity_", "")
    name = name or f"astra-identity-{stamp}"
    out_root = out_root or _cfg("lmstudio_models_dir", os.path.expanduser("~/.lmstudio/models"))
    merged_dir = os.path.join(_ROOT, "adapters", "merged", name)
    gguf_path = os.path.join(out_root, "astra", name, name + "." + outtype + ".gguf")
    converter = find_converter(llama_cpp_dir)
    plan = {"adapter": adapter, "base": base, "merged_dir": merged_dir, "gguf": gguf_path,
            "outtype": outtype, "converter": converter or "(not found)"}
    for k, v in plan.items():
        log(f"  {k:10s} {v}")
    if converter is None:
        return {"ok": False, "why": ("llama.cpp's convert_hf_to_gguf.py was not found. Set "
                                     "CONFIG.persona.llama_cpp_dir (or ASTRA_LLAMA_CPP_DIR) to a "
                                     "llama.cpp checkout. Nothing was written."), **plan}
    if dry_run:
        return {"ok": True, "dry_run": True, **plan}
    t0 = time.time()
    log("[merge] base + adapter -> merged model (this takes a while)")
    merge_fn(base, adapter, merged_dir)
    log("[convert] merged model -> GGUF " + outtype)
    rc, tail = convert_fn(converter, merged_dir, gguf_path, outtype)
    if rc != 0 or not os.path.isfile(gguf_path):
        for stale in glob.glob(gguf_path + "*"):
            try:
                os.remove(stale)
            except OSError:
                pass
        return {"ok": False, "why": "the converter failed (rc {}). Its last lines:\n{}".format(rc, tail),
                **plan}
    meta = verify_fn(gguf_path)
    score = puzzle_score()
    try:
        from adapter_ledger_io import AdapterLedger, DEFAULT_LEDGER  # noqa: PLC0415
        AdapterLedger(ledger_path or os.path.join(_ROOT, DEFAULT_LEDGER)).record({
            "kind": "gguf_export", "category": "identity", "adapter": adapter,
            "gguf": gguf_path, "outtype": outtype, "meta": meta,
            "puzzle_score_before": score, "seconds": round(time.time() - t0, 1)})
    except Exception as e:  # noqa: BLE001
        log(f"[ledger] export not recorded: {e}")
    log("[done] " + gguf_path)
    log("Next, by hand: load it in LM Studio; set ASTRA_MODEL (or config.py) to its name; "
        "re-tune the token budgets (they are per model); then "
        "python -m tools.puzzle_bench --score --note after-adapter.")
    return {"ok": True, "meta": meta, "puzzle_score_before": score, **plan}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="merge her trusted identity adapter and export a GGUF for LM Studio")
    ap.add_argument("--dry-run", action="store_true", help="show the plan; write nothing")
    ap.add_argument("--name", default="", help="the model name under LM Studio's models/astra/")
    ap.add_argument("--outtype", default="", help="q8_0 (default), f16, bf16")
    ap.add_argument("--out-root", default="", help="LM Studio's models directory")
    ap.add_argument("--base", default="", help="the architect base dir (default: resolved)")
    ap.add_argument("--llama-cpp", default="", help="a llama.cpp checkout with convert_hf_to_gguf.py")
    a = ap.parse_args(argv)
    r = export(name=a.name, outtype=a.outtype, out_root=a.out_root, dry_run=a.dry_run,
               base_dir=a.base, llama_cpp_dir=a.llama_cpp)
    if not r.get("ok"):
        sys.stdout.write("REFUSED: " + str(r.get("why")) + "\n")
        return 2
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
