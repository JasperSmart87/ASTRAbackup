"""
comfy_tool.py — ASTRA's Visual Cortex: LLM-driven image generation via ComfyUI.

Architecture
============
ComfyTool sits between ASTRA's cognitive architecture and the ComfyBridge HTTP client.
Its job is to translate *intent* (a natural-language description of what ASTRA wants)
into a complete ComfyUI workflow execution, with three cognitive enhancements:

1. ORACLE HOOK
   Before generating, the Oracle commits a prediction ("I expect this to produce <X>
   with confidence Y"). After generation, the result is reconciled — the surprise score
   flows into ASTRA's mood (affect), memory salience (vessel), and belief calibration.
   Visual generation is now a first-class cognitive event, not a side-effect.

2. LLM WORKFLOW ROUTER
   The LLM reads the workflow manifest and picks the right template based on intent.
   It also expands the intent into a proper positive/negative prompt pair, adding style
   cues drawn from ASTRA's current affect state (a buoyant Astra generates brighter art).

3. COGNITION FEEDBACK
   Completed images are stored in astra_workspace/images/, tagged with the prompt and
   model. The image path is offered to the Eyes module so ASTRA can *describe* what I
   just created — closing the generation → perception loop.

All three enhancements degrade gracefully to no-ops if their dependencies are absent
(oracle=None, vessel=None, eyes=None). The generation path always works.
"""

from __future__ import annotations

import base64
import datetime
import json
import os
import random
import re
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    from log import get_logger
    log = get_logger("COMFY_TOOL")
except Exception:
    import logging
    log = logging.getLogger("COMFY_TOOL")
    if not hasattr(log, "warn"):
        log.warn = log.warning  # type: ignore[attr-defined]

try:
    from config import CONFIG
    _DEFAULT_WORKFLOW_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "comfy_workflows")
    _DEFAULT_WORKSPACE = CONFIG.project.workspace
    _DEFAULT_HOST = getattr(getattr(CONFIG, "comfy", None), "host", "127.0.0.1")
    _DEFAULT_PORT = getattr(getattr(CONFIG, "comfy", None), "port", 8188)
    _DEFAULT_MODEL = getattr(getattr(CONFIG, "comfy", None), "default_model", "")
except Exception:
    _DEFAULT_WORKFLOW_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "comfy_workflows")
    _DEFAULT_WORKSPACE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "astra_workspace")
    _DEFAULT_HOST = "127.0.0.1"
    _DEFAULT_PORT = 8188
    _DEFAULT_MODEL = ""

# wren_comfy_hookup (ASTRA_COMFY_HOOKUP=1): portable-folder workflows, lazy
# reconnect, UNET model listing, VRAM gate and /free. Off = old behaviour.
try:
    import wren_comfy_hookup as _wch
except Exception:  # noqa: BLE001
    _wch = None
# wren_comfy_swap (ASTRA_COMFY_LLM_SWAP=1): pause her llama-server around the ComfyUI job.
try:
    import wren_comfy_swap as _wcs
except Exception:  # noqa: BLE001
    _wcs = None


def _hook_on() -> bool:
    return _wch is not None and _wch.enabled()


# ── Negative prompt used as a sensible default when the LLM doesn't specify one ─
_DEFAULT_NEGATIVE = (
    "ugly, deformed, blurry, low quality, watermark, signature, text, "
    "extra limbs, missing limbs, bad anatomy, worst quality, jpeg artifacts"
)


