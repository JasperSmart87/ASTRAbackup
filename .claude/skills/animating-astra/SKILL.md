---
name: animating-astra
description: How to change Astra's 3D vessel animation without breaking it — poses, gestures, gait, transitions, arms, hands, floor contact. Use whenever you touch static/js/astra_vrm_*.mjs, astra_rig.mjs, astra_ik.mjs, astra_arm_kinematics.mjs, astra_hand_kinematics.mjs, astra_locomotion.mjs, or astra_face.mjs — and before tuning ANY constant in GAIT, IK_TUNING, POSES or GESTURE_ARM_RECIPES. Also use when someone says she looks floaty, stiff, dragged, jittery, or "wrong" and you cannot say why.
---

# Animating Astra

This is a hard rig to animate well, and not because anyone is bad at it. Four
independent systems write to the same skeleton every frame — the pose library,
the procedural walk, the foot IK, and AstraFace — and they use **three different
coordinate conventions**. Almost every bug in this file's history is two of them
disagreeing, not one of them being wrong.

Read this before you change a number.

---

## 1. The rule that matters more than the rest: measure, change, measure

You cannot judge gait by eye alone. Foot skate of 3 cm per step reads as "she
looks a bit floaty" and nothing more precise. By the time it is obvious it is
15 cm.

**Gestures are different: you must also judge by picture.** Ask out loud:
"Does this look like a high five?" If the answer is no, the numbers do not
matter. Hand height in metres can rise while the silhouette still reads as a
mid-chest hello.

Every one of these was a change that *looked* right and did nothing or made it
worse. All were reverted:

| change | expectation | measured reality |
|---|---|---|
| `GAIT.bobAmp` 0.026 → 0.040 | deeper bob | **exactly zero change** — a `Math.max(-0.02, …)` clamp downstream ate it |
| `GAIT.stride` 0.32 → 0.25 | less foot skate | out-of-reach halved, but slip got **worse** (0.94 → 1.51 m/s) |
| `walkCrouch` 0.045 → 0.075 | more IK reach | foot-to-plant error nearly **doubled** (0.092 → 0.164 m) |
| angular slew limiter | smoother transitions | cut teleports 144→88 but **corrupted every held pose** |
| smoothing root Y at handover | kill the pop | **dragged the hips 0.77 m into the air** |
| recipe roll × `rig.lateral` | outward raise | highFive collapsed to mid-chest open palm (2026-08-03) |
| aimArm full-chain on highFive | overhead | worse mid-shrug; keep upper pose, only straighten elbow |
| hangHard aim left arm DOWN | one-hand hang | tucked arm **behind the back** |

Assume your intuition is wrong until the probe **and** the picture agree. Also:
**average 2–3 runs** from different start positions for gait metrics.

### How to measure (gait)

```bash
cd "C:\Users\Jaspe\.grok\worktrees\astra-virgin-start-final-astra-virgin\astra" && python vessel_dev.py --port 8099
```

Open `http://127.0.0.1:8099/vessel?lab=1`. `?lab=1` enables `preserveDrawingBuffer`
and the lab API. **The browser pane is often hidden, which stalls
`requestAnimationFrame` completely** — the lab exists so time is driven manually
and does not depend on the pane being visible.

```js
v = window.__astraVessel;
v.lab.drive(true);          // take the clock from rAF
v.lab.step(1/60);           // advance exactly one frame
v.lab.sample();             // world-space bone positions this frame
v.lab.camera("side", 2.5);  // side|front|back|sideRight|threeQuarter
v.lab.resize(300, 560);     // MUST match your capture cell aspect or she renders squashed
v.lab.snapshot();           // PNG data URL
v.loco.autoWander = false;  // ALWAYS, or she wanders mid-measurement
```

`static/js/astra_gait_probe.mjs` wraps this into `runGaitProbe({seconds, settle})`.
Capture strips post to `POST /dev/save {name, dataUrl}` (PNG) or `{name, text}` (JSON).

Use **≥16 samples per gait cycle** for stills. 8 is too coarse to see roll-through;
30 is better for judging drag.

### How to measure (gestures) — visual-gated loop

Do **not** declare a gesture fixed from numbers alone. **Prefer video** for motion.
**Position metrics alone will lie** (fistBump can PASS handY/armMax with **palm down**).

1. Change one thing (recipe **or** library path, not both at once).
2. Bust Chrome disk cache (`runs/arm_chrome_profile/Default/Cache`).
3. Capture **video** + orientation gate:
   ```bash
   python runs/anim_video_run.py --only highFive,fistBump,wave,point,handsHips,walk \
     --fps 15 --seconds 2.5 --views front,threeQuarterRight,sideRight,top,closeRightHand \
     --timeout 450
   python runs/arm_gate.py --probe3d   # includes palmY / fingerZ
   ```
4. Play **front + threeQuarterRight + closeRightHand** at 1× and 0.25×.
   - 3/4 (inclined) is what research uses to judge local hand orientation.
5. Check orientation fields in `arm_metrics.json`: `palmY`, `fingerZ`.
   - fistBump: **palmY ≥ 0.20** (palm up), fingerZ > 0 (knuckles forward).
6. Compare to real stock: `runs/anim_video/refs/*_pexels.mp4`.
7. Ask: "Does this *look* like a fist bump / wave?" (palm, not only height)
8. If no → fix wrist/forearmTwist → re-train that pose → re-gate.
9. Docs: `runs/ANIMATION_VETTING.md`, `runs/ANIMATION_GESTURE_REFERENCES.md`

Pipeline files:

| file | role |
|---|---|
| `static/arm_capture.html` | lab auto-capture; force-applies recipes/hands after each step |
| `runs/arm_capture_run.py` | Chrome + organise frames + ffmpeg; exits on `_done.png` |
| `static/arm_sweep.html` | axis sweep: swing 0…3, roll extremes, force recipes |
| `VESSEL_CAPTURE_DIR` | must point at `runs/arm_video/_raw` when starting vessel_dev |

