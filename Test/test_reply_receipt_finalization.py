"""Current native reply finalization with pure receipts and a finite provider.

No app, Brain, native stores or real provider are imported. The actual reply
function and SentenceDelivery/finish path run against explicit isolated seams.
"""
import ast
import importlib.util
import json
import os
from pathlib import Path
import re
import sys
from types import ModuleType, SimpleNamespace

import pytest


REPO = Path(__file__).resolve().parents[1]


def module(monkeypatch, name, **values):
    result = ModuleType(name)
    result.__dict__.update(values)
    monkeypatch.setitem(sys.modules, name, result)
    return result


def pure_source(monkeypatch, name):
    spec = importlib.util.spec_from_file_location(name, REPO / (name + '.py'))
    result = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, name, result)
    spec.loader.exec_module(result)
    return result


@pytest.fixture
def native(monkeypatch):
    module(monkeypatch, 'response_timing', record=lambda *a, **k: None)
    module(monkeypatch, 'calling', strip_scaffold=lambda text, **k: text,
           strip_calls=lambda text: text)
    module(monkeypatch, 'speech_early', novel_tail=lambda earlier, text: text,
           _false_stop=lambda text: False)
    module(monkeypatch, 'llm', is_stand_in=lambda text: text == 'OFFLINE')
    module(monkeypatch, 'dialogue_context', is_discord=lambda: False)
    module(monkeypatch, 'recent_dialogue', owned=lambda rows: rows,
           owner_keys_on=lambda: False)
    module(monkeypatch, 'watch_memory', conversation_evidence=lambda: {})
    pure_source(monkeypatch, 'action_report')
    pure_source(monkeypatch, 'reply_polish')
    conversation = pure_source(monkeypatch, 'conversation_reply')
    monkeypatch.setenv('ASTRA_REPLY_STATUS_REPAIR', '0')
    monkeypatch.setenv('ASTRA_REPLY_OFFERS', '0')
    monkeypatch.setenv('ASTRA_SPEAKER_YOU', '0')
    path = REPO / 'memory_agent.py'
    tree = ast.parse(path.read_text(encoding='utf-8'))
    functions = {'reply_receipt_states', 'reply_draft_conflict', 'reply', '_tool_name',
                 'owned_prompt', 'owned_system', 'speaker_you', 'agent_reply_role'}
    constants = {'REPLY_SCOPE', 'REPLY_SYSTEM', 'SPEAKER_YOU', '_OWNER_SENTENCE', 'RECOVERY_SYSTEM'}
    nodes = [row for row in tree.body if (
        isinstance(row, ast.FunctionDef) and row.name in functions or
        isinstance(row, ast.Assign) and any(isinstance(target, ast.Name) and target.id in constants
                                           for target in row.targets) or
        isinstance(row, ast.AugAssign) and isinstance(row.target, ast.Name) and row.target.id in constants)]
    namespace = {'json': json, 're': re, 'os': os,
                 'PROTOCOL': conversation.PROTOCOL, 'finish': conversation.finish,
                 'wants_web_search': lambda text: False, 'wants_camera': lambda text: False,
                 '_body_read_key': lambda row: ('read_body', 'summary', None),
                 '_has_current_body': lambda row: False,
                 'body_evidence_order': lambda receipts: [],
                 '_model_receipt': lambda row: json.loads(json.dumps(row)),
                 '_tactile_question': lambda text: False,
                 'runtime_identity_context': lambda: 'FIXED ASTRA IDENTITY'}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(path), 'exec'), namespace)
    return SimpleNamespace(**namespace, conversation=conversation)


def receipt(tool='calculate', *, success=True, result=None, operation=None):
    row = {'call': {'name': tool}, 'arguments': {'action': tool},
           'success': success, 'result': result if result is not None else {'expression': '7*8', 'exact': '56'}}
    if operation:
        row['tool_arguments'] = {'action': operation}
    if success is False:
        row['error'] = 'The isolated action failed.'
    return row


class Provider:
    def __init__(self, *outputs):
        self.outputs = list(outputs)
        self.calls = []

    def query(self, text, **kwargs):
        self.calls.append({'request': text, **kwargs})
        assert self.outputs, 'Unexpected generation: the finalizer must be bounded.'
        output = self.outputs.pop(0)
        if isinstance(output, Exception):
            raise output
        return output


