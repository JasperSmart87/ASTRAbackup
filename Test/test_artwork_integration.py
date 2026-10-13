"""Artwork integration (2026-09-17): inspection reachable without forcing action; brush sessions on her record with their
actors; retrospective entries distinguishable; a leading-only yes/no for the easel; person interpretations marked.
Isolated: temp journal, temp people book, mock model; no painting performed."""
import json
import os
import time
from unittest.mock import Mock, patch

import pytest

import brush_journal as bj
import grounded_present as gp
import memory_agent
import turn_journal


@pytest.fixture
def journal(tmp_path, monkeypatch):
    monkeypatch.setattr(turn_journal, 'PATH', tmp_path / 'turns.sqlite3')
    return tmp_path


# ---------------------------------------------------------------- reachable, not forced

def test_art_questions_offer_the_paint_tool_and_capability_questions_do_not_paint():
    for q in ('what do you think of your art?', 'do you like the painting you made?', 'is the canvas still open?', 'that picture was nice'):
        assert 'paint' in memory_agent.requested_tool_names(q), q
    assert 'paint' not in memory_agent.requested_tool_names('how is your body?')
    # a question is an offer of the tool, never a call: the loop with a model that answers in prose calls nothing
    llm = Mock(); llm.query_tools.return_value = ('I can paint with a brush tool when I choose to. ', [])
    with patch('body_sense.read', return_value={'skeletal': {'available': False}, 'internal': {'available': False}}), \
         patch('watch_memory.conversation_evidence', return_value={'active': False}), \
         patch('person_memory.profile', side_effect=KeyError('none')), \
         patch.object(memory_agent, 'finish', lambda *a, **k: ('spoken', 'done')):
        import daily_tools
        calls = []
        text, receipts = memory_agent.run(llm, 'can you paint?', 'Jasper', how_known='seen', max_rounds=3,
                                          daily={'schema': daily_tools.SCHEMA, 'execute': lambda n, a, brain=None: calls.append(n) or {}, 'selective_tools': True},
                                          conversation={'emit': lambda s: None})
    offered = [t['function']['name'] for t in llm.query_tools.call_args.kwargs['tools']]
    assert 'paint' in offered and calls == [] and receipts == []


def test_a_follow_up_after_a_painting_exchange_keeps_paint_reachable(journal, monkeypatch):
    tid = turn_journal.record('Jasper', 'paint a red circle', 'In progress.', [], completed=False)
    turn_journal.checkpoint(tid, [{'arguments': {'action': 'paint', 'command': 'stroke'}, 'success': True, 'result': {}}], 'Done: a red circle.', completed=True)
    llm = Mock(); llm.query_tools.return_value = ('It is round. ', [])
    with patch('body_sense.read', return_value={'skeletal': {'available': False}, 'internal': {'available': False}}), \
         patch('watch_memory.conversation_evidence', return_value={'active': False}), \
         patch('person_memory.profile', side_effect=KeyError('none')), \
         patch.object(memory_agent, 'finish', lambda *a, **k: ('spoken', 'done')):
        import daily_tools
        memory_agent.run(llm, 'what do you make of it?', 'Jasper', how_known='seen', max_rounds=2,
                         daily={'schema': daily_tools.SCHEMA, 'execute': lambda n, a, brain=None: {}, 'selective_tools': True},
                         conversation={'emit': lambda s: None})
    offered = [t['function']['name'] for t in llm.query_tools.call_args.kwargs['tools']]
    assert 'paint' in offered                                                        # no keyword in the follow-up


# ---------------------------------------------------------------- the brush session on her record

