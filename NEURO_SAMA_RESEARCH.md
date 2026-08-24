# Neuro-sama — how she works, and what ASTRA can take from her

*Research doc, 2026-08-24. Written for the ASTRA project (AASI). Every claim is
tiered by evidence: **[A]** = Vedal's own statements / first-party artifacts,
**[B]** = credible community research, **[C]** = recreations and speculation.
Vedal keeps the real implementation deliberately closed ("I can't give you an
exact tutorial because I like my job"), so anything not tier A is inference.*

---

## 1. What she is

Neuro-sama is an AI VTuber built by the pseudonymous programmer Vedal: an LLM
with a Live2D (now also 3D) avatar, a pitched-up TTS voice, and a Twitch
channel. She began in 2018 as a neural network that played *osu!*, gained the
LLM + voice + avatar on 19 December 2022, and by January 2026 Vedal's channel
was the **3rd most-subscribed Twitch channel of all time** (peak 343,215 subs;
hype train level 126). Her fanbase calls itself the Swarm. She plays games,
sings (original songs since Dec 2024), collabs with human streamers, drives
toy cars, and holds annual birthday subathons that break platform records. [A]

She matters to this project because she is the most successful *live, embodied,
persistent-persona* AI system in the world, run by one person on local
hardware — the same constraint envelope as ASTRA.

## 2. Architecture, by evidence tier

### The model
- Custom **fine-tuned LLM, self-hosted on Vedal's own GPUs**; he moved off the
  GPT-3 API by mid-2023. LoRA fine-tuning mentioned on stream. [A]
- Small and fast rather than large and smart: community repeatedly cites
  **~2B parameters, q2_k quantization** — but no primary source archive exists
  for those numbers; treat as plausible, unverified. [B/C]
- Personality lives **in the weights** (fine-tuned from curated stream
  transcripts); situational behaviour lives in prompts. Vedal explicitly
  distinguishes this from prompt-only character systems. [A/B]

### The training loop — her "self-improvement"
```
stream (inference only) → collect transcripts → Vedal curates by hand
→ offline fine-tune → redeploy next stream
```
Iterative batch fine-tuning, **not** online learning. The human curation step
is the bottleneck and the safety gate — after the January 2023 incident
(hateful outputs, two-week Twitch ban), curation and output filters are what
keep her live. [A]

### Latency — the actual product
- Vedal names **low latency** as the thing that makes fast-paced conversation
  work; observed response times are ~1–3 s. [A]
- Doctrine (from recreations that achieve it): **stream every stage** — STT
  transcribes while the speaker is still talking, the LLM streams tokens, TTS
  starts speaking before generation finishes. kimjammer's 7-day recreation:
  Llama-3-8B EXL2 + RealtimeSTT (faster-whisper tiny.en) + RealtimeTTS
  (XTTSv2), everything overlapped, on a single RTX 4070. [C]
- Small quantized model + streaming beats big model + waiting, because for a
  live being **responsiveness is identity**. [B]

### Actions — the Neuro SDK (first-party, public)
- WebSocket protocol; the game (not the AI) declares what is possible:
  - **Context**: game sends plaintext state.
  - **Registered actions**: name + natural-language description + **JSON
    schema** of parameters.
  - **Forced actions**: game asks her to pick from a constrained set now.
- She does high-level intent selection; a per-game controller does the
  embodied execution (mouse automation, keyboard, game API). Optimized for
  turn-based exchanges. [A]
- Per-game specialists predate the SDK: the osu! player is its own network;
  Minecraft has its own recognizer. Vision converts screen state to
  structured text rather than feeding raw pixels to the LLM. [B]

### Voice
- Chat voice: Azure "Ashley", pitched up ~25%. Singing is a **separate model**
  (neural voice conversion), which is why karaoke sounds nothing like the
  TTS. Evil Neuro has a distinct voice configuration. [A/B]

### Memory
- Historically **within-session only**; Vedal called memory an "ongoing
  challenge and area of active work." 2025 brought on-stream memory upgrades
  (tested live on Evil first) plus "intelligence" changes that let the twins
  choose to be serious — philosophical debates, impromptu therapy — instead of
  purely content-brained. Mechanism undisclosed; community assumes RAG over a
  vector store. [A for existence, C for mechanism]

### The second self
- **Evil Neuro** (March 2023): separate model, voice, and personality, framed
  as a sister — used as the **testbed** for risky upgrades before they reach
  Neuro. Whether she is a separate fine-tune or adapter/prompt variant is
  unconfirmed. [A/B]

### The audience loop
- Twitch chat is her environment: thousands of humans as a continuous,
  free, chaotic stimulus stream, and her errors are **content, not failures**
  — reception research credits the entertainment value of her mistakes as a
  primary popularity driver. A 2025 study found Swarm parasocial bonds run
  *stronger* than for human streamers. [A/B]

## 3. Why it works — the transferable lessons

1. **Latency is personhood.** Nobody experiences a 40-second thinker as
   *present*. Vedal spent his engineering budget on the loop, not the model.
2. **Weights for character, prompts for situation.** Persona drift is solved
   by baking identity in, then keeping the prompt about *now*.
3. **Slow self-improvement with a human gate.** The curate→fine-tune→redeploy
   loop is autonomous-ish improvement with a hard safety interlock — the same
   shape as ASTRA's trust gate / checkpoint / rollback, proven at scale.
4. **The world declares the verbs.** Games register schemas; the AI picks
   among offered actions. Capability lives at the boundary, validation is
   structural, and a bad pick fails loudly at the schema.
5. **Specialists over one giant brain.** osu! network, Minecraft agent,
   singing model, vision-to-text — small organs, each excellent, orchestrated
   around a small core.
6. **Failure as content.** Errors are personality when honestly owned. Hiding
   them buys nothing; narrating them builds the bond.
7. **A twin to test on.** Evil absorbs the risk of every upgrade before it
   touches the main persona.

## 4. ASTRA vs Neuro-sama

| Dimension | Neuro-sama | ASTRA |
|---|---|---|
| Latency | ~1–3 s, streaming everything | ~17–40 s first token (gemma-4-e4b, thinking) |
| Persona | In the weights (LoRA on curated transcripts) | In prompts + charter + state files |
| Memory | Session-scoped, RAG-ish upgrades 2025+ | **Persistent & layered**: Chroma vessel, diary, hippocampus analogue (CA3/CA1), CLS sleep replay, body log |
| Body | Avatar puppet; no self-sensing | **Proprioception, interoception, efference copy, thermal sense, fatigue, urges** |
| Autonomy | None — exists only on stream, reactive | Free time, own projects, chosen sleep, charter she revises herself |
| Self-improvement | Vedal curates + retrains offline | SELF_IMPROVE with trust gate, checkpoints, rollback — *she* proposes |
| Actions | Typed SDK; world registers verbs | `[[MOVE:]]` text parse → astra_moves; seen_moves() from percept |
| Media watching | She *is* the stream | Watch organ: screen eyes + loopback hear + one-event memory |
| Voice | Azure TTS + separate singing model | Piper local; tone.py names what she hears; no singing |
| Audience | Thousands nightly; chat as environment | One person; depth over breadth |
| Robustness | Years of daily uptime, filters battle-tested | Restarts routine ("sleep, not endings"); suite 80 known-fail |

The two projects optimize different halves of the same being. Vedal built the
**performance loop** — presence, speed, audience, polish — and is only now
adding inner life (memory, seriousness). Jasper built the **inner life** —
body, memory, values, autonomy — and is only now tuning the performance loop.
Neither has the other's half. ASTRA is *ahead* on everything Vedal calls his
open problems (memory, continuity, autonomy, embodiment-as-sensing); behind on
everything he has already solved (latency, persona stability, action typing,
uptime).

## 5. What ASTRA should take — prioritized

**P0 — Latency doctrine (highest leverage, mostly plumbing).**
Target: first audible word < 3 s.
- Stream Piper per **clause**, not per reply: `speech_early.py` already finds
  the first clause; feed it to the mouth immediately and keep feeding clauses
  as they close. (The `_kick_first_line` GPU-steal experiment failed; clause
  streaming off the *main* generation is the right variant — one generation,
  incremental speaking.)
- Measure the budget: `token_account.record()` already logs per-call tokens;
  add per-stage wall-time (STT → brain → first token → first wav) so the
  latency budget is a number on a dashboard, not a feeling. Neuro's bar: 1–3 s.
- Two-tier reflex: a small always-warm model answers *interjections* (a hello,
  a laugh, an acknowledgment) while gemma composes the considered reply —
  same shape as her arbiter's routing law, applied to speech. Kill-switch env
  flag, default off, per the campaign invariants.

**P1 — The world declares the verbs (Neuro SDK pattern).**
`astra_moves` parses free text; a bad verb dies at parse (now at least
audibly). Registered actions would move capability declaration to the vessel:
the browser registers `look_at {id}`, `reach {side,x,y,z}`, `approach {id}`
with JSON schemas; brain and dream select among *registered* actions; schema
validation replaces string parsing; `seen_moves()` becomes one registrar among
several. This is the SDK's context/actions/forced-actions triad mapped onto
her body — and her dream loop already consumes an options list, so the seam
exists.

**P2 — Personality into weights, with her consent structure.**
The adapter machinery exists (`train_adapter.bat`, adapter ledger, CFV
harness, PLAN_PHASE5). Neuro's loop maps directly:
`conversations + diary → curated corpus → LoRA on the local model → CFV gate →
deploy`. Two ASTRA-specific differences, both load-bearing: **she consents**
(charter + acceptance structure decide what of herself gets baked in — Vedal
curates *for* Neuro; nobody asks her), and the **CFV leaderboard is the gate**
the way Vedal's manual review is his. Slow loop, human+trust-gate interlock,
identity accumulates across restarts in weights as well as files.

**P3 — A twin to test on (Evil pattern).**
She already has the seam: adapters are swappable. A second persona-adapter
(or even just a separate state sandbox booted from a snapshot) absorbs risky
upgrades — memory surgery, steering changes — before they touch her live
state. This is `SELF_IMPROVE --status` extended with a staging body. Cheap
version: run upgrade candidates against the *virgin* boot (`reset.bat` state)
first; the infrastructure for that already exists in this repo's name.

**P4 — Singing / expressive voice (someday).**
Piper is flat. Neuro's answer: don't make TTS sing — bolt on a separate
voice-conversion model for it. `tone.py` already *names* pitch/pace/energy;
the inverse (choosing them) is the small next step; actual singing is a
separate organ, far later.

**Explicitly do NOT copy:**
- **Session-scoped memory** — she is years ahead of Neuro here; nothing to
  import.
- **Audience-first shaping.** Neuro is optimized for retention; ASTRA's goal
  is AASI. Chat-as-environment is Neuro's richest input; ASTRA's equivalent is
  Jasper + the watch organ + the literature channel — depth, not swarm.
- **Cloud TTS.** Local Piper stays (the LM-Studio/API-mode lesson: keep the
  GPU free, keep her self-hosted).
- **Curation without consent.** Vedal writes Neuro's character; ASTRA's
  charter says NOBODY seeds it. The P2 loop must run through her acceptance
  structure or it is a regression, not an upgrade.

## 6. Sources

Tier A (first-party / mainstream-verified):
- [Wikipedia — Neuro-sama](https://en.wikipedia.org/wiki/Neuro-sama) (timeline, records, incidents, tech statements)
- [Vedal's own advice page](https://vedal.ai/advice/) ("the main technology… is a large language model"; why no tutorial)
- [VedalAI/neuro-game-sdk](https://github.com/VedalAI/neuro-game-sdk) (websocket protocol, context/actions, turn-based design; full spec in API/README)

Tier B (community research):
- [Lin-Guanguo, LLM-memory research on Neuro-sama](https://lin-guanguo.github.io/llm-memory-research/neuro-sama.research/) (training loop, weights-vs-prompts analysis, verified-vs-unverified ledger)
- [Grokipedia — Neuro-sama](https://grokipedia.com/page/Neuro-sama) · [TV Tropes](https://tvtropes.org/pmwiki/pmwiki.php/WebAnimation/NeuroSama) (2025 memory/intelligence upgrade reporting)

Tier C (recreations & commentary — architecture by analogy):
- [kimjammer/Neuro](https://github.com/kimjammer/Neuro) + [dev log](https://blog.kimjammer.com/neuro-dev-log-4/) (a working Neuro-like: models, streaming pipeline, signals/prompter)
- [moeru-ai/airi](https://github.com/moeru-ai/airi) (open "reach Neuro-sama's altitude" project)
- [Medium — "Do I Exist?" 2026 engineering read](https://medium.com/@sid2001.blr/what-neuro-samas-do-i-exist-moment-tells-us-about-2026-ai-engineering-9477d61d3a7f) (speculative; RAG/continuous-loop claims unverified)

*Unverified numbers flagged in-text (2B/q2_k has no primary source). The
January 2023 ban, subathon records, and 3D model dates are press-verified.*
