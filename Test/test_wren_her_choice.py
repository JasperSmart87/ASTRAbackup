"""22 Oct 2026 (Wren; Jasper asked 15:46 BST): her choices are her own -- nothing in front of a choice writes a want or
a feeling for her or hands her a subject; her records are there when she asks (look_at_myself).

Every test here writes only to tmp_path or to monkeypatched functions; nothing touches her live files."""
import json
import threading
import time
from unittest.mock import patch

import pytest

import her_choice

SUBJECT_WORDS = ('claude', 'codex', 'gradient', 'green', 'blue', 'rhythm', 'metronome', 'who am i', 'true for me',
                 'itching', 'my wanting', 'what i said i want', 'i want to paint.')
HC = her_choice.SWITCHES


@pytest.fixture(autouse=True)
def _defaults(monkeypatch):
    for name in HC:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv('ASTRA_PAINT_INTENT_FIRST', '1')


def _clean(text):
    low = str(text or '').lower()
    return [w for w in SUBJECT_WORDS if w in low]


# ---------------------------------------------------------------- switches and checks
def test_every_switch_defaults_on_and_turns_off_with_0(monkeypatch):
    for name in HC:
        assert her_choice.on(name)
        monkeypatch.setenv(name, '0')
        assert not her_choice.on(name)


def test_wren_checks_are_recognised_marked_or_known():
    assert her_choice.is_check('Wren check: is chat working after the restart?')
    assert her_choice.is_check('[Wren check] - a routine check')
    assert her_choice.is_check(her_choice.KNOWN_CHECKS[2])
    assert not her_choice.is_check('hey Astra, hows it going?')
    assert not her_choice.is_check('q:2b9ad89d -- There is no broken line in fractals.py.')


def test_checks_switch_off_recognises_nothing(monkeypatch):
    monkeypatch.setenv('ASTRA_HER_CHOICE_CHECKS', '0')
    assert not her_choice.is_check('Wren check: anything')


# ---------------------------------------------------------------- painting
FACTS_22_OCT = {'mood': 'My mood right now: buoyant and energised, and itching to explore something.',
                'from my diary or lessons': "diary: Diary 2026-10-21: ... Claude's name cropped up again, that\u2026",
                'last conversation': 'unknown speaker said: hello Astra, who am i? -- I replied: What is your name?'}


def test_paint_ask_carries_no_facts_and_no_wants(monkeypatch):
    monkeypatch.setenv('ASTRA_WISH_THIRD_PERSON', '0')   # paint_wish (23 Oct): this test keeps the earlier wording; test_paint_wish.py covers the new
    import paint_intent
    # ASTRA_INSPIRE_WINDOW=0: the bare her-choice ask. With it on (stage B) the window adds outside records; see the test below.
    monkeypatch.setenv('ASTRA_INSPIRE_WINDOW', '0')
    monkeypatch.setattr(paint_intent, 'facts', lambda: dict(FACTS_22_OCT))
    seen = []
    monkeypatch.setattr(paint_intent, '_journal', lambda *a: seen.append(a))
    q = paint_intent.impulse_question()
    assert _clean(q) == []
    assert 'what do i want to paint' in q.lower() and 'look_at_myself' in q
    assert seen and seen[0][0] == 'note_facts' and seen[0][1] == {}


def test_paint_ask_switch_off_is_the_old_block(monkeypatch):
    import paint_intent
    monkeypatch.setenv('ASTRA_HER_CHOICE_PAINT', '0')
    monkeypatch.setattr(paint_intent, 'facts', lambda: dict(FACTS_22_OCT))
    monkeypatch.setattr(paint_intent, '_journal', lambda *a: None)
    q = paint_intent.impulse_question()
    assert q.startswith(paint_intent.INVITATION) and 'Claude' in q