def test_brush_records_keep_each_step_apart_with_its_actor(journal, tmp_path):
    q = 'A canvas can be opened on your easel … Answer with just yes or no.'
    bj.record_decision(q, 'Since the speaker is identified as "the easel" (a system entity), I will simulate opening…', None)
    bj.record_decision(q, 'Yes.', True)
    bj.record_open('a red circle', {'width': 640, 'height': 480, 'opened_ts': 1000.0})
    png = tmp_path / 'p.png'; png.write_bytes(b'x')
    bj.record_save('a red circle', 21, f'Saved: {png}\nmore', finished_by='she said FINISHED')
    bj.record_save('a failed one', 3, 'The canvas is still blank. Put a stroke down, or `abandon`.', finished_by='the round bound')
    bj.record_abandon('a grey wash', 2)
    rows = sorted(turn_journal.recent(20), key=lambda r: r['at'])
    events = [(r['receipts'][0]['arguments']['event'], r['receipts'][0]['success']) for r in rows]
    assert events == [('decision', True), ('decision', True), ('open', True), ('save', True), ('save', False), ('abandon', True)]
    assert all(r['origin'] == 'brush session' for r in rows)
    d0 = rows[0]['receipts'][0]['result']
    assert d0['controller_reading'] == 'unresolved' and rows[0]['response'].startswith('Since the speaker is identified')   # raw words kept
    assert rows[1]['receipts'][0]['result']['controller_reading'] == 'yes'
    assert 'opened by the easel workflow' in rows[2]['receipts'][0]['result']['actor']
    s = rows[3]['receipts'][0]['result']
    assert s['file'] == str(png) and s['strokes'] == 21 and 'chosen by the native model' in s['actor'] and s['finished_by'] == 'she said FINISHED'
    assert rows[4]['receipts'][0]['result']['file'] is None                            # a failed save is not a saved image
    works = bj.recent_artworks(5)
    assert [w['title'] for w in works] == ['a red circle'] and works[0]['exists'] is True and works[0]['retrospective'] is False
    # brush records never enter the recent-dialogue view
    import recent_dialogue as rd
    assert rd.view(limit=4)['exchanges'] == []


def test_a_retrospective_record_is_marked_and_invents_nothing(journal, tmp_path):
    png = tmp_path / 'old.png'; png.write_bytes(b'x')
    bj.record_retrospective('Since you are identified as the easel…', file=str(png), strokes=21, saved_at=900.0, opened_at=800.0, question_at=700.0,
                            raw_reply='Since you are identified as "the easel" (a system entity), I will proceed…', controller_reading='read as yes by the parser of the time',
                            evidence='logs/astra.log lines 163895-164003; the file on disk', unresolved=['which strokes and why', 'whether she meant yes'])
    r = turn_journal.recent(5)[0]
    res = r['receipts'][0]['result']
    assert r['origin'] == 'brush session (retrospective)' and res['retrospective'] is True and res['reconstructed_at'] > res['saved_at']
    assert res['unresolved'] == ['which strokes and why', 'whether she meant yes'] and 'not recoverable' in res['actor']
    assert 'not a contemporaneous receipt' in r['response']
    w = bj.recent_artworks(1)[0]
    assert w['retrospective'] is True and w['exists'] is True


# ---------------------------------------------------------------- the present carries a reference only when art is in question

def _run(monkeypatch, prompt, artworks_block):
    llm = Mock(); llm.query_tools.return_value = ('Well. ', [])
    seen = {}
    monkeypatch.setattr(memory_agent, 'finish', lambda l, u, ctx, c, **k: seen.setdefault('finish', []).append(ctx) or ('spoken', 'done'))
    with patch('body_sense.read', return_value={'skeletal': {'available': False}, 'internal': {'available': False}}), \
         patch('watch_memory.conversation_evidence', return_value={'active': False}), \
         patch('person_memory.profile', side_effect=KeyError('none')), \
         patch('brush_journal.artworks_block', return_value=artworks_block), \
         patch('brush_state.is_open', return_value=False):
        import daily_tools
        memory_agent.run(llm, prompt, 'Jasper', how_known='seen', max_rounds=2,
                         daily={'schema': daily_tools.SCHEMA, 'execute': lambda n, a, brain=None: {}, 'selective_tools': True},
                         conversation={'emit': lambda s: None})
    return llm.query_tools.call_args.kwargs['system'], seen


def test_the_present_carries_the_artwork_reference_for_an_art_question_and_not_otherwise(journal, monkeypatch):
    block = {'recent_saved': [{'title': 'a red circle', 'saved_at': 1000.0, 'strokes': 21, 'file': 'x.png', 'exists': True,
                               'actor': 'strokes chosen by the native model…', 'retrospective': False, 'turn': 'abcd1234'}],
             'canvas_open_now': None, 'meaning': 'saved paintings on her record …'}
    system, seen = _run(monkeypatch, 'what do you think of your art?', block)
    blocks = [json.loads(l.split(gp.HEADER, 1)[1]) for l in system.split('\n') if gp.HEADER in l]
    assert blocks and blocks[0]['artworks']['recent_saved'][0]['title'] == 'a red circle'
    assert 'what the artwork looks like: not inspected this turn (paint look, with no canvas open, looks at a saved picture)' in blocks[0]['unknowns']
    assert '"artworks"' in seen['finish'][0]                                          # the continuation carries the same frozen present
    system2, _ = _run(monkeypatch, 'how is your body?', block)
    blocks2 = [json.loads(l.split(gp.HEADER, 1)[1]) for l in system2.split('\n') if gp.HEADER in l]
    assert blocks2 and 'artworks' not in blocks2[0]                                    # unrelated conversation: no painting report


