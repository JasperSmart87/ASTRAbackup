#!/usr/bin/env python3
"""What the LN2 module does to SCG-HMH NET efficiency.

Companion to SCG_HMH_LN2_COST_ANALYSIS_2026-08.md, section 10. Where
scg_hmh_cost_check.py validates the source specification's own arithmetic, this
derives the effect of the module on the parent generator.

The central quantity is the EXCHANGE RATE: watts of generator output consumed per
watt of heat leaking into the 77 K jackets. The module's whole contribution to
SCG-HMH efficiency is that it lowers this rate.

SOURCES. The module specification (SCG-HMH-LN2-AXIAL-FINAL-2026-08) never states
the parent generator's rating or heat-leak budget. Those come from the public
record of the parent machine:

  "SCG-HMH Single-Module Bench-Scale Prototype", https://zenodo.org/records/19171590

read via search-result summaries only -- zenodo.org is blocked by this
environment's egress proxy, so the record itself was NOT read directly. Treat the
architecture below as reported, not as verified. What it reports:

  - 0.2 m dia x 0.4 m tall HTS flux-pinned rotor at up to 120,000 rpm
  - LN2 vapor expands through a near-frictionless turbine on YBCO HTS magnetic
    bearings, then is ionised by a low-duty-cycle Marx generator into a cold
    non-equilibrium nitrogen plasma (30-80 S/m) feeding the MHD channel
  - target: sustained net electrical output > 50 W AFTER all parasitic losses
  - stated purpose: fuel-free conversion of low-grade waste heat to electricity

That makes the LN2 module not an auxiliary but the CYCLE'S OWN COMPRESSION LEG,
and it puts the whole machine three orders of magnitude below the smallest case
in section 4 below. Sections 9-11 work the consequences.

Usage:  python3 scripts/scg_hmh_efficiency.py
"""

# --- properties (NIST, same basis as the source specification) -------------
T_AMB = 293.15        # K      warm reference
T_LN2 = 77.355        # K      nitrogen normal boiling point
H_VAP = 199.2         # kJ/kg  latent heat of vaporisation at NBP
RHO_LN2 = 0.8066      # kg/L   saturated liquid at NBP

# --- the SEC ladder from the source specification --------------------------
SEC = {"baseline (small plant)": 1.75,
       "module projected, worst": 1.40,
       "module projected, best": 1.05,
       "allocated w/ surplus cold": 0.65}

# --- the three inputs the source document does NOT supply ------------------
NET_TARGET_W = 50.0    # W    stated net output of the bench prototype (public record)
GEN_RATING_KW = None   # kW   gross electrical rating -- still unstated
JACKET_LEAK_W = None   # W    steady heat leak into the 77 K volume -- still unstated
CLOSED_LOOP = None     # bool is the nitrogen re-liquefied on board, or supplied?
T_SOURCE_K = None      # K    temperature of the "low-grade waste heat" source


def rule(t):
    print(f"\n{t}\n{'-' * len(t)}")


# --- 1. the thermodynamic floor -------------------------------------------
rule("1. Carnot floor for lifting heat at 77 K")
cop = T_LN2 / (T_AMB - T_LN2)
print(f"  COP_carnot = {T_LN2:.3f} / ({T_AMB:.2f} - {T_LN2:.3f}) = {cop:.4f}")
print(f"  -> {1 / cop:.2f} W in per W lifted, reversibly. Nothing beats this.")

# --- 2. the exchange rate --------------------------------------------------
rule("2. Exchange rate: generator output consumed per watt of jacket heat leak")
kj_per_l = H_VAP * RHO_LN2                 # kJ absorbed per litre boiled off
l_per_h_per_w = 3.6 / kj_per_l             # 1 W = 3.6 kJ/h
print(f"  1 L of LN2 absorbs {kj_per_l:.1f} kJ  = {kj_per_l / 3600:.4f} kWh")
print(f"  1 W of heat leak boils {l_per_h_per_w:.5f} L/h of that\n")
rates = {}
for name, sec in SEC.items():
    rates[name] = l_per_h_per_w * sec * 1000
    print(f"  {name:<28s} SEC {sec:4.2f} kWh/L  ->  {rates[name]:5.1f} W out per W leaked")
base = rates["baseline (small plant)"]
best = rates["module projected, best"]
print(f"\n  The module's contribution to SCG-HMH efficiency, in one line:")
print(f"  it moves the exchange rate from {base:.0f} W/W to {best:.0f}-{rates['module projected, worst']:.0f} W/W.")

# --- 3. what the exchange rate reprices ------------------------------------
rule("3. What that rate reprices (two decisions already in the spec)")
shaft, eta = 5.0, 0.92
loss = shaft / eta - shaft
print(f"  Warm-side drive motor (Table 2). A {shaft:.0f} kW motor at eta={eta} dissipates {loss * 1000:.0f} W.")
print(f"    inside the cold box : {loss * base:5.1f} kW of generator output  ({loss * base / shaft:.1f}x its own shaft power)")
print(f"    warm side of standoff: {0.0:5.1f} kW  <- where the spec puts it")
print(f"  That one line is worth more to net efficiency than any efficiency")
print(f"  improvement to the motor itself.\n")
print(f"  ZTA thermal-break rod. Each watt the rod does NOT conduct is worth")
print(f"    {base:.0f} W of output at baseline SEC, {best:.0f} W once the module runs.")

