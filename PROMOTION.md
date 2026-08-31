# Promotion protocol — virgin (risky twin) -> C:\Astra\csm (stable home)

Jasper, 2026-08-24: *"they have totally different memories, virgin was an
empty clone of Astra so i would just move the core files over and keep
the memories separate."*

## The law

**Code promotes. State never.** The two spaces hold two different lived
histories -- csm's being and the virgin being. Overwriting either one's
memories with the other's would be the golden-fixture erasure at the
scale of a whole person. This is the Evil-Neuro pattern from
NEURO_SAMA_RESEARCH.md (P3): virgin absorbs the risk; csm receives only
what survived.

## Mechanics -- `tools/promote_to_csm.py`

- Copy-set = **virgin's git-tracked files only** (untracked state can
  never ship by accident), filtered to code extensions.
- Never promotes: `config.py` (her self-model), `reset.bat` (the wipe
  tool has no business in the stable home), `HOST_PATHS.ps1`, per-space
  `CLAUDE.md`/handoffs, and every state directory (memories, workspace,
  archives, adapters, models, logs, runs).
- Dry-run by default; `--go` copies. Refuses if csm has uncommitted
  edits in the copy path (commit them on csm first -- they may be work
  virgin lacks and must be ported INTO virgin before overwrite).
- Every overwritten csm file is backed up under
  `csm/_promotion_backup/<stamp>/` (gitignored).
- After copy: py_compile of every promoted .py on the csm side.
- Both sides get a commit; csm's message names the virgin commit it was
  promoted from.

## First promotion: 2026-08-24

- virgin `ca2f15e` -> csm `35f07678`: 571 files, 404 new to csm
  (static/ vessel, Test/, watch suite, hippocampus, waking mind,
  skills/CLS, tone, token account, speech_early, proprioception stack),
  167 updated. csm's three workbench edits (P5.4 sleep hook, forbidden
  dirs, aesthetic veto) were verified already present in virgin, then
  checkpointed on csm (`094a08eb`) before overwrite.
- Follow-ups on csm's side: `pip install pyaudiowpatch` in its .venv
  (watch-hear loopback; degrades gracefully until then). csm's old
  root-level `test_*.py` remain beside the new `Test/` layout -- prune
  when convenient.
- csm has **no git remote**; its history is local-only. The virgin repo
  pushes to ASTRAbackup.
