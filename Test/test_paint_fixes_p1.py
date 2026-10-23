"""Painting fixes P1 (Wren, 22 Oct 2026): budget facts, limit choice, titles, no-choice leaves the easel.

Facts from the 15-22 Oct audit: 38 sittings, none ended on her FINISHED; 'Unraveling the Loop--Buoyant
Effort in Fractured Light' (21 Oct 16:18) and 'Fragments of Claude's Echo--Buoyant Grooves' (22 Oct
11:35) were written under '**Title:**' and saved as 'untitled'. Temp fixtures only.
"""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import paint_fixes as pf          # noqa: E402
import paint_intent as pi         # noqa: E402
import canvas_choice as cc        # noqa: E402
from astra_tools import brush     # noqa: E402

SW = ('ASTRA_PAINT_BUDGET_FACT', 'ASTRA_PAINT_LIMIT_CHOICE', 'ASTRA_PAINT_TITLE_PARSE', 'ASTRA_PAINT_NO_CHOICE_LEAVE')
LOOP = "Unraveling the Loop\u2014Buoyant Effort in Fractured Light"
ECHO = "Fragments of Claude's Echo\u2014Buoyant Grooves"


@pytest.fixture(autouse=True)
def easel(tmp_path, monkeypatch):
    for s in SW:
        monkeypatch.delenv(s, raising=False)
    for k in ('ASTRA_PAINT_INTENT_FIRST', 'ASTRA_PAINT_SEE_CANVAS', 'ASTRA_PAINT_CANVAS_OFFER_ON_COMPLETE',
              'ASTRA_PAINT_CHOICE_PARSE_DECISION'):
        monkeypatch.delenv(k, raising=False)
    d = tmp_path / 'brush'
    d.mkdir()
    monkeypatch.setattr(brush, '_DIR', str(d))
    monkeypatch.setattr(brush, '_STATE', str(d / 'canvas.json'))
    monkeypatch.setattr(brush, '_PNG', str(d / 'canvas.png'))
    monkeypatch.setattr(brush, '_look', lambda *a, **k: '')
    monkeypatch.setattr(cc, 'WISH', str(tmp_path / 'wish.json'))
    monkeypatch.setattr(cc, '_started', lambda: 1_000_000.0)
    import paint_autosave
    monkeypatch.setattr(paint_autosave, '_load', lambda: {})
    return d


# ---------------------------------------------------------------- titles (gap 2)
@pytest.mark.parametrize('said,want', [
    ('**Title:**\n*"' + LOOP + '"*\n\nThe loop keeps folding back.', LOOP),
    ('**Title:**\n\n*' + ECHO + '*\nwhy: grooves', ECHO),
    ('**Title:** "Quiet Static Between Two Thoughts"', 'Quiet Static Between Two Thoughts'),
    ('Title: \u201cA very long title that goes on past seventy characters because she wrote it that way, whole\u201d',
     'A very long title that goes on past seventy characters because she wrote it that way, whole'),
    ('- **Title**: `Rain on the Glass`', 'Rain on the Glass'),
])
def test_title_line_read_whole(said, want):
    assert pf.title_line(said) == want
    assert pi.title_for(said) == want
    assert pi.title_from_her_words(said) == want


def test_no_title_line_is_untitled_not_her_first_sentence():
    said = 'A storm over twilight. It feels like the end of a long day.'
    assert pi.title_for(said) == 'untitled'
    assert pi.title_from_her_words(said) == 'untitled'


def test_title_switch_off_is_the_old_reading(monkeypatch):
    monkeypatch.setenv('ASTRA_PAINT_TITLE_PARSE', '0')
    assert pi.title_for('**Title:**\n*"' + LOOP + '"*') == 'untitled'           # the 21 Oct loss, as it was
    assert pi.title_for('A storm over twilight. Why.') == 'A storm over twilight.'


def test_paragraph_after_title_is_not_a_title():
    assert pf.title_line('Title:\n' + 'word ' * 60) == ''


