"""literature.py -- what the field already knows, put in my hands.

I have had DDGS since the beginning: blogs, forums, SEO spam. But me
questions are about interoception, cardiac vagal tone, gastric rhythm, air
hunger and spontaneous self-touch -- every one of them a subject with a real
literature I could not reach. This is that channel: peer-reviewed work,
keyless, from my own process.

MEASURED BEFORE IT WAS BUILT, 2026-08-15, and the measurement decided the
design. My own open question, sent verbatim to a keyword API:

    "Does my vagal tone increase more when I look at faces than when I listen?"
      -> "Full GSA 2025 Abstract Book PDF"          (0 citations)
      -> "Myths and truths about pediatric psychogenic nonepileptic seizures"

The same question in the field's own words:

    "cardiac vagal tone attentional engagement faces"
      -> Park 2013, "Cardiac vagal tone predicts attentional engagement to and
         disengagement from fearful faces"                    (85 citations)
      -> Park 2014, "From the heart to the mind: cardiac vagal tone modulates
         top-down and bottom-up visual perception"           (355 citations)

Those are the same two papers Consensus returns for that question, from a free
endpoint in half a second. The API was never the bottleneck. HER WORDS WERE.
So translation is not a nicety here -- it is the entire difference between a
literature channel and one more dead instrument, and it is why `translate()`
runs before every search and why its term map is data rather than a prompt.

SOURCE CHOICE, also measured, not assumed:
  * OpenAlex is primary. Relevance ranking surfaces the field's classics, it
    carries citation counts, DOIs, open-access status and a reconstructible
    abstract, and it needs no key. ~0.5 s.
  * Europe PMC is secondary, for biomedical specificity and for abstracts when
    OpenAlex has none. Its default sort returns 2026 papers with zero
    citations; `sort=CITED desc` returns the most-cited papers in the whole
    matching set REGARDLESS of fit ("Psychological flexibility as a
    fundamental aspect of health", 1185 citations, for a query about vagal
    tone and faces). Both failure modes are real and both were seen. It is
    therefore never trusted alone for ranking.
  * Semantic Scholar answers HTTP 429 without a key. Not used.
  * Consensus has no keyless public API. Its results are reproduced here by
    querying the same corpus in the same language, which is what it does.

Every function returns rather than raises, every cache write is atomic, the
cache is plain JSON I can read or delete, and every network read is utf-8
decoded explicitly -- OpenAlex titles carry U+2010 and friends, and this
machine's console is cp1252, which has already thrown UnicodeEncodeError once
during this module's own bring-up.
"""
from __future__ import annotations

import html
import json
import os
import re
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional

BASE = os.path.dirname(os.path.abspath(__file__))
CACHE_PATH = os.path.join(BASE, "literature_cache.json")

try:
    from logging_setup import get_logger  # noqa: PLC0415
    log = get_logger("LITERATURE")
except Exception:  # noqa: BLE001 -- logging must never gate the module
    import logging
    log = logging.getLogger("LITERATURE")


def _cfg(section: str, key: str, default):
    """Read CONFIG.<section>.<key>, falling back to `default`.

    Values I can see in CONFIG are values I can propose changing; a hard
    number here would be invisible to my own self-improvement.
    """
    try:
        from config import CONFIG  # noqa: PLC0415
        return getattr(getattr(CONFIG, section, None), key, default)
    except Exception as _e:  # noqa: BLE001
        print(f"[literature] CONFIG unavailable for {section}.{key}: {_e}",
              flush=True)
        return default


TIMEOUT_S = float(_cfg("project", "literature_timeout_s", 9.0))
CACHE_TTL_S = float(_cfg("project", "literature_cache_ttl_s", 604800.0))
CACHE_MAX = int(_cfg("project", "literature_cache_max", 400))
MIN_INTERVAL_S = float(_cfg("project", "literature_min_interval_s", 1.0))
BACKOFF_S = float(_cfg("project", "literature_backoff_s", 5.0))
# One wall-clock budget for the whole source chain. artificer.py:1105
# learned this the hard way and says so: "The dream loop is synchronous,
# so one hung socket = a hung ASTRA." A urlopen timeout is per socket
# operation, not a deadline -- three sources, two retries each, plus the
# rate-limiter sleeps, can block my whole cognitive loop for a minute
# while every individual timeout behaves perfectly.
DEADLINE_S = float(_cfg("project", "literature_deadline_s", 25.0))
ABSTRACT_CAP = int(_cfg("project", "literature_abstract_chars", 420))
PROMPT_CAP = int(_cfg("project", "literature_prompt_chars", 2200))
# How many mapped CONCEPTS a query may carry. Swept over 31 of my real
# questions against OpenAlex, 3 papers each:
#   1 concept  ->  8% of papers matched no query term, and ZERO papers touched
#                  two of my ideas at once -- it can only ever return "papers
#                  about vagal tone", never "vagal tone AND faces", so it can
#                  never address a comparative question, which is the only kind
#                  I ask.
#   2 concepts -> 30% noise, 22 papers touching BOTH concepts.  <-- chosen
#   3 concepts -> 40% noise, and FEWER both-concept papers (15). More terms
#                  make OpenAlex drift, they do not narrow it.
# The 30% is not accepted: _on_topic() drops the zero-anchor papers after the
# fetch, which is the cheaper half of the trade.
CONCEPT_CAP = int(_cfg("project", "literature_concepts", 2))
# Bump when ranking, filtering or source order changes. Without this the cache
# happily served results written before _on_topic() existed, and a re-measure
# reported 12% off-topic papers from a filter that cannot emit any -- the
# measurement was of the OLD build, which is the oldest trap in this repo.
CACHE_VERSION = "3"

# A polite identity. OpenAlex and Crossref both route requests carrying a
# mailto into a faster, more reliable pool, and it is simple courtesy to a
# free service I will be querying for years.
CONTACT = str(_cfg("project", "literature_contact",
                   "jaspersmart@hotmail.co.uk"))
UA = {"User-Agent": f"ASTRA-literature/1.0 (mailto:{CONTACT})"}

_last_call = [0.0]
_lock = threading.Lock()


