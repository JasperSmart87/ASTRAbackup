#!/usr/bin/env python3
"""The closed-loop, ambient-source case for the SCG-HMH.

Companion to SCG_HMH_LN2_COST_ANALYSIS_2026-08.md, section 12. Section 11.3 of that
document left the architecture's closure as an open condition. It has since been
answered: the loop is ~99.6% closed and the heat source is ambient waste heat.
This script works that case.

The headline is an identity, derived here rather than asserted:

    max liquefier Carnot multiple = (T_h - T_c) / (T_0 - T_c)

At an ambient source (T_h = T_0) it equals exactly 1.00 -- a reversible liquefier
or nothing. Sections C and B below give the consequence and the source temperature
the architecture would actually require.

Sections D and F are independent of all that and are actionable either way:
D prices the 0.4% makeup, F prices the plasma.

Usage:  python3 scripts/scg_hmh_closed_loop.py
"""

T_AMB = 293.15         # K     ambient, and what the liquefier rejects to
T_LN2 = 77.355         # K     nitrogen NBP
W_MIN = 743.0          # kJ/kg reversible ambient -> LN2; also the exergy of LN2
RHO_LN2 = 0.8066       # kg/L
W_PUMP_L = 20.1        # kJ/kg Mode L shaft work -- the recirculation leg
F_OPEN = 0.004         # the stated 0.4% of the loop that is NOT closed
SEC_BEST = 1.05        # kWh/L module projected best

NA = 6.02214e23
M_N2 = 28.014          # g/mol
W_VALUE_EV = 35.0      # eV per ion pair in N2 (standard W-value)


def rule(t):
    print(f"\n{t}\n{'-' * len(t)}")


def allowance(t_h):
    """Max Carnot multiple a liquefier may have before net work goes negative,
    assuming a reversible engine. Derivation in section A."""
    return (t_h - T_LN2) / (T_AMB - T_LN2)


# --- A ---------------------------------------------------------------------
rule("A. The allowance identity")
print("  Engine:     W_eng = Q_h (1 - T_c/T_h)")
print("  Cold sink:  Q_c   = Q_h T_c/T_h,  lifted back to T_0 by the liquefier")
print("  Fridge:     W_ref = Q_c (T_0 - T_c)/T_c = Q_h (T_0 - T_c)/T_h")
print("  Ratio:      W_eng / W_ref = (T_h - T_c) / (T_0 - T_c)\n")
for t_h in (T_AMB, 313, 373, 500, 900):
    note = "  <- source AT ambient: reversible or nothing" if abs(t_h - T_AMB) < 1 else ""
    print(f"    T_h = {t_h:7.2f} K  ->  allowance {allowance(t_h):5.2f}x{note}")

# --- B ---------------------------------------------------------------------
rule("B. Source temperature this architecture would require")
print("  Solve (T_h - T_c)/(T_0 - T_c) = m / eta_engine for the module's own")
print("  projected liquefier performance:\n")
for label, m, eta in (("6.3x Carnot liquefier, REVERSIBLE engine", 6.3, 1.00),
                      ("8.4x Carnot liquefier, REVERSIBLE engine", 8.4, 1.00),
                      ("6.3x Carnot liquefier, engine at 50% Carnot", 6.3, 0.50),
                      ("6.3x Carnot liquefier, engine at 30% Carnot", 6.3, 0.30)):
    t_h = T_LN2 + (m / eta) * (T_AMB - T_LN2)
    print(f"    {label:<44s} T_h = {t_h:6.0f} K  ({t_h - 273.15:6.0f} C)")
print("\n  1437 K is combustion-flame territory. Ambient waste heat is 293 K.")

