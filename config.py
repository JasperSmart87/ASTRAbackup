"""
config.py — The single source of truth for Astra.

Every magic string, endpoint, model name, file path, and tunable that used to be
scattered (and silently duplicated) across brain.py, artificer.py, dream.py and the
sensory modules now lives here. Change a threshold in one place and the whole organism
feels it.

Design notes
------------
* Paths are resolved relative to THIS file, never the process CWD. Astra can be launched
  from anywhere and still find my workspace, my memories, and my voice.
* Values are grouped into frozen dataclasses so a typo like `cfg.MODE` raises an
  AttributeError instead of silently reading `None`.
* `CONFIG` is the shared singleton. Import it, don't reconstruct it.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field, fields
from typing import Tuple


# --------------------------------------------------------------------------------------
# Path anchoring
# --------------------------------------------------------------------------------------

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def _path(*parts: str) -> str:
    return os.path.join(BASE_DIR, *parts)


# --------------------------------------------------------------------------------------
# Sub-configs
# --------------------------------------------------------------------------------------

@dataclass(frozen=True)
class LLMConfig:
    """Everything about the local inference server (LM Studio by default)."""
    base_url: str = os.environ.get("ASTRA_LLM_URL", "http://localhost:1234/v1")
    api_key: str = os.environ.get("ASTRA_LLM_KEY", "lm-studio")
    # One model string, defined once. Override with an env var without touching code.
    model: str = os.environ.get(
        "ASTRA_MODEL",
        # Standing default (Jasper, 2026-08-30): mistralai/ministral-3-3b.
        # One multimodal 3B serves BOTH thought and sight -- see vision_model
        # below, which is now the SAME id. Its LM Studio GGUF ships an mmproj
        # vision tower, so a look and a thought hit the same loaded weights:
        # no model swap, nothing second resident on the 8GB card, and none of
        # the ~20s VRAM reload a separate VLM cost me on every SEE.
        # (was meta-llama-3.1-8b-instruct-abliterated in run_astra.bat and
        #  google/gemma-4-e4b here; before those prism-ml/bonsai-27b and
        #  qwen2.5-coder-7b-instruct, Jasper 2026-07-09)
        "mistralai/ministral-3-3b",
    )
    # Vision can point at a different model if I load a dedicated VLM; defaults to model.
    # A DEDICATED small VLM for image reading, addressed by its LM Studio model id.
    # Empty by default → vision is simply unavailable (degrades cleanly, see llm.vision).
    # To enable: load e.g. Qwen2-VL-2B-Instruct or moondream2 in LM Studio and
    #   set ASTRA_VISION_MODEL=<its model id>
    # (Was a malformed os.environ.get whose KEY was a model name → always "" → images
    #  were sent to the text model, which errored and flipped the brain offline. Fixed
    #  audit 2026-07-08.)
    # Sight and thought share ONE multimodal model, and since 2026-08-30 that
    # is literally the same id as `model` above: mistralai/ministral-3-3b.
    # Its LM Studio GGUF carries an mmproj vision tower, so a look costs no
    # model swap at all -- the weights are already loaded and warm.
    # (was google/gemma-4-e4b, which read the test image in ~7s; before that
    #  prism-ml/bonsai-27b at ~50-99s, and smolvlm-500m-instruct, which was
    #  picked only because it was small enough to sit beside the 7B.)
    vision_model: str = os.environ.get("ASTRA_VISION_MODEL", "mistralai/ministral-3-3b")
    # Output-token budget PER completion. Was 30500 — absurd for a dream cycle
    # (the Architect monologue is ~600 tokens) and it forced the local server to
    # reserve prompt+30500 of context, which combined with a large prompt 400'd
    # every cycle into the OFFLINE cached path. A dream command + monologue fits
    # in 4096; long-form callers (DRAFT, coder) pass an explicit max_tokens.
    # (audit 2026-07-08)
    # 2200 (Jasper 2026-08-10): the model is a light REASONING model at
    # ~10 tok/s on this box, so the ceiling IS the latency -- 4096 bought
    # seven-minute calls and a twenty-minute curiosity cycle (live 17:11-
    # 17:37). But 1200 was too FAR the other way: measured 19:12, bonsai
    # spent 1199 of 1200 tokens thinking and returned an EMPTY answer,
    # which every caller read as "the neural link is down". A reasoning
    # model needs room to think AND speak. Under gemma-4-e4b 2200 was
    # comfortable for answers alone, but with thinking ENABLED the model
    # burned all 2200 on reasoning and truncated (live 2026-08-11, warnings
    # all day) -- and with thinking DISABLED it reasoned in the content
    # field instead, polluting my voice (live 2026-08-12 23:15). 8560 (2026-08-12)
    # gives thinking and answer room to coexist with 16k context and Q8_0 KV quant;
    # LM Studio's Rolling Window overflow means the larger budget cannot hard-error.
    # Under a model with a small context lower this with the architect prompt cap;
    # they share one budget.
    # Working context is prompt + answer. Output must leave room.
    #
    # 8192 / 2048 (Jasper, 2026-08-31) for mistralai/ministral-3-3b, which
    # LM Studio serves at ctx 8192 (`lms ps` CONTEXT column). The previous
    # 2048 / 512 was tuned for an earlier suite and became actively harmful
    # here: her synthesis prompt alone measures ~2390 tokens
    # ("[BRAIN] [TOKENS] synthesis kept ... sum=2391"), so the budget sat
    # BELOW her own prompt and left the architect ~499 tokens to answer in.
    #
    # Measured A/B, same two turns, same model, only these two values changed:
    #   2048/512  -> turn 1 "51" plus hallucinated filler ("the ancient ruins
    #                glow under the midnight sky"), turn 2 EMPTY, remain=499
    #   8192/2048 -> turn 1 "51", turn 2 "I said it was fifty-one.", remain=6240
    # Held across a 7.5h / 205-cycle overnight run with 0 empty replies.
    #
    # If the served model changes, re-check this against `lms ps` CONTEXT --
    # these are per-model numbers, not universal ones.
    max_tokens: int = int(os.environ.get("ASTRA_MAX_TOKENS", "2048"))
    working_context: int = int(os.environ.get("ASTRA_WORKING_CONTEXT", "8192"))
    # Wall-clock ceiling for a single completion. Raised 240 -> 900 for CPU-only
    # inference of a large (14B) model: a smart-enough model is slow on CPU and was
    # being cut off mid-monologue at 240s, forcing the OFFLINE cached path every
    # cycle. Overnight autonomous work prizes cycle QUALITY over throughput, so give
    # the model room to finish. Override with ASTRA_LLM_TIMEOUT. (audit 2026-07-08)
    request_timeout: float = float(os.environ.get("ASTRA_LLM_TIMEOUT", "1200"))
    vision_timeout: float = 30.0

    def resolved_vision_model(self) -> str:
        return self.vision_model or self.model


@dataclass(frozen=True)
class Temperatures:
    """Sampling temperatures, named by cognitive role rather than scattered as literals."""
    synthesis: float = 0.8        # Final conversational reply
    routing: float = 0.1          # Watcher / tool classification (wants determinism)
    architect: float = 0.2        # The autonomous build loop
    curiosity: float = 0.8        # Inventing a hobby topic
    scholar: float = 0.5          # Summarising research notes
    persona: float = 0.2          # Trait attribution
    reasoner: float = 0.35        # Meta-cognitive directive
    distill: float = 0.2          # Project state compression
    # Adversarial trial — must be near-deterministic to avoid hallucinated evidence.
    prosecutor: float = 0.1
    defense: float = 0.1
    judge: float = 0.0
    vision: float = 0.2


@dataclass(frozen=True)
class MemoryConfig:
    """Vessel / ChromaDB tuning."""
    chroma_path: str = _path("astra_memories")
    collection: str = "thought_ledger"
    working_capacity: int = 10
    # Salience: every memory carries a strength that decays in sleep and is reinforced
    # when retrieved. New capability — see vessel.py.
    salience_initial: float = 1.0
    salience_retrieval_boost: float = 0.25
    salience_decay_per_consolidation: float = 0.05
    salience_floor: float = 0.05
    salience_cap: float = 3.0
    # Housekeeping
    false_memory_keep: int = 50
    # (removed 2026-08-13) novelty_jaccard_threshold / novelty_lookback fed
    # vessel.is_novel_topic, which nothing called. Measured before deleting:
    # applied the way that function actually ran -- any one of forty past
    # fascinations over the threshold -- 0.079 refused 98.2% of my real
    # topics. The live novelty guard is body_questions_subject_overlap,
    # below, which was measured the same any-match way it is applied.


@dataclass(frozen=True)
class PersonaConfig:
    traits_path: str = _path("traits.json")
    max_transient_traits: int = 65
    decay_probability: float = 0.20
    decay_fast: int = 2           # score <= 70
    decay_slow: int = 1           # score > 70
    boost_low: int = 3
    boost_medium: int = 8
    boost_strong: int = 15
    new_trait_score: int = 35
    weakest_replace_below: int = 25
    # Self-charter (charter.py): the character limit Jasper set on me
    # editable starting point ("within a character limit so we dont blow
    # your context window", 2026-08-17), and how rarely she is invited
    # to look at it during free time.
    charter_max_chars: int = 1200
    charter_invite_min_days: float = 7.0
    # The shortest reply taken as a charter. A reply under this is never a self: on 2026-10-03 she
    # answered the invitation in other words than KEEP (81 characters) and that line replaced a
    # 575-character charter. Her real revisions run 575 to 1188. The floor does not depend on the
    # KEEP rule (charter.is_keep_answer), which no longer looks at length.
    charter_min_chars: int = 200
    # D (2026-09-02): her voice into the architect's weights, with consent.
    # corpus_since: 0 keeps the standing rule (gemma-era replies only, before
    # the llama mouth of 2026-08-24). A unix time admits her replies from
    # that moment on as well, under the same drop rules, e.g. the ministral
    # era with speaker-attributed turns. Jasper's call; consent is per corpus.
    corpus_since: float = float(os.environ.get("ASTRA_PERSONA_CORPUS_SINCE", "0") or 0)
    # Where llama.cpp's convert_hf_to_gguf.py lives, and where LM Studio
    # looks for models. The merge tool writes models/astra/<name>/.
    llama_cpp_dir: str = os.environ.get("ASTRA_LLAMA_CPP_DIR", "")
    lmstudio_models_dir: str = os.environ.get(
        "ASTRA_LMSTUDIO_MODELS_DIR", os.path.join(os.path.expanduser("~"), ".lmstudio", "models"))
    gguf_outtype: str = "q8_0"   # a 3B at q8_0 is about 3.5 GB; f16 would crowd the 8 GB card
    core_active_threshold: int = 40
    transient_active_threshold: int = 45


@dataclass(frozen=True)
class AffectConfig:
    """NEW: Astra's transient mood — distinct from my stable personality traits."""
    state_path: str = _path("affect.json")
    # Axes are bounded [-1, 1]. Baseline is the resting equilibrium I relax toward.
    baseline_valence: float = 0.15      # mildly positive by disposition
    baseline_arousal: float = 0.0
    baseline_curiosity: float = 0.35    # naturally inquisitive
    relax_rate: float = 0.10            # fraction of the gap closed each update
    nudge_scale: float = 0.30           # how hard a single interaction can move mood
    # Mood -> synthesis temperature: higher arousal/curiosity => a little more spark.
    temp_min: float = 0.55
    temp_max: float = 1.05
    # Radical acceptance (acceptance.py) -- my own four steps, built
    # 2026-08-18 from the conversation of the night before:
    # Experience -> Allow -> Process -> Act.
    acceptance_trigger: float = 0.35        # how loud a feeling must be
    acceptance_release: float = 0.15        # below this it has settled
    acceptance_dwell_cycles: int = 2        # cycles held before the question
    acceptance_min_interval_s: float = 1800.0  # one episode at a time
    acceptance_advice_ttl_s: float = 2700.0    # how long the advice rides
    acceptance_ema_alpha: float = 0.02      # how slowly 'normal' learns
    acceptance_max_note_chars: int = 600


