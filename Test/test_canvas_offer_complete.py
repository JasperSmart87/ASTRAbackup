"""ASTRA_PAINT_CANVAS_OFFER_ON_COMPLETE (Wren, 21 Oct 2026). Replays 20 Oct 23:36 BST: offered, turn withdrawn, asleep."""
import time

import pytest

import canvas_choice as cc
from astra_tools import brush

V9 = 'Gradient Threshold Test v9'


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
    monkeypatch.setenv('ASTRA_PAINT_CANVAS_OFFER_ON_COMPLETE', '1')
    cc._offered.update(carried=False, pending_at=0.0)
    brush.cmd_open(['800', '300', '<placeholder>'])
    brush.cmd_stroke(['dot', '100', '100', '20', 'crimson'])
    st = brush._load()
    st.update(title=V9, opened_ts=999_900.0)          # opened before this app start: carried over
    brush._save_state(st)
    return d


def test_replay_2336_withdrawn_then_offered_again():
    first = cc.solo_block(True, '<a solo turn about painting>')
    assert V9 in first and 'carried_over' in first
    assert cc.with_carried_note('paint', {'text': '<receipt>'}) == {'text': '<receipt>'}   # once per turn
    cc.turn_ended('opportunity_withdrawn')            # 23:36:58: the turn was withdrawn, then she fell asleep
    again = cc.carried_note()
    assert again and again['facts']['open_canvas'] == V9
    cc.turn_ended('native_stop')                      # this time the turn completes
    assert cc.carried_note() is None
    assert cc._offered['carried'] is True


@pytest.mark.parametrize('end', ['incomplete', 'opportunity_withdrawn', None, 'unknown', '<anything else>'])
def test_turns_that_do_not_complete_keep_the_offer(end):
    assert cc.carried_note()
    cc.turn_ended(end)
    assert cc.carried_note()


@pytest.mark.parametrize('end', ['native_stop', 'rest_chosen', 'voice_choice_recorded'])
def test_completed_turns_use_it_up(end):
    assert cc.carried_note()
    cc.turn_ended(end)
    assert cc.carried_note() is None


def test_a_turn_that_never_reports_back_expires():
    assert cc.carried_note()
    assert cc.carried_note() is None
    cc._offered['pending_at'] = time.time() - cc.PENDING_TTL_S - 1
    assert cc.carried_note()


def test_turn_end_without_an_offer_changes_nothing():
    cc.turn_ended('native_stop')
    assert cc._offered['carried'] is False and cc.carried_note()


def test_switch_off_keeps_the_2310_behaviour(monkeypatch):
    monkeypatch.delenv('ASTRA_PAINT_CANVAS_OFFER_ON_COMPLETE')
    assert cc.carried_note()
    cc.turn_ended('opportunity_withdrawn')
    assert cc.carried_note() is None


def test_turn_ended_never_raises(monkeypatch):
    monkeypatch.setattr(cc, '_log', lambda m: (_ for _ in ()).throw(RuntimeError('<log down>')))
    cc._offered['pending_at'] = time.time()
    cc.turn_ended(object())


def test_hooks_in_staged_app():
    app = open('app.py', encoding='utf-8-sig').read()
    assert app.count("__import__('canvas_choice').turn_ended(result.get('end_reason'))") == 2
