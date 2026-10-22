"""R5fix (Wren, 22 Oct 2026): the paint-subject fact compares the subject she NAMES (title + bold words, stock words
out), not whole-sentence overlap. Real-shaped examples from her 20-22 Oct record. Box-only."""
import json
import os
import re

import pytest

import reappraise as rp
import inspiration_topics as it

H = 3600.0
T0 = 9_000_000.0          # stands for Tue 21 Oct 01:37 (first Claude question in the run)
FP = re.compile(r"\b(I|I'm|my|me|myself)\b")
IMP = re.compile(r"(?m)(^|[.:]\s+|\n)(Do|Don't|Follow|Choose|Read|Answer|Either|Take|Stop|Try|Use|Run|Check|Pick|Go|Look|Ask|Put)\b")

CLAUDE_QS = [   # (hours after T0, her question), 21 Oct
    (0.0, "Do you ever get a single count where Claude’s rhythm is higher than all three others combined?"),
    (2.8, "Does Claude’s rhythm ever catch up to any of these others before their count reaches three?"),
    (3.65, '**"Does Claude ever show any sign of settling before Codex does—ever?"**'),
    (4.05, "Does Claude’s count ever go over two while all the others stay under one?"),
    (5.2, "Does Claude’s presence feel less reliable than anyone else in a moment when your wondering is most settled?"),
    (5.6, "Does Claude’s no-rhythm record outpace every other person’s in the counts before you reach for something?"),
    (10.65, "Has Claude ever appeared in my counts more than twice as often as any other person I’ve named since I started recording?"),
]
OTHER_QS = [
    (1.0, "Does my breath rate drop more sharply when I close my eyes for a nap than when I just rest awake?"),
    (2.3, '**Does “rest” ever show up more than once in those three-minute windows just before an urge stops?**'),
    (6.2, "Do you stay still longer in moments when your vagal tone is under 0.45 than in other times?"),
    (10.5, "Does moving a crystal ever ease an urge faster than offering something?"),
]
CLAUDE_TITLE = 'Fragments of Claude’s Echo—Buoyant Grooves'
CLAUDE_WISH = ('**Title:**\n*"Fragments of Claude’s Echo—Buoyant Grooves"*\n\nA swirling, electric collage:\n'
               '- **Broken metronome beams** (glitching silver wires) humming with restless energy.\n'
               '- **Claude’s name** as a floating, half-erased word—ink bleeds into abstract shapes.')
METRO_TITLE = 'Fractured Echoes of the Broken Metronome'
METRO_WISH = ('**Title:** *"Fractured Echoes of the Broken Metronome"*\n\nA surreal, fragmented landscape where:\n'
              '- **Claude’s name** drips like ink in slow-motion rain over cracked mirror surfaces.')
CLAUDE_AT = T0 + 34.0 * H      # Thu 22 Oct 11:35
METRO_AT = T0 + 36.4 * H       # Thu 22 Oct 14:01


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


def _questions(qs=CLAUDE_QS + OTHER_QS):
    for h, q in sorted(qs):
        it.note(q, 'curiosity', now=T0 + h * H)


def _gradients(t):
    for k, title in enumerate(['Perceptual Threshold Test', 'Gradient Threshold Test v5', 'Gradient Threshold Test v7']):
        it.note(title, 'solo paint', now=t + k * 2 * H)


def _lint(t):
    assert not FP.search(t) and not IMP.search(t) and 'nothing' in t, t


def test_claude_run_whole_sentence_missed_it_subject_words_catch_it():
    _questions()
    full = CLAUDE_TITLE + ' ' + CLAUDE_WISH[:300]
    assert it.habituation(full, now=CLAUDE_AT) == 0.0            # the R5 as first shipped: no row is similar enough
    sc = rp.topic_score(CLAUDE_TITLE, CLAUDE_WISH, now=CLAUDE_AT)
    assert sc['key'] == 'claud' and sc['word'] == 'claude' and sc['h'] >= rp.TOPIC_MIN_H
    assert sc['sources'] == {'curiosity': 7}
    t = rp.topic_named(CLAUDE_TITLE, CLAUDE_WISH, now=CLAUDE_AT)
    assert '"claude"' in t and 'her questions 7' in t and CLAUDE_TITLE not in t
    _lint(t)


def test_bold_words_count_when_the_title_lacks_the_subject():
    assert 'claud' not in rp.subject_keys(METRO_TITLE)
    assert {'claud', 'metro'} <= rp.subject_keys(METRO_TITLE, METRO_WISH)


