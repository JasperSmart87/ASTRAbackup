"""
embedder.py — A ChromaDB embedding function with zero fragile native deps.

Why this exists
---------------
ChromaDB's default embedding function pulls ONNX Runtime → on this machine that's a
silent process-killer. The obvious workaround, `SentenceTransformerEmbeddingFunction`,
needs transformers → torchvision → torch, and *this* venv has a torch/torchvision ABI
mismatch (`operator torchvision::nms does not exist`). Either tower is a multi-hour
debug. This module sidesteps both by talking to LM Studio's OpenAI-compatible
embeddings endpoint (which is already running for chat) and falling back to a
deterministic hash-based stub if no embedding model is available there.

Two strategies, in priority order:

  1. LM STUDIO EMBEDDINGS.  If I've loaded an embedding model in LM Studio (e.g.
     `nomic-embed-text-v1.5`, `bge-small-en-v1.5`, etc.), we call `/v1/embeddings`.
     Real semantic quality, fully local.

  2. DETERMINISTIC HASH STUB.  If LM Studio has no embedding model loaded (or the
     call fails), we fall back to a stable 384-dim vector derived from SHA-256. This
     gives Astra a working memory store immediately — exact-ID lookups, metadata
     filters and recency scans all work — but degrades semantic search to "memories
     with identical text". A clear log line tells me when the fallback is active so
     I know to load an embedding model when I want full semantic recall back.

The first .__call__ probes LM Studio once. After that the strategy is fixed for the
lifetime of the process — no per-call overhead from the probe.
"""

from __future__ import annotations

import hashlib
import os
import threading
from typing import List, Optional

from config import CONFIG
from log import get_logger

log = get_logger("EMBEDDER")

# Hash-stub dimensionality. Configurable via ASTRA_EMBED_DIM so a degraded
# fallback stays DIMENSIONALLY compatible with the live Chroma collection: a
# nomic store is 768, and a 384 stub would make every add_memory fail
# ("expecting 768, got 384"). Set ASTRA_EMBED_DIM=768 to match a nomic store.
_EMBEDDING_DIM = int(os.environ.get("ASTRA_EMBED_DIM", "384") or "384")

# Common embedding-model identifiers people load in LM Studio. We try them in order
# the first time we're called; whichever responds first wins for this process.
_EMBEDDING_MODEL_CANDIDATES = (
    os.environ.get("ASTRA_EMBED_MODEL", "").strip() or None,
    "text-embedding-nomic-embed-text-v1.5",
    "nomic-embed-text-v1.5",
    "nomic-embed-text",
    "bge-small-en-v1.5",
    "text-embedding-all-minilm-l6-v2",
    "all-MiniLM-L6-v2",
)
_EMBEDDING_MODEL_CANDIDATES = tuple(m for m in _EMBEDDING_MODEL_CANDIDATES if m)


def _hash_embedding(text: str) -> List[float]:
    """SHA-256-derived deterministic vector of length _EMBEDDING_DIM, range ~[-0.5, 0.5]."""
    out: List[float] = []
    seed = (text or "").encode("utf-8")
    if not seed:
        seed = b"__empty__"
    while len(out) < _EMBEDDING_DIM:
        digest = hashlib.sha256(seed).digest()  # 32 bytes
        out.extend((b / 255.0) - 0.5 for b in digest)
        seed = digest
    return out[:_EMBEDDING_DIM]



_TRANSFORMERS_NOISE = "Detected the usage of `get_extended_attention_mask`"


def _silence_transformers_deprecation() -> None:
    """Drop ONE third-party deprecation line, not transformers logging at large.

    nomic-embed-text-v1.5 loads via trust_remote_code, and its remote module
    (modeling_hf_nomic_bert.py) calls transformers' deprecated
    get_extended_attention_mask. transformers logs that with warning_once at
    every boot. Both files are third party: the remote one is re-downloaded into
    the HF cache and site-packages is replaced on reinstall, so editing either
    would not survive.

    A filter on the emitting logger, matched on the message itself, is the only
    fix that stays fixed. Deliberately NOT set_verbosity_error(): transformers
    also warns when weights fail to load or are randomly initialised, and losing
    those would hide a real broken model behind a quiet boot.
    """
    import logging as _lg

    class _DropDeprecation(_lg.Filter):
        def filter(self, record):
            try:
                return _TRANSFORMERS_NOISE not in record.getMessage()
            except Exception:  # noqa: BLE001 - a filter must never break logging
                return True

    for _name in ("transformers.modeling_utils", "transformers"):
        _lgr = _lg.getLogger(_name)
        if not any(isinstance(f, _DropDeprecation) for f in _lgr.filters):
            _lgr.addFilter(_DropDeprecation())

