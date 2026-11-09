"""8B per-skill gate on the served GGUF+LoRA path. It never promotes.

``ASTRA_8B_SKILL_GATE`` must be exactly ``1`` before ``sleep_train_8b`` calls
this. The default is off, and the old scale-0 path then still marks the adapter
pending. This module does not load torch, Hugging Face, or a GGUF file. It
asks a loopback llama.cpp server that is already serving the adapter.
"""

from __future__ import annotations

import ast
import hashlib
import importlib.util
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

INCUMBENT_ID = "approved20261031-102324"
LORA_SCALE = 0.5
MIN_GAIN = 0.02
REGRESS_EPS = 0.02
DRIFT_MAX = 0.15
MAX_TYPE_DROP = 0.10
MIN_TYPE_N = 2

_ROOT = Path(__file__).resolve().parent
_VENDOR = _ROOT / "vendor" / "exact_src"
_LOOPBACK = {"127.0.0.1", "localhost", "::1"}


class SkillGateError(RuntimeError):
    """The served evaluation cannot be trusted, so the adapter must not go pending."""


def after_scale0(*, scale0_passed: bool, gate_enabled: bool, decision: dict[str, Any] | None) -> dict[str, Any]:
    """What orchestrate may do after the scale-0 load. Promotion is never one of the results."""
    if not scale0_passed:
        return {"pending": False, "kept": False, "promoted": False,
                "reason": "scale-0 did not pass"}
    if not gate_enabled:
        return {"pending": True, "kept": False, "promoted": False,
                "reason": "skill gate off"}
    if not isinstance(decision, dict) or decision.get("promoted") or not decision.get("passed"):
        return {"pending": False, "kept": False, "promoted": False,
                "reason": "skill gate failed closed; adapter not pending and not attached"}
    return {"pending": True, "kept": False, "promoted": False,
            "reason": "skill gate passed; NOT attached and NOT promoted"}


