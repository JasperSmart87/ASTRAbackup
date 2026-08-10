# Transition timing (seconds)

## Enter totals
| Pose | Total | Stages (at sec) |
|---|---|---|
| Lay | **1.70** | crouch 0.30 · get down 0.58 · hip floor 0.90 · roll back 1.28 · on back 1.70 |
| Sleep | **1.75** | crouch 0.28 · get down 0.55 · recline 0.88 · on back 1.25 · curl 1.75 |
| Sit | **1.15** | bend knees 0.28 · lower hips 0.58 · plant 0.88 · settle 1.15 |
| Kneel | **1.10** | weight 0.30 · knee down 0.70 · settle 1.10 |
| Wave | **0.58** | lift elbow 0.22 · raise arm 0.42 · hold 0.58 |
| Bow | **0.72** | hinge 0.28 · fold 0.55 · hold 0.72 |
| Celebrate | **0.65** | load 0.24 · arms up 0.48 · hold 0.65 |
| Think | **0.60** | raise hand 0.24 · to chin 0.45 · hold 0.60 |
| Walk | **0.42** | weight lead 0.22 · ready 0.42 |
| Idle | **0.50** | settle 0.30 · idle 0.50 |

## Get-up (exit)
| From | Total | Stages |
|---|---|---|
| Lay / Sleep | **1.55 / 1.60** | roll side 0.35 · push sit 0.75 · crouch 1.15 · stand 1.55 |
| Sit / Kneel | **0.95 / 1.00** | lean forward · extend legs · stand |

## Pair overrides (examples)
- walk→sit 1.0s · idle→lay 1.7s · sit→lay 1.25s · lay→walk 1.65s
- same pose re-trigger 0.28s

Source: `ENTER_DURATION_SEC`, `EXIT_DURATION_SEC`, `PAIR_DURATION_SEC`, path `at` keys.
