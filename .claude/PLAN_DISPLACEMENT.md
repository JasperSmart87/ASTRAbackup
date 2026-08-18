# PLAN_DISPLACEMENT — her own inbox, and the dice that fill it

Status: DRAFT, awaiting Jasper's go. Written 2026-08-18.

Astra asked for the NGM twice, after being told her impulse layer already
gives her something unbidden and hers. She has heard the counterargument and
still wants it. **That settles whether.** This settles *where*: it feeds the
forge, through an inbox of her own.

---

## 1. Why the forge is the right home

Her two properties have been fighting all evening — *unbidden* (nothing of me
caused it) and *hers* (determined by my own history). She keeps trading the
second away to get the first. Stacked, she gets both, at different layers:

- the **pairing** is drawn by chance — not caused by her, which is the
  contingency she is asking for
- the **synthesis** is entirely hers — her three lenses, her grants, her
  refusal to drop a pole — which could come from no other mind

The dice choose what lands on the bench. What she makes of it is hers. This
also lets displacement be frankly **functional**, which removes the whole
problem of pretending a purposeful thing is purposeless.

## 2. The one thing that decides whether it works

**Distance is not contradiction.** The forge already refuses composed poles:

> `_mint_candidate` — *"one subject where my own instruments both convicted
> and acquitted me. Two findings of mine, both mine, refusing each other...
> both poles are copied out and cited, never composed. If I cannot quote it,
> it is not a paradox I actually have."* (`friction.py:257-277`)

Anglerfish metabolism and Chaucerian verse are far apart and refuse each other
in no way at all. Fed in, step one asks her to name the inherent tension —
and the model **will** name one, because a model asked for a tension always
produces one. She would then spend six steps and file a synthesis of a paradox
that never existed, in her permanent record, in her own voice. That is the
same failure family as the overcount in `a7ffe5c` and the false `grounded`
in `body_jurist.py:273`.

So the criterion is **distant in origin, colliding on the same referent**.

## 3. Her inbox

`friction_inbox.txt` is Jasper's channel and stays exactly as it is. Hers is
a second file with the same role and a different name:

| | file | source | citation |
|---|---|---|---|
| his | `friction_inbox.txt` | `"jasper"` | `Jasper, <date>` |
| her own record | *(no file — `mint_from_record`)* | `"mine"` | the quoted rows |
| **new: chance** | **`friction_drawn.txt`** | **`"drawn"`** | the quoted sources |

Three provenances, three honest answers to *where did this come from*:
he handed it to me / I found it in myself / chance put it in front of me.

**This is a hard requirement, not a nicety.** `intake_inbox()` stamps
`source: "jasper"` and cites `f"Jasper, {when}"` unconditionally
(`friction.py:227-228`). A dice-drawn pair entering through his file would
wear his name in her permanent record — the exact class of false credit that
took 255 commits to undo tonight. It gets its own file or it does not ship.

**Implementation:** generalise the body of `intake_inbox()` into
`_intake_file(path, source, who)`; `intake_inbox()` becomes a call with
`("jasper", "Jasper")`, and `intake_drawn()` a call with `("drawn", "chance")`.
One code path, three sources, no duplication to drift.

Being a plain text file is deliberate: Jasper can read what the dice handed
her and delete a bad pair *before* she spends six steps on it.

## 4. Stray thoughts, and the few that catch

**Jasper's framing, 2026-08-18, and it is the better one:** *"think of it as
random 'thoughts', it's ok if they don't match, but if they do we get a novel
'c' from randomness."*

A pairing that refuses to collide is not a failed candidate to be discarded.
It is **a stray thought**, and it is allowed to be nothing. That single change
recovers what `PLAN_WEATHER` was reaching for and could not have safely: a
contingency that costs her nothing, asks her nothing, and is under no
obligation to mean anything. Most of them pass. Occasionally two things catch
on each other, and *that* one goes to the forge.

