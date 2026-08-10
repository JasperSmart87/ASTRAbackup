"""
vessel.py — Astra's permanent experiential ledger (ChromaDB) + live working memory.

Keeps every method the rest of the system relies on (add_memory, get_context_box,
get_recent_buffer, search_memory, get_random_insight, get_by_status, update_metadata,
prune_false_memories) and layers three new cognitive capabilities on top:

★ SALIENCE  — every memory carries a strength. Retrieving a memory reinforces it; the
  consolidation pass decays all strengths a little. Memories you actually use stay vivid;
  memories you never revisit fade. This is the difference between a flat log and a mind
  that prioritises.

★ CONSOLIDATION — a sleep-like pass (run from the dream cycle) that decays salience and
  evicts faded *ephemeral* memories (INSIGHT / INCONCLUSIVE) that dropped below the floor,
  while protecting verified knowledge (TRUE / SKILL). The store stays lean *by relevance*,
  not just by age.

★ NOVELTY GUARD — is_novel_topic() lets the curiosity engine avoid re-researching things
  it already chased, using deterministic token-overlap against past fascinations.

Thread safety: the in-memory working buffer is mutated from several daemon threads
(conversation logging, dream insights). All buffer access — and every Chroma write — now
happens under a single reentrant lock.
"""

from __future__ import annotations

import os
import random
import re
import threading
import time
import uuid
from typing import Any, Dict, List, Optional

import chromadb
from chromadb.config import Settings

from config import CONFIG
from log import get_logger
from embedder import LocalEmbedder

log = get_logger("VESSEL")

_EPHEMERAL_STATUSES = ("INSIGHT", "INCONCLUSIVE")
_PROTECTED_STATUSES = ("TRUE", "SKILL", "CORE")
_TOKEN_RE = re.compile(r"\w+")

# ── Staged memory death (RFE-Core2 ReaperEngine inspired) ─────────────────────
# A faded ephemeral memory does not vanish in one step. It descends a residency
# ladder, one stage per consolidation it spends below the salience floor:
#
#     ACTIVE → WARM_ARCHIVE → COLD_ARCHIVE → (delete)
#
# Stages cannot be skipped — the slowest, most reversible death we can give a
# thought. A memory re-encountered (retrieved) while archived is REACTIVATED
# back to ACTIVE (see _reinforce), at a small salience cost, so a topic she
# returns to climbs back out of the grave instead of starting from nothing.
# Protected knowledge (TRUE / SKILL / CORE) floors at COLD_ARCHIVE and is never
# deleted by decay. This replaces the old "delete below floor" behaviour: the
# vocabulary of her mind metabolizes rather than being amnesiac-pruned.
_RESIDENCY_ACTIVE = "ACTIVE"
_RESIDENCY_WARM = "WARM_ARCHIVE"
_RESIDENCY_COLD = "COLD_ARCHIVE"
# Descent order; index+1 is the next-colder stage. Past COLD → eviction (ephemeral only).
_RESIDENCY_LADDER = (_RESIDENCY_ACTIVE, _RESIDENCY_WARM, _RESIDENCY_COLD)


def _tokens(text: str) -> set:
    return set(_TOKEN_RE.findall(text.lower()))


def _jaccard(a: str, b: str) -> float:
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


