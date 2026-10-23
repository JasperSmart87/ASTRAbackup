"""paint_wish.py (Wren, 23 Oct 2026): the painting-wish loop of 22-23 Oct. Each switch on (default) and off."""
import json
import os
import re
import time

import pytest

import canvas_choice as cc
import her_choice
import impulse
import paint_intent as pi
import paint_wish as pw
import people
from astra_tools import brush

SW = ('ASTRA_WISH_LAST_PAINTED', 'ASTRA_WISH_THIRD_PERSON', 'ASTRA_WISH_BACKOFF', 'ASTRA_CARRIED_OVER_RUN',
      'ASTRA_EASEL_PRIVATE_ASK', 'ASTRA_INTERNAL_NOT_PEOPLE')
_FIRST = re.compile(r"\b(I|I'm|I've|my|me|myself|Do I)\b")


@pytest.fixture(autouse=True)
def box(tmp_path, monkeypatch):
    for s in SW:
        monkeypatch.delenv(s, raising=False)
    monkeypatch.setattr(impulse, 'PATH', str(tmp_path / 'impulse.json'))
    impulse.reset_for_tests() if hasattr(impulse, 'reset_for_tests') else None
    d = tmp_path / 'brush'
    (d / 'paintings').mkdir(parents=True)
    monkeypatch.setattr(pw, '_paintings_dir', lambda: str(d / 'paintings'))
    monkeypatch.setattr(brush, '_DIR', str(d))
    monkeypatch.setattr(brush, '_STATE', str(d / 'canvas.json'))
    monkeypatch.setattr(brush, '_PNG', str(d / 'canvas.png'))
    monkeypatch.setattr(cc, 'WISH', str(tmp_path / 'wish.json'))
    monkeypatch.setattr(cc, '_started', lambda: 1_000_000.0)
    monkeypatch.setattr(people, 'STATE_PATH', str(tmp_path / 'people.json'))
    monkeypatch.setenv('ASTRA_PAINT_CANVAS_CHOICE', '1')
    pw.reset_backoff()
    return d


def _entry(**kw):
    d = impulse._load()
    impulse._ensure(d, 'paint')
    d['paint'].update(kw)
    impulse._save(d)


# ---------------------------------------------------------------- (a)
def test_a_solo_stroke_counts_as_painting_and_meets_the_urge():
    now = time.time()
    _entry(last_done=now - 9 * 3600, last_word='good', urge=1.0, samples=5)
    before = impulse.load()['paint']['enjoy']
    pw.note_solo_paint('stroke')
    e = impulse.load()['paint']
    assert e['urge'] == 0.0 and now - 5 < e['last_painted'] <= time.time() + 1
    assert e['enjoy'] == before and e['last_done'] == pytest.approx(now - 9 * 3600)   # no enjoyment invented
    assert 'Last time: 0 min ago' in impulse._plain('paint', 0.8, e, {}, time.time()) or \
        'Last time: just now' in impulse._plain('paint', 0.8, e, {}, time.time()) or \
        ' ago' in impulse._plain('paint', 0.8, e, {}, time.time())
    line = impulse._plain('paint', 0.8, e, {}, time.time())
    assert 'her word for it then' not in line
    assert 'her word after the last easel sitting (9 h ago): good' in line   # the word stays with the sitting it came from


def test_a_finished_picture_on_disk_counts(box):
    now = time.time()
    _entry(last_done=now - 11 * 3600, urge=1.0, samples=5)
    p = box / 'paintings' / 'x.png'
    p.write_bytes(b'png')
    os.utime(p, (now - 2 * 3600, now - 2 * 3600))
    line = impulse._plain('paint', 1.0, impulse.load()['paint'], {}, now)
    assert '11 h' not in line and '2 h' in line


def test_a_off_is_the_old_age(box, monkeypatch):
    monkeypatch.setenv('ASTRA_WISH_LAST_PAINTED', '0')
    now = time.time()
    _entry(last_done=now - 11 * 3600, urge=1.0, samples=5)
    (box / 'paintings' / 'x.png').write_bytes(b'png')
    assert pw.note_solo_paint('stroke') is None
    assert impulse.load()['paint']['urge'] == 1.0
    assert '11 h' in impulse._plain('paint', 1.0, impulse.load()['paint'], {}, now)


def test_a_only_stroke_and_save():
    _entry(urge=1.0, samples=5)
    for c in ('status', 'look', 'open', 'consider', 'undo'):
        assert pw.note_solo_paint(c) is None
    assert impulse.load()['paint']['urge'] == 1.0


