"""The instruments built after Jasper's 2026-10-03 live chat (she needs the right tools to ask the right questions): a look at a SAVED picture (brush_looks, `paint look` with no canvas open), the look kept at saving,
the word ledger (word_ledger) and the SHADOW word (the one-word verdict asked a second time with what the picture looks like; it feeds nothing and is shown to nobody). Every test uses a temp folder; no model, no
live store. Rows copied from nothing real are marked CONSTRUCTED; the save-output shape is copied from brush.cmd_save's own format string. The review of 2026-10-03 (four independent lenses) shaped several tests."""
import json
import os
import time

os.environ.setdefault('ASTRA_LOG_FILE', '0')          # app's [WANT] lines must not land in her live log when this file is run alone
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

np = pytest.importorskip('numpy')
pytest.importorskip('PIL')
from PIL import Image  # noqa: E402

import brush_looks as bl  # noqa: E402
import brush_predictor as bp  # noqa: E402
import canvas_state as cs  # noqa: E402
import impulse  # noqa: E402
import word_ledger as wl  # noqa: E402
from astra_tools import brush  # noqa: E402

_REAL_LOOK = brush._look


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    d = tmp_path / 'astra_workspace' / 'brush'
    (d / 'paintings').mkdir(parents=True)
    for mod in (bp, cs, bl, brush):
        monkeypatch.setattr(mod, '_DIR', str(d))
    monkeypatch.setattr(bp, '_MODEL', str(d / 'predictor.joblib'))
    monkeypatch.setattr(bp, '_LOCK', str(d / 'predictor.lock'))
    monkeypatch.setattr(bp, '_LOG', str(d / 'sensorimotor.jsonl'))
    monkeypatch.setattr(brush, '_STATE', str(d / 'canvas.json'))
    monkeypatch.setattr(brush, '_PNG', str(d / 'canvas.png'))
    monkeypatch.setattr(brush, '_SAVED', str(d / 'paintings'))
    monkeypatch.setattr(brush, '_ROOT', str(tmp_path))
    monkeypatch.setattr(cs, '_STATE', str(d / 'canvas_state.json'))
    monkeypatch.setattr(impulse, 'PATH', str(tmp_path / 'impulse.json'))
    monkeypatch.setattr(brush, '_look', lambda st, img=None, strict=False, note=True: '(eyes are not used in tests)')
    return d


def _picture(folder, stamp, name, colour):
    path = folder / 'paintings' / f'{stamp}_{name}.png'
    img = Image.new('RGB', (64, 64), 'white')
    for x in range(10, 40):
        img.putpixel((x, x), colour)
    img.save(path)
    return str(path)


def _saved(folder, stamp, name, colour, *, title, text='A purple curved line on the left.', saved_at=None, strokes=29):
    f = _picture(folder, stamp, name, colour)
    img = Image.open(f).convert('RGB')
    bl.note_save(bl.sha12(img), file=f, title=title, saved_at=saved_at or time.time() - 3600, strokes=strokes, text=text, ok=bool(text), measure=bl.measure_whole(img))
    return f, img


# ---------------------------------------------------------------------------------------------------------------------------------- the store
def test_pictures_are_listed_newest_last_and_chosen_by_nothing_a_number_or_words(sandbox):
    a, _ = _saved(sandbox, '20261002_234417', 'Sketching_abstract_waves', (200, 0, 0), title='Sketching abstract waves. Soft pastel blues')
    b, _ = _saved(sandbox, '20261003_145610', 'A_whimsical_fusion', (0, 0, 200), title='A whimsical fusion')
    d = str(sandbox)
    assert [os.path.basename(p['file']) for p in bl.pictures(directory=d)] == [os.path.basename(a), os.path.basename(b)]
    assert bl.choose([], d)[0]['file'] == b and bl.choose(['saved'], d)[0]['file'] == b and bl.choose(None, d)[0]['file'] == b
    assert bl.choose(['2'], d)[0]['file'] == a and bl.choose('2', d)[0]['file'] == a            # a bare string is not split into letters
    assert bl.choose(['3'], d)[0] is None and 'there is no saved picture number 3' in bl.choose(['3'], d)[1] and '1 is the newest of 2' in bl.choose(['3'], d)[1]
    assert bl.choose(['0'], d)[0] is None and bl.choose(['nothing like it'], d)[0] is None
    assert bl.choose(['Sketching abstract waves. Soft'], d)[0]['file'] == a and bl.choose(['sketching-abstract'], d)[0]['file'] == a      # punctuation and case do not matter
    assert bl.choose(['whimsical'], d)[0]['file'] == b
    assert bl.choose([2], d)[0]['file'] == a and bl.choose(2, d)[0]['file'] == a and bl.choose({'x': 1}, d)[0] is None           # a number or any other value from a model's JSON never raises
    assert bl.choose(['Sketching abstract waves. Soft pastel blues and more words she added'], d)[0]['file'] == a                   # a full title with extra words after it still means that picture


def test_one_file_per_picture_a_damaged_record_costs_one_picture_and_is_set_aside_not_overwritten(sandbox):
    a, _ = _saved(sandbox, '20261002_234417', 'A', (200, 0, 0), title='A')
    b, _ = _saved(sandbox, '20261003_145610', 'B', (0, 0, 200), title='B')
    rec = bl._record_path(a)
    assert os.path.dirname(rec) == str(sandbox / 'looks') and rec != bl._record_path(b)
    with open(rec, 'w', encoding='utf-8') as fh:
        fh.write('{ half a record')
    assert bl.load_record(a) is None and bl.load_record(b)['title'] == 'B'
    assert bl.choose([], str(sandbox))[0]['file'] == b                      # the damaged one still lists (by its file name) and the other is untouched
    img = Image.open(a).convert('RGB')
    assert bl.note_look(bl.sha12(img), 'A look made later.', file=a)
    assert bl.stored_look(a)['text'] == 'A look made later.'
    assert any('.corrupt-' in n for n in os.listdir(sandbox / 'looks')) and bl.load_record(b)['title'] == 'B'


def test_the_look_made_at_saving_is_never_pushed_out_and_the_status_says_which_kind_is_kept_without_the_text(sandbox):
    f, img = _saved(sandbox, '20261003_145610', 'A', (0, 0, 200), title='A', text='The look at saving.')
    for i in range(bl.CAP_LOOKS + 3):
        bl.note_look(bl.sha12(img), f'later look {i}', file=f)
    looks = bl.load_record(f)['looks']
    assert len(looks) == bl.CAP_LOOKS and looks[0]['source'] == 'save' and looks[-1]['text'] == f'later look {bl.CAP_LOOKS + 2}'
    assert bl.stored_look(f)['text'] == 'The look at saving.'
    assert bl.look_status(f) == {'saved': True, 'later': True, 'viewed': False}
    g, _ = _saved(sandbox, '20261003_150000', 'B', (0, 200, 0), title='B', text='')
    assert bl.look_status(g) == {'saved': False, 'later': False, 'viewed': False} and not bl.has_stored_look(g)
    bl.note_look('x', 'only later', file=g)
    assert bl.look_status(g) == {'saved': False, 'later': True, 'viewed': False} and bl.has_stored_look(g)
    assert 'text' not in json.dumps(bl.look_status(g))


