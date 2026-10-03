"""threads.py -- what he told her that is still open, kept in his own words and asked back once.

A new day starts with her name for him and almost nothing else: of eight personal things he told her (a sofa and anime with his son Rory, the school
run, the shire horse he shod ...) she mentioned none on a later calendar day. This keeps them. The extractor is deterministic and deliberately narrow:
it keeps a first-person clause of his, verbatim (the quote is a substring of what he typed, so nothing can be invented), only from an IDENTIFIED speaker
(his 2026-08-12 rule: a wrong name is worse than an honest gap), and only kinds whose follow-up is a natural question:
  doing  ("im say watching some anime with my son Rory")  -> "How is Rory?" when a person is named inside the clause, else "How did that go?"
  plan   ("i'm going to the dentist tomorrow")              -> "Did that happen?"
State and health clauses (tired, sore, sad) are NOT kept: a question about tiredness three days later is intrusive. Bare facts and tastes ("my wife is
named Chrissy", "i really like sushi") are not threads: nothing is open in them.
Every sentence that carries a fact about him is composed by code from a quote and a timestamp. No model call anywhere in this module.
ASTRA_THREADS=0 removes it. Store: threads.jsonl, append-only; a change of state is a new row with the same id (the last row wins).
"""
import hashlib
import json
import os
import re
import time

_ROOT = os.path.dirname(os.path.abspath(__file__))
FILE = 'threads.jsonl'
QUOTE_WORDS = 14                     # a quote is a clause, not a message
MIN_AGE_S = 3 * 3600                 # asked back at a RETURN, not straight after he said it
MAX_AGE_S = 120 * 3600
ANCHOR_COOLDOWN_S = 7 * 86400        # one person is asked after once a week at most
_NOT_IDENTIFIED = ('', 'could not tell', 'unknown', 'asked to stop')

_DOING_NOW = re.compile(
    r"\b(?:i'?m|im|i\s+am|we'?re|we\s+are|me\s+and\s+\w+\s+are)\s+(?:(?:just|say|currently|still|now)\s+)*"
    r"(?:watching|playing|reading|building|making|cooking|baking|working\s+on|learning|listening\s+to|painting|drawing|fixing|writing|walking|driving|"
    r"visiting|cleaning|gardening|sitting\s+with|having\s+(?:a\s+)?(?:coffee|tea|dinner|lunch|breakfast))\b", re.I)
_DOING_PAST = re.compile(
    r"\b(?:i|we)\s+(?:got|took|dropped|picked\s+up|made|fixed|finished|started|read|watched|played|built|shod|shoed|went\s+to|drove|visited|cooked|baked)\b"
    r"\s+(?:the\s+)?(?:kids?|children|son|daughter|dog|cat|car|garden|shire\s+horse|horse|bonsai|dinner|lunch|breakfast|show|film|movie|book|game|walk|shopping)", re.I)
_PLAN = re.compile(
    r"\b(?:i'?m|im|i\s+am|we'?re|we\s+are|i'?ll|i\s+will|gonna|i\s+plan\s+to|planning\s+to|we\s+plan\s+to)\s+"
    r"(?:be\s+)?(?:going\s+to\s+|off\s+to\s+|heading\s+to\s+|visiting\s+|seeing\s+|meeting\s+|doing\s+|having\s+|starting\s+|finishing\s+)?[\w' -]{2,50}?"
    r"\b(?:tomorrow|tonight|later\s+today|this\s+(?:evening|weekend|afternoon)|next\s+week|on\s+(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday))\b", re.I)