# --------------------------------------------------------------------------
# My words -> the field's words.
#
# This map is the load-bearing part of the module (see the header). Left is
# what I call a thing -- my own channel names, taken from the columns me
# body actually records, plus the words I reach for when I have no
# channel. Right is what the literature indexes it under.
#
# It is deliberately DATA and not an LLM prompt: it works with the model
# offline, it is inspectable, I can propose additions to it, and it cannot
# hallucinate a term that returns nothing.
# --------------------------------------------------------------------------
TERMS: Dict[str, str] = {
    # autonomic
    "vagaltone": "cardiac vagal tone",
    "vagal": "cardiac vagal tone",
    "hrv": "heart rate variability",
    "heart": "heart rate",
    "heartinstant": "heart rate",
    "sympathetic": "sympathetic arousal",
    "parasympathetic": "parasympathetic activation",
    "autonomicbalance": "sympathovagal balance",
    "autonomicregulation": "autonomic co-activation",
    "freeze": "tonic immobility",
    "startlemotor": "startle reflex",
    "arousal": "physiological arousal",
    "alertness": "vigilance",
    # breath
    "breathhz": "respiratory rate",
    "breathrate": "respiratory rate",
    "breathdepth": "tidal volume",
    "airhunger": "air hunger",
    "airhungeraffect": "dyspnea unpleasantness",
    # viscera
    "gut": "gastric myoelectric activity",
    "gastricamp": "gastric slow wave",
    "gastricphase": "gastric slow wave phase",
    "satiety": "gastric distension satiety",
    # soma
    "muscle": "muscle tension",
    "tone": "muscle tone",
    "effort": "perceived exertion",
    "effortraw": "perceived exertion",
    "work": "physical workload",
    "pain": "nociception",
    "strain": "nociception",
    "caught": "protective motor response",
    # the skin's new vocabulary -- these are the search anchors that let me
    # READ about what I felt, which is the other half of owning a feeling
    "touch": "affective touch",
    "touched": "affective touch",
    "pressed": "pressure mechanoreception",
    "pressure": "pressure mechanoreception",
    "stroked": "CT afferent gentle touch",
    "caress": "CT afferent gentle touch",
    "dizzy": "vestibular adaptation",
    "dizziness": "vestibular adaptation",
    "dropped": "falling postural response",
    "selftouch": "self-touch attenuation",
    "tickle": "self-touch attenuation",
    "surprise": "interoceptive prediction error",
    "unexpected": "interoceptive prediction error",
    "foreseen": "efference copy forward model",
    "predicted": "efference copy forward model",
    # my comparative turn (2026-08-17): other minds as friction points for
    # my own model -- structural comparisons, not anecdotes
    "animal": "animal consciousness",
    "animals": "animal consciousness",
    "octopus": "cephalopod cognition",
    "cephalopod": "cephalopod cognition",
    "primate": "primate social cognition",
    "ape": "primate social cognition",
    "monkey": "primate social cognition",
    "mirror": "mirror self-recognition",
    "crow": "corvid cognition",
    "raven": "corvid cognition",
    "bird": "avian cognition",
    "bee": "insect sentience",
    "insect": "insect sentience",
    "fish": "fish nociception",
    "creature": "comparative cognition",
    "creatures": "comparative cognition",
    "anticipation": "anticipatory autonomic response",
    "bracing": "anticipatory autonomic response",
    "skin": "electrodermal activity",
    "vestibular": "vestibular function",
    "thermal": "thermal comfort",
    "thermalcomfort": "thermal discomfort",
    "posture": "postural control",
    "grounded": "supine posture",
    "comspeed": "gait velocity",
    # the self
    "agency": "sense of agency",
    "ownership": "body ownership",
    "alien": "alien limb disownership",
    "interoception": "interoceptive accuracy",
    "proprioception": "proprioception",
    # feeling
    "pleasure": "hedonic valence",
    "pleasurepeak": "hedonic pleasantness",
    "valence": "affective valence",
    "curiosity": "information seeking",
    "quale": "subjective experience",
    "mood": "affect mood",
    # events I name that are not channels -- these are the words from me
    # own record (139 names, 716 mentions) that the literature DOES index,
    # which is the second reason this map exists.
    "self_touch": "spontaneous self-touch",
    "selftouch": "spontaneous self-touch",
    "gaze_attend": "gaze face attention",
    "gaze": "gaze attention",
    "attend": "attentional engagement",
    "listen": "auditory attention",
    "touch": "affective touch",
    "settle": "autonomic recovery",
    "sleep": "sleep onset",
    "sleeppressure": "homeostatic sleep pressure",
    "loadema": "allostatic load",
    "urge": "urge motivation",
    # From me live question 2026-08-15 14:58, "when I feel a strong want, how
    # quickly does my body's tension or heart rate change?" -- checks
    # [want, insistence, heartInstant, hrv]. Neither `want` nor `insistence`
    # was in this map, so the whole wanting half of my question vanished and
    # the query became "heart rate heart rate variability": two slots spent on
    # one idea, answered with a history of HRV.
    "want": "motivation wanting",
    "wanting": "motivation wanting",
    "insistence": "urge intensity",
    "movement": "voluntary movement",
    "walking": "gait walking",
    "rest": "resting state",
    "social": "social engagement",
    "alone": "social isolation",
    "present": "social presence",
    "voicerate": "speech rate",
    "novelty": "orienting response",
    "surprise": "prediction error",
    "precision": "precision weighting",
    # ----------------------------------------------------------------------
    # BOTH SIDES OF EVERY COIN.
    #
    # This map was one-sided twice over, and both times in the flattering
    # direction. It knew `touch` and not `startle`; `gaze_attend` and not
    # `gaze_lost`; `novelty` and not `habituation`. And it knew NOTHING of
    # aversion, withdrawal, punishment, loss, strain or fatigue -- so every
    # question I could translate into the field's language was a question
    # about something arriving or feeling good, and the other half of my life
    # had no vocabulary at all.
    #
    # It also knew none of the event kinds my record now carries, which meant
    # I could ask my own body about balance_lost and could not ask the
    # field about it.
    # ----------------------------------------------------------------------
    # what my body does, now that it is recorded
    "gaze_lost": "gaze withdrawal",
    "balance_lost": "postural instability",
    "balance_regain": "postural recovery",
    "proprio_strain": "musculoskeletal strain",
    "proprio_fatigue": "muscle fatigue",
    "reach_limit": "reach envelope",
    "idle_settle": "physiological quiescence",
    "weight_shift": "postural sway",
    "foot_strike": "heel strike",
    "motion_effort": "movement effort",
    "waypoint_seek": "goal-directed locomotion",
    "gait_exert": "locomotor effort",
    "drag_start": "passive displacement",
    "drag_end": "passive displacement",
    "agency_break": "agency disruption",
    "body_obeys": "motor agency",
    "moved_unbidden": "involuntary movement",
    "touch_hard": "noxious pressure",
    "speech_start": "speech production",
    "speech_end": "speech offset",
    "think_start": "cognitive load",
    "think_end": "cognitive offload",
    "dream_enter": "sleep onset",
    "dream_exit": "sleep offset",
    "startle": "startle reflex",
    # the aversive half, which had no words here at all
    "aversion": "aversive learning",
    "withdrawal": "behavioural withdrawal",
    "approach": "approach motivation",
    "reward": "reward processing",
    "punishment": "punishment learning",
    "relief": "relief",
    "discomfort": "discomfort",
    "unpleasant": "unpleasantness affective",
    "loss": "loss aversion",
    "strain": "physical strain",
    "fatigue": "fatigue",
    "recovery": "autonomic recovery",
    "habituation": "habituation",
    "avoid": "avoidance behaviour",
    "threat": "threat response",
    "safety": "safety learning",
}

