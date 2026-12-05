"""ASTRA_SOLO_NOTES_FACTS (Wren, 20 Oct 2026; default 0 = both notes word for word as before): two notes in her solo
prompt say what happened instead of what to do.

- The blocked-step note (ASTRA_SOLO_BLOCKED_NOTE, solo_blocked.annotate) carried an 'ask': "This next step looks blocked.
  Rewrite next_step with update_activity ... Do not repeat the refused operation. ... keep working on it ... rather than
  opening a new one." With this switch the note is 'why' (unchanged: the refused step and the tool's own error, the
  rounds) plus 'facts': the revision, the accepted form the tool itself gave (if it gave one), and the canvas as it is now.
- The wrap-up round text (ASTRA_SOLO_WRAPUP_ROUND, memory_agent.run) said "my action rounds are used up. I end my own
  work now ...". With this switch: this is my last round, the rounds are used up, which tools run in it and what ends the
  turn (the mechanics are unchanged: tools are still limited to the same four, a save still ends the turn under
  ASTRA_SOLO_WRAPUP_SAVE), and what this turn left open or saved. What she does with it is hers.
Reads only: the receipts already in hand and astra_workspace/brush/canvas.json. Writes nothing."""
import json
import os
import re

_CANVAS = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'astra_workspace', 'brush', 'canvas.json')


def on():
    return os.environ.get('ASTRA_SOLO_NOTES_FACTS', '0').strip() == '1'


def tool_form(error):
    """The accepted form when the tool's own error gives one ('e.g. gradient 0 0 400 100 <colour1> <colour2>', 'open 256 256 <title>')."""
    error = str(error or '')
    m = re.search(r'\be\.g\.\s*([^;()\n]+)', error) or re.search(r'\bneeds [^:]{3,60}:\s*([a-z]+ [^(\n]+?)(?:\s*\(|$)', error)
    return m.group(1).split('[')[0].strip().rstrip('.,; ') if m else ''


def canvas_now(path=None):
    """The easel as it is now: (title, strokes) when a canvas is open, None when not, '' when unreadable."""
    try:
        with open(path or _CANVAS, encoding='utf-8') as fh:
            c = json.load(fh)
        return (str(c.get('title') or 'untitled'), len(c.get('strokes') or [])) if c.get('open') else None
    except (OSError, ValueError):
        return ''


def blocked(note, why, canvas=None):
    """The 'blocked' entry for an offered activity: the same 'why', and facts in place of the old 'ask'."""
    facts = [f"next_step is unchanged since then (revision {note.get('rev')})"]
    form = tool_form(note.get('error'))
    if form:
        facts.append(f'the form the tool gave: "{form}"')
    canvas = canvas_now() if canvas is None else canvas
    if canvas:
        facts.append(f'a canvas is open now: "{canvas[0]}"' + (f' with {canvas[1]} strokes' if canvas[1] is not None else '') + ', not saved')
    elif canvas is None and note.get('painted'):
        facts.append('no canvas is open now')
    return {'why': why, 'facts': '; '.join(facts)}


def _name(r):
    return str((r.get('arguments') or {}).get('action') or (r.get('call') or {}).get('name') or '')


def _text(r):
    res = r.get('result')
    return res.get('text', '') if isinstance(res, dict) else (res if isinstance(res, str) else '')


def turn_state(receipts):
    """What this turn saved and what it left open, from its own receipts."""
    saved, notes, current = [], 0, None
    for r in receipts or []:
        if not isinstance(r, dict) or r.get('success') is False:
            continue
        name, text = _name(r), _text(r)
        if name == 'paint':
            m = re.search(r'Saved: .*?paintings[\\/]\d{8}_\d{6}_([^\\/\n]+?)\.png', text)
            if m:
                saved.append(m.group(1).replace('_', ' ')); current = None
            m = re.search(r"Canvas open: \S+, \w+, titled '([^']+)'", text) or re.search(r"Canvas '([^']+)' is open", text)
            if m:
                current = m.group(1).replace('_', ' ')
            if 'No canvas is open' in text or 'has no open canvas' in text:
                current = None
        elif name in ('update_activity', 'set_activity_review'):
            notes += 1
    return {'saved': saved, 'notes': notes, 'open': current}


def wrapup_text(receipts, max_rounds, tools, save_ends=False):
    """The wrap-up round's system text, facts only."""
    s = turn_state(receipts)
    out = (f'\nThis is my last round of this turn: my {max_rounds} action rounds are used up. '
           f'In this round only {", ".join(tools)} run. ')
    out += ('A successful update_activity or set_activity_review ends the turn; finish_task ends it without saving. '
            if save_ends else 'The turn ends after this round. ')
    done = []
    if s['open']:
        done.append(f'canvas "{s["open"]}" is open and not saved')
    if s['saved']:
        done.append(', '.join(f'painting "{t}" saved' for t in s['saved'][-2:]))
    done.append(f'{s["notes"]} activity notebook save(s) this turn')
    return out + 'This turn so far: ' + '; '.join(done) + '.'
