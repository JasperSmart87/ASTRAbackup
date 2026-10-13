"""astra_voice.stt - speech to text for the call: one worker, one model, one gate.

Why this is not just ears.py again (C:/Astra/ASTRA-main/ears.py):
  * ears.py serves ONE microphone; a call has several people, and every
    segment arrives tagged with a Discord account id that must survive the
    queue (Transcript.user_id). Who is talking is Discord's job, not ours.
  * ears.py's junk filter is inert. It reads
        info.language != "en" or info.language_probability < 0.6
    but she forces language="en", and faster-whisper then reports
    language_probability = 1 without looking at the audio
    (faster_whisper/transcribe.py, the `else:` branch after `if language is
    None`, 1.2.1). So nothing is ever filtered there, and Whisper's habit of
    inventing "Thank you." out of noise would reach her mind as a person
    speaking. The gate below judges the decode itself (no_speech_prob,
    avg_logprob, compression ratio, repetition, known silence phrases, the
    name prompt echoed back, a minimum word count) instead.
  * One decode thread. The machine has ~2 GB of free RAM and a 3B model that
    must keep every bit of VRAM; two parallel Whisper decodes would double the
    memory for no latency gain once three people talk at once. The queue is
    bounded. The integrated runtime uses per-account round robin; overflow
    takes an excess segment from the most represented account or refuses the
    incoming one, preserving each account's first waiting segment. Both the
    gap and a metadata-only loss notification record what was lost.
  * Nothing here downloads anything. The model is loaded from the local HF
    cache snapshot she already uses (Systran/faster-whisper-base) with
    local_files_only=True, so a missing model is a loud FileNotFoundError at
    start(), never a silent 150 MB fetch in the middle of a call.

Never raises into the caller's thread: submit() cannot fail, a decode error is
counted and the worker carries on, a raising on_transcript callback is logged
and the worker carries on.
"""
from __future__ import annotations

import collections
import dataclasses
import glob
import logging
import os
import re
import threading
import time
import zlib
from typing import Callable, Iterable, List, Optional, Sequence

import numpy as np

log = logging.getLogger("astra_voice.stt")

HER_NAME = "Astra"
DEFAULT_MODEL = "base"          # the model she hears with (main.py: base, int8, cpu)
SAMPLE_RATE = 16000


# --------------------------------------------------------------------------
# Transcript
# --------------------------------------------------------------------------

@dataclasses.dataclass
class Transcript:
    """One accepted utterance of one person.

    The first seven fields are the agreed interface (positional order matters:
    calllog and tests may build one positionally). The rest are optional extras
    with defaults, so a consumer that only knows the first seven still works.
    """
    user_id: int
    text: str
    start: float
    end: float
    avg_logprob: float
    no_speech_prob: float
    # Segments lost since the previous transcript was delivered: overflowed out
    # of the queue (oldest first) or failed to decode. NOT segments the gate
    # rejected as non-speech - those are not lost speech. Counts anyone's
    # segments, because the gap is in the call's timeline, not one person's.
    dropped_before: int = 0
    overlapped: bool = False        # copied from the Segment: someone else talked at once
    clipped: bool = False           # copied from the Segment: hit the segmenter's length cap
    compression_ratio: float = 0.0
    decode_ms: float = 0.0
    wait_ms: float = 0.0            # time the segment sat in the queue


# --------------------------------------------------------------------------
# Finding the model (never downloads)
# --------------------------------------------------------------------------

def _hf_hub_dirs() -> List[str]:
    out = []
    for env in ("HF_HUB_CACHE", "HUGGINGFACE_HUB_CACHE"):
        v = os.environ.get(env, "").strip()
        if v:
            out.append(v)
    home = os.environ.get("HF_HOME", "").strip()
    if home:
        out.append(os.path.join(home, "hub"))
    out.append(os.path.join(os.path.expanduser("~"), ".cache", "huggingface", "hub"))
    seen, uniq = set(), []
    for d in out:
        k = os.path.normcase(os.path.abspath(d))
        if k not in seen:
            seen.add(k)
            uniq.append(d)
    return uniq


