"""
main.py — Astra's voice-only entry point, wired for the full v3-Ω cortex.

What changed vs. the v2 main.py
-------------------------------
The v2 entry point built Brain with the old signature (`Brain(SYSTEM_PROMPT, state=...,
vessel=..., artificer=...)`) and then late-bound jurist/persona afterwards through the
circular-dependency dance. Every v3 module has since been rewritten to take its
collaborators directly — and an entire predictive cortex (oracle / calibration /
efficacy / counterfactual / loom / omega) has been built on top.

This entry point boots ALL of it, in correct dependency order, with no late-binding
patches. After the imports, every object is constructed exactly once, given everything
it needs at the constructor, and never reassigned. The OmegaBridge (see
omega_bridge.py) is what finally makes the predictive cortex *active* in the dream
cycle — without touching the 52KB of dream.py.

Voice loop is preserved verbatim from the v2 main.py — ears -> participant ->
brain.think() -> mouth — so nothing about how Jasper talks to Astra changes. The
machinery underneath just becomes alive.
"""

from __future__ import annotations

import os
import sys
import threading
import time

os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")

from config import CONFIG
from log import console_print, get_logger

from llm import LLMClient
from state import StateManager
from vessel import Vessel
from affect import AffectManager
from eyes import AstraEyes
from artificer import Artificer
from persona import Persona

# Self-model: trust gate + frontier group
try:
    from interlocutor_trust import InterlocutorTrust as _InterlocutorTrust
    from trust_gate import TrustGate as _TrustGate
    from frontier import FrontierGroup as _FrontierGroup
    _TRUST_FRONTIER_AVAILABLE = True
except Exception as _tfe:
    _TRUST_FRONTIER_AVAILABLE = False
from jurist import Jurist
from reasoner import BackgroundReasoner
from brain import Brain
from dream import Subconscious
from coder import Coder

# v3-Ω predictive cortex
from omega import Omega
from loom import Loom
from counterfactual import CounterfactualDreamer
from curator import Curator
from coping import CopingStrategies
from whisper import Whisper
from compass import Compass
from omega_bridge import activate as activate_bridge
from activate import activate_v4
try:
    from comfy_tool import build_comfy_tool as _build_comfy
except Exception:
    _build_comfy = None


# Hardware / I/O
from ears import AstraEars
from mouth import AstraMouth
from participant import Participant

log = get_logger("MAIN")


def _install_c1_clean_exit() -> None:
    """Gradient C1: record clean sleep on SIGINT/SIGTERM/atexit."""
    try:
        import sleep_ledger as _sl
        root = os.path.dirname(os.path.abspath(__file__))
        _sl.install_clean_exit_handlers(root)
    except Exception as _e:
        try:
            log.warn(f"[sleep_ledger] clean-exit handlers skipped: {_e}")
        except Exception:
            pass



# -------------------------------------------------------------------------------------
# Construction — dependency-ordered, single-pass, no late binding.
# -------------------------------------------------------------------------------------

def _step(label: str) -> None:
    """Diagnostic: print + flush so we can see exactly where a silent exit happened."""
    console_print(f"  [BUILD] {label} ...")