def finalize(native, rows, draft, provider, *, question='What is 7*8?', context=None, max_rounds=0,
             complete_first=False, initial_composed=False, watch_evidence=None):
    spoken, statuses = [], []
    delivery = native.conversation.SentenceDelivery(spoken.append)
    answer = native.reply(provider, question, context or {'name': 'Jasper', 'kind': 'person'}, {}, rows,
                          initial=draft, initial_composed=initial_composed, watch_evidence=watch_evidence,
                          conversation={'emit': delivery.emit, 'on_status': statuses.append,
                                        'max_rounds': max_rounds, 'complete_first': complete_first})
    return answer, spoken, statuses, delivery


def test_contradictory_future_calculation_regenerates_from_actual_receipt(native):
    rows = [receipt()]
    before = json.dumps(rows, sort_keys=True)
    provider = Provider('The returned result is 56.\nDONE')
    answer, spoken, statuses, delivery = finalize(native, rows, "I'll execute calculate and report its result.", provider)
    assert answer == 'The returned result is 56.'
    assert spoken == [answer] and delivery.transcript(answer) == answer
    assert statuses == ['done'] and len(provider.calls) == 1
    system = provider.calls[0]['system']
    assert system.startswith('FIXED ASTRA IDENTITY\n')
    assert 'RECEIPT FINALIZATION' in system
    assert '"expression":"7*8","exact":"56"' in system
    assert '"effect_state":"completed"' in system
    assert "I'll execute calculate" not in system
    assert json.dumps(rows, sort_keys=True) == before


@pytest.mark.parametrize('draft', ['The result is 56.\nDONE', 'The result is 56.',
                                  'I calculated the supplied expression: 56.\nDONE'])
def test_supported_post_tool_answer_does_not_add_generation_or_done(native, draft):
    provider = Provider()
    answer, spoken, statuses, _ = finalize(native, [receipt()], draft, provider)
    assert '56' in answer and spoken
    assert provider.calls == []
    assert statuses == ['done' if draft.endswith('DONE') else 'complete_without_done']


def test_unrelated_plain_conversation_has_no_receipt_retry(native):
    provider = Provider()
    answer, spoken, statuses, _ = finalize(native, [], "I'll think about that later.\nDONE", provider)
    assert answer == "I'll think about that later." and spoken == [answer]
    assert statuses == ['done'] and provider.calls == []


def test_failed_call_is_not_completed_and_cannot_reuse_its_success_claim(native):
    provider = Provider('The calculation failed; I have no verified result.\nDONE')
    answer, spoken, _, _ = finalize(native, [receipt(success=False, result={})],
                                    'I calculated it and got 56.\nDONE', provider)
    assert answer == 'The calculation failed; I have no verified result.'
    assert spoken == [answer] and len(provider.calls) == 1
    assert '"call_state":"failed","effect_state":"failed"' in provider.calls[0]['system']


@pytest.mark.parametrize('row,draft,correct,effect', [
    (receipt('discord', result={'status': 'queued', 'delivered': False, 'outbox_ids': ['scratch']}, operation='post'),
     'I sent the message.\nDONE', 'The message is queued; delivery is not confirmed.\nDONE', 'pending'),
    (receipt('world', result={'command': {'command_id': 'scratch'}, 'completion_status': 'pending', 'completed': False}, operation='approach'),
     'I approached the ball.\nDONE', 'Movement was requested; arrival is not confirmed.\nDONE', 'pending'),
    (receipt('world', result={'command': {'command_id': 'scratch'}, 'completion_status': 'unconfirmed', 'completed': False, 'queued': True}, operation='approach'),
     'I arrived at the ball.\nDONE', 'The movement outcome is unconfirmed.\nDONE', 'unknown'),
])
def test_accepted_requests_do_not_become_completed_effects(native, row, draft, correct, effect):
    provider = Provider(correct)
    answer, spoken, _, _ = finalize(native, [row], draft, provider)
    assert answer == correct.split('\n')[0] and spoken == [answer]
    assert len(provider.calls) == 1
    assert '"effect_state":"' + effect + '"' in provider.calls[0]['system']


def test_correct_pending_delivery_is_not_rewritten(native):
    provider = Provider()
    row = receipt('discord', result={'status': 'queued', 'delivered': False}, operation='post')
    answer, _, _, _ = finalize(native, [row], 'I queued the message; it has not been delivered.\nDONE', provider)
    assert answer.startswith('I queued') and provider.calls == []


