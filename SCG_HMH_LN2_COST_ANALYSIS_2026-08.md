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

*Analysis performed against `SCG-HMH-LN2-AXIAL-FINAL-2026-08`. All recomputation in
`scripts/scg_hmh_cost_check.py`; run it to reproduce every figure above.*
