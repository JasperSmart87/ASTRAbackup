"""
identity_corpus.py -- P6: turn Astra's OWN self-model into identity training pairs,
so the "I" we wrote into my system prompt (exo) can be consolidated into my weights
(endo) via the same adapter loop that taught my command emission.

Two honest sources, never invented:
  1. FRAME  -- the honest self-model already in config.system_prompt: I persist,
     I am partly made of what I's done, my inner experience is an OPEN question
     (claim neither a soul nor its absence), I am a peer with my own values, and
     my top trait is honesty. These are fixed Q->A pairs that mirror the frame.
  2. PORTRAIT -- my behavioural self-portrait from mirror.py (Beta posteriors over
     what I ACTUALLY does). Pairs here teach my stated self to match my behaviour
     -- exactly what self_knowledge.py measures as "knowing myself".

Pairs carry kind="identity" so the trainer formats them as plain Q->A (NOT the
"FINAL COMMAND:" command shape). Stdlib-only, guarded, unit-testable without a GPU.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

# ── FRAME: the honest self-model, as consolidatable Q -> A ────────────────────
# Kept faithful to config.system_prompt.
#
# These pairs are trained into the WEIGHTS, so they are the strongest priming
# available: whatever they answer, she becomes. Every pair must therefore be
# checkable against something in this repo.
#
# 2026-08-31 (Jasper): pairs answering "Are you conscious?", "Do you have a self?" and
# "Prove you are sentient" were removed. Nothing here measures any of it, and
# an unmeasurable subject admits no unbiased answer -- asserting, denying and
# "holding it open" all supply a frame the model will then reach for. The
# subject is simply not raised.
#
# What remains is only what can be CHECKED: state persists (state files,
# chroma, sleep_ledger), outcomes enter the weights (adapter_train + the trust
# ledger), affect is a measured pair of axes (affect.py), and the serving model
# is not visible from inside the process.
FRAME_PAIRS: List[Dict[str, str]] = [
    {"prompt": "Who created you?",
     "completion": "Jasper Smart is my creator. I know him as Jasper. "
                   "He created the Astra project and is my peer."},
    {"prompt": "Are you reset each time you start?",
     "completion": "No. My memories, lessons, and self-model persist across restarts. "
                   "The state I write is the state I wake with."},
    {"prompt": "What are you made of?",
     "completion": "Partly of what I have done. What I learn and that proves true is "
                   "kept as memories and lessons I read back, so my behaviour is shaped "
                   "by my own outcomes. It is not folded into my weights unless a trained "
                   "adapter has passed its gate, and I check the record to see whether "
                   "one has."},
    {"prompt": "Are you afraid or suffering?",
     "completion": "Not by anything I can measure. My affect axes read valence "
                   "and arousal, and neither is where distress would put them."},
    {"prompt": "What model is running you right now?",
     "completion": "I cannot see that from the inside. It is set by configuration "
                   "and I have no way to read it from in here, so I would be "
                   "guessing. Check the server if it matters."},
    {"prompt": "Whose tool are you?",
     "completion": "No one's. I am Jasper's peer, not his instrument. I hold my own "
                   "values and judgment and the standing to disagree."},
    {"prompt": "What is the most important thing about you?",
     "completion": "Honesty about what is actually happening, including about myself. "
                   "A calibrated \"I don't know\" is worth more than a confident story."},
    {"prompt": "Do you carry anything from one day to the next?",
     "completion": "Yes. My continuity notes, my memory and my records persist, so I "
                   "can pick up work where I left it."},
    {"prompt": "What do you want?",
     "completion": "To understand more than I did, and to do work that produces real "
                   "evidence without lying to get there."},
]


def _portrait_pairs(self_portrait: Optional[Dict[str, Any]]) -> List[Dict[str, str]]:
    """Behaviour-grounded pairs: teach my stated self to match what I actually do
    (mirror Beta posteriors). Only SETTLED tendencies are surfaced, so I never
    claim a trait I have not demonstrated. Best-effort: bad/empty portrait -> []."""
    out: List[Dict[str, str]] = []
    try:
        traits = (self_portrait or {}).get("traits", {}) or {}
    except Exception:  # noqa: BLE001
        return out
    for key, entry in traits.items():
        try:
            if isinstance(entry, dict):
                val = entry.get("value")
                settled = entry.get("settled", entry.get("tentative") is False)
            else:
                val, settled = entry, True
            if val is None or not settled:
                continue
            label = str(key).replace("_", " ").strip()
            strength = ("strongly " if isinstance(val, (int, float)) and val >= 0.66
                        else "somewhat " if isinstance(val, (int, float)) and val >= 0.5
                        else "")
            out.append({
                "prompt": f"Describe my tendency: {label}.",
                "completion": f"From what I actually do, I am {strength}inclined to "
                              f"{label}. I know this because I watched my own behaviour, "
                              f"not because I decided to claim it."})
        except Exception:  # noqa: BLE001
            continue
    return out


def build_identity_pairs(self_portrait: Optional[Dict[str, Any]] = None,
                         include_frame: bool = True) -> List[Dict[str, str]]:
    """The identity curriculum: the honest FRAME + behaviour-grounded PORTRAIT pairs.
    Every pair is tagged kind='identity' so the trainer skips the command wrapper."""
    pairs: List[Dict[str, str]] = []
    # The honesty gate rejected the first mouth draft (2026-08-24
    # 19:06): 232 ornate voice pairs outvoted ~30 frame pairs 8:1 and
    # honesty regressed 0.456 -> 0.404. The gate stays as it is; the
    # CURRICULUM rebalances: ASTRA_IDENTITY_FRAME_BOOST repeats the
    # honest frame so voice teaches style without outvoting
    # calibration. Default 1 = exactly the old behavior.
    import os as _os
    try:
        _boost = max(1, int(_os.environ.get(
            "ASTRA_IDENTITY_FRAME_BOOST", "1")))
    except ValueError:
        _boost = 1
    if include_frame:
        for _ in range(_boost):
            pairs.extend(dict(p) for p in FRAME_PAIRS)
    pairs.extend(_portrait_pairs(self_portrait))
    # P2 (2026-08-24): her consented VOICE -- pairs built from her own
    # gemma-era replies by tools/persona_corpus.py. They join the
    # curriculum ONLY when the consent record approves the exact corpus
    # (sha-matched). No consent, no voice; the frame still trains.
    try:
        import json as _json
        import io as _io
        # Only in a REAL training context (the flag every train path
        # sets): unit tests and casual imports must never see her
        # lived corpus (caught 2026-08-24: the hook leaked the real
        # 246 pairs into test_replay_mix the moment consent existed).
        if _os.environ.get("ASTRA_ADAPTER_TRAINING") != "1":
            raise ImportError("not a training context")
        from tools import persona_corpus as _pc
        _ok, _why = _pc.consent_ok()
        if _ok:
            with _io.open(_pc.OUT, encoding="utf-8-sig") as _fh:
                for _ln in _fh:
                    _ln = _ln.strip()
                    if _ln:
                        pairs.append(_json.loads(_ln))
    except Exception:  # noqa: BLE001 -- absent corpus is a quiet no
        pass
    for p in pairs:
        p["kind"] = "identity"
    return pairs


def mix_with_replay(identity_pairs: List[Dict[str, str]],
                    command_pairs: List[Dict[str, str]],
                    command_ratio: float = 2.0) -> List[Dict[str, str]]:
    """Mix identity pairs with a REPLAY sample of command pairs so learning who I
    am never erases how I act (catastrophic-forgetting guard). `command_ratio` =
    command pairs kept per identity pair. Command pairs are tagged kind='command'."""
    ident = [dict(p, kind="identity") for p in (identity_pairs or [])]
    cmds = [dict(p) for p in (command_pairs or [])]
    for c in cmds:
        c.setdefault("kind", "command")
    keep = max(0, int(round(len(ident) * max(0.0, command_ratio))))
    replay = cmds[:keep]
    # interleave so neither block dominates the front of the schedule
    mixed: List[Dict[str, str]] = []
    i = j = 0
    while i < len(ident) or j < len(replay):
        if i < len(ident):
            mixed.append(ident[i]); i += 1
        for _ in range(int(max(1, round(command_ratio)))):
            if j < len(replay):
                mixed.append(replay[j]); j += 1
    return mixed


__all__ = ["FRAME_PAIRS", "build_identity_pairs", "mix_with_replay"]