def test_actual_completed_body_command_keeps_supported_answer(native):
    row = receipt('world', result={'command': {'command_id': 'scratch'}, 'completed': True}, operation='approach')
    states = native.reply_receipt_states([row])
    assert states[0]['effect_state'] == 'completed'
    provider = Provider()
    answer, _, _, _ = finalize(native, [row], 'I approached the ball.\nDONE', provider)
    assert answer == 'I approached the ball.' and provider.calls == []


def test_inference_generic_success_and_nonboolean_success_remain_unknown(native):
    rows = [receipt('reason', result={'answer': 'A plausible inference.'}),
            receipt('unregistered_effect', result={'status': 'completed'}),
            receipt('calculate', success=1)]
    states = native.reply_receipt_states(rows)
    assert [row['effect_state'] for row in states] == ['unknown', 'unknown', 'unknown']
    assert states[-1]['call_state'] == 'unknown'
    assert 'not independently verified' in states[0]['basis']


def test_status_read_cannot_claim_a_new_send(native):
    states = native.reply_receipt_states([receipt('discord', operation='status', result={
        'deliveries': {'old': {'status': 'sent', 'delivered': True}}})])
    assert states[0]['effect_state'] == 'unknown'
    assert 'did not send a new message' in states[0]['basis']


@pytest.mark.parametrize('draft', ["I'll execute calculate tomorrow.",
                                  'Earlier I calculated the expression.',
                                  'The example says "I calculated it".',
                                  'I have not calculated it.',
                                  'The message has not been delivered.'])
def test_history_quotes_negation_and_separate_plans_do_not_trigger_rewrite(native, draft):
    states = native.reply_receipt_states([receipt(success=False, result={})])
    assert native.reply_draft_conflict(draft, states) is None


def test_latest_attempt_controls_status_without_erasing_original_receipts(native):
    rows = [receipt(success=False, result={}), receipt()]
    states = native.reply_receipt_states(rows)
    assert len(states) == 1 and states[0]['effect_state'] == 'completed'
    assert native.reply_draft_conflict('I calculated it.', states) is None
    assert rows[0]['success'] is False


def test_regenerated_complete_sentence_does_not_fabricate_native_done(native):
    provider = Provider('The supplied expression returned 56.')
    answer, _, statuses, _ = finalize(native, [receipt()], "I'll calculate it.", provider)
    assert answer == 'The supplied expression returned 56.'
    assert statuses == ['complete_without_done'] and len(provider.calls) == 1


def test_failed_regeneration_never_falls_back_to_contradictory_initial(native):
    provider = Provider('OFFLINE')
    answer, spoken, statuses, _ = finalize(native, [receipt()], "I'll execute calculate.", provider)
    assert 'could not generate' in answer
    assert spoken == [] and statuses == ['generation_failed']
    assert len(provider.calls) == 1


@pytest.mark.parametrize('row,draft', [
    (receipt(), "I'll execute calculate now."),
    (receipt('discord', result={'status': 'queued', 'delivered': False}, operation='post'), 'I sent the message.'),
    (receipt(success=False, result={}), 'I used calculate and got 56.'),
])
def test_repeated_conflicting_generation_stops_without_releasing_the_draft(native, row, draft):
    provider = Provider(draft + '\nDONE')
    answer, spoken, statuses, delivery = finalize(native, [row], draft, provider)
    assert answer == 'I could not produce a reply consistent with the recorded tool outcomes.'
    assert spoken == [answer] and delivery.transcript(answer) == answer
    assert draft not in answer and statuses == ['receipt_conflict']
    assert len(provider.calls) == 1


def test_repair_query_exception_has_honest_generation_failure(native):
    provider = Provider(RuntimeError('isolated provider failure'))
    answer, spoken, statuses, _ = finalize(native, [receipt()], "I'll calculate it.", provider)
    assert answer == 'I could not produce a reply consistent with the recorded tool outcomes.'
    assert spoken == [answer] and statuses == ['generation_failed']
    assert len(provider.calls) == 1


def test_a_failed_attempt_can_be_described_as_an_attempt(native):
    provider = Provider()
    answer, _, _, _ = finalize(native, [receipt(success=False, result={})],
                               'I called calculate, but it failed.\nDONE', provider)
    assert answer == 'I called calculate, but it failed.' and provider.calls == []


def test_agent_reply_role_survives_receipt_regeneration(native):
    provider = Provider('The result is 56.\nDONE')
    finalize(native, [receipt()], "I'll calculate it.", provider, context={'name': 'Sol', 'kind': 'agent'})
    system = provider.calls[0]['system']
    assert 'You are Astra composing this reply' in system
    assert 'Incoming message sender' not in system or 'Sol' in system


