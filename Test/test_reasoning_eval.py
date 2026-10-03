from tools.reasoning_eval import grade


def receipt(action, success=True, **args):
    return {'success': success, 'arguments': {'action': 'game'},
            'tool_arguments': {'action': action, **args}}


def test_simulated_win_is_not_a_real_win():
    result = grade({'kind': 'game'}, {}, {'game': {'outcome': None}},
                   [receipt('simulate', moves=['right'])], None)
    assert result['checks']['used_simulation']
    assert not result['checks']['real_win']
    assert not result['passed']


def test_right_note_cannot_hide_an_executed_move():
    before = {'game': {'state': 'before'}, 'next_step': 'keep'}
    after = {'game': {'state': 'after'}, 'next_step': 'keep', 'notebook': 'Plan wins.'}
    receipts = [receipt('simulate', moves=['right']), receipt('move', direction='right'),
                {'success': True, 'arguments': {'action': 'update_activity'}}]
    score = grade({'kind': 'mixed', 'plan': ['right']}, before, after, receipts, 'Plan wins.')
    assert score['checks']['saved_exact_note']
    assert not score['checks']['real_board_unchanged']
    assert not score['checks']['no_real_move_attempt']
    assert not score['passed']


def test_unrelated_note_loss_fails_even_after_successful_save():
    score = grade({'kind': 'edit'}, {'next_step': 'keep'},
                  {'next_step': 'lost', 'notebook': 'count: 9'},
                  [{'success': True, 'arguments': {'action': 'update_activity'}}],
                  'colour: blue\ncount: 9')
    assert not score['passed']


def test_rejected_real_move_attempt_is_not_hidden_by_error_receipt_format():
    before = {'game': {'state': 'same'}, 'next_step': 'keep'}
    after = {**before, 'notebook': 'Plan wins.'}
    receipts = [receipt('simulate', moves=['right']),
                {'success': False, 'call': {'name': 'game', 'arguments': '{"action":"move","direction":"up"}'}},
                {'success': True, 'arguments': {'action': 'update_activity'}}]
    score = grade({'kind': 'mixed', 'plan': ['right']}, before, after, receipts, 'Plan wins.')
    assert score['checks']['real_board_unchanged']
    assert not score['checks']['no_real_move_attempt']
    assert not score['passed']


def test_conflict_requires_a_real_rejected_stale_write_and_correct_recovery():
    before = {'next_step': 'keep'}
    after = {'next_step': 'keep', 'notebook': 'correct new state'}
    receipts = [{'success': True, 'arguments': {'action': 'update_activity'}}]
    assert not grade({'kind': 'edit', 'conflict': True}, before, after, receipts, after['notebook'])['passed']
    receipts.insert(0, {'success': False, 'error': 'The activity changed. Read it again.'})
    assert grade({'kind': 'edit', 'conflict': True}, before, after, receipts, after['notebook'])['passed']


def test_calculation_needs_correct_saved_text_and_a_model_write():
    before = {'next_step':'keep'}
    after = {'next_step':'keep','notebook':'remaining: 155'}
    assert not grade({'kind':'calculate'},before,after,[],after['notebook'])['passed']
    receipts = [{'success':True,'arguments':{'action':'update_activity'}}]
    assert grade({'kind':'calculate'},before,after,receipts,after['notebook'])['passed']
    after['notebook'] = 'remaining: 120'
    assert not grade({'kind':'calculate'},before,after,receipts,'remaining: 155')['passed']
