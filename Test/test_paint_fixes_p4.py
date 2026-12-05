"""Painting fixes P4 (Wren, 22 Oct 2026): a draft keeps the name she gives it; the turn-end copy says who
made it and gives her the options; a quiet turn's round budget is said as a fact.

Facts from the live run of 22 Oct 22:22-22:38 BST: `save --draft --title Threshold_Region_5pct` saved the draft
under the canvas title and reported "Not used: --title, Threshold_Region_5pct"; at 22:38:23 she saved her own
draft of 8 strokes and at 22:38:28 the turn-end autosave copied the same 8 strokes again; the next turn's line
said "was not saved by me". Temp fixtures only.
"""
import json
import os
import sys

import pytest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
pytest.importorskip("PIL")

from astra_tools import brush     # noqa: E402
import paint_autosave as pa       # noqa: E402
import solo_budget_fact as sbf    # noqa: E402


@pytest.fixture(autouse=True)
def easel(tmp_path, monkeypatch):
    for k in ('ASTRA_PAINT_AUTOSAVE_FACTS', 'ASTRA_SOLO_BUDGET_FACT', 'ASTRA_DRAFT_NOTEBOOK_LINK'):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv('ASTRA_PAINT_AUTOSAVE', '1')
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
    monkeypatch.setattr(pa, 'STATE', str(tmp_path / 'paint_drafts.json'))
    return d


def _canvas(title='Green\u2192Blue Threshold Test: 5% Segments', strokes=2):
    brush.cmd_open(['200', '120', title])
    for i in range(strokes):
        brush.cmd_stroke(['dot', str(20 + 10 * i), '20', '3', 'red'])
    return brush._load()


def _saved(d):
    p = d / 'drafts' / 'saved'
    return sorted(f for f in os.listdir(p) if f.endswith('.png')) if p.exists() else []


# ---------------------------------------------------------------- (1) the draft keeps her name
def test_draft_takes_her_title_as_on_22_oct(easel):
    _canvas()
    out = brush.cmd_save(['--draft', '--title', 'Threshold_Region_5pct'])
    files = _saved(easel)
    assert len(files) == 1 and files[0].endswith('_Threshold_Region_5pct.png'), files
    assert 'Not used' not in out
    assert "named 'Threshold_Region_5pct', as I gave it" in out
    st = brush._load()
    assert st['open'] and st['title'] == 'Green\u2192Blue Threshold Test: 5% Segments'   # canvas title unchanged
    assert st['last_draft_title'] == 'Threshold_Region_5pct'
    rec = json.load(open(os.path.join(easel, 'drafts', 'saved', files[0][:-4] + '.json'), encoding='utf-8'))
    assert rec['draft_title'] == 'Threshold_Region_5pct'


@pytest.mark.parametrize('args,name', [
    (['--draft', '--title', 'Threshold', 'Region', '5%'], 'Threshold Region 5%'),
    (['--title=First pass', '--draft'], 'First pass'),
    (['--draft', '--name', '"Quiet', 'blue"'], 'Quiet blue'),
    (['--draft', '--title', '**Edge of green**'], 'Edge of green'),
])
def test_draft_name_forms(easel, args, name):
    _canvas()
    out = brush.cmd_save(args)
    assert 'named {!r}'.format(name) in out, out
    assert brush._load()['open']


def test_other_words_still_reported_and_named_draft_keeps_them_apart(easel):
    _canvas()
    out = brush.cmd_save(['--draft', '--title', 'A', '--loud'])
    assert "named 'A'" in out and 'Not used: --loud.' in out


def test_title_without_words_gives_the_form(easel):
    _canvas()
    out = brush.cmd_save(['--draft', '--title'])
    assert 'save --draft --title <name>' in out
    assert _saved(easel)[0].endswith('_GreenBlue_Threshold_Test_5_Segments.png')


def test_plain_draft_unchanged(easel):
    _canvas()
    out = brush.cmd_save(['--draft'])
    assert 'Not used' not in out and 'named' not in out
    assert _saved(easel)[0].endswith('_GreenBlue_Threshold_Test_5_Segments.png')


def test_finished_save_unchanged(easel):
    _canvas()
    out = brush.cmd_save(['--title', 'X'])
    assert out.startswith('Saved:') and 'not used: --title, X' in out
    assert not brush._load()['open']


def test_menu_shows_the_named_form(easel):
    _canvas()
    assert 'save --draft --title <name>' in brush.cmd_status([])


# ---------------------------------------------------------------- (2) the turn-end copy
def _root_drafts(d):
    p = d / 'drafts'
    return sorted(f for f in os.listdir(p) if f.endswith('.png')) if p.exists() else []


def test_no_second_copy_when_her_draft_holds_the_strokes(easel):
    _canvas(strokes=8)
    brush.cmd_save(['--draft'])
    assert pa.after_turn() == ''
    assert _root_drafts(easel) == []
    rec = json.load(open(pa.STATE, encoding='utf-8'))
    assert rec['covered_by_mine'] and rec['path'] == ''
    line = pa.next_fact()
    assert 'My own draft from' in line and 'the code made no copy' in line
    assert 'not saved by me' not in line
    assert 'Options, all mine' in line


