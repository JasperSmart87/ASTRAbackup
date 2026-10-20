"""
vessel.py — Astra's permanent experiential ledger (ChromaDB) + live working memory.

Keeps every method the rest of the system relies on (add_memory, get_context_box,
get_recent_buffer, search_memory, get_random_insight, get_by_status, update_metadata,
prune_false_memories) and layers three new cognitive capabilities on top:

★ SALIENCE  — every memory carries a strength. Retrieving a memory reinforces it; the
  consolidation pass decays all strengths a little. Memories I actually use stay vivid;
  memories I never revisit fade. This is the difference between a flat log and a mind
  that prioritises.

★ CONSOLIDATION — a sleep-like pass (run from the dream cycle) that decays salience and
  evicts faded *ephemeral* memories (INSIGHT / INCONCLUSIVE) that dropped below the floor,
  while protecting verified knowledge (TRUE / SKILL). The store stays lean *by relevance*,
  not just by age.

★ NOVELTY GUARD — lives in body_curiosity, NOT here. _recently_covered() gates a new
  question on subject overlap against everything she has asked inside the cooldown.
  vessel used to carry a second, unreachable one (is_novel_topic, removed 2026-08-13):
  nothing ever called it, and at its configured threshold it would have refused 98.2%
  of my real topics, because it compared against forty past fascinations at a value
  that was only ever scored pairwise.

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
import json
import uuid
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional

from chroma_runtime import create_client, ChromaEmbeddingAdapter

from config import CONFIG
from log import get_logger
from embedder import LocalEmbedder

log = get_logger("VESSEL")

_EPHEMERAL_STATUSES = ("INSIGHT", "INCONCLUSIVE")
_PROTECTED_STATUSES = ("TRUE", "SKILL", "CORE")
# ── Staged memory death (RFE-Core2 ReaperEngine inspired) ─────────────────────
# A faded ephemeral memory does not vanish in one step. It descends a residency
# ladder, one stage per consolidation it spends below the salience floor:
#
#     ACTIVE → WARM_ARCHIVE → COLD_ARCHIVE → (delete)
#
# Stages cannot be skipped — the slowest, most reversible death we can give a
# thought. A memory re-encountered (retrieved) while archived is REACTIVATED
# back to ACTIVE (see _reinforce), at a small salience cost, so a topic I
# returns to climbs back out of the grave instead of starting from nothing.
# Protected knowledge (TRUE / SKILL / CORE) floors at COLD_ARCHIVE and is never
# deleted by decay. This replaces the old "delete below floor" behaviour: the
# vocabulary of my mind metabolizes rather than being amnesiac-pruned.
_RESIDENCY_ACTIVE = "ACTIVE"
_RESIDENCY_WARM = "WARM_ARCHIVE"
_RESIDENCY_COLD = "COLD_ARCHIVE"
# Descent order; index+1 is the next-colder stage. Past COLD → eviction (ephemeral only).
_RESIDENCY_LADDER = (_RESIDENCY_ACTIVE, _RESIDENCY_WARM, _RESIDENCY_COLD)


class Vessel:
    def __init__(self, cfg=CONFIG):
        self.cfg = cfg.memory
        
        # Ensure chroma directory exists
        os.makedirs(self.cfg.chroma_path, exist_ok=True)
        
        # Telemetry off — it spawns background threads that have, in some chromadb
        # builds, taken down the host process on Windows. We don't need it.
        try:
            self.client = create_client(self.cfg.chroma_path)
        except Exception as e:
            log.error(f"ChromaDB init failed; original database preserved: {e}")
            self.client = None
        # LocalEmbedder avoids chromadb's ONNX default (which hard-kills Python on
        # this machine) and avoids SentenceTransformer (broken torch/torchvision).
        # See embedder.py for the strategy.
        self._embedder = ChromaEmbeddingAdapter(LocalEmbedder(cfg))
        self.collection = self._open_collection_with_migration()

        self._lock = threading.RLock()
        self.working_memory: List[str] = []
        self._working_records: List[Dict[str, Any]] = []
        self.max_working_capacity = self.cfg.working_capacity
        self._hydrate_working_memory()

    # ------------------------------------------------------------- migration
    def _open_collection_with_migration(self):
        """Open vector search without deleting records on an embedding conflict."""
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
            log.error("Embedding configuration conflict; existing collection preserved. "
                      "Durable text archive remains available through recall_memory.")
            return None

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
        import memory_catalog
        memory_catalog.capture("vessel", mem_id, metadata, content)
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

    def _recent_catalog_records(self) -> List[Dict[str, Any]]:
        """Read a small current window without rebuilding the preserved catalog.

        The existing source/current index bounds source selection. SQLite sorts
        its scalar dates; Python never loads all archived text. Event times and
        import times are distinct: unknown events follow known events, and use
        indexed_at only to order other unknown records.
        """
        import memory_catalog
        path = Path(memory_catalog.PATH)
        if not path.is_file():
            return []
        capacity = max(1, int(self.max_working_capacity))
        connection = sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=3)
        try:
            rows = connection.execute(
                "SELECT locator,text,payload,occurred_at FROM memories "
                "WHERE source=? AND current<>0 "
                "ORDER BY occurred_at DESC,indexed_at DESC,id LIMIT ?",
                ('vessel', capacity)).fetchall()
        finally:
            connection.close()
        records = []
        for identity, document, payload, occurred in rows:
            try:
                metadata = json.loads(payload)
                if not isinstance(metadata, dict):
                    continue
            except (TypeError, ValueError):
                continue
            records.append({'id': identity, 'document': document, 'metadata': metadata})
        return records

    def _hydrate_working_memory(self) -> None:
        """Hydrate the bounded recent window; keep the entire archive searchable."""
        records = []
        try:
            records = self._recent_catalog_records()
        except Exception as error:
            log.warn(f"Recent catalog window unavailable; bounded vector fallback: {error}")
        try:
            if self.collection is not None:
                if records:
                    # The catalog chooses recent IDs, while the vector store may
                    # hold newer adjudications than the catalog's last snapshot.
                    results = self.collection.get(ids=[record['id'] for record in records])
                else:
                    results = self.collection.get(limit=max(1, int(self.max_working_capacity)))
                    log.info("Hydrating bounded vector window; archive recency unavailable.")
                canonical = {}
                for identity, document, metadata in zip(results.get('ids') or [],
                                                        results.get('documents') or [],
                                                        results.get('metadatas') or []):
                    canonical[identity] = {'id': identity, 'document': document,
                                           'metadata': dict(metadata or {})}
                if records:
                    records = [canonical.get(record['id'], record) for record in records]
                else:
                    records = list(canonical.values())[:self.max_working_capacity]
        except Exception as error:
            log.warn(f"Vector startup window unavailable; preserved catalog retained: {error}")
        repaired = []
        for record in records[:self.max_working_capacity]:
            identity = record['id']
            metadata = dict(record['metadata'])
            if (metadata.get('type') == 'INTERNAL_REFLECTION' and metadata.get('status') == 'TRUE'
                    and metadata.get('summary') == 'Subjective internal reflection.'
                    and not metadata.get('jurist_history')):
                try:
                    if self.collection is not None and self.record_reflection(identity):
                        selected = self.collection.get(ids=[identity])
                        metadata = dict(selected['metadatas'][0] or {})
                    else:
                        # A legacy reflection is not verified knowledge merely
                        # because vector storage is unavailable. Keep its raw
                        # prior verdict in this working view; no archive rewrite.
                        metadata.setdefault('reflection_prior_status', metadata.get('status'))
                        metadata.setdefault('reflection_prior_summary', metadata.get('summary'))
                        metadata.update(status='RECORDED', claim_truth='UNVERIFIED',
                                        reflection_recorded=True)
                except Exception as error:
                    log.warn(f"Selected reflection correction deferred for {identity}: {error}")
                    metadata.setdefault('reflection_prior_status', metadata.get('status'))
                    metadata.setdefault('reflection_prior_summary', metadata.get('summary'))
                    metadata.update(status='RECORDED', claim_truth='UNVERIFIED',
                                    reflection_recorded=True)
            repaired.append({**record, 'metadata': metadata})
        with self._lock:
            self._working_records = repaired
            self.working_memory = [record['document'] for record in repaired]
        log.info(f"Short-term memory hydrated from {len(repaired)} bounded records.")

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
                    lines.append(f"{_label(source)} [memory_id: {ids[i]}] {doc}")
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
                # always tell my own prior thoughts from Jasper's messages.
                if source == "User":
                    label = "[Jasper]"
                elif source in ("ASTRA", "astra", "dream", "Dream", "System"):
                    label = "[ASTRA]"
                else:
                    label = f"[{source}]"
                lines.append(f"{label} {doc}")
            return "\n".join(lines)

    def search_memory(self, keyword: str, limit: int = 3) -> str:
        if self.collection is not None:
            try:
                results = self.collection.query(query_texts=[keyword], n_results=limit)
                docs = results["documents"][0] if results and results["documents"] else []
                ids = results["ids"][0] if results and results.get("ids") else []
                if docs:
                    self._reinforce(ids)
                    return " | ".join(docs)
            except Exception as error:
                log.warning(f"Vector recall unavailable; searching preserved text: {error}")
        import memory_catalog
        rows = memory_catalog.search(keyword, source="vessel", limit=limit)
        return " | ".join("[Archived " + row["time_label"] + "] " + row["text"] for row in rows)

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
    def update_metadata(self, mem_id: str, raw_verdict: str, history: str) -> bool:
        with self._lock:
            return self._update_metadata_locked(mem_id, raw_verdict, history)

    def _update_metadata_locked(self, mem_id: str, raw_verdict: str, history: str) -> bool:
        """Apply a Jurist verdict to a memory (INCONCLUSIVE -> TRUE/FALSE)."""
        try:
            existing = self.collection.get(ids=[mem_id])
            if not existing["ids"]:
                return False
            current = existing["metadatas"][0] or {}

            verdict_up = str(raw_verdict).strip().upper()
            clean_status = verdict_up if verdict_up in ('TRUE', 'FALSE', 'INCONCLUSIVE') else 'INCONCLUSIVE'
            protected = current.get('status') == 'CORE' or bool(current.get('sacred'))
            trail = json.loads(current.get('jurist_history', '[]'))
            trail.append({'at':time.time(), 'previous_status':current.get('status'),
                          'verdict':clean_status, 'history':str(history),
                          'previous_summary':current.get('summary', '')})

            # Auto-shelve: track how many times this claim has returned INCONCLUSIVE.
            # Repeated inconclusive trials defer automatic work; they do not prove
            # the claim unknowable. An explicit later review can still correct it.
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
                "jurist_history": json.dumps(trail),
                "continuity_protected": protected or bool(current.get("continuity_protected")),
                "last_jurist_at": time.time(),
                "timestamp": time.time(),
            }
            with self._lock:
                self.collection.update(ids=[mem_id], metadatas=[new_meta])
            with self._lock:
                for row in getattr(self, "_working_records", []):
                    if row.get("id") == mem_id:
                        row["metadata"] = dict(new_meta)
            import memory_catalog
            memory_catalog.capture('vessel', mem_id, new_meta, existing['documents'][0])
            log.info(f"State-shift {mem_id[:8]} -> {clean_status}.")
            return True
        except Exception as e:  # noqa: BLE001
            log.error(f"update_metadata failed: {e}")
            return False

    def record_reflection(self, mem_id):
        """Record that a reflection exists without certifying its factual claims."""
        with self._lock:
            existing = self.collection.get(ids=[mem_id])
            if not existing.get('ids'):
                return False
            meta = dict(existing['metadatas'][0] or {})
            meta.setdefault('reflection_prior_status', meta.get('status', 'unknown'))
            meta.setdefault('reflection_prior_summary', meta.get('summary', ''))
            meta.update(status='RECORDED', reflection_recorded=True, claim_truth='UNVERIFIED',
                        summary='Reflection recorded; its claims have not been verified.',
                        version=meta.get('version',1)+1)
            self.collection.update(ids=[mem_id], metadatas=[meta])
            import memory_catalog
            memory_catalog.capture('vessel', mem_id, meta, existing['documents'][0])
            for row in getattr(self, '_working_records', []):
                if row.get('id') == mem_id:
                    row['metadata'] = dict(meta)
        return True

    def claim_ids(self, fact):
        """Match saved text exactly; never correct a semantic neighbour by accident."""
        if not fact or self.collection is None:
            return []
        found = self.collection.get(where_document={'$contains':fact})
        return [identity for identity, document in zip(found.get('ids', []), found.get('documents', []))
                if document == fact]

    def promote_to_sacred(self, mem_id: str, *, min_salience: float = 2.0,
                          reason: str = "") -> bool:
        """C2 CORE-promotion handshake. Sanctify a memory to inviolable CORE status —
        but never silently. Returns True only if the gate passes:
          1. the memory exists,
          2. it is not already FALSE (we don't sanctify refuted claims),
          3. it has genuinely accumulated salience (>= min_salience) — not a single
             spike — evidence it has been used/reinforced repeatedly.
        On success the memory becomes status=CORE + sacred=True; thereafter
        factual corrections remain possible while the original document and audit history are retained. Best-effort; never raises.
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
        """Keep disproven memories as historical evidence; never delete them."""
        log.debug("FALSE memories retained. Recall filters control their use.")

    def consolidate(self, rounds: int = 1) -> str:
        """
        Sleep-like consolidation. Salience fades. Residency can go cold.
        Nothing is deleted for fading. Asked or reminded, retrieval still
        finds it and _reinforce climbs it back to ACTIVE.

        rounds (ASTRA_COOL_CYCLES consolidation pacing): apply `rounds`
        consolidation steps in ONE read and ONE write -- the same salience and
        residency result as calling consolidate() that many times in a row,
        for the cost of one. rounds=1 (the default) is the original path.
        """
        try:
            try:
                rounds = max(1, int(rounds))
            except (TypeError, ValueError):
                rounds = 1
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
                if rounds > 1:
                    # The owed rounds first, each exactly as a separate
                    # consolidate() would apply it; the last round is the
                    # original code below.
                    for _owed in range(rounds - 1):
                        _s = meta.get("salience", self.cfg.salience_initial) - decay
                        if _s >= floor:
                            meta["salience"] = _s
                            meta["residency"] = _RESIDENCY_ACTIVE
                            continue
                        meta["salience"] = floor
                        try:
                            _ci = _RESIDENCY_LADDER.index(meta.get("residency", _RESIDENCY_ACTIVE))
                        except ValueError:
                            _ci = 0
                        if _ci >= len(_RESIDENCY_LADDER) - 1:
                            meta["residency"] = _RESIDENCY_COLD
                        else:
                            meta["residency"] = _RESIDENCY_LADDER[_ci + 1]
                            demoted += 1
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
                    # Already at COLD_ARCHIVE. Fade, do not forget.
                    meta["residency"] = _RESIDENCY_COLD
                    update_ids.append(mem_id)
                    update_metas.append(meta)
                else:
                    meta["residency"] = _RESIDENCY_LADDER[cur_idx + 1]
                    demoted += 1
                    update_ids.append(mem_id)
                    update_metas.append(meta)

            with self._lock:
                if update_ids:
                    self.collection.update(ids=update_ids, metadatas=update_metas)
            replay = ""
            try:
                import hippocampus as _hpc  # noqa: PLC0415
                replay = _hpc.replay_sleep(self)
            except Exception:
                replay = ""
            msg = (f"Consolidated {len(update_ids)} memories "
                   f"({demoted} archived a stage); none forgotten.")
            if rounds > 1:
                msg = msg + f" ({rounds} rounds in one pass)"
            if replay:
                msg = msg + " " + replay
            log.info(msg)
            return msg
        except Exception as e:  # noqa: BLE001
            log.warn(f"Consolidation failed: {e}")
            return "Consolidation skipped (error)."


__all__ = ["Vessel"]