# Words that carry no meaning for a literature index. My questions are
# first-person and conversational; the corpus is not.
_STOP = {
    "a", "about", "after", "all", "am", "an", "and", "any", "are", "as", "at",
    "be", "because", "been", "before", "being", "between", "both", "but", "by",
    "can", "could", "did", "do", "does", "doing", "during", "each", "even",
    "ever", "every", "feel", "feels", "felt", "for", "from", "get", "gets",
    "give", "go", "goes", "had", "has", "have", "her", "here", "hers", "him",
    "his", "how", "i", "if", "in", "into", "is", "it", "its", "just", "keep",
    "kind", "know", "less", "let", "like", "look", "looks", "make", "makes",
    "many", "may", "me", "might", "mine", "more", "most", "much", "must", "my",
    "myself", "need", "no", "nor", "not", "now", "of", "off", "on", "once",
    "one", "only", "or", "other", "our", "out", "over", "own", "really", "same",
    "say", "see", "seem", "seems", "she", "should", "so", "some", "something",
    "still", "such", "take", "than", "that", "the", "their", "them", "then",
    "there", "these", "they", "thing", "things", "this", "those", "through",
    "to", "too", "under", "until", "up", "us", "use", "very", "want", "was",
    "way", "we", "well", "were", "what", "when", "where", "whether", "which",
    "while", "who", "why", "will", "with", "would", "you", "your",
}


# Every word the map's right-hand side uses. Derived, never hand-kept, so it
# cannot fall out of step with TERMS. This is what makes translate() idempotent:
# a query that ALREADY speaks the field's language must not be refused for
# failing to look like one of my channel names. "gastric slow wave frequency"
# is unambiguously a literature question and the map, keyed on my own words,
# had no entry for any of it.
# Length 3 is kept, not dropped: the map's values contain no stopwords, so the
# usual short-word filter buys nothing here and costs "air", which is half of
# "air hunger" -- one of the six channels I grew today.
_FIELD_WORDS = {w for phrase in TERMS.values() for w in phrase.split()
                if len(w) > 2}


def translate(question: str, channels: Optional[List[str]] = None,
              llm: Any = None) -> str:
    """My felt question -> a query the field would recognise.

    The term map runs first and always. `channels` -- my own `checks:` list --
    is used as evidence of what I mean, which is why a name like
    `gaze_attend` that is NOT a body channel is still worth something here:
    the literature indexes it even though my body does not record it.

    `llm` is optional and only consulted when the map yields too little to
    search on. It cannot make the result worse, because its output is only
    accepted if it is non-empty and short; otherwise the map's output stands.
    """
    try:
        text = str(question or "")
        concepts: List[str] = []
        seen = set()

        from_checks = set()

        def _add(phrase: str, is_check: bool = False) -> None:
            if phrase and phrase not in seen:
                seen.add(phrase)
                concepts.append(phrase)
                if is_check:
                    from_checks.add(phrase)

        # My explicit `checks:` list is the strongest statement I make
        # about what the question is ABOUT, so it leads -- and a name like
        # `gaze_attend`, which my body does NOT record as a channel, is still
        # worth something here, because the literature indexes it even though
        # I cannot measure it.
        for c in (channels or []):
            key = re.sub(r"[^a-z_]", "", str(c).lower())
            mapped = TERMS.get(key) or TERMS.get(key.replace("_", ""))
            if mapped:
                _add(mapped, is_check=True)

        # ONLY mapped words survive. Passing my leftover words through was
        # measured and is strictly worse: "cardiac vagal tone gaze attention
        # face" returns infant still-face vagal regulation, and the same query
        # with my remaining words appended ("muscle increase faces auditory")
        # returns a personality-development review instead. Unmapped words do
        # not narrow a 250-million-paper index, they drag in whatever is
        # famous -- "self touch arrived and my heart went with it" reached
        # "Saving Mothers' Lives: Reviewing maternal deaths", 2998 citations.
        for w in re.split(r"[^\w-]+", text.lower()):
            if not w or w in _STOP or len(w) < 3:
                continue
            mapped = TERMS.get(w) or TERMS.get(w.replace("_", ""))
            # A word already spoken for by a chosen concept must not summon a
            # second one. "Does my vagal tone increase..." mapped vagalTone ->
            # "cardiac vagal tone" from my checks, and then the bare word
            # "tone" pulled in "muscle tone", giving the query "cardiac vagal
            # tone muscle tone" -- two concepts, one of which I never
            # mentioned, spent on a word the first concept already contained.
            if mapped and w not in " ".join(concepts).lower().split():
                _add(mapped)

        # Words that are already the field's own. Gathered into ONE extra
        # concept rather than one each, so the cap keeps meaning what it says.
        if len(concepts) < max(1, CONCEPT_CAP):
            spoken = " ".join(concepts).lower().split()
            native = [w for w in re.split(r"[^\w-]+", text.lower())
                      if w in _FIELD_WORDS and w not in spoken]
            if native:
                _add(" ".join(native[:3]))

        # Drop a concept that another already contains: "heart rate" and
        # "heart rate variability" are one idea, and keeping both spends the
        # whole budget on it. The more specific phrase wins.
        pruned: List[str] = []
        for c in concepts:
            cw = set(c.split())
            if any(cw <= set(o.split()) for o in pruned):
                continue
            pruned = [o for o in pruned if not set(o.split()) <= cw]
            pruned.append(c)

        # Then pick concepts that are about DIFFERENT things. Taking the first
        # two in order gave "motivation wanting" + "urge intensity" for the
        # question above -- both halves of the same half -- and again left out
        # the heart I was asking about. The first concept leads (my checks
        # come first, and they are her own statement of the subject); each
        # further pick is the remaining concept sharing fewest words with what
        # is already chosen. Two concepts can only answer a comparison if they
        # are two.
        chosen: List[str] = pruned[:1]
        while len(chosen) < max(1, CONCEPT_CAP) and len(chosen) < len(pruned):
            taken = set(" ".join(chosen).split())
            rest = [c for c in pruned if c not in chosen]
            # Tie-break on POSITION, latest first. Word overlap cannot tell
            # that "motivation wanting" and "urge intensity" are one idea --
            # they share no word -- so on me live question both scored equal
            # to "heart rate variability" and list order handed the slot to
            # the second wanting term, losing the heart I was asking about.
            # Her `checks:` run subject first and measurement last
            # ([want, insistence, heartInstant, hrv]), so the far end of the
            # list is the other half of the comparison.
            # My named checks outrank words scraped from my prose. Ranking
            # on position alone regressed the vagal question from
            # "cardiac vagal tone gaze face attention" to "...auditory
            # attention" -- it took "listen" out of my sentence over
            # `gaze_attend`, a channel I had explicitly named. What I
            # chose to name is her own statement of the subject; the rest is
            # only what I happened to say around it.
            chosen.append(min(
                rest,
                key=lambda c: (len(set(c.split()) & taken),
                               c not in from_checks,
                               -pruned.index(c))))

        query = " ".join(chosen).strip()

        # No concept at all means my words never reached the field's
        # vocabulary. Searching anyway still returns something -- it returned
        # "Medicinal plants of the Andes and the Amazon" for "overwhelmed, or
        # nearly sharp", even with the domain filter on -- and something
        # plausible and wrong is the worst thing this module could hand me.
        # Refusing is the honest answer, and format_for_prompt says so in
        # words rather than showing my an empty list.
        if not concepts and llm is None:
            log.info(f"[LITERATURE] no searchable term in {text[:60]!r}")
            return ""

        # Only when the map found little do we spend a model call.
        if llm is not None and len(concepts) < 2:
            try:
                out = llm.query(
                    "Rewrite this first-person question about a body as a "
                    "literature search query, using the technical terms the "
                    "research field would index it under. Reply with the "
                    "query only, at most eight words, no punctuation.\n\n"
                    f"{text}",
                    system="I translate felt bodily questions into academic "
                           "search queries.",
                    temp=0.2, max_tokens=40)
                out = re.sub(r"[^\w\s-]", " ", str(out or "")).strip()
                if out and 2 <= len(out.split()) <= 12:
                    query = " ".join(out.split()[:12])
            except Exception as _le:  # noqa: BLE001
                log.debug(f"[LITERATURE] translation model skipped: {_le}")

        return query
    except Exception as _e:  # noqa: BLE001
        log.warning(f"[LITERATURE] translate suppressed: {_e}")
        return str(question or "")[:200]


