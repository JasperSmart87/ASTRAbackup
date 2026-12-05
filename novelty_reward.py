# -*- coding: utf-8 -*-
"""Tickets 11+12: reward novelty, not re-derivation.

A clean re-run of a known result (Sierpinski dim≈1.59, circle Betti {0:1,1:1})
or a near-duplicate RESEARCH used to pay ~0.70 every time — the policy learned
to persevere. This module:

  * fingerprints experiment results and bodies
  * marks re-derivation / stale research for a near-zero reward clamp
  * hard-blocks near-identical experiments (tool + params already measured)

Pure stdlib + re; no LLM. Wired from activate (quality clamp + preflight).
"""
from __future__ import annotations

import hashlib
import os
import re
from typing import Iterable, List, Optional, Sequence, Set, Tuple
from experiment_receipts import checked_report_receipt

# Near-zero: "a result I already possesses earns ~0"
KNOWN_RESULT_REWARD = 0.05
STALE_RESEARCH_REWARD = 0.08

# Signature tokens that dominate my perseveration loop
_CANONICAL_KNOWN = (
    # box-count / fractal dim of classic Sierpinski
    (re.compile(r"box[_\s-]?dim(?:ension)?\s*[=:]\s*1\.5[89]\d*", re.I),
     "sierpinski_box_dim_1.58"),
    (re.compile(r"1\.5899"), "literal_1.5899"),
    (re.compile(r"1\.585\d*"), "literal_1.585"),
    # circle Betti canonical
    (re.compile(
        r"(?:betti|b)\s*[=:]?\s*\{[^}]*(?:0\s*:\s*1)[^}]*(?:1\s*:\s*1)[^}]*\}",
        re.I),
     "circle_betti_0_1_1_1"),
    (re.compile(r"\{0:\s*1,\s*1:\s*1\}"), "dict_betti_0_1_1_1"),
)

_NUM_RE = re.compile(r"-?\d+\.\d{2,}")
_TOOL_IMPORT_RE = re.compile(
    r"from\s+astra_tools\.(\w+)\s+import\s+([A-Za-z0-9_,\s]+)"
    r"|import\s+astra_tools\.(\w+)",
    re.I,
)
_CALL_RE = re.compile(
    r"\b(sierpinski|sierpinski_point_cloud|box_count_dimension|compute_betti|"
    r"dominant_b0|b0_curve|mandelbrot|koch_curve|koch|julia)\s*\(([^)]*)\)",
    re.I,
)
_SIZE_RE = re.compile(r"\b(\d{1,6})\b")  # include order=3..6 single digits


def extract_known_tags(text: str) -> Set[str]:
    """Canonical tags for results I have re-derived forever."""
    s = str(text or "")
    tags: Set[str] = set()
    for pat, tag in _CANONICAL_KNOWN:
        if pat.search(s):
            tags.add(tag)
    for tok in _NUM_RE.findall(s):
        try:
            v = float(tok)
        except ValueError:
            continue
        # Round to 3 dp so 1.5899 and 1.590 collide as the same finding
        tags.add(f"num:{round(v, 3)}")
    return tags


def experiment_body_signature(command: str) -> str:
    """Stable hash of tool + key call shapes in an EXPERIMENT command.

    Same tool calls with the same size args → same signature, even if the
    experiment *name* changes (circle_betti vs circle_betti_2).
    """
    raw = str(command or "")
    body = raw.split("|", 1)[1] if "|" in raw else raw
    body_l = body.lower()
    parts: List[str] = []
    for m in _TOOL_IMPORT_RE.finditer(body):
        if m.group(1):
            mod = m.group(1).strip().lower()
            names = re.sub(r"\s+", "", m.group(2) or "").lower()
            parts.append(f"imp:{mod}:{names}")
        elif m.group(3):
            parts.append(f"imp:{m.group(3).strip().lower()}")
    for m in _CALL_RE.finditer(body):
        fn = m.group(1).lower()
        args = m.group(2) or ""
        sizes = _SIZE_RE.findall(args)
        # keep only the first two size-like numbers (n_points, iterations)
        sizes = sizes[:2]
        # Live 2026-08-02 night: seed=1 vs seed=2 collapsed (seed digits < 2
        # failed _SIZE_RE). Include explicit seed=/order= kwargs in the sig.
        kwargs = re.findall(
            r"\b(seed|order|max_iter|k_max|k_min)\s*=\s*(\d+)",
            args,
            re.I,
        )
        kw = ":".join(f"{k.lower()}{v}" for k, v in kwargs[:4])
        base = f"call:{fn}:{'x'.join(sizes) if sizes else 'default'}"
        parts.append(f"{base}:{kw}" if kw else base)
    if not parts:
        # fall back: content tokens from body
        toks = sorted({t for t in re.findall(r"[a-z_]{4,}", body_l)})[:12]
        parts = toks or ["empty"]
    blob = "|".join(sorted(parts))
    return hashlib.sha1(blob.encode("utf-8", errors="replace")).hexdigest()[:16]


