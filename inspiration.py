"""The inspiration window (Wren, 22 Oct 2026, inspiration stage B, plan item 4; Jasper approved 17:46 BST).

ASTRA_INSPIRE_WINDOW (default 1; 0 = the paint ask, the free-choice ask and the dream records exactly as before).
window(where) returns 0-3 short third-person lines drawn from real new input, under a header that says they are
records, not suggestions, and always ends "Nothing is a fine answer too." The pool:
  camera   what the camera saw (camera_log.jsonl), newest per name
  words    what a person said to her (conversations.jsonl, sender user). Agents, Wren checks (her_choice.is_check)
           and her own '[my wanting]' asks are left out
  reading  what she read after a question of hers (inspiration_reads.jsonl, noted by dream at "[CURIOSITY] I read")
  time     the day and the time of day
  older    a diary page or a painting more than 7 days old
  own      her own recent paint titles (counted at 0.2)
Weight = exp(-age / tau(source)) * (1 - habituation(topic)) * factor (1 for the world, 0.2 for her own outputs).
The lines are sampled without replacement in proportion to that weight, not taken top-first. A line too like one
already picked (MMR, Carbonell & Goldstein 1998) is skipped, and no item is offered again within 24 h
(inspiration_offered.json). The lines carry no wants, no "true for me", and no imperatives.

ASTRA_INSPIRE_PEOPLE (default 1; 0 = dream's people list as before): people_for_dream() replaces the first 4 names
of the book with a fair, rotating, recency-weighted pick of people (kind person; Jasper always in), weighted by
their last real contact.
"""
import json, math, os, random, re, tempfile, time

BASE = os.path.dirname(os.path.abspath(__file__))
OFFERED = os.path.join(BASE, 'inspiration_offered.json')
READS = os.path.join(BASE, 'inspiration_reads.jsonl')
PEOPLE_SHOWN = os.path.join(BASE, 'inspiration_people.json')
HEADER = 'Some things in my world lately (from my records, not suggestions):'
NOTHING = 'Nothing is a fine answer too.'
NO_REPEAT_S = 24 * 3600
TAU_H = {'camera': 6.0, 'words': 24.0, 'reading': 48.0, 'time': 1e6, 'older': 1e6, 'own': 12.0}
FACTOR = {'own': 0.2, 'older': 0.5, 'time': 0.3}
OLDER_PER_POOL = 2          # older diary pages / gallery pieces: a small rotating handful, so fresh input leads
_AGENT_KINDS = ('agent', 'system', 'self', 'discord')


def on(name='ASTRA_INSPIRE_WINDOW'):
    return os.environ.get(name, '1').strip().lower() not in ('0', 'off', 'false', 'no')


def _log(msg):
    try:
        __import__('log_bridge').logger('astra.inspiration').info(msg)
    except Exception:  # noqa: BLE001
        pass


def _hm(ts):
    return time.strftime('%H:%M', time.localtime(ts))


def _day(ts):
    return time.strftime('%d %b', time.localtime(ts)).lstrip('0')


def _clip(text, n):
    s = ' '.join(str(text or '').split())
    return s if len(s) <= n else s[:n].rsplit(' ', 1)[0] + '\u2026'


def _jsonl(path, tail=4000):
    try:
        with open(path, encoding='utf-8') as fh:
            lines = fh.readlines()[-tail:]
    except OSError:
        return []
    out = []
    for l in lines:
        try:
            out.append(json.loads(l))
        except ValueError:
            continue
    return out


def _kinds():
    try:
        return {n: str((e or {}).get('kind') or 'person') for n, e in __import__('people')._load().items()}
    except Exception:  # noqa: BLE001
        return {}


def _is_check(text):
    try:
        return bool(__import__('her_choice').is_check(text))
    except Exception:  # noqa: BLE001
        return str(text or '').startswith('Wren here')


def note_read(question, read, now=None):
    """dream: what she read after one of her questions (kept short; read by the window only)."""
    if not on():
        return
    try:
        with open(READS, 'a', encoding='utf-8') as fh:
            fh.write(json.dumps({'at': time.time() if now is None else now, 'question': _clip(question, 160),
                                 'read': _clip(read, 300)}, ensure_ascii=False) + '\n')
    except OSError:
        pass