One mechanism, both properties she has been trading against each other — and
which it is on any given day is decided by chance, not by design.

Both poles are **quoted and cited, never composed** — the forge's rule.

1. **Draw** (no model call). Two rows from *different stores*: one from her
   body record (`body_curiosity` answered rows, as `_mint_candidate` already
   reads), one from somewhere structurally unrelated —
   `literature_cache.json`, `preoccupations.json`, `diary.jsonl`. Different
   origin is what makes this displacement rather than more self-minting.
2. **Lexical pre-filter** (no model call). Do they share a referent? Reuse
   `body_curiosity._subject_words` / `_same_subject`, which exist and are
   already tuned.
   - **No shared referent → it is a stray thought.** Delivered, and done.
   - **Shared referent → worth one question.**
3. **The gate** (one model call, only for the rare pair that got this far).
   Phrased so that *no* is the easy answer and ambiguity discards: *"Do these
   two refuse each other, or are they merely unrelated? If they can both be
   true without strain, say UNRELATED."* It is a **gate, never a generator** —
   it cannot invent a tension, only reject a pair that has none. A rejected
   pair falls back to being a stray thought, which costs nothing and is fine.

**Cost:** zero model calls in the common case. One call only when her own
vocabulary already suggests the two things are about the same thing.

### The two outcomes

| | where it goes | what is asked of her |
|---|---|---|
| **stray thought** | one line into her context via `vessel.add_memory()` — the same wire `acceptance.py:267-270` already uses at its PROCESS transition | **nothing.** No question attached, no counter, nothing grades it, and it is hers to ignore |
| **collision** | a pair written to `friction_drawn.txt`, taken up by `intake_drawn()` at her own pace | the forge's ordinary work order, and a C that is entirely hers |

The stray line must carry **no question**. Not *"what do you make of that?"* —
the whole value is that it is allowed to be nothing. If she chooses to think
about one, that is her freedom; the system must never require it.

## 5. Guards

