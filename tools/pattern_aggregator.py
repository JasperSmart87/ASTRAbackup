#!/usr/bin/env python3
"""
pattern_aggregator.py -- Cross-project recurring error & theme analyser.

Mines three sources for patterns that have crystallised into repetition:
  1. cognitive_journal.txt  -- raw cycle log; extracts Python exception classes.
  2. lessons_learned.txt    -- enshrined lessons; counts keyword frequencies.
  3. tools/self_mod_history.json -- past self-modifications and their outcomes.

Can be run as a standalone tool (EXECUTE_TOOL or direct python3 call) to
produce a human-readable report, or imported and called programmatically via
aggregate() which returns a structured dict.

Usage:
  python3 tools/pattern_aggregator.py              # plain text report
  python3 tools/pattern_aggregator.py --json       # JSON output
  python3 tools/pattern_aggregator.py --top 5      # show top-N per category
  python3 tools/pattern_aggregator.py --emit-queue # B1: append SI queue items
  python3 tools/pattern_aggregator.py --propose    # B1: print proposals only

Must be run from the project root.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import time
import sys
import tempfile
import threading
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# paths (all relative to project root)
PROJECT       = Path(__file__).parent.parent


# --- saying a thing once ---------------------------------------------------
#
# `evidence source ABSENT` is a true and load-bearing warning: the guard refuses
# to elevate anything without live journal evidence, and this is how it says so
# rather than failing silently. But it is emitted from a function the cycle
# calls constantly, and measured live on 2026-08-06 it printed hundreds of times
# in under two minutes -- straight through a model-loading progress bar, burying
# the interoception write failures happening underneath it.
#
# A warning nobody can read is the same as no warning. Say it, then say it again
# only occasionally, so a source that appears or disappears later still shows up.
_SAID: Dict[str, float] = {}


def _say_again_after_s() -> float:
    """Read from CONFIG lazily -- this runs above _cfg_path's definition."""
    try:
        if str(PROJECT) not in sys.path:
            sys.path.insert(0, str(PROJECT))
        from config import CONFIG  # noqa: PLC0415
        val = getattr(getattr(CONFIG, "project", None),
                      "aggregator_repeat_warn_s", None)
        if val is not None:
            return float(val)
    except Exception as _e:  # noqa: BLE001
        print(f"[pattern_aggregator.py] CONFIG unavailable for "
              f"aggregator_repeat_warn_s: {_e}", flush=True)
    return 900.0


def _warn_once(msg: str) -> None:
    now = time.time()
    last = _SAID.get(msg)
    if last is not None and now - last < _say_again_after_s():
        return
    _SAID[msg] = now
    print(msg, flush=True)


def _cfg_path(attr: str, default: str) -> Path:
    """Resolve a project path from CONFIG, falling back to the literal default.

    These paths were hardcoded here and silently diverged from the rest of the
    system: this module looked for introspection_log.jsonl under
    astra_workspace/ while loom.py reads it from the project root, which is
    where it is actually written. The aggregator lost that disagreement without
    a word and mined nothing at all. Reading CONFIG stops the two drifting.
    """
    try:
        # Run as `python tools/pattern_aggregator.py` and sys.path[0] is
        # tools/, not the project root, so config is not importable without
        # this. Without it every path silently fell back to the literal
        # default -- which is the class of bug this function exists to end.
        if str(PROJECT) not in sys.path:
            sys.path.insert(0, str(PROJECT))
        from config import CONFIG  # noqa: PLC0415
        val = getattr(getattr(CONFIG, "project", None), attr, None)
        if val:
            return Path(val)
    except Exception as _e:  # noqa: BLE001
        print(f"[pattern_aggregator.py] CONFIG unavailable, default for "
              f"{attr}: {_e}", flush=True)
    return PROJECT / default


_WORKSPACE    = _cfg_path("workspace", "astra_workspace")
JOURNAL_PATH  = _WORKSPACE / "cognitive_journal.txt"
LESSONS_PATH  = _cfg_path("lessons_path", "lessons_learned.txt")
HISTORY_PATH  = PROJECT / "tools" / "self_mod_history.json"
# Where overnight and live runs actually leave tracebacks. These files exist
# and hold the very failures this pipeline is meant to learn from, and nothing
# read them: the two configured sources were a file that is never written and a
# path that does not resolve, so propose() was starved and never fired once.
RUN_LOG_GLOB  = "runs/*.log"
RUN_LOG_LIMIT = 12
RUN_LOG_TAIL_BYTES = 2_000_000
_TB_MARK = "Traceback (most recent call last):"

