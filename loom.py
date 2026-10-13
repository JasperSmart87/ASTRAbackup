"""
loom.py — The Loom: episodic -> semantic memory consolidation.  ★ NEW COGNITIVE ORGAN ★

The v3 Vessel already does half of sleep: consolidate() decays salience and lets faded
ephemeral memories go. But forgetting is only the janitorial half of consolidation. The
half that makes a mind is ABSTRACTION — replaying the day's specifics and extracting the
general lesson that outlives them. The hippocampus replays episodes; the neocortex keeps
the gist. The Loom is Astra's neocortical pass.

What it does, once per deep-sleep cycle:
  1. PULL the ephemeral episodes (INSIGHT / INCONCLUSIVE) the Vessel is holding.
  2. CLUSTER them by similarity — deterministically, with token-Jaccard, so it needs no
     embedding model and is fully testable. Surprising (high-salience) episodes anchor
     clusters first, mirroring salience-prioritised replay.
  3. For each cluster above a minimum size, ask the LLM to DISTIL one "concept node": a
     compact, general statement that subsumes the episodes ("three tracebacks about
     matplotlib back-ends -> CONCEPT: this sandbox is headless; never call plt.show()").
  4. STORE the concept with high salience and status CONCEPT, recording provenance (the
     episode ids it summarises). The raw episodes keep their decaying salience and are
     pruned later by the Vessel's normal pass — the gist persists, the specifics fade.

The result is a concept layer growing above the flat vector store: fewer, denser, more
general memories that the Architect and the conversational Brain can lean on. Over weeks,
Astra stops re-deriving the same realisations because they have crystallised into concepts.

Dependencies are injected (a vessel-like object and a query_lm callable), so the whole
organ is unit-testable against a fake in-memory vessel and a stub model — see test_loom.py.
"""

from __future__ import annotations

import os
import math
import re
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional


try:
    from log import get_logger  # type: ignore

    log = get_logger("LOOM")
except Exception:  # noqa: BLE001
    import logging

    logging.basicConfig(level=logging.INFO, format="[%(name)s] %(message)s")
    log = logging.getLogger("LOOM")
    if not hasattr(log, "warn"):
        log.warn = log.warning  # type: ignore[attr-defined]


_TOKEN_RE = re.compile(r"\w+")
_STOP = {
    # articles / determiners
    "the", "a", "an",
    # conjunctions / prepositions
    "and", "or", "of", "to", "in", "on", "is", "it", "i", "my", "me",
    "this", "that", "with", "for", "as", "by", "be", "was", "are", "at", "from", "but",
    "when", "then", "than", "into", "onto", "upon", "about", "above", "below",
    "after", "before", "while", "where", "which", "there", "their", "they",
    "have", "been", "were", "will", "would", "could", "should", "must",
    "also", "just", "even", "only", "still", "again", "already", "always",
    "never", "not", "yet", "both", "each", "every", "such", "same", "like",
    "more", "most", "very", "much", "many", "some", "any", "all", "other",
    "over", "under", "here", "how", "its", "our", "your", "what", "your",
    # transition / stance words that recur in lesson prose but signal nothing
    "instead", "however", "therefore", "because", "although", "unless",
    "since", "through", "between", "without", "against", "during",
    "within", "across", "toward", "towards", "whether", "though",
    # generic domain filler — meaningful in isolation but noisy as *theme* signals
    "using", "used", "make", "made", "need", "needs", "ensure", "avoid",
    "check", "keep", "call", "calls", "take", "give", "work", "write",
    "read", "run", "runs", "code", "file", "data", "test", "output",
    "error", "result", "value", "function", "return", "always", "never",
    # research-cycle process words — appear in almost every lesson, zero signal
    "fails", "failed", "fail", "failing", "works", "working", "worked",
    "attempting", "attempt", "attempts", "tried", "tries", "trying",
    "experiment", "experiments", "experimental", "script", "scripts",
    "approach", "approaches", "method", "methods", "step", "steps",
    "process", "current", "previous", "expected", "actual", "correct",
    "incorrect", "properly", "correctly", "directly", "simply", "usually",
    "often", "sometimes", "generally", "specific", "multiple", "single",
    "first", "second", "third", "next", "last", "final", "initially",
    "following", "required", "requires", "necessary", "important", "note",
    # generic Python/coding filler
    "import", "module", "library", "package", "class", "object", "instance",
    "parameter", "argument", "variable", "string", "integer", "boolean",
    "line", "path", "name", "type", "None", "true", "false", "print",
    "format", "parse", "validate", "handle", "define", "create", "implement",
    # style / transition words that recur in lesson prose but carry no code signal
    "immediately", "prioritize", "execution", "repeatedly", "persistent",
    "stop", "running", "identify", "failure", "failures", "simpler", "prevent",
    "domains", "operational", "debugging", "halt", "pivot", "fix", "fixes",
    "errors", "system",
}