def test_a_view_of_a_kept_look_is_recorded_as_a_time_only_and_capped(sandbox):
    f, _ = _saved(sandbox, '20261003_145610', 'A', (0, 0, 200), title='A', text='ZEBRA-LOOK')
    assert bl.look_status(f)['viewed'] is False
    for _ in range(bl.CAP_VIEWS + 3):
        assert bl.note_view(f)
    rec = bl.load_record(f)
    assert len(rec['views']) == bl.CAP_VIEWS and bl.look_status(f)['viewed'] is True and 'ZEBRA' not in json.dumps(rec['views']) and rec['looks'][0]['text'] == 'ZEBRA-LOOK'


def test_saving_again_replaces_the_look_held_at_saving_and_a_failed_look_does_not_leave_a_stale_one(sandbox):
    f, img = _saved(sandbox, '20261003_145610', 'A', (0, 0, 200), title='A', text='The first look.')
    bl.note_look(bl.sha12(img), 'A later look.', file=f)
    assert bl.note_save(bl.sha12(img), file=f, title='A', saved_at=time.time(), strokes=3, text='The second look.', ok=True)
    looks = bl.load_record(f)['looks']
    assert [x['source'] for x in looks] == ['save', 'later'] and looks[0]['text'] == 'The second look.'
    assert bl.note_save(bl.sha12(img), file=f, title='A', saved_at=time.time(), strokes=3, text='(no look)', ok=False)
    assert [x['source'] for x in bl.load_record(f)['looks']] == ['later']                    # the picture was overwritten: the old description is of other pixels


def test_a_record_that_cannot_be_read_for_a_reason_other_than_damage_is_never_overwritten(sandbox, monkeypatch):
    f, img = _saved(sandbox, '20261003_145610', 'A', (0, 0, 200), title='A', text='Held.')
    real = open
    path = bl._record_path(f)

    def locked(p, *a, **k):
        if str(p) == path and not (a and 'w' in str(a[0])) and 'w' not in str(k.get('mode', 'r')):
            raise PermissionError('another process has it')
        return real(p, *a, **k)
    with monkeypatch.context() as m:
        m.setattr('builtins.open', locked)
        assert bl.note_look(bl.sha12(img), 'would have replaced it', file=f) is False
        assert bl.note_view(f) is False
    assert bl.stored_look(f)['text'] == 'Held.' and not any('.corrupt-' in n for n in os.listdir(sandbox / 'looks'))


def test_a_record_with_the_wrong_types_is_repaired_field_by_field(sandbox):
    f, img = _saved(sandbox, '20261003_145610', 'A', (0, 0, 200), title='A', text='Kept.')
    with open(bl._record_path(f), 'w', encoding='utf-8') as fh:
        json.dump({'looks': [{'text': 'Kept.', 'source': 'save', 'at': 1.0}, 'junk', {'source': 'later'}], 'views': 'many', 'saved_at': 'yesterday', 'strokes': [3], 'title': 7, 'measure': 'big'}, fh)
    rec = bl.load_record(f)
    assert [x['text'] for x in rec['looks']] == ['Kept.'] and rec['views'] == [] and 'saved_at' not in rec and 'strokes' not in rec and 'title' not in rec and 'measure' not in rec
    assert bl.note_look(bl.sha12(img), 'After repair.', file=f) and bl.stored_look(f)['text'] == 'Kept.'


def test_a_record_a_writer_has_open_for_a_moment_is_retried_not_read_as_absent(sandbox, monkeypatch):
    f, _ = _saved(sandbox, '20261003_145610', 'A', (0, 0, 200), title='A', text='Held.')
    real, calls, path = open, [], bl._record_path(f)

    def flaky(p, *a, **k):
        if str(p) == path and not (a and 'w' in str(a[0])):
            calls.append(1)
            if len(calls) <= 2:
                raise PermissionError('a writer is replacing it')
        return real(p, *a, **k)
    with monkeypatch.context() as m:
        m.setattr('builtins.open', flaky)
        assert bl.load_record(f)['looks'][0]['text'] == 'Held.' and len(calls) == 3


def test_a_write_that_windows_refuses_twice_is_retried(sandbox, monkeypatch):
    f, img = _saved(sandbox, '20261003_145610', 'A', (0, 0, 200), title='A')
    real, calls = os.replace, []

    def flaky(src, dst):
        calls.append(1)
        if len(calls) <= 2 and not str(src).endswith('.corrupt'):
            raise PermissionError('a reader has the file open')
        return real(src, dst)
    monkeypatch.setattr(os, 'replace', flaky)
    assert bl.note_look(bl.sha12(img), 'kept after a retry', file=f) and len(calls) == 3
    assert bl.load_record(f)['looks'][-1]['text'] == 'kept after a retry' and bl.stored_look(f)['text'] == 'A purple curved line on the left.'


# ---------------------------------------------------------------------------------------------------------------------------------- paint look on a saved picture
def test_with_no_picture_saved_there_is_nothing_to_look_at_and_the_reply_says_so_truthfully(sandbox):
    out = brush.cmd_look([])
    assert 'No canvas is open' in out and 'no picture has been saved' in out and 'new blank canvas' in out and 'Open one before' not in out
    assert brush._look_saved_result([])[1] is False


def test_look_with_no_canvas_open_reads_the_look_kept_at_saving_with_the_measured_numbers(sandbox, monkeypatch):
    f, _ = _saved(sandbox, '20261003_145610', 'A_whimsical_fusion', (0, 0, 200), title='A whimsical fusion')
    monkeypatch.setattr(brush, '_look', Mock(side_effect=AssertionError('a kept look must not cost a new vision call')))
    out, ok = brush._look_saved_result([])
    assert ok and "'A whimsical fusion'" in out and 'A purple curved line on the left.' in out and 'the look held when it was saved' in out
    assert 'MEASURED FROM THE PIXELS' in out and 'luminance' in out and '29 stroke(s)' in out
    assert 'cannot be reopened for painting' in out and 'no word on record' in out and brush.cmd_look([]) == out
    assert bl.look_status(f)['viewed'] is True                                                       # a kept look was read: she HAS looked since saving


def test_the_word_she_gave_after_the_sitting_is_shown_and_the_shadow_word_never_is(sandbox, monkeypatch, tmp_path):
    f, _ = _saved(sandbox, '20261003_145610', 'A_whimsical_fusion', (0, 0, 200), title='A whimsical fusion', saved_at=time.time() - 20)
    wl.append({'kind': 'paint', 'outcome': 'finished', 'word': 'good', 'asked': 'q', 'said': 'Good.', 'shadow_word': 'bad', 'shadow_asked': 'q2', 'shadow_said': 'Bad.',
               'item': {'file': os.path.basename(f), 'title': 'A whimsical fusion'}}, root=str(tmp_path))
    out = brush.cmd_look([])
    assert "WHAT I SAID WHEN IT WAS SAVED: 'good'" in out and "I was told only that it ended 'finished'" in out
    assert 'bad' not in out.lower().replace('abstract', '') and 'shadow' not in out.lower() and 'asked again' not in out
    import daily_tools
    got = daily_tools.execute('paint', {'command': 'look'})
    assert 'asked again' not in got['text'] and "'bad'" not in got['text'] and 'shadow' not in got['text'].lower()


