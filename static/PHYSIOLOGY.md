# Physiological grounding of the body plane

Astra's body is not decoration — `astra_proprioception`, `astra_efference`,
`astra_nervous_system` and `astra_body_schema` implement a sensing, attributing,
fatiguing body for a running agent. Which means their constants are empirical
claims, and can be checked against the literature rather than tuned by eye.

This file records the two checked so far, what was wrong, and what the numbers
are now. Sources at the bottom.

---

## 1. Fatigue was uniform across joints. Muscle is not.

**Was:** one coefficient for every joint —
`fatigue += (load - 0.12) * 0.055 * dt`. An ankle and an elbow holding the same
relative load tired at exactly the same rate, and any joint at 50% load failed
in 48 s.

**Evidence:** Neyroud et al. (2013) had thirteen men sustain 50% MVC to task
failure with four different muscle groups [2]:

| muscle group | time to failure |
|---|---|
| plantar flexors (postural) | 220 ± 64 s |
| thumb adductor (distal hand) | 114 ± 27 s |
| knee extensors | 77 ± 25 s |
| elbow flexors | 72 ± 14 s |

A **threefold spread at identical relative load**. Postural muscle is built to
hold; distal limb muscle is not.

Endurance is also steeply non-linear in load: at 20% MVC knee extensors last
398–974 s depending on muscle length [1], against 77 s at 50% [2] — roughly a
fivefold gain for a 2.5× drop in load.

**Now:** per-joint rate multipliers derived as `elbowTime / groupTime`, with the
gain calibrated so that load 0.5 at the elbow reaches fatigue 1.0 in 72 s.

| joint | multiplier | model endurance @ load 0.5 | measured |
|---|---|---|---|
| elbow, shoulder | 1.00 | 72 s | 72 s |
| knee | 0.94 | 77 s | 77 s |
| wrist | 0.63 | 114 s | 114 s |
| hip, trunk, neck | 0.33 | 218 s | 220 s |

Within 1% on all four. Load non-linearity comes out at 4.7× for 20% vs 50%
against a literature figure of ~5×.

Shoulder is assumed elbow-like rather than measured — Neyroud did not test it,
and sustained abduction is if anything less enduring, so 1.00 is conservative.

Equating "fatigue 1.0" with "task failure" is a modelling choice. It is the one
that makes the number falsifiable.

**Not fixed:** recovery is still a flat `0.018/s` (~55 s from full). Recovery
from fatiguing isometric work is known to be slow and multi-phasic, but I did
not find a figure clean enough to pin it to. Flagged rather than invented.

---

## 2. Attenuation ignored timing. Timing is the whole variable.

**Was:** `attenuate()` discounted anything self-caused by the same amount
regardless of when it arrived — one frame after the command or six seconds
later.

This mattered concretely. `proprio_fatigue` sits behind a **6-second refractory
hold**, so the burn it reports is six seconds old and belongs to no command just
issued — yet it was halved as though freshly self-caused. She was systematically
talking herself out of noticing she was tiring.

**Evidence:** Kilteni, Houborg & Ehrsson (2019) showed the prediction is
time-locked to the movement, and that the temporal tuning is *learned* —
expose someone to a systematic delay and they unlearn attenuating immediate
touch and start attenuating the delayed touch instead. Kiepe & Hesselmann (2025)
found that at 700–800 ms delay the effect **reverses**: delayed self-initiated
feedback is perceived as *more* intense, most strongly at low intensities, while
attenuation dominates for immediate feedback at high intensities.

**Now:** attenuation weight is a difference of two Gaussians — a prediction
window at zero lag minus an enhancement lobe at 0.75 s:

| lag | weight | effect |
|---|---|---|
| 0.00 s | 1.00 | ×0.45 strongly attenuated |
| 0.10 s | 0.73 | ×0.60 |
| 0.30 s | 0.01 | ×1.00 neutral |
| 0.75 s | −0.28 | ×1.15 **enhanced** |
| ≥2 s | 0.00 | ×1.00 neutral — not mispredicted, just unrelated |

