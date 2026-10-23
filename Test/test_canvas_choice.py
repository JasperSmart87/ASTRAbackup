"""ASTRA_PAINT_CANVAS_CHOICE (Wren, 20 Oct 2026). Replays the 20:01 BST case and the carried-over v9 canvas."""
import json
import os
import time

import pytest

import canvas_choice as cc
import paint_intent as pi
from astra_tools import brush

SUNSET = 'Vibrant sunset over a misty forest.'
V5 = 'Gradient Threshold Test v5'
V9 = 'Gradient Threshold Test v9'


@pytest.fixture(autouse=True)
def easel(tmp_path, monkeypatch):
    for _s in ('ASTRA_PAINT_BUDGET_FACT', 'ASTRA_PAINT_LIMIT_CHOICE', 'ASTRA_PAINT_TITLE_PARSE', 'ASTRA_PAINT_NO_CHOICE_LEAVE'):
        monkeypatch.setenv(_s, '0')   # these tests pin the behaviour before 22 Oct; test_paint_fixes_p1 covers the switches on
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
    for k in ('ASTRA_PAINT_INTENT_FIRST', 'ASTRA_PAINT_SEE_CANVAS', 'ASTRA_PAINT_CANVAS_OFFER_ON_COMPLETE'):  # 0305: pins the 2310 semantics
        monkeypatch.delenv(k, raising=False)
    cc._offered['carried'] = False
    pi._note.update(title='', intent='', at=0.0)
    return d


def _canvas(title, strokes, opened_ts):
    brush.cmd_open(['800', '600', '<placeholder>'])
    brush.cmd_stroke(['dot', '100', '100', '20', 'crimson'])
    st = brush._load()
    one = st['strokes'][0]
    st.update(title=title, strokes=[dict(one) for _ in range(strokes)], opened_ts=opened_ts)
    brush._save_state(st)
    return st


def _asker(answer, busy=False):
    asked = []
    def ask(q):
        asked.append(q)
        return answer, busy
    return ask, asked


def test_off_changes_nothing(monkeypatch):
    monkeypatch.delenv('ASTRA_PAINT_CANVAS_CHOICE')
    st = _canvas(V5, 58, 1_000_100.0)
    ask, asked = _asker('new')
    assert cc.offer_for_wish(SUNSET, ask) is None and not asked
    assert cc.solo_open(brush, st, ['512', '512', SUNSET], 'open') is None
    assert cc.carried_note(st) is None
    assert brush._load()['title'] == V5 and brush._load()['open']


def test_replay_2001_offers_the_choice_and_new_opens_the_sunset(easel, monkeypatch):
    monkeypatch.setenv('ASTRA_WISH_THIRD_PERSON', '0')   # paint_wish (23 Oct): this test keeps the earlier wording; test_paint_wish.py covers the new
    _canvas(V5, 58, 1_000_100.0)                       # opened in this run, 58 strokes, like 20:01
    ask, asked = _asker('new -- I want the sunset')
    assert cc.offer_for_wish(SUNSET, ask, lambda a: True) == 'new'
    q = asked[0]
    assert repr(V5) in q and '58 strokes' in q and SUNSET in q
    assert '(keep)' in q and '(new)' in q and ' must ' not in q.lower()
    st = brush._load()
    assert st['open'] is False and st['set_aside'] is True
    assert os.path.isfile(st['draft_path']) and os.path.isfile(st['draft_path'][:-4] + '.json')
    assert len(json.load(open(st['draft_path'][:-4] + '.json'))['strokes']) == 58      # nothing lost
    brush.cmd_open(['512', '512', SUNSET])            # what _open_and_paint does next
    now = brush._load()
    assert now['open'] and now['title'] == SUNSET and now['strokes'] == []


@pytest.mark.parametrize('answer,busy', [('keep', False), ('', False), ('<anything>', True), ('<no option word>', False)])
def test_keep_or_no_choice_keeps_todays_behaviour(answer, busy, monkeypatch):
    monkeypatch.setenv('ASTRA_CHOICE_READER', '0')   # B1 (23 Oct): an unread answer is re-asked once, then her title opens; test_b1.py covers it
    _canvas(V5, 58, 1_000_100.0)
    ask, _ = _asker(answer, busy)
    assert cc.offer_for_wish(SUNSET, ask, lambda a: True) in ('keep', None)
    st = brush._load()
    assert st['open'] and st['title'] == V5 and len(st['strokes']) == 58