Axis sweep truth (right hand world Y, rest hang ≈ 0.92 m):

| swing | handY | visual |
|---|---|---|
| 0 | 0.92 | hang / mid soft |
| 1.5 | 1.11 | mid raise |
| 2.0 | 1.22 | face height |
| 3.0 | 1.35 | near / above head ← highFive target |

`getWorldPosition` needs a real `THREE.Vector3`, never a plain `{x,y,z}`.

---

## 2. Three coordinate conventions, and where they collide

This is the single biggest source of bugs. Learn it once.

| system | writes | root convention | hips |
|---|---|---|---|
| pose library (`applyVrmGait`) | normalised bones, or raw via Rig | root **at hip height** (`footOffsetY + gait.rootY`) | hips land **on** the root (local 0) |
| procedural walk (`poseWalk`) | raw bones via Rig, character space | root **on the floor** | hips at their **rest offset** (`_restHips`) |
| foot IK (`twoBoneIK`) | raw hip + knee quaternions | world space | — |
| AstraFace | raw head/neck/eye + morphs | — | — |

**`root.position.y` means two different things** depending on which body path is
live. The quantity that is actually continuous across the handover is the **hip
world height**, and it already is (pose 0.943 vs walk −0.02 + 0.9645 = 0.944).

Consequences, both of which happened:

- Easing `root.position.y` across the pose↔walk handover does not smooth
  anything — it drags the hips 0.77 m into the air and back over half a second.
  **If a handover pops, check hip continuity, never root continuity.**
- Writing `_restHips` into the raw hips while in *pose* mode applies the offset
  on top of a root that already contains it. Measured: idle hips at 1.953 m
  against a root of 0.977 — exactly double — with her lowest bone 1.02 m off the
  floor. She levitated, and it was invisible in walk and nearly invisible in
  `lay` (whose large `rootPitch` rotates most of the offset out of vertical).

**Rule: in pose mode raw hips local = 0. In walk mode raw hips = `_restHips`.
Never both.**