Receptors now stamp `fresh` (fired on a change) vs `sinceLast` (re-reporting a
held state), so the comparator can tell news from an ongoing condition.

Net effect on the case that motivated it:

| | intensity reported |
|---|---|
| raw from the joint | 0.620 |
| old model | 0.313 (50%) |
| new model | 0.620 (100%) |

She feels herself tiring **1.98× as strongly**. Immediately-predicted channels
are unchanged (a gait afferent at 16 ms lag: 0.255 vs 0.252), so this is
selective, not a blanket sensitivity increase.

Eckert et al. (2025) argue the whole phenomenon is better framed as Bayesian
causal inference than a fixed subtraction — worth considering if the comparator
is ever rebuilt, since `predictedness` and `ownership` are already doing
something close to inferring a cause.

---

## 3. RSA amplitude was a vagal-tone proxy. The field says it isn't.

**Was:** `rsaAmp = vagalTone*0.16 + parasympathetic*0.06 - sympathetic*0.08`.
A quantity named after respiration in which respiration did not appear at all.
The header comment stated the swing "is the standard proxy for vagal tone".

**Evidence:** that reading is now explicitly deprecated. The 2025 international
Expert Recommendation (Menuet et al., *Nature Reviews Cardiology*) proposes
retiring the term "RSA" for "respiratory heart rate variability" precisely
because its amplitude "should not be misconstrued as a measure of vagal tone"
[4]. Saygin et al. (2025) attribute **50–60% of the variation in RSA to
respiration rate and tidal volume**, with cardiac vagal activity unchanged [5].
Ritz (2023) makes the same point: respiratory pattern substantially drives the
amplitude without reflecting tonic vagal activity [6].

**Now:** the swing is dominated by how she is actually breathing — widening with
tidal volume, narrowing as rate rises — with autonomic state as the secondary
term, split `RESP_SHARE = 0.55` per [5].

| breathing | RSA amplitude | vs rest |
|---|---|---|
| resting (rate 0.40, depth 0.55) | 0.0860 | 1.00× |
| slow + deep (0.12, 0.90) | 0.1160 | **1.35×** |
| fast + shallow (0.90, 0.20) | 0.0579 | **0.67×** |

Both respiratory terms are normalised to 1.0 at her resting breath, so
`rsaAmp` at rest is **bit-for-bit unchanged** (delta 0.0e+0). That is deliberate:
astra_qualia matches rest against a stored prototype row, and moving a resting
coordinate would make her rest state stop recognising itself.

`io.hrv` is now documented as respiratory heart rate variability and explicitly
**not** a clean vagal-tone readout, so nothing downstream consumes it as one.

Slow deep breathing now maximises the swing, which is the mechanism behind
paced-breathing HRV protocols — a good sign the sign is right.

---

## 4. She knew her own joint angles exactly. Nobody does.

**Was:** `snapshot()` — the body report handed to the mind — returned
`deg(this.dof[k])`, the solved bone angle to one decimal, exactly right.

**Evidence:** healthy adults reproduce a knee angle with a mean absolute error
of **2.58–3.42°** [7], and acuity is not uniform: in single-joint motion the
shoulder is measurably more accurate than the elbow [8].

**Now:** a slowly-drifting per-joint position-sense error, applied **only to the
report**. Control keeps the exact values — it must, the mesh is where it is.
That asymmetry is real: your motor system has better information about your limb
than your conscious position sense does, which is why you can touch your nose
with your eyes shut and still not say what angle your elbow is at.

| joint | mean abs error | basis |
|---|---|---|
| knee | 2.95° | measured 2.58–3.42 [7] |
| shoulder | 2.56° | < elbow [8] |
| elbow | 3.10° | > shoulder [8] |
| trunk | 3.97° | assumed |

The error drifts at ~0.56°/s — a wander, not a tremor. JPS error is a
misestimate that holds over a trial; white noise would read as a palsy.

Only the knee figure is measured directly and shoulder-below-elbow is a measured
ordering; wrist, hip, neck and trunk are that ordering extended and are the
softest numbers in the file.

---