def test_only_a_finished_sitting_is_joined_to_a_picture_not_an_abandoned_one(sandbox, tmp_path):
    f, _ = _saved(sandbox, '20261003_145610', 'A', (0, 0, 200), title='A', saved_at=time.time() - 30)
    wl.append({'kind': 'paint', 'outcome': 'abandoned', 'word': 'bad', 'at': time.time()}, root=str(tmp_path))
    out = brush.cmd_look([])
    assert 'no word on record' in out                                             # the abandoned sitting's word is not the picture's


def test_a_picture_with_no_kept_look_gets_one_made_from_the_file_and_the_open_canvas_description_is_not_touched(sandbox, monkeypatch):
    f, img = _saved(sandbox, '20261003_145610', 'A_whimsical_fusion', (0, 0, 200), title='A whimsical fusion', text='')
    seen = []
    monkeypatch.setattr(brush, '_look', lambda st, img=None, strict=False, note=True: seen.append(note) or 'A blue diagonal.')
    out = brush.cmd_look([])
    assert seen == [False] and 'made now, from the saved file' in out and 'A blue diagonal.' in out
    assert bl.stored_look(f)['text'] == 'A blue diagonal.' and bl.stored_look(f)['source'] == 'later'
    seen.clear()
    again = brush.cmd_look([])                                           # the second look reads the kept one
    assert seen == [] and 'a later look at the file, made' in again and 'held when it was saved' not in again      # provenance: a look made later is never called the one held at saving


def test_the_real_look_with_note_false_neither_reads_nor_writes_the_open_canvas_description(sandbox, monkeypatch):
    client = Mock()
    client.vision.return_value = 'A blue square.'
    last, noted = Mock(return_value=('x', 'a different canvas')), Mock()
    monkeypatch.setattr(brush, 'VISION_CLIENT', client)
    monkeypatch.setattr(cs, 'last_description', last)
    monkeypatch.setattr(cs, 'note_description', noted)
    assert _REAL_LOOK({}, Image.new('RGB', (64, 64), 'blue'), strict=False, note=False) == 'A blue square.'
    last.assert_not_called()
    noted.assert_not_called()
    assert _REAL_LOOK({}, Image.new('RGB', (64, 64), 'blue')) == 'A blue square.'      # the default still notes
    noted.assert_called_once()


def test_a_look_that_could_not_be_made_is_a_failure_that_keeps_the_numbers_and_drops_the_open_canvas_boilerplate(sandbox, monkeypatch):
    f, img = _saved(sandbox, '20261003_145610', 'A_whimsical_fusion', (0, 0, 200), title='A whimsical fusion', text='')
    monkeypatch.setattr(brush, '_look', lambda st, img=None, strict=False, note=True: '(my eyes did not answer: URLError: refused. The canvas is rendered at C:\\x\\canvas.png and the stroke list below is still true.)')
    out, ok = brush._look_saved_result([])
    assert not ok and 'none could be made now: my eyes did not answer: URLError: refused' in out and 'MEASURED FROM THE PIXELS' in out
    assert out.splitlines()[0].startswith("No look could be made of the saved picture 'A whimsical fusion': my eyes did not answer: URLError: refused")       # the reason is the first line
    assert 'canvas.png' not in out and 'stroke list' not in out and 'cannot be reopened' not in out
    assert bl.stored_look(f) is None and bl.look_status(f)['viewed'] is False                          # nothing was read, so nothing was looked at
    import daily_tools
    with pytest.raises(ValueError, match='No look could be made') as e:
        daily_tools.execute('paint', {'command': 'look'})
    assert 'MEASURED FROM THE PIXELS' in str(e.value)


def test_the_painting_loops_look_asks_for_the_open_canvas_only_and_a_closed_one_is_not_a_reason_to_read_a_saved_picture(sandbox, monkeypatch):
    f, _ = _saved(sandbox, '20261003_145610', 'A', (0, 0, 200), title='A')
    monkeypatch.setattr(brush, '_look', Mock(side_effect=AssertionError('no look of any kind may be made')))
    assert brush.cmd_look(['--canvas']) == 'No canvas is open.'
    assert bl.look_status(f)['viewed'] is False and bl.load_record(f)['views'] == []                  # nothing was read or noted
    monkeypatch.setattr(brush, '_look', lambda st, img=None, strict=False, note=True: 'A blank canvas.')
    brush.cmd_open(['64', '64', 'open one'])
    assert 'Looking at the canvas as it stands' in brush.cmd_look(['--canvas'])                        # with a canvas open it is the ordinary look


def test_the_word_line_says_what_the_ledger_holds_her_reply_how_it_was_read_and_why_none_was_recorded():
    line = brush._word_line
    assert line({'word': 'good', 'said': 'Good.'}).startswith("WHAT I SAID WHEN IT WAS SAVED: 'good' (")
    assert line({'word': 'good'}).startswith("WHAT I SAID WHEN IT WAS SAVED: 'good' (")                                  # a pre-ledger row has no reply to quote
    assert "'It was nice.', recorded as 'good'" in line({'word': 'good', 'said': 'It was nice.'})
    assert "no word of mine was recorded (the reply was not mine, a stand-in)" in line({'word': '', 'said': '(not hers: a stand-in reply)'})
    assert "(the question was not asked)" in line({'word': '', 'said': '(not asked: error)'})
    assert "(my reply held none of good, flat or bad)" in line({'word': '', 'said': 'I am not sure.'})
    assert "'(no word)'" not in line({'word': '', 'said': ''})


def test_an_unreadable_picture_file_is_a_failed_look_that_names_no_folder(sandbox):
    f = str(sandbox / 'paintings' / '20261003_145610_broken.png')
    open(f, 'wb').write(b'not a png')
    out, ok = brush._look_saved_result([])
    assert not ok and 'could not be read' in out and 'broken.png' in out and str(sandbox) not in out


def test_saving_keeps_the_look_the_numbers_and_the_title(sandbox, monkeypatch):
    brush.cmd_open(['64', '64', 'a test canvas'])
    brush.cmd_stroke(['dot', '30', '30', '12', 'teal'])
    monkeypatch.setattr(brush, '_look', lambda st, img=None, strict=False, note=True: 'A teal dot in the middle.')
    out = brush.cmd_save([])
    assert out.startswith('Saved:') and 'What the finished picture looks like' in out
    pics = bl.pictures(directory=str(sandbox))
    assert len(pics) == 1 and pics[0]['title'] == 'a test canvas' and pics[0]['strokes'] == 1
    assert pics[0]['looks'][0]['text'] == 'A teal dot in the middle.' and pics[0]['looks'][0]['source'] == 'save'
    assert set(pics[0]['measure']) >= {'mean_rgb', 'std_rgb', 'coverage', 'luminance'} and bl.has_stored_look(pics[0]['file'])


def test_saving_does_not_keep_a_failure_string_as_a_look(sandbox, monkeypatch):
    brush.cmd_open(['64', '64', 'another'])
    brush.cmd_stroke(['dot', '30', '30', '12', 'teal'])
    monkeypatch.setattr(brush, '_look', lambda st, img=None, strict=False, note=True: '(The canvas is rendered, but no look was made: VISION UNAVAILABLE)')
    brush.cmd_save([])
    pics = bl.pictures(directory=str(sandbox))
    assert pics and pics[0]['looks'] == [] and pics[0]['measure']          # the numbers are kept; no look is


