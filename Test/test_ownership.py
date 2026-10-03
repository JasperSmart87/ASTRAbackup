"""Ownership as structure (work/boundary-2026-10-03): whose a record is, derived from its own fields. Rows marked REAL come from Test/fixtures/ownership_real_rows.json (trimmed copies of her stores, 2026-10-03);
rows marked CONSTRUCTED are built here to pin a rule the real data does not exercise (there is no real activity event whose actor is a person, for instance) and say so."""
import json
import pathlib

import pytest

import ownership as ow

FX = json.loads((pathlib.Path(__file__).parent / 'fixtures' / 'ownership_real_rows.json').read_text(encoding='utf-8'))
PERSON_KIND = lambda name: {'my wanting': 'system', 'the easel': 'system', 'Codex': 'agent', 'Claude': 'agent', 'Astra': 'self'}.get(name, 'person')


@pytest.mark.parametrize('tag', ['painting', 'game'])
def test_real_lately_items_of_her_easel_and_game_table_are_hers_by_their_tag(tag):                  # REAL
    assert ow.owner_of('lately', FX['lately'][tag]) == {'actor': ow.SELF, 'name': None, 'field': 'tag'}


def test_a_watch_item_is_hers_by_its_tag_but_may_be_joint():                                           # REAL
    got = ow.owner_of('lately', FX['lately']['watch'])
    assert got['actor'] == ow.SELF and got['field'] == 'tag' and got['joint_possible'] is True           # nothing in the Watch record says who started the video


def test_an_item_of_an_unknown_tag_is_not_guessed_hers():                                              # CONSTRUCTED
    assert ow.owner_of('lately', {'tag': 'rumour', 'what': 'x'})['actor'] == ow.UNKNOWN
    assert ow.owner_of('lately', {'tag': 'heat'})['actor'] == ow.SELF


def test_both_real_receipt_shapes_with_arguments_are_her_calls():                                       # REAL
    assert ow.owner_of('receipt', FX['turns']['receipt_format1'])['actor'] == ow.SELF                   # {'arguments': {...}}
    assert ow.owner_of('receipt', FX['turns']['receipt_format2'])['actor'] == ow.SELF                   # {'call': {'name', 'arguments'}}
    assert ow.owner_of('receipt', {'success': True})['actor'] == ow.UNKNOWN


@pytest.mark.parametrize('name', ['model_generation', 'decision_budget', 'solo_decision', 'body_decision'])
def test_a_real_harness_note_is_the_systems_not_a_call_of_hers(name):                                    # REAL: a call with no arguments (10% of her real receipts)
    note = FX['receipt_notes'][name]
    assert 'arguments' not in note['call']
    assert ow.owner_of('receipt', note) == {'actor': ow.SYSTEM, 'name': None, 'field': 'call'}


def test_an_activity_event_belongs_to_its_actor_field():                                               # REAL for 'Astra' and the free-text actors, CONSTRUCTED for a person
    assert ow.owner_of('activity_event', FX['activity_event']) == {'actor': ow.SELF, 'name': None, 'field': 'actor'}
    free = FX['activity_event_free_text']
    assert free['Astra']['actor'].startswith('Astra: ') and ow.owner_of('activity_event', free['Astra'])['actor'] == ow.SELF           # "Astra: restored text from revision 8"
    assert free['Codex']['actor'].startswith('Codex: ') and ow.owner_of('activity_event', free['Codex'], PERSON_KIND) == {'actor': ow.AGENT, 'name': 'Codex', 'field': 'actor'}
    assert ow.owner_of('activity_event', {'actor': 'Jasper'}, PERSON_KIND) == {'actor': ow.PERSON, 'name': 'Jasper', 'field': 'actor'}      # CONSTRUCTED
    assert ow.owner_of('activity_event', {'actor': ''})['actor'] == ow.UNKNOWN


def test_a_turn_request_is_its_speakers_and_the_reply_is_hers():                                        # REAL
    jasper = FX['turns']['jasper_turn']
    pieces = ow.parts('turn', jasper, PERSON_KIND)
    assert [(role, owner['actor']) for role, _, owner in pieces] == [('request', ow.PERSON), ('reply', ow.SELF)]
    assert pieces[0][2]['name'] == 'Jasper' and pieces[0][1] == jasper['request']
    unnamed = ow.parts('turn', FX['turns']['unnamed_turn'], PERSON_KIND)
    assert unnamed[0][2] == {'actor': ow.UNKNOWN, 'name': None, 'field': 'speaker'}                      # an unnamed speaker is not assumed to be anyone


def test_a_probe_or_a_system_opportunity_is_not_a_person():                                              # CONSTRUCTED rows, real names
    assert ow.owner_of('turn', {'speaker': 'Codex'}, PERSON_KIND)['actor'] == ow.AGENT
    assert ow.owner_of('turn', {'speaker': 'my wanting'}, PERSON_KIND)['actor'] == ow.SYSTEM


def test_real_exchanges_take_their_owner_from_the_from_field():                                          # REAL
    for exchange in FX['exchanges']:
        pieces = ow.parts('exchange', exchange, PERSON_KIND)
        assert pieces[1][2]['actor'] == ow.SELF and pieces[0][1] == exchange['said']
        assert pieces[0][2]['actor'] in ((ow.UNKNOWN,) if exchange['from'] == 'unknown speaker' else (ow.PERSON, ow.AGENT, ow.SYSTEM)), (exchange['from'], pieces[0][2])


def test_her_own_unprompted_line_is_an_exchange_from_her_not_from_a_person():                           # REAL
    line = FX['exchange_from_astra']
    assert line['from'] == 'Astra'
    assert ow.parts('exchange', line, PERSON_KIND)[0][2] == {'actor': ow.SELF, 'name': None, 'field': 'from'}
    assert ow.owner_of('exchange', line)['actor'] == ow.SELF                                              # without a kind_of at all


def test_ownership_never_reads_the_wording_of_a_record():                                                # CONSTRUCTED: the same words under another owner field
    a = ow.owner_of('turn', {'speaker': 'Jasper', 'request': 'I painted this'}, PERSON_KIND)
    b = ow.owner_of('turn', {'speaker': 'Codex', 'request': 'I painted this'}, PERSON_KIND)
    assert (a['actor'], b['actor']) == (ow.PERSON, ow.AGENT)
    assert ow.owner_of('lately', {'tag': 'painting', 'what': 'you saved a painting'})['actor'] == ow.SELF   # a record that is worded wrongly is still hers


def test_garbage_never_raises():
    for kind in ('lately', 'receipt', 'turn', 'exchange', 'activity_event', 'nope'):
        for junk in (None, 3, 'x', [], {}):
            assert ow.owner_of(kind, junk)['actor'] in (ow.UNKNOWN, ow.PERSON, ow.SELF)
    assert ow.parts('turn', {'speaker': None, 'request': None, 'response': None})[1][1] == ''
    assert ow.parts('turn', None) == []