# regexes
_EXC_RE   = re.compile(r"\b([A-Z][a-zA-Z]+(?:Error|Exception))\b")
_TOKEN_RE = re.compile(r"[a-z]{4,}")
_STOP = {
    # articles / conjunctions / prepositions
    "the", "and", "for", "that", "this", "with", "from", "have", "been",
    "were", "they", "will", "your", "into", "when", "then", "than",
    "does", "just", "each", "also", "after", "every", "there",
    "these", "those", "which", "while", "where", "their", "what",
    "before", "instead", "about", "still", "again", "other", "another",
    "both", "even", "over", "under", "very", "much", "many", "some",
    "more", "most", "only", "such", "same", "like", "without", "between",
    # modals / auxiliary
    "should", "would", "could", "must", "always", "never",
    # generic action verbs
    "make", "made", "used", "using", "being", "done", "doing",
    "take", "took", "give", "call", "calls", "need", "needs", "want",
    "attempting", "attempt", "ensure", "check", "keep", "kept",
    "avoid", "fails", "failed", "work", "works", "write", "written",
    "read", "reads", "reading", "running", "runs", "outputs",
    # generic domain words too broad to signal a bug
    "astra", "file", "code", "python", "script", "function", "return",
    "value", "result", "error", "output", "input", "print", "data",
    "test", "tests", "true", "false", "none", "list", "dict", "type",
    # procedural lesson-writing words (these flood the theme counter without
    # carrying any specific bug-class signal)
    "immediately", "halt", "prioritize", "isolate", "rewrite",
    "implement", "validate", "access", "attempt", "persistent",
    "applying", "apply", "debugging", "experiment", "experiments",
    "traceback", "patch", "patches", "identify", "simply",
    "instead", "rather", "directly", "correctly", "properly",
    "specific", "general", "current", "entire", "further",
    "critical", "important", "ensure", "prevent", "causing",
    "abandon", "pivot", "immediately", "stop", "first",
    "single", "exact", "full", "large", "small", "simple",
    "complex", "multiple", "different", "wrong", "right",
    "analysis", "issue", "issues", "problem", "problems",
    "section", "sections", "step", "steps", "phase", "cycle",
    "loop", "block", "blocks", "path", "paths", "line", "lines",
    "existing", "original", "previous", "known", "unknown",
    "generate", "generated", "execution", "actually", "also",
    "otherwise", "therefore", "however", "although", "because",
    "since", "unless", "until", "whether", "where", "upon",
    # positional / relational words — zero bug-class signal
    "across", "within", "between", "against", "along", "around",
    # overly generic nouns
    "variable", "variables", "argument", "arguments", "parameter",
    "column", "columns", "index", "indices", "length", "count",
    "string", "number", "array", "sequence", "tuple", "object",
    "instance", "class", "method", "attribute", "property",
    # generic cognitive verbs
    "verify", "confirm", "review", "inspect", "examine", "check",
    # domain / outcome nouns too coarse to signal a specific bug
    "domains", "domain", "errors", "failure", "failures",
    "execution", "operations", "operational", "system", "systems",
}

# Regex to mine exception class names from lesson text (backtick-quoted or raw)
_LESSON_EXC_RE = re.compile(
    r"`([A-Z][a-zA-Z]*(?:Error|Exception|Warning))`"
    r"|\b([A-Z][a-zA-Z]*(?:Error|Exception))\b"
)

_WHITELIST_TARGETS = [
    "astra_v4/arbiter.py",
    "continuity.py",
    "dream_exec.py",
    "honesty.py",
    "affect.py",
]


# source miners

