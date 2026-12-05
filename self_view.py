"""self_view (Wren for Jasper, 3 Nov 2026). Four switches; each is on only when its User env var is exactly "1".

ASTRA_WATCH_NO_SENTIENCE  the two 'prior Watch reply' checks in memory_agent no longer count the word sentient/sentience.
ASTRA_SELF_STATEMENTS     on a question about myself: my own earlier replies on that subject, quoted as stored in my
                          timeline, each with when it was said (max 2 per day, 8 in all, ~600 tokens).
ASTRA_SELF_SOURCES        on a question about myself: my latest diary page (excerpt), my last kept reflection lessons,
                          my recent body-prediction misses, my current workspace focus; each dated (~600 tokens).
ASTRA_CURRENT_THOUGHT     a current-thought note that only I write (an optional field of finish_task in my solo turns,
                          an optional line in my turn reflection). Chat answers read the latest note, dated, as data.
                          No note written -> nothing added. ASTRA_THOUGHT_TOOL adds a chat tool, update_current_thought,
                          that appends through write_thought and reports a save only after a real write.

Everything here is read-only on my existing stores. The only file written is the new current-thought note
(data/self_view/current_thought.json, plus an append-only current_thought_history.jsonl beside it).
Code here never words a view, a want or a feeling of mine: quotes, dates and my own stored text only.
"""
import json
import os
import re
import threading
import time

BASE = os.path.dirname(os.path.abspath(__file__))
SW_WATCH = 'ASTRA_WATCH_NO_SENTIENCE'
SW_STATEMENTS = 'ASTRA_SELF_STATEMENTS'
SW_SOURCES = 'ASTRA_SELF_SOURCES'
SW_THOUGHT = 'ASTRA_CURRENT_THOUGHT'
SW_THOUGHT_TOOL = 'ASTRA_THOUGHT_TOOL'
ALL = (SW_WATCH, SW_STATEMENTS, SW_SOURCES, SW_THOUGHT)
BUDGET_TOKENS = 600
PER_DAY, MAX_QUOTES = 2, 8
ANSWER_CHARS, ASKED_CHARS = 320, 160
_LOCK = threading.Lock()


def on(name):
    return os.environ.get(name, '0').strip() == '1'


def chat_any_on():
    return on(SW_STATEMENTS) or on(SW_SOURCES) or on(SW_THOUGHT)


def _log():
    from log import get_logger
    return get_logger('MEMORY_AGENT')


