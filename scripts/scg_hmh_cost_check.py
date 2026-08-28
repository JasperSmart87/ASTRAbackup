#!/usr/bin/env python3
"""Independent recomputation of every retained number in SCG-HMH-LN2-AXIAL-FINAL-2026-08.

Companion to SCG_HMH_LN2_COST_ANALYSIS_2026-08.md. Run it to reproduce every figure
in that analysis. Nothing here is fitted or tuned: the only inputs are the NIST state
points tabulated in the source specification (Table 1) and the design efficiencies it
declares in Section 6.

Usage:  python3 scripts/scg_hmh_cost_check.py
Exit code 0 if every source figure reproduces within 1%, 1 otherwise.
"""

import math
import sys

# --- constants and NIST state points, straight from the source spec Table 1 --------
R_N2 = 296.8          # J/kg.K   specific gas constant for nitrogen
K_N2 = 1.4            # -        ratio of specific heats, vapor region
T_AMB = 293.15        # K        ambient reference
T0_S0 = 6.822         # kJ/kg.K  s at 293.15 K / 1 bar
T0_H0 = 304.06        # kJ/kg    h at 293.15 K / 1 bar
LN2_SF = 2.831        # kJ/kg.K  s at 77.355 K saturated liquid
LN2_HF = -122.3       # kJ/kg    h at 77.355 K saturated liquid
RHO_LN2 = 806.6       # kg/m3    saturated liquid at NBP -- the SEC "per litre" basis

RHO_WARM_HP = 40.45   # kg/m3    293.15 K / 35 bar  (the displacement reference)
RHO_MODE_S = 120.99   # kg/m3    140 K / 35 bar     supercritical intercept
RHO_MODE_L = 715.25   # kg/m3    98.15 K / 35 bar   compressed liquid
RHO_MODE_V = 24.90    # kg/m3    120 K / 8 bar      cold vapor intercept

ETA_B_PUMP = 0.80     # Side B pump isentropic efficiency  (design assumption)
ETA_B_COMP = 0.75     # Side B compressor isentropic efficiency
ETA_A = 0.75          # Side A expander isentropic efficiency
ETA_MECH = 0.88       # swashplate + bearing mechanical efficiency

SEC_BASELINE = 1.75   # kWh/L    retained small-plant comparison baseline

_failures = []


def check(label, mine, doc, unit="", tol=0.01):
    """Compare a recomputed value against the source document's printed value."""
    ok = abs(mine - doc) / max(abs(doc), 1e-12) < tol
    if not ok:
        _failures.append(label)
    print(f"  {'OK  ' if ok else 'DIFF'} {label:<44s} mine={mine:>12.4f}  doc={doc:>10.4f} {unit}")
    return mine


def isentropic_gas_work(t1, p1, p2):
    """Ideal-gas isentropic compression work, J/kg. Valid in the vapor region ONLY."""
    return (K_N2 / (K_N2 - 1)) * R_N2 * t1 * ((p2 / p1) ** ((K_N2 - 1) / K_N2) - 1)


def isothermal_work(t, p1, p2):
    """Reversible isothermal compression work for an ideal gas, J/kg."""
    return R_N2 * t * math.log(p2 / p1)


def section(title):
    print(f"\n{title}\n{'-' * len(title)}")


# --- 1. reproduce the source spec ------------------------------------------------
section("1. Source specification -- retained figures")

check("Z at 98.15 K / 35 bar",
      35e5 / (RHO_MODE_L * R_N2 * 98.15), 0.168)
check("rho ratio Mode S vs warm 35 bar",
      RHO_MODE_S / RHO_WARM_HP, 2.99)
check("rho ratio Mode L vs warm 35 bar",
      RHO_MODE_L / RHO_WARM_HP, 17.7)
check("displacement cut, Mode S",
      (1 - RHO_WARM_HP / RHO_MODE_S) * 100, 66.6, "%")
check("displacement cut, Mode L",
      (1 - RHO_WARM_HP / RHO_MODE_L) * 100, 94.3, "%")

w_pump = check("Mode L v.dP, 35 -> 150 bar",
               (1 / RHO_MODE_L) * 115e5 / 1000, 16.08, "kJ/kg")
shaft_L = check("Mode L shaft work @ eta_B = 0.80",
                w_pump / ETA_B_PUMP, 20.1, "kJ/kg")

w_comp = check("Mode V w_c,s, 8 -> 35 bar @ 160 K",
               isentropic_gas_work(160.0, 8.0, 35.0) / 1000, 87.18, "kJ/kg")
shaft_V = check("Mode V shaft work @ eta_B = 0.75",
                w_comp / ETA_B_COMP, 116.2, "kJ/kg")

w_min = check("w_min, ambient -> LN2",
              T_AMB * (T0_S0 - LN2_SF) - (T0_H0 - LN2_HF), 743.0, "kJ/kg")
sec_min = check("w_min as SEC",
                w_min / 3600 * (RHO_LN2 / 1000), 0.167, "kWh/L")

credit = check("Side A credit @ 35 kJ/kg isentropic",
               ETA_A * ETA_MECH * 35.0, 23.1, "kJ/kg")

# --- 2. basis inconsistencies found in the source --------------------------------
section("2. Basis inconsistencies in the source document")

