"""
comfy_bridge.py — ASTRA's visual nervous system: ComfyUI API client.

Bridges ASTRA's cognitive architecture to a running ComfyUI instance over HTTP + WebSocket.
ComfyUI exposes a node-graph execution engine for diffusion models; this module wraps it
into the same thin-client pattern as llm.py so the rest of ASTRA never speaks HTTP directly.

Design
------
* One object, one connection surface. ComfyBridge holds the base URL and client_id.
  All callers (ComfyTool, Artificer) borrow it — never construct their own.
* Async-optional. The default path is synchronous (blocking poll) so it drops into
  the existing synchronous cognitive loop without thread gymnastics. A WebSocket watcher
  thread is spun up on first use for live progress and can be safely ignored by callers
  that just want the finished images.
* Template substitution. Workflows are parameterised JSON with {{PLACEHOLDER}} tokens.
  The bridge resolves them so workflow authors write declarative templates, not code.
* Graceful degradation. Every network call is wrapped; failures return a diagnostic
  string (same pattern as LLMClient) so the cognitive loop is never blocked by a
  ComfyUI outage.

ComfyUI API surface used
------------------------
  POST /prompt            — queue a workflow
  GET  /queue             — check running/pending counts
  GET  /history/{id}      — fetch result metadata for a completed prompt
  GET  /view              — download a generated image as bytes
  GET  /object_info       — enumerate loaded models/nodes (for model routing)
  POST /interrupt         — cancel current generation
  WS   /ws?clientId={id} — live execution events (progress, errors)
"""

from __future__ import annotations

import base64
import json
import os
import queue
import random
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

try:
    from log import get_logger
    log = get_logger("COMFY")
except Exception:
    import logging
    logging.basicConfig(level=logging.INFO, format="[%(name)s] %(message)s")
    log = logging.getLogger("COMFY")
    if not hasattr(log, "warn"):
        log.warn = log.warning  # type: ignore[attr-defined]


# ── Constants ─────────────────────────────────────────────────────────────────

OFFLINE_REPLY = "COMFY ERROR: visual cortex offline — ComfyUI unreachable."
_PLACEHOLDER_RE = re.compile(r"\{\{(\w+)\}\}")


# ── Progress callback type ────────────────────────────────────────────────────

ProgressCallback = Optional[Callable[[int, int, str], None]]


# ── WebSocket shim: use websocket-client if available, else stub ──────────────

try:
    import websocket as _ws_lib  # type: ignore
    HAS_WEBSOCKET = True
except ImportError:
    HAS_WEBSOCKET = False


