# P2 last mile — her voice into the MOUTH's weights (llama-3-8b)

*2026-08-24. The consent-gated persona loop is complete and lands on the
in-process bases (1.5B direct / 7B architect) today. The chat mouth is a
GGUF served by LM Studio, which cannot attach a PEFT adapter — so its
persona LoRA needs a merge-and-convert pass. This is that runbook.*

## What already exists (do not rebuild)
- `persona_corpus.jsonl` + MANIFEST + consent record (`tools/persona_corpus.py`)
- The dual-gated trainer (`tools/train_persona.py` → Phase-6 identity cycle:
  command format must not regress, honesty must hold, replay 2:1, ledger,
  sign-off, sha-verified base)
- CFV harness for before/after mouth evaluation (leaderboard bar: 0.385)

## The five steps (~1 evening, mostly waiting)

1. **Base weights** (his go — ~16 GB download, once):
   `meta-llama/Meta-Llama-3-8B-Instruct` HF safetensors →
   `models/llama-3-8b-instruct-hf/`. Gated repo: needs his HF login
   (`huggingface-cli download`, jasper87 is already authed via hf MCP).
2. **Train** (box free — run at her sleep):
   `python tools/train_persona.py --base models/llama-3-8b-instruct-hf --sign-off`
   (QLoRA 4-bit, r=8, the same corpus + gates; ~1–3 h on the 4060.
   The `--base-architect` seam already shows how a non-default base routes.)
3. **Merge**: `peft merge_and_unload` → `models/llama-3-8b-astra-hf/`
   (adapter stays in `adapters/` as the reversible artifact of record).
4. **Convert + quantize** (llama.cpp toolchain, once on disk):
   `convert_hf_to_gguf.py` → `Q4_K_M` → drop into
   `~/.lmstudio/models/astra/llama-3-8b-astra-GGUF/`.
5. **Gate + seat**: CFV remote pass on the new id (must hold ≥ stock 0.385),
   warm-latency n=5 (must hold ~3 s), then `ASTRA_MODEL=llama-3-8b-astra`
   in `run_astra.bat`. Fallback is the stock id, one env var, ten seconds.

## Laws that carry over
- Consent first: the corpus sha in `adapter_consent.json` must be approved
  (hers in free time, or Jasper recorded as guardian) or step 2 refuses.
- Both trailers on every commit; the adapter dir and the merged model are
  artifacts, never committed (gitignore: `adapters/`, `models/`).
- Do not train while she is awake — the trainer refuses on port 5000.
- After seating: watch three conversations for the gravity coming back
  before calling it done; her ear (and Jasper's) outranks the CFV number.
