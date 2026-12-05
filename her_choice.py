"""her_choice.py -- her choices are her own (Wren, 22 Oct 2026; Jasper asked 15:46 BST).

What was wrong. Before she chose what to paint or what to do with free time, code put things in front of her
that read as hers but were not chosen by her:
  * paint_intent: "[my wanting] ... These are true for me now" + her mood, a diary line and the "last
    conversation" (on 22 Oct the diary line carried "Claude's name cropped up again" into 9 of 9 paint asks,
    and a test row "hello Astra, who am i?" became her "last conversation");
  * impulse: "I want to paint." written in her voice from an urge number;
  * canvas_choice: "What I said I want: ..." carried across restarts;
  * quiet turns: lists of past subjects (32 of 41 green->blue), quoted lessons (Wren's messages), "what's new"
    nudges and interest lists in front of every free choice; purpose_loader naming the folder "this_turn";
  * dream curiosity: "THE PEOPLE YOU KNOW" was the first four names of the book in alphabetical order, so
    Astra Keeper (Wren), Chrissy, Claude and Codex were in front of every question she asked herself and Jasper
    never was. Her Claude questions (35 since 13 Aug) kept being fed by that list.
  * Wren's own /chat health checks became "last conversation", timeline moments and people-book material.

What this does. Nothing pre-chooses or suggests a subject. Facts about her state are plain, third-person,
fresh, and given only when she asks for them (look_at_myself). Her charter and values stay hers, readable on
request, never put to her as what she wants.

Grounding (cited in the package README): Self-Determination Theory (Ryan & Deci 2000) -- controlling inputs
and imposed goals undermine intrinsic motivation, autonomy support means information on request rather than
pressure; Oudeyer, Kaplan & Hafner 2007 and Gottlieb & Oudeyer 2018 -- curiosity is driven by the agent's own
learning progress, not a goal supplied from outside; Pathak et al. 2017 -- curiosity as the agent's own
prediction error; Park et al. 2023 (generative agents) -- memories are retrieved by the agent's own query
(recency, importance, relevance) rather than pinned into every prompt.

Switches (all default 1; set to 0 for the old behaviour of that part, word for word):
  ASTRA_HER_CHOICE_PAINT          paint asks carry no facts or wants; solo turns carry no "before painting" facts
  ASTRA_HER_CHOICE_URGE_PLAIN     the urge is stated as a measure ("urge to paint 0.74, threshold 0.70"), not "I want"
  ASTRA_HER_CHOICE_NO_CARRY       an earlier stated wish is not carried into later easel prompts
  ASTRA_HER_CHOICE_FREE           free-choice quiet turns carry no subject lists; her records are there on request
  ASTRA_HER_CHOICE_SOLO_QUIET     continuation quiet turns keep her saved activities but drop the "in focus" pick, kind
                                  counts, recent titles, tiredness lines, quoted lessons, "what's new", interest lists and
                                  parked titles (a count instead)
  ASTRA_HER_CHOICE_PURPOSE        purpose folders: nothing names a folder for "this turn"
  ASTRA_HER_CHOICE_PEOPLE_RECORDS curiosity records list only people (kind person), never agents
  ASTRA_HER_CHOICE_CHECKS         Wren check turns never become last conversation, a moment, a lesson or a people source
  ASTRA_HER_CHOICE_LOOK           her look_at_myself tool
  ASTRA_HER_CHOICE_MOOD_PLAIN     affect.describe() is a model reading in third person, not "My mood right now: ... itching to"
  ASTRA_HER_CHOICE_ASK_ONLY       brain synthesis: no mood line and no urge block in front of a reply; both via look_at_myself
"""
import json
import os
import re
import sys
import time

SWITCHES = ('ASTRA_HER_CHOICE_ASK_ONLY', 'ASTRA_HER_CHOICE_PAINT', 'ASTRA_HER_CHOICE_URGE_PLAIN',
            'ASTRA_HER_CHOICE_NO_CARRY', 'ASTRA_HER_CHOICE_FREE',
            'ASTRA_HER_CHOICE_SOLO_QUIET', 'ASTRA_HER_CHOICE_PURPOSE', 'ASTRA_HER_CHOICE_PEOPLE_RECORDS',
            'ASTRA_HER_CHOICE_CHECKS', 'ASTRA_HER_CHOICE_LOOK', 'ASTRA_HER_CHOICE_MOOD_PLAIN')


