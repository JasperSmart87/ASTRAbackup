"""Reappraisal R2 + R1 wording follow-ups (Wren, 22 Oct 2026). Box-only; reappraise state/log isolated by conftest."""
import json
import os
import re

import pytest

import activities
import continuity
import inspiration_steps
import reappraise as rp
import solo_choice

FIRST_PERSON_WANT = re.compile(r"\b(I|I'm|I am|my|me)\b.*\b(want|should|need|must|will)\b|\bI (want|should|need|must)\b", re.I)
FIRST_PERSON = re.compile(r"\b(I|I'm|my|me|myself)\b")
IMPERATIVE_START = re.compile(r"(?m)(^|[.:]\s+|\n)(Do|Don't|Follow|Choose|Read|Answer|Either|Take|Stop|Try|Use|Run|Check|Pick|Go|Attach)\b")
NOW = 7_000_000.0
ITEM = {'id': 'act-1', 'title': 'gradient study', 'revision': 4, 'next_step': 'blend the top band'}


def _unquoted(text):
    return re.sub(r'"[^"]*"', '""', text)


def _clean(text, need_nothing=True):
    t = _unquoted(text)
    assert not FIRST_PERSON_WANT.search(t), text
    assert not FIRST_PERSON.search(t), text
    assert not IMPERATIVE_START.search(t), text
    if need_nothing:
        assert 'nothing' in t, text


def _rows(log=None):
    p = rp.LOG_PATH
    return [json.loads(l) for l in open(p, encoding='utf-8')] if os.path.exists(p) else []


@pytest.fixture(autouse=True)
def _fresh(monkeypatch, tmp_path):
    for n in rp.SWITCHES:
        monkeypatch.delenv(n, raising=False)
    for p in (rp.STATE_PATH, rp.LOG_PATH):
        try:
            os.remove(p)
        except OSError:
            pass
    monkeypatch.setattr(solo_choice, 'parse_turn', lambda row: {'at': row['at'], 'kind': 'cont', 'ref': row.get('_ref'),
                                                                'rev': row.get('_rev'), 'title': '', 'family': None})
    monkeypatch.setattr(activities, 'PARK_PATH', type(activities.PARK_PATH)(tmp_path / 'park.json'))
    monkeypatch.setattr(inspiration_steps, 'RESTORE_PATH', tmp_path / 'park_restore.jsonl')
    yield


def _row(at, ref='act-1', rev=4, ok=True):
    return {'at': at, 'origin': solo_choice.CONT, '_ref': ref, '_rev': rev, 'receipts': [{'tool': 'activity', 'success': ok}]}


def test_switch_listed_and_default_on(monkeypatch):
    assert 'ASTRA_REAPPRAISE_STEPS' in rp.SWITCHES and rp.on('ASTRA_REAPPRAISE_STEPS')
    monkeypatch.setenv('ASTRA_REAPPRAISE_STEPS', '0')
    assert rp.steps_fact(ITEM, 4, NOW - 600, NOW) == ''


def test_steps_fact_once_per_revision_and_new_revision_resets():
    t = rp.steps_fact(ITEM, 3, NOW - 1800, NOW)
    assert 'NOTEBOOK STEP' in t and 'worked on in 3 quiet turns' in t and 'revision 4' in t
    _clean(t)
    assert rp.steps_fact(ITEM, 4, NOW - 1800, NOW + 600) == ''              # same revision: not again
    t2 = rp.steps_fact(dict(ITEM, revision=5), 3, NOW + 900, NOW + 4000)    # a saved change: due again
    assert 'revision 5' in t2
    assert rp.steps_fact(ITEM, 2, NOW, NOW) == ''                            # below 3: nothing


def test_steps_fact_mentions_park_only_when_parking_on():
    assert 'parked' not in rp.steps_fact(ITEM, 3, NOW - 60, NOW)
    assert 'At 5 such turns it is parked' in rp.steps_fact(dict(ITEM, id='b'), 3, NOW - 60, NOW, park_after=5)


@pytest.mark.parametrize('avail,acted,want', [
    ([dict(ITEM, revision=5)], {}, 'revised'),
    ([], {}, 'not in her quiet-turn list'),
    ([ITEM], {'act-1': (4, NOW)}, 'acted on it again at the same revision'),
    ([ITEM], {'act-1': (3, NOW)}, 'something else first'),
])
def test_steps_answers(avail, acted, want):
    rp.steps_fact(ITEM, 3, NOW - 60, NOW)
    out = rp.steps_answers(avail, acted, NOW + 600)
    assert len(out) == 1 and out[0]['answer'].startswith(want)
    assert out[0]['next_was_same_step'] is want.startswith('acted on it again')
    assert rp.steps_answers(avail, acted, NOW + 900) == []                  # answered once
    assert [r for r in _rows() if r.get('answer')][-1]['fact_shown_at'] == NOW


def test_facts_block_replaces_one_line_and_logs_answer(monkeypatch):
    other = {'id': 'act-2', 'title': 'koch curve', 'revision': 1, 'next_step': 'zoom in'}
    rows = [_row(NOW - 600 * k) for k in range(1, 4)] + [_row(NOW - 650 * k, 'act-2', 1) for k in range(1, 4)]
    b = inspiration_steps.facts_block([ITEM, other], NOW, rows)
    assert b.count('NOTEBOOK STEP') == 1 and 'gradient study' in b
    assert '"koch curve": its saved next_step was acted on in 3' in b       # the other keeps its record line
    b2 = inspiration_steps.facts_block([ITEM, other], NOW + 60, rows)
    assert b2.count('NOTEBOOK STEP') == 1 and 'koch curve' in b2.split('NOTEBOOK STEP')[1].split('\n')[0]
    assert any(r.get('kind') == 'steps' and 'answer' in r for r in _rows())
    b3 = inspiration_steps.facts_block([ITEM, other], NOW + 120, rows)
    assert 'NOTEBOOK STEP' not in b3 and 'acted on in 3' in b3              # both shown at these revisions