def _run_log_paths(limit: int = RUN_LOG_LIMIT) -> List[Path]:
    """Run logs that actually CONTAIN a traceback, newest first.

    Selecting purely by mtime does not work here: of 80 run logs the twelve
    newest hold no traceback at all (boot, gate and watch logs), while the
    eight that do are older overnight runs. A recency window would have
    reported "no evidence" with the evidence sitting right there on disk â€”
    the same mistake, one level up. Select on the evidence, not the timestamp.
    """
    try:
        logs = sorted(
            PROJECT.glob(RUN_LOG_GLOB),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
    except OSError as _e:
        print(f"[pattern_aggregator.py] run-log glob failed: {_e}", flush=True)
        return []

    hits: List[Path] = []
    for path in logs:
        if len(hits) >= limit:
            break
        try:
            # Bounded read: a run log can be large and only the tail is fresh.
            size = path.stat().st_size
            with open(path, "r", encoding="utf-8", errors="replace") as fh:
                if size > RUN_LOG_TAIL_BYTES:
                    fh.seek(size - RUN_LOG_TAIL_BYTES)
                text = fh.read()
        except OSError as _e:
            print(f"[pattern_aggregator.py] unreadable {path}: {_e}", flush=True)
            continue
        if _TB_MARK in text or _EXC_RE.search(text):
            hits.append(path)
    return hits


def evidence_health() -> Dict[str, Dict[str, Any]]:
    """Per-source: does it exist, how big is it, when was it last written.

    Staleness matters as much as absence. A journal that stopped being written
    three weeks ago reports "present" and yields nothing new, which reads as
    calm right up until you look at the timestamp.
    """
    out: Dict[str, Dict[str, Any]] = {}

    def _stat(name: str, path: Path) -> None:
        try:
            st = path.stat()
            out[name] = {"path": str(path), "present": True,
                         "bytes": st.st_size, "mtime": st.st_mtime,
                         "readable": False}
            try:
                with path.open('rb'):
                    out[name]["readable"] = True
            except OSError:
                pass
        except OSError:
            out[name] = {"path": str(path), "present": False,
                         "bytes": 0, "mtime": None, "readable": False}

    _stat("journal", JOURNAL_PATH)
    _stat("introspection", INTROSPECTION_PATH)
    logs = _run_log_paths()
    out["run_logs"] = {
        "path": str(PROJECT / RUN_LOG_GLOB),
        "present": bool(logs),
        "readable": bool(logs),
        "bytes": sum((p.stat().st_size for p in logs if p.exists()), 0),
        "mtime": max((p.stat().st_mtime for p in logs if p.exists()),
                     default=None),
        "count": len(logs),
    }
    return out


def missing_sources() -> List[str]:
    """Evidence sources that are configured but absent.

    A recovery pipeline MUST distinguish "no failures happened" from "I cannot
    see failures". Reporting an absent file as an empty result collapses those
    two into the same answer, which is how this one spent weeks announcing
    "(none found / journal empty)" while the failures piled up in runs/*.log.
    """
    missing = []
    if not JOURNAL_PATH.exists():
        missing.append(f"journal: {JOURNAL_PATH}")
    if not INTROSPECTION_PATH.exists():
        missing.append(f"introspection: {INTROSPECTION_PATH}")
    if not _run_log_paths():
        missing.append(f"run logs: {PROJECT / RUN_LOG_GLOB}")
    return missing


def _mine_journal(top_n: int = 10) -> List[Tuple[str, int]]:
    """Return top-N (exception_class, count) pairs from live runtime evidence.

    Reads the cognitive journal AND the run logs. The journal alone is written
    only by the DEEP REFLECTION verb, so it holds prose and no exceptions; the
    tracebacks are in runs/*.log. Mining only the journal meant every live
    signal read zero, which in turn meant continuity._si_from_patterns â€” whose
    guard correctly refuses to elevate anything without live journal evidence â€”
    could never elevate anything at all.
    """
    counts: Counter = Counter()
    for path in [JOURNAL_PATH, *_run_log_paths()]:
        if not path.exists():
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError as _e:
            print(f"[pattern_aggregator.py] unreadable {path}: {_e}", flush=True)
            continue
        counts.update(_EXC_RE.findall(text))
    for src in missing_sources():
        _warn_once(f"[pattern_aggregator.py] evidence source ABSENT -- {src}")
    return counts.most_common(top_n)


def _mine_lessons(top_n: int = 10, threshold: int = 4) -> List[Tuple[str, int]]:
    """Return top-N (theme_word, count) pairs from lessons_learned.txt.

    Only words appearing in >= threshold distinct lessons are returned.
    Uses an extended stopword list to filter procedural words that appear
    across all lessons without carrying bug-class signal.
    """
    if not LESSONS_PATH.exists():
        return []
    try:
        lines = [l.strip() for l in LESSONS_PATH.read_text(
            encoding="utf-8", errors="replace").splitlines() if l.strip()]
    except OSError:
        return []
    word_counts: Counter = Counter()
    for lesson in lines:
        for word in set(_TOKEN_RE.findall(lesson.lower())):
            if word not in _STOP and len(word) >= 5:
                word_counts[word] += 1
    return [(w, c) for w, c in word_counts.most_common(top_n * 2)
            if c >= threshold][:top_n]


def _mine_lesson_exceptions(top_n: int = 10) -> List[Tuple[str, int]]:
    """Mine exception class names from lessons_learned.txt.

    Lessons often reference specific exception types (KeyError, TypeError, etc.)
    in backtick-quoted form or raw. These are HIGH-SIGNAL indicators of recurring
    code-level bugs, distinct from the broader theme-word frequency scan.
    """
    if not LESSONS_PATH.exists():
        return []
    try:
        text = LESSONS_PATH.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    counts: Counter = Counter()
    for m in _LESSON_EXC_RE.finditer(text):
        cls = m.group(1) or m.group(2)
        if cls:
            counts[cls] += 1
    return counts.most_common(top_n)


def _mine_history() -> List[Dict[str, Any]]:
    """Return all self-modification history records (newest last)."""
    if not HISTORY_PATH.exists():
        return []
    try:
        data = json.loads(HISTORY_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, json.JSONDecodeError):
        return []


# suggestion engine

_LOCATED_BY_EXC: Optional[Dict[str, str]] = None


def _located_target_for(exc: str) -> str:
    """The file a traceback actually blames for this exception class, or "".

    `_suggest_target` below is keyword-matching, and it is handed an exception
    CLASS NAME ("ValueError"), which matches none of its keywords â€” so every
    exception signal fell through to the placeholder. continuity.py then
    rewrites an unusable target to dream_exec.py, meaning ValueError x45 was
    attributed to dream_exec.py while the locator put the real failures in
    astra_tools/fractals.py and local_architect.py. Harmless while the pipeline
    was starved and never fired; actively misleading now that it does. Ask the
    traceback where the failure is instead of guessing from a keyword.
    """
    global _LOCATED_BY_EXC
    if _LOCATED_BY_EXC is None:
        _LOCATED_BY_EXC = {}
        try:
            for blob in _journal_blobs():
                m = _EXC_RE.search(blob)
                if not m:
                    continue
                loc = _locate_one(blob)
                tgt = str((loc or {}).get("target_file") or "").replace("\\", "/")
                if tgt:
                    _LOCATED_BY_EXC.setdefault(m.group(1), tgt)
        except Exception as _e:  # noqa: BLE001
            print(f"[pattern_aggregator.py] locate-by-exception failed: {_e}",
                  flush=True)
    return _LOCATED_BY_EXC.get(exc, "")


def _locate_one(blob: str):
    """failure_locator.locate_from_text with the same import dance as propose()."""
    try:
        from failure_locator import locate_from_text
    except ImportError:
        import sys as _sys
        _tools = str(Path(__file__).resolve().parent)
        if _tools not in _sys.path:
            _sys.path.insert(0, _tools)
        from failure_locator import locate_from_text
    return locate_from_text(blob, root=PROJECT)


def _suggest_target(theme: str) -> str:
    """Heuristically map a theme keyword to the most likely whitelist target."""
    theme = theme.lower()
    if any(k in theme for k in ("arbiter", "claim", "obligation", "continuity")):
        return "astra_v4/arbiter.py"
    if any(k in theme for k in ("repair", "ledger", "mode", "derive")):
        return "continuity.py"
    if any(k in theme for k in ("exec", "patch", "enshrine", "whitelist")):
        return "dream_exec.py"
    if any(k in theme for k in ("honesty", "verify", "assertion")):
        return "honesty.py"
    if any(k in theme for k in ("affect", "mood", "temperature", "emotion")):
        return "affect.py"
    return "<whitelisted_file>"


# public API

def aggregate(top_n: int = 5) -> Dict[str, Any]:
    """Return structured aggregation results.

    Keys:
      journal_exceptions   -- [(exc_class, count), ...]  from cognitive journal
      lesson_exceptions    -- [(exc_class, count), ...]  from lessons_learned.txt
      lesson_themes        -- [(theme_word, count), ...]  filtered theme words
      self_mod_history     -- [record, ...]               from history file
      self_improve_signals -- [str, ...]                  actionable SELF_IMPROVE hints
    """
    try:
        top_n = int(top_n)
    except (TypeError, ValueError):
        top_n = 10
    if top_n < 1:
        top_n = 10
    exc_counts     = _mine_journal(top_n)
    lesson_excs    = _mine_lesson_exceptions(top_n)
    theme_counts   = _mine_lessons(top_n)
    history        = _mine_history()

    signals: List[str] = []

    # --- Exception signals (highest quality: named types, specific and actionable) ---
    # Merge journal + lesson exception counts, journal counts weighted 2x
    merged_exc: Counter = Counter()
    for exc, cnt in exc_counts:
        try:
            merged_exc[exc] += int(cnt) * 2
        except (TypeError, ValueError):
            continue     # journal = live runtime errors, higher weight
    for exc, cnt in lesson_excs:
        try:
            merged_exc[exc] += int(cnt)
        except (TypeError, ValueError):
            continue         # lessons = enshrined knowledge about past errors

    for exc, score in merged_exc.most_common(top_n):
        if score >= 3:
            # Located file first, keyword guess only as a fallback.
            target = _located_target_for(exc) or _suggest_target(exc)
            signals.append(
                "{exc} is a recurring exception (combined signal score={score}). "
                "Suggested: SELF_IMPROVE: {target} | add defensive guard for {exc}".format(
                    exc=exc, score=score, target=target)
            )

    # --- Theme signals: only emit if NOT already covered by an exception signal ---
    covered_themes = {e.lower() for e, _ in merged_exc.most_common(top_n)}
    for theme, cnt in theme_counts:
        if theme.lower() in covered_themes:
            continue
        if cnt >= 5:
            target = _suggest_target(theme)
            signals.append(
                "structural theme '{theme}' appears in {cnt} distinct lessons. "
                "Suggested: SELF_IMPROVE: {target} | address pattern '{theme}'".format(
                    theme=theme, cnt=cnt, target=target)
            )

    # --- Regression signal ---
    regressions = [r for r in history if r.get("delta", 0) < -0.001]
    if regressions:
        last = regressions[-1]
        signals.append(
            "Last regression: '{desc}' delta={d:+.4f} at {ts}. "
            "Consider revisiting that change.".format(
                desc=last.get("description", "?")[:60],
                d=last.get("delta", 0),
                ts=last.get("timestamp", "?"))
        )

    _health = evidence_health()
    return {
        "journal_exceptions":    exc_counts,
        "lesson_exceptions":     lesson_excs,
        "lesson_themes":         theme_counts,
        "self_mod_history":      history[-5:],
        "self_improve_signals":  signals,
        # Sensor health carried alongside the readings.
        #
        # Without this a caller cannot tell "no failures are recurring" from
        # "I have no way to observe failures", and those demand opposite
        # responses: the first means carry on, the second means stop and fix
        # your instruments. Reported as data so she can act on it herself
        # rather than needing a human to spot the difference.
        "evidence_sources":      _health,
        "blind":                 not any(
            s.get("readable") for s in _health.values()
        ),
    }


# Gradient B1 — detect → decide: concrete queue items, not prose
QUEUE_PATH = PROJECT / "tools" / "self_improve_queue.json"
_QUEUE_LOCK = threading.RLock()


class QueueUnavailable(RuntimeError):
    """Existing SI queue could not be read or safely persisted."""
# Project ROOT, matching loom.py, which is where omega_bridge actually writes
# it. This used to read astra_workspace/ and therefore never resolved.
INTROSPECTION_PATH = PROJECT / "introspection_log.jsonl"

# Files that must never be proposed as SI targets (A1 deny core + meta tools).
_PROPOSE_DENY = frozenset({
    "tools/self_eval.py",
    "tools/self_checkpoint.py",
    "tools/self_eval_baseline.json",
    "tools/self_eval_astra_ext.json",
    "tools/capability_bench.py",
    "tools/capability_bench.json",
    "tools/pattern_aggregator.py",
    "tools/failure_locator.py",
    "tools/edit_ledger.py",
    "tools/kill_switch.py",
})


def _load_queue() -> List[Dict[str, Any]]:
    with _QUEUE_LOCK:
        try:
            data = json.loads(QUEUE_PATH.read_text(encoding="utf-8-sig"))
        except FileNotFoundError:
            return []
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise QueueUnavailable(f"SI queue unavailable: {type(exc).__name__}") from exc
        if not isinstance(data, list) or any(not isinstance(row, dict) for row in data):
            raise QueueUnavailable("SI queue unavailable: expected list of task objects")
        return data


def _save_queue(tasks: List[Dict[str, Any]]) -> None:
    with _QUEUE_LOCK:
        temporary = None
        try:
            QUEUE_PATH.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=QUEUE_PATH.parent,
                                             prefix='.si-queue-', delete=False) as stream:
                temporary = Path(stream.name)
                stream.write(json.dumps(tasks, indent=2, ensure_ascii=False) + '\n')
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, QUEUE_PATH)
        except (OSError, TypeError, ValueError) as exc:
            raise QueueUnavailable(f"SI queue save unavailable: {type(exc).__name__}") from exc
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)


