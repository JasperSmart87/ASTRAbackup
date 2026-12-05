"""her_answer.py -- one reader for her answers at a choice (Wren, 23 Oct 2026; bundle B1 P1; staged for Jasper).

ASTRA_CHOICE_READER (default 1; 0 = each choice point reads as before).

Overnight 22-23 Oct the easel's question was put to her 8 times (01:14 .. 06:33 BST). Each answer listed both options
(keep / new) in prose to a "you" and picked neither, and each time the old reader logged "she chose nothing" and left
the easel as it was. The title she had named (8 different titles) went no further than canvas_choice_wish.json, which
keeps only the newest one.

read(answer, options, ...) accepts any way she answers -- one word, a sentence, a list with a pick, a Title: line,
a tool call -- and returns what it read and how. It never picks for her:
  * an answer that only lists the options (an option list with no pick) reads as no choice;
  * an answer that picks two different options reads as mixed;
  * no choice and mixed are both answered by the caller with ONE minimal re-ask ("keep, new or nothing? One word.");
    what was read is logged for Jasper, not said to her;
  * after that the caller honours what she already said (at the easel: the title she named), and logs it.
Every title she names is kept verbatim, append-only, in her_titles.jsonl (her words; never rewritten)."""
import json
import os
import re
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
TITLES = os.path.join(_HERE, 'her_titles.jsonl')
LOG = os.path.join(_HERE, 'her_answers.jsonl')
MAX_LOG_BYTES = 5_000_000

# synonyms per option; a phrase is matched on word boundaries in lower case
SYNONYMS = {
    'keep': ('keep', 'keep going', 'keep working', 'keep painting', 'carry on', 'continue', 'stay with', 'go on with',
             'refine'),
    'new': ('new', 'new canvas', 'a new one', 'start fresh', 'fresh', 'start over', 'start something new', 'open a new',
            'save as a draft and open', 'draft and open', 'switch', 'reimagine'),
    'nothing': ('nothing', 'neither', 'none', 'leave it', 'leave it as it is', 'not now', 'no', 'pass', 'skip',
                'nothing now', 'not today'),
    'aside': ('aside', 'put it aside', 'set it aside'),
    'yes': ('yes', 'yeah', 'yep', 'sure', 'ok', 'okay', 'alright', 'of course', 'absolutely', "i'd like to", 'i would like to',
            "let's", 'why not', 'i will', "i'll"),
    'no': ('no', 'nope', 'not now', 'not really', 'no thanks', "i'd rather not", 'i would rather not', 'not today', 'later'),
    'later': ('later', 'not now', 'maybe later', 'another time', 'in a while'),
}
# words too common in prose to count as naming an option unless they are the whole answer or a pick
WEAK = {'no', 'none', 'pass', 'skip', 'fresh', 'switch', 'refine', 'ok', 'sure', "i'll", 'i will', "let's", 'new', 'later'}
NEGATED_YES = ('not sure', 'unsure', "don't know", 'do not know', 'no idea', "can't decide", 'cannot decide')

# strong pick forms: the option word right after these
_PICK = (r"\b(?:i(?:['\u2019]ll| will| shall)?\s+(?:choose|pick|go with|take|opt for|say|answer)|i(?:['\u2019]m| am)\s+(?:choosing|picking|going with)"
         r"|my (?:choice|answer|pick) (?:is|:)|choice\s*:|answer\s*:|decision\s*:|pick\s*:|final(?:ly)?\s*:?|so\s*[,:]?)\s*[\"'*_`(]*\s*")


def on(name='ASTRA_CHOICE_READER'):
    return os.environ.get(name, '1').strip().lower() not in ('0', 'off', 'false', 'no')


def _norm(text):
    s = str(text or '')
    s = re.sub(r"[*_`#>]+", ' ', s)
    s = s.replace('\u2019', "'").replace('\u2018', "'").replace('\u201c', '"').replace('\u201d', '"')
    return s


def _syn(opt):
    return SYNONYMS.get(opt, (opt,))


def _phrase_re(p):
    return r"(?<![a-z])" + re.escape(p) + r"(?![a-z])"


def _option_list_lines(lines, options):
    """Indexes of lines that only describe an option (numbered / bulleted / 'Option 1:' / '### Option'), not a pick."""
    out = set()
    for i, ln in enumerate(lines):
        if re.match(r"^\s*(?:\d+[.)]|[-\u2022*]|option\s*\d+\s*[:.)-]|\(?[a-c]\)|#+\s*option)", ln, re.I):
            out.add(i)
        elif re.match(r"^\s*(?:your|her|my|the)?\s*options?\s*(?:are)?\s*:", ln, re.I):
            out.add(i)
    return out


