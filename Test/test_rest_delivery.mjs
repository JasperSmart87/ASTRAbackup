import assert from 'node:assert/strict';
import {NervousSystem} from '../static/js/astra_nervous_system.mjs';
import {ActionQueue} from '../static/js/astra_vessel_queue.mjs';

const ns = new NervousSystem();
ns.setResting({reason:'chosen_rest',until:Date.now()/1000+60});
assert.equal(ns.resting.reason,'chosen_rest');
ns.setResting({reason:'chosen_rest',until:Date.now()/1000-1});
assert.equal(ns.resting,null);
ns.setResting({reason:'chosen_rest'});
assert.equal(ns.resting,null);
ns.setResting({reason:'exhaustion'});
assert.equal(ns.resting.reason,'exhaustion');
ns.setResting(null);
assert.equal(ns.resting,null);

const queue = new ActionQueue();
queue.enqueue([{op:'pose',id:'wave'},{op:'say',text:'I will rest now.'},{op:'step',x:1}]);
queue.update(.01,{setPose(){}});
const removed=queue.cancelWhere(op=>!['say','wait'].includes(op.op));
assert.deepEqual(removed.map(op=>op.op),['pose','step']);
assert.equal(queue.current,null);
assert.deepEqual(queue.q.map(op=>op.op),['say']);
queue.update(.01,{say(){},setPose(){}});
const speech=queue.current;
assert.equal(speech.op,'say');
assert.deepEqual(queue.cancelWhere(op=>!['say','wait'].includes(op.op)),[]);
assert.equal(queue.current,speech);
console.log('Timed rest expiry and motor cancellation preserve speech.');
