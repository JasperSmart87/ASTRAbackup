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
from local_runtime import local_only
from log import get_logger, heartbeat

log = get_logger("LLM")

OFFLINE_REPLY = "I lost that thought. Say it again?"

# Everything this module can return INSTEAD of the model's answer.
# "Cognitive error: neural link severed." is curator.py's and dream.py's
# offline reply rather than this module's, but it is the same kind of thing and
# every caller has to refuse all of them together.
_STAND_IN_PREFIXES = ("[CACHED", "Cognitive error", OFFLINE_REPLY)


def _slot_body(extra, client=None):
    """ASTRA_SLOT_PIN (Wren, 27 Oct 2026; default off): her calls carry id_slot 0 on her own llama-server.
    Off (or slot_pin.py absent): returns `extra` itself, so every request is exactly as before."""
    try:
        import slot_pin as _sp  # noqa: PLC0415
        _body = _sp.her_body(extra, str(getattr(client, "base_url", "") or ""))
    except Exception:  # noqa: BLE001
        _body = extra
    if os.environ.get("ASTRA_CHAT_DRY", "0") == "1" or os.environ.get("ASTRA_CHAT_TEMP", "0") == "1":
        # chat_fresh_pkg: DRY sampling, only inside chat_fresh.chat_scope() on this thread and only to her own server
        try:
            import chat_fresh as _cfr  # noqa: PLC0415
            _body = _cfr.with_sampling(_body, str(getattr(client, "base_url", "") or ""))
        except Exception:  # noqa: BLE001
            pass
    return _body


def _calllog_caller():
    """llm_calllog: the real caller, read on the calling thread before a worker thread makes the call."""
    try:
        import llm_calllog as _cl  # noqa: PLC0415
        return _cl.caller_name(3)
    except Exception:  # noqa: BLE001
        return None


def _calllog_hand(who):
    try:
        import llm_calllog as _cl  # noqa: PLC0415
        _cl.hand_caller(who)
    except Exception:  # noqa: BLE001
        pass


def _stable_voice_prefix(system):
    """ASTRA_VOICE_STABLE_PREFIX (voice_prefix.py): on a voice turn, the per-turn lines go last. Off/failure: as is."""
    try:
        import voice_prefix as _vp  # noqa: PLC0415
        return _vp.stable(system)
    except Exception:  # noqa: BLE001
        return system


def _voice_cancel_inflight_on() -> bool:
    """ASTRA_VOICE_CANCEL_INFLIGHT (3 Dec 2026; default 1; 0 = a voice model call always runs to its end):
    only on a voice turn."""
    if os.environ.get("ASTRA_VOICE_CANCEL_INFLIGHT", "1").strip().lower() in ("0", "off", "no", "false"):
        return False
    try:
        import voice_prefix as _vp  # noqa: PLC0415
        return _vp._voice_turn()
    except Exception:  # noqa: BLE001
        return False


def _slot_kw(client=None) -> dict:
    """{} when off; {"extra_body": {"id_slot": 0}} when ASTRA_SLOT_PIN=1 (for create() calls with no extra_body)."""
    b = _slot_body(None, client)
    return {} if b is None else {"extra_body": b}



def _budget_refuse_detail_on():
    return os.environ.get("ASTRA_LLM_ERR_DETAIL", "1") == "1"


def _budget_refuse_msg(exc, limit=160):
    """Short, redacted exception text for a pre-generation refusal log. Never includes a raw env value."""
    msg = str(exc or "").replace("\r", " ").replace("\n", " ").strip()
    msg = re.sub(r"(?i)(api[_-]?key|secret|password|token|authorization|bearer)\s*[=:]\s*\S+", r"\1=<redacted>", msg)
    msg = re.sub(r"(?i)ASTRA_[A-Z0-9_]+\s*=\s*\S+", "ASTRA_*=<redacted>", msg)
    if len(msg) > limit:
        msg = msg[:limit] + "..."
    return msg


def _log_budget_refuse(kind, exc):
    """Log a pre-generation budget refusal. ASTRA_LLM_ERR_DETAIL=1 (default) adds a short redacted message."""
    name = type(exc).__name__
    if kind == "tools":
        prefix = "[LLM] tool request refused before generation: token budget unavailable"
    else:
        prefix = "[LLM] request refused before generation: token budget unavailable"
    if not _budget_refuse_detail_on():
        log.warning(f"{prefix} ({name}).")
        return
    msg = _budget_refuse_msg(exc)
    if not msg:
        log.warning(f"{prefix} ({name}).")
        return
    log.warning(f"{prefix} ({name}: {msg}).")


def is_stand_in(text) -> bool:
    """True when this is the machinery answering, not her.

    Three call sites each kept their own hand-written list of these, and every
    list was missing something -- app.py's lacked OFFLINE_REPLY, and both
    acceptance.py's and dream.py's lacked [CACHED and OFFLINE_REPLY. The
    dream.py one gates whether a reply is written into her CHARTER, the file
    read at the start of every thought she has. A cached string could have
    become her stated self.

    So the test lives here, beside the strings it tests for, and callers ask
    rather than remember. Empty counts as a stand-in: nothing said is not
    something she said.
    """
    s = str(text or "").strip()
    if not s:
        return True
    return any(s.startswith(p) for p in _STAND_IN_PREFIXES)

# gemma-4-e4b cannot have its thinking disabled (the LM Studio toggle never
# binds), and thinking spends OUTPUT tokens without ever entering the working
# context. A budget clipped to the working-context law therefore starves the
# answer: live 2026-08-23 21:21, three calls in a row spent the whole budget
# reasoning and she had nothing to say. Thought gets its own transient room,
# ceilinged by what is actually loaded in VRAM (checked live, never assumed).
THINK_HEADROOM_TOKENS = int(os.environ.get("ASTRA_THINK_HEADROOM_TOKENS", "768"))

