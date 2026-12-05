"""The interests tool says what each action needs (2026-10-02, work/loop-vs-spiral-2026-10-02: Learn feeds nothing forward).

Her journal holds 25 calls to the interests tool: the 9 that succeeded were list, read and propose; all 14 reviews failed, 11 for lacking the reflection (the schema never said
it was needed: `required` is only the action and four of the six parameters had no description) and 3 for naming a step that is not evidence under an error that did not say
which step or what counts; a propose that passed evidence_steps and a stale link_project revision failed too. Every message and description below is a fact about the tool, never an instruction about what to think. Isolated: temp activities store."""
import pytest

import activities
import daily_tools
import interests


@pytest.fixture(autouse=True)
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(activities, 'PATH', tmp_path / 'activities.sqlite3')


def _schema():
    return next(s['function'] for s in daily_tools.SCHEMA if s['function']['name'] == 'interests')


def test_the_schema_says_what_each_action_needs():
    spec = _schema()
    for needed in ('review needs identity, revision, reflection and evidence_steps', 'set_state needs identity, revision, state and reflection',
                   'link_project needs identity, revision and activity_id', 'propose needs title'):
        assert needed in spec['description']
    props = spec['parameters']['properties']
    for name in ('reflection', 'revision', 'evaluation', 'evidence_steps', 'activity_id'):
        assert props[name].get('description'), name
    # 20261020-2000: needs ASTRA_INTERESTS_EVIDENCE_WORDING=1 -- the split schema text had dropped the update_activity
    # naming (and read_body command, which interests.py accepts). Unchanged assertion: the schema must say it.
    assert 'update_activity' in props['evidence_steps']['description'] and 'game, paint, discord, calculate' in props['evidence_steps']['description']
    assert props['reflection']['type'] == 'string' and props['evidence_steps']['type'] == 'array' and props['evaluation']['maximum'] == 2     # the types did not move
    assert spec['parameters']['required'] == ['action']


def _review(item, **kw):
    args = dict(identity=item['id'], revision=1, evaluation=1, evidence_steps=[1], turn_id='t1', receipts=[{'arguments': {'action': 'calculate'}, 'success': True, 'result': {'value': 12}}])
    args.update(kw)
    return interests.tool('review', **args)


def test_a_review_or_set_state_without_a_reflection_says_it_needs_one_and_a_propose_does_not(monkeypatch):
    # 20261020-2000: with ASTRA_INTERESTS_SPLIT (default on, 2026-10-07 audit) the missing field is named first,
    # with every needed field and an example; the older sentence is what the switch off gives. Both pinned.
    item = interests.tool('propose', title='Patterns', question='Which repeat?')
    with pytest.raises(ValueError, match='review is missing reflection. review needs identity, revision, reflection, evidence_steps'):
        _review(item)
    with pytest.raises(ValueError, match='set_state is missing reflection'):
        interests.tool('set_state', identity=item['id'], revision=1, state='active')
    monkeypatch.setenv('ASTRA_INTERESTS_SPLIT', '0')
    with pytest.raises(ValueError, match='review needs a reflection: what the evidence showed, in your own words'):
        _review(item)
    with pytest.raises(ValueError, match='set_state needs a reflection'):
        interests.tool('set_state', identity=item['id'], revision=1, state='active')
    monkeypatch.delenv('ASTRA_INTERESTS_SPLIT')
    assert interests.tool('propose', title='Shapes')['state'] == 'tentative'                        # a propose needs none
    assert _review(item, reflection='The calculation returned 12.')['observed_reviews'] == 1


def test_an_evidence_step_that_is_not_evidence_is_named_with_what_counts():
    item = interests.tool('propose', title='Patterns', question='Which repeat?')
    note = {'arguments': {'action': 'update_activity'}, 'success': True, 'result': {}}
    with pytest.raises(ValueError) as caught:
        _review(item, reflection='I wrote it down.', evidence_steps=[1, 2], receipts=[{'arguments': {'action': 'calculate'}, 'success': True}, note])
    message = str(caught.value)
    assert 'Step 2 was update_activity' in message and 'game, paint, discord, calculate, read_memory, read_exchange, read_body (summary, joints, internal, command), world or observe_room' in message
    assert message.startswith('Evidence must reference an activity or observation')                  # the old sentence is kept, extended


def test_an_over_long_reflection_keeps_its_own_error_and_a_claim_about_the_activity_id_is_true():
    item = interests.tool('propose', title='Patterns', question='Which repeat?')
    with pytest.raises(ValueError) as caught:
        _review(item, reflection='x' * 1600)
    assert 'needs a reflection' not in str(caught.value)                                            # it was supplied; only its length is wrong
    description = _schema()['parameters']['properties']['activity_id']['description']
    assert 'unique exact title' not in description                                                  # link_project resolves the ID only
    assert 'evaluation' not in _schema()['description'].split('review needs', 1)[1].split(';', 1)[0]  # a review without one is accepted, so it is not listed as needed


def _body(detail, **result):
    return {'arguments': {'action': 'read_body', 'detail': detail}, 'tool_arguments': {'detail': detail}, 'success': True, 'result': result}


def test_a_body_reading_counts_as_evidence_and_carries_its_provenance():
    """Jasper, 2026-10-03: read_body good enough to count. A reading of the vessel is an observation; each step says which reading, whether the vessel was live and when the sensor last sampled."""
    item = interests.tool('propose', title='Posture', question='How do I stand?')
    live = _body('summary', body_live=True, sensations={'skeletal': {'available': True, 'sampled_at': 1790000000.5}})
    done = _review(item, reflection='I stood upright.', evidence_steps=[1], receipts=[live])
    event = interests.tool('read', identity=done['id'])['events'][0]
    assert event['evidence'][0]['tool'] == 'read_body'
    assert event['evidence'][0]['reading'] == {'detail': 'summary', 'body_live': True, 'sampled_at': 1790000000.5}


def test_a_reading_of_a_vessel_that_was_not_live_says_so_and_a_missing_detail_is_the_summary():
    item = interests.tool('propose', title='Posture', question='How do I stand?')
    stale = {'arguments': {'action': 'read_body'}, 'success': True, 'result': {'body_live': False, 'sensations': 'not a dict'}}
    done = _review(item, reflection='The body was not live.', evidence_steps=[1], receipts=[stale])
    assert interests.tool('read', identity=done['id'])['events'][0]['evidence'][0]['reading'] == {'detail': 'summary', 'body_live': False}
    other = interests.tool('propose', title='Joints', question='Which joints?')
    failed = {'arguments': {'action': 'read_body'}, 'tool_arguments': {'detail': 'joints'}, 'success': False, 'result': None, 'error': 'unavailable'}
    done = _review(other, reflection='The reading failed.', evidence_steps=[1], receipts=[failed])
    event = interests.tool('read', identity=done['id'])['events'][0]['evidence'][0]
    assert event['success'] is False and event['reading'] == {'detail': 'joints'}                                    # failed attempts count, and carry no invented provenance


def test_the_details_that_hold_predictions_are_not_a_reading():
    item = interests.tool('propose', title='Recovery', question='How do I recover?')
    for detail in ('learning', 'recovery'):
        with pytest.raises(ValueError) as caught:
            _review(item, reflection='I recovered.', evidence_steps=[1], receipts=[_body(detail, body_live=True)])
        assert f'Step 1 was read_body detail {detail}' in str(caught.value) and 'summary, joints, internal or command' in str(caught.value)
    assert 'read_body' in _schema()['parameters']['properties']['evidence_steps']['description']
