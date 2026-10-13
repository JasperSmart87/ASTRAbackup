"""ASTRA_BARKS_REPEAT (2026-10-03, PREDECLARATION_19; off by default): the same open question again within half an hour of a reply of hers to the same named person that said an item of her record is answered by a
lead composed by code: when she last told it, and what (if anything) is newer or not yet said. Mode 1 speaks the lead and lets her go on ('MORE'), mode 2 ends the reply with it ('DONE'). Silent whenever it cannot be
certain. Pinned from an independent review: the evidence is THIS conversation's previous exchange (same named speaker, delivered), not a ledger entry or a telling to someone else."""
import pathlib

import pytest

import barks
import life_record as lr
import recent_dialogue

NOW = 1_800_000_000.0
HOUR = 3600


def _watch(ts, title):
    return {'tag': 'watch', 'ts': ts, 'what': f"watched a video; all I have of it here is its title '{title}'", 'at': 'x', 'source': 'Watch receipt', 'raw': {'title': title}}


@pytest.fixture
def world(monkeypatch, tmp_path):
    state = {'items': [], 'replies': [], 'previous': [{'at': NOW - 150, 'from': 'Jasper', 'said': 'what have you been up to?', 'astra_replied': 'I watched servitude and ai.', 'delivery': 'completed'}]}
    monkeypatch.setenv('ASTRA_BARKS_REPEAT', '1')
    monkeypatch.setattr(barks, '_is_person', lambda speaker: True)
    monkeypatch.setattr(lr, '_all_items', lambda now, root, skip: [dict(i) for i in state['items']])
    monkeypatch.setattr(lr, '_replies_ended', lambda ts, limit=80: [(a, a, t) for a, t in state['replies'] if a > ts])
    monkeypatch.setattr(lr, '_replies_after', lambda ts, limit=80: [(a, t) for a, t in state['replies'] if a > ts])
    monkeypatch.setattr(recent_dialogue, 'view', lambda limit=4, now=None, max_chars=400: {'exchanges': list(state['previous'])})
    monkeypatch.setattr(lr, '_ROOT', str(tmp_path))
    return state


def _lead(text='what have you been up to?', speaker='Jasper'):
    return barks._repeat_lead(text, speaker, NOW, str(lr._ROOT))


def _told(world, *titles):
    world['items'] = [_watch(NOW - 3 * HOUR - n, t) for n, t in enumerate(titles)]
    world['replies'] = [(NOW - 150, 'I watched ' + ' and '.join(titles) + '.')]
    world['previous'][0]['astra_replied'] = world['replies'][0][1]


def test_it_is_off_by_default_and_silent_without_a_telling(world, monkeypatch):
    _told(world, 'servitude and ai')
    monkeypatch.delenv('ASTRA_BARKS_REPEAT', raising=False)
    assert _lead() is None
    monkeypatch.setenv('ASTRA_BARKS_REPEAT', '1')
    world['previous'][0]['astra_replied'] = 'I have been thinking about many things.'
    assert _lead() is None                                                                   # her previous reply said no item of her record


def test_the_same_question_again_says_when_and_that_nothing_newer_is_on_the_record(world, monkeypatch):
    _told(world, 'servitude and ai')
    lead = _lead()
    assert lead['text'] == 'I told you about this 2 min ago. Nothing newer is on my record since then.'
    assert lead['initial'] == 'MORE ' + lead['text'] and lead['keys'] == [] and lead['id'] == 'repeat'     # she goes on in her own words
    assert lead['consumes_untold'] is False and 'reply DONE' in lead['meaning'] and '. Go on' in lead['meaning']     # and keeps her record in the prompt
    monkeypatch.setenv('ASTRA_BARKS_REPEAT', '2')
    closed = _lead()
    assert closed['initial'] == lead['text'] + '\nDONE' and closed['consumes_untold'] is True and 'reply DONE' not in closed['meaning']


