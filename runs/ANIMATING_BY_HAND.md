# Animating Astra by hand

For Jasper. The counterpart to `.claude/skills/animating-astra` — that one is
written for the agent, this one is written for the eye.

---

## Why this split exists

Everything about her body can be measured. Almost nothing about her body can be
*judged* from the measurement. The clearest example in this repo's history: a
fist bump passed every position gate — hand height, arm extension, elbow angle,
finger curl — with the palm facing the floor. The numbers said PASS. It was
not a fist bump.

So the division of labour is:

| you | me |
|---|---|
| **is this right?** | is this reachable, stable, reproducible? |
| what a body actually does | what the four systems will do to it |
| which frame is wrong, and why | which constant produces that frame |
| the target | the plumbing to hit it |

You do not need to learn the rig to be useful here. You need to be able to say
**"frame 14, her weight is on the wrong foot"** — and I can find and move the
number. What kills sessions is me guessing at "does that look like a wave?"

---

## Setup — two commands, once

```bash
cd "C:\Users\Jaspe\.grok\worktrees\astra-virgin-start-final-astra-virgin\astra" && python vessel_dev.py --port 8099
```

Open `http://127.0.0.1:8099/vessel?lab=1` in Chrome. The `?lab=1` matters: it
turns on `preserveDrawingBuffer` (screenshots come back blank without it) and
lets the clock be driven by hand.

Open DevTools (F12) → Console, and paste:

```js
await import("/static/js/astra_tune.mjs"); T.help()
```

That is the whole setup. `T` is now yours.

---

## Lane A — tuning a pose live (start here)

This is the fast loop: about two seconds per change, no reload, no restart.
It works because every change writes into the same live object the running
vessel reads *every frame*.

```js
T.pose("wave")                       // hold it, settle it, print the numbers
T.look("threeQuarterRight")          // front | sideRight | threeQuarterRight | top | closeRightHand
T.arm("wave.right.upper.swing", 2.1) // change it — visible on the next frame
T.nudge("wave.right.elbow", -0.2)    // or bump it relative
T.undo()                             // that was worse
T.shot("wave_try3")                  // save front + 3/4 + side to _captures\
T.report("wave")                     // paste this block to me and I'll patch the source
```

**Look at 3/4 before you look at front.** Front hides a point that is actually
sticking out sideways, and hides every palm-roll error there is. The order that
catches the most is `threeQuarterRight` → `front` → `sideRight`.

(The `close*` views frame tighter than the body views but are not macro shots —
something in the orbit controls is holding the camera back. Good enough to read
a wrist, not good enough to count knuckles. Worth fixing if it starts costing
you calls; tell me if it does.)

### The vocabulary

Arms are described in four numbers per joint. Angles are radians (π ≈ 3.14).

| knob | means | feel for it |
|---|---|---|
| `swing` | lifting the arm forward/up from a hang | `0` hang · `1.3` mid-forward · `1.7` wave · `2.0` face height · `3.05` overhead |
| `roll` | out to the side (abduction) | `0.1` close to body · `0.9` elbow well out · `1.4` tucked inward when negative |
| `twist` | rotation along the upper arm | small, usually ±0.5 — this is what turns a palm |
| `elbow` | flex at the elbow | `0` straight · `0.4` soft · `1.45` square (~90°) |
| `forearmTwist` | forearm supination — **this is what turns a palm up**, not the wrist | ±0.7 is a lot |
| `wrist` | last small adjustment | keep it small; >0.5 reads as a snapped wrist |

Reading the numbers `T.m()` gives back:

| field | healthy | what it catches |
|---|---|---|
| `handY` | idle ≈ 0.93 | height — but height alone lies, see below |
| `armMax` | > 0.15 to read at a glance | whether the gesture registers at all |
| `elbowR` | 180° straight, 90° square | folded-up arms |
| `palmY` | > 0 = palm up | the fist-bump failure |
| `fingerZ` | > 0 = pointing at camera | a point that aims nowhere |
| `sepX` | hands apart, metres | shy/guard collapsing into each other |
| `minY` | ≈ 0.05 standing | below −0.03 = through the floor · above 0.35 = levitating |

### Two systems own arms — check which one first

```js
T.list()   // prints every pose and which system owns its arms
```

- **`recipe`** → use `T.arm("point.right.upper.swing", 1.4)`
- **`library`** → use `T.body("highFive.bones.rightUpperArm.x", -2.05)`

Using the wrong one is the single most common way to spend an hour changing a
number that nothing reads. `T.arm()` on a library pose throws and tells you.

`T.body()` also owns the whole body — torso, legs, and the root:

```js
T.body("sit.rootY", -0.45)              // how low she sits
T.body("bow.rootPitch", 0.38)           // a bow needs the root to pitch; arms alone stay upright
T.body("sit.bones.leftLowerLeg.x", 1.4) // knee bend
```

---

### A real one to start on

`fistBump` is failing right now, on this branch, measured 2026-08-14:

```
T.pose("fistBump")
→ handY 1.259  armMax 0.472  elbowR 119.7°  palmY -0.901  fingerZ 0.910
```

Height passes. Extension passes. Elbow is in band. `palmY -0.901` means her
palm is turned almost fully toward the floor — the exact failure that got
through a position-only gate once already. The gate wants `palmY ≥ 0.20`.

I swept the three candidate knobs for you, so you start from measurement
instead of from my guess:

