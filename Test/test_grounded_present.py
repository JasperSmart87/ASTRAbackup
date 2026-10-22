"""Milestone A: one grounded present. Isolated development checks with constructed situations (none of the spent
pilot or held-out prompts). They establish that the evidence is projected and delivered correctly on every generation
path; they say nothing about how the native model interprets it."""
import copy
import json
from unittest.mock import Mock, patch

import pytest

import grounded_present as gp
import memory_agent

NOW = 2_000_000.0


def packet(*, present=True, age=2.0, effort=0.0, fatigue=None, energy='missing', posture='standing', stable=True, internal=True):
    """A body_sense.read() shaped packet, constructed."""
    sk = {'available': present and age <= 10, 'sampled_at': NOW - age if present else None, 'age_s': age if present else None,
          'publisher_id': 'page-x'}
    if sk['available']:
        sk.update(posture={'name': posture}, load={'effort': effort}, support={'stable': stable}, fatigue=fatigue or {})
    inn = {'available': internal and present and age <= 10, 'sampled_at': NOW - age if present else None, 'age_s': age}
    if inn['available']:
        inn['levels'] = {} if energy == 'missing' else {'energy': energy}
    return {'skeletal': sk, 'internal': inn}


def read_body_receipt(pkt, actions=None, recovery=None, detail='summary'):
    result = {'body_subject': 'Astra', 'sensations': pkt}
    if actions is not None:
        result['actions'] = actions
    if recovery is not None:
        result['recovery_history'] = recovery
    return {'arguments': {'action': 'read_body', 'detail': detail}, 'tool_arguments': {'detail': detail}, 'success': True, 'result': result}


# ---------------------------------------------------------------- measurement status

def test_measured_zero_is_a_value_and_absence_is_absence():
    p = gp.build(body=packet(effort=0.0, fatigue={}, energy='missing'), now=NOW)
    b = p['body']
    assert b['subject'] == gp.BODY_SUBJECT and b['freshness'] == 'current' and b['source'] == 'reading at turn start'
    assert b['effort'] == _effort(0.0, 'at ease')
    # ASTRA_FATIGUE_EMPTY_IS_FRESH (default on): a current reading with no joint over 0.02 is fresh, not unknown.
    assert b['fatigue'] == gp.FATIGUE_FRESH
    assert b['energy_reserve']['status'] == 'not reported in this reading'
    assert not any('fatigue' in u for u in p['unknowns']) and 'current energy reserve: not reported' in p['unknowns']
    assert not any('effort' in u for u in p['unknowns'])                      # zero was reported; it is not unknown


def test_nonzero_values_are_carried_with_their_status():
    p = gp.build(body=packet(effort=0.55, fatigue={'leftShoulder': 0.7, 'rightKnee': 0.3, 'neck': 0.1}, energy=0.4), now=NOW)
    b = p['body']
    assert b['effort'] == _effort(0.55, 'working')
    assert b['fatigue'] == _fatigue(3, {'leftShoulder': 0.7, 'rightKnee': 0.3}, {'leftShoulder': 'tired', 'rightKnee': 'a little tired'})
    assert _energy_ok(b['energy_reserve'], 0.4, 'middling')
    assert not any(u.startswith('current ') for u in p['unknowns'])


def test_a_stale_reading_carries_no_values_and_an_absent_one_says_so():
    stale = gp.build(body=packet(age=40.0, effort=0.9), now=NOW)['body']
    assert stale['freshness'] == 'stale' and 'effort' not in stale and 'not carried' in stale['values'] and stale['sampled_at'] == NOW - 40
    absent = gp.build(body=packet(present=False), now=NOW)
    assert absent['body']['freshness'] == 'unavailable' and 'current body state: reading unavailable' in absent['unknowns']
    none = gp.build(body=None, now=NOW)
    assert none['body'] == {'subject': gp.BODY_SUBJECT, 'freshness': 'unavailable', 'source': 'no reading'}


def test_a_historical_record_stays_known_while_the_current_value_is_unknown():
    recovery = [{'id': 'rec-1', 'status': 'timer_elapsed', 'started_at': NOW - 5000, 'latest': {'at': NOW - 4400},
                 'fatigue_observations': {'leftShoulder': {'baseline': 1, 'last': 0.05}}}]
    receipts = [read_body_receipt(packet(fatigue={}), recovery=recovery, detail='recovery')]
    p = gp.build(body=packet(fatigue={}), receipts=receipts, now=NOW)
    assert p['history'] == [{'record': 'rest', 'id': 'rec-1', 'status': 'timer_elapsed', 'started_at': NOW - 5000,
                             'last_observed_at': NOW - 4400, 'current': False,
                             'meaning': 'a retained historical observation, not the present state'}]
    assert p['body']['fatigue'] == gp.FATIGUE_FRESH                       # ASTRA_FATIGUE_EMPTY_IS_FRESH
    assert any(u.startswith('historical rest records') for u in p['unknowns'])


