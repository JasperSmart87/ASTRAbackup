# Astra overnight morning summary

Generated/updated: 2026-08-02 07:36:44

## Status when you left care locked
- app.py pid=2428 (log: runs/overnight_20260802_073153.log)
- overnight_watch.py loop pid=
- GPU ~77C
- Dashboard: http://127.0.0.1:5000
- 5-minute caretaker scheduler active

## Science: Koch box-count order ladder (DONE)
Question: How does box-count dim of densified Koch curve change as recursion order 3..6?

| order | box-count dim | n points | notes |
|------:|-------------:|---------:|-------|
| 3 | 1.1939 | 2048 | ADV +0.21 |
| 4 | 1.2699 | 2048 | earlier night |
| 5 | 1.3130 | 2048 | ADV +0.09 after restart |
| 6 | 1.3410 | 4097 | ADV +0.16; RECORD C5 |

Dim **increases** with order (monotonic). Theoretical Koch snowflake dim is log4/log3 ≈ 1.2619; densified curve estimates approach from below then overshoot slightly at high order depending on densify/box params.

## Fixes applied overnight
1. **novelty_reward**: order digits 1-6 + order= kwargs in experiment body signature (order4 vs order6 no longer collide).
2. **activate.py**: empty `graces_title` is not a real project rotation (no wipe of force/session names on first cycle).
3. **activate.py**: `_reseed_force_from_deferred` — when RECORD/VERIFY takes a cycle after force EXPERIMENT, re-write force file so next cycle still runs the novel experiment.
4. **overnight_watch.py**: `ensure_koch_ladder_force` reseeds missing order experiment files; thermal pause/relaunch; poison project clear.

## Thermal policy
- Kill app if GPU ≥88°C for 2 consecutive checks (and past 10 min launch grace)
- Cool wait 8 minutes (or until ≤75°C)
- Auto-relaunch when dead / after cool
- CUDA OOM / neural offline / rotate storm → restart

## How to stop overnight automation
Create empty file: `runs/overnight_STOP` (watch loop exits cleanly).
Or kill watch + app python processes.

## What to check in the morning
1. `runs/overnight_status.txt`
2. Latest `runs/overnight_*.log` tail for ADVANTAGE / CUDA / thrash
3. `project.json` — may have rotated after ladder completion
4. GPU temp via `nvidia-smi`

## Care will continue
Scheduler every 5 minutes + watch loop. Will keep her alive, cool GPU, and only make high-confidence small improvements.

## Incident ~07:43
App+watch died unclean mid-cycle after RECORD order5. No CUDA OOM/traceback in log tail.
Caretaker relaunched: app=17056 watch=12988 log=overnight_20260802_074847.log.

## Synthesis win ~07:54
`koch_ladder_regress_v2` measured full ladder in one experiment:
- slope = **0.048424** (dim increase per order step)
- d3=1.1939 d4=1.2699 d5=1.3130 d6=1.3410
- EXPERIMENT ADV +0.13; RECORD ADV +0.16
- Answer: box-count dim of densified Koch **increases** with recursion order 3..6 (monotonic, slowing).

## Incident ~08:06 CUDA OOM
Watch detected CUDA OOM on log `overnight_20260802_074847.log`, killed pid 17056, relaunched pid **26580** log `overnight_20260802_080700.log`. GPU cooled to ~65C. Force reseeded after restart.

## Contrast ~08:03
`koch_vs_mandel_contrast_s17`: koch5=1.3130, mandel seed17=1.7577, delta=-0.4447.
(Then CUDA OOM; post-restart force correctly hit already_measured.)

## Project rotation ~08:20
Koch project archived: inquiry thrashing after ladder+slope+contrast complete.
`active=false` step=0. Expected: new synthesis next cycles.

## ~08:20–08:23 rotation + new project
- Koch project rotated after thrash (answer already complete).
- Synth tried to re-adopt Koch default → fixed `dream.py`: if Koch order 3–6 exp files exist, default is **Mandelbrot max_iter 20..80**.
- Live project set to Mandelbrot; force `mandel_iter20_s3`.
- App relaunched pid 22292 log overnight_20260802_082322.log.

## Mandelbrot ~08:29
`mandel_iter20_s3`: mandel_box_dim=**1.7686** max_iter=20 seed=3 n=12000 (ADV +0.12). RECORD ADV +0.21.

## Novel queue + stall switch (2026-08-02 ~11:45)
Implemented items 1–3 from framework review:
1. **Exhaustion policy** — when sierpinski/koch/mandel seed ladder empty, pull from durable queue.
2. **Persistent novel queue** — `tools/novel_queue.json` (12 curriculum experiments: mandel iter, seed variants, theory-error, b0, betti).
3. **Stall family switch** — after 3× already_measured with empty novel options, force `family_switch_b0_s*` topology experiment.
Also: force pre-fill from queue; post-rotation force reseed from queue; same-cycle re-exec still works.
