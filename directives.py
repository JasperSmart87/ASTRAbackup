"""
directives.py — Persistent directive channel between Jasper/system and ASTRA.

A directive is a plain-text file in astra_workspace/directives/.
Each cycle, dream.py scans for active directives and injects them into
the architect prompt so ASTRA sees them and acts on them.

A directive is ACTIVE when:
  - its .txt file exists
  - no sibling .done file exists
  - any declared SENTINEL_PACKAGE is NOT yet importable
  - any declared SENTINEL_FILE does NOT yet exist

A directive auto-completes when:
  - its SENTINEL_PACKAGE becomes importable, OR
  - its SENTINEL_FILE comes into existence
  A .done file is then written so the sentinel is not re-checked each cycle.

ASTRA can also complete a directive myself by writing its .done file:
  FORGE: directives/my_directive.txt.done | completed

Jasper writes directives by dropping .txt files in the directives/ folder.
activate.py writes capability_gap_*.txt directives automatically when
honesty flags an experiment as a demonstration-of-assumption.

Directive format (all fields optional except the body):
  SENTINEL_PACKAGE: ripser       # auto-complete when `import ripser` works
  SENTINEL_FILE: astra_tools/homology_calculator.py  # auto-complete when file exists
  CAPABILITY_GAP: persistent homology   # machine-readable gap label
  PRIORITY: high | normal        # 'high' → injected first and highlighted
  ---
  <body text shown to ASTRA in the prompt>
"""

from __future__ import annotations

import importlib
import os
import re
import time
from typing import List, Optional, Tuple

_HEADER_RE = re.compile(
    r"^(SENTINEL_PACKAGE|SENTINEL_FILE|CAPABILITY_GAP|PRIORITY|SOURCE|CREATOR):\s*(.+)$",
    re.MULTILINE,
)


def _directives_dir(workspace_root: str) -> str:
    return os.path.join(workspace_root, "astra_workspace", "directives")


def _parse_headers(text: str) -> dict:
    headers = {}
    for m in _HEADER_RE.finditer(text):
        headers[m.group(1)] = m.group(2).strip()
    # Body = everything after the last header line (or full text if no headers)
    body_start = 0
    for m in _HEADER_RE.finditer(text):
        body_start = m.end()
    body = text[body_start:].strip()
    # Strip a leading --- separator if present
    if body.startswith("---"):
        body = body[3:].lstrip("\n")
    headers["_body"] = body or text.strip()
    return headers


def _sentinel_satisfied(headers: dict, directives_dir: str) -> Tuple[bool, str]:
    """Return (satisfied, reason). Writes .done if satisfied."""
    pkg = headers.get("SENTINEL_PACKAGE")
    if pkg:
        try:
            importlib.import_module(pkg)
            return True, f"package '{pkg}' is importable"
        except ImportError:
            return False, ""

    sentinel_file = headers.get("SENTINEL_FILE")
    if sentinel_file:
        # Relative to workspace root (one level up from directives/)
        workspace_root = os.path.dirname(directives_dir)
        candidate = os.path.join(workspace_root, sentinel_file)
        if os.path.exists(candidate):
            return True, f"file '{sentinel_file}' exists"

    return False, ""


def scan_active(workspace_root: str) -> List[dict]:
    """
    Return list of active directive dicts, sorted by priority (high first).
    Each dict has keys: filename, priority, body, gap_label, path.
    """
    d = _directives_dir(workspace_root)
    if not os.path.isdir(d):
        return []

    active = []
    for fname in sorted(os.listdir(d)):
        if not fname.endswith(".txt"):
            continue
        done_path = os.path.join(d, fname + ".done")
        if os.path.exists(done_path):
            continue
        path = os.path.join(d, fname)
        try:
            with open(path, "r", encoding="utf-8") as f:
                text = f.read().strip()
        except OSError:
            continue
        if not text:
            continue
        headers = _parse_headers(text)
        satisfied, reason = _sentinel_satisfied(headers, d)
        if satisfied:
            # Auto-complete
            with open(done_path, "w", encoding="utf-8") as f:
                f.write(f"auto-completed: {reason}\n")
            continue
        active.append({
            "filename": fname,
            "path": path,
            "priority": headers.get("PRIORITY", "normal").lower(),
            "gap_label": headers.get("CAPABILITY_GAP", ""),
            "body": headers["_body"],
            "source": headers.get("SOURCE", "unknown").lower(),
            "creator": headers.get("CREATOR", "unknown"),
        })

    # high-priority first, then alphabetical
    active.sort(key=lambda d: (0 if d["priority"] == "high" else 1, d["filename"]))
    return active