# ---------------------------------------------------------------- (b)
def test_b_the_ask_has_no_first_person_want(monkeypatch):
    _entry(last_done=time.time() - 3600, last_word='good', samples=5, urge=1.0)
    q = impulse.ask_text('paint', {})
    assert 'Do I want' not in q and 'I answer' not in q and not _FIRST.search(q)
    assert 'Options: paint now, or not now' in q and q.endswith('Her answer: yes or no.')
    for kind in ('play', 'discord'):
        assert 'Do I want' not in impulse.ask_text(kind, {})


def test_b_paint_ask_third_person(monkeypatch):
    monkeypatch.setattr(__import__('inspiration'), 'window', lambda where: '')
    q = pi.impulse_question()
    assert q.startswith(pw.PAINT_ASK) and 'look_at_myself' in q
    assert 'What do I want' not in q and not _FIRST.search(q.replace('look_at_myself', ''))
    monkeypatch.setattr(__import__('inspiration'), 'window',
                        lambda where: '\nSome things in my world lately (from my records, not suggestions):\n- x\nNothing is a fine answer too.\n')
    q = pi.impulse_question()
    assert 'her world lately (from her records' in q and 'my world' not in q


def test_b_label_and_off(monkeypatch):
    assert pw.label() == '[urge measure] '
    monkeypatch.setenv('ASTRA_WISH_THIRD_PERSON', '0')
    assert pw.label() == '[my wanting] '
    assert impulse.ask_text('paint', {}).endswith('Do I want to paint now? I answer with just yes or no.')
    monkeypatch.setattr(__import__('inspiration'), 'window', lambda where: '')
    assert pi.impulse_question().startswith(her_choice.PAINT_ASK)


def test_b_inspiration_skips_the_new_label():
    src = open(__import__('inspiration').__file__, encoding='utf-8').read()
    assert "'[urge measure]'" in src


# ---------------------------------------------------------------- (c)
def test_c_unmet_yes_settles_and_backs_off():
    _entry(urge=1.0, samples=5, enjoy=0.66)
    assert pw.gap_s(45) == 45 * 60
    gaps = []
    for _ in range(5):
        pw.unmet_yes('paint')
        gaps.append(pw.gap_s(45) / 60)
    assert gaps == [90, 180, 360, 360, 360]
    e = impulse.load()['paint']
    assert e['urge'] == 0.0 and not e.get('settled') and e['enjoy'] == 0.66   # no 'no' recorded
    pw.note_solo_paint('save')
    assert pw.gap_s(45) == 45 * 60


def test_c_is_unmet_reads_the_easel_results():
    assert pw.is_unmet("yes, but the easel: No choice was read about the open canvas")
    assert pw.is_unmet('yes, then no answer for what')
    assert not pw.is_unmet("painting 'Shattered Horizon'") and not pw.is_unmet('no')


def test_c_off(monkeypatch):
    monkeypatch.setenv('ASTRA_WISH_BACKOFF', '0')
    _entry(urge=1.0, samples=5)
    assert pw.unmet_yes('paint') is None and pw.gap_s(45) == 45 * 60
    assert impulse.load()['paint']['urge'] == 1.0


# ---------------------------------------------------------------- (d)
def _canvas(title, strokes, opened_ts):
    brush.cmd_open(['800', '600', '<placeholder>'])
    brush.cmd_stroke(['dot', '100', '100', '20', 'crimson'])
    st = brush._load()
    one = st['strokes'][0]
    st.update(title=title, strokes=[dict(one) for _ in range(strokes)], opened_ts=opened_ts)
    brush._save_state(st)
    return st


def test_d_autosave_in_this_run_is_not_carried_over(monkeypatch):
    import paint_autosave
    st = _canvas('Shift Test', 2, 1_000_500.0)
    monkeypatch.setattr(paint_autosave, '_load', lambda: {'path': 'x.png', 'opened_ts': 1_000_500.0, 'at': 1_000_900.0})
    assert cc.carried_over(st, 1_000_000.0) is False
    monkeypatch.setattr(paint_autosave, '_load', lambda: {'path': 'x.png', 'opened_ts': 1_000_500.0, 'at': 999_000.0})
    assert cc.carried_over(st, 1_000_000.0)
    old = _canvas('Old', 2, 999_000.0)
    assert cc.carried_over(old, 1_000_000.0)


def test_d_off_keeps_the_old_reading(monkeypatch):
    import paint_autosave
    monkeypatch.setenv('ASTRA_CARRIED_OVER_RUN', '0')
    st = _canvas('Shift Test', 2, 1_000_500.0)
    monkeypatch.setattr(paint_autosave, '_load', lambda: {'path': 'x.png', 'opened_ts': 1_000_500.0, 'at': 1_000_900.0})
    assert cc.carried_over(st, 1_000_000.0)


