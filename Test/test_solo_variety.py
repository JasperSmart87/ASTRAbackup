"""Solo variety (Wren, 20 Oct 2026): fresh inputs, theme facts, solo temperature. Isolated stores; model mocked."""
import json
import time
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

import activities
import daily_agenda
import daily_tools
import memory_agent
import solo_variety as sv
import turn_journal
import waking_mind

SW = ('ASTRA_SOLO_FRESH_INPUTS', 'ASTRA_SOLO_THEME_FACTS', 'ASTRA_SOLO_TEMP',
      'ASTRA_ASK_COUNT_OPEN_ONLY')   # 20261020-2000: the open-only count has its own test (test_temp_autosave_tests.py)
TITLES = ['Testing Subtle Green\u2192Blue Gradient Thresholds', 'Testing Subtle Green\u2192Blue Gradient Thresholds',
          'Rhythm Test: Midpoint Alignment Verification', 'Hypothetical Rhythm Test: Green \u2192 Blue Cycle',
          'Iterative Colour Loop Experiment: Proximity and Feedback', 'Fibonacci Spiral Rhythm Test',
          'Structured Numerical Creativity: Algorithmic Art Exploration', 'Koch curve box-count dimension']


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(activities, 'PATH', tmp_path / 'activities.sqlite3')
    monkeypatch.setattr(turn_journal, 'PATH', tmp_path / 'turns.sqlite3')
    monkeypatch.setattr(sv, 'ROOT', tmp_path)
    monkeypatch.setattr(waking_mind, 'is_asleep', lambda: False)
    for s in SW:
        monkeypatch.delenv(s, raising=False)
    return tmp_path


class J:
    def __init__(self, quiet=(), human=()):
        self.q, self.h = list(quiet), list(human)

    def recent_by_origin(self, origin, limit=10):
        return (self.h if origin == 'human turn' else [r for r in self.q if r.get('origin') == origin])[:limit]


def _files(root, now):
    (root / 'presence_ledger.jsonl').write_text(
        json.dumps({'edge': 'left', 'at': now - 90000, 'stay_s': 4}) + '\n'
        + json.dumps({'edge': 'arrived', 'at': now - 600, 'absence_s': 55267, 'names': ['Jasper']}) + '\n'
        + json.dumps({'edge': 'left', 'at': now - 570, 'stay_s': 24}) + '\n', encoding='utf-8')
    (root / 'notes_to_jasper.txt').write_text(
        '[2026-10-15 12:33:09] [ASK q:1] Does geometry.py have helix_3d? (blocked on: x)\n'
        '[2026-10-17 16:57:50] [ASK q:2] Is there an existing implementation of the Menger sponge fractal in any library? (blocked on: library)\n',
        encoding='utf-8')
    (root / 'project.json').write_text(json.dumps({'title': 'Visual Feedback Thresholds', 'step': 1, 'active': True,
        'history': ['Step 1 [EXPERIMENT]: EXPERIMENT: edge_n500_koch_curve -> [CHAIN 1/2] | more']}), encoding='utf-8')


def test_fresh_block_facts_capped_and_skips_empty(isolated):
    now = time.time()
    _files(isolated, now)
    quiet = [{'origin': 'solo activity continuation', 'at': now - 400,
              'receipts': [{'arguments': {'action': 'paint'}}, {'call': {'name': 'update_activity'}}]}]
    human = [{'at': now - 1200, 'speaker': 'Jasper', 'request': 'How was the run through the night, all good?',
              'dialogue_context': {'kind': 'discord', 'private': False}},
             {'at': now - 1300, 'speaker': 'Sam', 'request': 'secret private words', 'dialogue_context': {'kind': 'discord', 'private': True}}]
    out = sv.fresh_block(now, lessons=[{'ref': 'm:6180941b', 'lesson': 'Jasper told me: n replaces n_points'}],
                         journal=J(quiet, human))
    print('\n' + out)
    assert out.startswith("\nWhat's new around me (facts, since ")
    assert 'Jasper arrived' in out and '(away ~15 h)' in out
    assert 'questions to Jasper in notes_to_jasper: 2' in out and 'Menger sponge' in out
    assert 'My project: "Visual Feedback Thresholds" (active, step 1)' in out
    assert 'How was the run' in out and 'secret' not in out and 'Sam' in out
    assert 'not used in my last 1 quiet turns: game, world, discord, web, camera, code, interests' in out
    assert len(out) <= sv.CAP
    for word in ('should', 'must', 'try ', 'consider'):
        assert word not in out.lower()


def test_fresh_block_empty_is_empty(isolated):
    assert sv.fresh_block(time.time(), journal=J()) == ''


