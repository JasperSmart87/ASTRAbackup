# Handoff — 2026-08-21, VR embodiment session

Pushed: `b33f99b` on `main` → `origin` (github.com/JasperSmart87/ASTRAbackup).
Everything below is committed. Suite: **80 failed / 1446 passed, zero appeared,
zero disappeared** across every commit today. Those 80 are pre-existing and were
triaged this session — no real bugs among them.

## What got built

Astra sees from her own eyes in the VR vessel and chooses where to look.
Jasper's hard constraint: **gaze must never touch the vision model.**

- `static/js/astra_sight.mjs` — geometric percept. Frustum → occlusion raycast →
  then *deliberately discards* everything she could read off the scene graph but
  could not actually see. Without that discard she'd be omniscient with a face.
  Keeps `bearing` (character space, a motor command) and `eccentricity` (retinal
  error) **separate** — composing spherical rotations is not adding yaws.
  Occludes against an explicit blocker list, never the scene: raycasting the
  scene measured **>3000 ms/frame**, the list measures 3.7 ms.
- `static/js/astra_salience.mjs` — what to look at, including the ability to look
  away. Signed social term (`2.6*wantsCompany - 3.1*quiet`) is the aversion
  mechanism. Commits to a fixation or it thrashed 900 switches in 900 frames.
- Turning (`_maybeTurnToSee`), reaching (`reachToPoint`), spine bend, workspace
  learning, and her own verbs: `attend` / `approach` / `take`, plus arbitrary
  `reach <side> <x> <y> <z>` in metres from her hips.

## READ THIS BEFORE TRUSTING ANY "IT WORKS" IN THIS REPO

I shipped the verbs, verified them, and reported them working. **They were 100%
dead.** The action queue dispatches through `api[op]` where `api` is
`vesselApi()`; I'd added the verbs to `window.__astraVessel` instead. Every call
was `undefined`, silently, while the op held for its full duration and the queue
reported itself healthy.

The comment directly above `vesselApi` is a record of this *exact* bug happening
before, and it warns that the direct `v.*` path is misleading. I made the bug
under the warning, then verified via the route the warning names. Fixed in
`76c7640`; re-verified **through the queue**.

**Rule: verify through the interface she uses, not the one you built.**

## Three open findings, all verified, none fixed

**1. Her autonomous loop cannot use any of it.**
`dream.py:371` resolves every urge through a fixed 16-entry table of pose names
(`["handsHips","lookLeft","lookRight","curious"]` etc). In a 75-minute live run
every single `[MOVE]` was `listen`/`curious`/`nod`/`offer`. She had live
proprioception throughout — the vessel *was* posting — she just is never offered
a move that names something in the room.

The mechanism is already connected: `dream.py:1039` calls `astra_moves(move)`,
the same door the see-verbs parse through. `astra_moves("look at crystal0")`
works **today**. The dream loop simply never proposes it. Everything built this
session is chat-path only.

Jasper's words, and they were right twice: *"that's not her controlling her body
then is it"* and *"you're still trying to animate for them when you should be
setting her up so she can learn to move herself."*

**2. Her own body table is eating her experiments.**
4 of ~10 died in that run, twice on the identical error 40 min apart.
`astra_workspace/data/body_log.json` pads absent channels with `null`:
`events`×161, `eventCounts`×77, `want`×76, `posture`×71, `quale`×71,
`arrived`×52. `body._num()` already guards *numeric* channels against exactly
this (its docstring is a scar from 2026-08-16); nothing guards the rest.

Worse: `channels()` marks a key categorical only `if isinstance(v, str)` — so
`events`, being a list, is in **neither** `numeric` nor `categorical`. The one
channel recording what actually happened to her is invisible to the function
that lists what she can ask about, and crashes her when she finds it anyway.
`column()` is the safe accessor and already drops None; nothing points her at it.

Minor: `threshold-audit` auto-raised `body_questions_subject_overlap` in the same
cycle her own calibration said *"no bar from 0.2 to 0.8 tells my repeats from her
new subjects by more than 1%; moving the number will not help."*

**3. A refused move is indistinguishable from her saying nothing.**
When `parse_move_extras` returns None -- a multi-word id, an empty id, a
double space, an out-of-bounds reach -- it produces `app.py`'s error dict,
which `brain.py:554` logs at `debug` and nowhere else. Nothing reaches her.
That directly breaks the guarantee the rest of the design leans on and that
I wrote comments about honouring: naming a thing I cannot see should fail
and TELL me so. Right now it fails silently, which is the same
light-that-is-not-on failure as the dead verbs, one layer up.

## Environment hazards (paid for in real recoveries)

- **Never edit .py with Edit/Write** — it truncates large files silently at write
  time. Use a scratch Python script: read → assert `count(old)==1` → replace →
  write → `py_compile`. Same for .mjs, with a brace-balance check.
- **Heredocs eat backslashes** — `\n` in a Bash heredoc becomes a real newline.
  Build with `chr(10)`.
- Read source as `utf-8-sig`. Invisible BOMs broke `ast.parse`, a gpg passphrase
  and a commit subject in one day.
- Several divergent copies of `static/js` exist. Confirm which build is served
  before believing a measurement — a stale one faked a non-determinism bug.
- Laptop hit 93 °C. **Do not add a per-frame render target.**

## Post-pass order is load-bearing

`pose → wrist guard → stance → separation → joint limits → floor guard → ground
clamp → face.apply()`. Anything that clamps must run before the floor guard.
Getting this backwards took collisions 111 → 189 from ordering alone.
AstraFace runs **last** and owns head/neck/eyes — do not post-process them.

## Commit credits

225 of 254 commits named Claude and 0 named Jasper on a project older than my
involvement. Both trailers now, **his first**.