Related: when the Rig path is used, `applyVrmGait` deliberately **skips
`humanoid.update()`** ("that copies normalised over our raw poses and kills
them"). So nothing downstream will clean the hips up for you.

**Library UniVRM eulers on raw bones are not character-space.** Writing
`rightUpperArm: {x:-2, z:0}` straight onto raw bones produces a **side reach**,
not a raise. Always go through `Rig.pose` / `applyBoneMapViaRig`.

---

## 3. Post-pass order is load-bearing

```
step (pose|walk) → turn anticipation → floor guard → ground clamp → face.apply()
```

Anything that clamps or limits a bone must run **before** the floor guard, because
the floor guard has to have the last word. Getting this backwards — putting a
rate limiter after the guards — let it partially revert their corrections:
collisions went 111 → 189 and worst penetration −0.255 → −0.42 m **from ordering
alone**.

Corollary: **AstraFace runs last and owns the head, neck and eyes.** Do not
rate-limit, clamp or post-process those. A limiter that stored its reference
before `face.apply()` fought it every frame and settled on a compromise — the
standing head-to-hip gap collapsed 0.506 → 0.391 m and *every* upright pose
looked like a bow.

---

## 4. Poses: how they actually reach the skeleton

```
POSES[id].bones  ──► applyBoneMap ──► if (opts.rig) applyBoneMapViaRig  (raw, character space)
                                 └──► else normalised euler write
                     ──► if GESTURE_POSE_IDS.has(id): arms REPLACED by
                             GESTURE_ARM_RECIPES[id] via applyGestureArms
                     ──► applyHandShape(vrm, id)   (fingers, after the arm chain)
                     ──► highFive only: straightenElbow(right) after library path
```

### Two valid arm paths — pick one deliberately

| path | when | how |
|---|---|---|
| **Recipe** | fistBump, point, think, offer, … | entry in `GESTURE_ARM_RECIPES`; strips library arm bones |
| **Library + raise map** | highFive, wave | **omit** from recipes; library eulers must pass raise gate; highFive also needs straight elbow post-pass |

**The trap (inert gestures).** A pose *without* a recipe falls through to the
generic arm path. Raise detection (current):

```js
raise = (|z| < 0.75 && |x| > 0.55) || |x| > 0.85
// highFive ONLY (must not steal wave):
rightHigh = |z| < 0.25 && |x| > 1.95   // highFive lib x≈−2.0; wave stays < 1.95
```

Non-raise branch is attenuated (`swing = -lx * 0.25` class) — arms look like idle.

`handsHips` authors `z = 0.95`, so it fails the raise test. Same class of bug for
`shy` and `guard` if they lack recipes.

**If a gesture looks like idle, it almost certainly has no recipe and fails
raise.** Add a recipe **or** author library eulers that pass raise, on purpose.

**If a gesture looks like a soft mid-chest hello when it should be overhead**,
you are probably (a) using a recipe with wrong roll sign, (b) leaving soft-elbow
rest correction on the forearm, or (c) using swing &lt; ~2.8.

### Recipe shape

```js
fistBump: {
  left:  { upper: { swing, roll, twist, rollSigned: true }, elbow, wrist },
  right: {
    shoulder: { swing, roll, twist, rollSigned: true },  // optional
    upper:    { swing, roll, twist, rollSigned: true },  // absolute roll when rollSigned
    elbow:    1.45,                                       // hinge flex, positive = flex
    forearmTwist: 0.35,
    wrist:    { swing, roll, twist },
  },
}
```

**Roll sign (critical, 2026-08-03 FAIL):**

- Prefer **`rollSigned: true`** and store **absolute** character-space roll.
- Do **not** author "outward magnitude" then multiply by `rig.lateral`.
  `lateral.right` is typically −1; that flipped highFive into a mid-chest palm.
- Working raise path (applyBoneMapViaRig): right arm uses **small positive** roll
  (~0.08–0.15) with side = +1 for right in that mapper — not lateral × large mag.

`swing` ≈ flexion (arm forward/up from hang). Calibration:

| swing (Rig) | handY (approx) | use |
|---|---|---|
| 0 | 0.92 | hang |
| 1.2–1.4 | ~1.1 | fistBump / point mid-forward |
| 1.5–2.0 | ~1.2 | wave-ish / face height |
| **3.0–3.05** | **~1.35** | **highFive overhead** |

### highFive (known-good, 2026-08-03)

1. **Not** in `GESTURE_ARM_RECIPES` (library owns arms).
2. Library: `rightUpperArm: { z: 0, x: -2.0, … }` so `rightHigh` is true.
3. ViaRig high path: upper `swing ≈ 3.05`, small roll, near-zero elbow via
   `rig.poseNoCorrection("rightForeArm", 0.04, 0, 0)`.
4. After map: `straightenElbow(rig, "right")` — aligns forearm→hand with
   upper→forearm world direction so soft-elbow **rest correction** cannot fold
   the hand into the face on side view.
5. Hands: `POSE_HAND_SHAPE_SIDES.highFive = { left: rest, right: open }`.

`poseNoCorrection` skips hang correction (`rec.correction`). Soft-elbow hang is
baked into forearm correction for walk; it ruins a straight high five.

### Soft elbow rest correction

`Rig._buildRestCorrections` aims forearm with a soft forward elbow. That is good
for walk and idle. For a **straight** raised arm it produces side-view
hand-at-face even when recipe elbow is 0.05.

| tool | use |
|---|---|
| `rig.pose` | normal (includes correction) |
| `rig.poseNoCorrection` | highFive forearm only |
| `straightenElbow(side)` | post-pass: keep upper pose, un-fold elbow |
| `aimArm` / `aimArmChain` | experimental; full-chain aim **failed** highFive |

Do **not** use "hangHard" aim to force inactive arm straight down — measured
tuck **behind the back**. Soft `LEFT_HANG` recipe is enough when the active arm
is clearly different.

### Hands and fingers

Finger bones on Astra.vrm extend along local **−X**. Curl is **local Z**, not X.

```js
// astra_hand_kinematics.mjs
FINGER_CURL_AXIS = "z"
// right hand: sideZ = −1 so both fists close the same way
```

Probe after fist: `rightIndexProximal.z ≈ −1.15` (closed). Open palm stays near 0.

**One-handed shapes** use `POSE_HAND_SHAPE_SIDES` so left does not mirror the
active hand (point used to look like a dual open shrug):

```js
point:    { left: "rest", right: "point" }
wave:     { left: "rest", right: "wave" }
fistBump: { left: "rest", right: "fist" }
highFive: { left: "rest", right: "open" }
```

Long sleeves hide finger detail. Judge point by **silhouette + side crop**, not
only a distant front still.

### Known-good social gestures (visual pass 2026-08-03)

| pose | path | arm | hand |
|---|---|---|---|
| highFive | library + high + straightenElbow | overhead | open, right only |
| fistBump | recipe | mid forward, elbow ~1.45 | fist (Z curl) |
| wave | library raise (not high) | raised, bent elbow | open wave |
| point | recipe ≈ fistBump arm, lower elbow | mid forward | point (index 0, others max curl) |

Wave library `x` must stay **&lt; 1.95** so it does not enter the highFive path.

### Measuring a pose correctly

```js
// WRONG: mean over many bones dilutes a one-armed gesture to nothing.
// RIGHT: max displacement over ARM bones only.
armMax = max over [leftHand,rightHand,leftForeArm,rightForeArm,leftArm,rightArm]
         of |bone(pose) - bone(idle)|
```

A gesture that should read at a glance wants **armMax &gt; 0.15**.

Also probe after settle:

```js
h = v.vrm().vrm.humanoid
// eulers on raw: rightUpperArm, rightLowerArm, rightIndexProximal
// hand world Y: rightHand.getWorldPosition(new THREE.Vector3()).y
```

### Two poses that look broken and are not

- **`rest`** sits ~0.018 m from idle **by design** — its recipe is a hang.
- **`speak`** resolves to `idle` unless she is *actually talking*. Test with
  `v.say("…")`, not only `v.setPose("speak")`.

Do not "fix" either.

---

## 5. Transitions

`runGaitProbe` filters to `state === "walk"`, which **discards start, turn and
stop entirely**. Steady-state gait was measured to death here while every
transition went unmeasured. Measure them explicitly.

Run the full matrix — every ordered pair, 702 of them — and tally by source,
target and **bone**. The bone tally is what tells you the cause.

```js
maxSpd > 6 m/s      → teleport
minY   < -0.02 m    → collision
maxAcc > 400 m/s²   → jagged
```

Batch it: more than ~6 source poses per browser call times out.

That tally found both root causes immediately — 94% of teleports were the
**toes** (the pose library's `BONES` list has no toe entries, so in pose mode
they hold a stale value until the walk path starts driving them), and the deepest
collisions were the **knee**, which an ankle-only guard cannot lift because a
knee cannot lift itself.

**Leaving a ground pose must run the get-up path before handing over to
locomotion.** `grounded` reads the *current* pose id, which flips the instant you
set the pose — so asking for `walk` while she is lying down hands the body
straight to the walk path mid-recline (toes measured at 64 m/s). Gate on
`GROUND_POSES.has(gait.prevPoseId) && gait.poseBlend < 0.98`.

### Turns

Healthy turns are **cranio-caudal**: head, then trunk, then pelvis, head leading
by 0.2–0.4 s. Turning "en bloc" is a clinical marker in Parkinson's and in
fallers. This rig measured chest, hips and root all reaching half-turn at
*exactly* the same instant, with the head arriving 0.217 s **late** — the precise
inverse. Also check `speedDuringTurn`: it was 0, i.e. a dead-stop pivot, because
the `turn` state set no `wantSpeed`.

### Standing up

Sit-to-stand is flexion momentum → momentum transfer → extension → stabilisation.
Phase 1 is the whole game: the trunk pitches forward to throw the COM over the
feet **while the seat still carries the weight**. Acceptance test:

```js
peakTrunkFlex_s < hipRiseStart_s   // must be true
```

Without it the body just translates upward and reads as being levitated out of
the chair.

---

## 6. Walking

The invariant: **foot excursion relative to the hips must equal distance
travelled per cycle.** If the legs sweep less than the ground covered, the
planted foot *must* slide the difference. That ratio should be 1.0; it measured
0.63 on the walk and 0.37 on the stroll.

`strideLength()` is `4 × legLength × sin(thigh)` — the excursion of a **straight**
leg. The knee flexes through swing, so real sweep is ~0.59× that
(`GAIT.kneeFlexSweep`). Locomotion divides ground travelled by this to advance
the phase, so overestimating it makes the body outrun its own legs.

Two related traps:

- `legLength` was computed as `hipsY − rootY`, i.e. **pelvis height**, not the
  hip→knee→ankle chain — a 16% overestimate.
- **Do not close the loop.** Feeding the *observed* sweep back in as the stride
  runs away: shorter stride → faster cadence → shorter stance → smaller sweep →
  shorter stride, settling at a 43% flight phase. Use a fixed factor.

Slip must be measured **per stance window**, not averaged, because during correct
rollover the ankle *legitimately* travels ~0.165 m over the planted foot:

```
early (heel rocker)     roll 0.00–0.25
mid   (foot flat)       roll 0.30–0.55   ← the only honest skate measurement
late  (forefoot rocker) roll 0.65–1.00
```

Averaging hid that early stance was 3.5× worse than mid and sent a whole session
chasing reach and crouch. Split it and the cause was one term: contact detection
tested only *vertical* stillness, so a foot still travelling forward fast got
latched as planted.

**Latch and hold need different tests.** Latching needs low + vertically still +
horizontally still. Holding must NOT re-apply those (a foot mid-rollover is
legitimately translating and rising) — release on **height alone**. Gating hold
on them collapsed duty factor 0.80 → 0.43 and brought back a 33% flight phase.

Reference values, stature-normalised (Astra: ~1.58 m, 0.867 m leg, 0.121 m foot):

| quantity | target |
|---|---|
| duty factor (per foot) | 0.60–0.62 |
| double support | ~0.20 — **0 means she is running** |
| flight phase | 0 |
| step length | ~0.41 × stature |
| step width | 0.08–0.10 m |
| peak toe clearance | ~0.02 × stature |
| vertical COM excursion | ~0.03 × stature |
| stance-foot slip | 0 |

The six determinants of gait (Saunders/Inman/Eberhart 1953) are the frame for
all of this. The ones that bite here are #1 pelvic rotation, #3 stance knee
flexion (15–20° just after heel strike, gone by mid-stance — peaking it at
mid-stance keeps the knee bent exactly when the leg needs to be straight), and
#4 the ankle rockers (centre of rotation elevated at heel strike, lowered at
foot flat, elevated again at push-off — this is what makes a normal stride
geometrically possible at all).