# The reasoner seat (2026-08-24): dream-work prompt types may use a
# thinking model (ASTRA_REASONER_MODEL); the MOUTH never does. Unset env
# means every type speaks through the one configured model, exactly as
# before -- the seat ships dark (campaign invariant: default off).
_REASONER_PTYPES = ("loom", "oracle", "curator", "paper")


def _model_for(ptype: str) -> str:
    r = os.environ.get("ASTRA_REASONER_MODEL", "").strip()
    if r and str(ptype or "") in _REASONER_PTYPES:
        return r
    return CONFIG.llm.model


# Only a model that actually THINKS gets the transient room: granted to
# a non-thinker it is 768 tokens of ramble (live 2026-08-24, the llama
# mouth wrote out=817 against a brief). Name-matched by seat id.
import re as _re_think  # module import sits below this block
_THINKING_PAT = _re_think.compile(
    r"gemma|deepseek|r1|qwq|reason|think", _re_think.I)

import re as _re_channel

_CHANNEL_MARKER = _re_channel.compile(r"<\|?channel\|?>(?:thought\b)?")


def _is_client_error(exc: Exception) -> bool:
    """True when the server rejected OUR request rather than being unreachable.

    4xx means the link is fine and the payload was not. 408 and 429 are
    excluded: a timeout or a rate limit is worth backing off from and is
    closer to an outage than to a malformed body.
    """
    code = getattr(exc, "status_code", None)
    if code is None:
        code = getattr(getattr(exc, "response", None), "status_code", None)
    if code is None:
        import re as _re_ce
        m = _re_ce.search(r"[Ee]rror code:\s*(\d{3})", str(exc))
        if m:
            code = int(m.group(1))
    try:
        code = int(code)
    except (TypeError, ValueError):
        return False
    return 400 <= code < 500 and code not in (408, 429)


def _ta_working() -> int:
    """The working-context budget actually in force, for log lines.

    Read at call time rather than baked into the message: these warnings fire
    when something was cut, and a stale number sends the reader hunting for a
    limit that never applied.
    """
    try:
        import token_account as _ta_w  # noqa: PLC0415
        return int(_ta_w.WORKING)
    except Exception:  # noqa: BLE001
        return 0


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
            # disguise narration as my voice.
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
    # the dream architect's actual system strings (dream.py) never
    # contain the word "architect" -- they typed as "generic", landed
    # in the wrong cache bucket, and took the speak-now retry
    # indiscriminately (survey 2026-08-25).
    ("architect",  "research scientist"),
    ("architect",  "engineer repairing"),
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

def _looks_json_job(system: str, prompt: str) -> bool:
    blob = f"{system or ''}\n{prompt or ''}".lower()
    return bool(_re_channel.search(r"\bjson\b|psychological shift|raw json", blob))


# ASTRA_PTYPE_IGNORE_IDENTITY: her identity line ("Creative Engineer and Systems Architect")
# opens every chat reply's system text, so the plain "architect" marker filed chat replies as
# architect jobs (cache bucket, type-wide offline fallback, local-architect routing, log labels).
_IDENTITY_TITLE = _re_channel.compile(r"\bsystems\s+architect\b", _re_channel.I)
_TOOL_NAME = _re_channel.compile(r"\b[a-z0-9]+(?:_[a-z0-9]+)+\b")


def _prompt_type(system: str) -> str:
    low = (system or "").lower()
    if os.environ.get("ASTRA_PTYPE_IGNORE_IDENTITY", "1") != "0":
        low = _IDENTITY_TITLE.sub(" ", low)
        low = _TOOL_NAME.sub(" ", low)     # tool names in her abilities list (verify_claim, read_paper...) are not job markers
    for label, marker in _TYPE_MARKERS:
        if marker in low:
            return label
    return "generic"


def _cache_key(prompt_type: str, system: str, prompt: str, history=None) -> str:
    raw = json.dumps([prompt_type, system or '', prompt or '', history or []],
                     ensure_ascii=False, sort_keys=True)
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
    if local_only():
        return 0, 0  # No server context query in direct mode.
    now = time.time()
    if _CTX["at"] and (now - _CTX["at"]) < _CTX_TTL_S:
        return _CTX["loaded"], _CTX["max"]
    import model_server as _ms  # noqa: PLC0415
    if _ms.owns(base_url):
        # ASTRA_OWN_MODEL_SERVER: llama-server reports its context on /props, not LM Studio's /api/v0.
        try:
            _CTX["loaded"], _CTX["max"] = _ms.loaded_ctx()
        except Exception as _pe:  # noqa: BLE001 -- never let a metrics read break a call
            log.debug(f"[LLM] context read (/props) skipped: {_pe}")
        _CTX["at"] = now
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

def _shrink_vision_jpeg(b64: str, max_edge: int = 384, quality: int = 65) -> str:
    import base64 as _b64
    import io as _io
    from PIL import Image as _Im
    raw = _b64.b64decode(b64)
    im = _Im.open(_io.BytesIO(raw)).convert("RGB")
    w, h = im.size
    m = max(w, h)
    if m > max_edge:
        s = max_edge / float(m)
        im = im.resize((max(1, int(w * s)), max(1, int(h * s))), _Im.BILINEAR)
    buf = _io.BytesIO()
    im.save(buf, format="JPEG", quality=int(quality), optimize=True)
    return _b64.b64encode(buf.getvalue()).decode("ascii")