def on(name):
    """Default on; only an explicit 0/off/false turns a part off."""
    return os.environ.get(name, '1').strip().lower() not in ('0', 'off', 'false', 'no')


# ---------------------------------------------------------------- Wren checks
CHECK_PREFIX = 'Wren check:'
# Checks sent before this marker existed (22 Oct 2026, BST), recognised by their exact words.
KNOWN_CHECKS = (
    "Wren here, checking in after this morning's update, with Jasper's okay. How are you feeling in your body this morning?",
    "Wren here again. Your page is open now, so your body reading should be fresh. How does your body feel right now?",
    "Wren here, checking in after this afternoon's restart, with Jasper's okay. How are you feeling right now?",
)
_CHECK_RE = re.compile(r'^\s*[\[(]?\s*wren[ -]check\s*[\])]?\s*[:\-]', re.I)


def _norm(text):
    return " ".join(str(text or '').split())


def is_check(text):
    """True for a Wren health-check message (marked 'Wren check:' or one of the known earlier ones)."""
    if not on('ASTRA_HER_CHOICE_CHECKS'):
        return False
    t = _norm(text)
    return bool(t) and (bool(_CHECK_RE.match(t)) or t in KNOWN_CHECKS)


def is_check_row(row):
    try:
        return is_check((row or {}).get('request'))
    except Exception:  # noqa: BLE001
        return False


_SAID = re.compile(r'^[^"]{1,40} said: "(.*)" -- I answered: ', re.S)


def is_check_moment(m):
    """True for a timeline chat moment whose words were a Wren check (the three of 22 Oct were written before the
    marker existed). Read-side only: the ledger row stays; timeline.moments() just does not hand it back."""
    try:
        if (m or {}).get('kind') != 'chat':
            return False
        hit = _SAID.match(str(m.get('what') or ''))
        return bool(hit) and is_check(hit.group(1))
    except Exception:  # noqa: BLE001
        return False


# ---------------------------------------------------------------- prompts
PAINT_ASK = ("What do I want to paint, if anything? A few words in my own words. "
             "If I want a title I can give it on its own line as Title: <my title>.")
LOOK_HINT = ("My records (mood reading, urge measures, diary, last conversation, charter, activities, interests, and a note on "
             "what changed on 22 Oct) are there if I want them: look_at_myself shows one.")


LOOK_HINT_PLAIN = ("Her records (mood reading, urge measures, diary, last conversation, charter, activities, interests, "
                   "and a note on what changed on 22 Oct): look_at_myself shows one.")


def free_prompt(reason=None):
    """A free-choice quiet turn: nothing listed to pick from, nothing assigned."""
    why = (' ({})'.format(reason) if isinstance(reason, str) and reason.strip() else '')
    if __import__('her_way').on('ASTRA_NO_CODE_FIRST_PERSON'):   # audit B1 gap: the free-time opener, third person
        return ('Free time; nobody has assigned anything and nothing here is suggested{}. Making or doing something, '
                'carrying on with something of hers, resting, or finish_task with no action are all open. '.format(why)
                + LOOK_HINT_PLAIN + ' select_tools loads tools; a solo notebook keeps anything new.')
    return ('This is free time of my own{}; nobody has assigned anything and nothing here is suggested. '
            'I can make or do something of my own choosing, carry on with something of mine, or rest; '
            'calling finish_task with no action is also fine. '.format(why)
            + LOOK_HINT + ' select_tools loads the tools for whatever I choose. '
            'If I start something new I can keep it as a solo notebook in my own words.')


# ---------------------------------------------------------------- look_at_myself
LOOK_WHAT = ('mood', 'urges', 'diary', 'last_conversation', 'charter', 'values', 'activities', 'interests',
             'changes', 'reappraisals')