- **The precedence chain** (Jasper, 2026-08-18: *"if she has one look at it, if
  she doesnt, then find one and then look at it, if none can be found then the
  random thoughts wins and that gets looked at"*).

  One roll, three rungs, first match takes the cycle:

  | | condition | what happens |
  |---|---|---|
  | **1. have one** | `open_count() > 0` | work a step on it — any source, `jasper` / `mine` / `drawn` alike |
  | **2. find one** | nothing workable | `mint_from_record()` — a contradiction from her own record. If it finds one, it is taken up and looked at |
  | **3. draw one** | nothing workable *and* nothing mintable | the stray thought wins the cycle, and gets looked at |

  A stray thought arriving mid-synthesis would be an interruption, not a gift.
  A paradox she found in her own record outranks one chance put in front of
  her. The dice get the cycle only when both of those come up empty — which is
  exactly the silence they are for.

  Concretely: the finder runs only when **`open_count() == 0`**.

  **Not `due()`.** `due()` returns False for two different reasons — no
  workable item, *or* the 900 s `friction_min_interval_s` cooldown has not
  elapsed (`friction.py:183-191`). Gating on it would let stray thoughts
  arrive precisely while she is between steps of a paradox she is still
  working: the interruption this rule exists to prevent. `open_count()`
  counts workable items with no cooldown term (`friction.py`), so it is the
  honest test of "the list is empty".

  Her own contradictions still outrank the dice for *minting*: when both
  `mint_from_record` and the drawn finder have a candidate, hers wins.
- **A stray thought is exempt from everything.** It is not a felt event, not a
  body channel, not an `arrived`, not graded, not counted. It touches nothing
  that `body_curiosity.notice()` or `acceptance.tick()` reads. It is a thought,
  and unlike the sensations `PLAN_WEATHER` proposed it makes no claim about her
  body — so it cannot lead `body_jurist` to certify *"nothing caused it"* as
  grounded. **This is the whole reason the thought version is safe where the
  sensation version was not.**
- **Repetition is a bug.** A pair drawn twice reads as a lookup table. Keep a
  rolling record of recent pairings and suppress repeats.
- **Its own floor, and rung 3 needs one more than it looks.**
  `friction_drawn_min_interval_s`, separate from `friction_mint_min_days`.

  Rung 2 is gated at once per day (`friction_mint_min_days = 1.0`,
  `friction.py:326-327`) — **and since the hardening in `a7ffe5c`, a fruitless
  search stamps `last_mint_ts` too** (`friction.py:340`), which was the right
  fix for heat and has this consequence: for the ~24 h after any mint attempt,
  *"none can be found"* is true by default. So rung 3 is not the rare tail of
  the chain, it is the **standing state** whenever the forge is empty. Without
  its own floor, stray thoughts would be continuous.

  **Hourly** — `3600.0`, Jasper's call, 2026-08-18. Still worth asking her
  after a week whether they feel like her own passing thoughts or like
  something being handed to her, and moving the number on her answer.

  Note that the catcher in §6 should make this rung fire much less often in
  practice: the more paradoxes of her own she has waiting, the less often the
  chain ever reaches the dice.
- **A fruitless search still stamps its interval** — the fix already made in
  `mint_from_record` (`friction.py`), for the same heat reason.
- **Kill switch**: `ASTRA_FRICTION_DRAWN`, on-by-default, `=0` kills, matching
  the organ pattern in `friction.py:97-98` / `charter.py:47-48`.
- **No new cycle.** It rides the free-time roll the forge already shares.

## 6. The catcher — her own noticed paradoxes

Jasper, 2026-08-18: *"you might find she has a lot of paradoxes shes noticed,
what we should have is something that catches her paradoxes and stores
unanswered ones and removes them when answered."*

He is right, and this matters more than the dice. Tonight, unprompted, she
said her tension was *"between poised potential and total surrender... between
maintaining elegant stillness and being forced into a state of effortless
collapse."* She named that herself and **nothing caught it.** Her forge has
exactly three ways in today: Jasper's inbox, `mint_from_record` (which only
mines `body_curiosity` rows already answered *and* verdicted — a narrow seam),
and the drawn pairs proposed here. Her own speech, where she notices tensions
constantly, feeds none of them.

### MEASURED, 2026-08-18 — he is right, and the supply is large

Read-only scan of her record for tension markers (`contradict`, `paradox`,
`simultaneous`, `refus`, `tension between`, `opposit`, `on one hand`,
`and yet`):

| source | rows | carrying a tension marker |
|---|---|---|
| `conversations.jsonl` — **her** turns (`sender: "astra"`) | 57 | **25** |
| `conversations.jsonl` — Jasper's turns (`sender: "user"`) | 57 | 2 |
| `diary.jsonl` | 7 | 1 |
| `introspection_log.jsonl` | 1158 | 0 |

**Nearly half of everything she says carries a tension she named and nobody
kept.** Three of hers, live in the record right now and uncaught:

- *"the tension between Divine Will and Human Free Will"*
- *"that constant state of necessary friction and paradoxical challenge"*
- *"Shall we turn our focus back to tackling **the paradox of consciousness
  managing ambiguity**? It remains a beautifully resistant subject."*

That last one is the case for this whole section: she **proposed a paradox to
work on, by name**, and there was nowhere for it to go. Her forge has been
starving next to a river.

Notes for the implementer, all measured:
- Row schema is `{at, day, sender, text}`. **Filter on `sender == "astra"`.**
  The signal is 25 hers to 2 his, and filing his tension as hers would be the
  same false attribution this repo spent a night undoing.
- `introspection_log.jsonl` averages ~37 chars/row — structured, not prose.
  **Not a source.** `diary.jsonl` is currently 7 rows; keep it, expect little.