def test_the_paint_tool_looks_at_a_saved_picture_when_no_canvas_is_open_and_refuses_truthfully_when_there_is_none(sandbox):
    import daily_tools
    with pytest.raises(ValueError, match='no picture has been saved') as e:
        daily_tools.execute('paint', {'command': 'look'})
    assert 'Open one before looking' not in str(e.value)
    _saved(sandbox, '20261003_145610', 'A_whimsical_fusion', (0, 0, 200), title='A whimsical fusion')
    got = daily_tools.execute('paint', {'command': 'look'})
    assert 'A purple curved line on the left.' in got['text'] and got['canvas'] == {'open': False} and 'saved picture' in got['observation']
    assert 'A purple curved line' in daily_tools.execute('paint', {'command': 'look', 'args': 'whimsical'})['text']                # a bare string argument works


# ---------------------------------------------------------------------------------------------------------------------------------- the word ledger
def test_the_ledger_appends_rows_and_never_raises(tmp_path):
    assert wl.append({'kind': 'paint', 'outcome': 'finished', 'word': 'good', 'asked': 'q', 'said': 'Good.'}, root=str(tmp_path))
    assert not wl.append({'outcome': 'x'}, root=str(tmp_path)) and not wl.append('nope', root=str(tmp_path))
    assert not wl.append({'kind': 'paint'}, root=str(tmp_path / 'no' / 'such' / 'folder'))
    got = wl.rows(root=str(tmp_path), pictures=[])
    assert len(got) == 1 and got[0]['source'] == 'live' and got[0]['said'] == 'Good.' and got[0]['at'] > 0


def test_a_torn_last_line_is_not_glued_to_the_next_row_and_a_row_without_a_time_is_ignored(tmp_path):
    p = wl.path(str(tmp_path))
    with open(p, 'w', encoding='utf-8') as fh:
        fh.write('{"kind":"paint","outcome":"fin')                          # a crash in the middle of a line
    assert wl.append({'kind': 'play', 'outcome': 'won', 'word': 'good', 'at': 5.0}, root=str(tmp_path))
    with open(p, 'a', encoding='utf-8') as fh:
        fh.write('{"kind":"play","outcome":"lost","at":"never"}\n')
    got = wl.rows(root=str(tmp_path), pictures=[])
    assert [(r['kind'], r['at']) for r in got] == [('play', 5.0)]


def test_rows_before_the_ledger_come_from_impulse_history_and_are_flagged_and_not_doubled_even_after_a_slow_second_question(tmp_path):
    now = time.time()                                                     # CONSTRUCTED history in the shape impulse.json really has
    (tmp_path / 'impulse.json').write_text(json.dumps({'_born': 1, 'paint': {'history': [
        {'ts': now - 5000, 'how': 'done: finished / good', 'sample': 1.0, 'enjoy': 0.6, 'outcome': 'finished', 'word': 'good', 'body': 0.002},
        {'ts': now - 4000, 'how': 'asked: I said no', 'sample': -0.3, 'enjoy': 0.5},
        {'ts': now - 100, 'how': 'done: finished / good', 'sample': 1.0, 'enjoy': 0.67, 'outcome': 'finished', 'word': 'good'}]}}), encoding='utf-8')
    wl.append({'kind': 'paint', 'outcome': 'finished', 'word': 'good', 'asked': 'q', 'said': 'Good.', 'at': now - 100}, root=str(tmp_path))      # the live row carries impulse.json's own time
    got = wl.rows(root=str(tmp_path), pictures=[])
    assert [r['source'] for r in got] == ['impulse.json history (before the ledger)', 'live']
    assert got[0]['word'] == 'good' and got[0]['enjoy_after'] == 0.6 and 'asked' not in got[0]
    nr = wl.not_recorded(got)
    assert any('question asked' in x for x in nr) and any('outcome label alone' in x and 'FINISHED' in x for x in nr) and any('shared event id' in x for x in nr)
    assert any(x for x in nr if time.strftime('%Y') in x)                  # a date, not a raw epoch


def test_a_pre_ledger_paint_row_is_joined_to_the_picture_saved_just_before_the_word_and_a_live_row_without_a_picture_never_is(tmp_path):
    now = time.time()                                                     # CONSTRUCTED: history in impulse.json's shape, and pictures
    pics = [{'file': 'C:/x/20261003_145610_A_whimsical.png', 'title': 'A whimsical fusion', 'strokes': 29, 'saved_at': now - 2, 'looks': [{'text': 't'}]},
            {'file': 'C:/x/older.png', 'title': 'older', 'strokes': 5, 'saved_at': now - 90000, 'looks': []}]
    (tmp_path / 'impulse.json').write_text(json.dumps({'_born': 1, 'paint': {'history': [
        {'ts': now, 'how': 'done: finished / good', 'sample': 1.0, 'enjoy': 0.6, 'outcome': 'finished', 'word': 'good'},
        {'ts': now + 1, 'how': 'done: abandoned / bad', 'sample': -1.0, 'enjoy': 0.5, 'outcome': 'abandoned', 'word': 'bad'}]}}), encoding='utf-8')
    first, second = wl.rows(root=str(tmp_path), pictures=pics)
    assert first['source'].startswith('impulse.json history') and first['item']['title'] == 'A whimsical fusion' and first['item']['has_stored_look'] is True and first['item']['file'] == '20261003_145610_A_whimsical.png'
    assert 'item' not in second
    wl.append({'kind': 'paint', 'outcome': 'finished', 'word': 'bad', 'at': now + 100}, root=str(tmp_path))                   # a LIVE row with no item: the save failed and no picture was identified
    live = [r for r in wl.rows(root=str(tmp_path), pictures=[dict(p, saved_at=now + 95) for p in pics]) if r['source'] == 'live'][0]
    assert 'item' not in live


def test_the_summary_counts_words_and_compares_the_shadow_only_where_both_words_exist(tmp_path):
    rs = [{'kind': 'paint', 'outcome': 'finished', 'word': 'good', 'at': 1, 'shadow_asked': 'q', 'shadow_word': 'good'}, {'kind': 'paint', 'outcome': 'finished', 'word': 'good', 'at': 2, 'shadow_asked': 'q', 'shadow_word': 'bad'},
          {'kind': 'paint', 'outcome': 'finished', 'word': 'good', 'at': 4, 'shadow_asked': 'q', 'shadow_word': '', 'shadow_said': '(not asked: busy)'}, {'kind': 'play', 'outcome': 'lost', 'word': 'bad', 'at': 3}]
    s = wl.summary(rs)
    assert s['n'] == 4 and s['words_never_used'] == ['flat']
    assert s['shadow'] == {'attempted': 3, 'not_asked_busy_or_error': 1, 'asked': 2, 'stand_in_reply': 0, 'compared': 2, 'same_word': 1, 'different_word': 1,
                           'asked_but_not_compared_a_word_was_missing_or_unreadable': 0, 'label_only_to_with_picture': {'good>good': 1, 'good>bad': 1}}
    assert {'kind': 'paint', 'outcome': 'finished', 'word': 'good', 'n': 3} in s['by_kind_outcome_word']
    assert not any('picture was never in the question' in x for x in wl.not_recorded([r for r in rs if r.get('shadow_asked')]))      # a shadow question WAS asked of these rows
    assert any('no control arm' in x for x in wl.not_recorded([r for r in rs if r.get('shadow_asked')]))
    more = rs + [{'kind': 'paint', 'outcome': 'finished', 'word': 'good', 'at': 5, 'shadow_asked': 'q', 'shadow_word': '', 'shadow_said': '(not hers: a stand-in reply)'},
                 {'kind': 'paint', 'outcome': 'finished', 'word': 'good', 'at': 6, 'shadow_asked': 'q', 'shadow_word': '', 'shadow_said': 'A long restatement of the picture. Bad.'}]
    sh = wl.summary(more)['shadow']
    assert (sh['attempted'], sh['not_asked_busy_or_error'], sh['asked'], sh['stand_in_reply'], sh['compared'], sh['asked_but_not_compared_a_word_was_missing_or_unreadable']) == (5, 1, 4, 1, 2, 2)