def resolve_whisper_model(model_dir_or_name: str = DEFAULT_MODEL) -> str:
    """Return a local directory holding a faster-whisper model.bin.

    Accepts a directory path (used as given) or a size name such as "base",
    which is looked up in the local HF cache as Systran/faster-whisper-<name>
    (or "org/repo" for a full repo id). Raises FileNotFoundError when it is not
    there. It never calls the network: a wrong name must fail loudly at start,
    not download 150 MB while people are talking.
    """
    spec = str(model_dir_or_name or "").strip()
    if not spec or spec == DEFAULT_MODEL:
        # the caller took the default: $ASTRA_VOICE_STT_MODEL may name another model.  `--check` reads this
        # variable, and the transcriber did not (review of 2026-10-05), so it could say yes about one model
        # while the call heard with another.
        spec = os.environ.get("ASTRA_VOICE_STT_MODEL", "").strip() or DEFAULT_MODEL
    if os.path.isdir(spec):
        if os.path.isfile(os.path.join(spec, "model.bin")):
            return spec
        raise FileNotFoundError("no model.bin in " + spec)
    repo = spec.replace("/", "--") if "/" in spec else "Systran--faster-whisper-" + spec
    tried = []
    for hub in _hf_hub_dirs():
        pattern = os.path.join(hub, "models--" + repo, "snapshots", "*")
        tried.append(pattern)
        snaps = [d for d in glob.glob(pattern) if os.path.isfile(os.path.join(d, "model.bin"))]
        if snaps:
            snaps.sort(key=os.path.getmtime, reverse=True)
            return snaps[0]
    raise FileNotFoundError(
        "Whisper model %r not found locally (looked for %s). astra_voice never "
        "downloads models; copy it into the HF cache or pass a directory." % (spec, "; ".join(tried)))


# --------------------------------------------------------------------------
# The name prompt
# --------------------------------------------------------------------------

def _clean_name(name) -> str:
    s = "".join(c for c in str(name or "") if c.isalnum() or c in " .'-")
    return " ".join(s.split())[:24].strip(" .-'")


# People on this call whose names are always worth priming. Used only when the
# roster names nobody but her (see prompt_names).
DEFAULT_COMPANIONS = ("Jasper",)


def prompt_names(names: Iterable[str] = (), her_name: str = HER_NAME,
                 companions: Sequence[str] = DEFAULT_COMPANIONS,
                 max_names: int = 12, max_chars: int = 160) -> List[str]:
    """The names that go into the prompt: hers first, then everyone present."""
    def clean_all(seq):
        seen, out = set(), []
        for n in seq:
            c = _clean_name(n)
            k = c.casefold()
            if c and k not in seen:
                seen.add(k)
                out.append(c)
        return out
    her = clean_all([her_name])
    others = [n for n in clean_all(names or []) if n.casefold() != (her[0].casefold() if her else "")]
    if not others:
        # Measured: with only "Hey Astra." as the prompt she was written correctly
        # 75/84 times, with a second distinct name 84/84 - the pattern needs at
        # least two names, and repeating hers ("Hey Astra. Hey Astra.") is worse
        # than one (57/84: Whisper starts dropping the name from the utterance).
        others = [n for n in clean_all(companions) if not her or n.casefold() != her[0].casefold()]
    out = (her + others)[:max_names]
    while len(out) > 1 and len(" ".join("Hey %s." % n for n in out)) > max_chars:
        out.pop()
    return out


def build_prompt(names: Iterable[str] = (), her_name: str = HER_NAME,
                 companions: Sequence[str] = DEFAULT_COMPANIONS,
                 max_names: int = 12, max_chars: int = 160) -> str:
    """The initial_prompt: "Hey Astra. Hey Jasper. Hey Morgan."

    Why this exact shape (all on her own Piper voice through Opus 64k, base int8,
    beam 1, 2026-10-05; "recall" = her name written as Astra):
      no prompt                       27% (23/84)   0% on "Hey Astra, ..." (0/54)
      "Astra, Jasper, Morgan."        93% (78/84)  59% on "Hey Astra, ..." (32/54)
      "Hello Astra. Hello Jasper. .." 96% (81/84)  87% (47/54)
      "Hey Astra. Hey Jasper. Hey Morgan."  99% (83/84)  98% (53/54)   <- used
    "Hey Astra" is how people call her, and without the prompt Whisper hears it
    as "He asked her" or "Hey, Astor": a glossary-style prompt does not fix that,
    one that has the same shape as the speech does. The earlier bake-off
    (2026-09-19) found the same lever with "Astra.": 31/32 against 19/32.
    The people present ride along because Whisper also spells "Morgan" and
    "Jasper" better after seeing them. Bounded on purpose: a long prompt costs
    decode time and makes Whisper repeat it on near-silence (the gate catches that).
    """
    out = prompt_names(names, her_name, companions, max_names, max_chars)
    return " ".join("Hey %s." % n for n in out)


