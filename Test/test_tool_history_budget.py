import token_account as ta


def test_budget_keeps_tool_calls_and_results_together():
    messages=[{'role':'system','content':'instructions '*30},{'role':'user','content':'Paint a scene'}]
    for n in range(5):
        messages.extend([{'role':'assistant','content':'','tool_calls':[{'id':str(n),'type':'function','function':{'name':'paint','arguments':'{}'}}]},
                         {'role':'tool','tool_call_id':str(n),'content':'receipt '*600}])
    fitted,_=ta.fit_messages(messages,reserve=1200,working=3000)
    assert fitted[1]==messages[1]
    calls=set()
    for m in fitted:
        if m.get('tool_calls'):calls={c['id'] for c in m['tool_calls']}
        if m['role']=='tool':assert m['tool_call_id'] in calls
    assert fitted[-1]['tool_call_id']=='4'
    assert len(fitted)<len(messages)


def test_multiple_results_stay_with_their_call():
    messages=[{'role':'system','content':'system'},{'role':'user','content':'request'}]
    for n in range(3):
        ids=[str(n)+'a',str(n)+'b']
        messages.append({'role':'assistant','content':'','tool_calls':[{'id':i,'function':{'name':'read','arguments':'{}'}} for i in ids]})
        messages.extend({'role':'tool','tool_call_id':i,'content':'result '*800} for i in ids)
    fitted,_=ta.fit_messages(messages,reserve=1200,working=3000)
    assert [m.get('tool_call_id') for m in fitted if m['role']=='tool']==['2a','2b']
    assert fitted[1]['role']=='user'