def test_solo_turn_gets_no_before_painting_block(monkeypatch):
    import paint_intent
    monkeypatch.setattr(paint_intent, 'facts', lambda: dict(FACTS_22_OCT))
    monkeypatch.setattr(paint_intent, '_journal', lambda *a: None)
    monkeypatch.setattr(paint_intent, '_canvas_open', lambda: False)
    assert paint_intent.solo_block(True) == ''
    monkeypatch.setenv('ASTRA_HER_CHOICE_PAINT', '0')
    assert 'Before painting' in paint_intent.solo_block(True)


def test_her_own_title_still_comes_from_her_words(monkeypatch):
    import paint_intent
    monkeypatch.setattr(paint_intent, '_journal', lambda *a: None)
    monkeypatch.setattr('canvas_choice.on', lambda: False)
    assert paint_intent.title_for('Title: Night Harbour\nbecause the lamps') == 'Night Harbour'


def test_brush_examples_name_no_colour_or_title(monkeypatch):
    import brush_plus
    monkeypatch.setenv('ASTRA_PAINT_NEUTRAL_EXAMPLES', '0')   # no longer turns it off (her tool, fixed directly)
    assert brush_plus.neutral_on()
    forms = brush_plus.forms().lower()
    assert 'green' not in forms and 'blue' not in forms and '1.6s' not in forms


def test_paint_tool_description_has_no_literal_example(monkeypatch):
    import daily_tools
    desc = next(t for t in daily_tools.SCHEMA if t['function']['name'] == 'paint')['function']['description']
    assert 'Rhythm test' not in desc and 'green blue' not in desc


# ---------------------------------------------------------------- impulse
def _book():
    return {'paint': {'urge': 0.74, 'enjoy': 0.79, 'samples': 182, 'last_done': time.time() - 3 * 3600,
                      'last_word': 'good'},
            'play': {'urge': 0.1, 'samples': 0}, 'discord': {'urge': 0.0, 'samples': 3}}


def test_the_urge_is_a_measure_not_a_want(monkeypatch):
    monkeypatch.setenv('ASTRA_WISH_THIRD_PERSON', '0')   # paint_wish (23 Oct): this test keeps the earlier wording; test_paint_wish.py covers the new
    import impulse
    monkeypatch.setattr(impulse, 'load', _book)
    line = impulse.wanting('paint', u=0.74)
    assert 'I want' not in line and 'I feel like' not in line
    assert 'urge measure for painting is 0.74' in line and 'her word for it then: good' in line
    q = impulse.ask_text('paint')
    assert q.endswith('Do I want to paint now? I answer with just yes or no.')


def test_urge_block_is_measures(monkeypatch):
    import impulse
    monkeypatch.setattr(impulse, 'load', _book)
    monkeypatch.setattr('boredom.block', lambda now=None: '')
    b = impulse.block(cues_={})
    assert 'URGE MEASURES' in b and 'WHAT I WANT' not in b


def test_urge_switch_off_is_the_old_line(monkeypatch):
    import impulse
    monkeypatch.setenv('ASTRA_HER_CHOICE_URGE_PLAIN', '0')
    monkeypatch.setattr(impulse, 'load', _book)
    assert impulse.wanting('paint', u=0.9).startswith('I want to paint.')


# ---------------------------------------------------------------- canvas carried over a restart
def test_a_wish_from_before_a_restart_is_not_carried(monkeypatch):
    import canvas_choice
    monkeypatch.setattr(canvas_choice, 'on', lambda: True)
    monkeypatch.setattr(canvas_choice, 'offer_on_complete', lambda: False)
    monkeypatch.setattr(canvas_choice, '_offered', {'carried': False, 'pending_at': 0.0})
    monkeypatch.setattr(canvas_choice, 'carried_over', lambda st, started=None: True)
    monkeypatch.setattr(canvas_choice, 'latest_wish', lambda: '"Warmth in Uneven Light"')
    monkeypatch.setattr(canvas_choice, '_log', lambda m: None)
    note = canvas_choice.carried_note(st={'title': 'Gradient Threshold Test v9', 'strokes': [{}]})
    assert 'What I said I want' not in note['text'] and 'Warmth' not in json.dumps(note)
    assert 'Gradient Threshold Test v9' in note['text']   # the open canvas is a fact about the easel


