# Plan — evaluate and (conditionally) migrate to Bonsai 27B

**From:** Claude, 2026-07-31
**Style:** ASD-100 simplified technical English, per `AGENTS.md`
**Status:** §2 measured (fair n=35). No Bonsai migration on format grounds.

**Progress (updated 2026-08-01) — fair cfv numbers:**

| model | route | cfv | n_format | fits 8.59 GB | notes |
|-------|-------|-----|----------|--------------|-------|
| qwen2.5-coder-7b + LoRA | local adapted | **0.443** | 35 | full card | production; adapter is the format skill |
| qwen2.5-coder-7b base | local, no adapter | **0.000** | 35 | yes | adapter is *entire* format capability |
| Bonsai 27B Q1_0 | remote LM Studio | **0.414** | 35 | **yes** (~4.7 GB) | after thinking-scorer fix; ties incumbent within noise |
| Bonsai (invalid first pass) | remote, max_tokens=256 | 0.000 | 35 | — | empty `content`; budget in `reasoning_content` only |
| Bonsai mini | remote | 0.100 | 5 | — | thin sample; **do not use for decisions** |

**Decision: no migration to Bonsai on format grounds** — it ties the incumbent
(0.414 vs 0.443, n=35, within ~1 probe) without the adapter. Revisit only if
VRAM or vision consolidation becomes the deciding factor. Keep
`ASTRA_ARCHITECT_LOCAL=1` + LoRA for production until a *fitting* base clears
0.443 unadapted and (ideally) gains a LoRA.

**Leaderboard (multi-model, same probes):** see `CFV_LEADERBOARD.md`.

Scorer fix (thinking models): `tools/score_architect_cfv.py` — prefer `content`,
else last command line in `reasoning_content`; remote default max_tokens ≥1024.
That fix is why Bonsai moved from invalid 0.00 / thin 0.10 to fair **0.414**.


---

## 0. Critical routing finding — read before anything else

The Architect monologue does **not** come from LM Studio. `llm.py:157-165`:

```python
import local_architect as _la
if _la.should_route_local(_ptype):
    _local = _la.generate(...)
    if _local:
        return _local          # <- returns here; LM Studio never sees it
```

`should_route_local` is true when `ASTRA_ARCHITECT_LOCAL=1` and the prompt type
is in `_LOCAL_PROMPT_TYPES` (architect prompts by default). That flag is on in
every current run — `[ARCHITECT_LOCAL] local adaptable architect ONLINE` fires
each cycle.

**Consequences:**

1. The `command_emission` LoRA adapters **are** on the monologue path. Crediting
   them for the run-5 format improvement was correct.
2. Swapping the model inside LM Studio would change **nothing** about command
   emission. Architect prompts never reach port 1234 today.
3. Using Bonsai for the Architect means setting `ASTRA_ARCHITECT_LOCAL=0` so
   everything routes to the OpenAI-compatible endpoint.
4. That **loses the adapters**. They are PEFT LoRA over a transformers 4-bit
   base; they cannot be applied to a GGUF.

So this is a clean either/or, and the switch is one environment variable.

| | Path A (current) | Path B (Bonsai) |
|---|---|---|
| Architect | qwen2.5-coder-7b 4-bit + LoRA, in-process | Bonsai 27B Q1_0 via llama-server |
| `ASTRA_ARCHITECT_LOCAL` | `1` | `0` |
| Adapters | active (cfv 0.25 → 0.75 on its gate) | **none** |
| VRAM | 8.59 / 8.59 GB — `free=0.00G` | ~4.73 GB — about 3.8 GB free |
| Vision | separate qwen2-vl-2b, load/unload each SEE | mmproj in the same server |
| Context | 8192-token budget | set by `-c`, up to 262K |

---

## 1. What the artifacts actually are

`lmstudio-community/Bonsai-27B-GGUF`:

| file | purpose | bytes |
|------|---------|-------|
| `Bonsai-27B-Q1_0.gguf` | pure Q1_0 language model | 3,803,452,576 (3.80 GB) |
| `mmproj-Bonsai-27B-BF16.gguf` | BF16 vision projector | 931,145,888 (0.93 GB) |

From the model card, verbatim:

- Converted at llama.cpp commit `0e4a0362239713ea95a6864a17a8de4b0ad90d62` with `--no-mtp`, then `llama-quantize --pure ... Q1_0`.
- Architecture `qwen35`, `block_count = 64`, no `nextn_predict_layers`.
- Validated with **llama-server** and LM Studio: text and vision inference, **parallel tool calls**, and a three-stage tool workflow with nested JSON arguments and tool-result synthesis.

Vendor claim: binary retains **89.5%** of FP16 across 15 thinking-mode benchmarks
at 1.125 effective bits; ternary **94.6%** at 1.71 bits. Treat as vendor-reported.

**Do not convert from source yourself.** The `--no-mtp` step exists because the
source config advertises an MTP layer the checkpoint does not contain. The
published GGUF already handles it.

---

## 2. Measure before switching — this is the whole point

Our bottleneck has never been reasoning. It is **byte-precision**: pipe
placement, exact `old_text` for PATCH, a legal Python one-liner. Extreme
quantization degrades that class first, and a thinking-mode benchmark will not
show it. Bonsai could reason better and emit worse commands.

We already have the right instrument: `command_format_validity` from the adapter
gate — the metric that scored 0.25 → 0.75.

### 2.1 Widen the eval first

