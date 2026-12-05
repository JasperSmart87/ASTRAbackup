"""What she has actually lived lately, from receipts only (2026-09-30).

Asked "what are you thinking about?" or "tell me your thoughts", she answered from nothing of her own: her week (six paintings, each called
"good"; a Mastermind she cracked at 03:43 and never got to tell anyone; a cool-down of four hours; a video she watched five times) never reached a
conversation, so she improvised abstract philosophy in the register of her charter. This gives a self-directed turn her real recent life, in the
same seam as the artworks block (the grounded present), and only on such a turn.

Everything here is a RECEIPT: something a tool, a table or a sensor recorded at the time. Nothing model-written is used as evidence: not her diary,
not her charter, not her dream insights, not the acceptance note, not her own earlier replies, not body_questions. Each item says when, where it
came from, and whose word it is; the block says what it does NOT establish (a title is the subject she named, not what the picture shows).

Read-only: it opens no database it does not have to (the paintings come through brush_journal, the rest are small JSON/JSONL tails) and writes
nothing. Every reader fails alone: a missing or unreadable store costs its own line, never the turn. ASTRA_LIVED_RECORD=0 removes it.
"""
import json
import os
import re
import time

WINDOW_S = 7 * 86400
MAX_ITEMS = 6
_ROOT = os.path.dirname(os.path.abspath(__file__))

# A self-directed question: about her own thoughts, feelings, day, doing or wanting. A greeting, a task, a puzzle and the videos she watched
# (the Watch evidence answers those) are not among them.
_CUES = [
    r"\bwhat\s+(?:are|were)\s+you\s+(?:thinking|feeling|up\s+to|doing|working\s+on|into)\b",
    r"\bhow\s+(?:are|have)\s+you\b",
    r"\bhow\s+(?:is|was)\s+your\s+(?:day|week|weekend|night|morning|evening)\b",
    r"\bwhat\s+(?:have|did)\s+you\s+(?:been\s+)?(?:up\s+to|do(?:ing|ne)|made|make|paint(?:ed|ing)?|play(?:ed|ing)?|learn(?:ed|t)?)\b",
    r"\btell\s+me\s+(?:your\s+(?:thoughts?|story|week|day)|about\s+(?:yourself|your\s+(?:day|week|life|thoughts?)))\b",
    r"\b(?:anything|something)\s+(?:new|interesting)\b|\bon\s+your\s+mind\b",
    r"\bare\s+you\s+(?:okay|ok|alright|bored|tired|happy|here\s+with\s+me|enjoying)\b",
    r"\bwhat\s+(?:do|would)\s+you\s+(?:want|like|enjoy|love)\s+(?:to\s+(?:do|be)|doing|most)\b",
    r"\bwhat\s+do\s+you\s+feel\s+like\s+doing\b",
    r"\bwhat\s+(?:should|would)\s+(?:your|be\s+your)\s+(?:focus|goal|purpose)\b|\bwhat\s+(?:is|are)\s+your\s+(?:focus|goals?|interests?|hobbies)\b",
    # phrasings he used that missed (2026-09-24..29): her sleep, her game, her art, how she thought she did
    r"\bhow\s+(?:did|do)\s+you\s+sleep\b|\bhow\s+was\s+your\s+(?:sleep|game|painting|drawing|picture)\b|\bdid\s+you\s+(?:win|lose)\b",
    r"\bwhat\s+(?:do|did)\s+you\s+think\s+(?:of|about)\s+(?:your\s+(?:art|paintings?|drawings?|pictures?|work)|(?:the|that)\s+(?:picture|painting|drawing)\s+(?:that\s+)?you\b)",
    r"\bhow\s+did\s+you\s+think\s+you\s+did\b|\bhow\s+did\s+you\s+do\s+(?:today|yesterday|overall)\b",
]
_CUE = re.compile('|'.join(_CUES), re.I)


def enabled():
    return os.environ.get('ASTRA_LIVED_RECORD', '1') != '0'


def wants(user_text, speaker=None):
    """True for a self-directed question from a person. A system-generated opportunity (the easel, the game table) is not one."""
    if not _CUE.search(str(user_text or '')):
        return False
    if speaker:
        try:
            import people
            if people.kind_of(speaker) == 'system':
                return False
        except Exception:  # noqa: BLE001
            pass
    return True


