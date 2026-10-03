"""Part 3 of the conversation-integration repair (2026-09-16): the easel's invitation is consistent with the stage it is
asked at (a choice; the brush opens after a yes) and with the turn's tool view (no paint tool callable in that turn).
No painting is performed and no answer is prescribed."""
import memory_agent


def test_the_invitation_states_the_choice_stage_and_matches_the_tool_view():
    import app
    closed = app.easel_invitation(False)
    opened = app.easel_invitation(True)
    assert closed.startswith('A canvas can be opened on your easel') and opened.startswith('A canvas is open on your easel')
    for q in (closed, opened):
        assert 'This is only the choice' in q and 'if you say yes, the easel opens the canvas' in q and 'if you say no, nothing opens' in q
        assert q.endswith('Answer with just yes or no.')
        assert 'You have a brush' not in q
    # the choice turn offers no paint tool even though the invitation names the canvas: a system asker's turn is
    # a choice stage, and the loop takes the paint group out of the offer for it
    from unittest.mock import Mock, patch
    import daily_tools
    llm = Mock(); llm.query_tools.return_value = ('No.', [])
    with patch('body_sense.read', return_value={'skeletal': {'available': False}, 'internal': {'available': False}}),          patch('watch_memory.conversation_evidence', return_value={'active': False}),          patch('person_memory.profile', side_effect=KeyError('none')),          patch('people.kind_of', lambda n: 'system' if n == 'the easel' else 'person'),          patch.object(memory_agent, 'finish', lambda *a, **k: ('No.', 'done')):
        memory_agent.run(llm, closed, 'the easel', how_known='system', max_rounds=2,
                         daily={'schema': daily_tools.SCHEMA, 'execute': lambda n, a, brain=None: {}, 'selective_tools': True},
                         conversation={'emit': lambda s: None})
    offered = [t['function']['name'] for t in llm.query_tools.call_args.kwargs['tools']]
    assert 'paint' not in offered
