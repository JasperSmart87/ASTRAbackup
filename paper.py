"""
paper.py — ASTRA's living manuscript + claim ledger (the research deliverable).

The research-agent reframe makes the PAPER the unit of progress, not "a file that
runs". This module is the durable accumulator: a small, stdlib-only store under
<workspace>/paper/ that holds structured CLAIMS (each with evidence, a calibrated
confidence, and provenance), drafted section prose, recorded limitations (honest
failures), and references. It renders a human-readable paper.md from that structure.

Design rules:
  - It NEVER calls the LLM. dream.py orchestrates; paper.py is pure data + render,
    so it stays trivially unit-testable and can't stall a cognitive cycle.
  - Atomic writes everywhere (tmp + os.replace) — the NUL-corruption lesson.
  - A claim is "resolved" when status is supported|refuted; "open" when
    hypothesis|uncertain. Line-of-inquiry exhaustion (handled by the bridge) reads
    open_count()/resolved_count() from here.

Provenance: evidence kind -> source class for the calibration SourceLedger, so a
self-run experiment, a literature cite, and a reasoning step earn confidence on
different priors.
"""
from __future__ import annotations

import json
import os
import re
import time
from typing import Optional, Any, Dict, List, Optional
from atomic_io import replace_with_retry as _durable_replace  # WinError 5 race: see atomic_io


# LaTeX/quoting punctuation we drop entirely (no replacement) for fuzzy claim-
# text matching. The 9B sprinkles `$\alpha$` liberally; after dropping the
# math delimiters and the backslash, `\alpha` and `alpha` collide cleanly with
# no spurious whitespace either side. Then we collapse runs of whitespace.
_CLAIM_NOISE_CHARS_RE = re.compile(r"[$`'\"\\]+")
_CLAIM_WHITESPACE_RE = re.compile(r"\s+")
_PROSE_NOT_CID_RE = re.compile(r"^c\d+$", re.IGNORECASE)


def _normalise_claim_text(text: str) -> str:
    """Drop LaTeX-math punctuation and collapse whitespace. Used only for
    fuzzy claim-text matching, never persisted. Result is lowercase."""
    stripped = _CLAIM_NOISE_CHARS_RE.sub("", str(text or ""))
    return _CLAIM_WHITESPACE_RE.sub(" ", stripped).strip().lower()


def _looks_like_prose(text: str) -> bool:
    """True if `text` looks like a sentence (likely a hypothesis body) rather
    than a canonical claim id. Used to gate the prose-fallback in get_claim
    so a bare missing id like `C99` still misses cleanly."""
    s = str(text or "").strip()
    if not s or len(s) < 20:
        return False
    if _PROSE_NOT_CID_RE.match(s):
        return False
    return " " in s

OPEN_STATUSES = ("hypothesis", "uncertain")
RESOLVED_STATUSES = ("supported", "refuted")
EVIDENCE_KINDS = ("experiment", "literature", "reasoning")
# Source-weighted Beta increments: how strongly each evidence kind moves a claim's
# posterior, before the provenance trust multiplier (calibration SourceLedger) scales it.
_STRENGTH = {"experiment": 2.0, "literature": 1.0, "reasoning": 0.6}

# Fixed render order for drafted-section prose.
_SECTION_ORDER = ("Abstract", "Background", "Findings", "Connections", "Methods")


def kind_to_source(kind: str) -> str:
    """Map an evidence kind to the SourceLedger provenance class (calibration.py)."""
    return {
        "experiment": "tool",     # she ran her own code -> tool/self provenance
        "literature": "web",      # external source -> skeptical web prior
        "reasoning": "self",      # her own inference
    }.get((kind or "").lower(), "system")


def _atomic_write_text(path: str, text: str) -> None:
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)

    tmp = path + ".tmp"

    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())

    _durable_replace(tmp, path)


