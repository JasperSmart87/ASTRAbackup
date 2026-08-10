# Better ways to vet Astra animation (research → practice)

Date: 2026-08-04  
Problem: metric gate can **PASS** while the picture is wrong (e.g. fistBump **palm down** when it should face **up**). Position alone is not enough.

## Research takeaways

### 1. Multi-view is mandatory (not optional polish)
- Multi-view silhouettes and inclined / 3/4 cameras reveal orientation and limb interpenetration that front-only metrics miss.  
- Classic: Vlasic et al. *Articulated mesh animation from multi-view silhouettes* — pose fit uses **visual hull** across views.  
- Perceptual studies render with an **inclined / 3/4 camera** so both local hand orientation and global pose read clearly (4DHumanPercept / 4DHumanQA, Rekik et al. 2025).

**Apply:** default capture / ML shots / video include `front`, `threeQuarterRight`, `sideRight`, `top`, `closeRightHand`.

### 2. Single geometric features ≠ perception
- 4DHumanQA: individual geometry/motion features correlate poorly with MOS alone; a **weighted combination** supervised by human labels works (~90% correlation).  
- LPIPS on stills alone underperforms for 3D human motion.

**Apply:** multi-objective fitness: handPos + elbow + silhouette + **orientation** + fingers. Do not declare win on one objective.

### 3. Local joint orientation (twist) is a first-class error
- Research distortion catalogs include **joint twist** as a common unnatural artefact (shoulders/wrists).  
- Our fistBump bug is exactly this class: wrist/forearm twist left palm facing −Y.

**Apply:** probe **palm normal** and **finger direction** in world space; gate and train on them.

### 4. Position vs orientation checklist
| Layer | What | Example fail if missing |
|-------|------|-------------------------|
| Position | hand Y/X/Z, armMax | hand too low |
| Angle | elbow hinge deg | straight arm on fistBump |
| Orientation | palm normal, finger aim | fist palm down |
| Silhouette multi-view | 3/4 + top | looks ok front, wrong from side |
| Motion (video) | flutter, hold, path | still OK, motion wrong |

### 5. Human-in-the-loop remains final
- Automated scores are necessary but not sufficient.  
- Ask: “Does this look like a fist bump / wave?” on **front + 3/4 + close hand**.

## Pose-specific orientation targets (character space)

| pose | palm | fingers / knuckles |
|------|------|--------------------|
| **fistBump** | palm **up** (normal.y ≥ 0.25) | knuckles / fist face roughly **forward** (+Z) |
| **highFive** | palm toward partner / camera | hand high, open |
| **wave** | palm roughly outward / forward | hand face-height |
| **point** | index along +Z-ish | not palm-up fist |
| **handsHips** | palm toward hip | elbows out (top diamond) |

## Tooling changes (this session)

1. `arm_capture.html` — probe `palmY`, `palmZ`, `fingerZ`, `fingerY`; views include 3/4.  
2. `arm_gate.py` — rules for `palmY_min` etc.  
3. `arm_ml_lab.html` — orientation objective in fitness; 3/4 shots; wrist genes for fistBump.  
4. Video / pipeline defaults — `threeQuarterRight` in view lists.  
5. Skill — measure-change-measure includes orientation + 3/4 views.

## Review ritual (after every train)

1. Gate metrics (incl. orientation).  
2. Open **front + threeQuarterRight + closeRightHand** PNGs/mp4.  
3. Compare to `runs/anim_video/refs/*_pexels.mp4` (real stock).  
4. If palm wrong → fix wrist/forearmTwist recipe, re-train that pose only.  
5. Picture wins when number and eye disagree — then **fix the metric**.
