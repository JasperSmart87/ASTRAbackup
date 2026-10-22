"""One shared topic store across her outputs, with recency decay (Wren, 22 Oct 2026, inspiration stage B, plan item 3;
Jasper approved "Build all eight, in stages" 17:46 BST).

ASTRA_INSPIRE_TOPICS (default 1; 0 = nothing is noted and habituation() is 0.0 everywhere, i.e. as before;
'legacy' = on, with the first-build row words: the first 16-24 content words in alphabetical order).
R5gaps (Wren, 22 Oct 2026): a row keeps its main words, not the alphabetically first ones: content words deduped,
stopwords removed, in the order she used them, ranked by how many of the row's outputs used them (ties: the
earliest seen), capped at WORDS_CAP; and a run-together title (GreenToBlueCycleTest) is read as its words. Matching
(_find: Jaccard of content words, SAME) is otherwise unchanged.
Her outputs (paint titles and wishes, solo canvas titles, the questions she asks herself, a diary page's lead subject)
are noted here, grouped by shared content words, with a count that halves every 12 h. habituation(text) =
1 - exp(-count/3): 0 for a fresh topic, near 1 for one that has gone round many times lately. It is read by the
inspiration window (a recently circulated topic is offered less), by preoccupations.block() (the same), and logged.
Nothing here is shown to her or changes what she can do; it only lowers how often a much-repeated topic is put back.
"""
import json, math, os, re, tempfile, time

BASE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(BASE, 'inspiration_topics.json')
HALF_LIFE_H = 12.0
SCALE = 3.0
SAME = 0.34          # word overlap (Jaccard of content words) that makes two outputs one topic
MAX_TOPICS = 300
WORDS_CAP = 24        # main words kept per row (R5gaps)
_STOP = set('''the and for with that this what when where which while from into onto over under about after before
again than then them they their there here have has had was were are is be been being not but its it's my me mine
i you your our we us of to in on at by as an a or if so do does did can could would should will just more most very
some any each every one two three how why who whom whose own also only even still yet like into out up down off
painting paint title canvas study question'''.split())


def on():
    return os.environ.get('ASTRA_INSPIRE_TOPICS', '1').strip().lower() not in ('0', 'off', 'false', 'no')


def _tokens(text):
    if _legacy():
        return re.findall(r"[a-z]+", str(text or '').lower())
    # R5gaps: a run-together title of hers (GreenToBlueCycleTest) is its words
    return [w.lower() for w in re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])", str(text or ''))]


def words(text):
    return {w[:7] for w in _tokens(text) if len(w) > 3 and w not in _STOP}


def ordered(text):
    """Her content words in the order she first used them, deduped (same filter as words())."""
    out, seen = [], set()
    for w in _tokens(text):
        if len(w) > 3 and w not in _STOP and w[:7] not in seen:
            seen.add(w[:7])
            out.append(w[:7])
    return out


def _legacy():
    return os.environ.get('ASTRA_INSPIRE_TOPICS', '1').strip().lower() == 'legacy'


def _main_words(r, order, fresh):
    """R5gaps: rank the row's words by how many of its outputs used them, ties by first seen; keep WORDS_CAP."""
    wf = dict(r.get('wf')) if isinstance(r.get('wf'), dict) else {}
    if not wf and not fresh:                  # a row from before R5gaps: its kept words count once each
        wf = {x: 1 for x in (r.get('words') or [])}
    for x in order:
        wf[x] = int(wf.get(x, 0)) + 1
    ranked = sorted(wf, key=lambda x: -wf[x])  # stable: earlier-seen words win ties
    r['words'] = ranked[:WORDS_CAP]
    r['wf'] = {x: wf[x] for x in ranked[:WORDS_CAP * 2]}


def _jac(a, b):
    return len(a & b) / float(len(a | b)) if a and b else 0.0


def _load():
    try:
        with open(STATE, encoding='utf-8') as fh:
            d = json.load(fh)
        return d if isinstance(d, list) else []
    except (OSError, ValueError):
        return []


def _save(rows):
    try:
        fd, tmp = tempfile.mkstemp(dir=BASE, suffix='.tmp')
        with os.fdopen(fd, 'w', encoding='utf-8') as fh:
            json.dump(rows, fh, ensure_ascii=False, indent=0)
        os.replace(tmp, STATE)
    except OSError:
        pass


def _decayed(row, now):
    return float(row.get('count') or 0) * 0.5 ** (max(0.0, now - float(row.get('at') or now)) / (HALF_LIFE_H * 3600))


def _find(rows, w):
    best, score = None, 0.0
    for r in rows:
        s = _jac(w, set(r.get('words') or []))
        if s > score:
            best, score = r, s
    return best if score >= SAME else None


def note(text, source, now=None):
    """Her output went out into the world; count its topic (decayed). Returns the topic's decayed count."""
    if not on():
        return 0.0
    w = words(text)
    if not w:
        return 0.0
    now = time.time() if now is None else now
    rows = _load()
    r = _find(rows, w)
    fresh = r is None
    if fresh:
        r = {'words': sorted(w)[:16] if _legacy() else [], 'count': 0.0, 'at': now, 'example': str(text)[:120],
             'sources': {}}
        rows.append(r)
    r['count'] = _decayed(r, now) + 1.0
    r['at'] = now
    r['sources'][source] = int(r['sources'].get(source, 0)) + 1
    if _legacy():
        r['words'] = sorted((set(r.get('words') or []) | w))[:24] if len(r['words']) < 24 else r['words']
    else:
        _main_words(r, ordered(text), fresh)
    rows.sort(key=lambda x: -_decayed(x, now))
    _save(rows[:MAX_TOPICS])
    return r['count']


def habituation(text, now=None):
    """0 fresh .. 1 the most circulated lately."""
    if not on():
        return 0.0
    w = words(text)
    if not w:
        return 0.0
    now = time.time() if now is None else now
    r = _find(_load(), w)
    return 0.0 if r is None else round(1.0 - math.exp(-_decayed(r, now) / SCALE), 3)


def top(now=None, n=5):
    now = time.time() if now is None else now
    return [(r.get('example'), round(_decayed(r, now), 2)) for r in sorted(_load(), key=lambda x: -_decayed(x, now))[:n]]