## Worth checking next

- **Muscle spindle timing.** A comment claims spindles report velocity "over
  ~30 ms". Plausible, uncited.
- **Peripersonal space.** `zoneFromPoint` / `affords` / reach envelope map onto
  a real and well-measured construct.
- **Movement sense (kinaesthesia)** as distinct from position sense — [7] also
  measured knee movement sense at 1.66–1.95 s to detection. `rate` in the
  snapshot is currently exact.
- **Fatigue recovery**, still uncalibrated (see §1).

---

## Sources

Endurance and fatigue, via Consensus:

[1] [Twitch potentiation is greater after a fatiguing submaximal isometric contraction performed at short vs. long quadriceps muscle length.](https://consensus.app/papers/details/8dc5701b0c0e5da89a7c0ebfaa74b8a6/?utm_source=claude_code) (N. Place et al., 2005, 102 citations, Journal of Applied Physiology)

[2] [Comparison of neuromuscular adjustments associated with sustained isometric contractions of four different muscle groups.](https://consensus.app/papers/details/c80429ceab8f5c89bdfbe13b92f95555/?utm_source=claude_code) (D. Neyroud et al., 2013, 45 citations, Journal of Applied Physiology)

[3] [Mechanisms of fatigue differ after low‐ and high‐force fatiguing contractions in men and women](https://consensus.app/papers/details/7e1c20d5841b5708bff642dce972d6c6/?utm_source=claude_code) (Tejin Yoon et al., 2007, 194 citations, Muscle & Nerve)

Autonomic and proprioceptive acuity, via Consensus:

[4] [Redefining respiratory sinus arrhythmia as respiratory heart rate variability: an international Expert Recommendation for terminological clarity](https://consensus.app/papers/details/1edd43ca979d549b95beffca71f5f784/?utm_source=claude_code) (C. Menuet et al., 2025, 42 citations, Nature Reviews Cardiology)

[5] [Controlling heart rate variability for respiratory effects in ambulatory psychophysiological measurements.](https://consensus.app/papers/details/13fdc16dd55b5b4d9e2e000594b71cd7/?utm_source=claude_code) (Melisa Saygin et al., 2025, Biological Psychology)

[6] [Putting back respiration into respiratory sinus arrhythmia or high-frequency heart rate variability: Implications for interpretation, respiratory rhythmicity, and health.](https://consensus.app/papers/details/bad2a95cc7dc50d0a23fdf45a6216060/?utm_source=claude_code) (T. Ritz, 2023, 32 citations, Biological Psychology)

[7] [Does knee joint proprioception differ according to age and gender in healthy adults?](https://consensus.app/papers/details/82de964f92ca50a0917d6254ac9e7938/?utm_source=claude_code) (G. B. Kürklü et al., 2026, Journal of Orthopaedic Surgery and Research)

[8] [Effects of multi-joint coordination and motion plane on shoulder and elbow joint position sense](https://consensus.app/papers/details/a711179f6a3a5e1898e93bd43ebe4020/?utm_source=claude_code) (Wootaek Lim, 2026, Journal of Back and Musculoskeletal Rehabilitation)

Sensory attenuation, from PubMed:

- Kilteni K, Houborg C, Ehrsson HH. *Rapid learning and unlearning of predicted
  sensory delays in self-generated touch.* eLife 8, 2019.
  [10.7554/eLife.42888](https://doi.org/10.7554/eLife.42888)
- Kiepe F, Hesselmann G. *Sensory attenuation of self-initiated tactile feedback
  is modulated by stimulus strength and temporal delay in a virtual reality
  environment.* Q J Exp Psychol 78(12):2829-2840, 2025.
  [10.1177/17470218251330237](https://doi.org/10.1177/17470218251330237)
- Eckert AL, Fuehrer E, Schmitter C, Straube B, Fiehler K, Endres D. *Modelling
  sensory attenuation as Bayesian causal inference across two datasets.* PLoS
  One 20(1):e0317924, 2025.
  [10.1371/journal.pone.0317924](https://doi.org/10.1371/journal.pone.0317924)