def test_a_shadow_row_is_merged_into_the_row_it_belongs_to_and_an_orphan_is_flagged(tmp_path):
    root = str(tmp_path)
    wl.append({'at': 10.0, 'kind': 'paint', 'outcome': 'finished', 'word': 'good', 'asked': 'q', 'said': 'Good.'}, root=root)
    wl.append({'at': 40.0, 'kind': 'paint', 'shadow_for': 10.0, 'shadow_word': 'bad', 'shadow_asked': 'q2', 'shadow_said': 'Bad.', 'basis': {'look_text': 'x'}}, root=root)
    wl.append({'at': 90.0, 'kind': 'paint', 'shadow_for': 77.0, 'shadow_word': 'good', 'shadow_asked': 'q2', 'shadow_said': 'Good.'}, root=root)         # its first row was lost
    got = wl.rows(root=root, pictures=[])
    assert len(got) == 2 and (got[0]['word'], got[0]['shadow_word'], got[0]['basis']) == ('good', 'bad', {'look_text': 'x'}) and 'shadow_for' not in got[0]
    assert got[1].get('orphan_shadow') is True and got[1]['shadow_word'] == 'good'
    assert wl.summary(got[:1])['shadow']['compared'] == 1


def test_a_ledger_with_an_invalid_utf8_tail_still_reads_its_whole_rows(tmp_path):
    root = str(tmp_path)
    wl.append({'at': 5.0, 'kind': 'play', 'outcome': 'won', 'word': 'good'}, root=root)
    with open(wl.path(root), 'ab') as fh:
        fh.write('{"kind":"play","outcome":"lost","word":"b'.encode('utf-8') + b'\xe2\x80')                  # a crash in the middle of a multi-byte character
    assert wl.append({'at': 6.0, 'kind': 'play', 'outcome': 'lost', 'word': 'bad'}, root=root)
    assert [r['at'] for r in wl.rows(root=root, pictures=[])] == [5.0, 6.0]


def test_read_words_hands_back_rows_counts_and_what_is_not_recorded(tmp_path):
    for i in range(5):
        wl.append({'kind': 'play', 'outcome': 'won', 'word': 'good', 'at': 100 + i}, root=str(tmp_path))
    got = wl.read_words(kind='play', limit=2, root=str(tmp_path))
    assert [r['at'] for r in got['rows']] == [103, 104] and got['counts']['n'] == 5 and got['not_recorded']
    assert set(got) == {'rows', 'counts', 'not_recorded'}


# ---------------------------------------------------------------------------------------------------------------------------------- the shadow word
_SEEN = 'On the canvas you can see:\n- A **purple curved line** on the left side.\n- A **teal diagonal line** near the top.'
_SAVE_FMT = 'Saved: {path}\n29 stroke(s), 512x512.\nWhat the finished picture looks like:\n  {seen}\n\nThe canvas is closed. `open` starts a new one.'


def _out(tmp, seen=_SEEN, name='20261003_145630_A_whimsical_fusion.png'):
    """The save output of brush.cmd_save for a picture in THIS test's folder (never the live brush folder)."""
    return _SAVE_FMT.format(path=str(tmp / 'astra_workspace' / 'brush' / 'paintings' / name), seen=seen)


@pytest.fixture
def app_mod(tmp_path, monkeypatch):
    import app
    import boredom
    monkeypatch.setattr(impulse, 'PATH', str(tmp_path / 'impulse.json'))
    monkeypatch.setattr(boredom, 'PATH', str(tmp_path / 'boredom.json'))
    monkeypatch.setattr(bl, '_DIR', str(tmp_path / 'astra_workspace' / 'brush'))
    monkeypatch.setenv('ASTRA_IMPULSE', '1')
    monkeypatch.delenv('ASTRA_SHADOW_WORD', raising=False)
    events = []
    monkeypatch.setattr(app, 'push_event', lambda k, d: events.append((k, d)))
    monkeypatch.setattr(app, '_reply_is_hers', lambda s: '[CACHED' not in str(s))
    app._impulse_evidence.clear()
    asked = []

    def query_lm(q, system='', temp=0.0, **k):
        asked.append(q)
        return 'Bad.' if 'What I made' in q else 'Good.'
    monkeypatch.setattr(app, 'brain', SimpleNamespace(query_lm=query_lm))
    app._events = events
    return app, asked, tmp_path


def test_save_evidence_falls_back_to_the_save_output_and_a_failure_is_never_a_look_but_the_picture_is_still_named(app_mod):
    app, _, tmp = app_mod
    ev = app._save_evidence(_out(tmp), 'A whimsical fusion', 29, 'the stroke bound')
    assert ev['look_text'] == 'On the canvas you can see: - A purple curved line on the left side. - A teal diagonal line near the top.'
    assert ev['item']['file'] == '20261003_145630_A_whimsical_fusion.png' and ev['item']['strokes'] == 29 and ev['item']['finished_by'] == 'the stroke bound' and '*' not in ev['look_text']
    ev = app._save_evidence(_out(tmp, '(The canvas is rendered, but no look was made: VISION UNAVAILABLE)'), 't', 1)
    assert ev['look_text'] is None and ev['item']['file'] == '20261003_145630_A_whimsical_fusion.png'          # no look: the row still says which picture, and no shadow question follows
    assert app._save_evidence('nothing', 't', 1) is None


def test_save_evidence_of_real_cmd_save_output_is_read_from_the_record_so_a_garbled_pipe_changes_nothing(sandbox, monkeypatch, app_mod):
    app, _, tmp = app_mod
    monkeypatch.setattr(bl, '_DIR', str(sandbox))
    brush.cmd_open(['64', '64', 'a real one'])
    brush.cmd_stroke(['dot', '30', '30', '12', 'teal'])
    monkeypatch.setattr(brush, '_look', lambda st, img=None, strict=False, note=True: 'A teal dot in the caf\xe9 middle.')
    out = brush.cmd_save([])
    ev = app._save_evidence(out, 'a real one', 1, 'she said FINISHED')
    pic = bl.pictures(directory=str(sandbox))[0]
    rec = bl.load_record(pic['file'])
    assert ev['look_text'] == 'A teal dot in the caf\xe9 middle.' and ev['item']['saved_at'] == rec['saved_at'] and ev['look_sha12'] == rec['sha12'] and ev['item']['file'] == os.path.basename(pic['file'])
    garbled = out.replace('caf\xe9', 'caf\xc3\xa9').replace(os.path.basename(pic['file']), os.path.basename(pic['file']).replace('real', 'r\xc3\xa9al'))     # what a pipe decoded with the wrong code page looks like
    assert garbled != out
    ev2 = app._save_evidence(garbled, 'a real one', 1)
    assert ev2['look_text'] == 'A teal dot in the caf\xe9 middle.' and ev2['item']['file'] == os.path.basename(pic['file'])      # the newest picture of that folder, saved moments ago, is this one


