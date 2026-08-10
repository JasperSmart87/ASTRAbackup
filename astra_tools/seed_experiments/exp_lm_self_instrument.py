"""
exp_lm_self_instrument.py — ASTRA measures herself.

Sweeps temperature (structural constraint λ) from 0.1 → 2.0.
For each λ, samples N completions of a fixed probe prompt and computes:

  entropy       – normalised response diversity (0=identical, 1=all unique)
  tension       – mean pairwise token-overlap (coherence proxy; high = rigid)
  lyapunov      – output divergence from a one-token input perturbation
  entropy_d2    – numerical d²entropy/dλ² (curvature; zero = inflection point)

Writes paper/figures/lm_self_instrument.csv for downstream analysis.
"""

import sys, json, os, time, itertools
import requests
import numpy as np
import pandas as pd

# ── config ──────────────────────────────────────────────────────────────────
BASE_URL   = os.environ.get("ASTRA_LLM_URL", "http://localhost:1234/v1")
API_KEY    = os.environ.get("ASTRA_LLM_KEY", "lm-studio")
N_SAMPLES  = 6          # completions per λ (increase for smoother curves)
MAX_TOKENS = 60
TIMEOUT    = 30         # seconds per request

LAMBDA_VALUES = [0.05, 0.1, 0.2, 0.35, 0.5, 0.65, 0.8, 1.0, 1.2, 1.5, 1.8, 2.0]

# Two probe prompts — A is the "unperturbed" input, B adds one token
PROBE_A = "The fundamental relationship between order, entropy, and structural constraint is"
PROBE_B = "The fundamental relationship between order, entropy, and structural constraints is"

OUT_CSV = "paper/figures/lm_self_instrument.csv"
os.makedirs("paper/figures", exist_ok=True)

# ── helpers ──────────────────────────────────────────────────────────────────
def _complete(prompt: str, temperature: float) -> str | None:
    """Single chat completion call; returns stripped text or None on error."""
    headers = {"Authorization": f"Bearer {API_KEY}", "Content-Type": "application/json"}
    body = {
        "messages": [{"role": "user", "content": prompt}],
        "temperature": temperature,
        "max_tokens": MAX_TOKENS,
        "stream": False,
    }
    try:
        r = requests.post(f"{BASE_URL}/chat/completions", json=body,
                          headers=headers, timeout=TIMEOUT)
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"].strip()
    except Exception as exc:
        print(f"  [WARN] API call failed: {exc}", flush=True)
        return None


def _token_set(text: str) -> set[str]:
    return set(text.lower().split())


def _jaccard(a: str, b: str) -> float:
    sa, sb = _token_set(a), _token_set(b)
    if not sa and not sb:
        return 1.0
    return len(sa & sb) / len(sa | sb)


def _entropy_from_responses(responses: list[str]) -> float:
    """Normalised diversity: fraction of pairwise comparisons that are non-identical."""
    if len(responses) < 2:
        return 0.0
    pairs = list(itertools.combinations(responses, 2))
    different = sum(1 for a, b in pairs if a != b)
    return different / len(pairs)          # 0 = all same, 1 = all different


def _tension_from_responses(responses: list[str]) -> float:
    """Mean pairwise Jaccard similarity — high = rigid/coherent."""
    if len(responses) < 2:
        return 1.0
    pairs = list(itertools.combinations(responses, 2))
    return np.mean([_jaccard(a, b) for a, b in pairs])


def _lyapunov_divergence(temp: float) -> float:
    """Divergence between completions of PROBE_A vs PROBE_B — sensitivity proxy."""
    resp_a = _complete(PROBE_A, temp)
    resp_b = _complete(PROBE_B, temp)
    if resp_a is None or resp_b is None:
        return float("nan")
    return 1.0 - _jaccard(resp_a, resp_b)  # 0 = identical, 1 = completely different


# ── main sweep ───────────────────────────────────────────────────────────────
print("=" * 60)
print("LM SELF-INSTRUMENTATION SCAN")
print(f"λ values : {LAMBDA_VALUES}")
print(f"Samples/λ: {N_SAMPLES}")
print("=" * 60, flush=True)

rows = []

for lam in LAMBDA_VALUES:
    print(f"\nλ = {lam:.2f}", end="  ", flush=True)

    # Sample N completions of the unperturbed probe
    responses = []
    for i in range(N_SAMPLES):
        r = _complete(PROBE_A, lam)
        if r:
            responses.append(r)
        print(".", end="", flush=True)
        time.sleep(0.1)

    if len(responses) < 2:
        print(f" [SKIP — too few responses]")
        continue

    entropy = _entropy_from_responses(responses)
    tension = _tension_from_responses(responses)
    lyapunov = _lyapunov_divergence(lam)

    print(f"  entropy={entropy:.3f}  tension={tension:.3f}  lyapunov={lyapunov:.3f}")

    rows.append({
        "lambda": lam,
        "entropy": entropy,
        "tension": tension,
        "lyapunov": lyapunov,
        "n_valid": len(responses),
    })

if not rows:
    print("ERROR: No rows collected — is LM Studio running?")
    sys.exit(1)

df = pd.DataFrame(rows).set_index("lambda")

# Compute numerical second derivative of entropy (d²S/dλ²)
lams = df.index.values
ents = df["entropy"].values
d1 = np.gradient(ents, lams)
d2 = np.gradient(d1, lams)
df["entropy_d1"] = d1
df["entropy_d2"] = d2

df.to_csv(OUT_CSV)

print("\n" + "=" * 60)
print(f"Results saved → {OUT_CSV}")
print(df.to_string())

# Highlight the inflection point (d²S/dλ² ≈ 0 with sign change)
sign_changes = np.where(np.diff(np.sign(d2)))[0]
if len(sign_changes):
    opt_idx = sign_changes[0]
    opt_lam = lams[opt_idx]
    print(f"\n★  Inflection point (d²S/dλ²≈0) near λ_opt ≈ {opt_lam:.3f}")
    print(f"   tension at λ_opt  = {df['tension'].iloc[opt_idx]:.4f}")
    print(f"   lyapunov at λ_opt = {df['lyapunov'].iloc[opt_idx]:.4f}")
else:
    print("\n[NOTE] No clear inflection point found — try a wider λ range or more samples.")

print("=" * 60)