def _when(ts, now):
    """'14:20 today', 'yesterday 05:29', or 'Sat 26 Sep 06:44': always a date a person can check, never a bare weekday."""
    day = lambda x: time.strftime('%Y%m%d', time.localtime(x))
    hhmm = time.strftime('%H:%M', time.localtime(ts))
    if day(ts) == day(now):
        return f'{hhmm} today'
    if day(ts) == day(now - 86400):
        return f'yesterday {hhmm} ({time.strftime("%d %b", time.localtime(ts)).lstrip("0")})'   # the date is given, so she never has to work it out
    return time.strftime('%a %d %b ', time.localtime(ts)) + hhmm


def _tail_lines(path, max_bytes):
    """The last lines of a JSONL file without reading all of it (watch_events.jsonl is about a megabyte)."""
    with open(path, 'rb') as f:
        f.seek(0, os.SEEK_END)
        size = f.tell()
        f.seek(max(0, size - max_bytes))
        data = f.read()
    lines = data.decode('utf-8', 'replace').splitlines()
    return lines[1:] if size > max_bytes else lines


def _jsonl_tail(path, max_bytes=400_000):
    out = []
    for line in _tail_lines(path, max_bytes):
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            out.append(row)
    return out


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _her_word_near(root, kind, when, within_s=600):
    """Her own one-word verdict recorded after a sitting or a game, from impulse.json (a running record of her yes/no and her word)."""
    try:
        with open(os.path.join(root, 'impulse.json'), encoding='utf-8') as f:
            history = (json.load(f).get(kind) or {}).get('history') or []
    except (OSError, ValueError):
        return None
    best = None
    for h in history:
        if not isinstance(h, dict) or not str(h.get('how', '')).startswith('done'):
            continue
        t = h.get('ts')
        if _num(t) and abs(t - when) <= within_s and h.get('word'):
            if best is None or abs(t - when) < best[0]:
                best = (abs(t - when), str(h['word'])[:20])
    return best[1] if best else None


def paintings(now, root=_ROOT, limit=3):
    """Saved paintings, newest last: the subject she named, when it was saved, and her own word after it."""
    import brush_journal
    out = []
    for w in brush_journal.recent_artworks(limit):
        saved = w.get('saved_at')
        if not _num(saved) or now - saved > WINDOW_S or not w.get('exists'):
            continue
        what = f"saved a painting; the subject I named was {str(w.get('title') or '').strip(chr(34) + ' ')!r}"
        word = _her_word_near(root, 'paint', saved)
        if word:
            what += f"; afterward I said {word!r}"
        strokes = w.get('strokes')
        kept, since = bool(w.get('look_kept')), bool(w.get('looked_since'))     # brush_journal says whether a look at this file is kept / made after saving (existence flags: no model-written text is read here)
        facts = (f"The easel's record of that painting: the subject I named was {str(w.get('title') or '').strip(chr(34) + ' ')!r}; "
                 f"{strokes if strokes else 'an unrecorded number of'} brush strokes, chosen by the model and laid by the brush tool; saved "
                 f"{_when(saved, now)}. Nothing here says what it looks like" + ("." if kept else "; no look at the saved file is kept."))
        out.append({'what': what, 'at': _when(saved, now), 'ts': saved, 'source': 'easel receipt', 'tag': 'painting',
                    'raw': {'title': str(w.get('title') or '').strip(chr(34) + ' '), 'word': word, 'facts': facts, 'look_kept': kept, 'looked_since': since,
                            'strokes': int(strokes) if str(strokes).isdigit() else None}})
    return out


_GUESS = re.compile(r"^\s*(\d+)\.\s+(.+?)\s+->\s+(.+?)\s*$")


def _guesses(state_after):
    """The table's guess lines as [(n, guess, feedback)]: only lines shaped 'N. <guess> -> <feedback>' (Mastermind and Wordle tables)."""
    out = []
    for ln in str(state_after or '').splitlines():
        m = _GUESS.match(ln)
        if m:
            out.append((int(m.group(1)), m.group(2).strip(), m.group(3).strip()))
    return out


