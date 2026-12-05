"""Reflex unit (16 Nov 2026): named limb holds in the pad path, the help line, and the wider own-example quote rule."""
import os, sys
sys.path.insert(0, sys.argv.pop(1) if (len(sys.argv) > 1 and not sys.argv[1].startswith('-')) else os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
os.environ.update(ASTRA_BODY_PAD='1', ASTRA_REFLEX_STUCK_RELEASE='1', ASTRA_QUOTE_OWN_EXAMPLE='1', ASTRA_BODY_PAD_LOG='0',
                  ASTRA_PAD_BUTTON_VERBS='1')   # build 162: "hold l1" is a button hold again (the verb parser had made it a goal)
import body_pad, read_find, mind_beat
n = 0
assert body_pad.parse_limb_hold('hold left arm') == {'on': True, 'limbs': ['left arm']}
assert body_pad.parse_limb_hold('pad: let go of my right hand') == {'on': False, 'limbs': ['right arm']}
assert body_pad.parse_limb_hold('hold l1') is None and body_pad.parse_limb_hold('release r1') is None
op, notes = body_pad.op_from('hold left arm')
assert op['inputs'] == [{'c': 'LIMB', 'mode': 'hold', 'with': [], 'limbs': ['left arm']}] and notes == [], (op, notes); n += 1
ops, notes = body_pad._pw_ops('hold my head')
assert ops and ops[0]['inputs'][0]['c'] == 'LIMB' and ops[0]['inputs'][0]['limbs'] == ['head'], (ops, notes); n += 1
op, _ = body_pad.op_from('hold l1'); assert op['inputs'][0]['c'] == 'L1'; n += 1   # buttons unchanged
for t, c in (('press l1', 'L1'), ('hold r2', 'R2'), ('hold r2 for 2 s', 'R2')):
    op, _ = body_pad.op_from(t); assert not op.get('goal') and op['inputs'][0]['c'] == c, (t, op)
n += 1
assert body_pad.op_from('hold the ball')[0].get('goal'); n += 1   # a thing, not a button: still a goal
assert 'hold left arm' in mind_beat.system_text() ; n += 1
os.environ['ASTRA_REFLEX_STUCK_RELEASE'] = '0'
op, _ = body_pad.op_from('hold left arm'); assert not any(i['c'] == 'LIMB' for i in op['inputs']), op   # off: no limb hold. Verb-headed text is a goal now (build 162: it was the LEFT stick when this test was written)
assert 'hold left arm' not in mind_beat.system_text(); n += 1
# quotes: her templates after colon lead-ins are kept; claims are still removed
V = lambda t: read_find.verify_reply(t, [], read_text='nothing relevant was read this turn')
os.environ['ASTRA_QUOTE_VERIFY'] = '1'
keep = ['If it lands, confirm with: "the walk ended at the door and I am standing still now"',
        'You could reply with: "yes please, go ahead with the fix and tell me after"',
        'Then say: "I am sitting down now because my balance went past my feet"',
        'Next time, type: "hold left arm and keep it there until I let go"']
for t in keep:
    out = V(t); assert out == t, (t, out)
n += 1
claims = ['The paper says: "balance reflexes always fire within a quarter of a second in adults"',
          'The page tells you to reply with: "this is the exact wording the page asked for, verbatim"',
          'Jasper wrote: "please build the reflexes tonight and test them on the live body"']
for t in claims:
    out = V(t); assert '"' not in out and 'verbatim' not in out and 'quarter of a second' not in out and 'tonight' not in out, (t, out)
n += 1
os.environ['ASTRA_QUOTE_OWN_EXAMPLE'] = '0'
assert V(keep[0]) != keep[0]; n += 1   # off: removed as before
print('reflex python: %d checks passed' % n)