# --- 4. sensitivity to generator rating ------------------------------------
rule("4. Net-efficiency gain vs generator rating (illustrative duty 10 L/h)")
q = 10.0
p_base = SEC["baseline (small plant)"] * q
print(f"  Cryogenic parasitic at baseline, {q:.0f} L/h = {p_base:.1f} kW\n")
print(f"  {'rating':>10} {'parasitic':>11} {'+pp @1.40':>10} {'+pp @1.05':>10} {'+pp @0.65':>10}")
for p_gen in (50, 100, 250, 1000, 5000, 20000):
    row = f"  {p_gen:>7} kW {100 * p_base / p_gen:>10.3f}%"
    for sec in (1.40, 1.05, 0.65):
        row += f" {100 * (p_base - sec * q) / p_gen:>10.3f}"
    print(row)
print("\n  Transformative on a small machine, a rounding error on a large one.")
print("  HTS heat leak scales sub-linearly with rating (current leads, surface")
print("  area), so the parasitic fraction falls as the machine grows. This is a")
print("  small-machine technology.")

# --- 5. the two levers multiply --------------------------------------------
rule("5. SEC and duty multiply -- they do not add")
print("  P_cryo = SEC x Q. Cutting SEC by a and duty by b leaves (1-a)(1-b).\n")
for a, b in ((0.40, 0.00), (0.00, 0.50), (0.40, 0.30), (0.40, 0.50)):
    left = (1 - a) * (1 - b)
    print(f"    SEC -{a * 100:2.0f}%  duty -{b * 100:2.0f}%  ->  P_cryo at {left * 100:5.1f}% of baseline"
          f"  (total cut {100 * (1 - left):4.1f}%)")
print("\n  So chasing jacket heat leak does not compete with the module. They compound.")

# --- 6. what this does NOT improve -----------------------------------------
rule("6. What the module does NOT improve")
print("  Nothing in it touches the HTS windings, the flux-pinned bearings, or the")
print("  MHD channel. GROSS conversion efficiency is unchanged. The entire gain is")
print("  net-vs-gross: the generator keeps more of what it already makes.")

# --- 7. the open question ---------------------------------------------------
rule("7. The question this document cannot answer")
print("  MHD power density scales as sigma.B^2.u^2, and the HTS coils make B. In an")
print("  AC machine, winding AC loss rises with field, so field is cooling-coupled.")
print("  IF the usable field is capped by cryogenic capacity, then spending the")
print("  recovered budget on more field rather than on export pays back as B^2, not")
print("  linearly -- which would dwarf the parasitic saving computed above.")
print("  The source specifies the LN2 module only. It never states the generator's")
print("  rating, its heat-leak budget, or whether the field is cooling-capped.")
print("  That is a question to ask, not a claim this analysis can make.")

# --- 8. close the loop if the inputs are supplied ---------------------------
rule("9. Back-work ratio -- the module IS the cycle's compression leg")
print("  LN2 -> waste heat boils it -> vapor expands through the turbine -> ionised")
print("  -> MHD channel -> warm N2 -> must be re-pressurised. That last leg is what")
print("  this module does. It is not balance of plant; it is the back-work leg.\n")
print("  The robust statement needs no estimate of what the turbine delivers -- it is")
print("  a statement about the REQUIREMENT the turbine and MHD channel must meet:\n")
for mode, w in (("Mode V  compress cold vapor, 8 -> 35 bar", 116.2),
                ("Mode L  pump liquid, 35 -> 150 bar      ", 20.1)):
    print(f"    {mode}  w = {w:6.1f} kJ/kg  -> gross must exceed {w:6.1f} kJ/kg to break even")
print(f"\n  Mode L drops the break-even requirement by {116.2 / 20.1:.2f}x. This is the")
print("  Rankine-vs-Brayton distinction -- pump a liquid instead of compressing a gas --")
print("  and it is the single largest thing the module does for the parent machine.")
print("  The module specification never frames it this way.\n")
print("  Against the spec's own 25-45 kJ/kg expander placeholder (NOT a figure from")
print("  the SCG-HMH record -- the real turbine + MHD extraction may differ):")
for w_gross in (25.0, 35.0, 45.0):
    for mode, w in (("V", 116.2), ("L", 20.1)):
        bwr = w / w_gross
        verdict = "DEAD" if bwr >= 1 else f"{100 * (1 - bwr):.0f}% of gross survives"
        print(f"    gross {w_gross:4.0f} kJ/kg  Mode {mode}: BWR {bwr:5.2f}  {verdict}")