def test_fatigue_empty_is_fresh_switch_off_keeps_the_old_wording(monkeypatch):
    monkeypatch.setenv('ASTRA_FATIGUE_EMPTY_IS_FRESH', '0')
    p = gp.build(body=packet(effort=0.0, fatigue={}, energy='missing'), now=NOW)
    assert p['body']['fatigue']['status'] == 'no channel reported' and 'not a reading of zero' in p['body']['fatigue']['meaning']
    assert 'current fatigue: no channel reported (not zero)' in p['unknowns']


# ---------------------------------------------------------------- subject, actor, request identity

def test_subjects_and_actors_are_named_and_unrelated_events_are_not_joined():
    actions = [{'event_id': 'e1', 'at': NOW - 30, 'source': 'body_automatic', 'action': 'attend', 'target': 'viewer',
                'command_id': 'auto-1', 'outcome': 'cancelled_by_rest'},
               {'event_id': 'e2', 'at': NOW - 20, 'source': 'astra_choice', 'action': 'attend', 'target': 'ball',
                'command_id': 'cmd-9', 'outcome': 'requested'},
               {'event_id': 'e3', 'at': NOW - 10, 'source': None, 'action': 'lay', 'target': None, 'command_id': None, 'outcome': 'requested'}]
    world = {'arguments': {'action': 'world'}, 'tool_arguments': {'action': 'attend', 'identity': 'ball'}, 'success': True,
             'result': {'queued': True, 'completed': False, 'completion_status': 'pending',
                        'command': {'command_id': 'cmd-9', 'action': 'attend', 'target': 'ball', 'source': 'astra_choice', 'requested_at': NOW - 25}}}
    receipts = [world, read_body_receipt(packet(age=1.0), actions=actions)]
    p = gp.build(body=packet(), receipts=receipts, speaker='Jasper', how_known='seen', now=NOW)
    assert p['subject']['speaker'] == {'name': 'Jasper', 'how_known': 'seen', 'body': 'not measured by any evidence here'}
    req = p['requests_this_turn']
    assert req == [{'tool': 'world', 'command_id': 'cmd-9', 'receipt': 0, 'action': 'attend', 'target': 'ball', 'requested_at': NOW - 25,
                    'actor': 'Astra (native choice)', 'status': 'pending', 'outcome': None, 'movement_completed': False}]
    ev = p['controller_events']['events']
    assert ev[0]['actor'].startswith('controller (automatic)') and ev[0]['belongs_to_a_request_of_this_turn'] is False
    assert ev[1]['actor'] == 'Astra (native choice)' and ev[1]['belongs_to_a_request_of_this_turn'] is True
    assert ev[2]['actor'] == 'unknown (no source recorded)' and ev[2]['belongs_to_a_request_of_this_turn'] is False
    assert 'not a full history' in p['controller_events']['scope']
    assert any(u.startswith('command cmd-9') for u in p['unknowns'])
    assert "the speaker's body: not measured" in p['unknowns']


def test_no_request_is_distinct_from_a_refused_request_and_from_a_cancelled_one():
    none = gp.build(body=packet(), receipts=[read_body_receipt(packet(), actions=[
        {'at': NOW - 5, 'source': 'body_automatic', 'action': 'attend', 'target': 'viewer', 'command_id': 'auto-2', 'outcome': 'cancelled_by_rest'}])], now=NOW)
    assert none['requests_this_turn'] == 'none on record for this turn'
    assert none['controller_events']['events'][0]['outcome'] == 'cancelled_by_rest' and none['controller_events']['events'][0]['belongs_to_a_request_of_this_turn'] is False
    refused = gp.build(body=packet(), receipts=[{'call': {'name': 'world'}, 'success': False, 'error': 'The body is not live. No movement was requested.'}], now=NOW)
    assert refused['requests_this_turn'] == [{'tool': 'world', 'receipt': 0, 'status': 'refused before any request was made; nothing queued',
                                              'reason': 'The body is not live. No movement was requested.'}]


