"""
exp_fetch_dataset.py — download a real data sheet from any public URL.

Supports CSV, TSV, JSON-lines, and Excel files from:
  • Zenodo       (e.g. https://zenodo.org/record/<id>/files/<file>.csv)
  • OSF          (e.g. https://osf.io/<id>/download)
  • Figshare     (e.g. https://figshare.com/ndownloader/files/<id>)
  • UCI ML repo  (e.g. https://archive.ics.uci.edu/ml/machine-learning-databases/...)
  • HuggingFace  (e.g. https://huggingface.co/datasets/<org>/<name>/resolve/main/data.csv)
  • Any raw CSV accessible via HTTP/HTTPS

Set DATA_URL below (or FETCH_URL env var) before running.
Output is saved to paper/figures/<OUT_NAME> and also inspected/summarised.
"""

import os
import sys
import io
import hashlib
import requests
import pandas as pd

# ── CONFIGURE THESE ──────────────────────────────────────────────────────────
# Example: a public dataset of information-theoretic measurements
DATA_URL = os.environ.get(
    "FETCH_URL",
    # Default: UCI ML heart disease dataset as a sanity-check download target
    "https://archive.ics.uci.edu/ml/machine-learning-databases/heart-disease/processed.cleveland.data"
)

# Output filename inside paper/figures/ (auto-detected from URL if left empty)
OUT_NAME  = os.environ.get("FETCH_OUT", "")

# Column names for headerless CSVs (leave empty to auto-detect)
COL_NAMES = os.environ.get("FETCH_COLS", "").split(",") if os.environ.get("FETCH_COLS") else None

# Separator hint: "," | "\t" | "auto"
SEP       = os.environ.get("FETCH_SEP", "auto")
# ─────────────────────────────────────────────────────────────────────────────

os.makedirs("paper/figures", exist_ok=True)

if not OUT_NAME:
    fname = DATA_URL.rstrip("/").split("/")[-1].split("?")[0]
    # Ensure a useful extension
    if "." not in fname:
        fname += ".csv"
    OUT_NAME = fname

OUT_PATH = os.path.join("paper/figures", OUT_NAME)

# ── download ──────────────────────────────────────────────────────────────────
print(f"Downloading: {DATA_URL}")
print(f"→ {OUT_PATH}", flush=True)

headers = {"User-Agent": "ASTRA-Research/1.0 (autonomous science agent)"}
try:
    resp = requests.get(DATA_URL, headers=headers, timeout=60, stream=True)
    resp.raise_for_status()
except requests.exceptions.SSLError:
    print("[WARN] SSL verification failed; retrying without verification (non-sensitive public data)")
    resp = requests.get(DATA_URL, headers=headers, timeout=60, stream=True, verify=False)
    resp.raise_for_status()

raw_bytes = b"".join(resp.iter_content(chunk_size=65536))
sha256 = hashlib.sha256(raw_bytes).hexdigest()[:16]
print(f"Downloaded {len(raw_bytes):,} bytes  (sha256-prefix: {sha256})", flush=True)

with open(OUT_PATH, "wb") as f:
    f.write(raw_bytes)

# ── parse & inspect ──────────────────────────────────────────────────────────
ext = os.path.splitext(OUT_NAME)[1].lower()

try:
    if ext in (".xls", ".xlsx"):
        df = pd.read_excel(OUT_PATH)
    elif ext == ".jsonl" or ext == ".json":
        text = raw_bytes.decode("utf-8", errors="replace")
        # Try JSON-lines first, then regular JSON
        try:
            df = pd.read_json(io.StringIO(text), lines=True)
        except Exception:
            df = pd.read_json(io.StringIO(text))
    else:
        text = raw_bytes.decode("utf-8", errors="replace")
        if SEP == "auto":
            # Sniff separator
            sniffer = text[:4096]
            sep = "\t" if sniffer.count("\t") > sniffer.count(",") else ","
        else:
            sep = SEP
        df = pd.read_csv(
            io.StringIO(text),
            sep=sep,
            header=0 if COL_NAMES is None else None,
            names=COL_NAMES or None,
            low_memory=False,
        )
except Exception as e:
    print(f"[WARN] Could not parse as tabular data: {e}")
    print("File saved as raw bytes — inspect manually.")
    sys.exit(0)

print(f"\n{'='*60}")
print(f"Dataset shape : {df.shape[0]:,} rows × {df.shape[1]} columns")
print(f"Columns       : {list(df.columns)}")
print(f"Dtypes        : {df.dtypes.to_dict()}")
print(f"\nFirst 5 rows:")
print(df.head(5).to_string())
print(f"\nNumeric summary:")
print(df.describe(include="all").to_string())
print(f"{'='*60}")
print(f"\n✓ Saved → {OUT_PATH}")
print(f"  sha256: {sha256}")

# Save a companion metadata JSON so ASTRA knows what she downloaded
import json, datetime
meta = {
    "source_url":   DATA_URL,
    "saved_as":     OUT_NAME,
    "rows":         int(df.shape[0]),
    "columns":      list(df.columns),
    "sha256_prefix": sha256,
    "downloaded_at": datetime.datetime.utcnow().isoformat(),
}
meta_path = OUT_PATH + ".meta.json"
with open(meta_path, "w") as f:
    json.dump(meta, f, indent=2)
print(f"  metadata  → {meta_path}")