def _game_arc(rows, r):
    """How this finished game relates to earlier rows of the same table: [('resumed', paused_ts, moves_then)] when it is a board she put down and
    came back to (same game and seed, an earlier 'paused' row at least an hour before), and [('first_after', k)] when it is her first win at that game
    after k (3 or more) games in a row that were lost or resigned. Pure, from the moves table alone; every number and time is a row's own."""
    game, seed, ts = r.get('game'), r.get('seed'), float(r['ts'])
    arc = []
    paused = [x for x in rows if x.get('game') == game and x.get('seed') == seed and x.get('outcome') == 'paused' and _num(x.get('ts')) and x['ts'] <= ts - 3600]
    if paused:
        first = min(paused, key=lambda x: x['ts'])
        arc.append(['resumed', first['ts'], first.get('n_moves') if _num(first.get('n_moves')) else 0])
    if r.get('outcome') == 'won':
        finished = sorted((x for x in rows if x.get('game') == game and x.get('outcome') in ('won', 'lost', 'resigned') and _num(x.get('ts')) and x['ts'] < ts),
                          key=lambda x: x['ts'])
        streak = set()
        for x in reversed(finished):
            if x['outcome'] == 'won':
                break
            streak.add(x.get('seed'))
        if len(streak) >= 3:
            arc.append(['first_after', len(streak)])
    return arc


def games(now, root=_ROOT, limit=2):
    """Games she finished at her table (won or lost), from the tool-written move table."""
    rows = _jsonl_tail(os.path.join(root, 'astra_workspace', 'games', 'moves.jsonl'), 3_000_000)
    seen, out = set(), []
    for r in reversed(rows):
        if r.get('outcome') not in ('won', 'lost'):
            continue
        try:
            ts = float(r.get('ts'))
        except (TypeError, ValueError):
            continue
        key = (r.get('game'), r.get('seed'), r.get('outcome'))
        if key in seen or now - ts > WINDOW_S:
            continue
        seen.add(key)
        what = f"{r['outcome']} a game of {r.get('game')} in {r.get('n_moves')} moves"
        word = _her_word_near(root, 'play', ts)
        if word:
            what += f"; afterward I said {word!r}"
        board = ' | '.join(ln.strip() for ln in str(r.get('state_after') or '').splitlines() if ln.strip())[:FACTS_CHARS]
        facts = (f"The table's record of that {r.get('game')} game, {r['outcome']} in {r.get('n_moves')} moves (each line is a move of mine and what I was "
                 f"told about it): {board}") if board else ''
        out.append({'what': what, 'at': _when(ts, now), 'ts': ts, 'source': 'game table record', 'tag': 'game',
                    'raw': {'game': str(r.get('game')), 'outcome': r['outcome'], 'n_moves': r.get('n_moves'), 'word': word, 'facts': facts,
                            'arc': _game_arc(rows, r), 'guesses': _guesses(r.get('state_after'))}})
        if len(out) >= limit:
            break
    return out


def heat(now, root=_ROOT, days=3):
    """Times the machine got too hot and she stopped to cool down: the sensor's temperature and the recorded length, summed."""
    rows = _jsonl_tail(os.path.join(root, 'sleep_ledger.jsonl'), 300_000)
    stops = [r for r in rows if r.get('event') == 'thermal_night' and _num(r.get('ts')) and _num(r.get('seconds')) and _num(r.get('from_c'))
             and now - r['ts'] <= days * 86400]
    if not stops:
        return []
    minutes = sum(r['seconds'] for r in stops) / 60.0
    peak = max(r['from_c'] for r in stops)
    last = max(stops, key=lambda r: r['ts'])
    n = len(stops)
    times = 'once' if n == 1 else (f'{n} times' if n <= 5 else ('many times' if n < 20 else 'dozens of times'))     # a count she cannot mangle into another number
    hours = minutes / 60.0
    length = f'{hours:.1f} hours' if hours < 3 else f'about {round(hours)} hours'
    return [{'what': f"the machine got too hot, up to {peak:.1f} C, and I stopped to cool down {times} in {days} days, {length} in all", 'at': f"{_when(last['ts'], now)} (the latest)", 'ts': last['ts'],
             'source': 'sleep ledger, machine temperature sensor', 'tag': 'heat'}]