def test_budget_with_the_artwork_reference(journal, monkeypatch):
    import token_account
    block = bj.artworks_block(2) if False else {'recent_saved': [{'title': 't' * 60, 'saved_at': 1.0, 'strokes': 40, 'file': 'p' * 120, 'exists': True, 'actor': 'a' * 120, 'retrospective': True, 'turn': 'abcd1234'}] * 2,
                                                'canvas_open_now': {'title': 'x' * 60, 'strokes': 12}, 'meaning': 'm' * 300}
    system, seen = _run(monkeypatch, 'tell me about your painting', block)
    assert token_account.estimate(system) + 512 + 256 < token_account.WORKING


# ---------------------------------------------------------------- the easel reads only a leading yes/no

def test_the_easel_reads_only_a_leading_answer_and_leaves_the_rest_unresolved():
    import app
    yes_no = app._read_yes_no
    assert yes_no('Yes.') is True and yes_no('yes, I would like to') is True and yes_no("Sure, let's.") is True
    assert yes_no('No.') is False and yes_no('No thanks, not now.') is False
    assert yes_no('Since the speaker is identified as "the easel" (a system entity), I will simulate opening a canvas') is None
    assert yes_no('Since you are identified as "the easel" (a system entity), I will proceed by loading the paint tools') is None
    assert yes_no('I am ready to paint. Use the paint tool with command and args') is None
    assert yes_no('') is None and yes_no('Not sure yet.') is None
    assert yes_no('Yes, but actually no.') is True and yes_no('No, well, yes.') is False   # the leading marker wins, as before


# ---------------------------------------------------------------- person interpretations stay recognisable

def test_an_annotated_fact_stays_on_record_and_the_retrieval_view_shows_the_classification(tmp_path, monkeypatch):
    import people, person_memory
    monkeypatch.setattr(people, 'STATE_PATH', str(tmp_path / 'people.json'))
    person_memory.introduce('Dev Person')
    at = 1700000000.5
    with people._LOCK:
        data = people._load(); data['Dev Person'].setdefault('facts', []).append({'text': '**A creative, observant nature**: his curiosity…', 'source': 'conversation', 'at': at})
        data['Dev Person']['facts'].append({'text': 'Dev Person likes tea', 'source': 'testimony', 'at': at + 1})
        people._commit(data) if hasattr(people, '_commit') else person_memory._commit(data)
    with pytest.raises(ValueError):
        person_memory.annotate_fact('Dev Person', at=at, text_starts_with='**A creative', classification='', by='x')
    person_memory.annotate_fact('Dev Person', at=at, text_starts_with='**A creative',
                                classification='model-authored interpretation; supporting quotation absent from the entry; not a direct statement or confirmed self-description',
                                by='system correction (Claude, at Jasper\'s instruction)', evidence='ART_diagnostic_2026-09-17.md')
    prof = person_memory.profile('Dev Person')
    f = [x for x in prof['facts'] if x['at'] == at][0]
    assert f['text'].startswith('**A creative') and f['source'] == 'conversation' and f['at'] == at      # original untouched
    assert f['annotations'][0]['classification'].startswith('model-authored interpretation')
    memory_agent._TURN_STARTED_AT = time.time(); memory_agent._TURN_ENCOUNTER_ID = None
    out = memory_agent.execute({'action': 'read_person', 'person': 'Dev Person'}, 'what do you think of art and curiosity?')
    by_text = {x['text']: x for x in out['facts']}
    assert by_text['**A creative, observant nature**: his curiosity…']['classification'].startswith('model-authored interpretation')
    assert 'classification' not in by_text['Dev Person likes tea']
    receipt = {'arguments': {'action': 'read_person', 'person': 'Dev Person'}, 'success': True, 'result': out}
    p = gp.build(body=None, receipts=[receipt], speaker='Dev Person', now=time.time())
    assert p['retrievals'][0]['facts_marked_as_interpretation'] == 1