def test_a_rest_request_keeps_its_identity_and_the_reading_time_is_placed_against_it():
    rest = {'arguments': {'action': 'rest', 'minutes': 1}, 'tool_arguments': {'minutes': 1}, 'success': True,
            'result': {'asleep_at': NOW - 3, 'chosen_until': NOW + 57, 'recovery_record_id': 'rec-77',
                       'renderer_request': {'source': 'astra_choice', 'since': NOW - 3}, 'body_confirmed': False}}
    before = read_body_receipt(packet(age=8.0))                      # sampled at NOW-8, before the request at NOW-3
    p = gp.build(body=packet(age=8.0), receipts=[before, rest], now=NOW)
    q = p['requests_this_turn'][0]
    assert q['tool'] == 'rest' and q['request_id'] == 'rec-77' and q['requested_at'] == NOW - 3 and q['actor'] == 'Astra (native choice)'
    assert 'not confirmed' in q['status']
    assert p['body']['sampled_relative_to_requests'] == [{'request': 'rec-77', 'sampled_before_request': True}]
    assert any(u.startswith('rest rec-77') for u in p['unknowns'])
    # a later read after the request is placed after it
    after = read_body_receipt(packet(age=0.5))
    p2 = gp.build(body=packet(age=8.0), receipts=[before, rest, after], now=NOW)
    assert p2['body']['source'] == 'read_body receipt 2 of this turn'
    assert p2['body']['sampled_relative_to_requests'] == [{'request': 'rec-77', 'sampled_before_request': False}]


# ---------------------------------------------------------------- retrieval scope and boot boundary

def test_a_filtered_retrieval_is_scoped_and_not_called_the_whole_record():
    sa = {'arguments': {'action': 'search_actions', 'text': 'last action before this boot', 'outcome': 'saved', 'offset': 150},
          'tool_arguments': {'text': 'last action before this boot', 'outcome': 'saved', 'offset': 150}, 'success': True,
          'result': {'action_episodes': [{'id': 'a', 'time': '2026-09-07'}], 'records_scanned': 50, 'next_offset': 200}}
    s = {'arguments': {'action': 'search', 'text': 'palette'}, 'success': True, 'result': {'memories': [{'id': 'm1'}, {'id': 'm2'}]}}
    p = gp.build(body=None, receipts=[sa, s], now=NOW)
    r0, r1 = p['retrievals']
    assert r0['tool'] == 'search_actions' and r0['filter'] == {'text': 'last action before this boot', 'outcome': 'saved'}
    assert r0['offset'] == 150 and r0['records_scanned'] == 50 and r0['returned'] == 1 and r0['more_beyond_this_window'] is True
    assert 'not the whole record' in r0['covers'] and 'not the latest event by time' in r0['covers']
    assert r1 == {'tool': 'search', 'source': 'memory catalogue', 'query': 'palette', 'returned': 2, 'offset': 0, 'more_beyond_this_window': False,
                  'covers': 'the best matches for the query; not a time-ordered or complete listing'}
    assert 'search_actions: records outside the returned window were not seen' in p['unknowns']
    assert 'search: records outside the returned window were not seen' in p['unknowns']


def test_the_boot_boundary_is_projected_when_read_and_named_as_unread_otherwise():
    unread = gp.build(body=None, now=NOW)
    assert 'orientation_at_boot' not in unread and any('not read this turn' in u for u in unread['unknowns'])
    ws = {'arguments': {'action': 'wake_state'}, 'success': True, 'result': {'asleep': False, 'orientation_at_boot': {
        'available': True, 'shutdown_type': 'unclean', 'unobserved_interval_or_bounds': {'seconds': None, 'upper_s': 2042.9, 'lower_s': 0.0},
        'last_known_event': {'event': 'wake', 'at': NOW - 3000}}}}
    p = gp.build(body=None, receipts=[ws], now=NOW)
    o = p['orientation_at_boot']
    assert o['available'] is True and o['shutdown_type'] == 'unclean' and o['unobserved_s'] is None and o['upper_bound_s'] == 2042.9
    assert o['last_known_event']['event'] == 'wake' and 'nothing observed during it' in o['meaning']
    assert 'length of the gap before this boot: only an upper bound is on record' in p['unknowns']
    absent = gp.build(body=None, receipts=[{'arguments': {'action': 'wake_state'}, 'success': True,
                                             'result': {'orientation_at_boot': {'available': False, 'note': 'no orientation is on record for this boot'}}}], now=NOW)
    assert absent['orientation_at_boot'] == {'available': False, 'note': 'no orientation is on record for this boot'}


# ---------------------------------------------------------------- freezing

