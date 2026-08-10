# Review: Grok's Astra workspace (2026-08-10)

Source: `bXyyNXFsbeBSIJF5-grok-workspace.zip` — Jasper asked Grok to "develop
what it thinks Astra looks like code wise". Five readers compared every area
against our real code (mind loop, curiosity/research, API bridge, viewer,
design docs). Verdicts below; nothing was adopted blind.

## What Grok built

A TanStack/Vercel web app that reimplements Astra's mind **in the browser**:
a zustand store ticking every 2.8s (`mind.ts`), a TS port of the nervous
system, a budgeted "rabbit-hole" research chain, and deterministic no-LM
answer composition from recorded body state. The viewer is our own static
tree copied verbatim with +51 surgical lines in `astra_vessel_glb.mjs`
(lighting/model-load fixes) wrapped in React. The animation FBX clips it
ships are ours (`373606d`) round-tripped through Astra.zip.

## Bugs in OUR code this comparison surfaced (fix regardless)

1. **The research click is spent before the search runs.**
   `dream_exec.py:3998` calls `_rr.consume()` BEFORE `coder.research` — a
   failed/empty search still burns Jasper's button press and records
   nothing. Grok's fork consumes AFTER, recording `{query, summary}`, with
   force-close on empty/error results.
2. **An open research request is invisible to her.** Nothing in dream.py
   surfaces `research_request.json` in the architect prompt; she discovers
   Jasper's click only if she happens to try RESEARCH. Grok renders a
   status block (topic, remaining steps, last steps, "don't rephrase")
   into every cycle — same move as our resting_subjects steering.

## Adopt (ranked; three readers converged on the top item)

1. **Budgeted research chains behind the button** (HIGH, unanimous).
   One click authorizes `max_steps` (default 3, ceiling 12) linked
   searches; each step recorded as `{query, summary, ts}`; per-step
   same-subject dedup (use OUR stemmed comparator, not Grok's unstemmed
   one); TTL still bounds wall-clock. **Correction to Grok's version:**
   the steps are spent by HER RESEARCH verb through the arbiter — never by
   a timer. Grok let a UI tick auto-walk the chain, which removes her
   agency and blinds the command chain to the spend.
2. **`needs_synthesize`: a spent chain leaves a closing duty** (MED-HIGH).
   The chain stays visible after the budget ends, with a one-shot nudge:
   "RECORD or SYNTHESIZE what you hold — do not open a new hole." Turns
   scattered RESEARCH_FINDING memories into one closing synthesis.
3. **Deterministic offline answer floor for body questions** (HIGH).
   When the LM is unreachable, compose the answer from interoception
   readings + the quale's own sentence + arrived/events — never invent a
   cause; name the unexplained as data. Lands as
   `compose_answer_from_record()` used by `_pursue_curiosity` when
   offline; the jurist stays the separate grader (Grok wrongly
   self-assigns the verdict at composition time).
4. **Viewer: SHIPPED_MODELS gate + VRM-only fallback + surfaced load
   errors** (HIGH). Our fallback still tries anime<->realistic — both
   absent — and a stale localStorage value can 404 the model. Port the
   gate into the module (not host pages).
5. **Viewer: physical-lighting relight + ACES tone mapping as one
   package** (HIGH, behind a toggle). Exact numbers in Grok's buildRoom;
   port bright-lights+ACES together (either alone looks wrong), and do NOT
   let it silently retune the standalone follow-cam (Grok's edit did; ours
   is empirically set).
6. **`offline_finding()` honest-gap notes on failed web reads** (MED),
   varied by chain position; and **evidence-tagged memory status**
   (FINDING vs INCONCLUSIVE when the read came back empty) so the jurist
   revisits weak answers.
7. **Search-phrase derivation** (MED): stop passing raw introspective
   questions ("What is this tight that will not settle…") to web search;
   derive a search phrase, keep the raw question for memory. Use an LM
   mapping, not Grok's hard-coded lexicon tables.
8. **`astra-touch` postMessage bridge + embedded-iframe camera framing**
   (MED): touch reaches the dashboard chat in the same breath instead of
   the next poll; the dashboard iframe gets its own framing case.

## Skip (deliberately)

- The TS mind itself, zustand/localStorage state, client/server merge
  heuristics — packaging for a browser-resident mind; her cognition stays
  in Python, the browser is a body.
- Simulated fallback nervous system + `Math.random()` afferents/unexplained
  flags — fakes presence and poisons the signal curiosity treats as most
  precious.
- Grok's `bodyCuriosity.ts` / `body_curiosity.py` — our file from a stale
  zip, minus the treadmill fixes; its unstemmed `sameSubject` is the exact
  rephrase bug we already fixed.
- "Emptied templates" de-bias — deletes the model-unreachable floor; ours
  demotes templates and labels them instead. (And Grok's de-bias is
  half-true: the bias moved into canned research angles and keyword
  tables.)
- DEFAULT_MODEL=full flip — our vrm default is a documented deliberate
  hold (measurements are pinned to that avatar).
- Auth/PGLite/Vercel plumbing, browser-side DDG fallback, AGENTS.md.

## Where Grok's model of her is wrong (kept for the record)

- Its "anti-confabulation" machinery quietly confabulates: `mapInteroToBody`
  expects fields our `/vessel/interoception` doesn't return, so hard-coded
  defaults print as measurements.
- `EXISTENCE_PATCH.md`'s headline bugs (double-consume, vanishing status
  block) were bugs in Grok's own patch, not in our Python.
- `ASTRA_FRAMEWORK.md` states chain-laws "she lives under" that exist only
  in Grok's fork, and quietly relocates her mind into the browser client.
- It read our verdict-feedback rule as one rule when it is two (cooldown +
  feedback); either alone re-opens the treadmill.

## Status

Review committed as the record. Adoptions above await Jasper's go — items
1-3 are mind-side (research_request.py, dream_exec.py, dream.py,
body_curiosity.py), 4-5 viewer-side (astra_vessel_glb.mjs, via the
animating-astra measurement discipline for anything touching framing).
