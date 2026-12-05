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


# ------------------------------------------------------------------ B1: a varied pool that fades on repetition
OFFERED2 = os.path.join(BASE, 'inspiration_offered2.json')
FADE_HALF_H = 6.0          # each offer halves an item's weight; the offer's effect fades by half in 6 h
MIN_GAP_S = 90 * 60        # the same line is not shown in two windows less than 90 min apart
DEEP_PER_SLOT = 4          # older pages / pictures / notes: 4 rotating every 2 h (was 2 every 6 h)
TAU2_H = {'camera': 6.0, 'words': 48.0, 'reading': 96.0, 'time': 1e6, 'hers': 72.0, 'hers_deep': 1e6, 'hers_title': 24.0}
FACTOR2 = {'time': 0.3, 'hers': 0.6, 'hers_deep': 0.5, 'hers_title': 0.25}


def own_label():
    """Her own lines are labelled as hers. ASTRA_INSPIRE_OWN_LABEL: 'my' (default; Jasper's example 08:56 BST
    'from my diary, 22 Oct') or 'her'."""
    v = os.environ.get('ASTRA_INSPIRE_OWN_LABEL', 'my').strip().lower()
    return 'her' if v == 'her' else 'my'


_CODE_BITS = re.compile(r'\s*(?:--new-canv\w*|--set-asid\w*|--draft\b|\bcarried over\b)\s*', re.I)   # flags / code suffixes, not her words


def _paint_title(f):
    return _CODE_BITS.sub(' ', re.sub(r'^\d[\d_-]*', '', os.path.splitext(f)[0]).replace('_', ' ')).strip()


def _fam(title):
    try:
        return __import__('solo_variety').family({'title': title})
    except Exception:  # noqa: BLE001
        return 'other: ' + ' '.join(str(title).lower().split()[:2])


def _one_per_family(items):
    """Her paintings and canvas titles: the newest one of each kind only, so one long run of similar canvases is one
    line in the pool, not twenty (it would otherwise hand the run straight back to her)."""
    best = {}
    rest = []
    for it in items:
        if it.get('fam') is None:
            rest.append(it)
            continue
        k = (it['key'].split(':')[0] + ('p' if ':paint:' in it['key'] else ''), it['fam'])
        if k not in best or it['at'] > best[k]['at']:
            best[k] = it
    return rest + list(best.values())


def _untitled(t):
    t = str(t or '').strip(' "*\'').lower()
    return not t or t.startswith('untitled') or t in ('test', 'canvas')


