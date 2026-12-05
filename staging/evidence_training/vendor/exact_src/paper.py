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

import copy
import hashlib
import json
import math
import tempfile
import threading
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
        "experiment": "tool",     # I ran my own code -> tool/self provenance
        "literature": "web",      # external source -> skeptical web prior
        "reasoning": "self",      # my own inference
    }.get((kind or "").lower(), "system")


class PaperStoreUnavailable(ValueError):
    """Existing research material is unavailable; it must not be replaced."""


_PAPER_LOCK = threading.RLock()


def validate_paper_data(data):
    """Validate an existing claim book without normalizing or dropping its data."""
    if not isinstance(data, dict) or not isinstance(data.get("claims"), list):
        raise PaperStoreUnavailable("claim book must contain a claim list")
    for field in ("question", "hypothesis"):
        if field in data and not isinstance(data[field], str):
            raise PaperStoreUnavailable("claim book framing has an invalid shape")
    if not isinstance(data.get("meta", {}), dict):
        raise PaperStoreUnavailable("claim book metadata has an invalid shape")
    sections = data.get("sections", {})
    if not isinstance(sections, dict) or any(not isinstance(value, str) for value in sections.values()):
        raise PaperStoreUnavailable("claim book sections have an invalid shape")
    limitations = data.get("limitations", [])
    if not isinstance(limitations, list) or any(not isinstance(row, dict) for row in limitations):
        raise PaperStoreUnavailable("claim book limitations have an invalid shape")
    for claim in data["claims"]:
        if not isinstance(claim, dict) or not isinstance(claim.get("text"), str):
            raise PaperStoreUnavailable("claim entry has an invalid shape")
        for field in ("id", "status", "section"):
            if field in claim and not isinstance(claim[field], str):
                raise PaperStoreUnavailable("claim identity has an invalid shape")
        for field in ("confidence", "alpha", "beta"):
            value = claim.get(field)
            if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float))
                    or not math.isfinite(value) or value < 0
                    or (field == "confidence" and value > 1)):
                raise PaperStoreUnavailable("claim confidence is invalid")
        evidence = claim.get("evidence", [])
        sources = claim.get("sources", [])
        if not isinstance(evidence, list) or any(not isinstance(row, dict) for row in evidence):
            raise PaperStoreUnavailable("claim evidence has an invalid shape")
        if not isinstance(sources, list) or any(not isinstance(value, str) for value in sources):
            raise PaperStoreUnavailable("claim provenance has an invalid shape")
        if not isinstance(claim.get("meta", {}), dict):
            raise PaperStoreUnavailable("claim metadata has an invalid shape")
    return data


def validate_references_data(data):
    if not isinstance(data, dict) or not isinstance(data.get("references"), list):
        raise PaperStoreUnavailable("reference book must contain a reference list")
    if any(not isinstance(row, dict) or not isinstance(row.get("source"), str)
           for row in data["references"]):
        raise PaperStoreUnavailable("reference entry has an invalid shape")
    return data


def _read_existing(path, validator):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return validator(json.load(handle))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as error:
        raise PaperStoreUnavailable("existing research material unavailable; original retained") from error


