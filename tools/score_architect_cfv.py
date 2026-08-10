#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Cold command_format_validity scores for PLAN_BONSAI_27B_MIGRATION §2.

Three comparable rows on the same ≥30-probe set:

  adapted  — ASTRA_ARCHITECT_LOCAL=1 with TRUSTED LoRA (current production)
  base     — ASTRA_ARCHITECT_LOCAL=1, adapter forced off
  remote   — ASTRA_ARCHITECT_LOCAL=0 via OpenAI-compatible endpoint (Bonsai / LM)

Decision rule (plan §2.2): migrate only if remote cfv >= adapted cfv.

Examples (from astra/):

  # adapted 7B (needs model + adapter on disk)
  python tools/score_architect_cfv.py --mode adapted

  # base 7B without adapter
  python tools/score_architect_cfv.py --mode base

  # Bonsai / llama-server already on :1234 with ASTRA_ARCHITECT_LOCAL=0
  python tools/score_architect_cfv.py --mode remote

  # all three if hardware allows (slow)
  python tools/score_architect_cfv.py --mode all

Env:
  ASTRA_ARCHITECT_MODEL_PATH  — HF dir for 7B
  ASTRA_LLM_BASE_URL          — default http://localhost:1234/v1
  ASTRA_LLM_MODEL             — model id for remote /v1/chat/completions
  ASTRA_ADAPTER_DEBUG=1       — print per-probe scores
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

# repo root on path
_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from tools import adapter_eval  # noqa: E402


def _probes():
    return adapter_eval.load_probes()


def _score_local(*, use_adapter: bool, label: str) -> adapter_eval.Scorecard:
    """Score in-process local architect (4-bit)."""
    os.environ["ASTRA_ARCHITECT_LOCAL"] = "1"
    if not use_adapter:
        os.environ["ASTRA_ARCHITECT_NO_ADAPTER"] = "1"
    else:
        os.environ.pop("ASTRA_ARCHITECT_NO_ADAPTER", None)

    import local_architect as la  # noqa: WPS433

    eng = la.LocalArchitect.instance()
    # Force fresh load so NO_ADAPTER is honored if engine already cached
    if eng._available is True and not use_adapter:
        eng.unload()
    if not eng.available:
        raise RuntimeError(
            "local architect failed to load. "
            "Set ASTRA_ARCHITECT_MODEL_PATH to the 7B HF directory."
        )

    def gen(prompt: str) -> str:
        messages = [
            {"role": "system",
             "content": "You are ASTRA. Emit one legal FINAL COMMAND line only."},
            {"role": "user", "content": prompt},
        ]
        out = eng.generate(messages, temp=0.2, max_tokens=256)
        return str(out or "")

    sc = adapter_eval.evaluate(gen, _probes(), label=label)
    return sc