def test_same_title_or_blank_canvas_is_not_asked():
    _canvas(V5, 58, 1_000_100.0)
    ask, asked = _asker('new')
    assert cc.offer_for_wish(V5, ask) is None and not asked
    _canvas(V5, 0, 1_000_100.0)
    assert cc.offer_for_wish(SUNSET, ask) is None and not asked


def test_v9_carried_over_is_offered_once_per_app_start(monkeypatch):
    monkeypatch.setenv('ASTRA_HER_CHOICE_NO_CARRY', '0')   # the carried wish, as it was before 22 Oct (switch off)
    st = _canvas(V9, 1, 999_900.0)                    # opened before this app start
    cc.remember_wish('<my latest wish>')
    note = cc.carried_note()
    assert note['facts']['open_canvas'] == V9 and note['facts']['strokes'] == 1
    assert 'carried_over' in note['facts'] and note['facts']['what I said I want'] == '<my latest wish>'
    assert cc.NEW_FLAG in note['text'] and cc.ASIDE_FLAG in note['text'] and 'stays open' in note['text']
    assert cc.carried_note() is None                  # once per app start
    cc._offered['carried'] = False
    assert 'carried_over_canvas' in cc.with_carried_note('paint', {'text': '<receipt>'})
    assert cc.with_carried_note('paint', {'text': '<receipt>'}) == {'text': '<receipt>'}
    cc._offered['carried'] = False
    assert cc.solo_block(True, '<an activity about painting>').startswith('\nMy easel (data): ')
    assert brush._load()['open'] and brush._load()['title'] == V9      # offering changes nothing


def test_carried_over_by_an_autosaved_draft(monkeypatch):
    st = _canvas(V9, 1, 1_000_100.0)                  # this run, but a draft was autosaved from it
    import paint_autosave
    monkeypatch.setattr(paint_autosave, '_load', lambda: {'path': '<draft>.png', 'opened_ts': 1_000_100.0})
    assert cc.carried_over(st)


def test_v9_put_aside_and_new_through_the_solo_open():
    st = _canvas(V9, 1, 999_900.0)
    out = cc.solo_open(brush, st, [cc.ASIDE_FLAG], 'open')
    assert out['return']['canvas'] == {'open': False} and os.path.isfile(out['return']['set_aside'])
    assert brush._load()['open'] is False
    st = _canvas(V9, 1, 999_900.0)
    out = cc.solo_open(brush, st, ['512', '512', '<my title>', cc.NEW_FLAG], 'open')
    assert out == {'args': ['512', '512', '<my title>']} and brush._load()['open'] is False


def test_solo_open_naming_another_title_gets_the_facts():
    st = _canvas(V5, 58, 1_000_100.0)
    out = cc.solo_open(brush, st, ['512', '512', SUNSET], 'open')
    r = out['return']
    assert r['already_open'] and r['choice']['facts']['open_canvas'] == V5 and SUNSET in r['text']
    assert '<my title>' in r['text'] and brush._load()['open']
    stale = _canvas(V5, 58, 999_900.0)
    assert cc.solo_open(brush, stale, ['512', '512', SUNSET], 'open') is None   # today's carry-over path saves it
    assert cc.solo_open(brush, st, ['<x>'], 'stroke') is None


def test_parse_choice():
    assert cc.parse_choice('I will keep going') == 'keep'
    assert cc.parse_choice('New, please') == 'new'
    assert cc.parse_choice('put it aside') == 'aside'
    assert cc.parse_choice('keep it? no -- new') == 'keep'
    assert cc.parse_choice('<nothing>') is None


def test_intent_words_become_her_latest_wish(monkeypatch):
    pi.title_for('Title: <my title>\n<why>')
    assert cc.latest_wish().startswith('Title: <my title>')


def test_hooks_are_in_the_staged_files():
    dt = open('daily_tools.py', encoding='utf-8-sig').read()
    app = open('app.py', encoding='utf-8-sig').read()
    ma = open('memory_agent.py', encoding='utf-8-sig').read()
    assert dt.count("__import__('canvas_choice').solo_open(") == 1
    assert app.count("__import__('canvas_choice').offer_for_wish(") == 2
    assert ma.count("__import__('canvas_choice').with_carried_note(action, result)") == 1
    assert ma.count("__import__('canvas_choice').solo_block(autonomous, user_text)") == 1


@pytest.fixture(autouse=True)
def _decision_and_journal_off(monkeypatch):
    """The 0725 switches change the reading tested here; they have their own tests."""
    monkeypatch.delenv('ASTRA_PAINT_CHOICE_PARSE_DECISION', raising=False)
    monkeypatch.delenv('ASTRA_PAINT_JOURNAL', raising=False)