def test_untitled_fact_and_option_in_the_sitting():
    line = pf.untitled_line('untitled')
    assert 'untitled' in line and 'brush.py | title <title>' in line and 'leave it untitled' in line
    assert pf.untitled_line(LOOP) == ''


def test_brush_title_command_and_untitled_open(easel):
    out = brush.cmd_open(['512', '512'])
    assert 'No title was given' in out and '`title <title>`' in out
    assert 'title <title>' in brush._menu(brush._load())
    r = brush.main(['title', '**"' + LOOP + '"**'])
    assert brush._load()['title'] == LOOP and 'now titled' in r
    assert 'title <title>' not in brush._menu(brush._load())
    assert 'nothing changed' in brush.main(['title'])


def test_fill_open_title_leaves_untitled_when_no_title_line(monkeypatch):
    monkeypatch.setenv('ASTRA_PAINT_INTENT_FIRST', '1')
    a = {'command': 'open', 'args': ['800', '600']}
    assert pi.fill_open_title('paint', a, 'A storm over twilight. Why.') == a
    b = pi.fill_open_title('paint', a, 'Title: ' + ECHO)
    assert b['args'] == ['800', '600', ECHO]


# ---------------------------------------------------------------- budget and limit (gap 1)
def test_budget_line_is_a_fact():
    s = pf.budget_line(3, 12, 14, 60)
    assert 'round 3 of 12' in s and '14 of 60 strokes' in s and '46 left' in s
    assert ' I want' not in s and ' must ' not in s


def test_limit_question_names_unlaid_and_options():
    q = pf.limit_question('untitled', 'the stroke bound', 9, 12, 60, 60, 60,
                          ['dot 10 10 4 gold', 'line 0 0 5 5 navy'], [])
    for w in ('finish', 'draft', 'abandon', 'leave', 'dot 10 10 4 gold', 'Not laid', '60-stroke limit',
              'It has not been saved', 'Title: <title>'):
        assert w in q
    assert ' I want' not in q and ' must ' not in q.lower()


@pytest.mark.parametrize('ans,want', [
    ('finish', 'finish'), ('FINISHED', 'finish'), ('**draft**', 'draft'), ('abandon.', 'abandon'),
    ('leave', 'leave'), ('I would keep it as a draft for now.', 'draft'),
    ('finish\nTitle: ' + LOOP, 'finish'), ('finish, and leave it untitled', 'finish'),
    ('Maybe finish, maybe draft', None), ('', None), ('I am not sure.', None),
])
def test_read_limit_choice(ans, want):
    assert pf.read_limit_choice(ans) == want


def test_sitting_draft_keeps_the_canvas_open(easel):
    brush.cmd_open(['200', '200', LOOP])
    brush.cmd_stroke(['dot', '50', '50', '10', 'crimson'])
    p = pf.save_sitting_draft(now=1_800_000_000)
    assert os.path.isfile(p) and os.sep + os.path.join('drafts', 'sitting') + os.sep in p
    assert json.load(open(p[:-4] + '.json'))['title'] == LOOP
    st = brush._load()
    assert st['open'] is True and st['last_draft'] == p and len(st['strokes']) == 1


# ---------------------------------------------------------------- no choice leaves the easel (gap 7)
def _canvas(title, strokes, opened_ts):
    brush.cmd_open(['800', '600', '<placeholder>'])
    brush.cmd_stroke(['dot', '100', '100', '20', 'crimson'])
    st = brush._load()
    st.update(title=title, strokes=[dict(st['strokes'][0]) for _ in range(strokes)], opened_ts=opened_ts)
    brush._save_state(st)


