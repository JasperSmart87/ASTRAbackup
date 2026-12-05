"""Painting fixes P2 (Wren, 22 Oct 2026): colours, flags in titles, save --draft, defaults, gradient area, placeholders.

Facts from the 15-22 Oct log: 217 refused strokes, among them '#darkcyan' (9), numbers in the colour's place
('400' x8), 'gradient / ellipse x1 y1 x2 y2 colour [angle]' copied from a menu; titles saved as
'--titleFibonacci_Spiral_Rhythm_Test' and 'Testing ... 20 Segments --new-canvas'; and `save --draft` on 22 Oct
saved a finished painting. Temp fixtures only.
"""
import importlib.util
import json
import os
import sys

import pytest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
pytest.importorskip("PIL")

import paint_fixes as pf          # noqa: E402
import canvas_choice as cc        # noqa: E402
import brush_plus as bpl          # noqa: E402
from astra_tools import brush     # noqa: E402

SW2 = ('ASTRA_PAINT_COLOUR_WORDS', 'ASTRA_PAINT_FLAGS_ANYWHERE', 'ASTRA_PAINT_SAVE_DRAFT',
       'ASTRA_PAINT_PLACEHOLDER_MARKS')
SW1 = ('ASTRA_PAINT_BUDGET_FACT', 'ASTRA_PAINT_LIMIT_CHOICE', 'ASTRA_PAINT_TITLE_PARSE', 'ASTRA_PAINT_NO_CHOICE_LEAVE')


@pytest.fixture(autouse=True)
def easel(tmp_path, monkeypatch):
    for s in SW1 + SW2:
        monkeypatch.delenv(s, raising=False)
    for k in ('ASTRA_PAINT_INTENT_FIRST', 'ASTRA_PAINT_SEE_CANVAS', 'ASTRA_PAINT_MULTI_SHAPE_SPLIT'):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv('ASTRA_PAINT_STROKES_PLUS', '1')
    d = tmp_path / 'brush'
    d.mkdir()
    monkeypatch.setattr(brush, '_DIR', str(d))
    monkeypatch.setattr(brush, '_STATE', str(d / 'canvas.json'))
    monkeypatch.setattr(brush, '_PNG', str(d / 'canvas.png'))
    monkeypatch.setattr(brush, '_SAVED', str(d / 'paintings'))
    monkeypatch.setattr(brush, '_look', lambda *a, **k: '(no look in tests)')
    for name in ('_sm_capture', '_sm_settle', '_write_canvas_state', '_refresh_canvas_state', '_sm_feedback'):
        if hasattr(brush, name):
            monkeypatch.setattr(brush, name, (lambda *a, **k: '') if name == '_sm_feedback' else (lambda *a, **k: None))
    import brush_predictor as bp
    monkeypatch.setattr(bp, 'log_refusal', lambda *a, **k: None)
    monkeypatch.setattr(cc, 'WISH', str(tmp_path / 'wish.json'))
    monkeypatch.setattr(cc, '_started', lambda: 1_000_000.0)
    return d


def _open(title='test', w=200, h=120):
    brush.cmd_open([str(w), str(h), title])
    return brush._load()


# ---------------------------------------------------------------- colours (gap 3)
def test_menu_has_no_32_name_palette_and_names_colours():
    st = _open()
    m = brush._menu(st)
    assert 'saddlebrown  sienna  tan  linen' not in m and 'I pick one of' not in m
    assert 'any CSS colour name' in m and '`colours`' in m and '#rrggbb' in m


def test_colours_lists_every_css_name():
    out = brush.main(['colours'])
    from PIL import ImageColor
    assert out.startswith('The {} CSS colour names'.format(len(ImageColor.colormap)))
    for n in ('rebeccapurple', 'darkcyan', 'peachpuff', 'goldenrod'):
        assert n in out
    assert brush.main(['colors']) == out


@pytest.mark.parametrize('tok,fact', [
    ('#darkcyan', "darkcyan is a CSS colour name on its own"),
    ('400', "a number in the colour's place"),
    ('<colour>', 'placeholder'),
    ('moonsilver', 'no colour called'),
])
def test_refusal_is_a_fact(tok, fact):
    e = str(brush._no_such_colour(tok))
    assert fact in e and 'any CSS colour name or a #rrggbb value' in e and '`colours`' in e
    assert 'I name one from the palette' not in e and 'I pick' not in e


def test_unknown_colour_stroke_refused_nothing_laid():
    _open()
    out = brush.main(['stroke', 'line', '1', '2', '30', '40', 'moonsilver', '3'])
    assert out.startswith('That stroke did not parse') and 'CSS colour name' in out
    assert brush._load()['strokes'] == []


# ---------------------------------------------------------------- flags (gap 4)
def test_flag_inside_one_multiword_title_arg_is_taken_out():
    out = brush.main(['open', '800', '600', 'Testing Green\u2192Blue Gradient Thresholds: 20 Segments --new-canvas'])
    assert brush._load()['title'] == 'Testing Green\u2192Blue Gradient Thresholds: 20 Segments'
    assert 'Taken out of the title' in out and '--new-canvas' in out


