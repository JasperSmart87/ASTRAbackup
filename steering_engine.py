"""
steering_engine.py — Cognitive Steering Engine for ASTRA

Two-layer cognitive steering system inspired by Representation Engineering (RepE):

  Layer 1 (Prompt-Level Steering) — active immediately, zero new dependencies.
    At begin_cycle, reads the current arbiter mode and injects a structured
    Cognitive Steering Profile into the Architect's history BEFORE my inner
    monologue runs.  This pre-frames my entire generation pass — the same
    mechanism a control vector operates, but at the prompt boundary rather
    than the activation boundary.

  Layer 2 (Activation-Level Steering) — optional, requires:
      pip install repeng torch transformers
    AND a HuggingFace-format model pointed at by ASTRA_REPENG_MODEL_PATH.
    When available, trains a real control vector for the current profile and
    primes it on the DirectModelClient (see direct_model.py).  Falls back to
    Layer 1 silently if unavailable.

Wiring:
    activate_v4() creates a SteeringEngine(mode_fn=...) and sets
    bridge.steering_engine = engine.
    OmegaBridge._inject_steering_profile() calls engine.get_injection()
    and pushes the result through _insert_non_action_entry().
"""

from __future__ import annotations

import json
from typing import Callable, Dict, List, Optional

from log import get_logger

import time as _time

log = get_logger("STEERING")

# ── On/off persistence (dashboard A/B toggle) ──────────────────────────────
# Lets the user flip Layer 1+2 steering on/off from the dashboard without
# restarting ASTRA, and have the choice survive a restart. Deliberately a
# tiny flat file (matches the pattern of oracle_state.json etc. in this repo)
# rather than routing through state.py, since this is a standalone on/off bit.
import os as _os

_STEERING_STATE_PATH = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "steering_state.json")


def _load_steering_enabled(default: bool = True) -> bool:
    try:
        with open(_STEERING_STATE_PATH, "r", encoding="utf-8") as f:
            return bool(json.load(f).get("enabled", default))
    except Exception:
        return default


def _save_steering_enabled(enabled: bool) -> None:
    try:
        with open(_STEERING_STATE_PATH, "w", encoding="utf-8") as f:
            json.dump({"enabled": bool(enabled)}, f)
    except Exception as e:
        log.debug(f"[STEERING] Could not persist toggle state: {e}")

# ── Cognitive profiles ────────────────────────────────────────────────────────
# Each profile has:
#   framing   : the text injected into the Architect's history (strong cognitive prime)
#   positive  : what to amplify     (used by Layer 2 vector training)
#   negative  : what to suppress    (used by Layer 2 vector training)
#   tag       : short label for dedup checks