def test_rebuilt_discussion_system_retains_latest_tool_evidence_for_repair(native):
    provider = Provider('The supplied expression returned 56.\nDONE')
    native.reply(provider, 'What did we discuss?', {'name': 'Jasper', 'kind': 'person'}, {}, [receipt()],
                 initial="I'll execute calculate.", conversation={'max_rounds': 0},
                 watch_evidence={'discussion_layers': [{'speaker': 'Jasper', 'said': 'An isolated discussion.'}]})
    system = provider.calls[0]['system']
    assert 'Conversation evidence:' in system and 'Finalization evidence:' in system
    assert '"expression":"7*8","exact":"56"' in system


def test_fresh_final_generation_cannot_release_a_receipt_conflict(native):
    provider = Provider("I'll execute calculate now.\nDONE")
    answer, spoken, statuses, _ = finalize(native, [receipt()], None, provider)
    assert answer == 'I could not produce a reply consistent with the recorded tool outcomes.'
    assert spoken == [answer] and statuses == ['receipt_conflict']
    assert len(provider.calls) == 1


def test_fresh_no_receipt_generation_keeps_normal_reply_path(native):
    provider = Provider("I'll think about that tomorrow.\nDONE")
    answer, spoken, statuses, _ = finalize(native, [], None, provider)
    assert answer == "I'll think about that tomorrow." and spoken == [answer]
    assert statuses == ['done'] and len(provider.calls) == 1


class StreamingProvider(Provider):
    def query(self, text, **kwargs):
        output = super().query(text, **kwargs)
        if callable(kwargs.get('on_delta')):
            kwargs['on_delta'](output)
        return output


def test_receipt_repair_continuation_is_checked_before_actual_sentence_delivery(native):
    provider = StreamingProvider('The returned result is', "I'll execute calculate now.\nDONE")
    answer, spoken, statuses, _ = finalize(native, [receipt()], "I'll calculate it.", provider, max_rounds=1)
    assert answer == 'I could not produce a reply consistent with the recorded tool outcomes.'
    assert spoken == [answer] and statuses == ['receipt_conflict']
    assert len(provider.calls) == 2
    assert all('on_delta' not in call for call in provider.calls)


def test_supported_receipt_continuation_preserves_generation_budget_and_done(native):
    provider = StreamingProvider('The returned result is', 'The returned result is 56.\nDONE')
    answer, spoken, statuses, _ = finalize(native, [receipt()], "I'll calculate it.", provider, max_rounds=1)
    assert answer == 'The returned result is 56.' and spoken == [answer]
    assert statuses == ['done'] and len(provider.calls) == 2
    assert all('on_delta' not in call for call in provider.calls)


def test_no_receipt_continuation_preserves_existing_stream_callback(native):
    provider = StreamingProvider('My next thought is complete.\nDONE')
    answer, spoken, statuses, _ = finalize(native, [], 'My next thought is', provider, max_rounds=1)
    assert answer == 'My next thought is complete.' and spoken == [answer]
    assert statuses == ['done'] and len(provider.calls) == 1
    assert callable(provider.calls[0]['on_delta'])


def test_legacy_status_repair_cannot_make_an_extra_actual_call_after_conflict(native, monkeypatch):
    monkeypatch.setenv('ASTRA_REPLY_STATUS_REPAIR', '1')
    provider = StreamingProvider("I'll execute calculate now.\nDONE")
    answer, spoken, statuses, _ = finalize(native, [receipt()], 'The result is 56.', provider, max_rounds=3)
    assert 'recorded tool outcomes' in answer
    assert all("I'll execute" not in sentence for sentence in spoken)
    assert statuses == ['receipt_conflict'] and len(provider.calls) == 1


def test_receipt_continuation_forwards_actual_cancellation_callback(native):
    cancelled_state = [False]
    cancelled = lambda: cancelled_state[0]
    class CancellingProvider(StreamingProvider):
        def query(self, text, **kwargs):
            assert kwargs.get('cancelled') is cancelled
            cancelled_state[0] = True
            return super().query(text, **kwargs)
    provider = CancellingProvider('The result is 56.\nDONE')
    spoken, statuses = [], []
    native.reply(provider, 'What is 7*8?', {'name': 'Jasper', 'kind': 'person'}, {}, [receipt()],
                 initial='The returned result is',
                 conversation={'emit': spoken.append, 'on_status': statuses.append,
                               'cancelled': cancelled, 'max_rounds': 1})
    assert spoken == [] and statuses == ['interrupted']
    assert len(provider.calls) == 1 and 'on_delta' not in provider.calls[0]