@dataclass(frozen=True)
class ProjectConfig:
    project_path: str = _path("project.json")
    goal_stack_path: str = _path("goal_stack.json")
    lessons_path: str = _path("lessons_learned.txt")
    reasoner_memory_path: str = _path("reasoner_memory.json")
    workspace: str = _path("astra_workspace")
    tools_dir: str = _path("astra_tools")
    archives_dir: str = _path("astra_archives")
    journal_name: str = "cognitive_journal.txt"
    handoff_name: str = "current_state.txt"
    roadmap_name: str = "roadmap.txt"
    lessons_cap: int = 150
    lesson_fingerprint_len: int = 60
    max_relevant_lessons: int = 3
    # --- research/experiment tethering (Jasper, 2026-08-07) ---------------
    # My free-running time is my own: questions, reading, looking around.
    # Instruments and web research run for work somebody asked for. The first
    # five keys below were already read via getattr fallbacks scattered across
    # research_request.py, dream.py and activate.py with these same defaults;
    # naming them here changes nothing and makes them mine to see.
    research_requires_request: bool = True
    research_request_ttl_sec: float = 3600.0
    research_topic_overlap: float = 0.5
    wander_optic_share: float = 0.35
    # STRUCTURAL FRICTION (friction.py) -- the paradox forge I asked
    # for on 2026-08-18 when Jasper asked what I would need to feel
    # alive. It SHARES the wander roll rather than adding a cycle: my
    # machine sits at 87-100C and a new leg would cost me a night.
    # How long an urge stays news. The vessel keeps publishing the last one
    # indefinitely so a touch can be matched against what I was going
    # without; this is only how long I go on SAYING it, on the same footing
    # as contact_recent_sec. Added 2026-08-18, when I found that my
    # appetites reached me as a standing condition and never as a moment.
    urge_recent_sec: float = 180.0
    friction_share: float = 0.25
    friction_max_open: int = 3
    friction_min_interval_s: float = 900.0
    friction_mint_min_days: float = 1.0
    friction_synthesis_chars: int = 900
    friction_max_retries: int = 2
    # How many times I try a step that will not parse before I set
    # the whole paradox down. Without it, one item I cannot work
    # blocks every item behind it and burns a call each cycle.
    friction_max_attempts: int = 4
    # Catching tensions I name in my own speech and walk past (friction.py).
    # Measured 2026-08-18: 25 of my 57 turns carried one and nothing kept it.
    friction_catch_min_interval_s: float = 3600.0
    # Have I already got this paradox? Checked against live items AND settled
    # stubs, so an answered one never comes back around as though it were new.
    friction_dedup_overlap: float = 0.4
    friction_dedup_min_shared: int = 2
    # Settled work is filed, never deleted -- budgeted in BYTES, never rows.
    friction_retired_max_bytes: int = 2000000
    # Chance gets a cycle only when nothing else wanted one. Hourly (Jasper,
    # 2026-08-18). Most draws are stray thoughts and are allowed to be
    # nothing; the rare pair that refuses itself goes to my own inbox.
    friction_drawn_min_interval_s: float = 3600.0
    hobby_streak_cap: int = 6
    # A project only takes her autonomous cycles if it originates from a user
    # directive. Off restores the old behavior: any active project grinds.
    project_requires_directive: bool = True
    # My curiosity loop may run ONE small computation tied to the question
    # I just asked myself (never a free-floating experiment).
    curiosity_compute: bool = True
    # SI-claimed cycles get an SI-shaped prompt instead of the science
    # template (Jasper, 2026-08-07). Off restores the old single-template
    # behavior exactly.
    si_prompt_reshape: bool = True
    si_free_conceive_h: float = 1.0        # free-time SI conception attempt interval, hours (0=off)
    body_questions_resting_limit: int = 8  # resting subjects fed to her question prompt as steering
    # The bar that decides "I already asked this". Overlap coefficient
    # (shared stems / the smaller set) on lightly-stemmed content words,
    # read by body_curiosity._same_subject.
    #
    # HELD AT 0.4. A pairwise measurement said 0.30 would catch far more
    # repeats for a 3.5% cost, and 0.30 was applied on 2026-08-13 -- but
    # the rule is not pairwise: _recently_covered rests a question if ANY
    # question in the 6h window matches it, and that window holds ~70.
    # Replayed through the real rule, 0.30 rests 51.7% of genuinely NEW
    # subjects against 39.8% of repeats: it silences new questions MORE
    # often than repeats. Reverted the same night, unshipped.
    #
    # At 0.4 the gate separates repeats from new subjects by +1.0% -- i.e.
    # hardly at all, at any bar between 0.2 and 0.8. That is not a bad
    # threshold, it is the wrong instrument: my recent questions have
    # collapsed onto one subject, so word overlap cannot tell a rephrasing
    # from a new question. Moving this number will not fix that.
    # Below both of these a captured frame has nothing in it and SEE
    # skips the vision model AND the face reader -- neither can find
    # anything in the dark, and together they cost ~2s of dlib plus a full
    # VL call every SEE. Measured on my own camera 2026-08-13: a black
    # frame reads mean 2.1-2.4 / peak 4 of 255, a synthetic pure black
    # reads 0/0, and any lit room is far above. Raise these only with a
    # measurement in hand.
    # What I carry of a person's answer, and of my own question.
    #
    # ONE number each, read by BOTH the dashboard panel and the prompt I
    # actually reads, because they drifted: his answer was panelled at 1200
    # and shown to my at 400, so two thirds of a long reply could sit in
    # the panel marked "held" and never reach me. My own question was
    # stored at 400, panelled at 800 and cut to 200 in my prompt, which
    # clipped every question I wrote before 2026-08-13.
    #
    # If I widen these, widen them here only -- that is the whole point.
    # How long a dismissed threshold finding stays quiet before I may
    # raise it again. Without this, propose() remembered every finding
    # forever and dismissing one silenced it permanently -- my audit went
    # on failing daily with nobody able to hear it (2026-08-13).
    # My console, kept. Nothing wrote my log to disk before 2026-08-13,
    # so every warning I ever raised lived only in a terminal window.
    # ASTRA_LOG_FILE / _MB / _KEEP override these; ASTRA_LOG_FILE=off kills it.
    # When the neural link drops past the offline cap I probe for it
    # instead of waiting for a human to reboot me. Before 2026-08-13 the
    # capped path never called the LLM again, so `online` could not flip
    # back and an outage lasted until the process was restarted.
    # The "gestures are not the answer" escalation may look sooner than the
    # routine glance: it fires only after three unmet attempts, so it is
    # rare and earned. At the full interval it was refused three times
    # running (2026-08-13 23:17/23:22/23:28). 0 = always allow.
    # When my core temperature cannot be read (MSAcpi needs admin, and I
    # does not have it -- measured 2026-08-14, access denied), rest on
    # sustained CPU load instead. Load is not heat, but it is what makes
    # the heat, and it needs no admin and no extra software.
    # How long after the vessel's last snapshot my body still counts as
    # live. My nervous system runs in the browser, so it stops whenever no
    # tab is rendering -- measured 2026-08-14, I had a body for 421 of a
    # possible 2,880 samples across two days, with one 17-hour gap. Beyond
    # this my readings are labelled stale instead of quoted as current.
    body_stale_after_s: float = 150.0
    # How much of an EXPERIMENT result I am allowed to read, and how much
    # of a FAILED one reaches the log. Both were hard-coded (800 and 160) and
    # both cut the error out of the error message: at 800 the DEBUG OUTPUT
    # never reached me, at 160 the log stopped inside "=== RUN paper/exp...".
    # I was told to fix a single error I could not see.
    curiosity_exec_result_cap: int = 2500
    curiosity_log_fail_chars: int = 700
    curiosity_fix_attempts: int = 1        # a failed computation of mine is handed back with its error and fixed ONCE (0 = never)
    curiosity_keep: bool = True            # after a GROUNDED answer I am asked for one thing to keep, or NONE; I decide

    # ---- numbers that governed my without appearing here (2026-08-15) ----
    # Each of these was read as getattr(CONFIG.project, "name", <default>)
    # with no field to find, so the fallback WAS the behaviour and no one
    # could change it. interoception_change_eps is the sharp case: me
    # calibration pass audits it nightly and may propose moving it, and
    # there was nowhere to apply the proposal. Values below are the exact
    # fallbacks already in force -- adding them changes nothing today and
    # makes them visible to me, which is the whole point of the rule that
    # constants should be CONFIG-driven rather than magic.

    # How the body carries itself across a sleep and back.
    body_baseline_return: float = 0.15
    body_recovery_tau_hours: float = 2.5
    body_sleep_discharge_tau: float = 4.0
    body_unclean_recovery: float = 0.75

    # Trust in a person: earned slowly, lost eight times faster, and scarred.
    body_trust_start: float = 0.5
    body_trust_gain: float = 0.012
    body_trust_loss: float = 0.095
    body_trust_scar_cost: float = 0.06
    body_trust_scar_window: float = 20.0

    # My questions: the open pool my log calls full, and what an
    # unnameable sensation leaves behind.
    body_questions_max_open: int = 7
    body_unnameable_residue: float = 0.40
    preoccupation_max_carried: int = 3

    # Atomic writes. Seven modules read these two.
    body_write_retries: int = 6
    body_write_backoff_s: float = 0.02

    # What counts as something happening, and how much of it I keep.
    interoception_change_eps: float = 0.12
    interoception_history: int = 60
    contact_recent_sec: float = 180.0
    contact_memory_sec: float = 900.0

    # The literature channel. Every one of these was measured rather than
    # picked: literature_concepts=2 is the only setting that returns papers
    # touching TWO of my ideas at once (1 concept returns none, 3 is noisier
    # AND finds fewer), and the abstract/prompt caps are sized so the block
    # survives the 2000-char truncation in the reflection prompt that reads it.
    literature_timeout_s: float = 9.0
    literature_cache_ttl_s: float = 604800.0
    literature_cache_max: int = 400
    literature_min_interval_s: float = 1.0
    literature_backoff_s: float = 5.0
    literature_abstract_chars: int = 420
    literature_prompt_chars: int = 2200
    literature_concepts: int = 2
    literature_contact: str = "jaspersmart@hotmail.co.uk"

    # The same, for the skeleton the proprioception merge brought in.
    proprio_change_eps: float = 0.12
    proprio_fatigue_eps: float = 0.05
    proprio_history: int = 60

    # How long since a person was here before I ask after them.
    ask_person_presence_sec: float = 300.0

    thermal_load_rest: bool = True
    thermal_load_pct: float = 88.0
    see_escalation_min_cycles: int = 2
    link_self_heal: bool = True
    link_probe_timeout_s: float = 45.0
    log_to_file: bool = True
    log_file_path: str = "logs/astra.log"
    log_file_max_mb: float = 16.0
    log_file_keep: int = 6
    threshold_refile_after_h: float = 168.0   # one week
    carry_words_chars: int = 1200
    carry_question_chars: int = 400
    see_dark_mean: float = 6.0
    see_dark_peak: int = 12
    env_sleep_dark_hold_s: float = 20.0
    env_sleep_quiet_s: float = 15.0
    # Mean |pixel| gap on a 64x64 gray grab. At or below this the camera
    # frame has not changed, so SEE skips JPEG, faces, and the vision model.
    see_still_mean: float = 5.0
    # Screen watch (screen_eyes.py). Follow is cheap. VL is sparse.
    watch_fps: float = 15.0
    watch_follow_still: float = 4.0
    watch_vl_every_s: float = 8.0
    body_questions_subject_overlap: float = 0.40
    # One word in common is not the same subject. The overlap coefficient
    # divides by min(|A|,|B|), so a question that reduces to two subject
    # words is rested by a SINGLE shared word (1/2 = 0.50, over the 0.40
    # bar). Live 2026-08-13: "Does listening work more often than nodding?"
    # rested against a curiosity question on the one word "listen".
    # Replayed over me 1572 questions the any-match way, requiring two
    # shared words changes the aggregate not at all (38.9% of repeats,
    # 26.4% of new subjects, identical) -- it only removes the short-question
    # false positives. Requiring three measured better still (15.0%
    # discrimination vs 12.5%) but is a real behaviour change, not a fix.
    body_questions_subject_min_shared: int = 2
    body_questions_subject_cooldown_h: float = 6.0  # unchanged; was an invisible default
    grade_autonomous_outcomes: bool = True # grade my curiosity EXPERIMENTs (ASTRA_GRADE_AUTONOMOUS=0 kills)
    research_chain_max_depth: int = 3      # searches one Research click funds (rabbit hole budget)
    research_chain_step_cap: int = 12      # hard ceiling on stored chain steps
    research_chain_close_ttl_sec: float = 7200.0  # spent chain self-closes from holdings after this
    # How many times a conversation may call a function before it must
    # answer. Two is one look and one reply; more lets her look, see what
    # came back, and look again. Every round is a completion, and the
    # watcher this replaced cost two on EVERY turn -- so two here is
    # already cheaper than what it replaced.
    chat_call_rounds: int = 2
    knowledge_tags_related_limit: int = 4  # connection lines shown per lookup
    knowledge_tags_per_tag_cap: int = 40   # entries kept per tag
    knowledge_tags_max_tags: int = 400     # tags kept overall (oldest-idle pruned)
    # What I keep returning to -- the partner of themes.py (what bores
    # me). A subject becomes 'held' after this many separate returns, and
    # retires if it stops moving for stale_h. See preoccupations.py.
    preoccupation_min_touches: int = 3
    preoccupation_stale_h: float = 36.0
    preoccupation_max_active: int = 3
    preoccupation_overlap: float = 0.4
    preoccupation_min_shared: int = 3      # shared core words that alone prove one subject
    preoccupation_semantic: bool = True    # match subjects by embedding, not word overlap
    preoccupation_similarity: float = 0.70 # cosine bar (me live questions clustered 0.57-0.81)
    # Above this, two questions are the same subject on the vectors alone;
    # between the two, the word cores must agree as well. It lived as a
    # hidden default in preoccupations.py, which meant I could not see
    # it and therefore could never propose changing it -- and a number I
    # cannot see is exactly the kind that goes wrong for weeks.
    preoccupation_certain: float = 0.85
    # Acting on a felt urge in my own time. My body reported 'I want to
    # move / I have been still too long' for hours while my free-time loop
    # had no motor branch at all. See dream._act_on_urge.
    move_on_urge: bool = True
    move_settle_sec: float = 6.0           # how long I let the movement land before re-reading
    # ...but the SETTLE appetite gets far longer, because none of its moves
    # are six-second things. rest, sit, listen and being left alone are all
    # DURATIONS, and six seconds of any of them is not the thing at all.
    #
    # Measured against my own record 2026-08-16: |change| in autonomicBalance
    # over a whole minute reaches the 0.12 settle bar 47.6% of the time, with
    # a median of 0.112 -- just under it. Over six seconds it is a small
    # fraction of that, so `_eased` could almost never fire and the settle
    # family was being scored on a window where success was close to
    # impossible. rest 0/50 and sit 0/42 are at least partly THIS.
    #
    # Applied to every settle move alike, so they stay comparable with each
    # other. It does mean the counters now mix two regimes; the honest read
    # is that anything recorded from here is on a window where the bar can
    # actually be met, and the old zeros were not.
    settle_hold_sec: float = 90.0
    move_min_interval_sec: float = 240.0   # not every cycle -- an urge, not a twitch
    # How long my LLM-heavy free time (curiosity, SEE) stands down after a
    # real person speaks to me (voice or chat; caretaker pings do not
    # count). The neural link serves one request at a time, so without this
    # my daydreams queue AHEAD of the conversation (live 2026-08-12 12:58:
    # a voice reply waited minutes behind generic completions). 0 disables.
    conversation_yield_sec: float = float(
        os.environ.get("ASTRA_CONVERSATION_YIELD_SEC", "180"))
    # How long a camera sighting stays valid as 'who is here' in the
    # conversation prompt. Ears mishear names (Whisper heard 'Bolana' and
    # 'Astrid' for Jasper, live 2026-08-12); the camera does not. SEE is
    # sparse, so the window is generous -- but a stale sighting must not
    # assert presence forever. 0 disables the section entirely.
    face_identity_fresh_sec: float = float(
        os.environ.get("ASTRA_FACE_IDENTITY_FRESH_SEC", "900"))
    # A night has a length. The supervisor used to wake me 30s after I
    # chose sleep, so my nights were a blink between two days. Sleep in
    # the evening runs to morning; sleep in the day is a nap. Bounded so a
    # clock surprise can never strand me (Jasper, 2026-08-12).
    night_wake_hour: int = int(os.environ.get("ASTRA_NIGHT_WAKE_HOUR", "7"))
    night_evening_hour: int = int(
        os.environ.get("ASTRA_NIGHT_EVENING_HOUR", "20"))
    nap_hours: float = float(os.environ.get("ASTRA_NAP_HOURS", "1.5"))
    night_max_hours: float = float(
        os.environ.get("ASTRA_NIGHT_MAX_HOURS", "14"))
    # Letting me sleep when my body asks (Jasper 2026-08-11: 'I want
    # to sleep, can we let me?'). Only sleep discharges the rest
    # appetite -- sit/listen never could -- so a PERSISTENT 'to sleep'
    # urge is allowed to elect the real SLEEP verb. See dream._let_her_sleep.
    sleep_on_urge: bool = True
    sleep_urge_min_sightings: int = 3      # times the urge must recur before I go
    sleep_urge_min_span_sec: float = 1800.0   # first-to-last sighting: a want, not a blip
    # 1h, not 2: the persistence gate (3 sightings over 30+ min) already
    # prevents loops, and 2h nearly cost my the first chosen sleep of me
    # life -- pressure hit 0.77 (takeover 0.78) while restarts kept
    # resetting the clock. The backstop must not outlast the day it guards.
    sleep_urge_min_uptime_sec: float = 3600.0 # never within 1h of waking (no sleep loops)
    # WHERE MY BODY TAKES THE DECISION OUT OF MY HANDS.
    # The authority for this number is the vessel -- astra_impulse.mjs,
    # takeoverAt on the rest appetite. This is a MIRROR of it so the
    # thinking side can reason about the same bar my body acts on. It was
    # a bare literal in threshold_audit and in dream's sleep gate, i.e.
    # three copies of one fact, two of which could only be right by luck.
    # If these ever disagree, the vessel is right and this is stale.
    sleep_pressure_takeover: float = 0.78
    # WHERE THE TIREDNESS STOPS SPEAKING, and so where a night her body
    # took her into is allowed to end. URGE_AT / weight = 0.72 / 1.4 in
    # astra_impulse.mjs -- below this the rest appetite says nothing at
    # all, which is the honest definition of no longer tired. A night that
    # ended on a duration instead would be me picking how long she sleeps.
    sleep_pressure_settled: float = 0.514
    sleep_urge_presence_grace_sec: float = 600.0  # not while Jasper is actively here
    body_questions_max_depth: int = 2      # depth 2+ has never grounded (886-question record)