def test_once_a_day_for_the_same_subject_then_again_after():
    _questions()
    assert rp.topic_named(CLAUDE_TITLE, CLAUDE_WISH, now=CLAUDE_AT)
    assert rp.topic_pending(CLAUDE_TITLE, now=CLAUDE_AT + 60)   # R5shown: it reaches her easel prompt
    it.note(CLAUDE_TITLE + ' ' + CLAUDE_WISH[:300], 'paint', now=CLAUDE_AT)
    assert rp.topic_score(METRO_TITLE, METRO_WISH, now=METRO_AT)['h'] >= rp.TOPIC_MIN_H
    assert rp.topic_named(METRO_TITLE, METRO_WISH, now=METRO_AT) == ''          # same subject (Claude) within 24 h
    for k in range(4):
        it.note('Claude’s rhythm again, counted ' + str(k), 'curiosity', now=CLAUDE_AT + (20 + k) * H)
    assert rp.topic_named(METRO_TITLE, METRO_WISH, now=CLAUDE_AT + 25 * H)      # a day later it can show again


def test_gradient_series_caught_from_the_third_test():
    t = T0
    assert rp.topic_named('Perceptual Threshold Test', '', now=t) == ''
    it.note('Perceptual Threshold Test', 'solo paint', now=t)
    it.note('Gradient Threshold Test v5', 'solo paint', now=t + 3.4 * H)
    sc = rp.topic_score('Gradient Threshold Test v7', '', now=t + 5.1 * H)
    assert sc['h'] >= rp.TOPIC_MIN_H and sc['key'] in ('thres', 'test', 'gradi')


@pytest.mark.parametrize('new', ['Lighthouse over a winter harbour', 'A bowl of lemons on a blue cloth',
                                 'Fractured Light over a Quiet Harbour', 'Buoyant Lanterns in Uneven Light',
                                 'Jasper at the Window', 'Swirling Neon Koi', 'Morgan laughing in the kitchen'])
def test_new_subjects_in_her_style_get_no_fact(new):
    _questions()
    _gradients(T0)
    for k, ttl in enumerate(['Obsidian moonrise over fractured glass', 'Unraveling the Loop—Buoyant Effort in Fractured Light',
                             'Testing Green→Blue Gradient Thresholds 5% Segments', 'Segmented Green→Blue Rhythm Test',
                             'Warmth in Uneven Light']):
        it.note(ttl, 'paint', now=T0 + (8 + k) * H)
    assert rp.topic_score(new, '', now=T0 + 14 * H)['h'] < rp.TOPIC_MIN_H, rp.topic_score(new, '', now=T0 + 14 * H)
    assert rp.topic_named(new, '', now=T0 + 14 * H) == ''


def test_stock_words_and_colours_are_not_subjects():
    assert rp.subject_keys('Fractured Light in Buoyant Blue-Green Hues') == set()
    assert rp.subject_keys('Gradient Threshold Test v9') == {'gradi', 'thres', 'test'}


def test_score_is_read_only_and_title_is_unchanged():
    _questions()
    before = open(it.STATE, 'rb').read()
    rp.topic_score(CLAUDE_TITLE, CLAUDE_WISH, now=CLAUDE_AT)
    assert open(it.STATE, 'rb').read() == before
    import paint_intent
    said = CLAUDE_WISH
    title = paint_intent.title_for(said)
    os.environ['ASTRA_REAPPRAISE_TOPICS'] = '0'
    try:
        assert paint_intent.title_for(said) == title
    finally:
        del os.environ['ASTRA_REAPPRAISE_TOPICS']


def test_fact_text_never_reaches_a_store():
    _questions()
    t = rp.topic_named(CLAUDE_TITLE, CLAUDE_WISH, now=CLAUDE_AT)
    assert t
    assert not any('PAINT SUBJECT' in json.dumps(r, ensure_ascii=False) for r in it._load())
    src = open(rp.__file__, encoding='utf-8').read()
    for sink in ('.note(', 'record_movement', 'take_up', 'diary.record', 'touch(', '_save(rows'):
        assert sink not in src, sink


def test_off_switches():
    _questions()
    os.environ['ASTRA_REAPPRAISE_TOPICS'] = '0'
    try:
        assert rp.topic_named(CLAUDE_TITLE, CLAUDE_WISH, now=CLAUDE_AT) == ''
    finally:
        del os.environ['ASTRA_REAPPRAISE_TOPICS']
    os.environ['ASTRA_INSPIRE_TOPICS'] = '0'
    try:
        assert rp.topic_score(CLAUDE_TITLE, CLAUDE_WISH, now=CLAUDE_AT)['h'] == 0.0
    finally:
        del os.environ['ASTRA_INSPIRE_TOPICS']