---

## 7. Things that will waste your day

- **Measure the bone, not the target.** `plant.pos` (the IK target) showed drift
  of 0.0000 m/s and skate was declared solved. The ankle *bone* was still
  slipping at 1.17 m/s.
- **`twoBoneIK` hits a reachable target with 0.0000 m error**, and its writes
  survive matrix update, spring solve and `humanoid.update()` untouched. If the
  foot is not where you asked, **the target was out of reach** — do not go
  hunting for an overwrite.
- **A safety clamp that hides a bug is worse than the bug.** The root-lift rail
  silently levitated her to hide `sit` authoring the toe 22 cm under the floor,
  which in turn collapsed measured sit-to-stand lift from ~0.37 m to 0.096 m.
  Cap such rails so authoring errors stay visible.
- **Fix the foot locally before moving the root.** Ankle dorsiflexion first,
  whole-leg IK second, root lift only as a last resort.
- **Do not regex-delete code blocks.** A `.*?` with DOTALL over a method removed
  more than intended and left orphaned comments. Use an exact-string replace with
  a uniqueness assert.
- **Untracked runtime modules break a fresh clone.** `astra_vrm_gait.mjs` imports
  `astra_arm_kinematics.mjs`; for a while the latter was untracked, so checking
  out the branch gave a vessel that could not start.
- **Chrome caches ESM.** After editing `astra_*.mjs`, wipe the arm Chrome profile
  Cache / Code Cache or you will recapture old code and "fix" ghosts.
- **Recipe roll × lateral.** "Outward magnitude × lat" inverted highFive. Use
  `rollSigned: true` and absolute rolls.
- **Finger curl on X.** Chain points −X; curl is **Z**. X left fists open.
- **Library eulers on raw bones.** Side reach, not raise. Always Rig / ViaRig.
- **Aim whole arm chain for highFive.** Made silhouette worse. Straighten elbow
  only after a good upper raise.
- **Capture hang waiting for a missing marker.** Runner must exit on expected
  PNG count / stagnant / `_done.png` and taskkill Chrome.

---

## 8. Before you commit

```js
// all 27 poses: held-pose health + a path back to idle
for (const p of v.poses()) { … assert no NaN, minY > -0.03, minY < 0.35, hip pop < 2 m/s
                                 then setPose(null) and assert 0.85 < hipY < 1.1 }
v.say("…"); v.interact("fist_bump");   // speech + gesture chain
// and: console.error must stay empty
```