def _queue_open_keys(tasks: List[Dict[str, Any]]) -> set:
    keys = set()
    for t in tasks:
        if not isinstance(t, dict):
            continue
        if t.get("done") or str(t.get("status") or "").lower() == "done":
            continue
        tgt = str(t.get("target_file") or "").replace("\\", "/")
        old = str(t.get("old_text") or "")
        if tgt and old:
            keys.add((tgt, old))
    return keys


def _split_traceback_blobs(text: str) -> List[str]:
    """Split a journal / log into traceback-ish blobs."""
    if not text:
        return []
    # Prefer Traceback headers; also keep exception-dense paragraphs
    parts = re.split(r"(?=Traceback \(most recent call last\):)", text)
    blobs = [p.strip() for p in parts if p.strip() and (
        "Traceback" in p or "Error" in p or "Exception" in p
    )]
    if blobs:
        return blobs
    # Fallback: whole text as one blob if it has File "..." frames
    if 'File "' in text and ".py" in text:
        return [text]
    return []


def _journal_blobs() -> List[str]:
    blobs: List[str] = []
    # Run logs first: they are the only source that currently contains real
    # tracebacks, and propose() cannot build a concrete SI task without one.
    for _log in _run_log_paths():
        try:
            blobs.extend(_split_traceback_blobs(
                _log.read_text(encoding="utf-8", errors="replace")
            ))
        except OSError as _e:
            print(f"[pattern_aggregator.py] unreadable {_log}: {_e}", flush=True)
    if JOURNAL_PATH.exists():
        try:
            blobs.extend(_split_traceback_blobs(
                JOURNAL_PATH.read_text(encoding="utf-8", errors="replace")
            ))
        except OSError as _e:
            print(f"[pattern_aggregator.py] suppressed: {_e}", flush=True)
    if INTROSPECTION_PATH.exists():
        try:
            for line in INTROSPECTION_PATH.read_text(
                encoding="utf-8", errors="replace"
            ).splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                    for k in ("stderr", "traceback", "error", "detail", "text"):
                        v = rec.get(k) if isinstance(rec, dict) else None
                        if isinstance(v, str) and v.strip():
                            blobs.extend(_split_traceback_blobs(v))
                except json.JSONDecodeError:
                    blobs.extend(_split_traceback_blobs(line))
        except OSError as _e:
            print(f"[pattern_aggregator.py] suppressed: {_e}", flush=True)
    return blobs


