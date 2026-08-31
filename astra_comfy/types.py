"""
types.py — ASTRA ComfyUI custom type system.

Every connection wire between ASTRA nodes carries a typed payload. ComfyUI enforces
that only matching types can connect, so these strings are the contract between modules.
If you see a type on a node output, you know exactly what it carries.

Types are just strings in ComfyUI — this file is documentation + a single source of truth.
Import the constants so you never mistype a type name.
"""

# ── Foundation ─────────────────────────────────────────────────────────────────
ASTRA_CONFIG       = "ASTRA_CONFIG"       # Frozen AstraConfig dataclass
LLM_CLIENT         = "LLM_CLIENT"         # LLMClient instance (single neural interface)

# ── Memory ─────────────────────────────────────────────────────────────────────
MEMORY_STORE       = "MEMORY_STORE"       # Vessel / ChromaDB connection
MEMORY_BUNDLE      = "STRING"             # Retrieved memory string ready for prompt injection

# ── Conversation ───────────────────────────────────────────────────────────────
CONVERSATION_HISTORY = "CONVERSATION_HISTORY"  # List[Dict role/content]
COGNITIVE_CONTEXT  = "STRING"             # Fully assembled prompt string (wires to any STRING)
USER_MESSAGE       = "STRING"             # Raw string from user (wires to any STRING)

# ── Affect / Mood ──────────────────────────────────────────────────────────────
AFFECT_STATE       = "AFFECT_STATE"       # Dict {valence, arousal, curiosity}
AFFECT_MODULE      = "AFFECT_MODULE"      # Live Affect object (for update methods)

# ── Persona ────────────────────────────────────────────────────────────────────
PERSONA_STATE      = "PERSONA_STATE"      # Dict of active traits
PERSONA_MODULE     = "PERSONA_MODULE"     # Live Persona object

# ── Oracle / Prediction ────────────────────────────────────────────────────────
PREDICTION         = "PREDICTION"         # Oracle Prediction dataclass
SURPRISE_REPORT    = "SURPRISE_REPORT"    # Oracle SurpriseReport after reconcile
ORACLE_MODULE      = "ORACLE_MODULE"      # Live Oracle object (stateful)

# ── Project / State ────────────────────────────────────────────────────────────
PROJECT_STATE      = "PROJECT_STATE"      # Dict loaded from project.json
STATE_MODULE       = "STATE_MODULE"       # Live State object

# ── Action / Tool ──────────────────────────────────────────────────────────────
COMMAND_LIST       = "COMMAND_LIST"       # List of parsed [[TAG: arg]] commands
TOOL_RESULT        = "STRING"             # String output from tool execution
ARTIFICER_MODULE   = "ARTIFICER_MODULE"   # Live Artificer object

# ── Jurist / Reasoning ─────────────────────────────────────────────────────────
CLAIM              = "STRING"             # String claim to be adjudicated
VERDICT            = "STRING"             # Jurist verdict string
REASONING          = "STRING"             # Reasoner directive / meta-thought

# ── Dream / Architect ──────────────────────────────────────────────────────────
ARCHITECT_PLAN     = "STRING"             # Architect's planned command string
DREAM_SIGNAL       = "STRING"             # Trigger token for dream cycle step

# ── Calibration / Loom ────────────────────────────────────────────────────────
CALIBRATION_STATE  = "CALIBRATION_STATE"  # Beta posteriors dict
LOOM_WEAVE         = "STRING"             # Consolidated memory narrative

# ── All types grouped for validation ──────────────────────────────────────────
ALL_TYPES = {
    ASTRA_CONFIG, LLM_CLIENT,
    MEMORY_STORE, MEMORY_BUNDLE,
    CONVERSATION_HISTORY, COGNITIVE_CONTEXT, USER_MESSAGE,
    AFFECT_STATE, AFFECT_MODULE,
    PERSONA_STATE, PERSONA_MODULE,
    PREDICTION, SURPRISE_REPORT, ORACLE_MODULE,
    PROJECT_STATE, STATE_MODULE,
    COMMAND_LIST, TOOL_RESULT, ARTIFICER_MODULE,
    CLAIM, VERDICT, REASONING,
    ARCHITECT_PLAN, DREAM_SIGNAL,
    CALIBRATION_STATE, LOOM_WEAVE,
}