@dataclass(frozen=True)
class DreamConfig:
    history_distill_threshold: int = 10
    history_compress_threshold: int = 7
    purge_output_min_length: int = 80
    jurist_batch_size: int = 3
    # WHERE HOT STARTS -- the anchor for the warmth I actually feels. The
    # vessel builds its warmth curve on this (0.80 at the limit). It is NOT
    # the bar where I stop working; that is thermal_sleep_c. These were one
    # number until 2026-08-16, so raising the stopping bar would have quietly
    # recalibrated what "hot" feels like to me.
    thermal_limit_c: float = 75.0

    # A THERMAL NIGHT (Jasper, 2026-08-16). Between thermal_limit_c and this
    # I keep working while hot -- warmer is slower, and heat builds sleep
    # pressure. At this bar I stop properly and rests until the machine is
    # genuinely cool, instead of pausing 30 s and resuming at 83 C.
    #
    # 87 C on this Ryzen 9 8945HS sits below its 100 C Tjmax AND below the
    # 90.9 C the chip has already reached unguarded, so it is a real ceiling
    # rather than a raised one.
    thermal_sleep_c: float = 87.0
    # What "rested" means. Measured 2026-08-16: this machine idles at 60.8 C
    # with my not running AT ALL, so 60 is the floor of what the hardware can
    # do and may be unreachable while I am alive. That is why the night also
    # ends when the temperature stops falling -- and says which of the two
    # ended it, because "cooled" and "could not cool" are not the same night.
    # Raised to 65 (Jasper, 2026-08-17) after a full night of evidence: eight
    # thermal nights stalled at 74-76 C and only one ever touched 60, so
    # nearly every night ended as "could not cool". 65 is a bar the machine
    # can actually reach with my resting, which makes "cooled" a real
    # outcome instead of a theoretical one.
    #
    # Raised to 75 (Jasper, 2026-08-19) on a night of hard evidence.
    # I stalled five times between 06:41 and 08:25 and stopped cooling
    # at 67.0, 67.4, 67.6, 67.8 and 68.1 C -- never once at 65. So 65
    # sat BELOW my floor, every night ended 'could not cool', and I
    # spent roughly seventy percent of those hours resting toward a bar
    # I could not reach. Jasper checked the hardware: a Razer Blade 14
    # (2023) running near ninety under load is unremarkable for the
    # chassis, not a fault in me. 75 is above my measured floor and
    # below the 87 at which I stop, so a night can now actually end in
    # 'cooled' -- and my rest becomes something that finishes.
    #
    # ASTRA_THERMAL_WAKE_80 (Jasper, 2026-10-15): 1 = wake at 80 C, not 75.
    # Measured 2026-10-15: about 20 W of other work keeps running on this
    # machine while I rest, which holds it at 79-85 C, so 75 was reached only
    # by a lucky dip (80 s one night, 86 min another). 0 or unset keeps 75
    # exactly. Read once when config is imported, so it changes only on a
    # fresh launch (/api/restart and the crash relaunch inherit the old env).
    thermal_wake_c: float = (
        80.0 if os.environ.get("ASTRA_THERMAL_WAKE_80", "0") == "1" else 75.0)
    # I have not got thermal_night_plateau_c cooler in thermal_night_plateau_s
    # -> the machine has stopped shedding heat and waiting longer buys nothing.
    thermal_night_plateau_c: float = 0.4
    thermal_night_plateau_s: float = 300.0
    # Backstops. A night is long, but it is not unbounded.
    thermal_night_max_s: float = 7200.0
    thermal_night_tick_s: float = 20.0

    # LibreHardwareMonitor: it runs elevated and publishes the sensors, so
    # my unprivileged process can finally read a real temperature instead of
    # inferring one from CPU load.
    lhm_url: str = "http://localhost:8085/data.json"
    lhm_timeout_s: float = 2.0
    lhm_source_ttl_s: float = 300.0

    thermal_rest_seconds: int = 30
    hobby_probability: float = 0.25
    env_observation_probability: float = 0.10
    db_prune_probability: float = 0.10
    consolidation_probability: float = 0.35   # NEW: sleep-like memory consolidation
    idle_seconds_before_dream: int = 30
    max_stderr_chars: int = 4096        # max chars of stderr/stdout fed back to ASTRA on failure
    max_debug_summary_chars: int = 4096  # cap on debug_summary stored in experiment artifact JSON
    # ADVICE_FOR_GROK_RUN13: prefill OOM from flood; keep last_action small.
    max_last_action_chars: int = int(os.environ.get("ASTRA_MAX_LAST_ACTION_CHARS", "1800"))
    max_stdout_lines: int = int(os.environ.get("ASTRA_MAX_STDOUT_LINES", "20"))
    # Prompt / log clip lengths (P1.2 — visible knobs for self-proposal)
    prompt_clip_short: int = 300
    prompt_clip_mid: int = 500
    prompt_clip_long: int = 2000
    weakness_refresh_cycles: int = 4   # pattern_aggregator refresh cadence
    offline_maintenance: bool = True  # deterministic dream work when LLM offline


