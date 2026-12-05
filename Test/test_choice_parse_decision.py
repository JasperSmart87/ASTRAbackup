"""ASTRA_PAINT_CHOICE_PARSE_DECISION (Wren, 21 Oct 2026; Jasper approved 07:21 BST).

Replays her 01:04:58 BST reply on 21 Oct (turn journal row 01:04:36, 'my easel'): she listed both options,
"1. Keep the current canvas: ..." first, then decided "I’ll save the current canvas and open a fresh one".
The first-option-word reading made that KEEP; her decision was NEW."""
import os

import pytest

import canvas_choice as cc
from astra_tools import brush

V9 = 'Gradient Threshold Test v9'
WARMTH = 'Warmth in Uneven Light'
REPLY_0104 = 'The open canvas, *"Gradient Threshold Test v9"*, currently holds a single stroke: a horizontal green-to-blue gradient line with four black labels marking perceptual steps. To align this with your request, *"Warmth in Uneven Light"*, we have two clear paths:\n1. Keep the current canvas: Overwrite or layer new strokes (e.g., warm hues like *goldenrod*, *tomato*, or *sienna*) to evoke warmth, while preserving the gradient’s structure as a light source. A wash with `wash goldenrod 200` would soften the blue-green contrast and introduce warmth.\n2. Save this draft and open a new canvas: Start fresh with *"Warmth in Uneven Light"* as its title, using warm tones (e.g., *firebrick*, *olive*) and uneven lighting effects like gradients or textured strokes. Since you asked to choose between keeping or starting anew, I’ll save the current canvas and open a fresh one titled *"Warmth in Uneven Light"*, 800x300. Would you like me to begin with a warm gradient (e.g., *firebrick* fading to *gold*) or another approach? Let me know if you’d prefer to adjust the new canvas’s dimensions or add specific elements. *(I’ll proceed with saving and opening the new canvas unless you specify otherwise.)*\n\n---\nNext step: Should I save *"Gradient Threshold Test v9"* now, then open *"Warmth in Uneven Light"*? If yes, confirm a starting stroke (e.g., gradient, wash) or let me suggest one.'


@pytest.fixture(autouse=True)
def easel(tmp_path, monkeypatch):
    d = tmp_path / 'brush'
    d.mkdir()
    monkeypatch.setattr(brush, '_DIR', str(d))
    monkeypatch.setattr(brush, '_STATE', str(d / 'canvas.json'))
    monkeypatch.setattr(brush, '_PNG', str(d / 'canvas.png'))
    monkeypatch.setattr(cc, 'WISH', str(tmp_path / 'wish.json'))
    monkeypatch.setattr(cc, '_started', lambda: 1_000_000.0)
    import paint_autosave
    monkeypatch.setattr(paint_autosave, '_load', lambda: {})
    monkeypatch.setenv('ASTRA_PAINT_CANVAS_CHOICE', '1')
    monkeypatch.setenv('ASTRA_PAINT_CHOICE_PARSE_DECISION', '1')
    monkeypatch.delenv('ASTRA_PAINT_JOURNAL', raising=False)
    cc._no_choice.clear()
    cc._offered.update(carried=False, pending_at=0.0)
    brush.cmd_open(['800', '300', '<placeholder>'])
    brush.cmd_stroke(['dot', '100', '100', '20', 'crimson'])
    st = brush._load()
    st.update(title=V9, opened_ts=1_000_100.0)
    brush._save_state(st)
    return d


def _asker(answer):
    asked = []
    def ask(q):
        asked.append(q)
        return answer, False
    return ask, asked


def test_replay_0104_reply_reads_as_new():
    assert cc.parse_choice(REPLY_0104) == 'new'


def test_replay_0104_through_the_offer_sets_v9_aside():
    ask, asked = _asker(REPLY_0104)
    assert cc.offer_for_wish(WARMTH, ask, lambda a: True) == 'new'
    st = brush._load()
    assert st['open'] is False and st['set_aside'] is True and os.path.isfile(st['draft_path'])


def test_switch_off_keeps_the_old_reading(monkeypatch):
    monkeypatch.delenv('ASTRA_PAINT_CHOICE_PARSE_DECISION')
    assert cc.parse_choice(REPLY_0104) == 'keep'          # the bug, unchanged with the switch off


@pytest.mark.parametrize('answer,want', [
    ("I'll keep working on this one; the gradient still needs warmth.", 'keep'),
    ('I choose keep.', 'keep'),
    ('KEEP', 'keep'),
    ("Let’s continue with the gradient.", 'keep'),
    ('**NEW**', 'new'),
    ('I choose new.', 'new'),
    ('<thinking about it>\nChoice: new', 'new'),
    ("I'll keep it. Actually no: I'll save it and open a new canvas.", 'new'),   # the last decision wins
    ("I'll save this and open a new canvas.\nChoice: KEEP", 'keep'),
    ("I'll put it aside.", 'aside'),
])
def test_clear_decisions(answer, want):
    assert cc.parse_choice(answer) == want


@pytest.mark.parametrize('answer', [
    '1. Keep the current canvas: layer warm strokes over the gradient.\n'
    '2. Save this draft and open a new canvas: start fresh with warm tones.\n'
    '3. Put it aside: close it without saving a picture.',
    '- keep: carry on with v9\n- new: a fresh canvas',
    "I'll keep it. Or should I start new instead?",
    'Keep or new? Which would you like?',
    "I'll save it and open a new one -- is that all right?",
    '<no option word at all>',
    '',
])
def test_options_only_or_question_back_is_no_choice(answer):
    assert cc.parse_choice(answer) is None


def test_no_choice_keeps_canvas_and_is_offered_again_once():
    ask, asked = _asker('1. Keep the current canvas: more warmth.\n2. Save this draft and open a new canvas: fresh.')
    assert cc.offer_for_wish(WARMTH, ask, lambda a: True) is None
    st = brush._load()
    assert st['open'] and st['title'] == V9                 # today's behaviour: the open canvas carries on
    assert cc.offer_for_wish(WARMTH, ask, lambda a: True) is None
    assert len(asked) == 2                                   # offered again next time, once
    assert cc.offer_for_wish(WARMTH, ask, lambda a: True) is None
    assert len(asked) == 2                                   # not repeatedly
    assert brush._load()['open']


def test_no_choice_does_not_use_up_the_carried_offer(monkeypatch):
    monkeypatch.setenv('ASTRA_PAINT_CANVAS_OFFER_ON_COMPLETE', '1')
    st = brush._load()
    st['opened_ts'] = 999_900.0                              # carried over a restart
    brush._save_state(st)
    assert cc.carried_note()
    ask, _ = _asker('Should I keep it or start new?')
    assert cc.offer_for_wish(WARMTH, ask, lambda a: True) is None
    assert cc._offered['carried'] is False                   # not used up by a no-choice answer
    cc.turn_ended('incomplete')
    assert cc.carried_note()                                 # still offered at her next turn


def test_hooks_are_in_the_staged_files():
    src = open('canvas_choice.py', encoding='utf-8-sig').read()
    assert "if _decision_on():\n        return parse_decision(answer)" in src
