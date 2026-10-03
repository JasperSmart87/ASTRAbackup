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
    assert 'update_activity' in props['evidence_steps']['description'] and 'game, paint, discord, calculate' in props['evidence_steps']['description']
    assert props['reflection']['type'] == 'string' and props['evidence_steps']['type'] == 'array' and props['evaluation']['maximum'] == 2     # the types did not move
    assert spec['parameters']['required'] == ['action']


def _review(item, **kw):
    args = dict(identity=item['id'], revision=1, evaluation=1, evidence_steps=[1], turn_id='t1', receipts=[{'arguments': {'action': 'calculate'}, 'success': True, 'result': {'value': 12}}])
    args.update(kw)
    return interests.tool('review', **args)


def test_a_review_or_set_state_without_a_reflection_says_it_needs_one_and_a_propose_does_not():
    item = interests.tool('propose', title='Patterns', question='Which repeat?')
    with pytest.raises(ValueError, match='review needs a reflection: what the evidence showed, in your own words'):
        _review(item)
    with pytest.raises(ValueError, match='set_state needs a reflection'):
        interests.tool('set_state', identity=item['id'], revision=1, state='active')
    assert interests.tool('propose', title='Shapes')['state'] == 'tentative'                        # a propose needs none
    assert _review(item, reflection='The calculation returned 12.')['observed_reviews'] == 1


def test_an_evidence_step_that_is_not_evidence_is_named_with_what_counts():
    item = interests.tool('propose', title='Patterns', question='Which repeat?')
    note = {'arguments': {'action': 'update_activity'}, 'success': True, 'result': {}}
    with pytest.raises(ValueError) as caught:
        _review(item, reflection='I wrote it down.', evidence_steps=[1, 2], receipts=[{'arguments': {'action': 'calculate'}, 'success': True}, note])
    message = str(caught.value)
    assert 'Step 2 was update_activity' in message and 'game, paint, discord, calculate, read_memory, read_exchange, world or observe_room' in message
    assert message.startswith('Evidence must reference an activity or observation')                  # the old sentence is kept, extended


def test_an_over_long_reflection_keeps_its_own_error_and_a_claim_about_the_activity_id_is_true():
    item = interests.tool('propose', title='Patterns', question='Which repeat?')
    with pytest.raises(ValueError) as caught:
        _review(item, reflection='x' * 1600)
    assert 'needs a reflection' not in str(caught.value)                                            # it was supplied; only its length is wrong
    description = _schema()['parameters']['properties']['activity_id']['description']
    assert 'unique exact title' not in description                                                  # link_project resolves the ID only
    assert 'evaluation' not in _schema()['description'].split('review needs', 1)[1].split(';', 1)[0]  # a review without one is accepted, so it is not listed as needed
