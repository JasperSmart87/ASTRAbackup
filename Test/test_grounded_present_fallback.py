"""Milestone A, the brain's fallback synthesis path driven for real: Brain.think() runs from the delegation point through
the actual assembly of the synthesis prompt to the model call, with the model substituted, every live side effect
redirected (journal in a temp file, no records of hers touched), and the run halted right after the fallback
snapshot is journaled. It checks that the fallback USES the grounded present, not merely that the helper builds it."""
import json
import threading
import types
from unittest.mock import Mock

import pytest

import grounded_present as gp
import token_account

NOW = 2_000_000.0


def packet(effort=0.0, age=1.5):
    return {'skeletal': {'available': True, 'sampled_at': NOW - age, 'age_s': age, 'publisher_id': 'dev', 'posture': {'name': 'standing'},
                         'load': {'effort': effort}, 'support': {'stable': True}, 'fatigue': {}},
            'internal': {'available': True, 'sampled_at': NOW - age, 'age_s': age, 'levels': {}}}


class _Halt(BaseException):
    """Escapes the `except Exception` guards inside think(): the run stops right after the fallback snapshot is journaled."""


@pytest.fixture
def fallback(monkeypatch, tmp_path):
    import brain as brain_module
    import turn_journal, memory_agent, acceptance, interoception, body_sense, brush_state, qualia, people, calling, trait_influence
    monkeypatch.setattr(turn_journal, 'PATH', tmp_path / 'turns.sqlite3')
    monkeypatch.setattr(token_account, 'turn_start', lambda: None, raising=False)
    monkeypatch.setattr(token_account, 'mark', lambda *_a, **_k: None, raising=False)
    monkeypatch.delenv('ASTRA_REFLEX_MODEL', raising=False)
    monkeypatch.setenv('ASTRA_IMPULSE', '0')
    # the loop delegates: that is what sends think() down the fallback synthesis path
    monkeypatch.setattr(memory_agent, 'run', lambda *a, **k: (None, [{'action': 'use_other_tools', 'success': True}]))
    monkeypatch.setattr(acceptance, 'prompt_line', lambda: '')
    monkeypatch.setattr(interoception, 'read', lambda: {'present': True})
    monkeypatch.setattr(interoception, 'describe', lambda *a, **k: 'standing, effort low')
    body = {'packet': packet()}
    monkeypatch.setattr(body_sense, 'read', lambda: body['packet'])
    monkeypatch.setattr(brush_state, 'block', lambda: '')
    monkeypatch.setattr(qualia, 'recall_line', lambda *a, **k: '')
    monkeypatch.setattr(people, 'untold_about_myself', lambda: '')
    monkeypatch.setattr(trait_influence, 'TraitInfluence', Mock(side_effect=RuntimeError('not in this test')))
    monkeypatch.setattr(brain_module, 'build_memory_bundle', lambda *a, **k: '')
    monkeypatch.setattr(calling, 'parse_breath', Mock(side_effect=_Halt()))
    captured = {}
    B = brain_module.Brain
    monkeypatch.setattr(B, '_maybe_handle_override', lambda self, text: None)
    monkeypatch.setattr(B, '_maybe_record_user_directive', lambda self, text: None)
    monkeypatch.setattr(B, '_build_registry', lambda self: None)
    monkeypatch.setattr(B, '_watcher_prompt', lambda self, *a, **k: '')
    monkeypatch.setattr(B, '_auto_recall', lambda self, text: '')
    monkeypatch.setattr(B, '_build_memory_probe_block', lambda self, text: '')
    monkeypatch.setattr(B, '_kept_block', lambda self, text: '')
    monkeypatch.setattr(B, '_build_recall_block', lambda self, results: '')
    monkeypatch.setattr(B, '_identity_prompt', lambda self: '')
    monkeypatch.setattr(B, '_speaker_line', lambda self: '')
    monkeypatch.setattr(B, '_gist_line', lambda self: '')
    monkeypatch.setattr(B, '_history_snapshot', lambda self: [])
    monkeypatch.setattr(B, '_emit_early_sentence', lambda self, *a, **k: None)
    def synthesis_prompt(self, ego, mood_line, short_term, established_truths, internal_context, recent_insight, **blocks):
        captured['blocks'] = dict(blocks)
        captured['body_block'] = blocks.get('body_block') or ''
        return 'SYNTHESIS SYSTEM\n' + captured['body_block']
    monkeypatch.setattr(B, '_synthesis_prompt', synthesis_prompt)
    b = B.__new__(B)
    b.llm = Mock(); b.llm.query.return_value = 'a fallback answer'
    b.state = types.SimpleNamespace(load_project=lambda: {}, get_ego=lambda: '')
    ws = tmp_path / 'workspace'; ws.mkdir()
    b.artificer = types.SimpleNamespace(workspace=str(ws), get_tool_manual=lambda **k: '')
    b.vessel = types.SimpleNamespace(get_recent_buffer=lambda **k: '', get_context_box=lambda *a, **k: '', get_random_insight=lambda: '')
    b.affect = None
    b.cfg = types.SimpleNamespace(temp=types.SimpleNamespace(synthesis=0.6))
    b.conversation_history = []
    b._history_lock = threading.Lock()
    b._recall_results = []
    def drive(text='Development check: what do you make of the room right now?', speaker='Jasper', how_known='seen'):
        with pytest.raises(_Halt):
            b.think(text, speaker=speaker, how_known=how_known, speak_early=False)
        rows = turn_journal.recent(5)
        return rows
    return types.SimpleNamespace(brain=b, drive=drive, captured=captured, body=body, journal=turn_journal)