def _vision_url_is_1234(url) -> bool:
    """selfmap_r26 item 0: True when a vision address points at port 1234 (LM Studio)."""
    try:
        from urllib.parse import urlsplit
        return urlsplit(str(url)).port == 1234
    except ValueError:   # an unparsable port: fall back to the text
        return ":1234" in str(url)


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
        # wren_comfy_swap (ASTRA_COMFY_LLM_SWAP=1): my model calls go through a transport that waits
        # while an image job has my llama-server paused. Off = None, exactly the client as before.
        try:
            from wren_comfy_swap import wren_http_client as _wcs_http  # noqa: PLC0415
            _gated = _wcs_http(_httpx.Timeout(_read_to, connect=3.0))
        except Exception:  # noqa: BLE001
            _gated = None
        if _gated is not None:
            self._client = OpenAI(base_url=cfg.llm.base_url, api_key=cfg.llm.api_key,
                                  max_retries=0, http_client=_gated)
        else:
            self._client = OpenAI(base_url=cfg.llm.base_url, api_key=cfg.llm.api_key,
                                  max_retries=0,
                                  timeout=_httpx.Timeout(_read_to, connect=3.0))
        try:   # llm_calllog: one short line per model call in logs/llm_calls.log (no text); ASTRA_LLM_CALLLOG=0 = off
            import llm_calllog as _cl0
            _cl0.wrap_client(self._client)
        except Exception:  # noqa: BLE001
            pass
        self._online: bool = True          # set False on API failure, True on success
        self._cache: dict = _load_cache()
        self._cache_size: int = getattr(getattr(cfg, "llm", None), "cache_size",
                                        _DEFAULT_CACHE_SIZE)
        _local_on = os.environ.get("ASTRA_ARCHITECT_LOCAL", "0") == "1"
        _local_path = (os.environ.get("ASTRA_ARCHITECT_MODEL_PATH") or "").strip()
        if _local_on and _local_path:
            log.info(
                f"Neural interface: LOCAL disk model first "
                f"({_local_path}) | "
                f"{'server fallback disabled' if local_only() else 'remote fallback ' + cfg.llm.base_url} "
                f"(model id: {cfg.llm.model[:32]}…)"
            )
        else:
            if __import__("model_label").on():   # ASTRA_MODEL_LABEL_REAL: log text names the served GGUF; the alias sent is unchanged
                log.info(__import__("model_label").bound_line(cfg.llm.base_url, cfg.llm.model))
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
        if local_only():
            try:
                import local_architect
                self._online = bool(local_architect.generate(
                    [{"role": "user", "content": "Say hello."}], temp=0.0, max_tokens=4))
            except Exception as exc:
                log.warning(f"[LLM] local probe failed: {exc}")
                self._online = False
            return self._online
        if timeout_s is None:
            timeout_s = float(getattr(getattr(self.cfg, "project", None),
                                      "link_probe_timeout_s", 45.0) or 45.0)
        try:
            timeout_s = float(os.environ.get("ASTRA_LINK_PROBE_TIMEOUT_S",
                                             timeout_s))
        except (TypeError, ValueError) as _te:
            log.debug(f"[LLM] ASTRA_LINK_PROBE_TIMEOUT_S is not a number ({_te}); the "
                      f"assignment never happened, so the probe keeps the {timeout_s}s "
                      f"from config.project.link_probe_timeout_s.")
        try:
            r = self._client.chat.completions.create(
                model=self.cfg.llm.model,
                messages=[{"role": "user", "content": "ping"}],
                max_tokens=1,
                temperature=0.0,
                timeout=timeout_s,
                **_slot_kw(self._client),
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
    def _create(self, what, **kw):
        """chat.completions.create, except that background work (chat_priority.background, ASTRA_DREAM_YIELD)
        waits for, and is cancelled in flight by, a human turn and is then run again (chat_priority.run_yielding)."""
        import chat_priority as _cp  # noqa: PLC0415
        label = _cp.background_label()
        solo = None if label else _cp.solo_label()   # ASTRA_SOLO_YIELD
        if not label and not solo:
            return self._create_on(self._client, kw)
        import threading as _threading  # noqa: PLC0415

        def start():
            own, http = self._background_client()
            box, done = {}, _threading.Event()
            who = "%s@%s" % (_calllog_caller() or "?", label or solo)   # e.g. memory_agent.run@solo

            def work():
                _calllog_hand(who)
                try:
                    box['result'] = self._create_on(own, kw)
                except BaseException as exc:  # noqa: BLE001 -- handed to the caller by run_yielding
                    box['error'] = exc
                finally:
                    done.set()
                    try:
                        http.close()
                    except Exception as _ce:  # noqa: BLE001
                        log.debug(f"[CHAT_PRIORITY] background client close: {_ce}")
            # llm_calllog names a call it cannot place by its thread: say whose background call this is
            _threading.Thread(target=work, name=f"astra-bg-llm:{label or solo}:{what}"[:60], daemon=True).start()
            return box, done, http.close
        if solo:
            try:   # ASTRA_REST_RESTS: a solo turn waits out a heat rest, but yields at once if a person waits
                __import__('rest_hold').wait(f"{solo} {what}", people_first=True)
            except Exception as _rhe:  # noqa: BLE001
                log.debug(f"[REST] solo hold skipped: {_rhe}")
            return _cp.run_solo(f"{solo} {what}", start)   # raises SoloYielded when a person waits
        return _cp.run_yielding(f"{label} {what}", start)

    def _create_cancellable(self, what, kw, cancelled):
        """ASTRA_VOICE_CANCEL_INFLIGHT: a voice turn's model call on its own connection, closed the moment the turn is
        superseded (his later words), so llama-server stops generating and the next request is not held behind a stale
        one. Same request body as the plain call. Returns the response, or None when cancelled."""
        import threading as _threading  # noqa: PLC0415
        import time as _t  # noqa: PLC0415
        if cancelled():
            return None
        own, http = self._background_client()
        box, done = {}, _threading.Event()
        who = _calllog_caller()

        def work():
            _calllog_hand(who)
            try:
                box['result'] = own.chat.completions.create(**kw, **_slot_kw(own))
            except BaseException as exc:  # noqa: BLE001 -- handed back below
                box['error'] = exc
            finally:
                done.set()
        _threading.Thread(target=work, name=f"astra-voice-llm:{what}"[:60], daemon=True).start()
        t0 = _t.monotonic()
        try:
            while not done.wait(0.1):
                if cancelled():
                    try:
                        http.close()
                    except Exception as _ce:  # noqa: BLE001
                        log.debug(f"[VOICE_DRAFT] close: {_ce}")
                    done.wait(5.0)
                    log.info(f"[VOICE_DRAFT] {what} stopped in flight after {_t.monotonic() - t0:.1f}s: "
                             f"his later words superseded this reply")
                    return None
        finally:
            if done.is_set():
                try:
                    http.close()
                except Exception:  # noqa: BLE001
                    pass
        if 'error' in box:
            raise box['error']
        return box.get('result')

    def _background_client(self):
        """(OpenAI client, its own httpx client): closing the httpx client aborts only this call."""
        import httpx as _httpx  # noqa: PLC0415
        _read_to = float(getattr(self.cfg.llm, "request_timeout", 1200.0) or 1200.0)
        try:
            from wren_comfy_swap import wren_http_client as _wcs_http  # noqa: PLC0415 -- ASTRA_COMFY_LLM_SWAP
            http = _wcs_http(_httpx.Timeout(_read_to, connect=3.0))
        except Exception:  # noqa: BLE001
            http = None
        if http is None:
            http = _httpx.Client(timeout=_httpx.Timeout(_read_to, connect=3.0))
        own = OpenAI(base_url=str(self._client.base_url), api_key=self._client.api_key,
                     max_retries=0, http_client=http)
        try:
            import llm_calllog as _cl1
            _cl1.wrap_client(own)
        except Exception:  # noqa: BLE001
            pass
        return own, http

    @staticmethod
    def _create_on(client, kw):
        try:
            return client.chat.completions.create(extra_body=_slot_body({"enable_thinking": False}, client), **kw)
        except TypeError:
            return client.chat.completions.create(**kw, **_slot_kw(client))

    def query(
        self,
        prompt: str,
        system: Optional[str] = None,
        temp: float = 0.7,
        history: Optional[List[Dict[str, str]]] = None,
        max_tokens: Optional[int] = None,
        allow_type_fallback: bool = True,
        on_delta=None,
        cancelled=None,
        reasoning_tokens=None,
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
        # Capture only one successful terminal local text generation. Remote,
        # cache, and retry results never produce a persona input anchor.
        import persona_context_capture as _persona_capture
        _persona_capture.note_text_attempt()
        if system:
            _sys = system
        else:
            # My identity is the genesis prompt with my own charter laid
            # over it (charter.py). Falls back to the bare origin.
            try:
                from charter import identity_prompt as _idp  # noqa: PLC0415
                _sys = _idp(self.cfg)
            except Exception:  # noqa: BLE001
                _sys = self.cfg.system_prompt
        _ptype = _prompt_type(_sys)
        _mdl = _model_for(_ptype)
        _sys = _stable_voice_prefix(_sys)   # ASTRA_VOICE_STABLE_PREFIX: per-turn lines last on a voice turn
        _key = _cache_key(_ptype, _sys, prompt, history)

        messages: List[Dict[str, str]] = [{"role": "system", "content": _sys}]
        if history:
            messages.extend(history)
        messages.append({"role": "user", "content": prompt})
        try:
            import token_account as _ta  # noqa: PLC0415
            _want = _ta._count(self.cfg.llm.max_tokens if max_tokens is None else max_tokens,
                              'requested output', minimum=1)
            messages, _pest = _ta.fit_messages(
                messages, reserve=max(_ta.RESERVE_MIN, min(_want, 512)))
            _cap = _ta.cap_output(_pest, _want)
            max_tokens = _cap
            if (THINK_HEADROOM_TOKENS > 0
                    and _THINKING_PAT.search(_mdl or "")):
                _ld, _ = _loaded_context(self.cfg.llm.base_url)
                if _ld > (_pest + max_tokens + 64):
                    max_tokens = min(max_tokens + THINK_HEADROOM_TOKENS,
                                     _ld - _pest - 64, _ta.WORKING - _pest - 16)
        except Exception as _budget_error:
            _log_budget_refuse('query', _budget_error)
            return OFFLINE_REPLY

        # LOCAL disk model first (models/qwen2.5-coder-7b). LM Studio is optional.
        # ASTRA_ARCHITECT_LOCAL=1 + ASTRA_ARCHITECT_LOCAL_ALL=1 (defaults) route all
        # prompt types here. ASTRA_LLM_LOCAL_ONLY=1 skips the remote endpoint entirely
        # when the local model is enabled (user does not need LM Studio open).
        try:  # ASTRA_PAINT_SEE_CANVAS (Wren, 20 Oct 2026): a sitting round may carry the newest canvas
            import paint_sight as _psight  # noqa: PLC0415
            messages = _psight.attach_to_query(messages, _pest, max_tokens or 0, ptype=_ptype)
        except Exception as _pse:  # noqa: BLE001
            log.debug(f"[PAINT_SIGHT] canvas image skipped: {_pse}")
        try:   # ASTRA_PROMPT_LOG (B1 P0): the exact prompt, redacted, size-capped
            __import__('prompt_log').record('query', messages, ptype=_ptype, model=_mdl, temp=temp, max_tokens=max_tokens)
        except Exception:  # noqa: BLE001
            pass
        _local_only = local_only()
        try:
            import local_architect as _la
            if _la.should_route_local(_ptype) or _local_only:
                # even if should_route is false, local_only still tries local when enabled
                if _la.architect_local_enabled() or _local_only:
                    # force route when local_only: temporarily allow all types
                    _streamed = [False]
                    def _local_delta(delta):
                        _streamed[0] = True
                        on_delta(delta)
                    _local = _la.generate(
                        messages, temp=temp,
                        max_tokens=max_tokens or self.cfg.llm.max_tokens,
                        **({'on_delta':_local_delta} if on_delta is not None else {}),
                        **({'reasoning_tokens': reasoning_tokens} if reasoning_tokens is not None else {}),
                        **({'cancelled': cancelled} if cancelled else {}))
                    if cancelled and cancelled():
                        return ''
                    if _local:
                        if _persona_capture.active():
                            _persona_capture.note_text_result(
                                _la._plain_messages(messages), _local)
                        if not self._online:
                            log.info("[LLM] Neural link online via on-disk model (no LM Studio).")
                        self._online = True
                        try:
                            import token_account as _tal  # noqa: PLC0415
                            _exact = _la.last_budget()
                            _tal.record(
                                _ptype,
                                prompt=int(_exact.get("input") or 0) or int(_pest or 0) or _tal.estimate_messages(messages),
                                completion=_tal.estimate(_local),
                                max_out=int(_exact.get("allowed_out") or max_tokens or 0),
                                source="local")
                        except Exception as _ae:  # noqa: BLE001
                            log.debug(f"[LLM] token accounting for the on-disk architect "
                                      f"reply skipped: {_ae} - the reply is already in hand; "
                                      f"only this call is missing from the budget ledger.")
                        _cache_put(self._cache, _key, _local, _ptype, self._cache_size)
                        _save_cache(self._cache)
                        if on_delta is not None and not _streamed[0]:
                            try:
                                on_delta(_local)
                            except Exception as _de:  # noqa: BLE001
                                log.debug(f"[LLM] on_delta sink rejected the on-disk "
                                          f"architect reply: {_de} - the whole text is "
                                          f"returned on the next line, so the caller loses "
                                          f"the live echo, not the answer.")
                        return _local
                    if _local_only:
                        status = _la.last_call_status()
                        if status in ('busy', 'preempted', 'timed_out', 'cancelled'):
                            log.info(f"[LLM] local request {status}; preserving model health for the next request.")
                            return OFFLINE_REPLY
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
            _hb_model = (__import__("model_label").model_text(self.cfg.llm.model, self.cfg.llm.base_url)
                         if __import__("model_label").on() else self.cfg.llm.model[:28])   # ASTRA_MODEL_LABEL_REAL: label only
            with heartbeat(log, f"{_ptype} completion ({_hb_model})"):
                if on_delta is not None:
                    try:
                        content = self._stream_chat(
                            messages, temp, max_tokens, on_delta,
                            model=_mdl)
                    except Exception as _se:
                        log.debug(f"[LLM] stream failed, one-shot: {_se}")
                        content = None
                    if not content:
                        _kw = dict(
                            model=_mdl,
                            messages=messages,
                            max_tokens=max_tokens or self.cfg.llm.max_tokens,
                            temperature=temp,
                        )
                        try:
                            response = self._client.chat.completions.create(
                                extra_body=_slot_body({"enable_thinking": False}, self._client), **_kw)
                        except TypeError:
                            response = self._client.chat.completions.create(**_kw, **_slot_kw(self._client))
                        content = self._extract(response)
                        if content and on_delta:
                            try:
                                on_delta(content)
                            except Exception as _de:  # noqa: BLE001
                                log.debug(f"[LLM] on_delta sink rejected the one-shot text "
                                          f"used after streaming failed: {_de} - `content` "
                                          f"still carries the reply to the caller and to "
                                          f"the cache below.")
                else:
                    _kw = dict(
                        model=self.cfg.llm.model,
                        messages=messages,
                        max_tokens=max_tokens or self.cfg.llm.max_tokens,
                        temperature=temp,
                    )
                    import chat_priority as _cp_q  # noqa: PLC0415
                    try:
                        response = self._create(f"{_ptype} completion", **_kw)   # ASTRA_DREAM_YIELD
                    except _cp_q.SoloYielded:
                        return ''   # ASTRA_SOLO_YIELD: logged in chat_priority; the solo turn ends as yielded
                    content = self._extract(response)
            if (not content and _ptype in ("architect", "generic")
                    and not _looks_json_job(_sys, prompt)):
                log.warning("[LLM] empty/truncated -- speak-now pass")
                try:
                    import token_account as _ta3  # noqa: PLC0415
                    _speak = (
                        _ta3.call_notice(160)
                        + " Two finished sentences. End on a period. "
                        + "Speech will say this. Do not spend the budget only thinking."
                    )
                    _short = [
                        {"role": "system", "content": _speak},
                        {"role": "user", "content": str(prompt or "")[-700:]},
                    ]
                    _kw = dict(
                        model=self.cfg.llm.model,
                        messages=_short,
                        max_tokens=320 + max(0, THINK_HEADROOM_TOKENS),
                        temperature=temp,
                    )
                    try:
                        response = self._client.chat.completions.create(
                            extra_body=_slot_body({"enable_thinking": False}, self._client), **_kw)
                    except TypeError:
                        response = self._client.chat.completions.create(**_kw, **_slot_kw(self._client))
                    content = self._extract(response)
                    if not content:
                        try:
                            _msg = response.choices[0].message
                            content = LLMClient._sentences_from_thought(
                                getattr(_msg, "reasoning_content", None))
                            if content:
                                log.info("[LLM] spoke last finished thought")
                        except Exception:
                            content = None
                    if content and on_delta:
                        try:
                            on_delta(content)
                        except Exception as _de:  # noqa: BLE001
                            log.debug(f"[LLM] on_delta sink rejected the speak-now retry "
                                      f"text: {_de} - this pass exists to salvage an empty "
                                      f"reply, and `content` is salvaged whether or not the "
                                      f"sink accepts it.")
                except Exception as _re:
                    log.debug(f"[LLM] retry failed: {_re}")
                    content = None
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
                    if on_delta is not None:
                        _pt, _ct = 0, 0
                    else:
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
                try:
                    import token_account as _ta2  # noqa: PLC0415
                    _pt, _ct = 0, 0
                    try:
                        _pt, _ct = _usage_of(response)
                    except Exception:
                        _pt, _ct = 0, 0
                    if not _pt:
                        _pt = int(_pest or 0) or _ta2.estimate_messages(messages)
                    if not _ct:
                        _ct = _ta2.estimate(content)
                    row = _ta2.record(
                        _ptype, prompt=_pt, completion=_ct,
                        max_out=int(max_tokens or 0), source="query")
                    log.info(
                        "[TOKENS] {0} prompt={1} out={2} total={3}/{4} remain={5}"
                        .format(_ptype, row["prompt"], row["completion"],
                                row["total"], row["working"], row["remain"]))
                except Exception as _te:
                    log.debug("[TOKENS] record skipped: " + str(_te))
                _cache_put(self._cache, _key, content, _ptype, self._cache_size)
                _save_cache(self._cache)
                return content
            if _ptype in ("architect", "generic"):
                return OFFLINE_REPLY
            return ""

        except Exception as e:  # noqa: BLE001 — deliberately broad; LLM must never crash the agent
            # A 4xx is not an outage. The server answered; it rejected what we
            # sent. Calling that OFFLINE hid a malformed-request bug behind a
            # connectivity story for days, complete with "Neural link restored"
            # one second later.
            _bad_request = _is_client_error(e)
            if _bad_request:
                log.error(f"[LLM] REQUEST REJECTED (link is up, we sent "
                          f"something the server would not accept): {e}")
            else:
                log.error(f"Text completion failed: {e}")
                self._online = False
            _why = "request rejected" if _bad_request else "API offline"
            _tag = "[CACHED — bad request]" if _bad_request else "[CACHED — API offline]"
            # Try to serve a cached response
            cached = _cache_get(self._cache, _key)
            if cached:
                log.warning(f"[LLM] {_why} — serving cached {_ptype} response.")
                return f"{_tag} {cached}"
            # type-wide cache fallback: last successful reply of same prompt type
            if not allow_type_fallback:
                log.warning(f"[LLM] {_why} — {_ptype} may not borrow another "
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
                        f"[LLM] {_why} — serving type-wide cached {_ptype} response."
                    )
                    return f"{_tag[:-1]} / type-fallback] {_typed[0][1]}"
            except Exception as _cf:  # noqa: BLE001
                log.debug(f"[LLM] type-wide cache fallback skipped: {_cf}")
            log.warning(f"[LLM] {_why} — no cache hit. Returning sentinel.")
            return OFFLINE_REPLY

    # -------------------------------------------------------------- vision
    def vision(self, prompt: str, base64_jpeg: str | dict, temp: Optional[float] = None,
               max_tokens: Optional[int] = None) -> str:
        """
        Multimodal completion over one base64 image or a bounded frame payload. Returns a description
        string, or a 'SYSTEM ERROR:' string the caller can surface.
        """
        # P5.6: local eyes first. When ASTRA_VISION_LOCAL=1 + a model path is set,
        # serve the SEE from an in-process VLM (Gemma-3n). Any miss returns None and
        # we fall through to the LM Studio path below -- vision can't be broken by it.
        try:
            import local_vision as _lv
            if _lv.should_route_vision_local():
                _cap = int(max_tokens or 96)
                _local_desc = _lv.describe(prompt, base64_jpeg, max_tokens=_cap)
                if _local_desc:
                    self._online = True
                    return _local_desc
        except Exception as _ve:  # noqa: BLE001 -- local route must never break vision
            log.debug(f"[LLM] local vision route skipped: {_ve}")

        # No DEDICATED vision model configured: resolved_vision_model() would fall back
        # to the main TEXT model, which rejects image payloads. Degrade cleanly instead
        # of shipping an image at a text model and erroring. (audit 2026-07-08)
        if local_only():
            return ("VISION UNAVAILABLE: direct local vision did not return an image description. "
                    "Check the local checkpoint, vision flag, and available GPU memory.")
        if not self.cfg.llm.vision_model:
            return ("VISION UNAVAILABLE: no dedicated vision model is configured. Load a "
                    "small VLM in LM Studio (e.g. Qwen2-VL-2B-Instruct or moondream2) and "
                    "set ASTRA_VISION_MODEL to its model id. Text cognition is unaffected.")
        if os.environ.get("ASTRA_VISION_NO_1234", "0") == "1":   # selfmap_r26 item 0: vision never goes to LM Studio
            _vurl = str(getattr(self._client, "base_url", "") or getattr(self.cfg.llm, "base_url", "") or "")
            if _vision_url_is_1234(_vurl):
                log.warning("[LLM] vision not sent: the vision address is port 1234 (ASTRA_VISION_NO_1234)")
                try:
                    import sm_debug as _smd  # noqa: PLC0415
                    _smd.line("vision guard 1234", "llm.vision refused: the vision address is port 1234; nothing sent")
                except Exception as _sme:  # noqa: BLE001
                    log.warning(f"[LLM] sm_debug unavailable: {type(_sme).__name__}")
                return ("VISION UNAVAILABLE: the vision address is port 1234 (LM Studio), which is not used "
                        "(ASTRA_VISION_NO_1234). Nothing was sent.")
        try:
            _cap = int(max_tokens or 768)
            if isinstance(base64_jpeg, dict):
                import base64 as _b64, io as _io
                from vision_frames import images as _images
                _encoded = []
                for _img in _images(base64_jpeg):
                    _buf = _io.BytesIO()
                    _img.save(_buf, format='JPEG', quality=80)
                    _encoded.append(_b64.b64encode(_buf.getvalue()).decode('ascii'))
            else:
                _encoded = [base64_jpeg]
            try:
                if not isinstance(base64_jpeg, dict):
                    _encoded = [_shrink_vision_jpeg(base64_jpeg, max_edge=384, quality=65)]
            except Exception as _ze:  # noqa: BLE001
                log.debug(f"[LLM] vision JPEG downscale skipped: {_ze} - the name stays "
                          f"bound to the original frame, which is a valid (just larger and "
                          f"slower) payload for the VLM.")
            _messages = [{
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    *[{"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{_frame}"}}
                      for _frame in _encoded],
                ],
            }]
            response = self._client.chat.completions.create(
                model=self.cfg.llm.resolved_vision_model(),
                temperature=temp if temp is not None else self.cfg.temp.vision,
                max_tokens=_cap,
                messages=_messages,
                **_slot_kw(self._client),
            )
            content = self._extract(response)
            if not content:
                # Gemma-4 spends a small cap on thinking and returns no
                # answer. Live watch 2026-08-22: 80 tok, 308 chars of
                # reasoning, blank payload, server up.
                log.warning("[LLM] vision empty/truncated -- retry at 1024 tokens")
                response = self._client.chat.completions.create(
                    model=self.cfg.llm.resolved_vision_model(),
                    temperature=temp if temp is not None else self.cfg.temp.vision,
                    max_tokens=1024,
                    messages=_messages,
                    **_slot_kw(self._client),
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

    def _stream_chat(self, messages, temp, max_tokens, on_delta,
                     model: Optional[str] = None) -> Optional[str]:
        t0 = time.time()
        first = True
        _kw = dict(
            model=model or self.cfg.llm.model,
            messages=messages,
            max_tokens=max_tokens or self.cfg.llm.max_tokens,
            temperature=temp,
            stream=True,
        )
        try:
            stream = self._client.chat.completions.create(
                extra_body=_slot_body({"enable_thinking": False}, self._client), **_kw)
        except TypeError:
            stream = self._client.chat.completions.create(**_kw, **_slot_kw(self._client))
        parts = []
        for event in stream:
            delta = None
            try:
                ch = event.choices[0] if getattr(event, "choices", None) else None
                d = getattr(ch, "delta", None) if ch is not None else None
                if d is None and ch is not None and isinstance(ch, dict):
                    d = ch.get("delta")
                if isinstance(d, dict):
                    delta = d.get("content")
                else:
                    delta = getattr(d, "content", None) if d is not None else None
            except Exception:
                delta = None
            if not delta:
                continue
            if first:
                first = False
                log.info(f"[LLM] first token {round((time.time() - t0) * 1000, 1)} ms")
                try:
                    import token_account as _ta_t  # noqa: PLC0415
                    _ta_t.mark("first_token")
                except Exception as _me:  # noqa: BLE001
                    log.debug(f"[LLM] first_token latency mark skipped: {_me} - the ms "
                              f"figure was already logged on the line above; this only "
                              f"feeds token_account's stage timeline.")
            parts.append(delta)
            try:
                on_delta(delta)
            except Exception:
                # Deliberately silent, unlike the other on_delta guards in this
                # file: this one runs once per streamed token, so a sink that is
                # broken is broken for every token of every reply and a log line
                # here would be thousands of identical lines. The token is
                # already in `parts`, so the joined text below is complete and
                # only the live echo to the mouth/UI is lost.
                pass
        text = "".join(parts)
        return _strip_thought_channel(text) if text else None

    # ------------------------------------------------------- native tools
    def query_tools(
        self,
        prompt: str,
        system: Optional[str] = None,
        tools: Optional[List[dict]] = None,
        temp: float = 0.4,
        max_tokens: Optional[int] = None,
        history: Optional[List[dict]] = None,
        raise_errors: bool = False,
        cancelled=None,
        reasoning_tokens=None,
        on_delta=None,
    ):
        """One completion with native tool definitions. Returns
        (content_str, tool_calls_list). Deliberately LEAN: no cache,
        no speak-now retry, no type-fallback -- the dream cycle's own
        FAILED_PARSE/next-cycle semantics are the retry. Raises only when
        raise_errors is explicitly requested.
        """
        _sys = _stable_voice_prefix(system or self.cfg.system_prompt)   # ASTRA_VOICE_STABLE_PREFIX
        messages = [{"role": "system", "content": _sys},
                    {"role": "user", "content": prompt}]
        if history is not None:
            messages = [{"role": "system", "content": _sys}] + list(history)
        try:
            import json as _json
            import token_account as _ta  # noqa: PLC0415
            want = _ta._count(self.cfg.llm.max_tokens if max_tokens is None else max_tokens,
                             'requested output', minimum=1)
            # schemas are invisible to estimate_messages -- count them
            # here so cap_output sees the real prompt cost (plan A5)
            _schema_cost = _ta.estimate(_json.dumps(tools or []))
            messages, _pest = _ta.fit_messages(
                messages, reserve=_schema_cost + 320 + max(_ta.RESERVE_MIN, min(want, 512)),
                current_request=prompt)
            _cap = _ta.cap_output(_pest + _schema_cost, want)
            want = _cap
        except Exception as _budget_error:  # noqa: BLE001
            _log_budget_refuse('tools', _budget_error)
            if raise_errors:
                raise
            return '', []
        try:   # ASTRA_PROMPT_LOG (B1 P0): the exact prompt and tool names, redacted, size-capped
            __import__('prompt_log').record('query_tools', messages, ptype=locals().get('_ptype'), tools=tools or [],
                                            temp=temp, max_tokens=want)
        except Exception:  # noqa: BLE001
            pass
        import persona_context_capture as _persona_capture
        _persona_capture.note_attempt()
        if local_only():
            try:
                import local_architect
                result = local_architect.generate_tools(
                    messages, tools or [], temp=temp, max_tokens=want, cancelled=cancelled,
                    **({'on_delta':on_delta} if on_delta is not None else {}),
                    **({'reasoning_tokens': reasoning_tokens} if reasoning_tokens is not None else {}))
                if cancelled and cancelled():
                    return '', []
                if raise_errors and not any(result):
                    raise RuntimeError('The local model returned no usable tool response.')
                if any(result) and _persona_capture.active():
                    # LocalArchitect applies this pure normalization after
                    # message fitting and immediately before its chat template.
                    # Hash that same ordered input; never persist its text.
                    _persona_capture.note_native_result(
                        local_architect._plain_messages(messages), tools or [],
                        result[0], result[1])
                return result
            except Exception as exc:
                log.warning(f"[LLM] local tools call failed: {exc}")
                if raise_errors:
                    raise
                return "", []
        # ASTRA_ROLE_ALTERNATE (2026-10-08): merge back-to-back user (or plain assistant) turns before LM Studio's
        # template sees them; it rejects them and the whole turn fails (bc5c13d1). See role_alternation.py.
        import role_alternation as _roles
        _sent = len(messages)
        messages, _role_changes = _roles.alternate_roles(messages)
        if _role_changes:
            log.info(f"[LLM] role alternation: {_role_changes} change(s) before the tools call ({_sent} -> {len(messages)} messages).")
        try:  # ASTRA_PAINT_SEE_CANVAS (Wren, 20 Oct 2026): the newest canvas rides on the newest paint result
            import paint_sight as _psight  # noqa: PLC0415
            messages = _psight.attach_to_tools(messages, _pest + _schema_cost, want)
        except Exception as _pse:  # noqa: BLE001
            log.debug(f"[PAINT_SIGHT] canvas image skipped: {_pse}")
        try:
            import chat_priority as _cp_t  # noqa: PLC0415 -- ASTRA_DREAM_YIELD
            _tkw = dict(model=_model_for(_prompt_type(_sys)), messages=messages, tools=tools or [],
                        tool_choice="auto", max_tokens=want, temperature=temp)
            if _cp_t.background_label() or _cp_t.solo_label():   # ASTRA_DREAM_YIELD / ASTRA_SOLO_YIELD
                resp = self._create("tools call", **_tkw)
            elif cancelled is not None and _voice_cancel_inflight_on():
                resp = self._create_cancellable("tools call", _tkw, cancelled)
                if resp is None:
                    return "", []
            else:
                resp = self._client.chat.completions.create(**_tkw, **_slot_kw(self._client))
        except Exception as _e:  # noqa: BLE001
            import chat_priority as _cp_y  # noqa: PLC0415
            if isinstance(_e, _cp_y.SoloYielded):
                return "", []   # ASTRA_SOLO_YIELD: logged in chat_priority; memory_agent ends the turn as yielded
            log.warning(f"[LLM] tools call failed: {_e}")
            if raise_errors:
                raise
            return "", []
        try:
            choice = resp.choices[0]
            message = getattr(choice, "message", None)
            content = str(getattr(message, "content", None) or "")
            calls = list(getattr(message, "tool_calls", None) or [])
            if __import__('solo_edit_room').on():   # ASTRA_SOLO_EDIT_ROOM: how this generation stopped ('length' = cut off)
                __import__('solo_edit_room').note_finish(getattr(choice, "finish_reason", None), want)
            return _strip_thought_channel(content) or "", calls
        except Exception as _e:  # noqa: BLE001
            log.warning(f"[LLM] tools response unreadable: {_e}")
            if raise_errors:
                raise
            return "", []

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
        # A structured reply is not an empty reply: content may be
        # null while message.tool_calls carries the whole answer.
        # Returning None here fired the speak-now prose retry and
        # discarded the calls (native-tools knit, 2026-08-25).
        if getattr(message, "tool_calls", None):
            return _strip_thought_channel(str(content)) if content else ""
        if content is None or str(content).strip() in ("", "None"):
            _reasoning = getattr(message, "reasoning_content", None) if message else None
            _finish = str(getattr(choice, "finish_reason", "") or "")
            if _reasoning and _finish == "length":
                # f-string, NOT printf args: this project's logger takes a
                # single message (live 2026-08-10 20:46, "_Logger.warning()
                # takes 2 positional arguments but 3 were given" turned a
                # GOOD completion into a hard failure and dropped me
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
                    f"thinking, no answer). request prompt={_pt} tok "
                    f"out={_ct} tok (working {_ta_working()}). "
                    f"LM Studio loaded={_ld or '?'} of {_mx or '?'} "
                    f"(VRAM window, not this request).")
            elif _finish == "length":
                _pt, _ct = _usage_of(response)
                _ld, _mx = _loaded_context(CONFIG.llm.base_url)
                log.warning(
                    f"[LLM] TRUNCATED: request prompt={_pt} tok out={_ct} tok "
                    f"(working {_ta_working()}). LM Studio loaded={_ld or '?'} of "
                    f"{_mx or '?'} (VRAM window, not this request).")
            return None
        return _strip_thought_channel(content)

    @staticmethod
    def _sentences_from_thought(reasoning) -> Optional[str]:
        """Last finished sentences inside a truncated thought. Not a dump."""
        import re as _re  # noqa: PLC0415
        t = str(reasoning or "").strip()
        parts = [p.strip() for p in _re.findall(r"[^.!?]+[.!?]", t) if p.strip()]
        if not parts:
            return None
        # Speech is the last real sentence, not the plan (e0626dd's own law).
        # A thought about HOW to answer -- outline markup, talk of drafts,
        # budgets, "the response", "the user" -- must never reach the mouth:
        # live 2026-08-23 21:21 she said aloud "~640 characters):** The
        # response needs to be concise but evocative."
        _plan = ("**", "response", "answer", "reply", "the user", "draft",
                 "outline", "concise", "characters", "tokens", "budget",
                 "i should", "let me", "needs to be", "format", "json",
                 "psychological", "prompt")

        def _speakable(s: str) -> bool:
            if len(s) < 12 or not s[:1].isalpha() or not s[:1].isupper():
                return False
            low = s.lower()
            return not any(m in low for m in _plan)
        parts = [p for p in parts if _speakable(p)]
        if not parts:
            return None
        chunk = " ".join(parts[-2:])
        return chunk[:640]
