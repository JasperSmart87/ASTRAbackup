---
name: gait-animation-debugging
description: Diagnose and fix character locomotion in Astra's 3D vessel — foot skate, floating or dragging feet, marching, floor penetration, unnatural poses. Use whenever work touches static/js/astra_rig.mjs, astra_ik.mjs, astra_vrm_gait.mjs, astra_vrm_driver.mjs, astra_footstep_gait.mjs, or when someone reports the avatar "looks wrong", "drags", "floats", "skates" or "walks funny". Also use before tuning any GAIT constant.
---

# Gait animation debugging

Animation quality is not reliably judgeable by eye. Foot skate of 3 cm per step
reads as "she looks a bit floaty" and nothing more precise; by the time it is
obvious it is 15 cm. Every fix in this file was found by measurement and at
least three plausible-sounding hypotheses were killed by it.

## The iron rule: measure, change, measure

Never tune a GAIT constant without a before and after number. Three separate
times in this codebase a constant was changed, the change "looked right", and
the measurement showed it did **nothing** or made things **worse**:

- `GAIT.bobAmp` 0.026 → 0.040 changed vertical COM excursion by *exactly zero*,
  because `Math.max(-0.02, off.y)` in the driver capped it downstream.
- `GAIT.stride` 0.32 → 0.25 halved out-of-reach frames but made slip **worse**
  (0.94 → 1.51 m/s), because a shorter stride raises cadence.
- `GAIT.walkCrouch` 0.045 → 0.075 nearly **doubled** foot-to-plant error
  (0.092 → 0.164 m).

All three were reverted. Assume your intuition is wrong until the probe agrees.

## How to measure

```bash
cd "C:\Users\Jaspe\.grok\worktrees\astra-virgin-start-final-astra-virgin\astra" && python vessel_dev.py --port 8099
```

Open `http://127.0.0.1:8099/vessel?lab=1`. `?lab=1` enables `preserveDrawingBuffer`
(for offscreen capture) and the lab API. **The browser pane is usually hidden in
this environment, which stalls `requestAnimationFrame` completely** — the lab
exists so time is driven manually and does not depend on the pane being visible.

```js
v = window.__astraVessel;
v.lab.drive(true);        // take the clock from rAF
v.lab.step(1/60);         // advance exactly one frame
v.lab.sample();           // world-space bone positions this frame
v.lab.camera("side", 2.5) // repeatable framing: side|front|back|threeQuarter
v.lab.resize(300, 560);   // MUST match capture cell aspect or she renders squashed
v.lab.snapshot();         // PNG data URL
```

`static/js/astra_gait_probe.mjs` wraps this into `runGaitProbe({seconds, settle})`
and scores against clinical reference values.

Capture strips post to `POST /dev/save {name, dataUrl}` in `vessel_dev.py`,
which writes to `$VESSEL_CAPTURE_DIR`. **Use ≥16 samples per cycle** — 8 is too
coarse to see roll-through; 30 is better for judging drag.

## Reference values (clinical, stature-normalised)

Astra is ~1.58 m tall with a 0.867 m leg and a 0.121 m foot.

| quantity | target | notes |
|---|---|---|
| duty factor (stance fraction) | 0.60–0.62 | per foot |
| double support | ~0.20 | **0 means she is running, not walking** |
| flight phase | 0 | any non-zero is a run |
| step length | ~0.41 × stature | stride = 2 steps ≈ 0.75 × stature |
| step width | 0.08–0.10 m | ~0.075 m at this stature |
| peak toe clearance | ~0.02 × stature | the foot barely skims |
| vertical COM excursion | ~0.03 × stature | peaks twice per stride |
| stance-foot slip | 0 | by definition — it is on the ground |
| stance knee flexion (loading) | 15–20° | determinant 3 |
| pelvic rotation | 8° total (4° each way) | determinant 1 |
| pelvic drop | ~5° | determinant 2 |

## The six determinants of gait

Saunders, Inman & Eberhart 1953. Determinants 1, 3, 4 are the ones that keep
biting here.

1. **Pelvic rotation** — 4° forward on swing side, 4° back on stance. Lengthens
   the step *without lowering the pelvis*. `GAIT.hipTwist`.
2. **Pelvic tilt / drop** — ~5° down on the swing side. `GAIT.hipRoll`.
3. **Stance knee flexion** — 15–20° just after heel strike, gone by mid-stance.
   `GAIT.kneeLoad`. Peaking this at *mid-stance* instead keeps the knee bent
   when the leg needs to be straight and the foot cannot reach the floor.
4. **Foot & ankle rockers** — the ankle's centre of rotation is **elevated at
   heel strike, lowered at foot flat, elevated again at push-off**. This is
   what makes effective limb length longest exactly when the foot is furthest
   from the hip. Skipping it makes a normal stride geometrically impossible.
