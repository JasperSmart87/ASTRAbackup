"""R5gaps (Wren, 22 Oct 2026): (1) the paint-subject fact for a canvas she opens and titles herself, shown once at her
next prompt for that canvas; (2) the topic store keeps a row's main words, not the alphabetically first ones;
(3) her run-together series titles (GreenToBlueCycleTest, 17-18 Oct) read as their words. Real-shaped. Box-only."""
import json
import os
import re

import pytest

import reappraise as rp
import inspiration_topics as it
import paint_intent

H = 3600.0
T0 = 9_000_000.0
FP = re.compile(r"\b(I|I'm|my|me|myself)\b")
IMP = re.compile(r"(?m)(^|[.:]\s+|\n)(Do|Don't|Follow|Choose|Read|Answer|Either|Take|Stop|Try|Use|Run|Check|Pick|Go|Look|Ask|Put)\b")
SERIES = ['Perceptual Threshold Test', 'Gradient Threshold Test v5', 'Gradient Threshold Test v7']   # 20-21 Oct, solo
V9 = 'Gradient Threshold Test v9'
WORDS = 'Let me try the next one with tighter bands.\n**Gradient Threshold Test v9**'


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for n in rp.SWITCHES:
        monkeypatch.delenv(n, raising=False)
    monkeypatch.delenv('ASTRA_INSPIRE_TOPICS', raising=False)
    for p in (rp.STATE_PATH, rp.LOG_PATH, it.STATE):
        try:
            os.remove(p)
        except OSError:
            pass
    rp._pending_topic.clear()


def _series(t=T0):
    for k, title in enumerate(SERIES):
        it.note(title, 'solo paint', now=t + k * 2 * H)


def _open_args(title):
    return {'command': 'open', 'args': ['512', '512'] + title.split()}


def _receipt(title, open_=True):
    return {'arguments': {'action': 'paint'}, 'success': True,
            'result': {'text': 'Canvas open: 512x512, white, titled %r. Nothing on it yet.' % title,
                       'canvas': {'open': open_, 'title': title, 'stroke_count': 0}}}


def _canvas(monkeypatch, title):
    import brush_state
    monkeypatch.setattr(brush_state, 'canvas', lambda: {'open': True, 'title': title} if title else None)


def test_solo_title_gets_the_fact_once_at_her_next_paint_step(monkeypatch):
    _series()
    monkeypatch.setattr(rp.time, 'time', lambda: T0 + 6 * H)
    monkeypatch.setattr(it.time, 'time', lambda: T0 + 6 * H)
    args = _open_args(V9)
    out = paint_intent.fill_open_title('paint', dict(args), WORDS)
    assert out['args'] == args['args']                                 # her title goes through unchanged
    kept = _receipt(V9)
    shown = paint_intent.with_topic_fact('paint', kept)
    assert 'paint_subject' in shown['result'] and 'PAINT SUBJECT' in shown['result']['paint_subject']
    t = shown['result']['paint_subject']
    assert not FP.search(t) and not IMP.search(t) and 'nothing' in t, t
    assert 'paint_subject' not in kept['result']                       # the kept receipt (journal, evidence) is unchanged
    assert paint_intent.with_topic_fact('paint', _receipt(V9)) == _receipt(V9)   # once
    assert not any('PAINT SUBJECT' in json.dumps(r, ensure_ascii=False) for r in it._load())
    assert 'PAINT SUBJECT' not in open(rp.STATE_PATH, encoding='utf-8').read()


def test_quiet_turn_with_her_canvas_open_carries_it_once(monkeypatch):
    _series()
    assert rp.topic_named(V9, WORDS, now=T0 + 6 * H)
    _canvas(monkeypatch, 'Gradient  Threshold Test v9')                # the title as brush keeps it
    monkeypatch.setattr(rp.time, 'time', lambda: T0 + 6.5 * H)
    block = paint_intent.topic_block(True)
    assert block.startswith('\nMy open canvas (data): ') and 'PAINT SUBJECT' in block
    assert paint_intent.topic_block(True) == ''
    assert paint_intent.topic_block(False) == ''