Gesture gate (social set):

```bash
python runs/arm_capture_run.py --only highFive,fistBump,wave,point --probe3d --timeout 180
python runs/multiview_gate.py --only highFive,fistBump,wave,point,think
# open latest threeQuarterRight THEN front THEN side for each; answer yes/no
```

**Never sign off front-only.** 3/4 catches side-T point and palm roll.

`minY > 0.35` catches levitation; `minY < -0.03` catches floor penetration. Both
have shipped before. Capture side/front/rear strips and *look* at them too — the
metric said idle was fine at gap 0.506 while the render showed her folded.
When the number and the picture disagree, trust neither until you know why.

---

## 9. Automated arm gate

```bash
# ensure vessel CAPTURE_DIR → capture → score → report
python runs/arm_gate.py --probe3d
python runs/arm_gate.py --only highFive,fistBump,wave,point,handsHips,think --probe3d
python runs/arm_gate.py --skip-capture   # re-score last metrics only
# multi-view coverage + vet-pack paths (front + threeQuarterRight + side)
python runs/multiview_gate.py --only highFive,fistBump,wave,point,think,shy,guard
```

| piece | role |
|---|---|
| `runs/arm_gate.py` | metric orchestrator; **fails if front/3/4/side missing** |
| `runs/multiview_gate.py` | view coverage + ordered vet pack; **3/4 required** |
| `runs/arm_capture_run.py` | Chrome + organise frames + ffmpeg; never hangs |
| `static/arm_capture.html` | lab drive + forceArms + **arm_metrics.json** probes |
| `runs/ARM_GATE_REPORT.md` | last score table + **per-view latest frames** |
| `runs/pose_audit/MULTIVIEW_GATE.md` | multiview coverage report |

**Critical:** vessel must have `VESSEL_CAPTURE_DIR=runs/arm_video/_raw`. Gate restarts
vessel if `/dev/save` lands elsewhere (silent zero-frame failure).

**Metrics catch regressions; picture still wins.** handsHips can pass handY
and still look like belly-cupping — use `|hand.x|` lateral + front/side frames.

Metric anchors (idle handY ≈ 0.93):

| pose | handY | armMax | fist \|idx.z\| | orientation |
|---|---|---|---|---|
| highFive | ≥ 1.25 | ≥ 0.25 | ≤ 0.35 open | open palm overhead |
| fistBump | 1.0–1.35 | ≥ 0.20 | ≥ 0.7 | **palmY ≥ 0.20**, fingerZ ≥ 0.15 |
| wave | ≥ 1.05 | ≥ 0.20 | ≤ 0.5 open | not fully palm-down |
| point | 0.95–1.35 | ≥ 0.18 | index ~0, mid ≥ 0.6 | fingerZ ≥ 0.20 (aim forward) |
| handsHips | 0.90–1.18 + \|x\| ≥ 0.18 | ≥ 0.12 | — | elbows out (top) |

## 9b. ML calibration (evolutionary + sklearn surrogate)

```bash
# calibrate one pose in-rig (Chrome lab) then re-gate
python runs/arm_ml_calibrate.py --pose handsHips --gens 14 --pop 12
python runs/arm_ml_calibrate.py --pose fistBump --gens 10 --pop 10
```

| piece | role |
|---|---|
| `static/arm_ml_lab.html` | evolutionary strategy in browser; fitness from bone probes |
| `runs/arm_ml_calibrate.py` | launch lab, sklearn RandomForest surrogate, patch recipe |
| `static/js/astra_arm_ml_recipes.json` | ML overrides (optional runtime load) |
| `runs/arm_video/ml/` | history, best frames, ML_REPORT.md |

**Genome** (10 floats): swing, rollAbs, twistAbs, elbow, aimXYZ, forearmAimXYZ.

**Multi-objective fitness** (weighted sum → `total` for ES selection):

| objective | what |
|---|---|
| `handPos` | hand Y/X/Z bands + armMax |
| `elbowAngle` | bone angle at elbow (~180° straight, ~90° flex); VRM `*UpperArm`/`*LowerArm` |
| `silhouette` | elbow outboard of hand, hand below elbow, symmetry, not-forward; wave not straight-reach |
| `fingers` | fist curl / point index |
| `orient` | **palm normal + finger aim** (fistBump palm-up; silent FAIL without this) |

History stores all objectives per trial. **ML best shots include `threeQuarterRight`.**

```bash
# multi-pose multi-objective calibration
python runs/arm_ml_calibrate.py --pose handsHips,wave,point --gens 16 --pop 12
```

**Surrogate:** RandomForestRegressor(genome → total fitness). Importances rank
joints (elbow and twist often dominate handsHips; swing dominates point).

**Do not trust fitness 0 alone** — open `runs/arm_video/ml/ml_<pose>_best_*.png`.
Probe elbows via VRM `rightLowerArm` (not Rig `ForeArm` name).

After ML, recipes are patched into `GESTURE_ARM_RECIPES.<pose>` and the gate re-runs.

## 9c. Full automation pipeline (internet refs + video + gate)

```bash
# fetch CMU MoCap (real internet mocap) → vessel multi-view video → pairing → gate
python runs/anim_pipeline.py --skip-train

# + multi-round ML train
python runs/anim_pipeline.py --rounds 2 --poses handsHips,wave,point,fistBump
```

| step | script |
|------|--------|
| Internet refs | `runs/anim_video/refs/fetch_internet_refs.py` → CMU .amc |
| Vessel video | `runs/anim_video_run.py` |
| Pair report | `runs/ref_pair_report.py` → `REF_PAIRING.md` |
| ML train | `runs/anim_train_loop.py` |
| Metric gate | `runs/arm_gate.py --probe3d` |