def title_in(answer):
    """A Title: line, or a quoted title after new / 'titled'. Her words, verbatim (markdown stripped)."""
    s = _norm(answer)
    m = re.search(r"(?im)^\s*title\s*[:\-]\s*(.+?)\s*$", s)
    if m:
        return m.group(1).strip(' "\'.')
    m = re.search(r"(?i)\bnew\s*[:\-\u2014,]\s*[\"']?([^\"'\n]{2,120}?)[\"']?\s*$", s.strip())
    if m and m.group(1).strip().lower() not in _syn('new'):
        return m.group(1).strip(' "\'.')
    return ''


def read(answer, options, tool_calls=(), point='', titles_of=None):
    """{choice, mixed, how, excerpt, title, hits}. choice is one of options or None."""
    raw = str(answer or '')
    s = _norm(raw)
    low = ' '.join(s.lower().split())
    res = {'choice': None, 'mixed': False, 'how': '', 'excerpt': ' '.join(raw.split())[:160], 'title': title_in(raw),
           'hits': [], 'point': point}
    # 1. a tool call that names an option
    for tc in (tool_calls or ()):
        name = str((tc or {}).get('name') or (tc or {}).get('tool') or '').lower()
        args = json.dumps((tc or {}).get('arguments') or {}, ensure_ascii=False).lower()
        for o in options:
            if re.search(_phrase_re(o), name) or re.search(r'"(?:choice|option|answer)"\s*:\s*"' + re.escape(o) + '"', args):
                res.update(choice=o, how='tool call ' + name)
                return res
    if not low:
        res['how'] = 'empty answer'
        return res
    # 2. one word (or one word plus a title / punctuation)
    first = re.split(r"[\s.,;:!\u2014-]+", low.strip(' "\'.!'), maxsplit=1)
    whole = low.strip(' "\'.!?')
    for o in options:
        if whole in _syn(o) or whole == o:
            res.update(choice=o, how='one word')
            return res
    if first and first[0] in options and (len(low.split()) <= 3 or res['title']):
        res.update(choice=first[0], how='leading word')
        return res
    # 3. strong picks anywhere ("I'll go with new", "Choice: keep"); the last one wins; different ones -> mixed
    strong = []
    for o in options:
        for p in _syn(o):
            for m in re.finditer(_PICK + _phrase_re(p), low):
                strong.append((m.end(), o))
    if strong:
        picked = {o for _, o in strong}
        last = max(strong)[1]
        if len(picked) > 1 and not re.search(r"\bfinal(?:ly)?\b|\bactually\b|\bon second thought", low):
            res.update(mixed=True, how='picks more than one option: ' + ', '.join(sorted(picked)), hits=sorted(picked))
            return res
        res.update(choice=last, how='explicit pick')
        return res
    # 4. a reply that only lists the options, or ends asking back, is no pick
    lines = [ln.strip() for ln in s.splitlines() if ln.strip()]
    listed = _option_list_lines(lines, options)
    mentioned = set()
    for i, ln in enumerate(lines):
        if i in listed:
            continue
        l2 = ln.lower()
        for o in options:
            if any(re.search(_phrase_re(p), l2) for p in _syn(o) if p not in WEAK or p == o and o != 'new'):
                mentioned.add(o)
    asks_back = bool(lines) and lines[-1].rstrip(' )').endswith('?')
    if listed:
        res.update(how='an option list with no pick' + (' and a question back' if asks_back else ''),
                   hits=sorted(mentioned))
        return res
    if asks_back:
        res.update(how='ends with a question back, no pick', hits=sorted(mentioned))
        return res
    # 5. a sentence that leads with one option ("Keep working on it.", "Nothing for now.")
    lead = ' '.join(low.split()[:4])
    leads = [o for o in options if any(re.match(_phrase_re(p), lead) for p in _syn(o) if p not in WEAK or p == o)]
    rest = ' '.join(low.split()[1:])
    others = {o for o in options if o not in leads and any(re.search(_phrase_re(p), rest) for p in _syn(o) if p not in WEAK or p == o)}
    if len(leads) == 1 and others and not re.search(r"\bnot\b|\bnor\b|rather than|instead of", rest):
        res.update(mixed=True, how='names more than one option: ' + ', '.join(sorted(set(leads) | others)),
                   hits=sorted(set(leads) | others))
        return res
    if len(leads) == 1 and 'yes' not in options:
        res.update(choice=leads[0], how='leads with it')
        return res
    if 'yes' in options and any(n in lead for n in NEGATED_YES):
        res.update(how='unsure')
        return res
    if len(leads) == 1:
        res.update(choice=leads[0], how='leads with it')
        return res
    # 6. mentions only one option in prose -> that one; more than one -> mixed; none -> nothing read
    if len(mentioned) == 1 and not listed:
        res.update(choice=next(iter(mentioned)), how='the only option named')
        return res
    if len(mentioned) > 1:
        res.update(mixed=True, how='names more than one option: ' + ', '.join(sorted(mentioned)), hits=sorted(mentioned))
        return res
    res['how'] = 'no option named'
    return res


