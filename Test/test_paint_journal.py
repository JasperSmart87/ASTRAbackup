"""ASTRA_PAINT_JOURNAL (Wren, 21 Oct 2026; Jasper approved 07:21 BST): one JSONL record per paint session."""
import glob
import json
import os

import pytest

import canvas_choice as cc
import paint_journal as pj
from astra_tools import brush

KEYS = {'kind', 'title', 'began', 'rounds', 'wish', 'facts_shown', 'choice', 'end_reason', 'save', 'how_was_it'}


@pytest.fixture(autouse=True)
def easel(tmp_path, monkeypatch):
    d = tmp_path / 'brush'
    d.mkdir()
    monkeypatch.setattr(brush, '_DIR', str(d))
    monkeypatch.setattr(cc, 'WISH', str(tmp_path / 'wish.json'))
    monkeypatch.setenv('ASTRA_PAINT_JOURNAL', '1')
    monkeypatch.setenv('ASTRA_PAINT_CANVAS_CHOICE', '1')
    pj._pre.clear(); pj._sit.clear(); pj._solo.clear()
    yield d
    if pj._timer[0] is not None:
        pj._timer[0].cancel()


def _records(d):
    p = d / 'paint_journal.jsonl'
    return [json.loads(x) for x in p.read_text(encoding='utf-8').splitlines()] if p.exists() else []


def _sitting(wish='<her wish>'):
    pj.note_wish(wish)
    pj.note_facts({'mood': '<mood>', 'last conversation': '<conversation>'}, '<the question>')
    pj.note_choice('<offer>', '<reply>', 'new', 'decision')
    pj.sitting_begin('<title>')
    pj.note_image(True, 384, 384, where='sitting')
    pj.sitting_round(1, '<look description>', 'EXECUTE_TOOL: brush.py | stroke wash goldenrod 200\n'
                                               'EXECUTE_TOOL: brush.py | stroke dot 1 2 3 nocolour')
    pj.sitting_refused('stroke dot 1 2 3 nocolour', 'I do not have a colour called nocolour')


def test_off_writes_nothing(easel, monkeypatch):
    monkeypatch.delenv('ASTRA_PAINT_JOURNAL')
    _sitting()
    pj.sitting_saved('<title>', 1, 'saved_to: x.png', 'she said FINISHED')
    pj.word('paint', 'good', 'good', False); pj.word('paint', 'good', 'good', True)
    assert not _records(easel)


def test_one_record_per_sitting_with_all_parts(easel):
    _sitting()
    pj.sitting_saved('<title>', 1, 'saved_to: <png>', 'she said FINISHED')
    pj.word('paint', 'good', '<first word reply>', shadow=False)
    assert not _records(easel)                       # waits for both words
    pj.word('paint', 'flat', '<shadow word reply>', shadow=True)
    recs = _records(easel)
    assert len(recs) == 1
    r = recs[0]
    assert KEYS <= set(r)
    assert r['end_reason'] == 'she said FINISHED' and r['choice']['parsed'] == 'new'
    rd = r['rounds'][0]
    assert rd['image'] == {'attached': True, 'size': [384, 384], 'where': 'sitting', 'why_not': None}
    assert rd['commands'] == ['stroke wash goldenrod 200', 'stroke dot 1 2 3 nocolour']
    assert rd['refused'][0]['command'].startswith('stroke dot') and rd['look_description'] == '<look description>'
    assert r['how_was_it']['first']['word'] == 'good' and r['how_was_it']['shadow']['word'] == 'flat'


def test_interrupted_sitting_is_written_at_the_next_session(easel):
    _sitting()
    pj.sitting_ended('interrupted')
    pj.sitting_begin('<next>')
    assert _records(easel)[0]['end_reason'] == 'interrupted'


def test_fields_capped_and_no_images_or_secrets(easel):
    secret = 'sk-' + 'A1b2C3d4' * 4
    _sitting(wish='w' * 2500 + ' data:image/png;base64,' + 'A' * 5000 + ' ' + secret)
    pj.sitting_saved('<title>', 1, 'x' * 9000, 'the stroke bound')
    pj.word('paint', 'bad', 'bad', False); pj.word('paint', 'bad', 'bad', True)
    line = (easel / 'paint_journal.jsonl').read_text(encoding='utf-8')
    r = json.loads(line)
    assert len(r['wish']) <= 2001 and len(r['save']) <= 601
    assert 'base64' not in line and secret not in line


def test_solo_turn_record(easel):
    pj.solo_call('paint', {'command': 'look', 'args': []}, {'text': '<what the canvas looks like>'}, '<her words>')
    pj.note_image(True, 512, 512, where='solo')
    pj.solo_call('paint', {'command': 'save', 'args': []}, {'text': 'saved_to: <png>'}, '<more words>')
    pj.solo_call('search', {'q': '<not paint>'}, {'text': '<ignored>'}, '')
    pj.solo_turn_end('native_stop')
    r = _records(easel)[0]
    assert r['kind'] == 'solo turn' and r['end_reason'] == 'native_stop' and len(r['calls']) == 2
    assert r['calls'][0]['look_description'] == '<what the canvas looks like>'
    assert r['calls'][0]['image_next_call']['size'] == [512, 512] and r['save'].startswith('saved_to')
    pj.solo_turn_end('native_stop')
    assert len(_records(easel)) == 1                  # a turn with no paint call writes nothing


def test_rotation_renames_never_deletes(easel, monkeypatch):
    monkeypatch.setattr(pj, 'ROTATE_BYTES', 1000)
    p = easel / 'paint_journal.jsonl'
    p.write_text('x' * 1200, encoding='utf-8')
    pj._write({'kind': 'a'})
    assert (easel / 'paint_journal.jsonl.1').read_text(encoding='utf-8') == 'x' * 1200
    p.write_text('y' * 1200, encoding='utf-8')
    pj._write({'kind': 'b'})
    names = sorted(os.path.basename(x) for x in glob.glob(str(easel / 'paint_journal*')))
    assert len(names) == 3 and 'paint_journal.jsonl.1' in names
    assert json.loads(p.read_text(encoding='utf-8'))['kind'] == 'b'


def test_wish_limit_raised_to_2000_only_with_the_journal(easel, monkeypatch):
    cc.remember_wish('w' * 2500)
    assert len(json.load(open(cc.WISH, encoding='utf-8'))['wish']) == 2000
    monkeypatch.delenv('ASTRA_PAINT_JOURNAL')
    cc.remember_wish('v' * 2500)
    assert len(json.load(open(cc.WISH, encoding='utf-8'))['wish']) == 300


def test_journal_is_not_read_into_prompts():
    users = [f for f in glob.glob('*.py') + glob.glob('astra_tools/*.py')
             if 'paint_journal.jsonl' in open(f, encoding='utf-8', errors='ignore').read()]
    assert users == ['paint_journal.py']


def test_hooks_are_in_the_staged_files():
    app = open('app.py', encoding='utf-8-sig').read()
    for h in ('sitting_begin(title)', 'sitting_round(_round, seen, reply)', 'sitting_refused(', 'sitting_saved(title, laid, out, _finished_by)',
              "sitting_ended('abandoned')", "sitting_ended('interrupted')", 'word(kind, w, said, shadow=True)', 'word(kind, w, said, shadow=False)'):
        assert app.count("__import__('paint_journal')." + h) == 1, h
    assert app.count("__import__('paint_journal').solo_turn_end(") == 2
    assert open('memory_agent.py', encoding='utf-8-sig').read().count("__import__('paint_journal').solo_call(") == 1
    assert open('paint_sight.py', encoding='utf-8-sig').read().count('_journal(') == 5
