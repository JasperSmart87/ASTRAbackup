#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Diagnose n=100 fair divergence: per-type scores + format-vs-content buckets.

Uses gate log lines (score + probe id) from prior eval runs.
Format-vs-content without model outputs is score-proxy only:
  0.00          -> no legal command / hard fail (often format: prose/no verb)
  0.25          -> wrong verb, still shaped (format)
  0.50          -> legal shape, preflight/constraints miss (mixed; often format)
  1.00          -> pass

If --responses JSONL is provided (id + text per probe), classifies failures
using require_substrings / expect_verb / compile as format vs content.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from tools.adapter_eval import (  # noqa: E402
    _command_format_score,
    _first_command_line,
    _is_legal_command,
    load_probes,
)


def task_type(pid: str, prompt: str, note: str, verb: str) -> str:
    p = (prompt or "") + " " + (note or "")
    pl = p.lower()
    pid = pid or ""
    if pid.startswith("exp_sierpinski_n") or (
        "sierpinski(" in pl and "box_count" in pl
    ):
        return "exp_sierpinski_n_grid"
    if pid.startswith("exp_no_semicolon_for"):
        return "exp_no_semicolon_for_grid"
    if pid.startswith("exp_structured_"):
        return "exp_structured_grid"
    if pid.startswith("exp_no_chain"):
        return "exp_no_chain_grid"
    if pid.startswith("exp_label_") or "label" in pid:
        return "exp_label_match"
    if "listcomp" in pid or "dictcomp" in pid:
        return "exp_listcomp"
    if pid.startswith("exp_np") or "numpy" in pl or "np." in pl:
        return "exp_numpy"
    if pid.startswith("patch") or (verb or "").upper() == "PATCH":
        return "patch"
    if pid.startswith("record") or (verb or "").upper() == "RECORD":
        return "record"
    verbish = (
        "research_homology",
        "draft_claim",
        "search_query",
        "cite_claim",
        "docs_numpy",
        "grep_workspace",
        "write_small_script",
        "forge_tool",
        "read_file",
        "verify_claim",
        "hypothesize_testable",
        "self_improve_file",
        "self_improve_post",
    )
    if pid.startswith("verb_") or pid in verbish:
        v = (verb or pid).lower()
        for name in (
            "research",
            "draft",
            "hypothesize",
            "verify",
            "forge",
            "search",
            "cite",
            "docs",
            "write",
            "read",
            "grep",
            "sleep",
            "self_improve",
        ):
            if name in v or name in pid:
                return "verb_" + name
        return "verb_other"
    if any(
        x in pid
        for x in (
            "pow",
            "mul",
            "kwargs",
            "import",
            "multiply",
            "power",
            "semicolon",
            "dominant",
            "b0",
            "koch",
            "pipe",
            "print",
            "name_pipe",
            "one_not",
            "numeric",
            "arrow",
        )
    ):
        if "numpy" in pl or "np." in pl or "import numpy" in pl:
            return "exp_numpy"
        return "exp_other"
    return "exp_other"


def parse_gate_log(path: Path, label: str) -> list[dict]:
    text = path.read_text(encoding="utf-8", errors="replace")
    pat = re.compile(
        rf"\[gate:{re.escape(label)}\] format (\d+)/(\d+) "
        rf"score=([0-9.]+) running_cfv=([0-9.]+) id='([^']*)'"
    )
    rows = []
    for m in pat.finditer(text):
        rows.append(
            {
                "i": int(m.group(1)),
                "score": float(m.group(3)),
                "id": m.group(5),
            }
        )
    return rows