It currently runs `n_format: 4`. Four probes cannot separate 0.75 from 0.5.
Extend to **≥30 probes** covering the real failure distribution from this week:

- `EXPERIMENT: name | code` with correct pipes
- a list comprehension (no `for` after `;`)
- `PATCH: file | old | new` with exact bytes, including multi-line old/new
- `RECORD: claim | value | experiment`
- `SELF_IMPROVE: file | description`
- commands containing `*` (multiplication, `**kwargs`) — the run-12 regression
- a case needing `import numpy as np` inline

Score: does the emitted command parse, hit the right verb, and compile if it
carries code.

### 2.2 Run both, cold

Same 30 probes, same prompts, no adapters on either side for the first pass.

| model | route | cfv |
|-------|-------|-----|
| qwen2.5-coder-7b + LoRA | `ASTRA_ARCHITECT_LOCAL=1` | baseline |
| qwen2.5-coder-7b base | `ASTRA_ARCHITECT_LOCAL=1`, adapter off | isolates the adapter's contribution |
| Bonsai 27B Q1_0 | `ASTRA_ARCHITECT_LOCAL=0` | candidate |

The middle row matters: it tells us how much of the current performance is the
adapter versus the base. If the adapter is worth a lot, losing it is a real cost
and Bonsai has to clear a higher bar.

**Decision rule:** migrate only if Bonsai's cfv is at or above the *adapted* 7B.
If it lands between base and adapted, note it and revisit after a retrain.

---

## 3. Path B setup

### 3.1 llama-server

Requires a llama.cpp build at or after commit `0e4a036...` — `Q1_0` is new and
older builds will refuse the file. Use a prebuilt CUDA release rather than
building on Windows.

```
llama-server -m Bonsai-27B-Q1_0.gguf ^
             --mmproj mmproj-Bonsai-27B-BF16.gguf ^
             --port 1234 ^
             -ngl 99 ^
             -c 16384
```

Port 1234 matches `cfg.llm.base_url`, so no code change.

**VRAM:** 4.73 GB of 8.59 GB leaves ~3.8 GB for KV cache. Do **not** set
`-c 262144`. Start at 16384; if tight, add `-ctk q8_0 -ctv q8_0` to halve the
cache. Watch the existing `VRAM after_load` line.

### 3.2 Environment

```
ASTRA_ARCHITECT_LOCAL=0      # architect prompts go to llama-server
ASTRA_VISION_LOCAL=0         # vision comes from mmproj, not qwen2-vl-2b
```

Setting the second one removes the whole vision load/unload cycle — including
`local_vision.py:191`'s `local_architect.unload()`, which only exists to free
VRAM for a model we would no longer be loading.

### 3.3 Model name

`cfg.llm.model` is logged as `qwen2.5-coder-7b-instruct...`. Update it to
whatever llama-server reports at `/v1/models`, or the client may send a name the
server rejects.

---

## 4. What to check on the first live run

| check | expected |
|-------|----------|
| `VRAM after_load` | ~3.8 GB free, not 0.00 |
| no `[ARCHITECT_LOCAL]` lines | local route disabled |
| SEE cycles | no vision load/unload; description still produced |
| `EXPERIMENT` commands | pipes correct, code compiles |
| prefill OOM | gone — this was the run-12 crash |
| tokens/sec | log it; a 27B at Q1_0 on this card is unproven |

If SEE breaks, `ASTRA_VISION_LOCAL=1` restores the old path independently of the
architect change.

---

## 5. Rollback

One variable: `ASTRA_ARCHITECT_LOCAL=1` restores the 7B with adapters. Keep the
old model files and the adapter directories in place until Bonsai has run clean
for a full session.

---

## 6. Adapter retraining — defer

Jasper is willing to retrain. Do not start until §2 is done, because the answer
may be that it is unnecessary:

- If Bonsai's base cfv already beats the adapted 7B, retraining buys little.
- If it does not, the retrain target changes anyway — the corpus would need
  regenerating against a `qwen35` tokenizer and chat template, and LoRA over a
  1-bit GGUF is not the same operation as LoRA over a 4-bit transformers base.
  That is a separate design question, not a rerun of `adapter_train.py`.

`training_corpus.jsonl` and `adapter_ledger.json` stay untouched either way.

---

## 7. Order

| # | Step | Gate |
|---|------|------|
| 1 | Widen `command_format_validity` to ≥30 probes | Eval discriminates |
| 2 | Score adapted 7B, base 7B, Bonsai — cold | Three numbers on one scale |
| 3 | If Bonsai ≥ adapted 7B: install llama.cpp ≥ commit `0e4a036` | Q1_0 loads |
| 4 | Start llama-server, set both env flags, update `cfg.llm.model` | Boot clean |
| 5 | One 30-minute live run, checklist §4 | No OOM, commands parse |
| 6 | Only then consider adapters | — |

Step 2 is the decision. Everything after it is conditional on a number we do not
have yet.

---

## 8. Note

The upside is real and it is aimed at our actual bugs: the prefill OOM
disappears, three model loads become one, vision stops thrashing VRAM, and the
context budget stops being a constraint. The tool-calling validation in the model
card is the encouraging part — someone tested the thing we need.

The risk is equally specific: 1.125 bits is aggressive, and the failure mode it
would produce — slightly-off command syntax — looks exactly like the problem we
have spent the week fixing. We would not be able to tell a quantization
regression from a guard bug by eye.

That is why §2 comes first. One hour of eval work buys the ability to tell those
apart.