def _atomic_write_text(path: str, text: str) -> None:
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".paper-", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        _durable_replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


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
        self._refs_metadata: dict = {}
        self._store_error = None
        for d in (self.dir, self.experiments_dir, self.figures_dir):
            try:
                os.makedirs(d, exist_ok=True)
            except Exception:  # noqa: BLE001
                pass
        self._load()

    # ── persistence ────────────────────────────────────────────────────────────
    def _load(self) -> None:
        try:
            data = _read_existing(self.claims_path, validate_paper_data)
            refs = _read_existing(self.refs_path, validate_references_data)
            if data is not None:
                self._data.update(data)
            if refs is not None:
                self._refs = refs["references"]
                self._refs_metadata = {key: value for key, value in refs.items() if key != "references"}
        except PaperStoreUnavailable as error:
            self._store_error = error

    def save(self) -> bool:
        """Persist validated research material, refusing to replace an unreadable book."""
        with _PAPER_LOCK:
            if self._store_error is not None:
                raise PaperStoreUnavailable("existing research material unavailable; original retained") from self._store_error
            _read_existing(self.claims_path, validate_paper_data)
            _read_existing(self.refs_path, validate_references_data)
            validate_paper_data(self._data)
            refs_data = {**self._refs_metadata, "references": self._refs}
            validate_references_data(refs_data)
            self._data.setdefault("meta", {})["updated"] = time.time()
            try:
                claims_text = json.dumps(self._data, indent=2, allow_nan=False)
                refs_text = json.dumps(refs_data, indent=2, allow_nan=False)
                markdown = self.render_markdown()
                _atomic_write_text(self.claims_path, claims_text)
                _atomic_write_text(self.refs_path, refs_text)
                _atomic_write_text(self.md_path, markdown)
            except (OSError, ValueError, TypeError) as error:
                raise PaperStoreUnavailable("research save failed; completion unavailable") from error
            return True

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
        | experiment`) because I could not reliably recall the auto-assigned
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
        """Resolve exact identity or an unambiguous evidence-to-claim text match.

        An unknown identifier alone does not authorize attribution to the newest
        or sole open claim. Ambiguous or unrelated evidence remains unbound.
        """
        c = self.get_claim(cid)
        if c is not None:
            return c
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
        best, best_score, tied = None, 0.0, False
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
                tied = False
            elif score == best_score and score > 0:
                tied = True
        if best is not None and best_score >= 0.08 and not tied:
            return best
        return None

    def attach_evidence(self, cid: str, kind: str, ref: str,
                        result: Optional[str] = None, trust: float = 0.8,
                        supports: bool = True, provenance: Optional[dict] = None,
                        moment_id: Optional[str] = None) -> bool:
        c = self.get_claim(cid)
        if c is None:
            return False
        provenance = copy.deepcopy(provenance)
        if kind == "experiment":
            from experiment_receipts import match_claim_measurements, ReceiptError
            if provenance and provenance.get("verification") == "execution_receipt":
                receipt = provenance.get("execution_receipt")
                measured = match_claim_measurements(receipt, c["id"], c["text"], result or "")
                expected = {"run_id": receipt["run_id"],
                            "source_sha256": receipt["source"]["sha256"],
                            "receipt_sha256": receipt["receipt_sha256"], "measurements": measured}
                if any(provenance.get(key) != value for key, value in expected.items()):
                    raise ReceiptError("evidence provenance differs from its source-bound receipt")
            else:
                provenance = {"verification": "legacy_unverified"}
        weight = float(trust)
        if not math.isfinite(weight):
            raise ValueError("evidence trust must be finite")
        weight = _STRENGTH.get(kind, 1.0) * max(0.0, min(1.0, weight))
        if kind == "experiment" and provenance["verification"] != "execution_receipt":
            weight = 0.0
        row = {"kind": kind, "ref": ref, "result": result, "supports": bool(supports),
               "weight": weight, "source": kind_to_source(kind), "ts": time.time()}
        if provenance is not None:
            row["provenance"] = provenance
        if moment_id:
            # ASTRA_TIMELINE_EVIDENCE: the timeline moment holding the numbers.
            row["moment_id"] = str(moment_id)[:64]
        if any(old.get("kind") == kind and old.get("ref") == ref
               and old.get("result") == result and old.get("provenance") == provenance
               for old in c["evidence"]):
            return True
        c["evidence"].append(row)
        src = kind_to_source(kind)
        if src not in c["sources"]:
            c["sources"].append(src)
        self._recalibrate_evidence(c)
        return True

    def _recalibrate_evidence(self, claim):
        """Legacy observations are retained but cannot impersonate measured support."""
        from experiment_receipts import match_claim_measurements, ReceiptError
        alpha, beta, count = 0.5, 1.0, 0
        used_runs = set()
        for row in claim.get("evidence", []):
            kind = row.get("kind")
            if kind == "experiment":
                provenance = row.get("provenance") or {}
                if provenance.get("verification") != "execution_receipt":
                    continue
                try:
                    receipt = provenance.get("execution_receipt")
                    measured = match_claim_measurements(receipt, claim["id"], claim["text"], row.get("result") or "")
                    expected = {"run_id": receipt["run_id"],
                                "source_sha256": receipt["source"]["sha256"],
                                "receipt_sha256": receipt["receipt_sha256"], "measurements": measured}
                    if (any(provenance.get(key) != value for key, value in expected.items())
                            or receipt["run_id"] in used_runs):
                        continue
                    used_runs.add(receipt["run_id"])
                except (ReceiptError, KeyError, TypeError):
                    continue
            elif kind not in ("reasoning", "literature"):
                continue
            weight = row.get("weight", _STRENGTH.get(kind, 0.0) * 0.8)
            if isinstance(weight, bool) or not isinstance(weight, (int, float)) or not math.isfinite(weight):
                continue
            weight = max(0.0, min(_STRENGTH.get(kind, 0.0), weight))
            if weight == 0:
                continue
            count += 1
            if row.get("supports", True):
                alpha += weight
            else:
                beta += weight
        claim["alpha"], claim["beta"] = alpha, beta
        claim["confidence"] = round(alpha / (alpha + beta), 4)
        return count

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
        if not self._recalibrate_evidence(c):
            c["status"] = "uncertain"
            return c["status"]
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
        ev = "; ".join(f"{e.get('kind')}:{e.get('ref')}"
                       + (f" ({(e.get('provenance') or {}).get('verification', 'legacy_unverified')})"
                          if e.get('kind') == 'experiment' else "")
                       for e in c.get("evidence", [])) or "none"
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


def _claim_origin(claim):
    origin = claim.get("meta", {}).get("scientific_origin")
    return origin if isinstance(origin, dict) else None


def _claim_version(claim):
    data = copy.deepcopy(claim)
    data.pop("id", None)
    data.pop("ts", None)
    meta = data.get("meta", {})
    for key in ("scientific_origin", "scientific_history", "carried_across_rotation"):
        meta.pop(key, None)
    return json.dumps(data, sort_keys=True, allow_nan=False)


def export_scientific_record(paper_dir: str) -> bool:
    """Preserve historical claims; merge only full text with the same known origin."""
    with _PAPER_LOCK:
        data = _read_existing(os.path.join(paper_dir, "claims.json"), validate_paper_data)
        if data is None or not data["claims"]:
            return False
        path = scientific_record_path(paper_dir)
        existing = _read_existing(path, validate_paper_data)
        if existing is None:
            existing = {"claims": [], "meta": {}}
        records = existing["claims"]
        for incoming in data["claims"]:
            claim = copy.deepcopy(incoming)
            origin = _claim_origin(claim) or {"paper": os.path.abspath(paper_dir), "claim_id": claim.get("id", "")}
            claim.setdefault("meta", {})["scientific_origin"] = origin
            text = _normalise_claim_text(claim["text"])
            matches = [row for row in records if _claim_origin(row) == origin
                       and _normalise_claim_text(row["text"]) == text]
            if len(matches) == 1:
                old = matches[0]
                if _claim_version(old) == _claim_version(claim):
                    continue
                history = copy.deepcopy(old.get("meta", {}).get("scientific_history", []))
                previous = copy.deepcopy(old)
                previous.get("meta", {}).pop("scientific_history", None)
                if previous not in history:
                    history.append(previous)
                evidence = copy.deepcopy(old.get("evidence", []))
                for row in claim.get("evidence", []):
                    if row not in evidence:
                        evidence.append(row)
                sources = list(dict.fromkeys(old.get("sources", []) + claim.get("sources", [])))
                claim["id"] = old.get("id", claim.get("id", ""))
                claim["evidence"], claim["sources"] = evidence, sources
                claim["meta"]["scientific_history"] = history
                records[records.index(old)] = claim
                continue
            used = {row.get("id") for row in records}
            cid = claim.get("id")
            if not cid or cid in used:
                digest = hashlib.sha256(json.dumps(origin, sort_keys=True).encode()).hexdigest()[:12]
                base = f"{cid or 'L'}@{digest}"
                cid = base
                number = 2
                while cid in used:
                    cid = f"{base}-{number}"
                    number += 1
                claim["id"] = cid
            records.append(claim)
        existing.setdefault("meta", {}).update(updated=time.time(), source_paper=paper_dir)
        validate_paper_data(existing)
        _atomic_write_text(path, json.dumps(existing, indent=2, allow_nan=False))
        return True


def scientific_references_path(paper_dir: str) -> str:
    """Durable reference list next to paper/; survives paper_archive renames."""
    parent = os.path.dirname(os.path.normpath(paper_dir)) or "."
    return os.path.join(parent, "scientific_references.json")


def refs_persist_on() -> bool:
    """ASTRA_REFS_PERSIST (default 1; 0 = references stay with the archived
    paper, as before). Live 2026-10-15: AUTO_CITE added 9 references 03:22-
    04:11 (8 now in paper_archive/paper_1792032448, 1 in paper_1792034535);
    archive_paper exported only claims, so each rotation left references.json
    empty again."""
    return os.environ.get("ASTRA_REFS_PERSIST", "1") != "0"


def export_references(paper_dir: str) -> int:
    """Merge this paper's references into the durable list (by source).
    Returns how many were newly kept. Unreadable files raise, so a rotation
    never replaces references it could not preserve."""
    with _PAPER_LOCK:
        refs = _read_existing(os.path.join(paper_dir, "references.json"), validate_references_data)
        if refs is None or not refs["references"]:
            return 0
        path = scientific_references_path(paper_dir)
        durable = _read_existing(path, validate_references_data)
        if durable is None:
            durable = {"references": []}
        known = {row["source"] for row in durable["references"]}
        added = 0
        for row in refs["references"]:
            if row["source"] in known:
                continue
            durable["references"].append(copy.deepcopy(row))
            known.add(row["source"])
            added += 1
        if added:
            durable["updated"] = time.time()
            validate_references_data(durable)
            _atomic_write_text(path, json.dumps(durable, indent=2, allow_nan=False))
        return added


def hydrate_references(paper_dir: str) -> int:
    """Put every durable reference the paper lacks back into it (rows kept as
    they were written, original timestamps included). Returns the count."""
    durable = _read_existing(scientific_references_path(paper_dir), validate_references_data)
    if not durable or not durable["references"]:
        return 0
    paper = Paper(paper_dir)
    have = {row.get("source") for row in paper._refs}
    added = 0
    for row in durable["references"]:
        if row["source"] in have:
            continue
        paper._refs.append(copy.deepcopy(row))
        have.add(row["source"])
        added += 1
    if added:
        paper.save()
    return added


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
            _normalise_claim_text(c.get("text"))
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
            key = _normalise_claim_text(text)
            if key in existing_text:
                continue
            # Re-add with stable id if free, else new id
            cid = str(c.get("id") or "")
            existing_ids = {str(x.get("id")) for x in paper._data["claims"]}
            if not cid or cid in existing_ids:
                cid = paper._next_id()
            entry = copy.deepcopy(c)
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
        # Refuse rotation when the durable record cannot preserve this paper.
        _read_existing(os.path.join(paper_dir, "references.json"), validate_references_data)
        export_scientific_record(paper_dir)
        if refs_persist_on():
            export_references(paper_dir)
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
        if refs_persist_on():
            import logging as _logging_r
            try:
                n_refs = hydrate_references(paper_dir)
                if n_refs:
                    _logging_r.getLogger(__name__).info(
                        f"[paper] carried {n_refs} reference(s) into the new paper after rotation"
                    )
            except Exception as error:  # noqa: BLE001
                _logging_r.getLogger(__name__).warning(
                    f"[paper] references not carried after rotation (they stay in "
                    f"{scientific_references_path(paper_dir)}): {error}"
                )
        return True
    except Exception:  # noqa: BLE001
        return False


__all__ = ["Paper", "kind_to_source", "archive_paper",
           "OPEN_STATUSES", "RESOLVED_STATUSES", "EVIDENCE_KINDS", "PaperStoreUnavailable", "validate_paper_data",
           "validate_references_data"]