def build_astra():
    """Return a fully-wired, ready-to-think Astra. No globals; everything is local."""
    import traceback
    CONFIG.ensure_dirs()
    log.banner("INITIALIZING ASTRA CORE - v3-Omega")

    try:
        # 1. The substrate
        _step("LLMClient");                 llm = LLMClient()
        _step("StateManager");              state = StateManager()
        _step("Vessel (ChromaDB)");         vessel = Vessel()
        _step("AffectManager");             affect = AffectManager()

        # 2. The body
        _step("AstraEyes");                 eyes = AstraEyes()
        _step("Artificer");                 artificer = Artificer(llm, vessel, state, eyes=eyes)
        _step("Coder (coding cortex)");     coder = Coder(artificer)

        # 3. The cortex
        # Self-model components: interlocutor trust + frontier group
        _itrust = None; _tgate = None; _frontier = None
        if _TRUST_FRONTIER_AVAILABLE:
            try:
                _step("InterlocutorTrust");     _itrust = _InterlocutorTrust()
                _step("TrustGate");             _tgate = _TrustGate(_itrust)
                _step("FrontierGroup");         _frontier = _FrontierGroup(llm=llm)
            except Exception as _e:
                log.warn(f"Trust/frontier init failed (non-fatal): {_e}")
                _itrust = _tgate = _frontier = None

        _step("Persona");                   persona = Persona(
            state, llm, affect=affect,
            interlocutor_trust=_itrust, trust_gate=_tgate, frontier=_frontier,
        )
        _step("Jurist");                    jurist = Jurist(llm)
        _step("BackgroundReasoner");        reasoner = BackgroundReasoner(llm, workspace=artificer.workspace)

        # 4. Conscious loop
        _step("Brain");
        brain = Brain(llm, state, vessel, artificer, persona, jurist, reasoner,
                       affect=affect, coder=coder)

        # 5. Unconscious
        _step("Subconscious (dream.py)");   dreamer = Subconscious(brain)

        # 6. Predictive cortex. Subconscious constructs these organs for tests and
        # alternate entry points; reuse them here so app startup does not fork Omega.
        _step("Omega core")
        omega = getattr(dreamer, "omega", None)
        if omega is None:
            omega = Omega.attach(brain, subconscious=dreamer, affect=affect)
        else:
            brain.omega = omega
            dreamer.omega = omega

        _step("Loom")
        loom = getattr(dreamer, "loom", None)
        if loom is None:
            loom = Loom(vessel, brain.query_lm)

        _step("CounterfactualDreamer")
        counterfactual = getattr(dreamer, "counterfactual", None)
        if counterfactual is None:
            counterfactual = CounterfactualDreamer(
                brain.query_lm, omega.efficacy, oracle=omega.oracle)

        # 6b. Curator — autonomous lesson-writer. Watches recent history, Loom
        #     concepts, and bandit posteriors; promotes durable lessons into
        #     lessons_learned.txt where dream.py's _get_relevant_lessons already
        #     retrieves them into every architect prompt.
        _step("Curator (lesson-writer)");   curator = Curator(llm, vessel, state, omega=omega)

        # 6c. Coping — pattern→action recipes Astra reads in my prompt. Seeded
        #     with seven core strategies; auto-learns new ones from
        #     success-after-failure chains.
        #     The optional affect/persona/eyes accessors below let each
        #     auto-learned strategy carry a "moment-of-birth" snapshot — mood,
        #     traits, project step, and (rate-limited) a webcam frame — so
        #     recall feels grounded in the lived moment, not abstract.
        _step("Coping strategies");         coping = CopingStrategies(
            state, vessel, llm,
            affect=affect, persona=persona, eyes=eyes,
        )
        # Hang on Brain so dream.py can reach self.brain.coping in prompt builds.
        brain.coping = coping
        # Store trust+frontier on brain so dream.py / activate.py reach same instances
        brain.interlocutor_trust = _itrust
        brain.trust_gate = _tgate
        brain.frontier = _frontier

        # 6d. Whisper — Astra's small voice to Jasper. The one channel that
        #     speaks from my side, on my initiative, rate-limited so it stays
        #     rare and meaningful. Writes to notes_to_jasper.txt and into me
        #     own memory so I remember what I said.
        _step("Whisper (note-channel to Jasper)"); whisper = Whisper(vessel, state)
        brain.whisper = whisper

        # 6e. Compass — the reciprocity-based value gate at the Act step.
        #     Implements Jasper's framework: "if I want X, I must extend X."
        #     A small living list of wants I notice about my own life;
        #     the same list, restated as extensions, becomes the gate. Read by
        #     the architect every cycle, just before COMMAND.
        _step("Compass (value gate)");      compass = Compass(state, vessel)
        brain.compass = compass

        # 7. Keystone bridge
        _step("Omega-bridge activate");     bridge = activate_bridge(
                                                subconscious=dreamer, omega=omega,
                                                loom=loom, counterfactual=counterfactual,
                                                curator=curator, coping=coping)

        # 7b. ComfyUI visual cortex
        if _build_comfy is not None:
            try:
                _step("ComfyUI visual cortex")
                _comfy = _build_comfy(brain, CONFIG)
                if _comfy:
                    brain.artificer.set_comfy_tool(_comfy)
            except Exception as _ce:
                import logging; logging.getLogger("MAIN").warning(f"ComfyUI init failed (non-fatal): {_ce}")

        # 8. Voice IO
        _step("AstraMouth (Piper)");        mouth = AstraMouth(piper_path=CONFIG.voice.piper_bin)
        # The actual ears remain wired at boot, but the heavy model/device
        # initialization waits for the existing microphone switch to opt in.
        try:
            import commissioning
            _lazy_ears = not commissioning.allowed('sensing_microphone')
        except ImportError:
            _lazy_ears = False
        except Exception:
            _lazy_ears = True
        _step("AstraEars (Whisper)");       ears = AstraEars(
                                                model_size=CONFIG.voice.whisper_model,
                                                device=CONFIG.voice.whisper_device,
                                                compute_type=CONFIG.voice.whisper_compute_type,
                                                lazy=_lazy_ears)
        _step("Participant");               social_guard = Participant(
                                                wake_name=CONFIG.voice.wake_name,
                                                cooldown_s=CONFIG.voice.cooldown_s,
                                                attention_window_s=CONFIG.voice.attention_window_s)
    except SystemExit as se:
        console_print(f"\n!!! SystemExit raised mid-build: code={se.code}")
        traceback.print_exc()
        raise
    except BaseException:
        console_print("\n!!! Build failed - traceback below:")
        traceback.print_exc()
        raise

    log.banner("ASTRA CORE READY")
    return {
        "brain": brain, "dreamer": dreamer, "omega": omega,
        "bridge": bridge, "loom": loom, "counterfactual": counterfactual,
        "mouth": mouth, "ears": ears, "social_guard": social_guard,
    }