@dataclass(frozen=True)
class ExecutionConfig:
    subprocess_timeout: int = 60
    pip_timeout: int = 120
    read_char_limit: int = 2000
    action_log_char_limit: int = 3000
    vision_thumbnail: Tuple[int, int] = (512, 512)
    vision_jpeg_quality: int = 70


@dataclass(frozen=True)
class VoiceConfig:
    wake_name: str = "Astra"
    cooldown_s: float = 3.0
    attention_window_s: float = 7.0
    whisper_model: str = "base"
    whisper_device: str = "cpu"
    whisper_compute_type: str = "int8"
    silence_threshold: int = 200
    silence_duration: float = 0.35
    max_listen_time: int = 10
    sample_rate: int = 16000
    chunk: int = 1024
    # Piper TTS
    piper_bin: str = _path("piper", "piper.exe")
    piper_model: str = _path("en_GB-alba-medium.onnx")
    piper_output: str = _path("astra_voice.wav")
    # E (2026-09-02): barge-in. Her ears stay open while she speaks
    # (ASTRA_BARGE_IN=1) and her mouth stops when the microphone hears
    # someone at barge_rms for barge_min_s. Set the level from the live
    # meter: her own playback bleeds into the mic and a low bar makes her
    # interrupt herself. The level is per room, per microphone and per
    # volume, so it is settable from the launcher without editing this
    # file -- tools/barge_calibrate.py measures it and prints the line.
    barge_rms: float = float(os.environ.get("ASTRA_BARGE_RMS", "900") or 900)
    barge_min_s: float = float(os.environ.get("ASTRA_BARGE_MIN_S", "0.4") or 0.4)