def history_known_tags(history: Sequence[str], limit: int = 80) -> Set[str]:
    tags: Set[str] = set()
    for item in list(history or [])[-limit:]:
        tags |= extract_known_tags(str(item))
    return tags


def history_experiment_signatures(history: Sequence[str], limit: int = 80) -> Set[str]:
    sigs: Set[str] = set()
    for item in list(history or [])[-limit:]:
        if not isinstance(item, dict):
            continue
        command = item.get("command")
        if not isinstance(command, str) or not command.lstrip().upper().startswith("EXPERIMENT:"):
            continue
        if checked_report_receipt(item, command) is not None:
            sigs.add(experiment_body_signature(command))
    return sigs


def is_known_result(result: str, history: Sequence[str] = ()) -> bool:
    """True if this result only restates numbers/tags already in history.

    First discovery of a number pays; the second identical discovery does not.

    ADVICE_FOR_GROK_RUN17 §2.3: a multi-value convergence *series* (3+ distinct
    floats) is not treated as a known single endpoint — it answers rate of
    convergence, not "what is dim(Sierpinski)".
    """
    res = str(result or "")
    nums = _NUM_RE.findall(res)
    if len(nums) >= 3:
        try:
            vals = sorted({round(float(x), 4) for x in nums})
        except ValueError:
            vals = []
        if len(vals) >= 3:
            return False
    new_tags = extract_known_tags(res)
    if not new_tags:
        return False
    prior = history_known_tags(history)
    if not prior:
        return False
    # all informative tags already possessed
    return new_tags.issubset(prior)


def is_stale_research(command: str, history: Sequence[str],
                      limit: int = 20, max_novel_frac: float = 0.25) -> bool:
    """True when RESEARCH/SEARCH reuses nearly all recent web query tokens.

    Query-wording check only — easy to evade by rephrasing. Prefer
    research_result_is_stale() for the real knowledge-novelty gate (FIX B).
    """
    raw = str(command or "")
    verb = raw.split(":", 1)[0].strip().upper()
    if verb not in ("RESEARCH", "SEARCH"):
        return False
    payload = raw.split(":", 1)[1] if ":" in raw else ""
    current = {t for t in re.findall(r"[a-z]{4,}", payload.lower())}
    if len(current) < 3:
        return False
    prior_tokens: Set[str] = set()
    n_prior = 0
    for item in list(history or [])[-limit:]:
        m = re.search(r"(?:RESEARCH|SEARCH)\s*:\s*(.+?)(?:\s+->|$)",
                      str(item), re.I | re.DOTALL)
        if not m:
            continue
        n_prior += 1
        prior_tokens |= {t for t in re.findall(r"[a-z]{4,}", m.group(1).lower())}
    if n_prior < 2:
        return False
    novel = current - prior_tokens
    return len(novel) <= max(0, int(len(current) * max_novel_frac))


_RESEARCH_STOP = frozenset({
    "that", "this", "with", "from", "have", "been", "were", "will", "into",
    "using", "about", "which", "their", "there", "these", "those", "would",
    "could", "should", "search", "research", "results", "result", "snippet",
    "snippets", "found", "success", "paper", "papers", "study", "studies",
    "method", "methods", "using", "based", "also", "more", "than", "when",
})


