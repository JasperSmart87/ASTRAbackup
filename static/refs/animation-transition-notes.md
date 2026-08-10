# Astra animation reference notes

## Source model
- `config.vrm` (VRoid 2.14) — active as `/models/Astra.vrm`
- Springs: hair 73 / skirt 18 / bust 4
- Hair stiffness: **smoothstep** (firm roots, free outer third)

## Walk cycle (footstep IK) — key ideas
1. **Contact** — heel lands, support leg nearly straight, opposite arm forward
2. **Pass / Mid** — free foot passes stance ankle, max hip height (bob peak)
3. **Down** — lowest COM after double support absorb
4. **Swing** — free foot arcs with knee flex; no skating (plant lock)
5. **Arms** — contralateral to legs; hang Z fixed (L −1.48 / R +1.48), swing on X/Y
6. **Spine** — slight forward lean + counter-rotate to pelvis yaw

## Pose transitions (runtime)
On pose change:
1. Snapshot **last applied bone eulers** → `fromBones` (beginning state)
2. `poseBlend` 0→1 over duration (smoothstep ease)
3. Applied bones = lerp(fromBones, targetPose+idle/walk, poseBlend)
4. Durations: ground poses ~0.7s, walk ~0.4s, gestures ~0.35s, default ~0.48s

This preserves the visual pose at the moment of change (no pop from T-pose).

## Idle
Multi-phase: weight L/R, glance, settle, micro-stretch + continuous breath.

## Hair spring curve (Natural)
| t (root→tip) | stiff (approx) |
|---|---|
| 0.0–0.55 | ~0.52 (flat firm) |
| 0.55–1.0 | smoothstep down to ~0.24 |

## Recorded reference
- `astra-pose-transition-ref.mp4` — Idle/Walk/Sit/Wave/Bow/Lay sequence
- `astra-gait-ideal-ref` — generated ideal walk cycle (if present)
