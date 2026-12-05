"""ASTRA_SLOT_PIN (Wren, 27 Oct 2026; default off; only "1" turns it on).

Two llama-server slots, with her calls pinned to slot 0 and slot 1 left for the yes/no helper (decide.py).

On:  model_server.command() serves `--parallel 2 --kv-unified -c <ctx+1024> --kv-unified-per-slot <ctx>`
     (16384 per slot, 17408 shared, so a helper check on slot 1 never pushes a near-full chat on slot 0 over the pool),
     and every one of her own model calls (llm.py, brain reflex, brush vision) sends `id_slot: 0`.
     llama.cpp b11580 defers a request whose pinned slot is busy (server-context.cpp get_available_slot),
     so her calls still run one at a time, in order, exactly as on today's single slot.
Off: nothing is added anywhere; the command and every request are the same as before.
The pin is only sent to her own llama-server (model_server.owns), never to LM Studio or another URL.
"""
from __future__ import annotations

import os

SWITCH = "ASTRA_SLOT_PIN"
HER_SLOT = 0
HELPER_SLOT = 1
EXTRA_CTX = 2048     # helper slot room (12 Nov 2026): beat prompts up to 1600 tokens + 96 generated


def on() -> bool:
    return os.environ.get(SWITCH, "0").strip() == "1"


def server_args(ctx: int) -> list:
    """Replacement for ["-c", ctx, "--parallel", "1"] when on."""
    return ["-c", str(int(ctx) + EXTRA_CTX), "--parallel", "2", "--kv-unified", "--kv-unified-per-slot", str(int(ctx))]


def _own(url) -> bool:
    u = str(url or "").rstrip("/")
    if not u:
        return False
    try:
        import model_server  # noqa: PLC0415
        return bool(model_server.owns(u))
    except Exception:  # noqa: BLE001 -- unknown target: do not pin
        return False


def her_body(extra, url):
    """extra_body for one of her calls. Off or not her own server: `extra` itself (same object, may be None)."""
    if not on() or not _own(url):
        return extra
    out = dict(extra or {})
    out["id_slot"] = HER_SLOT
    return out


def her_kw(url) -> dict:
    """{} when off; {"extra_body": {"id_slot": 0}} when on (for create() calls that pass no extra_body)."""
    body = her_body(None, url)
    return {} if body is None else {"extra_body": body}
