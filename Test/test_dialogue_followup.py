import json
import pytest
import memory_agent
import recent_dialogue
import turn_journal

@pytest.fixture
def journal(tmp_path,monkeypatch):
    monkeypatch.setattr(turn_journal,'PATH',tmp_path/'turns.sqlite3')
    import continuity_ledger
    monkeypatch.setattr(continuity_ledger,'bridge_ref',lambda *a,**k:None)


def test_puzzle_after_long_introduction_remains_visible_for_typo_and_correction(journal):
    puzzle='Introduction. '*40+'A sees red and blue. B sees two red hats. C sees red and blue. There are two red hats and one blue. B wears blue.'
    turn_journal.record('Jasper','test logic and memory',puzzle,[])
    assert recent_dialogue.view()['exchanges'][-1]['astra_replied']==puzzle
    turn_journal.record('Jasper','who wore the blur hat?','Could you clarify?',[])
    view=recent_dialogue.view()
    assert view['exchanges'][-2]['astra_replied']==puzzle
    assert not view['exchanges'][-2]['truncated']['astra_replied']


def test_long_exchange_has_retrievable_identity_and_complete_paged_text(journal):
    reply='Beginning '+('long passage '*500)+' final clue'
    identity=turn_journal.record('Zed','question',reply,[])
    entry=recent_dialogue.view()['exchanges'][0]
    assert entry['truncated']['astra_replied']
    assert entry['turn_id']==identity
    chunks=[];start=0
    while start is not None:
        result=memory_agent.execute({'action':'read_exchange','identity':identity,'start':start},'')
        chunks.append(result['text']);start=result['next_start']
    restored=json.loads(''.join(chunks))
    assert restored['response']==reply and restored['speaker']=='Zed'


def test_current_turn_cannot_be_read_as_past(journal):
    identity=turn_journal.record('Zed','now','In progress.',[],completed=False)
    with pytest.raises(ValueError,match='in progress'):
        turn_journal.read_exchange(identity)
