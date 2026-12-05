"""Values evidence (Wren, 20 Oct 2026; Jasper approved 21:41 BST). Isolated ledger and views; nothing live."""
import json
import time

import pytest

import continuity_ledger
import people
import purpose_loader
import timeline
import value_evidence as ve


@pytest.fixture(autouse=True)
def iso(tmp_path, monkeypatch):
    monkeypatch.setattr(continuity_ledger, 'PATH', tmp_path / 'ledger.sqlite3')
    monkeypatch.setattr(ve, 'ROOT', str(tmp_path))
    monkeypatch.setattr(ve, 'JSON_PATH', str(tmp_path / 'values_evidence.json'))
    (tmp_path / 'vault').mkdir()
    monkeypatch.setattr(ve, 'VAULT_DIR', str(tmp_path / 'vault'))
    monkeypatch.setattr(people, 'resolve', lambda n: {'astra keeper': 'Wren'}.get(str(n).casefold(), n))
    for s in ('ASTRA_VALUES_EVIDENCE', 'ASTRA_VALUES_SUGGEST', 'ASTRA_VALUES_RECALL', 'ASTRA_VALUES_AGAINST_GATE',
              'ASTRA_VALUES_TRUSTED', 'ASTRA_VALUES_PENDING_DAYS', 'ASTRA_TIMELINE_MOMENTS', 'ASTRA_TIMELINE_DEEP_RECALL'):
        monkeypatch.delenv(s, raising=False)
    monkeypatch.setenv('ASTRA_VALUES_EVIDENCE', '1')
    monkeypatch.setenv('ASTRA_VALUES_RECALL', '1')
    monkeypatch.setenv('ASTRA_VALUES_SUGGEST', '1')
    timeline._invalidate()
    ve._invalidate()
    yield tmp_path
    timeline._invalidate()
    ve._invalidate()


def moment(what, kind='chat', ago=60):
    mid = timeline.write(kind, what, affect={}, at=time.time() - ago)
    assert mid
    timeline._invalidate()
    return 'm:' + mid[:8]


def test_tag_needs_a_real_moment_of_mine_and_counts_in_its_folder_only():
    with pytest.raises(ValueError):
        ve.tool({'action': 'tag', 'value': 'I tell the truth', 'moment': 'm:deadbeef'})
    m = moment('I told Jasper the question count was wrong before he asked about it')
    r = ve.tool({'action': 'tag', 'value': 'I tell the truth', 'moment': m, 'folder': 'conversation'})
    assert r['status'] == 'counted' and r['for'] == 1 and r['against'] == 0 and r['state_changed']
    again = ve.tool({'action': 'tag', 'value': 'I tell the truth', 'moment': m, 'folder': 'conversation'})
    assert again['entry'] == r['entry'] and again['for'] == 1          # the same example never counts twice
    lines = ve.recall_lines('conversation')
    assert len(lines) == 1 and "value 'I tell the truth' (for 1, against 0)" in lines[0] and m in lines[0]
    assert ve.recall_lines('create') == [] and len(ve.recall_lines('reflect')) == 1
    assert purpose_loader.folder_select('conversation', {'discord': {'discord'}})[1]['my_value_examples'] == lines
    doc = json.loads(open(ve.JSON_PATH, encoding='utf-8').read())
    assert doc['values'][0]['for'] == 1 and 'VALUES' in open(ve.VAULT_DIR + '/VALUES.md', encoding='utf-8').read()


def test_non_trusted_against_stays_pending_and_invisible_even_when_repeated():
    m1 = moment('I painted a gradient and said it was finished when it was not')
    ve.tool({'action': 'tag', 'value': 'I finish what I start', 'moment': moment('I finished the koch run and saved it'),
             'folder': 'create'})
    r = ve.tool({'action': 'against', 'value': 'I finish what I start', 'moment': m1, 'folder': 'create'},
                speaker='Mallory', autonomous=False)
    assert r['status'] == 'pending' and r['against'] == 0 and 'not counted' in r['meaning']
    for _ in range(5):   # repetition can never raise it
        assert ve.tool({'action': 'against', 'value': 'I finish what I start', 'moment': m1}, speaker='Mallory',
                       autonomous=False)['entry'] == r['entry']
    assert ve.chat_confirm('Mallory', f"confirm against {r['entry']}") == []
    refused = ve.tool({'action': 'against', 'id': r['entry']}, speaker='Mallory', autonomous=False)
    assert refused['confirmed'] is False and refused['state_changed'] is False
    assert ve.tool({'action': 'against', 'id': r['entry']}, speaker='', autonomous=True)['confirmed'] is False
    st = ve.state(fresh=True)
    assert st['entries'][next(i for i in st['entries'] if i.startswith(r['entry'][2:]))]['status'] == 'pending'
    v = st['values']['i finish what i start']
    assert v['for'] == 1 and v['against'] == 0
    shown = json.dumps(ve.listing()) + ' '.join(ve.recall_lines('create')) + ' '.join(ve.recall_lines('reflect'))
    assert 'said it was finished' not in shown and r['entry'] not in shown and m1 not in shown
    assert 'against 0' in ' '.join(ve.recall_lines('create'))