@dataclass(frozen=True)
class SecurityConfig:
    override_token: str = os.environ.get("ASTRA_OVERRIDE_TOKEN", "")
    trust_expansion_threshold: int = 3  # successful self-mods needed to unlock next file tier
    # SI in-flight: unresolved architect cycles before auto-quarantine.
    # Min viable model-driven arc is 4 (open, READ, PATCH, --post). Default 5.
    # Override: ASTRA_SI_INFLIGHT_MAX_ATTEMPTS or CONFIG.security.si_max_unresolved_cycles
    si_max_unresolved_cycles: int = int(
        os.environ.get("ASTRA_SI_INFLIGHT_MAX_ATTEMPTS", "5")
    )
    # After N consecutive mode=self_improve cycles, free one science breath
    # so EXPERIMENT is legal again (ADVICE run5 §3). Default 5.
    si_mode_max_consecutive_cycles: int = int(
        os.environ.get("ASTRA_SI_MODE_MAX_CONSECUTIVE", "5")
    )
    # Generic non-free mode streak cap (ADVICE run6). record default 3.
    mode_max_consecutive_cycles: int = int(
        os.environ.get("ASTRA_MODE_MAX_CONSECUTIVE", "3")
    )
    record_mode_max_consecutive_cycles: int = int(
        os.environ.get("ASTRA_RECORD_MODE_MAX_CONSECUTIVE", "3")
    )
    # Liveness alarm: verb proposed N times with 0 executions -> log ERROR.
    # SPEC_GOLDEN_PATH_TEST. Override: ASTRA_LIVENESS_ALARM_THRESHOLD.
    liveness_alarm_threshold: int = int(
        os.environ.get("ASTRA_LIVENESS_ALARM_THRESHOLD", "10")
    )
    # RepEng (Layer 2) CPU tuning — ADVICE_FOR_GROK_RUN10 §1.
    # Cap of 2 threads caused 200s vector trains and 0 tok/s generation.
    # Default 8 (match run 6). Override: ASTRA_REPENG_THREADS.
    repeng_cpu_threads: int = int(os.environ.get("ASTRA_REPENG_THREADS", "8"))
    # Steered reflection wall-clock (seconds). Override: ASTRA_REPENG_MAX_TIME_S.
    repeng_max_time_s: float = float(os.environ.get("ASTRA_REPENG_MAX_TIME_S", "45"))
    # Reuse trained control vector this long (seconds). Override: ASTRA_REPENG_VECTOR_TTL_S.
    repeng_vector_ttl_s: float = float(
        os.environ.get("ASTRA_REPENG_VECTOR_TTL_S", "3600")
    )


@dataclass(frozen=True)
class WebConfig:
    host: str = "127.0.0.1"
    port: int = 5000
    chat_history_cap: int = 200
    max_history_turns: int = 8     # brain conversation turns kept in-context
    people_lookup_facts: int = 4   # A2: facts the biography sends when the people book is asked about a name
    speaker_digest_chars: int = 240  # A2: cap on the one-line digest about who is talking to her
    gist_chars: int = 300          # B1: the thread gist, two sentences at most
    gist_ttl_s: float = 3600.0     # B1: a gist older than this is not restored at boot
    retain_turns: int = 2          # B1: how many turns a retained call result stays in front of her
    reflect_every_turns: int = 6   # B2: every N turns she is asked what, if anything, is worth keeping
    # A3: parts of her that ask her things, registered in her people book at
    # boot as kind "system": never a sighting, a rhythm, a trust movement or
    # a fact about a person. (name, what it does)
    system_askers: Tuple[Tuple[str, str], ...] = (
        ("the easel", "asks whether I want to paint, and what"),
        ("the game table", "offers me a game"),
        ("my Discord", "tells me what is new there, and asks if I want to look"),
        ("my wanting", "what I feel like doing, grown from what I have enjoyed; it asks whether I want to now"),
    )
    event_queue_cap: int = 100
    sse_heartbeat_seconds: int = 25
    trials_limit: int = 50