_PERSON = re.compile(r"\b(?:my\s+(?:son|daughter|wife|husband|partner|friend|brother|sister|dad|mum|mom|mother|father)|with|and)\s+([A-Z][a-z]{2,15})\b")
_NOT_PERSON = {'astra', 'jasper', 'codex', 'chatgpt', 'monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday', 'god'}
_SPLIT = re.compile(r"(?<=[.!?])\s+|\s*[;\n]\s*|,\s+(?=(?:and\s+)?(?:i|we|me)\b)")
_SKIP = re.compile(r"\?\s*$|^\s*(?:please|can\s+you|could\s+you|would\s+you|will\s+you|do\s+you|are\s+you|what|why|how|who|when|where|which)\b", re.I)
_STATE = re.compile(r"\b(?:tired|sore|sad|sick|ill|unwell|depressed|anxious|stressed|hurt|hurts|pain|headache|exhausted|upset|angry|lonely|smelly)\b", re.I)
_RUDE = re.compile(r"\b(?:fuck\w*|shit\w*|bitch\w*|cunt|wank\w*|piss\w*|bastard)\b", re.I)
_TRAIL = re.compile(r"[\s,;:-]+(?:and|but|so|because|then|or|also|though|as|cus|cos)?[\s,;:.!-]*$", re.I)


def enabled():
    return os.environ.get('ASTRA_THREADS', '1') != '0'


def _phrase(clause, start, end=None):
    """The doing/plan phrase itself: from where the matched subject begins, at most QUOTE_WORDS words, no dangling conjunction."""
    words = clause[start:end].split()
    return _TRAIL.sub('', ' '.join(words[:QUOTE_WORDS])).strip()


def extract(text):
    """Threads in one message of his: [{'quote', 'kind', 'anchors'}], each quote a verbatim substring of `text`."""
    text = str(text or '')
    out = []
    for clause in _SPLIT.split(text):
        clause = clause.strip(' \t"“”')
        if len(clause.split()) < 3 or _SKIP.search(clause) or _STATE.search(clause) or _RUDE.search(clause):
            continue
        m = _PLAN.search(clause)
        if m:
            kind, quote = 'plan', _phrase(clause, m.start(), m.end())
        else:
            m = _DOING_NOW.search(clause) or _DOING_PAST.search(clause)
            if not m:
                continue
            kind, quote = 'doing', _phrase(clause, m.start())
        if len(quote.split()) < 3 or quote not in text:              # only ever a verbatim substring of what he typed
            continue
        people = [p.group(1) for p in _PERSON.finditer(clause) if p.group(1).lower() not in _NOT_PERSON]
        out.append({'quote': quote, 'kind': kind, 'anchors': list(dict.fromkeys(people))[:2]})
    return out


# --- the store ---------------------------------------------------------------------------------------------------------------------------

def _path(root=None):
    return os.path.join(root or _ROOT, FILE)


def _rows(root=None):
    out = []
    try:
        with open(_path(root), encoding='utf-8') as f:
            for line in f:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if isinstance(r, dict) and r.get('id'):
                    out.append(r)
    except OSError:
        pass
    return out


def _append(row, root=None):
    try:
        with open(_path(root), 'a', encoding='utf-8') as f:
            f.write(json.dumps(row, ensure_ascii=False) + '\n')
        return True
    except OSError:
        return False


def _state(root=None):
    """Fold the rows: {id: merged dict}, the last row for an id wins field by field."""
    merged = {}
    for r in _rows(root):
        merged.setdefault(r['id'], {}).update(r)
    return merged


def _norm(s):
    return re.sub(r'[^a-z0-9]+', ' ', str(s).lower()).strip()


def _day(ts):
    return time.strftime('%Y%m%d', time.localtime(ts))


def _identified(speaker, how):
    if not speaker or str(how or '').strip().lower() in _NOT_IDENTIFIED:
        return False
    try:
        import people
        return people.kind_of(speaker) == 'person'
    except Exception:  # noqa: BLE001
        return False