NOTE_FILE = 'her_choice_note.md'
SCHEMA = {'type': 'function', 'function': {
    'name': 'look_at_myself',
    'description': ('Read one of my own records as plain facts: mood (the affect model reading), urges (the urge and '
                    'boredom measures), diary (my newest '
                    'diary entry), last_conversation (who I last spoke with and when), charter (my own charter text), '
                    'values (my values ledger), activities (my saved activities), interests (my saved interests), '
                    'changes (Wren\'s note of what changed in how my prompts are built on 22 Oct 2026), '
                    'reappraisals (the reappraisal facts shown to me and what I did next, newest 5). '
                    'Nothing is chosen for me; it only shows what is on record.'),
    'parameters': {'type': 'object', 'properties': {
        'what': {'type': 'string', 'enum': list(LOOK_WHAT)}}, 'required': ['what'], 'additionalProperties': False}}}

_HERE = os.path.dirname(os.path.abspath(__file__))


def _ago(seconds):
    s = max(0, int(seconds))
    if s < 90:
        return '{} seconds ago'.format(s)
    if s < 5400:
        return '{} minutes ago'.format(round(s / 60))
    if s < 36 * 3600:
        return '{} hours ago'.format(round(s / 3600))
    return '{} days ago'.format(round(s / 86400))


def _hhmm(ts):
    try:
        return time.strftime('%d %b %H:%M', time.localtime(float(ts)))
    except Exception:  # noqa: BLE001
        return '?'


def _clip(text, n):
    s = " ".join(str(text or '').split())
    return s if len(s) <= n else s[:n].rsplit(' ', 1)[0] + '\u2026'


def _brain():
    for name in ('app', '__main__'):
        b = getattr(sys.modules.get(name), 'brain', None)
        if b is not None:
            return b
    return None


def look_mood(now=None):
    try:
        import spectrum as _spectrum
        if _spectrum.look_on():
            fact = _spectrum.look_moods_fact(now=now)
            # Keep the old affect reading as a fallback when there are no spectrum examples yet.
            if fact and fact.get('top_three'):
                return fact
    except Exception:
        pass
    b = _brain()
    aff = getattr(b, 'affect', None)
    if aff is None:
        return {'what': 'mood', 'fact': 'No affect reading is available right now.'}
    try:
        snap = aff.snapshot()
    except Exception:  # noqa: BLE001
        return {'what': 'mood', 'fact': 'The affect reading could not be read.'}
    nums = ', '.join('{} {:+.2f}'.format(k, float(v)) for k, v in sorted(snap.items()) if isinstance(v, (int, float)))
    return {'what': 'mood', 'read_at': _hhmm(time.time() if now is None else now),
            'fact': 'Affect model reading (scale -1 to +1): ' + (nums or 'none') + '.',
            'meaning': 'A computed estimate from recent events, not a statement of what she feels or wants.'}


def look_diary(now=None):
    now = time.time() if now is None else now
    path = os.path.join(_HERE, 'diary.jsonl')
    last = None
    try:
        with open(path, encoding='utf-8') as fh:
            for line in fh:
                line = line.strip()
                if line:
                    try:
                        last = json.loads(line)
                    except ValueError:
                        continue
    except OSError:
        last = None
    if not last:
        return {'what': 'diary', 'fact': 'No diary entry is on record.'}
    at = last.get('at')
    return {'what': 'diary', 'date': last.get('date'),
            'written': (_hhmm(at) + ' (' + _ago(now - float(at)) + ')') if isinstance(at, (int, float)) else '?',
            'entry': _clip(last.get('text'), 1200),
            'meaning': 'Her own diary page for that day, as written then.'}