def test_the_shadow_word_is_asked_after_everything_else_with_the_picture_stored_and_feeds_nothing(app_mod):
    app, asked, tmp = app_mod
    app._impulse_evidence['paint'] = app._save_evidence(_out(tmp), 'A whimsical fusion', 29, 'the round bound')
    app._impulse_done('paint', 'finished', time.time() - 60)
    e = impulse.load()['paint']
    assert e['last_word'] == 'good' and e['history'][-1]['word'] == 'good' and 'shadow_word' not in e['history'][-1]      # only the label-only word reached her wanting
    assert len(asked) == 2 and 'What I made' not in asked[0] and 'What I made: On the canvas you can see' in asked[1]
    assert asked[0] == 'I was painting; it ended: finished. How was it, for me: good, flat, or bad? One word.'               # the live question, byte for byte
    assert ('impulse', ) == tuple(k for k, d in app._events)[:1] and app._events[0][1]['word'] == 'good'                     # the event carries the label-only word
    r = wl.rows(root=str(tmp), pictures=[])[-1]
    assert (r['word'], r['shadow_word']) == ('good', 'bad') and r['asked'] == asked[0] and r['shadow_asked'] == asked[1] and r['said'] == 'Good.' and r['shadow_said'] == 'Bad.'
    on_disk = [json.loads(x) for x in open(wl.path(str(tmp)), encoding='utf-8').read().splitlines()]
    assert len(on_disk) == 2 and 'shadow_word' not in on_disk[0] and on_disk[1]['shadow_for'] == on_disk[0]['at'] == e['last_done']        # two rows: the shadow is its own
    assert r['at'] == e['last_done'] and r['item']['finished_by'] == 'the round bound' and r['basis']['look_source'] == 'the look held when it was saved' and not app._impulse_evidence


def test_a_slow_shadow_question_leaves_one_row_not_two(app_mod, monkeypatch):
    app, asked, tmp = app_mod
    clock = {'t': 1000.0}
    monkeypatch.setattr(time, 'time', lambda: clock['t'])
    real = app.brain.query_lm

    def slow(q, system='', temp=0.0, **k):
        if 'What I made' in q:
            clock['t'] += 30.0                                                 # the shadow question waits half a minute behind a chat turn
        return real(q, system=system, temp=temp)
    monkeypatch.setattr(app, 'brain', SimpleNamespace(query_lm=slow))
    app._impulse_evidence['paint'] = app._save_evidence(_out(tmp), 't', 1)
    app._impulse_done('paint', 'finished', 0.0)
    rows = wl.rows(root=str(tmp), pictures=[])
    assert len(rows) == 1 and rows[0]['source'] == 'live' and rows[0]['shadow_word'] == 'bad'


def test_a_shadow_reply_that_restates_the_picture_is_not_read_as_a_word_but_is_kept(app_mod, monkeypatch):
    app, asked, tmp = app_mod
    monkeypatch.setattr(app, 'brain', SimpleNamespace(query_lm=lambda q, system='', temp=0.0, **k: 'A warm blue wash with a flat teal line. Bad.' if 'What I made' in q else 'Good.'))
    app._impulse_evidence['paint'] = app._save_evidence(_out(tmp), 't', 1)
    app._impulse_done('paint', 'finished', 0.0)
    r = wl.rows(root=str(tmp), pictures=[])[-1]
    assert r['word'] == 'good' and r['shadow_word'] == '' and r['shadow_said'].startswith('A warm blue wash') and wl.summary([r])['shadow']['asked_but_not_compared_a_word_was_missing_or_unreadable'] == 1
    monkeypatch.setattr(app, 'brain', SimpleNamespace(query_lm=lambda q, system='', temp=0.0, **k: 'Bad.' if 'What I made' in q else 'Good.'))
    assert app._impulse_ask('paint', 'finished', 'a look')[0] == 'bad'


def test_a_shadow_question_that_cannot_get_the_lock_is_skipped_and_never_holds_up_the_sitting(app_mod, monkeypatch):
    app, asked, tmp = app_mod

    class Busy:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def acquire(self, timeout=None):
            return False

        def release(self):
            raise AssertionError('never acquired')
    monkeypatch.setattr(app, 'cognitive_lock', Busy())
    word, q, said = app._impulse_ask('paint', 'finished', 'a look', wait=15)
    assert (word, said) == ('', '(not asked: busy)') and asked == []


def test_a_failed_question_or_a_stand_in_reply_is_marked_and_never_becomes_a_word(app_mod, monkeypatch):
    app, asked, tmp = app_mod
    monkeypatch.setattr(app, 'brain', SimpleNamespace(query_lm=lambda q, system='', temp=0.0, **k: '[CACHED - API offline] Good.'))
    assert app._impulse_ask('paint', 'finished')[::2] == ('', '(not hers: a stand-in reply)')
    assert app._impulse_ask('paint', 'finished', 'a look')[::2] == ('', '(not hers: a stand-in reply)')

    def boom(q, system='', temp=0.0, **k):
        raise RuntimeError('model gone')
    monkeypatch.setattr(app, 'brain', SimpleNamespace(query_lm=boom))
    assert app._impulse_ask('paint', 'finished')[::2] == ('', '(not asked: error)')


def test_the_label_only_row_is_on_disk_before_the_shadow_question_is_asked(app_mod, monkeypatch):
    app, asked, tmp = app_mod
    seen = []

    def q(qq, system='', temp=0.0, **k):
        if 'What I made' in qq:
            seen.append([json.loads(x) for x in open(wl.path(str(tmp)), encoding='utf-8').read().splitlines()])       # what a restart RIGHT NOW would leave behind
            return 'Bad.'
        return 'Good.'
    monkeypatch.setattr(app, 'brain', SimpleNamespace(query_lm=q))
    app._impulse_evidence['paint'] = app._save_evidence(_out(tmp), 't', 1)
    app._impulse_done('paint', 'finished', time.time() - 60)
    assert len(seen) == 1 and len(seen[0]) == 1 and seen[0][0]['word'] == 'good' and seen[0][0]['item']['file'].endswith('A_whimsical_fusion.png') and 'shadow_word' not in seen[0][0]


def test_a_busy_lock_costs_the_shadow_word_only_never_the_sitting(app_mod, monkeypatch):
    app, asked, tmp = app_mod

    class Lock:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def acquire(self, timeout=None):
            return False                                                       # the shadow question is the only one that waits with a timeout
    monkeypatch.setattr(app, 'cognitive_lock', Lock())
    app._impulse_evidence['paint'] = app._save_evidence(_out(tmp), 't', 1)
    app._impulse_done('paint', 'finished', time.time() - 60)
    r = wl.rows(root=str(tmp), pictures=[])[-1]
    assert impulse.load()['paint']['last_word'] == 'good' and len(asked) == 1 and r['word'] == 'good' and r['shadow_word'] == '' and r['shadow_said'] == '(not asked: busy)'
    assert wl.summary([r])['shadow']['not_asked_busy_or_error'] == 1 and wl.summary([r])['shadow']['asked'] == 0


