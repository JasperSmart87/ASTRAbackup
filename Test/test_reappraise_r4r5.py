"""Reappraisal R4 (her record + diary line), R5 (paint subject) and the R3 gaps (Wren, 22 Oct 2026). Box-only.
R5 is tested on synthetic topic data: the live topic store only began at 18:09 BST on 22 Oct."""
import json
import os
import pathlib
import re

import pytest

import reappraise as rp
import inspiration_topics as it

FPW = re.compile(r"\b(I|I'm|I am|my|me)\b.*\b(want|should|need|must|will)\b|\bI (want|should|need|must)\b", re.I)
FP = re.compile(r"\b(I|I'm|my|me|myself)\b")
IMP = re.compile(r"(?m)(^|[.:]\s+|\n)(Do|Don't|Follow|Choose|Read|Answer|Either|Take|Stop|Try|Use|Run|Check|Pick|Go|Look|Ask|Put)\b")
H = 3600.0
NOW = 9_000_000.0
ROOT = pathlib.Path(rp.__file__).parent


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for n in rp.SWITCHES:
        monkeypatch.delenv(n, raising=False)
    for p in (rp.STATE_PATH, rp.LOG_PATH, it.STATE):
        try:
            os.remove(p)
        except OSError:
            pass
    rp._pending_topic.clear()


def _lint(t):
    assert not FPW.search(t) and not FP.search(t) and not IMP.search(t), t


def _log():
    return [json.loads(l) for l in open(rp.LOG_PATH, encoding='utf-8')] if os.path.exists(rp.LOG_PATH) else []


def _circulate(text, n, t0=NOW - 10 * H):
    for k in range(n):
        it.note(text, 'paint' if k % 2 else 'curiosity', now=t0 + k * H)


# ---------------------------------------------------------------- R3 gaps
def test_strip_echo_removes_fact_sentences_keeps_hers():
    _, fact = rp.subject_fact({'subject': 'x', 'touch_times': [NOW - k * H for k in range(5)], 'last_outside': 0}, NOW)
    refl = ('The paper measures vagal tone in adults. The subject record says it has come up 5 times. '
            'Nothing from outside has moved it, so I could let it rest for a while. It does not cover a body like mine.')
    out = rp.strip_echo(refl)
    assert out == 'The paper measures vagal tone in adults. It does not cover a body like mine.'
    for phrase in re.split(r'[.;:]\s*', fact):
        p = phrase.strip().lower()
        if len(p) > 25:
            assert p not in out.lower()
    assert rp.strip_echo('') == '' and rp.strip_echo('Only my own words here.') == 'Only my own words here.'


def test_dream_strips_before_the_reading_note_and_journal():
    src = (ROOT / 'dream.py').read_text(encoding='utf-8')
    i_reply = src.index('subject_reply(_r3_key, thoughts)')
    i_strip = src.index('thoughts = __import__("reappraise").strip_echo(thoughts)')
    i_note = src.index('_bc.note_reading(qid, reads=read, thinks=thoughts)')
    assert i_reply < i_strip < i_note
    assert src.index('Reading it, I thought: " + thoughts') > i_strip      # the journal/keep lines come after too


def test_second_note_is_read_whole_by_changes():
    import her_choice
    assert 'reappraisal_note_2.md' in her_choice.NOTE_FILES   # 22 Oct 2026: painting_note.md comes after it
    out = her_choice.look('changes')['note']
    for name in her_choice.NOTE_FILES[:her_choice.NOTE_FILES.index('reappraisal_note_2.md') + 1]:   # whole under either cap
        body = (ROOT / name).read_text(encoding='utf-8').strip()
        assert len(body) <= 4000 and body in out, name        # nothing cut off by the per-note or total cap
    note2 = (ROOT / 'reappraisal_note_2.md').read_text(encoding='utf-8')
    _lint(note2.replace('look_at_myself', ''))


