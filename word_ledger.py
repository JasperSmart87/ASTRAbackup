"""Her own recorded judgements, as ROWS she can read (2026-10-03, Jasper: she needs the right tools to ask the right questions).

After a sitting at the easel, a game or a look at her Discord she gives ONE word (good, flat or bad: app._impulse_ask); impulse.py turns it into a number that sets how much she enjoys that kind of thing and so how
much she wants it. That is the only thing 'good' DOES inside her, and until today nothing she could call could read it: impulse.json keeps the last 60 events per kind, never the question she was asked, her raw reply or
what she was shown when she answered. This module is that reader and its record.

  append(row)       one line to word_ledger.jsonl per word given (never raises; True when written). The live path writes it (app._impulse_done), stamped with the moment impulse.json recorded the event.
  rows()            the ledger's rows plus the rows impulse.json's history still holds from before the ledger began, flagged as such (source), joined to the saved picture by time when there is one.
  summary(rows)     counts by (kind, outcome, word) and, where a SHADOW word exists, how often it matched the word given to the label alone.
  read_words(...)   {'rows', 'counts', 'not_recorded'}: what a reader of this record is handed. Rows are data, never prose; 'not_recorded' says what is NOT in the record, from the data itself.

THE SHADOW WORD (ASTRA_SHADOW_WORD, on): after a painting is saved she is asked the same question a second time WITH what the picture looks like (the look held when it was saved); the word is stored here as a second row ('shadow_for' = the time of the first, merged on read) so a restart during the question loses only it.
It feeds nothing (only the word given to the label alone reaches impulse.done and so her wanting) and is shown to nobody, not to her either: `paint look` prints only the word she gave after the sitting. An exploratory probe
on the 3B (2026-10-03) found the label-only word 'good' 15 of 15 for 'finished', 'good' 14 of 15 with the real description and 'bad' 15 of 15 with a deliberately poor one. The shadow rows measure how often the two
words differ on her real pictures. READ THAT WITH CARE: a difference is an upper bound on what the picture changes (the model's own sampling at temperature 0.3 differs from run to run: 1 of 15 in the probe), because
there is no control; a control (the label-only question repeated once) is the thing to add before reading 'different' as an effect.

No interpretation, nothing about feelings, no verdict. Pure standard library; reads impulse.json and the picture records once per call; no database."""
import json
import os
import time
from collections import Counter

_ROOT = os.path.dirname(os.path.abspath(__file__))
FILE = 'word_ledger.jsonl'
WORDS = ('good', 'flat', 'bad')
_MATCH_S = 0.05                        # a history row and a ledger row are the same event when they are this close in time (live rows carry impulse.json's own timestamp)
_JOIN_BEFORE_S, _JOIN_AFTER_S = 240.0, 5.0


def _dir(root=None):
    """Beside impulse.json: the ledger is the record of the words impulse.py turns into her wanting, so it lives where impulse.json lives (a test that points impulse.PATH at a temp folder gets a temp ledger)."""
    if root:
        return root
    try:
        import impulse  # noqa: PLC0415
        return os.path.dirname(os.path.abspath(impulse.PATH))
    except Exception:  # noqa: BLE001
        return _ROOT


def path(root=None):
    return os.path.join(_dir(root), FILE)


def append(row, root=None):
    """Append one row (a dict) as one line. Adds 'at' (now) and 'source' ('live') when absent. Never raises."""
    try:
        if not isinstance(row, dict) or not row.get('kind'):
            return False
        r = dict(row)
        r.setdefault('at', round(time.time(), 3))
        r.setdefault('source', 'live')
        line = json.dumps(r, ensure_ascii=False, separators=(',', ':')) + '\n'
        p = path(root)
        lead = ''
        try:
            if os.path.getsize(p) > 0:
                with open(p, 'rb') as fh:                      # a crash can leave a torn last line without its newline: do not glue this row onto it
                    fh.seek(-1, 2)
                    lead = '' if fh.read(1) == b'\n' else '\n'
        except OSError:
            pass
        with open(p, 'a', encoding='utf-8') as fh:
            fh.write(lead + line)
        return True
    except Exception:  # noqa: BLE001
        return False