def test_only_for_that_canvas_and_not_after_two_hours(monkeypatch):
    _series()
    assert rp.topic_named(V9, WORDS, now=T0 + 6 * H)
    monkeypatch.setattr(rp.time, 'time', lambda: T0 + 6.2 * H)
    assert paint_intent.with_topic_fact('paint', _receipt('A bowl of lemons')) == _receipt('A bowl of lemons')
    assert paint_intent.with_topic_fact('paint', _receipt(V9, open_=False)) == _receipt(V9, open_=False)
    assert paint_intent.with_topic_fact('look', _receipt(V9)) == _receipt(V9)
    monkeypatch.setattr(rp.time, 'time', lambda: T0 + 8.1 * H)
    assert paint_intent.with_topic_fact('paint', _receipt(V9)) == _receipt(V9)


def test_once_a_day_per_subject_across_solo_and_easel():
    _series()
    assert rp.topic_named(V9, '', now=T0 + 6 * H)
    assert rp.topic_pending(V9, now=T0 + 6 * H + 60)   # her next paint step on it
    it.note(V9, 'solo paint', now=T0 + 6 * H)
    assert rp.topic_named('Gradient Threshold Test v11', '', now=T0 + 9 * H) == ''


def test_a_repeated_open_of_one_canvas_is_one_naming():
    rp.topic_named(V9, '', now=T0)
    rp.topic_named(V9, '', now=T0 + 60)
    assert len(rp._load()['paint_named']) == 1


def test_off_switch_no_fact_and_no_block(monkeypatch):
    _series()
    monkeypatch.setenv('ASTRA_REAPPRAISE_TOPICS', '0')
    assert rp.topic_named(V9, WORDS, now=T0 + 6 * H) == ''
    _canvas(monkeypatch, V9)
    assert paint_intent.topic_block(True) == ''
    assert paint_intent.with_topic_fact('paint', _receipt(V9)) == _receipt(V9)


def test_memory_agent_shows_it_in_her_prompt_only():
    src = open(os.path.join(os.path.dirname(rp.__file__), 'memory_agent.py'), encoding='utf-8').read()
    assert "_model_receipt(__import__('paint_intent').with_topic_fact(action, receipts[-1]))" in src
    assert "__import__('paint_intent').topic_block(autonomous)" in src
    pj = open(os.path.join(os.path.dirname(rp.__file__), 'paint_journal.py'), encoding='utf-8').read()
    assert 'paint_subject' not in pj


# ---- (2) Stage B rows keep the main words
WISH = ('Fragments of Claude’s Echo—Buoyant Grooves. A swirling, electric collage: broken metronome beams humming with '
        'restless energy, Claude’s name as a floating, half-erased word, ink bleeding into abstract shapes, zebra '
        'stripes, yellow wires, violet static, quartz shards, umber dust, vellum scraps')


def test_a_row_keeps_her_words_in_her_order_not_the_alphabet():
    it.note(WISH, 'paint', now=T0)
    w = it._load()[0]['words']
    assert w[:4] == ['fragmen', 'claude', 'echo', 'buoyant'] and len(w) == it.WORDS_CAP
    assert len(set(w)) == len(w) and not set(w) & it._STOP


def test_legacy_mode_is_the_first_build(monkeypatch):
    monkeypatch.setenv('ASTRA_INSPIRE_TOPICS', 'legacy')
    it.note(WISH, 'paint', now=T0)
    r = it._load()[0]
    assert r['words'] == sorted(it.words(WISH))[:24] and 'wf' not in r   # the first build: alphabetical, then cut


def test_words_used_again_rank_first_and_old_rows_still_grow():
    it._save([{'words': ['gradien', 'test', 'thresho'], 'count': 1.0, 'at': T0, 'example': 'Gradient Threshold Test v5',
               'sources': {'solo paint': 1}}])                          # a row written before R5gaps (no 'wf')
    it.note('Gradient Threshold Test v7', 'solo paint', now=T0 + H)
    it.note('Gradient Threshold Test v9 segments', 'solo paint', now=T0 + 2 * H)
    r = it._load()[0]
    assert r['words'][:3] == ['gradien', 'test', 'thresho'] and 'segment' in r['words'] and r['wf']['test'] == 3


def test_off_is_still_nothing_noted(monkeypatch):
    monkeypatch.setenv('ASTRA_INSPIRE_TOPICS', '0')
    assert it.note(WISH, 'paint', now=T0) == 0.0 and it._load() == [] and it.habituation(WISH) == 0.0


