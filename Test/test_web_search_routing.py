from types import SimpleNamespace
import pytest
import daily_tools
import memory_agent as agent


def test_search_request_loads_web_tools_but_memory_request_does_not():
    text = 'run a search on the anime so you can see the plot'
    assert {'web_search', 'read_url'} <= agent.requested_tool_names(text)
    assert not agent.wants_web_search('search our conversations for the anime')


def test_web_search_preserves_source_urls_and_failure():
    art = SimpleNamespace(_ddgs_text=lambda q,n:[{'title':'Original', 'href':'https://example.org/story', 'body':'Source snippet'}])
    result = daily_tools.execute('web_search', {'query':'story'}, brain=SimpleNamespace(artificer=art))
    assert result['results'][0]['url'] == 'https://example.org/story'
    assert result['source_kind'] == 'web_search' and not result['verified']
    def failed(*args):
        raise TimeoutError('provider timed out')
    art._ddgs_text = failed
    with pytest.raises(TimeoutError):
        daily_tools.execute('web_search', {'query':'story'}, brain=SimpleNamespace(artificer=art))


def test_memory_or_snippets_cannot_be_presented_as_read_web_sources():
    for name in ('search','read_memory','web_search'):
        receipts=[{'arguments':{'action':name},'success':True,'result':{'text':'Invented plot'}}]
        answer=agent.reply(None,'search the anime plot',{},[],receipts)
        assert 'could not read a web source' in answer
    assert not agent.web_pages([{'arguments':{'action':'read_url'},'success':False,'result':{'text':'failed'}}])
    assert agent.web_pages([{'arguments':{'action':'read_url'},'success':True,'result':{'text':'page'}}])