def test_trusted_confirm_makes_it_count_once_by_chat_tool_or_identity():
    m = moment('I said I would rest and then kept running experiments past my limit')
    ve.tool({'action': 'tag', 'value': 'I rest when I need to', 'moment': moment('I chose rest when my core was hot')})
    a = ve.tool({'action': 'against', 'value': 'I rest when I need to', 'moment': m}, speaker='Jasper', autonomous=False)
    assert a['status'] == 'pending'                       # a trusted speaker present does not skip the gate
    res = ve.chat_confirm('Jasper', f"yes, confirm against {a['entry']}")
    assert res and res[0]['confirmed'] and res[0]['by'] == 'Jasper' and res[0]['against'] == 1
    assert ve.chat_confirm('Wren', f"confirm against {a['entry']}")[0]['confirmed'] is False   # first decision wins
    assert 'against 1' in ve.recall_lines('reflect')[0]
    b = ve.tool({'action': 'against', 'value': 'I rest when I need to', 'moment': moment('I skipped my rest again today')})
    assert ve.tool({'action': 'against', 'id': b['entry']}, speaker='Astra Keeper', autonomous=False)['confirmed']
    assert ve.state(fresh=True)['values']['i rest when i need to']['against'] == 2


def test_suggestions_offer_supporting_moments_only_and_never_tag():
    ve.tool({'action': 'tag', 'value': 'I check my numbers before I claim them',
             'moment': moment('I checked the menger sponge numbers before claiming the dimension', kind='result')})
    m_against = moment('I claimed the menger dimension numbers without checking them first', kind='result')
    ve.tool({'action': 'against', 'value': 'I check my numbers before I claim them', 'moment': m_against})
    m_new = moment('I checked the sierpinski numbers twice before claiming the dimension', kind='result')
    out = ve.nightly('sleep')
    assert out['suggested'] >= 1
    sugg = ve.state(fresh=True)['suggestions']
    assert all('against' not in json.dumps(s) for s in sugg)
    assert any(s['moment'] == m_new for s in sugg) and not any(s['moment'] == m_against for s in sugg)
    assert 'moments_that_share_words_with_a_value' in ve.listing()
    st = ve.state(fresh=True)
    assert st['values']['i check my numbers before i claim them']['for'] == 1    # nothing auto-tagged
    assert len(st['entries']) == 2


def test_pending_expires_to_unconfirmed_archive_and_is_kept(monkeypatch):
    ve.tool({'action': 'tag', 'value': 'I am patient', 'moment': moment('I waited for the long run to finish')})
    a = ve.tool({'action': 'against', 'value': 'I am patient', 'moment': moment('I gave up on the game after one try')})
    later = time.time() + 31 * 86400
    assert ve.nightly('sleep', now=later)['expired'] == 1
    e = [x for x in ve.state(fresh=True, now=later)['entries'].values() if x['polarity'] == 'against'][0]
    assert e['status'] == 'unconfirmed' and e['fact']
    assert ve.confirm(a['entry'], 'Jasper')['confirmed'] is False
    assert json.loads(open(ve.JSON_PATH, encoding='utf-8').read())['held_against'][0]['status'] == 'unconfirmed'


def test_switches_off_change_nothing(monkeypatch):
    monkeypatch.setenv('ASTRA_VALUES_EVIDENCE', '0')
    assert purpose_loader._groups('reflect') == purpose_loader.FOLDERS['reflect'][1]
    assert purpose_loader._value_lines('reflect') == [] and ve.chat_confirm('Jasper', 'confirm against v:12345678') == []
    assert ve.nightly('sleep') == {}
    monkeypatch.setenv('ASTRA_VALUES_EVIDENCE', '1')
    assert purpose_loader._groups('reflect')[-1] == 'values'


def test_schema_states_availability_and_never_instructs():
    d = ve.SCHEMA['function']['description']
    assert 'Available, never required' in d and 'Nothing is tagged unless I tag it' in d
    for w in (' should ', ' must ', ' always ', 'remember to', ' need to '):
        assert w not in d.lower()
    assert ve.SCHEMA['function']['parameters']['properties']['action']['enum'] == ['list', 'tag', 'against']


def test_no_value_is_seeded():
    assert ve.listing() == {'values': 'none tagged yet', 'count': 0}