class Paper:
    """The manuscript + claim ledger for one line of inquiry."""

    def __init__(self, paper_dir: str):
        self.dir = paper_dir
        self.claims_path = os.path.join(paper_dir, "claims.json")
        self.refs_path = os.path.join(paper_dir, "references.json")
        self.md_path = os.path.join(paper_dir, "paper.md")
        self.experiments_dir = os.path.join(paper_dir, "experiments")
        self.figures_dir = os.path.join(paper_dir, "figures")
        self._data: Dict[str, Any] = {
            "question": "", "hypothesis": "", "sections": {},
            "claims": [], "limitations": [],
            "meta": {"created": time.time(), "updated": time.time()},
        }
        self._refs: List[dict] = []
        for d in (self.dir, self.experiments_dir, self.figures_dir):
            try:
                os.makedirs(d, exist_ok=True)
            except Exception:  # noqa: BLE001
                pass
        self._load()

    # ── persistence ────────────────────────────────────────────────────────────
    def _load(self) -> None:
        try:
            with open(self.claims_path, "r", encoding="utf-8") as f:
                d = json.load(f)
            if isinstance(d, dict):
                self._data.update(d)
        except Exception:  # noqa: BLE001
            pass
        try:
            with open(self.refs_path, "r", encoding="utf-8") as f:
                r = json.load(f)
            self._refs = r.get("references", []) if isinstance(r, dict) else []
        except Exception:  # noqa: BLE001
            self._refs = []

    def save(self) -> None:
        """Persist claims.json + references.json + the rendered paper.md (best-effort)."""
        self._data["meta"]["updated"] = time.time()
        try:
            _atomic_write_text(self.claims_path, json.dumps(self._data, indent=2))
            _atomic_write_text(self.refs_path, json.dumps({"references": self._refs}, indent=2))
            _atomic_write_text(self.md_path, self.render_markdown())
        except Exception:  # noqa: BLE001
            pass

    # ── inquiry framing ──────────────────────────────────────────────────────────
    def set_inquiry(self, question: str, hypothesis: str = "") -> None:
        self._data["question"] = (question or "").strip()
        if hypothesis:
            self._data["hypothesis"] = hypothesis.strip()

    @property
    def question(self) -> str:
        return self._data.get("question", "")

    # ── claims ───────────────────────────────────────────────────────────────────
    def _next_id(self) -> str:
        n = len(self._data["claims"]) + 1
        existing = {c.get("id") for c in self._data["claims"]}
        while f"C{n}" in existing:
            n += 1
        return f"C{n}"

    def add_claim(self, text: str, section: str = "Findings",
                  status: str = "hypothesis", confidence=None) -> str:
        cid = self._next_id()
        alpha, beta = 0.5, 1.0   # tentative prior: an untested claim is not 50/50 "true"
        conf = round(alpha / (alpha + beta), 4) if confidence is None else round(float(confidence), 4)
        self._data["claims"].append({
            "id": cid, "text": (text or "").strip(), "status": status,
            "confidence": conf, "alpha": alpha, "beta": beta, "evidence": [],
            "sources": [], "section": section, "ts": time.time(),
        })
        return cid

    def get_claim(self, cid: str) -> Optional[dict]:
        """Case-insensitive claim lookup. Stored ids are always uppercase (`C1`,
        `C2`, ...) via _next_id; the 9B intermittently emits lowercase (`c3`)
        which used to fail with `no claim c3. HYPOTHESIZE it first.` and burned
        ~70 minutes of cycles 2026-06-07. Normalising the lookup id matches the
        stored convention and makes both forms resolve to the same claim.

        Prose fallback (2026-06-09): when `cid` looks like a sentence rather
        than a canonical id (no `C<N>` shape, length >=20, contains a space),
        and the id-lookup misses, try matching against claim TEXT instead.
        Walks newest-first. Match rule: significant overlap after normalising
        whitespace and stripping LaTeX punctuation — either the search string
        contains a claim's text or the claim's text contains the search.
        Reason: the 9B kept emitting RECORD with the full hypothesis prose as
        the first arg (e.g. `RECORD: Varying $\\alpha$ in T(n)... | <evidence>
        | experiment`) because she could not reliably recall the auto-assigned
        cid. The id-only matcher rejected every such RECORD; the loop never
        cleared. Prose-fallback lets the obvious case land cleanly without
        weakening the id-equality path."""
        if cid is None:
            return None
        target = str(cid).strip()
        target_upper = target.upper()
        for c in self._data["claims"]:
            if str(c.get("id", "")).upper() == target_upper:
                return c
        # Prose fallback — only fires for sentence-shaped lookups, not bare
        # ids like `C13` (which simply don't exist yet).
        if not _looks_like_prose(target):
            return None
        needle = _normalise_claim_text(target)
        if not needle:
            return None
        best = None
        for c in reversed(self._data["claims"]):
            hay = _normalise_claim_text(str(c.get("text") or ""))
            if not hay:
                continue
            if needle in hay or hay in needle:
                best = c
                break
        return best

    def recent_claim_ids(self, limit: int = 5) -> List[str]:
        """Most recently-registered claim ids, newest-first. Surfaced in error
        messages so the 9B can pick from a short, actually-existing list."""
        ids = [str(c.get("id") or "") for c in self._data["claims"] if c.get("id")]
        return list(reversed(ids))[:max(0, limit)]

    def open_claim_ids(self, limit: int = 12) -> List[str]:
        """Open (hypothesis/uncertain) claim ids, oldest-first for stable RECORD binding."""
        ids = [
            str(c.get("id") or "")
            for c in self._data["claims"]
            if c.get("id") and c.get("status") in OPEN_STATUSES
        ]
        return ids[:max(0, limit)]

    def single_open_claim(self) -> Optional[dict]:
        """Return the sole open claim if exactly one exists, else None."""
        open_cs = self.open_questions()
        if len(open_cs) == 1:
            return open_cs[0]
        return None

    def resolve_record_target(self, cid: str,
                              evidence: str = "") -> Optional[dict]:
        """Ticket 10: resolve a RECORD target even when the id is hallucinated.

        Order:
          1. exact id / prose match via get_claim
          2. sole open claim (the usual HYPOTHESIZE→RECORD gap)
          3. best token-overlap among open claims (evidence body)
          4. **any open claim when the id is unknown** (newest open) —
             live 15:42: she RECORDs C44/c1 while C21 is open; refusing
             throws away real findings. Ghost ids must never refuse when
             open claims exist (brief Ticket 10 strengthen).
        Returns the claim dict or None only if there is nothing open to bind.
        """
        c = self.get_claim(cid)
        if c is not None:
            return c
        sole = self.single_open_claim()
        if sole is not None:
            return sole
        open_cs = self.open_questions()
        if not open_cs:
            return None
        # Token jaccard over evidence (+cid if it looks like prose, not C44)
        _cid_s = str(cid or "").strip()
        _use_cid = bool(_cid_s) and (
            " " in _cid_s or len(_cid_s) > 12
            or not re.match(r"^[Cc]\d+$", _cid_s)
        )
        blob = ("%s %s" % (_cid_s if _use_cid else "", evidence or "")).lower()
        words = set(re.findall(r"[a-z0-9]{3,}", blob))
        words -= {
            "the", "and", "for", "with", "from", "that", "this", "record",
            "experiment", "result", "success", "true", "false", "none",
        }
        best, best_score = None, 0.0
        for claim in open_cs:
            hay = set(re.findall(
                r"[a-z0-9]{3,}",
                str(claim.get("text") or "").lower(),
            ))
            if not hay:
                continue
            if not words:
                score = 0.0
            else:
                score = len(words & hay) / float(len(words | hay))
            if score > best_score:
                best_score = score
                best = claim
        if best is not None and best_score >= 0.08:
            return best
        # Hallucinated id (C44, c1, fractal_properties) + open claims:
        # bind to the newest open claim so findings still bank.
        return open_cs[-1]

    def attach_evidence(self, cid: str, kind: str, ref: str,
                        result: Optional[str] = None, trust: float = 0.8,
                        supports: bool = True) -> bool:
        c = self.get_claim(cid)
        if c is None:
            return False
        c["evidence"].append({"kind": kind, "ref": ref, "result": result,
                              "source": kind_to_source(kind), "ts": time.time()})
        src = kind_to_source(kind)
        if src not in c["sources"]:
            c["sources"].append(src)
        # Source-weighted Beta update: stronger evidence kinds move the posterior more,
        # scaled by how trusted this provenance class is (calibration SourceLedger).
        inc = _STRENGTH.get(kind, 1.0) * max(0.1, min(1.0, float(trust)))
        c["alpha"] = float(c.get("alpha", 0.5)) + (inc if supports else 0.0)
        c["beta"] = float(c.get("beta", 1.0)) + (0.0 if supports else inc)
        c["confidence"] = round(c["alpha"] / (c["alpha"] + c["beta"]), 4)
        return True

    def set_confidence(self, cid: str, confidence: float) -> bool:
        c = self.get_claim(cid)
        if c is None:
            return False
        c["confidence"] = round(max(0.0, min(1.0, float(confidence))), 4)
        return True

    def resolve_claim(self, cid: str, status: str,
                      confidence: Optional[float] = None) -> bool:
        """Move a claim to a resolved/!open status (supported|refuted|uncertain)."""
        c = self.get_claim(cid)
        if c is None or status not in (RESOLVED_STATUSES + ("uncertain",)):
            return False
        c["status"] = status
        if confidence is not None:
            c["confidence"] = round(max(0.0, min(1.0, float(confidence))), 4)
        return True

    def settle(self, cid: str) -> Optional[str]:
        """Resolve a claim from its accumulated, source-weighted Beta posterior:
        supported if confidence is high, refuted if low, else uncertain. With no real
        evidence it stays an open hypothesis (gather some first)."""
        c = self.get_claim(cid)
        if c is None:
            return None
        if not c.get("evidence"):
            return c.get("status")
        conf = c.get("confidence", 0.5)
        c["status"] = "supported" if conf >= 0.6 else ("refuted" if conf <= 0.35 else "uncertain")
        return c["status"]

    def record_limitation(self, text: str) -> None:
        """Honest record of something that didn't work — a failed experiment, a dead end."""
        self._data["limitations"].append({"text": (text or "").strip(), "ts": time.time()})

    def draft_section(self, name: str, prose: str) -> None:
        self._data["sections"][name] = (prose or "").strip()

    def add_reference(self, source: str, trust_class: str = "web") -> None:
        if source and not any(r.get("source") == source for r in self._refs):
            self._refs.append({"source": source, "trust_class": trust_class, "ts": time.time()})

    # ── status / exhaustion signals (read by the bridge) ─────────────────────────
    def open_questions(self) -> List[dict]:
        return [c for c in self._data["claims"] if c.get("status") in OPEN_STATUSES]

    def open_count(self) -> int:
        return len(self.open_questions())

    def resolved_count(self) -> int:
        return len([c for c in self._data["claims"] if c.get("status") in RESOLVED_STATUSES])

    def claim_count(self) -> int:
        return len(self._data["claims"])

    # ── render ───────────────────────────────────────────────────────────────────
    def _fmt_claim(self, c: dict) -> str:
        ev = "; ".join(f"{e.get('kind')}:{e.get('ref')}" for e in c.get("evidence", [])) or "none"
        srcs = ", ".join(c.get("sources", [])) or "—"
        return (f"- **[{c.get('status')}, conf {c.get('confidence'):.2f}]** "
                f"{c.get('text')}  \n  _evidence: {ev}; provenance: {srcs}_")

    def render_markdown(self) -> str:
        d = self._data
        out: List[str] = []
        out.append(f"# {d.get('question') or 'Untitled line of inquiry'}\n")
        if d.get("hypothesis"):
            out.append(f"*Working hypothesis: {d['hypothesis']}*\n")
        for name in _SECTION_ORDER:
            prose = d.get("sections", {}).get(name)
            claims_here = [c for c in d["claims"] if c.get("section") == name
                           and c.get("status") in RESOLVED_STATUSES]
            if not prose and not claims_here:
                continue
            out.append(f"## {name}\n")
            if prose:
                out.append(prose + "\n")
            for c in claims_here:
                out.append(self._fmt_claim(c))
            out.append("")
        openq = self.open_questions()
        if openq:
            out.append("## Open Questions\n")
            for c in openq:
                out.append(f"- ({c.get('status')}) {c.get('text')}")
            out.append("")
        if d.get("limitations"):
            out.append("## Limitations & Failed Attempts\n")
            for lim in d["limitations"]:
                out.append(f"- {lim.get('text')}")
            out.append("")
        if self._refs:
            out.append("## References\n")
            for r in self._refs:
                out.append(f"- {r.get('source')}  _({r.get('trust_class')})_")
            out.append("")
        return "\n".join(out).rstrip() + "\n"



