# Video animation references & comparison workflow

Stills miss motion fidelity: wave flutter, fist settle, walk rollover, foot
skate. **Judge with video at 1× and 0.25×**, next to a reference video of the
same action.

## Capture our vessel as video

```bash
# Social gestures + walk, multi-view continuous clips @ 15 fps × 2.2 s
python runs/anim_video_run.py \
  --only highFive,fistBump,wave,point,handsHips,walk \
  --fps 15 --seconds 2.5 \
  --views front,sideRight,top,closeRightHand,closeElbow \
  --timeout 450
```

Output: `runs/anim_video/<clip>/<view>.mp4` + `INDEX.md`

Also:

```bash
# Still packs (detail) for all poses + gait
python runs/anim_probe_run.py --mode all --timeout 500

# Multi-round ML train (arms) then probe3d
python runs/anim_train_loop.py --rounds 3 --gens 12 --pop 10
```

## What to watch (by action)

| Action | Watch in video | Fail if… |
|--------|----------------|----------|
| **highFive** | side + front: rise, soft elbow, open palm hold | Hand stops at face; palm closes; arm T-poses |
| **fistBump** | front + closeHand: fist forms + holds mid | Fingers open mid-motion; arm drifts down |
| **wave** | front + closeElbow: elbow stays bent while hand flutters | Arm locks straight; no flutter; hand at hip |
| **point** | closeHand + side: index stays straight; other digits curled | All fingers open; elbow collapses |
| **handsHips** | side + top: hands park on waist, elbows out | Hands meet on belly; elbows wing T; pop to pose |
| **walk** | side + closeFeet: heel→flat→toe, no slide | Planted foot slides; feet float; march |

## Video reference sources (study, don’t ship)

Use **short loops** of real humans or solid animation reels:

| Need | Where to look |
|------|----------------|
| Walk / stroll cycles | Mixamo walk previews; YouTube “walk cycle reference side view”; Perry gait lab clips |
| Wave / hello | Stock “woman waving hello” side+front; animation greeting reels |
| High five / fist bump | Stock “friends high five slow motion”; fist-bump tutorials (hand construction) |
| Point | “person pointing” profile + front; hand-pose top-view tutorials |
| Hands on hips / akimbo | PoseMy.Art hands-on-hips (spin 3D); fashion “hands on hips” runway loops |
| Hand detail | SK Animation “Good Hand Pose” (top view for fingers) |

**How to use a ref video**

1. Download or scrub a 2–4 s loop of the action (side + front if possible).
2. Put a copy or URL note under `runs/anim_video/refs/` (optional local files).
3. Open ref and vessel clip side-by-side (same view).
4. Scrub: contact / extreme / settle frames must rhyme, not just end pose.
5. Mark FAIL on any small detail (thumb, elbow hinge, foot roll).

Suggested folder:

```
runs/anim_video/refs/
  README.md          # URLs + which clip they pair with
  wave_side_ref.mp4  # optional local downloads
  walk_side_ref.mp4
```

## Why video beats stills

| Still gate | Video catches |
|------------|----------------|
| End pose handY OK | Pop into pose, then drift |
| Fist curl on one frame | Fist opens mid-hold |
| Elbow angle mid-range | Hyperextension every other frame |
| Foot Y low | Continuous skate during stance |

## Fidelity checklist (pass only if video agrees)

- [ ] Motion is continuous (no 1-frame teleport)
- [ ] Secondary motion present where expected (wave flutter, soft settle)
- [ ] Contact moments readable (fist bump depth, foot plant)
- [ ] Top view plan matches reference (not wrong lateral spread)
- [ ] Close-up hand matches reference digit pose for whole clip
- [ ] Gait: stance foot still mid-stance; swing clears without kick

## Pipeline map

| Tool | Role |
|------|------|
| `anim_video_run.py` | Continuous multi-view **video** packs |
| `anim_probe_run.py` | Full pose library **stills** + detail |
| `anim_train_loop.py` | Multi-round ML arm calibrate + probe3d |
| `arm_gate.py` | Metric regression on social set |
| `arm_ml_calibrate.py` | Single/multi pose evolutionary fit |

**Rule:** when number, still, and video disagree, trust **video vs reference video**, then fix, then re-capture video.
