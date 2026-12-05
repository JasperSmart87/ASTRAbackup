"""
curator.py — Astra's autonomous lesson-writer.  ★ THE PROMOTION STEP ★

Why this exists
---------------
Astra already learns at several layers:
  • The efficacy bandit accumulates Beta posteriors per (situation, arm).
  • The Loom distils concepts from clusters of episodic memories.
  • The calibration layer maintains Beta posteriors on beliefs.
  • The persona layer slowly shifts traits in response to interaction texture.

But the *natural-language* lessons my Architect prompt actually retrieves come
from one file: `lessons_learned.txt`. That file is read by dream.py's
`_get_relevant_lessons()` and the top three relevant lines are injected verbatim
into every cycle's prompt. The mechanism exists — the channel works — what's
missing is **the promotion step**: nothing yet *writes* to that file except the
Architect's own ENSHRINE command, which a small local model rarely chooses to
emit in the moment.

The Curator closes that loop. It watches three signals:

  1. EPISODIC PATTERNS — three+ recent failures of the same shape (e.g.
     "WRITE rejected by AST", "RUN produced no output"), or a SUCCESS that
     followed a chain of failures. Either is lesson-worthy.

  2. LOOM CONCEPTS — when the Loom distils a high-salience concept that
     contradicts or refines an existing lesson, promote it.

  3. BANDIT CONVICTION — when an arm in a given situation reaches a strong
     posterior (high α + many trials), the policy has *learned* something the
     model itself could state in words; we ask the LLM to phrase it as a lesson.

A short LLM call shapes each candidate into one declarative sentence.
Deduplication is token-overlap based (Jaccard), so we don't fill the file with
restatements. The file is capped at config.project.lessons_cap entries; we evict
the oldest, lowest-uniqueness lines when the cap is hit.

The Curator is *additive*. The model is still free to ENSHRINE on my own;
this module just makes sure that even if I never does, lessons accumulate
from my actual experience anyway. Combined with the variety-override path in
omega_bridge (which retrieves the most relevant lesson at stuck-time), this
closes the autonomous-learning loop you wanted: she gets stuck → relevant prior
lesson gets injected into my next prompt → next cycle has more information than
the last → over time, my behaviour shifts.
"""

from __future__ import annotations

import os
import re
import math
import tempfile
import time
import threading
from typing import Any, Iterable, List, Optional, Tuple

from config import CONFIG
# Sentinel string mirrored from llm.py — avoids importing openai at module level
_OFFLINE_REPLY = "Cognitive error: neural link severed."
from log import get_logger
from atomic_io import replace_with_retry as _durable_replace  # WinError 5 race: see atomic_io
from loom import _jaccard, overlap_tokens as _overlap_tokens  # one token/overlap helper (2026-10-12)

log = get_logger("CURATOR")
_LESSONS_LOCK = threading.RLock()
_POLICY_PREFIX = "[POLICY HEURISTIC; scientific claims unverified] "

_STOP = {
    "the", "a", "an", "and", "or", "of", "to", "in", "on", "is", "it", "i", "my",
    "this", "that", "with", "for", "as", "by", "be", "was", "are", "at", "you",
}


def _tokens(text: str) -> set:
    return _overlap_tokens(text, _STOP, _POLICY_PREFIX)