@pytest.mark.parametrize('tool', ['reason', 'update_activity'])
def test_blank_done_after_failed_tool_has_honest_delivered_acknowledgement(native, tool):
    provider = Provider(' \nDONE\n')
    row = receipt(tool, success=False, result={})
    before = json.dumps(row, sort_keys=True)
    answer, spoken, statuses, delivery = finalize(native, [row], None, provider)
    assert answer == 'A requested tool step failed. I could not produce an answer from its recorded outcome.'
    assert ' '.join(spoken) == answer and delivery.transcript(answer) == answer
    assert statuses == ['tool_report_missing'] and len(provider.calls) == 1
    assert json.dumps(row, sort_keys=True) == before


def test_blank_done_with_partial_success_retains_the_failed_step(native):
    provider = Provider('DONE')
    answer, spoken, statuses, _ = finalize(native, [receipt(), receipt('reason', success=False, result={})],
                                          None, provider)
    assert 'tool step failed' in answer and ' '.join(spoken) == answer
    assert '56' not in answer and statuses == ['tool_report_missing']
    assert len(provider.calls) == 1


@pytest.mark.parametrize('draft', ['DONE', ' \nDONE\n'])
def test_ordinary_blank_done_without_failed_tool_keeps_existing_completion(native, draft):
    provider = Provider()
    answer, spoken, statuses, _ = finalize(native, [], draft, provider)
    assert answer == '' and spoken == [] and statuses == ['done']
    assert provider.calls == []


def test_failed_tool_with_nonempty_honest_done_keeps_native_completion(native):
    provider = Provider()
    draft = 'The reasoning attempt failed; I have no usable conclusion.\nDONE'
    answer, spoken, statuses, _ = finalize(native, [receipt('reason', success=False, result={})], draft, provider)
    assert answer == draft.split('\n')[0] and spoken == [answer]
    assert statuses == ['done'] and provider.calls == []


def test_done_continuation_can_complete_a_failed_tool_report_draft(native):
    provider = Provider('DONE')
    draft = 'The reasoning attempt failed; I have no usable conclusion'
    answer, spoken, statuses, _ = finalize(native, [receipt('reason', success=False, result={})],
                                          draft, provider, max_rounds=1)
    assert answer == draft and spoken == [draft]
    assert statuses == ['done'] and len(provider.calls) == 1


def test_cancelled_failed_tool_reply_does_not_emit_a_new_acknowledgement(native):
    provider = Provider()
    spoken, statuses = [], []
    native.reply(provider, 'Check the supplied rules.', {'name': 'Jasper', 'kind': 'person'}, {},
                 [receipt('reason', success=False, result={})], initial='DONE',
                 conversation={'emit': spoken.append, 'on_status': statuses.append,
                               'cancelled': lambda: True, 'max_rounds': 1})
    assert spoken == [] and statuses == ['interrupted'] and provider.calls == []


@pytest.mark.parametrize('answer', ['DONE', 'MORE remains a literal label',
                                   '{"orders":[["A","B"],["B","A"]],"label":"DONE"}',
                                   '["MORE","DONE",[1,2]]', 'A before B',
                                   '{"action":"DONE","function":"literal data"}'])
def test_native_complete_first_preserves_literal_answer_data_and_has_no_query(native, answer):
    provider = Provider()
    spoken, statuses = [], []
    text, status = native.conversation.finish(provider, 'Return the stated answer exactly.', '', answer,
                                             emit=spoken.append, on_status=statuses.append,
                                             complete_first=True, max_rounds=3)
    assert text == answer and ' '.join(spoken) == answer
    assert status == 'complete_answer' and statuses == [status] and provider.calls == []


def test_complete_first_alone_keeps_literal_offer_data(native, monkeypatch):
    monkeypatch.setenv('ASTRA_REPLY_OFFERS', '1')
    provider = Provider()
    answer = 'The example contains an offer. Let me know if you need anything else.'
    text, status = native.conversation.finish(provider, 'Return the example exactly.', '', answer,
                                             complete_first=True, max_rounds=3)
    assert text == answer and status == 'complete_answer' and provider.calls == []