| knob | value | palmY | fingerZ | elbow |
|---|---|---|---|---|
| `forearmTwist` | 0.35 *(current)* | −0.98 | 0.99 | 140° |
| `forearmTwist` | −1.2 | −0.36 | **0.20** | 131° |
| `upper.twist` | anything | **no effect** | — | moves elbow only |
| `wrist.roll` | 0 | −0.29 | 0.90 | 120° |
| **`wrist.roll`** | **−0.5** | **+0.15** | 0.89 | 120° |
| **`wrist.roll`** | **−1.0** | **+0.55** | 0.88 | 120° |

So `forearmTwist` — the knob the docs say owns palm-up — cannot get there, and
buys every bit of palm by destroying `fingerZ` (the fist stops pointing at the
person). `wrist.roll` gets there cleanly and changes nothing else.

And here is why this needs you rather than a script: −1.0 rad of wrist roll is
57° of radial deviation. **A human wrist does about 20°.** The metric will go
green on a hand that is bent in a way a wrist cannot bend — and this repo has
made exactly that mistake before, on `offer`, where a 0.85 rad roll scored fine
and was the worst-looking hand of all 27 poses.

```js
T.pose("fistBump"); T.look("threeQuarterRight")
T.arm("fistBump.right.wrist.roll", -0.5)
T.m()          // palmY +0.15 — nearly passing
T.arm("fistBump.right.wrist.roll", -1.0)
T.m()          // palmY +0.55 — passing
```

Look at both. Tell me which one is a fist bump and which one is a broken wrist,
and whether the honest answer is "neither — the whole forearm needs to come
round instead". That call is yours, and it is the one I cannot make.

---

## Lane B — frame by frame

For motion (walking, turning, standing up), stills of the end pose tell you
nothing. Step it.

```js
T.live(false)        // take the clock — nothing advances unless you say so
T.f(1)               // one frame
T.f(1); T.f(1); ...  // walk through it
T.strip("gait", 24)  // 24 consecutive frames to _captures\, one PNG each
T.live(true)         // hand the clock back to real time
```

Open the strip folder and arrow-key through it. That is the closest thing to a
timeline this rig has, and it is where you will out-perform every automated gate
in the repo.

Use **≥16 frames per gait cycle**. Eight is too coarse to see the foot roll
through the step; thirty is where drag becomes obvious.

```js
T.walkTo(1.8, 2.2, 9)   // walk somewhere; prints the turn → start → walk → stop chain
```

Things worth staring at, because each was a real defect here:

- **Does the planted foot slide?** Pick a floor tile, watch one foot across a
  whole stance. It should not move at all. (It was slipping 0.94 m/s.)
- **Does the head lead the turn?** A healthy turn goes head → chest → hips, head
  first by 0.2–0.4 s. All three arriving together is a clinical marker, and this
  rig had the exact inverse — head arriving 0.2 s *late*.
- **Standing up: does she lean forward before she rises?** Real sit-to-stand
  throws the chest forward over the feet *while the seat still has the weight*.
  Without it she just translates upward and reads as levitating out of the chair.
- **Both feet ever off the ground?** That is running, not walking.

---

## Lane C — bring in real motion (highest bandwidth)

Hand-tuning is right for a held pose. For anything with timing in it, importing
beats authoring, and this repo already has the pipe:

1. Get an FBX — Mixamo (free Adobe account, "Without Skin", 30 fps) is what the
   existing clips came from. Walk, turn, idle, wave, point, high five, fist bump
   are already in.
2. Drop it in `runs/` (the same place the last batch landed).
3. Tell me the file and what it should drive.

Retarget → probe → gate is `runs/mixamo_retarget_run.py`, and 9/9 of your last
download retargeted cleanly. If you can act something out on your phone and find
the nearest Mixamo clip, that is worth more than an hour of me nudging radians.

---

## What to send me

The single most useful message you can send:

```
POSE: wave
"the arm is right but the hand is limp — the palm should face me, not the floor"
<paste the T.report("wave") block>
```

That is: a verdict, a reason, and the state. With those three I can patch the
source and re-gate without a single guess. Screenshots from `T.shot()` are a
bonus — `_captures\` is where they land.

If a thing looks wrong and you cannot name why, say that too. "Something is off
about her shoulders in the walk" is a real signal and I can go measure shoulders.

---

## Traps that will eat your afternoon

- **The browser tab must be visible.** Hide the window and the real-time clock
  stalls — she freezes and nothing is broken. `T.f()` and `T.strip()` work
  regardless, which is exactly why they exist.
- **`goTo` is cancelled while a pose is forced.** Every frame she is posed or
  getting off the floor, the vessel resets her destination to where she already
  is. Ask her to walk straight out of `sit` and she stands there, no error.
  `T.walkTo()` waits for her to be free before aiming her — use it rather than
  `v.goTo`.
- **Chrome caches modules.** Anything I change in a `.mjs` needs a hard reload
  (Ctrl+Shift+R). Otherwise you are looking at old code and "fixing" a ghost.
- **`astra_arm_ml_recipes.json` silently wins.** If that file has anything in it
  other than `{}`, it overrides the recipe for those poses and your `T.arm()`
  edits do nothing. `T.help()` warns you if this is the case.
- **`rest` and `speak` look broken and are not.** `rest` sits 0.018 m from idle
  by design. `speak` resolves to idle unless she is *actually talking* — test it
  with `T.say("hello")`, not `T.pose("speak")`.
- **handY lies.** 1.4 can still be a hand covering her face. Height plus a 3/4
  view, never height alone.
- **Nothing you do in the console is permanent.** It is all live memory. Reload
  and it is gone; `T.resetAll()` if you want it gone sooner. The numbers only
  become real when they go into the source, which is my half.