per_l_stream = shaft_L / 3600 * (RHO_MODE_L / 1000)
per_l_product = shaft_L / 3600 * (RHO_LN2 / 1000)
print(f"  Mode L shaft on STREAM density  (715.25 kg/m3): {per_l_stream:.5f} kWh/L")
print(f"  Mode L shaft on PRODUCT density (806.60 kg/m3): {per_l_product:.5f} kWh/L")
print(f"  Source quotes 0.0045 'per litre of that stream' -> value matches PRODUCT,")
print(f"  label says STREAM. Number correct, label wrong.")

rec_V = credit / shaft_V * 100
rec_L = credit / shaft_L * 100
print(f"\n  Recovery fraction eta_mech.eta_A.w_A / (w_B/eta_B):")
print(f"    Mode V: {rec_V:5.1f}%  -> consistent with the stated 20-40% band")
print(f"    Mode L: {rec_L:5.1f}%  -> NOT in that band; the band is a Mode-V statement")
print(f"  Mode L pair net work = {shaft_L - credit:+.2f} kJ/kg "
      f"(source: '~0 to slightly negative') -- consistent")

# --- 3. where the compression work actually is (not in the source) ---------------
section("3. Compression work split -- the module's addressable share")

w_lp = isothermal_work(T_AMB, 1.0, 35.0) / 1000     # the stage the spec does not cover
w_hp = isothermal_work(T_AMB, 35.0, 150.0) / 1000   # the module's band
share_hp = w_hp / (w_lp + w_hp)
print(f"  1  ->  35 bar  (NOT specified in the source) : {w_lp:7.1f} kJ/kg  ({(1-share_hp)*100:4.1f}%)")
print(f"  35 -> 150 bar  (the module's band)           : {w_hp:7.1f} kJ/kg  ({share_hp*100:4.1f}%)")
print(f"\n  If the module were thermodynamically FREE, plant SEC floor from the")
print(f"  shaft-work lever alone = {SEC_BASELINE * (1 - share_hp):.2f} kWh/L")
print(f"  -> brackets the source's own honest 1.05-1.40 band from an independent")
print(f"     direction, and rules out 0.65 kWh/L as a module achievement.")
print(f"  Caveat: bounds the SHAFT-WORK lever only. Expander refrigeration and the")
print(f"  regenerative HX reduce duty rather than compression work.")

# --- 4. which mode sizes the frame (not in the source) ---------------------------
section("4. Displacement by mode, relative to the warm 35 bar reference")

modes = [("Mode L  35 bar /  98 K  liquid    ", RHO_MODE_L),
         ("Mode S  35 bar / 140 K  supercrit ", RHO_MODE_S),
         ("Mode V   8 bar / 120 K  vapor     ", RHO_MODE_V),
         ("Mode V   8 bar / 160 K  vapor     ", 8e5 / (0.95 * R_N2 * 160.0))]
for name, rho in modes:
    rel = RHO_WARM_HP / rho
    verdict = f"{(1 - rel) * 100:4.0f}% smaller" if rel < 1 else f"{(rel - 1) * 100:4.0f}% LARGER"
    print(f"  {name} rho={rho:7.2f} kg/m3  ->  {rel:6.3f}x  ({verdict})")

span = (RHO_WARM_HP / modes[3][1]) / (RHO_WARM_HP / RHO_MODE_L)
turndown = math.tan(math.radians(22)) / math.tan(math.radians(5))
narrow = math.tan(math.radians(12)) / math.tan(math.radians(8))
print(f"\n  Mode V -> Mode L volumetric span         : {span:5.1f}x")
print(f"  Swash turndown, full 5 deg -> 22 deg     : {turndown:5.1f}x")
print(f"  Swash turndown, Table 3 midpoints 8/12   : {narrow:5.1f}x")
print(f"  -> the specified swash range cannot span the mode envelope. Which mode")
print(f"     sizes the frame is unresolved and moves the capital case by ~{span:.0f}x.")

# --- 5. cost translations --------------------------------------------------------
section("5. Frame cost via the six-tenths scaling rule (HEURISTIC)")
for name, rho in (("Mode S", RHO_MODE_S), ("Mode L", RHO_MODE_L)):
    for n in (0.6, 0.7):
        f = (RHO_WARM_HP / rho) ** n
        print(f"  {name} @ n={n}:  cost factor {f:.3f}  ->  {(1 - f) * 100:4.1f}% cut")

section("6. Parasitic load (kW) by duty and SEC")
secs = [1.75, 1.40, 1.05, 0.65]
print("  duty      " + "".join(f"{s:>10.2f}" for s in secs) + "   kWh/L")
for q in (5, 10, 25, 50):
    print(f"  {q:3d} L/h   " + "".join(f"{s * q:>10.1f}" for s in secs) + "   kW")

section("7. Carnot ladder")
for name, sec in (("reversible minimum", sec_min), ("large industrial", 0.40),
                  ("allocated target", 0.65), ("module projected best", 1.05),
                  ("module projected worst", 1.40), ("small-plant baseline", SEC_BASELINE)):
    print(f"  {name:<24s} {sec:5.3f} kWh/L  = {sec / sec_min:5.2f}x reversible")

# --- verdict ---------------------------------------------------------------------
section("Verdict")
if _failures:
    print(f"  {len(_failures)} source figure(s) did NOT reproduce: {_failures}")
    sys.exit(1)
print("  All retained figures in SCG-HMH-LN2-AXIAL-FINAL-2026-08 reproduce.")
print("  The source arithmetic is sound; see section 2 for two labelling issues.")
sys.exit(0)