def _verify_old_text_once(target_file: str, old_text: str) -> bool:
    """True only when old_text is present exactly once on disk (overlapping)."""
    if not target_file or not old_text:
        return False
    path = PROJECT / target_file.replace("\\", "/")
    if not path.is_file():
        return False
    try:
        body = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    # Overlapping count — str.count is non-overlapping and lies on repeats
    n = 0
    start = 0
    while True:
        idx = body.find(old_text, start)
        if idx < 0:
            break
        n += 1
        start = idx + 1
        if n > 1:
            return False
    return n == 1


def propose(top_n: int = 3) -> List[Dict[str, Any]]:
    """Gradient B1: build concrete SI queue proposals from real failure evidence.

    Each proposal carries id/title/target_file/old_text/instruction/evidence/
    author=astra/status=pending.  Refuses anything whose old_text is missing
    or not unique on disk.
    """
    try:
        from failure_locator import locate_from_text, locate_many
    except ImportError:
        # same-dir import when run as script
        import sys as _sys
        _tools = str(Path(__file__).resolve().parent)
        if _tools not in _sys.path:
            _sys.path.insert(0, _tools)
        from failure_locator import locate_from_text, locate_many

    # Count exception classes in journal for evidence strength
    exc_counts = dict(_mine_journal(top_n=20))
    blobs = _journal_blobs()
    located = locate_many(blobs, root=PROJECT, limit=max(top_n * 3, 6))

    # Also try whole-journal locate if split missed multi-frame clusters
    if JOURNAL_PATH.exists() and len(located) < top_n:
        try:
            whole = JOURNAL_PATH.read_text(encoding="utf-8", errors="replace")
            for blob in _split_traceback_blobs(whole):
                loc = locate_from_text(blob, root=PROJECT)
                if loc:
                    key = (loc["target_file"], loc["old_text"])
                    if not any(
                        (x["target_file"], x["old_text"]) == key for x in located
                    ):
                        located.append(loc)
        except OSError as _e:
            print(f"[pattern_aggregator.py] suppressed: {_e}", flush=True)

    existing = _queue_open_keys(_load_queue())
    proposals: List[Dict[str, Any]] = []
    import hashlib
    import time as _time

    for loc in located:
        if len(proposals) >= top_n:
            break
        tgt = str(loc.get("target_file") or "").replace("\\", "/")
        old = str(loc.get("old_text") or "")
        if tgt in _PROPOSE_DENY or tgt.split("/")[-1] in {
            p.split("/")[-1] for p in _PROPOSE_DENY
        }:
            continue
        if not _verify_old_text_once(tgt, old):
            continue
        if (tgt, old) in existing:
            continue
        # Prefer recurring exceptions (score >= 3 live journal hits) but
        # still accept a single hard traceback with a unique window.
        exc = str(loc.get("exc_class") or "RuntimeError")
        live_n = int(exc_counts.get(exc, 0))
        evidence = list(loc.get("evidence") or [])
        if live_n:
            evidence.insert(0, f"journal {exc} count={live_n}")
        if live_n < 3 and live_n > 0:
            # still ok — unique locate from real traceback
            pass
        h = hashlib.sha256(
            (tgt + "\0" + old).encode("utf-8", errors="replace")
        ).hexdigest()[:10]
        pid = f"B1-{exc[:16]}-{h}"
        # Skip if id already pending in queue
        qids = {
            str(t.get("id"))
            for t in _load_queue()
            if isinstance(t, dict)
            and not t.get("done")
            and str(t.get("status") or "").lower() != "done"
        }
        if pid in qids:
            continue
        title = f"Fix recurring {exc} in {tgt}"
        if loc.get("symbol"):
            title = f"Fix {exc} near {loc['symbol']} in {tgt}"
        instruction = (
            f"Recurring {exc} at line {loc.get('line', '?')}. "
            f"Patch behaviour (not comments). Keep the surrounding contract. "
            f"Symbol={loc.get('symbol') or '?'}."
        )
        proposals.append({
            "id": pid,
            "title": title[:160],
            "target_file": tgt,
            "old_text": old,
            "instruction": instruction,
            "evidence": evidence[:8],
            "author": "astra",
            "status": "pending",
            "difficulty": "medium",
            "source": "pattern_aggregator.propose",
            "proposed_at": _time.strftime("%Y-%m-%dT%H:%M:%S"),
        })
        existing.add((tgt, old))

    return proposals


