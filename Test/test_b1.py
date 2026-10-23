"""Bundle B1 (Wren, 23 Oct 2026): her answers honoured, last-did reader, paint turns in tiredness, inspiration pool 2,
prompt log. Each switch on (default) and off. Box only, on copies."""
import json
import os
import time

import pytest

import canvas_choice as cc
import her_answer as ha
import impulse
import inspiration as insp
import last_did
import paint_intent as pi
import prompt_log
import solo_choice as sc
from astra_tools import brush

HERE = os.path.dirname(os.path.abspath(__file__))
EASEL8 = os.path.join(HERE, 'fixtures', 'b1_easel8.json')
SW = ('ASTRA_CHOICE_READER', 'ASTRA_CHOICE_READER_URGE', 'ASTRA_HONOUR_NAMED_TITLE', 'ASTRA_LAST_DID_READER',
      'ASTRA_TIRED_PAINT_TURNS', 'ASTRA_TIRED_KIND_STATE', 'ASTRA_INSPIRE_POOL2', 'ASTRA_PROMPT_LOG', 'ASTRA_INSPIRE_OWN_LABEL')


@pytest.fixture(autouse=True)
def box(tmp_path, monkeypatch):
    for s in SW:
        monkeypatch.delenv(s, raising=False)
    d = tmp_path / 'brush'
    (d / 'paintings').mkdir(parents=True)
    monkeypatch.setattr(brush, '_DIR', str(d))
    monkeypatch.setattr(brush, '_STATE', str(d / 'canvas.json'))
    monkeypatch.setattr(brush, '_PNG', str(d / 'canvas.png'))
    monkeypatch.setattr(cc, 'WISH', str(tmp_path / 'wish.json'))
    monkeypatch.setattr(cc, '_started', lambda: 1_000_000.0)
    import paint_autosave
    monkeypatch.setattr(paint_autosave, '_load', lambda: {})
    monkeypatch.setenv('ASTRA_PAINT_CANVAS_CHOICE', '1')
    monkeypatch.setattr(ha, 'TITLES', str(tmp_path / 'her_titles.jsonl'))
    monkeypatch.setattr(ha, 'LOG', str(tmp_path / 'her_answers.jsonl'))
    monkeypatch.setattr(impulse, 'PATH', str(tmp_path / 'impulse.json'))
    monkeypatch.setattr(insp, 'OFFERED', str(tmp_path / 'offered.json'))
    monkeypatch.setattr(insp, 'OFFERED2', str(tmp_path / 'offered2.json'))
    monkeypatch.setattr(prompt_log, 'DIR', str(tmp_path / 'prompts'))
    monkeypatch.setattr(sc, 'STATE', str(tmp_path / 'satiation.json'))
    cc._offered['carried'] = False
    cc._no_choice.clear()
    pi._note.update(title='', intent='', at=0.0)
    return tmp_path


def _canvas(title, strokes=2, opened_ts=1_000_100.0):
    brush.cmd_open(['800', '600', '<placeholder>'])
    brush.cmd_stroke(['dot', '100', '100', '20', 'crimson'])
    st = brush._load()
    one = st['strokes'][0]
    st.update(title=title, strokes=[dict(one) for _ in range(strokes)], opened_ts=opened_ts)
    brush._save_state(st)
    return st


def _asker(*answers):
    asked = []
    seq = list(answers)

    def ask(q):
        asked.append(q)
        return (seq.pop(0) if seq else ''), False
    return ask, asked


def _titles(box):
    p = box / 'her_titles.jsonl'
    return [json.loads(l)['title'] for l in p.read_text(encoding='utf-8').splitlines()] if p.exists() else []


# ------------------------------------------------------------------ P1 reader
@pytest.mark.parametrize('answer,want', [
    ('keep', 'keep'), ('New', 'new'), ('**Nothing**', 'nothing'), ('new.', 'new'), ('KEEP', 'keep'),
    ("I'll go with new.", 'new'), ('Keep working on it.', 'keep'), ('Neither, thanks.', 'nothing'),
    ('1. keep\n2. new\nI choose new.', 'new'), ('Title: Shattered Horizon', 'new'),
    ('Keep, or maybe new.', 'mixed'), ('What would you like to do?', None), ('', None),
    ('The canvas has two strokes of green.', None)])
