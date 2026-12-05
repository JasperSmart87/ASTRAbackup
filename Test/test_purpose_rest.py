"""Rest of the purpose-folder phases (Wren, 20 Oct 2026). Isolated stores and folders; model mocked."""
import json
import time
from unittest.mock import Mock, patch

import pytest

import activities
import daily_agenda
import memory_agent
import purpose_loader as pl
import purpose_rest as pr
import purpose_steps as ps
import resources
import turn_journal
import waking_mind

SW = ('ASTRA_PURPOSE_SOLO_PROMPT', 'ASTRA_PURPOSE_VOICE', 'ASTRA_PURPOSE_EVERY_ROUND', 'ASTRA_PURPOSE_CHAT_RULES',
      'ASTRA_PURPOSE_SOLO_TOOLS', 'ASTRA_FREE_CHOICE_CADENCE', 'ASTRA_SOLO_SATIATION', 'ASTRA_SOLO_UNCHANGED_FACT')


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(activities, 'PATH', tmp_path / 'activities.sqlite3')
    monkeypatch.setattr(turn_journal, 'PATH', tmp_path / 'turns.sqlite3')
    monkeypatch.setattr(pl, '_COUNTS', str(tmp_path / 'counts.json'))
    monkeypatch.setattr(waking_mind, 'is_asleep', lambda: False)
    monkeypatch.setattr(resources, 'pressures', lambda *a, **k: [])
    d = tmp_path / 'purposes'
    for f in pl.FOLDERS:
        (d / f).mkdir(parents=True)
        for n in ('NOTES.md', 'JASPER.md', 'LESSONS.md'):
            (d / f / n).write_text('', encoding='utf-8')
    (d / 'voice-call' / 'JASPER.md').write_text('# v\n\n- 2026-09-26 19:33 BST · Jasper likes hearing my voice *(people.json Jasper.facts[5])*\n', encoding='utf-8')
    monkeypatch.setattr(pl, '_DIR', str(d))
    for s in SW:
        monkeypatch.delenv(s, raising=False)
    return tmp_path


def test_explore_paragraph_is_the_code_text_and_comes_back_with_the_folder():
    src = open(daily_agenda.__file__, encoding='utf-8').read()
    assert "'Do not create duplicate projects. Rest and leaving things alone remain valid. '" in src
    x = pr.explore_extras('explore')
    assert x['explore_paragraph'] == pr.EXPLORE_PARAGRAPH.strip() and 'saved_interests' in x
    assert pr.explore_extras('interests') and pr.explore_extras('paint') == {}
    line = pr.interests_line()
    assert 'explore folder' in line
    for bad in ('Use ', 'You ', 'Do not', 'must', 'should'):
        assert bad not in line


def test_every_round_copies_the_record_once():
    block = pr.MARK + '{"this_turn": "create"}'
    g = 'system one' + block + '\nUse select_tools to load'
    out = pr.every_round('You are Astra using your easel.', g)
    assert out.endswith(block) and pr.every_round(out, g) == out
    assert pr.every_round('x', 'no record') == 'x'


def test_voice_block_is_capped_facts():
    b = pr.voice_block()
    assert b.startswith(pr.MARK) and 'voice-call' in b and 'hearing my voice' in b and len(b) <= pr.VOICE_CAP + len(pr.MARK)


def test_rules_back_when_tool_or_folder_loads_and_never_twice():
    lines = ps.rule_lines(memory_agent.SYSTEM)
    assert lines.get('watch') and lines.get('learning')
    g = ps.chat_rules(memory_agent.SYSTEM + '\n', memory_agent.SYSTEM, {'read_person'})
    assert lines['watch'] not in g and lines['learning'] not in g
    assert pr.rules_back({'read_watch_history'}, 'watch', memory_agent.SYSTEM, g)['rules_for_loaded_tools'] == [lines['watch']]
    assert pr.rules_back(set(), 'conversation', memory_agent.SYSTEM, g)['rules_for_loaded_tools'] == [lines['watch']]
    assert pr.rules_back(set(), 'code-research', memory_agent.SYSTEM, g)['rules_for_loaded_tools'] == [lines['learning']]
    assert pr.rules_back({'read_watch_history'}, 'watch', memory_agent.SYSTEM, memory_agent.SYSTEM) == {}


def test_focal_activity_tools_stay_listed(tmp_path):
    aid = '12345678-1234-1234-1234-123456789abc'
    with open(pl._COUNTS, 'w', encoding='utf-8') as fh:
        json.dump({aid: {'create_activity': 2, 'paint': 5}}, fh)
    tools = [{'function': {'name': n}} for n in ('create_activity', 'interests', 'paint', 'finish_task')]
    _, kept = ps.solo_round('', tools, [], 'activities: [{"id": "%s", "title": "t"}]' % aid, memory_agent.TOOL_GROUPS, recent=set())
    names = {t['function']['name'] for t in kept}
    assert 'create_activity' in names and 'interests' not in names and 'paint' in names


def _step_prompts(n=1):
    item = activities.create('Gradient study', 'green blue gradient')
    activities.change(item['id'], 1, 'save', next_step='Paint the next gradient')
    prompts = []
    with patch.object(daily_agenda.memory_agent, 'run', side_effect=lambda llm, p, **k: (prompts.append(p), ('ok', []))[1]):
        for i in range(n):
            daily_agenda.step(Mock(), now=time.time() + 5 + 301 * i, allow_discovery=True)
    return prompts


def test_step_solo_prompt_switch(monkeypatch):
    off = _step_prompts()[0]
    assert 'You may also explore something different' in off and 'explore folder' not in off


def test_step_solo_prompt_on(monkeypatch):
    monkeypatch.setenv('ASTRA_PURPOSE_SOLO_PROMPT', '1')
    on = _step_prompts()[0]
    assert 'You may also explore something different' not in on and 'saved interests are in my explore folder' in on
