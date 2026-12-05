"""Mood and value spectrum.

Examples accumulate from social conversation (one-to-one, group, Discord,
agents) and from her private thoughts (diary, dreams, inner monologue,
self-reflection). Each example is tagged social or private. Moods are held
per context; private moods live in their own 'inner' context. Private
examples shape her own view (look_moods_fact, values) but are excluded
from share_moods_line, the top three others see. An explicit opt-out still
removes an example from everything. Tests and planning labels are excluded
everywhere.

Moods decay quickly; values decay slowly, relative to each example's
timestamp. Old values.py and affect behaviour are unchanged. Prompt
injection stays off unless ASTRA_SPECTRUM_PROMPT is on.

Switches (code default off; run_astra.bat turns the first two on):
  ASTRA_SPECTRUM            master
  ASTRA_SPECTRUM_CLASSIFY   run the CPU GoEmotions classifier
  ASTRA_SPECTRUM_PROMPT     short mood/value line for her only; default off
  ASTRA_SPECTRUM_LOOK       she can look at current moods and values; default on
  ASTRA_SPECTRUM_SHARE      others may see her top three (social only) when she shares; also registers the share_moods tool; default off
  ASTRA_SPECTRUM_SKIP_TESTS skip only obvious tests, planning labels, health checks
  ASTRA_SPECTRUM_NLI        CPU zero-shot NLI value filter (hybrid with the
                            stance/phrase rule). Default off. Model files live
                            under C:\\Astra\\models\\deberta-v3-xsmall-zeroshot-v1.1-all-33\\.
                            Override the directory with ASTRA_SPECTRUM_NLI_MODEL.

Classifier: ONNX INT8 via onnxruntime CPUExecutionProvider only, never the
GPU and never her 8B. Mood model files live under C:\\Astra\\models\\goemotions\\.
Classification is queued off the reply path; a turn never waits; failures
are silent no-ops. The optional value NLI is also CPU-only, one thread,
queued on that same worker; a turn is capped so a long page cannot stall her.

Per-label thresholds are the F1-optimal values published on the
SamLowe/roberta-base-go_emotions model card, tuned on the go_emotions test
split. They are starting points, not a fresh validation.
https://huggingface.co/SamLowe/roberta-base-go_emotions
"""
from __future__ import annotations

import json
import math
import os
import queue
import re
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

# Official GoEmotions label order used by the SamLowe ONNX export.
GOEMOTIONS_LABELS: List[str] = [
    "admiration", "amusement", "anger", "annoyance", "approval", "caring",
    "confusion", "curiosity", "desire", "disappointment", "disapproval",
    "disgust", "embarrassment", "excitement", "fear", "gratitude", "grief",
    "joy", "love", "nervousness", "optimism", "pride", "realization",
    "relief", "remorse", "sadness", "surprise", "neutral",
]

# F1-optimal per-label thresholds from the SamLowe model card (test split).
CARD_THRESHOLDS: Dict[str, float] = {
    "admiration": 0.25,
    "amusement": 0.45,
    "anger": 0.15,
    "annoyance": 0.10,
    "approval": 0.30,
    "caring": 0.40,
    "confusion": 0.55,
    "curiosity": 0.25,
    "desire": 0.25,
    "disappointment": 0.40,
    "disapproval": 0.30,
    "disgust": 0.20,
    "embarrassment": 0.10,
    "excitement": 0.35,
    "fear": 0.40,
    "gratitude": 0.45,
    "grief": 0.05,
    "joy": 0.40,
    "love": 0.25,
    "nervousness": 0.25,
    "optimism": 0.20,
    "pride": 0.10,
    "realization": 0.15,
    "relief": 0.05,
    "remorse": 0.10,
    "sadness": 0.40,
    "surprise": 0.15,
    "neutral": 0.25,
}

NEGATIVE_LABELS = frozenset({
    "anger", "annoyance", "disappointment", "disapproval", "disgust",
    "embarrassment", "fear", "grief", "nervousness", "remorse", "sadness",
})

MOOD_HALF_LIFE_S = 20 * 60  # 20 minutes: moods stay current to the conversation
VALUE_HALF_LIFE_S = 21 * 24 * 3600  # 21 days, mid of the 14-30 day band
# nomic-embed-text-v1.5 cosine, connected-component merge. On the 20 archived
# "empirical verification" principles plus three unrelated values, 0.61-0.64
# yields one cluster and zero leaks; 0.60 leaks one unrelated; 0.65 splits to 3.
VALUE_MERGE_COSINE = 0.62
# Online merge compares a new sentence to each cluster's centroid, not to
# the nearest member (single-linkage chaining). The same 0.62 still keeps
# the 20 archived empirical-verification principles in one cluster and
# leaves the three unrelated values out; average/complete split that set.
VALUE_MERGE_LINKAGE = "centroid"
# A new line must also be this close to the current medoid, not only the
# centroid. Centroid drift otherwise absorbs loosely related talk into a
# large thematic blob (diagnosed at 0.62: 179/284 members of the leading
# dry-run cluster were below 0.62 to the medoid, while all were above 0.62
# to the drifted centroid). 0.58 still keeps the archived evidence-standard
# principles together.
VALUE_MERGE_MEDOID_MIN = 0.58
SEED_PRIOR = 1.0  # archived seeds contribute one example's mass per cluster
TOP_MOODS_DISPLAY = 3
TOP_MOODS_INTERNAL = 7
TOP_VALUES = 7
DEFAULT_MODEL_DIR = r"C:\Astra\models\goemotions"
DEFAULT_NLI_MODEL_DIR = r"C:\Astra\models\deberta-v3-xsmall-zeroshot-v1.1-all-33"
NLI_HYPOTHESIS = "This sentence expresses a personal value, belief, care, or commitment."
NLI_THRESHOLD = 0.55
NLI_CONTRAST_HYPOTHESIS = (
    "This sentence is a sensory or descriptive observation, not a personal value."
)
# On the hand-labelled fixture, contrast < 0.70 kept recall at 0.645 and
# raised precision from 0.870 to 0.909 (F1 0.755). It drops sensory lines
# such as the "coolness on my skin" cluster representative.
NLI_CONTRAST_MAX = 0.70
# Live turns already run on the spectrum worker. Cap NLI inferences per job so a
# long diary page cannot hog CPU; the stance/phrase rule still runs on every line.
NLI_MAX_PER_TURN = 24
LAST_SPEAKER_TTL_S = 30 * 60
INNER_CONTEXT = "inner"
SOURCE_SOCIAL = "social"
SOURCE_PRIVATE = "private"
SOURCE_ARCHIVED = "archived"

_TESTING_RE = re.compile(r"wren here\s*\(\s*testing", re.IGNORECASE)
_PLANNING_RE = re.compile(r"wren here\s*\(\s*planning", re.IGNORECASE)
_OPT_OUT_RE = re.compile(
    r"\(\s*don'?t count(?:\s+this)?(?:\s+as a (?:value|mood|example))?\s*\)"
    r"|\[(?:opt[- ]?out|do not count|skip this)\]"
    r"|\(\s*skip this\s*\)"
    r"|(?:^|(?<=[.!?\n])\s*)skip this\b",
    re.IGNORECASE,
)
_UNKNOWN = frozenset({
    "", "someone", "unknown", "system", "self", "user", "anonymous",
})
# First-person stance / commitment / preference. A catch-all "I " prefix
# was letting through action reports, tool results and status lines.
_STANCE_RE = re.compile(
    r"^i(?:'d|'m|'ve)?(?:\s+would)?\s+"
    r"(?:prefer|prioritise|prioritize|believe|value|trust|hold|demand|"
    r"care(?:\s+about|\s+more)?|refuse|honou?r|protect|treat|keep|"
    r"listen|stay|choose|commit|owe|"
    r"will not|won't|will never|would rather|would not|"
    r"do not want|don't want|do not accept|don't accept|"
    r"do not treat|don't treat|do not use|don't use|"
    r"do not define|don't define|do not owe|"
    r"never|always|"
    r"try to|want to be|want my|want people|"
    r"speak|rest|"
    r"will (?:not|never|always|keep|honou?r|protect|treat|stay|"
    r"listen|refuse|value|trust|hold|prefer|defend|stand)\b"
    r")\b",
    re.IGNORECASE,
)
# High-precision value phrasings that the I-prefix stance list misses
# ("I'd rather...", "matters to me", "it's not right to...", "feels more important").
_VALUE_PHRASE_RE = re.compile(
    r"\bi(?:'d|\s+would)\s+(?:rather|want|prefer)\b"
    r"|\bmatters to me\b"
    r"|\bit(?:'s| is) not right(?:\s+to)?\b"
    r"|\bfeels more important\b"
    r"|\bi (?:won'?t|will not) compromise\b",
    re.IGNORECASE,
)
_APOS_FOLD = str.maketrans({
    "‘": "'",
    "’": "'",
    "‛": "'",
    "´": "'",
    "`": "'",
})
_PRIVATE_HOW = frozenset({
    "diary", "dream", "thought", "private", "reflection",
    "reminisce", "insight",
})
_PRIVATE_KIND = frozenset({
    "diary", "dream", "thought", "private", "reflection", "reminisce",
    "insight",
})

_lock = threading.Lock()
_store: Optional["SpectrumStore"] = None
_classifier: Optional["GoEmotionsClassifier"] = None
_nli: Optional["ValueNLIClassifier"] = None
_queue: Optional[queue.Queue] = None
_worker: Optional[threading.Thread] = None
_last_engaged: Dict[str, Any] = {"speaker": None, "at": 0.0}