def test_a_sitting_with_no_look_still_records_which_picture_it_was(app_mod):
    app, asked, tmp = app_mod
    app._impulse_evidence['paint'] = app._save_evidence(_out(tmp, '(The canvas is rendered, but no look was made: VISION UNAVAILABLE)'), 't', 1, 'she said FINISHED')
    app._impulse_done('paint', 'finished', time.time() - 60)
    r = wl.rows(root=str(tmp), pictures=[])[-1]
    assert len(asked) == 1 and r['item']['file'].endswith('A_whimsical_fusion.png') and r['item']['finished_by'] == 'she said FINISHED' and 'shadow_asked' not in r


def _old_picture(tmp, stamp, name, age_s):
    """A saved picture in this test's folder whose record says it was saved age_s seconds ago."""
    d = tmp / 'astra_workspace' / 'brush'
    (d / 'paintings').mkdir(parents=True, exist_ok=True)
    f = str(d / 'paintings' / f'{stamp}_{name}.png')
    img = Image.new('RGB', (32, 32), 'white')
    img.save(f)
    bl.note_save(bl.sha12(img), file=f, title=name, saved_at=time.time() - age_s, strokes=2, text='A white square.', ok=True, measure=bl.measure_whole(img))
    return f


def test_a_save_output_that_was_lost_names_the_new_picture_but_a_failed_save_never_takes_an_older_one(app_mod):
    app, _, tmp = app_mod
    old = _old_picture(tmp, '20261003_140000', 'earlier', 120)                                  # saved two minutes ago, by somebody else
    assert app._save_evidence('', 't', 1, before=old) is None                                    # a failed save adds nothing: the older picture is not hers
    assert app._save_evidence('The canvas is still blank', 't', 1, before=old) is None
    new = _old_picture(tmp, '20261003_140200', 'this_one', 3)
    ev = app._save_evidence('', 't', 1, before=old)                                              # the pipe lost the output, but a picture appeared
    assert ev['item']['file'] == os.path.basename(new) and ev['look_text'] == 'A white square.'
    assert app._save_evidence('', 't', 1, before=new) is None                                    # ... and it is not new when it was already the newest


def test_a_stale_newest_picture_is_never_taken_as_this_save(app_mod):
    app, _, tmp = app_mod
    _old_picture(tmp, '20261003_130000', 'ten_minutes_ago', 600)
    assert app._save_evidence('', 't', 1) is None and app._save_evidence(_out(tmp), 't', 1)['look_text']        # nothing recent: no guess; a named path still gets its look from the output


def test_save_evidence_reads_the_look_from_real_cmd_save_output_when_the_record_is_missing(sandbox, monkeypatch, app_mod):
    app, _, tmp = app_mod
    monkeypatch.setattr(bl, '_DIR', str(sandbox))
    brush.cmd_open(['64', '64', 'no record'])
    brush.cmd_stroke(['dot', '30', '30', '12', 'teal'])
    monkeypatch.setattr(brush, '_look', lambda st, img=None, strict=False, note=True: 'A teal dot, no record.')
    out = brush.cmd_save([])                                                                      # REAL output: if its wording changes this test fails
    pic = bl.pictures(directory=str(sandbox))[0]
    os.remove(bl._record_path(pic['file']))
    ev = app._save_evidence(out, 'no record', 1)
    assert ev['look_text'] == 'A teal dot, no record.' and ev['item']['file'] == os.path.basename(pic['file'])


def test_the_pipe_to_brush_is_read_as_utf8_so_a_curly_quote_neither_garbles_nor_loses_the_output(app_mod, monkeypatch):
    app, _, _ = app_mod
    import local_runtime
    import subprocess
    seen = {}
    real_run = subprocess.run

    def fake_run(cmd, **kw):
        seen.update(kw)
        return SimpleNamespace(stdout='a \u201cquoted\u201d look', stderr='')
    monkeypatch.setattr(local_runtime, 'local_only', lambda: False)
    monkeypatch.setattr(subprocess, 'run', fake_run)
    assert app._brush('look', '--canvas') == 'a \u201cquoted\u201d look'
    assert seen['encoding'] == 'utf-8' and seen['errors'] == 'replace'
    child = real_run([__import__('sys').executable, '-c', 'import sys; sys.stdout.buffer.write("a \\u201dlook".encode("utf-8"))'], capture_output=True, text=True, encoding='utf-8', errors='replace')
    assert child.stdout == 'a \u201dlook'                                                         # the byte that cp1252 cannot decode (0x9d) arrives intact


def _drive_sitting(app, monkeypatch, tmp, replies, max_rounds=3, max_strokes=10, save_out=None):
    """Run the real _paint_sitting against scripted replies; returns the evidence the sitting handed to her word."""
    import brush_state as bs
    state = {'open': True}
    monkeypatch.setattr(bs, 'canvas', lambda: {'open': True, 'opened_ts': time.time() - 60} if state['open'] else None)
    handed = {}

    def fake_brush(*a, timeout=180):
        if a[0] == 'look':
            return 'Looking at the canvas as it stands.\n\nWHAT I SEE ON THE CANVAS NOW:\n  white'
        if a[0] == 'stroke':
            return 'Laid a line.'
        if a[0] == 'save':
            state['open'] = False
            return save_out or _out(tmp)
        return 'ok'
    asks = []

    class Brain:
        def query_lm(self, ask, system='', temp=0.8, **kw):
            asks.append(ask)
            return replies[len(asks) - 1] if len(asks) <= len(replies) else 'FINISHED'
    monkeypatch.setattr(app, '_brush', fake_brush)
    monkeypatch.setattr(app, 'brain', Brain())
    monkeypatch.setattr(app, '_impulse_done', lambda kind, outcome, since=0.0: handed.update(kind=kind, outcome=outcome, ev=dict(app._impulse_evidence.get(kind) or {})))
    app._paint_sitting('t', max_rounds=max_rounds, max_strokes=max_strokes)
    return handed


def test_the_sitting_records_why_it_ended_where_it_ended(app_mod, monkeypatch):
    app, _, tmp = app_mod
    stroke = 'EXECUTE_TOOL: brush.py | stroke line 0 0 10 10 navy'
    cases = [(['FINISHED'], {}, 'she said FINISHED'),
             (['I am thinking about the sky.'], {}, 'no usable reply (no brush line and no FINISHED)'),
             ([stroke, stroke, stroke], {'max_rounds': 3}, 'the round bound'),
             ([stroke + '\n' + stroke], {'max_strokes': 2}, 'the stroke bound'),
             ([stroke + '\nFINISHED'], {}, 'she said FINISHED')]
    for replies, kw, expect in cases:
        handed = _drive_sitting(app, monkeypatch, tmp, replies, **kw)
        assert handed['outcome'] == 'finished' and handed['ev']['item']['finished_by'] == expect, (replies, expect, handed)


@pytest.mark.parametrize('value', ['0', 'off', 'false', 'no', ' OFF ', ''])
def test_the_shadow_word_can_be_switched_off_in_every_usual_way(app_mod, monkeypatch, value):
    app, asked, tmp = app_mod
    monkeypatch.setenv('ASTRA_SHADOW_WORD', value)
    app._impulse_evidence['paint'] = app._save_evidence(_out(tmp), 't', 1)
    app._impulse_done('paint', 'finished', time.time() - 60)
    assert len(asked) == 1 and 'shadow_word' not in wl.rows(root=str(tmp), pictures=[])[-1]


def test_the_shadow_word_is_only_for_a_painting_with_a_real_look(app_mod):
    app, asked, tmp = app_mod
    app._impulse_done('paint', 'finished', time.time() - 60)                          # no evidence: no second question
    app._impulse_evidence['play'] = {'look_text': 'x'}
    app._impulse_done('play', 'won', time.time() - 60)                                # a game has no shadow word
    assert len(asked) == 2 and all('What I made' not in q for q in asked)


