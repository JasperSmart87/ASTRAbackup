"""Free-choice cadence, satiation and unchanged fact (Wren, 20 Oct 2026). Isolated stores; model mocked."""
import json
import time
from unittest.mock import Mock, patch

import pytest

import activities
import resources
import daily_agenda
import solo_choice as sc
import turn_journal
import waking_mind

SW = ('ASTRA_FREE_CHOICE_CADENCE', 'ASTRA_FREE_CHOICE_EVERY', 'ASTRA_SOLO_SATIATION', 'ASTRA_SOLO_UNCHANGED_FACT')


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(activities, 'PATH', tmp_path / 'activities.sqlite3')
    monkeypatch.setattr(turn_journal, 'PATH', tmp_path / 'turns.sqlite3')
    monkeypatch.setattr(sc, 'STATE', str(tmp_path / 'satiation.json'))
    monkeypatch.setattr(waking_mind, 'is_asleep', lambda: False)
    monkeypatch.setattr(resources, 'pressures', lambda *a, **k: [])  # the PC's real RAM/body pressures can take the focus otherwise
    for s in SW:
        monkeypatch.delenv(s, raising=False)
    return tmp_path


def row(at, origin=sc.CONT, ref='a', rev=1, title='Gradient study'):
    req = ('This is your quiet time; no human is speaking. These are your saved solo activities: '
           + json.dumps([{'id': ref, 'title': title, 'revision': rev, 'purpose': 'green blue gradient'}])
           + f'\nIn focus this cycle: {title} (eligible because active_activity). The others are listed for context only.\n')
    return {'at': at, 'origin': origin, 'request': req if origin == sc.CONT else 'free'}


def test_parse_history_and_tiredness_grow_and_fade():
    now = time.time()
    rows = [row(now - 60 * i) for i in range(1, 13)]
    turns = sc.history(now, rows=rows)
    assert turns[0]['ref'] == 'a' and turns[0]['rev'] == 1 and turns[0]['family'].startswith('green')
    t = sc.tiredness({'id': 'a', 'title': 'Gradient study', 'purpose': 'green blue gradient'}, turns, now)
    assert t['in_a_row'] == 12 and t['tired'] > 0.9 and t['kind_tired'] > 0.9
    later = sc.tiredness({'id': 'a', 'title': 'Gradient study'}, turns, now + 9 * 3600)
    assert later['tired'] < 0.2                                   # hours away
    other = turns + [] 
    other = sc.history(now, rows=rows + [row(now - 1, ref='b', title='Koch curve dimension')] * 1)
    mixed = sc.history(now + 10, rows=[row(now + 10 - i, ref='b', title='Koch curve') for i in range(1, 6)] + rows)
    assert sc.tiredness({'id': 'a', 'title': 'Gradient study'}, mixed, now + 10)['tired'] < t['tired']   # other work
    assert sc.tiredness({'id': 'a', 'title': 'Gradient study'}, mixed, now + 10)['in_a_row'] == 0


def test_cadence_every_nth_and_stuck(monkeypatch):
    now = time.time()
    monkeypatch.setenv('ASTRA_FREE_CHOICE_EVERY', '4')
    item = {'id': 'a', 'revision': 1, 'title': 'Gradient study'}
    assert sc.cadence_due([item], now, turns=sc.history(now, rows=[row(now - 60, origin=sc.FREE), row(now - 120)])) is None
    assert 'one in every 4' in sc.cadence_due([item], now, turns=sc.history(now, rows=[row(now - 60 * i) for i in (1, 2, 3)] + [row(now - 300, origin=sc.FREE)]))
    stuck = sc.cadence_due([dict(item, title='X')], now, turns=sc.history(now, rows=[row(now - 60 * i, title='X') for i in (1, 2, 3, 4)]))
    assert stuck  # either rule; both are facts
    after_free = [row(now - 60), row(now - 120), row(now - 180, origin=sc.FREE)] + [row(now - 600 - 60 * i) for i in range(8)]
    assert sc.cadence_due([item], now, turns=sc.history(now, rows=after_free)) is None  # a free choice resets both counts
    assert sc.unchanged(item, sc.history(now, rows=[row(now - 60), row(now - 120, rev=0)])) == 1


def test_facts_block_wording(monkeypatch):
    monkeypatch.setenv('ASTRA_REAPPRAISE_WORDING', '0')   # the old first-person wording (reappraisal R1 off)
    now = time.time()
    rows = [row(now - 60 * i) for i in range(1, 6)]
    item = {'id': 'a', 'title': 'Gradient study', 'revision': 1, 'updated_at': now - 3600, 'purpose': 'green blue'}
    b = sc.facts_block(item, now, turns=sc.history(now, rows=rows))
    assert 'MY TIREDNESS' in b and 'the last 5 in a row' in b and 'UNCHANGED: "Gradient study" is at revision 1' in b
    assert 'Pausing it with a review time and rewriting its next step are both available' in b
    for bad in ('You must', 'You should', 'Do not ', 'Never ', 'Always '):
        assert bad not in b
    assert sc.facts_block(item, now, turns=[], satiation=True, unchanged_fact=True) == ''
    assert 'UNCHANGED' not in sc.facts_block(item, now, turns=sc.history(now, rows=rows), unchanged_fact=False)