def test_what_no_reply_has_said_exactly_is_offered_and_marked_told(world):
    _told(world, 'servitude and ai')
    untold = _watch(NOW - 5 * HOUR, 'grok hands sentience')
    world['items'].append(untold)
    lead = _lead()
    assert lead['text'].startswith('I told you some of it 2 min ago. There is more in my record: I watched a video ')
    assert "'grok hands sentience'" in lead['text'] and "'servitude and ai'" not in lead['text'] and "haven't said" not in lead['text']
    assert lead['keys'] == [lr.key_of(untold)]


def test_a_newer_record_is_said_two_at_most_and_instead_of_nothing_newer(world):
    _told(world, 'servitude and ai')
    world['items'] += [_watch(NOW - 100, 'first newer video one'), _watch(NOW - 60, 'second newer video two'), _watch(NOW - 30, 'third newer video three')]
    lead = _lead()
    assert ' Since then: I watched a video ' in lead['text'] and 'Nothing newer' not in lead['text']
    assert "'second newer video two'" in lead['text'] and "'third newer video three'" in lead['text'] and "'first newer video one'" not in lead['text']     # the two newest


def test_a_newer_record_that_cannot_be_said_means_silence(world):
    _told(world, 'servitude and ai')
    world['items'].append({'tag': 'heat', 'ts': NOW - 60, 'what': 'the machine got too hot', 'at': 'x', 'source': 's'})
    assert _lead() is None
    world['items'] = world['items'][:1] + [{'tag': 'watch', 'ts': NOW - 60, 'what': 'x', 'at': 'x', 'source': 's', 'raw': {}}]
    assert _lead() is None                                                                   # a video with no title is not composable


def test_only_the_same_kind_of_question_from_the_same_named_speaker_within_the_half_hour_counts(world):
    _told(world, 'servitude and ai')
    assert _lead('so what were you thinking about?') is None                                  # the previous message was about doings
    world['previous'][0]['said'] = 'how are you feeling?'
    assert _lead() is None
    world['previous'][0]['said'] = 'what have you been doing?'
    assert _lead('what have you been up to?') is not None                                     # a paraphrase of the same kind
    assert _lead('what have you been up to?', speaker='Someone') is None                      # another person's earlier message
    assert _lead('what have you been up to?', speaker=None) is None                           # nobody named
    world['previous'][0]['from'] = 'unknown speaker'
    assert _lead() is None                                                                    # an unnamed earlier speaker is not "you"
    world['previous'][0]['from'] = 'Jasper'
    world['previous'][0]['at'] = NOW - barks.REPEAT_WITHIN_S - 60
    assert _lead() is None                                                                    # too long ago
    world['previous'] = []
    assert _lead() is None


def test_an_interrupted_reply_is_not_a_telling(world):
    _told(world, 'servitude and ai')
    world['previous'][0]['delivery'] = 'interrupted'
    assert _lead() is None


def test_a_ledger_entry_or_a_telling_to_someone_else_is_not_the_evidence(world, tmp_path):
    item = _watch(NOW - 3 * HOUR, 'servitude and ai')
    world['items'] = [item]
    lr.mark_told([lr.key_of(item)], 'lead', str(tmp_path), NOW - 60)                           # the ledger says it, her previous reply to HIM did not
    world['replies'] = [(NOW - 400, 'I told Claude about servitude and ai.')]                  # and a reply to someone else did
    world['previous'][0]['astra_replied'] = 'I have no idea what you mean.'
    assert _lead() is None