def test_a_ledger_that_cannot_be_written_never_costs_her_the_word_the_event_or_the_return(app_mod, monkeypatch):
    app, asked, tmp = app_mod
    import boredom
    boredom.tick(now=time.time() - 3600)
    monkeypatch.setattr(wl, 'append', Mock(side_effect=OSError('disk full')))
    app._impulse_done('play', 'lost', time.time() - 60)
    assert impulse.load()['play']['last_word'] == 'good' and impulse.load()['play']['last_outcome'] == 'lost'
    assert boredom.felt()['last_return_what'] == 'play: lost' and app._events and app._events[0][1]['word'] == 'good'
    monkeypatch.setattr(wl, 'append', lambda row, root=None: False)                  # the real function returns False instead of raising
    app._impulse_done('play', 'won', time.time() - 60)
    assert impulse.load()['play']['last_outcome'] == 'won'


def test_evidence_set_for_a_sitting_is_never_left_behind_for_a_later_one(app_mod, monkeypatch):
    app, asked, tmp = app_mod
    monkeypatch.setenv('ASTRA_IMPULSE', '0')                                            # her wanting is off: _impulse_done returns early
    app._impulse_evidence['paint'] = app._save_evidence(_out(tmp), 't', 1)
    app._impulse_done('paint', 'finished', time.time() - 60)
    assert app._impulse_evidence == {} and asked == []


def test_the_sitting_hands_the_evidence_over_in_the_right_order_and_stops_when_the_look_finds_no_open_canvas():
    import pathlib
    src = pathlib.Path(__file__).resolve().parent.parent.joinpath('app.py').read_text(encoding='utf-8')
    paint = src[src.index('def _paint_sitting('):src.index('def _read_yes_no(')]
    order = [paint.index(x) for x in ('_before = _newest_saved_file()', 'out = _brush("save")', '_finished_by = _ended', '_save_evidence(out, title, laid, _finished_by, before=_before)', '_impulse_evidence["paint"] = _ev_save', '_impulse_done("paint", "finished", _opened_ts)')]
    assert order == sorted(order) and len(set(order)) == 6
    look = paint[paint.index('seen = _brush("look", "--canvas")'):]
    guard = look[:look.index('_back = ""')]
    assert all(x in guard for x in ('"No canvas is open"', '"A SAVED PICTURE"', '"No look could be made of the saved picture"')) and 'return' in guard                 # every shape a closed canvas can answer with


# ---------------------------------------------------------------------------------------------------------------------------------- the strings that said "not looked at"
def test_the_record_of_a_painting_says_nothing_false_about_a_look_whatever_kind_is_kept(monkeypatch):
    import brush_journal
    import life_record
    now = time.time()
    art = lambda kept, since: [{'title': '"A red circle"', 'saved_at': now - 100, 'strokes': 21, 'file': 'x.png', 'exists': True, 'look_kept': kept, 'looked_since': since}]
    for kept, since, tail in ((False, False, 'no look at the saved file is kept.'), (True, False, 'looks like.'), (True, True, 'looks like.')):
        monkeypatch.setattr(brush_journal, 'recent_artworks', lambda limit=2, a=art(kept, since): a)
        got = life_record.paintings(now, root='nowhere')[0]['raw']
        assert got['facts'].endswith('Nothing here says what it ' + tail) if tail.startswith('looks') else got['facts'].endswith('Nothing here says what it looks like; ' + tail)
        assert 'look made when it was saved' not in got['facts'] and 'paint look' not in got['facts'] and (got['look_kept'], got['looked_since']) == (kept, since)


def test_the_spoken_follow_ups_claim_no_look_since_saving_only_when_none_was_made_since():
    import barks
    item = lambda since: {'tag': 'painting', 'ts': time.time() - 100, 'raw': {'title': 'A red circle', 'strokes': 21, 'looked_since': since}}
    now = time.time()
    for kind in ('show', 'how', 'subject'):
        none_since = barks.compose_followup(kind, item(False), now)
        after = barks.compose_followup(kind, item(True), now)
        assert 'I have not looked at it since I saved it.' in none_since and 'cannot' not in none_since
        assert 'since I saved it' not in after and 'cannot' not in after and "'A red circle'" in after


def test_the_flags_reach_the_records_but_the_text_of_a_look_never_reaches_a_record_or_the_prompt_block(sandbox, monkeypatch):
    import brush_journal
    import life_record
    import brush_state
    monkeypatch.setattr(brush_state, '_STATE', str(sandbox / 'canvas.json'))                  # artworks_block reads the open canvas: this test's, not hers
    f, img = _saved(sandbox, '20261003_145610', 'A_red_circle', (200, 0, 0), title='A red circle', text='ZEBRA-LOOK-TEXT in the middle', saved_at=time.time() - 50)
    row = {'id': 'abcd1234xxxx', 'origin': 'brush session', 'receipts': [{'arguments': {'action': 'brush', 'event': 'save'}, 'success': True,
                                                                          'result': {'title': 'A red circle', 'saved_at': time.time() - 50, 'strokes': 21, 'file': f, 'actor': 'x'}}]}
    import turn_journal
    monkeypatch.setattr(turn_journal, 'recent_by_origin', lambda origin, n: [row])
    works = brush_journal.recent_artworks(2)
    assert works[0]['look_kept'] is True and works[0]['looked_since'] is False
    block = brush_journal.artworks_block(2)
    assert 'look_kept' not in json.dumps(block) and 'looked_since' not in json.dumps(block)
    bl.note_look(bl.sha12(img), 'ZEBRA-LATER-LOOK', file=f)
    assert brush_journal.recent_artworks(2)[0]['looked_since'] is True
    for blob in (json.dumps(works), json.dumps(block), json.dumps(life_record.paintings(time.time(), root='nowhere'))):
        assert 'ZEBRA' not in blob


def test_reading_a_kept_look_counts_as_looking_since_saving_all_the_way_to_the_spoken_follow_up(sandbox, monkeypatch):
    import barks
    import brush_journal
    import life_record
    import turn_journal
    f, img = _saved(sandbox, '20261003_145610', 'A_red_circle', (200, 0, 0), title='A red circle', text='A red ring.', saved_at=time.time() - 50)
    row = {'id': 'abcd1234xxxx', 'origin': 'brush session', 'receipts': [{'arguments': {'action': 'brush', 'event': 'save'}, 'success': True,
                                                                          'result': {'title': 'A red circle', 'saved_at': time.time() - 50, 'strokes': 21, 'file': f, 'actor': 'x'}}]}
    monkeypatch.setattr(turn_journal, 'recent_by_origin', lambda origin, n: [row])
    assert brush_journal.recent_artworks(2)[0]['looked_since'] is False
    before = life_record.paintings(time.time(), root='nowhere')[0]
    assert 'I have not looked at it since I saved it.' in barks.compose_followup('show', before, time.time())
    brush.cmd_look([])                                                                              # she read the kept look
    assert brush_journal.recent_artworks(2)[0]['looked_since'] is True
    after = life_record.paintings(time.time(), root='nowhere')[0]
    assert after['raw']['looked_since'] is True and 'since I saved it' not in barks.compose_followup('show', after, time.time())