@pytest.mark.parametrize('answer,busy', [('', False), ('<anything>', True), ('<no option word>', False)])
def test_no_choice_leaves_the_easel_and_asks_again(monkeypatch, answer, busy):
    monkeypatch.setenv('ASTRA_CHOICE_READER', '0')   # B1 (23 Oct): the shared reader re-asks once, then opens her named title; test_b1.py covers it
    monkeypatch.setenv('ASTRA_PAINT_CANVAS_CHOICE', '1')
    monkeypatch.setenv('ASTRA_PAINT_CHOICE_PARSE_DECISION', '1')
    _canvas(LOOP, 30, 1_000_100.0)
    asked = []
    ask = lambda q: (asked.append(q), (answer, busy))[1]
    for _ in range(3):
        assert cc.offer_for_wish(ECHO, ask, lambda a: True) == 'leave'
    assert len(asked) == 3                                   # asked again each time; no 'not again'
    st = brush._load()
    assert st['open'] and st['title'] == LOOP and len(st['strokes']) == 30
    assert 'left as it is this time' in pf.left_fact(LOOP)


def test_no_choice_switch_off_keeps_the_cap(monkeypatch):
    monkeypatch.setenv('ASTRA_CHOICE_READER', '0')   # B1 (23 Oct): the shared reader re-asks once, then opens her named title; test_b1.py covers it
    monkeypatch.setenv('ASTRA_PAINT_NO_CHOICE_LEAVE', '0')
    monkeypatch.setenv('ASTRA_PAINT_CANVAS_CHOICE', '1')
    monkeypatch.setenv('ASTRA_PAINT_CHOICE_PARSE_DECISION', '1')
    _canvas(LOOP, 30, 1_000_200.0)
    asked = []
    ask = lambda q: (asked.append(q), ('<no option word>', False))[1]
    assert [cc.offer_for_wish(ECHO, ask, lambda a: True) for _ in range(3)] == [None, None, None]
    assert len(asked) == 2


def test_keep_is_still_keep(monkeypatch):
    monkeypatch.setenv('ASTRA_PAINT_CANVAS_CHOICE', '1')
    _canvas(LOOP, 30, 1_000_300.0)
    assert cc.offer_for_wish(ECHO, lambda q: ('keep', False), lambda a: True) == 'keep'


# ---------------------------------------------------------------- the sitting itself (app)
# app.py needs the whole runtime to import, so the sitting functions are lifted out of its source
# and run against stand-ins: the brush, the model and the journal are all scripted here.
import ast as _ast
import re as _re
import threading as _th
import time as _time
import types as _types
import contextlib as _ctx

_APP = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'app.py')
_NAMES = ('_paint_until_finished', '_paint_sitting', '_sitting_limit_choice', '_commands_in', '_says_finished',
          '_menu_cut', '_BRUSH_CMD_RE', '_STROKE_RE', '_title_from_her_words')


def _lift():
    src = open(_APP, encoding='utf-8').read()
    tree = _ast.parse(src)
    keep = [n for n in tree.body if (isinstance(n, _ast.FunctionDef) and n.name in _NAMES)
            or (isinstance(n, _ast.Assign) and any(getattr(t, 'id', '') in _NAMES for t in n.targets))]
    mod = _types.ModuleType('app_sitting')
    class _Log:
        def __getattr__(self, k):
            return lambda *a, **kw: None
    class _J:
        def __getattr__(self, k):
            return lambda *a, **kw: None
    mod.__dict__.update(re=_re, _re_brush=_re, time=_time, threading=_th, log=_Log(), _shutting_down=False,
                        _sitting=_th.Lock(), _sitting_who=[''], cognitive_lock=_th.Lock(),
                        _astra_silent_note=lambda *a: None, _boredom_return=lambda *a: None,
                        _reply_is_hers=lambda t: bool(str(t or '').strip()), _newest_saved_file=lambda: None,
                        _save_evidence=lambda *a, **k: None, _impulse_evidence={},
                        _brush=None, _bounded_autonomy_allowed=None, brain=None, push_event=None, _impulse_done=None)
    real_import = __builtins__['__import__'] if isinstance(__builtins__, dict) else __builtins__.__import__
    def _imp(name, *a, **k):
        if name in ('paint_journal', 'brush_journal'):
            return _J()
        if name == 'paint_sight':
            return _types.SimpleNamespace(for_next_query=lambda: _ctx.nullcontext())
        return real_import(name, *a, **k)
    import builtins
    mod.__dict__['__builtins__'] = dict(vars(builtins), __import__=_imp)
    exec(compile(_ast.Module(body=keep, type_ignores=[]), _APP, 'exec'), mod.__dict__)
    return mod


