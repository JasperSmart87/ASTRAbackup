"""
exp_arxiv_fetch.py — pull real empirical data from arXiv papers.

Queries the arXiv Atom API for papers matching a topic, extracts structured
metadata (title, abstract, authors, date, categories), and saves as CSV.

ASTRA can load the CSV and mine abstracts for quantitative claims that
ground her theoretical work in published experimental results.

Usage: run as-is for default topic, or set ARXIV_QUERY env var.
"""

import os
import sys
import time
import re
import xml.etree.ElementTree as ET
import requests
import pandas as pd

# ── config ───────────────────────────────────────────────────────────────────
# Default query — override via ARXIV_QUERY env var or edit below
QUERY        = os.environ.get(
    "ARXIV_QUERY",
    "ti:entropy AND (ti:constraint OR ti:structural) AND ti:generative"
)
MAX_RESULTS  = 25
SORT_BY      = "relevance"   # relevance | lastUpdatedDate | submittedDate
OUT_CSV      = "paper/figures/arxiv_fetch.csv"
ARXIV_API    = "https://export.arxiv.org/api/query"
NS           = {"atom": "http://www.w3.org/2005/Atom",
                "arxiv": "http://arxiv.org/schemas/atom"}

os.makedirs("paper/figures", exist_ok=True)

# ── fetch ─────────────────────────────────────────────────────────────────────
print(f"Querying arXiv: {QUERY!r}  (max {MAX_RESULTS})", flush=True)

params = {
    "search_query": QUERY,
    "max_results": MAX_RESULTS,
    "sortBy": SORT_BY,
    "sortOrder": "descending",
}

try:
    resp = requests.get(ARXIV_API, params=params, timeout=30)
    resp.raise_for_status()
except Exception as e:
    print(f"ERROR: arXiv API request failed: {e}")
    sys.exit(1)

root = ET.fromstring(resp.text)

# ── parse entries ─────────────────────────────────────────────────────────────
def _text(el, tag):
    node = el.find(tag, NS)
    return node.text.strip() if node is not None and node.text else ""

def _extract_numbers(text):
    """Return any numeric values found in the abstract (as comma-joined string)."""
    nums = re.findall(r"\b\d+\.?\d*\b", text)
    return ", ".join(nums[:10]) if nums else ""

rows = []
entries = root.findall("atom:entry", NS)
print(f"Found {len(entries)} entries", flush=True)

for entry in entries:
    arxiv_id_url = _text(entry, "atom:id")
    arxiv_id = arxiv_id_url.split("/abs/")[-1].strip() if "/abs/" in arxiv_id_url else arxiv_id_url
    title    = re.sub(r"\s+", " ", _text(entry, "atom:title"))
    abstract = re.sub(r"\s+", " ", _text(entry, "atom:summary"))
    published = _text(entry, "atom:published")[:10]  # YYYY-MM-DD
    authors  = "; ".join(
        _text(a, "atom:name") for a in entry.findall("atom:author", NS)
    )
    cats = " | ".join(
        c.get("term", "") for c in entry.findall("atom:category", NS)
    )
    nums_in_abstract = _extract_numbers(abstract)

    rows.append({
        "arxiv_id":          arxiv_id,
        "published":         published,
        "title":             title,
        "authors":           authors,
        "categories":        cats,
        "numbers_in_abstract": nums_in_abstract,
        "abstract":          abstract,
    })
    print(f"  [{published}] {title[:80]}")

if not rows:
    print("ERROR: No entries returned — check query or network.")
    sys.exit(1)

df = pd.DataFrame(rows)
df.to_csv(OUT_CSV, index=False)

print(f"\n✓ Saved {len(df)} papers → {OUT_CSV}")
print(f"\nTop 5 most recent:")
print(df[["published", "title"]].head(5).to_string(index=False))