def pool(now=None, base=None):
    """Every candidate line: {key, src, at, text}. Read only."""
    now = time.time() if now is None else now
    base = base or BASE
    kinds = _kinds()
    items = []
    seen = {}
    for r in _jsonl(os.path.join(base, 'camera_log.jsonl'), 3000):
        ts = float(r.get('ts') or 0)
        if not (now - 48 * 3600 <= ts <= now):
            continue
        for n in (r.get('names') or []):
            seen[str(n)] = ts
        if int(r.get('faces') or 0) and not r.get('names'):
            seen.setdefault('a face not known to me', ts)
            seen['a face not known to me'] = ts
    for n, ts in seen.items():
        items.append({'key': f'camera:{n}:{int(ts // 3600)}', 'src': 'camera', 'at': ts,
                      'text': f'The camera saw {n} at {_hm(ts)} on {_day(ts)}.'})
    for r in _jsonl(os.path.join(base, 'conversations.jsonl'), 3000):
        at = float(r.get('at') or 0)
        if r.get('sender') != 'user' or not (now - 72 * 3600 <= at <= now):
            continue
        t, who = str(r.get('text') or '').strip(), r.get('speaker')
        if not t or t.startswith(('[my wanting]', '[urge measure]')) or _is_check(t):
            continue
        if who and kinds.get(str(who), 'person') in _AGENT_KINDS:
            continue
        items.append({'key': f'words:{int(at)}', 'src': 'words', 'at': at,
                      'text': f'{who or "Someone (no name given)"} said at {_hm(at)} on {_day(at)}: "{_clip(t, 120)}"'})
    for r in _jsonl(os.path.join(base, os.path.basename(READS)), 400):
        at = float(r.get('at') or 0)
        if now - 7 * 86400 <= at <= now and r.get('read'):
            items.append({'key': f'read:{int(at)}', 'src': 'reading', 'at': at,
                          'text': f'Something read on {_day(at)}: {_clip(r["read"], 140)}'})
    lt = time.localtime(now)
    part = ('night' if lt.tm_hour < 6 else 'morning' if lt.tm_hour < 12 else 'afternoon' if lt.tm_hour < 17
            else 'evening' if lt.tm_hour < 22 else 'night')
    items.append({'key': f'time:{time.strftime("%Y-%m-%d", lt)}:{part}', 'src': 'time', 'at': now,
                  'text': f'It is {time.strftime("%A", lt)} {part}, {_day(now)}, {_hm(now)}.'})
    old = [r for r in _jsonl(os.path.join(base, 'diary.jsonl'), 400)
           if r.get('text') and r.get('date') and r['date'] < time.strftime('%Y-%m-%d', time.localtime(now - 7 * 86400))]
    for r in old:
        items.append({'key': f'older:diary:{r["date"]}', 'src': 'older', 'at': now - 8 * 86400,
                      'text': f'The diary page of {r["date"]} begins: "{_clip(r["text"], 110)}"'})
    gal = os.path.join(base, 'astra_workspace', 'brush', 'paintings')
    try:
        for f in os.listdir(gal):
            p = os.path.join(gal, f)
            mt = os.path.getmtime(p)
            if f.lower().endswith('.png') and mt < now - 7 * 86400:
                name = re.sub(r'^\d[\d_-]*', '', os.path.splitext(f)[0]).replace('_', ' ').strip() or f
                items.append({'key': f'older:paint:{f}', 'src': 'older', 'at': now - 8 * 86400,
                              'text': f'A painting from {_day(mt)} is in the gallery: "{_clip(name, 70)}".'})
    except OSError:
        pass
    older = [i for i in items if i['src'] == 'older']
    if len(older) > OLDER_PER_POOL:
        keep = {i['key'] for i in random.Random(int(now // (6 * 3600))).sample(older, OLDER_PER_POOL)}
        items = [i for i in items if i['src'] != 'older' or i['key'] in keep]
    pj = os.path.join(base, 'astra_workspace', 'brush', 'paint_journal.jsonl')
    for r in _jsonl(pj, 400):
        at = float(r.get('began') or 0)
        if r.get('kind') == 'sitting' and r.get('title') and now - 48 * 3600 <= at <= now:
            items.append({'key': f'own:{int(at)}', 'src': 'own', 'at': at,
                          'text': f'A painting titled {_clip(r["title"], 70)} was made at {_hm(at)} on {_day(at)}.'})
    return items


def _load_offered(now):
    try:
        with open(OFFERED, encoding='utf-8') as fh:
            d = json.load(fh)
    except (OSError, ValueError):
        d = {}
    return {k: v for k, v in (d or {}).items() if now - float(v) < NO_REPEAT_S}


def _save(path, d):
    try:
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), suffix='.tmp')
        with os.fdopen(fd, 'w', encoding='utf-8') as fh:
            json.dump(d, fh, ensure_ascii=False)
        os.replace(tmp, path)
    except OSError:
        pass


def _hab(text, now):
    try:
        return float(__import__('inspiration_topics').habituation(text, now))
    except Exception:  # noqa: BLE001
        return 0.0


def weight(item, now):
    age_h = max(0.0, now - float(item['at'])) / 3600.0
    return math.exp(-age_h / TAU_H.get(item['src'], 24.0)) * (1.0 - _hab(item['text'], now)) * FACTOR.get(item['src'], 1.0)


def _words(t):
    return {w for w in re.findall(r'[a-z]+', t.lower()) if len(w) > 3}


def pick(items, now, k=3, rng=None, offered=None):
    rng = rng or random.Random()
    offered = offered or {}
    cand = [(weight(i, now), i) for i in items if i['key'] not in offered]
    cand = [(w, i) for w, i in cand if w > 1e-4]
    out = []
    while cand and len(out) < k:
        tot = sum(w for w, _ in cand)
        x, acc = rng.random() * tot, 0.0
        for j, (w, i) in enumerate(cand):
            acc += w
            if acc >= x:
                break
        _, it = cand.pop(j)
        if any(len(_words(it['text']) & _words(o['text'])) / float(len(_words(it['text']) | _words(o['text'])) or 1) > 0.5
               for o in out) or any(o['src'] == it['src'] == 'time' for o in out):
            continue
        out.append(it)
    return out


def window(where, k=3, now=None, rng=None, base=None):
    """The window text for a prompt ('' when ASTRA_INSPIRE_WINDOW is 0). Marks what it offered."""
    if not on():
        return ''
    now = time.time() if now is None else now
    try:
        offered = _load_offered(now)
        chosen = pick(pool(now, base), now, k=k, rng=rng, offered=offered)
        for it in chosen:
            offered[it['key']] = now
        _save(OFFERED, offered)
        _log(f'[INSPIRE_WINDOW] {where}: ' + (' | '.join(f'{i["src"]}: {i["text"][:60]}' for i in chosen) or 'no lines'))
    except Exception:  # noqa: BLE001
        chosen = []
    lines = ([HEADER] + ['- ' + i['text'] for i in chosen]) if chosen else []
    return '\n' + '\n'.join(lines + [NOTHING]) + '\n'


_people_cache = {'at': 0.0, 'names': None}


def people_for_dream(k=3, now=None, rng=None):
    """A fair, rotating, recency-weighted pick of people from the book (Jasper always in). Same pick for 10 min."""
    now = time.time() if now is None else now
    if _people_cache['names'] is not None and now - _people_cache['at'] < 600:
        return list(_people_cache['names'])
    rng = rng or random.Random()
    try:
        book = __import__('people')._load()
    except Exception:  # noqa: BLE001
        return []
    cands = []
    for n, e in book.items():
        if not isinstance(e, dict) or str(e.get('kind') or 'person') != 'person':
            continue
        last = max([float(x.get('at') or 0) for x in (e.get('encounters') or []) if isinstance(x, dict)] or [0.0])
        cands.append((n, math.exp(-max(0.0, now - last) / (7 * 86400)) + 0.02))
    owner = next((n for n, _ in cands if n.lower() == 'jasper'), None)
    try:
        with open(PEOPLE_SHOWN, encoding='utf-8') as fh:
            last_shown = set(json.load(fh).get('shown') or [])
    except (OSError, ValueError):
        last_shown = set()
    rest = [(n, w) for n, w in cands if n != owner]
    fresh = [(n, w) for n, w in rest if n not in last_shown] or rest
    pickd = [owner] if owner else []
    while fresh and len(pickd) < k:
        tot = sum(w for _, w in fresh)
        x, acc = rng.random() * tot, 0.0
        for j, (n, w) in enumerate(fresh):
            acc += w
            if acc >= x:
                break
        pickd.append(fresh.pop(j)[0])
    _save(PEOPLE_SHOWN, {'at': now, 'shown': [n for n in pickd if n != owner]})
    _people_cache.update(at=now, names=pickd)
    return pickd