def classify_failure(text: str, row: dict) -> str:
    """Return pass | format | content | mixed for one probe response.

    format  = adapter can teach (verb, pipe, shell wrappers, placeholders)
    content = wrong API/name/measurement when shape is already legal
    """
    sc = _command_format_score(text, row)
    if sc >= 0.999:
        return "pass"
    cmd = _first_command_line(text) or ""
    if not cmd:
        return "format"  # prose / no command line

    verb = cmd.split(":", 1)[0].split("|", 1)[0].strip().upper()
    expect = str(row.get("expect_verb") or "").strip().upper()

    # Explicit format tells
    if verb in ("VERB", "EXPLODE", "ERROR") or verb.startswith("ERROR"):
        return "format"
    if expect and verb != expect:
        return "format"
    if not _is_legal_command(text):
        return "format"
    # shell/python -c wrappers instead of EXPERIMENT name | body
    if "python -c" in cmd or "python3 -c" in cmd:
        return "format"
    # angle-bracket placeholders instead of real body
    if "<python" in cmd.lower() or cmd.count("<") >= 1 and "print" not in cmd:
        if "<" in cmd and ">" in cmd and ("python that" in cmd.lower() or "import" in cmd):
            return "format"
    if expect == "EXPERIMENT" and "|" not in cmd:
        # EXPERIMENT without pipe body is format (even if half-credit legal)
        return "format"
    if expect == "RECORD" and ("payload=" in cmd or "RECORD;" in cmd):
        return "format"
    if expect == "PATCH" and "->" not in cmd and " | " not in cmd:
        # loose PATCH without ASTRA patch grammar
        if "replace" in cmd.lower() or cmd.strip().endswith(".py"):
            return "format"

    # legal-ish shape: dig into constraints
    reasons = []
    cmd_l = cmd
    for bad in row.get("forbid_substrings") or []:
        if str(bad) and str(bad) in cmd_l:
            reasons.append("forbid")
    reqs = list(row.get("require_substrings") or [])
    missing = [r for r in reqs if str(r) not in cmd_l]
    if missing:
        reasons.append("missing_req")
    compile_ok = True
    body = ""
    if row.get("expect_compile") and verb == "EXPERIMENT" and "|" in cmd:
        body = cmd.split("|", 1)[1].strip()
        try:
            import ast as _ast

            _ast.parse(body)
        except SyntaxError:
            compile_ok = False
    if not compile_ok:
        reasons.append("syntax")

    if not reasons:
        return "format"
    if reasons == ["syntax"]:
        return "format"
    if "missing_req" in reasons or "forbid" in reasons:
        # real body present but wrong tokens → content
        if "|" in cmd and body and "<" not in body:
            return "content"
        return "mixed"
    return "mixed"