# --------------------------------------------------------------------------
# The hallucination gate (pure functions: no model, no threads)
# --------------------------------------------------------------------------

@dataclasses.dataclass(frozen=True)
class GateConfig:
    # Whisper's own skip thresholds (no_speech 0.6, avg_logprob -1.0, compression
    # 2.4). faster-whisper applies the first two only together; here either one
    # alone rejects a segment, because by the time text reaches the gate the VAD
    # has already said "there is speech", so a segment that Whisper itself scores
    # as probably-not-speech or as a failed decode is not worth her attention.
    # A miss costs one repeated sentence; a hallucination costs a reply to nobody.
    max_no_speech_prob: float = 0.6
    min_avg_logprob: float = -1.0
    max_compression_ratio: float = 2.4
    min_words: int = 2
    # A single word is accepted only when it is a name or a turn-taking word AND
    # the decode was confident: "you" / "so" / "bye" are Whisper's favourite
    # inventions on breath and room noise.
    #
    # -1.0 and -0.9 (were -0.6 and -0.5), moved on the audio review of 2026-10-05:
    # base int8 scores a CORRECT one- or two-word reply low because there is so
    # little to average over. 10 short phrases x 7 voices x 3 levels = 210 clean
    # utterances: Whisper wrote the right text in 18-21 of 21 for every phrase, yet
    # the old floors kept only 120 of 210 (57%): "Yes." 5/21, "No." 4/21, "Okay."
    # 2/21, "Astra?" 4/21, "Hey Astra." 7/21 (median avg_logprob -0.5 to -0.7), at
    # any level (loud and clean failed too). The same recorded decodes through
    # these floors keep 194 of 210 (92%) and still give 0 junk rows from 120 junk
    # segments over 27 minutes of synthesized non-speech, and 0 of 62 junk decodes
    # with the VAD switched OFF (they are "Hey. Hey. Hey." loops and a lone
    # "Hey." near -1.2, below the one-word floor). Synthetic voices: re-read
    # Transcriber.stats()["gate_reasons"] on the first real call before trusting it.
    one_word_min_logprob: float = -1.0
    one_word_max_no_speech: float = 0.3
    # "Thank you." and friends are dropped only when the decode was shaky: a
    # confident "Thank you." after she answered is real and matters.
    weak_no_speech_prob: float = 0.3
    weak_avg_logprob: float = -0.9
    # Silero kept less than this much speech: a click, not a word.
    min_vad_speech_s: float = 0.15
    # Segments shorter than this are not decoded at all.
    min_audio_s: float = 0.25
    # Peak below this (about -80 dBFS) is digital silence: skip the decode.
    silent_peak: float = 1e-4


_WORD_RE = re.compile(r"[A-Za-z0-9]+(?:'[A-Za-z]+)*")
# Whisper writes sounds as [MUSIC], (laughs), *sigh*, and music notes. They are
# annotations, not words anybody said to her.
_ANNOT_RE = re.compile(r"\[[^\]]*\]|\([^)]*\)|\*[^*]*\*")
_NOTES = "".join(chr(c) for c in (0x266A, 0x266B, 0x266C))

# Normalised whole-utterance phrases Whisper emits over silence and noise
# (training data was subtitled video). Dropped only when the decode was weak,
# except the two subtitle credits, which no one says in a call.
_HALLUCINATION_PHRASES = frozenset([
    "thank you", "thanks", "thank you very much", "thank you so much",
    "thanks for watching", "thank you for watching", "thank you so much for watching",
    "please subscribe", "like and subscribe", "please like and subscribe",
    "bye", "bye bye", "goodbye", "see you next time", "see you in the next video",
    "see you later", "the end", "you", "so", "oh", "uh", "um", "hmm", "mm",
    "i'm sorry", "okay", "ok",
])
_ALWAYS_BAD_SUBSTRINGS = ("amara org", "subtitles by", "subtitled by", "transcribed by")
_WEAK_SUBSTRINGS = ("for watching", "subscribe to", "subscribe")

