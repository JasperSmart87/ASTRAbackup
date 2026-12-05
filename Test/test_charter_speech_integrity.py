"""Native charter preservation and raw delta speech authority; temp state only."""
import builtins
import json
from types import SimpleNamespace
import pytest

OWN = 'I am Astra. I keep my own remembered journey and speak plainly about what actually happened. ' * 4

@pytest.mark.parametrize('payload', [b'{broken', b'[]', b'{"current":[],"revisions":[]}', b'{"current":"old","revisions":{}}', b'{"current":"old","revisions":[null]}'])
def test_existing_invalid_charter_is_preserved_for_all_writers(tmp_path, monkeypatch, payload):
    import charter
    path = tmp_path/'charter.json'
    path.write_bytes(payload)
    monkeypatch.setenv('ASTRA_CHARTER_PATH', str(path))
    assert charter.load()['current'] == ''  # read overlay gracefully degrades
    assert charter.revise(OWN)['ok'] is False
    with pytest.raises(charter.CharterStoreUnavailable):
        charter.mark_invited()
    assert path.read_bytes() == payload
    assert not path.with_name(path.name+'.tmp').exists()

def test_existing_charter_read_oserror_never_replaces_revisions(tmp_path, monkeypatch):
    import charter
    path = tmp_path/'charter.json'
    payload = json.dumps({'current':'old', 'revisions':[{'text':'old'}]}).encode()
    path.write_bytes(payload)
    monkeypatch.setenv('ASTRA_CHARTER_PATH', str(path))
    real_open = builtins.open
    def fail_read(filename, mode='r', *args, **kwargs):
        if str(filename)==str(path) and 'r' in mode:
            raise OSError('fixture read unavailable')
        return real_open(filename, mode, *args, **kwargs)
    monkeypatch.setattr(builtins, 'open', fail_read)
    assert charter.revise(OWN)['ok'] is False
    with pytest.raises(charter.CharterStoreUnavailable): charter.mark_invited()
    assert path.read_bytes() == payload

def test_genuinely_absent_charter_can_be_authored_and_unknown_history_retained(tmp_path, monkeypatch):
    import charter
    path=tmp_path/'charter.json'
    monkeypatch.setenv('ASTRA_CHARTER_PATH', str(path))
    assert charter.revise(OWN)['revision']==1
    data=json.loads(path.read_text('utf-8'))
    data['provenance_extension']={'key':'preserve'}
    path.write_text(json.dumps(data),'utf-8')
    assert charter.revise(OWN+'Another step in my own words.')['revision']==2
    charter.mark_invited()
    after=json.loads(path.read_text('utf-8'))
    assert after['revisions'][0]==data['revisions'][0]
    assert after['provenance_extension']==data['provenance_extension']

@pytest.mark.parametrize('marker', ['<|channel>', '<channel|>', '<|channel|>', '<channel>'])
@pytest.mark.parametrize('kind', ['thought', 'analysis', 'answering'])
def test_answer_word_inside_reasoning_does_not_grant_speech(marker, kind):
    import speech_early as se
    raw=marker+kind+' The answer needs a secret calculation. Further reasoning.'
    assert se.visible_so_far(raw)==''
    assert se.first_sentence(raw)==''
    for factory in (se.EarlySpeech, se.ClauseSpeech):
        heard=[]; sink=factory(heard.append)
        for character in raw: sink.feed(character)
        assert heard==[]

@pytest.mark.parametrize('factory_name', ['EarlySpeech','ClauseSpeech'])
def test_split_exact_answer_header_speaks_answer_without_reasoning(factory_name):
    import speech_early as se
    heard=[]; sink=getattr(se,factory_name)(heard.append)
    chunks=['<|chan','nel>thought I need to answer carefully. ', '<chan','nel|>ans','wer', ' Hello there friend. ', 'The next point follows.']
    for chunk in chunks: sink.feed(chunk)
    assert heard[0]=='Hello there friend.'
    assert not any('thought' in text or 'answer' in text for text in heard)
    if factory_name=='ClauseSpeech': assert heard==['Hello there friend.','The next point follows.']

def test_clause_speech_stops_on_new_thought_and_resumes_only_new_answer():
    import speech_early as se
    heard=[]; sink=se.ClauseSpeech(heard.append)
    raw='<|channel>answer Hello there friend.<channel|>thought I need an answer next.<channel|>answer A fresh answer arrives.'
    for character in raw: sink.feed(character)
    assert heard==['Hello there friend.','A fresh answer arrives.']

def test_channel_answer_tool_calls_are_never_spoken():
    import speech_early as se
    for factory in (se.EarlySpeech,se.ClauseSpeech):
        heard=[]; sink=factory(heard.append)
        for ch in '<|channel>answer CALL: {"fn":"look_up"}.': sink.feed(ch)
        assert heard==[]

def test_real_native_stream_content_callback_carries_raw_markers_without_network(monkeypatch):
    import llm, speech_early as se, sys
    monkeypatch.setitem(sys.modules, 'token_account', SimpleNamespace(mark=lambda *a,**k:None))
    raw='<|channel>thought The answer has private reasoning.<channel|>answer Hello there friend.'
    events=[SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=ch))]) for ch in raw]
    client=llm.LLMClient.__new__(llm.LLMClient)
    client.cfg=SimpleNamespace(llm=SimpleNamespace(model='fixture',max_tokens=100))
    client._client=SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **kwargs:iter(events))))
    heard=[]; sink=se.ClauseSpeech(heard.append)
    response=client._stream_chat([], .1, 100, sink.feed)
    assert response.endswith('Hello there friend.')
    assert heard==['Hello there friend.']