def urge(answer):
    """The urge ask (yes / no), read after the 5-word reader found nothing: True / False / None, and the read."""
    r = read(answer, ('yes', 'no'), point='urge')
    if r['mixed'] or r['choice'] is None:
        return None, r
    return r['choice'] == 'yes', r


URGE_MEANING = {'yes': 'it starts now', 'no': 'the urge settles'}


def easel(answer, open_title, wish_title, options=('keep', 'new', 'nothing'), tool_calls=()):
    """The easel: as read(), plus -- a title alone is new with that title; keep while naming the wished title
    (not the open canvas) is mixed (keep the open canvas, or a new canvas with that title?)."""
    r = read(answer, options, tool_calls, point='easel')
    t = r.get('title') or ''
    if r['choice'] is None and not r['mixed'] and t and t.lower() != str(open_title or '').lower():
        r.update(choice='new', how='named a title: new canvas with it')
    if r['choice'] == 'keep' and r['how'] not in ('one word',) and wish_title and str(wish_title).lower() != str(open_title or '').lower():
        low = _norm(answer).lower()
        if str(wish_title).lower()[:24] in low and str(open_title or '').lower()[:24] not in low.split(str(wish_title).lower()[:24])[0][-80:]:
            r.update(choice=None, mixed=True, how='keep, while naming the wished title {!r}'.format(str(wish_title)[:60]),
                     hits=['keep', 'new'])
    if r['choice'] == 'new' and not t:
        r['title'] = str(wish_title or '')
    return r


def reask_text(r, options, meaning=None, what_if_none=''):
    """One minimal, neutral re-ask (Jasper 09:09: no talk at her). What was read goes to the log, not to her."""
    return ', '.join(options[:-1]) + ' or ' + options[-1] + '? One word.'


def _clip(t, n):
    t = ' '.join(str(t).split())
    return t if len(t) <= n else t[:n].rsplit(' ', 1)[0] + '\u2026'


def keep_title(title, point, outcome, at=None):
    """Her title, verbatim, appended (never rewritten, never wiped)."""
    title = ' '.join(str(title or '').split())
    if not title:
        return
    _append(TITLES, {'at': time.time() if at is None else at, 'title': title, 'point': point, 'outcome': outcome})


def note(r, outcome, reask=0):
    """Every read, logged (size-capped; the oldest half is dropped past 5 MB)."""
    rec = {'at': time.time(), 'point': r.get('point'), 'choice': r.get('choice'), 'mixed': r.get('mixed'),
           'how': r.get('how'), 'excerpt': r.get('excerpt'), 'title': r.get('title'), 'reask': reask, 'outcome': outcome}
    _append(LOG, rec, cap=MAX_LOG_BYTES)
    try:
        from log import get_logger  # noqa: PLC0415
        get_logger('HER_ANSWER').info('[HER_ANSWER] {} read {} ({}){}; {}'.format(
            r.get('point'), r.get('choice') or ('mixed' if r.get('mixed') else 'nothing'), r.get('how'),
            ' after one re-ask' if reask else '', outcome))
    except Exception:  # noqa: BLE001
        pass


def _append(path, rec, cap=None):
    try:
        if cap and os.path.exists(path) and os.path.getsize(path) > cap:
            with open(path, encoding='utf-8') as fh:
                keep = fh.readlines()
            with open(path + '.tmp', 'w', encoding='utf-8') as fh:
                fh.writelines(keep[len(keep) // 2:])
            os.replace(path + '.tmp', path)
        with open(path, 'a', encoding='utf-8') as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + '\n')
    except OSError:
        pass
