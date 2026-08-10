# Animation gesture references (social arms)

Sources distilled for Astra’s probe + ML fitness. Prefer **3+ views**
(front, side, **top**) and **component close-ups** (hand, elbow).

## Why top-down + close-ups

| View | What it catches that front/side miss |
|------|--------------------------------------|
| **Top** | Hand lateral spread (akimbo vs cupping), arm plan silhouette, wrist overshoot behind back |
| **closeHand** | Fist vs open palm, index isolation, thumb wrap |
| **closeElbow** | Flex angle silhouette, soft-elbow fold, wing vs hinge |
| **closeShoulder** | Abduction / shrug vs hang |

Hand-pose tutorials routinely check **top view** when placing fingers and
thumb (e.g. pointing direction on the ground plane). Full-body gates that
only use front/side pass bad akimbo (hands on belly with correct handY).

## Gesture silhouettes (acceptance)

### highFive
- **Front:** Hand above head line; open palm toward partner; elbow soft not locked.
- **Side:** Arm rises nearly vertical; hand not at face; forearm ~aligned with upper.
- **Top:** Hand near center-line or slightly toward partner; not a side-T reach.
- **closeHand:** Fingers open, slight splay; thumb not fist-wrapped.
- Refs: open-palm greeting / high-five illustration sets; contrast with fist-bump.

### fistBump
- **Front:** Closed fist mid-chest height, forward; one arm only.
- **Side:** Elbow ~90°; fist toward camera +Z; knuckles lead.
- **Top:** Fist on center-forward arc, not wide side.
- **closeHand:** Ball fist; all digits curled (index \|z\| large on this VRoid).
- Refs: fist-bump vs high-five showdowns; pentagon fist construction sketches.

### wave
- **Front:** Open hand raised near head/shoulder; elbow bent (not salute overhead).
- **Side:** Not a full forward reach; forearm folds so hand sits by face.
- **Top:** Hand out lateral/forward of shoulder, not pure side-T.
- **closeHand:** Open, relaxed MCP flex; wave shape not claw.
- Refs: greeting gesture packs; animation “hello” holds.

### point
- **Front:** One arm forward; index extended; other digits curled.
- **Side:** Arm mostly straight (small elbow flex); hand forward of torso.
- **Top:** Point direction clear on plan (hand ahead of shoulder).
- **closeHand:** Index straight; middle/ring/little clearly flexed.
- Refs: pointing finger illustrations; hand-pose top-view aiming tutorials.

### handsHips (akimbo)
- **Front:** Elbows **out**; hands on **lateral waist** (not belly cup, not wing-T).
- **Side:** Hand on hip shelf; elbow behind hand; ~90° elbow.
- **Top:** Elbows form wide diamond; hands closer to body than elbows (outboard elbows).
- **closeHand:** Soft rest or light press on hip; not prayer-center.
- Refs: PoseMy.Art “hands on hips” / “confident standing holding hips”; fashion akimbo; fitness “hands on hips” stance.
  - https://posemy.art/hands-on-hips-poses/
  - Classic akimbo: hands plant on iliac crest, elbows posterior-lateral.

## Probe checklist (automated)

For each gesture capture:

1. `front`, `sideRight`, `back` — full body
2. `top` — plan silhouette
3. `closeRightHand`, `closeElbow` — detail
4. Bone metrics: hand XYZ, elbow XYZ, elbowAngleDeg, armMax, finger curl

## ML fitness hooks (from refs)

| Term | Reference basis |
|------|-----------------|
| handY / \|handX\| / handZ bands | Front+side+top acceptance boxes |
| elbowAngleDeg ~90° akimbo / wave | Side hinge silhouette |
| elbow \|x\| > hand \|x\| | Top-view outboard elbows (akimbo) |
| handY < elbowY | Side: hands drop to hips |
| fist \|idx.z\|, open palm ~0 | closeHand |

## Practical refs (external)

- PoseMy.Art hands-on-hips collection (multi-angle 3D)
- SK Animation “Good Hand Pose” tutorials (top view for finger aim)
- Gesture illustration sets: high-five / fist-bump / wave / point icons
- Live self-reference: photograph your own hand from front, side, **top**

## Full animation / gait probe

```bash
# All poses + walk/stroll strips + close feet/hips/hands
python runs/anim_probe_run.py --mode all --timeout 500

# Multi-round train social arms against multi-obj fitness + 3D probe
python runs/anim_train_loop.py --rounds 3 --gens 12 --pop 10 \
  --poses handsHips,wave,point,fistBump
```

Outputs:

| path | content |
|------|---------|
| `runs/anim_probe/<pose>/<view>/` | Still packs for every pose |
| `runs/anim_probe/gait/` | Walk phase stills (mid / heel-strike / toe-off) |
| `runs/anim_train/roundN/<pose>/` | Per-round best detail shots |
| `runs/anim_train/TRAIN_HISTORY.md` | Fitness trend + compare checklist |

### Gait / locomotion detail (clinical anchors)

From Perry *Gait Analysis* (stature-normalised; also in `astra_gait_probe.mjs`):

| quantity | target |
|----------|--------|
| duty factor | 0.60–0.62 |
| step length | ~0.41 × stature |
| peak toe clearance | ~0.02 × stature |
| stance-foot slip | 0 |
| double support | ~0.20 |

**Views for gait:** `sideRight` (clearance / slip), `front` (base of support), `top` (path / foot placement), `closeFeet` (plant / toe).