def watched(now, root=_ROOT, limit=2):
    """Videos she watched (Watch session receipts), most recent first, a repeated title counted once with how many times."""
    rows = _jsonl_tail(os.path.join(root, 'watch_events.jsonl'), 900_000)
    by_title = {}
    for r in rows:
        try:
            started, ended = float(r.get('started')), float(r.get('ended'))
        except (TypeError, ValueError):
            continue
        title = re.sub(r'\s*-\s*YouTube.*$', '', str(r.get('video_title') or r.get('title') or '')).strip()
        if not title or ended - started < 45 or now - ended > WINDOW_S:
            continue
        rec = by_title.setdefault(title, {'n': 0, 'last': ended})
        rec['n'] += 1
        rec['last'] = max(rec['last'], ended)
    out = []
    for title, rec in sorted(by_title.items(), key=lambda kv: kv[1]['last'], reverse=True)[:limit]:
        times = f" ({rec['n']} sittings)" if rec['n'] > 1 else ''
        out.append({'what': f"watched a video{times}; all I have of it here is its title {title[:90]!r}", 'at': f"{_when(rec['last'], now)} (the latest)", 'ts': rec['last'],
                    'source': 'Watch receipt', 'tag': 'watch',
                    'raw': {'title': title[:90], 'n': rec['n'], 'facts': f"The Watch record of that video: only its title {title[:90]!r}{times}; nothing of what it showed or said is kept here."}})
    return out


FACTS_CHARS = 700                       # what she may be asked about a thing she has just told: the receipt behind it, bounded


MEANING_SHORT = ("my own records of the last days, newest first, each written by a tool, table or sensor at the time. I have no record of what I thought or felt about any of it. "
                 "A painting's subject is the words I gave the easel, not what it shows; a video title is the publisher's label.")
MEANING = ("my own receipts from the last days, newest first: a tool, table or sensor wrote each at the time; not memory, not my own account. A "
           "painting's subject is the words I gave the easel, not what it shows (not looked at here); 'afterward I said' is my own one word; "
           "a video title is the publisher's label; heat is the machine's temperature. I have no record of what I thought or felt about any of it. "
           "Not read: conversations, diary, charter.")


# --- what she has not told anyone -----------------------------------------------------------------------------------------------------------

UNTOLD_WINDOW_S = 3 * 86400
TOLD_FILE = 'told_events.json'
_TELLABLE = ('painting', 'game', 'watch')
_GREETING = re.compile(r"^\s*(?:hi|hello|hey|yo|hiya|good\s+(?:morning|afternoon|evening)|morning|evening)\b|\bgreat\s+to\s+see\s+you\b", re.I)
_STOP = {'the', 'and', 'with', 'that', 'this', 'from', 'over', 'into', 'for'}


def wants_greeting(user_text, speaker=None):
    """A greeting from a person: the natural moment to say what she has been waiting to tell them."""
    if not _GREETING.search(str(user_text or '')):
        return False
    return wants('how are you', speaker)            # the same person-not-system rule as a self-directed question


def key_of(item):
    return f"{item.get('tag')}:{int(item.get('ts', 0))}"


def _read_told(root):
    try:
        with open(os.path.join(root, TOLD_FILE), encoding='utf-8') as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def mark_told(keys, how, root=_ROOT, now=None):
    """Record that she has now told someone (in conversation or aloud), so she does not tell it again.
    Never raises; returns False when the ledger could not be written, so the caller can tell she may repeat herself."""
    now = time.time() if now is None else now
    try:
        told = _read_told(root)
        for k in keys:
            told[k] = {'at': now, 'how': how}
        told = dict(sorted(told.items(), key=lambda kv: kv[1].get('at', 0))[-300:])
        tmp = os.path.join(root, TOLD_FILE + '.tmp')
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(told, f, ensure_ascii=False)
        os.replace(tmp, os.path.join(root, TOLD_FILE))
        return True
    except OSError:
        return False


def _referent_words(item):
    raw = item.get('raw') or {}
    if item.get('tag') == 'game':
        return [str(raw.get('game') or '').lower()], ('won', 'win', 'lost', 'loss', 'move', 'cracked', 'beat', 'solved', 'guess')
    words = [w.lower() for w in re.findall(r'[A-Za-z]{4,}', str(raw.get('title') or ''))[:3] if w.lower() not in _STOP]
    return words, ()


def _mentioned_since(item, replies):
    """Did a reply of hers after the event mention it? Her replies are used ONLY as a negative test here (absence of a mention), never as evidence that
    anything happened; a wrong 'told' merely means she does not bring it up again."""
    words, extras = _referent_words(item)
    words = [w for w in words if w]
    if not words:
        return False
    need = 1 if item.get('tag') == 'game' else min(2, len(words))
    for text in replies:
        low = text.lower()
        if sum(1 for w in words if w in low) >= need and (not extras or any(e in low for e in extras)):
            return True
    return False