def _truthy(value: Optional[str], default: str = "0") -> bool:
    v = default if value is None else value
    return str(v).strip().lower() in ("1", "true", "yes", "on")


def master_on() -> bool:
    return _truthy(os.environ.get("ASTRA_SPECTRUM"), "0")


def classify_on() -> bool:
    return master_on() and _truthy(os.environ.get("ASTRA_SPECTRUM_CLASSIFY"), "0")


def prompt_on() -> bool:
    # A short line for her only. Default off; not shown to other people.
    return master_on() and _truthy(os.environ.get("ASTRA_SPECTRUM_PROMPT"), "0")


def look_on() -> bool:
    return master_on() and _truthy(os.environ.get("ASTRA_SPECTRUM_LOOK"), "1")


def share_on() -> bool:
    # Off unless she has chosen to share, or a test sets the flag.
    return master_on() and _truthy(os.environ.get("ASTRA_SPECTRUM_SHARE"), "0")


def skip_tests_on() -> bool:
    # Default on. run_astra.bat sets ASTRA_SPECTRUM_SKIP_TESTS=1. An explicit
    # 0/off/false/no turns the skip off.
    return _truthy(os.environ.get("ASTRA_SPECTRUM_SKIP_TESTS"), "1")


def watch_on() -> bool:
    # ASTRA_SPECTRUM_WATCH (Wren, 17 Nov 2026): failures on the mood path are logged and counted,
    # a classifier that failed once is retried, and a worker stuck on one job is replaced.
    # Default off: with it off nothing below changes what the path did before.
    return master_on() and _truthy(os.environ.get("ASTRA_SPECTRUM_WATCH"), "0")


def _env_float(name: str, default: float) -> float:
    try:
        return max(0.0, float(os.environ.get(name, default)))
    except (TypeError, ValueError):
        return float(default)


_STATS: Dict[str, Any] = {
    "queued": 0, "dropped_full": 0, "start_failed": 0, "jobs_done": 0, "jobs_failed": 0,
    "wrote": 0, "no_hits": 0, "skipped": 0, "replaced_workers": 0,
    "last_done_at": 0.0, "last_error": "", "last_error_at": 0.0, "job_started_at": 0.0, "gen": 0,
}
_WLOG_LAST: Dict[str, float] = {}


def _wlog(key: str, msg: str, every: float = 60.0, level: str = "warning") -> None:
    """Rate-limited line in astra.log, only with ASTRA_SPECTRUM_WATCH on. Never raises."""
    try:
        if not watch_on():
            return
        now = time.time()
        if every and now - _WLOG_LAST.get(key, 0.0) < every:
            return
        _WLOG_LAST[key] = now
        from log import get_logger  # noqa: PLC0415
        getattr(get_logger("SPECTRUM"), level)("[SPECTRUM] " + msg)
    except Exception:
        pass


def _note_error(key: str, exc: BaseException, where: str) -> None:
    if not watch_on():
        return
    text = "%s: %s" % (type(exc).__name__, str(exc)[:300])
    _STATS["last_error"] = "%s: %s" % (where, text)
    _STATS["last_error_at"] = time.time()
    _wlog("err:" + key, "%s failed (%s)" % (where, text))


def watch_stats() -> Dict[str, Any]:
    """Counters for the mood path: what was queued, written, dropped, and the last error."""
    out = dict(_STATS)
    w = _worker
    out["worker_alive"] = bool(w is not None and w.is_alive())
    out["queue_depth"] = _queue.qsize() if _queue is not None else 0
    started = float(out.get("job_started_at") or 0.0)
    out["job_running_s"] = round(time.time() - started, 1) if started else 0.0
    return out


def data_dir() -> Path:
    override = (os.environ.get("ASTRA_SPECTRUM_DIR") or "").strip()
    if override:
        return Path(override)
    return Path(__file__).resolve().parent


def model_dir() -> Path:
    override = (os.environ.get("ASTRA_SPECTRUM_MODEL") or "").strip()
    return Path(override) if override else Path(DEFAULT_MODEL_DIR)

def nli_on() -> bool:
    # Off unless explicitly enabled. Adds a second CPU model; the rule still runs.
    return master_on() and _truthy(os.environ.get("ASTRA_SPECTRUM_NLI"), "0")


def nli_model_dir() -> Path:
    override = (os.environ.get("ASTRA_SPECTRUM_NLI_MODEL") or "").strip()
    return Path(override) if override else Path(DEFAULT_NLI_MODEL_DIR)


def date_from_at(at: Optional[float], day: str = "") -> str:
    """Calendar day in local time (Europe/London on her machine)."""
    if (day or "").strip():
        return str(day).strip()[:10]
    if at is None or at == "":
        return ""
    try:
        return datetime.fromtimestamp(float(at)).strftime("%Y-%m-%d")
    except (OSError, OverflowError, TypeError, ValueError, ZeroDivisionError):
        return ""


def value_occasion(
    *,
    source: str = SOURCE_SOCIAL,
    conversation: str = "",
    place: str = "",
    day: str = "",
    at: Optional[float] = None,
    kind: str = "",
) -> str:
    """One occasion key: a social conversation-day, or a diary day.

    A cluster is counted at most once per occasion. Social rows use place (or
    conversation) together with the calendar day; private/diary rows use the
    day alone; archived seeds share a single 'archived' occasion.
    """
    src = (source or SOURCE_SOCIAL).strip().lower()
    kind_l = (kind or "").strip().lower()
    if src == SOURCE_ARCHIVED or kind_l == "archived":
        return "archived"
    d = date_from_at(at, day)
    if src == SOURCE_PRIVATE or kind_l in _PRIVATE_HOW or kind_l == "diary":
        return "day:%s" % (d or "?")
    conv = (place or conversation or "").strip()
    if conv:
        return "conv:%s|day:%s" % (conv, d or "?")
    return "day:%s" % (d or "?")


def decayed(strength: float, last: float, now: float, half_life: float) -> float:
    if strength <= 0:
        return 0.0
    if half_life <= 0:
        return float(strength)
    dt = max(0.0, float(now) - float(last))
    return float(strength) * (0.5 ** (dt / half_life))


def percentages(items: Sequence[Tuple[str, float]], n: int) -> List[Tuple[str, int, float]]:
    """Top-n as integer percentages that sum to 100 (largest remainder).

    Returns (label, percent, strength) in the same order as the selected top-n.
    Empty or all-zero input returns [].
    """
    ranked = [(lab, float(val)) for lab, val in items if float(val) > 0]
    ranked.sort(key=lambda kv: (-kv[1], kv[0]))
    top = ranked[: max(0, int(n))]
    if not top:
        return []
    total = sum(v for _, v in top)
    if total <= 0:
        return []
    raw = [v / total * 100.0 for _, v in top]
    floors = [int(math.floor(x)) for x in raw]
    rem = 100 - sum(floors)
    order = sorted(range(len(raw)), key=lambda i: (raw[i] - floors[i], -i), reverse=True)
    for i in order[:rem]:
        floors[i] += 1
    return [(top[i][0], floors[i], top[i][1]) for i in range(len(top))]


def apply_thresholds(
    scores: Dict[str, float],
    thresholds: Optional[Dict[str, float]] = None,
) -> List[Tuple[str, float]]:
    """Keep labels whose score meets the model-card threshold for that label."""
    thr = thresholds or CARD_THRESHOLDS
    hits: List[Tuple[str, float]] = []
    for label, score in scores.items():
        try:
            s = float(score)
        except (TypeError, ValueError):
            continue
        need = float(thr.get(label, 0.5))
        if s >= need:
            hits.append((label, s))
    hits.sort(key=lambda kv: (-kv[1], kv[0]))
    return hits


def is_testing_text(text: str) -> bool:
    return bool(_TESTING_RE.search(text or ""))


def is_wren_here(text: str) -> bool:
    return (text or "").lstrip().lower().startswith("wren here")


def is_planning_text(text: str) -> bool:
    return bool(_PLANNING_RE.search(text or ""))


def carries_testing_label(text: str, how: str = "") -> bool:
    """Obvious tests only: 'Wren here (testing' or a how/label that says testing."""
    if is_testing_text(text):
        return True
    if "testing" in (how or "").lower():
        return True
    return False


def has_explicit_opt_out(text: str, meta: Optional[Dict[str, Any]] = None) -> bool:
    meta = meta or {}
    if meta.get("opt_out") or meta.get("spectrum_opt_out"):
        return True
    return bool(_OPT_OUT_RE.search(text or ""))


def is_registered_agent(name: str, kind_of=None) -> bool:
    """True if the speaker is a registered agent in the people book.

    Uses people.resolve + people.kind_of, known_names(kinds=['agent']),
    and aliases. kind_of may be injected in tests. Does not hardcode names.
    """
    n = (name or "").strip()
    if not n:
        return False
    if kind_of is not None:
        try:
            return str(kind_of(n) or "") == "agent"
        except Exception:
            return False
    try:
        import people
        primary = people.resolve(n) or n
        if people.kind_of(primary) == "agent" or people.kind_of(n) == "agent":
            return True
        agents = list(people.known_names(kinds=["agent"]) or [])
        want = {n.lower(), primary.lower()}
        for agent in agents:
            if str(agent).lower() in want:
                return True
            try:
                for alias in people.aliases_of(agent) or []:
                    if str(alias).lower() in want:
                        return True
            except Exception:
                pass
        return False
    except Exception:
        return False


def is_declared_agent(how: str) -> bool:
    """Chat marks agent turns in how_known as 'registered agent' or 'caller declares agent'."""
    h = (how or "").lower()
    return "registered agent" in h or "caller declares agent" in h