def test_glued_title_flag_and_flag_first():
    brush.main(['open', '512', '512', '--titleFibonacci', 'Spiral', 'Rhythm', 'Test'])
    assert brush._load()['title'] == 'Fibonacci Spiral Rhythm Test'
    brush.main(['abandon'])
    brush.main(['open', '--new-canvas', '800', '600', 'Green\u2192Blue Threshold Test: 5% Segments'])
    st = brush._load()
    assert st['title'] == 'Green\u2192Blue Threshold Test: 5% Segments' and st['width'] == 800


def test_unknown_flag_reported_and_kept_dashes_left_alone():
    out = brush.main(['open', '512', '512', 'Lone', 'tree', '--- Voice muted', '--glow'])
    assert brush._load()['title'] == 'Lone tree --- Voice muted --glow'
    assert 'Not a known option' in out and '--glow' in out and '---' not in out.split('Not a known option')[1]


def test_canvas_choice_sees_flag_inside_one_arg(monkeypatch):
    toks = ['800', '600', 'Thresholds 20 Segments --new-canvas']
    assert pf.flags_anywhere(toks, ('--new-canvas',)) == ({'--new-canvas'}, ['800', '600', 'Thresholds 20 Segments'])
    assert pf.flags_anywhere(['512', '<my title>'], ('--new-canvas',)) == (set(), ['512', '<my title>'])


def test_solo_open_flag_in_one_arg_sets_aside_work(monkeypatch, easel):
    monkeypatch.setenv('ASTRA_PAINT_CANVAS_CHOICE', '1')
    monkeypatch.setenv('ASTRA_PAINT_FLAGS_ANYWHERE', '0')
    assert cc.solo_open(brush, _open('x') or brush._load(), ['800', '600', 'New thing --new-canvas'], 'open', 1.0) != {'args': ['800', '600', 'New thing']}
    brush.main(['abandon'])
    monkeypatch.delenv('ASTRA_PAINT_FLAGS_ANYWHERE')
    _open('old one')
    brush.main(['stroke', 'dot', '10', '10', '4', 'gold'])
    st = brush._load()
    got = []
    monkeypatch.setattr(cc, 'set_aside', lambda s, why: got.append(why) or '/tmp/aside.png')
    r = cc.solo_open(brush, st, ['800', '600', 'New thing --new-canvas'], 'open', 1_000_000.0)
    assert got and r == {'args': ['800', '600', 'New thing']}


# ---------------------------------------------------------------- save --draft (gap 4)
def test_save_draft_saves_to_drafts_and_keeps_canvas(easel):
    _open('Threshold Test')
    brush.main(['stroke', 'dot', '10', '10', '4', 'gold'])
    out = brush.main(['save', '--draft'])
    st = brush._load()
    assert out.startswith('Saved as a draft, not as a finished painting') and st['open'] is True
    assert os.path.exists(st['last_draft']) and os.sep + os.path.join('drafts', 'saved') + os.sep in st['last_draft']
    assert not os.path.isdir(str(easel / 'paintings')) or not os.listdir(str(easel / 'paintings'))
    out2 = brush.main(['save', 'now'])
    assert 'not used: now' in out2 and brush._load()['open'] is False


# ---------------------------------------------------------------- defaults, gradient area, placeholders (gap 8)
def test_defaults_named_in_the_result():
    _open()
    out = brush.main(['stroke', 'line', '1', '2', '30', '40', 'teal'])
    assert 'Defaults applied (not given in the stroke): width 3 (none given).' in out
    out = brush.main(['stroke', 'line', '1', '2', '30', '40', 'teal', '5'])
    assert 'Defaults applied' not in out
    out = brush.main(['stroke', 'wash', 'linen'])
    assert 'alpha 40 of 255 (none given)' in out


def test_gradient_with_no_box_asks_for_the_area():
    _open()
    out = brush.main(['stroke', 'gradient', 'teal', 'navy'])
    assert 'needs its area' in out and 'Nothing was painted' in out and brush._load()['strokes'] == []
    out = brush.main(['stroke', 'gradient', 'linear', 'teal', 'navy', 'start=(0,50)', 'end=(200,50)'])
    assert 'needs its area' in out
    assert 'laid down' in brush.main(['stroke', 'gradient', 'teal', 'navy', 'whole'])
    assert 'laid down' in brush.main(['stroke', 'gradient', '0', '0', '100', '60', 'teal', 'navy'])
    out = brush.main(['stroke', 'gradient', 'radial', '50', '50', '30', 'gold', 'navy'])
    assert 'laid down' in out and 'area: the whole canvas' in out


@pytest.mark.parametrize('args', [
    ['gradient', '/', 'ellipse', 'x1', 'y1', 'x2', 'y2', 'colour', '[angle]'],
    ['line', 'x1', 'y1', 'x2', 'y2', 'colour', '[width]'],
    ['dot', '10', '10', '4', '<colour>'],
    ['gradient', '0', '0', '100', '60', '<colour1>', '<colour2>'],
])
def test_placeholders_refused_with_a_fact(args):
    _open()
    out = brush.main(['stroke'] + args)
    assert out.startswith('That stroke did not parse') and 'placeholder' in out and 'nothing was painted' in out
    assert brush._load()['strokes'] == []


