# SCG-HMH LN2 Module — System Cost Analysis

**Source:** `SCG-HMH-LN2-AXIAL-FINAL-2026-08` (Regenerative Axial Cryocompressor, Final Engineering Specification, August 2026)
**Date:** 2026-08-28
**Purpose:** Answer one question — *how does this module reduce system cost, and by how much can that be underwritten?*

This analysis adopts the source document's own binding classification rule. Every number below is labelled
**Calculated** (from NIST properties or closed arithmetic), **Projected** (depends on an unmeasured efficiency),
**Heuristic** (standard engineering scaling rule, not a measurement), or **Assumption** (a placeholder for
Jasper's real figures).

---

## 0. Verification of the source arithmetic

Before building on the spec, every retained number in it was recomputed independently
(`scripts/scg_hmh_cost_check.py`). **All of them reproduce.**

| Quantity | Doc | Recomputed | |
|---|---|---|---|
| Z at 98.15 K / 35 bar | 0.168 | 0.1680 | ✅ |
| ρ ratio Mode S (140 K vs 293 K @ 35 bar) | 2.99× | 2.9911× | ✅ |
| ρ ratio Mode L (98 K vs 293 K @ 35 bar) | 17.7× | 17.6823× | ✅ |
| Mode L v·ΔP, 35 → 150 bar | 16.08 kJ/kg | 16.0783 kJ/kg | ✅ |
| Mode L shaft @ η_B = 0.80 | 20.1 kJ/kg | 20.0979 kJ/kg | ✅ |
| Mode V w_c,s, 8 → 35 bar @ 160 K | 87.18 kJ/kg | 87.1814 kJ/kg | ✅ |
| Mode V shaft @ η_B = 0.75 | 116.2 kJ/kg | 116.2419 kJ/kg | ✅ |
| w_min, ambient → LN2 | 743 kJ/kg / 0.167 kWh/L | 743.60 kJ/kg / 0.1666 kWh/L | ✅ |
| Side A credit @ 35 kJ/kg isentropic | 23.1 kJ/kg | 23.1000 kJ/kg | ✅ |

The physics-correction in Section 3 is sound and the withdrawals are correct. **The document is honest.**
Two small basis inconsistencies surfaced, noted in §5.

---

## 1. Where "system cost" actually lives

The module is not a product sold into a market. It is a **parasitic load reducer on a superconducting
generator**. That reframes every cost line:

| Cost bucket | Driver | Does the module attack it? |
|---|---|---|
| **Parasitic energy** | SEC × litres/hour, charged at the generator's *export* price | Yes — directly (§2) |
| **Frame capex** | Swept volume for the required mass flow | Yes — strongly, but see §5.3 |
| **Component count** | Separate expander + compressor + oil train + cold solenoids | Yes (§3) |
| **Availability** | Cold-box contamination, quench, unplanned outage | Yes, indirectly and this is the biggest one (§4) |
| **Cryogenic duty (litres/hour)** | Heat leak into the HTS jackets | **No — and this is the larger lever (§6)** |

The last row is the finding that matters most. Cost = SEC × litres. The spec optimises SEC very hard
and never touches litres.

---

## 2. Parasitic energy — the OPEX case

Every kWh drawn by the liquefier is a kWh the SCG-HMH does not export. If the machine is capacity-constrained
it is displaced at full margin, not at cost.

Parasitic draw in kW, by LN2 duty and SEC:

| Duty | @ 1.75 (baseline) | @ 1.40 (projected) | @ 1.05 (projected) | @ 0.65 (allocated target) |
|---:|---:|---:|---:|---:|
| 5 L/h | 8.8 kW | 7.0 kW | 5.3 kW | 3.3 kW |
| 10 L/h | 17.5 kW | 14.0 kW | 10.5 kW | 6.5 kW |
| 25 L/h | 43.8 kW | 35.0 kW | 26.3 kW | 16.3 kW |
| 50 L/h | 87.5 kW | 70.0 kW | 52.5 kW | 32.5 kW |

**Calculated** (arithmetic on the spec's own SEC figures; the SEC figures themselves are Projected).

At 10 L/h and 8000 h/yr the honest projected saving is **28–56 MWh/yr**. The allocated-target saving
would be 88 MWh/yr — but see §5.1 before putting that in a business case.

**Break-even framing.** The module only pays back above a threshold duty:

> Payback years = ΔCapex / (ΔSEC × Q × H × p)
> where Q = L/h, H = h/yr, p = £/kWh

At H = 8000, p = £0.15/kWh, the saving is **ΔSEC × 1200 £/yr per (L/h) of duty** — i.e. £420–£840/yr
per L/h across the projected ΔSEC band of 0.35–0.70 kWh/L. **Assumption:** substitute the real tariff and
run-hours. The structural conclusion holds regardless of the tariff: **below roughly 10–20 L/h continuous
duty a stock liquefier wins on TCO**, and the module has to be justified on §3 and §4 instead of on energy.

---

## 3. Component elimination — the quiet capex case

A textbook Claude cycle needs an expansion turbine, its brake or generator, a separate compressor, its
motor and drive, two sets of bearings and seals, and **two cold-box penetrations**. The 180° swashplate
collapses that into one plate, one shaft, one bearing set, one standoff.

Three savings, in descending order of value:

1. **One cold-box penetration instead of two.** Each shaft standoff or current-lead pair is a conduction
   path into the 80 K volume. Removing one does not just save hardware — it *reduces the litres*, which
   is the lever §6 argues is the important one. This is the only place where the spec attacks duty rather
   than SEC, and it appears to be incidental rather than intended.
2. **No electrical round trip on the recovered work.** Turbine → generator → power electronics → drive →
   motor lands at roughly 0.75–0.85 at small scale (**Heuristic**); the direct mechanical path is
   η_mech = 0.88 (**Projected**, and explicitly not set to 1). Worth ~5–13 points on the recovered work —
   modest. The hardware you don't buy is worth more than the efficiency you gain.
3. **No oil-removal train.** Coalescers, adsorbers and carbon beds are real capital and a recurring
   consumable in a conventional plant. Oil-free removes the line item entirely.

**Also a genuine capex saving, and under-argued in the spec:** the variable swash angle (5° warm start)
means the drive motor and VFD are sized for the cold rated case, not for a warm start-up transient on
low-density gas. On a small package the motor + drive is a significant fraction of total cost.

**Costs the module *adds*, for an honest ledger:** the regenerative HX (mandatory — §4.8 of the spec is
explicit that without it the SEC barely moves), the second piston bank, the rotary distributor plate, and
the instrumentation set in Table 2. The module is not cheaper hardware than a stock liquefier. It is
*smaller* hardware with *more* parts.

---

## 4. Availability — the dominant term, and it is not in any table

Oil migration into HTS jackets is listed in the spec as a failure mode (§9). In cost terms it is not a
failure mode, it is the **whole business case**. A plugged cryogenic heat exchanger or contaminated
jacket is an outage of the *generator*, not of the liquefier. One such event costs more than the lifetime
LN2 bill of the machine that caused it.

The same logic applies to "no solenoids on the cryogenic face" (§4.3). Armature freeze and coil-seal leak
are the highest-failure-rate component class in cryogenic valving. Replacing them with a passive
shaft-keyed plate trades an *unpredictable electrical* failure for a *predictable mechanical wear* item.

**These two decisions are worth more than the entire SEC argument, and neither is quantified anywhere in
the spec.** If the module has to be sold internally on one slide, it should be this one — not 0.65 kWh/L.

---

## 5. Three things that would break the business case

### 5.1 The 0.65 kWh/L is an allocation, not a saving

The spec says this itself (§4.1, §3.5) and it is correct. Restated in cost language: if the module
intercepts nitrogen the stator would otherwise have used for stability margin, **no cost has been
reduced — it has been moved onto the HTS thermal budget**, where it returns as either reduced quench
margin or a larger primary cold box. A quench costs orders of magnitude more than the LN2 it saved.

> **Underwrite 1.05–1.40 kWh/L. Quote 0.65–0.90 only against a signed surplus-cold ledger.**

### 5.2 The module optimises the cheap 29% of the compression work

This is an independent finding, not in the source document.

Isothermal compression work for nitrogen at 293 K:

| Stage | Work | Share |
|---|---:|---:|
| 1 → 35 bar (**not specified in this document**) | 309.3 kJ/kg | **71.0%** |
| 35 → 150 bar (the module's band) | 126.6 kJ/kg | 29.0% |

**Calculated.** Consequence: even if the swashplate module were *thermodynamically free*, plant SEC could
fall by at most ~29% from the shaft-work lever, giving a floor near **1.24 kWh/L** — which brackets the
spec's own honest 1.05–1.40 projection from a completely independent direction, and rules out 0.65 kWh/L
as a module achievement. Two different routes reaching the same conclusion is strong evidence the spec's
honest band is right and its headline number is not.

**Caveat, stated plainly:** this bound covers the *shaft-work* lever only. The expander also produces
refrigeration, and the regenerative HX reduces duty rather than compression work; both contribute SEC gains
this split does not capture. It is a scoping bound, not a cycle model.

The actionable part: **the 1 → 35 bar stage holds 71% of the energy bill and is absent from the
specification.** Whatever machine does it dominates both the SEC and — per §5.3 — probably the frame size.
That is the largest open cost question in the document.

### 5.3 The frame is sized by the least-dense mode it must serve

Table 6 states "Mode S ≈ 67% smaller; Mode L ≈ 94% smaller" against a warm 35 bar reference. Both are
**Calculated and correct**, and the comparison is fair — it is booster-versus-booster, suction density
against suction density, not a rigged comparison against a first-stage machine.

But the displacement row is a **per-mode** statement being read as a **machine** statement. Displacement
relative to the same 40.45 kg/m³ reference, using the spec's own Table 1 and Table 3:

| Mode | Side B inlet | ρ (kg/m³) | Relative displacement |
|---|---|---:|---:|
| Mode L | 35 bar, 98 K, liquid | 715.25 | **0.06×** (94% smaller) |
| Mode S | 35 bar, 140 K, supercrit. | 120.99 | **0.33×** (67% smaller) |
| Mode V | 8 bar, 120 K, vapor | 24.90 | **1.62×** (62% *larger*) |
| Mode V | 8 bar, 160 K, vapor | ~17.7 | **2.28×** (128% *larger*) |

**Calculated.** The span from Mode L to Mode V is **~40× in volumetric flow for the same mass flow.**
The specified swash range gives tan(22°)/tan(5°) = **4.6× displacement turndown** — and Table 3 narrows
Mode L to 5–12° and Mode V to 8–16°, closer to **1.5×** between the two mode midpoints.

So one of the following must be true, and the spec does not say which:

- **(a)** The frame never runs Mode V, and the 67–94% capex saving is real. The module is then a *booster*
  and something else — unspecified — does the liquefaction.
- **(b)** The frame must run Mode V, in which case it is sized at 1.6–2.3× the warm reference and the
  headline capex saving is **negative**, with the machine idling at a few percent of displacement in Mode L.
- **(c)** The modes carry deliberately different mass flows (plausible — Mode L only boosts a small
  already-liquid intercept stream), in which case the displacement rows are not comparable to each other
  at all and Table 6 should say so.

**(c) is most likely the intent, and (a) is the honest reading of the spec as written.** Either way,
*which mode sizes the frame* is the single biggest unanswered capex question, and it changes the capital
case by up to 40×. Applying the six-tenths equipment-scaling rule (**Heuristic**, exponent 0.6–0.7) to
the two favourable modes:

| Mode | Displacement cut | Frame cost cut @ n = 0.6–0.7 |
|---|---:|---:|
| Mode S | 67% | **48–54%** |
| Mode L | 94% | **82–87%** |

Note that a 94% displacement cut buys ~85% of the cost, not 94% — capital does not scale linearly with
swept volume.

---

## 6. The lever the spec does not pull

**Annual LN2 cost = SEC × litres.** The spec drives SEC from 1.75 toward 1.05–1.40 — a 20–40% cut, hard-won,
requiring a new machine, a new HX and a prototype campaign.

Halving the **litres** delivers a 50% cut and requires no new thermodynamics at all. In HTS rotating
machines the dominant standing heat loads are the current leads, the rotating cryogenic coupling / torque
tube, support conduction, and radiation through the MLI. Better leads, a longer torque tube, more MLI
layers and fewer penetrations are ordinary cryogenic engineering with predictable, purchasable returns.

The Carnot ladder shows why SEC has diminishing returns:

| | kWh/L | × reversible |
|---|---:|---:|
| Reversible minimum (ambient → LN2) | 0.167 | 1.00× |
| Large industrial liquefier | ~0.40 | 2.4× |
| Allocated target | 0.65 | 3.9× |
| Module projected (best) | 1.05 | 6.3× |
| Module projected (worst) | 1.40 | 8.4× |
| Small-plant baseline | 1.75 | 10.5× |

**Calculated.** The module moves a small plant from 10.5× reversible to ~6–8×. Real, worthwhile, and
bounded: no small standalone machine will approach the 2.4× that large plants achieve, because component
efficiencies and relative heat leak both get worse as machines get smaller. Effort spent driving SEC below
~1.0 kWh/L will cost more per pound saved than the same effort spent on heat leak.

**Recommendation:** run a jacket heat-leak budget *before* committing to the prototype campaign. If the
duty can be halved by cryostat work, do that first — it is cheaper, lower-risk, and it also shrinks the
module you eventually build.

---

## 7. Two basis inconsistencies in the source

Minor, but in a document whose entire purpose is preventing double-booked bases they should be fixed:

1. **§3.4 / Table 4** quote Mode L shaft work as "0.0045 kWh per litre of *that stream*". Recomputed:
   20.1 kJ/kg on the stream density (715.25 kg/m³ → 0.71525 kg/L) gives **0.0040 kWh/L**. The quoted
   0.0045 corresponds to the *product* LN2 density (806.6 kg/m³). Per litre of LN2 product is the correct
   SEC convention — the number is right and the **label is wrong**.

2. **The "20–40% recovery fraction" band** (Table 4 sidebar) holds for Mode V: 23.1 / 116.2 = **19.9%**.
   For Mode L it is 23.1 / 20.1 = **114.9%**, which is why the spec's own ledger shows the pair going
   slightly negative. The band is a Mode-V statement presented as general. The asterisked mass-continuity
   caveat is correct and should be attached to the band itself.

---

## 8. Summary — what can be underwritten

| Claim | Value | Class | Underwritable? |
|---|---|---|---|
| Frame displacement cut, Mode S / L | 67% / 94% | Calculated | **Yes — if §5.3 is resolved to (a) or (c)** |
| Frame *cost* cut, Mode S / L | 48–54% / 82–87% | Heuristic | Yes, as a scaling estimate |
| Plant SEC from ambient | 1.05–1.40 kWh/L | Projected | **Yes — this is the number to quote** |
| Allocated SEC with surplus jacket cold | 0.65–0.90 kWh/L | Target | **No — not without a surplus-cold ledger** |
| Work recovery fraction | 20–40% (Mode V) | Projected | Yes, for Mode V only |
| Mode L module shaft work | 20.1 kJ/kg | Calculated + η | Yes, and it is a *booster* figure, not a plant SEC |
| Oil-free / no cold solenoids | availability | Specified | **Yes — and it is the strongest argument** |
| Motor + drive downsizing via variable swash | capex | Specified | Yes, and currently under-argued |
| 96.5% volumetric eff. / 32 dB / zero friction | — | Aspirational | No — the spec already withdraws these |

### The one-line answer

**The module reduces system cost by compressing nitrogen that is already cold and already dense, and by
paying for part of that compression with shaft work recovered from an expander bolted to the same
swashplate.** The energy saving is a defensible 20–40%; the capital saving comes from the 3–18× density
gain shrinking the frame; the largest real saving is availability, from keeping oil and solenoids out of
the cold box. The headline 0.65 kWh/L is an allocation of the generator's own refrigeration, not a
reduction — and the biggest untouched lever is the litres, not the kWh per litre.

---

## 9. Suggested reordering of the prototype campaign

The spec's §10 is ordered by mechanical build sequence. Ordered by **cost information per pound spent**:

1. **Jacket heat-leak budget** (desk study, no hardware). Determines the duty Q, which determines whether
   the module pays back at all (§2) and whether any surplus-cold credit exists (§5.1). Currently gates
   everything and costs nothing. **Do this first.**
2. **Resolve which mode sizes the frame** (desk study). §5.3 — swings the capital case by up to 40×.
3. **Specify the 1 → 35 bar stage** (desk study). §5.2 — holds 71% of the energy bill.
4. Ring rig at 293 K then 98 K (spec item 2) — the wear number gates the maintenance case.
5. Single-bank expander map (spec item 3) — replaces the orphaned 21.67 kJ/kg and fixes η_A, which sets
   the entire recovery fraction.
6. Everything else as the spec has it.

Items 1–3 are three desk studies that between them decide whether the machine is worth building, and none
of them requires cutting metal.

---

## 10. Does it improve the efficiency of the SCG-HMH itself?

Yes — but in one specific sense, and it is worth being precise about which.

**Nothing in the module touches the HTS windings, the flux-pinned bearings, or the MHD channel.**
Gross conversion efficiency is unchanged. The entire gain is net-versus-gross: the generator keeps more
of what it already makes. That is not a small thing, but it is a balance-of-plant gain, not a
conversion gain.

### 10.1 The exchange rate — the number that matters

The cleanest way to state what the module does to the parent machine is as an **exchange rate**:
watts of generator output consumed per watt of heat leaking into the 77 K jackets.

One litre of LN2 absorbs `199.2 kJ/kg × 0.8066 kg/L` = **160.7 kJ** (0.0446 kWh) as it boils. So one
watt of steady heat leak boils **0.0224 L/h**, and that boil-off has to be re-liquefied at the plant's SEC:

| SEC | Exchange rate |
|---|---:|
| 1.75 kWh/L — baseline small plant | **39.2 W out per W leaked** |
| 1.40 kWh/L — module projected, worst | 31.4 W/W |
| 1.05 kWh/L — module projected, best | 23.5 W/W |
| 0.65 kWh/L — allocated w/ surplus cold | 14.6 W/W |

**Calculated.** The module's contribution to SCG-HMH efficiency, in one line: **it moves the exchange
rate from ~39 W/W to ~24–31 W/W.**

### 10.2 What that rate reprices

Seen through the exchange rate, two decisions already in the spec stop being thermal-management
choices and become *efficiency* choices — and they are worth more than they look:

- **The warm-side drive motor** (Table 2: "Motor is not in the cold box"). A 5 kW motor at η = 0.92
  dissipates 435 W. Inside the cold box that is **17.0 kW of generator output — 3.4× the motor's own
  shaft power.** On the warm side of the standoff it is zero. That single line is worth more to net
  efficiency than any conceivable efficiency improvement to the motor itself.
- **The ZTA thermal-break rod.** Every watt the rod does *not* conduct is worth **39 W** of generator
  output at baseline SEC, 24 W once the module runs. The ceramic pays for itself on the electrical
  ledger, not just the thermal one.

### 10.3 Sensitivity to generator rating — this decides whether it matters

At an illustrative 10 L/h duty the baseline cryogenic parasitic is 17.5 kW:

| SCG-HMH rating | Parasitic | Gain @1.40 | Gain @1.05 | Gain @0.65 |
|---:|---:|---:|---:|---:|
| 50 kW | 35.0% | +7.00 pp | +14.00 pp | +22.00 pp |
| 100 kW | 17.5% | +3.50 pp | +7.00 pp | +11.00 pp |
| 250 kW | 7.0% | +1.40 pp | +2.80 pp | +4.40 pp |
| 1 MW | 1.75% | +0.35 pp | +0.70 pp | +1.10 pp |
| 5 MW | 0.35% | +0.07 pp | +0.14 pp | +0.22 pp |
| 20 MW | 0.087% | +0.018 pp | +0.035 pp | +0.055 pp |

**Calculated**, on an assumed duty. Transformative on a small machine, a rounding error on a large one
— and because HTS heat leak scales sub-linearly with rating (current leads, surface area, torque tube),
the parasitic fraction *falls* as the machine grows. **This is a small-machine technology.**

> **Scale correction.** The table above bottoms out at 50 kW. The parent machine's public record —
> [SCG-HMH Single-Module Bench-Scale Prototype](https://zenodo.org/records/19171590) — states a target
> of **sustained net output > 50 W after all parasitic losses**. That is three orders of magnitude
> below the smallest row here, so every figure in this table is far too coarse for the bench prototype.
> Section 11 reworks it at the real scale. (zenodo.org is blocked by this environment's egress proxy;
> the record was read via search-result summaries only, so its architecture is reported, not verified.)

### 10.4 The two levers compound

Section 6 argued the litres are the bigger lever. That is not a competing recommendation — the two
multiply, because `P_cryo = SEC × Q`:

| SEC cut | Duty cut | P_cryo remaining | Total cut |
|---:|---:|---:|---:|
| 40% | — | 60.0% | 40.0% |
| — | 50% | 50.0% | 50.0% |
| 40% | 30% | 42.0% | 58.0% |
| 40% | 50% | **30.0%** | **70.0%** |

**Calculated.** Doing both gets the cryogenic parasitic to 30% of baseline. Note it is 70%, not 90% —
the levers multiply, they do not add.

### 10.5 What the parent machine actually is

The module specification never describes the generator. The public record does. As reported:

- a **0.2 m dia × 0.4 m tall HTS flux-pinned rotor at up to 120,000 rpm**
- LN2 vapor **expands through a near-frictionless turbine** on YBCO HTS magnetic bearings, then is
  ionised by a low-duty-cycle Marx generator into a **cold non-equilibrium nitrogen plasma (30–80 S/m)**
  feeding the MHD channel
- target **net electrical output > 50 W after all parasitic losses**
- stated purpose: fuel-free conversion of **low-grade waste heat** to electricity

That single fact — the nitrogen is the *working fluid*, not just a coolant — changes what this module is.
It is not balance of plant. **It is the cycle's own compression leg.**

---

## 11. The module as the cycle's back-work leg

The SCG-HMH cycle runs: LN2 → waste heat boils it → vapor expands through the turbine → ionised →
MHD channel → warm nitrogen → **must be re-pressurised**. That last leg is exactly what this module does.

### 11.1 Rankine, not Brayton — the largest single contribution

The robust way to state the gain needs no estimate of what the turbine delivers. It is a statement about
the **requirement** the turbine and MHD channel must meet:

| Side B mode | Specific work | Gross work needed to break even |
|---|---:|---:|
| Mode V — compress cold vapor, 8 → 35 bar | 116.2 kJ/kg | **> 116.2 kJ/kg** |
| Mode L — pump liquid, 35 → 150 bar | 20.1 kJ/kg | **> 20.1 kJ/kg** |

**Calculated.** Mode L drops the break-even requirement by **5.78×**. This is the Rankine-versus-Brayton
distinction — pump a liquid instead of compressing a gas — and it is the classic reason steam plants
beat gas turbines on back-work ratio. **It is the single largest thing this module does for the parent
machine, and the specification never frames it that way.**

Against the spec's own 25–45 kJ/kg expander placeholder (*not* a figure from the SCG-HMH record — the
real turbine plus MHD extraction may differ):

| Gross work | Mode V back-work ratio | Mode L back-work ratio |
|---:|---:|---:|
| 25 kJ/kg | 4.65 — dead | 0.80 — 20% of gross survives |
| 35 kJ/kg | 3.32 — dead | 0.57 — 43% survives |
| 45 kJ/kg | 2.58 — dead | 0.45 — 55% survives |

### 11.2 The internal heat budget at 50 W net

Every watt dissipated *inside* the 77 K volume — bearing AC loss, windage at 120,000 rpm, conduction,
radiation — must be pumped back out at the exchange rate of §10.1:

| SEC | Exchange rate | Internal heat budget before the liquefier eats all 50 W |
|---|---:|---:|
| 1.75 kWh/L | 39.2 W/W | **1.28 W** |
| 1.40 kWh/L | 31.4 W/W | 1.59 W |
| 1.05 kWh/L | 23.5 W/W | **2.13 W** |
| 0.65 kWh/L | 14.6 W/W | 3.43 W |

**Calculated.** The module raises the internal heat budget from 1.28 W to 2.13 W — **+67%**. On a machine
whose entire thermal budget is order 1–2 W, that headroom is not a nicety; it is the design constraint.

**Corollary worth acting on:** at 1–2 W of heat lift, a litres-per-hour *liquefier* is the wrong class of
machine. That duty is served by a Stirling or pulse-tube cryocooler drawing tens of watts. The swashplate
module is sized for a machine two to three orders of magnitude larger — it is the *production* design,
not the bench-prototype design.

### 11.3 The closure condition — a condition, not a verdict

If the nitrogen is re-liquefied on board and the heat source is near ambient, there is a hard
thermodynamic constraint that any reviewer will raise, so it is better surfaced now with the arithmetic.

A reversible engine running `T_h → T_c` whose cold sink is maintained by a reversible refrigerator
rejecting to `T_h` produces **exactly zero** net work:

```
W_eng = Q_h (1 − T_c/T_h)
W_ref = Q_c (T_h − T_c)/T_c = Q_h (1 − T_c/T_h)
W_eng − W_ref = 0        exactly, for all T_h, T_c
```

That is an identity, not an approximation. You cannot gain by refrigerating your own cold sink. The heat
source therefore has to be genuinely hotter than whatever the refrigerator rejects to:

| Source temperature | W_eng | W_ref (rev.) | Net (rev.) | Max liquefier Carnot multiple |
|---:|---:|---:|---:|---:|
| 313 K (40 °C) | 0.753 | 0.689 | +0.063 | **1.09×** |
| 373 K (100 °C) | 0.793 | 0.579 | +0.214 | 1.37× |
| 423 K (150 °C) | 0.817 | 0.510 | +0.307 | 1.60× |
| 500 K | 0.845 | 0.432 | +0.414 | 1.96× |
| 700 K | 0.889 | 0.308 | +0.581 | 2.89× |
| 900 K | 0.914 | 0.240 | +0.674 | 3.81× |

**Calculated.** The last column assumes a *reversible* engine. A real turbine plus MHD channel at ~30% of
Carnot divides that allowance by ~3.3 — giving **0.41× at 373 K, 0.59× at 500 K, 1.14× at 900 K**. A
Carnot multiple below 1.0 is not achievable by anything.

For reference: this module is projected at 6.3–8.4× Carnot, the best large industrial plants reach ~2.4×,
and the spec's own baseline small plant is 10.5×.

> **RESOLVED, 2026-08-28.** Asked directly, the answer came back: the loop is
> **~99.6% closed** and the heat source is **ambient waste heat**. That selects the
> constrained branch. Section 12 works it.

---

## 12. The closed-loop, ambient-source case

### 12.1 The allowance identity

The condition in §11.3 collapses to a single expression. Deriving rather than asserting it:

```
Engine:     W_eng = Q_h (1 − T_c/T_h)
Cold sink:  Q_c   = Q_h · T_c/T_h,  which the liquefier must lift back to T_0
Liquefier:  W_ref = Q_c (T_0 − T_c)/T_c = Q_h (T_0 − T_c)/T_h

            W_eng / W_ref  =  (T_h − T_c) / (T_0 − T_c)
```

That ratio is **the maximum Carnot multiple the liquefier may have** before net work
goes negative — assuming a *reversible* engine.

| Source T_h | Allowance |
|---:|---:|
| **293.15 K — ambient** | **1.00×** |
| 313 K (40 °C) | 1.09× |
| 373 K (100 °C) | 1.37× |
| 500 K | 1.96× |
| 900 K | 3.81× |

**Calculated.** At an ambient source the allowance is *exactly* 1.00× — a reversible
liquefier, or nothing. This module is projected at 6.3–8.4× Carnot, and the best large
industrial plants in the world reach ~2.4×.

### 12.2 Kelvin-Planck, stated for this machine

The identity is a special case of something more direct. Draw the control volume around
the **whole** SCG-HMH. With the heat source at ambient and the liquefier rejecting to
ambient, the machine exchanges heat with **one reservoir**, at T_0. The 77 K sink is not
a second reservoir — it is internal, manufactured by the machine itself, and its heat
also ends up in the ambient.

A cyclic device exchanging heat with a single reservoir cannot produce net work. That is
the Kelvin-Planck statement of the second law. It is not a modelling assumption, an
efficiency estimate, or something better components fix.

```
reversible engine     W_eng =  0.736125 Q_h
reversible liquefier  W_ref =  0.736125 Q_h
net                          +0.000000 Q_h
```

**Exactly zero at full reversibility**, and every real irreversibility is a loss against
that zero. So the 99.6% closure makes the recirculation cheap — which is a real and good
result — but it cannot make the cycle net-positive. **The 0.4% is not the gap that needs
closing. The missing temperature difference is.**

Put the other way: solving the identity for the source temperature this architecture
would need, at the module's *own* projected liquefier performance —

| Case | Required T_h |
|---|---:|
| 6.3× Carnot liquefier, **reversible** engine | **1437 K** (1164 °C) |
| 8.4× Carnot liquefier, reversible engine | 1890 K (1617 °C) |
| 6.3× Carnot liquefier, engine at 50% Carnot | 2796 K |
| 6.3× Carnot liquefier, engine at 30% Carnot | 4609 K |

**Calculated.** 1437 K is combustion-flame territory. This is not a gap that better
bearings, tighter seals or a smarter valve plate closes.

### 12.3 What survives, and it is a lot

Everything in §§1–10 is about the *module*, and none of it depends on where the heat
comes from. It all stands:

- the Rankine-versus-Brayton insight — pump the liquid, don't compress the gas — **5.78×**
  lower back-work requirement
- the exchange rate, 39.2 → 23.5 W/W, and the +67% internal heat budget
- the frame-sizing and displacement analysis
- the availability case for oil-free, solenoid-free cold-box design

That is good cryogenic engineering and it transfers to any machine that has to make or
keep liquid nitrogen. What does not survive is the *energy-source* claim attached to it.

### 12.4 The 0.4% — actionable now, whatever the architecture

Recirculated fluid only needs **pumping** (20.1 kJ/kg, Mode L). Makeup has to be
**liquefied from ambient**, which is the expensive duty. Per kg of circulating flow, at
the module's best projected SEC:

| Open fraction | Makeup liquefaction | vs Mode L pump work |
|---:|---:|---:|
| 1.00% | 46.9 kJ/kg | 233% |
| **0.40% — as stated** | **18.7 kJ/kg** | **93%** |
| 0.20% | 9.4 kJ/kg | 47% |
| 0.10% | 4.7 kJ/kg | 23% |
| 0.04% | 1.9 kJ/kg | 9% |

**Calculated.** At 0.4%, makeup costs **93% of the entire recirculation leg for 0.4% of
the mass**. Closing the loop from 99.6% to 99.9% cuts that term by 75% — and it is the
single highest-leverage mechanical change available, on any reading of the architecture.

### 12.5 The plasma is a line item too

Independent of the thermodynamics. Nitrogen's W-value is ~35 eV per ion pair, and a kg
of N₂ holds 2.15 × 10²⁵ molecules:

| Ionisation fraction | Energy per pass | vs Mode L pump work |
|---:|---:|---:|
| 10⁻⁶ | 0.12 kJ/kg | 1% |
| 10⁻⁵ | 1.21 kJ/kg | 6% |
| 10⁻⁴ | 12.05 kJ/kg | 60% |
| 10⁻³ | 120.55 kJ/kg | 600% |

**Calculated.** And it is paid **every pass**, not once — the plasma recombines. The
required duty cycle follows from the recombination time at the channel's density, and
that measurement is what prices the Marx generator against the "after all parasitic
losses" claim. At 30–80 S/m the ionisation fraction is the number to pin down first.

### 12.6 The reframe that keeps the work

If the LN2 is **charged elsewhere and discharged here**, §12.2 does not apply at all —
the nitrogen becomes an energy carrier rather than a claim on ambient heat, and this
becomes liquid-air energy storage, which is real, commercial, and well-established.

| Charge SEC | Discharge at 40% of exergy | Round trip |
|---|---|---:|
| 1.05 kWh/L (small plant) | 0.067 kWh/L | 6.3% |
| 0.50 kWh/L (large LAES) | 0.067 kWh/L | 13.3% |
| 0.30 kWh/L (large LAES) | 0.067 kWh/L | 22.2% |

**Calculated**, LN2 exergy = 0.1665 kWh/L (this is `w_min` from §3.5, seen from the other
side). Small-plant SEC is what kills it — exactly the §6 finding. As storage, the
architecture wants **scale**, not a bench module.

### 12.7 The one question that changes the answer — answered

**Is there any real temperature difference available?** Yes: the machine plugs into a
**data centre**. That is a genuine second reservoir, and it moves the analysis from a
generic bound to real numbers. Section 13.

---

## 13. The data-centre case

### 13.1 The allowance, with real temperatures

Data-centre heat comes off at a known range, and the rejection side matters too, so both
are swept:

| Source | T_h | Reject 293 K | Reject 273 K | Reject 263 K |
|---|---:|---:|---:|---:|
| Hot-aisle return, air-cooled | 303 K · 30 °C | 1.046× | 1.153× | 1.215× |
| Rear-door HX return | 308 K · 35 °C | 1.069× | 1.179× | 1.242× |
| **Direct liquid cooling return** | **318 K · 45 °C** | **1.115×** | 1.230× | 1.296× |
| High-density DLC return | 333 K · 60 °C | 1.185× | 1.307× | 1.377× |
| Best-case modern DLC | 343 K · 70 °C | 1.231× | 1.358× | **1.431×** |

**Calculated.** The absolute ceiling anywhere in that grid — best-case DLC heat, rejecting
into a −10 °C winter — is **1.43×**.

The module is projected at 6.3–8.4× Carnot. At the realistic case (45 °C, rejecting to
ambient) it is **5.6× too inefficient**. And the best liquefier ever built, at ~2.4×, is
still **2.2× too inefficient**. The gap is not between this module and a better module.

### 13.2 The deep sink buys exactly nothing — shown, not asserted

Take 1 unit of heat at 45 °C and spend it two ways:

| | Result |
|---|---:|
| **A** — reject straight to ambient at 293 K | W = **0.0781 Q_h** (Carnot η = 7.81%) |
| **B** — reject to a 77 K sink the machine manufactures | W_eng 0.7567 − W_ref 0.6786 = **0.0781 Q_h** |

**Calculated. Identical.** Deepening the sink from 293 K to 77 K lifts engine efficiency
from 7.8% to 75.7% — nearly tenfold — and the refrigeration to hold that sink costs
*exactly* the difference. This is the §12.1 identity made concrete, and it is the whole
problem in one line: **the architecture's core move is the one move that cannot pay.**

### 13.3 With real components

| Approach | Output |
|---|---:|
| Plain ORC at 45% of Carnot | **+3.52%** of the heat as power |
| SCG-HMH: engine at 30% Carnot, liquefier at 6.3× | **−404.8%** of the heat as power |

**Calculated.** An off-the-shelf organic Rankine cycle returns ~3.5% of data-centre waste
heat as electricity. This architecture consumes 4× the heat input as electricity. For it
to merely break even, the liquefier would have to reach **0.335× Carnot — three times
better than reversible.** That is not a design gap; it is outside the second law.

### 13.4 Where data-centre heat *does* pay

In liquid-air energy storage, low-grade heat is not the energy source — it **superheats
the expanding nitrogen on discharge**. Expansion work scales with inlet temperature, so
the waste heat becomes free extra output at the moment of discharge:

| Source | Expansion work |
|---|---:|
| Hot-aisle, 30 °C | ×1.034 (+3.4%) |
| Rear-door HX, 35 °C | ×1.051 (+5.1%) |
| DLC return, 45 °C | ×1.085 (+8.5%) |
| High-density DLC, 60 °C | ×1.136 (+13.6%) |
| Best-case DLC, 70 °C | ×1.170 (+17.0%) |

**Calculated.** This is exactly what commercial LAES plants do with low-grade heat, and it
is real, free and worth having. It is a *boost to a storage cycle*, not a power source.

### 13.5 The honest data-centre menu

| Option | Return | Note |
|---|---|---|
| Heat reuse — district heat, absorption chilling | ~100% of heat delivered as heat | what the industry actually does |
| ORC heat-to-power at 45 °C | 3.5% of heat as power | **the benchmark any new machine must beat** |
| Cool an HTS asset — DC busbar, SMES, fault-current limiter | §§1–10 apply in full | **where this module is genuinely good** |
| LN2 storage, waste heat as discharge superheat | +8.5% expansion work at 45 °C | where manufactured cold does pay |

Rows three and four are the ones worth pursuing, and both keep the module. A data centre
has a real appetite for ride-through power and peak shaving, and it is one of the few
places an HTS asset plausibly earns its cryogenics. On either of those the entire
cost-and-efficiency analysis in §§1–11 applies unchanged — the Rankine-versus-Brayton
back-work result, the exchange rate, the frame sizing, the availability case.

What does not work is the heat-to-power claim, and no refinement of the swashplate
changes that.

---

*Analysis performed against `SCG-HMH-LN2-AXIAL-FINAL-2026-08`. All recomputation in
`scripts/scg_hmh_cost_check.py` (sections 0-9) and `scripts/scg_hmh_efficiency.py` (sections 10-11)
and `scripts/scg_hmh_closed_loop.py` (sections 12-13); run them to reproduce every figure above.*
