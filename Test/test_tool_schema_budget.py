from types import SimpleNamespace
from unittest.mock import Mock
import json
import llm
import token_account as ta
import local_architect


def test_schema_and_full_answer_are_reserved_before_fitting(monkeypatch):
    client=object.__new__(llm.LLMClient)
    client.cfg=SimpleNamespace(system_prompt='system',llm=SimpleNamespace(max_tokens=600))
    tools=[{'type':'function','function':{'name':'example','description':'details '*400,'parameters':{}}}]
    original=ta.fit_messages
    seen={}
    def fit(messages,reserve,**kwargs):
        seen['reserve']=reserve
        return original(messages,reserve,**kwargs)
    monkeypatch.setattr(ta,'fit_messages',fit)
    monkeypatch.setattr(llm,'local_only',lambda:True)
    generation=Mock(return_value=('done',[]))
    monkeypatch.setattr(local_architect,'generate_tools',generation)
    result=client.query_tools('hello',system='facts '*3500,tools=tools,max_tokens=1200)
    assert result==('done',[])
    cost=ta.estimate(json.dumps(tools))
    assert seen['reserve']==cost+320+1200
    messages=generation.call_args.args[0]
    assert ta.estimate_messages(messages)+cost+1200+256 <= ta.WORKING