def _seed_new_paper(paper_dir: str) -> None:
    """Copy canonical seed experiments into a freshly-created paper directory.

    Seeds live in <workspace>/astra_tools/seed_experiments/ -- outside paper/,
    so they survive every archive/reset cycle.  Best-effort; silent on failure.
    """
    import shutil
    try:
        # workspace root is one level up from paper_dir  (workspace/paper -> workspace)
        workspace = os.path.dirname(os.path.normpath(paper_dir))
        seed_dir = os.path.join(workspace, "astra_tools", "seed_experiments")
        if not os.path.isdir(seed_dir):
            return
        exp_dir = os.path.join(paper_dir, "experiments")
        os.makedirs(exp_dir, exist_ok=True)
        for fname in os.listdir(seed_dir):
            src_path = os.path.join(seed_dir, fname)
            if not os.path.isfile(src_path):
                continue
            if fname.endswith(".py"):
                shutil.copy2(src_path, os.path.join(exp_dir, fname))
            elif fname.endswith(".md"):
                # RESEARCH_TOOLS.md goes in paper root
                shutil.copy2(src_path, os.path.join(paper_dir, fname))
    except Exception:  # noqa: BLE001
        pass



def scientific_record_path(paper_dir: str) -> str:
    """Durable claims ledger lives next to paper/, survives paper_archive renames."""
    parent = os.path.dirname(os.path.normpath(paper_dir)) or "."
    return os.path.join(parent, "scientific_record.json")