def research_result_is_stale(result: str, history: Sequence[str],
                             limit: int = 40) -> bool:
    """FIX B: SEARCH/RESEARCH pays only when the *returned insight* is new.

    Symmetric with EXPERIMENT's is_known_result — rewording the query must not
    launder a zero-information search into a 0.70 reward.
    """
    res = str(result or "")
    up = res.upper()
    if not res.strip():
        return True
    if "NO RELEVANT" in up or "NO RESULTS" in up or "NO USABLE" in up:
        return True
    tags = extract_known_tags(res)
    words = {
        t for t in re.findall(r"[a-z]{4,}", res.lower())
        if t not in _RESEARCH_STOP
    }
    if not tags and len(words) < 3:
        # empty-ish success body
        return True
    prior_tags = history_known_tags(history, limit=limit)
    prior_words: Set[str] = set()
    for item in list(history or [])[-limit:]:
        s = str(item)
        if not re.search(r"(?:RESEARCH|SEARCH)\s*:", s, re.I):
            continue
        # prefer result side after ->
        body = s.split("->", 1)[1] if "->" in s else s
        prior_tags |= extract_known_tags(body)
        prior_words |= {
            t for t in re.findall(r"[a-z]{4,}", body.lower())
            if t not in _RESEARCH_STOP
        }
    # any new canonical tag ⇒ novel
    if tags and not tags.issubset(prior_tags):
        return False
    if tags and tags.issubset(prior_tags) and tags:
        return True
    # content-token novelty
    if not words:
        return True
    if not prior_words:
        return False  # first research of the run can pay
    novel_frac = len(words - prior_words) / float(max(1, len(words)))
    return novel_frac <= 0.20


def experiment_command_is_novel(command: str, history: Sequence[str] = (),
                                ran_keys: Iterable[str] = ()) -> bool:
    """True when EXPERIMENT tool+params have not already succeeded (FIX C)."""
    raw = str(command or "")
    if not raw.upper().lstrip().startswith("EXPERIMENT"):
        return True
    if should_block_experiment(raw, history, ran_keys) is not None:
        return False
    sig = experiment_body_signature(raw)
    if sig in history_experiment_signatures(history):
        return False
    return True


def should_block_experiment(
    command: str,
    history: Sequence[str],
    ran_keys: Iterable[str] = (),
    prior_names: Optional[dict] = None,
    measured: Optional[dict] = None,
) -> Optional[str]:
    """Hard preflight: near-identical successful experiment already done.

    Returns a human refusal string, or None to allow.

    ADVICE_FOR_GROK_RUN20: ran_keys / signatures are project-independent
    (survive rotation). prior_names maps sig → first experiment name so a
    rename cannot launder a re-measure.
    """
    raw = str(command or "")
    if not raw.upper().lstrip().startswith("EXPERIMENT"):
        return None
    if os.environ.get("ASTRA_NOVELTY_INFORMATION_GAIN", "0").strip() == "1" and isinstance(measured, dict):
        import learning_progress as _lp
        _prior = list(measured.get("prior") or [])
        _value = measured.get("value")
        if _value is not None and not _lp.outcome_novel(_prior, float(_value)):
            _fact = _lp.information_gain_fact(_prior, float(_value))
            if os.environ.get("ASTRA_NOVELTY_IG_BLOCK", "0").strip() == "1":
                return _fact
            return None
    sig = experiment_body_signature(raw)
    prior = history_experiment_signatures(history)
    # Historical bare fingerprints support repetition policy only, never a
    # statement that measured output was verified.
    policy_prior = {str(k) for k in (ran_keys or []) if len(str(k)) == 16}
    if sig in policy_prior and sig not in prior:
        return (f"[REPEAT POLICY] this command repeats a stored tool/parameter "
                f"fingerprint ({sig}). Change a parameter or review its saved artifact. "
                f"The fingerprint alone does not verify a measurement.")
    if sig in prior:
        _prior_name = ""
        try:
            if isinstance(prior_names, dict):
                _prior_name = str(prior_names.get(sig) or "").strip()
        except Exception:
            _prior_name = ""
        if _prior_name:
            return (
                f"[ALREADY MEASURED] this is the same tool and params as "
                f"`{_prior_name}`, which already ran (sig={sig}). "
                f"Renaming does not make it a new measurement. "
                f"Vary a REAL parameter (point count, generator, shape) "
                f"or move on: RECORD the prior number, HYPOTHESIZE a new "
                f"claim, or EXPERIMENT on a different system."
            )
        return (
            f"[ALREADY MEASURED] this experiment's tool/params signature "
            f"({sig}) already produced a successful result. "
            f"Re-running it earns nothing new. Vary a REAL parameter "
            f"(point count, shape, noise, dimension) or move on: "
            f"RECORD the prior number, HYPOTHESIZE a new claim, or "
            f"EXPERIMENT on a different system."
        )
    return None