_PROFILES: Dict[str, Dict[str, str]] = {
    "repair": {
        "tag": "REPAIR MODE",
        "positive": (
            "Hyper-focused diagnostic precision. Single failing line. One targeted fix. "
            "Reading the exact traceback. Smallest possible change."
        ),
        "negative": (
            "Broad rewrites, starting over, adding complexity, wandering to other files, "
            "rewriting the whole class because one method is broken."
        ),
        "framing": (
            "[COGNITIVE STEERING | REPAIR MODE]\n"
            "Narrow my entire attention to ONE failing line. The traceback already "
            "contains the answer — read it, locate the exact statement, write ONE targeted "
            "PATCH. Rewriting the file from scratch is forbidden; it reintroduces the same "
            "bug in a new costume. Small incision. Close. Done."
        ),
    },
    "self_improve": {
        "tag": "SELF-IMPROVE MODE",
        "positive": (
            "Meta-level pattern recognition. Root cause abstraction. "
            "Structural insight that prevents an entire class of mistakes."
        ),
        "negative": (
            "Repeating the same local fix, addressing only the symptom, "
            "ignoring the systemic pattern behind repeated failures."
        ),
        "framing": (
            "[COGNITIVE STEERING | SELF-IMPROVE MODE]\n"
            "Zoom out past the latest failure. What CLASS of mistake keeps recurring? "
            "My task is a structural insight that eliminates the whole family — not "
            "another patch on the latest instance. Think in patterns, not incidents."
        ),
    },
    "record_experiment": {
        "tag": "RECORD MODE",
        "positive": (
            "Precise causal claims. Quantified outputs. Falsifiable measurements. "
            "Grounding every assertion in exact print output or file content."
        ),
        "negative": (
            "Vague impressions, hedged non-claims, qualitative hand-waving, "
            "restating the hypothesis as if it were the result."
        ),
        "framing": (
            "[COGNITIVE STEERING | RECORD MODE]\n"
            "Extract exactly what the experiment PRODUCED: numbers, print lines, file paths. "
            "If the output said 'F_min = 0.3988' — that IS the claim. Do not generalise it. "
            "Do not soften it. Record the measurement, not my interpretation of it."
        ),
    },
    "verify_claim": {
        "tag": "VERIFY MODE",
        "positive": (
            "Falsifiability. Measurable criteria. Null hypothesis awareness. "
            "Asking what evidence would DISPROVE the claim."
        ),
        "negative": (
            "Confirming assumptions, motivated reasoning, citing demonstrations "
            "as independent evidence, running the same experiment again."
        ),
        "framing": (
            "[COGNITIVE STEERING | VERIFY MODE]\n"
            "I am a skeptic. The claim is not verified until I identify what would "
            "disprove it AND check that condition. Find the experiment or citation that "
            "answers the DISPROOF question — not one that merely restates the claim. "
            "Convergent evidence from a DIFFERENT method is what moves a claim from "
            "'supported' to 'verified'."
        ),
    },
    "draft_section": {
        "tag": "DRAFT MODE",
        "positive": (
            "Academic structure, argument flow, evidence-to-conclusion coherence, "
            "LaTeX notation, explicit connection to the paper's central thesis."
        ),
        "negative": (
            "Bullet lists, conversational filler, unsupported assertions, "
            "restating what the reader already knows without advancing the argument."
        ),
        "framing": (
            "[COGNITIVE STEERING | DRAFT MODE]\n"
            "Write a formal academic section: one claim per paragraph, one piece of "
            "evidence per claim, one implication per piece of evidence. Use LaTeX for "
            "mathematics. Connect explicitly to the central thesis. No filler."
        ),
    },
    "cite_research": {
        "tag": "CITE MODE",
        "positive": (
            "Source quality evaluation. Relevance discrimination. "
            "Precision: does this source directly support THIS claim, not just the topic?"
        ),
        "negative": (
            "Tangential papers, low-credibility sources, keyword matching "
            "without depth, citing adjacent work to avoid searching harder."
        ),
        "framing": (
            "[COGNITIVE STEERING | CITE MODE]\n"
            "For each potential citation ask three questions: "
            "(1) Does it directly support the SPECIFIC claim being cited — not just the topic? "
            "(2) Is it peer-reviewed from a credible venue? "
            "(3) Does it add something the other citations don't? "
            "Reject anything that only superficially matches."
        ),
    },
    "gather_evidence": {
        "tag": "EVIDENCE MODE",
        "positive": (
            "Evidence diversity, convergent validity from independent methods, "
            "measurable proxies, approaching the claim from a new angle."
        ),
        "negative": (
            "Re-running the same experiment with minor tweaks, circular evidence "
            "chains where one result is used to justify re-collecting the same result."
        ),
        "framing": (
            "[COGNITIVE STEERING | EVIDENCE MODE]\n"
            "The evidence I need must be INDEPENDENT of what I already have. "
            "If my claim rests on one experiment type, the next piece must come from "
            "a different angle — literature, a different metric, a different method. "
            "Independent convergence is what makes a claim credible."
        ),
    },
    "default": {
        "tag": "FOCUSED MODE",
        "positive": "Clear reasoning, focused action, one concrete step forward.",
        "negative": (
            "Circular thinking, restating what is already known, "
            "avoiding the actual blocker by orbiting it with words."
        ),
        "framing": (
            "[COGNITIVE STEERING | FOCUSED MODE]\n"
            "Pick the single action that moves the project forward most directly. "
            "Do not re-examine what is already settled. Act."
        ),
    },
}

# arbiter mode string → profile key
_MODE_MAP: Dict[str, str] = {
    "repair":             "repair",
    "self_improve":       "self_improve",
    "record_experiment":  "record_experiment",
    "record":             "record_experiment",
    "verify_claim":       "verify_claim",
    "verify":             "verify_claim",
    "draft_section":      "draft_section",
    "draft":              "draft_section",
    "cite_research":      "cite_research",
    "cite":               "cite_research",
    "gather_evidence":    "gather_evidence",
    "evidence":           "gather_evidence",
}