@pytest.mark.parametrize('args', [
    ['line', '1', '2', '30', '40', 'colour', 'teal'],
    ['rect', '0', '0', '50', '50', 'teal', '[outline]'],
    ['text', '10', '40', '14', 'black', '"x1', 'y1"'],
])
def test_labels_and_words_are_not_placeholders(args):
    assert brush.placeholders_in(args) == []


def test_menu_marks_placeholders():
    m = brush._menu(_open())
    assert 'stroke line   <x1> <y1> <x2> <y2> <colour> [<width>]' in m and 'placeholder' in m
    assert 'save --draft' in m and 'gradient / text' not in m


def test_schema_marks_placeholders(monkeypatch):
    d = ('Commands: open W H title. Shapes: line x1 y1 x2 y2 colour [width]; circle x y r colour; '
         'text x y size colour "words". Colours: CSS names or #rrggbb.')
    m = pf.mark_placeholders(d)
    assert 'line <x1> <y1> <x2> <y2> <colour> [<width>]' in m and '"<words>"' in m and 'open <width> <height> <title>' in m
    monkeypatch.setenv('ASTRA_PAINT_PLACEHOLDER_MARKS', '0')
    assert pf.mark_placeholders(d) == d


# ---------------------------------------------------------------- the sitting (app.py, lifted)
_spec = importlib.util.spec_from_file_location('_p1h', os.path.join(_ROOT, 'Test', 'test_paint_fixes_p1.py'))
_p1 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_p1)
app = _p1.app


def _drive(monkeypatch, replies, max_rounds=3, max_strokes=10):
    import brush_state as _bs
    state = {"open": True, "title": "t", "strokes": []}
    monkeypatch.setattr(_bs, "canvas", lambda: dict(state) if state["open"] else None)
    calls, asks, done = [], [], []

    def fake_brush(*args, timeout=180):
        calls.append(tuple(str(a) for a in args))
        if args[0] == "look":
            return "WHAT I SEE ON THE CANVAS NOW:\n  a white canvas"
        if args[0] == "stroke":
            if 'x1' in args:
                return "That stroke did not parse: 'x1' is a placeholder"
            state["strokes"].append(list(args[1:]))
            return "Laid it."
        if args[0] == "save":
            if '--draft' in args:
                return "Saved as a draft, not as a finished painting: d.png"
            state["open"] = False
            return "Saved t.png"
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
    app._paint_until_finished("t", max_rounds=max_rounds, max_strokes=max_strokes)
    return calls, asks, done, state


D = "EXECUTE_TOOL: brush.py | save --draft"
S = "EXECUTE_TOOL: brush.py | stroke dot 10 10 3 gold"


def test_sitting_save_draft_is_a_draft_not_finishing(monkeypatch):
    calls, asks, done, state = _drive(monkeypatch, [S + "\n" + D, "FINISHED"])
    assert ("save", "--draft") in calls and len(asks) == 2
    assert 'Saved as a draft' in asks[1][0] and done == ['finished']


def test_sitting_save_draft_switch_off_is_finishing(monkeypatch):
    monkeypatch.setenv('ASTRA_PAINT_SAVE_DRAFT', '0')
    calls, asks, done, state = _drive(monkeypatch, [S + "\n" + D])
    assert ("save", "--draft") not in calls and ("save",) in calls and len(asks) == 1


def test_sitting_prompt_and_refusal_note_say_any_css_colour(monkeypatch):
    calls, asks, done, state = _drive(monkeypatch, ["EXECUTE_TOOL: brush.py | stroke line x1 y1 x2 y2 colour", "FINISHED"])
    assert pf.SYS_COLOUR in asks[0][1] and 'one I have been given' not in asks[0][1]
    assert 'brush.py | colours' in asks[1][0] and 'from the list' not in asks[1][0]


def test_sitting_colour_switch_off_is_the_old_wording(monkeypatch):
    monkeypatch.setenv('ASTRA_PAINT_COLOUR_WORDS', '0')
    calls, asks, done, state = _drive(monkeypatch, ["EXECUTE_TOOL: brush.py | stroke line x1 y1 x2 y2 colour", "FINISHED"])
    assert 'one I have been given' in asks[0][1] and 'from the list' in asks[1][0]


def test_without_draft_saves():
    assert app._says_finished(D) is True
    assert app._says_finished(pf.without_draft_saves(D)) is False
    assert pf.is_draft_save(['--draft']) and not pf.is_draft_save(['now'])


def test_solo_colours_and_save_draft(easel):
    import daily_tools
    r = daily_tools.execute('paint', {'command': 'colours'})
    assert 'CSS colour names' in r['text']
    _open('solo')
    daily_tools.execute('paint', {'command': 'stroke', 'args': ['dot', '10', '10', '4', 'gold']})
    r = daily_tools.execute('paint', {'command': 'save', 'args': ['--draft']})
    assert r['text'].startswith('Saved as a draft') and brush._load()['open'] is True