def emit_queue(top_n: int = 3) -> Dict[str, Any]:
    """Append propose() items to self_improve_queue.json. Returns summary dict."""
    with _QUEUE_LOCK:
        try:
            # Establish availability before mining or recording starvation.
            _load_queue()
            return _emit_queue_locked(top_n)
        except QueueUnavailable as exc:
            return {"appended": 0, "items": [], "queue_path": str(QUEUE_PATH),
                    "available": False, "held": True, "error": str(exc)}


def _emit_queue_locked(top_n: int) -> Dict[str, Any]:
    """Read, deduplicate and atomically replace under the process queue lock."""
    props = propose(top_n=top_n)
    if not props:
        # Live 2026-08-05: empty journal → forever QueueStarvation. Cool off
        # so science/EXPERIMENT can run and produce new failures for B2.
        try:
            sys.path.insert(0, str(PROJECT))
            from continuity import record_si_starvation_cooldown  # type: ignore
            record_si_starvation_cooldown(
                hours=6.0,
                reason="pattern_aggregator.emit_queue empty (no journal traceback locate)",
            )
        except Exception as _e:  # noqa: BLE001
            print(f"[pattern_aggregator] cooldown note: {_e}", flush=True)
        return {
            "appended": 0,
            "items": [],
            "queue_path": str(QUEUE_PATH),
            "starvation_cooldown_hours": 6.0,
            "note": "no concrete traceback windows; cooldown set so science can resume",
        }
    tasks = _load_queue()
    open_ids = {
        str(t.get("id"))
        for t in tasks
        if isinstance(t, dict)
        and not t.get("done")
        and str(t.get("status") or "").lower() != "done"
    }
    # --- can she actually DO this one? ------------------------------------
    #
    # emit_queue filtered on duplicate ids and on old_text still matching, but
    # never on whether she is ALLOWED to touch the file. A task she is
    # forbidden to execute does not fail once and go away -- it sits open
    # forever, and an open SI task is load-bearing everywhere else:
    #
    #   [ARBITER] EXPERIMENT is illegal this cycle (mode=self_improve)
    #   [BRIDGE]  rotation deferred - SI queue task open
    #
    # So it blocks experiments AND blocks rotating off the project, while being
    # itself unexecutable. Live 2026-08-06 21:00-23:24, B1-RuntimeError-
    # 6f7fac8a65 (target local_architect.py, not whitelisted) held her in that
    # loop for over two hours: every cycle, EXPERIMENT refused -> apprentice
    # preemption elects the impossible task -> BLOCKED, not whitelisted ->
    # repeat. She even asked to SLEEP at 22:50 and was turned down.
    #
    # dream_exec owns the real gate; this asks it the same question at ENQUEUE
    # time instead of discovering the answer forever afterwards. Nothing is
    # loosened -- a target that fails here would have been refused anyway.
    def _si_allowed(target: str) -> bool:
        target = str(target or "").replace("\\", "/").strip()
        while target.startswith("./"):
            target = target[2:]
        if not target:
            return False
        try:
            sys.path.insert(0, str(PROJECT))
            from dream_exec import ChainExecutorMixin as _CE  # noqa: PLC0415
            probe = _CE.__new__(_CE)
            # _root or the dynamic half of the whitelist never loads and the
            # answer comes back as the static five -- which would have dropped
            # coping.py and outcome.py, both genuinely approved.
            probe._root = str(PROJECT)
            if _CE._si_is_denied(probe, target):
                return False
            return target in set(_CE._si_effective_whitelist(probe))
        except Exception as _we:  # noqa: BLE001
            # Unknown is NOT permission. The old code said exactly that in this
            # comment and then returned True anyway, which queued a
            # self-modification target whose whitelist status was never
            # established. This gate decides which files she may rewrite; if it
            # cannot answer, the answer is no. The work is not lost -- the
            # target stays out of the queue and the warning says why, so the
            # whitelist can be fixed and the next pass picks it up.
            _warn_once(f"[pattern_aggregator.py] cannot check SI whitelist "
                       f"({type(_we).__name__}: {_we}); REFUSING {target!r} -- "
                       f"an unverifiable target is not an approved one")
            return False

    appended = []
    skipped_blocked = []
    for item in props:
        if str(item.get("id")) in open_ids:
            continue
        _tf = str(item.get("target_file") or "")
        if not _si_allowed(_tf):
            skipped_blocked.append(_tf)
            continue
        if not _verify_old_text_once(
            str(item.get("target_file") or ""),
            str(item.get("old_text") or ""),
        ):
            continue
        tasks.append(item)
        appended.append(item)
        open_ids.add(str(item.get("id")))
    if skipped_blocked:
        _warn_once("[pattern_aggregator.py] not queued (outside her "
                   "self-modification whitelist): " + ", ".join(sorted(set(skipped_blocked))))
    if appended:
        _save_queue(tasks)
    return {
        "appended": len(appended),
        "items": appended,
        "queue_path": str(QUEUE_PATH),
        "queue_len": len(tasks),
    }



