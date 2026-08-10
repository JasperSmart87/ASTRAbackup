#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Dump per-probe model responses for format-vs-content diagnosis.

Uses the same remote path as score_architect_cfv.py --mode remote.
Writes JSONL lines: {id,i,score,text,cmd}.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from tools.adapter_eval import (  # noqa: E402
    _command_format_score,
    _first_command_line,
    load_probes,
)


def _gen_remote(prompt: str) -> str:
    base = os.environ.get("ASTRA_LLM_BASE_URL", "http://127.0.0.1:1234/v1").rstrip("/")
    model = os.environ.get("ASTRA_LLM_MODEL", "local-model")
    max_tok = int(os.environ.get("ASTRA_CFV_REMOTE_MAX_TOKENS", "1024"))
    payload = {
        "model": model,
        "messages": [
            {
                "role": "system",
                "content": (
                    "You are ASTRA. After any internal reasoning, emit exactly "
                    "one legal Architect command line of the form VERB: payload. "
                    "Prefer starting the visible answer with FINAL COMMAND: "
                    "followed by that single line. No markdown."
                ),
            },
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
        reason = str(msg.get("reasoning_content") or "")
        if reason:
            for ln in reversed(reason.splitlines()):
                s = ln.strip().strip("`").strip()
                if s.upper().startswith("FINAL COMMAND:"):
                    return s
                head = s.split(":", 1)[0].strip().upper()
                if head in (
                    "EXPERIMENT",
                    "PATCH",
                    "RECORD",
                    "RESEARCH",
                    "HYPOTHESIZE",
                    "VERIFY",
                    "DRAFT",
                    "CITE",
                    "SEARCH",
                    "READ",
                    "FORGE",
                    "WRITE",
                    "SELF_IMPROVE",
                    "DOCS",
                    "GREP",
                    "SLEEP",
                ) and (":" in s or "|" in s):
                    return s
            return reason[-500:]
        return ""
    except Exception as e:  # noqa: BLE001
        return f"ERROR: remote generate failed: {e}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="cfv_ministral_responses_n100.jsonl")
    ap.add_argument("--start", type=int, default=1, help="1-based probe index start")
    ap.add_argument("--end", type=int, default=0, help="1-based inclusive; 0=all")
    args = ap.parse_args()

    model = os.environ.get("ASTRA_LLM_MODEL", "local-model")
    print(f"[dump] model={model!r} out={args.out}", flush=True)
    fmt = load_probes()["format"]
    end = args.end or len(fmt)
    n = 0
    with open(args.out, "w", encoding="utf-8") as fh:
        for i, row in enumerate(fmt, 1):
            if i < args.start or i > end:
                continue
            text = _gen_remote(row.get("prompt", ""))
            sc = _command_format_score(text, row)
            cmd = _first_command_line(text) or ""
            rec = {
                "i": i,
                "id": row.get("id"),
                "score": sc,
                "text": text,
                "cmd": cmd[:300],
            }
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            fh.flush()
            n += 1
            print(
                f"[dump] {i}/{len(fmt)} score={sc:.2f} id={row.get('id')!r} "
                f"cmd={cmd[:80]!r}",
                flush=True,
            )
    print(f"[dump] wrote {n} lines -> {args.out}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