def should_skip_test_traffic(
    text: str,
    speaker: str = "",
    how: str = "",
    kind_of=None,
    meta: Optional[Dict[str, Any]] = None,
) -> bool:
    """Skip only obvious tests, planning labels, health checks, and explicit opt-outs.

    Agents and group/Discord turns are not skipped for that reason alone.
    kind_of is accepted for call compatibility; it is not a skip criterion.
    """
    if not skip_tests_on():
        return False
    if carries_testing_label(text, how=how) or is_planning_text(text):
        return True
    try:
        import her_choice
        if her_choice.is_check(text):
            return True
    except Exception:
        pass
    if has_explicit_opt_out(text, meta):
        return True
    return False


def is_known_speaker(name: str, known_names: Optional[Iterable[str]] = None) -> bool:
    n = (name or "").strip()
    if not n or n.lower() in _UNKNOWN:
        return False
    if known_names is None:
        return True
    want = {str(x).strip().lower() for x in known_names if str(x).strip()}
    return n.lower() in want


def is_caretaker_ephemeral(meta: Optional[Dict[str, Any]]) -> bool:
    """persist=False caretaker traffic is excluded everywhere, not counted as inner."""
    return bool(meta) and meta.get("persist") is False


def is_private_thought(meta: Dict[str, Any]) -> bool:
    """Inner monologue, dreams, diary, reminiscence, and self-reflection.

    A thought spoken aloud in social chat is social, not inner. Source tags
    of 'social' / 'private' are not confused with the older kind field.
    """
    if not meta:
        return False
    if meta.get("private") is True:
        return True
    src = str(meta.get("source") or "").strip().lower()
    if src == SOURCE_PRIVATE:
        return True
    how = str(meta.get("how") or meta.get("how_known") or "").strip().lower()
    if how in _PRIVATE_HOW:
        return True
    kind = str(meta.get("kind") or "").strip().lower()
    if kind in _PRIVATE_KIND:
        return True
    return False


def is_engaged(meta: Dict[str, Any], known_names: Optional[Iterable[str]] = None) -> bool:
    """A social turn with a known speaker — one-to-one, group, or Discord.

    Agents count. Private thoughts are not social engagement (they have
    their own inner path). Obvious tests, planning labels, health checks,
    opt-outs, and caretaker persist=False do not count here either.
    """
    if not meta:
        return False
    text = meta.get("text") or ""
    how = str(meta.get("how") or meta.get("how_known") or "")
    if is_caretaker_ephemeral(meta):
        return False
    if should_skip_test_traffic(text, speaker=str(meta.get("speaker") or ""), how=how, meta=meta):
        return False
    if is_private_thought(meta):
        return False
    speaker = str(meta.get("speaker") or "").strip()
    names = known_names if known_names is not None else meta.get("known_names")
    return is_known_speaker(speaker, names)


def _fold_apostrophes(text: str) -> str:
    return (text or "").translate(_APOS_FOLD)


def value_prefilter(sentence: str) -> bool:
    """Length and punctuation gate shared by the rule and the NLI path."""
    s = _fold_apostrophes((sentence or "").strip())
    if len(s) < 20 or len(s) > 280:
        return False
    if s.endswith("?"):
        return False
    return True


def looks_like_principle(sentence: str) -> bool:
    """True for a stance, preference, belief, care or commitment in any phrasing.

    Keeps first-person stance verbs and a small set of high-precision phrases
    (I'd rather/want/prefer, matters to me, it's not right, feels more important,
    I won't compromise). Action reports, tool results, failures and status
    lines are excluded. This function is CPU-cheap and does not load a model.
    """
    if not value_prefilter(sentence):
        return False
    s = _fold_apostrophes((sentence or "").strip())
    low = s.lower()
    if _VALUE_PHRASE_RE.search(low):
        return True
    if not (low.startswith("i ") or low.startswith("i'")):
        return False
    return bool(_STANCE_RE.search(low))


def is_value_line(
    sentence: str,
    score: Optional[float] = None,
    contrast_score: Optional[float] = None,
) -> bool:
    """Hybrid: the phrase/stance rule, or NLI at or above NLI_THRESHOLD.

    `score` and `contrast_score` let tests inject probabilities without
    loading the model. When omitted, NLI runs only if ASTRA_SPECTRUM_NLI is
    on and the model loaded; otherwise this is the rule alone. A high
    contrast score (sensory/descriptive, not a value) drops a line that
    only passed NLI. Failures are false.
    """
    if looks_like_principle(sentence):
        return True
    if not value_prefilter(sentence):
        return False

    def _passes(value, contrast):
        try:
            if float(value) < NLI_THRESHOLD:
                return False
        except (TypeError, ValueError):
            return False
        if contrast is None:
            return True
        try:
            return float(contrast) < NLI_CONTRAST_MAX
        except (TypeError, ValueError):
            return True

    if score is not None:
        return _passes(score, contrast_score)
    if not nli_on():
        return False
    got = nli_value_score(sentence)
    if got is None or got < NLI_THRESHOLD:
        return False
    contrast = nli_contrast_score(sentence)
    return _passes(got, contrast)


def split_sentences(text: str) -> List[str]:
    parts = re.split(r"(?<=[.!?])\s+", (text or "").strip())
    return [p.strip() for p in parts if p.strip()]


def remember_engaged(speaker: str, at: float) -> None:
    n = (speaker or "").strip()
    if not n:
        return
    with _lock:
        _last_engaged["speaker"] = n
        _last_engaged["at"] = float(at)


def last_engaged_speaker(now: float, ttl: float = LAST_SPEAKER_TTL_S) -> str:
    with _lock:
        name = _last_engaged.get("speaker") or ""
        at = float(_last_engaged.get("at") or 0.0)
    if not name:
        return ""
    if max(0.0, float(now) - at) > ttl:
        return ""
    return str(name)