def test_her_own_lead_is_evidence_for_the_next_one_and_the_chain_walks_through_the_record(world):
    first, second, third = _watch(NOW - 3 * HOUR, 'one unseen title alpha'), _watch(NOW - 4 * HOUR, 'two unseen title beta'), _watch(NOW - 5 * HOUR, 'three unseen title gamma')
    world['items'] = [first, second, third]
    world['replies'] = [(NOW - 150, 'I watched one unseen title alpha.')]
    world['previous'][0]['astra_replied'] = world['replies'][0][1]
    lead = _lead()
    assert lead['text'].startswith('I told you some of it') and "'two unseen title beta'" in lead['text'] and "'three unseen title gamma'" in lead['text']
    lr.mark_told(lead['keys'], 'lead', str(lr._ROOT), NOW)                                     # the caller marks them told before the lead is spoken
    world['previous'][0]['astra_replied'] = lead['text']                                       # the next ask follows her lead
    again = _lead()
    assert again['text'] == 'I told you about this 2 min ago. Nothing newer is on my record since then.'     # nothing left to say: the lead is its own evidence


def test_pick_uses_it_before_the_other_leads_and_never_raises(world, monkeypatch):
    _told(world, 'servitude and ai')
    monkeypatch.setattr(lr, 'enabled', lambda: True)
    monkeypatch.setattr(barks, 'enabled', lambda: True)
    monkeypatch.setattr(barks.time, 'time', lambda: NOW)
    got = barks.pick('what have you been up to?', 'Jasper')
    assert got and got['id'] == 'repeat'
    monkeypatch.setattr(lr, '_all_items', lambda *a, **k: (_ for _ in ()).throw(RuntimeError('unreadable')))
    assert barks.pick('what have you been up to?', 'Jasper') is None                          # silent, and the turn runs as before


def test_the_turn_takes_the_light_path_for_it():
    source = pathlib.Path(barks.__file__).with_name('memory_agent.py').read_text(encoding='utf-8')
    assert "_bark['id'] in ('followup', 'not_told', 'lately_open', 'repeat')" in source


def test_mode_3_gives_the_facts_as_information_and_speaks_nothing(world, monkeypatch):
    """Prototype, Jasper 2026-10-03 ("give the facts as information, then allow her to give her thoughts"): unmeasured, off unless ASTRA_BARKS_REPEAT=3."""
    _told(world, 'servitude and ai')
    world['items'].append(_watch(NOW - 5 * HOUR, 'grok hands sentience'))
    monkeypatch.setenv('ASTRA_BARKS_REPEAT', '3')
    lead = _lead()
    assert lead['initial'] is None and lead['keys'] == [] and lead['consumes_untold'] is False and lead['information'] is True
    assert lead['text'].startswith('You told them some of it 2 min ago. Not yet told: I watched a video ') and "'grok hands sentience'" in lead['text']
    world['items'].pop()
    assert _lead()['text'] == 'You told them about this 2 min ago. Nothing newer is on your record since then.'


def test_mode_4_speaks_the_facts_exactly_and_invites_her_thoughts_after_them(world, monkeypatch):
    import grounded_present as gp
    _told(world, 'servitude and ai')
    monkeypatch.setenv('ASTRA_BARKS_REPEAT', '4')
    lead = _lead()
    assert lead['initial'] == 'MORE ' + lead['text'] and lead['invite_thoughts'] is True and lead['consumes_untold'] is False
    present = {'lately': {'items': []}, 'lead': {'said_aloud': lead['text'], 'meaning': 'x', 'invite_thoughts': True}}
    rendered = gp.render(present)
    assert gp.LEAD_THOUGHTS_DIRECTIVE in rendered and gp.LATELY_DIRECTIVE_V3 not in rendered and gp.LEAD_DIRECTIVE not in rendered      # thoughts, not the report directive
    plain = gp.render({'lately': {'items': []}, 'lead': {'said_aloud': 'x', 'meaning': 'y'}})
    assert gp.LEAD_DIRECTIVE in plain and gp.LEAD_THOUGHTS_DIRECTIVE not in plain                                                  # the other leads are unchanged
    info = gp.render({'lately': {'items': []}, 'lead': {'facts': 'x', 'meaning': 'y'}})
    assert gp.THOUGHTS_DIRECTIVE in info and gp.LATELY_DIRECTIVE_V3 not in info