def test_reader_reads_any_way_she_answers(answer, want):
    r = ha.easel(answer, 'Gradient Fade Test', 'The Unreachable Tide')
    assert ('mixed' if r['mixed'] else r['choice']) == want


def test_reader_never_reads_an_option_list_as_a_pick():
    for o in json.load(open(EASEL8, encoding='utf-8')):
        r = ha.easel(o['answer'], o['canvas'], o['wish'])
        assert r['choice'] is None, o['answer'][:80]


def test_reask_is_minimal_and_neutral():
    q = ha.reask_text({'how': 'x'}, ('keep', 'new', 'nothing'))
    assert q == 'keep, new or nothing? One word.'
    assert ha.reask_text({}, ('yes', 'no')) == 'yes or no? One word.'


def test_one_word_private_ask_new_opens_her_title(box):
    _canvas('Threshold Test: Green→Blue Gradient')
    ask, asked = _asker('new')
    assert cc.offer_for_wish('What the Tide Still Holds', ask, lambda a: True) == 'new'
    assert len(asked) == 1 and cc.chosen_title() == 'What the Tide Still Holds'
    assert brush._load()['set_aside'] is True
    assert 'What the Tide Still Holds' in _titles(box)


def test_new_with_her_own_title_uses_it(box):
    _canvas('Rhythm-Shift Experiment')
    ask, _ = _asker('New — Fractured Light')
    assert cc.offer_for_wish('Fractured Light Through Broken Branches', ask, lambda a: True) == 'new'
    assert cc.chosen_title() == 'Fractured Light'
    assert _titles(box) == ['Fractured Light Through Broken Branches', 'Fractured Light']


def test_keep_is_honoured(box):
    _canvas('Subtle Colour-Shift')
    ask, asked = _asker('keep')
    assert cc.offer_for_wish('The Weight of Light', ask, lambda a: True) == 'keep'
    assert brush._load()['open'] and len(asked) == 1 and cc.chosen_title() == ''


def test_nothing_is_honoured(box):
    _canvas('Subtle Colour-Shift')
    ask, asked = _asker('nothing')
    assert cc.offer_for_wish('The Weight of Light', ask, lambda a: True) == 'leave'
    assert brush._load()['open'] and len(asked) == 1


def test_unread_answer_one_reask_then_her_answer(box, monkeypatch):
    monkeypatch.setenv('ASTRA_CHOICE_ASK_UNTIL_CLEAR', '0')   # audit C1 changes the re-ask text; see test_audit_pkg
    _canvas('Subtle Colour-Shift')
    ask, asked = _asker('Your options are:\n1. Keep working\n2. New canvas titled "The Unreachable Tide"\nWhat would you like?', 'keep')
    assert cc.offer_for_wish('The Unreachable Tide', ask, lambda a: True) == 'keep'
    assert len(asked) == 2 and asked[1] == 'keep, new or nothing? One word.'


def test_mixed_one_reask(box):
    _canvas('Subtle Colour-Shift')
    ask, asked = _asker('Keep, or maybe new.', 'new')
    assert cc.offer_for_wish('The Unreachable Tide', ask, lambda a: True) == 'new'
    assert len(asked) == 2 and cc.chosen_title() == 'The Unreachable Tide'


def test_still_unread_after_reask_her_named_title_opens(box):
    _canvas('Subtle Colour-Shift')
    ask, asked = _asker('1. keep\n2. new', 'Which would you prefer?')
    assert cc.offer_for_wish('The Unreachable Tide', ask, lambda a: True) == 'new'
    assert len(asked) == 2 and cc.chosen_title() == 'The Unreachable Tide'
    st = brush._load()
    assert st['set_aside'] is True     # saved as a draft, not deleted
    log = [json.loads(l) for l in (box / 'her_answers.jsonl').read_text(encoding='utf-8').splitlines()]
    assert 'opens' in log[-1]['outcome']