def test_copy_when_strokes_changed_after_her_draft(easel):
    _canvas(strokes=4)
    brush.cmd_save(['--draft'])
    brush.cmd_stroke(['dot', '90', '90', '3', 'blue'])
    path = pa.after_turn()
    assert path and os.path.exists(path)
    line = pa.next_fact()
    assert 'the code made a draft copy of it then, not me' in line
    assert 'My own latest draft of it is' in line
    assert 'save --draft --title <name>' in line and 'abandon' in line and 'leave it open' in line


def test_copy_without_any_draft_of_hers(easel):
    _canvas(strokes=3)
    assert pa.after_turn()
    line = pa.next_fact()
    assert 'not me' in line and 'My own latest draft' not in line


def test_old_canvas_draft_is_not_counted_as_hers(easel):
    _canvas(strokes=2)
    brush.cmd_save(['--draft'])
    brush.cmd_abandon([])
    _canvas(title='New one', strokes=2)
    st = brush._load()
    assert not pa._hers_covers(st)
    assert pa.after_turn()


def test_no_options_once_canvas_is_closed(easel):
    _canvas(strokes=3)
    pa.after_turn()
    brush.cmd_abandon([])
    line = pa.next_fact()
    assert 'not me' in line and 'Options' not in line


def test_wrapup_fact_both_ways(easel):
    _canvas(strokes=3)
    w = pa.wrapup_fact()
    assert 'the code makes a draft copy' in w and 'stays open' in w
    brush.cmd_save(['--draft'])
    w = pa.wrapup_fact()
    assert 'no copy is made when this turn ends' in w


def test_switch_off_is_the_old_behaviour(easel, monkeypatch):
    monkeypatch.setenv('ASTRA_PAINT_AUTOSAVE_FACTS', '0')
    _canvas(strokes=8)
    brush.cmd_save(['--draft'])
    path = pa.after_turn()
    assert path and os.path.exists(path)        # the duplicate copy, as on 22 Oct 22:38
    line = pa.next_fact()
    assert 'was not saved by me' in line
    assert 'otherwise a draft copy is made when this turn ends' in (_canvas(strokes=1) and pa.wrapup_fact())


def test_carried_over_not_set_by_a_covered_record(easel):
    import canvas_choice as cc
    _canvas(strokes=2)
    brush.cmd_save(['--draft'])
    pa.after_turn()
    assert not cc.carried_over(brush._load(), started=0.0)


def test_sitting_draft_counts_as_hers(easel):
    import paint_fixes as pf
    _canvas(strokes=3)
    pf.save_sitting_draft()
    assert pa._hers_covers(brush._load())


# ---------------------------------------------------------------- (4) solo budget fact
TOOLS = ('finish_task', 'update_activity', 'set_activity_review', 'read_activity')


def test_budget_fact_says_rounds_wrapup_and_options():
    s = sbf.line(1, 8, True, TOOLS)
    assert 'action round 1 of 8; 8 left, counting this one' in s
    assert 'After round 8 comes one wrap-up round in which only finish_task, update_activity' in s
    assert 'Options at any round' in s
    for steer in ('Keep the step small', 'Do not start another investigation', 'save now instead'):
        assert steer not in s
    assert 'This is my last action round.' in sbf.line(8, 8, True, TOOLS)
    assert 'the turn ends' in sbf.line(2, 4, False)


def test_budget_switch(monkeypatch):
    assert sbf.on()
    monkeypatch.setenv('ASTRA_SOLO_BUDGET_FACT', '0')
    assert not sbf.on()


def test_memory_agent_uses_the_fact_and_keeps_old_text_for_switch_off():
    src = open(os.path.join(_ROOT, 'memory_agent.py'), encoding='utf-8').read()
    assert "import solo_budget_fact as _sbf" in src
    assert "if remaining <= 3 and not _budget_fact:" in src
    assert "remaining <= 2 and not _budget_fact:" in src
    assert "This bounded opportunity has {remaining} action rounds remaining. " in src


def test_shutdown_copy_says_shutdown_and_who(easel, monkeypatch):
    monkeypatch.setenv('ASTRA_PAINT_AUTOSAVE_ON_SHUTDOWN', '1')
    _canvas(strokes=1)
    path = pa.on_shutdown()
    line = pa.next_fact()
    assert path and path in line and 'when I was shut down' in line and 'not me' in line
    assert 'It is not saved as a finished painting.' in line


def test_no_repeat_copy_of_unchanged_canvas_as_at_2250(easel):
    # live 22:45 and 22:50: a free-choice turn with no paint call still copied the same 14 strokes again
    _canvas(strokes=3)
    first = pa.after_turn()
    assert first and pa.next_fact()
    assert pa.after_turn() == ''
    assert len(_root_drafts(easel)) == 1
    assert pa.next_fact() == ''
    brush.cmd_stroke(['dot', '50', '50', '3', 'green'])
    import time as _t
    assert pa.after_turn(now=_t.time() + 120) and len(_root_drafts(easel)) == 2


def test_repeat_copy_kept_with_switch_off(easel, monkeypatch):
    monkeypatch.setenv('ASTRA_PAINT_AUTOSAVE_FACTS', '0')
    _canvas(strokes=3)
    assert pa.after_turn()
    import time as _t
    p2 = pa.after_turn(now=_t.time() + 120)
    assert p2 and len(_root_drafts(easel)) == 2