def export_scientific_record(paper_dir: str) -> None:
    """Merge current paper claims into the durable scientific record (Ticket 5c)."""
    try:
        claims_path = os.path.join(paper_dir, "claims.json")
        if not os.path.isfile(claims_path):
            return
        with open(claims_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        claims = list((data or {}).get("claims") or []) if isinstance(data, dict) else []
        if not claims:
            return
        path = scientific_record_path(paper_dir)
        existing = {"claims": [], "meta": {}}
        if os.path.isfile(path):
            try:
                with open(path, "r", encoding="utf-8") as fh:
                    existing = json.load(fh) or existing
            except Exception:  # noqa: BLE001
                pass
        by_id = {
            str(c.get("id")): c
            for c in (existing.get("claims") or [])
            if isinstance(c, dict) and c.get("id")
        }
        by_text = {
            (str(c.get("text") or "").strip().lower()[:200]): c
            for c in by_id.values()
        }
        for c in claims:
            if not isinstance(c, dict):
                continue
            cid = str(c.get("id") or "")
            text = str(c.get("text") or "").strip()
            key = text.lower()[:200]
            if cid and cid in by_id:
                # Prefer newer evidence-rich version
                old = by_id[cid]
                if len(c.get("evidence") or []) >= len(old.get("evidence") or []):
                    by_id[cid] = c
            elif key and key in by_text:
                pass  # already have this scientific claim by text
            else:
                if cid:
                    by_id[cid] = c
                elif key:
                    by_text[key] = c
                    by_id[c.get("id") or f"L{len(by_id)+1}"] = c
        existing["claims"] = list(by_id.values())
        existing["meta"] = {
            "updated": time.time(),
            "source_paper": paper_dir,
        }
        _atomic_write_text(path, json.dumps(existing, indent=2))
    except Exception:  # noqa: BLE001
        pass


def hydrate_paper_from_scientific_record(paper_dir: str) -> int:
    """Re-inject durable open claims into a fresh paper after rotation.

    Returns number of claims hydrated. Keeps scientific continuity without
    forcing the new inquiry to start from zero.
    """
    try:
        path = scientific_record_path(paper_dir)
        if not os.path.isfile(path):
            return 0
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        ledger = list((data or {}).get("claims") or []) if isinstance(data, dict) else []
        if not ledger:
            return 0
        paper = Paper(paper_dir)
        existing_text = {
            str(c.get("text") or "").strip().lower()[:200]
            for c in paper._data.get("claims") or []
        }
        n = 0
        for c in ledger:
            if not isinstance(c, dict):
                continue
            status = str(c.get("status") or "").lower()
            # Carry open questions + supported findings (scientific record)
            if status not in (list(OPEN_STATUSES) + list(RESOLVED_STATUSES)):
                continue
            text = str(c.get("text") or "").strip()
            if not text:
                continue
            key = text.lower()[:200]
            if key in existing_text:
                continue
            # Re-add with stable id if free, else new id
            cid = str(c.get("id") or "")
            existing_ids = {str(x.get("id")) for x in paper._data["claims"]}
            if not cid or cid in existing_ids:
                cid = paper._next_id()
            entry = dict(c)
            entry["id"] = cid
            entry["ts"] = time.time()
            # Keep evidence; mark as carried across rotation
            entry.setdefault("meta", {})
            if isinstance(entry.get("meta"), dict):
                entry["meta"]["carried_across_rotation"] = True
            paper._data["claims"].append(entry)
            existing_text.add(key)
            n += 1
        if n:
            paper.save()
        return n
    except Exception:  # noqa: BLE001
        return 0


def archive_paper(paper_dir: str) -> bool:
    """Move a completed paper aside (paper-per-inquiry) so the next line of inquiry starts
    fresh. Best-effort: True if archived, False if nothing to move or the rename failed
    (e.g. a read-only mount), in which case the paper simply persists in place.

    Ticket 5c: claims are exported to scientific_record.json BEFORE the rename so
    the scientific record survives rotation, then open/resolved claims are
    re-hydrated into the fresh paper/.
    """
    try:
        if not os.path.isdir(paper_dir):
            return False
        # Persist scientific record before the paper directory moves
        try:
            export_scientific_record(paper_dir)
        except Exception:  # noqa: BLE001
            pass
        parent = os.path.dirname(os.path.normpath(paper_dir)) or "."
        archive_root = os.path.join(parent, "paper_archive")
        os.makedirs(archive_root, exist_ok=True)
        dest = os.path.join(archive_root, f"paper_{int(time.time())}")
        os.rename(paper_dir, dest)
        # Seed the fresh paper with canonical data-acquisition experiments
        _seed_new_paper(paper_dir)
        # Re-inject durable claims into the new paper
        try:
            n = hydrate_paper_from_scientific_record(paper_dir)
            if n:
                import logging as _logging
                _logging.getLogger(__name__).info(
                    f"[paper] hydrated {n} claim(s) from scientific_record after rotation"
                )
        except Exception:  # noqa: BLE001
            pass
        return True
    except Exception:  # noqa: BLE001
        return False


__all__ = ["Paper", "kind_to_source", "archive_paper",
           "OPEN_STATUSES", "RESOLVED_STATUSES", "EVIDENCE_KINDS"]