# -------------------------------------------------------------------------------------
# The voice loop — preserved 1:1 from v2 main.py, so user-facing behaviour is unchanged.
# -------------------------------------------------------------------------------------

def run_voice_loop(parts: dict) -> None:
    brain = parts["brain"]
    dreamer = parts["dreamer"]
    mouth = parts["mouth"]
    ears = parts["ears"]
    social_guard = parts["social_guard"]

    last_interaction_time = time.time()
    log.info("Voice engine listening.")

    while True:
        start_time = time.time()
        user_input = ears.listen()

        if user_input:
            intent = social_guard.should_respond(user_input)

            if intent == "EXIT":
                console_print(f"[YOU]: {user_input}")
                mouth.speak("Goodbye, Jasper. Shutting down.")
                sys.exit()

            elif intent == "YES":
                console_print(f"[YOU]: {user_input}")
                social_guard.last_spoke_ts = time.time()
                last_interaction_time = time.time()
                response, status = brain.think(user_input)
                console_print(f"[ASTRA]: {response}")
                mouth.speak(response)

            elif intent == "CONFUSED":
                console_print(f"[YOU]: {user_input}")
                msg = "Pardon? Were you speaking to me?"
                console_print(f"[ASTRA]: {msg}")
                mouth.speak(msg)

        else:
            # Idle -> trigger one dream cycle. The Ω-bridge handles the cortex.
            idle = time.time() - last_interaction_time
            try:
                import commissioning
                _dream_allowed = commissioning.allowed('bounded_autonomy')
            except ImportError:
                _dream_allowed = True
            except Exception:
                _dream_allowed = False
            if (_dream_allowed and idle > CONFIG.dream.idle_seconds_before_dream
                    and not dreamer.is_dreaming):
                log.info("Silence detected — spawning dream cycle.")
                threading.Thread(target=dreamer.run_cycle, daemon=True).start()
                last_interaction_time = time.time()

        # Tick regulation
        elapsed = time.time() - start_time
        if elapsed < 1.0:
            time.sleep(1.0 - elapsed)


def main() -> None:
    parts = build_astra()
    activate_v4(parts)  # wire v4 Arbiter, sanitizer, honesty, foresight, steering, trust
    try:
        run_voice_loop(parts)
    except KeyboardInterrupt:
        log.banner("ASTRA GOING OFFLINE")
        sys.exit()


if __name__ == "__main__":
    main()
