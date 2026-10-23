"""Painting fixes P3 (Wren, 22 Oct 2026): canvases left open over a restart, failed looks, the painting note.

Facts: 6 canvases from 17-20 Oct went into paintings as '(carried over)'; in all 5 journaled sittings of 21-22 Oct
the first look was the vision model saying "can't see your image". Temp fixtures only.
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
_REAL_LOOK = brush._look

SW2 = ('ASTRA_PAINT_COLOUR_WORDS', 'ASTRA_PAINT_FLAGS_ANYWHERE', 'ASTRA_PAINT_SAVE_DRAFT',
       'ASTRA_PAINT_PLACEHOLDER_MARKS')
SW3 = ('ASTRA_PAINT_CARRY_TO_DRAFTS', 'ASTRA_PAINT_NOTE_CAP')
SW1 = ('ASTRA_PAINT_BUDGET_FACT', 'ASTRA_PAINT_LIMIT_CHOICE', 'ASTRA_PAINT_TITLE_PARSE', 'ASTRA_PAINT_NO_CHOICE_LEAVE')


@pytest.fixture(autouse=True)
def easel(tmp_path, monkeypatch):
    for s in SW1 + SW2 + SW3:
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
    monkeypatch.setattr(brush, '_real_look', _REAL_LOOK, raising=False)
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


REFUSALS = ["I can't see your image or canvas, so I cannot describe what\u2019s currently on it. Please upload the image.",
            "I can\u2019t see your image, so I cannot describe what's currently on your canvas.",
            "I can't see your image or the canvas you're describing. Please upload the image of your painting."]


# ---------------------------------------------------------------- gap 6: a failed look
@pytest.mark.parametrize('said', REFUSALS)
def test_vision_refusal_is_reported_as_no_look(monkeypatch, said):
    st = _open('look')
    brush.cmd_stroke(['dot', '50', '50', '10', 'gold'])
    noted = []
    import canvas_state
    monkeypatch.setattr(canvas_state, 'note_description', lambda *a, **k: noted.append(a))
    monkeypatch.setattr(canvas_state, 'last_description', lambda: (None, None))

    class V:
        @staticmethod
        def vision(*a, **k):
            return said
    monkeypatch.setattr(brush, 'VISION_CLIENT', V)
    out = _REAL_LOOK(brush._load())
    assert out.startswith('(The canvas is rendered, but no look was made') and 'could not see an image' in out
    assert not noted                                      # not kept as a description of these pixels
    with pytest.raises(ValueError):
        _REAL_LOOK(brush._load(), strict=True)


def test_real_description_passes_and_cached_refusal_is_not_reused(monkeypatch):
    _open('look2')
    import canvas_state
    monkeypatch.setattr(canvas_state, 'note_description', lambda *a, **k: None)
    import brush_predictor as bp
    monkeypatch.setattr(bp, 'pixels_sha256', lambda img: 'abc')
    monkeypatch.setattr(canvas_state, 'last_description', lambda: ('abc', REFUSALS[0]))

    class V:
        @staticmethod
        def vision(*a, **k):
            return 'A gold dot sits near the top left; I cannot see any other marks.'
    monkeypatch.setattr(brush, 'VISION_CLIENT', V)
    assert _REAL_LOOK(brush._load()).startswith('A gold dot')   # the cached refusal was not handed back
    assert not brush._vision_refused('A blue band; the canvas edge is plain.')


# ---------------------------------------------------------------- gap 5: canvas left open over a restart
def _stale(monkeypatch, title='Old work'):
    import daily_tools
    monkeypatch.setenv('ASTRA_PAINT_CANVAS_CHOICE', '0')
    st = _open(title)
    brush.cmd_stroke(['dot', '20', '20', '5', 'navy'])
    brush._save_state(dict(brush._load(), opened_ts=1000.0))
    monkeypatch.setattr(daily_tools, '_process_started', lambda: 2_000_000.0)
    return daily_tools


def test_carried_over_goes_to_drafts_not_paintings(monkeypatch, easel):
    dt = _stale(monkeypatch)
    r = dt.execute('paint', {'command': 'open', 'args': ['200', '120', 'Something new']})
    assert 'kept as a draft, not saved as a finished painting' in r['text'] and 'set_aside' in r['text']
    assert not (easel / 'paintings').exists() or not list((easel / 'paintings').glob('*.png'))
    assert list((easel / 'drafts' / 'set_aside').glob('Old_work_draft_*.png'))
    assert brush._load()['title'] == 'Something new' and brush._load()['open']


def test_carried_over_old_behaviour_with_switch_off(monkeypatch, easel):
    monkeypatch.setenv('ASTRA_PAINT_CARRY_TO_DRAFTS', '0')
    dt = _stale(monkeypatch)
    r = dt.execute('paint', {'command': 'open', 'args': ['200', '120', 'Something new']})
    assert 'saved as carried over' in r['text']
    assert list((easel / 'paintings').glob('*carried_over*.png'))


def test_blank_carried_over_is_still_just_closed(monkeypatch, easel):
    import daily_tools
    monkeypatch.setenv('ASTRA_PAINT_CANVAS_CHOICE', '0')
    _open('blank')
    brush._save_state(dict(brush._load(), opened_ts=1000.0))
    monkeypatch.setattr(daily_tools, '_process_started', lambda: 2_000_000.0)
    r = daily_tools.execute('paint', {'command': 'open', 'args': ['200', '120', 'Fresh']})
    assert 'was closed; nothing was on it' in r['text']


# ---------------------------------------------------------------- the note
FPW = __import__('re').compile(r"\b(I|I'm|I am|my|me)\b.*\b(want|should|need|must|will)\b|\bI (want|should|need|must)\b", __import__('re').I)
FP = __import__('re').compile(r"\b(I|I'm|my|me|myself)\b")
IMP = __import__('re').compile(r"(?m)(^|[.:]\s+|\n)(Do|Don't|Follow|Choose|Read|Answer|Either|Take|Stop|Try|Use|Run|Check|Pick|Go|Look|Ask|Put)\b")


def test_painting_note_is_read_whole_and_factual():
    import her_choice
    body = open(os.path.join(_ROOT, 'painting_note.md'), encoding='utf-8').read().strip()
    assert len(body) <= 4000
    assert 'painting_note.md' in her_choice.NOTE_FILES   # 23 Oct: painting_note_2.md comes after it
    out = her_choice.look('changes')['note']
    for name in her_choice.NOTE_FILES:
        b = open(os.path.join(_ROOT, name), encoding='utf-8').read().strip()
        assert b in out, name                             # every note whole under the 20000 cap
    assert not FPW.search(body) and not FP.search(body) and not IMP.search(body)
    for f in ('20261017_131743', '20261017_155558', '20261019_170948', '20261020_191519', '20261020_194143', '20261020_194754'):
        assert f in body
    assert 'leaving them as they are' in body


def test_note_cap_switch(monkeypatch):
    monkeypatch.setenv('ASTRA_PAINT_NOTE_CAP', '0')
    assert pf.note_cap() == 12000
    monkeypatch.delenv('ASTRA_PAINT_NOTE_CAP')
    monkeypatch.setenv('ASTRA_SELF_EDIT_OPEN', '0')   # audit A4 raises it to 28000 for audit_note.md
    assert pf.note_cap() == 20000