def reward_clamp_for(command: str, result: str,
                     history: Sequence[str] = ()) -> Optional[Tuple[str, float]]:
    """Return (reason, max_reward) if this cycle should be near-zero paid.

    ADVICE_FOR_GROK_RUN17: grade the *executed* command (caller must pass it).
    RECORD is never known_result — attaching evidence is not re-derivation.
    Only EXPERIMENT / RESEARCH / SEARCH are novelty-clamped.
    """
    verb = str(command or "").split(":", 1)[0].strip().upper()
    res = str(result or "")
    up = res.upper()

    # ADVICE_FOR_GROK_RUN17 §2.2: evidence attachment is never a novelty zero.
    if verb == "RECORD":
        return None

    # Hard blocks already carry [ALREADY…] — only meaningful for EXPERIMENT
    if verb == "EXPERIMENT" and (
        up.lstrip().startswith("[ALREADY MEASURED]")
        or up.lstrip().startswith("[ALREADY RAN]")
    ):
        return ("already_measured", KNOWN_RESULT_REWARD)

    # Explicit allow-list (run17 §2.2) — do not clamp PATCH/HYPOTHESIZE/etc.
    if verb not in ("EXPERIMENT", "RESEARCH", "SEARCH"):
        return None

    if verb == "EXPERIMENT" and up.lstrip().startswith("[REPEAT POLICY]"):
        return ("repeat_policy", KNOWN_RESULT_REWARD)

    receipt = checked_report_receipt(result, command) if verb == "EXPERIMENT" else None
    if receipt is not None:
        prior_receipts = [checked_report_receipt(item, item.get("command"))
                          for item in history if isinstance(item, dict) and isinstance(item.get("command"), str)]
        if receipt["measurements"] and any(
                old and old["source"]["sha256"] == receipt["source"]["sha256"]
                and old["measurements"] == receipt["measurements"]
                for old in prior_receipts):
            return ("known_result", KNOWN_RESULT_REWARD)
        # also: body signature already in history (succeeded earlier, re-ran)
        sig = experiment_body_signature(command)
        if sig in history_experiment_signatures(history):
            return ("repeat_experiment_signature", KNOWN_RESULT_REWARD)

    if verb in ("RESEARCH", "SEARCH") and re.match(r"^SUCCESS(?:\b|[.:])", res.lstrip(), re.I):
        # FIX B: result novelty first (rephrase-proof), query wording second
        if research_result_is_stale(res, history):
            return ("stale_research_result", STALE_RESEARCH_REWARD)
        if is_stale_research(command, history):
            return ("stale_research_query", STALE_RESEARCH_REWARD)

    return None


def decay_efficacy_arms(arms: dict, *,
                        targets: Sequence[str] = ("EXPLORE", "BREAK_LOOP",
                                                    "PUSH_FORWARD"),
                        factor: float = 0.35,
                        prior: Tuple[float, float] = (1.0, 1.0)) -> int:
    """Pull saturated intervention arms toward the prior. Returns #arms touched."""
    n = 0
    pa, pb = prior
    for _ctx, table in list((arms or {}).items()):
        if not isinstance(table, dict):
            continue
        for arm in targets:
            pair = table.get(arm)
            if not isinstance(pair, (list, tuple)) or len(pair) < 2:
                continue
            a, b = float(pair[0]), float(pair[1])
            if a + b < 6.0:
                continue
            table[arm] = [
                pa + (a - pa) * factor,
                pb + (b - pb) * factor,
            ]
            n += 1
    return n


def soft_reset_critic_verbs(cells: dict, *,
                            verbs: Sequence[str] = ("RESEARCH", "SEARCH"),
                            target_mean: float = 0.32) -> int:
    """Pull critic verb means toward a modest target so RESEARCH stops dominating."""
    n = 0
    for _ctx, table in list((cells or {}).items()):
        if not isinstance(table, dict):
            continue
        for verb in verbs:
            cell = table.get(verb)
            if not isinstance(cell, dict):
                continue
            old = float(cell.get("mean", target_mean))
            cell["mean"] = 0.4 * old + 0.6 * target_mean
            # shrink confidence (m2 / n) by reducing n slightly
            cell["n"] = max(1, int(float(cell.get("n", 1)) * 0.5))
            cell["m2"] = float(cell.get("m2", 0.0)) * 0.5
            n += 1
    return n


__all__ = [
    "KNOWN_RESULT_REWARD",
    "STALE_RESEARCH_REWARD",
    "extract_known_tags",
    "experiment_body_signature",
    "is_known_result",
    "is_stale_research",
    "research_result_is_stale",
    "experiment_command_is_novel",
    "should_block_experiment",
    "reward_clamp_for",
    "decay_efficacy_arms",
    "soft_reset_critic_verbs",
]