def _ledger_rows(root=None):
    out = []
    try:
        with open(path(root), encoding='utf-8', errors='replace') as fh:            # a torn multi-byte tail must not make the whole ledger unreadable
            for ln in fh:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    r = json.loads(ln)
                except ValueError:
                    continue
                if isinstance(r, dict) and r.get('kind') and isinstance(r.get('at'), (int, float)):
                    out.append(r)
    except OSError:
        pass
    return out


def _history_rows(root=None):
    """Done-events still in impulse.json's history (the last 60 per kind): kind, outcome, word, body, the enjoy value after it. No question, no reply, no picture."""
    try:
        with open(os.path.join(_dir(root), 'impulse.json'), encoding='utf-8') as fh:
            d = json.load(fh)
    except Exception:  # noqa: BLE001
        return []
    out = []
    for kind, e in (d or {}).items():
        if kind.startswith('_') or not isinstance(e, dict):
            continue
        for h in e.get('history') or []:
            if isinstance(h, dict) and h.get('outcome') and str(h.get('how') or '').startswith('done'):
                out.append({'at': float(h.get('ts') or 0.0), 'kind': kind, 'outcome': h.get('outcome'), 'word': h.get('word') or '', 'body': h.get('body'),
                            'enjoy_after': h.get('enjoy'), 'source': 'impulse.json history (before the ledger)'})
    return out


def _join_item(row, pictures):
    """The saved picture a paint row was about: the one saved within a few minutes before the word (a record the code already holds, joined by time only)."""
    if row.get('kind') != 'paint' or row.get('item') or row.get('outcome') != 'finished' or row.get('source') == 'live':
        return row                         # only a FINISHED sitting follows a save; and a LIVE row without an item means no picture was identified (a failed save), not 'not known yet'; time joins serve history rows only
    at = float(row.get('at') or 0.0)
    near = [p for p in pictures if -_JOIN_AFTER_S <= at - float(p.get('saved_at') or 0.0) <= _JOIN_BEFORE_S]
    if near:
        p = min(near, key=lambda q: abs(at - float(q.get('saved_at') or 0.0)))
        row = dict(row)
        row['item'] = {'file': os.path.basename(str(p.get('file') or '')), 'title': p.get('title'), 'strokes': p.get('strokes'), 'saved_at': p.get('saved_at'),
                       'has_stored_look': bool(p.get('looks'))}
    return row


def _merge_shadow(ledger):
    """The shadow word is appended as its own row ('shadow_for': the `at` of the row it belongs to) so a restart during the shadow question loses only the shadow. Merge each into its row; a shadow row whose
    base row is missing stays as a row of its own, flagged."""
    base = {(r.get('kind'), r.get('at')): r for r in ledger if 'shadow_for' not in r}
    out = [r for r in ledger if 'shadow_for' not in r]
    for r in ledger:
        if 'shadow_for' not in r:
            continue
        target = base.get((r.get('kind'), r.get('shadow_for')))
        fields = {k: v for k, v in r.items() if k.startswith('shadow_') and k != 'shadow_for' or k == 'basis'}
        if target is not None:
            target.update(fields)
        else:
            out.append({'kind': r.get('kind'), 'at': r.get('at'), 'source': r.get('source'), 'orphan_shadow': True, **fields})
    return out