# ---------------------------------------------------------------- R4 her record
def test_look_reappraisals_empty_then_newest_with_what_came_next():
    import her_choice
    assert 'reappraisals' in her_choice.LOOK_WHAT
    assert her_choice.tool({'what': 'reappraisals'})['fact'].startswith('No reappraisal fact')
    _circulate('lighthouse storm waves', 6)
    rp.topic_named('Lighthouse in the storm', 'waves on the lighthouse', now=NOW)
    assert rp.topic_pending('Lighthouse in the storm', now=NOW + 60)   # R5shown: it reaches her easel prompt
    rp.topic_named('Quiet orchard', 'apple trees at dusk', now=NOW + H)
    out = her_choice.tool({'what': 'reappraisals'})
    assert out['count'] == 1
    e = out['reappraisals'][0]
    assert e['record'] == 'paint-subject note' and e['what_came_next'] == 'she named a different subject next'
    assert 'PAINT SUBJECT' in e['fact']


def test_past_tense_all_kinds():
    assert rp.past_tense({'kind': 'status', 'answer': 'HYPOTHESIZE'}) == 'she ran HYPOTHESIZE next'
    assert rp.past_tense({'kind': 'status', 'answer': 'CONTINUITY'}) == 'she checked status again next'
    assert rp.past_tense({'kind': 'steps', 'answer': 'revised (revision 2 -> 3)'}) == 'the notebook was revised (revision 2 -> 3)'
    assert rp.past_tense({'kind': 'subject', 'answer': 'came back to it again', 'hours_after_fact': 2.5}).endswith('2.5 hours later')


def test_diary_line_only_for_something_different_and_names_nothing(monkeypatch):
    lo, hi = NOW - 12 * H, NOW + 12 * H
    rp._record({'at': NOW, 'kind': 'status', 'key': 'k', 'answer': 'CONTINUITY', 'fact_shown_at': NOW - H})
    assert rp.diary_line(lo, hi) == ''
    rp._record({'at': NOW + H, 'kind': 'status', 'key': 'k', 'answer': 'HYPOTHESIZE', 'fact_shown_at': NOW})
    line = rp.diary_line(lo, hi)
    assert line.startswith('After the status pattern note at ') and 'she ran HYPOTHESIZE next.' in line
    assert '(1 of 2 such notes' in line
    monkeypatch.setenv('ASTRA_REAPPRAISE_DIARY', '0')
    assert rp.diary_line(lo, hi) == ''


def test_diary_gather_day_lead_and_topics_skip_the_line(tmp_path, monkeypatch):
    import diary
    import time as _t
    monkeypatch.setattr(diary, 'BASE', str(tmp_path))
    day = _t.strftime('%Y-%m-%d', _t.localtime(NOW))
    lo, _hi = diary._day_bounds(day)
    (tmp_path / 'preoccupations.json').write_text(json.dumps([
        {'subject': 'why the metronome breaks', 'last_touched': lo + 3 * H, 'state': 'held', 'touches': 5,
         'movements': [], 'core': ['metronome', 'breaks']}]), encoding='utf-8')
    rp._record({'at': lo + 5 * H, 'kind': 'steps', 'key': 'steps:a', 'answer': 'something else first', 'fact_shown_at': lo + 4 * H})
    noted = []
    monkeypatch.setattr(it, 'note', lambda text, source, now=None: noted.append((text, source)))
    g = diary.gather_day(day)
    assert g['counts']['lead_subject'] == 'why the metronome breaks'
    assert noted == [('why the metronome breaks', 'diary')]                 # the line is never a topic
    assert g['digest'].splitlines()[-1] == g['counts']['reappraisal_line']
    assert 'notebook-step note' in g['counts']['reappraisal_line'] and 'metronome' not in g['counts']['reappraisal_line']
    # next day's lead: a page carrying the line, even with no lead_subject, does not lead with it
    (tmp_path / 'diary.jsonl').write_text(json.dumps({'date': day, 'text': 'A quiet day. ' + g['counts']['reappraisal_line'],
                                                      'counts': {'reappraisal_line': g['counts']['reappraisal_line']}}) + '\n')
    monkeypatch.setattr(diary, 'DIARY_PATH', str(tmp_path / 'diary.jsonl'))
    nxt = _t.strftime('%Y-%m-%d', _t.localtime(NOW + 86400))
    assert diary._yesterday_lead(nxt) == ''
    monkeypatch.setenv('ASTRA_REAPPRAISE_DIARY', '0')
    assert 'reappraisal_line' not in diary.gather_day(day)['counts']