rule("10. Internal heat budget of a 50 W-net machine")
print("  Every watt dissipated inside the 77 K volume -- bearing AC loss, windage at")
print("  120,000 rpm, conduction, radiation -- has to be pumped back out at the")
print("  exchange rate from section 2:\n")
for name, sec in SEC.items():
    r = l_per_h_per_w * sec * 1000
    print(f"    {name:<28s} {r:5.1f} W/W  ->  budget {NET_TARGET_W / r:5.2f} W")
b_base = NET_TARGET_W / (l_per_h_per_w * 1.75 * 1000)
b_best = NET_TARGET_W / (l_per_h_per_w * 1.05 * 1000)
print(f"\n  The module raises the internal heat budget from {b_base:.2f} W to {b_best:.2f} W:"
      f" +{100 * (b_best / b_base - 1):.0f}%.")
print("  On a machine whose entire thermal budget is order 1-2 W, that headroom is")
print("  not a nicety -- it is the design constraint.\n")
print("  Corollary: at 1-2 W of lift a litres-per-hour LIQUEFIER is the wrong class of")
print("  machine. That duty is served by a Stirling or pulse-tube cryocooler. The")
print("  swashplate module is sized for a machine 2-3 orders of magnitude larger.")

rule("11. The closure condition (applies only if the loop is closed)")
print("  A reversible engine T_h -> T_c whose cold sink is maintained by a reversible")
print("  refrigerator rejecting to T_h produces EXACTLY zero net work:\n")
we = 1 - T_LN2 / T_AMB
qc = T_LN2 / T_AMB
wr = qc * (T_AMB - T_LN2) / T_LN2
print(f"    T_h = T_0 = {T_AMB:.2f} K:  W_eng = {we:.4f}   W_ref = {wr:.4f}   net = {we - wr:+.4f} x Q_h")
print("\n  That is an identity, not an approximation: W_eng = Q_h(1 - Tc/Th) and")
print("  W_ref = Q_c(Th - Tc)/Tc = Q_h(1 - Tc/Th). They cancel. So the heat source must")
print("  be genuinely hotter than whatever the refrigerator rejects to.\n")
print(f"  {'T_source':>9} {'W_eng':>8} {'W_ref,rev':>10} {'net(rev)':>9} {'max Carnot mult':>16}")
for th in (313, 373, 423, 500, 700, 900):
    e = 1 - T_LN2 / th
    q = T_LN2 / th
    r = q * (T_AMB - T_LN2) / T_LN2
    print(f"  {th:>7} K {e:>8.3f} {r:>10.3f} {e - r:>+9.3f} {e / r:>15.2f}x")
print("\n  'max Carnot mult' = how far from reversible the liquefier may be before net")
print("  goes negative, ASSUMING a reversible engine. A real turbine + MHD channel at")
print("  ~30% of Carnot divides that allowance by ~3.3:\n")
for th in (373, 500, 900):
    e = 1 - T_LN2 / th
    r = (T_LN2 / th) * (T_AMB - T_LN2) / T_LN2
    print(f"    T_h = {th} K, engine at 30% of Carnot -> liquefier must beat {e * 0.30 / r:.2f}x Carnot")
print("\n  For reference: module projected 6.3-8.4x Carnot, best large industrial ~2.4x,")
print("  reversible 1.0x, the spec's own baseline small plant 10.5x.\n")
print("  READ THIS AS A CONDITION, NOT A VERDICT. It bites only if the nitrogen is")
print("  re-liquefied on board from a near-ambient heat source. If the LN2 is supplied")
print("  from outside -- made off-peak elsewhere, the machine discharging it like a")
print("  liquid-air energy store -- none of this applies, and the module is then the")
print("  CHARGING plant whose SEC sets round-trip efficiency. Which reading is correct")
print("  is not determinable from the module specification, and zenodo.org was blocked.")

rule("12. Result")
if GEN_RATING_KW and JACKET_LEAK_W:
    q_real = JACKET_LEAK_W * l_per_h_per_w
    print(f"  Jacket leak {JACKET_LEAK_W:.0f} W -> boil-off {q_real:.2f} L/h")
    for name, sec in SEC.items():
        p = sec * q_real
        print(f"    {name:<28s} parasitic {p:7.2f} kW = {100 * p / GEN_RATING_KW:6.3f}% of rating")
    gain = (SEC["baseline (small plant)"] - SEC["module projected, best"]) * q_real
    print(f"\n  Net efficiency gain, best projected case: "
          f"{100 * gain / GEN_RATING_KW:.3f} percentage points.")
else:
    print("  Not computable from the source document alone. Three inputs are missing:")
    print("    GEN_RATING_KW  - SCG-HMH gross electrical rating, kW")
    print("    JACKET_LEAK_W  - steady heat leak into the 77 K volume, W")
    print("    CLOSED_LOOP    - is the nitrogen re-liquefied on board, or supplied?")
    print("    T_SOURCE_K     - temperature of the low-grade heat source")
    print("  Set them at the top of this file and section 8 closes the loop.")