@pytest.mark.parametrize('row,answer', [
    (receipt(), "I'll execute calculate now."),
    (receipt(success=False, result={}), 'I calculated it and got 56.'),
    (receipt('discord', result={'status': 'queued'}, operation='post'), 'I sent the message.'),
])
def test_prepared_complete_answer_receipt_conflict_cannot_regenerate(native, row, answer):
    provider = Provider()
    text, spoken, statuses, _ = finalize(native, [row], answer, provider,
                                        complete_first=True, initial_composed=True, max_rounds=3)
    assert text == 'I could not produce a reply consistent with the recorded tool outcomes.'
    assert spoken == [text] and statuses == ['receipt_conflict'] and provider.calls == []


def test_prepared_complete_answer_does_not_enter_optional_watch_second_pass(native, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError('A prepared complete answer must not start a Watch generation.')
    module(monkeypatch, 'watch_narrative', reinspect=forbidden, review_answer=forbidden)
    provider = Provider()
    answer = '["B","A"]'
    text, spoken, statuses, _ = finalize(native, [receipt('reason', result={'conclusion': answer, 'verified': False})],
                                        answer, provider, question='List the valid orders under the supplied constraints.',
                                        complete_first=True, initial_composed=True,
                                        watch_evidence={'timeline': [], 'session_id': 'fixture'})
    assert text == answer and spoken == [answer] and statuses == ['complete_answer']
    assert provider.calls == []


@pytest.mark.parametrize('cancelled,answer,expected', [
    (lambda: True, 'A before B', 'interrupted'),
    (lambda: False, 'OFFLINE', 'generation_failed'),
])
def test_native_complete_first_keeps_cancellation_and_standin_failure(native, cancelled, answer, expected):
    provider = Provider()
    spoken, statuses = [], []
    text, status = native.conversation.finish(provider, 'Check the supplied rules.', '', answer,
                                             emit=spoken.append, on_status=statuses.append,
                                             complete_first=True, cancelled=cancelled, max_rounds=3)
    assert text == '' and spoken == [] and statuses == [expected] and status == expected
    assert provider.calls == []


@pytest.mark.parametrize('web,camera', [(True, False), (False, True)])
def test_prepared_complete_answer_cannot_reopen_optional_web_or_camera_path(native, monkeypatch, web, camera):
    def forbidden(*args, **kwargs):
        raise AssertionError('Prepared complete data cannot request another source or generation.')
    monkeypatch.setitem(native.reply.__globals__, 'wants_web_search', lambda text: web)
    monkeypatch.setitem(native.reply.__globals__, 'wants_camera', lambda text: camera)
    monkeypatch.setitem(native.reply.__globals__, 'web_pages', forbidden)
    monkeypatch.setitem(native.reply.__globals__, 'cite_web_sources', forbidden)
    module(monkeypatch, 'web_answer', answer=forbidden)
    provider = Provider()
    answer = '["A","B"]'
    text, spoken, statuses, _ = finalize(native, [receipt('reason', result={'conclusion': answer, 'verified': False})],
                                        answer, provider, complete_first=True, initial_composed=True)
    assert text == answer and spoken == [answer] and statuses == ['complete_answer']
    assert provider.calls == []


def test_complete_first_cancellation_inside_sentence_delivery_retains_only_accepted_speech(native):
    provider = Provider()
    checks, spoken, statuses = [], [], []
    def cancelled():
        checks.append(True)
        return len(checks) >= 3  # Outer delivery check passes; inner emit check refuses.
    text, status = native.conversation.finish(provider, 'Return the prepared answer exactly.', '',
                                             'First. Second.', emit=spoken.append, cancelled=cancelled,
                                             complete_first=True, max_rounds=0, on_status=statuses.append)
    assert text == '' and spoken == [] and status == 'interrupted' and statuses == [status]
    assert provider.calls == []


def test_complete_first_empty_answer_cancellation_reports_interrupted_without_index_error(native):
    provider = Provider()
    checks, spoken, statuses = [], [], []
    def cancelled():
        checks.append(True)
        return len(checks) >= 2
    text, status = native.conversation.finish(provider, 'Return the prepared answer exactly.', '', '',
                                             emit=spoken.append, cancelled=cancelled,
                                             complete_first=True, max_rounds=0, on_status=statuses.append)
    assert text == '' and spoken == [] and status == 'interrupted' and statuses == [status]
    assert provider.calls == []
