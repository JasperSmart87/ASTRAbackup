import json
import sqlite3

import memory_agent
import memory_catalog
import recent_dialogue
import turn_journal


def test_search_pages_and_full_record_survive_reopen(tmp_path, monkeypatch):
    monkeypatch.setattr(memory_catalog, 'PATH', tmp_path / 'catalog.sqlite3')
    content = 'orchid ' + 'long remembered passage ' * 350 + ' final detail'
    identity = memory_catalog.capture('conversation', 'long', {'speaker':'Zed'}, content)
    for i in range(6):
        memory_catalog.capture('conversation', str(i), {'speaker':'Jasper'}, f'orchid record {i}')
    found, offset = [], 0
    while offset is not None:
        page = memory_agent.execute({'action':'search','text':'orchid','offset':offset}, '')
        found.extend(r['id'] for r in page['memories'])
        offset = page['next_offset']
    assert len(found) == len(set(found)) == 7
    assert identity in found
    chunks, start = [], 0
    while start is not None:
        result = memory_agent.execute({'action':'read_memory','identity':identity,'start':start}, '')['memory']
        chunks.append(result['text'])
        start = result['next_start']
    assert ''.join(chunks) == content
    # Each tool call opens and closes SQLite; no in-process memory supplies this.
    assert result['source'] == 'conversation'


def test_many_solo_turns_do_not_hide_dialogue_and_counts_are_exact(tmp_path, monkeypatch):
    monkeypatch.setattr(turn_journal, 'PATH', tmp_path / 'turns.sqlite3')
    # Avoid writing test references into the live continuity ledger.
    import continuity_ledger
    monkeypatch.setattr(continuity_ledger, 'bridge_ref', lambda *a, **k: None)
    for i in range(7):
        turn_journal.record('Zed', f'question {i}', f'answer {i}', [])
    for i in range(105):
        turn_journal.record('', 'solo work', 'done', [], origin='solo activity continuation')
    page = recent_dialogue.view()
    assert [e['said'] for e in page['exchanges']] == [f'question {i}' for i in range(3,7)]
    assert page['earlier_turns_not_shown'] == 3
    assert page['partial'] is True


def test_failed_journal_read_is_not_claimed_as_empty_memory(monkeypatch):
    def fail(**kwargs):
        raise sqlite3.OperationalError('unavailable')
    monkeypatch.setattr(turn_journal, 'dialogue_page', fail)
    result = recent_dialogue.view()
    assert result['partial'] is True
    assert result['earlier_turns_not_shown'] is None
    assert result['scope'] == 'recent dialogue unavailable'


def test_answer_context_retains_distinct_memory_pages(monkeypatch):
    from unittest.mock import Mock
    import action_report
    import grounded_present
    monkeypatch.setattr(action_report, 'describe', lambda receipts: None)
    receipts = [{'arguments':{'action':'read_memory','identity':'same','start':start},
                 'success':True,'result':{'memory':{'id':'same','source':'conversation',
                     'text':text,'excerpt_start':start,'characters':3500,'next_start':following}}}
                for start,text,following in [(0,'first page',3000),(3000,'final page',None)]]
    llm=Mock();llm.query.return_value='Remembered.'
    memory_agent.reply(llm,'recall',{},[],receipts,watch_evidence={})
    system=llm.query.call_args.kwargs['system']
    assert 'first page' in system and 'final page' in system
    views=grounded_present._retrievals(receipts)
    assert [v['more_beyond_this_window'] for v in views] == [True,False]