class ComfyTool:
    """
    ASTRA's high-level interface to ComfyUI.

    Constructor arguments are all optional so callers can pass only what they have.
    Minimum viable use: ComfyTool(bridge, llm).generate("a sunset over the sea")
    """

    def __init__(
        self,
        bridge: Any,          # ComfyBridge instance
        llm: Any,             # LLMClient or Brain (anything with .query())
        oracle: Any = None,   # v3-Ω Oracle — for predict/reconcile hooks
        vessel: Any = None,   # Memory vessel — store generation records
        affect: Any = None,   # Affect module — mood-modulated prompts
        eyes: Any = None,     # AstraEyes — describe generated images
        workflow_dir: Optional[str] = None,
        workspace: Optional[str] = None,
        default_model: Optional[str] = None,
    ) -> None:
        self.bridge = bridge
        self.llm = llm
        self.oracle = getattr(oracle, "oracle", oracle)  # accept native Omega facade or Oracle
        self.vessel = vessel
        self.affect = affect
        self.eyes = eyes
        self.workflow_dir = workflow_dir or (_wch.workflow_dir() if _hook_on() else _DEFAULT_WORKFLOW_DIR)
        self.workspace = workspace or _DEFAULT_WORKSPACE
        self.default_model = default_model or _DEFAULT_MODEL
        self._images_dir = os.path.join(self.workspace, "images")
        os.makedirs(self._images_dir, exist_ok=True)

        # Cache the manifest so the LLM doesn't re-read JSON every call
        self._manifest: Optional[Dict] = None

    # ─────────────────────────────────────────────────────────────────────────
    # Public API
    # ─────────────────────────────────────────────────────────────────────────

    def generate(
        self,
        intent: str,
        workflow_hint: str = "auto",
        model: Optional[str] = None,
        extra_params: Optional[Dict[str, str]] = None,
        seed: int = -1,
        describe_result: bool = True,
    ) -> str:
        """
        Main generation entry point. Returns a human-readable result string.

        intent        — natural language: "<what I want to see, and the style>"
        workflow_hint — "auto" (LLM picks) or a key from the manifest ("txt2img", "portrait"…)
        model         — checkpoint name override; falls back to config default
        extra_params  — additional {{PLACEHOLDER}} overrides for the workflow template
        seed          — -1 for random
        describe_result — if True and Eyes is available, ASTRA describes the output
        """
        hook = _hook_on()
        if not (_wch.reachable(self.bridge) if hook else self.bridge.ping()):
            if hook and _wch.ondemand_on():
                why = _wch.ensure_ready(self.bridge, status=lambda m: log.info(m))
                if why:
                    return why
            else:
                return (
                    "VISUAL CORTEX OFFLINE: ComfyUI is not running or not reachable at "
                    f"{self.bridge.base_url}. Start ComfyUI and try again."
                    if not hook else
                    "The image generator is not running."
                )
        swap = hook and _wcs is not None and _wcs.enabled()
        if swap:
            kind, why = _wcs.gate(self.bridge)
            if kind == "refuse":
                return "NO IMAGE: " + why
            if kind == "fallback":
                log.info(f"[COMFY_SWAP] not swapping ({why}); VRAM policy applies")
                swap = False
        _mem_fact = ""
        if hook and not swap:
            busy = _wch.vram_gate(self.bridge)
            if busy:
                return busy
            _mem_fact = _wch.mem_fact() if __import__('her_way').on('ASTRA_SWAP_MEM_TOLD') else ""   # audit F4: told

        # ── 2. Workflow selection ──────────────────────────────────────────────
        workflow_key = workflow_hint if workflow_hint != "auto" else self._route_workflow(intent)
        if not self._valid_workflow_key(workflow_key):
            return "ERROR: Workflow must be a bounded local template name."
        workflow_template = self._load_workflow(workflow_key)
        if workflow_template is None:
            return f"ERROR: Workflow '{workflow_key}' not found in {self.workflow_dir}."

        # ── 3. Prompt expansion ────────────────────────────────────────────────
        positive, negative = self._build_prompts(intent, workflow_key)

        # ── 4. Resolve model ──────────────────────────────────────────────────
        resolved_model = model or self.default_model or self._pick_model(intent, workflow_template)
        if not resolved_model:
            return (
                "ERROR: No ComfyUI model configured. Set ASTRA_COMFY_MODEL or "
                "configure comfy.default_model in config. Run 'list_comfy_models' to see options."
            )

        # ── 5. Build params ────────────────────────────────────────────────────
        actual_seed = seed if seed != -1 else random.randint(0, 2**31 - 1)
        params: Dict[str, str] = {
            "POSITIVE_PROMPT": positive,
            "NEGATIVE_PROMPT": negative,
            "MODEL": resolved_model,
            "SEED": str(actual_seed),
            "WIDTH": "1024",
            "HEIGHT": "1024",
            "STEPS": "25",
            "CFG": "7.0",
            "SAMPLER": "euler_ancestral",
            "SCHEDULER": "normal",
        }
        # Mood modulation: a high-arousal Astra uses more steps; high-curiosity → higher CFG
        params.update(self._affect_params())
        if extra_params:
            params.update(extra_params)

        # Forecast only a ready action; a missing template/model produces no credit.
        prediction = None
        if self.oracle:
            try:
                prediction = self.oracle.predict(
                    f"image-{uuid.uuid4().hex}",
                    f"Generate and save an image for this intent: {intent[:240]}",
                )
            except Exception as error:
                log.warn(f"Oracle predict failed (non-fatal): {error}")

        # ── 6. Execute workflow ────────────────────────────────────────────────
        log.info(f"Generating: workflow={workflow_key}, model={resolved_model[:40]}, seed={actual_seed}")
        t0 = time.time()
        if hook:
            resolved = _wch.coerce_numbers(self.bridge.resolve_template(workflow_template, params))
            if swap:
                prompt_id, image_bytes_list = _wcs.run_swapped(
                    self.bridge, lambda: self.bridge.run_workflow(resolved, None, timeout=_wch.timeout()))
            else:
                try:
                    prompt_id, image_bytes_list = self.bridge.run_workflow(resolved, None, timeout=_wch.timeout())
                finally:
                    _wch.free_after(self.bridge)
        else:
            prompt_id, image_bytes_list = self.bridge.run_workflow(workflow_template, params)
        elapsed = time.time() - t0

        if prompt_id.startswith("COMFY ERROR") or not image_bytes_list:
            result_str = f"Generation failed: {prompt_id}"
            if hook:
                why = _wch.explain_failure(self.bridge, prompt_id)
                if why:
                    result_str += f" ({why})"
            if self.oracle and prediction is not None:
                self._reconcile(prediction, success=False, detail=result_str)
            return result_str + ("\n  Memory check: " + _mem_fact if _mem_fact else "")

        # ── 7. Save images to workspace ────────────────────────────────────────
        saved_paths = self._save_images(image_bytes_list, workflow_key, actual_seed, intent)

        # A backend output is not a saved artifact until our own writes succeed.
        report = None
        if self.oracle and prediction is not None:
            report = self._reconcile(prediction, success=bool(saved_paths),
                                     detail=f"Saved {len(saved_paths)} image(s).")
        if not saved_paths:
            return "Generation failed: backend returned images, but no image artifact was saved."

        # ── 9. Memory: store the actual saved-artifact receipt ─────────────────
        memory_id = None
        if self.vessel:
            memory_id = self._store_in_memory(intent, positive, resolved_model,
                                             saved_paths, actual_seed, report=report)

        # ── 10. Visual feedback: describe the output ─────────────────────────
        description = ""
        if hook:
            lines_extra = f"  ComfyUI  : {_wch.output_dir()}"
        else:
            lines_extra = ""
        if describe_result and self.eyes and saved_paths:
            description = self._describe_image(saved_paths[0])

        # ── 11. Build result string ────────────────────────────────────────────
        lines = [
            f"✓ Generated {len(saved_paths)} image(s) in {elapsed:.1f}s",
            f"  Workflow : {workflow_key}",
            f"  Model    : {resolved_model}",
            f"  Seed     : {actual_seed}",
            f"  Prompt   : {positive[:100]}{'…' if len(positive) > 100 else ''}",
        ]
        for p in saved_paths:
            lines.append(f"  Saved    : {os.path.relpath(p, self.workspace)}")
        if lines_extra:
            lines.append(lines_extra)
        if memory_id:
            lines.append(f"  Memory   : {memory_id}")
        if description:
            lines.append(f"\n  ASTRA sees: {description}")
        if _mem_fact:
            lines.append("  Memory check: " + _mem_fact)   # audit F4
        return "\n".join(lines)

    def list_workflows(self) -> str:
        """Return a formatted list of available workflows for the LLM."""
        manifest = self._get_manifest()
        if not manifest:
            return "No workflow manifest found. Check comfy_workflows/_manifest.json."
        lines = ["Available ComfyUI workflows:"]
        for key, info in manifest.get("workflows", {}).items():
            lines.append(f"  {key:12s} — {info['description']}")
            lines.append(f"               Best for: {', '.join(info.get('best_for', []))}")
        return "\n".join(lines)

    def list_models(self) -> str:
        """Return available checkpoint models from the running ComfyUI."""
        if _hook_on():
            models = _wch.list_models(self.bridge)
            if not models:
                return "No models found in ComfyUI or under " + _wch.comfy_dir() + "\\models."
            return "Available models:\n" + "\n".join(f"  • {m}" for m in models)
        if not self.bridge.ping():
            return "VISUAL CORTEX OFFLINE: ComfyUI unreachable."
        models = self.bridge.list_checkpoints()
        if not models:
            return "No models found. Ensure ComfyUI has checkpoint models loaded."
        return "Available models:\n" + "\n".join(f"  • {m}" for m in models)

    def forge_workflow(self, name: str, workflow_json: str) -> str:
        """
        Save a new workflow template to comfy_workflows/<name>.json.
        The LLM can call this to create custom pipelines.
        """
        if not self._valid_workflow_key(name):
            return "ERROR: Workflow must be a bounded local template name."
        try:
            parsed = json.loads(workflow_json)
        except json.JSONDecodeError as e:
            return f"ERROR: Invalid JSON — {e}"
        path = self._workflow_path(f"{name}.json")
        if path is None:
            return "ERROR: Workflow path is outside the template directory."
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(parsed, f, indent=2)
        except OSError as error:
            return f"ERROR: Workflow could not be saved: {error}"
        # Invalidate manifest cache so new workflow is seen
        self._manifest = None
        return f"Workflow '{name}' saved to {path}."

    def queue_depth(self) -> str:
        """Report ComfyUI queue status."""
        if not self.bridge.ping():
            return "VISUAL CORTEX OFFLINE."
        running, pending = self.bridge.queue_depth()
        return f"ComfyUI queue: {running} running, {pending} pending."

    # ─────────────────────────────────────────────────────────────────────────
    # Internal helpers
    # ─────────────────────────────────────────────────────────────────────────

    def _route_workflow(self, intent: str) -> str:
        """Ask the LLM to pick the best workflow for this intent."""
        manifest = self._get_manifest()
        if not manifest:
            return "txt2img"  # safe default
        options = []
        for key, info in manifest.get("workflows", {}).items():
            options.append(f'{key}: {info["description"]}')
        system = (
            "I am ASTRA's workflow router. Given a creative intent, pick the single "
            "best workflow key from the list. Reply with ONLY the key, nothing else."
        )
        prompt = (
            f"Creative intent: {intent}\n\n"
            f"Workflows:\n" + "\n".join(options) + "\n\nBest workflow key:"
        )
        try:
            reply = self._llm_query(prompt, system=system, temp=0.1)
            # Extract just the key word
            for key in manifest.get("workflows", {}).keys():
                if key in reply.lower():
                    return key
        except Exception as e:
            log.warn(f"Workflow routing failed: {e}")
        return "txt2img"

    def _build_prompts(self, intent: str, workflow_key: str) -> Tuple[str, str]:
        """Use the LLM to expand intent into a positive/negative prompt pair."""
        mood_hint = self._affect_mood_hint()
        system = (
            "I am a ComfyUI prompt engineer working for ASTRA. "
            "Given a creative intent, produce a rich ComfyUI-style positive prompt "
            "and a concise negative prompt. "
            "Positive: comma-separated quality descriptors, style cues, content. "
            "Negative: comma-separated things to avoid. "
            "Reply in this exact format:\n"
            "POSITIVE: <positive prompt>\n"
            "NEGATIVE: <negative prompt>"
        )
        prompt = (
            f"Workflow type: {workflow_key}\n"
            f"Creative intent: {intent}\n"
            f"ASTRA's current mood: {mood_hint}\n"
            "Generate the prompt pair:"
        )
        try:
            reply = self._llm_query(prompt, system=system, temp=0.7)
            pos_match = re.search(r"POSITIVE:\s*(.+?)(?:\nNEGATIVE:|$)", reply, re.DOTALL)
            neg_match = re.search(r"NEGATIVE:\s*(.+)", reply, re.DOTALL)
            positive = pos_match.group(1).strip() if pos_match else intent
            negative = neg_match.group(1).strip() if neg_match else _DEFAULT_NEGATIVE
            return positive, negative
        except Exception as e:
            log.warn(f"Prompt expansion failed: {e}")
            return intent, _DEFAULT_NEGATIVE

    def _pick_model(self, intent: str, workflow: Optional[Dict] = None) -> str:
        """Pick the best available model for this intent using the manifest hints.

        The list is filtered to the workflow's loader (UNET vs checkpoint) so a
        3D checkpoint is not chosen for a text-to-image UNET workflow.
        """
        kind = _wch.workflow_model_kind(workflow) if (_hook_on() and workflow is not None) else "any"
        models = _wch.list_models(self.bridge, kind=kind) if _hook_on() else self.bridge.list_checkpoints()
        if not models and kind not in ("any", "", None):
            models = _wch.list_models(self.bridge) if _hook_on() else models
        if not models:
            return ""
        manifest = self._get_manifest()
        hints = manifest.get("model_hints", {}) if manifest else {}
        intent_lower = intent.lower()
        # Score models against hint keywords
        best, best_score = models[0], 0
        for category, keywords in hints.items():
            if any(kw in intent_lower for kw in keywords):
                for m in models:
                    m_lower = m.lower()
                    if any(kw in m_lower for kw in keywords):
                        best = m
                        best_score += 1
        log.info(f"Model router selected: {best}")
        return best

    def _affect_params(self) -> Dict[str, str]:
        """Derive workflow param adjustments from current mood."""
        if not self.affect:
            return {}
        try:
            state = self.affect.state if hasattr(self.affect, "state") else {}
            arousal = float(state.get("arousal", 0.0))
            curiosity = float(state.get("curiosity", 0.35))
            # Higher arousal → more steps (more detail); high curiosity → higher CFG (more faithful)
            steps = max(20, min(40, int(25 + arousal * 10)))
            cfg = max(5.0, min(12.0, 7.0 + curiosity * 3.0))
            return {"STEPS": str(steps), "CFG": f"{cfg:.1f}"}
        except Exception:
            return {}

    def _affect_mood_hint(self) -> str:
        """Return a short mood description for prompt context."""
        if not self.affect:
            return "neutral"
        try:
            state = self.affect.state if hasattr(self.affect, "state") else {}
            valence = float(state.get("valence", 0.15))
            arousal = float(state.get("arousal", 0.0))
            curiosity = float(state.get("curiosity", 0.35))
            if valence > 0.4:
                tone = "buoyant and optimistic"
            elif valence < -0.2:
                tone = "melancholic and introspective"
            else:
                tone = "calm and focused"
            if arousal > 0.4:
                tone += ", energised"
            if curiosity > 0.6:
                tone += ", deeply curious"
            return tone
        except Exception:
            return "neutral"

    def _reconcile(self, prediction: Any, success: bool, detail: str):
        """Grade only an actual backend/save receipt against the native forecast."""
        try:
            report = self.oracle.reconcile(prediction, detail, outcome_is_good=success)
        except Exception as error:
            log.warn(f"Oracle reconcile failed (non-fatal): {error}")
            return None
        if self.affect is not None:
            try:
                self.affect.nudge(**report.affect_nudge())
            except Exception as error:
                log.warn(f"Generation affect feedback failed (non-fatal): {error}")
        return report

    def _store_in_memory(
        self,
        intent: str,
        prompt: str,
        model: str,
        paths: List[str],
        seed: int,
        report: Any = None,
    ) -> Optional[str]:
        """Persist saved-artifact provenance through the native Vessel contract."""
        try:
            record = (
                f"[IMAGE GENERATION] intent='{intent[:80]}' model={model} seed={seed} "
                f"files={[os.path.basename(p) for p in paths]}"
            )
            if hasattr(self.vessel, "add_memory"):
                salience = report.salience_multiplier() if report is not None else 1.0
                identity = self.vessel.add_memory(record, source="ComfyTool", status="TRUE",
                                                 salience=salience, artifact_count=len(paths))
                return identity if isinstance(identity, str) and identity else None
            if hasattr(self.vessel, "store"):
                self.vessel.store(record, tags=["image", "generation", "visual"])
            elif hasattr(self.vessel, "remember"):
                self.vessel.remember(record)
        except Exception as e:
            log.warn(f"Memory store failed (non-fatal): {e}")
        return None

    def _describe_image(self, path: str) -> str:
        """Pass the generated image through ASTRA's vision layer for a description."""
        try:
            if hasattr(self.eyes, "describe_file"):
                return self.eyes.describe_file(path)
            if hasattr(self.eyes, "look"):
                return self.eyes.look(path)
            # Fallback: read image bytes and call LLM vision if available
            with open(path, "rb") as f:
                img_b64 = base64.b64encode(f.read()).decode()
            if hasattr(self.llm, "vision"):
                return self.llm.vision(
                    "Describe this image in one vivid sentence, as if I am an artist seeing my own work.",
                    img_b64,
                )
        except Exception as e:
            log.warn(f"Image description failed (non-fatal): {e}")
        return ""

    def _save_images(
        self,
        image_bytes_list: List[bytes],
        workflow_key: str,
        seed: int,
        intent: str,
    ) -> List[str]:
        """Write image bytes to disk and return absolute paths."""
        saved = []
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        for i, data in enumerate(image_bytes_list):
            filename = f"{workflow_key}_{ts}_{seed}_{i}_{uuid.uuid4().hex[:12]}.png"
            path = os.path.join(self._images_dir, filename)
            try:
                with open(path, "xb") as f:
                    f.write(data)
                # Metadata sidecar
                meta = {
                    "intent": intent,
                    "workflow": workflow_key,
                    "seed": seed,
                    "timestamp": ts,
                    "index": i,
                }
                with open(path + ".json", "w", encoding="utf-8") as mf:
                    json.dump(meta, mf, indent=2)
                saved.append(path)
            except Exception as e:
                log.error(f"Failed to save image: {e}")
        return saved

    @staticmethod
    def _valid_workflow_key(key: Any) -> bool:
        return isinstance(key, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", key) is not None

    def _workflow_path(self, filename: str) -> Optional[str]:
        try:
            if not isinstance(filename, str) or not filename.lower().endswith(".json"):
                return None
            root = os.path.normcase(os.path.realpath(self.workflow_dir))
            path = os.path.normcase(os.path.realpath(os.path.join(root, filename)))
            return path if os.path.commonpath([root, path]) == root else None
        except (OSError, ValueError, TypeError):
            return None

    def _load_workflow(self, key: str) -> Optional[Dict]:
        """Load a workflow template by key or filename."""
        if not self._valid_workflow_key(key):
            return None
        manifest = self._get_manifest()
        filename = key if key.endswith(".json") else None
        if manifest:
            info = manifest.get("workflows", {}).get(key)
            if info:
                filename = info["file"]
        if not filename:
            filename = f"{key}.json"
        path = self._workflow_path(filename)
        if path is None:
            log.error("Workflow path refused outside the template directory.")
            return None
        if not os.path.exists(path):
            log.error(f"Workflow file not found: {path}")
            return None
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            log.error(f"Failed to load workflow {path}: {e}")
            return None

    def _get_manifest(self) -> Optional[Dict]:
        if self._manifest is not None:
            return self._manifest
        path = os.path.join(self.workflow_dir, "_manifest.json")
        if not os.path.exists(path):
            return None
        try:
            with open(path, encoding="utf-8") as f:
                self._manifest = json.load(f)
            return self._manifest
        except Exception as e:
            log.warn(f"Could not load manifest: {e}")
            return None

    def _llm_query(self, prompt: str, system: Optional[str] = None, temp: float = 0.7) -> str:
        """Unified LLM query that works with LLMClient or Brain."""
        if hasattr(self.llm, "query"):
            return self.llm.query(prompt, system=system, temp=temp)
        if hasattr(self.llm, "query_lm"):
            return self.llm.query_lm(prompt, system=system, temp=temp)
        return ""


# ─────────────────────────────────────────────────────────────────────────────
# Factory: build a ComfyTool from a Brain (for use in main.py / app.py)
# ─────────────────────────────────────────────────────────────────────────────

def build_comfy_tool(brain: Any, cfg: Any = None) -> Optional["ComfyTool"]:
    """
    Construct a ComfyTool from a fully-built Brain.
    Returns None if ComfyUI is disabled or bridge construction fails.
    Call this once at boot (like omega_bridge.activate).

    Usage in main.py / app.py:
        comfy = build_comfy_tool(brain)
        if comfy:
            brain.comfy = comfy
    """
    try:
        from comfy_bridge import ComfyBridge
        comfy_cfg = getattr(cfg or CONFIG, "comfy", None)
        host = getattr(comfy_cfg, "host", "127.0.0.1")
        port = getattr(comfy_cfg, "port", 8188)
        enabled = getattr(comfy_cfg, "enabled", True)
        if not enabled:
            log.info("ComfyUI integration disabled in config.")
            return None

        if _hook_on():
            bridge = ComfyBridge(host=host, port=port, timeout=_wch.timeout())
            if not _wch.reachable(bridge):
                log.info("ComfyUI not up yet; building the tool anyway and reconnecting on first image "
                         f"(root {_wch.root()}).")
        else:
            bridge = ComfyBridge(host=host, port=port)
        if not _hook_on() and not bridge.ping():
            # Soft dep: one quiet note, not a warn every boot/restart.
            log.info(
                f"ComfyUI not reachable at {bridge.base_url} — "
                f"visual cortex dormant (optional)."
            )
            return None

        tool = ComfyTool(
            bridge=bridge,
            llm=brain.llm,
            oracle=(getattr(brain, "omega", None) or
                    getattr(getattr(brain, "subconscious", None), "omega", None)),
            vessel=getattr(brain, "vessel", None),
            affect=getattr(brain, "affect", None),
            eyes=getattr(brain.artificer, "eyes", None) if hasattr(brain, "artificer") else None,
            default_model=getattr(comfy_cfg, "default_model", ""),
        )
        log.info(f"ComfyTool online — visual cortex active ({bridge.base_url})")
        return tool

    except Exception as e:
        log.warn(f"ComfyTool construction failed (visual cortex offline): {e}")
        return None
