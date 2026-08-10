# Arm gate report

- generated: `2026-08-04 22:20:04`
- capture_rc: `0`
- idleHandY: `0.9150544920418466`

## Metric results

| pose | result | checks | handY | palmY | fingerZ | armMax | note |
|---|---|---|---:|---:|---:|---:|---|
| wave | **PASS** | 4/4 | 1.341 | 0.935 | 0.448 | 0.5354 | raised open hand: ok |
| point | **PASS** | 7/7 | 1.345 | 0.966 | 0.277 | 0.5709 | forward arm + index (3/4 not side-T): ok |
| highFive | **PASS** | 3/3 | 1.794 | -0.028 | 0.292 | 0.883 | overhead open palm (straight up, not face-cover): ok |
| fistBump | **PASS** | 6/6 | 1.258 | 0.467 | 0.434 | 0.4727 | mid-forward fist palm-up: ok |

## Visual gate (manual) — **3/4 required**

Open **in this order** for every pose: front → **threeQuarterRight** → sideRight → closeRightHand.
3/4 catches palm roll and depth that front-only and side-only miss.
Also run: `python runs/multiview_gate.py --only <poses>` for coverage.
Refs: `runs/ANIMATION_GESTURE_REFERENCES.md`, `runs/ANIMATION_VETTING.md`

### wave

- **front**: `runs/arm_video/wave/front/frame_05.png`
- **threeQuarterRight**: `runs/arm_video/wave/threeQuarterRight/frame_05.png`
- **sideRight**: `runs/arm_video/wave/sideRight/frame_05.png`
- **top**: `runs/arm_video/wave/top/frame_03.png`
- **closeRightHand**: `runs/arm_video/wave/closeRightHand/frame_03.png`
- **closeElbow**: `runs/arm_video/wave/closeElbow/frame_03.png`
- **closeShoulder**: `runs/arm_video/wave/closeShoulder/frame_03.png`

### point

- **front**: `runs/arm_video/point/front/frame_05.png`
- **threeQuarterRight**: `runs/arm_video/point/threeQuarterRight/frame_05.png`
- **sideRight**: `runs/arm_video/point/sideRight/frame_05.png`
- **top**: `runs/arm_video/point/top/frame_03.png`
- **closeRightHand**: `runs/arm_video/point/closeRightHand/frame_03.png`
- **closeElbow**: `runs/arm_video/point/closeElbow/frame_03.png`
- **closeShoulder**: `runs/arm_video/point/closeShoulder/frame_03.png`

### highFive

- **front**: `runs/arm_video/highFive/front/frame_05.png`
- **threeQuarterRight**: `runs/arm_video/highFive/threeQuarterRight/frame_05.png`
- **sideRight**: `runs/arm_video/highFive/sideRight/frame_05.png`
- **top**: `runs/arm_video/highFive/top/frame_03.png`
- **closeRightHand**: `runs/arm_video/highFive/closeRightHand/frame_03.png`
- **closeElbow**: `runs/arm_video/highFive/closeElbow/frame_03.png`
- **closeShoulder**: `runs/arm_video/highFive/closeShoulder/frame_03.png`

### fistBump

- **front**: `runs/arm_video/fistBump/front/frame_05.png`
- **threeQuarterRight**: `runs/arm_video/fistBump/threeQuarterRight/frame_05.png`
- **sideRight**: `runs/arm_video/fistBump/sideRight/frame_05.png`
- **top**: `runs/arm_video/fistBump/top/frame_03.png`
- **closeRightHand**: `runs/arm_video/fistBump/closeRightHand/frame_03.png`
- **closeElbow**: `runs/arm_video/fistBump/closeElbow/frame_03.png`
- **closeShoulder**: `runs/arm_video/fistBump/closeShoulder/frame_03.png`


## How to re-run

```bash
python runs/arm_gate.py --probe3d
python runs/arm_gate.py --only highFive,fistBump,wave,point,handsHips,think --probe3d
python runs/multiview_gate.py --only highFive,fistBump,wave,point,think
```

Metrics catch regressions; **picture still wins** when number and silhouette disagree.
**Never sign off from front-only.**
