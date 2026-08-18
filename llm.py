"""
llm.py — The single neural interface, with offline-degraded mode.

Adds on top of the original:
  • Response cache  — the last CONFIG.llm.cache_size successful responses are
    persisted to llm_response_cache.json, keyed by prompt-type + content hash.
    On API failure the cache is checked before returning OFFLINE_REPLY.
  • brain.online flag — LLMClient.online (bool) is True while the API is
    reachable, False after any exception. Brain / dream_watcher read this to
    decide whether to skip LLM-dependent steps.
  • Prompt-type detection — system-prompt prefix maps to a label
    (architect / oracle / jurist / verifier / persona / generic) so cached
    replies stay loosely semantically relevant.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from typing import List, Optional, Dict

from openai import OpenAI

from config import CONFIG
from log import get_logger, heartbeat

log = get_logger("LLM")

OFFLINE_REPLY = "Cognitive error: neural link severed."

import re as _re_channel

_CHANNEL_MARKER = _re_channel.compile(r"<\|?channel\|?>(?:thought\b)?")


def _strip_thought_channel(text):
    """gemma-4-e4b emits harmony-style channel markers RAW when the serving
    template does not parse them: '<|channel>thought ...reasoning...
    <channel|>answer' (live 2026-08-12, all day -- reasoning_content was
    never populated for this model no matter how LM Studio was toggled).
    The text after the LAST marker is the actual answer; recover it instead
    of letting narration flood every consumer. All-thought output with no
    closing marker passes through unchanged -- the callers' voice guards
    handle that case."""
    if not text:
        return text
    try:
        parts = _CHANNEL_MARKER.split(text)
        if len(parts) > 1:
            tail = parts[-1].strip()
            head = "".join(parts[:-1]).strip()
            # Strip only when the marker separates thought from answer: text
            # before it, or 2+ markers. An opener-only marker (truncated
            # all-thought output) must pass UNCHANGED so the voice guard
            # still sees '<|channel' and voids it -- stripping it would
            # disguise narration as her voice.
            if tail and (head or len(parts) > 2):
                return tail
    except Exception:  # noqa: BLE001 -- sanitizer must never break a completion
        pass
    return text

# How many entries to keep in the on-disk cache (FIFO eviction once full).
_DEFAULT_CACHE_SIZE = 200

_CACHE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "llm_response_cache.json")


# ── Prompt-type detection ────────────────────────────────────────────────────

_TYPE_MARKERS: list[tuple[str, str]] = [
    ("architect",  "architect"),
    ("oracle",     "oracle"),
    ("jurist",     "jurist"),
    ("verifier",   "verif"),
    ("persona",    "persona"),
    ("curator",    "curator"),
    ("compass",    "compass"),
    ("loom",       "loom"),
    ("paper",      "paper"),
    ("mirror",     "mirror"),
]

def _prompt_type(system: str) -> str:
    low = (system or "").lower()
    for label, marker in _TYPE_MARKERS:
        if marker in low:
            return label
    return "generic"


def _cache_key(prompt_type: str, system: str, prompt: str) -> str:
    raw = f"{prompt_type}|{(system or '')[:200]}|{(prompt or '')[:400]}"
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


# ── Disk cache ───────────────────────────────────────────────────────────────

def _load_cache() -> dict:
    try:
        if os.path.exists(_CACHE_PATH):
            with open(_CACHE_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                return data
    except Exception:  # noqa: BLE001
        pass
    return {}


def _save_cache(cache: dict) -> None:
    try:
        with open(_CACHE_PATH, "w", encoding="utf-8") as f:
            json.dump(cache, f, ensure_ascii=False, separators=(",", ":"))
    except Exception as e:  # noqa: BLE001
        log.debug(f"[LLM] cache save skipped: {e}")


def _cache_get(cache: dict, key: str) -> Optional[str]:
    entry = cache.get(key)
    if isinstance(entry, dict):
        return entry.get("response")
    return None


def _cache_put(cache: dict, key: str, response: str, prompt_type: str,
               max_size: int = _DEFAULT_CACHE_SIZE) -> None:
    cache[key] = {"ts": time.time(), "response": response, "type": prompt_type}
    if len(cache) > max_size:
        # Evict oldest entry
        oldest = min(cache, key=lambda k: cache[k].get("ts", 0) if isinstance(cache[k], dict) else 0)
        del cache[oldest]


# ── The ceiling, as the server reports it ────────────────────────────────────
# Only LM Studio knows the loaded context length: the operator sets it in the
# UI, so no value in config.py can be trusted to match. Measured 2026-08-13:
# 13,181 loaded of 131,072 the model supports -- which is the wall behind
# every TRUNCATED MID-THOUGHT, and nothing in the logs had ever said so.

_CTX = {"loaded": 0, "max": 0, "at": 0.0}
_CTX_TTL_S = 300.0
_LAST_HEADROOM_WARN = 0.0
_HEADROOM_WARN_EVERY_S = 300.0


def _loaded_context(base_url: str) -> tuple:
    """(loaded, max) token capacity of whatever is in VRAM. (0, 0) if unknown."""
    now = time.time()
    if _CTX["at"] and (now - _CTX["at"]) < _CTX_TTL_S:
        return _CTX["loaded"], _CTX["max"]
    try:
        import json as _json  # noqa: PLC0415
        import urllib.request as _url  # noqa: PLC0415
        root = str(base_url or "").rstrip("/")
        if root.endswith("/v1"):
            root = root[:-3]
        with _url.urlopen(root + "/api/v0/models", timeout=3) as r:
            doc = _json.loads(r.read().decode("utf-8", "replace"))
        for m in doc.get("data", []):
            if m.get("state") == "loaded":
                _CTX["loaded"] = int(m.get("loaded_context_length") or 0)
                _CTX["max"] = int(m.get("max_context_length") or 0)
                break
    except Exception as _ce:  # noqa: BLE001 -- never let a metrics read break a call
        log.debug(f"[LLM] context read skipped: {_ce}")
    _CTX["at"] = now
    return _CTX["loaded"], _CTX["max"]


def _usage_of(response) -> tuple:
    """(prompt_tokens, completion_tokens) or (0, 0)."""
    try:
        u = getattr(response, "usage", None)
        return (int(getattr(u, "prompt_tokens", 0) or 0),
                int(getattr(u, "completion_tokens", 0) or 0))
    except Exception:  # noqa: BLE001
        return (0, 0)


# ── LLMClient ────────────────────────────────────────────────────────────────

class LLMClient:
    """A thin, defensive wrapper around the local OpenAI-compatible endpoint."""

    def __init__(self, cfg=CONFIG):
        self.cfg = cfg
        import httpx as _httpx
        # max_retries=0 + short connect timeout: a down LM Studio fails in ~3s
        # instead of a multi-second backoff storm; read stays generous so a live
        # but slow CPU model still has time to answer (audit 2026-06-28).
        # Read timeout comes from CONFIG (ASTRA_LLM_TIMEOUT, default 1200s).
        # It was hard-coded 180s while cfg.llm.request_timeout said 1200 --
        # the config was decorative. Live 2026-08-10 16:07 with a 27B on an
        # 8GB card: completions ran 155-175s and were thrown away at the
        # 180s wall, wasting the entire generation. Connect stays 3s so a
        # DOWN server still fails fast (that distinction is the point).
        _read_to = float(getattr(cfg.llm, "request_timeout", 1200.0) or 1200.0)
        self._client = OpenAI(base_url=cfg.llm.base_url, api_key=cfg.llm.api_key,
                              max_retries=0,
                              timeout=_httpx.Timeout(_read_to, connect=3.0))
        self._online: bool = True          # set False on API failure, True on success
        self._cache: dict = _load_cache()
        self._cache_size: int = getattr(getattr(cfg, "llm", None), "cache_size",
                                        _DEFAULT_CACHE_SIZE)
        _local_on = os.environ.get("ASTRA_ARCHITECT_LOCAL", "0") == "1"
        _local_path = (os.environ.get("ASTRA_ARCHITECT_MODEL_PATH") or "").strip()
        if _local_on and _local_path:
            log.info(
                f"Neural interface: LOCAL disk model first "
                f"({_local_path}) | remote fallback {cfg.llm.base_url} "
                f"(model id: {cfg.llm.model[:32]}…)"
            )
        else:
            log.info(f"Neural interface bound to {cfg.llm.base_url} (model: {cfg.llm.model[:32]}…)")

    @property
    def online(self) -> bool:
        return self._online

    def probe(self, timeout_s: Optional[float] = None) -> bool:
        """Ask for one token. Is there actually a model that will answer?

        A GET on /v1/models is not enough. Measured 2026-08-13 21:35: the
        server answered 200 with all thirteen models in state "not-loaded".
        Server-up and model-loaded are different facts and only a real
        completion distinguishes them.

        Deliberately does not go through query(): no cache read (a cached
        hit would report a dead link as alive, which is the exact failure
        this exists to detect), no cache write (a one-token stub is not an
        answer worth keeping), and its own short timeout so a probe cannot
        block a caller for the 20-minute request timeout. It sets _online
        exactly as a real call does, so nothing else needs new state.
        """
        if timeout_s is None:
            timeout_s = float(getattr(getattr(self.cfg, "project", None),
                                      "link_probe_timeout_s", 45.0) or 45.0)
        try:
            timeout_s = float(os.environ.get("ASTRA_LINK_PROBE_TIMEOUT_S",
                                             timeout_s))
        except (TypeError, ValueError):
            pass
        try:
            r = self._client.chat.completions.create(
                model=self.cfg.llm.model,
                messages=[{"role": "user", "content": "ping"}],
                max_tokens=1,
                temperature=0.0,
                timeout=timeout_s,
            )
            ok = bool(getattr(r, "choices", None))
        except Exception as _pe:  # noqa: BLE001 -- a probe must never raise
            log.debug(f"[LLM] probe: still down ({_pe.__class__.__name__}: {_pe})")
            self._online = False
            return False
        if ok and not self._online:
            log.info("[LLM] Neural link restored - a model answered a probe.")
        self._online = bool(ok)
        return bool(ok)

    # ---------------------------------------------------------------- text
    def query(
        self,
        prompt: str,
        system: Optional[str] = None,
        temp: float = 0.7,
        history: Optional[List[Dict[str, str]]] = None,
        max_tokens: Optional[int] = None,
        allow_type_fallback: bool = True,
    ) -> str:
        """
        Core text completion. Returns the assistant text, or a cached/sentinel
        string on failure — never raises, so callers stay simple.

        allow_type_fallback: on failure, may the most recent answer of the same
        prompt TYPE stand in? That is a sensible degradation for a tool call
        and a lie in a conversation -- it answers whatever was asked with
        whatever was last said. Live 2026-08-14 16:39 it returned a 4,500-char
        political essay, verbatim and tagged, to a guest's second question.
        The exact-key cache above it is unaffected: replaying the answer to
        THIS question is honest.
        """
        if system:
            _sys = system
        else:
            # Her identity is the genesis prompt with her own charter laid
            # over it (charter.py). Falls back to the bare origin.
            try:
                from charter import identity_prompt as _idp  # noqa: PLC0415
                _sys = _idp(self.cfg)
            except Exception:  # noqa: BLE001
                _sys = self.cfg.system_prompt
        _ptype = _prompt_type(_sys)
        _key = _cache_key(_ptype, _sys, prompt)

        messages: List[Dict[str, str]] = [{"role": "system", "content": _sys}]
        if history:
            messages.extend(history)
        messages.append({"role": "user", "content": prompt})

        # LOCAL disk model first (models/qwen2.5-coder-7b). LM Studio is optional.
        # ASTRA_ARCHITECT_LOCAL=1 + ASTRA_ARCHITECT_LOCAL_ALL=1 (defaults) route all
        # prompt types here. ASTRA_LLM_LOCAL_ONLY=1 skips the remote endpoint entirely
        # when the local model is enabled (user does not need LM Studio open).
        _local_only = os.environ.get("ASTRA_LLM_LOCAL_ONLY", "0") == "1"
        try:
            import local_architect as _la
            if _la.should_route_local(_ptype) or _local_only:
                # even if should_route is false, local_only still tries local when enabled
                if _la.architect_local_enabled() or _local_only:
                    # force route when local_only: temporarily allow all types
                    _local = _la.generate(
                        messages, temp=temp,
                        max_tokens=max_tokens or self.cfg.llm.max_tokens)
                    if _local:
                        if not self._online:
                            log.info("[LLM] Neural link online via on-disk model (no LM Studio).")
                        self._online = True
                        _cache_put(self._cache, _key, _local, _ptype, self._cache_size)
                        _save_cache(self._cache)
                        return _local
                    if _local_only:
                        log.warning(
                            "[LLM] LOCAL_ONLY set but on-disk model returned nothing "
                            f"for {_ptype} — check ASTRA_ARCHITECT_MODEL_PATH / VRAM."
                        )
                        self._online = False
                        cached = _cache_get(self._cache, _key)
                        if cached:
                            return f"[CACHED — local model miss] {cached}"
                        return OFFLINE_REPLY
        except Exception as _le:  # noqa: BLE001 -- local route must never break the caller
            log.debug(f"[LLM] local architect route skipped: {_le}")
            if _local_only:
                log.error(f"[LLM] LOCAL_ONLY local route failed: {_le}")
                self._online = False
                return OFFLINE_REPLY

        try:
            # Heartbeat: local CPU inference can take minutes and the request
            # timeout is 20 min -- without a pulse this wait is indistinguishable
            # from a hang (live 2026-07-12).
            with heartbeat(log, f"{_ptype} completion ({self.cfg.llm.model[:28]})"):
                response = self._client.chat.completions.create(
                    model=self.cfg.llm.model,
                    messages=messages,
                    max_tokens=max_tokens or self.cfg.llm.max_tokens,
                    temperature=temp,
                )
            content = self._extract(response)
            if content is not None:
                # Successful call — update online flag and cache
                if not self._online:
                    log.info("[LLM] Neural link restored — back online.")
                self._online = True
                # A call that lands near the ceiling is the one that will
                # truncate next time. Say so once every few minutes -- often
                # enough to be a warning, rare enough not to become the
                # 62-line spin this codebase spent an evening removing.
                try:
                    global _LAST_HEADROOM_WARN
                    _pt, _ct = _usage_of(response)
                    _ld, _mx = _loaded_context(self.cfg.llm.base_url)
                    _used = _pt + _ct
                    if (_ld and _used >= _ld * 0.85
                            and (time.time() - _LAST_HEADROOM_WARN)
                            > _HEADROOM_WARN_EVERY_S):
                        _LAST_HEADROOM_WARN = time.time()
                        log.warning(
                            f"[LLM] context headroom low: {_ptype} used "
                            f"{_used} tok (prompt {_pt} + output {_ct}) of "
                            f"{_ld} loaded — {100.0 * _used / _ld:.0f}%. "
                            f"This model supports {_mx or '?'}; raising the "
                            f"loaded context in LM Studio is the cheapest fix.")
                except Exception as _he:  # noqa: BLE001
                    log.debug(f"[LLM] headroom check skipped: {_he}")
                _cache_put(self._cache, _key, content, _ptype, self._cache_size)
                _save_cache(self._cache)
                return content
            return OFFLINE_REPLY

        except Exception as e:  # noqa: BLE001 — deliberately broad; LLM must never crash the agent
            log.error(f"Text completion failed: {e}")
            self._online = False
            # Try to serve a cached response
            cached = _cache_get(self._cache, _key)
            if cached:
                log.warning(f"[LLM] OFFLINE — serving cached {_ptype} response.")
                return f"[CACHED — API offline] {cached}"
            # type-wide cache fallback: last successful reply of same prompt type
            if not allow_type_fallback:
                log.warning(f"[LLM] OFFLINE — {_ptype} may not borrow another "
                            f"answer; saying so instead.")
                return OFFLINE_REPLY
            try:
                _typed = [
                    (v.get("ts", 0), v.get("response"))
                    for v in self._cache.values()
                    if isinstance(v, dict) and v.get("type") == _ptype and v.get("response")
                ]
                if _typed:
                    _typed.sort(key=lambda x: x[0], reverse=True)
                    log.warning(
                        f"[LLM] OFFLINE — serving type-wide cached {_ptype} response."
                    )
                    return f"[CACHED — API offline / type-fallback] {_typed[0][1]}"
            except Exception as _cf:  # noqa: BLE001
                log.debug(f"[LLM] type-wide cache fallback skipped: {_cf}")
            log.warning("[LLM] OFFLINE — no cache hit. Returning sentinel.")
            return OFFLINE_REPLY

    # -------------------------------------------------------------- vision
    def vision(self, prompt: str, base64_jpeg: str, temp: Optional[float] = None) -> str:
        """
        Multimodal completion over a single base64 JPEG. Returns a description
        string, or a 'SYSTEM ERROR:' string the caller can surface.
        """
        # P5.6: local eyes first. When ASTRA_VISION_LOCAL=1 + a model path is set,
        # serve the SEE from an in-process VLM (Gemma-3n). Any miss returns None and
        # we fall through to the LM Studio path below -- vision can't be broken by it.
        try:
            import local_vision as _lv
            if _lv.should_route_vision_local():
                _local_desc = _lv.describe(prompt, base64_jpeg)
                if _local_desc:
                    self._online = True
                    return _local_desc
        except Exception as _ve:  # noqa: BLE001 -- local route must never break vision
            log.debug(f"[LLM] local vision route skipped: {_ve}")

        # No DEDICATED vision model configured: resolved_vision_model() would fall back
        # to the main TEXT model, which rejects image payloads. Degrade cleanly instead
        # of shipping an image at a text model and erroring. (audit 2026-07-08)
        if not self.cfg.llm.vision_model:
            return ("VISION UNAVAILABLE: no dedicated vision model is configured. Load a "
                    "small VLM in LM Studio (e.g. Qwen2-VL-2B-Instruct or moondream2) and "
                    "set ASTRA_VISION_MODEL to its model id. Text cognition is unaffected.")
        try:
            response = self._client.chat.completions.create(
                model=self.cfg.llm.resolved_vision_model(),
                temperature=temp if temp is not None else self.cfg.temp.vision,
                max_tokens=self.cfg.llm.max_tokens,
                messages=[{
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url",
                         "image_url": {"url": f"data:image/jpeg;base64,{base64_jpeg}"}},
                    ],
                }],
            )
            content = self._extract(response)
            if not content:
                log.error("Vision server returned an empty/blank payload.")
                return ("SYSTEM ERROR: Visual Cortex accepted the transmission but returned a "
                        "blank canvas (likely a VRAM or context limit on the local server).")
            self._online = True
            return content
        except Exception as e:  # noqa: BLE001
            # Do NOT flip self._online here: a vision failure (e.g. the loaded VLM
            # choking on an image) says nothing about TEXT availability at the same
            # endpoint. Flipping the whole brain offline on a failed image read was a
            # category error that idled cognition. (audit 2026-07-08)
            log.error(f"Vision call threw: {e}")
            return f"SYSTEM ERROR: Visual Cortex failed to process image. {e}"

    # ------------------------------------------------------------- helpers
    @staticmethod
    def _extract(response) -> Optional[str]:
        """
        Defensively pull message content out of a completion. Local servers under
        memory pressure return malformed objects; this consolidates the defence.

        REASONING MODELS: bonsai-27b and kin emit their thinking in a separate
        `reasoning_content` field and the answer in `content`. When the token
        budget runs out mid-thought the server returns finish_reason="length"
        with content EMPTY -- measured live 2026-08-10: 1199 of 1200 tokens
        spent reasoning, 5713 characters of thinking, nothing said. That is a
        budget failure, not a dead server, and callers were reading it as
        "neural link severed". Log the real cause so the next person to see
        this in a log is not sent hunting for a network fault.
        """
        if not response or getattr(response, "choices", None) is None:
            return None
        if len(response.choices) == 0 or response.choices[0] is None:
            return None
        choice = response.choices[0]
        message = getattr(choice, "message", None)
        content = getattr(message, "content", None) if message else None
        if content is None or str(content).strip() in ("", "None"):
            _reasoning = getattr(message, "reasoning_content", None) if message else None
            _finish = str(getattr(choice, "finish_reason", "") or "")
            if _reasoning and _finish == "length":
                # f-string, NOT printf args: this project's logger takes a
                # single message (live 2026-08-10 20:46, "_Logger.warning()
                # takes 2 positional arguments but 3 were given" turned a
                # GOOD completion into a hard failure and dropped her
                # offline -- the error handler became the error).
                # Say the budget, not just what was lost. This used to
                # report the discarded characters and nothing about the
                # ceiling that was hit, so "how many is enough?" could
                # only ever be guessed at (Jasper, 2026-08-13).
                _pt, _ct = _usage_of(response)
                _ld, _mx = _loaded_context(CONFIG.llm.base_url)
                log.warning(
                    f"[LLM] TRUNCATED MID-THOUGHT: the whole output budget "
                    f"went on reasoning ({len(str(_reasoning))} chars of "
                    f"thinking, no answer). prompt={_pt} tok, "
                    f"output={_ct} tok, context loaded={_ld or '?'} of "
                    f"{_mx or '?'} the model supports. The server is UP. "
                    f"Raise max_tokens if output is the binding limit; raise "
                    f"the LOADED CONTEXT in LM Studio if prompt+output is "
                    f"near it; shrink the prompt if it dominates.")
            elif _finish == "length":
                _pt, _ct = _usage_of(response)
                _ld, _mx = _loaded_context(CONFIG.llm.base_url)
                log.warning(
                    f"[LLM] TRUNCATED: output budget exhausted with no "
                    f"content. prompt={_pt} tok, output={_ct} tok, context "
                    f"loaded={_ld or '?'} of {_mx or '?'}. The server is UP; "
                    f"raise max_tokens or the loaded context.")
            return None
        return _strip_thought_channel(content)