def overlap_tokens(text: str, stop, prefix: str = "") -> set:
    """Lower-cased word tokens longer than two letters, minus `stop`, after
    dropping a leading `prefix`. Shared with curator.py (2026-10-12)."""
    return {t for t in _TOKEN_RE.findall((text or "").removeprefix(prefix).lower())
            if t not in stop and len(t) > 2}


def _tokens(text: str) -> set:
    return overlap_tokens(text, _STOP)


def _jaccard(a: set, b: set) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


@dataclass(frozen=True)
class LoomConfig:
    """Add to AstraConfig as `loom: LoomConfig` if I want it config-driven."""
    cluster_threshold: float = 0.18     # min Jaccard to join a cluster (tuned for short notes)
    min_cluster_size: int = 2           # a concept needs at least this many episodes
    max_concepts_per_pass: int = 3      # don't flood the store in one sleep
    pull_limit: int = 60                # how many ephemeral episodes to consider
    concept_salience: float = 2.5       # concepts are born vivid (Vessel cap is ~3.0)
    concept_status: str = "CONCEPT"     # protected-ish; survives ephemeral eviction


@dataclass
class Concept:
    statement: str
    episode_ids: List[str]
    size: int


# ---------------------------------------------------------------- signal ledger
# Loom signals used to be write-only: born into the vessel, never queried
# by source, deduped only in-memory (restarts re-stored duplicates), then
# decayed and evicted by consolidation -- the full lifecycle of dying as a
# signal (mapped live 2026-08-12). The ledger is the durable, KEYED memory
# of what has fired and how often; recurrence across days stops being a
# log line and becomes a proposal for Jasper's review in
# tools/whitelist_requests.txt -- the file the dashboard already renders.
_SIGNAL_LEDGER = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                              "loom_signals.json")


def _ledger_note(key, text):
    """Count a firing. Returns the ledger entry. Never raises."""
    import json as _json
    import time as _time
    try:
        try:
            with open(_SIGNAL_LEDGER, "r", encoding="utf-8") as fh:
                led = _json.load(fh)
            if not isinstance(led, dict):
                led = {}
        except (OSError, ValueError):
            led = {}
        now = _time.time()
        today = _time.strftime("%Y-%m-%d")
        e = led.get(key)
        if not isinstance(e, dict):
            e = {"first_seen": round(now, 3), "count": 0, "dates": []}
        e["count"] = int(e.get("count") or 0) + 1
        e["last_seen"] = round(now, 3)
        dates = list(e.get("dates") or [])
        if today not in dates:
            dates.append(today)
        e["dates"] = dates[-14:]
        e["text"] = str(text or "")[:400]
        led[key] = e
        tmp = _SIGNAL_LEDGER + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            _json.dump(led, fh, indent=2, ensure_ascii=False)
        os.replace(tmp, _SIGNAL_LEDGER)
        return e
    except Exception as _le:  # noqa: BLE001
        log.debug(f"[LOOM] signal ledger note failed: {_le}")
        return {"count": 1, "dates": ["?"]}