# CLI

def _render_text(result: Dict[str, Any]) -> str:
    SEP = "=" * 60
    lines: List[str] = [SEP, "ASTRA Pattern Aggregator Report", SEP, ""]

    # Instruments before readings. A report that opens with "nothing found"
    # while every sensor is dead has told you the opposite of the truth.
    health = result.get("evidence_sources") or {}
    lines.append("Evidence Sources (can she see failures at all?)")
    for _name, _info in health.items():
        _mark = "ok  " if _info.get("readable") else "DEAD"
        _extra = "  ({} file(s))".format(_info["count"]) if "count" in _info else ""
        lines.append("  [{}] {:<14} {}{}".format(
            _mark, _name, _info.get("path", "?"), _extra))
    if result.get("blind"):
        lines.append("  >> BLIND: no evidence source is readable. "
                     "'none found' below would mean NOTHING.")
    lines.append("")

    lines.append("Recurring Exceptions (cognitive journal — live runtime)")
    exc = result["journal_exceptions"]
    if exc:
        for cls, cnt in exc:
            lines.append("  {:<40} {:>4}x".format(cls, cnt))
    elif result.get("blind"):
        lines.append("  (CANNOT TELL - every evidence source is unreadable)")
    else:
        lines.append("  (none recurring - sources readable and quiet)")

    lines.append("")
    lines.append("Exception Classes Named in Lessons (enshrined knowledge)")
    lexc = result.get("lesson_exceptions", [])
    if lexc:
        for cls, cnt in lexc:
            lines.append("  {:<40} {:>4} lessons".format(cls, cnt))
    else:
        lines.append("  (none found)")

    lines.append("")
    lines.append("Structural Theme Words (from lessons_learned.txt, stopwords filtered)")
    themes = result["lesson_themes"]
    if themes:
        for word, cnt in themes:
            lines.append("  {:<40} {:>4} lessons".format(word, cnt))
    else:
        lines.append("  (none found / lessons file empty)")

    lines.append("")
    lines.append("Recent Self-Modification History")
    hist = result["self_mod_history"]
    if hist:
        for r in hist:
            lines.append(
                "  [{ts}] {desc}  delta={d:+.4f}".format(
                    ts=r.get("timestamp", "?"),
                    desc=r.get("description", "?")[:60],
                    d=r.get("delta", 0))
            )
    else:
        lines.append("  (no self-modifications recorded yet)")

    lines.append("")
    lines.append("Actionable SELF_IMPROVE Signals")
    sigs = result["self_improve_signals"]
    if sigs:
        for s in sigs:
            lines.append("  * " + s)
    else:
        lines.append("  (no actionable signals detected)")

    lines += ["", SEP]
    return "\n".join(lines)


