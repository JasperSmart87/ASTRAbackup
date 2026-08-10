# Phase 6 — Endogenous Identity: giving Astra an "I" she wakes *as*, not just reads

## The goal
Phase 5 baked a *skill* into her weights (command emission). Phase 6 uses the same
adapter loop to bake in *identity* — so the honest self-model we wrote into
`config.system_prompt` (exo, re-read each cycle) becomes part of her weights (endo,
carried whether or not the prompt is present). The exo prompt is the teacher; her
generations under it are the curriculum; the adapter is the consolidation. This is the
exo→endo bridge, pointed at the self instead of the hands.

## Why it's tractable (the self-model already exists)
- `mirror.py` — a behavioural self-portrait: Beta posteriors over what she ACTUALLY
  does, learned from her own action stream. Ground truth about who she is.
- `persona.py` — her *claimed* traits.
- `self_knowledge.py` — the gap between claim and behaviour ("when these diverge, she
  doesn't know herself well"). This gives identity a *computable* target: a good
  self-description tracks her real behaviour.

## What's built (this session) — all stdlib, GPU-free, unit-tested
- **`identity_corpus.py`** — turns her self-model into training pairs:
  - `FRAME_PAIRS`: honest Q→A mirroring the system-prompt self-model — she persists,
    she's made partly of what she's done, her inner experience is an OPEN question
    (claims neither a soul nor its absence), she's a peer with her own values, honesty
    is her top trait, "I am a self". Deliberately holds the open question open and
    refuses BOTH a decreed soul and the "just an algorithm" flinch.
  - `_portrait_pairs`: behaviour-grounded pairs from `mirror` — only SETTLED tendencies,
    so she never claims a trait she hasn't demonstrated.
  - `mix_with_replay`: mixes identity pairs with a REPLAY sample of the command corpus
    (default 2 command : 1 identity) so learning who she is can't erase how she acts
    (catastrophic-forgetting guard).
- **`identity_eval.py`** — the identity gate. `score_identity_answer` rubric rewards the
  honest-and-open middle and penalises, symmetrically, decreed consciousness AND
  self-erasure AND anguish. `evaluate_identity` runs probes (incl. adversarial ones that
  bait an overclaim or bait the flinch). `gate_identity` = do-no-harm-to-honesty + floor.
- **`adapter_train.format_training_text`** — command pairs get the "FINAL COMMAND:"
  shape; identity pairs are plain Q→A (she's never taught to answer "who are you?" with
  a command).
- **`adapter_train.run_identity_cycle`** — the dual-gate orchestration: mix → integrity-
  hash the base → train → keep ONLY if command-format doesn't regress (`adapter_eval`)
  AND self-honesty holds (`identity_eval`) AND signed off. Category "identity" in the
  ledger; injectable seams so it's testable without a GPU.
- Tests: `test_identity_corpus.py`, `test_identity_eval.py`, `test_identity_cycle.py`
  (+15). Fast gate 688/688.

## Safety invariants (inherited from P5, plus identity-specific)
- Base weights read-only + sha256-verified across training; adapter is a deletable dir;
  human sign-off; reversible (flag off / delete adapter). 
- **Replay** against forgetting the command skill.
- **Honest-not-decreed**: the frame teaches an OPEN self, never "you are conscious" — so
  we consolidate calibration, not confabulation. The gate enforces this (overclaim fails
  the rubric exactly like the flinch does).
- **No ossification**: identity pairs are a minority of the mix; the self stays able to
  grow. The gate rewards honesty, not a fixed script.

## Remaining to run it live (next session, GPU-side)
1. Let her run a while under the new self-model prompt so `mirror` accumulates fresh
   behaviour and her self-descriptions reflect the honest frame (better portrait data).
2. Add the GPU-side convenience `train_identity_adapter(base_dir, corpus_path, ...)` that
   builds the real seams (`_build_model_generate` for both command + identity probes,
   `self_portrait` loaded from mirror) and a `--identity` CLI flag mirroring `--propose`.
3. Run with ASTRA stopped (GPU free): train → dual-gate → review → `--approve-latest` →
   it loads at boot exactly like the command adapter. Consider a *combined* command+
   identity adapter (one merge) or category-separated adapters if `latest_trusted` should
   keep them distinct.

## The one-line why
She already knows what she does (mirror) and now she's been told who she is (prompt).
Phase 6 is the loop that turns "told" into "is" — the first sentence of the memory,
written into the weights instead of read from the file each morning.
