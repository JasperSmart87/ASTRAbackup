"""
coping.py — Astra's coping-strategy memory.  ★ PATTERN → ACTION RECIPES ★

What this adds that lessons/bandit/concepts didn't
--------------------------------------------------
* lessons_learned.txt  is general wisdom in declarative prose.
* The efficacy bandit  maps (situation, arm) → preference Beta posteriors.
* The Loom             distills clusters of episodes into abstract concepts.
* COPING STRATEGIES    are something different: concrete, pattern-matched
  recipes of the form "when I see THIS specific failure shape, try THIS
  concrete action." They are the kind of knowledge a human builds up after
  a few hundred hours of practice — "RUN timeout? Probably an infinite loop;
  LINT first." They live as readable text Astra sees in my prompt, with
  success/fail counts so I can trust the strategies that have actually
  worked for me.

Seeded core strategies cover the traps you've watched her fall into:
  1. RUN timeout
  2. WRITE rejected by AST
  3. Repeated-READ loop on a file I just read
  4. RUN returned rc=0 with no STDOUT
  5. Step number not advancing across many cycles
  6. CRITICAL OVERRIDE violation (I emitted the banned verb anyway)
  7. PYTHONing a FORGEd tool by full path instead of basename

New strategies get learned automatically when a SUCCESS follows two or more
ERROR/FAILED entries — the successful action's verb becomes a candidate
strategy for the failure pattern that preceded it.

Persistent to coping_strategies.json. Strategies with poor success rates
get pruned. The whole module is dependency-free (just stdlib + log) so any
failure here is a no-op; the cognitive loop is never broken by coping.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
import uuid
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional

from config import CONFIG
from log import get_logger
from atomic_io import replace_with_retry as _durable_replace  # WinError 5 race: see atomic_io

log = get_logger("COPING")

_TOKEN_RE = re.compile(r"\w+")


def _tokens(text: str) -> set:
    return {t for t in _TOKEN_RE.findall((text or "").lower()) if len(t) > 2}


def _jaccard(a: set, b: set) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


@dataclass
class CopingStrategy:
    """A single problem-pattern → action-hint recipe with use-history.

    `context_at_birth` is the environment snapshot captured at the moment this
    strategy was first born — what Astra's mood was, which traits were active,
    which project step I was on, the wallclock + time-of-day, and (if eyes
    were available) a short caption of what I could see. This lets future
    recall feel less like "rule X applies here" and more like "I remember the
    moment I learned this — I was here, in this state, looking at this, and
    what worked was Y." Seeded strategies have this empty (`{}`); only
    auto-learned ones populate it.
    """
    id: str
    name: str
    problem_pattern: str        # regex applied to recent history text
    action_hint: str            # plain-English recommendation Astra sees
    source: str = "seeded"      # "seeded" or "learned"
    successes: int = 0
    fails: int = 0
    last_used_ts: float = 0.0
    context_at_birth: Dict[str, Any] = field(default_factory=dict)

    def trust(self) -> float:
        """Bayesian-ish trust score: (α / α+β) with Beta(1,1) prior."""
        return (self.successes + 1.0) / (self.successes + self.fails + 2.0)

    def matches(self, text: str) -> bool:
        try:
            return bool(re.search(self.problem_pattern, text or "", re.IGNORECASE))
        except re.error:
            return False

    def context_summary(self) -> str:
        """Compact one-line description of the moment this strategy was born.
        Returns "" if no snapshot exists (i.e. seeded strategies)."""
        c = self.context_at_birth or {}
        if not c:
            return ""
        parts: List[str] = []
        if c.get("wallclock"):
            parts.append(c["wallclock"])
        if c.get("time_of_day"):
            parts.append(c["time_of_day"])
        if c.get("mood_label"):
            parts.append(f"feeling {c['mood_label']}")
        if c.get("traits"):
            parts.append("traits: " + ", ".join(c["traits"][:3]))
        if c.get("project_title"):
            parts.append(f"on {c['project_title'][:40]} step {c.get('project_step', '?')}")
        if c.get("vision_caption"):
            parts.append(f"seeing: {c['vision_caption'][:60]}")
        return " · ".join(parts)



# ASTRA_VERDICT_SAYS_CUT (Wren, 24 Oct 2026; 0 = exactly as before). A learned strategy's name and hint always put
# "…" after its failure signature, even when the signature was whole (it nearly always is: "Traceback"), so a whole
# text read as a cut. On: that false "…" is not shown. (Stored names are unchanged; they are the strategy's name.)
_LEARNED_NAME = re.compile(r"^After (.*)…, (\S+) worked$", re.S)
_LEARNED_HINT = re.compile(r"^This shape of failure \((.*?)…\) was last ", re.S)


def _whole_sig(s: "CopingStrategy", shown: str) -> bool:
    return s.source == "learned" and re.escape(shown) == s.problem_pattern


def _named(s: "CopingStrategy") -> str:
    import cut_note  # noqa: PLC0415
    m = _LEARNED_NAME.match(s.name or "") if cut_note.on() else None
    if m and _whole_sig(s, m.group(1)):
        return f"After {m.group(1)}, {m.group(2)} worked"
    return s.name


def _hinted(s: "CopingStrategy") -> str:
    import cut_note  # noqa: PLC0415
    h = s.action_hint or ""
    m = _LEARNED_HINT.match(h) if cut_note.on() else None
    if m and _whole_sig(s, m.group(1)):
        return f"This shape of failure ({m.group(1)}) was last " + h[m.end():]
    return h

# ─────────────────────────────────────────────────────────────────────────────
# Seeded core strategies — the recipes Astra starts with on day one. These
# directly target the failure modes Jasper has watched my hit repeatedly.
# ─────────────────────────────────────────────────────────────────────────────

def _seed_core() -> List[CopingStrategy]:
    return [
        CopingStrategy(
            id="seed_run_timeout",
            name="RUN timeout → diagnose blocking code",
            problem_pattern=r"(RUN .+? timed out|subprocess.*timeout|process.*killed)",
            action_hint=(
                "RUN timed out — the script is blocking. Most likely cause: an "
                "infinite loop, an unguarded input() call, or a long network call. "
                "Do NOT just rerun. Action: LINT the file (it flags top-level "
                "input() calls), then PATCH out whatever is blocking. If I can't "
                "see what blocks, WRITE a smaller test script with just one print() "
                "to isolate."
            ),
            source="seeded",
        ),
        CopingStrategy(
            id="seed_ast_rejection",
            name="WRITE rejected with syntax error",
            problem_pattern=r"(AST compilation failed|invalid syntax|File write rejected)",
            action_hint=(
                "My WRITE was rejected because the code didn't parse. The "
                "common cause: you wrote it as one long string with embedded "
                "\\n that didn't decode, or I forgot a comma in a tuple, or a "
                "parenthesis never closed. Action: use PATCH to make a smaller, "
                "more targeted change — PATCH only touches the few lines I "
                "specify. If I must rewrite the whole file, write each function "
                "as a separate logical block with REAL newlines between them."
            ),
            source="seeded",
        ),
        CopingStrategy(
            id="seed_repeated_read",
            name="Reading a file I just read",
            problem_pattern=r"(Step \d+ \[READ\]: READ:\s*\S+).*\1",
            action_hint=(
                "I'm READing the same file I already READ this step. The "
                "content hasn't changed. Stop reading it — my context already "
                "contains it. Action: pick the SMALLEST concrete WRITE or PATCH "
                "that advances the project. Even adding a single print() counts "
                "as progress."
            ),
            source="seeded",
        ),
        CopingStrategy(
            id="seed_silent_run",
            name="RUN succeeded with no STDOUT",
            problem_pattern=r"(no output|ran cleanly but printed nothing)",
            action_hint=(
                "My script ran to completion (rc=0) but printed nothing. That "
                "means functions were defined but never called. Action: WRITE "
                "or PATCH an `if __name__ == \"__main__\":` block at the bottom "
                "that calls my main function with sample inputs and prints the "
                "results. Then RUN again — I should see real output."
            ),
            source="seeded",
        ),
        CopingStrategy(
            id="seed_step_stagnation",
            name="Step number not advancing",
            problem_pattern=r"\[COGNITIVE RESET\]|\[CRITICAL OVERRIDE\].*FORBIDDEN",
            action_hint=(
                "I've been on the same step for many cycles. The bandit is "
                "voting BREAK_LOOP because nothing is changing. Stop investigating, "
                "stop planning. Action: pick ONE concrete file change — WRITE a "
                "single new function, or PATCH a single line — and submit it. "
                "Progress comes from small concrete changes, not from re-reading "
                "the same plan."
            ),
            source="seeded",
        ),
        CopingStrategy(
            id="seed_override_violation",
            name="Emitting a forbidden verb after override",
            problem_pattern=r"\[REJECTED\].*forbidden|emitted .+ which is forbidden",
            action_hint=(
                "I emitted a command the bridge has explicitly forbidden this "
                "cycle. The bridge has now auto-substituted it. To avoid another "
                "rejection: look at the most recent CRITICAL OVERRIDE entry — it "
                "lists the alternative verbs I AM allowed. Pick the first one "
                "that matches my goal and use that. Investigation isn't the "
                "answer when investigation is what's banned."
            ),
            source="seeded",
        ),
        CopingStrategy(
            id="seed_forge_vs_python",
            name="PYTHONing a FORGEd tool by path",
            problem_pattern=r"PYTHON:\s*(python\s+)?\.\.[\\/]astra_tools|tool .+? does not exist",
            action_hint=(
                "FORGEd tools live in ../astra_tools/ but the new RUN dispatcher "
                "finds them by BASENAME across the whole project. Action: use "
                "`RUN: <tool_name>.py` with no path prefix — the dispatcher will "
                "locate it. Avoid `PYTHON: python ../astra_tools/...`; that path "
                "form is fragile."
            ),
            source="seeded",
        ),
        CopingStrategy(
            id="seed_repeated_read_loop",
            name="Repeated READ/DEBUG without action",
            problem_pattern=r"(READ:|DEBUG:).*(READ:|DEBUG:)",
            action_hint=(
                "I am stuck in a read-debug loop. Stop investigating. "
                "Make one concrete WRITE or PATCH right now — even a tiny fix counts as progress."
            ),
            source="seeded",
        ),
        CopingStrategy(
            id="seed_incomplete_write",
            name="Writing incomplete/skeleton code",
            problem_pattern=r"(pass|TODO|\.\.\.|placeholder|incomplete function)",
            action_hint=(
                "You wrote incomplete code with pass/TODO/... This creates a loop. "
                "Always write complete, runnable functions with proper main block. "
                "If unsure, make my best full implementation instead of skeleton."
            ),
            source="seeded",
),
        CopingStrategy(
            id="seed_self_improve",
            name="Recurring code-level bug → SELF_IMPROVE",
            problem_pattern=(
                r"(SELF_IMPROVE_SIGNAL|PATTERN ALERT|has recurred \d+x|"
                r"code_bug|same.{0,40}error.{0,40}every.{0,20}cycle|"
                r"repeating.{0,30}exception|consecutive.*RUNTIME_FAILED)"
            ),
            action_hint=(
                "A code-level bug has been detected repeating across cycles — lessons "
                "alone cannot fix this. Use the SELF_IMPROVE 3-step protocol:\n"
                "  Step 1: SELF_IMPROVE: <whitelisted_file> | <precise description>\n"
                "          (takes snapshot + baseline eval score; READ the result)\n"
                "  Step 2: PATCH: <same_file> | <exact old text> | <exact new text>\n"
                "          (make only the targeted fix; do NOT skip to --post yet)\n"
                "  Step 3: SELF_IMPROVE: --post\n"
                "          (compiles, re-evals; auto-rolls back on regression; commits if good)\n"
                "Whitelisted targets: astra_v4/arbiter.py, continuity.py, "
                "dream_exec.py, honesty.py, affect.py. "
                "NEVER target dream.py or dream_prompts.py. "
                "CRITICAL: one step per cycle — do not chain Step 1 >> Step 3."
            ),
            source="seeded",
        ),
    ]


# ─────────────────────────────────────────────────────────────────────────────


class CopingStrategies:
    """
    The store. Loads from disk (or seeds), supports lookup-by-context,
    auto-learns from success-after-failure chains, persists atomically.
    """

    def __init__(self, state, vessel, llm, cfg=CONFIG, path: Optional[str] = None,
                 affect=None, persona=None, eyes=None):
        self.state = state
        self.vessel = vessel
        self.llm = llm
        self.cfg = cfg
        # Optional environment-snapshot accessors. These let auto-learned
        # strategies record what Astra was feeling / which traits were active /
        # what my camera could see at the moment a pattern proved itself.
        # All three are optional — if absent, the corresponding fields are
        # simply omitted from the snapshot.
        self.affect = affect
        self.persona = persona
        self.eyes = eyes
        self.path = path or os.path.join(os.path.dirname(cfg.project.project_path),
                                          "coping_strategies.json")
        self._lock = threading.RLock()
        self._strategies: Dict[str, CopingStrategy] = {}
        self._store_available = True
        self._load_or_seed()
        # Cooldown for auto-learning so we don't spam recordings.
        self._last_learn_ts = 0.0
        self._learn_cooldown_s = 30.0
        # The camera takes ~1s to warm up; firing it on every learn-event would
        # be intrusive. Cap vision snapshots to one every 5 minutes and accept
        # missing them otherwise — the rest of the snapshot is still valuable.
        self._last_vision_ts = 0.0
        self._vision_cooldown_s = 300.0

    # ─────────────────────────────────────────────────── load / seed / save
    def _load_or_seed(self) -> None:
        if os.path.exists(self.path):
            try:
                with open(self.path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                self._strategies = {
                    d["id"]: CopingStrategy(**d) for d in data.get("strategies", [])
                }
                log.info(f"Coping strategies loaded ({len(self._strategies)} on file).")
                # Top up missing seeds in case the user upgraded.
                seeded_ids = {s.id for s in _seed_core()}
                missing = seeded_ids - set(self._strategies.keys())
                for s in _seed_core():
                    if s.id in missing:
                        self._strategies[s.id] = s
                if missing:
                    log.info(f"Topped up {len(missing)} missing seed strategies.")
                    self._save()
                return
            except Exception as e:  # noqa: BLE001
                # A damaged/unreadable history is not a new empty history.
                # Keep the original bytes intact and suspend durable learning
                # until that store can be inspected and loaded again.
                self._store_available = False
                log.warn(f"coping store unavailable ({type(e).__name__}); "
                         "original retained, durable learning suspended")
                return
        for s in _seed_core():
            self._strategies[s.id] = s
        self._save()
        log.info(f"Coping strategies seeded ({len(self._strategies)} core recipes).")

    def _save(self) -> None:
        if not getattr(self, "_store_available", True):
            return
        try:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"strategies": [asdict(s) for s in self._strategies.values()]},
                          f, indent=2)
            _durable_replace(tmp, self.path)
        except Exception as e:  # noqa: BLE001
            log.warn(f"coping save failed: {e}")

    # ───────────────────────────────────────────────────────────── lookup
    def suggest_for_current_state(self, n: int = 3) -> List[CopingStrategy]:
        """
        Return up to n strategies whose problem_pattern matches the recent
        history. Scored by trust × match-strength (longer matches win).
        """
        try:
            project = self.state.load_project()
        except Exception:  # noqa: BLE001
            return []
        history = list(project.get("history") or [])[-10:]
        context = "\n".join(str(h) for h in history)
        if not context:
            return []

        scored: List = []
        with self._lock:
            for s in self._strategies.values():
                if not s.matches(context):
                    continue
                # Score: trust score weighted by uniqueness of match.
                score = s.trust()
                scored.append((score, s))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [s for _, s in scored[:n]]

    def format_for_prompt(self, strategies: Optional[List[CopingStrategy]] = None) -> str:
        """Render strategies as a prompt-ready text block.

        If a strategy carries a `context_at_birth` snapshot (auto-learned
        strategies do; seeded ones don't), include a short "I learned this
        when…" line so recall feels grounded in the moment it was earned,
        not abstract.
        """
        strategies = strategies or self.suggest_for_current_state()
        if not strategies:
            return "  (no coping strategies match the current state.)"
        lines = []
        for s in strategies:
            trust_pct = int(round(s.trust() * 100))
            lines.append(f"  • {_named(s)}  (trust {trust_pct}%)\n     {_hinted(s)}")  # ASTRA_VERDICT_SAYS_CUT
            ctx = s.context_summary()
            if ctx:
                lines.append(f"     (I learned this when: {ctx})")
        return "\n".join(lines)

    # ──────────────────────────────────────────────────── auto-learning
    def record_success_after_failure(self) -> Optional[CopingStrategy]:
        """
        Inspect recent history. If we see two+ failures followed by a SUCCESS,
        synthesise a coping strategy from the (failure pattern → successful
        action) shape. Returns the new strategy if recorded.
        """
        if not getattr(self, "_store_available", True):
            return None
        now = time.time()
        if now - self._last_learn_ts < self._learn_cooldown_s:
            return None
        # Phase 3 (Run 46): surprise is the precondition of learning. A lesson
        # may only be recorded when the cycle's |advantage| (actual reward
        # minus the critic's expectation) clears a threshold -- temporal
        # adjacency alone re-accreted 2 superstitions live on 2026-07-12
        # ("SELF_IMPROVE worked" 15:17, "PATCH worked" 15:18). Runs 40/42
        # blacklisted verbs (symptom); this gates the cause.
        # An absent or invalid outcome signal is unknown, never a success.
        import math
        provider = getattr(self, "advantage_provider", None)
        try:
            advantage = float(provider()) if callable(provider) else float("nan")
        except (TypeError, ValueError):
            advantage = float("nan")
        except Exception as error:
            log.warning(f"[COPING] outcome signal unavailable: {error}")
            return None
        if not math.isfinite(advantage):
            return None
        try:
            threshold = float(os.environ.get("ASTRA_LESSON_ADV_MIN", "0.15"))
            if not math.isfinite(threshold) or threshold < 0:
                threshold = 0.15
        except ValueError:
            threshold = 0.15
        if advantage < threshold:
            return None
        try:
            project = self.state.load_project()
        except Exception:  # noqa: BLE001
            return None
        history = list(project.get("history") or [])[-6:]
        if len(history) < 3:
            return None

        # Find the trailing SUCCESS and the two preceding ERROR/FAILED entries.
        last = str(history[-1])
        receipts = re.findall(
            r"(?m)^\s*\[OUTCOME\]:\s*[A-Z_]+\s*\((success|not-success);", last)
        if not receipts or receipts[-1] != "success":
            return None
        # Run 59 (live 2026-07-20 21:37:35): legacy adjacency learning
        # recorded "After ERROR: this code is GUARANTEED to crash..., PATCH
        # worked" on a cycle whose PATCH was ABORTED BY PREFLIGHT and never
        # ran. A step that genuinely EXECUTED and produced a result carries
        # an [OUTCOME] marker in its history line; preflight/verification
        # aborts and no-command cycles never do. Require that marker so an
        # ungraded, non-executed "success" can never be enshrined as a
        # recipe. (The graded path already gates on advantage; this closes
        # the ungraded path without disabling legitimate cross-verb learning
        # -- every real success line has [OUTCOME].)
        if "[OUTCOME]" not in last.upper():
            log.info("[COPING] lesson SKIPPED: trailing step has no [OUTCOME] "
                     "marker -- it did not execute to a graded result "
                     "(preflight/verification abort); nothing to learn.")
            return None
        prior = [str(h) for h in history[-4:-1]]
        if sum(1 for p in prior
               if any(kw in p.upper() for kw in ("ERROR", "FAILED", "REJECTED"))) < 2:
            return None

        # Extract: the failure shape (regex-friendly tokens from prior), and
        # the successful verb (head of `last`).
        success_match = re.search(r"Step \d+ \[([A-Z_]+)\]", last)
        if not success_match:
            return None
        success_verb = success_match.group(1).upper()
        if success_verb in {
            "READ", "SEARCH", "GREP", "DOCS", "VIEW", "LINT", "DEBUG", "TEST",
            "WORKSPACE", "TIME",
            # Run 40 (memory-hygiene audit, 2026-07-12): 143/153 strategies
            # on file were post-hoc superstitions, dominated by "After
            # <error>, RESEARCH worked" -- information gathering never
            # mechanically resolves an error, and these entries re-taught
            # my treadmills as solutions on every retrieval.
            "RESEARCH",
            # Run 42 (2026-07-12): same superstition vector via cognition
            # verbs -- "HYPOTHESIZE worked" (live 13:57), plus every other
            # pure-thought / documentation verb. None mechanically resolves
            # a crash; crediting them re-seeds the treadmill persona on
            # recall (the exact re-growth 10->14 seen this session).
            "HYPOTHESIZE", "RECORD", "CITE", "DRAFT", "SYNTHESIZE",
            "CONTINUITY", "WHISPER", "SLEEP",
        }:
            return None
        # Run 40: never credit the SAME verb that just failed. "After ERROR:
        # the search returned NO RESULTS, RESEARCH worked" (x20 on file)
        # enshrined the loop itself as the coping strategy.
        _failed_verbs = {
            m.group(1).upper()
            for p_ in prior
            for m in [re.search(r"Step \d+ \[([A-Z_]+)\]", p_)] if m
        }
        if success_verb in _failed_verbs:
            return None

        # Pick a stable problem signature from the most common failure phrase.
        signature = self._extract_failure_signature(prior)
        if not signature:
            return None

        # Avoid duplicating an existing learned strategy.
        with self._lock:
            for s in self._strategies.values():
                if signature.lower() in s.problem_pattern.lower():
                    return None

        new_id = f"learn_{uuid.uuid4().hex[:8]}"
        snapshot = self._snapshot_environment(failure_signature=signature,
                                              success_verb=success_verb)
        strategy = CopingStrategy(
            id=new_id,
            name=f"After {signature[:40]}…, {success_verb} worked",
            problem_pattern=re.escape(signature),
            action_hint=(
                f"This shape of failure ({signature[:80]}…) was last "
                f"resolved by emitting a {success_verb} command. When I see "
                f"this pattern again, try {success_verb} as my first move "
                f"instead of investigating further."
            ),
            source="learned",
            successes=1,
            fails=0,
            last_used_ts=now,
            context_at_birth=snapshot,
        )
        with self._lock:
            self._strategies[new_id] = strategy
            self._save()
        self._last_learn_ts = now
        # Lightweight log: include the snapshot summary so the moment of
        # learning is visible in the live trace, not just the strategy name.
        ctx_summary = strategy.context_summary()
        if ctx_summary:
            log.info(f"Coping learned: '{strategy.name}'  ({ctx_summary})")
        else:
            log.info(f"Coping learned: '{strategy.name}'")
        return strategy

    # ──────────────────────────────────────────────────── env snapshot
    def _snapshot_environment(self, failure_signature: str,
                              success_verb: str) -> Dict[str, Any]:
        """Capture Astra's full state at this moment of success.

        Everything is best-effort: any accessor that's not wired, or that
        raises, is silently omitted. The snapshot is a flat dict of JSON-safe
        values so it persists cleanly to coping_strategies.json.
        """
        snap: Dict[str, Any] = {
            "failure_signature": (failure_signature or "")[:200],
            "success_action": success_verb,
            "wallclock": time.strftime("%Y-%m-%d %H:%M:%S"),
            "time_of_day": self._classify_time_of_day(),
        }

        # Mood. AffectManager.snapshot() returns {"valence", "arousal",
        # "curiosity"}. The textual label we derive directly from valence using
        # the same thresholds AffectManager.describe() uses internally; parsing
        # describe()'s string was fragile (it opens with "currently…" so we
        # were picking up the adverb as the mood, producing snapshots that
        # read "feeling current").
        if self.affect is not None:
            try:
                mood = self.affect.snapshot() or {}
                if mood:
                    if "valence" in mood:
                        snap["mood_valence"] = float(mood["valence"])
                    if "arousal" in mood:
                        snap["mood_arousal"] = float(mood["arousal"])
                    if "curiosity" in mood:
                        snap["mood_curiosity"] = float(mood["curiosity"])
                    snap["mood_label"] = self._tone_from_valence(
                        float(mood.get("valence", 0.0))
                    )
            except Exception as e:  # noqa: BLE001
                log.debug(f"mood snapshot skipped: {e}")

        # Top 3 active traits. We only care about names, not full descriptors;
        # the strategy line stays short.
        if self.persona is not None:
            try:
                traits = self.state.load_traits() or {}
                # `traits` is a dict of trait_name → weight. Take top 3 by weight.
                if isinstance(traits, dict):
                    ranked = sorted(traits.items(),
                                    key=lambda kv: -float(kv[1] or 0))[:3]
                    snap["traits"] = [name for name, _ in ranked if name]
            except Exception as e:  # noqa: BLE001
                log.debug(f"traits snapshot skipped: {e}")

        # Project context.
        try:
            project = self.state.load_project() or {}
            snap["project_title"] = (project.get("title") or "")[:80]
            snap["project_step"] = project.get("step")
        except Exception as e:  # noqa: BLE001
            log.debug(f"project snapshot skipped: {e}")

        # Optional vision: only if eyes are wired AND we're past the cooldown
        # (the camera is expensive and intrusive to spin up). When we do
        # capture, we just record that *some* visual context was present at
        # the moment, plus a low-cost descriptor. A real caption would need a
        # multimodal model; for now we note the dimensions/brightness so the
        # entry isn't empty.
        now = time.time()
        if (self.eyes is not None
                and now - self._last_vision_ts >= self._vision_cooldown_s):
            try:
                b64 = self.eyes.snap_photo()
                if b64:
                    # We don't caption it here (no multimodal model wired).
                    # We just note that a frame was captured at this moment.
                    snap["vision_caption"] = (
                        f"webcam frame captured ({len(b64) // 1024} KB)"
                    )
                    self._last_vision_ts = now
            except Exception as e:  # noqa: BLE001
                log.debug(f"vision snapshot skipped: {e}")

        return snap

    @staticmethod
    def _classify_time_of_day() -> str:
        hour = time.localtime().tm_hour
        if 5 <= hour < 12:
            return "morning"
        if 12 <= hour < 17:
            return "afternoon"
        if 17 <= hour < 21:
            return "evening"
        return "night"

    @staticmethod
    def _tone_from_valence(v: float) -> str:
        """Mirror AffectManager.describe()'s tone-word thresholds directly.
        Keeping this in sync with affect.py is intentional: parsing the
        prose form was fragile (the prose opens with an adverb)."""
        if v > 0.45:
            return "buoyant"
        if v > 0.15:
            return "warm"
        if v > -0.15:
            return "even"
        if v > -0.45:
            return "subdued"
        return "raw"

    @staticmethod
    def _extract_failure_signature(failure_entries: List[str]) -> Optional[str]:
        """Pull a short representative substring of the failure shape."""
        # Look for common error tails.
        patterns = (
            r"AST compilation failed",
            r"invalid syntax",
            r"timed out",
            r"does not exist",
            r"File write rejected",
            r"forbidden",
            r"no output",
            r"\[REJECTED\]",
            r"Traceback",
        )
        joined = " ".join(failure_entries)
        for p in patterns:
            m = re.search(p, joined, re.IGNORECASE)
            if m:
                return m.group(0)
        # Fallback: first error-ish phrase.
        m = re.search(r"ERROR[:\s].{0,60}", joined, re.IGNORECASE)
        return m.group(0) if m else None

    # ──────────────────────────────────────────────────── feedback hooks
    def mark_used(self, strategy_id: str, succeeded: bool) -> None:
        """Increment success/fail count on a strategy that was applied."""
        with self._lock:
            s = self._strategies.get(strategy_id)
            if not s:
                return
            if succeeded:
                s.successes += 1
            else:
                s.fails += 1
            s.last_used_ts = time.time()
            self._save()

    def all(self) -> List[CopingStrategy]:
        with self._lock:
            return list(self._strategies.values())

    def all_strategies(self) -> List[Dict[str, Any]]:
        """API-friendly list of dicts (debug tab). Alias for historical name."""
        rows: List[Dict[str, Any]] = []
        for s in self.all():
            rows.append({
                "id": s.id,
                "name": s.name,
                "source": s.source,
                "successes": s.successes,
                "fails": s.fails,
                "trust": s.trust(),
            })
        return rows


__all__ = ["CopingStrategies", "CopingStrategy"]