def rows(kind=None, root=None, pictures=None):
    """Every known word-event, oldest first: the ledger's own rows, then those of impulse.json's history that the ledger does not already hold (matched by kind and time), joined to saved pictures."""
    ledger = _merge_shadow(_ledger_rows(root))
    seen = [(r.get('kind'), float(r.get('at') or 0.0)) for r in ledger]
    extra = [h for h in _history_rows(root) if not any(h['kind'] == k and abs(h['at'] - a) <= _MATCH_S for k, a in seen)]
    if pictures is None:
        try:
            import brush_looks  # noqa: PLC0415
            pictures = brush_looks.pictures(directory=os.path.join(root, 'astra_workspace', 'brush') if root else None)
        except Exception:  # noqa: BLE001
            pictures = []
    allrows = [_join_item(r, pictures) for r in ledger + extra]
    allrows.sort(key=lambda r: float(r.get('at') or 0.0))
    return [r for r in allrows if not kind or r.get('kind') == kind]


def summary(rs):
    counts = Counter((r.get('kind'), r.get('outcome'), r.get('word') or '(none)') for r in rs)
    attempted = [r for r in rs if r.get('shadow_asked')]
    said = lambda r: str(r.get('shadow_said') or '')
    not_asked = [r for r in attempted if said(r).startswith('(not asked')]
    stand_in = [r for r in attempted if said(r).startswith('(not hers')]
    asked = [r for r in attempted if r not in not_asked]                                    # the question was actually put (a stand-in reply counts as put)
    shadow = [r for r in asked if r.get('shadow_word') and r.get('word')]                  # compared only where BOTH words were given
    pairs = Counter(f"{r['word']}>{r['shadow_word']}" for r in shadow)
    return {'n': len(rs),
            'by_kind_outcome_word': [{'kind': k, 'outcome': o, 'word': w, 'n': n} for (k, o, w), n in sorted(counts.items(), key=lambda kv: (str(kv[0][0]), str(kv[0][1]), str(kv[0][2])))],
            'words_never_used': [w for w in WORDS if not any(r.get('word') == w for r in rs)],
            'shadow': {'attempted': len(attempted), 'not_asked_busy_or_error': len(not_asked), 'asked': len(asked), 'stand_in_reply': len(stand_in), 'compared': len(shadow),
                       'same_word': sum(1 for r in shadow if r['word'] == r['shadow_word']), 'different_word': sum(1 for r in shadow if r['word'] != r['shadow_word']),
                       'asked_but_not_compared_a_word_was_missing_or_unreadable': len(asked) - len(shadow), 'label_only_to_with_picture': dict(pairs)}}


def not_recorded(rs):
    """What a reader of this record does NOT have, derived from the rows (no assumption beyond them)."""
    out = []
    no_q = [r for r in rs if not r.get('asked')]
    if no_q:
        first = time.strftime('%Y-%m-%d %H:%M', time.localtime(min(float(r['at']) for r in no_q)))
        out.append(f"the question asked and her raw reply: not stored for {len(no_q)} of {len(rs)} rows (the earliest {first}; the ledger began with the first row whose source is 'live')")
    if any(r.get('kind') == 'paint' and not r.get('shadow_asked') for r in rs):
        out.append("what she was shown when she answered: for a painting, the outcome label alone (the word 'finished'), unless the row has a shadow question; the picture was never in the question"
                   " (and the label 'finished' was given whether she said FINISHED, a stroke or round bound ended the sitting, or she gave no usable reply: item.finished_by says which)")
    if not any(r.get('source') == 'live' for r in rs):
        out.append('the ledger has no live row yet: every row comes from impulse.json history, which keeps only the last 60 events per kind')
    if any(r.get('shadow_asked') for r in rs):
        out.append("the shadow word has no control arm: 'different_word' includes the model's own sampling variance at temperature 0.3 (1 of 15 in the probe) and the shadow reply is read only when it is 3 words or fewer, the label-only reply at any length")
    out.append('events older than impulse.json history are not recoverable; her wanting\'s yes or no beside a word is not joined here')
    out.append("other 'good' quantities (affect valence, body pleasure, the critic's advantage, enjoy) have no shared event id with these words: whether they agree is not recorded")
    return out


def read_words(kind=None, limit=20, root=None):
    rs = rows(kind=kind, root=root)
    return {'rows': rs[-max(1, int(limit)):], 'counts': summary(rs), 'not_recorded': not_recorded(rs)}