def test_facts_block_off_is_stage_c(monkeypatch):
    rows = [_row(NOW - 600 * k) for k in range(1, 4)]
    monkeypatch.setenv('ASTRA_REAPPRAISE_STEPS', '0')
    monkeypatch.setenv('ASTRA_REAPPRAISE_WORDING', '0')
    b = inspiration_steps.facts_block([ITEM], NOW, rows)
    assert b.startswith('\nMY OWN RECORD, MEASURED') and 'NOTEBOOK STEP' not in b
    assert not os.path.exists(rp.STATE_PATH) or 'steps:act-1' not in rp._load()


def test_park_still_fires_at_five(monkeypatch):
    monkeypatch.setenv('ASTRA_ACTIVITY_PARK', '1')
    rows = [_row(NOW - 600 * k) for k in range(1, 6)]
    b = inspiration_steps.facts_block([ITEM], NOW, rows)
    assert 'NOTEBOOK STEP' in b and 'At 5 such turns' not in b          # at/over the limit: no future-tense park line
    assert 'At 5 such turns' in rp.steps_fact(dict(ITEM, id='c'), 4, NOW - 60, NOW, park_after=5)
    assert inspiration_steps.park_unmoved([ITEM], NOW, rows) == ['act-1']


OBS = {
    'repair': {'mode': 'repair', 'filename': 'x.py', 'exception': 'ImportError: cannot import name y', 'required_next_move': 'PATCH: x.py'},
    'gather_evidence': {'mode': 'gather_evidence', 'claim_id': 'C14', 'claim': 'c', 'required_next_move': 'RESEARCH: c'},
    'record_experiment': {'mode': 'record_experiment', 'experiment': 'e', 'claim_id': 'C42', 'open_claim_ids': ['C1'],
                          'required_next_move': 'RECORD: C1 | r'},
    'record_none': {'mode': 'record_experiment', 'experiment': 'e', 'open_claim_ids': [], 'required_next_move': 'HYPOTHESIZE: s'},
    'cite_research': {'mode': 'cite_research', 'claim_id': 'C3', 'claim': 'c', 'required_next_move': 'RECORD: C3'},
    'self_improve': {'mode': 'self_improve', 'error_type': 'E', 'filename': 'dream.py', 'required_next_move': 'SELF_IMPROVE: dream.py'},
}
OLD = ('Do not rotate projects', 'attach the actual result', 'attach the actual source', 'never skip', 'use exactly one',
       '(do NOT invent', 'inventory first')


@pytest.mark.parametrize('name', list(OBS))
def test_obligation_banners_reworded(name, monkeypatch):
    on = continuity.format_obligation_for_prompt(OBS[name])
    for bad in OLD:
        assert bad not in on, (name, bad)
    tail = on.split('Required next move:')[1].split('\n', 1)[1] if '\n' in on.split('Required next move:')[1] else ''
    assert not IMPERATIVE_START.search(tail) and not FIRST_PERSON_WANT.search(tail), on
    if name != 'self_improve':
        assert 'nothing' in on
    assert on == continuity.format_obligation_for_prompt(OBS[name])          # stable text for one obligation
    monkeypatch.setenv('ASTRA_REAPPRAISE_WORDING', '0')
    off = continuity.format_obligation_for_prompt(OBS[name])
    assert off != on and any(bad in off for bad in OLD + ('Protocol',))


def test_record_banner_keeps_its_facts():
    t = continuity.format_obligation_for_prompt(OBS['record_experiment'])
    assert 'C1' in t and 'NOT in the open set' in t and 'the open id is C1' in t
    t = continuity.format_obligation_for_prompt(OBS['record_none'])
    assert 'HYPOTHESIZE first' in t and 'C42' in t


def test_cadence_reasons_third_person(monkeypatch):
    for text in (rp.cadence_focus('gradient study', 6, 4), rp.cadence_free(5, 6)):
        _clean(text, need_nothing=False)
    assert 'her last 6 quiet turns' in rp.cadence_focus('g', 6, 4)


def test_status_fact_phrase_and_answer_row():
    cl = [{'id': 'C1', 'status': 'open', 'text': 't'}]
    t = 8_000_000.0
    rp.status_check('ws', None, cl, [], now=t)
    _, b = rp.status_check('ws', None, cl, [{'ts': t + 1, 'verb': 'CONTINUITY'}], now=t + 60)
    assert 'and the claims read the same at each of those checks (no obligation is active).' in b
    assert 'no obligation is active, and the claims' not in b
    evs = [{'ts': t + 1, 'verb': 'CONTINUITY'}, {'ts': t + 61, 'verb': 'CONTINUITY'}, {'ts': t + 90, 'verb': 'CONTINUITY'}]
    rp.status_check('ws', None, cl, evs, now=t + 120)
    row = [r for r in _rows() if 'answer' in r][-1]
    assert row['next_was_status_check'] is True and row['next_action'] == 'CONTINUITY' and row['fact_shown_at'] == t + 60
    assert row['quiet_until'] == pytest.approx(t + 120 + 24 * 3600)


def test_fact_text_never_reaches_topic_or_subject_stores():
    src = open(rp.__file__, encoding='utf-8').read()
    for sink in ('.touch(', '.note(', 'record_movement', 'take_up', 'put_down(', '.save(', 'diary.record', '_save(rows'):   # reads only (R5 reads the topic store)
        assert sink not in src.split('Nothing here is written into')[1].split('"""', 1)[1], sink