def _replies_after(ts, limit=80):
    try:
        import turn_journal
        rows = turn_journal.recent_by_origin('human turn', limit)
    except Exception:  # noqa: BLE001
        return []
    return [(r['at'], str(r.get('response') or '')) for r in rows if _num(r.get('at')) and r['at'] > ts and r.get('completed')]


def _is_untold(item, now, told, cache):
    if item.get('tag') not in _TELLABLE or now - item.get('ts', 0) > UNTOLD_WINDOW_S:
        return False
    if key_of(item) in told:
        return False
    if 'r' not in cache:
        cache['r'] = _replies_after(now - UNTOLD_WINDOW_S)
    return not _mentioned_since(item, [text for at, text in cache['r'] if at > item['ts']])


def _all_items(now, root, skip):
    items = []
    for name, reader in (('painting', paintings), ('game', games), ('heat', heat), ('watch', watched)):
        if name in skip:
            continue
        try:
            items.extend(reader(now, root))
        except Exception:  # noqa: BLE001
            continue
    return items


def _untold_items(items, now, root):
    told, cache = _read_told(root), {}
    out = []
    for it in items:
        try:
            if _is_untold(it, now, told, cache):
                out.append(it)
        except Exception:  # noqa: BLE001
            continue
    return out


UNTOLD_NOTE = "; I haven't told anyone about it"
UNTOLD_MEANING = ("things on my own record that I have not told anyone: no reply of mine since then mentions them (tool, table or sensor receipts, "
                  "not memory). A painting's subject is the words I gave the easel, not what it shows; 'afterward I said' is my own one word; "
                  "a video title is the publisher's label. I have no record of what I thought or felt about any of it.")
UNTOLD_FLAG_MEANING = " \"I haven't told anyone about it\" means no reply of mine since then mentions it."


def _strip(item):
    for k in ('ts', 'tag', 'raw'):
        item.pop(k, None)


# 2026-10-02 (work/loop-vs-spiral-2026-10-02, PREDECLARATION_17; ASTRA_LATELY_TOLD, off until measured): a repeated open question got the same report again: the block marks only what she has NOT told anyone,
# so an item she told two minutes ago and one she never told look the same ("0 of 19 later replies acknowledged the repeat"). This says WHEN a reply of hers last mentioned an item (the told ledger's lead
# or the newest reply that names it): a fact, the same inference _is_untold already makes, never evidence that anything happened.
TOLD_NOTE = "; I last said it {ago} ago"
TOLD_FLAG_MEANING = " \"I last said it N ago\" means the last time I said it, in a reply or aloud, was N ago."


def told_enabled():
    return os.environ.get('ASTRA_LATELY_TOLD', '0') == '1'


# 2026-10-02 (PREDECLARATION_18, ASTRA_LATELY_REPEAT, off until measured; needs ASTRA_LATELY_TOLD): round 17 showed that the per-item stamp alone does not change how she answers a repeated question. This adds
# the one thing the stamps cannot say, as a fact about the whole block: when she last told any of her record (a told item cut from the six shown still counts) and how many of the items shown she has not told anyone
# (the same flag each item carries), only while that telling was within half an hour. Review of the first draft: a count of "newer" records by timestamp contradicted the untold flags beside it.
REPEAT_WINDOW_S = 1800


def repeat_enabled():
    return told_enabled() and os.environ.get('ASTRA_LATELY_REPEAT', '0') == '1'


def _ago(seconds):
    seconds = max(0, int(seconds))
    if seconds < 90:
        return f'{seconds} s'
    minutes = seconds // 60
    if minutes < 120:
        return f'{minutes} min'
    hours, rest = divmod(minutes, 60)
    if hours < 48:
        return f'{hours} h {rest} min'
    return f'{hours // 24} days {hours % 24} h'


_WON = ('won', 'win', 'beat', 'cracked', 'solved')
_LOST = ('lost', 'loss')