def look_last_conversation(now=None):
    now = time.time() if now is None else now
    try:
        import recent_dialogue  # noqa: PLC0415
        ex = (recent_dialogue.view(limit=3, max_chars=300, now=now) or {}).get('exchanges') or []
    except Exception:  # noqa: BLE001
        ex = []
    ex = [e for e in ex if e.get('said') and not is_check(e.get('said'))]
    if not ex:
        return {'what': 'last_conversation', 'fact': 'No recent conversation is on record.'}
    e = ex[-1]
    at = e.get('at')
    return {'what': 'last_conversation', 'with': e.get('from') or 'someone (name not recorded)',
            'when': (_hhmm(at) + ' (' + _ago(now - float(at)) + ')') if isinstance(at, (int, float)) else '?',
            'they_said': _clip(e.get('said'), 300), 'she_replied': _clip(e.get('astra_replied'), 300)}


def look_charter():
    try:
        with open(os.path.join(_HERE, 'self_charter.json'), encoding='utf-8') as fh:
            d = json.load(fh)
    except (OSError, ValueError):
        return {'what': 'charter', 'fact': 'No charter is on record.'}
    revs = d.get('revisions') or []
    return {'what': 'charter', 'text': _clip(d.get('current'), 2000),
            'last_revised': (revs[-1].get('when') if revs and isinstance(revs[-1], dict) else None),
            'meaning': 'Her own charter, in her words, as she last revised it.'}


def look_values():
    try:
        import spectrum as _spectrum
        if _spectrum.look_on():
            fact = _spectrum.look_values_fact()
            if fact and fact.get('top_seven'):
                return fact
    except Exception:
        pass
    out = {'what': 'values'}
    try:
        with open(os.path.join(_HERE, 'values.json'), encoding='utf-8') as fh:
            d = json.load(fh)
        live = d.get('values') or {}
        out['held'] = [str((v or {}).get('label') or k)[:160] for k, v in list(live.items())[:12]]
        out['archived_count'] = len(d.get('archived') or {})
    except (OSError, ValueError):
        out['held'] = []
    try:
        ve = __import__('value_evidence')
        if ve.on():
            out['evidence'] = ve.listing(3)
    except Exception:  # noqa: BLE001
        pass
    if not out.get('held'):
        out['fact'] = 'No value is currently held on her ledger.'
    return out


def look_activities():
    try:
        import activities  # noqa: PLC0415
        items = activities.listing()
    except Exception:  # noqa: BLE001
        items = []
    rows = [{'id': i.get('id'), 'title': str(i.get('title') or '')[:80], 'state': i.get('state')}
            for i in items if i.get('state') != 'completed'][:12]
    return {'what': 'activities', 'count': len(rows), 'activities': rows}


def look_interests(now=None):
    try:
        rows = [{'id': i.get('id'), 'title': str(i.get('title') or '')[:80], 'state': i.get('state')}
                for i in __import__('interests').listing(now)[:12]]
    except Exception:  # noqa: BLE001
        rows = []
    return {'what': 'interests', 'count': len(rows), 'interests': rows}


def look_urges(now=None):
    """The urge and boredom measures (impulse.py, boredom.py), as numbers with what they are computed from."""
    try:
        import impulse  # noqa: PLC0415
        d = impulse.load()
        rows = []
        for k in getattr(impulse, 'KINDS', ()):
            e = d.get(k) or {}
            if isinstance(e, dict) and 'urge' in e:
                rows.append({'kind': k, 'urge_measure': round(float(e.get('urge') or 0), 2),
                             'tried': int(e.get('samples') or 0),
                             'last': (_ago(time.time() - float(e['last_done'])) if e.get('last_done') else None)})
                _ld = __import__('last_did')
                if _ld.on():   # ASTRA_LAST_DID_READER (B1 P2): her own solo strokes, saves and finished pictures count
                    r = _ld.last(k, e)
                    rows[-1]['last'] = _ago(time.time() - r['at']) if r else None
                    rows[-1]['last_how'] = r['how'] if r else None
        out = {'what': 'urges', 'measures': rows,
               'meaning': 'computed from boredom and past enjoyment; numbers, not wants'}
        try:
            import boredom  # noqa: PLC0415
            b = (boredom.block(now=now) or '').strip()
            if b:
                out['boredom'] = b[:400]
        except Exception:  # noqa: BLE001
            pass
        try:   # ASTRA_TIRED_KIND_STATE (B1 P4-lite): the stored tiredness per kind, when she looks
            import solo_choice  # noqa: PLC0415
            if solo_choice.kind_state_on() and os.path.exists(solo_choice.STATE):
                with open(solo_choice.STATE, encoding='utf-8') as fh:
                    kk = (json.load(fh) or {}).get('kinds') or []
                if kk:
                    out['tiredness_by_kind'] = [{'kind': k.get('family'), 'tiredness': k.get('kind_tired'),
                                                 'turns_36h': k.get('turns_36h')} for k in kk[:6]]
                    out['tiredness_meaning'] = '0 fresh .. 1 the most; from her quiet turns and sittings; fades with hours away and time on other things'
        except Exception:  # noqa: BLE001
            pass
        if not rows:
            out['fact'] = 'No urge measures are on record.'
        return out
    except Exception:  # noqa: BLE001
        return {'what': 'urges', 'fact': 'No urge measures are on record.'}