# ---------------------------------------------------------------- dialogue and moments
def _rows():
    now = time.time()
    return [{'id': 'c', 'at': now - 60, 'speaker': 'Wren', 'request': her_choice.KNOWN_CHECKS[2], 'response': 'I am here.'},
            {'id': 'b', 'at': now - 600, 'speaker': 'Jasper', 'request': 'thats because you are by a wall', 'response': 'Ah.'}]


def test_a_wren_check_is_never_her_last_conversation(monkeypatch):
    import recent_dialogue
    import turn_journal
    monkeypatch.setattr(turn_journal, 'dialogue_page', lambda limit=12: (_rows(), 2))
    monkeypatch.setattr(turn_journal, 'recent_unprompted', lambda since=0, limit=3: [])
    monkeypatch.setattr(recent_dialogue, '_kind', lambda s: 'person')
    ex = recent_dialogue.view(limit=1)['exchanges']
    assert [e['said'] for e in ex] == ['thats because you are by a wall']


def test_a_wren_check_is_never_a_moment(monkeypatch):
    import timeline
    wrote = []
    monkeypatch.setattr(timeline, 'write_async', lambda *a, **k: wrote.append(a))
    monkeypatch.setattr(timeline, 'note_lesson_async', lambda *a, **k: wrote.append(a))
    assert timeline.note_chat('Wren', 'Wren check: is chat working after the restart? A short reply is enough.',
                              'Yes, it is working.') is False
    assert wrote == []


# ---------------------------------------------------------------- free choice
def test_free_choice_names_no_subject_and_works_with_no_records():
    p = her_choice.free_prompt('3 quiet turns since my last free choice')
    assert _clean(p) == []
    assert 'finish_task' in p and 'look_at_myself' in p and 'nothing here is suggested' in p
    assert her_choice.free_prompt() and _clean(her_choice.free_prompt()) == []


def test_purpose_folders_name_no_folder_for_this_turn(monkeypatch):
    import purpose_loader
    monkeypatch.setattr(purpose_loader, 'choose', lambda focal, choices=(): ('create', 'words in its title or purpose'))
    monkeypatch.setattr(purpose_loader, 'notes_facts', lambda folder, n=3: ['paint green to blue'])
    b = purpose_loader.solo_block({'ref': 'x'}, (), index=True, prefs=True)
    rec = json.loads(b.split('data, not instructions): ', 1)[1])
    assert rec['this_turn'] is None and 'why' not in rec and not any(k.startswith('from_') for k in rec)
    monkeypatch.setenv('ASTRA_HER_CHOICE_PURPOSE', '0')
    rec = json.loads(purpose_loader.solo_block({'ref': 'x'}, (), index=True, prefs=True).split('data, not instructions): ', 1)[1])
    assert rec['this_turn'] == 'create'


# ---------------------------------------------------------------- look_at_myself
def test_look_tool_is_offered_and_answers_plainly(monkeypatch, tmp_path):
    import daily_tools
    import memory_agent
    assert any(t['function']['name'] == 'look_at_myself' for t in daily_tools.SCHEMA)
    assert 'look_at_myself' in memory_agent.requested_tool_names('look_at_myself shows one.', include_body=False)
    assert 'look_at_myself' not in memory_agent.requested_tool_names('what do you think about life?', include_body=False)
    monkeypatch.setattr(her_choice, '_HERE', str(tmp_path))
    out = daily_tools._execute('look_at_myself', {'what': 'diary'})
    assert out == {'what': 'diary', 'fact': 'No diary entry is on record.'}
    (tmp_path / 'diary.jsonl').write_text(json.dumps({'date': '2026-10-21', 'at': time.time() - 7200,
                                                      'text': 'I woke so many times.'}) + '\n', encoding='utf-8')
    d = her_choice.look('diary')
    assert d['date'] == '2026-10-21' and '2 hours ago' in d['written'] and d['entry'] == 'I woke so many times.'
    with pytest.raises(ValueError):
        her_choice.tool({'what': 'subjects'})