# One-word replies that are real in a conversation (given a confident decode).
_ONE_WORD_OK = frozenset([
    "yes", "no", "yeah", "yep", "nope", "okay", "ok", "hello", "hi", "hey",
    "thanks", "sorry", "sure", "right", "stop", "wait", "what", "why", "how",
    "really", "please", "bye", "goodbye", "goodnight", "morning", "cheers",
    "pardon", "again", "hmm", "maybe", "exactly", "correct",
])


def count_words(text: str) -> int:
    return len(_WORD_RE.findall(text or ""))


def _norm_words(text: str) -> List[str]:
    return [w.lower() for w in _WORD_RE.findall((text or "").replace(chr(0x2019), "'"))]


def strip_annotations(text: str) -> str:
    s = _ANNOT_RE.sub(" ", text or "")
    for ch in _NOTES:
        s = s.replace(ch, " ")
    return " ".join(s.split())


def _is_repetitive(words: Sequence[str]) -> bool:
    """A loop: one word 5+ times in a row, or a 2-10 word phrase 3+ times in a row.

    Whisper's classic failure on noise is "I'm not a bad guy. I'm not a bad guy.
    ..." (six words, measured on a keyboard-noise clip), so phrases are not capped
    at two or three words."""
    n = len(words)
    run = 1
    for i in range(1, n):
        run = run + 1 if words[i] == words[i - 1] else 1
        if run >= 5:
            return True
    for k in range(2, 11):
        if n < 3 * k:
            continue
        for i in range(0, n - 3 * k + 1):
            a = words[i:i + k]
            if a == words[i + k:i + 2 * k] == words[i + 2 * k:i + 3 * k]:
                return True
    return False


def _non_latin_fraction(text: str) -> float:
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return 0.0
    return sum(1 for c in letters if ord(c) > 0x024F) / float(len(letters))


@dataclasses.dataclass
class GateResult:
    text: Optional[str]                # None = rejected
    reason: Optional[str]              # why it was rejected, None when kept
    avg_logprob: float = 0.0
    no_speech_prob: float = 0.0
    compression_ratio: float = 0.0
    n_segments_dropped: int = 0

    @property
    def kept(self) -> bool:
        return self.text is not None


def _segment_reason(seg, cfg: GateConfig) -> Optional[str]:
    raw = (getattr(seg, "text", "") or "").strip()
    if not raw:
        return "empty"
    if not strip_annotations(raw):
        return "annotation"
    nsp = float(getattr(seg, "no_speech_prob", 0.0) or 0.0)
    alp = float(getattr(seg, "avg_logprob", 0.0) or 0.0)
    cr = float(getattr(seg, "compression_ratio", 0.0) or 0.0)
    if nsp > cfg.max_no_speech_prob:
        return "no_speech"
    if alp < cfg.min_avg_logprob:
        return "low_logprob"
    if cr > cfg.max_compression_ratio:
        return "compression"
    return None


