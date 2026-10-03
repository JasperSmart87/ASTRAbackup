import json
from types import SimpleNamespace
from web_answer import answer
from memory_agent import wants_camera, requested_tool_names


def test_invented_quote_does_not_become_web_evidence():
    llm=SimpleNamespace(query=lambda *a,**k:json.dumps({'excerpts':[
        {'source':0,'quote':'Coco learns magic.'},
        {'source':0,'quote':'Zell inherits a hat shop.'}]}))
    result=answer(llm,'plot',[{'final_url':'https://example.org','text':'Coco learns magic.'}])
    assert 'Coco learns magic.' in result and 'https://example.org' in result
    assert 'Zell' not in result


def test_camera_request_exposes_actual_observation_tool():
    assert wants_camera('look at my face silly lol')
    assert 'observe_room' in requested_tool_names('look at my face silly lol')
    assert not wants_camera('I enjoyed that anime')
