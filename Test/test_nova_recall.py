import memory_catalog as memory
import memory_agent
import pytest


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(memory, 'PATH', tmp_path/'catalog.sqlite3')


def test_natural_question_retrieves_missing_word_record_with_honest_coverage():
    identity=memory.capture('diary', 'one', {'text':'Jasper and I studied Saturn rings','at':100})
    question='What did Jasper tell me about Saturn yesterday?'
    assert memory.search(question)==[]  # retained strict search semantics
    rows=memory.recall(question)
    assert rows[0]['id']==identity
    assert rows[0]['retrieval']['match']=='partial_terms'
    assert rows[0]['retrieval']['missing_terms']==['yesterday']
    assert rows[0]['occurred_at']==100  # matching is not evidence for "yesterday"


def test_full_subject_hits_outrank_a_popular_single_word():
    wanted=memory.capture('notes','one',{'text':'Saturn rings mission','at':1})
    for n in range(20):memory.capture('notes',str(n+2),{'text':'Saturn Saturn Saturn','at':n+2})
    rows=memory.recall('Saturn rings mission')
    assert [r['id'] for r in rows]==[wanted]
    assert rows[0]['retrieval']['coverage']==1


def test_fallback_obeys_supersession_source_time_and_tags():
    old=memory.capture('facts','same',{'text':'Jasper orchid yellow','at':100})
    current=memory.capture('facts','same',{'text':'Jasper orchid purple','at':200})
    other=memory.capture('other','one',{'text':'Jasper orchid','at':300})
    memory.tag_memory(current,'botany')
    assert [r['id'] for r in memory.recall('Jasper orchid yesterday',source='facts',tag='botany',since=150,until=250)]==[current]
    assert old not in [r['id'] for r in memory.recall('Jasper orchid')]
    assert old in [r['id'] for r in memory.recall('Jasper orchid',history=True)]
    assert memory.recall('Jasper orchid yesterday',since=301)==[]


def test_alias_forms_and_pagination_have_unique_stable_ids():
    expected={memory.capture('notes',str(n),{'text':f'Jasper painted orchid {n}'}) for n in range(9)}
    ids=[]
    for offset in (0,4,8):ids.extend(r['id'] for r in memory.recall('Jasper painting orchid yesterday',limit=4,offset=offset))
    assert len(ids)==len(set(ids))==9 and set(ids)==expected


def test_actual_memory_agent_search_consumes_improved_retrieval():
    identity=memory.capture('notes','one',{'text':'Jasper Saturn rings'})
    result=memory_agent.execute({'action':'search','text':'Jasper Saturn yesterday'},'')
    assert result['memories'][0]['id']==identity
    assert result['memories'][0]['retrieval']['match']=='partial_terms'
    assert result['memories'][0]['retrieval']['missing_terms']==['yesterday']


def test_query_never_executes_fts_or_sql_syntax():
    memory.capture('notes','one',{'text':'Saturn'})
    assert memory.recall('" OR NOT ; DROP TABLE memories --')==[]
    assert memory.stats()['versions']==1
    with pytest.raises(ValueError):memory.recall('Saturn',since='nan')