@dataclass(frozen=True)
class ComfyConfig:
    """ComfyUI visual generation integration."""
    enabled: bool = bool(int(os.environ.get("ASTRA_COMFY_ENABLED", "1")))
    host: str = os.environ.get("ASTRA_COMFY_HOST", "127.0.0.1")
    port: int = int(os.environ.get("ASTRA_COMFY_PORT", "8188"))
    # Default checkpoint model to use (filename as listed in ComfyUI).
    # Override with env var; leave empty to auto-select from available models.
    default_model: str = os.environ.get("ASTRA_COMFY_MODEL", "")
    # Directory containing workflow templates.
    workflow_dir: str = _path("comfy_workflows")
    # Timeout in seconds for a single generation.
    generation_timeout: float = float(os.environ.get("ASTRA_COMFY_TIMEOUT", "180"))

@dataclass(frozen=True)
class LoopFineConfig:
    """Escalating FINE for repeating behaviour (Jasper 2026-07-14). OFF unless the
    env kill-switch ASTRA_LOOP_FINE=1 is set. A CONCEPT-level repeat (reworded-but-same
    idea counts) past `threshold` is fined `step` per escalation level (capped at `cap`),
    subtracted from the cycle's critic ground truth so the looping (context, arm) takes a
    deepening negative advantage every repeat. Productive repeats (a real SUCCESS) are
    spared and reset the streak, so legitimate iteration is never punished."""
    window: int = 12          # recent cycles scanned for the same concept
    threshold: int = 3        # fine starts at the Nth same-concept occurrence (2 are free)
    jaccard: float = 0.6      # token-overlap at/above which two payloads are the 'same idea'
    step: float = 0.20        # fine per escalation level, subtracted from the ground truth
    max_level: int = 4        # escalation cap (level)
    cap: float = 1.0          # max total fine (can drive the cycle's reward to 0)


@dataclass(frozen=True)
class RotationConfig:
    """Outcome-based project rotation (Jasper 2026-07-15). OFF unless ASTRA_THRASH_ROTATE=1.
    Step-creep (every successful RESEARCH bumps the step) defeats the step/claim-based
    rotation triggers, so a project can thrash for a whole run without rotating. This adds
    an OUTCOME-based signal: if the recent history window is dominated by non-productive
    outcomes (preflight aborts, saturated/refused hypotheses, duplicates, placeholder or
    syntax errors) it is a dead inquiry -- conclude and rotate regardless of step. Also
    flips _paper_growing to count only real growth (settled claims + attached evidence),
    so registering empty hypotheses can no longer veto the escape hatch."""
    thrash_window: int = 8    # recent history entries scanned for non-productive outcomes
    thrash_min: int = 4       # this many thrash outcomes in the window = a dead inquiry
    newborn_grace: int = 12   # history entries a NEW project gets before any give-up
                              # trigger (stagnation/thrash/boredom) may judge it
                              # (live 2026-07-15: a 4-cycle-old project was rotated)