def pool2(now=None, base=None):
    """ASTRA_INSPIRE_POOL2 (B1, 23 Oct 2026; default 1; 0 = pool() and the 24 h no-repeat as before).

    The old pool ran dry at 01:36 on 23 Oct: everything in it had been offered once in 24 h, and from 01:36 to 07:00
    17 of 22 windows had no line at all. This pool is wider and every line is a record:
      the world (third person): camera 48 h, words said to her 7 d, what she read 14 d, the time;
      her own words (verbatim, labelled as hers -- she is allowed to tell herself): diary pages of any age, her
      notes (noted.jsonl), the titles of her paintings in the gallery, and the canvas titles she named (her_titles,
      paint journal).
    Nothing is made up here: no subject the code invented, no want, no imperative of the code's. An item offered
    recently weighs less (halved per offer, fading in 6 h) instead of vanishing for 24 h."""
    now = time.time() if now is None else now
    base = base or BASE
    my = own_label()
    items = [i for i in pool(now, base) if i['src'] in ('camera', 'time')]
    kinds = _kinds()
    for r in _jsonl(os.path.join(base, 'conversations.jsonl'), 4000):
        at = float(r.get('at') or 0)
        if r.get('sender') != 'user' or not (now - 7 * 86400 <= at <= now):
            continue
        t, who = str(r.get('text') or '').strip(), r.get('speaker')
        if not t or t.startswith(('[my wanting]', '[urge measure]', '[my easel]')) or _is_check(t):
            continue
        if who and kinds.get(str(who), 'person') in _AGENT_KINDS:
            continue
        items.append({'key': f'words:{int(at)}', 'src': 'words', 'at': at,
                      'text': f'{who or "Someone (no name given)"} said at {_hm(at)} on {_day(at)}: "{_clip(t, 120)}"'})
    for r in _jsonl(os.path.join(base, os.path.basename(READS)), 400):
        at = float(r.get('at') or 0)
        if now - 14 * 86400 <= at <= now and r.get('read'):
            items.append({'key': f'read:{int(at)}', 'src': 'reading', 'at': at,
                          'text': f'Something read on {_day(at)}: {_clip(r["read"], 140)}'})
    deep = []
    week = now - 7 * 86400
    today = time.strftime('%Y-%m-%d', time.localtime(now))
    for r in _jsonl(os.path.join(base, 'diary.jsonl'), 2000):
        d, txt = str(r.get('date') or ''), r.get('text')
        if not txt or not d or d >= today:
            continue
        try:
            at = float(r.get('at') or time.mktime(time.strptime(d, '%Y-%m-%d')) + 22 * 3600)
        except ValueError:
            continue
        pday = time.strftime('%d %b', time.strptime(d, '%Y-%m-%d')).lstrip('0')   # the page's own date
        it = {'key': f'older:diary:{d}', 'src': 'hers' if at >= week else 'hers_deep', 'at': at, 'own': True,
              'text': f'From {my} diary, {pday}: "{_clip(txt, 140)}"'}
        (items if at >= week else deep).append(it)
    for r in _jsonl(os.path.join(base, 'noted.jsonl'), 2000):
        at, fact = float(r.get('at') or 0), str(r.get('fact') or '').strip()
        if not fact or at > now:
            continue
        it = {'key': f'noted:{int(at)}', 'src': 'hers' if at >= week else 'hers_deep', 'at': at, 'own': True,
              'text': f'From {my} notes, {_day(at)}: "{_clip(re.sub(r"[*_`]+", "", fact), 120)}"'}
        (items if at >= week else deep).append(it)
    gal = os.path.join(base, 'astra_workspace', 'brush', 'paintings')
    try:
        for f in os.listdir(gal):
            if not f.lower().endswith('.png'):
                continue
            mt = os.path.getmtime(os.path.join(gal, f))
            name = _paint_title(f)
            if _untitled(name) or mt > now:
                continue
            it = {'key': f'older:paint:{f}', 'src': 'hers' if mt >= week else 'hers_deep', 'at': mt, 'own': True,
                  'fam': _fam(name), 'text': f'From {my} gallery, {_day(mt)}: "{_clip(name, 80)}"'}
            (items if mt >= week else deep).append(it)
    except OSError:
        pass
    items = _one_per_family(items)
    deep = _one_per_family(deep)
    if len(deep) > DEEP_PER_SLOT:
        deep = random.Random(int(now // (2 * 3600))).sample(deep, DEEP_PER_SLOT)
    items += deep
    titles = {}
    for r in _jsonl(os.path.join(base, 'her_titles.jsonl'), 2000):
        titles.setdefault(' '.join(str(r.get('title') or '').split()).lower(), (float(r.get('at') or 0), r.get('title')))
    for r in _jsonl(os.path.join(base, 'astra_workspace', 'brush', 'paint_journal.jsonl'), 600):
        for t, at in ([(r.get('title'), r.get('began')), (r.get('wish'), r.get('wish_at') or r.get('began'))] +
                      [(' '.join(str(x) for x in (c.get('args') or [])[2:] if not str(x).startswith('--')), c.get('at'))
                       for c in (r.get('calls') or []) if isinstance(c, dict) and c.get('command') == 'open'
                       and isinstance(c.get('args'), list)]):
            t = ' '.join(_CODE_BITS.sub(' ', re.sub(r'^\s*\d{2,4}\s+', '', str(t or ''))).strip(' "*\'').split())
            if t and not _untitled(t) and len(t) <= 160:
                k = t.lower()
                at = float(at or 0)
                if at > titles.get(k, (0,))[0]:
                    titles[k] = (at, t)
    for k, (at, t) in titles.items():
        if t and not _untitled(t) and now - 7 * 86400 <= at <= now:
            items.append({'key': 'title:' + k[:80], 'src': 'hers_title', 'at': at, 'own': True, 'fam': _fam(t),
                          'text': f'A canvas title from {my} easel, {_day(at)} {_hm(at)}: "{_clip(t, 90)}"'})
    return _one_per_family(items)


def weight2(item, now, offers=()):
    age_h = max(0.0, now - float(item['at'])) / 3600.0
    w = math.exp(-age_h / TAU2_H.get(item['src'], 24.0)) * (1.0 - _hab(item['text'], now)) * FACTOR2.get(item['src'], 1.0)
    n = sum(0.5 ** (max(0.0, now - float(t)) / (FADE_HALF_H * 3600)) for t in offers)
    return w * (0.5 ** n)


def _load_offered2(now):
    try:
        with open(OFFERED2, encoding='utf-8') as fh:
            d = json.load(fh) or {}
    except (OSError, ValueError):
        d = {}
    try:   # carry the old file's marks over once (key: ts)
        with open(OFFERED, encoding='utf-8') as fh:
            for k, v in (json.load(fh) or {}).items():
                if isinstance(v, (int, float)) and float(v) not in d.get(k, []):
                    d.setdefault(k, []).append(float(v))
    except (OSError, ValueError, AttributeError):
        pass
    return {k: [float(t) for t in v if now - float(t) < 7 * 86400][-12:] for k, v in d.items() if isinstance(v, list)}


def pick2(items, now, k=3, rng=None, offered=None):
    rng = rng or random.Random()
    offered = offered or {}
    cand = [(weight2(i, now, offered.get(i['key'], ())), i) for i in items
            if not any(now - t < MIN_GAP_S for t in offered.get(i['key'], ()))]
    cand = [(w, i) for w, i in cand if w > 1e-5]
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
               for o in out) or any(o['src'] == it['src'] and it['src'] in ('time', 'hers_title') for o in out) \
                or (it.get('fam') and any(o.get('fam') == it['fam'] for o in out)):
            continue
        out.append(it)
    return out


def window(where, k=3, now=None, rng=None, base=None):
    """The window text for a prompt ('' when ASTRA_INSPIRE_WINDOW is 0). Marks what it offered."""
    if not on():
        return ''
    now = time.time() if now is None else now
    try:
        if on('ASTRA_INSPIRE_POOL2'):   # B1: varied pool, soft fade on repetition, her own lines labelled as hers
            offered2 = _load_offered2(now)
            chosen = pick2(pool2(now, base), now, k=k, rng=rng, offered=offered2)
            for it in chosen:
                offered2.setdefault(it['key'], []).append(now)
            _save(OFFERED2, offered2)
            offered = {kk: max(v) for kk, v in offered2.items() if v and now - max(v) < NO_REPEAT_S}
        else:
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