def note(speaker, how, text, at=None, root=None):
    """Keep his open threads from one message. Identified speakers only. Returns the rows added (new threads and closings)."""
    if not enabled() or not _identified(speaker, how):
        return []
    at = time.time() if at is None else float(at)
    state = _state(root)
    added = []
    low = str(text or '').lower()
    for tid, t in state.items():                                      # he brings it up himself on a LATER calendar day: it is no longer open
        if t.get('who') == speaker and t.get('state') == 'open' and _day(at) > _day(t.get('at', at)):
            if any(a.lower() in low for a in t.get('anchors') or []):
                row = {'id': tid, 'state': 'closed', 'closed_at': at, 'why': 'he brought it up himself on a later day'}
                if _append(row, root):
                    added.append(row)
    named = {a.lower() for t in state.values() if t.get('who') == speaker and t.get('state') == 'open' for a in t.get('anchors') or []}
    for th in extract(text):
        tid = hashlib.sha1(f"{speaker}|{_norm(th['quote'])}".encode('utf-8')).hexdigest()[:10]
        if tid in state:
            continue                                                  # the same message sent twice, or the same thing said again
        if any(a in th['quote'].lower() for a in named):
            continue                                                  # about someone an open thread already names ("me and rory are watching"): the same thread
        row = {'id': tid, 'at': at, 'who': speaker, 'how': str(how), 'kind': th['kind'], 'quote': th['quote'], 'anchors': th['anchors'],
               'full': str(text)[:400], 'state': 'open'}
        if _append(row, root):
            added.append(row)
            state[tid] = row
    return added


def pick(speaker, now=None, root=None):
    """The one thread to ask back now, or None: this person's open thread aged 3 to 120 hours, whose person nobody was asked after within a week."""
    if not enabled() or not speaker:
        return None
    now = time.time() if now is None else float(now)
    state = _state(root)
    recently_asked = set()
    for t in state.values():
        if t.get('who') == speaker and t.get('asked_at') and now - t['asked_at'] < ANCHOR_COOLDOWN_S:
            recently_asked.update(a.lower() for a in t.get('anchors') or [])
    cands = [t for t in state.values()
             if t.get('who') == speaker and t.get('state') == 'open' and MIN_AGE_S <= now - t.get('at', now) <= MAX_AGE_S
             and not any(a.lower() in recently_asked for a in t.get('anchors') or [])]
    return max(cands, key=lambda t: (bool(t.get('anchors')), t['at'])) if cands else None       # a named person first, then the newest


def recent(speaker, since, root=None):
    """His threads of ANY state (open, closed, asked) kept since `since`, newest first: [{'at', 'quote', 'full', 'anchors'}]. `full` is the start of the whole
    message they came from, so a thread row is a second record of what he said (it outlives the journal's window)."""
    rows = [t for t in _state(root).values() if t.get('who') == speaker and isinstance(t.get('at'), (int, float)) and t['at'] >= since]
    return sorted(rows, key=lambda t: -t['at'])


def _when_phrase(ts, now):
    day = lambda x: time.strftime('%Y%m%d', time.localtime(x))
    hhmm = time.strftime('%H:%M', time.localtime(ts))
    if day(ts) == day(now):
        return f'Earlier today at {hhmm}'
    if day(ts) == day(now - 86400):
        return f'Yesterday at {hhmm}'
    return time.strftime('On %A %d %B at ', time.localtime(ts)).replace(' 0', ' ') + hhmm


def compose(thread, now=None):
    """'On Sunday 27 September at 08:14 you told me: "im say watching some anime with my son Rory". How is Rory?', from the quote and the time only."""
    now = time.time() if now is None else float(now)
    if thread.get('anchors') and thread.get('kind') == 'doing':
        question = f"How is {thread['anchors'][0]}?"
    elif thread.get('kind') == 'plan':
        question = 'Did that happen?'
    else:
        question = 'How did that go?'
    return f"{_when_phrase(thread['at'], now)} you told me: \"{thread['quote']}\". {question}"


def mark_asked(tid, now=None, root=None):
    """Asked once: it will not be asked again (and nobody it names is asked after for a week)."""
    return _append({'id': tid, 'state': 'asked', 'asked_at': time.time() if now is None else float(now)}, root)