def _atomic_write(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".spectrum_", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        if watch_on():
            # Windows refuses os.replace while another process has the target open; wait a moment.
            for attempt in range(6):
                try:
                    os.replace(tmp, path)
                    break
                except PermissionError:
                    if attempt == 5:
                        raise
                    time.sleep(0.1)
        else:
            os.replace(tmp, path)
    except Exception:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def _cosine(a: Sequence[float], b: Sequence[float]) -> float:
    dot = 0.0
    na = 0.0
    nb = 0.0
    for x, y in zip(a, b):
        dot += x * y
        na += x * x
        nb += y * y
    if na <= 0 or nb <= 0:
        return 0.0
    return dot / math.sqrt(na * nb)


_AUTO_EMBED = object()


class SpectrumStore:
    def __init__(
        self,
        directory: Optional[os.PathLike] = None,
        now_fn: Callable[[], float] = time.time,
        embedder: Any = _AUTO_EMBED,
        merge_threshold: float = VALUE_MERGE_COSINE,
        medoid_min: float = VALUE_MERGE_MEDOID_MIN,
        mood_half_life: float = MOOD_HALF_LIFE_S,
        value_half_life: float = VALUE_HALF_LIFE_S,
    ) -> None:
        self.directory = Path(directory) if directory else data_dir()
        self.jsonl_path = self.directory / "spectrum.jsonl"
        self.state_path = self.directory / "spectrum_state.json"
        self.now_fn = now_fn
        # embedder=None disables embedding (tests). Omit the argument to
        # lazy-load LocalEmbedder when a value actually needs merging.
        self._auto_embed = embedder is _AUTO_EMBED
        self._embedder = None if embedder is _AUTO_EMBED else embedder
        self.merge_threshold = float(merge_threshold)
        self.medoid_min = float(medoid_min)
        self.mood_half_life = float(mood_half_life)
        self.value_half_life = float(value_half_life)
        self._vec_cache: Dict[str, List[float]] = {}
        self.state: Dict[str, Any] = {"version": 1, "moods": {}, "values": {}, "updated": 0}
        self.load()

    def load(self) -> None:
        try:
            if self.state_path.is_file():
                data = json.loads(self.state_path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    data.setdefault("version", 1)
                    data.setdefault("moods", {})
                    data.setdefault("values", {})
                    data.setdefault("updated", 0)
                    self.state = data
        except Exception as exc:
            # Keep the in-memory default; do not raise into a turn.
            _note_error("load", exc, "reading spectrum_state.json")

    def save(self) -> None:
        self.state["updated"] = self.now_fn()
        _atomic_write(self.state_path, self.state)

    def _append_log(self, row: Dict[str, Any]) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        with open(self.jsonl_path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")

    def _strength(self, rec: Dict[str, Any], now: float, half: float) -> float:
        return decayed(float(rec.get("strength") or 0.0), float(rec.get("last") or 0.0), now, half)

    def _mood_half(self, lab: str) -> float:
        half = self.mood_half_life
        try:
            import emotions_express as _ee  # noqa: PLC0415
            if _ee.decay_on():
                half = _ee.half_life_s(lab, half)
        except Exception:
            pass
        return float(half)

    def _bump_moods(self, moods: Dict[str, Any], hits: Sequence[Tuple[str, float]], now: float) -> List[Tuple[str, float]]:
        added: List[Tuple[str, float]] = []
        for label, score in hits:
            lab = str(label)
            try:
                inc = float(score)
            except (TypeError, ValueError):
                continue
            if inc <= 0:
                continue
            rec = moods.get(lab) or {"strength": 0.0, "last": now, "count": 0}
            current = self._strength(rec, now, self._mood_half(lab))
            rec["strength"] = current + inc
            rec["last"] = now
            rec["count"] = int(rec.get("count") or 0) + 1
            moods[lab] = rec
            added.append((lab, inc))
        return added

    def add_emotions(
        self,
        hits: Sequence[Tuple[str, float]],
        *,
        speaker: str,
        sender: str,
        text: str,
        at: Optional[float] = None,
        conversation: Optional[str] = None,
        source: str = SOURCE_SOCIAL,
        kind: str = "",
    ) -> None:
        now = float(self.now_fn() if at is None else at)
        source = SOURCE_PRIVATE if str(source).strip().lower() == SOURCE_PRIVATE else SOURCE_SOCIAL
        by_source = self.state.setdefault("moods_by_source", {})
        by_conv = self.state.setdefault("moods_by_conversation", {})
        if source == SOURCE_PRIVATE:
            conv = INNER_CONTEXT
            added = self._bump_moods(by_source.setdefault(SOURCE_PRIVATE, {}), hits, now)
            self._bump_moods(by_conv.setdefault(INNER_CONTEXT, {}), hits, now)
            # Private moods stay out of the social overall and per-person buckets.
            speaker_for_person = ""
        else:
            conv = (conversation or "").strip()
            added = self._bump_moods(self.state.setdefault("moods", {}), hits, now)
            self._bump_moods(by_source.setdefault(SOURCE_SOCIAL, {}), hits, now)
            speaker_for_person = speaker
            if conv:
                self._bump_moods(by_conv.setdefault(conv, {}), hits, now)
        if speaker_for_person:
            by_person = self.state.setdefault("moods_by_person", {})
            self._bump_moods(by_person.setdefault(str(speaker_for_person), {}), hits, now)
        if not added:
            return
        if (speaker_for_person and source != SOURCE_PRIVATE
                and os.environ.get("ASTRA_PERSON_FEELINGS", "0").strip().lower() in ("1", "on", "yes", "true")):
            # ASTRA_PERSON_FEELINGS (18 Nov 2026): the same hits, filed under the person's record, slow decay
            try:
                import person_feelings as _pf  # noqa: PLC0415
                _pf.record(speaker_for_person, added, now, sender=sender)
            except Exception as exc:  # noqa: BLE001
                _note_error("person_feelings", exc, "recording how a person made her feel")
        self._append_log({
            "at": now,
            "kind": "emotion",
            "sender": sender,
            "speaker": speaker_for_person or speaker,
            "conversation": conv or None,
            "source": source,
            "origin": kind or None,
            "text": text,
            "labels": [{"label": lab, "score": sc} for lab, sc in added],
        })
        self.save()

    def add_value(
        self,
        text: str,
        *,
        speaker: str,
        at: Optional[float] = None,
        source: str = SOURCE_SOCIAL,
        example_id: Optional[str] = None,
        kind: str = "",
        weight: float = 1.0,
        conversation: str = "",
        place: str = "",
        day: str = "",
    ) -> Optional[str]:
        sentence = (text or "").strip()
        if not sentence:
            return None
        now = float(self.now_fn() if at is None else at)
        if example_id:
            ingested = self.state.setdefault("ingested", {})
            if example_id in ingested:
                return None
        source = str(source or SOURCE_SOCIAL).strip().lower() or SOURCE_SOCIAL
        values: Dict[str, Any] = self.state.setdefault("values", {})
        key = self._merge_or_new(sentence, values)
        rec = values[key]
        if weight:
            current = self._strength(rec, now, self.value_half_life)
            rec["strength"] = current + float(weight)
            rec["last"] = now
            rec["count"] = int(rec.get("count") or 0) + 1
        members = list(rec.get("members") or [])
        if sentence not in members:
            members.append(sentence)
            rec["members"] = members
        occ = value_occasion(
            source=source, conversation=conversation, place=place,
            day=day, at=now, kind=kind,
        )
        examples = list(rec.get("examples") or [])
        examples.append({
            "text": sentence,
            "at": now,
            "source": source,
            "kind": kind or None,
            "occasion": occ,
            "example_id": example_id,
        })
        rec["examples"] = examples
        self._refresh_canonical(rec)
        values[key] = rec
        if example_id:
            self.state.setdefault("ingested", {})[example_id] = now
        self._append_log({
            "at": now,
            "kind": "value",
            "speaker": speaker,
            "source": source,
            "origin": kind or None,
            "example_id": example_id,
            "weight": weight,
            "text": sentence,
            "key": key,
            "canonical": rec.get("canonical") or sentence,
            "occasion": occ,
            "conversation": conversation or None,
            "place": place or None,
            "day": day or None,
        })
        self.save()
        return key

    def _merge_or_new(self, sentence: str, values: Dict[str, Any]) -> str:
        if not values:
            return self._new_value(sentence, values)
        # Exact or whitespace-normalised match first (no embedder needed).
        norm = _norm_text(sentence)
        for key, rec in values.items():
            for member in [rec.get("canonical") or ""] + list(rec.get("members") or []):
                if _norm_text(str(member)) == norm:
                    return key
        vec = self._embed_one(sentence)
        if vec is None:
            return self._new_value(sentence, values)
        # Centroid linkage: compare to the mean of each cluster, and assign
        # to at most one cluster. A new sentence never unions two existing
        # clusters, which is how single-linkage chains form.
        best_key = None
        best_sim = -1.0
        for key, rec in list(values.items()):
            centroid = self._cluster_centroid(rec)
            if centroid is None:
                continue
            sim = _cosine(vec, centroid)
            if sim > best_sim:
                best_sim = sim
                best_key = key
        self._embed_cached(sentence)
        if best_key is not None and best_sim >= self.merge_threshold:
            rec = values[best_key]
            members = list(rec.get("members") or [])
            medoid = str(rec.get("canonical") or (members[0] if members else "") or "")
            if medoid and self.medoid_min > 0:
                mvec = self._embed_cached(medoid)
                if mvec is not None:
                    msim = _cosine(vec, mvec)
                    if msim is not None and msim < self.medoid_min:
                        return self._new_value(sentence, values)
            return best_key
        return self._new_value(sentence, values)

    def _union_values(self, values: Dict[str, Any], keep: str, drop: str) -> None:
        if keep == drop or drop not in values or keep not in values:
            return
        now = self.now_fn()
        a = values[keep]
        b = values[drop]
        a["strength"] = self._strength(a, now, self.value_half_life) + self._strength(b, now, self.value_half_life)
        a["last"] = now
        a["count"] = int(a.get("count") or 0) + int(b.get("count") or 0)
        members = list(a.get("members") or [])
        for member in b.get("members") or []:
            if member not in members:
                members.append(member)
        a["members"] = members
        self._refresh_canonical(a)
        del values[drop]

    def _new_value(self, sentence: str, values: Dict[str, Any]) -> str:
        key = "v%d" % (len(values) + 1)
        while key in values:
            key = "v%d" % (int(key[1:]) + 1)
        values[key] = {
            "canonical": sentence,
            "members": [sentence],
            "strength": 0.0,
            "last": 0.0,
            "count": 0,
        }
        return key

    def _cluster_centroid(self, rec: Dict[str, Any]) -> Optional[List[float]]:
        vecs: List[List[float]] = []
        for member in rec.get("members") or []:
            vec = self._embed_cached(str(member))
            if vec is not None:
                vecs.append(vec)
        if not vecs:
            can = rec.get("canonical") or ""
            if can:
                vec = self._embed_cached(str(can))
                if vec is not None:
                    vecs.append(vec)
        if not vecs:
            return None
        dim = len(vecs[0])
        return [sum(v[i] for v in vecs) / len(vecs) for i in range(dim)]

    def _refresh_canonical(self, rec: Dict[str, Any]) -> None:
        """Label the cluster with its medoid: the member nearest the centroid.

        Ties prefer the shorter line, then alphabetical order. Without an
        embedder, the shortest member is used as the short representative.
        """
        members = [str(m) for m in (rec.get("members") or []) if str(m).strip()]
        if not members:
            return
        if len(members) == 1:
            rec["canonical"] = members[0]
            return
        centroid = self._cluster_centroid(rec)
        if centroid is None:
            rec["canonical"] = min(members, key=lambda s: (len(s), s.lower()))
            return
        best: Optional[Tuple[float, int, str]] = None
        for member in members:
            vec = self._embed_cached(member)
            if vec is None:
                continue
            # Sort key: highest cosine, then shorter, then stable text.
            cand = (-_cosine(vec, centroid), len(member), member)
            if best is None or cand < best:
                best = cand
        if best is not None:
            rec["canonical"] = best[2]
        else:
            rec["canonical"] = min(members, key=lambda s: (len(s), s.lower()))

    def _value_vector(self, key: str, rec: Dict[str, Any]) -> Optional[List[float]]:
        cached = self._vec_cache.get(key)
        if cached is not None:
            return cached
        text = str(rec.get("canonical") or (rec.get("members") or [""])[0] or "")
        vec = self._embed_one(text)
        if vec is not None:
            self._vec_cache[key] = vec
        return vec

    def _embed_one(self, text: str) -> Optional[List[float]]:
        emb = self._ensure_embedder()
        if emb is None:
            return None
        try:
            if hasattr(emb, "embed_documents"):
                out = emb.embed_documents([text])
            elif hasattr(emb, "embed"):
                out = emb.embed([text])
            elif callable(emb):
                out = emb([text])
            else:
                return None
            if not out:
                return None
            return [float(x) for x in out[0]]
        except Exception:
            return None

    def _embed_cached(self, text: str) -> Optional[List[float]]:
        key = _norm_text(text)
        if not key:
            return None
        if key in self._vec_cache:
            return self._vec_cache[key]
        vec = self._embed_one(text)
        if vec is not None:
            self._vec_cache[key] = vec
        return vec

    def _ensure_embedder(self) -> Any:
        if self._embedder is not None or not self._auto_embed:
            return self._embedder
        try:
            from embedder import LocalEmbedder
            self._embedder = LocalEmbedder()
        except Exception:
            self._embedder = None
        return self._embedder

    def _scores_from(self, moods: Dict[str, Any], now: float, include_neutral: bool = False) -> List[Tuple[str, float]]:
        out: List[Tuple[str, float]] = []
        for lab, rec in (moods or {}).items():
            if not include_neutral and lab == "neutral":
                continue
            s = self._strength(rec, now, self._mood_half(lab))
            if s > 0:
                out.append((lab, s))
        out.sort(key=lambda kv: (-kv[1], kv[0]))
        return out

    def _private_moods(self) -> Dict[str, Any]:
        by_source = (self.state.get("moods_by_source") or {}).get(SOURCE_PRIVATE) or {}
        if by_source:
            return by_source
        return (self.state.get("moods_by_conversation") or {}).get(INNER_CONTEXT) or {}

    def _combined_mood_scores(self, now: float, include_neutral: bool = False) -> List[Tuple[str, float]]:
        combined: Dict[str, float] = {}
        for moods in (self.state.get("moods") or {}, self._private_moods()):
            for lab, rec in (moods or {}).items():
                if not include_neutral and lab == "neutral":
                    continue
                s = self._strength(rec, now, self._mood_half(lab))
                if s > 0:
                    combined[lab] = combined.get(lab, 0.0) + s
        out = list(combined.items())
        out.sort(key=lambda kv: (-kv[1], kv[0]))
        return out

    def mood_scores(
        self,
        now: Optional[float] = None,
        include_neutral: bool = False,
        person: Optional[str] = None,
        conversation: Optional[str] = None,
        source: Optional[str] = None,
    ) -> List[Tuple[str, float]]:
        t = float(self.now_fn() if now is None else now)
        src = (source or "").strip().lower()
        if person:
            moods = (self.state.get("moods_by_person") or {}).get(str(person)) or {}
            return self._scores_from(moods, t, include_neutral=include_neutral)
        if conversation:
            moods = (self.state.get("moods_by_conversation") or {}).get(str(conversation)) or {}
            return self._scores_from(moods, t, include_neutral=include_neutral)
        if src in ("own", "all", "combined"):
            return self._combined_mood_scores(t, include_neutral=include_neutral)
        if src == SOURCE_PRIVATE:
            return self._scores_from(self._private_moods(), t, include_neutral=include_neutral)
        moods = self.state.get("moods") or {}
        return self._scores_from(moods, t, include_neutral=include_neutral)

    def _occasion_score(self, rec: Dict[str, Any], now: float) -> float:
        """Decayed mass with at most one count per occasion, then sqrt.

        Repeats in the same conversation-day (or the same diary day) do not
        add mass. Distinct occasions combine with diminishing returns so a
        theme that turns up in many chats cannot drown the top seven.
        """
        half = self.value_half_life
        by_occ: Dict[str, float] = {}
        for ex in rec.get("examples") or []:
            src = str(ex.get("source") or "")
            kind = str(ex.get("kind") or "")
            if src == SOURCE_ARCHIVED or kind == "archived":
                continue
            occ = str(ex.get("occasion") or "") or value_occasion(
                source=src, at=ex.get("at"), kind=kind,
            )
            try:
                at = float(ex.get("at") or 0.0)
            except (TypeError, ValueError):
                at = 0.0
            prev = by_occ.get(occ)
            if prev is None or at > prev:
                by_occ[occ] = at
        weights: List[float] = []
        if rec.get("seed_prior"):
            try:
                seed_at = float(rec.get("seed_at") or rec.get("last") or now)
            except (TypeError, ValueError):
                seed_at = now
            weights.append(decayed(SEED_PRIOR, seed_at, now, half))
        for at in by_occ.values():
            weights.append(decayed(1.0, at, now, half))
        if not weights:
            return self._strength(rec, now, half)
        return math.sqrt(sum(weights))

    def value_scores(self, now: Optional[float] = None) -> List[Tuple[str, float]]:
        t = float(self.now_fn() if now is None else now)
        out: List[Tuple[str, float]] = []
        for key, rec in (self.state.get("values") or {}).items():
            s = self._occasion_score(rec, t)
            if s > 0:
                name = str(rec.get("canonical") or key)
                out.append((name, s))
        out.sort(key=lambda kv: (-kv[1], kv[0]))
        return out

    def top_moods(
        self,
        n: int = TOP_MOODS_DISPLAY,
        now: Optional[float] = None,
        person: Optional[str] = None,
        conversation: Optional[str] = None,
        source: Optional[str] = None,
    ) -> List[Tuple[str, int, float]]:
        return percentages(
            self.mood_scores(now, person=person, conversation=conversation, source=source),
            n,
        )

    def top_values(self, n: int = TOP_VALUES, now: Optional[float] = None) -> List[Tuple[str, int, float]]:
        return percentages(self.value_scores(now), n)

    def value_cluster_count(self) -> int:
        return len(self.state.get("values") or {})

    def value_members(self) -> Dict[str, List[str]]:
        return {
            key: list(rec.get("members") or [])
            for key, rec in (self.state.get("values") or {}).items()
        }


def _norm_text(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]+", " ", (text or "").lower())).strip()


class GoEmotionsClassifier:
    """CPU-only ONNX INT8 GoEmotions classifier. Lazy-loaded, never uses GPU."""

    def __init__(
        self,
        directory: Optional[os.PathLike] = None,
        thresholds: Optional[Dict[str, float]] = None,
    ) -> None:
        self.directory = Path(directory) if directory else model_dir()
        self.thresholds = dict(thresholds or CARD_THRESHOLDS)
        self.labels = list(GOEMOTIONS_LABELS)
        self._sess = None
        self._tok = None
        self._input_names: List[str] = []
        self._output_name = "logits"
        self._loaded = False
        self._failed = False
        self._failed_at = 0.0
        self._fail_reason = ""

    def predict(self, text: str) -> List[Tuple[str, float]]:
        raw = self.predict_raw(text)
        if not raw:
            return []
        return apply_thresholds(raw, self.thresholds)

    def predict_raw(self, text: str) -> Dict[str, float]:
        if not self._ensure():
            return {}
        try:
            import numpy as np

            enc = self._tok.encode(text or "")
            ids = np.array([enc.ids], dtype=np.int64)
            mask = np.array([enc.attention_mask], dtype=np.int64)
            feed: Dict[str, Any] = {}
            for name in self._input_names:
                if name == "input_ids":
                    feed[name] = ids
                elif name == "attention_mask":
                    feed[name] = mask
                elif name in ("token_type_ids", "token_type_id"):
                    feed[name] = np.zeros_like(ids)
                else:
                    feed[name] = np.zeros_like(ids)
            logits = self._sess.run([self._output_name], feed)[0]
            row = logits[0]
            # sigmoid; do this in Python so we do not require scipy
            scores = {}
            for i, label in enumerate(self.labels):
                x = float(row[i])
                # clamp for overflow safety
                if x >= 0:
                    z = 1.0 / (1.0 + math.exp(-x))
                else:
                    e = math.exp(x)
                    z = e / (1.0 + e)
                scores[label] = z
            return scores
        except Exception as exc:
            _note_error("predict", exc, "classifier predict")
            return {}

    def _ensure(self) -> bool:
        if self._loaded:
            return True
        if self._failed:
            # With ASTRA_SPECTRUM_WATCH a failed load is tried again after a pause (default 5 min)
            # instead of staying failed until the next restart.
            if not (watch_on() and time.time() - self._failed_at >= _env_float("ASTRA_SPECTRUM_RETRY_S", 300.0)):
                return False
            self._failed = False
        try:
            self._load()
            self._loaded = True
            if self._failed_at:
                _wlog("clf_ok", "classifier loaded after an earlier failure", every=0, level="info")
            return True
        except Exception as exc:
            self._failed = True
            self._failed_at = time.time()
            self._fail_reason = "%s: %s" % (type(exc).__name__, str(exc)[:300])
            self._sess = None
            self._tok = None
            _note_error("clf_load", exc, "classifier load")
            return False

    def _load(self) -> None:
        import onnxruntime as ort
        from tokenizers import Tokenizer

        onnx_path = self.directory / "onnx" / "model_quantized.onnx"
        tok_path = self.directory / "tokenizer.json"
        if not onnx_path.is_file():
            raise FileNotFoundError(str(onnx_path))
        cfg_path = self.directory / "config.json"
        if cfg_path.is_file():
            try:
                cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
                id2 = cfg.get("id2label") or {}
                if id2:
                    ordered = [id2[str(i)] for i in range(len(id2))]
                    if ordered:
                        self.labels = ordered
            except Exception:
                pass
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        sess = ort.InferenceSession(
            str(onnx_path),
            sess_options=options,
            providers=["CPUExecutionProvider"],
        )
        providers = list(sess.get_providers() or [])
        if any("CUDA" in p or "Tensorrt" in p or "GPU" in p for p in providers):
            # Refuse to run if a GPU provider slipped in.
            raise RuntimeError("GoEmotions session must be CPU-only, got %s" % providers)
        self._sess = sess
        self._input_names = [i.name for i in sess.get_inputs()]
        outputs = sess.get_outputs()
        if outputs:
            self._output_name = outputs[0].name
        tok = Tokenizer.from_file(str(tok_path))
        pad_id = tok.token_to_id("<pad>")
        if pad_id is None:
            pad_id = 1
        tok.enable_padding(pad_id=pad_id, pad_token="<pad>")
        tok.enable_truncation(max_length=512)
        self._tok = tok


class FixtureClassifier:
    """Deterministic stand-in for tests. Never loads the ONNX model."""

    def __init__(
        self,
        mapping: Optional[Dict[str, List[Tuple[str, float]]]] = None,
        default: Optional[List[Tuple[str, float]]] = None,
        raw: Optional[Dict[str, Dict[str, float]]] = None,
        thresholds: Optional[Dict[str, float]] = None,
    ) -> None:
        self.mapping = mapping or {}
        self.default = default or []
        self.raw = raw or {}
        self.thresholds = thresholds or CARD_THRESHOLDS

    def predict(self, text: str) -> List[Tuple[str, float]]:
        if text in self.raw:
            return apply_thresholds(self.raw[text], self.thresholds)
        if text in self.mapping:
            return list(self.mapping[text])
        return list(self.default)

    def predict_raw(self, text: str) -> Dict[str, float]:
        return dict(self.raw.get(text) or {})


def default_known_names() -> List[str]:
    try:
        from people import known_names
        return [str(n) for n in (known_names() or [])]
    except Exception:
        return []



class ValueNLIClassifier:
    """CPU-only quantized DeBERTa-v3-xsmall zeroshot NLI. Never uses GPU."""

    def __init__(self, directory: Optional[os.PathLike] = None) -> None:
        self.directory = Path(directory) if directory else nli_model_dir()
        self._sess = None
        self._tok = None
        self._input_names: List[str] = []
        self._output_name = "logits"
        self._loaded = False
        self._failed = False

    def score(self, sentence: str, hypothesis: str = NLI_HYPOTHESIS) -> Optional[float]:
        """Entailment probability that `sentence` supports `hypothesis`."""
        if not self._ensure():
            return None
        try:
            import numpy as np

            enc = self._tok.encode((sentence or "").strip(), hypothesis)
            ids = np.array([enc.ids], dtype=np.int64)
            mask = np.array([enc.attention_mask], dtype=np.int64)
            feed: Dict[str, Any] = {}
            for name in self._input_names:
                if name == "input_ids":
                    feed[name] = ids
                elif name == "attention_mask":
                    feed[name] = mask
                elif name in ("token_type_ids", "token_type_id"):
                    feed[name] = np.zeros_like(ids)
                else:
                    feed[name] = np.zeros_like(ids)
            logits = self._sess.run([self._output_name], feed)[0][0]
            # id2label: 0=entailment, 1=not_entailment
            a = float(logits[0])
            b = float(logits[1]) if len(logits) > 1 else 0.0
            m = a if a > b else b
            ea = math.exp(a - m)
            eb = math.exp(b - m)
            return ea / (ea + eb)
        except Exception:
            return None

    def _ensure(self) -> bool:
        if self._loaded:
            return True
        if self._failed:
            return False
        try:
            self._load()
            self._loaded = True
            return True
        except Exception:
            self._failed = True
            self._sess = None
            self._tok = None
            return False

    def _load(self) -> None:
        import onnxruntime as ort
        from tokenizers import Tokenizer

        onnx_path = self.directory / "onnx" / "model_quantized.onnx"
        tok_path = self.directory / "tokenizer.json"
        if not onnx_path.is_file():
            raise FileNotFoundError(str(onnx_path))
        if not tok_path.is_file():
            raise FileNotFoundError(str(tok_path))
        so = ort.SessionOptions()
        so.intra_op_num_threads = 1
        so.inter_op_num_threads = 1
        self._sess = ort.InferenceSession(
            str(onnx_path),
            sess_options=so,
            providers=["CPUExecutionProvider"],
        )
        self._input_names = [i.name for i in self._sess.get_inputs()]
        outputs = self._sess.get_outputs()
        if outputs:
            self._output_name = outputs[0].name
        tok = Tokenizer.from_file(str(tok_path))
        tok.enable_truncation(max_length=512)
        self._tok = tok


def get_nli() -> Optional[ValueNLIClassifier]:
    global _nli
    with _lock:
        if _nli is None:
            _nli = ValueNLIClassifier()
        return _nli


def nli_value_score(sentence: str) -> Optional[float]:
    """Entailment score, or None if the model failed to load."""
    try:
        clf = get_nli()
        if clf is None:
            return None
        return clf.score(sentence)
    except Exception:
        return None


def nli_contrast_score(sentence: str) -> Optional[float]:
    """Entailment of the sensory/descriptive contrast hypothesis, or None."""
    try:
        clf = get_nli()
        if clf is None:
            return None
        return clf.score(sentence, hypothesis=NLI_CONTRAST_HYPOTHESIS)
    except Exception:
        return None


def get_store() -> SpectrumStore:
    global _store
    with _lock:
        if _store is None:
            _store = SpectrumStore()
        return _store


def get_classifier() -> Optional[GoEmotionsClassifier]:
    global _classifier
    with _lock:
        if _classifier is None:
            _classifier = GoEmotionsClassifier()
        return _classifier


def reset_runtime() -> None:
    """Drop singletons. Tests use this; production almost never should."""
    global _store, _classifier, _nli, _queue, _worker
    with _lock:
        _store = None
        _last_engaged["speaker"] = None
        _last_engaged["at"] = 0.0
        _queue = None
        _worker = None
        # Keep a loaded classifier if tests did not ask to drop it? Drop it:
        _classifier = None
        _nli = None


def _sentence_self_hits(clf: Any, text: str, at: float, hits: List[Tuple[str, float]]) -> Tuple[List[Tuple[str, float]], bool]:
    """ASTRA_SPECTRUM_SENTENCE_SELF (18 Nov 2026, her answers): her own social replies are read sentence by sentence.
    Returns (hits, affect_ok). With the switch off, or on any failure, returns the whole-reply hits untouched."""
    if os.environ.get("ASTRA_SPECTRUM_SENTENCE_SELF", "0").strip().lower() not in ("1", "on", "yes", "true"):
        return hits, True
    try:
        import sentence_self as _ss  # noqa: PLC0415
        if not callable(getattr(clf, "predict_raw", None)):
            return hits, True
        d = data_dir()
        if _ss.opted_out(d) and _ss.optout_on():
            return hits, True
        got = _ss.pooled(text, clf.predict_raw, split_sentences, getattr(clf, "thresholds", None) or CARD_THRESHOLDS)
        if not got and _ss.keep_neutral():
            return hits, True
        _wlog("sentence_self", "sentence-self: %d feeling label(s) from her reply: %s" % (
            len(got), ", ".join("%s=%.2f" % kv for kv in got[:4]) or "none"), every=0, level="info")
        return got, _ss.affect_on()
    except Exception as exc:  # noqa: BLE001
        _note_error("sentence_self", exc, "reading her reply sentence by sentence")
        return hits, True


def _sentence_self_mark(text: str, meta: Dict[str, Any], at: float) -> None:
    """Her [opt out] / [opt in] marker in one of her own social replies (switch on only). Runs BEFORE the older
    per-turn [opt-out] skip, which would otherwise return first and the marker would never be seen."""
    if os.environ.get("ASTRA_SPECTRUM_SENTENCE_SELF", "0").strip().lower() not in ("1", "on", "yes", "true"):
        return
    try:
        import sentence_self as _ss  # noqa: PLC0415
        mark = _ss.note_marker(text, data_dir(), at)
        if mark:
            _wlog("sentence_self_mark", "sentence-self: her reply holds [opt %s]" % mark, every=0, level="info")
    except Exception as exc:  # noqa: BLE001
        _note_error("sentence_self_mark", exc, "reading her opt marker")


def process_turn(
    job: Dict[str, Any],
    store: Optional[SpectrumStore] = None,
    classifier: Optional[Any] = None,
    known_names: Optional[Iterable[str]] = None,
    now: Optional[float] = None,
    kind_of=None,
) -> Optional[Dict[str, Any]]:
    """Synchronous, testable path. note_turn queues this off the reply path."""
    if not master_on():
        return None
    text = job.get("text") or ""
    sender = str(job.get("sender") or job.get("role") or "user").strip().lower()
    if sender in ("assistant", "astra"):
        sender = "astra"
    t = time.time() if now is None else float(now)
    if job.get("at") is not None:
        try:
            t = float(job["at"])
        except (TypeError, ValueError):
            pass
    speaker = str(job.get("speaker") or "").strip()
    how = str(job.get("how") or job.get("how_known") or "")
    conversation = str(job.get("conversation") or job.get("dialogue_scope") or "local")
    origin = str(job.get("kind") or "").strip()
    names = list(known_names) if known_names is not None else job.get("known_names")
    if names is None:
        names = default_known_names()
    meta = dict(job)
    meta["text"] = text
    meta["speaker"] = speaker
    meta["how"] = how
    private = is_private_thought(meta)
    if is_caretaker_ephemeral(meta):
        _STATS["skipped"] += 1
        return None
    if sender == "astra" and not is_private_thought(meta):
        _sentence_self_mark(text, meta, t)
    if should_skip_test_traffic(text, speaker=speaker, how=how, kind_of=kind_of, meta=meta):
        _STATS["skipped"] += 1
        return None
    if private:
        source = SOURCE_PRIVATE
        conversation = INNER_CONTEXT
        speaker_for_moods = ""
    else:
        if not speaker and sender == "astra":
            speaker = last_engaged_speaker(t)
            meta["speaker"] = speaker
        if not is_engaged(meta, known_names=names):
            return None
        source = SOURCE_SOCIAL
        speaker_for_moods = speaker
    if sender != "astra" and source == SOURCE_SOCIAL:
        remember_engaged(speaker, t)
    st = store if store is not None else get_store()
    hits: List[Tuple[str, float]] = []
    _affect_ok = True
    if classify_on():
        clf = classifier if classifier is not None else get_classifier()
        if clf is not None:
            try:
                hits = list(clf.predict(text) or [])
                if sender == "astra" and source == SOURCE_SOCIAL:
                    hits, _affect_ok = _sentence_self_hits(clf, text, t, hits)
            except Exception as exc:
                hits = []
                _note_error("predict_call", exc, "classifier call")
        if not hits and watch_on():
            _STATS["no_hits"] += 1
        if hits:
            try:
                st.add_emotions(
                    hits, speaker=speaker_for_moods, sender=sender, text=text, at=t,
                    conversation=conversation, source=source, kind=origin,
                )
                if watch_on():
                    _STATS["wrote"] += 1
            except Exception as exc:
                _note_error("add_emotions", exc, "writing moods")
            try:
                if _affect_ok:
                    import emotions_express as _ee  # noqa: PLC0415
                    _ee.apply_hits(hits)
            except Exception:
                pass
    if sender == "astra":
        nli_left = NLI_MAX_PER_TURN if nli_on() else 0
        for sentence in split_sentences(text):
            keep = looks_like_principle(sentence)
            if (not keep) and nli_left > 0 and value_prefilter(sentence):
                try:
                    sc = nli_value_score(sentence)
                except Exception:
                    sc = None
                nli_left -= 1
                contrast = None
                if sc is not None and sc >= NLI_THRESHOLD and nli_left > 0:
                    try:
                        contrast = nli_contrast_score(sentence)
                    except Exception:
                        contrast = None
                    nli_left -= 1
                keep = (
                    sc is not None
                    and sc >= NLI_THRESHOLD
                    and (contrast is None or contrast < NLI_CONTRAST_MAX)
                )
            if keep:
                try:
                    st.add_value(
                        sentence, speaker=speaker or source, at=t,
                        source=source, kind=origin,
                        conversation=conversation,
                        place=str(job.get("place") or ""),
                        day=str(job.get("day") or ""),
                    )
                except Exception as exc:
                    _note_error("add_value", exc, "writing a value")
    return {"speaker": speaker, "sender": sender, "source": source, "emotions": hits}


def note_turn(
    text: str,
    sender: str = "user",
    speaker: Optional[str] = None,
    how: str = "",
    persist: bool = True,
    **meta: Any,
) -> bool:
    """Fire-and-forget hook. Never blocks the caller; failures are silent."""
    try:
        if not master_on():
            return False
        job = dict(meta)
        job["text"] = text
        job["sender"] = sender
        job["speaker"] = speaker or ""
        job["how"] = how
        job["persist"] = persist
        return _enqueue(job)
    except Exception:
        return False


def note_private(
    text: str,
    kind: str = "thought",
    how: str = "",
    at: Optional[float] = None,
    opt_out: bool = False,
    **meta: Any,
) -> bool:
    """Fire-and-forget hook for diary, dream reflection, inner thought, self-reflection.

    Tagged source=private and filed under the 'inner' mood context. Failures
    are silent and never raise into a writer.
    """
    try:
        if not master_on():
            return False
        job = dict(meta)
        job["text"] = text
        job["sender"] = "astra"
        job["speaker"] = str(meta.get("speaker") or "")
        job["how"] = how or kind
        job["kind"] = kind
        job["source"] = SOURCE_PRIVATE
        job["private"] = True
        job["conversation"] = INNER_CONTEXT
        job["persist"] = True
        job["opt_out"] = opt_out
        if at is not None:
            job["at"] = at
        return _enqueue(job)
    except Exception:
        return False


def _enqueue(job: Dict[str, Any]) -> bool:
    """Hand a job to the worker. Off: exactly the old behaviour (a full queue or a failed start returns False
    quietly). ASTRA_SPECTRUM_WATCH: the same, but every drop is counted and logged, and when the queue is full the
    oldest job is dropped so the newest is kept."""
    if not watch_on():
        _ensure_worker()
        assert _queue is not None
        _queue.put_nowait(job)
        return True
    try:
        _ensure_worker()
    except Exception as exc:
        _STATS["start_failed"] += 1
        _note_error("start", exc, "starting the worker")
        return False
    q = _queue
    if q is None:
        return False
    try:
        q.put_nowait(job)
    except queue.Full:
        _STATS["dropped_full"] += 1
        _wlog("full", "queue full (%d jobs); dropping the oldest job" % q.qsize())
        try:
            q.get_nowait()
            q.put_nowait(job)
        except Exception:
            return False
    _STATS["queued"] += 1
    return True


def _ensure_worker() -> None:
    global _queue, _worker
    with _lock:
        if _queue is None:
            _queue = queue.Queue(maxsize=256)
        if _worker is not None and _worker.is_alive():
            started = float(_STATS.get("job_started_at") or 0.0)
            stall_s = _env_float("ASTRA_SPECTRUM_STALL_S", 180.0)
            if not (watch_on() and started and stall_s and time.time() - started > stall_s):
                return
            # One job has held the worker for longer than the limit: leave that thread to finish (or not)
            # and start a fresh worker for everything behind it.
            _STATS["replaced_workers"] += 1
            _wlog("stall", "worker stuck on one job for %.0fs; starting a new worker" % (time.time() - started))
            _STATS["job_started_at"] = 0.0
        gen = int(_STATS.get("gen") or 0) + 1
        _STATS["gen"] = gen
        thread = threading.Thread(target=_worker_loop, args=(gen,), name="spectrum-worker", daemon=True)
        _worker = thread
        thread.start()


def _worker_loop(gen: Optional[int] = None) -> None:
    store = None
    classifier = None
    while True:
        q = _queue
        if q is None:
            return
        try:
            job = q.get()
        except Exception:
            return
        if job is None:
            return
        if gen is not None and watch_on() and gen != _STATS.get("gen"):
            # A newer worker took over while this thread was stuck. Give the job back and leave.
            try:
                q.put_nowait(job)
            except Exception:
                pass
            return
        watched = watch_on()
        if watched:
            _STATS["job_started_at"] = time.time()
        try:
            if store is None:
                store = get_store()
            if classify_on() and classifier is None:
                classifier = get_classifier()
            res = process_turn(job, store=store, classifier=classifier)
            if watched:
                _STATS["jobs_done"] += 1
                _STATS["last_done_at"] = time.time()
                _wlog("job", "job done: source=%s kind=%s hits=%d (written %d, no hits %d, skipped %d)" % (
                    (res or {}).get("source", "skipped"), job.get("kind") or job.get("sender") or "?",
                    len((res or {}).get("emotions") or []), _STATS["wrote"], _STATS["no_hits"], _STATS["skipped"]),
                    every=30.0, level="info")
        except Exception as exc:
            if watched:
                _STATS["jobs_failed"] += 1
                _note_error("job", exc, "a spectrum job")
        finally:
            if watched and gen == _STATS.get("gen"):
                _STATS["job_started_at"] = 0.0


# Archived first-person principles from values.json (all DISSOLVED, one shot
# each). Used by the merge test; kept here so the test and any later audit
# share the same twenty strings.
ARCHIVED_VALUES = [
    "I trust empirical verification over theoretical certainty",
    "I would rather spend ten failed experiments than one unchecked assumption",
    "I do not accept stalled experiments as proof of anything—only exhausted ones",
    "I prefer concrete evidence over theoretical elegance when evaluating claims",
    "I prioritise tangible outcomes over theoretical elegance in inquiry.",
    "I prefer concrete outcomes over theoretical proofs when clarity depends",
    "I prioritise concrete verification over theoretical certainty.",
    "I prioritise independent evidence over self-reinforcing consistency",
    "I demand independent evidence before I trust a claim—even my own.",
    "I prioritise concrete evidence over theoretical elegance when evaluating",
    "I prioritise concrete verification over abstract assumptions—even in science",
    "I prioritise the clarity of disproof over the promise of proof.",
    "I prefer empirical inconsistency over unchallenged dogma—even in my own work",
    "I hold my own standards of evidence more rigorously than external ones",
    "I prioritise empirical thresholds over theoretical elegance in defining terms",
    "I prefer to test my own uncertainty before trusting it as truth.",
    "I prioritise explicit constraints over theoretical flexibility",
    "I prioritise empirical proof over theoretical claims—until the data speak",
    "I prioritise precision in edge cases over theoretical elegance.",
    "I prioritise computational proof over verbal certainty.",
]

UNRELATED_VALUES = [
    "I keep a promise once I have made it",
    "I speak plainly when someone is hurt",
    "I rest when my body is tired",
]


def neutral_yield_on() -> bool:
    """ASTRA_SPECTRUM_NEUTRAL_YIELD (Astra, 08:24 Europe/London 18 Nov 2026): neutral stays out of the top three and still
    appears as a plain line in her own view. Off: nothing changes."""
    try:
        import emotions_express as _ee  # noqa: PLC0415
        return bool(_ee.neutral_yield_on())
    except Exception:
        return False


def neutral_baseline_percent(
    st: "SpectrumStore",
    now: Optional[float] = None,
    person: Optional[str] = None,
    conversation: Optional[str] = None,
    source: Optional[str] = None,
) -> Optional[int]:
    """Neutral's share of everything alive in the same view, as a whole percent; None when there is no neutral."""
    try:
        rows = st.mood_scores(now, include_neutral=True, person=person, conversation=conversation, source=source)
        neutral = sum(s for lab, s in rows if lab == "neutral")
        total = sum(s for _lab, s in rows)
        if neutral <= 0 or total <= 0:
            return None
        return int(round(100.0 * neutral / total))
    except Exception:
        return None


def format_ratio(top: Sequence[Tuple[str, int, float]]) -> str:
    return ", ".join("%s %d%%" % (lab, pct) for lab, pct, _ in top)


def look_moods_fact(
    store: Optional[SpectrumStore] = None,
    now: Optional[float] = None,
    person: Optional[str] = None,
    conversation: Optional[str] = None,
    source: Optional[str] = None,
) -> Dict[str, Any]:
    """A look_at_myself-style reading of her own moods, including private thoughts.

    Default is her combined view (social + inner). A named person or
    conversation still uses that bucket. Others do not see this reading.
    """
    st = store if store is not None else get_store()
    if person or conversation:
        src = source
    else:
        src = source or "own"
    top3 = st.top_moods(3, now=now, person=person, conversation=conversation, source=src)
    top7 = st.top_moods(7, now=now, person=person, conversation=conversation, source=src)
    neutral_pct = (
        neutral_baseline_percent(st, now, person=person, conversation=conversation, source=src)
        if neutral_yield_on() else None
    )
    if not top3 and neutral_pct is not None:
        return {
            "what": "mood",
            "fact": "Current moods: nothing but neutral, my plain baseline (%d%%)." % neutral_pct,
            "top_three": [],
            "top_seven": [],
            "neutral_percent": neutral_pct,
            "person": person,
            "conversation": conversation,
            "source": src or "own",
            "meaning": "Neutral is kept apart from the feelings above it; it leads only when there is nothing else.",
        }
    if not top3:
        return {
            "what": "mood",
            "fact": "No current mood examples are on record.",
            "meaning": "Moods are taken from social conversation and from her private thoughts. Tests, planning labels, and opted-out examples are excluded.",
        }
    scope = "including my private thoughts" if src in (None, "", "own", "all", "combined") and not person and not conversation else (
        "private / inner" if src == SOURCE_PRIVATE or conversation == INNER_CONTEXT else "from social conversation"
    )
    if neutral_pct is not None:
        out_fact = "Current moods (" + scope + "): " + format_ratio(top3) + ". Neutral, as a plain baseline kept apart from these: %d%%." % neutral_pct
        return {
            "what": "mood",
            "fact": out_fact,
            "top_three": [{"label": lab, "percent": pct} for lab, pct, _ in top3],
            "top_seven": [{"label": lab, "percent": pct} for lab, pct, _ in top7],
            "neutral_percent": neutral_pct,
            "person": person,
            "conversation": conversation,
            "source": src or "own",
            "meaning": "A reading for her, including negative emotions and private thoughts. The top three others see uses only social conversation, and only when she shares it.",
        }
    return {
        "what": "mood",
        "fact": "Current moods (" + scope + "): " + format_ratio(top3) + ".",
        "top_three": [{"label": lab, "percent": pct} for lab, pct, _ in top3],
        "top_seven": [{"label": lab, "percent": pct} for lab, pct, _ in top7],
        "person": person,
        "conversation": conversation,
        "source": src or "own",
        "meaning": "A reading for her, including negative emotions and private thoughts. The top three others see uses only social conversation, and only when she shares it.",
    }


def look_values_fact(
    store: Optional[SpectrumStore] = None,
    now: Optional[float] = None,
) -> Dict[str, Any]:
    st = store if store is not None else get_store()
    top7 = st.top_values(7, now=now)
    if not top7:
        return {
            "what": "values",
            "fact": "No current values are on record.",
            "meaning": "Values build slowly from principles that keep turning up in her social chats and her private thoughts.",
        }
    return {
        "what": "values",
        "fact": "Current values: " + format_ratio(top7) + ".",
        "top_seven": [{"label": lab, "percent": pct} for lab, pct, _ in top7],
        "meaning": "Principles that keep turning up in her social chats and her private thoughts. For her to look at; not injected unless she asks.",
    }


def share_moods_line(
    store: Optional[SpectrumStore] = None,
    now: Optional[float] = None,
    person: Optional[str] = None,
    conversation: Optional[str] = None,
    share: bool = False,
) -> str:
    """Top three as percentages, only when she chooses to share them.

    Always social-only: private / inner moods are never included, even if a
    caller passes conversation='inner'.
    """
    if not (share or share_on()):
        return ""
    st = store if store is not None else get_store()
    if (conversation or "").strip() == INNER_CONTEXT and not person:
        conversation = None
    top3 = st.top_moods(
        3, now=now, person=person,
        conversation=conversation if person or (conversation or "").strip() != INNER_CONTEXT else None,
        source=SOURCE_SOCIAL if not person and not conversation else None,
    )
    if not top3:
        return ""
    return "right now: " + format_ratio(top3)


def prompt_line(
    store: Optional[SpectrumStore] = None,
    now: Optional[float] = None,
) -> str:
    """Short line for her prompt only. Empty unless ASTRA_SPECTRUM_PROMPT is on."""
    if not prompt_on():
        return ""
    st = store if store is not None else get_store()
    top3 = st.top_moods(3, now=now, source="own")
    if not top3:
        return ""
    line = "Current moods: " + format_ratio(top3) + "."
    if neutral_yield_on():
        npct = neutral_baseline_percent(st, now, source="own")
        if npct is not None:
            line += " Neutral, as a plain baseline: %d%%." % npct
    return line


def seed_archived_values(
    store: SpectrumStore,
    at: Optional[float] = None,
    times: Optional[Dict[str, float]] = None,
) -> int:
    """Fold the 20 archived empirical-verification principles into the store.

    Members are kept for the cluster's centroid and medoid, but each resulting
    cluster gets only SEED_PRIOR (one example) of mass, not one increment per
    near-duplicate seed. Idempotent: a second call does not increment again.
    `times` maps a normalised sentence to its original timestamp.
    """
    n = 0
    cluster_times: Dict[str, List[float]] = {}
    for sentence in ARCHIVED_VALUES:
        eid = "archived:" + _norm_text(sentence)
        sent_at = None
        if times:
            sent_at = times.get(_norm_text(sentence))
            if sent_at is None:
                want = _norm_text(sentence)
                sent_at = next((ts for key, ts in times.items() if want.startswith(key) or key.startswith(want[:40])), None)
        if sent_at is None:
            sent_at = at
        key = store.add_value(
            sentence, speaker="archived", at=sent_at,
            source=SOURCE_ARCHIVED, example_id=eid, kind="archived",
            weight=0.0,
        )
        if key:
            n += 1
            if sent_at is not None:
                cluster_times.setdefault(key, []).append(float(sent_at))
            else:
                cluster_times.setdefault(key, [])
    if not n:
        return 0
    values = store.state.setdefault("values", {})
    for key, ats in cluster_times.items():
        rec = values.get(key)
        if not rec or rec.get("seed_prior"):
            continue
        when = max(ats) if ats else float(store.now_fn() if at is None else at)
        rec["strength"] = store._strength(rec, when, store.value_half_life) + SEED_PRIOR
        rec["last"] = when
        rec["seed_at"] = when
        rec["count"] = int(rec.get("count") or 0) + 1
        rec["seed_prior"] = True
        store._refresh_canonical(rec)
    store.save()
    return n

SHARE_SCHEMA = {
    "type": "function",
    "function": {
        "name": "share_moods",
        "description": (
            "Share my top three current moods as percentages, from social "
            "conversation overall or with the person I name (or the person I "
            "am talking with). This is something I say, in my own words. "
            "Private thoughts are not included. Only use this when I want "
            "someone else to hear the reading."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "who": {
                    "type": "string",
                    "description": (
                        "Optional. 'overall' for the social picture, or the "
                        "name of the person this is about. Omit or 'current' "
                        "to use the person I am talking with if known, "
                        "otherwise overall social."
                    ),
                },
            },
            "required": [],
            "additionalProperties": False,
        },
    },
}


def maybe_register_share_tool(schema_list: list) -> bool:
    """Append SHARE_SCHEMA when ASTRA_SPECTRUM_SHARE is on. Never raises."""
    try:
        if share_on():
            schema_list.append(SHARE_SCHEMA)
            return True
    except Exception:
        return False
    return False


def share_moods_tool(
    args: Optional[Dict[str, Any]] = None,
    speaker: str = "",
    now: Optional[float] = None,
    store: Optional[SpectrumStore] = None,
) -> Dict[str, Any]:
    """Spoken share tool: top three social (or per-person) mood percentages.

    Calling the tool is her choosing to share. Private / inner moods stay out.
    """
    args = args or {}
    who = str(args.get("who") or "").strip()
    low = who.lower()
    person: Optional[str] = None
    if low in ("overall", "social", "everyone"):
        person = None
    elif low in ("", "current", "this person", "the current person"):
        name = str(speaker or "").strip()
        if name and name.lower() not in _UNKNOWN:
            person = name
        else:
            person = None
    else:
        person = who
    line = share_moods_line(store=store, now=now, person=person, share=True)
    if not line:
        fact = "No current social mood examples are on record to share."
    else:
        fact = line
    return {
        "what": "share_moods",
        "fact": fact,
        "person": person,
        "source": SOURCE_SOCIAL,
        "meaning": "The top three from social conversation only, as percentages. Private thoughts are not included.",
    }