def judge(segments: Sequence, names: Iterable[str] = (), her_name: str = HER_NAME,
          duration_after_vad: Optional[float] = None,
          cfg: Optional[GateConfig] = None) -> GateResult:
    """Decide whether the decode of one utterance is a person speaking.

    `segments` are faster-whisper Segment-like objects (text, start, end,
    avg_logprob, no_speech_prob, compression_ratio). Pure: no model, no clock.
    """
    cfg = cfg or GateConfig()
    segs = list(segments or [])
    if not segs:
        return GateResult(None, "no_text")
    if duration_after_vad is not None and duration_after_vad < cfg.min_vad_speech_s:
        return GateResult(None, "short_vad")

    kept, first_reason, dropped = [], None, 0
    for s in segs:
        r = _segment_reason(s, cfg)
        if r:
            dropped += 1
            first_reason = first_reason or r
        else:
            kept.append(s)
    if not kept:
        return GateResult(None, first_reason or "empty", n_segments_dropped=dropped)

    # Duration-weighted confidence; the worst no-speech score is kept (pessimistic).
    weights = [max(0.05, float(getattr(s, "end", 0.0)) - float(getattr(s, "start", 0.0))) for s in kept]
    wsum = sum(weights)
    alp = sum(float(s.avg_logprob) * w for s, w in zip(kept, weights)) / wsum
    nsp = max(float(s.no_speech_prob) for s in kept)
    cr = max(float(getattr(s, "compression_ratio", 0.0) or 0.0) for s in kept)

    text = " ".join(strip_annotations(s.text) for s in kept).strip()
    words = _norm_words(text)

    def reject(reason):
        return GateResult(None, reason, alp, nsp, cr, dropped)

    if not words:
        return reject("empty")
    if _non_latin_fraction(text) > 0.3:
        # language is forced to English; foreign script is the decoder lost.
        return reject("script")
    if _is_repetitive(words):
        return reject("repetition")
    ztxt = text.encode("utf-8")
    if len(ztxt) >= 40 and len(ztxt) / float(len(zlib.compress(ztxt))) > cfg.max_compression_ratio:
        return reject("compression")

    norm = " ".join(words)
    for bad in _ALWAYS_BAD_SUBSTRINGS:
        if bad in norm:
            return reject("hallucination_phrase")
    weak = nsp > cfg.weak_no_speech_prob or alp < cfg.weak_avg_logprob
    if weak and (norm in _HALLUCINATION_PHRASES or any(b in norm for b in _WEAK_SUBSTRINGS)):
        return reject("hallucination_phrase")

    name_set = {w for n in list(names or []) + [her_name] for w in _norm_words(n)}
    if name_set and len(words) >= 2 and all(w in name_set or w == "hey" for w in words):
        # Whisper read the prompt back ("Hey Astra. Hey Jasper. Hey Morgan.") instead
        # of audio. A list of two or more names is never something one person says;
        # one name with "hey" ("Hey Astra.") is how people call her, so it is
        # rejected only when the decode was shaky.
        if len({w for w in words if w in name_set}) >= 2 or weak:
            return reject("prompt_echo")

    if len(words) < cfg.min_words:
        strong = alp >= cfg.one_word_min_logprob and nsp <= cfg.one_word_max_no_speech
        ok_word = len(words) == 1 and (words[0] in name_set or words[0] in _ONE_WORD_OK)
        if not (ok_word and strong):
            return reject("too_few_words")

    return GateResult(text, None, alp, nsp, cr, dropped)


# --------------------------------------------------------------------------
# The transcriber
# --------------------------------------------------------------------------