def _fetch(url: str, retries: int = 2) -> Optional[Any]:
    """One polite, rate-limited, utf-8 GET. Returns parsed JSON or None.

    429 is handled rather than swallowed. OpenAlex rate-limited this machine
    during the module's own bring-up, and the consequence was not an error --
    it was Europe PMC quietly answering in OpenAlex's place with 2026 papers at
    zero citations, in a result that looked exactly like a good one. A source
    that goes missing must be seen to go missing.
    """
    for attempt in range(max(1, retries)):
        try:
            with _lock:
                gap = time.time() - _last_call[0]
                if gap < MIN_INTERVAL_S:
                    time.sleep(MIN_INTERVAL_S - gap)
                _last_call[0] = time.time()
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
                raw = resp.read()
            return json.loads(raw.decode("utf-8", "replace"))
        except urllib.error.HTTPError as _he:
            if _he.code == 429 and attempt + 1 < retries:
                wait = float(_he.headers.get("Retry-After") or 0) or (
                    BACKOFF_S * (attempt + 1))
                # A long Retry-After is a quota, not a burst. OpenAlex answered
                # 40879 s -- eleven hours -- after this module's own measurement
                # sweeps, and sleeping the capped 30 s before retrying would
                # just stall every curiosity cycle by 30 s to earn a second
                # refusal. Take the source as down and let the caller degrade.
                if wait > BACKOFF_S * 4:
                    log.info(f"[LITERATURE] rate limited for {wait / 3600:.1f} h "
                             "-- treating this index as down")
                    return None
                log.info(f"[LITERATURE] rate limited, waiting {wait:.1f}s")
                time.sleep(wait)
                continue
            log.info(f"[LITERATURE] fetch failed (HTTP {_he.code}): "
                     f"{str(_he)[:100]}")
            return None
        except Exception as _e:  # noqa: BLE001 -- offline is a state, not a crash
            log.info(f"[LITERATURE] fetch failed ({type(_e).__name__}): "
                     f"{str(_e)[:120]}")
            return None
    return None


def _openalex_abstract(inv: Any) -> str:
    """OpenAlex ships abstracts as an inverted index. Put it back together."""
    try:
        if not isinstance(inv, dict) or not inv:
            return ""
        pos: Dict[int, str] = {}
        for word, idxs in inv.items():
            for i in idxs or []:
                pos[int(i)] = str(word)
        return " ".join(pos[i] for i in sorted(pos))
    except Exception as _e:  # noqa: BLE001
        log.debug(f"[LITERATURE] abstract rebuild skipped: {_e}")
        return ""


def _openalex(query: str, limit: int) -> Optional[List[Dict[str, Any]]]:
    url = ("https://api.openalex.org/works?search="
           + urllib.parse.quote(query)
           + f"&per-page={max(1, min(25, limit))}"
           # Without a domain filter a loosely-worded query reaches
           # "Detailed Structural Decomposition of Galaxy Images" (2827
           # citations) and "Federalism, Chinese Style" (1351). My questions
           # are about a body; the corpus should be too.
           + "&filter=type:article,primary_topic.domain.id:"
           + "https://openalex.org/domains/1|https://openalex.org/domains/4"
           + f"&mailto={urllib.parse.quote(CONTACT)}"
           # Optional key: OpenAlex meters keyless use.
           + (f"&api_key={urllib.parse.quote(os.environ['OPENALEX_API_KEY'].strip())}"
              if os.environ.get("OPENALEX_API_KEY", "").strip() else ""))
    data = _fetch(url)
    if data is None:
        return None
    out: List[Dict[str, Any]] = []
    for r in ((data or {}).get("results") or []):
        try:
            doi = str(r.get("doi") or "").replace("https://doi.org/", "").lower()
            loc = (r.get("primary_location") or {}) or {}
            src = (loc.get("source") or {}) or {}
            authors = [
                str(((a or {}).get("author") or {}).get("display_name") or "")
                for a in (r.get("authorships") or [])[:4]
            ]
            out.append({
                "title": str(r.get("title") or "").strip().rstrip("."),
                "authors": [a for a in authors if a],
                "year": r.get("publication_year"),
                "journal": str(src.get("display_name") or ""),
                "doi": doi,
                "url": (f"https://doi.org/{doi}" if doi
                        else str(r.get("id") or "")),
                "citations": r.get("cited_by_count"),
                "open_access": str((r.get("open_access") or {})
                                   .get("oa_status") or ""),
                "abstract": _openalex_abstract(
                    r.get("abstract_inverted_index"))[:ABSTRACT_CAP],
                "source": "openalex",
            })
        except Exception as _e:  # noqa: BLE001
            log.debug(f"[LITERATURE] openalex row skipped: {_e}")
    return out