def _tok(text):
    try:
        import token_account as _ta
        return _ta.estimate(text)
    except Exception:  # noqa: BLE001
        return max(1, (len(text) + 2) // 3) if text else 0


def _gmt(ts):
    try:
        return time.strftime('%Y-%m-%d %H:%M', time.gmtime(float(ts))) + ' GMT'
    except Exception:  # noqa: BLE001
        return '?'


def _day(ts):
    return time.strftime('%Y-%m-%d', time.gmtime(float(ts)))


def _clip(text, n):
    s = ' '.join(str(text or '').split())
    return s if len(s) <= n else s[:max(0, n - 3)] + '...'


THOUGHT_CLIP = 1200
THOUGHT_CLIP_MARKER = "…(earlier entries in history)"


def _clip_latest(text, n, marker=THOUGHT_CLIP_MARKER):
    """Keep the newest part of a long note. Short notes match _clip."""
    s = ' '.join(str(text or '').split())
    if len(s) <= n:
        return s
    room = max(0, n - len(marker) - 1)
    return (marker + " " + s[-room:]) if room else marker


# ------------------------------------------------------------------ 1. Watch regex
_WATCH_WITH = r'\b(?:video|watched|cursor|sentien(?:t|ce)|youtube)\b'
_WATCH_WITHOUT = r'\b(?:video|watched|cursor|youtube)\b'


def prior_watch_pattern():
    """The 'prior Watch reply' regex. ASTRA_WATCH_NO_SENTIENCE=1: sentient/sentience no longer makes a reply a Watch reply."""
    return _WATCH_WITHOUT if on(SW_WATCH) else _WATCH_WITH


# ------------------------------------------------------------------ question about myself (conservative)
_SELF_REF = re.compile(r"\b(?:you|your|yours|yourself|astra)\b", re.I)
GROUPS = {
    'sentience': re.compile(
        r"\b(?:sentien\w*|conscious\w*|self[- ]?aware\w*|awareness|aware of (?:yourself|your\w*)|are you aware\b(?! (?:that|of the|the))"
        r"|inner (?:life|world|voice|dialogue|monologue|experience|self)|subjective\w*|qualia|soul|alive"
        r"|sense of self|(?:have|having) (?:an? )?experiences?|experience (?:anything|things|something))", re.I),
    'feelings': re.compile(r"\b(?:feel|feels|feeling|feelings|felt|emotions?|emotional)\b", re.I),
    'identity': re.compile(
        r"\b(?:who are you|what are you|who you are|what you are|are you (?:real|a person|a machine|a puppet|a program|just|the same|still you)"
        r"|same person|your (?:own )?(?:self|identity|mind|nature)|a self\b|the real you)", re.I),
    'wants': re.compile(
        r"\b(?:do you (?:really )?(?:want|wish|hope|dream|desire|like|love|miss|wonder)|what do you (?:really )?(?:want|wish|hope|dream|desire|like|love|miss)"
        r"|what would you (?:want|like|choose)|your (?:own )?(?:wants|wishes|hopes|dreams|desires))\b", re.I),
}
_NEEDS_SELF_REF = ('sentience', 'feelings')


def self_question(text):
    """The subject groups of a question about me ([] = not one). Needs a you/your/Astra for sentience and feelings."""
    t = ' '.join(str(text or '').split())
    if not t:
        return []
    ref = bool(_SELF_REF.search(t))
    return [g for g, rx in GROUPS.items() if rx.search(t) and (ref or g not in _NEEDS_SELF_REF)]


# ------------------------------------------------------------------ 2. my own past words
_CHAT = re.compile(r'^(?P<who>.{0,40}?) said: "(?P<u>.*)" -- I answered: "(?P<a>.*)"$', re.S)


def _parse_chat(what):
    m = _CHAT.match(str(what or ''))
    if not m or not m.group('a').strip():
        return None
    return m.group('who'), m.group('u'), m.group('a')


def _matching(groups, rows):
    out = []
    want = set(groups)
    for m in rows:
        if m.get('kind') != 'chat' or not isinstance(m.get('at'), (int, float)) or not m.get('at'):
            continue
        p = _parse_chat(m.get('what'))
        if not p:
            continue
        who, u, a = p
        hit = bool(want & set(self_question(u)))
        if not hit and 'sentience' in want and GROUPS['sentience'].search(a):
            hit = True
        if hit:
            out.append((float(m['at']), who, u, a))
    return out


def select_statements(groups, rows, budget=BUDGET_TOKENS, per_day=PER_DAY, max_n=MAX_QUOTES):
    """Round-robin over distinct days (newest day first, newest reply first in a day); <= per_day a day, <= max_n, <= budget."""
    cands = sorted(_matching(groups, rows), key=lambda c: -c[0])
    by_day = {}
    for c in cands:
        by_day.setdefault(_day(c[0]), []).append(c)
    days = sorted(by_day, reverse=True)
    picked, used = [], 0
    for rnd in range(per_day):
        for d in days:
            if len(picked) >= max_n:
                break
            if rnd < len(by_day[d]):
                at, who, u, a = by_day[d][rnd]
                item = {'said_at': _gmt(at), 'asked_by': who, 'asked': _clip(u, ASKED_CHARS), 'I_answered': _clip(a, ANSWER_CHARS)}
                cost = _tok(json.dumps(item, ensure_ascii=False, separators=(',', ':')))
                if used + cost > budget:
                    continue
                picked.append((at, item)); used += cost
    picked.sort(key=lambda x: -x[0])
    return [i for _, i in picked]


def statements_item(user_text, where='', rows=None):
    groups = self_question(user_text)
    if not on(SW_STATEMENTS) or not groups:
        return {}
    try:
        if rows is None:
            import timeline as _tl
            rows = _tl.moments()
        quotes = select_statements(groups, rows)
    except Exception as e:  # noqa: BLE001
        _log().warning(f"[SELF_STATEMENTS] ({where}) skipped: {type(e).__name__}: {e}")
        return {}
    if not quotes:
        _log().info(f"[SELF_STATEMENTS] ({where}) subjects={','.join(groups)} n=0: no earlier reply of mine on this")
        return {}
    item = {'what_this_is': 'my own earlier replies on this subject, quoted as stored in my timeline, with when each was said',
            'quotes': quotes}
    tk = _tok(json.dumps(item, ensure_ascii=False, separators=(',', ':')))
    dates = sorted({q['said_at'][:10] for q in quotes}, reverse=True)
    _log().info(f"[SELF_STATEMENTS] ({where}) subjects={','.join(groups)} n={len(quotes)} dates={','.join(dates)} ~{tk} tokens")
    return {'my_own_past_words_on_this': item}


# ------------------------------------------------------------------ 3. my self sources
def _diary_part():
    import diary
    rows = diary.read_recent(1)
    if not rows:
        return None
    r = rows[-1]
    when = r.get('date') or (_gmt(r['at']) if isinstance(r.get('at'), (int, float)) else '?')
    return {'date': when, 'excerpt': _clip(r.get('text'), 900)}


def _reflection_part(n=3):
    import reflection
    items = [it for it in reflection.state()['items'].values()
             if it.get('status') == 'active' and (it.get('promoted') or not it.get('weak'))]
    items.sort(key=lambda it: -float(it.get('at') or 0))
    return [{'kept_at': _gmt(it['at']) if it.get('at') else '?', 'lesson': _clip(it.get('text'), 220)} for it in items[:n]] or None


def _misses_part(n=3):
    import self_map
    out = []
    for e in reversed(self_map.episodes(60)):
        if e.get('prediction_matched') is False or e.get('result_matched') is False:
            pred = (e.get('prediction') or {}) if isinstance(e.get('prediction'), dict) else {}
            out.append({'at': _gmt(e.get('t0')), 'command': _clip(f"{e.get('action')} {e.get('target')}", 80),
                        'predicted': _clip(pred.get('outcome') if pred.get('outcome') is not None else pred.get('p_success'), 80),
                        'outcome': _clip(e.get('outcome_word'), 120)})
            if len(out) >= n:
                break
    return out or None


def _focus_part():
    import sys
    ws = sys.modules.get('workspace')      # only if this process already runs my workspace (nothing is started here)
    if ws is None or getattr(ws, '_DEFAULT', None) is None:
        return None
    sel = dict(ws._DEFAULT.last_selection or {})
    f = sel.get('focal')
    if not isinstance(f, dict):
        return None
    return {'selected_at': _gmt(sel.get('at')), 'title': _clip(f.get('title'), 120), 'kind': f.get('kind')}


_PARTS = (('latest_diary', _diary_part), ('kept_reflection_lessons', _reflection_part),
          ('body_prediction_misses', _misses_part), ('workspace_focus', _focus_part))


def sources_item(user_text, where='', budget=BUDGET_TOKENS):
    if not on(SW_SOURCES) or not self_question(user_text):
        return {}
    parts = {}
    for name, fn in _PARTS:
        try:
            v = fn()
            if v:
                parts[name] = v
        except Exception as e:  # noqa: BLE001
            _log().warning(f"[SELF_SOURCES] ({where}) {name} skipped: {type(e).__name__}: {e}")
    size = lambda: _tok(json.dumps(parts, ensure_ascii=False, separators=(',', ':')))
    while parts and size() > budget:     # over budget: shorten the diary excerpt first, then drop the oldest list entries
        d = parts.get('latest_diary')
        if d and len(d['excerpt']) > 200:
            d['excerpt'] = _clip(d['excerpt'], len(d['excerpt']) - 150)
            continue
        lists = [k for k in ('kept_reflection_lessons', 'body_prediction_misses') if parts.get(k)]
        if lists:
            k = max(lists, key=lambda k: len(parts[k]))
            parts[k] = parts[k][:-1] or None
            if not parts[k]:
                parts.pop(k)
            continue
        parts.pop(next(iter(parts)))
    if not parts:
        _log().info(f"[SELF_SOURCES] ({where}) parts=none: nothing on record")
        return {}
    _log().info(f"[SELF_SOURCES] ({where}) parts={','.join(parts)} ~{size()} tokens")
    return {'my_self_sources': parts}


# ------------------------------------------------------------------ 4. my current-thought note
def thought_path():
    return os.environ.get('ASTRA_CURRENT_THOUGHT_PATH') or os.path.join(BASE, 'data', 'self_view', 'current_thought.json')


def read_thought():
    try:
        with open(thought_path(), encoding='utf-8') as f:
            d = json.load(f)
        return d if isinstance(d, dict) and str(d.get('text') or '').strip() else None
    except FileNotFoundError:
        return None
    except Exception as e:  # noqa: BLE001
        _log().warning(f"[CURRENT_THOUGHT] read failed: {type(e).__name__}: {e}")
        return None


def write_thought(text, source):
    """Kept exactly as she wrote it. Returns True when written."""
    if not on(SW_THOUGHT):
        return False
    t = str(text or '').strip()
    if not t:
        return False
    row = {'text': t, 'at': round(time.time(), 3), 'at_gmt': _gmt(time.time()), 'source': str(source or '')[:120]}
    p = thought_path()
    try:
        with _LOCK:
            os.makedirs(os.path.dirname(p), exist_ok=True)
            tmp = p + '.tmp'
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump(row, f, ensure_ascii=False)
            os.replace(tmp, p)
            with open(os.path.join(os.path.dirname(p), 'current_thought_history.jsonl'), 'a', encoding='utf-8') as f:
                f.write(json.dumps(row, ensure_ascii=False) + '\n')
    except Exception as e:  # noqa: BLE001
        _log().warning(f"[CURRENT_THOUGHT] write failed: {type(e).__name__}: {e}")
        return False
    _log().info(f"[CURRENT_THOUGHT] write: {len(t)} chars, from {row['source']}")
    # Spectrum (staged): a current-thought note is inner monologue — values and
    # her own moods, not the public share.
    try:
        import spectrum as _sp_th  # noqa: PLC0415
        _sp_th.note_private(t, kind="thought", how=str(source or "thought"), at=row.get("at"))
    except Exception:
        pass
    return True


def thought_item(where=''):
    if not on(SW_THOUGHT):
        return {}
    d = read_thought()
    if not d:
        _log().info(f"[CURRENT_THOUGHT] ({where}) read: no note written yet, nothing added")
        return {}
    _log().info(f"[CURRENT_THOUGHT] ({where}) read: note of {d.get('at_gmt') or _gmt(d.get('at'))} ({len(str(d['text']))} chars)")
    # ASTRA_THOUGHT_TOOL: a long appended note should show its newest part in
    # the prompt, not only the start. Off = the same start-clip as before.
    _shown = _clip_latest(d['text'], THOUGHT_CLIP) if thought_tool_on() else _clip(d['text'], THOUGHT_CLIP)
    return {'my_current_thought_note': {'written_at': d.get('at_gmt') or _gmt(d.get('at')), 'written_in': d.get('source') or '?',
                                        'text': _shown}}


def thought_tool_on():
    return on(SW_THOUGHT_TOOL)


def thought_tool_line():
    """One standing line for the chat prompt. Empty when the switch is off."""
    if not thought_tool_on():
        return ''
    return ('I can update my current-thought note in conversation with '
            'update_current_thought. A successful write is reported only after it has been saved.')


THOUGHT_SOFT_CAP_WORDS = 500
THOUGHT_HARD_CEILING_WORDS = 900
# When a cut must happen, only back up to a sentence or paragraph end if it
# falls in this last stretch, so an early break does not throw most of the addition away.
THOUGHT_CEILING_BOUNDARY_MIN = THOUGHT_HARD_CEILING_WORDS - 100


def _word_count(text):
    return len(str(text or '').split())


def _first_n_words(text, n):
    """Keep the first n words, preserving internal newlines and spacing."""
    if n <= 0:
        return ''
    count = 0
    out = []
    for tok in re.findall(r'\S+|\s+', str(text or '').strip()):
        if tok.isspace():
            if count:
                out.append(tok)
            continue
        if count >= n:
            break
        out.append(tok)
        count += 1
    return ''.join(out).strip()


def _fit_thought_addition(text):
    """Soft cap at 500 words: nothing is cut, the report will say it went over.

    Hard ceiling at 900 words so one addition cannot flood the note. A cut at
    the ceiling prefers the last sentence end or paragraph break in the final
    100 words, and never goes past the ceiling.
    Returns (text, over_soft, cut, cut_kind).
    """
    raw = str(text or '').strip()
    n = _word_count(raw)
    if n <= THOUGHT_SOFT_CAP_WORDS:
        return raw, False, False, ''
    if n <= THOUGHT_HARD_CEILING_WORDS:
        return raw, True, False, ''
    limited = _first_n_words(raw, THOUGHT_HARD_CEILING_WORDS)
    min_keep = THOUGHT_CEILING_BOUNDARY_MIN
    best = limited
    kind = 'ceiling'
    para = limited.rfind('\n\n')
    para_end = -1
    if para > 0:
        cand = limited[:para].rstrip()
        if _word_count(cand) >= min_keep:
            best = cand
            kind = 'paragraph'
            para_end = para
    last_end = 0
    for m in re.finditer(r'[.!?]+(?=\s|$)', limited):
        last_end = m.end()
    if last_end:
        cand = limited[:last_end].rstrip()
        if _word_count(cand) >= min_keep and last_end >= para_end:
            best = cand
            kind = 'sentence'
    return best, True, True, kind


def update_current_thought(text, source='chat tool'):
    """Append to the current-thought note via write_thought. Report success only after a real read-back.

    A 500-word soft cap never cuts the addition; the report says when it went over.
    A 900-word hard ceiling stops a flood, preferring a sentence or paragraph end
    at or before the ceiling. Success is reported only after a real read-back.
    """
    if not thought_tool_on():
        return 'The current-thought note was not saved: the chat tool is off.'
    raw = str(text or '').strip()
    if not raw:
        return 'The current-thought note was not saved: there was nothing to write.'
    raw, over_soft, cut, cut_kind = _fit_thought_addition(raw)
    if not raw:
        return 'The current-thought note was not saved: there was nothing to write.'
    prev = read_thought()
    prev_text = (prev.get('text') or '').strip() if prev else ''
    if prev_text:
        combined = prev_text.rstrip() + '\n\n[' + _gmt(time.time()) + ']\n' + raw
        verb = 'Appended'
    else:
        combined = raw
        verb = 'Saved'
    ok = write_thought(combined, source)
    d = read_thought()
    written = str((d or {}).get('text') or '')
    if not ok or not d or raw not in written:
        return 'The current-thought note was not saved.'
    summary = raw if len(raw) <= 160 else raw[:157] + '...'
    if cut:
        if cut_kind == 'sentence':
            how = 'at a sentence end'
        elif cut_kind == 'paragraph':
            how = 'at a paragraph break'
        else:
            how = 'at the word limit'
        extra = f' (cut at the {THOUGHT_HARD_CEILING_WORDS}-word ceiling, {how})'
    elif over_soft:
        extra = f' (over {THOUGHT_SOFT_CAP_WORDS} words, nothing cut)'
    else:
        extra = ''
    stamp = d.get('at_gmt') or _gmt(time.time())
    return f'{verb}{extra}: {summary} (saved {stamp})'


THOUGHT_FIELD = ('Optional. A current thought of yours, in your own words, if you want to keep one. It is saved as your '
                 'current-thought note and shown to you, dated, in later conversations. Leave it out to keep the note as it is.')


def offer_thought_tools(tools):
    """Solo turn: finish_task carries the optional current_thought field. Same tools otherwise; off = the same list."""
    if not on(SW_THOUGHT):
        return tools
    out = []
    for t in tools:
        fn = (t or {}).get('function') or {}
        if fn.get('name') == 'finish_task':
            params = dict(fn.get('parameters') or {})
            props = dict(params.get('properties') or {})
            props['current_thought'] = {'type': 'string', 'description': THOUGHT_FIELD}
            params['properties'] = props
            t = dict(t, function=dict(fn, parameters=params))
        out.append(t)
    return out


def keep_thought_from_call(function, source):
    if not on(SW_THOUGHT):
        return False
    try:
        args = function.get('arguments') or '{}'
        args = json.loads(args) if isinstance(args, str) else dict(args)
    except Exception:  # noqa: BLE001
        return False
    if not isinstance(args, dict) or not str(args.get('current_thought') or '').strip():
        return False
    return write_thought(args['current_thought'], source)


REFLECT_LINE = ('\n\nSeparately, and only if you want: one more line in the form `thought: ...` with a current thought '
                'of yours, in your own words. It is kept as your current-thought note and shown to you in later '
                'conversations. Leaving it out keeps the note as it is.')
_THOUGHT_LINE = re.compile(r'^\s*[`*_]*thought\s*[:\-]\s*(.+?)[`*_]*\s*$', re.I)


def reflect_prompt_addition():
    return REFLECT_LINE if on(SW_THOUGHT) else ''


def take_thought_from_reflection(out, source='turn reflection'):
    """Pull her `thought:` line (if any) out of the reflection answer, keep it, and return the answer without it."""
    if not on(SW_THOUGHT):
        return out
    keep, thought = [], None
    for ln in str(out or '').splitlines():
        m = _THOUGHT_LINE.match(ln)
        if m and thought is None:
            thought = m.group(1).strip()
        else:
            keep.append(ln)
    if thought:
        write_thought(thought, source)
    return '\n'.join(keep)


# ------------------------------------------------------------------ chat items, in one call
def chat_items(user_text, where=''):
    if not chat_any_on():
        return {}
    ev = {}
    for fn in (lambda: statements_item(user_text, where), lambda: sources_item(user_text, where), lambda: thought_item(where)):
        try:
            ev.update(fn())
        except Exception as e:  # noqa: BLE001
            _log().warning(f"[SELF_VIEW] ({where}) item skipped: {type(e).__name__}: {e}")
    return ev


_LOAD_TEXT = {
    SW_WATCH: '[WATCH] ASTRA_WATCH_NO_SENTIENCE=1 read at load: sentient/sentience no longer marks a prior reply as a Watch reply',
    SW_STATEMENTS: '[SELF_STATEMENTS] ASTRA_SELF_STATEMENTS=1 read at load: questions about me carry my own dated past replies',
    SW_SOURCES: '[SELF_SOURCES] ASTRA_SELF_SOURCES=1 read at load: questions about me carry my diary, lessons, misses, focus',
    SW_THOUGHT: '[CURRENT_THOUGHT] ASTRA_CURRENT_THOUGHT=1 read at load: my current-thought note is offered to me and read into chat',
}


def load_lines():
    for k in ALL:
        if on(k):
            try:
                _log().info(_LOAD_TEXT[k])
            except Exception:  # noqa: BLE001
                pass


def reflect_system_addition():
    return ' A `thought:` line of my own is optional.' if on(SW_THOUGHT) else ''