# --- C ---------------------------------------------------------------------
rule("C. Kelvin-Planck, stated for this machine")
print("  Draw the control volume around the WHOLE SCG-HMH. With the heat source at")
print("  ambient and the liquefier rejecting to ambient, the machine exchanges heat")
print("  with ONE reservoir at T_0. The 77 K sink is not a second reservoir -- it is")
print("  internal, manufactured by the machine, and its heat goes to ambient too.")
print("  A cyclic device exchanging heat with a single reservoir cannot produce net")
print("  work. That is the Kelvin-Planck statement, not a modelling assumption.\n")
w_eng = 1 - T_LN2 / T_AMB
w_ref = (T_LN2 / T_AMB) * (T_AMB - T_LN2) / T_LN2
print(f"    reversible engine   W_eng = {w_eng:.6f} Q_h")
print(f"    reversible liquefier W_ref = {w_ref:.6f} Q_h")
print(f"    net                         {w_eng - w_ref:+.6f} Q_h")
print("\n  Exactly zero at full reversibility. Every real irreversibility is a loss")
print("  against that zero, so the 99.6% closure makes the recirculation cheap but")
print("  cannot make it net-positive. The 0.4% is not the gap to close; the missing")
print("  temperature difference is.")

# --- D ---------------------------------------------------------------------
rule("D. What the 0.4% costs (actionable regardless of the above)")
print("  Recirculated fluid only needs PUMPING. Makeup has to be LIQUEFIED FROM")
print("  AMBIENT, which is the expensive duty. Per kg of circulating flow:\n")
kj_per_kg = (SEC_BEST / RHO_LN2) * 3600
print(f"  {'open fraction':>14} {'makeup liquefaction':>21} {'vs Mode L pump work':>21}")
for f in (0.0100, 0.0040, 0.0020, 0.0010, 0.0004):
    cost = f * kj_per_kg
    print(f"  {f * 100:>13.2f}% {cost:>17.1f} kJ/kg {100 * cost / W_PUMP_L:>19.0f}%")
print(f"\n  At the stated 0.4%: {F_OPEN * kj_per_kg:.1f} kJ/kg against {W_PUMP_L:.1f} kJ/kg of pump work")
print(f"  -- {100 * F_OPEN * kj_per_kg / W_PUMP_L:.0f}% of the entire recirculation leg, for 0.4% of the mass.")
print(f"  Reversible floor for that makeup is {F_OPEN * W_MIN:.2f} kJ/kg; it shrinks only with")
print("  the leak rate. Going 99.6% -> 99.9% cuts this term by 75%.")

# --- E ---------------------------------------------------------------------
rule("E. If reframed as storage (charged elsewhere, discharged here)")
print("  Then section C does not apply: the LN2 is an energy carrier, not a claim on")
print("  ambient heat, and every finding in sections 1-10 stands unchanged.\n")
ex_kwh_l = W_MIN / 3600 * RHO_LN2
print(f"  LN2 exergy = {ex_kwh_l:.4f} kWh/L (this is w_min, section 3.5, seen from the other side)\n")
for charge in (SEC_BEST, 0.50, 0.30):
    for eta_dis in (0.40,):
        tag = "small plant" if charge == SEC_BEST else "large LAES"
        print(f"    charge {charge:4.2f} kWh/L ({tag:11s}), discharge {eta_dis * 100:.0f}% of exergy"
              f"  ->  round trip {100 * ex_kwh_l * eta_dis / charge:5.1f}%")
print("\n  Small-plant SEC is what kills it -- exactly the section 6 finding. As storage")
print("  this architecture wants scale, not a bench module.")

# --- F ---------------------------------------------------------------------
rule("F. The plasma is a line item too, independent of all the above")
molecules_per_kg = (1000 / M_N2) * NA
j_per_pair = W_VALUE_EV * 1.602177e-19
print(f"  {molecules_per_kg:.3e} molecules per kg, {W_VALUE_EV:.0f} eV per ion pair.\n")
print(f"  {'ionisation fraction':>20} {'energy per pass':>18} {'vs Mode L pump':>16}")
for a in (1e-6, 1e-5, 1e-4, 1e-3):
    e = a * molecules_per_kg * j_per_pair / 1000
    print(f"  {a:>20.0e} {e:>15.2f} kJ/kg {100 * e / W_PUMP_L:>14.0f}%")
print("\n  Paid EVERY PASS, not once: the plasma recombines. The required duty cycle")
print("  follows from the recombination time at the channel's density -- which is the")
print("  measurement that prices the Marx generator against 'after all parasitic losses'.")