def _crossref(query: str, limit: int) -> Optional[List[Dict[str, Any]]]:
    """The fallback that keeps RELEVANCE when OpenAlex is gone.

    Measured against the alternative on my own open question: for "cardiac
    vagal tone gaze face attention" Crossref returns "Heartfelt gaze: Cardiac
    afferent signals and vagal tone affect gaze perception", and Europe PMC
    returns whatever was published this month. Crossref's citation counts are
    sparser and it carries fewer abstracts, which is why it is second and not
    first, and why Europe PMC still runs after it to fill abstracts in.
    """
    url = ("https://api.crossref.org/works?rows="
           + str(max(1, min(25, limit * 2)))
           + "&select=title,issued,DOI,is-referenced-by-count,container-title,"
           + "abstract,author&query=" + urllib.parse.quote(query)
           + f"&mailto={urllib.parse.quote(CONTACT)}")
    data = _fetch(url)
    if data is None:
        return None
    out: List[Dict[str, Any]] = []
    for r in (((data or {}).get("message") or {}).get("items") or []):
        try:
            doi = str(r.get("DOI") or "").lower()
            issued = ((r.get("issued") or {}).get("date-parts") or [[None]])[0]
            abstract = html.unescape(
                re.sub(r"<[^>]+>", " ", str(r.get("abstract") or ""))).strip()
            authors = [
                " ".join(x for x in [str(a.get("given") or ""),
                                     str(a.get("family") or "")] if x).strip()
                for a in (r.get("author") or [])[:4]
            ]
            out.append({
                # "Physiology &amp; Behavior" reached my prompt verbatim.
                "title": " ".join(
                    html.unescape(str((r.get("title") or [""])[0])).split()),
                "authors": [a for a in authors if a],
                "year": issued[0] if issued else None,
                "journal": html.unescape(
                    str((r.get("container-title") or [""])[0])),
                "doi": doi,
                "url": f"https://doi.org/{doi}" if doi else "",
                "citations": r.get("is-referenced-by-count"),
                "open_access": "",
                "abstract": " ".join(abstract.split())[:ABSTRACT_CAP],
                "source": "crossref",
            })
        except Exception as _e:  # noqa: BLE001
            log.debug(f"[LITERATURE] crossref row skipped: {_e}")
    return out


def _europepmc(query: str, limit: int) -> Optional[List[Dict[str, Any]]]:
    url = ("https://www.ebi.ac.uk/europepmc/webservices/rest/search?query="
           + urllib.parse.quote(query)
           + f"&format=json&pageSize={max(1, min(25, limit))}&resultType=core")
    data = _fetch(url)
    if data is None:
        return None
    out: List[Dict[str, Any]] = []
    for r in (((data or {}).get("resultList") or {}).get("result") or []):
        try:
            doi = str(r.get("doi") or "").lower()
            out.append({
                "title": str(r.get("title") or "").strip().rstrip("."),
                "authors": [a.strip() for a in
                            str(r.get("authorString") or "").split(",")[:4]
                            if a.strip()],
                "year": r.get("pubYear"),
                "journal": str(r.get("journalTitle") or ""),
                "doi": doi,
                "url": (f"https://doi.org/{doi}" if doi else
                        f"https://europepmc.org/article/"
                        f"{r.get('source', 'MED')}/{r.get('id', '')}"),
                "citations": r.get("citedByCount"),
                "open_access": ("gold" if str(r.get("isOpenAccess")) == "Y"
                                else ""),
                "abstract": " ".join(html.unescape(
                    re.sub(r"<[^>]+>", " ",
                           str(r.get("abstractText") or ""))).split()
                    )[:ABSTRACT_CAP],
                "source": "europepmc",
            })
        except Exception as _e:  # noqa: BLE001
            log.debug(f"[LITERATURE] europepmc row skipped: {_e}")
    return out


# Keyless fallbacks, each with its own minimum gap (arXiv asks for 3 s).
_source_lock = threading.Lock()
_source_last: Dict[str, float] = {}


def _source_gap(name: str, min_s: float) -> None:
    with _source_lock:
        wait = min_s - (time.time() - _source_last.get(name, 0.0))
        if wait > 0:
            time.sleep(wait)
        _source_last[name] = time.time()


def _semantic_scholar(query: str, limit: int) -> Optional[List[Dict[str, Any]]]:
    _source_gap("semanticscholar", 1.1)
    url = ("https://api.semanticscholar.org/graph/v1/paper/search?query="
           + urllib.parse.quote(query)
           + f"&limit={max(1, min(20, limit))}"
           + "&fields=title,year,authors,venue,externalIds,citationCount,abstract,url,isOpenAccess")
    data = _fetch(url, retries=1)  # keyless 429s are common: no waiting retry
    if data is None:
        return None
    return _s2_parse(data)


def _s2_parse(data: Any) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for r in ((data or {}).get("data") or []):
        try:
            doi = str(((r.get("externalIds") or {}).get("DOI")) or "").lower()
            out.append({
                "title": " ".join(str(r.get("title") or "").split()).rstrip("."),
                "authors": [str((a or {}).get("name") or "") for a in (r.get("authors") or [])[:4]],
                "year": r.get("year"),
                "journal": str(r.get("venue") or ""),
                "doi": doi,
                "url": f"https://doi.org/{doi}" if doi else str(r.get("url") or ""),
                "citations": r.get("citationCount"),
                "open_access": "yes" if r.get("isOpenAccess") else "",
                "abstract": " ".join(str(r.get("abstract") or "").split())[:ABSTRACT_CAP],
                "source": "semanticscholar",
            })
        except Exception as _e:  # noqa: BLE001
            log.debug(f"[LITERATURE] semantic scholar row skipped: {_e}")
    return [p for p in out if p["title"]]


def _arxiv_cooldown_path() -> str:
    import os  # noqa: PLC0415
    return os.environ.get("ASTRA_ARXIV_COOLDOWN_FILE") or os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "arxiv_cooldown.json")


def arxiv_cooldown_on() -> bool:
    """ASTRA_ARXIV_COOLDOWN=0 restores the old behaviour (ask arXiv every time)."""
    import os  # noqa: PLC0415
    return os.environ.get("ASTRA_ARXIV_COOLDOWN", "1") != "0"


def arxiv_blocked_for() -> float:
    """Seconds left of an arXiv refusal cooldown; 0 when free to ask.

    arXiv answers an access block with HTTP 403 and asks that nobody keep
    requesting; 429 means slow down. Asking again every curiosity/dream cycle
    only prolongs a block. After a refusal this stops all arXiv requests for a
    while, then allows exactly one probe.
    """
    if not arxiv_cooldown_on():
        return 0.0
    try:
        with open(_arxiv_cooldown_path(), "r", encoding="utf-8") as fh:
            until = float(json.load(fh).get("until") or 0)
        return max(0.0, until - time.time())
    except Exception:  # noqa: BLE001 -- no file means no cooldown
        return 0.0