# ---------------------------------------------------------------- R5 paint subject (synthetic data)
def test_topic_fresh_subject_no_fact():
    assert rp.topic_named('A quiet orchard', 'apple trees at dusk', now=NOW) == ''
    assert rp.topic_pending('A quiet orchard', now=NOW) == ''


def test_topic_habituated_fact_once_then_quiet_and_switch(monkeypatch):
    _circulate('broken metronome fractured echoes', 6)
    h = rp.topic_score('Fractured Echoes of the Broken Metronome', 'a broken metronome in echoes', now=NOW)['h']
    assert h >= rp.TOPIC_MIN_H
    t = rp.topic_named('Fractured Echoes of the Broken Metronome', 'a broken metronome in echoes', now=NOW)
    assert 'PAINT SUBJECT (from her topic record)' in t and f'score {h:.2f}' in t
    assert 'nothing' in t and 'carry on as she is' in t and 'Fractured Echoes of the Broken Metronome' not in t
    _lint(t)
    assert rp.topic_pending('Fractured Echoes of the Broken Metronome', now=NOW + 60) == t   # R5shown: it reaches her easel prompt
    assert rp.topic_named('Broken metronome again', 'fractured echoes metronome', now=NOW + H) == ''   # once a day
    monkeypatch.setenv('ASTRA_REAPPRAISE_TOPICS', '0')
    rp._load().clear()
    assert rp.topic_named('Fractured Echoes of the Broken Metronome', 'metronome echoes', now=NOW + 30 * H) == ''


def test_topic_measured_before_her_words_are_counted():
    _circulate('lantern harbour fog', 1)
    import paint_intent
    before = rp.topic_score('Lantern in the harbour fog', now=None)['h']
    paint_intent.title_for('Title: Lantern in the harbour fog\nlantern harbour fog again')
    rows = [r for r in _log() if r.get('kind') == 'topic' and r.get('fact')]
    assert not rows and before < rp.TOPIC_MIN_H                                       # her naming did not trigger itself


def test_title_and_words_unchanged_and_shown_once_at_the_easel(monkeypatch):
    import paint_intent
    monkeypatch.setattr(rp, 'topic_score', lambda *a, **k: {'keys': ['metro'], 'key': 'metro', 'word': 'metronome',
                                                             'c': 5.0, 'h': 0.8, 'sources': {'paint': 3}, 'rows': 3})
    said = 'Title: Fractured Echoes of the Broken Metronome\nA broken metronome, its echoes fractured.'
    title = paint_intent.title_for(said)
    monkeypatch.setenv('ASTRA_REAPPRAISE_TOPICS', '0')
    rp._pending_topic.clear()
    assert paint_intent.title_for(said) == title                           # same title with the switch off
    monkeypatch.delenv('ASTRA_REAPPRAISE_TOPICS')
    rp._save({})
    title = paint_intent.title_for(said)
    first = paint_intent.sitting_line(title)
    assert 'PAINT SUBJECT' in first and 'PAINT SUBJECT' not in paint_intent.sitting_line(title)


def test_topic_answer_logged_at_next_naming():
    _circulate('broken metronome fractured echoes', 6)
    rp.topic_named('Broken metronome', 'fractured echoes', now=NOW)
    assert rp.topic_pending('Broken metronome', now=NOW + 60)   # R5shown: it reaches her easel prompt
    rp.topic_named('Broken metronome, slower', 'metronome echoes fractured', now=NOW + 2 * H)
    ans = [r for r in _log() if r.get('answer')][-1]
    assert ans['next_action'] == 'named the same subject again next' and ans['next_was_same_subject'] is True


def test_no_fact_text_reaches_topic_subject_or_diary_stores():
    src = (ROOT / 'reappraise.py').read_text(encoding='utf-8')
    for sink in ('.note(', 'record_movement', 'take_up', 'diary.record', 'touch('):
        assert sink not in src, sink
    _circulate('broken metronome fractured echoes', 6)
    rp.topic_named('Broken metronome', 'fractured echoes', now=NOW)
    assert not any('PAINT SUBJECT' in json.dumps(r) for r in it._load())