class ComfyBridge:
    """
    Low-level ComfyUI REST + WebSocket client.

    All public methods return strings on failure (never raise) so callers stay simple,
    mirroring the LLMClient contract. Image bytes are returned on success; the caller
    (ComfyTool) decides where to save them.
    """

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 8188,
        timeout: float = 180.0,
        poll_interval: float = 1.5,
    ) -> None:
        self.host = host
        self.port = port
        self.base_url = f"http://{host}:{port}"
        self.ws_url = f"ws://{host}:{port}"
        self.timeout = timeout
        self.poll_interval = poll_interval
        self.client_id: str = str(uuid.uuid4())

        # Live progress from WS thread → callers
        self._progress_queue: queue.Queue = queue.Queue()
        self._ws_thread: Optional[threading.Thread] = None
        self._ws_stop = threading.Event()

        log.info(f"ComfyBridge bound to {self.base_url} (client_id={self.client_id[:8]}…)")

    # ── Connectivity ───────────────────────────────────────────────────────────

    def ping(self) -> bool:
        """Return True if ComfyUI is reachable."""
        try:
            self._get("/queue")
            return True
        except Exception:
            return False

    # ── Model discovery ────────────────────────────────────────────────────────

    def list_checkpoints(self) -> List[str]:
        """Return names of loaded checkpoint models."""
        try:
            info = self._get("/object_info/CheckpointLoaderSimple")
            return info.get("CheckpointLoaderSimple", {}).get(
                "input", {}
            ).get("required", {}).get("ckpt_name", [[]])[0]
        except Exception as e:
            log.warn(f"Could not list checkpoints: {e}")
            return []

    def list_loras(self) -> List[str]:
        """Return names of available LoRA files."""
        try:
            info = self._get("/object_info/LoraLoader")
            return info.get("LoraLoader", {}).get(
                "input", {}
            ).get("required", {}).get("lora_name", [[]])[0]
        except Exception as e:
            log.warn(f"Could not list LoRAs: {e}")
            return []

    def list_samplers(self) -> List[str]:
        """Return available KSampler sampler names."""
        try:
            info = self._get("/object_info/KSampler")
            return info.get("KSampler", {}).get(
                "input", {}
            ).get("required", {}).get("sampler_name", [[]])[0]
        except Exception as e:
            return []

    # ── Template resolution ────────────────────────────────────────────────────

    @staticmethod
    def resolve_template(workflow: Dict[str, Any], params: Dict[str, str]) -> Dict[str, Any]:
        """
        Replace all {{PLACEHOLDER}} tokens in a workflow dict with values from params.
        Works recursively on nested dicts and lists. Returns a deep copy — the original
        template is never mutated.
        """
        def _walk(obj: Any) -> Any:
            if isinstance(obj, str):
                def _sub(m: re.Match) -> str:
                    key = m.group(1)
                    return str(params.get(key, m.group(0)))  # leave unmatched tokens intact
                return _PLACEHOLDER_RE.sub(_sub, obj)
            if isinstance(obj, dict):
                return {k: _walk(v) for k, v in obj.items()}
            if isinstance(obj, list):
                return [_walk(item) for item in obj]
            return obj

        return _walk(json.loads(json.dumps(workflow)))  # deep copy via JSON round-trip

    # ── Workflow submission ────────────────────────────────────────────────────

    def submit_workflow(self, workflow: Dict[str, Any]) -> str:
        """
        Queue a workflow for execution. Returns the prompt_id string on success,
        or an error string on failure.
        """
        payload = json.dumps({"prompt": workflow, "client_id": self.client_id}).encode()
        try:
            result = self._post("/prompt", payload)
            prompt_id = result.get("prompt_id", "")
            if not prompt_id:
                return f"COMFY ERROR: no prompt_id in response: {result}"
            log.info(f"Workflow queued → prompt_id={prompt_id[:8]}…")
            return prompt_id
        except Exception as e:
            log.error(f"Workflow submission failed: {e}")
            return f"COMFY ERROR: {e}"

    # ── Result polling ─────────────────────────────────────────────────────────

    def wait_for_result(
        self,
        prompt_id: str,
        timeout: Optional[float] = None,
        on_progress: ProgressCallback = None,
    ) -> Tuple[bool, List[Dict[str, str]]]:
        """
        Block until prompt_id is complete (or timeout elapses).
        Returns (success, list_of_image_refs).

        Each image_ref is {"filename": str, "subfolder": str, "type": str}.
        On failure returns (False, []).
        """
        deadline = time.time() + (timeout or self.timeout)
        while time.time() < deadline:
            try:
                history = self._get(f"/history/{prompt_id}")
            except Exception as e:
                log.warn(f"History poll error: {e}")
                time.sleep(self.poll_interval)
                continue

            if prompt_id not in history:
                # Drain any progress events from the WS queue
                try:
                    event = self._progress_queue.get_nowait()
                    if on_progress and "value" in event:
                        on_progress(event.get("value", 0), event.get("max", 1), prompt_id)
                except queue.Empty:
                    pass
                time.sleep(self.poll_interval)
                continue

            # Completed — collect output images
            outputs = history[prompt_id].get("outputs", {})
            images: List[Dict[str, str]] = []
            for node_output in outputs.values():
                for img in node_output.get("images", []):
                    images.append(img)
            log.info(f"Prompt {prompt_id[:8]}… complete: {len(images)} image(s).")
            return True, images

        log.error(f"Prompt {prompt_id[:8]}… timed out after {timeout or self.timeout}s.")
        return False, []

    # ── Image download ─────────────────────────────────────────────────────────

    def fetch_image(self, image_ref: Dict[str, str]) -> Optional[bytes]:
        """
        Download a generated image by its ref dict. Returns raw bytes or None.
        """
        params = urllib.parse.urlencode({
            "filename": image_ref.get("filename", ""),
            "subfolder": image_ref.get("subfolder", ""),
            "type": image_ref.get("type", "output"),
        })
        try:
            with urllib.request.urlopen(f"{self.base_url}/view?{params}", timeout=30) as r:
                return r.read()
        except Exception as e:
            log.error(f"Image fetch failed for {image_ref}: {e}")
            return None

    # ── High-level: submit + wait + download ───────────────────────────────────

    def run_workflow(
        self,
        workflow: Dict[str, Any],
        params: Optional[Dict[str, str]] = None,
        on_progress: ProgressCallback = None,
        timeout: Optional[float] = None,
    ) -> Tuple[str, List[bytes]]:
        """
        Full pipeline: resolve template → submit → wait → download.
        Returns (prompt_id, list_of_image_bytes).
        On failure prompt_id is an error string and list is empty.
        """
        if params:
            workflow = self.resolve_template(workflow, params)

        prompt_id = self.submit_workflow(workflow)
        if prompt_id.startswith("COMFY ERROR"):
            return prompt_id, []

        # Start WS watcher if available
        self._ensure_ws_watcher()

        success, image_refs = self.wait_for_result(
            prompt_id, timeout=timeout, on_progress=on_progress
        )
        if not success:
            return prompt_id, []

        images = []
        for ref in image_refs:
            data = self.fetch_image(ref)
            if data:
                images.append(data)

        return prompt_id, images

    # ── Queue management ───────────────────────────────────────────────────────

    def interrupt(self) -> bool:
        """Cancel the currently executing generation. Returns True on success."""
        try:
            self._post("/interrupt", b"")
            return True
        except Exception as e:
            log.warn(f"Interrupt failed: {e}")
            return False

    def queue_depth(self) -> Tuple[int, int]:
        """Return (running, pending) counts."""
        try:
            q = self._get("/queue")
            return len(q.get("queue_running", [])), len(q.get("queue_pending", []))
        except Exception:
            return 0, 0

    # ── WebSocket watcher (non-blocking, best-effort) ─────────────────────────

    def _ensure_ws_watcher(self) -> None:
        if not HAS_WEBSOCKET:
            return
        if self._ws_thread and self._ws_thread.is_alive():
            return
        self._ws_stop.clear()
        self._ws_thread = threading.Thread(
            target=self._ws_worker, daemon=True, name="comfy-ws"
        )
        self._ws_thread.start()

    def _ws_worker(self) -> None:
        """Background thread: forward ComfyUI WS events to _progress_queue."""
        uri = f"{self.ws_url}/ws?clientId={self.client_id}"
        try:
            ws = _ws_lib.WebSocket()
            ws.connect(uri)
            ws.settimeout(5.0)
            while not self._ws_stop.is_set():
                try:
                    msg = ws.recv()
                    if msg:
                        try:
                            data = json.loads(msg)
                            if data.get("type") == "progress":
                                self._progress_queue.put(data.get("data", {}))
                        except json.JSONDecodeError:
                            pass
                except Exception:
                    break
            ws.close()
        except Exception as e:
            log.warn(f"WS watcher error (non-fatal): {e}")

    def stop_ws(self) -> None:
        """Signal the WebSocket watcher to stop (called at shutdown)."""
        self._ws_stop.set()

    # ── HTTP helpers ───────────────────────────────────────────────────────────

    def _get(self, path: str) -> Any:
        url = self.base_url + path
        req = urllib.request.Request(url, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read())

    def _post(self, path: str, body: bytes) -> Any:
        url = self.base_url + path
        req = urllib.request.Request(
            url, data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read())