class LocalEmbedder:
    """
    Drop-in EmbeddingFunction for `chromadb.Collection`.

    Public surface matches what ChromaDB expects:
      __call__(input: List[str]) -> List[List[float]]
      name() -> str    (used by some chroma versions for metadata)
    """

    def __init__(self, cfg=CONFIG):
        self.cfg = cfg
        # max_retries=0 + short timeouts: the 6-candidate probe must fail fast when
        # no embedding model is loaded, else it costs ~25s/process (audit 2026-06-28).
        # Client build is lazy+guarded: in local-embed mode (ASTRA_EMBED_LOCAL=1) the
        # openai package is not needed at all, so a missing openai must not break us.
        self._client = None
        try:
            import httpx as _httpx
            from openai import OpenAI
            self._client = OpenAI(base_url=cfg.llm.base_url, api_key=cfg.llm.api_key,
                                  max_retries=0,
                                  timeout=_httpx.Timeout(8.0, connect=2.0))
        except Exception as _e:  # noqa: BLE001
            log.debug(f"OpenAI client unavailable ({_e}); embeddings use local/hash only.")
        self._lock = threading.Lock()
        self._mode: Optional[str] = None      # "local" | "lmstudio" | "hash" (set after first probe)
        self._local_model = None              # in-process SentenceTransformer, if enabled
        self._embedding_model: Optional[str] = None
        self._warned_fallback = False

    # ---------------------------------------------------------------- chroma API
    def __call__(self, input):
        """`input` is a list of strings (chromadb >=0.5 calls it `input`)."""
        if os.environ.get("ASTRA_ONE_EMBED_PER_TURN", "0").strip() == "1":
            return self._call_turn_cached(input)
        return self._call_uncached(input)

    def _call_turn_cached(self, input):
        """ASTRA_ONE_EMBED_PER_TURN (latency_pkg, Wren, 4 Nov 2026): one embedding of one exact query text per turn.
        Only a single text, only once the real model is chosen, keyed on mode, model and the exact text; a hash
        fallback is never kept. Outside a turn, or any other call: exactly the call below."""
        texts = list(input) if input is not None else []
        if len(texts) != 1 or not isinstance(texts[0], str) or self._mode not in ("local", "lmstudio"):
            return self._call_uncached(texts if input is not None else input)
        import turn_cache  # noqa: PLC0415
        key = (self._mode, str(self._embedding_model or ""), os.environ.get("ASTRA_EMBED_LOCAL_MODEL", ""),
               os.environ.get("ASTRA_EMBED_LOCAL_DEVICE", ""), id(self._local_model), id(self._client), texts[0])
        hit = turn_cache.embed_get(key)
        if hit is not None:
            return [hit]
        out = self._call_uncached(texts)
        try:
            if (self._mode == key[0] and isinstance(out, list) and len(out) == 1
                    and list(out[0]) != _hash_embedding(texts[0])):
                turn_cache.embed_put(key, list(out[0]))
        except Exception:  # noqa: BLE001
            pass
        return out

    def _call_uncached(self, input):
        texts = list(input) if input is not None else []
        if not texts:
            return []

        if self._mode is None:
            self._probe(texts[0])

        if self._mode == "local":
            try:
                # One SentenceTransformer, many threads. _probe holds
                # this same lock for the whole ~15s model load, so every
                # caller that asks during it is released together and
                # enters encode() concurrently -- which is the 'size of
                # tensor a (48) must match tensor b (4)' at boot on
                # 2026-09-02: three inside one second, each falling back
                # to a hash and silently degrading that lookup.
                with self._lock:
                    vecs = self._local_model.encode(
                        texts, convert_to_numpy=True,
                        normalize_embeddings=False)
                return [list(map(float, v)) for v in vecs]
            except Exception as e:  # noqa: BLE001
                log.warn(f"Local embedder failed mid-flight ({e}); hash fallback for this call.")
                return [_hash_embedding(t) for t in texts]

        if self._mode == "lmstudio":
            if self._client is None:
                return [_hash_embedding(t) for t in texts]
            try:
                resp = self._client.embeddings.create(
                    model=self._embedding_model, input=texts
                )
                return [item.embedding for item in resp.data]
            except Exception as e:  # noqa: BLE001
                # The endpoint worked at probe time but is failing now — degrade rather than crash.
                log.warn(f"LM Studio embeddings failed mid-flight ({e}); using hash fallback for this call.")
                return [_hash_embedding(t) for t in texts]

        # mode == "hash"
        return [_hash_embedding(t) for t in texts]

    def name(self) -> str:
        return f"local-{self._mode or 'auto'}"

    def is_legacy(self) -> bool:
        """ChromaDB 1.x compatibility hook for custom embedding functions."""
        return True

    # ChromaDB 1.x calls `embed_query` on the embedding function during reads
    # (collection.query / get_context_box), separately from the batched
    # `__call__` used during writes. The contract there is:
    #     embed_query(input=[query_text]) -> List[List[float]]
    # i.e. I get a *list* of texts in and must return a *list of vectors*
    # out — same shape as __call__. LangChain, on the other hand, calls it as
    #     embed_query(text: str) -> List[float]
    # and expects a single flat vector back. Returning the wrong shape to
    # ChromaDB causes it to iterate the flat vector treating each float as a
    # vector, and I get: "'float' object cannot be converted to 'Sequence'".
    # So we dispatch on input type: list in → list of vectors out (chromadb),
    # string in → single vector out (langchain).
    def embed_query(self, *args, **kwargs):
        """Embed a query. Return shape mirrors input shape:
            list-of-strings → list-of-vectors  (ChromaDB protocol)
            single string   → single vector    (LangChain protocol)
        """
        if "input" in kwargs:
            raw = kwargs["input"]
        elif "text" in kwargs:
            raw = kwargs["text"]
        elif args:
            raw = args[0]
        else:
            raw = None

        # ChromaDB form: a list of query texts → list of vectors back.
        if isinstance(raw, list):
            if not raw:
                return []
            return self.__call__(raw)

        # LangChain form: a single string → single flat vector back.
        if not raw:
            return []
        result = self.__call__([raw])
        return result[0] if result else []

    def embed_documents(self, *args, **kwargs) -> List[List[float]]:
        """Batch embed documents. Always returns List[List[float]]."""
        if "input" in kwargs:
            texts = kwargs["input"]
        elif "texts" in kwargs:
            texts = kwargs["texts"]
        elif args:
            texts = args[0]
        else:
            texts = []
        if isinstance(texts, str):
            texts = [texts]
        return self.__call__(texts or [])

    # ---------------------------------------------------------------- local model
    def _try_load_local(self) -> bool:
        """Load an in-process SentenceTransformer so embeddings need NO LM Studio.
        Enabled by ASTRA_EMBED_LOCAL=1. Model defaults to nomic-embed-text-v1.5 so
        vectors stay 768-dim -- dimensionally identical to the LM Studio path, so an
        existing Chroma store keeps working with no re-embed. On any failure we
        return False and the caller falls back to LM Studio, then the hash stub."""
        if os.environ.get("ASTRA_EMBED_LOCAL", "0") != "1":
            return False
        model_id = os.environ.get("ASTRA_EMBED_LOCAL_MODEL",
                                  "nomic-ai/nomic-embed-text-v1.5").strip()
        device = os.environ.get("ASTRA_EMBED_LOCAL_DEVICE", "cpu").strip() or "cpu"
        try:
            from local_runtime import prepare_dependencies
            prepare_dependencies()
            from sentence_transformers import SentenceTransformer
        except Exception as e:  # noqa: BLE001
            log.warn(f"ASTRA_EMBED_LOCAL=1 but sentence-transformers unimportable ({e}) "
                     "-- falling back to LM Studio / hash. `pip install sentence-transformers`.")
            return False
        _silence_transformers_deprecation()
        try:
            from local_runtime import model_load_slot
            with model_load_slot():
                self._local_model = SentenceTransformer(
                    model_id, device=device, trust_remote_code=True)
            self._mode = "local"
            log.info(f"Embeddings IN-PROCESS via '{model_id}' on {device} "
                     "-- fully independent of LM Studio.")
            return True
        except Exception as e:  # noqa: BLE001
            log.warn(f"Local embedder load failed ({type(e).__name__}: {e}) "
                     "-- falling back to LM Studio / hash.")
            self._local_model = None
            return False

    # ---------------------------------------------------------------- probing
    def _probe(self, sample_text: str) -> None:
        """Decide once whether LM Studio's embedding endpoint is usable."""
        with self._lock:
            if self._mode is not None:
                return
            if self._try_load_local():   # in-process first; no LM Studio needed
                return
            candidates = _EMBEDDING_MODEL_CANDIDATES if self._client is not None else ()
            for candidate in candidates:
                try:
                    resp = self._client.embeddings.create(model=candidate, input=[sample_text])
                    if resp and resp.data and resp.data[0].embedding:
                        self._embedding_model = candidate
                        self._mode = "lmstudio"
                        log.info(f"Embeddings via LM Studio model '{candidate}'.")
                        return
                except Exception:  # noqa: BLE001
                    continue
            # Nothing responded — switch to hash mode permanently.
            self._mode = "hash"
            if not self._warned_fallback:
                _local_want = os.environ.get("ASTRA_EMBED_LOCAL", "0") == "1"
                _m = os.environ.get("ASTRA_EMBED_LOCAL_MODEL", "")
                if _local_want:
                    log.warn(
                        "Local embeddings failed to load "
                        f"(ASTRA_EMBED_LOCAL=1 model={_m!r}). "
                        "Falling back to hash stub. Fix: pip install "
                        "sentence-transformers einops, ensure "
                        "models/nomic-embed-text-v1.5 exists. "
                        "No LM Studio required."
                    )
                else:
                    log.warn(
                        "No local/LM Studio embedding model — hash stub active. "
                        "Set ASTRA_EMBED_LOCAL=1 and install sentence-transformers, "
                        "or load nomic-embed-text-v1.5 in LM Studio. "
                        "Semantic recall is degraded until then."
                    )
                self._warned_fallback = True


__all__ = ["LocalEmbedder"]