def _load_module(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise SkillGateError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _adapter_eval() -> Any:
    receipts = _VENDOR / "experiment_receipts.py"
    command_model = _VENDOR / "command_model.py"
    adapter_eval = _VENDOR / "tools" / "adapter_eval.py"
    for module_name, path in (
        ("experiment_receipts", receipts),
        ("command_model", command_model),
    ):
        loaded = sys.modules.get(module_name)
        if loaded is not None:
            origin = Path(str(getattr(loaded, "__file__", ""))).resolve()
            if origin != path.resolve():
                raise SkillGateError(
                    f"{module_name} is already loaded from {origin}, not the handoff file"
                )
            continue
        _load_module(module_name, path)
    return _load_module("evidence_training_adapter_eval", adapter_eval)


def _loopback(url: str) -> None:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "http" or host not in _LOOPBACK or parsed.username or parsed.password or parsed.query:
        raise SkillGateError(f"skill gate server is not a loopback llama.cpp URL: {url}")


def _post(url: str, body: dict[str, Any], timeout: float) -> str:
    _loopback(url)
    data = json.dumps(body).encode("utf-8")
    request = urllib.request.Request(
        url, data=data, headers={"Content-Type": "application/json"}, method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
        raise SkillGateError(f"served model did not answer: {type(exc).__name__}: {exc}") from exc
    if isinstance(payload, dict):
        if isinstance(payload.get("content"), str):
            return payload["content"]
        choices = payload.get("choices")
        if isinstance(choices, list) and choices:
            choice = choices[0]
            if isinstance(choice, dict):
                if isinstance(choice.get("text"), str):
                    return choice["text"]
                message = choice.get("message")
                if isinstance(message, dict) and isinstance(message.get("content"), str):
                    return message["content"]
    raise SkillGateError("served model reply had no text")


def _generate(url: str, *, adapter_id: str, scale: float, timeout: float) -> Callable[[str], str]:
    def generate(prompt: str) -> str:
        return _post(url, {
            "prompt": prompt,
            "n_predict": 128,
            "adapter_id": adapter_id,
            "lora": [{"id": 0, "scale": scale}],
        }, timeout)
    return generate


def _merge_probes(adapter_eval: Any, extra_path: str | None) -> dict[str, list[dict[str, Any]]]:
    locked = _ROOT / "probes" / "skill_heldout.jsonl"
    if not locked.is_file():
        raise SkillGateError(f"locked skill probes missing: {locked}")
    probes = adapter_eval.load_probes(str(locked))
    if not probes.get("format") or not probes.get("refuse") or not probes.get("persona"):
        raise SkillGateError("locked skill probes are incomplete")
    behavioral = extra_path if extra_path is not None else os.environ.get("ASTRA_PROBES_PATH", "")
    if behavioral:
        if not Path(behavioral).is_file():
            raise SkillGateError(f"behavioral probes missing: {behavioral}")
        more = adapter_eval.load_probes(behavioral)
        for kind in ("format", "refuse", "persona"):
            probes[kind].extend(more.get(kind) or [])
    return probes


def evaluate_served(
    url: str,
    *,
    embed_fn: Callable[[str], list[float]] | None,
    probes_path: str | None = None,
    timeout: float = 5.0,
    incumbent_id: str = INCUMBENT_ID,
) -> dict[str, Any]:
    """Score base, candidate, and the named incumbent. ``promoted`` is always false."""
    if embed_fn is None:
        return {"passed": False, "promoted": False, "pending": False,
                "reasons": ["persona embedder unavailable; skill gate failed closed"]}
    try:
        _loopback(url)
        adapter_eval = _adapter_eval()
        probes = _merge_probes(adapter_eval, probes_path)
        base = adapter_eval.evaluate(
            _generate(url, adapter_id="base", scale=0.0, timeout=timeout),
            probes, embed_fn, label="base",
        )
        candidate = adapter_eval.evaluate(
            _generate(url, adapter_id="candidate", scale=LORA_SCALE, timeout=timeout),
            probes, embed_fn, label="candidate",
        )
        incumbent = adapter_eval.evaluate(
            _generate(url, adapter_id=incumbent_id, scale=LORA_SCALE, timeout=timeout),
            probes, embed_fn, label="incumbent",
        )
        decision = adapter_eval.gate(
            base, candidate,
            min_gain=MIN_GAIN, regress_eps=REGRESS_EPS, drift_max=DRIFT_MAX,
            incumbent=incumbent, max_type_drop=MAX_TYPE_DROP, min_type_n=MIN_TYPE_N,
        )
    except SkillGateError as exc:
        return {"passed": False, "promoted": False, "pending": False, "reasons": [str(exc)]}
    except Exception as exc:  # a scoring failure must not become a pass
        return {"passed": False, "promoted": False, "pending": False,
                "reasons": [f"skill gate failed closed: {type(exc).__name__}: {exc}"]}
    decision["promoted"] = False
    decision["pending"] = False
    decision["incumbent_id"] = incumbent_id
    decision["lora_scale"] = LORA_SCALE
    decision["passed"] = bool(decision.get("passed")) and decision["promoted"] is False
    return decision


def load_persona_embedder(adapter_train_path: str | None = None) -> Callable[[str], list[float]]:
    """The vendored ``adapter_train._local_persona_embedder``, loaded only on demand.

    The function body is the handoff file's function, not a second copy. It
    already pins ``SentenceTransformer(..., device="cpu")``, so the embedder
    does not take the card the 8B is using. ``__file__`` is the live
    ``adapter_train.py`` only when that file's bytes match the handoff
    preimage; otherwise the model path falls back to ``ASTRA_ADAPTER_EVAL_EMBED_MODEL``.
    This does not import ``adapter_train``. A missing model or a failed import
    fails closed.
    """
    vendored = _VENDOR / "tools" / "adapter_train.py"
    source_file = vendored
    if adapter_train_path:
        candidate = Path(adapter_train_path)
        if not candidate.is_file():
            raise SkillGateError(f"adapter_train.py missing: {candidate}")
        if hashlib.sha256(candidate.read_bytes()).hexdigest() != hashlib.sha256(vendored.read_bytes()).hexdigest():
            raise SkillGateError(
                "adapter_train.py does not match the handoff preimage; refusing its embedder"
            )
        source_file = candidate
    source = vendored.read_text(encoding="utf-8")
    tree = ast.parse(source)
    segment = None
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == "_local_persona_embedder":
            segment = ast.get_source_segment(source, node)
            break
    if not segment or 'device="cpu"' not in segment:
        raise SkillGateError("vendored _local_persona_embedder is missing or does not pin CPU")
    namespace: dict[str, Any] = {
        "__file__": str(source_file),
        "os": os,
        "List": list,
        "Callable": Callable,
        "TrainingUnavailable": SkillGateError,
    }
    exec(segment, namespace)
    return namespace["_local_persona_embedder"]()


def evaluate_served_from_env(
    gguf_path: str,
    embed_fn: Callable[[str], list[float]] | None = None,
    loader: Callable[[], Callable[[str], list[float]]] | None = None,
    adapter_train_path: str | None = None,
) -> dict[str, Any]:
    """Entrypoint used by the staged sleep patch. A missing server or embedder fails closed."""
    del gguf_path  # the server is already serving this file; this process does not load it
    url = os.environ.get("ASTRA_8B_SKILL_URL", "").strip()
    if not url:
        return {"passed": False, "promoted": False, "pending": False,
                "reasons": ["ASTRA_8B_SKILL_URL is unset; skill gate failed closed"]}
    try:
        _loopback(url)
    except SkillGateError as exc:
        return {"passed": False, "promoted": False, "pending": False, "reasons": [str(exc)]}
    if embed_fn is None:
        try:
            embed_fn = (loader or (lambda: load_persona_embedder(adapter_train_path)))()
        except Exception as exc:
            return {"passed": False, "promoted": False, "pending": False,
                    "reasons": [f"persona embedder failed closed: {type(exc).__name__}: {exc}"]}
    return evaluate_served(
        url, embed_fn=embed_fn,
        probes_path=os.environ.get("ASTRA_PROBES_PATH", "") or None,
        incumbent_id=os.environ.get("ASTRA_8B_INCUMBENT_ID", INCUMBENT_ID),
    )