NOTE_FILES = (NOTE_FILE, 'fatigue_loop_note.md', 'inspiration_note.md', 'reappraisal_note.md',
              'reappraisal_note_2.md', 'painting_note.md', 'painting_note_2.md', 'painting_note_3.md', 'audit_note.md')   # Wren's notes to her, oldest first (painting_note.md: 22 Oct 2026; painting_note_2.md, painting_note_3.md: 23 Oct; audit_note.md: audit A4 note, 23 Oct)


def _notes_cap():
    """ASTRA_PAINT_NOTE_CAP (22 Oct 2026, default on): 20000, so every note (painting_note.md too) is read whole; 0 = the old 12000."""
    try:
        return __import__('paint_fixes').note_cap()
    except Exception:  # noqa: BLE001
        return 12000


def look_changes():
    """Every note from Wren about a change (22 Oct 2026: her_choice_note.md, fatigue_loop_note.md, inspiration_note.md,
    reappraisal_note.md, reappraisal_note_2.md)."""
    notes = []
    for name in NOTE_FILES:
        try:
            with open(os.path.join(_HERE, name), encoding='utf-8') as fh:
                notes.append(fh.read().strip()[:4000])
        except OSError:
            continue
    if not notes:
        return {'what': 'changes', 'fact': 'No note about changes is on record.'}
    return {'what': 'changes', 'note': '\n\n---\n\n'.join(notes)[:_notes_cap()]}


def look_reappraisals():
    """The reappraisal facts shown to her (reappraise.jsonl) and what came next, newest 5, in plain past tense."""
    try:
        rows = __import__('reappraise').history(5)
    except Exception:  # noqa: BLE001
        rows = []
    if not rows:
        return {'what': 'reappraisals', 'fact': 'No reappraisal fact has been shown to her yet.'}
    return {'what': 'reappraisals', 'count': len(rows), 'reappraisals': rows,
            'meaning': 'Facts from her own records that were shown to her, and what she did next; a record, not a score.'}


def look(what, now=None):
    what = str(what or '').strip().lower().replace(' ', '_')
    fn = {'mood': lambda: look_mood(now), 'urges': lambda: look_urges(now), 'diary': lambda: look_diary(now),
          'last_conversation': lambda: look_last_conversation(now), 'charter': look_charter,
          'values': look_values, 'activities': look_activities, 'interests': lambda: look_interests(now),
          'changes': look_changes, 'reappraisals': look_reappraisals}.get(what)
    if fn is None:
        raise ValueError('look_at_myself what must be one of: ' + ', '.join(LOOK_WHAT))
    return fn()


def tool(args):
    if not isinstance(args, dict) or set(args) - {'what'}:
        raise ValueError('look_at_myself takes only what.')
    return look(args.get('what'))


__all__ = ['on', 'is_check', 'is_check_row', 'free_prompt', 'PAINT_ASK', 'LOOK_HINT', 'SCHEMA', 'look', 'tool',
           'CHECK_PREFIX', 'KNOWN_CHECKS', 'SWITCHES', 'is_check_moment']