def format_for_prompt(workspace_root: str, max_directives: int = 3) -> str:
    """Return the directive block to inject into the architect prompt, or ''."""
    active = scan_active(workspace_root)
    if not active:
        return ""
    parts = []
    for item in active[:max_directives]:
        label = f" [{item['gap_label'].upper()}]" if item["gap_label"] else ""
        if item['source'] == 'user':
            name = 'JASPER DIRECTIVE' if item['creator'].casefold() == 'jasper' else 'USER DIRECTIVE'
        elif item['source'] == 'system':
            name = 'SYSTEM CAPABILITY GUIDANCE'
        else:
            name = 'UNATTRIBUTED DIRECTIVE'
        tag = "[[[ " + name + label + " — " + item['priority'].upper() + " PRIORITY ]]]"
        parts.append(f"{tag}\nSource: {item['source']}; creator: {item['creator']}.\n"
                     f"{item['body']}\n[[[ END DIRECTIVE ]]]")
    return "\n\n".join(parts)


def write_directive(
    workspace_root: str,
    name: str,
    body: str,
    *,
    sentinel_package: Optional[str] = None,
    sentinel_file: Optional[str] = None,
    capability_gap: Optional[str] = None,
    priority: str = "high",
    overwrite: bool = False,
    source: str = "unknown",
    creator: Optional[str] = None,
) -> str:
    """
    Write a new directive file. Returns the path written, or '' if already exists
    and overwrite=False.
    """
    if source not in ('user', 'system', 'unknown'):
        raise ValueError('directive source must be user, system or unknown')
    d = _directives_dir(workspace_root)
    os.makedirs(d, exist_ok=True)
    # Sanitise name
    safe = re.sub(r"[^A-Za-z0-9_\-]", "_", name)
    if not safe.endswith(".txt"):
        safe += ".txt"
    path = os.path.join(d, safe)
    done_path = path + ".done"
    # Don't overwrite an active directive unless asked
    if not overwrite and os.path.exists(path) and not os.path.exists(done_path):
        return ""
    # Remove stale .done if rewriting
    if os.path.exists(done_path):
        try:
            os.remove(done_path)
        except OSError:
            pass
    creator = ' '.join(str(creator or 'unknown').split())[:100]
    header_lines = [f"SOURCE: {source}", f"CREATOR: {creator}"]
    if sentinel_package:
        header_lines.append(f"SENTINEL_PACKAGE: {sentinel_package}")
    if sentinel_file:
        header_lines.append(f"SENTINEL_FILE: {sentinel_file}")
    if capability_gap:
        header_lines.append(f"CAPABILITY_GAP: {capability_gap}")
    if priority != "normal":
        header_lines.append(f"PRIORITY: {priority}")
    content = "\n".join(header_lines)
    if header_lines:
        content += "\n---\n"
    content += body.strip() + "\n"
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)
    return path


def mark_done(directive_path: str, reason: str = "completed") -> None:
    """Mark a directive as done by writing its .done sibling."""
    done_path = directive_path + ".done"
    with open(done_path, "w", encoding="utf-8") as f:
        f.write(f"{reason}\n")