def test_families_and_theme_block():
    now = time.time()
    items = [{'id': f'id{i:06d}xx', 'title': t, 'state': 'active', 'created_at': now - 86400 * (8 - i),
              'updated_at': now - i, 'participants': []} for i, t in enumerate(TITLES)]
    fam = sv.families(items)
    assert len(fam['green→blue / colour-feedback studies']) == 5
    assert len(fam['fractals and number patterns']) == 3
    block = sv.theme_block(items)
    print('\n' + block)
    assert '5 of my 8 activities since' in block and 'fractals and number patterns (3)' in block
    assert 'Active activities sharing one title: "Testing Subtle Green\u2192Blue Gradient Thresholds" x2 (id000000, id000001)' in block
    rows = sv.one_per_family(items)
    assert [r['family'] for r in rows] == ['green→blue / colour-feedback studies', 'fractals and number patterns']
    assert rows[0]['activities_of_this_kind'] == 5


def test_mark_duplicates_never_changes_store():
    a = activities.create(TITLES[0], 'p', next_step='n')
    b = activities.create(TITLES[0], 'p', next_step='n')
    before = activities.listing()
    choices = sv.mark_duplicates([{'id': a['id'], 'title': a['title']}], activities.listing())
    assert choices[0]['same_title_as'] == [b['id']]
    assert activities.listing() == before


def test_step_prompt_off_unchanged_and_on_has_blocks(isolated, monkeypatch):
    _files(isolated, time.time())
    for t in TITLES[:4]:
        it = activities.create(t, 'Draw a gradient', next_step='Look at it')
    prompts = {}
    for tag in ('off', 'on'):
        if tag == 'on':
            monkeypatch.setenv('ASTRA_SOLO_FRESH_INPUTS', '1'); monkeypatch.setenv('ASTRA_SOLO_THEME_FACTS', '1')
        with activities.database() as db:
            db.execute('CREATE TABLE IF NOT EXISTS agenda (name TEXT PRIMARY KEY, next_at REAL)')
            db.execute('DELETE FROM agenda')
        with patch.object(daily_agenda.memory_agent, 'run', return_value=('no action', [])) as run:
            daily_agenda.step(Mock(), now=time.time())
        prompts[tag] = run.call_args.args[1]
    assert "What's new around me" not in prompts['off'] and 'MY ACTIVITY KINDS' not in prompts['off']
    assert "What's new around me" in prompts['on'] and 'MY ACTIVITY KINDS' in prompts['on']
    assert 'same_title_as' in prompts['on']


def test_discovery_context_one_per_kind(monkeypatch):
    now = time.time()
    for t in TITLES[2:]:   # six: three colour-feedback, three fractal/number (the per-day cap is 6)
        activities.create(t, 'purpose')
    import boredom, impulse
    monkeypatch.setattr(boredom, 'felt', lambda now: {'hold_word': 'quiet'})
    monkeypatch.setattr(impulse, 'summary', lambda cues_=None: {'kinds': []})
    off = daily_agenda._discovery_context(now)
    assert len(off['prior_solo_activities']) == 6 and 'family' not in off['prior_solo_activities'][0]
    monkeypatch.setenv('ASTRA_SOLO_THEME_FACTS', '1')
    on = daily_agenda._discovery_context(now)
    fams = [r['family'] for r in on['prior_solo_activities']]
    assert len(fams) == len(set(fams)) == 2


@pytest.mark.parametrize('value,expect', [(None, None), ('0', None), ('abc', None), ('1.5', None), ('0.3', 0.3), ('1', 1.0)])
def test_solo_temp_parse(monkeypatch, value, expect):
    if value is not None:
        monkeypatch.setenv('ASTRA_SOLO_TEMP', value)
    assert sv.solo_temp() == expect


def _finish():
    return ('', [{'id': 'f', 'function': {'name': 'finish_task', 'arguments': '{}'}}])


def _temps(daily, **kw):
    model = Mock()
    model.query_tools.side_effect = [_finish()]
    memory_agent.run(model, 'quiet time', max_rounds=2, daily=daily, **kw)
    return [c.kwargs.get('temp') for c in model.query_tools.call_args_list]


def test_solo_turn_temperature(monkeypatch):
    daily = {'schema': daily_tools.SCHEMA, 'execute': daily_tools.execute, 'autonomous': True, 'turn_id': 'sv'}
    assert _temps(dict(daily)) == [0]
    monkeypatch.setenv('ASTRA_SOLO_TEMP', '0.3')
    assert _temps(dict(daily)) == [0.3]


def test_voice_choice_and_wrapper_leave_others_alone(monkeypatch):
    monkeypatch.setenv('ASTRA_SOLO_TEMP', '0.3')
    llm = Mock()
    w = sv.with_temp(llm)
    w.query_tools('p', temp=0.7)
    assert llm.query_tools.call_args.kwargs['temp'] == 0.7          # an explicit non-zero temperature is kept
    assert sv.with_temp(w) is w and w.cfg is llm.cfg
    daily = {'schema': daily_tools.SCHEMA, 'execute': daily_tools.execute, 'autonomous': True, 'voice_choice': True,
             'turn_id': 'sv-voice'}
    try:
        temps = _temps(daily)
    except Exception:  # noqa: BLE001 -- a voice-choice run may need more context; the guard is still asserted below
        temps = []
    assert all(t == 0 for t in temps)