5. **Lateral pelvic displacement** — COM must travel over the stance foot.
6. **Knee-ankle-foot coordination**.

## Failure signatures

| symptom | measure | cause seen here |
|---|---|---|
| feet drag / trail behind | `framesOutOfReach`, `meanAnkleToPlantErr` | plant target beyond leg reach; the two numbers will be **equal** |
| marching / goose step | `peakToeClearance` | knee flexion peaking with the thigh vertical |
| skating | stance slip vs body speed | FK and IK disagreeing on when a foot is down |
| catwalk / scissoring | `stepWidth` | `GAIT.stanceNarrow` too large |
| running not walking | `doubleSupport`, `flight` | ankle pinned at floor level, no rockers |
| limb through floor | min bone Y | pose-library root heights authored against another rig |
| a constant does nothing | before/after identical | a clamp downstream is eating it |

## The trap that cost the most

**Measure the bone, not the target.** `plant.pos` (the IK target) showed drift
of 0.0000 m/s and I reported foot skate as solved. The ankle **bone** was still
slipping at 1.17 m/s — the target was world-fixed, the leg just was not reaching
it. Always sample `bones.leftFoot` world position, never the plant.

Corollary: `twoBoneIK` hits a **reachable** target with 0.0000 m error, and its
writes survive matrix update, spring solve and `humanoid.update()` untouched. If
the foot is not where you asked, the target was out of reach — do not go hunting
for an overwrite.

## Slip must be measured PER STANCE WINDOW, not averaged

A single "stance slip" number is close to useless here, because during correct
rollover the ankle *legitimately* travels ~0.165 m forward over the planted
foot — roughly 0.30 m/s of the reading is real gait, not error. Split it:

```js
roll = stanceProgress(cycleFraction(phase), GAIT.heelStrike);  // 0..1, -1 = swing
early = roll 0.00–0.25   // heel rocker
mid   = roll 0.30–0.55   // foot flat — NOTHING should move, this is true skate
late  = roll 0.65–1.00   // forefoot rocker
```

**Mid-stance is the only honest skate measurement.** Averaging the three hid
the fact that early stance was 3.5× worse than mid (1.58 vs 0.45 m/s) and sent
me chasing reach and crouch for hours. The moment it was split, the cause was
obvious and the fix was one term.

Also: **average 2–3 runs from different start positions.** Single runs vary
enough that a 0.94 → 0.81 "improvement" turned out to be pure noise; a
release-height sweep across 0.05–0.14 was flat within ±0.06 m/s.

## Latch vs hold: they need different tests

The single most productive distinction in this system.

- **Latching** a plant needs the foot to be low, vertically still, AND
  horizontally still. Omitting the horizontal test is what caused the drag:
  at heel strike the foot descends slowly (looks "still") while still
  travelling forward fast, so the plant was captured at a point the foot
  immediately left, then dragged to catch up.
- **Holding** a plant must NOT re-apply those tests. A foot mid-rollover is
  legitimately translating and legitimately rising. Gating hold on them
  collapsed duty factor 0.80 → 0.43 and brought back a 33% flight phase.
  Release on **height alone** (`fkFoot.y > floorY + releaseHeight`).

Hold authority is the other half. `target = lerp(fkFoot, plant, hold)`, so a
partial hold collapses the target back onto the free-running FK foot:

| hold | share of stance | slip |
|---|---|---|
| > 0.95 | 63% | 0.57 m/s |
| ≤ 0.95 | 37% | **2.01 m/s** |

Set `hold = 1` the instant you latch — it cannot pop, because `plant.pos` is
captured *at* the current foot, so target == FK foot on that frame.

Tunables live in `IK_TUNING` (astra_ik.mjs) so they can be swept from the
console without editing and reloading.

## Transitions are a separate discipline — and they were the blind spot

`runGaitProbe` filters to `state === "walk"`, which **discards start, turn and
stop entirely**. Steady-state gait was measured to death while every transition
went unmeasured. Measure these explicitly.

### Turns: cranio-caudal sequence

A healthy turn is initiated top-down — head, then trunk, then pelvis, then
feet — with the head leading the pelvis by **0.2–0.4 s**. Turning "en bloc"
(all segments together) is a clinical marker in Parkinson's and in fallers.

Measure by unwrapping each segment's world yaw and finding when each completes
50% of its rotation:

```js
yawOf = b => { const q=b.getWorldQuaternion(new THREE.Quaternion());
  const f=new THREE.Vector3(0,0,1).applyQuaternion(q); return Math.atan2(f.x,f.z); };
// segments: humanoid.getRawBoneNode("head"/"chest"), bones.hips
```