class Transcriber:
    """Bounded queue -> ONE worker thread -> faster-whisper -> gate -> callback.

    Transcriber(model_dir_or_name, on_transcript, names_fn=lambda: [], max_queue=8)
      submit(segment)   never blocks, never raises; drops the OLDEST when full
      start()           loads the model (synchronously, so a bad path fails
                        here) and starts the worker; idempotent
      stop(timeout)     wakes the worker, joins it; True when it ended in time

    `segment` is duck-typed: user_id, start, end, pcm16k (int16 mono 16 kHz
    numpy array), and optionally overlapped / clipped.
    `names_fn` is called from the worker thread before every decode and must be
    cheap and thread-safe; an exception from it means "no roster", and then the
    prompt carries her name and `companions` (default: Jasper) instead.
    `model` may be injected (anything with .transcribe(audio, **kw) returning
    (segments, info)); the tests use it to run without loading Whisper.
    `fair_queue=True` rotates pending accounts while retaining each person's
    segment order. At overflow, only excess newest segments may be replaced
    to admit an underrepresented account; otherwise the incoming segment is
    refused. `on_drop` receives account/timing/reason metadata outside the lock.
    """

    def __init__(self, model_dir_or_name: str = DEFAULT_MODEL,
                 on_transcript: Optional[Callable[[Transcript], None]] = None,
                 names_fn: Callable[[], Iterable[str]] = lambda: [],
                 max_queue: int = 8, *, model=None, cpu_threads: int = 4,
                 compute_type: str = "int8", her_name: str = HER_NAME,
                 gate: Optional[GateConfig] = None, clock: Callable[[], float] = time.monotonic,
                 beam_size: int = 1, temperature: float = 0.0,
                  companions: Sequence[str] = DEFAULT_COMPANIONS,
                  fair_queue: bool = False, on_drop: Optional[Callable[[dict], None]] = None):
        self._spec = model_dir_or_name
        self._on_transcript = on_transcript or (lambda t: None)
        self._names_fn = names_fn
        self._max_queue = max(1, int(max_queue))
        self._model = model
        self._cpu_threads = int(cpu_threads)
        self._compute_type = compute_type
        self._her_name = her_name
        self._companions = tuple(companions)
        self._gate = gate or GateConfig()
        self._clock = clock
        self._beam_size = int(beam_size)
        self._temperature = float(temperature)
        self._fair_queue = bool(fair_queue)
        self._on_drop = on_drop

        self._cv = threading.Condition()
        self._q = collections.deque()            # (segment, t_submit)
        self._fair_users = collections.deque()
        self._dropped_by_user = collections.Counter()
        self._thread: Optional[threading.Thread] = None
        self._stopping = False
        self._busy = False
        # Queue losses not yet reported by a delivered transcript. Fair mode
        # rotates accounts, so these are call-wide gaps rather than a claim
        # about speech chronology; on_drop carries the exact lost account/time.
        # A gated segment must not swallow the gap count.
        self._dropped_pending = 0
        self._unreported = 0
        self._stats = collections.Counter()
        self._gate_reasons = collections.Counter()
        self._last_decode_ms = 0.0

    # ---- public API -------------------------------------------------------

    def submit(self, segment) -> bool:
        """Queue a segment. True when accepted (an older one may have been dropped)."""
        loss = None
        accepted = True
        try:
            with self._cv:
                if self._stopping:
                    self._stats["rejected_stopped"] += 1
                    return False
                if len(self._q) >= self._max_queue:
                    if self._fair_queue:
                        counts = collections.Counter(getattr(s, "user_id", 0) for s, _ in self._q)
                        uid = getattr(segment, "user_id", 0)
                        excess = {u: n for u, n in counts.items() if n > max(1, counts[uid])}
                        if excess:
                            victim = max(excess, key=excess.get)
                            index = max(i for i, (s, _) in enumerate(self._q)
                                        if getattr(s, "user_id", 0) == victim)
                            dropped = self._q[index][0]
                            del self._q[index]
                            why = "fair_share_replaced"
                        else:
                            dropped, why, accepted = segment, "queue_full_refused", False
                            self._stats["rejected_overflow"] += 1
                    else:
                        dropped, _ = self._q.popleft()
                        why = "oldest_replaced"
                    self._dropped_pending += 1
                    self._stats["dropped_overflow"] += 1
                    uid = str(getattr(dropped, "user_id", 0))
                    key = uid if uid in self._dropped_by_user or len(self._dropped_by_user) < 64 else "other"
                    self._dropped_by_user[key] += 1
                    loss = {"user_id": uid, "start": float(getattr(dropped, "start", 0)),
                            "end": float(getattr(dropped, "end", 0)), "reason": why}
                if accepted:
                    uid = getattr(segment, "user_id", 0)
                    if self._fair_queue and uid not in self._fair_users:
                        self._fair_users.append(uid)
                    self._q.append((segment, self._clock()))
                    self._stats["submitted"] += 1
                    self._cv.notify()
            if loss is not None and self._on_drop is not None:
                try:
                    self._on_drop(loss)
                except Exception:
                    with self._cv:
                        self._stats["drop_callback_errors"] += 1
                    log.exception("stt loss callback failed")
            return accepted
        except Exception:
            # submit() runs on the receive thread; nothing may escape into it.
            log.exception("stt submit failed")
            return False

    def start(self) -> None:
        with self._cv:
            old, stopping = self._thread, self._stopping
        if old is not None and old.is_alive():
            if not stopping:
                return                                  # already running
            # A stop() timed out while a decode was in flight and the caller is
            # starting again: wait for that decode to finish rather than run two
            # workers (two decodes at once is the memory spike this class avoids).
            old.join(30.0)
            if old.is_alive():
                raise RuntimeError("previous stt worker is still decoding; cannot restart yet")
        with self._cv:
            self._stopping = False
        if self._model is None:
            self._model = self._load_model()
        t = threading.Thread(target=self._run, name="astra-stt", daemon=True)
        with self._cv:
            self._thread = t
        t.start()

    def stop(self, timeout: float = 10.0) -> bool:
        """Stop accepting work, discard the queue, join the worker.

        A decode already running cannot be interrupted (ctranslate2), so the
        join waits for at most one decode, ~0.5 s for a 3 s sentence. Returns
        False if the worker was still inside a decode when the timeout ran out
        (it is a daemon and ends with that decode)."""
        with self._cv:
            self._stopping = True
            self._stats["discarded_on_stop"] += len(self._q)
            self._q.clear()
            self._fair_users.clear()
            self._cv.notify_all()
            t = self._thread
        if t is not None and t is not threading.current_thread():
            t.join(timeout)
            return not t.is_alive()
        return True

    def wait_idle(self, timeout: float = 30.0) -> bool:
        """Block until the queue is empty and no decode is running (tests, shutdown)."""
        end = time.monotonic() + timeout
        with self._cv:
            while self._q or self._busy:
                left = end - time.monotonic()
                if left <= 0:
                    return False
                self._cv.wait(min(left, 0.1))
        return True

    def stats(self) -> dict:
        """Counters (a stable shape: every key is always present) for the status line."""
        with self._cv:
            d = {k: 0 for k in ("submitted", "transcribed", "gated", "dropped_overflow", "errors",
                                "callback_errors", "discarded_on_stop", "rejected_stopped")}
            d.update(self._stats)
            d["gate_reasons"] = dict(self._gate_reasons)
            d["queue_len"] = len(self._q)
            d["busy"] = self._busy
            d["last_decode_ms"] = self._last_decode_ms
            d["queue_policy"] = "per_account_round_robin" if self._fair_queue else "oldest_replaced"
            d["dropped_by_user"] = dict(self._dropped_by_user)
            d.setdefault("rejected_overflow", 0)
            d.setdefault("drop_callback_errors", 0)
            return d

    def prompt(self) -> str:
        """The initial_prompt the next decode would use."""
        return build_prompt(self._names(), self._her_name, self._companions)

    # ---- internals --------------------------------------------------------

    def _names(self) -> List[str]:
        try:
            got = self._names_fn() or []
            if isinstance(got, str):                # one name, not a sequence of letters
                got = [got]
            return [str(n) for n in got]
        except Exception:
            # A broken roster must not stop her hearing; she is heard with her own
            # name and her companions (prompt_names) instead.
            log.warning("names_fn raised; transcribing without the roster", exc_info=True)
            return []

    def _load_model(self):
        path = resolve_whisper_model(self._spec)
        from faster_whisper import WhisperModel      # heavy import, only when really loading
        t0 = time.perf_counter()
        m = WhisperModel(path, device="cpu", compute_type=self._compute_type,
                         cpu_threads=self._cpu_threads, num_workers=1, local_files_only=True)
        log.info("whisper loaded from %s in %.2fs (cpu_threads=%d, %s)", path,
                 time.perf_counter() - t0, self._cpu_threads, self._compute_type)
        return m

    def _run(self) -> None:
        while True:
            with self._cv:
                while not self._q and not self._stopping:
                    self._cv.wait()
                if self._stopping:
                    return
                if self._fair_queue:
                    uid = self._fair_users.popleft()
                    index = next(i for i, (s, _) in enumerate(self._q) if getattr(s, "user_id", 0) == uid)
                    seg, t_sub = self._q[index]
                    del self._q[index]
                    if any(getattr(s, "user_id", 0) == uid for s, _ in self._q):
                        self._fair_users.append(uid)
                else:
                    seg, t_sub = self._q.popleft()
                self._unreported += self._dropped_pending
                self._dropped_pending = 0
                self._busy = True
            try:
                self._process(seg, t_sub)
            except Exception:
                # _process handles decode and callback failures itself; this is the
                # last net (a segment with no audio attribute, say) so the worker
                # can never die and leave the call deaf without a sound. The audio
                # is lost, so it counts as a gap like a failed decode does.
                with self._cv:
                    self._stats["errors"] += 1
                    self._unreported += 1
                log.exception("stt worker: unexpected error")
            finally:
                with self._cv:
                    self._busy = False
                    self._cv.notify_all()

    def _process(self, seg, t_submit: float) -> None:
        cfg = self._gate
        raw = getattr(seg, "pcm16k", None)
        if raw is None:
            # np.asarray(None).astype(float32) is NaN, which would read as "too
            # short" and hide a producer bug; say what is wrong instead.
            raise ValueError("segment has no pcm16k audio")
        pcm = np.asarray(raw)
        if pcm.dtype != np.float32:
            audio = pcm.astype(np.float32) / 32768.0
        else:
            audio = pcm
        audio = audio.reshape(-1)
        if audio.size < int(cfg.min_audio_s * SAMPLE_RATE):
            self._gated("too_short")
            return
        if float(np.max(np.abs(audio))) < cfg.silent_peak:
            self._gated("silent")
            return

        # The names that really went into the prompt (the roster, or her companions
        # when the roster is empty): the gate needs them to spot the prompt echoed back.
        names = prompt_names(self._names(), self._her_name, self._companions)
        t0 = time.perf_counter()
        try:
            it, info = self._model.transcribe(
                audio, language="en", beam_size=self._beam_size, vad_filter=True,
                condition_on_previous_text=False, temperature=self._temperature,
                initial_prompt=build_prompt(names, self._her_name, ()) or None)
            segs = list(it)         # the generator is lazy: the decode happens here
        except Exception:
            with self._cv:
                self._stats["errors"] += 1
                self._unreported += 1       # audio we could not read is a gap, too
            log.exception("stt decode failed (user %s)", getattr(seg, "user_id", "?"))
            return
        ms = (time.perf_counter() - t0) * 1000.0
        self._last_decode_ms = ms

        res = judge(segs, names, self._her_name,
                    duration_after_vad=getattr(info, "duration_after_vad", None), cfg=cfg)
        if not res.kept:
            self._gated(res.reason or "rejected")
            log.debug("stt gated: %s (nsp=%.2f alp=%.2f cr=%.2f, %.0f ms)", res.reason,
                      res.no_speech_prob, res.avg_logprob, res.compression_ratio, ms)
            return

        with self._cv:
            if self._stopping:
                # stop() came while this decode was running (it cannot be
                # interrupted). A transcript delivered after stop() returned
                # would reach a consumer that has already shut down.
                self._stats["discarded_on_stop"] += 1
                return
            dropped = self._unreported
            self._unreported = 0
            self._stats["transcribed"] += 1
        tr = Transcript(
            user_id=getattr(seg, "user_id", 0), text=res.text,
            start=float(getattr(seg, "start", 0.0)), end=float(getattr(seg, "end", 0.0)),
            avg_logprob=res.avg_logprob, no_speech_prob=res.no_speech_prob,
            dropped_before=dropped,
            overlapped=bool(getattr(seg, "overlapped", False)),
            clipped=bool(getattr(seg, "clipped", False)),
            compression_ratio=res.compression_ratio, decode_ms=ms,
            wait_ms=max(0.0, (self._clock() - t_submit) * 1000.0))
        try:
            self._on_transcript(tr)
        except Exception:
            with self._cv:
                self._stats["callback_errors"] += 1
            log.exception("on_transcript callback raised")

    def _gated(self, reason: str) -> None:
        with self._cv:
            self._stats["gated"] += 1
            self._gate_reasons[reason] += 1


def self_check() -> dict:
    """Facts for `python -m astra_voice --check`; loads no model, makes no network call.

    {"ok": bool, "model_dir": path|None, "faster_whisper": version|None, "problems": [str]}"""
    out = {"ok": True, "model_dir": None, "faster_whisper": None, "problems": []}
    try:
        out["model_dir"] = resolve_whisper_model(DEFAULT_MODEL)
    except FileNotFoundError as e:
        out["problems"].append(str(e))
    try:
        import faster_whisper
        out["faster_whisper"] = getattr(faster_whisper, "__version__", "?")
    except Exception as e:                      # ImportError, or a broken native DLL
        out["problems"].append("faster_whisper import failed: %s" % e)
    out["ok"] = not out["problems"]
    return out