# ---------------------------------------------------------------- (e)
def test_e_easel_question_is_third_person_with_one_word(monkeypatch):
    import paint_autosave
    monkeypatch.setattr(paint_autosave, '_load', lambda: {})
    _canvas('Subtle Colour-Shift: Green to Blue Test', 1, 1_000_500.0)
    asked = []
    out = cc.offer_for_wish('The Unreachable Tide', lambda q: (asked.append(q) or ('new', False)), lambda a: True)
    q = asked[0]
    assert 'What I said I want' not in q and 'I can keep' not in q and not _FIRST.search(q)
    assert 'opened at' in q and 'in this run' in q and 'carried over' not in q
    assert 'Her answer: one word, keep, new or nothing.' in q
    assert out == 'new' and not brush._load().get('open')   # set aside as a draft: nothing deleted


def test_e_one_word_answers_read(monkeypatch):
    for a, want in (('new', 'new'), ('Keep.', 'keep'), ('nothing', None)):
        monkeypatch.setenv('ASTRA_PAINT_CHOICE_PARSE_DECISION', '1')
        assert cc.parse_choice(a) == want
        monkeypatch.setenv('ASTRA_PAINT_CHOICE_PARSE_DECISION', '0')
        assert cc.parse_choice(a) == want


def test_e_easel_asks_privately():
    assert pw.private_speaker('my wanting') and pw.private_speaker('my easel')
    assert not pw.private_speaker('Jasper') and not pw.private_speaker('the game table')
    src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'app.py'), encoding='utf-8').read()
    i = src.index('def _ask_her(')
    assert "__import__('paint_wish').private_speaker(speaker)" in src[i:i + 2500]


def test_e_off(monkeypatch):
    monkeypatch.setenv('ASTRA_EASEL_PRIVATE_ASK', '0')
    assert not pw.private_speaker('my easel') and pw.private_speaker('my wanting')
    monkeypatch.setenv('ASTRA_WISH_THIRD_PERSON', '0')
    import paint_autosave
    monkeypatch.setattr(paint_autosave, '_load', lambda: {})
    st = _canvas('X', 1, 1_000_500.0)
    assert 'What I said I want' in cc.question(st, 'T')


# ---------------------------------------------------------------- Fix 2
def test_internal_asker_is_never_a_new_person():
    d = {}
    e = people._ensure(d, 'my easel')
    assert e['kind'] == 'system'
    assert 'kind' not in people._ensure(d, 'Jasper')
    import people_folders
    assert not people_folders.is_person('my easel', e)


def test_existing_entry_is_left_alone():
    d = {'my easel': {'name': 'my easel', 'kind': 'person', 'facts': []}}
    assert people._ensure(d, 'my easel')['kind'] == 'person'


def test_fix2_off(monkeypatch):
    monkeypatch.setenv('ASTRA_INTERNAL_NOT_PEOPLE', '0')
    assert 'kind' not in people._ensure({}, 'my easel')


# ---------------------------------------------------------------- interests (her tool, no switch)
def test_interests_error_says_what_came_and_that_nothing_changed():
    import interests
    with pytest.raises(ValueError) as e:
        interests.tool('set_state', identity='42491107', revision=2, state='active', evidence_steps=[], activity_id='3867a735')
    m = str(e.value)
    assert m.startswith('set_state is missing reflection.') and 'Nothing was changed.' in m
    assert "activity_id ('3867a735') is read only by link_project" in m
    with pytest.raises(ValueError) as e:
        interests.tool('review', identity='5640264e', revision=1, evidence_steps=[], activity_id='none')
    m = str(e.value)
    assert 'missing reflection, evidence_steps' in m and 'evidence_steps came as an empty list.' in m
    assert 'link_project' not in m.split('Example:')[0]


def test_painting_note_2_is_read_whole_third_person_and_without_imperatives():
    import re, her_choice
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    body = open(os.path.join(root, 'painting_note_2.md'), encoding='utf-8').read().strip()
    assert 'painting_note_2.md' in her_choice.NOTE_FILES and len(body) <= 4000   # B1 (23 Oct) adds painting_note_3.md after it
    out = her_choice.look('changes')['note']
    for name in her_choice.NOTE_FILES:
        assert open(os.path.join(root, name), encoding='utf-8').read().strip() in out, name
    u = re.sub(r'"[^"]*"', '""', body)   # a quoted name is a name
    assert not re.search(r"\b(I|I'm|my|me|myself)\b", u)
    assert not re.search(r"(?m)(^|[.:]\s+|\n)(Do|Don't|Follow|Choose|Read|Answer|Either|Take|Stop|Try|Use|Run|Check|Pick|Go|Look|Ask|Put)\b", u)
    assert 'key-0d884acdd62f' in body and "Jasper's decision" in ' '.join(body.split())
