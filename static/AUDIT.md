# Vessel audit — code review, performance, accessibility

Scope: `static/js/*.mjs` (~14k lines of vessel code) and `templates/vessel.html`.
Fixed items are marked ✅; the rest are findings I deliberately did **not** act
on, because they need your call.

---

## ✅ Fixed

### 1. Allocation-free foot IK (performance)
`twoBoneIK` runs twice per frame, forever. It allocated **18 THREE objects per
call** (8 `new`, 10 `.clone()`) — ~2,160 objects/second of garbage at 60 fps.
That is not a throughput problem so much as a steady drip of short-lived objects
for the collector, and the resulting minor-GC pauses are exactly the intermittent
hitch you notice on an avatar that is otherwise moving smoothly.

Rewritten against module-scope scratch objects.

| | before | after |
|---|---|---|
| time per solve | 6.47 µs | **3.39 µs** (1.91×) |
| allocations per solve | 18 | **0** |
| garbage at 60 fps | 2,160 obj/s | **0** |

Verified numerically identical to the original across 4,000 randomised solves
(worst divergence 5.4e-6°, i.e. float rounding — sub-micron at limb scale), and
converging to 8.4e-15 m on 2,000 reachable targets.

### 2. Accessibility (WCAG 2.1 AA)
Contrast is fine — `--muted #8b919c` on `--bg #080a0e` is **6.25:1**, comfortably
over the 4.5:1 requirement, and the accent and pressed states are higher still.
The failures were elsewhere:

| # | Issue | Criterion | Severity | Fix |
|---|---|---|---|---|
| 1 | No keyboard route to move her — "double-click the floor" was mouse-only | 2.1.1 Keyboard | 🔴 Critical | Arrows/WASD nudge her camera-relative, Home stops. New `nudge()`/`halt()` API |
| 2 | HUD, action and mood text change silently | 4.1.3 Status Messages | 🔴 Critical | `role="status"` + `aria-live="polite"` |
| 3 | No focus indicator anywhere (0 `:focus` rules; custom borders hide the default) | 2.4.7 Focus Visible | 🟡 Major | `:focus-visible` outline in the accent colour |
| 4 | Canvas is the entire content but had no name or role | 1.1.1 Non-text Content | 🟡 Major | `role="img"` + `aria-label` + `tabindex="0"` |
| 5 | Follow toggle signalled state by colour only | 4.1.2 Name/Role/Value | 🟡 Major | `aria-pressed`, kept in sync on click |
| 6 | Perpetual motion — aura pulse, bobbing crystals, camera lerp, unprompted wandering | 2.3.3 Animation from Interactions | 🟡 Major | `prefers-reduced-motion` honoured in CSS *and* the 3D scene |
| 7 | Error panel not announced | 4.1.3 | 🟢 Minor | `role="alert"` |

On reduced motion the decorative layers damp to 6–15% and she stops roaming
unprompted — but she keeps breathing, blinking and responding, because *she* is
the content. Turning her off would defeat the purpose of the page.

---

## Findings NOT actioned — your call

### 3. Dead code (~8.1k lines)
Never referenced by any template or import:

| File | Lines | Note |
|---|---|---|
| `js/GLTFLoader.module.js` | 4,663 | superseded by `vendor/jsm/loaders/GLTFLoader.js` |
| `js/astra_vessel_app.js` | 1,315 | **has a `postMessage` listener with no origin check** |
| `js/astra_vessel.js` | 1,066 | **same** |
| `js/astra_tune.mjs` | 505 | |
| `js/astra_gait_probe.mjs` | 250 | |
| `js/astra_arm_probe.mjs` | 69 | |

The live `astra_vessel_glb.mjs` **does** check `ev.origin`, so the running page
is fine. The two orphans do not — worth deleting rather than leaving a listener
pattern around that someone might copy.

I did not delete anything: that is destructive and some of these may be probe
harnesses you still use.

### 4. Divergent duplicate modules
`static/js/vessel/` holds stale copies that have drifted badly from the live ones:

| File | `js/vessel/` | `js/` |
|---|---|---|
| `astra_ik.mjs` | 185 lines | 512 |
| `astra_rig.mjs` | 673 | 1,245 |
| `astra_vessel_glb.mjs` | 730 | 2,354 |

Nothing imports the copies. The hazard is editing the wrong file and wondering
why nothing changes — which is a genuinely expensive afternoon.

### 5. Swallowed errors (46 sites)
46 `catch` blocks whose body is only a comment. The AASI protocol explicitly
forbids this ("swallowed errors are why ASTRA sometimes runs cycles that
silently accomplish nothing"), and the same reasoning applies here: a spring
solver or IK pass that throws every frame currently looks identical to one that
works. A rate-limited `warnOnce(tag, err)` helper would surface them without
spamming the console at 60 fps.

### 6. Timers never cleared
Three `setInterval`s (`pollState` at 2.5 s, plus two UI pollers), no
`clearInterval` anywhere. Harmless while the page lives for its whole session;
it becomes a leak the moment the vessel is mounted/unmounted in a SPA shell.

### 7. Touch targets
`#pose-strip .btn` and `#debug-actions .btn` are 26 px tall. That passes WCAG
2.2 AA (24×24) and fails 2.1 AAA (44×44). Advisory only — flagged because the
pose strip has 26 buttons in a scrolling box, which is the fiddliest control on
the page.

---

## What looks good
- `astra_vessel_glb.mjs` validates `ev.origin` on `postMessage` — the one that matters.
- The frame loop is wrapped so a throw cannot kill `requestAnimationFrame` permanently.
- Scratch-object reuse is already the house style in `astra_rig.mjs` and
  `astra_vrm_driver.mjs`; the IK was the outlier, not the norm.
- No secrets, no injection surface, no unbounded loops in the render path.