def _atomic_write_lessons(path: str, lessons: List[str]) -> None:
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(
        prefix=f".{os.path.basename(path)}.",
        suffix=".tmp",
        dir=directory,
        text=True,
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            if lessons:
                f.write("\n".join(lessons) + "\n")
            f.flush()
            os.fsync(f.fileno())
        _durable_replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


# Patterns the curator looks for in recent project history. Each (regex, label).
_PATTERN_PROBES: Tuple[Tuple[str, str], ...] = (
    (r"AST compilation failed", "ast_syntax_failures"),
    (r"File '.+?' not found",   "missing_file_runs"),
    (r"no output", "silent_runs"),
    (r"ZeroDivisionError|TypeError|ValueError|AttributeError|NameError|ImportError",
     "exception_recurrence"),
    (r"\[COGNITIVE RESET\]|cognitive loop|logic loop", "loop_recurrence"),
    (r"plt\.show", "plt_show_misuse"),
)


class Curator:
    """
    Autonomous lesson promoter. Owns lessons_learned.txt for write; reads from
    project history + vessel concepts + bandit posteriors.
    """

    def __init__(self, llm, vessel, state, omega=None, cfg=CONFIG):
        self.llm = llm
        self.vessel = vessel
        self.state = state
        self.omega = omega
        self.cfg = cfg
        self.lessons_path = cfg.project.lessons_path
        self.cap = cfg.project.lessons_cap
        # Cooldown so we don't spam the LLM on every cycle.
        self.min_cycles_between_writes = 3
        self._cycles_since_write = 999  # always allowed on the first call
        self._dup_threshold = 0.55
        # Track which bandit arms we've recently written about so we don't
        # produce five near-identical "CONCEIVE_NEW works when stuck" lessons
        # — the kind of restatement Jaccard dedup misses because surface
        # wording varies even when the underlying content is identical.
        self._recent_bandit_arms: List[Tuple[str, int]] = []  # (arm, cycle_count)
        self._cycle_count = 0
        self._bandit_arm_cooldown = 10

    # ============================================================== public API
    def tick(self) -> Optional[str]:
        """
        Called from the omega_bridge consolidation pass. Returns the new lesson
        if one was written, else None. Never raises — a failure is just a no-op.
        """
        self._cycle_count += 1
        self._cycles_since_write += 1
        if self._cycles_since_write < self.min_cycles_between_writes:
            return None
        # Run 47 (live 2026-07-13 16:13): the Curator wrote "When I
        # encounter a logic loop..." on a +0.03-advantage cycle that the
        # coping gate correctly blocked ONE LINE LATER -- an ungated side
        # door into the same superstition vector Phase 3 closed. Same rule
        # as coping/Loom: surprise is the precondition of learning.
        # Automatic lessons are policy changes, so an absent outcome signal
        # cannot be treated as evidence that a recent history pattern worked.
        _prov = getattr(self, "advantage_provider", None)
        if not callable(_prov):
            log.info("[CURATOR] lesson GATED: no outcome advantage provider.")
            return None
        try:
            _raw_adv = _prov()
            if _raw_adv is None:
                # A cycle with no completed outcome is expected while the
                # bridge is idle or cooling.  Treat it as unavailable and
                # close the learning gate without turning normal operation
                # into a warning storm.
                log.info("[CURATOR] lesson GATED: outcome advantage unavailable (no outcome yet).")
                return None
            if isinstance(_raw_adv, bool):
                return None
            _adv = float(_raw_adv)
        except Exception as _ape:  # noqa: BLE001
            log.warn(f"[CURATOR] lesson GATED: outcome advantage unavailable ({_ape}).")
            return None
        if not math.isfinite(_adv):
            log.info("[CURATOR] lesson GATED: outcome advantage is not finite.")
            return None
        try:
            _thr = float(os.environ.get("ASTRA_LESSON_ADV_MIN", "0.15"))
            if not math.isfinite(_thr) or _thr < 0:
                _thr = 0.15
        except ValueError:
            _thr = 0.15
        if abs(_adv) < _thr:
            log.info(f"[CURATOR] lesson GATED: |advantage|={abs(_adv):.2f} < {_thr:.2f} -- "
                     "an expected outcome teaches nothing (Phase 3 gate).")
            return None
        try:
            candidate = self._pick_candidate()
            if not candidate:
                return None
            lesson = self._phrase_as_lesson(candidate)
            if not lesson:
                return None
            # This is proposed policy guidance. A generated sentence has not
            # received the claim-level validation of the original measurements.
            lesson = _POLICY_PREFIX + lesson.removeprefix(_POLICY_PREFIX)
            if self._is_duplicate(lesson):
                log.debug(f"Lesson dup-skipped: {lesson[:60]}")
                return None
            self._append_lesson(lesson)
            self._cycles_since_write = 0
            # Record the arm if this lesson came from a bandit candidate, so we
            # don't spam restatements of the same policy-arm insight.
            if candidate.get("kind") == "bandit" and candidate.get("arm"):
                self._recent_bandit_arms.append((candidate["arm"], self._cycle_count))
                # Trim stale entries
                cutoff = self._cycle_count - self._bandit_arm_cooldown
                self._recent_bandit_arms = [(a, c) for (a, c) in self._recent_bandit_arms
                                            if c > cutoff]
            log.info(f"Curator wrote lesson: {lesson[:80]}")
            return lesson
        except Exception as e:  # noqa: BLE001
            log.warn(f"Curator tick failed (skipped): {e}")
            return None

    def retrieve_relevant(self, context_text: str, n: int = 1,
                           min_overlap: float = 0.10) -> List[str]:
        """
        Public lookup so the variety-override path can fetch the lesson that
        best matches the current stuck situation. We require a minimum token
        overlap (default 10%); returning an unrelated lesson is worse than
        returning nothing because it confuses the architect — that's the
        "physical environments" lesson getting attached to a calculator loop.
        """
        all_lessons = self._read_lessons()
        if not all_lessons:
            return []

        # Augment context with the current project title so a generic stuck
        # signal still picks up project-relevant lessons.
        try:
            project_title = self.state.load_project().get("title", "") or ""
        except Exception:  # noqa: BLE001
            project_title = ""
        full_context = f"{context_text} {project_title}"

        ctx = _tokens(full_context)
        scored = [(l, _jaccard(ctx, _tokens(l))) for l in all_lessons]
        scored.sort(key=lambda x: x[1], reverse=True)
        return [l for l, score in scored[:n] if score >= min_overlap]

    # =========================================================== candidate selection
    def _pick_candidate(self) -> Optional[dict]:
        """
        Decide what to teach. Returns a small dict the LLM will phrase into a
        lesson, or None if nothing salient is happening.
        """
        # Signal A: recurring pattern in the last N history entries.
        history = self.state.load_project().get("history", []) or []
        recent = [str(h) for h in history[-12:]]
        if recent:
            for pattern, label in _PATTERN_PROBES:
                hits = [h for h in recent if re.search(pattern, h, re.IGNORECASE)]
                if len(hits) >= 3:
                    return {
                        "kind": "pattern",
                        "label": label,
                        "evidence": hits[:3],
                    }

        # Signal B: a SUCCESS that broke a streak of failures (the "I learned X" moment).
        success_after_failure = self._find_success_after_failure(recent)
        if success_after_failure:
            return {
                "kind": "breakthrough",
                "evidence": success_after_failure,
            }

        # Signal C: a Loom concept that's been recently created and isn't yet a lesson.
        concept = self._recent_loom_concept()
        if concept:
            return {"kind": "concept", "evidence": [concept]}

        # Signal D: bandit conviction — a (situation, arm) pair with a strong
        # posterior AND we haven't recently written about that arm.
        bandit = self._strong_bandit_arm()
        if bandit:
            return {"kind": "bandit", "evidence": [bandit["text"]], "arm": bandit["arm"]}

        return None

    @staticmethod
    def _find_success_after_failure(recent: List[str]) -> Optional[List[str]]:
        if len(recent) < 3:
            return None
        # last entry is SUCCESS; the two before contain ERROR
        last = recent[-1]
        from outcome import execution_completed
        if not execution_completed(last):
            return None
        prev = recent[-3:-1]
        if not all(any(kw in p.upper() for kw in ("ERROR", "FAILED", "TRACEBACK"))
                   for p in prev):
            return None
        return recent[-3:]

    def _recent_loom_concept(self) -> Optional[str]:
        """
        Return the most recent Loom-distilled concept that's actually relevant
        to my current project — not whatever random dream-fascination happened
        to be freshest. We require some token overlap between the concept text
        and the project title; otherwise concepts about, say, "floating point
        precision in BLAS" get promoted as lessons for a calculator project,
        which is what we saw in the trace.
        """
        try:
            res = self.vessel.get_by_status("CONCEPT", limit=20)
            docs = (res or {}).get("documents") or []
            metas = (res or {}).get("metadatas") or []
            if not docs:
                return None
            paired = list(zip(docs, metas))
            paired.sort(key=lambda x: (x[1] or {}).get("timestamp", 0), reverse=True)

            # Build a project-scoped relevance filter from the current project.
            project = self.state.load_project()
            project_text = (
                f"{project.get('title', '')} "
                + " ".join(str(h)[:200] for h in (project.get('history') or [])[-4:])
            )
            project_tokens = _tokens(project_text)

            if not project_tokens:
                return paired[0][0]  # no project context — fall back to freshest

            # Take the first concept that has >= ~10% Jaccard with project tokens.
            for doc, meta in paired:
                if _jaccard(_tokens(doc), project_tokens) >= 0.08:
                    return doc

            # Nothing relevant found — return None rather than promote unrelated
            # material. The Curator will try the other candidate signals.
            return None
        except Exception:  # noqa: BLE001
            return None

    def _strong_bandit_arm(self) -> Optional[dict]:
        """
        Find a (situation, arm) pair with strong conviction the curator hasn't
        already written a lesson about within the cooldown window.
        Returns a dict (not a string) so the caller can track which arm it is.
        """
        if self.omega is None or not hasattr(self.omega, "efficacy"):
            return None
        try:
            recent_arms = {a for (a, _) in self._recent_bandit_arms}
            arms = getattr(self.omega.efficacy, "arms", {}) or {}
            best = None
            for ctx, ctx_arms in arms.items():
                for arm, ab in ctx_arms.items():
                    if arm in recent_arms:
                        continue  # already wrote about this arm recently
                    a, b = ab[0], ab[1]
                    if (type(a) not in (int, float) or type(b) not in (int, float)
                            or not math.isfinite(a) or not math.isfinite(b) or a <= 0 or b <= 0):
                        continue
                    if a >= 20 and (a + b) >= 25 and a / (a + b) >= 0.80:
                        score = a / (a + b)
                        if best is None or score > best["score"]:
                            best = {"ctx": ctx, "arm": arm, "score": score,
                                    "a": a, "b": b}
            if best is None:
                return None
            return {
                "arm": best["arm"],
                "text": (f"In situation [{best['ctx']}], the intervention "
                         f"'{best['arm']}' has Beta reward weights alpha={best['a']:g}, "
                         f"beta={best['b']:g}, posterior mean={best['score']:.3f}. "
                         "These include shaped rewards and prior weights; they are not "
                         "an observed success percentage or a count of trials."),
            }
        except Exception:  # noqa: BLE001
            return None

    # ============================================================ LLM phrasing
    def _phrase_as_lesson(self, candidate: dict) -> Optional[str]:
        evidence = "\n".join(f"  - {e[:300]}" for e in candidate["evidence"])
        kind = candidate["kind"]
        prompts = {
            "pattern": (
                "An autonomous AI agent named Astra has hit the same failure pattern "
                "three times in recent cycles:\n\n{evidence}\n\n"
                "Distil this into ONE concrete, actionable lesson I can apply next "
                "time this situation arises. Be specific. State it as a single "
                "imperative sentence (e.g. 'When X happens, do Y, not Z.'). Do NOT "
                "include any preamble, just the lesson sentence."
            ),
            "breakthrough": (
                "An autonomous AI agent named Astra just succeeded at a task after "
                "two failures. Here is the chain:\n\n{evidence}\n\n"
                "What is the lesson — what worked the third time that wasn't tried "
                "before? Output ONE imperative sentence I can use next time the same "
                "trap appears. No preamble, just the lesson sentence."
            ),
            "concept": (
                "Astra's consolidation pass distilled this concept from a cluster of "
                "my recent experiences:\n\n{evidence}\n\n"
                "Re-state it as a single ACTIONABLE imperative sentence I can apply "
                "going forward (e.g. 'When I encounter X, do Y.'). No preamble, "
                "just the lesson."
            ),
            "bandit": (
                "Astra's policy bandit has strong evidence about which intervention "
                "works in a given cognitive situation:\n\n{evidence}\n\n"
                "Express this learned policy as ONE imperative lesson sentence I can "
                "consult in plain text (e.g. 'When I am stuck and confused, X usually "
                "works.'). No preamble, just the lesson."
            ),
        }
        prompt = prompts[kind].format(evidence=evidence) + (
            "\nThese records support a proposed execution policy only. Successful "
            "execution does not establish a scientific claim, causality, or task "
            "correctness. Preserve uncertainty; do not introduce numerical findings "
            "or empirical success rates absent from the evidence.")
        try:
            raw = self.llm.query(
                prompt,
                system="I compress an agent's experience into one durable, actionable lesson sentence.",
                temp=0.3,
            )
        except Exception as e:  # noqa: BLE001
            log.warn(f"LLM phrasing failed: {e}")
            return None
        if not raw or _OFFLINE_REPLY.lower() in raw.lower():
            return None
        # Clean up: take the first non-empty line, strip quotes/bullets/preamble.
        for line in raw.strip().splitlines():
            line = line.strip().strip("-•*\"' ")
            if len(line) < 15 or len(line) > 280:
                continue
            if line.lower().startswith(("lesson:", "rule:", "the lesson", "here is")):
                line = line.split(":", 1)[-1].strip()
            # Reject any line that is itself an error sentinel
            if "cognitive error" in line.lower() or "neural link" in line.lower():
                return None
            return line
        return None

    # =========================================================== persistence
    def _read_lessons(self, *, for_update: bool = False) -> List[str]:
        if not os.path.exists(self.lessons_path):
            return []
        try:
            with open(self.lessons_path, "r", encoding="utf-8") as f:
                return [ln.strip() for ln in f.readlines() if ln.strip()]
        except (OSError, ValueError):
            if for_update:
                raise
            return []

    def _is_duplicate(self, lesson: str) -> bool:
        ltok = _tokens(lesson)
        for existing in self._read_lessons():
            if _jaccard(ltok, _tokens(existing)) >= self._dup_threshold:
                return True
        try:  # ASTRA_GUIDANCE_DEDUPE (Wren for Jasper, 30 Nov 2026): near-copies by content-word overlap
            import guidance as _gd  # noqa: PLC0415
            if _gd.is_near_duplicate(lesson, self._read_lessons()):
                log.info(f"[CURATOR] near-copy of a kept lesson, not written (ASTRA_GUIDANCE_DEDUPE): {lesson[:80]}")
                return True
        except Exception as _gde:  # noqa: BLE001
            log.debug(f"[CURATOR] guidance dedupe skipped: {_gde}")
        return False

    def _append_lesson(self, lesson: str) -> None:
        # Safety: never persist an LLM-offline sentinel as a lesson
        if not lesson or _OFFLINE_REPLY.lower() in lesson.lower() or "cognitive error" in lesson.lower():
            log.warn(f"_append_lesson: rejecting offline/error string: {lesson[:80]!r}")
            return
        with _LESSONS_LOCK:
            all_lessons = self._read_lessons(for_update=True)
            if any(_jaccard(_tokens(lesson), _tokens(existing)) >= self._dup_threshold
                   for existing in all_lessons):
                raise ValueError("lesson became duplicate before persistence")
            all_lessons.append(lesson)
            # Preserve configured FIFO cap and propagate failed persistence.
            if len(all_lessons) > self.cap:
                all_lessons = all_lessons[-self.cap:]
            _atomic_write_lessons(self.lessons_path, all_lessons)



__all__ = ["Curator"]