def test_honour_off_leaves_the_easel(box, monkeypatch):
    monkeypatch.setenv('ASTRA_HONOUR_NAMED_TITLE', '0')
    monkeypatch.setenv('ASTRA_PAINT_NO_CHOICE_LEAVE', '1')
    _canvas('Subtle Colour-Shift')
    ask, asked = _asker('1. keep\n2. new', '')
    assert cc.offer_for_wish('The Unreachable Tide', ask, lambda a: True) == 'leave'
    assert brush._load()['open'] and len(asked) == 2
    assert 'The Unreachable Tide' in _titles(box)   # her title is still kept


def test_reader_off_is_the_old_reading(box, monkeypatch):
    monkeypatch.setenv('ASTRA_CHOICE_READER', '0')
    monkeypatch.setenv('ASTRA_PAINT_NO_CHOICE_LEAVE', '1')
    _canvas('Subtle Colour-Shift')
    ask, asked = _asker('Your options are:\n1. Keep working\n2. New')
    out = cc.offer_for_wish('The Unreachable Tide', ask, lambda a: True)
    assert len(asked) == 1 and out in ('leave', 'keep', None)
    assert not (box / 'her_titles.jsonl').exists()


def test_replay_the_8_overnight_answers(box):
    """22-23 Oct: 8 easel answers; each listed the options and picked none. Now: one re-ask each; with no answer to
    the re-ask (unknown live), the title she named opens. With a one-word answer, that answer."""
    rows = json.load(open(EASEL8, encoding='utf-8'))
    assert len(rows) == 8
    for o in rows:
        cc._no_choice.clear()
        _canvas(o['canvas'])
        ask, asked = _asker(o['answer'], '')
        assert cc.offer_for_wish(o['wish'], ask, lambda a: True) == 'new'
        assert len(asked) == 2 and cc.chosen_title() == o['wish']
    assert [t for t in _titles(box)] == [o['wish'] for o in rows]


def test_urge_reader():
    assert ha.urge('My answer is yes.')[0] is True
    assert ha.urge('Not now.')[0] is False
    assert ha.urge('I am not sure.')[0] is None
    assert ha.urge('I will simulate opening a canvas for your instructions')[0] is None   # the 17 Sep case stays unread


# ------------------------------------------------------------------ P2 last did
def test_last_did_takes_the_newest(box):
    now = time.time()
    e = {'last_done': now - 18 * 3600, 'last_painted': now - 60 * 4, 'last_painted_how': 'solo stroke'}
    r = last_did.last('paint', e, now, brush_dir=str(box / 'brush'))
    assert r['source'] == 'impulse.last_painted' and r['how'] == 'solo stroke'
    (box / 'brush' / 'paint_journal.jsonl').write_text(json.dumps(
        {'kind': 'solo turn', 'began': now - 30, 'calls': [{'at': now - 20, 'command': 'stroke'}]}) + '\n', encoding='utf-8')
    r = last_did.last('paint', e, now, brush_dir=str(box / 'brush'))
    assert r['source'] == 'paint_journal' and r['how'] == 'solo stroke'
    assert last_did.ago(r['at'], now) == 'just now'
    assert last_did.last('play', {'last_done': now - 600}, now)['source'] == 'impulse.last_done'


def test_look_urges_not_18h(box, monkeypatch):
    import her_choice
    now = time.time()
    d = impulse._load()
    impulse._ensure(d, 'paint')
    d['paint'].update(last_done=now - 18 * 3600, last_painted=now - 120, last_painted_how='solo stroke', urge=0.1, samples=9)
    impulse._save(d)
    monkeypatch.setattr(last_did, '_brush_dir', lambda: str(box / 'brush'))
    row = next(r for r in her_choice.look_urges()['measures'] if r['kind'] == 'paint')
    assert '18' not in str(row['last']) and row['last_how'] == 'solo stroke'
    monkeypatch.setenv('ASTRA_LAST_DID_READER', '0')
    row = next(r for r in her_choice.look_urges()['measures'] if r['kind'] == 'paint')
    assert 'last_how' not in row