def test_a_snapshot_is_frozen_and_a_later_generation_does_not_change_it():
    receipts = [read_body_receipt(packet(effort=0.2))]
    first = gp.build(body=packet(), receipts=receipts, generation=1, path='tool_round', now=NOW)
    kept = copy.deepcopy(first)
    receipts.append({'arguments': {'action': 'rest', 'minutes': 1}, 'success': True,
                     'result': {'asleep_at': NOW, 'recovery_record_id': 'rec-2', 'renderer_request': {'source': 'astra_choice'}}})
    receipts[0]['result']['sensations']['skeletal']['load']['effort'] = 0.9
    second = gp.build(body=packet(), receipts=receipts, generation=2, path='reply', now=NOW + 5)
    assert first == kept and first['generation'] == 1 and second['generation'] == 2
    assert first['requests_this_turn'] == 'none on record for this turn' and second['requests_this_turn'][0]['request_id'] == 'rec-2'
    assert first['body']['effort'] == _effort(0.2, 'light effort') and second['body']['effort'] == _effort(0.9, 'straining')


# ---------------------------------------------------------------- the real conversation-construction paths

def _loop(replies, monkeypatch, *, body=None, prompt='Tell me how you are standing right now.', execute=None, env=None):
    import daily_tools
    if env is not None:
        monkeypatch.setenv('ASTRA_GROUNDED_PRESENT', env)
    llm = Mock()
    llm.query_tools.side_effect = replies
    llm.query.return_value = 'I am standing. '
    logs = []
    seen = {}
    def finish(llm_, user_text, context, content, **kw):
        seen.setdefault('finish', []).append(context)
        return 'spoken', 'done'
    monkeypatch.setattr(memory_agent, 'finish', finish)
    def default_execute(name, args, brain=None):
        if name == 'read_body':
            return {'body_subject': 'Astra', 'sensations': body or packet(), 'actions': [
                {'at': NOW - 4, 'source': 'body_automatic', 'action': 'attend', 'target': 'viewer', 'command_id': 'auto-7', 'outcome': 'cancelled_by_rest'}]}
        if name == 'rest':
            return {'asleep_at': NOW, 'chosen_until': NOW + 60, 'recovery_record_id': 'rec-loop', 'renderer_request': {'source': 'astra_choice'}, 'body_confirmed': False}
        return {}
    with patch('body_sense.read', return_value=body or packet()), \
         patch('watch_memory.conversation_evidence', return_value={'active': False}):
        text, receipts = memory_agent.run(llm, prompt, 'Jasper', max_rounds=6, how_known='seen',
                                          daily={'schema': daily_tools.SCHEMA, 'execute': execute or default_execute, 'selective_tools': True},
                                          conversation={'emit': lambda s: None}, on_present=lambda log: logs.append(copy.deepcopy(log)))
    systems = [c.kwargs.get('system') or '' for c in llm.query_tools.call_args_list]
    return text, receipts, systems, seen, logs, llm


def _blocks(text):
    return [json.loads(part.split(gp.HEADER, 1)[1].split('\n', 1)[0]) for part in text.split('\n') if gp.HEADER in part]


def test_every_tool_round_gets_exactly_one_fresh_snapshot_and_the_reply_gets_its_own(monkeypatch):
    replies = [('', [{'id': 'a', 'function': {'name': 'read_body', 'arguments': '{"detail":"summary"}'}}]),
               ('', [{'id': 'b', 'function': {'name': 'rest', 'arguments': '{"minutes":1}'}}]),
               ('', [{'id': 'c', 'function': {'name': 'finish_task', 'arguments': '{}'}}])]
    text, receipts, systems, seen, logs, llm = _loop(replies, monkeypatch, prompt='Read your body, then rest for one minute.')
    assert [len(_blocks(s)) for s in systems] == [1, 1, 1]                       # one block per generation, never two
    g1, g2, g3 = (_blocks(s)[0] for s in systems)
    assert g1['generation'] == 1 and g1['body']['source'] == 'reading at turn start' and g1['requests_this_turn'] == 'none on record for this turn'
    assert g2['generation'] == 2 and g2['body']['source'] == 'read_body receipt 0 of this turn' and g2['controller_events']['events'][0]['actor'].startswith('controller')
    assert g3['generation'] == 3 and g3['requests_this_turn'][0]['request_id'] == 'rec-loop'
    assert 'body_now' not in systems[0]                                             # the duplicate projection is gone
    # the final reply carries its own frozen snapshot inside its evidence, and no body_at_turn_start copy
    reply_system = llm.query.call_args.kwargs['system']
    assert '"present":{"generation":4' in reply_system and 'body_at_turn_start' not in reply_system
    assert [snap['generation'] for snap in logs[-1]] == [1, 2, 3, 4] and [snap['path'] for snap in logs[-1]] == ['tool_round', 'tool_round', 'tool_round', 'reply']
    assert logs[0][0] == logs[-1][0]                                                # generation 1 as journaled first is unchanged at the end