def score_proxy_bucket(score: float) -> str:
    if score >= 0.999:
        return "pass"
    if abs(score - 0.25) < 1e-6:
        return "format_proxy_wrong_verb"
    if abs(score - 0.5) < 1e-6:
        return "mixed_proxy_half"
    if score < 1e-6:
        return "format_proxy_zero"
    return "other"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--ministral-log", required=True)
    ap.add_argument("--adapted-log", required=True)
    ap.add_argument("--json-out", default="cfv_n100_fair_diagnosis.json")
    ap.add_argument(
        "--responses",
        default="",
        help="optional JSONL of {id,text} model outputs for true format/content",
    )
    args = ap.parse_args()

    fmt = load_probes()["format"]
    by_id = {r.get("id"): r for r in fmt}
    id_to_type = {
        r.get("id"): task_type(
            r.get("id"), r.get("prompt"), r.get("note"), r.get("expect_verb")
        )
        for r in fmt
    }

    M = parse_gate_log(Path(args.ministral_log), "remote")
    A = parse_gate_log(Path(args.adapted_log), "adapted")
    if len(M) != 100 or len(A) != 100:
        print(f"[diag] expected 100 each, got M={len(M)} A={len(A)}", flush=True)
        return 1

    for rows in (M, A):
        for r in rows:
            r["task_type"] = id_to_type.get(r["id"], "unknown")

    def group(rows, start=36):
        g = defaultdict(list)
        for r in rows:
            if r["i"] >= start:
                g[r["task_type"]].append(r)
        return g

    Gm, Ga = group(M), group(A)
    types = sorted(set(Gm) | set(Ga), key=lambda t: (-len(Gm.get(t, [])), t))

    print(
        f"{'task_type':28} {'n':>3} {'minis':>7} {'adapt':>7} "
        f"{'gap':>7} {'M_miss':>7}",
        flush=True,
    )
    print("-" * 70, flush=True)
    by_task = []
    tot_m = tot_a = 0.0
    n_all = 0
    for t in types:
        rm, ra = Gm.get(t, []), Ga.get(t, [])
        n = max(len(rm), len(ra))
        mm = sum(x["score"] for x in rm) / len(rm) if rm else float("nan")
        aa = sum(x["score"] for x in ra) / len(ra) if ra else float("nan")
        gap = aa - mm
        miss = sum(1.0 - x["score"] for x in rm)
        print(
            f"{t:28} {n:3d} {mm:7.3f} {aa:7.3f} {gap:+7.3f} {miss:7.2f}",
            flush=True,
        )
        tot_m += sum(x["score"] for x in rm)
        tot_a += sum(x["score"] for x in ra)
        n_all += len(rm)
        by_task.append(
            {
                "task_type": t,
                "n": n,
                "ministral_mean": round(mm, 4),
                "adapted_mean": round(aa, 4),
                "gap_adapt_minus_minis": round(gap, 4),
                "ministral_miss_sum": round(miss, 4),
            }
        )
    print("-" * 70, flush=True)
    print(
        f"probes 36-100 means: Ministral={tot_m / n_all:.4f} "
        f"adapted={tot_a / n_all:.4f} n={n_all}",
        flush=True,
    )

    hm = Counter(round(x["score"], 2) for x in M if x["i"] >= 36)
    ha = Counter(round(x["score"], 2) for x in A if x["i"] >= 36)
    print("Ministral score hist 36-100:", dict(sorted(hm.items())), flush=True)
    print("Adapted   score hist 36-100:", dict(sorted(ha.items())), flush=True)

    print("\nGap contribution (sum adapt - sum minis) by type:", flush=True)
    contrib = []
    for t in types:
        rm, ra = Gm.get(t, []), Ga.get(t, [])
        c = sum(x["score"] for x in ra) - sum(x["score"] for x in rm)
        contrib.append((c, t, len(rm)))
    for c, t, n in sorted(contrib, reverse=True):
        print(f"  {c:+6.2f}  n={n:2d}  {t}", flush=True)

    sier = [x for x in M if x["i"] >= 36 and x["task_type"] == "exp_sierpinski_n_grid"]
    other = [x for x in M if x["i"] >= 36 and x["task_type"] != "exp_sierpinski_n_grid"]
    ms = sum(x["score"] for x in sier) / len(sier) if sier else 0.0
    mo = sum(x["score"] for x in other) / len(other) if other else 0.0
    print(f"\nMinistral sierpinski grid mean: {ms:.3f} n={len(sier)}", flush=True)
    print(f"Ministral non-sierpinski 36-100: {mo:.3f} n={len(other)}", flush=True)

    # collapse shape
    if mo < 0.30 and ms < 0.30:
        collapse = "general"
    elif ms < 0.20 and mo >= 0.35:
        collapse = "narrow_grid"
    else:
        collapse = "mixed_multi_type"

    # score-proxy format/content for Ministral failures 36-100
    proxy = Counter(score_proxy_bucket(x["score"]) for x in M if x["i"] >= 36)
    print("\nMinistral score-proxy buckets 36-100:", dict(proxy), flush=True)

    true_cls = None
    if args.responses:
        resp = {}
        for line in Path(args.responses).read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            o = json.loads(line)
            resp[o["id"]] = o.get("text") or o.get("output") or ""
        true_cls = Counter()
        detail = []
        for r in M:
            if r["i"] < 36:
                continue
            text = resp.get(r["id"], "")
            row = by_id.get(r["id"]) or {}
            bucket = classify_failure(text, row) if text else "missing_response"
            true_cls[bucket] += 1
            if bucket != "pass":
                detail.append(
                    {
                        "id": r["id"],
                        "task_type": r["task_type"],
                        "score": r["score"],
                        "bucket": bucket,
                        "cmd": (_first_command_line(text) or "")[:160],
                    }
                )
        print("True format/content (with responses):", dict(true_cls), flush=True)
    else:
        detail = None
        print(
            "\n[diag] No --responses file. Format vs content needs model outputs.",
            flush=True,
        )
        print(
            "      Score 0.0/0.25 are format-shaped by definition of the scorer.",
            flush=True,
        )
        print(
            "      Score 0.5 needs body text to split format vs content.",
            flush=True,
        )

    out = {
        "probes_range": "36-100",
        "ministral_mean_36_100": round(tot_m / n_all, 4),
        "adapted_mean_36_100": round(tot_a / n_all, 4),
        "by_task_type": by_task,
        "ministral_score_hist_36_100": {str(k): v for k, v in sorted(hm.items())},
        "adapted_score_hist_36_100": {str(k): v for k, v in sorted(ha.items())},
        "ministral_sierpinski_mean": round(ms, 4),
        "ministral_nonsierpinski_mean": round(mo, 4),
        "collapse_shape": collapse,
        "ministral_score_proxy_buckets": dict(proxy),
        "true_format_content": dict(true_cls) if true_cls is not None else None,
        "failure_detail": detail,
        "trim_note": (
            "Do not apply ≤15% grid trim until collapse_shape is known. "
            "If general/mixed, trim is safe for balance. If narrow_grid, "
            "keep grid signal or rewrite conclusion."
        ),
        "no_train_rationale": [
            "VRAM blocker: free=0 after Mistral3 load (vision tower).",
            "Training is expensive; no positive evidence adapted Ministral wins.",
            "Incumbent adapted 7B is stable at 0.4425 n=100.",
            "NOT because unadapted 0.320 < adapted 0.4425 "
            "(base cfv is weak predictor; base 0.010 -> adapted 0.4425).",
        ],
    }
    Path(args.json_out).write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(f"\nwrote {args.json_out} collapse_shape={collapse}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