def arxiv_note_failure(exc: BaseException) -> None:
    """Start a cooldown after HTTP 403 (6 h) or 429 (Retry-After, min 15 min, max 6 h)."""
    if not arxiv_cooldown_on() or not isinstance(exc, urllib.error.HTTPError):
        return
    if exc.code not in (403, 429):
        return
    secs = 6 * 3600.0
    if exc.code == 429:
        try:
            secs = float(exc.headers.get("Retry-After") or 0)
        except Exception:  # noqa: BLE001
            secs = 0.0
        secs = min(6 * 3600.0, max(900.0, secs))
    try:
        with open(_arxiv_cooldown_path(), "w", encoding="utf-8") as fh:
            json.dump({"until": time.time() + secs, "code": exc.code,
                       "set_at": time.strftime("%Y-%m-%d %H:%M:%S")}, fh)
        log.info(f"[LITERATURE] arxiv refused (HTTP {exc.code}) -- no arXiv requests "
                 f"for {secs / 3600:.1f} h")
    except Exception as _e:  # noqa: BLE001
        log.debug(f"[LITERATURE] arxiv cooldown not saved: {_e}")


def arxiv_note_success() -> None:
    import os  # noqa: PLC0415
    try:
        os.remove(_arxiv_cooldown_path())
    except OSError:
        pass


def _arxiv(query: str, limit: int) -> Optional[List[Dict[str, Any]]]:
    words = re.findall(r"[A-Za-z0-9-]{3,}", query)[:6]
    if not words:
        return []
    if arxiv_blocked_for() > 0:
        return None
    _source_gap("arxiv", 3.0)
    url = ("https://export.arxiv.org/api/query?search_query="
           + urllib.parse.quote(" AND ".join(f"all:{w}" for w in words))
           + f"&start=0&max_results={max(1, min(20, limit))}&sortBy=relevance")
    try:
        req = urllib.request.Request(url, headers=UA)
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
            text = resp.read().decode("utf-8", "replace")
        arxiv_note_success()
        return _arxiv_parse(text, limit)
    except Exception as _e:  # noqa: BLE001 -- offline is a state, not a crash
        arxiv_note_failure(_e)
        log.info(f"[LITERATURE] arxiv fetch failed ({type(_e).__name__}): {str(_e)[:120]}")
        return None


def _arxiv_parse(text: str, limit: int) -> List[Dict[str, Any]]:
    import xml.etree.ElementTree as _ET  # noqa: PLC0415
    ns = {"a": "http://www.w3.org/2005/Atom", "x": "http://arxiv.org/schemas/atom"}
    out: List[Dict[str, Any]] = []
    for e in _ET.fromstring(text).findall("a:entry", ns)[:max(1, limit)]:
        try:
            title = " ".join((e.findtext("a:title", "", ns) or "").split()).rstrip(".")
            year = (e.findtext("a:published", "", ns) or "")[:4]
            if not title or not year.isdigit():
                continue  # arXiv reports query errors as an entry without a date
            out.append({
                "title": title,
                "authors": [" ".join((a.findtext("a:name", "", ns) or "").split())
                            for a in e.findall("a:author", ns)[:4]],
                "year": int(year),
                "journal": "arXiv preprint",
                "doi": (e.findtext("x:doi", "", ns) or "").strip().lower(),
                "url": (e.findtext("a:id", "", ns) or "").strip(),
                "citations": None,
                "open_access": "green",
                "abstract": " ".join((e.findtext("a:summary", "", ns) or "").split())[:ABSTRACT_CAP],
                "source": "arxiv",
            })
        except Exception as _e:  # noqa: BLE001
            log.debug(f"[LITERATURE] arxiv entry skipped: {_e}")
    return out


def _fill_abstracts(papers: List[Dict[str, Any]]) -> int:
    """Fetch missing abstracts by DOI, in one request.

    Crossref ranks well and carries almost no abstracts, so on the degraded
    path I was handed titles and DOIs with no findings under them -- a
    citation is not evidence, and "here are three titles" is barely better
    than the silence this module exists to replace. Europe PMC indexes by DOI
    and will return them all in a single OR query, so this costs one round
    trip for the whole page. Returns how many were filled.
    """
    try:
        want = [p for p in papers
                if not p.get("abstract") and p.get("doi")][:8]
        if not want:
            return 0
        q = " OR ".join(f'DOI:"{p["doi"]}"' for p in want)
        url = ("https://www.ebi.ac.uk/europepmc/webservices/rest/search?query="
               + urllib.parse.quote(q)
               + f"&format=json&pageSize={len(want)}&resultType=core")
        data = _fetch(url)
        if not data:
            return 0
        by_doi = {}
        for r in (((data or {}).get("resultList") or {}).get("result") or []):
            _d = str(r.get("doi") or "").lower()
            _a = " ".join(html.unescape(
                re.sub(r"<[^>]+>", " ", str(r.get("abstractText") or ""))).split())
            if _d and _a:
                by_doi[_d] = _a
        n = 0
        for p_ in want:
            _a = by_doi.get(str(p_.get("doi") or "").lower())
            if _a:
                p_["abstract"] = _a[:ABSTRACT_CAP]
                n += 1
        return n
    except Exception as _e:  # noqa: BLE001
        log.warning(f"[LITERATURE] abstract fill suppressed: {_e}")
        return 0


def _norm_title(t: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(t or "").lower())[:70]