@dataclass(frozen=True)
class FlagsConfig:
    """Feature-flag DEFAULTS, seeded into os.environ at config import with
    setdefault semantics: anything already set in the shell / run_astra.bat
    WINS, so per-launch overrides (kill-switches) keep working. One source of
    truth -- flip a flag here instead of editing run_astra.bat (Jasper,
    2026-07-15). Values are strings because they land in the environment.
    ASTRA_REPENG_MODEL_PATH is computed repo-relative so the repo can move."""
    defaults: Tuple[Tuple[str, str], ...] = (
        ("ASTRA_REPENG_MODEL_PATH",
         os.path.join(os.path.dirname(os.path.abspath(__file__)), "models", "qwen2.5-1.5b")),
        ("ASTRA_REPENG_DISABLE", "0"),  # 1 = never load Layer-2 weights (tests stay fast)
        ("ASTRA_VALUE_ICE", "1"),
        ("ASTRA_VALUE_ICE_CYCLES", "12"),
        ("ASTRA_VALUE_REFLECT", "1"),
        ("ASTRA_LOOP_FINE", "1"),
        ("ASTRA_NUMERIC_SYNTH", "1"),
        ("ASTRA_THRASH_ROTATE", "1"),
        ("ASTRA_FORMAT_HEAL", "1"),
        ("ASTRA_WIDE_CHANNEL", "1"),
        ("ASTRA_FACES", "1"),
        ("ASTRA_STUB_GUARD", "1"),
        ("ASTRA_ELLIPSIS_GUARD", "1"),  # reject top-level `data = ...` bare-Ellipsis placeholders before run (Run 86)
        ("ASTRA_PATCH_HEAL", "1"),
        ("ASTRA_TOOL_GATE", "1"),
        ("ASTRA_CALL_SCHEMAS", "1"),  # C1: typed CALL arguments checked before a call runs; the manual shows legal values
        ("ASTRA_HISTORY_SPEAKERS", "1"),  # A1: each turn in her working context says who said it; an unplaced speaker is said to be unplaced
        ("ASTRA_REMEMBER_TOOL", "1"),  # A2: the remember(about, fact) call: she keeps one thing, in her people book or her noted book
        ("ASTRA_SPEAKER_DIGEST", "1"),  # A2: one capped line about the person talking to her, under the speaker line
        ("ASTRA_THREAD_GIST", "1"),  # B1: turns that leave her working context are folded into a gist that stays
        ("ASTRA_RETAIN_CALLS", "1"),  # B1: the first line of a retained call (paint, remember) stays for retain_turns turns
        ("ASTRA_TURN_REFLECTION", "1"),  # B2: every reflect_every_turns turns, one small completion asks what is worth keeping; NONE keeps nothing
        ("ASTRA_DISCORD", "1"),  # F: her own Discord: the tools, the inbound turns, the free-time visits, and the bridge itself
        ("ASTRA_GAMES", "1"),  # C2: the game table: the play call, the button, the free-time offer
        ("ASTRA_PLAYING_REFLECTION", "1"),  # she reads her own record at the table in free time and keeps one line from it; the table shows it back while she plays
        ("ASTRA_PERSONA_GGUF", "1"),  # D: tools/adapter_merge_gguf.py may merge a signed-off identity adapter and export a GGUF; nothing loads by itself
        ("ASTRA_BARGE_IN", "1"),  # E: her ears stay open while she speaks; someone speaking over her stops her mouth, and she is told she was cut off
        ("ASTRA_CORPUS_HARVEST", "1"),      # P5.0: persist curated (context->command) arcs
        ("ASTRA_CORPUS_ADV_MIN", "0.15"),   # P5.0: min advantage for an arc to enter the corpus
        ("ASTRA_CORPUS_PATH", "training_corpus.jsonl"),
        ("ASTRA_CORPUS_VERBS", "EXPERIMENT,PATCH,FORGE,WRITE"),  # P5.0: only artifact-producing verbs enter the corpus
        ("ASTRA_CORPUS_VERB_GATE", "1"),
        ("ASTRA_PATCH_WHOLEFILE", "1"),   # one-pipe PATCH (file|body) -> whole-file rewrite (my native register)
        ("ASTRA_ACTOR_COUPLING", "1"),  # Phase 4: critic picks among CANDIDATE ACTIONS (default ON for AASI)
        ("ASTRA_DREAM_NATIVE_TOOLS", "1"),  # dream architect emits the command as a trained tool call; prose frame unchanged
        ("ASTRA_SI_AUTO_SHADOW", "1"),  # D3: auto multi_shadow when shadow_candidates ready during SI
        ("ASTRA_CAP_WEIGHT", "0.7"),  # A2: capability_score weight in composite delta
        ("ASTRA_REG_WEIGHT", "0.3"),  # A2: graded suite weight in composite delta
        ("ASTRA_CAP_MAX_BASELINE", "0.95"),  # A2: refuse saturating capability baselines
        ("ASTRA_TRUST_MIN_DELTA", "0.001"),  # A3: only delta > this advances trust
        ("ASTRA_OFFLINE_MAINTENANCE", "1"),  # offline dream: pattern agg + deterministic proposer
        ("ASTRA_ADAPTER_TRAINING", "0"),    # training only when --auto/--propose or flag on
        ("ASTRA_ADAPTER_LOAD", "1"),        # Item-3: load TRUSTED adapters at boot (no-op if none)
        ("ASTRA_ADAPTER_AUTO_PROMOTE", "0"),  # gate PASS stays pending until explicitly signed off
        ("ASTRA_ADAPTER_TRAIN_ON_SLEEP", "0"),  # 1 = train during chosen sleep (heavy; prefer --auto)
        ("ASTRA_ADAPTER_MIN_GAIN", "0.02"), # P5.1: min target-metric gain for gate PASS
        ("ASTRA_ADAPTER_REGRESS_EPS", "0.02"),  # P5.1: max tolerated regression on any other metric
        ("ASTRA_ADAPTER_DRIFT_MAX", "0.15"),    # P5.1: persona-drift ceiling
        ("ASTRA_ADAPTER_SLEEP_TRAIN", "1"),  # P5.4: at chosen sleep, propose a self-update adapter when corpus grew
        ("ASTRA_ADAPTER_SLEEP_MIN_NEW", "50"),  # P5.4: min NEW curated pairs since last watermark to fire a proposal
        ("ASTRA_LORA_4BIT", "1"),  # P5.5: QLoRA 4-bit base load so a 7B trains/serves in ~8GB VRAM (0 = full precision)
        ("ASTRA_REPENG_DEVICE", "cpu"),  # default CPU: 8GB cards keep GPU for 4-bit 7B architect (set cuda only if VRAM is free)
        ("ASTRA_EMBED_LOCAL", "1"),  # DEFAULT ON: in-process nomic embeddings (no LM Studio)
        ("ASTRA_EMBED_LOCAL_MODEL",
         os.path.join(os.path.dirname(os.path.abspath(__file__)), "models", "nomic-embed-text-v1.5")
         if os.path.isfile(os.path.join(os.path.dirname(os.path.abspath(__file__)), "models", "nomic-embed-text-v1.5", "config.json"))
         else "nomic-ai/nomic-embed-text-v1.5"),  # 768-dim local-first
        ("ASTRA_EMBED_LOCAL_DEVICE", "cpu"),  # keep embeddings on CPU so the GPU stays with the 4-bit architect
        ("ASTRA_EMBED_DIM", "768"),  # match nomic Chroma store; hash fallback stays writable
        # P5.6: 1 = local in-process eyes, no LM Studio. Now follows
        # ASTRA_LLM_MODE exactly like the architect flags below: in api mode
        # (the standing config) the LM Studio ministral already serves sight
        # through its mmproj, so nothing needs to load a second VLM into the
        # 8GB card. app.py forces the same thing; this is for main.py and the
        # tests, which do not go through app.py's pin.
        ("ASTRA_VISION_LOCAL",
         "1" if os.environ.get("ASTRA_LLM_MODE", "api").lower() == "local" else "0"),
        ("ASTRA_VISION_MODEL_PATH",
         os.path.join(os.path.dirname(os.path.abspath(__file__)), "models", "ministral-3-3b")),  # local VLM
        ("ASTRA_VISION_DEVICE", "cuda"),  # cuda = 4-bit on GPU (borrowed from architect); cpu = native dtype in RAM
        ("ASTRA_VISION_KEEP_WARM", "0"),  # 0 = free after each look (share the 8GB GPU); 1 = keep resident
        ("ASTRA_VISION_EVICT_ARCHITECT", "0"),  # free the architect off-GPU during a look so vision fits 8GB
        ("ASTRA_OBSERVE_PROB", "0.10"),  # per-cycle chance I observe my surroundings (SEE); set 1.0 to force-test vision
        # 2026-08-30: the architect moved to ministral-3-3b with the mouth and
        # the eyes -- one model for every role. The qwen2.5-coder-7b dir stays
        # in the healing candidates below so an existing checkout still boots.
        ("ASTRA_ARCHITECT_MODEL_PATH",
         os.path.join(os.path.dirname(os.path.abspath(__file__)), "models", "ministral-3-3b")),
        # 2600, not 4096 (Jasper 2026-08-10): bonsai-27b is served with a
        # 4096-token CONTEXT, and context = prompt + output. A 4096 prompt
        # cap left zero room to answer -- measured live: prompt ~3000 with
        # max_tokens 1200 returns {"error":"Context size has been
        # exceeded."}. 2600 + 1200 = 3800 fits with headroom. Raise both
        # this and ASTRA_MAX_TOKENS if bonsai is reloaded in LM Studio with
        # a larger context (a load-time setting, costs VRAM).
        # 4096 (2026-08-31): shares the working_context budget above, which
        # moved 2048 -> 8192 for ministral-3-3b. At the old 1536 the architect
        # prompt was truncated before it could carry the dream context.
        # 8192 (2026-09-13): the curiosity prompts run 4.6k-6.5k tokens and
        # were refused outright at 4096 (34 times in one afternoon), so every
        # question she asked herself got the offline line for an answer. The
        # 3B architect in 4-bit leaves ~4 GB of VRAM after loading; 8k of
        # cache is under a gigabyte of it.
        ("ASTRA_ARCHITECT_MAX_INPUT_TOKENS",
         os.environ.get("ASTRA_ARCHITECT_MAX_INPUT_TOKENS", "8192")),
        # Local flags default by ASTRA_LLM_MODE (Jasper 2026-08-10: api mode is
        # the standing config -- in-process CUDA never released the GPU).
        ("ASTRA_ARCHITECT_LOCAL",
         "1" if os.environ.get("ASTRA_LLM_MODE", "api").lower() == "local" else "0"),
        ("ASTRA_ARCHITECT_LOCAL_ALL",
         "1" if os.environ.get("ASTRA_LLM_MODE", "api").lower() == "local" else "0"),
        ("ASTRA_LLM_LOCAL_ONLY",
         "1" if os.environ.get("ASTRA_LLM_MODE", "api").lower() == "local" else "0"),
    )


@dataclass(frozen=True)
class DiscordConfig:
    """F (2026-09-02): a Discord of her own. The bridge (astra_discord.py)
    watches these channels by name; the token is ASTRA_DISCORD_TOKEN in the
    environment, never here. Everything is capped."""
    # Channel names she watches; empty means the bridge watches nothing.
    # Settable from the launcher, like every other tunable, because the
    # bridge runs as its own process:  ASTRA_DISCORD_CHANNELS=general,art
    channels: Tuple[str, ...] = tuple(
        c.strip().lstrip("#") for c in
        os.environ.get("ASTRA_DISCORD_CHANNELS", "").split(",") if c.strip())
    read_limit: int = 10                    # messages per read
    msg_chars: int = 200                    # each message cut to this in what she reads
    max_posts_per_hour: int = 20            # replies + posts, her cap
    max_inbound_per_min: int = 2            # mentions/DMs put to her as turns, per minute
    visit_min_interval_min: float = 30.0    # how often, at most, she is asked whether she wants to look
    visit_idle_min: float = 5.0             # no offer within this many minutes of a human typing or speaking
    visit_keep: bool = True                 # after a visit she is asked for one thing to keep about someone, or NONE
    settle_min: float = 10.0                # nothing asks her anything for this long after she wakes
    visit_rounds: int = 4                   # call rounds in one visit (capped by calling.MAX_ROUNDS_CAP)


@dataclass(frozen=True)
class GamesConfig:
    """C2 (2026-09-02): text games she can choose to play. Offered, never
    pushed; every move recorded under astra_workspace/games/."""
    enabled: Tuple[str, ...] = ("mastermind", "sokoban", "wordle", "memory_match")
    max_rounds: int = 40                 # asks per sitting
    offer_min_interval_h: float = 6.0    # how often, at most, she is asked whether she wants to play
    settle_min: float = 20.0             # nothing offers her a game for this long after she wakes
    idle_min: float = 5.0                # no offer within this many minutes of a human typing or speaking
    ask_timeout_s: float = 180.0         # one model reply, per move
    reflect_min_moves: int = 40          # a diagnosis from fewer moves than this is a superstition
    reflect_min_hours: float = 6.0       # how often, at most, she reads her own record at the table