def _ledger_escalate(key, e, kind):
    """A signal that recurred across days becomes a review proposal.

    Appends to tools/whitelist_requests.txt (rendered on the dashboard as
    whitelist_proposals) in the established approve/dismiss idiom. One
    escalation per key, ever. Approval is Jasper adding a target to
    tools/approved_whitelist.json -- the aggregator and SI queue take it
    from there through the normal gates. Never raises."""
    import json as _json
    import time as _time
    try:
        if not isinstance(e, dict) or e.get("proposed_at"):
            return
        if int(e.get("count") or 0) < 3 or len(e.get("dates") or []) < 2:
            return
        req = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                           "tools", "whitelist_requests.txt")
        _dates = list(e.get("dates") or ["?"])
        block = (
            "RECURRING GAP (" + str(kind) + ", escalated by Loom "
            + _time.strftime("%Y-%m-%d %H:%M") + "):\n"
            "  fired " + str(e.get("count")) + "x across "
            + str(len(_dates)) + " day(s) (" + _dates[0] + " .. "
            + _dates[-1] + ").\n"
            "  " + str(e.get("text") or "")[:360] + "\n"
            "  To approve a code fix: add the chosen target to "
            "tools/approved_whitelist.json (or seed "
            "tools/self_improve_queue.json with an approved task).\n"
            "  To dismiss: delete this entry.\n"
            "---\n"
        )
        with open(req, "a", encoding="utf-8") as fh:
            fh.write(block)
        e["proposed_at"] = round(_time.time(), 3)
        try:
            with open(_SIGNAL_LEDGER, "r", encoding="utf-8") as fh:
                led = _json.load(fh)
            if isinstance(led, dict):
                led[key] = e
                tmp = _SIGNAL_LEDGER + ".tmp"
                with open(tmp, "w", encoding="utf-8") as fh:
                    _json.dump(led, fh, indent=2, ensure_ascii=False)
                os.replace(tmp, _SIGNAL_LEDGER)
        except (OSError, ValueError):
            pass
        log.info("[LOOM] recurring " + str(kind) + " escalated to Jasper's "
                 "review (" + str(e.get("count")) + "x/"
                 + str(len(_dates)) + "d): " + str(key)[:70])
    except Exception as _ee:  # noqa: BLE001
        log.debug(f"[LOOM] escalation failed: {_ee}")