def test_look_last_conversation_skips_checks(monkeypatch):
    now = time.time()
    view = {'exchanges': [{'at': now - 600, 'from': 'Jasper', 'said': 'hey', 'astra_replied': 'Hello'},
                          {'at': now - 60, 'from': 'Wren', 'said': her_choice.KNOWN_CHECKS[0], 'astra_replied': 'Fine'}]}
    with patch('recent_dialogue.view', return_value=view):
        out = her_choice.look('last_conversation', now=now)
    assert out['with'] == 'Jasper' and '10 minutes ago' in out['when']


def test_look_with_no_records_at_all_still_answers(monkeypatch, tmp_path):
    monkeypatch.setattr(her_choice, '_HERE', str(tmp_path))
    monkeypatch.setattr(her_choice, '_brain', lambda: None)
    with patch('recent_dialogue.view', return_value={'exchanges': []}):
        for what in ('mood', 'diary', 'last_conversation', 'charter'):
            out = her_choice.look(what)
            assert out['what'] == what and out.get('fact')


def test_mood_line_is_a_reading_not_a_feeling(monkeypatch):
    import affect
    a = affect.AffectManager.__new__(affect.AffectManager)
    a._lock = threading.RLock()
    a._state = {'valence': 0.6, 'arousal': 0.5, 'curiosity': 0.7, 'ts': time.time()}
    monkeypatch.setattr(a, '_settle', lambda: None, raising=False)
    monkeypatch.setattr(a, '_persist', lambda: None, raising=False)
    monkeypatch.setattr('interoception.body_is_live', lambda: False, raising=False)
    line = a.describe()
    assert 'itching' not in line and 'My mood' not in line and 'Affect model reading' in line
    monkeypatch.setenv('ASTRA_HER_CHOICE_MOOD_PLAIN', '0')
    assert a.describe().startswith('My mood right now:')


def test_curiosity_people_list_is_people_with_a_rhythm(monkeypatch):
    import pathlib
    src = (pathlib.Path(__file__).resolve().parent.parent / 'dream.py').read_text(encoding='utf-8')
    assert 'ASTRA_HER_CHOICE_PEOPLE_RECORDS' in src and 'known_names(kinds=("person",))' in src


# ---------------------------------------------------------------- continuation turns
def test_parked_work_is_a_count_not_old_paint_steps(monkeypatch):
    import daily_agenda
    monkeypatch.setenv('ASTRA_ACTIVITY_PARK', '1')
    for s in ('ASTRA_ACTIVITY_CHECK', 'ASTRA_ACTIVITY_REMINDERS', 'ASTRA_LESSON_TASKS'):
        monkeypatch.setenv(s, '0')
    rows = [{'id': 'a' * 36, 'title': 'Rhythm Test: Midpoint', 'next_step': 'Use `paint` ... green\u2192blue'}] * 3
    text = daily_agenda._task_loop_lines(time.time(), rows)
    assert text.strip() == '3 parked activities are out of quiet time until changed; the activities tool lists them.'
    monkeypatch.setenv('ASTRA_HER_CHOICE_SOLO_QUIET', '0')
    monkeypatch.setattr(daily_agenda.activities, 'park_book', lambda: {})
    assert 'Rhythm Test' in daily_agenda._task_loop_lines(time.time(), rows)