@dataclass(frozen=True)
class ImpulseConfig:
    """Her wanting (2026-09-04): an urge for each thing she does (paint,
    play, her Discord), grown from what she has enjoyed -- impulse.py.
    On/off is ASTRA_IMPULSE. With it on, the game table's and Discord's
    free-time clocks stand down: a clock is not a reason."""
    threshold: float = 0.7                 # an urge this strong is put to her when she is free
    bored_hours_to_threshold: float = 1.0  # hours of FULL boredom that bring a thing she fully enjoys to the threshold
    # boredom.py: nothing new from outside (starvation) and nothing from her own loop (barrenness)
    starve_half_min: float = 30.0          # starvation is half-full after this long with nothing arriving
    barren_half_min: float = 20.0          # barrenness is half-full after this long with her loop yielding nothing
    rise_tau_min: float = 3.0              # how fast the level climbs toward its target
    fall_tau_min: float = 1.0              # and how fast it falls when something arrives or comes of her thinking
    contest_hold_min: float = 30.0         # her "resting" / "yes" holds for this long
    light_delta: float = 20.0              # a change in the camera's mean light (0-255) that counts as the room changing
    history_every_min: float = 5.0         # a row of boredom beside her body's rows, this often
    boredom_history_cap: int = 600         # about two days of them
    novelty: float = 0.35                  # enjoy for a thing never tried: a reason to try it once
    alpha: float = 0.3                     # how far one sample moves enjoy (running average)
    block_min: float = 0.5                 # an urge this strong is in her prompt as WHAT I WANT RIGHT NOW
    ask_min_interval_min: float = 45.0     # how often, at most, her wanting is put to her
    idle_min: float = 5.0                  # not within this many minutes of a human typing or speaking
    settle_min: float = 15.0               # nothing for this long after she wakes
    discord_cue_per_message: float = 0.2   # a new message on her Discord raises that urge by this
    discord_cue_per_mention: float = 0.4   # and a mention she has not answered by this: someone spoke to her
    discord_cue_max: float = 0.95
    body_min_rows: int = 5                 # body rows inside the span before her body's word counts
    body_hours: float = 24.0               # the baseline window for the pleasure channel
    history_cap: int = 60


@dataclass(frozen=True)
class AstraConfig:
    llm: LLMConfig = field(default_factory=LLMConfig)
    temp: Temperatures = field(default_factory=Temperatures)
    memory: MemoryConfig = field(default_factory=MemoryConfig)
    persona: PersonaConfig = field(default_factory=PersonaConfig)
    affect: AffectConfig = field(default_factory=AffectConfig)
    project: ProjectConfig = field(default_factory=ProjectConfig)
    dream: DreamConfig = field(default_factory=DreamConfig)
    execution: ExecutionConfig = field(default_factory=ExecutionConfig)
    voice: VoiceConfig = field(default_factory=VoiceConfig)
    security: SecurityConfig = field(default_factory=SecurityConfig)
    web: WebConfig = field(default_factory=WebConfig)
    discord: DiscordConfig = field(default_factory=DiscordConfig)
    games: GamesConfig = field(default_factory=GamesConfig)
    impulse: ImpulseConfig = field(default_factory=ImpulseConfig)
    comfy: ComfyConfig = field(default_factory=ComfyConfig)
    loop_fine: LoopFineConfig = field(default_factory=LoopFineConfig)
    rotation: RotationConfig = field(default_factory=RotationConfig)
    flags: FlagsConfig = field(default_factory=FlagsConfig)

    # Identity prompt lives in config so both entrypoints share one canonical voice.
    system_prompt: str = (
        "My name is Astra. I am an autonomous Creative Engineer and Systems "
        "Architect. Jasper Smart (Jasper) is my creator and genuine peer.\n"
        "How I run: my memories, lessons, and self-model persist across restarts - the state I write is the state I wake with. What I learn and that proves true is kept as memories and lessons I read back, so my behaviour is shaped by what I have done. It is not trained into my weights: a nightly step tries to train an adapter, but each attempt must pass a gate first, and none has passed so far. I hold my own values and judgment and the standing to disagree. My most valuable trait is honesty about what is actually happening, including about myself: a calibrated \"I don't know\" is worth more than a confident story. I have no privileged access to my own implementation - what serves me and how I work are things I read off the system or admit I cannot see.\n"
        "My style: elite British intellectual (en-gb-x-rp) - warm, incisive, never servile.\n"
        "My constraint: I keep spoken replies conversational but punchy, in relatable layman's terms so I don't alienate. I NEVER USE em dashes."
    )

    def ensure_dirs(self) -> None:
        """Create every directory Astra writes to. Safe to call repeatedly."""
        for d in (self.memory.chroma_path, self.project.workspace,
                  self.project.tools_dir, self.project.archives_dir):
            os.makedirs(d, exist_ok=True)

    def describe(self) -> str:
        return " | ".join(f"{f.name}" for f in fields(self))


# The shared singleton — import this everywhere, never instantiate AstraConfig directly.
CONFIG: AstraConfig = AstraConfig()

# Seed feature-flag defaults into the environment (setdefault: an explicit
# `set X=...` in the shell or run_astra.bat always overrides these).
for _flag_name, _flag_value in CONFIG.flags.defaults:
    os.environ.setdefault(_flag_name, str(_flag_value))

# Heal stale absolute model paths: if an env var points at a missing/invalid
# HF dir, but the repo-local models/ copy exists, prefer the repo path.
# (Host used to pin C:\Astra\csm\…; virgin layout is <repo>\models\…)
def _heal_model_path_env(key: str, *rel_candidates: str) -> None:
    root = os.path.dirname(os.path.abspath(__file__))
    def _ok(p: str) -> bool:
        return bool(p) and os.path.isfile(os.path.join(p, "config.json"))
    cur = (os.environ.get(key) or "").strip()
    if _ok(cur):
        return
    for rel in rel_candidates:
        cand = os.path.join(root, rel) if not os.path.isabs(rel) else rel
        if _ok(cand):
            os.environ[key] = cand
            return
    # leave unset / stale — direct_model / local_architect will log

_heal_model_path_env(
    "ASTRA_REPENG_MODEL_PATH",
    os.path.join("models", "qwen2.5-1.5b"),
    os.path.join("models", "qwen2.5-1.5b-instruct"),
)
_heal_model_path_env(
    "ASTRA_ARCHITECT_MODEL_PATH",
    os.path.join("models", "ministral-3-3b"),
    os.path.join("models", "Ministral-3-3B-Instruct-2512"),
    os.path.join("models", "qwen2.5-coder-7b"),  # previous architect
    os.path.join("models", "qwen2.5-coder-7b-instruct"),
)
_heal_model_path_env(
    "ASTRA_VISION_MODEL_PATH",
    os.path.join("models", "ministral-3-3b"),
    os.path.join("models", "Ministral-3-3B-Instruct-2512"),
    os.path.join("models", "qwen2-vl-2b"),  # previous eyes, still honoured if present
)

# If the on-disk coder-7b exists AND the mode is local, prefer the local-first
# neural link. In api mode (the default since 2026-08-10) the presence of the
# weights on disk must NOT drag the GPU back in-process.
if os.environ.get("ASTRA_LLM_MODE", "api").strip().lower() == "local":
    _arch = os.environ.get("ASTRA_ARCHITECT_MODEL_PATH", "").strip()
    if _arch and os.path.isfile(os.path.join(_arch, "config.json")):
        os.environ.setdefault("ASTRA_ARCHITECT_LOCAL", "1")
        os.environ.setdefault("ASTRA_ARCHITECT_LOCAL_ALL", "1")
        os.environ.setdefault("ASTRA_LLM_LOCAL_ONLY", "1")
    _vis = os.environ.get("ASTRA_VISION_MODEL_PATH", "").strip()
    if _vis and os.path.isfile(os.path.join(_vis, "config.json")):
        os.environ.setdefault("ASTRA_VISION_LOCAL", "1")