class Loom:
    def __init__(self, vessel: Any, query_lm: Callable[..., str], cfg: Optional[LoomConfig] = None,
                 lessons_path: str = "lessons_learned.txt"):
        self.vessel = vessel
        self.query_lm = query_lm
        self.cfg = cfg or LoomConfig()
        self.lessons_path = lessons_path
        self._last_theme_sig: str = ""  # dedup: skip storing identical signals

    # ── public entry point, called from the dream consolidation pass ───────────────
    def weave(self) -> List[Concept]:
        """
        Run one consolidation pass. Returns the concepts created (possibly empty).
        Never raises — a failed weave must not break the dream cycle.
        """
        try:
            episodes = self._pull_episodes()
            if len(episodes) < self.cfg.min_cluster_size:
                log.debug("Loom: too few episodes to weave.")
                return []
            clusters = self._cluster(episodes)
            concepts: List[Concept] = []
            for cluster in clusters:
                if len(cluster) < self.cfg.min_cluster_size:
                    continue
                if len(concepts) >= self.cfg.max_concepts_per_pass:
                    break
                concept = self._distil(cluster)
                if concept and self._store(concept):
                    concepts.append(concept)
            if concepts:
                log.info(f"Loom wove {len(concepts)} concept(s) from {len(episodes)} episodes.")
            # ── second pass: lesson-theme scan → SELF_IMPROVE proposals ──────────
            self._scan_lessons_for_self_improve()
            self._scan_for_test_gaps()
            self._scan_for_eval_ownership()
            return concepts
        except Exception as e:  # noqa: BLE001
            log.warn(f"Loom weave failed (skipped): {e}")
            return []

    # ── 1. pull ────────────────────────────────────────────────────────────────────
    def _pull_episodes(self) -> List[Dict[str, Any]]:
        """Collect ephemeral episodes with their ids, text and salience."""
        out: List[Dict[str, Any]] = []
        for status in ("INSIGHT", "INCONCLUSIVE"):
            res = self.vessel.get_by_status(status, limit=self.cfg.pull_limit)
            ids = (res or {}).get("ids") or []
            docs = (res or {}).get("documents") or []
            metas = (res or {}).get("metadatas") or []
            for i, mem_id in enumerate(ids):
                meta = metas[i] if i < len(metas) and metas[i] else {}
                # Don't re-consolidate things that are already concepts.
                if meta.get("status") == self.cfg.concept_status or meta.get("concept"):
                    continue
                out.append({
                    "id": mem_id,
                    "text": docs[i] if i < len(docs) else "",
                    "salience": float(meta.get("salience", 1.0)),
                    "tokens": _tokens(docs[i] if i < len(docs) else ""),
                })
        # Salience-prioritised replay: the most vivid episodes anchor clusters first.
        out.sort(key=lambda e: e["salience"], reverse=True)
        return out

    # ── 2. cluster (deterministic, greedy, embedding-free) ─────────────────────────
    def _cluster(self, episodes: List[Dict[str, Any]]) -> List[List[Dict[str, Any]]]:
        clusters: List[List[Dict[str, Any]]] = []
        cluster_tokens: List[set] = []
        for ep in episodes:
            placed = False
            best_i, best_sim = -1, 0.0
            for i, ctoks in enumerate(cluster_tokens):
                sim = _jaccard(ep["tokens"], ctoks)
                if sim > best_sim:
                    best_i, best_sim = i, sim
            if best_i >= 0 and best_sim >= self.cfg.cluster_threshold:
                clusters[best_i].append(ep)
                cluster_tokens[best_i] = cluster_tokens[best_i] | ep["tokens"]
                placed = True
            if not placed:
                clusters.append([ep])
                cluster_tokens.append(set(ep["tokens"]))
        return clusters

    # ── 3. distil one concept from a cluster ───────────────────────────────────────
    def _distil(self, cluster: List[Dict[str, Any]]) -> Optional[Concept]:
        bullet = "\n".join(f"- {e['text'][:200]}" for e in cluster[:8])
        prompt = (
            "These are several related memories from an autonomous AI's experience:\n\n"
            f"{bullet}\n\n"
            "Distil them into ONE general, reusable concept — the lasting lesson or pattern "
            "they share, stated so it applies beyond these specific episodes. One or two "
            "sentences. Output ONLY the concept statement, no preamble."
        )
        try:
            statement = self.query_lm(
                prompt,
                system="I consolidate specific experiences into one durable, general concept.",
                temp=0.3,
            )
        except Exception as e:  # noqa: BLE001
            log.warn(f"concept distillation failed: {e}")
            return None
        statement = (statement or "").strip().strip("\"'")
        if len(statement) < 8:
            return None
        return Concept(statement=statement, episode_ids=[e["id"] for e in cluster], size=len(cluster))

    # ── lesson-theme scanner → SELF_IMPROVE signal ────────────────────────────────
    def _scan_lessons_for_self_improve(self) -> None:
        """
        Read lessons_learned.txt, count keyword frequencies, and — if any theme word
        appears in ≥5 distinct lessons — store a SELF_IMPROVE_SIGNAL concept in the
        Vessel so ASTRA sees it at the top of my next cycle's memory recall.

        This is the Loom's second-pass job: not just abstraction of episodes but active
        recognition of *code-level* patterns that have crystallised into recurring lessons.
        Never raises — a scan failure must not disturb the weave result.
        """
        import os as _os
        try:
            if not _os.path.exists(self.lessons_path):
                return
            with open(self.lessons_path, "r", encoding="utf-8", errors="replace") as _f:
                lessons = [_l.strip() for _l in _f if _l.strip()]
            if len(lessons) < 5:
                return

            # Count how many distinct lessons each keyword appears in.
            word_counts: Dict[str, int] = {}
            for lesson in lessons:
                for word in _tokens(lesson):
                    word_counts[word] = word_counts.get(word, 0) + 1

            # Themes that recur across ≥5 lessons are signal, not noise.
            THEME_THRESHOLD = 5
            hot = sorted(
                [(cnt, w) for w, cnt in word_counts.items() if cnt >= THEME_THRESHOLD],
                reverse=True,
            )[:3]
            if not hot:
                return

            theme_words = ", ".join(f"'{w}' ({c}x)" for c, w in hot)
            signal = (
                f"SELF_IMPROVE_SIGNAL [Loom theme scan]: The keyword(s) {theme_words} "
                f"recur across {len(lessons)} enshrined lessons — this is the signature of "
                f"a repeating code-level failure that lessons alone cannot fix. "
                f"Recommended next move: "
                f"SELF_IMPROVE: <whitelisted_file> | <precise description of the recurring bug "
                f"associated with these themes>  "
                f"then PATCH the identified function, "
                f"then SELF_IMPROVE: --post to validate and commit. "
                f"Whitelisted targets: astra_v4/arbiter.py, continuity.py, "
                f"dream_exec.py, honesty.py, affect.py."
            )
            # Deduplicate DURABLY. The old check was in-memory and previous-
            # value-only: restarts forgot it and re-stored the same signal
            # as a fresh vessel row, and alternating themes (A,B,A,B)
            # re-stored every pass. The ledger counts every firing across
            # restarts, and recurrence across days becomes a proposal for
            # Jasper's review instead of dying as a log line.
            _led = _ledger_note("theme:" + theme_words, signal)
            _ledger_escalate("theme:" + theme_words, _led, "failure theme")
            if int(_led.get("count") or 0) > 1:
                log.debug(f"Loom theme scan: themes already counted "
                          f"({_led.get('count')}x) -- ledger bumped, no re-store.")
                return
            # Phase 3 (Run 46): same anti-superstition gate as coping -- a
            # SELF_IMPROVE signal distilled during a run of perfectly-expected
            # cycles is theme-mining noise, not evidence. Only surprise
            # (|advantage| >= threshold) earns a stored signal.
            _prov = getattr(self, "advantage_provider", None)
            if _prov is not None:
                try:
                    _adv = _prov()
                except Exception as _ape:  # noqa: BLE001
                    _adv = None
                    log.warn(f"[LOOM] advantage provider raised ({_ape}) -- "
                             "signal gate inert this consolidation.")
                try:
                    _thr = float(os.environ.get("ASTRA_LESSON_ADV_MIN", "0.15"))
                except ValueError:
                    _thr = 0.15
                if _adv is not None and abs(float(_adv)) < _thr:
                    log.info(f"[LOOM] theme signal GATED: |advantage|="
                             f"{abs(float(_adv)):.2f} < {_thr:.2f} -- expected "
                             "cycles teach nothing (Phase 3).")
                    return
            try:
                from continuity import any_si_abandon_active as _asa
                _root = os.path.dirname(os.path.abspath(self.lessons_path)) if self.lessons_path else ""
                if _asa(root=_root) or _asa(workspace=_root):
                    log.info(
                        f"Loom theme scan: hot themes {theme_words} — "
                        f"SUPPRESSED (SI abandon cooldown active)."
                    )
                    return
            except Exception as _cool_e:  # noqa: BLE001
                log.debug(f"Loom SI cooldown gate skipped: {_cool_e}")
            self._last_theme_sig = theme_words
            log.info(f"Loom theme scan: hot themes {theme_words} — storing SELF_IMPROVE signal.")
            try:
                self.vessel.add_memory(
                    signal,
                    source="Loom-ThemeScan",
                    status="INSIGHT",
                    salience=self.cfg.concept_salience,
                    concept=False,
                )
            except Exception as _store_e:  # noqa: BLE001
                log.warn(f"Loom theme scan: could not store signal: {_store_e}")
        except Exception as _e:  # noqa: BLE001
            log.warn(f"Loom theme scan failed (non-fatal): {_e}")


    def _scan_for_test_gaps(self) -> None:
        """
        Compare recurring failure signatures against existing test coverage.

        Sources:
          • introspection_log.jsonl  — per-cycle prediction failures
          • tools/pattern_aggregator — top exception classes from journal
          • SUITE + self_eval_astra_ext.json — what is already tested

        When a recurring failure pattern has no corresponding test, store a
        SELF_IMPROVE_SIGNAL that suggests a FORGE action to create a stub.
        Never raises — gap detection is best-effort.
        """
        import os as _os, json as _json, re as _re
        from pathlib import Path as _Path
        try:
            root = _Path(self.lessons_path).parent

            # ── 1. Gather known test file names ──────────────────────────────
            tested: set = set()
            # Baseline suite (static)
            try:
                import sys as _sys
                _tools = str(root / "tools")
                if _tools not in _sys.path:
                    _sys.path.insert(0, _tools)
                import self_eval as _se
                for files in _se.SUITE.values():
                    tested.update(f.lower() for f in files)
                # ASTRA extensions
                for files in _se._load_astra_extensions().values():
                    tested.update(f.lower() for f in files)
            except Exception:  # noqa: BLE001
                pass

            # ── 2. Collect failure patterns ───────────────────────────────────
            gaps: list = []  # list of (pattern_name, description, suggested_file)

            # 2a. Exception classes from cognitive_journal
            journal = root / "astra_workspace" / "cognitive_journal.txt"
            exc_counts: dict = {}
            if journal.exists():
                text = journal.read_text(encoding="utf-8", errors="replace")[-80_000:]
                for m in _re.finditer(r"\b([A-Z][a-zA-Z]+(?:Error|Exception))\b", text):
                    exc_name = m.group(1)
                    exc_counts[exc_name] = exc_counts.get(exc_name, 0) + 1
            # Only flag exceptions appearing 3+ times
            hot_exceptions = [e for e, c in sorted(exc_counts.items(),
                              key=lambda x: -x[1]) if c >= 3][:5]
            for exc in hot_exceptions:
                stub = f"test_{exc.lower()}_handling.py"
                if stub not in tested:
                    gaps.append((
                        exc,
                        f"{exc} appears {exc_counts[exc]}x in the journal with no regression test.",
                        stub,
                    ))

            # 2b. Verb prediction failures from introspection_log
            intro_path = root / "introspection_log.jsonl"
            verb_misses: dict = {}
            if intro_path.exists():
                try:
                    lines = intro_path.read_text(encoding="utf-8").strip().splitlines()[-100:]
                    for line in lines:
                        entry = _json.loads(line)
                        pred = entry.get("predicted_verb", "")
                        actual = entry.get("actual_verb", "")
                        if pred and actual and pred != actual:
                            key = f"{pred}→{actual}"
                            verb_misses[key] = verb_misses.get(key, 0) + 1
                except Exception:  # noqa: BLE001
                    pass
            for mismatch, count in sorted(verb_misses.items(), key=lambda x: -x[1])[:3]:
                if count >= 3:
                    stub = f"test_verb_prediction_{mismatch.replace('→','_to_').lower()}.py"
                    if stub not in tested:
                        gaps.append((
                            f"verb_mismatch:{mismatch}",
                            f"Verb prediction {mismatch} repeated {count}x without a regression test.",
                            stub,
                        ))

            if not gaps:
                log.debug("Loom test-gap scan: no uncovered failure patterns found.")
                return

            # ── 3. Emit SELF_IMPROVE_SIGNAL for each gap ──────────────────────
            for pattern_name, description, suggested_file in gaps[:3]:
                signal = (
                    f"TEST_GAP_SIGNAL [Loom gap-scan]: {description} "
                    f"Suggested action: "
                    f"FORGE: astra_workspace/{suggested_file} | "
                    f"Write a pytest test that reproduces and catches this failure. "
                    f"Then: SELF_IMPROVE: tools/self_eval_astra_ext.json | "
                    f'Add \"{suggested_file}\" to a new or existing test group. '
                    f"Pattern: {pattern_name}"
                )
                # Deduplicate DURABLY (see theme scan): counted across
                # restarts; recurrence across days escalates to review.
                _dedup_key = f"test_gap_{pattern_name}"
                _led = _ledger_note("gap:" + _dedup_key, signal)
                _ledger_escalate("gap:" + _dedup_key, _led, "test gap")
                if int(_led.get("count") or 0) > 1:
                    log.debug(f"Loom gap scan: {pattern_name} already counted "
                              f"({_led.get('count')}x) -- ledger bumped.")
                    continue
                try:
                    self.vessel.add_memory(
                        signal,
                        source="Loom-GapScan",
                        status="INSIGHT",
                        salience=self.cfg.concept_salience,
                        concept=False,
                    )
                    log.info(f"Loom gap scan: signalled uncovered pattern [{pattern_name}].")
                except Exception as _e:  # noqa: BLE001
                    log.debug(f"Loom gap scan: could not store signal: {_e}")

        except Exception as _outer:  # noqa: BLE001
            log.debug(f"Loom test-gap scan failed (non-fatal): {_outer}")


    def _scan_for_eval_ownership(self) -> None:
        """
        P4.1 — ASTRA earns ownership of my eval suite.

        Every 10 successful self-modifications, emit an EVAL_EXTEND_SIGNAL that
        prompts ASTRA to propose a new test group for self_eval_astra_ext.json.

        The signal includes:
          • the failure pattern most likely to benefit from a new test
          • the current successful-mod count and next milestone
          • a template for the FORGE + SELF_IMPROVE workflow

        Uses self_mod_history.json as the ground truth for success count.
        Never raises.
        """
        import os as _os, json as _json
        MILESTONE = 10  # every N successful mods → propose a new test group

        try:
            root = _os.path.dirname(self.lessons_path)
            hist_path = _os.path.join(root, "tools", "self_mod_history.json")
            if not _os.path.exists(hist_path):
                return

            history = _json.loads(open(hist_path, encoding="utf-8").read())
            if not isinstance(history, list):
                return

            successful = [h for h in history
                          if isinstance(h, dict)
                          and isinstance(h.get("delta"), (int, float))
                          and not isinstance(h["delta"], bool)
                          and math.isfinite(h["delta"]) and h["delta"] >= 0]
            count = len(successful)
            if count < MILESTONE:
                return

            # Which milestone are we at?
            milestone_num = count // MILESTONE
            # Deduplicate: only emit once per milestone
            _sig_key = f"eval_extend_milestone_{milestone_num}"
            if getattr(self, "_last_eval_sig", None) == _sig_key:
                return
            self._last_eval_sig = _sig_key

            # Best pattern to test: top exception from recent mods
            recent_targets = [h.get("target_file", "") for h in successful[-10:]]
            from collections import Counter as _Counter
            top_target = _Counter(recent_targets).most_common(1)
            target_hint = top_target[0][0] if top_target else "a recently modified file"

            # How many tests has ASTRA already contributed?
            try:
                _tools = _os.path.join(root, "tools")
                import sys as _sys
                if _tools not in _sys.path:
                    _sys.path.insert(0, _tools)
                import self_eval as _se
                astra_groups = len(_se._load_astra_extensions())
            except Exception:  # noqa: BLE001
                astra_groups = 0

            signal = (
                f"EVAL_EXTEND_SIGNAL [Loom P4.1]: I have now completed {count} successful "
                f"self-modifications (milestone #{milestone_num}). "
                f"The eval suite currently has {astra_groups} ASTRA-contributed test group(s). "
                f"The roadmap goal is to eventually have more ASTRA-contributed tests than the "
                f"original 180 baseline tests. "
                f"Suggested next action: "
                f"FORGE: astra_workspace/test_selfmod_{milestone_num:02d}.py | "
                f"Write a pytest test that validates the correctness of a self-modification "
                f"targeting {target_hint}. "
                f"Then: SELF_IMPROVE: tools/self_eval_astra_ext.json | "
                f'Add the new test to a group called "selfmod_{milestone_num:02d}". '
                f"This earns I ownership of the test suite."
            )

            try:
                self.vessel.add_memory(
                    signal,
                    source="Loom-EvalOwnership",
                    status="INSIGHT",
                    salience=self.cfg.concept_salience,
                    concept=False,
                )
                log.info(f"Loom P4.1: emitted EVAL_EXTEND_SIGNAL at milestone #{milestone_num} "
                         f"({count} successful mods).")
            except Exception as _e:  # noqa: BLE001
                log.debug(f"Loom P4.1: could not store signal: {_e}")

        except Exception as _outer:  # noqa: BLE001
            log.debug(f"Loom eval-ownership scan failed (non-fatal): {_outer}")

    # ── 4. store the concept node with provenance ───────────────────────────────────
    def _store(self, concept: Concept) -> bool:
        provenance = ",".join(concept.episode_ids[:20])
        try:
            self.vessel.add_memory(
                f"CONCEPT (from {concept.size} episodes): {concept.statement}",
                source="Loom",
                status=self.cfg.concept_status,
                salience=self.cfg.concept_salience,
                concept=True,
                episode_ids=provenance,
            )
            return True
        except Exception as e:  # noqa: BLE001
            log.warn(f"concept store failed: {e}")
            return False


__all__ = ["Loom", "LoomConfig", "Concept"]