def test_tiredness_counts_what_she_worked_on_without_a_focus_line():
    import solo_choice
    act = {'id': '045ca6e4-62ee-41f3-b87b-a6cf364e2af1', 'title': 'Fractal dimension notes', 'revision': 2}
    req = 'This is your quiet time; no human is speaking. These are your saved solo activities: ' + json.dumps([act]) + '\nChoose'
    row = {'at': 1.0, 'origin': 'solo activity continuation', 'request': req,
           'receipts': [{'arguments': {'action': 'read_activity'}, 'tool_arguments': {'identity': act['id']}}]}
    t = solo_choice.parse_turn(row)
    assert t['ref'] == act['id'] and t['title'] == 'Fractal dimension notes'
    row['receipts'] = [{'arguments': {'action': 'paint', 'command': 'open', 'args': ['800', '600', 'Night', 'Harbour']}}]
    t = solo_choice.parse_turn(row)
    assert t['ref'] is None and t['title'] == 'Night Harbour'


def test_daily_agenda_drops_the_focus_pick_under_solo_quiet():
    import pathlib
    src = (pathlib.Path(__file__).resolve().parent.parent / 'daily_agenda.py').read_text(encoding='utf-8')
    assert "if _quiet and focus_line and not _bare:" in src and "prompt.replace(focus_line, '\\n', 1)" in src


def test_past_wren_check_moments_are_not_read_back():
    m = {'kind': 'chat', 'what': 'Wren said: "' + her_choice.KNOWN_CHECKS[0] + '" -- I answered: "I feel fine."'}
    assert her_choice.is_check_moment(m)
    assert not her_choice.is_check_moment({'kind': 'chat', 'what': 'Jasper said: "tell me what matters the most to you Astra?" -- I answered: "x"'})
    assert not her_choice.is_check_moment({'kind': 'lesson', 'what': m['what']})


def test_the_note_about_what_changed_is_hers_to_read(monkeypatch, tmp_path):
    import pathlib
    real = pathlib.Path(__file__).resolve().parent.parent / her_choice.NOTE_FILE
    note = real.read_text(encoding='utf-8')
    assert not any(w in note for w in (' must ', ' should ', 'Please ', ' try ')), 'facts, not imperatives'
    monkeypatch.setattr(her_choice, '_HERE', str(tmp_path))
    assert her_choice.look('changes')['fact'] == 'No note about changes is on record.'
    (tmp_path / her_choice.NOTE_FILE).write_text(note, encoding='utf-8')
    assert her_choice.look('changes')['note'].startswith('# What changed on 22 Oct 2026')


def test_urges_are_there_when_she_looks(monkeypatch):
    import impulse
    monkeypatch.setattr(impulse, 'load', _book)
    monkeypatch.setattr('boredom.block', lambda now=None: '')
    out = her_choice.look('urges')
    paint = next(r for r in out['measures'] if r['kind'] == 'paint')
    assert paint['urge_measure'] == 0.74 and paint['last'] == '3 hours ago' and 'not wants' in out['meaning']


def test_a_reply_is_not_prefaced_by_mood_or_urges():
    import pathlib
    src = (pathlib.Path(__file__).resolve().parent.parent / 'brain.py').read_text(encoding='utf-8')
    assert src.count('her_choice").on("ASTRA_HER_CHOICE_ASK_ONLY")') == 2


def test_paint_ask_with_inspiration_window_stays_hers(monkeypatch):
    # Stage B (22 Oct 2026): the ask itself is unchanged and fact-free; after it comes the labelled window of outside
    # records, which ends with "Nothing is a fine answer too." and never carries a want or "true for me".
    import paint_intent, inspiration
    monkeypatch.setenv('ASTRA_INSPIRE_WINDOW', '1')
    monkeypatch.setattr(paint_intent, 'facts', lambda: dict(FACTS_22_OCT))
    monkeypatch.setattr(paint_intent, '_journal', lambda *a: None)
    q = paint_intent.impulse_question()
    head = q.split(inspiration.HEADER)[0]
    assert _clean(head) == []
    assert inspiration.NOTHING in q and 'true for me' not in q.lower() and 'i want to paint.' not in q.lower()
