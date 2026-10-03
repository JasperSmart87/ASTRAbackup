import assert from 'node:assert/strict';
import {ActionQueue} from '../static/js/astra_vessel_queue.mjs';

for (const op of ['attend','approach','take']) {
  const calls=[];
  const queue=new ActionQueue();
  const api={[op]:(target)=>{calls.push(target);return false;}};
  queue.enqueue([{op,target:'ball',hold:15},{op,target:'palette',hold:15}]);
  queue.update(1/60,api);
  assert.equal(queue.current,null);
  queue.update(1/60,api);
  assert.deepEqual(calls,['ball','palette']);
  assert.equal(queue.length,0);
}
for (const accepted of [true,undefined]) {
  const queue=new ActionQueue();
  queue.enqueue({op:'attend',target:'ball',hold:3});
  queue.update(.1,{attend:()=>accepted});
  assert.equal(queue.current.op,'attend');
}
console.log('Rejected commands release immediately; accepted commands retain their hold.');