**Libraries (not AI):** Mixamo (gestures), CMU MoCap (auto), Endless Reference (walks), Pexels (optional).

**Do not** treat `_generated_hold_archive/` as ground truth.

## 10. Evolution log (append when a session earns a permanent rule)

| date | lesson |
|---|---|
| 2026-08-03 | Visual gate for gestures: "does this look like a high five?" |
| 2026-08-03 | Axis sweep: swing 3.0 → handY ~1.35 m (overhead band) |
| 2026-08-03 | highFive: library high path + poseNoCorrection forearm + straightenElbow |
| 2026-08-03 | Finger curl = local Z; fist probe idx.z ≈ −1.15 |
| 2026-08-03 | rightHigh gate `|x| > 1.95` so wave is not overhead |
| 2026-08-03 | rollSigned absolute rolls; never magnitude × lateral for raises |
| 2026-08-03 | POSE_HAND_SHAPE_SIDES for one-handed gestures |
| 2026-08-03 | Capture runner must not hang after PNGs; kill Chrome on done |
| 2026-08-03 | `arm_gate.py` + `arm_metrics.json` automated metric gate |
| 2026-08-03 | Wrong VESSEL_CAPTURE_DIR → 0 PNGs; gate must verify save path |
| 2026-08-03 | poseNoCorrection elbow uses T-pose restRel → wing pose, not akimbo |
| 2026-08-03 | handsHips: handY and \|hand.x\| both required (height vs cupping) |
| 2026-08-03 | ML: evolutionary lab + RF surrogate (`arm_ml_calibrate.py`) |
| 2026-08-03 | ML fitness 0 ≠ visual pass; probe VRM `*LowerArm` not Rig ForeArm name |
| 2026-08-03 | Multi-obj fitness: handPos + elbowAngle + silhouette + fingers |
| 2026-08-03 | Longer ES: handsHips ∠~102° fitness≈0; wave/point calibrated same path |
| 2026-08-03 | Full 3D probe: top + closeHand/Elbow/Shoulder cameras; gesture refs doc |
| 2026-08-03 | Full anim probe pack (all poses + gait strips + feet/hips closeups) |
| 2026-08-03 | Multi-round train loop `anim_train_loop.py` vs reference detail checklist |
| 2026-08-04 | Video-first capture `anim_video_run.py`; compare motion to video refs |
| 2026-08-04 | Internet ref libs: Mixamo + CMU MoCap fetch; `anim_pipeline.py` + `ref_pair_report.py` |
| 2026-08-04 | Never wipe `anim_video/refs/` when recapturing vessel clips |
| 2026-08-04 | Auto-fetch Endless Reference (yt-dlp) + CMU + Pexels; train via `anim_pipeline.py` |
| 2026-08-04 | handsHips fitness hard floor \|x\|≥0.18 + no-regress patch; gate 5/5 PASS |
| 2026-08-04 | Workspace import 45z: gait/pose transition video refs + enter timings highFive/fistBump |
| 2026-08-04 | Mixamo retarget sources saved under `runs/workspace_import_45z/TAKEAWAYS/` |
| 2026-08-04 | 4h auto worker `runs/auto_work_4h.py` (10 train loops + gate + video) |
| 2026-08-04 | Position-only gate is not enough: fistBump palm-down passed metrics |
| 2026-08-04 | Vetting: palmY/fingerZ orientation + threeQuarterRight views (`ANIMATION_VETTING.md`) |
| 2026-08-04 | ML fitness `orient` objective + fistBump wrist genes for palm-up |
| 2026-08-04 | Workspace 45z re-compare: Mixamo map ESM + fistBump palm-up enter path + torso lean |
| 2026-08-04 | Workspace 0qG = AASI ML UI only (not vessel); do not confuse with 45z |
| 2026-08-04 | MoCap suit path: CMU AMC → `mocap_targets.json` → `mocap_train.py` + orient gate |
| 2026-08-04 | Mixamo Samba FBX + FBXLoader under static/; probe via `window.__mixamoProbe()` |
| 2026-08-04 | **handY lies**: 1.4 can still be face-cover; gate celebrate/highFive handY≥1.45 |
| 2026-08-04 | Soft-elbow re-folds overhead → `elbowNoCorrection` + near-zero flex + straightenElbow |
| 2026-08-04 | **aimChain to +Y failed** on mocap-suit GLB (arms to sides) — do not use for overhead |
| 2026-08-04 | Working overhead: swing≥3.1, elbowNoCorrection 0.05, no aimChain, straightenElbow |
| 2026-08-04 | ML over-bent fistBump elbow (1.8) — author ~1.35 (~90°) by hand after visual FAIL |
| 2026-08-04 | handsHips: Rig elbow flex = bicep curl (hands UP). Use aimForearm DOWN after upper abduce |
| 2026-08-04 | Capture: disable autoWander + pin loco pos/yaw=0 between poses or batch silhouettes lie |
| 2026-08-04 | Full user pose list 22/22 metric PASS with clean batch (idle after ground+loco) |
| 2026-08-04 | Hands: Z-only curl wrote metrics but closeRightHand stayed open on mocap-suit |
| 2026-08-04 | Hands: primary curl axis **X** with **SIGN=-1** closes fist; secondary Z 0.65 |
| 2026-08-04 | Per-pose shapes: hips/guard/open/fist/point/pinch/wave; POSE_HAND_SHAPE_SIDES expanded |
| 2026-08-04 | Fist tight: max curl + PIP overshoot; glove still shows micro gaps in close |
| 2026-08-04 | Point: swing>1.7 raises to face — use ~1.48 mid-forward like fistBump band |
| 2026-08-04 | Bow needs rootPitch (~0.38) + spine fold; arm recipe alone leaves her upright |
| 2026-08-04 | shy/guard: aimForearm and pure dual-fist both still FAIL open dual-arm — open problem |
| 2026-08-04 | shy/guard: **inward roll** (invert handsHips signs) cuts sepX 0.61→0.27; keep recipes not library ViaRig |
| 2026-08-04 | shy/guard gate: sepX_max 0.22 / 0.30; PASS at 0.215 / 0.292 with roll ±1.35 / ±1.4 |
| 2026-08-04 | applyHandShape: POSE_HAND_SHAPE before HAND_SHAPES keys (guard≠semi-open) |
| 2026-08-04 | think aimForearm UP regressed to hang — pure elbow 2.35 is better face-height |
| 2026-08-04 | think **IK-to-chin**: twoBoneIK aimHand:"chin"; hand↔head 0.18m, \|x\|≈0.02 PASS |
| 2026-08-04 | **multiview_gate.py**: front+threeQuarterRight+side required; never front-only |
| 2026-08-04 | point/reach 3/4 FAIL side-T: aimHand:"forward" IK → \|x\|0.08 z0.43 PASS |
| 2026-08-04 | Deep train all 23 poses: metric+multiview PASS; listen/curious/slump/nod 3/4 polish |
| 2026-08-04 | Walk video: forceArms off gait; warm walkBlend; upright mid-stride loops |
| 2026-08-04 | Mixamo retarget live: SambaDancing.fbx → 52 bones 100% core; mixamo_retarget_run.py |
| 2026-08-04 | Loco chain: turnLeft/turnRight states + poseWalk step-turn; turn→start→walk→stop |
| 2026-08-04 | Yaw convention: +turnSign=right, −turnSign=left (+Z forward); loco_chain_run.py |
| 2026-08-04 | Mixamo pack: MIXAMO_CLIPS registry + fetch_clips + retarget --all + seed_recipes |
| 2026-08-04 | Gesture FBX need manual Mixamo download (Adobe); public: samba + mixamo.fbx only |
| 2026-08-04 | User Downloads FBX imported: wave/point/highFive/fistBump/walk/start/stop/turn — 9/9 retarget |
| 2026-08-04 | MixamoLocoLayer: start/stop/turn clips drive body; steady walk stays poseWalk |
| 2026-08-04 | Idle/Bored/SitupToIdle/LeftTurn FBX; turnLeft uses LeftTurn.fbx (not reverse) |
| 2026-08-04 | Train wave on Mixamo Waving 3/4 (swing 1.72 roll 0.48 elbow 1.48); keep HF/fist |
| 2026-08-04 | ML recipes JSON overrode wave — clear astra_arm_ml_recipes.json after manual train |
| 2026-08-04 | Hand/forearm spring colliders (astra-hands) push bust aside; larger bust hitRadius |
| 2026-08-14 | `bow` pivoted rootPitch about the HIP-HEIGHT root: feet swung to z −0.38 and rose to y 0.207 (idle 0.098) — on tiptoe, feet behind her, CoM 35 cm in front. **FIXED**: rootPitch 0, fold moved into the spine, new `rootZ` counterweight, femurs counter-rotated. Feet now land within 8 mm of idle at margin 0.40, bow depth 39°. `slump` is the same class and is NOT fixed |
| 2026-08-14 | **`rootZ`**: new per-pose fore/aft shift in HER frame (poses → gait state → driver `_stepPose`), negative = hips back. This is what any pose that moves mass forward needs; without it the fold alone carries her CoM past her toes. Ease it at 30, NOT the shared `rootEase` 10 — the path already smoothsteps it, and the lag left 4.9 cm for the blend-0.995 exactness snap to jump (2.93 m/s hip pop) |
| 2026-08-14 | `_stepMixamoStanding` hard-set the root and ignored `gait.rootY`/`rootZ`, so leaving any pose with a root offset teleported the hips — 6.0 m/s off the fixed bow. It must decay and apply them |
| 2026-08-14 | **Pose→walk "teleport" (~58 m/s, every standing pose) FIXED — and it was never about the pose.** `humanoid.update()` copies normalised hips (parked at origin) onto the RAW hips, which is right in pose mode and catastrophic in walk mode where the root is on the floor and raw hips must carry `_restHips`. Every walk START alternated ~15 frames between the Mixamo `walkStart` clip and `poseWalk`, and on each clip frame her whole body sat on the boards: hips world y 0.964 → 0.003 → 0.963 → 0.013. 0.96 m in one frame = 57.8 m/s, which is the number exactly. Same on the `stop` clip |
| 2026-08-14 | The cause of the cause: `_stepWalk` had its **own inlined copy** of `_overlayMixamoHumanoid` instead of calling it, so the first fix went into the method and changed nothing. One implementation now, with the hips convention restored inside it. **Grep for duplicated logic before concluding a fix "didn't work"** |
| 2026-08-14 | Walk mode also DROPPED the pose's `rootY`/`rootZ` in one frame (slump 2.0 m/s, bow 5.0). `_stepWalk` now decays and applies them like `_stepMixamoStanding` does. All standing poses → walk now peak 1.6–2.4 m/s with zero dropped frames |
| 2026-08-14 | **Steady walking alone peaks at 1.61 m/s hip speed (mean 1.54).** The pre-commit "hip pop < 2 m/s" gate is for HELD-POSE transitions only — judged against zero, normal walking fails it. Measure the steady-walk baseline before calling a walk transition a pop |
| 2026-08-14 | `goTo` clamps to a room bound near ±5 m; a target past it silently collapses to her current position and she never moves. Walk the other way instead of debugging the gait |
| 2026-08-14 | Pose measurements need ≥300 frames of idle BEFORE and after, or readings are contaminated: identical parameters measured upright 6 vs 36 in adjacent trials. Repeat every config twice and discard non-reproducible rows |
| 2026-08-14 | `slump` **FIXED**, and it was NOT the bow's bug — its rootPitch was already 0. Femurs were +0.12 while the pelvis folded 0.22; the two compound to 0.34 rad of leg tilt and swing the feet 11 cm BACKWARD. CoM barely moved (0.011 vs idle −0.016): the ground went backwards, not the mass forwards. Femurs → −0.20, no `rootZ` needed, margin −0.54 → +0.18 |
| 2026-08-14 | **Fix the feet before deepening a pose.** slump could not be made heavier while it was already toppling; once balanced there was margin to spend and the collapse went 8° → 22°. Keep slump clearly shallower than bow (39°) or she only owns one silhouette |
| 2026-08-14 | Sway-back slouch (pelvis tucked, hips pushed forward via +rootZ) measures UNSTABLE on this rig (−0.07 to −0.24). Do not reach for it; deepen the authored anterior-tilt fold instead |
| 2026-08-14 | **Entry-path waypoints need the same femur correction as the final pose**, or the fix is reintroduced as a mid-transition transient. Do NOT derive the waypoint value by scaling the final one to its share of the fold — that gave −0.09 and measured 8.1 cm of foot travel, worse than leaving it at REST. Measured optimum was −0.02 (2.7 cm) |
| 2026-08-14 | **Idle's own feet wander 3.8 cm** and idle occasionally measures balance-unstable during its weight shifts. That is the noise floor: stop tuning foot travel below it, and never gate a DYNAMIC pose on a single margin sample — hold it 15 s and count unstable frames instead |
| 2026-08-14 | `sleep` floor clipping **FIXED** — `leftHand` sat 15–19 cm under the boards. `_floorGuard` now solves the ARM chain to floor level (`twoBoneIK`, elbow pole above + outboard) exactly as it already did for legs. Fixed `lay` too (rightHand, −0.024). All 27 poses now pass, first clean sweep |
| 2026-08-14 | **RestlessSleep uses `Math.random()`, and it is ADDITIVE** — `apply()` does `bone.quaternion.multiply(delta)`, composing on top of whatever the pose left. (An earlier entry here said "replaces"; that was wrong.) So `POSES.sleep` still matters, but its values are only the base a random per-position delta is added to: same config measured minHandY 0.061 / 0.006 / 0.006 / 0.003 on four identical runs. **To author against sleep, neutralise `driver.sleep.apply` first** (`d.sleep.apply = () => {}`) or you are sweeping noise; then re-enable and verify across all 5 positions |
| 2026-08-14 | Anything that must HOLD during sleep still has to be a guard, not a constant — a random additive delta can push any authored value under the floor |
| 2026-08-14 | Ground poses run `GROUND_CLAMP_FEET_ONLY`, so a buried HAND is invisible to the ground clamp by design (that exclusion is right — hips/knees as offenders levitate a correct sit). Limbs other than feet need their own local guard |
| 2026-08-14 | Lying poses: `lab.camera("side"/"threeQuarter")` targets y≈0.95 and frames a floor pose off-screen. Use `camera("topClose", ~2.0)` to judge them |
| 2026-08-14 | `sleep` legs-in-the-air **FIXED**: feet were at y 0.42 / 0.53 against hips at 0.20, both shins near vertical. She sleeps PRONE (rootPitch ~pi/2 about X maps her forward axis to world DOWN), so a **positive leg `x` is hip EXTENSION and lifts the leg toward the ceiling** — the opposite of the standing intuition. Hips +0.2/+0.35 and knees +0.4/+0.55 → −0.10/−0.10 and +0.05/+0.05. Feet now 0.131, max 0.287 during a curl |
| 2026-08-14 | Author the sleep base pose NEUTRAL and let RestlessSleep supply the asymmetry — it already varies the legs per position and adds to whatever is there. A pretty asymmetric base (one knee drawn up) put the opposite toe at −0.028 in 3 of 5 positions; the symmetric base never goes under |
| 2026-08-14 | New: `astra_proprioception.mjs` measures joints from SEGMENT GEOMETRY, never quaternion-vs-restRel — VRM ships T-posed, so a hanging arm and an overhead arm are both ~90° from rest and read identical |
| 2026-08-14 | Joint flexion = `angleBetween(segA, segB)`, NOT `PI − that`. The complement is the included angle; straight limbs read 165° and pinned every elbow and knee at max strain |
| 2026-08-14 | Bind-pose calibration (`proprio.calibrate()` in the driver ctor) is the only correct neutral. Averaging early frames caught her mid-walk and froze an 81° hip as "neutral" |
| 2026-08-14 | `gait.phase` is **0 for the whole walk** — the live phase is `ctx.frame.phase` (radians). Anything keyed off `gait.phase` while walking is reading a constant |
| 2026-08-14 | Balance needs ankles **and toes** as the support polygon: the CoM is legitimately ~5 cm anterior, and an ankle-only base calls quiet standing marginal |
| 2026-08-14 | Human-in-the-loop lane: `static/js/astra_tune.mjs` + `runs/ANIMATING_BY_HAND.md` |
| 2026-08-14 | Console `import()` by URL returns the SAME live module objects; recipes are re-read every frame, so `GESTURE_ARM_RECIPES.x.y = z` shows on the next frame with no reload (verified: wave handY 1.342 → 1.527 → 1.342) |
| 2026-08-14 | `POSES[id].rootY` is also read per frame — no re-set needed after mutating it |
| 2026-08-14 | **`loco.goTo` is erased every frame while `grounded \|\| stationary \|\| queueHolds`** (astra_vessel_glb.mjs:1338). Asking her to walk out of a forced/ground pose silently no-ops. Release the pose, step until free, THEN aim |
| 2026-08-14 | `/dev/save` name is `[A-Za-z0-9_.-]{1,80}` — **no slashes**; flat names only, or 400 "bad name" |
| 2026-08-14 | `minY` on the toe JOINT reads ~0.05 standing flat, not 0 — don't read it as penetration |
