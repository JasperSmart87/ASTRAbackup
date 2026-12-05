"""ASTRA_SOLO_LEAKED_CALL (2 Dec 2026): a tool call written as text at the end of a solo reply. Run: python Test\test_leaked_call.py"""
import os, sys, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import solo_tool_fixes as f
ok = 0
def check(c, msg):
    global ok
    assert c, msg
    ok += 1
A = {'rest', 'sleep', 'finish_task', 'move_body'}
# the live reply (turn 6687325b, 12:34:21-12:34:40 GMT 2 Dec 2026)
live = 'I will pause this turn for now and rest briefly.[/THINK]rest[ARGS]{"minutes": 30}'
r = f.leaked_call(live, A)
check(r is not None, 'live reply parsed')
prose, call = r
check(prose == 'I will pause this turn for now and rest briefly.', repr(prose))
check(call['type'] == 'function' and call['function']['name'] == 'rest', call)
check(json.loads(call['function']['arguments']) == {'minutes': 30}, call)
# other accepted shapes
check(f.leaked_call('[TOOL_CALLS]rest[ARGS]{"minutes": 5}', A)[1]['function']['name'] == 'rest', 'TOOL_CALLS form')
check(f.leaked_call('rest[ARGS]{"minutes": 5}</s>', A) is not None, 'end marker after object')
check(f.leaked_call('ok\nfinish_task[ARGS]{}', A)[1]['function']['arguments'] == '{}', 'empty object')
check(f.leaked_call('x {"a": "}"} rest[ARGS]{"note": "a } b", "minutes": 2}', A)[1]['function']['arguments'].count('a } b') == 1, 'braces inside strings')
# refused: nothing guessed
check(f.leaked_call('rest[ARGS]{"minutes": 30} and then I will wait', A) is None, 'words after the object')
check(f.leaked_call('rest[ARGS]{"minutes": ', A) is None, 'cut off JSON')
check(f.leaked_call('rest[ARGS][1,2]', A) is None, 'not an object')
check(f.leaked_call('delete_everything[ARGS]{"x":1}', A) is None, 'name not offered this turn')
check(f.leaked_call('I would like to rest.', A) is None, 'no ARGS marker')
check(f.leaked_call('', A) is None and f.leaked_call(None, A) is None, 'empty and None')
check(f.leaked_call(live, set()) is None, 'nothing offered')
# the name must be what is offered, even when a longer word ends in it
check(f.leaked_call('forest[ARGS]{"minutes": 30}', A) is None, 'forest is not rest')
# the switch
os.environ.pop('ASTRA_SOLO_LEAKED_CALL', None); check(f.leaked_on() is True, 'default on')
os.environ['ASTRA_SOLO_LEAKED_CALL'] = '0'; check(f.leaked_on() is False, '0 is off')
os.environ['ASTRA_SOLO_LEAKED_CALL'] = '1'; check(f.leaked_on() is True, '1 is on')
# the wiring in memory_agent
src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'memory_agent.py'), encoding='utf-8').read()
i = src.index("leaked_on()")
check("if not calls and autonomous and daily" in src[i-80:i+40], 'only solo (autonomous) turns')
check(src.index("solo_tool_fixes').leaked_call(") < src.index("        if not calls:\n            if daily and daily.get('on_model_statement')"), 'before the no-call branch')
print('PASS', ok, 'checks')