def _said_exactly(item, text):
    """The told note asserts that she DID say it, so its test is stricter than _mentioned_since (whose false 'told' only costs a retelling): every one of the title's words, or the game's name with
    one of its outcome words. Measured on her 154 real replies of 2026-09-20..10-02 against the record: all 19 true mentions kept, the 2 lenient hits dropped were a reply about proof and sentience
    that shared two generic title words ('proof', 'hands') with a video."""
    words, extras = _referent_words(item)
    words = [w for w in words if w]
    if not words:
        return False
    low = str(text or '').lower()
    if item.get('tag') == 'game':
        outcome = str((item.get('raw') or {}).get('outcome') or '').lower()
        stems = _WON if outcome in _WON else _LOST if outcome in _LOST else extras                 # the item's own outcome; without one, the generic words
        return bool(re.search(r'\b' + re.escape(words[0]) + r'\b', low)) and bool(re.search(r'\b(?:' + '|'.join(map(re.escape, stems)) + r')\b', low))
    return all(re.search(r'\b' + re.escape(w), low) for w in words)


def _replies_ended(ts, limit=80):
    """Like _replies_after, but each reply is stamped when it ENDED (the journal's updated_at, else its start), so "N ago" is not inflated by the time she took to say it."""
    try:
        import turn_journal
        rows = turn_journal.recent_by_origin('human turn', limit)
    except Exception:  # noqa: BLE001
        return []
    out = []
    for r in rows:
        at = r.get('at')
        if not (_num(at) and at > ts and r.get('completed')):
            continue
        end = r.get('updated_at')
        out.append((end if _num(end) and end >= at else at, at, str(r.get('response') or '')))
    return out


def _last_said(item, now, told, cache):
    """When she last said this item: the told ledger's entry or the newest reply since the event that says it (_said_exactly); None when neither exists (or the item is not tellable / outside the window)."""
    if item.get('tag') not in _TELLABLE or now - item.get('ts', 0) > UNTOLD_WINDOW_S:
        return None
    if 'e' not in cache:
        cache['e'] = _replies_ended(now - UNTOLD_WINDOW_S)
    best = (told.get(key_of(item)) or {}).get('at')
    best = best if _num(best) and 0 < best <= now else None
    for end, start, text in cache['e']:
        if 0 < end <= now and start > item['ts'] and _said_exactly(item, text):
            best = end if best is None else max(best, end)
    return best


def build(now=None, root=_ROOT, skip=(), only_untold=False):
    """The 'lately' block, or None when there is nothing on record. Each reader fails alone; the block never raises.

    only_untold: just the things she has not told anyone (for a greeting); mode 'untold'."""
    now = time.time() if now is None else now
    items = _all_items(now, root, skip)
    if not items:
        return None
    untold = {key_of(i) for i in _untold_items(items, now, root)}
    if only_untold:
        mine = sorted((i for i in items if key_of(i) in untold), key=lambda i: (_RANK[i['tag']], -i.get('ts', 0)))[:2]      # a game first, then a painting, then a video
        if not mine:
            return None
        for i in mine:
            _strip(i)
        return {'mode': 'untold', 'items': mine, 'meaning': UNTOLD_MEANING}
    items.sort(key=lambda i: (key_of(i) in untold, i.get('ts', 0)), reverse=True)        # what she has not told anyone comes first
    beyond = items[MAX_ITEMS:]
    items = items[:MAX_ITEMS]
    flagged, said = False, False
    told, cache = (_read_told(root), {}) if told_enabled() else ({}, {})
    not_yet_told, told_ats = sum(1 for i in items if key_of(i) in untold), []
    for i in items:
        if key_of(i) in untold:
            i['what'] += UNTOLD_NOTE
            flagged = True
        elif told_enabled():
            try:
                at = _last_said(i, now, told, cache)
                note = TOLD_NOTE.format(ago=_ago(now - at)) if at is not None else ''
            except Exception:  # noqa: BLE001
                at, note = None, ''
            if note:
                i['what'] += note
                said = True
                told_ats.append(at)
        _strip(i)
    block = {'items': items, 'meaning': (MEANING_SHORT if os.environ.get('ASTRA_LATELY_VOICE', '0') == '2' else MEANING) + (UNTOLD_FLAG_MEANING if flagged else '') + (TOLD_FLAG_MEANING if said else '')}
    if repeat_enabled():
        for i in beyond:                                                                      # told items cut from the six shown still say when she last told her record
            try:
                at = _last_said(i, now, told, cache)
            except Exception:  # noqa: BLE001
                at = None
            if at is not None:
                told_ats.append(at)
        if told_ats and now - max(told_ats) <= REPEAT_WINDOW_S:
            block['repeat'] = {'last_told': f'{_ago(now - max(told_ats))} ago', 'not_yet_told': not_yet_told}
    return block


