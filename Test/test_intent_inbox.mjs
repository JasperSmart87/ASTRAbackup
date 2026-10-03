import assert from 'node:assert/strict';
import {IntentInbox} from '../static/js/astra_intent_inbox.mjs';

const stored = new Map();
const storage = {getItem: k => stored.get(k), setItem: (k,v) => stored.set(k,v)};
const op = (n, at = 101) => ({id: `viserver-${n}`, issued_at: at, op: 'pose', pose: 'wave'});
const inbox = new IntentInbox({storage, openedAt: 100});
assert.deepEqual(inbox.accept([op(1,99)], {snapshot:true}), []);
assert.deepEqual(inbox.accept([op(2)]), [op(2)]);
assert.deepEqual(inbox.accept([op(2)], {snapshot:true}), []);
assert.deepEqual(inbox.accept([op(2)]), []);
assert.deepEqual(inbox.accept([op(3)], {snapshot:true}), [op(3)]);
assert.deepEqual(inbox.accept([op(3)]), []);

const reload = new IntentInbox({storage, openedAt: 102});
assert.deepEqual(reload.accept([op(2),op(3)], {snapshot:true}), []);
assert.deepEqual(reload.accept([op(4,101)], {snapshot:true}), []);
assert.deepEqual(reload.accept([op(5,103)], {snapshot:true}), [op(5,103)]);
const newServer = {...op(1,104), id:'vinew-server-1'};
assert.deepEqual(reload.accept([newServer]), [newServer]);

// Legacy initial state is history; later commands and direct UI poses work.
const old = new IntentInbox({openedAt:100});
assert.deepEqual(old.accept([{id:'vilegacy-1',op:'pose'}], {snapshot:true}), []);
assert.equal(old.accept([{id:'vilegacy-2',op:'pose'}], {snapshot:true}).length, 1);
const direct = {op:'pose',id:'wave'};
assert.deepEqual(old.accept([direct,direct]), [direct,direct]);
assert.deepEqual(old.accept([direct], {snapshot:true}), []);
assert.deepEqual(old.accept(null), []);

const blocked = {getItem(){throw Error('disabled');}, setItem(){throw Error('disabled');}};
const noStorage = new IntentInbox({storage:blocked,openedAt:100});
assert.deepEqual(noStorage.accept([op(1,99),op(2)]), [op(2)]);
assert.deepEqual(noStorage.accept([op(2)], {snapshot:true}), []);
for(let n=3;n<200;n++) noStorage.accept([op(n)]);
assert.equal(noStorage.seen.size,128);
console.log('Intent admission, reload, transport deduplication, and restart checks passed.');
const firstBody=new IntentInbox({publisherId:'first',openedAt:100});
const secondBody=new IntentInbox({publisherId:'second',openedAt:100});
const addressed={...op(201),recipient_publisher:'first'};
assert.deepEqual(secondBody.accept([addressed]),[]);
assert.deepEqual(firstBody.accept([addressed]),[addressed]);
assert.deepEqual(firstBody.accept([op(202)]),[],'untargeted backend commands cannot enter an identified vessel');
assert.deepEqual(firstBody.accept([{...op(203),recipient_publisher:null}]),[]);
console.log('Publisher-bound command admission passed.');