def main() -> Optional[int]:
    ap = argparse.ArgumentParser(description="ASTRA cross-project pattern aggregator")
    ap.add_argument("--json",  action="store_true", help="Output JSON instead of text")
    ap.add_argument("--top",   type=int, default=5,  help="Top-N results per category")
    ap.add_argument(
        "--propose", action="store_true",
        help="B1: print concrete SI queue proposals (no write)",
    )
    ap.add_argument(
        "--emit-queue", action="store_true",
        help="B1: append proposals to tools/self_improve_queue.json",
    )
    args = ap.parse_args()

    if args.emit_queue:
        summary = emit_queue(top_n=args.top)
        if summary.get("available") is False:
            print(json.dumps(summary, ensure_ascii=False))
            return 3
        if args.json:
            print(json.dumps(summary, indent=2, ensure_ascii=False))
        else:
            n = summary.get("appended", 0)
            print(f"[pattern_aggregator] emit-queue: appended {n} item(s)")
            for it in summary.get("items") or []:
                print(
                    f"  + {it.get('id')}: {it.get('target_file')} "
                    f"({it.get('title', '')[:60]})"
                )
            if n == 0:
                print(
                    "  (no applicable proposals — need unique old_text "
                    "from real traceback frames)"
                )
        return

    if args.propose:
        props = propose(top_n=args.top)
        if args.json:
            print(json.dumps(props, indent=2, ensure_ascii=False))
        else:
            print(f"[pattern_aggregator] propose: {len(props)} item(s)")
            for it in props:
                print(f"  * {it.get('id')}: {it.get('target_file')}")
                print(f"    {it.get('title')}")
        return

    result = aggregate(top_n=args.top)
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(_render_text(result))


if __name__ == "__main__":
    raise SystemExit(main())