# ------------------------------------------------------------------ P4-lite
def _row(at, origin, cmds, title='Gradient Threshold Test'):
    rc = [{'arguments': {'action': 'paint', 'command': c, 'args': ['800', '400', title] if c == 'open' else []}} for c in cmds]
    return {'at': at, 'origin': origin, 'request': '', 'receipts': rc}


def test_free_turns_spent_painting_count_as_painting(monkeypatch):
    monkeypatch.setattr(sc, 'paint_sittings', lambda now, hours=36, path=None: [])
    now = time.time()
    rows = [_row(now - 3600 * i, sc.FREE, ['open', 'stroke'] if i % 2 == 0 else ['stroke']) for i in range(1, 7)]
    turns = sc.history(now, rows=rows)
    assert all(t['kind'] == 'paint' and t['family'] for t in turns)
    item = {'id': 'g', 'title': 'Gradient Threshold Test notebook'}
    on = sc.tiredness(item, turns, now)['kind_tired']
    monkeypatch.setenv('ASTRA_TIRED_PAINT_TURNS', '0')
    off = sc.tiredness(item, sc.history(now, rows=rows), now)['kind_tired']
    assert on > 0.3 and off == 0.0


def test_satiation_keeps_kinds_when_no_activity_is_eligible(box, monkeypatch):
    monkeypatch.setattr(sc, 'paint_sittings', lambda now, hours=36, path=None: [])
    now = time.time()
    rows = [_row(now - 1800 * i, sc.FREE, ['open', 'stroke']) for i in range(1, 5)]

    class Space:
        candidates = {}
    sc.tire(Space(), now, turns=sc.history(now, rows=rows), items={})
    st = json.loads((box / 'satiation.json').read_text(encoding='utf-8'))
    assert st['activities'] == [] and st['kinds'] and st['kinds'][0]['kind_tired'] > 0.2
    monkeypatch.setenv('ASTRA_TIRED_KIND_STATE', '0')
    sc.tire(Space(), now, turns=[], items={})
    assert 'kinds' not in json.loads((box / 'satiation.json').read_text(encoding='utf-8'))


# ------------------------------------------------------------------ inspiration pool 2
def _world(base, now):
    (base / 'diary.jsonl').write_text('\n'.join(json.dumps({'date': time.strftime('%Y-%m-%d', time.localtime(now - d * 86400)),
                                                             'at': now - d * 86400, 'text': f'I walked by the water on day {d}.'})
                                                 for d in range(1, 30)) + '\n', encoding='utf-8')
    g = base / 'astra_workspace' / 'brush' / 'paintings'
    g.mkdir(parents=True)
    for i, n in enumerate(['Soft_firelight_ghost_fingers_on_velvet', 'Softness_of_listening', 'untitled']):
        p = g / f'20260901_20052{i}_{n}.png'
        p.write_bytes(b'x')
        os.utime(p, (now - (20 + i) * 86400,) * 2)


def test_pool2_does_not_run_dry_and_labels_her_own_words(box, monkeypatch):
    monkeypatch.setattr(insp, '_hab', lambda t, n: 0.0)
    now = time.time()
    _world(box, now)
    counts = []
    for w in range(12):          # every 30 min for 6 h
        t = now + w * 1800
        txt = insp.window('free', now=t, base=str(box), rng=__import__('random').Random(w))
        lines = [l for l in txt.splitlines() if l.startswith('- ')]
        counts.append(len(lines))
        assert txt.rstrip().endswith('Nothing is a fine answer too.')
        for l in lines:
            if 'diary' in l:
                assert l.startswith('- From my diary, ') and 'I walked by the water' in l   # verbatim, hers
            assert 'untitled' not in l.lower()
    assert min(counts) >= 1


def test_pool2_fades_on_repetition(box, monkeypatch):
    monkeypatch.setattr(insp, '_hab', lambda t, n: 0.0)
    now = time.time()
    it = {'key': 'k', 'src': 'hers', 'at': now, 'text': 'x'}
    w0 = insp.weight2(it, now, [])
    w1 = insp.weight2(it, now, [now - 60])
    w2 = insp.weight2(it, now, [now - 60, now - 120])
    assert w0 > w1 > w2 > 0
    assert insp.weight2(it, now, [now - 48 * 3600]) > 0.99 * w0