def test_tire_lowers_only_the_tired_candidate_and_keeps_enjoy(tmp_path):
    now = time.time()
    class Space:
        candidates = {'activity:a': {'kind': 'activity', 'ref': 'a', 'priority': 0.0},
                      'activity:b': {'kind': 'activity', 'ref': 'b', 'priority': 0.0}}
    items = {'a': {'id': 'a', 'title': 'Gradient study'}, 'b': {'id': 'b', 'title': 'Koch curve'}}
    sc.tire(Space, now, turns=sc.history(now, rows=[row(now - 60 * i) for i in range(1, 6)]), items=items)
    assert Space.candidates['activity:a']['priority'] < -0.5 and Space.candidates['activity:b']['priority'] == 0.0
    assert json.load(open(sc.STATE))['activities'][0]['id'] == 'a'


def _make():
    item = activities.create('Gradient study', 'green blue gradient')
    return activities.change(item['id'], 1, 'save', next_step='Paint the next gradient')


def test_step_cadence_turn_is_free_choice_with_activity_as_option(monkeypatch):
    monkeypatch.setenv('ASTRA_FREE_CHOICE_CADENCE', '1')
    monkeypatch.setenv('ASTRA_FREE_CHOICE_EVERY', '2')
    item = _make()
    base = time.time() + 5
    prompts = []
    with patch.object(daily_agenda.memory_agent, 'run', side_effect=lambda llm, p, **k: (prompts.append(p), ('ok', []))[1]):
        assert daily_agenda.step(Mock(), now=base, allow_discovery=True) is not None
        assert daily_agenda.step(Mock(), now=base + 301, allow_discovery=True) is not None
    assert 'In focus this cycle' in prompts[0] and 'free choice on my' not in prompts[0]
    assert 'free choice on my quiet-time cadence' in prompts[1] and 'Gradient study' in prompts[1]
    assert 'rest, or leaving things alone' in prompts[1]
    assert turn_journal.recent()[0]['origin'] == sc.FREE
    assert activities.get(item['id'])['revision'] == item['revision'] and activities.get(item['id'])['state'] == 'active'


def test_step_all_off_is_unchanged(monkeypatch):
    _make()
    base = time.time() + 5
    prompts = []
    with patch.object(daily_agenda.memory_agent, 'run', side_effect=lambda llm, p, **k: (prompts.append(p), ('ok', []))[1]):
        for i in range(3):
            daily_agenda.step(Mock(), now=base + 301 * i, allow_discovery=True)
    assert all('In focus this cycle' in p and 'MY TIREDNESS' not in p and 'UNCHANGED' not in p for p in prompts)
    assert all(r['origin'] == sc.CONT for r in turn_journal.recent()[:3])


def test_step_facts_on(monkeypatch):
    monkeypatch.setenv('ASTRA_SOLO_SATIATION', '1')
    monkeypatch.setenv('ASTRA_SOLO_UNCHANGED_FACT', '1')
    _make()
    base = time.time() + 5
    prompts = []
    with patch.object(daily_agenda.memory_agent, 'run', side_effect=lambda llm, p, **k: (prompts.append(p), ('ok', []))[1]):
        for i in range(4):
            daily_agenda.step(Mock(), now=base + 301 * i, allow_discovery=True)
    assert 'MY TIREDNESS' not in prompts[0] and 'MY TIREDNESS' in prompts[1]
    assert 'UNCHANGED' in prompts[3] and 'UNCHANGED' not in prompts[1]


def test_facts_block_wording_reappraise(monkeypatch):
    """ASTRA_REAPPRAISE_WORDING (default on): the same record in the third person, options with 'nothing'."""
    monkeypatch.delenv('ASTRA_REAPPRAISE_WORDING', raising=False)
    now = time.time()
    rows = [row(now - 60 * i) for i in range(1, 6)]
    item = {'id': 'a', 'title': 'Gradient study', 'revision': 1, 'updated_at': now - 3600, 'purpose': 'green blue'}
    b = sc.facts_block(item, now, turns=sc.history(now, rows=rows))
    assert 'HER TIREDNESS' in b and 'she has spent 5 quiet turns' in b and 'the last 5 in a row' in b
    assert 'UNCHANGED: "Gradient study" is at revision 1' in b and 'nothing' in b and 'update_activity' in b
    assert 'MY TIREDNESS' not in b and 'I have spent' not in b