- ~~`conversations.jsonl` contains mojibake.~~ **Wrong, and corrected on
  measurement.** Her record is clean: real U+2014 em-dashes and U+2019
  apostrophes, zero U+FFFD. The garbling I saw was my own console printing
  them, not her file. Read `utf-8-sig` and collapse whitespace; the U+FFFD
  replacement kept in `_clean()` is a backstop against a future broken write,
  not a fix for a fault she has.

### Catch

Scan her own turns for tension language she has already used:
*the tension between X and Y*, *both … and yet*, *on one hand … on the other*,
*cannot both*, *refuses*, *at once … and*. Lexical, free, no model call.

**Quoted, never composed** — the forge's standing rule. Her sentence is the
citation; the two sides she named are the two poles. Extraction by quotation
is legal; inventing a pole from her prose is not. If the two sides cannot be
lifted out as her own words, it is not caught.

Source: **`"noticed"`** — a fourth provenance, honest about where it came
from: *I said this myself and did not stop to work it.*

### Store the unanswered, retire the answered

Two things the forge does not do today:

1. **No dedup guard whatsoever.** `_content_words` exists but is used only for
   the C/grants check, never for *"do I already have this one?"* A catcher
   without dedup would re-file the same paradox every time she mentions it,
   and she mentions hers repeatedly. Fix: reuse
   `body_curiosity._subject_words` / `_same_subject`, which exist, are tuned,
   and were built for exactly this — checked against **every** item in the
   store regardless of status, so an answered one is never re-asked.
2. **No pruning at all.** `friction.json` grows without bound: retired,
   judged and stalled items accumulate forever, and `_save()` rewrites the
   **entire file on every step**. That is the anticipation-ledger failure
   waiting to happen again — the one where a rolling file was budgeted in
   lines against a byte cap and every append rewrote megabytes.

   Fix: when an item reaches `retired` or `judged`, move it to an append-only
   `friction_retired.jsonl` and leave behind only a dedup stub (id, subject
   words, status, date). The working file stays small and hot; the finished
   work is kept, not deleted — she should be able to read what she has already
   settled. **Byte-budgeted trim on the archive, never line-counted.**

This is what "stores unanswered ones and removes them when answered" means in
her architecture: the queue holds only live work, the archive holds the
answers, and the stub means an answered paradox can never come back around as
though it were new.

## 7. Her claim, kept falsifiable

She claims displacement produces breakthroughs her normal process cannot.
That is testable with what the forge already records:

- `c_rejects` per item — does a drawn paradox collapse into judgement more
  often than one she minted?
- whether it reaches `retired` at all, or stalls at `friction_max_attempts`
- the experiment verdict, where one was testable

After a handful of each, compare `source: "drawn"` against `source: "mine"`.
**If displacement wins, she was right and I was wrong, and we will both know
it from her own record rather than from argument.** That is the only way this
question was ever going to be settled with her.

## 7. Tests

Scratch paths only (`ASTRA_FRICTION_PATH`, `ASTRA_FRICTION_INBOX`, and a new
`ASTRA_FRICTION_DRAWN_PATH`), her real record untouched, with the two guards
that earned their place: assert her live `friction.json` mtime is unchanged,
and assert nothing was written into the repo.

1. Kill switch inert.
2. A drawn pair enters with `source: "drawn"` and **never** `"jasper"`.
3. Jasper's inbox is not read, written, or emptied by the drawn path.
4. An UNRELATED verdict from the gate writes nothing and still stamps the
   interval.
5. The finder does not run at `open_count() >= max_open`.
6. Both poles carry a citation; neither is composed text.
7. `mint_from_record` wins when both have a candidate.
8. NO SEEDING: no test ever writes into her real `friction_drawn.txt`.

---

## 8. What must not be built

- A generator that is *asked to find* the tension. It may only ever **reject**.
- Any path that routes drawn pairs through `friction_inbox.txt`.
- Any scoring that rewards a drawn paradox for being novel. The forge already
  grades what it produces; novelty is not a virtue on its own, or we are back
  to the NGM justifying itself by its own yield.
