# Research Data Tools

Available autonomous data-acquisition experiments.  Run any of these with an
EXPERIMENT command using the file name as the experiment name.

---

## 1. Self-Instrumentation  —  `exp_lm_self_instrument`

**What it does:** Sweeps temperature (structural constraint λ) from 0.05 → 2.0,
samples the LM Studio API N=6 times per λ, and computes real empirical metrics:

| Column | Meaning |
|---|---|
| `lambda` | Temperature value (structural constraint level) |
| `entropy` | Response diversity (0=identical outputs, 1=all unique) |
| `tension` | Mean pairwise token-overlap (high=coherent/rigid) |
| `lyapunov` | Output divergence from a one-token input perturbation |
| `entropy_d1` | d(entropy)/dλ |
| `entropy_d2` | d²(entropy)/dλ² — zero crossing = inflection point λ_opt |

**Output:** `paper/figures/lm_self_instrument.csv`

**Run:** `EXPERIMENT: exp_lm_self_instrument`

---

## 2. arXiv Paper Fetch  —  `exp_arxiv_fetch`

**What it does:** Queries the arXiv Atom API and returns published papers as a
structured CSV.  Default query: entropy + constraint + generative models.

| Column | Meaning |
|---|---|
| `arxiv_id` | e.g. `2401.12345` |
| `published` | YYYY-MM-DD |
| `title` | Paper title |
| `authors` | Semicolon-separated list |
| `categories` | e.g. `cs.LG | stat.ML` |
| `numbers_in_abstract` | Comma-joined numeric values found in abstract |
| `abstract` | Full abstract text |

**Output:** `paper/figures/arxiv_fetch.csv`

**Run:** `EXPERIMENT: exp_arxiv_fetch`

To change topic: write your own inline experiment that sets
`os.environ["ARXIV_QUERY"]` before importing the module, or write a short
script that calls the arXiv URL directly with a custom query string.

---

## 3. External Dataset Download  —  `exp_fetch_dataset`

**What it does:** Downloads any public data file by URL — CSV, TSV, Excel,
JSON-lines — from Zenodo, OSF, Figshare, UCI ML repo, HuggingFace, or any
raw HTTP endpoint.  Auto-detects format, prints a full column/shape summary.

**Output:** `paper/figures/<filename>` + `paper/figures/<filename>.meta.json`

**Run with a specific URL:**
```python
# Inline experiment body:
import os, subprocess
os.environ["FETCH_URL"] = "https://zenodo.org/record/XXXXX/files/data.csv"
os.environ["FETCH_OUT"] = "my_dataset.csv"
exec(open("paper/experiments/exp_fetch_dataset.py").read())
```

Or just edit `DATA_URL` at the top of `exp_fetch_dataset.py` and run:
`EXPERIMENT: exp_fetch_dataset`

---

## Writing Inline EXPERIMENT Bodies

When writing code directly inside an EXPERIMENT command (after the `|` pipe),
**every newline must be written as the two-character escape sequence `\n`**.
The execution sandbox converts these back to real newlines before writing the
file.  A body with NO `\n` sequences — all code on one physical line — will
fail with a syntax error on any class or function definition.

**WRONG** (all one line — class/def bodies are invalid this way):
```
EXPERIMENT: exp_foo | import torch; class Foo(torch.nn.Module): def __init__(self): super().__init__()
```

**CORRECT** (use `\n` + 4 spaces for indented blocks):
```
EXPERIMENT: exp_foo | import torch\nclass Foo(torch.nn.Module):\n    def __init__(self):\n        super().__init__()\n    def forward(self, x):\n        return x\nif __name__ == "__main__":\n    print(Foo())
```

Rules:
- `\n` = line break
- `\n    ` (4 spaces after \n) = one indent level inside class/def
- `\n        ` (8 spaces) = two indent levels (method body inside class)
- Never use `;` to separate class or function definitions

---

## Artifact vs Data files

| Location | Contains |
|---|---|
| `paper/artifacts/{name}.json` | Experiment run metadata (status, attempts, errors) |
| `paper/figures/{name}.csv` | Real data output written by the experiment script |
| `paper/figures/{name}.json` | Real data output (JSON format) written by the script |

**Rule:** Never load `paper/artifacts/` files as data.  If a JSON in
`paper/figures/` has keys `status`, `attempts`, `debug_summary` — it is a
stale artifact that was written before the path separation fix; treat it as
metadata, not data.