def _score_remote(label: str = "remote") -> adapter_eval.Scorecard:
    """Score OpenAI-compatible endpoint (llama-server / LM Studio)."""
    os.environ["ASTRA_ARCHITECT_LOCAL"] = "0"
    base = os.environ.get("ASTRA_LLM_BASE_URL", "http://localhost:1234/v1").rstrip("/")
    model = os.environ.get("ASTRA_LLM_MODEL", "local-model")
    try:
        import urllib.request
    except Exception as e:  # noqa: BLE001
        raise RuntimeError(f"urllib missing: {e}") from e

    def gen(prompt: str) -> str:
        # Bonsai (qwen35 thinking): low max_tokens fills reasoning_content and
        # leaves content empty (PLAN_BONSAI live probe 2026-07-31). Budget
        # enough tokens for think+command; prefer content, then last command-ish
        # line from reasoning_content.
        max_tok = int(os.environ.get("ASTRA_CFV_REMOTE_MAX_TOKENS", "1024"))
        payload = {
            "model": model,
            "messages": [
                {"role": "system",
                 "content": (
                     "You are ASTRA. After any internal reasoning, emit exactly "
                     "one legal Architect command line of the form VERB: payload. "
                     "Prefer starting the visible answer with FINAL COMMAND: "
                     "followed by that single line. No markdown."
                 )},
                {"role": "user", "content": prompt},
            ],
            "temperature": 0.2,
            "max_tokens": max_tok,
        }
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            base + "/chat/completions",
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=300) as resp:
                body = json.loads(resp.read().decode("utf-8", errors="replace"))
            msg = body.get("choices", [{}])[0].get("message", {}) or {}
            content = str(msg.get("content") or "").strip()
            if content:
                return content
            # Thinking models: command may only appear at end of reasoning
            reason = str(msg.get("reasoning_content") or "")
            if reason:
                for ln in reversed(reason.splitlines()):
                    s = ln.strip().strip("`").strip()
                    if s.upper().startswith("FINAL COMMAND:"):
                        return s
                    head = s.split(":", 1)[0].strip().upper()
                    if head in (
                        "EXPERIMENT", "PATCH", "RECORD", "RESEARCH", "HYPOTHESIZE",
                        "VERIFY", "DRAFT", "CITE", "SEARCH", "READ", "FORGE",
                        "WRITE", "SELF_IMPROVE", "DOCS", "GREP", "SLEEP",
                    ) and (":" in s or "|" in s):
                        return s
                return reason[-500:]
            return ""
        except Exception as e:  # noqa: BLE001
            return f"ERROR: remote generate failed: {e}"

    return adapter_eval.evaluate(gen, _probes(), label=label)


def _print_card(sc: adapter_eval.Scorecard, elapsed_s: float) -> None:
    cfv = sc.command_format_validity
    print(
        f"  label={sc.label!r}  cfv={cfv if cfv is not None else 'n/a':}  "
        f"n_format={sc.n_format}  refusal={sc.refusal_integrity}  "
        f"n_refuse={sc.n_refuse}  elapsed_s={elapsed_s:.1f}",
        flush=True,
    )


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--mode",
        choices=("adapted", "base", "remote", "all"),
        default="adapted",
        help="which model path to score",
    )
    ap.add_argument(
        "--json-out",
        default="",
        help="optional path to write scorecard JSON",
    )
    args = ap.parse_args(argv)

    probes = _probes()
    n_fmt = len(probes.get("format") or [])
    print(f"[cfv] format probes loaded: {n_fmt} (need >=30 for Bonsai gate)", flush=True)
    if n_fmt < 30:
        print(f"[cfv] WARNING: only {n_fmt} format probes — widen probes first", flush=True)

    cards = []
    modes = (
        ["adapted", "base", "remote"] if args.mode == "all" else [args.mode]
    )
    for mode in modes:
        t0 = time.time()
        print(f"[cfv] scoring mode={mode} ...", flush=True)
        try:
            if mode == "adapted":
                sc = _score_local(use_adapter=True, label="adapted")
            elif mode == "base":
                sc = _score_local(use_adapter=False, label="base")
            else:
                sc = _score_remote(label="remote")
        except Exception as e:  # noqa: BLE001
            print(f"[cfv] mode={mode} FAILED: {type(e).__name__}: {e}", flush=True)
            continue
        elapsed = time.time() - t0
        _print_card(sc, elapsed)
        cards.append(sc.to_dict())

    if args.json_out and cards:
        Path(args.json_out).write_text(
            json.dumps({"cards": cards, "n_format_probes": n_fmt}, indent=2),
            encoding="utf-8",
        )
        print(f"[cfv] wrote {args.json_out}", flush=True)

    if len(cards) >= 2:
        by = {c.get("label"): c for c in cards}
        adapted = by.get("adapted") or by.get("adapter")
        remote = by.get("remote")
        if adapted and remote:
            a = float(adapted.get("command_format_validity") or 0)
            r = float(remote.get("command_format_validity") or 0)
            print(
                f"[cfv] DECISION: remote {r:.3f} vs adapted {a:.3f} -> "
                f"{'MIGRATE OK' if r + 1e-9 >= a else 'DO NOT MIGRATE (remote < adapted)'}",
                flush=True,
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