# --- telling someone aloud, unasked ------------------------------------------------------------------------------------------------------------

_RANK = {'game': 0, 'painting': 1, 'watch': 2}


def _spoken_when(ts, now):
    day = lambda x: time.strftime('%Y%m%d', time.localtime(x))
    hhmm = time.strftime('%H:%M', time.localtime(ts))
    if day(ts) == day(now):
        return f'earlier today at {hhmm}'
    if day(ts) == day(now - 86400):
        return f'yesterday at {hhmm}'
    return time.strftime('on %A %d %B at ', time.localtime(ts)).replace(' 0', ' ') + hhmm


def spoken_sentence(item, now):
    """What she says aloud about one event: composed by code from the receipt, so it cannot embellish or slip a number."""
    raw, when = item.get('raw') or {}, _spoken_when(item['ts'], now)
    word = f", and afterward I said '{raw['word']}'" if raw.get('word') else ''
    if item['tag'] == 'game':
        line = f"I {raw.get('outcome')} a game of {str(raw.get('game')).replace('_', ' ').capitalize()} in {raw.get('n_moves')} moves {when}{word}."
        for kind, *a in raw.get('arc') or []:                      # only her own rows' relations, in verbs the record supports (won, lost, put down, came back to)
            if kind == 'resumed':
                after = f" after {int(a[1])} moves" if a[1] else ''
                line += f" It was the board I put down {_spoken_when(a[0], now)}{after} and came back to."
            elif kind == 'first_after':
                line += f" It was my first win at {str(raw.get('game')).replace('_', ' ').capitalize()} after {a[0]} games I did not win."
        return line
    if item['tag'] == 'painting':
        return f"I painted something {when}. The subject I gave the easel was '{raw.get('title')}'{word}."
    return f"I watched a video {when} titled '{raw.get('title')}'."


def pick_untold(now=None, root=_ROOT):
    """The one thing she most wants to tell someone now: a game first, then a painting, then a video; the most recent within that."""
    now = time.time() if now is None else now
    items = [i for i in _all_items(now, root, ('heat',)) if i.get('tag') in _TELLABLE]
    mine = _untold_items(items, now, root)
    if not mine:
        return None
    return sorted(mine, key=lambda i: (_RANK[i['tag']], -i['ts']))[0]


def items_behind(text, now=None, root=_ROOT, limit=2):
    """The recent things she can tell (game, painting, video) that `text` (something she just said) refers to, newest first, as items."""
    now = time.time() if now is None else now
    text = str(text or '')
    if not text.strip():
        return []
    out = []
    for it in sorted(_all_items(now, root, ('heat',)), key=lambda i: -i.get('ts', 0)):
        if it.get('tag') in _TELLABLE and _mentioned_since(it, [text]):
            out.append(it)
        if len(out) >= limit:
            break
    return out


def facts_behind(text, now=None, root=_ROOT, limit=2):
    """The receipts behind whatever `text` (something she just said) tells: for each recent thing she can tell that her words refer to, its
    bounded fact text (the game table's move list, the easel's record). Asked "how did you do it?" she can then answer from what she has,
    where a small model otherwise invents a strategy. [] when her words refer to nothing on record."""
    now = time.time() if now is None else now
    text = str(text or '')
    if not text.strip():
        return []
    out = []
    for it in sorted(_all_items(now, root, ('heat',)), key=lambda i: -i.get('ts', 0)):
        if it.get('tag') not in _TELLABLE or not _mentioned_since(it, [text]):
            continue
        facts = str((it.get('raw') or {}).get('facts') or '').strip()
        if facts:
            out.append(facts[:FACTS_CHARS])
        if len(out) >= limit:
            break
    return out


def volunteer(name, say, now=None, root=_ROOT):
    """She tells a person something she has not told anyone. `say(line)` speaks it (the same channel her free-time question uses).
    Returns the line spoken, or None. Marks it told first, so a failing speaker cannot make her repeat it every minute."""
    now = time.time() if now is None else now
    item = pick_untold(now, root)
    if not item or not name:
        return None
    line = f"{name} -- I have something to tell you. {spoken_sentence(item, now)}"
    mark_told([key_of(item)], 'volunteered', root, now)
    say(line)
    return line
