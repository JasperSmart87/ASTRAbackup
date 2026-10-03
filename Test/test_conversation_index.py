import pytest
import memory_catalog
import turn_journal

@pytest.fixture
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(memory_catalog,'PATH',tmp_path/'catalog.sqlite3')
    monkeypatch.setattr(turn_journal,'PATH',tmp_path/'turns.sqlite3')
    import continuity_ledger
    monkeypatch.setattr(continuity_ledger,'bridge_ref',lambda *a,**k:None)


def test_no_tool_conversation_is_retrievable_and_retry_is_idempotent(isolated):
    identity=turn_journal.record('Zed','orchid question','orchid answer',[])
    assert turn_journal.index_conversations()=={'indexed':1,'pending':0}
    assert turn_journal.index_conversations()=={'indexed':0,'pending':0}
    rows=memory_catalog.search('orchid',source='turn_conversations')
    assert len(rows)==1
    assert rows[0]['payload']['speaker']=='Zed'
    assert rows[0]['payload']['response']=='orchid answer'
    assert rows[0]['payload']['id']==identity


def test_failure_retries_and_completed_update_supersedes_old_version(isolated, monkeypatch):
    identity=turn_journal.record('Zed','orchid','first reply',[])
    capture=memory_catalog.capture
    def fail(*a,**k):raise OSError('disk unavailable')
    monkeypatch.setattr(memory_catalog,'capture',fail)
    with pytest.raises(OSError):turn_journal.index_conversations()
    monkeypatch.setattr(memory_catalog,'capture',capture)
    assert turn_journal.index_conversations()['indexed']==1
    turn_journal.checkpoint(identity,[],response='corrected reply',completed=True,speech_completion='interrupted')
    assert turn_journal.index_conversations()['indexed']==1
    rows=memory_catalog.search('',source='turn_conversations')
    assert len(rows)==1 and rows[0]['payload']['response']=='corrected reply'
    assert rows[0]['payload']['speech_completion']=='interrupted'
    assert len(memory_catalog.search('',source='turn_conversations',history=True))==2


def test_pending_incomplete_turns_cannot_starve_completed_exchanges(isolated):
    for _ in range(12):turn_journal.record('Zed','pending','In progress.',[],completed=False)
    for _ in range(3):turn_journal.record('Jasper','finished','reply',[])
    assert turn_journal.index_conversations(limit=2)=={'indexed':2,'pending':1}
    assert turn_journal.index_conversations(limit=2)=={'indexed':1,'pending':0}