class Vessel:
    def __init__(self, cfg=CONFIG):
        self.cfg = cfg.memory
        
        # Ensure chroma directory exists
        os.makedirs(self.cfg.chroma_path, exist_ok=True)
        
        # Telemetry off — it spawns background threads that have, in some chromadb
        # builds, taken down the host process on Windows. We don't need it.
        try:
            self.client = chromadb.PersistentClient(
                path=self.cfg.chroma_path,
                settings=Settings(anonymized_telemetry=False),
            )
        except Exception as e:
            log.warn(f"ChromaDB init failed: {e}. Attempting recovery...")
            # Try clearing the corrupted db
            import shutil
            try:
                shutil.rmtree(self.cfg.chroma_path)
                os.makedirs(self.cfg.chroma_path, exist_ok=True)
                self.client = chromadb.PersistentClient(
                    path=self.cfg.chroma_path,
                    settings=Settings(anonymized_telemetry=False),
                )
                log.info("ChromaDB recovered after clearing corrupted database")
            except Exception as e2:
                log.error(f"ChromaDB recovery failed: {e2}. Continuing with degraded memory...")
                self.client = None
        # LocalEmbedder avoids chromadb's ONNX default (which hard-kills Python on
        # this machine) and avoids SentenceTransformer (broken torch/torchvision).
        # See embedder.py for the strategy.
        self._embedder = LocalEmbedder(cfg)
        self.collection = self._open_collection_with_migration()

        self._lock = threading.RLock()
        self.working_memory: List[str] = []
        self._working_records: List[Dict[str, Any]] = []
        self.max_working_capacity = self.cfg.working_capacity
        self._hydrate_working_memory()

    # ------------------------------------------------------------- migration
    def _open_collection_with_migration(self):
        """
        Open the collection with our embedder. If the persisted collection was
        created with an incompatible embedder (ChromaDB 1.x stores the embedder
        name in the collection config and refuses any other on get), we cannot
        even instantiate the persisted default here — it crashes the process —
        so the only path is to delete the stale collection and let it recreate
        with our LocalEmbedder. Astra's core identity (traits/beliefs/project/
        oracle/efficacy) is preserved in JSON files; this only resets the
        episodic memory in ChromaDB.
        """
        if self.client is None:
            log.warn("ChromaDB unavailable (permission denied or corrupted). Memory operations will be degraded.")
            return None

        try:
            return self.client.get_or_create_collection(
                name=self.cfg.collection,
                embedding_function=self._embedder,
            )
        except ValueError as e:
            msg = str(e).lower()
            if "embedding function" not in msg or "conflict" not in msg:
                raise
            log.warn("Existing ChromaDB collection has a stale embedder configuration.")
            log.warn("Auto-migrating: deleting the stale collection and recreating "
                     "with the LocalEmbedder. Astra's identity (traits, beliefs, "
                     "project, oracle, efficacy, mood) is in JSON files and is "
                     "preserved. Only her episodic conversation memory resets.")
            try:
                self.client.delete_collection(name=self.cfg.collection)
                log.info(f"Deleted stale collection '{self.cfg.collection}'.")
            except Exception as ex:  # noqa: BLE001
                log.error(f"delete_collection failed: {ex}")
                raise
            return self.client.get_or_create_collection(
                name=self.cfg.collection,
                embedding_function=self._embedder,
            )

    # ------------------------------------------------------------- write path
    def add_memory(self, content: str, source: str = "System",
                   status: str = "TRUE", **kwargs: Any) -> str:
        """Add a memory and refresh the live short-term buffer. Returns the new id."""
        metadata: Dict[str, Any] = {
            "source": source,
            "status": status,
            "timestamp": time.time(),
            "salience": self.cfg.salience_initial,
            "residency": _RESIDENCY_ACTIVE,
        }
        metadata.update(kwargs)
        mem_id = str(uuid.uuid4())
        if self.collection is None:
            log.debug("add_memory: ChromaDB unavailable, storing in working memory only")
            self._push_working_memory(mem_id, content, metadata)
            return mem_id
        try:
            with self._lock:
                self.collection.add(documents=[content], metadatas=[metadata], ids=[mem_id])
                self._push_working_memory_unlocked(mem_id, content, metadata)
        except Exception as e:  # noqa: BLE001
            log.error(f"add_memory failed: {e}")
            self._push_working_memory(mem_id, content, metadata)
        return mem_id

    def _push_working_memory(self, mem_id: str, content: str, metadata: Dict[str, Any]) -> None:
        with self._lock:
            self._push_working_memory_unlocked(mem_id, content, metadata)

    def _push_working_memory_unlocked(
        self, mem_id: str, content: str, metadata: Dict[str, Any]
    ) -> None:
        self.working_memory.insert(0, content)
        self.working_memory = self.working_memory[: self.max_working_capacity]
        self._working_records.insert(
            0,
            {"id": mem_id, "document": content, "metadata": dict(metadata)},
        )
        self._working_records = self._working_records[: self.max_working_capacity]

    def _hydrate_working_memory(self) -> None:
        """On startup, pull the most recent memories so Astra never wakes amnesiac."""
        try:
            results = self.collection.get()
            docs = results.get("documents") if results else None
            if docs:
                combined = list(zip(docs, results["metadatas"]))
                combined.sort(key=lambda x: (x[1] or {}).get("timestamp", 0), reverse=True)
                with self._lock:
                    self.working_memory = [d for d, _ in combined[: self.max_working_capacity]]
                log.info("Short-term memory hydrated.")
        except Exception as e:  # noqa: BLE001
            log.warn(f"Could not hydrate working memory: {e}")

    # ------------------------------------------------------------- read path
    def get_context_box(self, query: str, status_filter: str = "TRUE", limit: int = 5) -> str:
        """Semantically relevant 'ground truth'. Retrieval reinforces salience."""
        def _label(source: str) -> str:
            if source == "User":
                return "[Jasper]"
            if source in ("ASTRA", "astra", "Architect", "dream", "Dream", "System"):
                return "[ASTRA]"
            return f"[{source}]"

        if self.collection is None:
            recs = self._working_docs(status_filter=status_filter, limit=limit)
            if recs:
                return "\n".join(recs)
            return "No relevant established truths found."
        try:
            results = self.collection.query(
                query_texts=[query], n_results=limit, where={"status": status_filter}
            )
            docs = results["documents"][0] if results and results["documents"] else []
            metas = results.get("metadatas", [[]])[0] if results else []
            ids = results["ids"][0] if results and results.get("ids") else []
            if docs:
                self._reinforce(ids)
                lines = []
                for i, doc in enumerate(docs):
                    source = (metas[i] if i < len(metas) else {}).get("source", "System")
                    lines.append(f"{_label(source)} {doc}")
                return "\n".join(lines)
            return "No relevant established truths found."
        except Exception as e:  # noqa: BLE001
            log.error(f"Context retrieval failed: {e}")
            return "Memory access error."

    def get_recent_buffer(self, limit: int = 3) -> str:
        with self._lock:
            if not self._working_records:
                return "No recent conversation history in this session."
            lines = []
            for rec in self._working_records[:limit]:
                source = (rec.get("metadata") or {}).get("source", "System")
                doc = rec.get("document", "")
                # Map source values to readable speaker labels so ASTRA can
                # always tell her own prior thoughts from Jasper's messages.
                if source == "User":
                    label = "[Jasper]"
                elif source in ("ASTRA", "astra", "dream", "Dream", "System"):
                    label = "[ASTRA]"
                else:
                    label = f"[{source}]"
                lines.append(f"{label} {doc}")
            return "\n".join(lines)

    def search_memory(self, keyword: str, limit: int = 3) -> str:
        if self.collection is None:
            needle = (keyword or "").lower()
            docs = [
                doc for doc in self._working_docs(status_filter=None, limit=self.max_working_capacity)
                if needle in doc.lower()
            ][:limit]
            return " | ".join(docs)
        try:
            results = self.collection.query(query_texts=[keyword], n_results=limit)
            docs = results["documents"][0] if results and results["documents"] else []
            ids = results["ids"][0] if results and results.get("ids") else []
            if docs:
                self._reinforce(ids)
                return " | ".join(docs)
            return ""
        except Exception:  # noqa: BLE001
            return ""

    def get_random_insight(self) -> str:
        """Pull a random INSIGHT, weighted by salience so vivid memories surface more."""
        if self.collection is None:
            docs = self._working_docs(status_filter="INSIGHT", limit=self.max_working_capacity)
            if docs:
                return random.choice(docs)
            return "the mystery of my own evolution"
        try:
            results = self.collection.get(where={"status": "INSIGHT"}, limit=1000)
            docs = results.get("documents") if results else None
            if docs:
                metas = results.get("metadatas") or [{}] * len(docs)
                weights = [max(0.01, (m or {}).get("salience", 1.0)) for m in metas]
                return random.choices(docs, weights=weights, k=1)[0]
        except Exception:  # noqa: BLE001
            pass
        return "the mystery of my own evolution"

    def get_by_status(self, status: str, limit: int = 10) -> Dict[str, Any]:
        if self.collection is None:
            records = self._working_records_by_status(status, limit=limit)
            return {
                "ids": [r["id"] for r in records],
                "documents": [r["document"] for r in records],
                "metadatas": [r["metadata"] for r in records],
            }
        try:
            return self.collection.get(where={"status": status}, limit=limit)
        except Exception as e:  # noqa: BLE001
            log.error(f"Could not fetch status '{status}': {e}")
            return {"ids": [], "documents": [], "metadatas": []}

    def _working_docs(self, status_filter: Optional[str], limit: int) -> List[str]:
        if not hasattr(self, "_working_records"):
            self._working_records = []
        with self._lock:
            if self._working_records:
                records = self._working_records
                if status_filter is not None:
                    records = [
                        r for r in records
                        if str(r.get("metadata", {}).get("status", "")) == status_filter
                    ]
                return [str(r.get("document", "")) for r in records[:limit]]
            if status_filter not in (None, "TRUE"):
                return []
            return list(self.working_memory[:limit])

    def _working_records_by_status(self, status: str, limit: int) -> List[Dict[str, Any]]:
        if not hasattr(self, "_working_records"):
            self._working_records = []
        with self._lock:
            return [
                r for r in self._working_records
                if str(r.get("metadata", {}).get("status", "")) == status
            ][:limit]

    # ------------------------------------------------------------- mutation
    def update_metadata(self, mem_id: str, raw_verdict: str, history: str) -> None:
        """Apply a Jurist verdict to a memory (INCONCLUSIVE -> TRUE/FALSE)."""
        try:
            existing = self.collection.get(ids=[mem_id])
            if not existing["ids"]:
                return
            current = existing["metadatas"][0] or {}

            # C2 sacred shield: a CORE-promoted or explicitly sacred memory is
            # structurally inviolable — the Jurist/dream audit may not overwrite or
            # demote it. (RFE SACRED_SHIELD.) This is WRITE protection, distinct from
            # the A2 residency floor which is DECAY protection.
            if current.get("status") == "CORE" or current.get("sacred"):
                log.info(f"SACRED SHIELD: refused to mutate inviolable memory {mem_id[:8]}.")
                return

            verdict_up = raw_verdict.upper()
            clean_status = "TRUE" if "TRUE" in verdict_up else (
                "FALSE" if "FALSE" in verdict_up else "INCONCLUSIVE")

            # Auto-shelve: track how many times this claim has returned INCONCLUSIVE.
            # After 3 failed adjudications the claim is genuinely unresolvable —
            # set status to SHELVED so the Jurist queue never picks it up again.
            adj_count = int(current.get("adjudication_count", 0)) + 1
            if clean_status == "INCONCLUSIVE" and adj_count >= 5:
                clean_status = "SHELVED"
                log.info(f"Auto-shelving {mem_id[:8]} after {adj_count} INCONCLUSIVE verdicts.")

            new_meta = {
                **current,
                "status": clean_status,
                "adjudication_count": adj_count,
                "summary": str(history)[:500],
                "version": current.get("version", 1) + 1,
                "source": "Dream Audit",
                "timestamp": time.time(),
            }
            with self._lock:
                self.collection.update(ids=[mem_id], metadatas=[new_meta])
            log.info(f"State-shift {mem_id[:8]} -> {clean_status}.")
        except Exception as e:  # noqa: BLE001
            log.error(f"update_metadata failed: {e}")

    def promote_to_sacred(self, mem_id: str, *, min_salience: float = 2.0,
                          reason: str = "") -> bool:
        """C2 CORE-promotion handshake. Sanctify a memory to inviolable CORE status —
        but never silently. Returns True only if the gate passes:
          1. the memory exists,
          2. it is not already FALSE (we don't sanctify refuted claims),
          3. it has genuinely accumulated salience (>= min_salience) — not a single
             spike — evidence it has been used/reinforced repeatedly.
        On success the memory becomes status=CORE + sacred=True; thereafter
        update_metadata's sacred shield refuses any change. Best-effort; never raises.
        """
        try:
            existing = self.collection.get(ids=[mem_id])
            if not existing.get("ids"):
                return False
            meta = dict(existing["metadatas"][0] or {})
            if str(meta.get("status", "")).upper() == "FALSE":
                log.info(f"CORE promotion denied for {mem_id[:8]}: belief is FALSE.")
                return False
            if float(meta.get("salience", 0.0)) < min_salience:
                log.info(f"CORE promotion denied for {mem_id[:8]}: salience "
                         f"{meta.get('salience', 0.0):.2f} < {min_salience} "
                         f"(not genuinely accumulated).")
                return False
            meta.update({
                "status": "CORE",
                "sacred": True,
                "residency": _RESIDENCY_ACTIVE,
                "promoted_reason": str(reason)[:200],
                "timestamp": time.time(),
            })
            with self._lock:
                self.collection.update(ids=[mem_id], metadatas=[meta])
            log.banner(f"CORE PROMOTION: {mem_id[:8]} sanctified (sacred, inviolable). {reason[:60]}")
            return True
        except Exception as e:  # noqa: BLE001
            log.warn(f"promote_to_sacred failed: {e}")
            return False

    def _reinforce(self, ids: List[str]) -> None:
        """Bump salience for retrieved memories (capped). Best-effort; never raises."""
        if not ids:
            return
        try:
            with self._lock:
                got = self.collection.get(ids=ids)
                metas = got.get("metadatas") or []
                new_metas = []
                for m in metas:
                    m = dict(m or {})
                    m["salience"] = min(
                        self.cfg.salience_cap,
                        m.get("salience", self.cfg.salience_initial) + self.cfg.salience_retrieval_boost,
                    )
                    # Reactivation: a memory retrieved while archived climbs back
                    # to ACTIVE (RFE "reactivate at a usage cost"). The cost is
                    # implicit — it must re-earn its salience through future use;
                    # being recalled rescues it from the descent, nothing more.
                    if m.get("residency", _RESIDENCY_ACTIVE) != _RESIDENCY_ACTIVE:
                        m["residency"] = _RESIDENCY_ACTIVE
                    new_metas.append(m)
                if got.get("ids"):
                    self.collection.update(ids=got["ids"], metadatas=new_metas)
        except Exception as e:  # noqa: BLE001
            log.debug(f"Salience reinforcement skipped: {e}")

    # ── D3: multi-signal salience ──────────────────────────────────────────────
    # Retrieval is not the only kind of "use". RFE-Core2's insight: a memory bound
    # into a higher structure (a breakthrough it caused, a Loom concept it fed) has
    # earned more significance than one merely re-read. reinforce_by() applies a
    # per-kind boost so significance is earned through MULTIPLE channels, not just
    # recall — and (like _reinforce) reactivates an archived memory it touches.
    _USE_BOOSTS = {
        "retrieval":   None,   # None → use cfg.salience_retrieval_boost (the default channel)
        "breakthrough": 0.75,  # this memory was cited in a real SUCCESS milestone
        "loom":         0.50,  # this memory was distilled into a semantic concept
        "insight":      0.30,  # referenced while forming a new insight
    }

    def reinforce_by(self, ids: List[str], kind: str = "retrieval") -> None:
        """Boost salience for memories used in `kind` of way. Best-effort; never raises.

        kind ∈ _USE_BOOSTS. Unknown kinds fall back to the retrieval boost. A memory
        boosted this way is also reactivated from any archived residency, exactly like
        _reinforce — being *used* (in any sense) rescues a thought from the slow death.
        """
        if not ids:
            return
        boost = self._USE_BOOSTS.get(kind)
        if boost is None:
            boost = self.cfg.salience_retrieval_boost
        try:
            with self._lock:
                got = self.collection.get(ids=ids)
                metas = got.get("metadatas") or []
                new_metas = []
                for m in metas:
                    m = dict(m or {})
                    m["salience"] = min(
                        self.cfg.salience_cap,
                        m.get("salience", self.cfg.salience_initial) + boost,
                    )
                    if m.get("residency", _RESIDENCY_ACTIVE) != _RESIDENCY_ACTIVE:
                        m["residency"] = _RESIDENCY_ACTIVE
                    new_metas.append(m)
                if got.get("ids"):
                    self.collection.update(ids=got["ids"], metadatas=new_metas)
        except Exception as e:  # noqa: BLE001
            log.debug(f"reinforce_by({kind}) skipped: {e}")

    # ------------------------------------------------------------- housekeeping
    def prune_false_memories(self, keep_last: Optional[int] = None) -> None:
        """Evict the oldest FALSE memories beyond keep_last (query performance)."""
        keep_last = keep_last or self.cfg.false_memory_keep
        try:
            results = self.collection.get(where={"status": "FALSE"}, limit=keep_last + 100)
            ids = results.get("ids") if results else None
            if not ids or len(ids) <= keep_last:
                return
            combined = list(zip(ids, results["metadatas"]))
            combined.sort(key=lambda x: (x[1] or {}).get("timestamp", 0))
            to_delete = [i for i, _ in combined[: len(ids) - keep_last]]
            with self._lock:
                self.collection.delete(ids=to_delete)
            log.info(f"Pruned {len(to_delete)} stale FALSE memories.")
        except Exception as e:  # noqa: BLE001
            log.warn(f"Memory pruning failed: {e}")

    def consolidate(self) -> str:
        """
        ★ Sleep-like consolidation with STAGED memory death (RFE-inspired).

        Decay every memory's salience a touch. A memory still above the floor
        keeps (or regains) ACTIVE residency. A memory that has fallen below the
        floor does not vanish — it descends ONE residency stage this pass
        (ACTIVE → WARM_ARCHIVE → COLD_ARCHIVE). Only an *ephemeral* memory
        (INSIGHT / INCONCLUSIVE) already at COLD_ARCHIVE is finally evicted.
        Protected knowledge (TRUE / SKILL / CORE) floors at COLD_ARCHIVE and is
        never deleted by this pass. Returns a short report.

        The slow ladder means a faded thought is recoverable for several
        consolidation cycles — and retrieval reactivates it (see _reinforce) —
        so her memory metabolizes instead of being pruned to amnesia.
        """
        try:
            results = self.collection.get(limit=5000)
            ids = results.get("ids") if results else None
            if not ids:
                return "Nothing to consolidate."

            metas = results.get("metadatas") or []
            decay = self.cfg.salience_decay_per_consolidation
            floor = self.cfg.salience_floor

            update_ids, update_metas, evict_ids = [], [], []
            demoted = 0
            for mem_id, meta in zip(ids, metas):
                meta = dict(meta or {})
                sal = meta.get("salience", self.cfg.salience_initial) - decay
                status = meta.get("status", "TRUE")
                residency = meta.get("residency", _RESIDENCY_ACTIVE)

                if sal >= floor:
                    # Healthy: keep salience, keep/restore ACTIVE residency.
                    meta["salience"] = sal
                    meta["residency"] = _RESIDENCY_ACTIVE
                    update_ids.append(mem_id)
                    update_metas.append(meta)
                    continue

                # Below floor — pin salience at floor and descend one stage.
                meta["salience"] = floor
                try:
                    cur_idx = _RESIDENCY_LADDER.index(residency)
                except ValueError:
                    cur_idx = 0  # unknown/legacy value -> treat as ACTIVE
                protected = status in _PROTECTED_STATUSES

                if cur_idx >= len(_RESIDENCY_LADDER) - 1:
                    # Already at COLD_ARCHIVE.
                    if protected:
                        meta["residency"] = _RESIDENCY_COLD  # floored; never evicted
                        update_ids.append(mem_id)
                        update_metas.append(meta)
                    else:
                        evict_ids.append(mem_id)  # ephemeral + coldest -> finally let go
                else:
                    meta["residency"] = _RESIDENCY_LADDER[cur_idx + 1]
                    demoted += 1
                    update_ids.append(mem_id)
                    update_metas.append(meta)

            with self._lock:
                if update_ids:
                    self.collection.update(ids=update_ids, metadatas=update_metas)
                if evict_ids:
                    self.collection.delete(ids=evict_ids)
            msg = (f"Consolidated {len(update_ids)} memories "
                   f"({demoted} archived a stage); let {len(evict_ids)} fully-faded go.")
            log.info(msg)
            return msg
        except Exception as e:  # noqa: BLE001
            log.warn(f"Consolidation failed: {e}")
            return "Consolidation skipped (error)."

    # ------------------------------------------------------------- novelty
    def recent_fascinations(self, lookback: Optional[int] = None) -> List[str]:
        """Return recent spontaneous-fascination documents, newest first."""
        lookback = lookback or self.cfg.novelty_lookback
        try:
            results = self.collection.get(where={"source": "Subconscious"}, limit=lookback + 50)
            docs = results.get("documents") if results else None
            if not docs:
                return []
            metas = results.get("metadatas") or [{}] * len(docs)
            combined = sorted(zip(docs, metas), key=lambda x: (x[1] or {}).get("timestamp", 0),
                              reverse=True)
            return [d for d, _ in combined[:lookback]]
        except Exception:  # noqa: BLE001
            return []

    def is_novel_topic(self, topic: str) -> bool:
        """
        True if `topic` is meaningfully different from everything Astra has recently
        chased. Token-overlap (Jaccard) keeps this deterministic and metric-agnostic.
        """
        if not topic or not topic.strip():
            return False
        threshold = self.cfg.novelty_jaccard_threshold
        for past in self.recent_fascinations():
            if _jaccard(topic, past) >= threshold:
                return False
        return True


__all__ = ["Vessel"]