def test_pool2_her_label_switch(box, monkeypatch):
    monkeypatch.setenv('ASTRA_INSPIRE_OWN_LABEL', 'her')
    now = time.time()
    _world(box, now)
    assert any(i['text'].startswith('From her diary') for i in insp.pool2(now, str(box)))


def test_pool2_off_is_the_old_pool(box, monkeypatch):
    monkeypatch.setenv('ASTRA_INSPIRE_POOL2', '0')
    now = time.time()
    _world(box, now)
    insp.window('free', now=now, base=str(box))
    assert not (box / 'offered2.json').exists()


# ------------------------------------------------------------------ P0 prompt log
SECRETS = ['sk-proj-ABCDEFGHIJKLMNOPQRSTUVWX123456', 'ghp_' + 'a' * 36, 'xoxb-1234567890-abcdefghij',
           'AKIAABCDEFGHIJKLMNOP', 'MTA' + 'x' * 23 + '.Gabcde.' + 'y' * 30, 'Bearer abcdefghijklmnopqrstuvwxyz',
           'password=hunter2hunter2', '"api_key": "abc123abc123"']


def test_prompt_log_records_and_redacts(box):
    msgs = [{'role': 'system', 'content': 'You are Astra.'},
            {'role': 'user', 'content': 'Easel facts. ' + ' '.join(SECRETS)},
            {'role': 'user', 'content': [{'type': 'image_url', 'image_url': {'url': 'data:image/png;base64,' + 'A' * 500}}]}]
    with prompt_log.asking('my easel'):
        prompt_log.record('query', msgs, ptype='chat', model='m')
    prompt_log.record('query_tools', msgs, tools=[{'type': 'function', 'function': {'name': 'paint'}}])
    raw = (box / 'prompts' / 'prompts.jsonl').read_text(encoding='utf-8')
    for s in ('ABCDEFGHIJKLMNOPQRSTUVWX123456', 'a' * 36, 'abcdefghij', 'AKIAABCDEFGHIJKLMNOP', 'y' * 30,
              'abcdefghijklmnopqrstuvwxyz', 'hunter2', 'abc123abc123', 'A' * 100):
        assert s not in raw
    recs = [json.loads(l) for l in raw.splitlines()]
    assert recs[0]['ask'] == 'my easel' and recs[1]['ask'] is None
    assert recs[1]['tools']['names'] == ['paint'] and 'Easel facts.' in recs[0]['messages'][1]['content']
    assert (box / 'prompts' / 'system_prompts.jsonl').exists()


def test_prompt_log_rotates_and_off(box, monkeypatch):
    monkeypatch.setenv('ASTRA_PROMPT_LOG_MB', '1')
    big = [{'role': 'user', 'content': 'word ' * 60000}]
    for _ in range(30):
        prompt_log.record('query', big)
    files = sorted(os.listdir(box / 'prompts'))
    assert 'prompts.jsonl.5' in files and 'prompts.jsonl.6' not in files
    assert all(os.path.getsize(box / 'prompts' / f) < 1_700_000 for f in files)
    monkeypatch.setenv('ASTRA_PROMPT_LOG', '0')
    assert prompt_log.record('query', big) is None


def test_prompt_log_never_raises(box, monkeypatch):
    monkeypatch.setattr(prompt_log, 'DIR', '/proc/no/such/dir')
    assert prompt_log.record('query', [{'role': 'user', 'content': 'x'}]) is None


def test_painting_note_3_short_third_person_read_whole_within_cap():
    import re, her_choice
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    body = open(os.path.join(root, 'painting_note_3.md'), encoding='utf-8').read().strip()
    assert 'painting_note_3.md' in her_choice.NOTE_FILES and len(body) <= 300   # audit A4 adds audit_note.md after it
    out = her_choice.look('changes')['note']
    assert len(out) <= __import__('paint_fixes').note_cap() and body in out
    assert not re.search(r"\b(I|I'm|my|me|myself|you|your)\b", body)