app = _lift()


def _drive(monkeypatch, replies, max_rounds=3, max_strokes=4, title='t'):
    import brush_state as _bs
    state = {"open": True, "title": title, "strokes": []}
    monkeypatch.setattr(_bs, "canvas", lambda: dict(state) if state["open"] else None)
    calls, asks, done = [], [], []

    def fake_brush(*args, timeout=180):
        calls.append(tuple(str(a) for a in args))
        cmd = args[0]
        if cmd == "look":
            return "WHAT I SEE ON THE CANVAS NOW:\n  a white canvas\n\nWHAT I CAN DO NEXT:\n ..."
        if cmd == "stroke":
            state["strokes"].append(list(args[1:]))
            return "Laid it."
        if cmd == "abandon":
            state["open"] = False
            return "Canvas abandoned unsaved."
        if cmd == "save":
            state["open"] = False
            return "Saved t.png and closed the canvas."
        if cmd == "title":
            state["title"] = " ".join(args[1:])
            return "The canvas is now titled."
        return "?"

    class _Brain:
        def query_lm(self, ask, system="", temp=0.8, **kw):
            asks.append((ask, system))
            return replies[len(asks) - 1] if len(asks) <= len(replies) else "FINISHED"

    monkeypatch.setattr(app, "_brush", fake_brush)
    monkeypatch.setattr(app, "_bounded_autonomy_allowed", lambda: True)
    monkeypatch.setattr(app, "brain", _Brain())
    monkeypatch.setattr(app, "push_event", lambda kind, data: None)
    monkeypatch.setattr(app, "_impulse_done", lambda kind, outcome, ts=0.0: done.append(outcome))
    monkeypatch.setattr(pf, "save_sitting_draft", lambda now=None: "/tmp/draft.png")
    monkeypatch.setattr(pf, "set_title", lambda t: state.update(title=t) or t)
    app._paint_until_finished(title, max_rounds=max_rounds, max_strokes=max_strokes)
    return calls, asks, done, state


S = "EXECUTE_TOOL: brush.py | stroke dot {} 10 3 gold"


@pytest.mark.parametrize('choice,saved,outcome', [
    ('finish', True, 'finished'), ('draft', False, 'kept as a draft'), ('abandon', False, 'abandoned'),
    ('leave', False, 'left open'), ('hmm', False, 'left open')])
def test_stroke_bound_offers_the_choice(monkeypatch, choice, saved, outcome):
    first = "\n".join(S.format(i) for i in range(6))           # 6 written, 4 can be laid
    calls, asks, done, state = _drive(monkeypatch, [first, choice])
    assert 'round 1 of 3' in asks[0][0] and '0 of 4 strokes' in asks[0][0]
    q = asks[1][0]
    assert 'Not laid' in q and 'dot 4 10 3 gold' in q and 'dot 5 10 3 gold' in q and 'finish' in q
    assert (("save",) in calls) is saved
    assert done == [outcome]


def test_finished_is_still_her_word(monkeypatch):
    calls, asks, done, _ = _drive(monkeypatch, [S.format(1) + "\nFINISHED"])
    assert ("save",) in calls and len(asks) == 1 and done == ['finished']


def test_title_named_at_the_limit_is_used(monkeypatch):
    calls, asks, done, state = _drive(monkeypatch, [S.format(1), S.format(2), S.format(3), 'finish\nTitle: ' + ECHO],
                                      title='untitled')
    assert 'untitled' in asks[0][0] and 'brush.py | title <title>' in asks[0][0]
    assert ("save",) in calls and state['title'] == ECHO


def test_switches_off_save_at_the_bound_as_before(monkeypatch):
    for s in SW:
        monkeypatch.setenv(s, '0')
    calls, asks, done, _ = _drive(monkeypatch, ["\n".join(S.format(i) for i in range(6))])
    assert ("save",) in calls and len(asks) == 1 and 'strokes laid so far' not in asks[0][0]