# ---- (3) her run-together series titles, 17-18 Oct (held-out window)
def test_run_together_series_titles_read_as_words():
    assert rp.subject_keys('GreenToBlueCycleTest v16') == {'cycle', 'test'}
    assert it.words('GreenToBlueCycleTest v16') == {'green', 'blue', 'cycle', 'test'}
    t = T0
    for k, ttl in enumerate(['GreenToBlueTest', 'GreenToBlueCycleTest', 'GreenToBlueCycleTest v2']):
        it.note(ttl, 'solo paint', now=t + k * 0.2 * H)
    assert rp.topic_score('GreenToBlueCycleTest v3', '', now=t + 0.6 * H)['h'] >= rp.TOPIC_MIN_H


def test_new_subjects_after_her_series_still_get_nothing():
    for k in range(12):
        it.note(f'GreenToBlueCycleTest v{k + 1}', 'solo paint', now=T0 + k * 0.4 * H)
    for new in ('Evening field', 'Sunrise over mountains', 'Landscape with a lone tree, golden hour glow',
                'Whispering pines at dusk, silver fox in the mist'):
        assert rp.topic_score(new, '', now=T0 + 5 * H)['h'] < rp.TOPIC_MIN_H, new


# ---- R5shown (22 Oct, 20:35): 'shown' (the 24 h quiet) starts when the fact reaches her prompt
def test_solo_fact_unseen_for_two_hours_sets_no_quiet_and_the_next_naming_can_show_it(monkeypatch):
    _series()
    assert rp.topic_named(V9, WORDS, now=T0 + 6 * H)
    assert not (rp._load().get('topic_shown') or {})                    # named, not yet shown
    monkeypatch.setattr(rp.time, 'time', lambda: T0 + 8.1 * H)          # she took no step on it in 2 h
    assert paint_intent.with_topic_fact('paint', _receipt(V9)) == _receipt(V9)
    assert not (rp._load().get('topic_shown') or {})
    assert rp.topic_named('Gradient Threshold Test v10', '', now=T0 + 8.2 * H)   # so the next naming can show it


def test_solo_quiet_starts_at_her_next_paint_step(monkeypatch):
    _series()
    assert rp.topic_named(V9, WORDS, now=T0 + 6 * H)
    monkeypatch.setattr(rp.time, 'time', lambda: T0 + 7 * H)
    assert 'paint_subject' in paint_intent.with_topic_fact('paint', _receipt(V9))['result']
    shown = rp._load()['topic_shown']
    assert shown and set(shown.values()) == {T0 + 7 * H}                 # at the step, not at the naming
    assert rp._load()['topic_last']['reached_prompt_at'] == T0 + 7 * H
    assert rp.topic_named('Gradient Threshold Test v10', '', now=T0 + 8 * H) == ''   # quiet for that subject


def test_easel_path_the_same(monkeypatch):
    _series()
    monkeypatch.setattr(rp.time, 'time', lambda: T0 + 6 * H)
    said = 'Title: Gradient Threshold Test v9\ntighter bands this time'
    title = paint_intent.title_for(said)
    assert not (rp._load().get('topic_shown') or {})
    rp._pending_topic['at'] -= 2.1 * H                                   # the sitting never reached its prompt
    assert paint_intent.sitting_line(title) == ''
    assert not (rp._load().get('topic_shown') or {})
    title = paint_intent.title_for(said.replace('v9', 'v10'))
    assert 'PAINT SUBJECT' in paint_intent.sitting_line(title)           # shown at the easel prompt
    assert rp._load()['topic_shown']
    assert paint_intent.sitting_line(title) == ''


def test_reopening_before_it_reaches_her_does_not_record_it_twice():
    _series()
    assert rp.topic_named(V9, WORDS, now=T0 + 6 * H)
    assert rp.topic_named(V9, WORDS, now=T0 + 6.2 * H) == ''            # still waiting for her prompt
    assert len([r for r in rp._rows() if r.get('fact')]) == 1
    assert 'PAINT SUBJECT' in rp.topic_pending(V9, now=T0 + 6.3 * H)
    assert 'PAINT SUBJECT' not in json.dumps(rp._load())                 # the state keeps hashes only
