# Workspace import study (45z + 0qG) → Astra improvements

Date: 2026-08-04 (updated after full re-compare)

## Sources

| Zip | Extract | What it is |
|-----|---------|------------|
| `45zSGdTcwxCNFA2M-grok-workspace.zip` | `runs/workspace_import_45z/` | **Astra TS vessel** (Vite + three-vrm + gait/gestures) |
| `0qGiXYanX37OHyTF-grok-workspace.zip` | `runs/workspace_import_0qG/` | **AASI ML lab UI** (calibrate/evolve dashboards) — **not** the 3D vessel |

## Structure comparison

### 45z (import) vs current vessel

| Import (`src/lib/`) | Current (`static/js/`) | Verdict |
|---------------------|------------------------|---------|
| `vrm-gesture-arms.ts` | `astra_arm_kinematics.mjs` | Current is richer (Rig recipes + ML). Import eulers are **normalized UniVRM**, not 1:1. |
| `vrm-pose-paths.ts` | `astra_vrm_pose_paths.mjs` | Current already has multi-key highFive/fistBump/wave. Import timings ported. |
| `vrm-poses.ts` | `astra_vrm_poses.mjs` | Library bones + torso lean — **ported torso lean for fistBump**. |
| `vrm-gait.ts` / `footstep-gait.ts` | `astra_vrm_gait.mjs` / `astra_footstep_gait.mjs` | Do **not** wholesale replace (measured stack). |
| `two-bone-ik.ts` | `astra_ik.mjs` | Keep current. |
| `vrm-anim-l2/l3` | `astra_face.mjs` | Face stack already deeper here. |
| `load-mixamo-animation.ts` | **was missing** → `astra_load_mixamo_animation.mjs` | Ported map + stub. |
| `mixamo-vrm-rig-map.ts` | **was missing** → `astra_mixamo_vrm_rig_map.mjs` | Ported full map. |
| `vrm-idle-emotion.ts` | (none) | Future: mood-driven idle amp. |
| `jiggle.ts` | springs in vessel | Future secondary-motion tuning. |
| `refs/*.mp4` | `runs/anim_video/refs/` | Copied earlier. |

### 0qG (AASI lab)

Panels: overview / calibrate / automate / evolve / debug / improve / lab.  
In-browser neural net + evolution member fitness. **Idea only** for our train loop UI — not applied to vessel bones.

## Improvements applied this pass

1. **Mixamo bone map ESM** — `static/js/astra_mixamo_vrm_rig_map.mjs`
2. **Mixamo loader stub** — `static/js/astra_load_mixamo_animation.mjs` (full retarget in TAKEAWAYS)
3. **fistBump palm-up** — recipe wrist.roll/forearmTwist + library `rightHand.y` bias + enter-path palm-up stages
4. **fistBump torso lean** — spine/chest/head from import silhouette (poses + paths)
5. **Orientation gate** (earlier) — palmY/fingerZ; 3/4 views default
6. **point gate** — `handZ_min` (forward reach) instead of unreliable index-axis fingerZ

## Not ported (and why)

| Item | Why |
|------|-----|
| Full TS gait / VrmVessel | Different coordinate system (normalized vs Rig). |
| Normalized gesture eulers as recipe numbers | Would break Rig character-space recipes. |
| Live Mixamo FBX player | Needs FBXLoader vendor + .fbx assets. Map is ready. |
| Idle emotion / jiggle | Lower risk/reward until arms/gait stable. |
| 0qG AASI UI | Separate product; optional later for train dashboards. |

## MoCap suit training (2026-08-04)

Real suit data now drives targets:

```bash
python runs/mocap_amc.py          # CMU .amc → mocap_targets.json
python runs/mocap_train.py        # train + orient gate
```

| Asset | Path |
|-------|------|
| CMU AMC | `runs/anim_video/refs/cmu_*.amc` |
| Targets | `runs/anim_video/refs/mocap_targets.json` |
| Mixamo Samba | `static/animations/SambaDancing.fbx` |
| FBXLoader | `static/js/vendor/jsm/loaders/FBXLoader.js` |
| Probe | `window.__mixamoProbe()` in lab |

## Still open (high value)

1. Full Mixamo retarget playback on VRM (map ready; retarget body in TAKEAWAYS)
2. Mood idle styles from `vrm-idle-emotion.ts`
3. Side-by-side visual QA using gait/pose ref videos

## How to re-extract

```powershell
# already at runs/workspace_import_45z and runs/workspace_import_0qG
# (node_modules excluded)
```