def _blocks(text):
    return [json.loads(line.split(gp.HEADER, 1)[1]) for line in (text or '').split('\n') if gp.HEADER in line]


def test_the_fallback_synthesis_uses_one_grounded_present_and_journals_it(fallback, monkeypatch):
    monkeypatch.setenv('ASTRA_GROUNDED_PRESENT', '1')
    rows = fallback.drive()
    blocks = _blocks(fallback.captured['body_block'])
    assert len(blocks) == 1, 'exactly one block in the fallback body block'
    snap = blocks[0]
    assert snap['path'] == 'brain_synthesis' and snap['subject']['body_readings'] == gp.BODY_SUBJECT
    assert snap['subject']['speaker'] == {'name': 'Jasper', 'how_known': 'seen', 'body': 'not measured by any evidence here'}
    assert snap['body']['sampled_at'] == NOW - 1.5 and snap['body']['freshness'] == 'current'
    assert snap['body']['effort'] == _effort(0.0, 'at ease') and snap['body']['fatigue']['status'] == 'no channel reported'
    assert snap['requests_this_turn'] == 'none on record for this turn'
    assert "the speaker's body: not measured" in snap['unknowns'] and 'current energy reserve: not reported' in snap['unknowns']
    # the model call was made with the assembled system text carrying that block, once
    assert fallback.brain.llm.query.call_count == 1
    k = fallback.brain.llm.query.call_args.kwargs
    assert k['system'].startswith('SYNTHESIS SYSTEM') and len(_blocks(k['system'])) == 1 and k['max_tokens'] == 512
    # journaled beside the turn, as the delegated turn. ASTRA_PRESENT_LOCAL_TIMES (2026-10-08, default on): the
    # prompt carries the model's view of that same snapshot (recorded epochs as local clock text); the journal keeps
    # the raw values.
    row = rows[0]
    assert row['response'] == 'Delegated to other tools.' and [gp.prompt_view(p) for p in row['present']] == [snap]
    assert row['present'][0]['path'] == 'brain_synthesis'
    if gp._local_times_on():
        assert isinstance(row['present'][0]['at'], float) and isinstance(snap['at'], str)


def test_with_local_times_off_the_prompt_block_is_the_journaled_snapshot(fallback, monkeypatch):
    monkeypatch.setenv('ASTRA_GROUNDED_PRESENT', '1')
    monkeypatch.setenv('ASTRA_PRESENT_LOCAL_TIMES', '0')
    rows = fallback.drive()
    blocks = _blocks(fallback.captured['body_block'])
    assert len(blocks) == 1 and rows[0]['present'] == blocks


def test_a_later_body_change_does_not_alter_the_journaled_fallback_snapshot(fallback, monkeypatch):
    monkeypatch.setenv('ASTRA_GROUNDED_PRESENT', '1')
    rows = fallback.drive()
    first = rows[0]['present'][0]
    fallback.body['packet'] = packet(effort=0.9, age=0.2)                     # the live packet moves on
    fallback.body['packet']['skeletal']['load']['effort'] = 0.95
    again = next(t for t in fallback.journal.recent(5) if t['id'] == rows[0]['id'])
    assert again['present'][0] == first and first['body']['effort'] == _effort(0.0, 'at ease')
    # a new turn gets its own snapshot with the new reading; the earlier row is untouched
    rows2 = fallback.drive(text='Development check: and now?')
    assert rows2[0]['id'] != rows[0]['id'] and rows2[0]['present'][0]['body']['effort'] == _effort(0.95, 'straining')
    assert next(t for t in rows2 if t['id'] == rows[0]['id'])['present'][0] == first


def test_with_the_switch_off_the_fallback_keeps_its_legacy_body_block_and_journals_no_snapshot(fallback, monkeypatch):
    monkeypatch.setenv('ASTRA_GROUNDED_PRESENT', '0')
    rows = fallback.drive()
    assert fallback.captured['body_block'] == '' and gp.HEADER not in fallback.brain.llm.query.call_args.kwargs['system']
    assert 'present' not in rows[0]                                             # no feature snapshot; the turn row itself is still recorded
    assert rows[0]['response'] == 'Delegated to other tools.' and rows[0]['receipts'] == [{'action': 'use_other_tools', 'success': True}]


def test_the_complete_fallback_input_fits_with_its_output_and_margin(fallback, monkeypatch):
    monkeypatch.setenv('ASTRA_GROUNDED_PRESENT', '1')
    fallback.drive()
    k = fallback.brain.llm.query.call_args.kwargs
    messages = [{'content': k['system']}] + list(k.get('history') or []) + [{'content': k['prompt']}]
    complete = token_account.estimate_messages(messages)
    margin = 256                                                                  # ASTRA_LOCAL_BUDGET_MARGIN default
    print(f"[fallback budget] complete input ~{complete} + output {k['max_tokens']} + margin {margin} of {token_account.WORKING}; room {token_account.WORKING - complete - k['max_tokens'] - margin}")
    assert complete + k['max_tokens'] + margin < token_account.WORKING, complete
    block = token_account.estimate(gp.render(_blocks(k['system'])[0]))
    assert block < 900, block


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