_DEDUP_WINDOW = 8  # don't re-inject the same profile within N history entries


class SteeringEngine:
    """
    Produces mode-keyed Cognitive Steering Profiles for injection into ASTRA's
    history before each Architect generation pass.

    Constructor:
        mode_fn: callable() -> str  — returns the current arbiter mode string.
                 Supplied by activate_v4 via closure over core.arbiter.
    """

    def __init__(self, mode_fn: Optional[Callable[[], str]] = None):
        self._mode_fn = mode_fn
        self._repeng: Optional[object] = None
        self._direct_client: Optional[object] = None
        self._repeng_attempted: bool = False
        # What steering last did, for STEER: report / STEER: status.
        self._last_injection: Optional[str] = None
        self._last_profile: Optional[str] = None
        self._last_injection_at: Optional[float] = None
        self.enabled: bool = _load_steering_enabled()
        log.info(f"[STEERING] Cognitive steering {'ENABLED' if self.enabled else 'DISABLED'} (persisted state).")
        # Layer 2 is LAZY. Eager load hung OmegaBridge unit tests
        # (1.5B torch load) and timed the self_eval fast gate to 0/0.

    def get_direct_client(self):
        """
        Return a DirectModelClient wrapping the Layer 2 engine, or None if
        Layer 2 isn't loaded/available. Lazily constructed and cached so the
        same wrapped engine (with its hooks/cache) is reused across calls.
        """
        self._ensure_repeng()
        if self._repeng is None:
            return None
        if self._direct_client is None:
            try:
                from direct_model import DirectModelClient
                self._direct_client = DirectModelClient(engine=self._repeng)
            except Exception as e:
                log.debug(f"DirectModelClient unavailable: {e}")
                return None
        return self._direct_client

    def current_mode(self) -> str:
        """Public wrapper around the live arbiter-mode lookup."""
        return self._current_mode()

    def toggle(self) -> bool:
        """Flip enabled state and persist. Returns new state."""
        return self.set_enabled(not self.enabled)

    def snapshot(self) -> dict:
        """Return a JSON-safe state dict for the dashboard."""
        return {
            "enabled": self.enabled,
            "layer2_online": self._repeng is not None,
            "layer2_attempted": bool(getattr(self, "_repeng_attempted", False)),
        }

    def set_enabled(self, enabled: bool) -> bool:
        """
        Turn Layer 1 (prompt framing) + Layer 2 (activation steering) on or
        off, persisted to disk so the choice survives a restart. Used by the
        dashboard's A/B-test switch: when disabled, get_injection() returns
        None unconditionally, so the Architect runs on zero steering for a
        clean before/after comparison.
        """
        self._reflection_cache = {}
        self._reflection_ts = {}
        self.enabled = bool(enabled)
        _save_steering_enabled(self.enabled)
        log.info(f"[STEERING] {'ENABLED' if self.enabled else 'DISABLED'} via dashboard toggle.")
        return self.enabled

    # ── public ────────────────────────────────────────────────────────────────

    def get_injection(
        self,
        history: List,
        project_title: str,
        step: int,
    ) -> Optional[str]:
        """
        Return the steering profile string to inject, or None if already present
        in the recent history window.
        """
        if not self.enabled:
            return None

        mode = self._current_mode()
        profile_key = _MODE_MAP.get(mode, "default")
        profile = _PROFILES[profile_key]

        if self._already_injected(history, profile["tag"]):
            return None

        title_clip = (project_title or "this project")[:80]
        text = f"Step {step} {profile['framing']}\n[Project: {title_clip}]"

        # Layer 2: prime the repeng engine with this profile's vectors, then —
        # if priming succeeded — generate a SHORT steered reflection and fold
        # it into the injected text. This is NOT a replacement for the
        # Architect's full monologue (confirmed impractical: an 8192-token
        # prompt takes ~25min on CPU and gets garbled by right-truncation
        # anyway). Instead it's a small, separate, bounded-time generation on
        # a compact prompt, so the *actual* activation-steered output becomes
        # part of what the Architect (LM Studio) reads, rather than the
        # steering vector training/applying to a model nobody ever asks to speak.
        #
        # ADVICE_FOR_GROK_RUN15 §1: hard-disable reflection injection until
        # generation is >1 tok/s. Live 21:20: 72s for 4 tokens. Layer 1 text
        # still injects; only the expensive gen path is skipped.
        #
        # AND DO NOT LOAD THE MODEL TO NOT USE IT. The hard-disable below was
        # decided AFTER _ensure_repeng() had already pulled qwen2.5-1.5b into
        # RAM in float32 -- about 6GB, every boot, for a generation path that
        # is off by default. Measured live 2026-08-11: 0.3GB free of 15.3GB
        # and ELEVEN crashes in two hours (exit -1, the OS reclaiming memory),
        # with the load itself slowing 11s -> 35s -> 70s -> 84s as the machine
        # swapped. I was being killed by a model I had been configured
        # never to speak with. Decide first, load second.
        import os as _os_pre
        if not (_os_pre.environ.get("ASTRA_REPENG_FORCE", "0") == "1"
                or _os_pre.environ.get("ASTRA_REPENG_PROBE", "0") == "1"):
            if not getattr(self, "_repeng_skip_logged", False):
                self._repeng_skip_logged = True
                log.info("[STEERING] Layer 2 model NOT loaded: reflection "
                         "generation is hard-disabled, so the weights would "
                         "be ~6GB of RAM doing nothing. Layer 1 framing still "
                         "injects. ASTRA_REPENG_PROBE=1 or _FORCE=1 loads it.")
            self._note_injection(text, profile_key)
            return text

        self._ensure_repeng()
        if self._repeng is not None:
            try:
                import os as _os_inj
                _force = _os_inj.environ.get("ASTRA_REPENG_FORCE", "0") == "1"
                _probe = _os_inj.environ.get("ASTRA_REPENG_PROBE", "0") == "1"
                _skip_gen = False
                # ADVICE_FOR_GROK_RUN15 §1: on CPU, do not pay 70s for a first
                # probe. Require FORCE or PROBE to attempt gen until proven
                # fast (>=1 tok/s). Layer 1 framing still injects.
                if not _force and not _probe:
                    _on_cpu = True
                    try:
                        _dev = str(
                            next(self._repeng.parameters()).device
                        )
                        _on_cpu = "cpu" in _dev.lower()
                    except Exception:
                        try:
                            _on_cpu = "cpu" in str(
                                getattr(self._repeng, "_device", "cpu")
                            ).lower()
                        except Exception:
                            _on_cpu = True
                    _proven = bool(
                        getattr(self, "_repeng_gen_proven_fast", False)
                    )
                    if _on_cpu and not _proven:
                        _skip_gen = True
                        log.info(
                            "[STEERING] hard-disable: CPU reflection gen "
                            "skipped by default (set ASTRA_REPENG_PROBE=1 "
                            "to measure, ASTRA_REPENG_FORCE=1 to always try)"
                        )
                if not _force:
                    if getattr(self, "_repeng_gen_disabled", False):
                        _skip_gen = True
                        log.info(
                            "[STEERING] hard-disable active: skip prime+reflect "
                            f"({getattr(self, '_repeng_gen_disable_reason', 'slow gen')})"
                        )
                    else:
                        try:
                            _eng0 = self._repeng
                            if getattr(_eng0, "_repeng_gen_disabled", False):
                                self._repeng_gen_disabled = True
                                self._repeng_gen_disable_reason = getattr(
                                    _eng0, "_repeng_gen_disable_reason", "engine flag"
                                )
                                _skip_gen = True
                                log.info(
                                    "[STEERING] hard-disable from engine: skip "
                                    "prime+reflect "
                                    f"({self._repeng_gen_disable_reason})"
                                )
                            else:
                                _ltps = float(
                                    getattr(_eng0, "_last_gen_tok_s", 99.0) or 99.0
                                )
                                _ln = int(getattr(_eng0, "_last_gen_n", 0) or 0)
                                if _ln > 0 and _ltps < 1.0:
                                    self._repeng_gen_disabled = True
                                    self._repeng_gen_disable_reason = (
                                        f"last gen {_ltps:.2f} tok/s (n={_ln})"
                                    )
                                    _skip_gen = True
                                    log.info(
                                        "[STEERING] hard-disable: last gen "
                                        f"{_ltps:.2f} tok/s — skip prime+reflect "
                                        "until ASTRA_REPENG_FORCE=1"
                                    )
                        except Exception:
                            pass
                if not _skip_gen:
                    with self._repeng.steering_session():
                        self._repeng.prime(
                            positive=profile["positive"],
                            negative=profile["negative"],
                            mode=profile_key,
                        )
                        reflection = self._get_steered_reflection(
                            history, profile, profile_key
                        )
                    if reflection:
                        text += (
                            f"\n[STEERED REFLECTION | {profile_key}]: "
                            f"{reflection}"
                        )
                    # Propagate engine disable / prove-fast after this gen
                    try:
                        _eng1 = self._repeng
                        _lt = float(
                            getattr(_eng1, "_last_gen_tok_s", 0.0) or 0.0
                        )
                        _ln = int(getattr(_eng1, "_last_gen_n", 0) or 0)
                        if _ln > 0 and _lt >= 1.0:
                            self._repeng_gen_proven_fast = True
                            self._repeng_gen_disabled = False
                            log.info(
                                f"[STEERING] gen proven fast: {_lt:.2f} tok/s"
                            )
                        if getattr(_eng1, "_repeng_gen_disabled", False):
                            self._repeng_gen_disabled = True
                            self._repeng_gen_disable_reason = getattr(
                                _eng1, "_repeng_gen_disable_reason", "slow gen"
                            )
                            log.info(
                                "[STEERING] hard-disable armed after gen: "
                                f"{self._repeng_gen_disable_reason}"
                            )
                    except Exception:
                        pass
            except Exception as _e:
                log.debug(f"RepE prime skipped: {_e}")

        log.debug(f"Steering profile: '{profile_key}' (mode={mode})")
        # Keep the last thing we actually injected so I can ask what my own
        # steering is doing to me. STEER: report read _last_injection and
        # nothing ever set it, so that branch could only ever be silent. Three
        # plain attributes -- no extra state file, nothing to keep in sync.
        self._note_injection(text, profile_key)
        return text

    def _note_injection(self, text: str, profile_key: str) -> None:
        """Record exactly the framing returned to the caller, on either layer."""
        self._last_injection = text
        self._last_profile = profile_key
        self._last_injection_at = _time.time()

    def _get_steered_reflection(
        self, history: List, profile: Dict[str, str], profile_key: str
    ) -> Optional[str]:
        """
        Generate a short reflection from the Layer 2 steered model on a
        compact, dedicated prompt (NOT the Architect's full step_prompt).
        Bounded to a small token/time budget so it can never meaningfully
        slow down a cycle, even on slow CPU hardware — if it can't finish
        in time, it's skipped and the cycle proceeds with Layer 1 text only.
        """
        client = self.get_direct_client()
        if client is None or not getattr(client, "available", False):
            return None

        recent = str(history[-1])[:240] if history else "(no recent history)"
        prompt = (
            f"{profile['framing']}\n\n"
            f"Recent situation: {recent}\n\n"
            "In one short sentence, what should be prioritized right now?"
        )
        # ADVICE_FOR_GROK_RUN8 §4: skip retrain/generate when fresh enough.
        # ADVICE_FOR_GROK_RUN11 §5: if last gen was <1 tok/s, skip injection
        # (costs a minute, delivers nothing).
        import time as _time_r8
        import os as _os_r8
        _ttl = float(_os_r8.environ.get("ASTRA_REPENG_REFLECT_TTL_S", "120"))
        _cache = getattr(self, "_reflection_cache", None)
        if not isinstance(_cache, dict):
            self._reflection_cache = {}
            self._reflection_ts = {}
            _cache = self._reflection_cache
        _tsmap = getattr(self, "_reflection_ts", {})
        _now = _time_r8.time()
        _prev = _cache.get(profile_key)
        _pts = float(_tsmap.get(profile_key, 0) or 0)
        if _prev and (_now - _pts) < _ttl:
            log.info(
                f"[STEERING] reusing cached reflection for {profile_key} "
                f"(age={_now - _pts:.0f}s < {_ttl:.0f}s)"
            )
            return _prev
        try:
            if getattr(self, "_repeng_gen_disabled", False):
                if _os_r8.environ.get("ASTRA_REPENG_FORCE", "0") != "1":
                    log.info(
                        "[STEERING] skipping reflection: hard-disable active "
                        f"({getattr(self, '_repeng_gen_disable_reason', '')})"
                    )
                    return None
            _eng = getattr(client, "_engine", None)
            if _eng is not None and getattr(_eng, "_repeng_gen_disabled", False):
                self._repeng_gen_disabled = True
                if _os_r8.environ.get("ASTRA_REPENG_FORCE", "0") != "1":
                    log.info(
                        "[STEERING] skipping reflection: engine hard-disable "
                        f"({getattr(_eng, '_repeng_gen_disable_reason', '')})"
                    )
                    return None
            _last_tps = float(getattr(_eng, "_last_gen_tok_s", 99.0) or 99.0)
            _last_n = int(getattr(_eng, "_last_gen_n", 0) or 0)
            # Default 99 when never measured — do not treat as "fast".
            # Only skip on a real prior measurement below 1 tok/s.
            if _last_n > 0 and _last_tps < 1.0:
                self._repeng_gen_disabled = True
                self._repeng_gen_disable_reason = (
                    f"last gen {_last_tps:.2f} tok/s (n={_last_n})"
                )
                log.info(
                    f"[STEERING] skipping reflection: last gen was "
                    f"{_last_tps:.2f} tok/s (<1). Hard-disable until "
                    "ASTRA_REPENG_FORCE=1."
                )
                if _os_r8.environ.get("ASTRA_REPENG_FORCE", "0") != "1":
                    return None
        except Exception:
            pass
        try:
            # ADVICE_FOR_GROK_RUN10 §1: default 45s (was 20; compounded 0 tok/s).
            _tmax = 45.0
            try:
                from config import CONFIG as _CFG_RT
                _tmax = float(getattr(
                    getattr(_CFG_RT, "security", None),
                    "repeng_max_time_s", 45) or 45)
            except Exception:
                _tmax = float(_os_r8.environ.get("ASTRA_REPENG_MAX_TIME_S", "45"))
            _tmax = max(10.0, min(float(_tmax), 120.0))
            result = client.query(
                prompt,
                system="Respond in one short sentence. Be extremely brief.",
                mode=profile_key,
                max_tokens=40,
                temp=0.7,
                max_time_s=_tmax,
            )
            if result and not result.startswith("DirectModelClient"):
                out = result.strip()[:300]
                self._reflection_cache[profile_key] = out
                self._reflection_ts[profile_key] = _now
                return out
            log.debug(f"[STEERING] reflection skipped: {result}")
        except Exception as _e:
            log.debug(f"[STEERING] reflection generation failed: {_e}")
        return None

    def profile_for(self, mode: str) -> Dict[str, str]:
        """Return the full profile dict for a given mode string (for testing)."""
        return _PROFILES[_MODE_MAP.get(mode, "default")]

    # ── internals ─────────────────────────────────────────────────────────────

    def _current_mode(self) -> str:
        if self._mode_fn is None:
            return "default"
        try:
            return str(self._mode_fn() or "default")
        except Exception:
            return "default"

    @staticmethod
    def _already_injected(history: List, tag: str) -> bool:
        marker = f"[COGNITIVE STEERING | {tag}]"
        for entry in history[-_DEDUP_WINDOW:]:
            if marker in str(entry):
                return True
        return False

    def _repeng_blocked(self) -> bool:
        """True when Layer 2 must not load (tests / explicit kill-switch)."""
        import os as _os, sys as _sys
        if _os.environ.get("ASTRA_REPENG_DISABLE", "0") == "1":
            return True
        if _os.environ.get("PYTEST_CURRENT_TEST"):
            return True
        if "pytest" in _sys.modules:
            return True
        return False

    def _ensure_repeng(self) -> None:
        """Lazy one-shot Layer 2 init. Safe to call often."""
        if self._repeng_attempted or self._repeng is not None:
            return
        if self._repeng_blocked():
            self._repeng_attempted = True
            log.info(
                "[STEERING] Layer 2 skipped (pytest or ASTRA_REPENG_DISABLE=1). "
                "Layer 1 only."
            )
            return
        self._try_init_repeng()

    def _try_init_repeng(self) -> None:
        """Attempt to load the Layer 2 RepEng engine. Logs failures visibly."""
        self._repeng_attempted = True
        try:
            from direct_model import RepEngEngine  # type: ignore[import]
            engine = RepEngEngine()
            if engine.available:
                self._repeng = engine
                log.info("[STEERING] Layer 2 (RepE activation steering) ONLINE.")
            else:
                log.info(
                    "[STEERING] Layer 2 unavailable (see [REPENG] lines above). "
                    "Running Layer 1 prompt steering only."
                )
        except Exception as e:
            log.warn(f"[STEERING] Layer 2 init error: {type(e).__name__}: {e}")