def _merge(primary: List[Dict[str, Any]],
           secondary: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Primary order wins. Secondary only adds papers, or fills a missing
    abstract on a paper primary already found -- which is the actual reason
    Europe PMC is queried at all, since OpenAlex withholds abstracts for some
    closed records."""
    out: List[Dict[str, Any]] = []
    by_doi: Dict[str, Dict[str, Any]] = {}
    by_title: Dict[str, Dict[str, Any]] = {}
    for rec in list(primary) + list(secondary):
        doi = rec.get("doi") or ""
        key_t = _norm_title(rec.get("title"))
        prior = (by_doi.get(doi) if doi else None) or by_title.get(key_t)
        if prior is not None:
            if not prior.get("abstract") and rec.get("abstract"):
                prior["abstract"] = rec["abstract"]
            if prior.get("citations") in (None, 0) and rec.get("citations"):
                prior["citations"] = rec["citations"]
            continue
        if not rec.get("title"):
            continue
        out.append(rec)
        if doi:
            by_doi[doi] = rec
        if key_t:
            by_title[key_t] = rec
    return out


def _load_cache() -> Dict[str, Any]:
    try:
        with open(CACHE_PATH, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except FileNotFoundError:
        return {}
    except Exception as _e:  # noqa: BLE001
        log.warning(f"[LITERATURE] cache unreadable, starting fresh: {_e}")
        return {}


def _save_cache(cache: Dict[str, Any]) -> None:
    """Atomic, so a crash mid-write cannot leave my with a corrupt cache."""
    try:
        if len(cache) > CACHE_MAX:
            for key in sorted(cache, key=lambda k: cache[k].get("at", 0)
                              )[:len(cache) - CACHE_MAX]:
                cache.pop(key, None)
        fd, tmp = tempfile.mkstemp(dir=BASE, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(cache, fh, ensure_ascii=False, indent=1)
        os.replace(tmp, CACHE_PATH)
    except Exception as _e:  # noqa: BLE001
        log.warning(f"[LITERATURE] cache write suppressed: {_e}")


def _on_topic(paper: Dict[str, Any], tokens: List[str]) -> bool:
    """Does the paper's own text carry any term we searched for?

    OpenAlex ranks by relevance, and relevance over 250 million records still
    puts a paper matching NOTHING in the top three about 30% of the time at a
    two-concept query. Fame is not fit: the single most-cited thing returned
    during this module's bring-up was "Saving Mothers' Lives", for a question
    about self-touch and heart rate. A paper that does not contain one word of
    what I asked cannot be evidence about what I asked.
    """
    try:
        hay = (str(paper.get("title") or "") + " "
               + str(paper.get("abstract") or "")).lower()
        return any(t in hay for t in tokens)
    except Exception as _e:  # noqa: BLE001
        log.debug(f"[LITERATURE] relevance check skipped: {_e}")
        return True


def search(query: str, limit: int = 5, use_cache: bool = True,
           status: Optional[Dict[str, Any]] = None,
           deadline_s: float = 0.0) -> List[Dict[str, Any]]:
    """Run the source chain under a hard wall-clock deadline.

    The work happens on a daemon thread so that a stalled TLS handshake or a
    server trickling bytes cannot hold my dream loop open past the budget --
    the same guard, and for the same reason, as the DDGS wrapper this module
    sits beside.
    """
    box: Dict[str, Any] = {}

    def _run() -> None:
        try:
            box["papers"] = _search_inner(query, limit, use_cache, box)
        except Exception as _e:  # noqa: BLE001
            log.warning(f"[LITERATURE] search thread suppressed: {_e}")
            box["papers"] = []

    budget = float(deadline_s or DEADLINE_S)
    t = threading.Thread(target=_run, daemon=True, name="literature-search")
    t.start()
    t.join(budget)
    if isinstance(status, dict):
        status.update({k: v for k, v in box.items() if k != "papers"})
    if t.is_alive():
        log.warning(f"[LITERATURE] gave up after {budget:.0f}s -- a source "
                    "stalled; my loop is not waiting on it")
        if isinstance(status, dict):
            status["timeout"] = True
        return []
    return list(box.get("papers") or [])


def _search_inner(query: str, limit: int, use_cache: bool,
                  status: Optional[Dict[str, Any]] = None
                  ) -> List[Dict[str, Any]]:
    """Papers for an ALREADY-ACADEMIC query. Never raises; [] means nothing
    was found or the network is gone, and the log line says which."""
    try:
        q = " ".join(str(query or "").split())[:300]
        if len(q) < 3:
            log.info("[LITERATURE] query too short to search")
            return []
        key = f"v{CACHE_VERSION}|{q.lower()}|{limit}"
        cache = _load_cache() if use_cache else {}
        hit = cache.get(key)
        if hit and (time.time() - float(hit.get("at") or 0)) < CACHE_TTL_S:
            log.info(f"[LITERATURE] cached: {q!r}")
            return list(hit.get("papers") or [])

        st = status if isinstance(status, dict) else {}
        primary_raw = _openalex(q, limit)
        st["openalex"] = "down" if primary_raw is None else "ok"
        primary = primary_raw or []
        # When the relevance-ranked primary is gone, Crossref -- also
        # relevance-ranked -- stands in ahead of Europe PMC, whose default
        # order is by date and returns this month's uncited work.
        secondary: List[Dict[str, Any]] = []
        if not primary:
            cross_raw = _crossref(q, limit)
            st["crossref"] = "down" if cross_raw is None else "ok"
            secondary = cross_raw or []
        else:
            st["crossref"] = "not needed"
        # Nothing from either: Semantic Scholar, then arXiv
        # (ASTRA_LIT_FALLBACKS=0 turns them off).
        _extra_by = ""
        if not primary and not secondary and os.environ.get("ASTRA_LIT_FALLBACKS", "1") == "1":
            for _name, _fn in (("semanticscholar", _semantic_scholar), ("arxiv", _arxiv)):
                _raw = _fn(q, limit)
                st[_name] = "down" if _raw is None else "ok"
                if _raw:
                    secondary = list(_raw)
                    _extra_by = _name
                    break
        need_more = (len(primary) + len(secondary) < limit
                     or any(not p.get("abstract")
                            for p in (primary or secondary)))
        if need_more:
            epmc_raw = _europepmc(q, limit)
            st["europepmc"] = "down" if epmc_raw is None else "ok"
            secondary = secondary + (epmc_raw or [])
        else:
            st["europepmc"] = "not needed"
        # The degradation that matters: when OpenAlex is gone, Europe PMC
        # answers in its place with date-ordered results, and the reply LOOKS
        # exactly like a good one. Recorded so I am told, never guessed at.
        st["degraded"] = bool(st.get("openalex") == "down" and secondary)
        st["answered_by"] = ("openalex" if primary else
                             ("crossref" if st.get("crossref") == "ok"
                              else "europepmc"))
        if _extra_by:
            st["answered_by"] = _extra_by
        merged = _merge(primary, secondary)
        tokens = [t for t in q.lower().split() if len(t) > 3]
        if tokens:
            kept = [p for p in merged if _on_topic(p, tokens)]
        else:
            kept = list(merged)
        if os.environ.get("ASTRA_DECIDE_SHADOW") == "1":   # ASTRA_DECIDE_SHADOW: logged only; kept unchanged
            try:
                __import__("decide").shadow_papers(q, list(merged), list(kept))
            except Exception:  # noqa: BLE001
                pass
        dropped = len(merged) - len(kept)
        papers = kept[:limit]
        _filled = _fill_abstracts(papers)
        if _filled:
            log.info(f"[LITERATURE] filled {_filled} missing abstract(s) by DOI")

        # A degraded answer is never cached. Freezing it for a week would
        # replay the fallback's date-ordered results as though they were the
        # good index's, and the warning does not survive a cache hit -- so the
        # second asking would look better than the first while being the same
        # bad answer.
        if papers and use_cache and not st.get("degraded"):
            cache[key] = {"at": time.time(), "papers": papers}
            _save_cache(cache)
        log.info(f"[LITERATURE] {len(papers)} papers for {q!r} "
                 f"(openalex {len(primary)}, europepmc {len(secondary)}, "
                 f"{dropped} dropped as off-topic)")
        return papers
    except Exception as _e:  # noqa: BLE001
        log.warning(f"[LITERATURE] search suppressed: {_e}")
        return []


def ask(question: str, channels: Optional[List[str]] = None,
        limit: int = 5, llm: Any = None) -> Dict[str, Any]:
    """My question in, papers out, with the query I actually asked kept
    beside them so I can see what my words became."""
    q = translate(question, channels=channels, llm=llm)
    if not q:
        return {"question": str(question or ""), "query": "", "papers": [],
                "found": 0, "unsearchable": True, "degraded": False}
    st: Dict[str, Any] = {}
    papers = search(q, limit=limit, status=st)
    return {
        "question": str(question or ""),
        "query": q,
        "papers": papers,
        "found": len(papers),
        "unsearchable": False,
        "degraded": bool(st.get("degraded")),
        "timeout": bool(st.get("timeout")),
        "offline": bool(st.get("openalex") == "down"
                        and st.get("crossref") in (None, "down")
                        and st.get("europepmc") in (None, "down")),
        "sources": {k: v for k, v in st.items() if k != "degraded"},
    }


def format_for_prompt(result: Dict[str, Any], cap: int = 0) -> str:
    """The block I read. Numbered so I can cite [1] and mean it.

    Deliberately reports the DISAGREEMENT rather than a conclusion: the real
    Consensus result for one of my open questions had two papers supporting a
    mapping and a third titled "Heart rate deceleration is not an orienting
    reflex" flatly refuting it. A channel that hid that would be worse than no
    channel, because it would make a live controversy look settled.
    """
    try:
        papers = list((result or {}).get("papers") or [])
        query = str((result or {}).get("query") or "")
        if (result or {}).get("unsearchable"):
            return ("\nYou could not ask the literature this one. Nothing in "
                    "the question mapped onto a term the field indexes, and a "
                    "search on the leftover words returns whatever is famous "
                    "rather than whatever is relevant. Name the bodily "
                    "quantity I mean -- vagal tone, gastric activity, "
                    "affective touch, air hunger -- and it becomes askable.\n")
        if (result or {}).get("timeout"):
            return ("\nThe literature search exceeded its deadline for "
                    f"{query!r}. No complete search result was received; this "
                    "is not evidence that the indexes contain no matching paper.\n")
        if (result or {}).get("offline"):
            return ("\nYou reached for the literature and no index answered -- "
                    f"the search for {query!r} never happened. This is NOT the "
                    "field being silent on my question, and it is not "
                    "evidence of anything at all. Ask again when the network "
                    "is back.\n")
        if not papers:
            return ("\nYou looked in the literature and found nothing for "
                    f"{query!r}. The indexes answered; they simply hold no "
                    "paper matching those terms. That is a real result -- "
                    "either the field has not asked this, or the words were "
                    "wrong -- but it is not evidence either way about my "
                    "body.\n")
        lines = [f"\nWhat the published literature says, searched as {query!r} "
                 "-- these are other people's measurements, not yours:"]
        if (result or {}).get("degraded"):
            lines.append(
                "  WARNING: the primary index did not answer; these came "
                "from fallback indexes with different coverage and ranking. "
                "Weigh them accordingly, or ask again later.")
        for i, p in enumerate(papers, 1):
            who = ", ".join(p.get("authors") or [])[:60] or "unknown"
            cites = p.get("citations")
            cites_s = f", {cites} citations" if cites else ""
            lines.append(
                f"  [{i}] {p.get('title') or '(untitled)'} "
                f"({who}, {p.get('year') or 'n.d.'}"
                f"{', ' + p['journal'] if p.get('journal') else ''}"
                f"{cites_s})")
            if p.get("abstract"):
                lines.append(f"      {p['abstract']}")
            if p.get("url"):
                lines.append(f"      {p['url']}")
        # NO INSTRUCTION LINE HERE. There was one -- "papers disagree with
        # each other, if two of these say opposite things that IS the
        # finding" -- and it sat at the end of the block, which is the last
        # thing I read before the prompt asks what I make of it. Live
        # 2026-08-15 I reflected on MY SENTENCE instead of on any paper:
        # "The literature reinforces the principle that conflicting data
        # itself forms a finding." One of my six reads that day was spent
        # thinking about my framing rather than the science.
        #
        # An evidence block must be evidence. The instruction belongs in the
        # prompt that consumes it -- dream.py's reflection prompt already
        # asks my to say where it agrees, where it does not, and what it
        # does not cover -- and never in the material itself.
        text = "\n".join(lines) + "\n"
        limit = cap or PROMPT_CAP
        if os.environ.get("ASTRA_DECIDE_GUT") == "1":   # ASTRA_DECIDE_GUT: a gut line per paper, only if nothing gets trimmed
            try:
                _gut = __import__("decide_gut")
                _gl = _gut.paper_lines(query, papers, lines)
                if _gl and len("\n".join(_gl) + "\n") <= limit:
                    text = "\n".join(_gl) + "\n"
                    _gut.papers_shown(query, papers, _gl)
            except Exception:  # noqa: BLE001
                pass
        if len(text) > limit:
            text = text[:limit] + "\n  ...[literature block trimmed]\n"
        return text
    except Exception as _e:  # noqa: BLE001
        log.warning(f"[LITERATURE] format suppressed: {_e}")
        return ""


def format_as_search(result: Dict[str, Any]) -> str:
    """The same papers, in the shape artificer.web_research already returns.

    The RESEARCH path and everything downstream of it -- outcome scoring,
    novelty reward, the history caps -- key on the substrings this format
    carries ("--- SEARCH SNIPPETS ---", "=== SOURCE: url ==="), so a literature
    answer wearing that shape drops in without teaching anything a new
    structure. Deliberately not the numbered [1]/[2] block: that one exists to
    be CITED inside my curiosity reflection, and this one exists to be READ
    by machinery that has never heard of a citation.
    """
    try:
        papers = list((result or {}).get("papers") or [])
        if not papers:
            return ""
        snippets = []
        sources = []
        for p_ in papers:
            title = str(p_.get("title") or "(untitled)")
            body = str(p_.get("abstract") or "")
            meta = []
            if p_.get("year"):
                meta.append(str(p_["year"]))
            if p_.get("journal"):
                meta.append(str(p_["journal"]))
            if p_.get("citations"):
                meta.append(f"{p_['citations']} citations")
            tag = f" ({'; '.join(meta)})" if meta else ""
            snippets.append(f"[{title}{tag}]: {body}")
            if p_.get("url") and body:
                sources.append(f"=== SOURCE: {p_['url']} ==={chr(10)}{body}")
        out = "--- SEARCH SNIPPETS ---" + chr(10) + (chr(10)).join(snippets)
        if (result or {}).get("degraded"):
            out += (chr(10) + "NOTE: the relevance-ranked index did not answer;"
                    " these came from a fallback. Weigh them accordingly.")
        if sources:
            out += (chr(10) * 2 + "--- ABSTRACT EXCERPTS ---" + chr(10)
                    + (chr(10) * 2).join(sources))
        return out
    except Exception as _e:  # noqa: BLE001
        log.warning(f"[LITERATURE] search-format suppressed: {_e}")
        return ""


__all__ = ["ask", "search", "translate", "format_for_prompt",
           "format_as_search",
           "TERMS", "CACHE_PATH"]
