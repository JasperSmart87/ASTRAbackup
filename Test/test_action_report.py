import action_report


def test_empty_notebook_creation_does_not_claim_saved_content():
    text = action_report.describe([{'success': True, 'arguments': {'action': 'create_activity'},
        'result': {'id': 'a', 'title': 'Notes', 'revision': 1, 'state': 'active', 'notebook': ''}}])
    assert text.startswith('Created')
    assert 'no saved text yet' in text


def test_actual_notebook_update_is_reported_as_saved():
    text = action_report.describe([{'success': True, 'arguments': {'action': 'update_activity'},
        'result': {'id': 'a', 'title': 'Notes', 'revision': 2, 'state': 'active', 'notebook': 'Actual text'}}])
    assert text.startswith('Saved')
    assert 'no saved text yet' not in text


def test_reasoning_and_calculation_do_not_replace_saved_action_evidence():
    helpers = [{'arguments':{'action':'reason'},'success':True,'result':{'conclusion':'Save it.'}},
               {'arguments':{'action':'calculate'},'success':True,'result':{'exact':'19'}}]
    assert action_report.describe(helpers) is None
    assert action_report.describe([{'call':{'name':'calculate'},'success':False,
                                    'error':'Unsupported arithmetic.'}]) is None
    text = action_report.describe(helpers + [{'arguments':{'action':'update_activity'},'success':True,
        'result':{'id':'a','title':'Notes','revision':2,'state':'active','notebook':'final: 19'}}])
    assert text.startswith('Saved')