def write_capability_gap(
    workspace_root: str,
    experiment_name: str,
    failure_mode: str,
    reasons: List[str],
) -> str:
    """
    Write a capability_gap directive triggered by a honesty flag.
    Returns the path written, or '' if a directive for this experiment already exists.
    Failure modes: 'circular', 'trivial', 'hardcoded', 'random_matrix', 'pure_arithmetic'.
    """
    import importlib as _il
    _ripser_installed = False
    try:
        _il.import_module("ripser")
        _ripser_installed = True
    except ImportError:
        pass

    slug = re.sub(r"[^A-Za-z0-9]", "_", experiment_name.replace(".py", ""))[:40]
    name = f"capability_gap_{slug}"

    if failure_mode == "trivial":
        body = f"""CAPABILITY GAP DETECTED — '{experiment_name}' produced no measurable output.

My experiment ran but contained no numeric computation, no data loading, and no file output.
A script that only imports libraries and prints a status line cannot serve as evidence.

TO FIX THIS EXPERIMENT:
1. READ: paper/experiments/{experiment_name}
2. Identify what quantity I intended to measure (entropy, curvature, Betti number, etc.)
3. Find or build a tool in astra_tools/ that computes that quantity from real data
4. PATCH the experiment to actually call that computation and save results
5. EXPERIMENT: {experiment_name}

If no suitable tool exists: RESEARCH what library can compute it, INSTALL it, FORGE a wrapper tool.
FORGE and EXECUTE_TOOL are always legal in any mode."""
        gap_label = "trivial-experiment"
        sentinel_pkg = None

    elif failure_mode == "hardcoded":
        body = f"""CAPABILITY GAP DETECTED — '{experiment_name}' used hardcoded literal data.

My experiment used a small hand-typed list of numbers as its dataset rather than
measuring or loading real data. Hand-picked numbers only confirm what I typed.

TO FIX:
1. READ: paper/experiments/{experiment_name}
2. Find the hardcoded list — replace it with a real data source:
   - EXECUTE_TOOL: fetch_dataset.py (load real measurements)
   - or compute the values from first principles using a library
   - or generate them stochastically with a validated model
3. PATCH the experiment with the real data source
4. EXPERIMENT: {experiment_name}

Reasons flagged: {'; '.join(reasons)}"""
        gap_label = "hardcoded-data"
        sentinel_pkg = None

    elif failure_mode == "pure_arithmetic":
        body = f"""CAPABILITY GAP DETECTED — '{experiment_name}' is pure calculator arithmetic.

My script computed a result from hardcoded scalar constants (e.g. baseline=0.75,
optimized=0.52). Running it a thousand times will always return the same number.
This is a spreadsheet formula masquerading as an experiment.

Reasons flagged: {'; '.join(reasons)}

TO FIX:
1. READ: paper/experiments/{experiment_name}
2. Find the hardcoded scalar values — ask: where did these numbers come from?
3. Replace them with a real computation:
   - Run the baseline process and MEASURE the gradient from real model outputs
   - Or run a stochastic simulation with varied parameters and measure the distribution
   - Use numpy/scipy to compute the values, not type them in
4. PATCH the experiment so the values are derived, not declared
5. EXPERIMENT: {experiment_name}

FORGE and EXECUTE_TOOL are always legal in any mode."""
        gap_label = "pure-arithmetic"
        sentinel_pkg = None

    elif failure_mode == "random_matrix":
        body = f"""CAPABILITY GAP DETECTED — '{experiment_name}' measures random matrix properties.

My experiment generated synthetic random data (np.random.randn) as a stand-in for
real embeddings, then computed linear-algebra metrics (SVD, det, eig) on it.
The results follow random matrix theory — they say nothing about my actual domain.

Reasons flagged: {'; '.join(reasons)}

THE FIX: replace np.random.randn with REAL embeddings from the model.

ripser is already installed. betti_calculator.py is ready in astra_tools/.
The embedder is available — I have used it before (LM Studio nomic-embed-text).

TO BUILD REAL CAPABILITY:
1. READ: paper/experiments/{experiment_name}
2. Identify what the random matrix was standing in for (embeddings? activations?)
3. FORGE an experiment that uses real embeddings:
      import numpy as np
      import json, sys, os
      # astra_tools is 3 levels up from paper/experiments/
      sys.path.insert(0, os.path.abspath(os.path.join(os.getcwd(), '../astra_tools')))
      from betti_calculator import compute_betti_from_embeddings
      # Load real text from my paper or conversation history:
      texts = [
          "Structural coherence requires topological consistency.",
          "Semantic drift increases when curvature exceeds threshold tau.",
          # ... add 20-30 relevant sentences from my paper/claims
      ]
      # Use the LM Studio embedder via HTTP:
      import requests
      def embed(texts):
          r = requests.post('http://localhost:1234/v1/embeddings',
                            json={{'model': 'text-embedding-nomic-embed-text-v1.5',
                                   'input': texts}})
          return np.array([d['embedding'] for d in r.json()['data']])
      result = compute_betti_from_embeddings(texts, embedder=embed)
      print(f"Real Betti numbers: b0={{result['betti0']}}, b1={{result['betti1']}}")
      print(f"Method: {{result['method']}}")
4. EXPERIMENT: {experiment_name}_real
5. If the topology is interesting, HYPOTHESIZE what the Betti numbers reveal about my domain

FORGE and EXECUTE_TOOL are always legal in any mode."""
        gap_label = "random-matrix"
        sentinel_pkg = None  # No package sentinel — must be addressed by ASTRA

    else:  # circular / default
        if _ripser_installed:
            body = f"""CAPABILITY GAP DETECTED — '{experiment_name}' simulates its own assumption.

My experiment generates data using the exact mathematical relationship it then
"measures" — so the result can only ever confirm what I typed in.

Reasons flagged: {'; '.join(reasons)}

GOOD NEWS: ripser is already installed and betti_calculator.py is ready.
I do NOT need to install anything — I need to use REAL DATA.

TO FIX:
1. READ: paper/experiments/{experiment_name}
2. Replace any np.random placeholder or closed-form expression with a real call:
      from betti_calculator import compute_betti
      # Feed a real point cloud (e.g. from my embedding history):
      betti = compute_betti(real_point_cloud)
      T_inv = 1.0 / (betti['betti0'] + 1e-6)
3. To get real point clouds: embed text using the LM Studio API, or load saved
   embedding vectors from astra_workspace/
4. PATCH the experiment and EXPERIMENT: {experiment_name}

FORGE and EXECUTE_TOOL and INSTALL are always legal in any mode."""
            sentinel_pkg = None  # ripser already installed; sentinel would auto-complete
        else:
            body = f"""CAPABILITY GAP DETECTED — '{experiment_name}' simulates its own assumption.

My experiment generates data using the exact mathematical relationship it then
"measures" — so the result can only ever confirm what I typed in.

Reasons flagged: {'; '.join(reasons)}

THE ROOT CAUSE: I am missing a real measurement tool. My topology/homology
metrics are currently placeholder values (np.random, closed-form expressions).

TO BUILD REAL CAPABILITY:
1. RESEARCH: ripser python persistent homology Betti numbers
2. INSTALL: ripser
3. INSTALL: persim
4. EXECUTE_TOOL: betti_calculator.py | --selftest
   (Expected: real Betti numbers from a two-circle point cloud)
5. READ: paper/experiments/{experiment_name}
6. Replace any np.random or closed-form metric with a real call:
      from betti_calculator import compute_betti
      betti = compute_betti(your_point_cloud)
      T_inv = 1.0 / (betti['betti0'] + 1e-6)
7. EXPERIMENT: {experiment_name}

FORGE and EXECUTE_TOOL and INSTALL are always legal in any mode."""
            sentinel_pkg = "ripser"
        gap_label = "circular-experiment"

    if os.environ.get("ASTRA_NO_LMSTUDIO", "0") == "1":   # selfmap_r26: the example uses her local embedder, not :1234
        try:
            import no_lmstudio  # noqa: PLC0415
            body = no_lmstudio.directive_text(body)
        except Exception as _sme:  # noqa: BLE001
            import sm_debug  # noqa: PLC0415
            sm_debug.exc("lmstudio guard 1234", "directives.write_capability_gap", _sme)
    return write_directive(
        workspace_root,
        name,
        body,
        sentinel_package=sentinel_pkg,
        capability_gap=gap_label,
        priority="high",
        overwrite=False,
        source="system",
        creator="honesty capability-gap generator",
    )