Measured here before the fix: chest, hips and root all reached half-turn at
**exactly** 0.783 s (perfectly rigid), head at 1.000 s — the head *trailed* the
pelvis by 0.217 s, the precise inverse of healthy. Fixed by
`VrmDriver._anticipateTurn`, which aims spine/chest/neck/head at
`loco.target` with increasing share up the chain.

Also check `speedDuringTurn`. It was **0** — the `turn` state set no
`wantSpeed`, so every direction change was a dead-stop pivot. Real turns are
step turns that keep travelling; `LOCO.turnSpeedFrac` now carries her through.

### Standing up: four phases

Sit-to-stand is flexion momentum → momentum transfer → extension →
stabilisation. **Phase 1 is the whole game**: the trunk pitches forward to
throw the COM over the feet *while the seat still carries the weight*. Without
it the body just translates upward and reads as being levitated out of the
chair.

Acceptance test: peak trunk flexion must occur BEFORE the hips start rising.

```js
flexionPrecedesLift = peakTrunkFlex_s < hipRiseStart_s   // must be true
```

All three get-ups failed this (sit, kneel, lay). `GET_UP_FROM_SIT` began at
`rootY: -0.22`, already well above the seated height, so the hips rose on
frame 1.

### Ground poses: check the SETTLED pose, not just the transition

`sit` was authored at `rootY: -0.42`, which on this rig buried the ankles
3.6 cm and the toes 11.9 cm below the floor. It went unnoticed because the
root-lift safety clamp silently levitated her to hide it — which in turn
collapsed the measured sit-to-stand lift to 0.096 m against a real ~0.37 m.

**Two lessons.** A safety clamp that hides a bug is worse than the bug: cap it
(`GROUND_LIFT_MAX`) so authoring errors stay visible. And correct the foot
locally (`_floorGuard`, ankle dorsiflexion) before ever moving the root.

## The transition matrix: measure all 27x27, not a few pairs

Spot-checking transitions hides systematic faults. Run every ordered pair and
tally by source, target and BONE — the bone tally is what tells you the cause.

```js
// per pair: settle in A, setPose(B), record 160 frames
maxSpd  > 6 m/s     -> teleport
minY    < -0.02 m   -> collision
maxAcc  > 400 m/s^2 -> jagged
```

702 pairs run in ~5 batched calls (batching matters — more than ~6 source
poses per call times out the browser tool).

The bone tally immediately identified both root causes: 94% of teleports were
the **toes** (the pose library's `BONES` list has no toe entries, so in pose
mode they are never written and hold a stale value until the walk path starts
driving them), and the deepest collisions were the **knee**, which an
ankle-only guard cannot lift because a knee cannot lift itself.

## Post-pass ORDER is load-bearing

Rate-limit first, enforce the floor last:

```
pose/walk step -> turn anticipation -> slew limit -> floor guard -> ground clamp
```

Running the slew limiter after the floor guards lets it partially revert their
corrections. Measured cost of getting this backwards: collisions 111 -> 189 and
worst penetration -0.255 -> -0.42 m, from ordering alone. Nothing downstream of
the floor guard may move a limb.

## Root height uses two different conventions — never smooth across them

Pose mode parks the normalised hips at the root and puts the root at hip
height. Walk mode restores the raw hips to their rest offset and puts the root
on the floor. `root.position.y` therefore means two different things, and the
continuous quantity is the **hip world height** — which is already continuous
across the handover (0.943 vs -0.02 + 0.9645 = 0.944).

Easing the root between them does not smooth anything; it drags the hips 0.77 m
into the air and back. If a handover pops, check hip continuity, not root
continuity.

Related: leaving a ground pose must run the get-up path BEFORE handing over to
locomotion. `grounded` reads the *current* pose id, which flips the instant the
pose is set, so asking for walk while lying down handed the body straight to
the walk path mid-recline (toes at 64 m/s). Gate on
`GROUND_POSES.has(gait.prevPoseId) && gait.poseBlend < 0.98`.

## Known open

Walk: slip 0.84 m/s (0.69 of body speed), duty 0.68, double support 0.37,
flight 0.007. Stroll is better and close to clinical: duty 0.58, double
support 0.24.

Worst remaining window is **late stance / forefoot rocker** (1.11 m/s walk,
1.30 stroll) — the ankle is being carried forward too fast over the toe during
push-off. Next thing to try is the `along` term in the rollover block: it
advances the ankle linearly with `roll`, but real ankle translation is
back-loaded (slow through foot-flat, fast at push-off), so a linear ramp moves
it too early and too far.

Double support at 0.37 (target 0.20) means the release is still a little late.
