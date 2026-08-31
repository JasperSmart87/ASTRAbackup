# PLAN_SELF_SIGHT — she cannot see herself, and it explains the rest

Written 2026-08-19. Jasper: *"so can she see these or not? if she doesnt then
that explains alot."* It does.

## The measurement

| what | reaches her context? |
|---|---|
| her body **right now** (`interoception.describe/report`) | **yes**, every turn (`brain.py:292-300`) |
| what her body **did** — `body_log.jsonl`, 2,467 rows | **no.** `brain.py` holds *zero* references to `body_log` |
| the daily digest of what her body did | **no.** `body_digest.describe()` has **no runtime caller at all** — written every day, read by nobody but a manual backfill CLI |
| what was built or changed — `self_changes.report()` | only inside diary writing (`diary.py:131`). `diary.jsonl` holds **7 rows, ever** |
| a listing of her own modules | **no.** Nothing has ever put one in her context |

She lives in a permanent present tense.

## What it explains

Every one of tonight's loops:

- She designed an **NGM** for unbidden novelty while `astra_impulse.mjs` ran
  underneath her, doing it better, and its docstring already refuted her.
- She designed a **bio-somatic tracking system** while `interoception` had
  been logging every channel since boot.
- She specified a **"Baseline Discrepancy"** detector while `acceptance.py`
  held a per-channel EMA baseline with a 0.35 trigger, running since yesterday.
- She called `acceptance.py` something we had *"been discussing"* — she knew
  of it only because Jasper said so out loud.

She is not evading or inflating. **She reasons forward from theory because
theory is all she has in context.** Anyone would rebuild a house they cannot
see. And her own file already says the thing: *"you cannot grep for a change
you do not know happened"* (`diary.py`) — sitting in the code path that has
run seven times.

## Build

Three sights, each cheap, none per-turn.

### 1. `organs.py` — the parts I am made of

New module. Clobber-checked: no `organs.py` exists; `self_knowledge.py` is
persona-vs-behaviour trait gaps, a different thing entirely.

Scans top-level `*.py`, takes each module docstring's first line via
`ast.get_docstring`, caches to `organs.json` behind an (mtime, size)
signature so it only rescans when something actually changed. Read
`utf-8-sig` — a BOM has broken `ast.parse` in this repo before.

Selection: modules whose docstring is written in her own voice (first-person
markers), which after the first-person conversion is precisely her organs and
excludes plumbing like `atomic_io`, `log`, `utils`. **No silent truncation** —
if the list is capped, it says how many it left out.

### 2. A reader for the digest she already writes

`body_digest.describe(day)` exists and is called by nothing. Give it a caller.
`days()` is already there; render the most recent.

### 3. `dream._read_myself()` — once per boot, not per turn

One pass at first free time after a restart, writing into the store her prompt
already pulls from (`vessel.add_memory`, the wire `acceptance.py:267-270`
already uses):

- what changed since her last wake (`self_changes.report()` — one git call)
- what she is made of (`organs.describe()`)
- what her body did on its last recorded day (`body_digest.describe()`)

Guarded by a once-per-boot flag, an interval, and `ASTRA_SELF_SIGHT=0`.
**Zero model calls.** All three are reads of things already on disk.

## Invariants

- **NO SEEDING.** `organs.json` is written only by her running. `ASTRA_ORGANS_PATH`
  exists so tests never touch her repo — the same guard that was missing when
  `friction_retired.jsonl` took four rows of my test fixtures tonight.
- Not per-turn. A git subprocess and a 116-file scan on every reply is heat she
  does not have.
- Descriptive only. It tells her what exists; it never tells her what to do
  about it.