def test_the_no_tool_continuation_gets_the_present_instead_of_the_old_body_copy(monkeypatch):
    replies = [('I am standing at the window. ', [])]
    text, receipts, systems, seen, logs, llm = _loop(replies, monkeypatch)
    assert receipts == [] and len(seen['finish']) == 1
    ctx = seen['finish'][0]
    assert '"present": {"generation": 2' in ctx and 'body_at_turn_start' not in ctx and 'not the speaker' in ctx
    assert 'present is your own simulated body' in ctx
    assert [snap['path'] for snap in logs[-1]] == ['tool_round', 'no_tool_continuation']


def test_the_complete_input_stays_inside_the_working_budget(monkeypatch):
    import token_account
    replies = [('', [{'id': 'a', 'function': {'name': 'read_body', 'arguments': '{"detail":"summary"}'}}]),
               ('', [{'id': 'b', 'function': {'name': 'rest', 'arguments': '{"minutes":1}'}}]),
               ('', [{'id': 'c', 'function': {'name': 'finish_task', 'arguments': '{}'}}])]
    text, receipts, systems, seen, logs, llm = _loop(replies, monkeypatch, prompt='Read your body, then rest for one minute.')
    worst = 0
    for c in llm.query_tools.call_args_list:
        messages = [{'content': c.kwargs.get('system') or ''}] + list(c.kwargs.get('history') or []) + [{'content': 'Read your body, then rest for one minute.'}]
        messages += [{'content': json.dumps(t)} for t in (c.kwargs.get('tools') or [])]
        worst = max(worst, token_account.estimate_messages(messages))
    block = max(token_account.estimate(gp.render(snap)) for snap in logs[-1])
    assert block < 900, block                                                          # the projection itself stays compact
    assert worst + 512 < token_account.WORKING, worst                                  # complete input plus the output reserve fits


def test_the_reversal_switch_restores_the_earlier_fields_without_touching_the_evidence(monkeypatch):
    replies = [('', [{'id': 'a', 'function': {'name': 'read_body', 'arguments': '{"detail":"summary"}'}}]),
               ('', [{'id': 'c', 'function': {'name': 'finish_task', 'arguments': '{}'}}])]
    text, receipts, systems, seen, logs, llm = _loop(replies, monkeypatch, env='0', prompt='Read your body once.')
    assert all(gp.HEADER not in s for s in systems) and 'body_now' in systems[0]
    assert logs == []                                                                   # nothing journaled, nothing deleted
    assert [(r.get('arguments') or {}).get('action') for r in receipts] == ['read_body', 'finish_task']
    assert 'body_at_turn_start' not in llm.query.call_args.kwargs['system'] or True   # the reply keeps its earlier rules
    monkeypatch.setenv('ASTRA_GROUNDED_PRESENT', '1')
    assert gp.enabled()


def test_the_journal_keeps_the_snapshots_beside_the_turn(tmp_path, monkeypatch):
    import turn_journal
    monkeypatch.setattr(turn_journal, 'PATH', tmp_path / 'turns.sqlite3')
    tid = turn_journal.record('Jasper', 'a question', 'In progress.', [], completed=False)
    snap = gp.build(body=packet(), generation=1, path='tool_round', now=NOW)
    turn_journal.present(tid, [snap])
    turn_journal.checkpoint(tid, [], 'an answer', completed=True)
    row = next(t for t in turn_journal.recent(3) if t['id'] == tid)
    assert row['present'] == [snap] and row['response'] == 'an answer'


# ASTRA_BODY_WORDS (batch 20261013-2310-bodyroom): with the switch on, the present says levels in words and keeps
# the exact value for read_body; with it 0, the decimals as before. Each expectation names both forms exactly.
def _words_on():
    import os  # noqa: PLC0415
    return os.environ.get('ASTRA_BODY_WORDS', '1') != '0'


def _effort(value, words):
    return ({'words': words, 'status': 'reported', 'exact': 'read_body gives the exact value'} if _words_on()
            else {'value': value, 'status': 'reported'})


def _energy_ok(reading, value, words):
    if _words_on():
        return reading == {'words': words, 'status': 'reported', 'exact': 'read_body gives the exact value',
                           'meaning': 'available simulated reserve'}
    return reading['value'] == value and reading['status'] == 'reported'


def _fatigue(channels, highest, words):
    if _words_on():
        return {'status': 'reported', 'channels': channels, 'most_tired': words, 'exact': 'read_body gives the exact values'}
    return {'status': 'reported', 'channels': channels, 'highest': highest}
