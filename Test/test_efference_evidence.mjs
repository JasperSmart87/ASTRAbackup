import assert from 'node:assert/strict';
import test from 'node:test';
import {Worker} from 'node:worker_threads';
import {Efference} from '../static/js/astra_efference.mjs';

test('an unavailable joint is excluded from learning rather than trained as still', () => {
  const e = new Efference(); e.W.pose.leftElbow = .8;
  e.issue('pose',1); e.step(1/60,{vel:{rightElbow:2}},{});
  assert.equal(e.W.pose.leftElbow,.8);
  assert.equal(e.evidence.leftElbow,0);
  assert.equal(e.residual.leftElbow,0);
  assert.notEqual(e.W.pose.rightElbow,0,'a real measured channel still learns');
});

test('a measured zero is meaningful evidence and still corrects a prediction', () => {
  const e = new Efference(); e.W.pose.leftElbow = .8;
  e.issue('pose',1); e.step(1/60,{vel:{leftElbow:0}},{});
  assert.ok(e.W.pose.leftElbow < .8);
  assert.ok(e.evidence.leftElbow > 0);
});

test('no measurements cannot produce new comparison conclusions', () => {
  const e = new Efference({ownership:.7}); e._movingFor=1;
  const before=e.snapshot(); e.issue('pose',1); e.step(1/60,{},{});
  assert.equal(e.agency,before.agency);
  assert.equal(e.ownership,before.ownership);
  assert.deepEqual(e.drain(),[]);
});

test('invalid frame duration cannot poison clock, weights or pending commands', () => {
  const e=new Efference(); const before=e.serialize();
  e.issue('pose',1); e.step(NaN,{vel:{leftElbow:2}},{});
  assert.equal(e.t,0); assert.deepEqual(e.serialize(),before); assert.equal(e.cmd.pose,0);
});

test('native expression gains retain their authored range while body commands stay bounded', () => {
  const e=new Efference();
  assert.equal(e.issue('expMouth',2.8),2.8);
  assert.equal(e.issue('expBrow',-8),-3);
  assert.equal(e.issue('pose',8),1);
  assert.equal(e.issue('toString',1),0);
});

test('a missing face sample resets the derivative baseline rather than bridging the gap', () => {
  const e=new Efference();
  e._observe({}, {face:{smile:0}},.02);
  assert.equal(e._observe({}, {},.02).faceMouth,null);
  assert.equal(e._observe({}, {face:{smile:1}},.02).faceMouth,null);
});

test('invalid restored ownership is unavailable and cannot break serialization', () => {
  for(const ownership of [NaN,Infinity,'0.8',true]) {
    const e=new Efference({ownership});
    assert.equal(e.ownership,0); assert.equal(e.serialize().ownership,0);
  }
});

function isolated(code) {
  const url=new URL('../static/js/astra_efference.mjs',import.meta.url).href;
  return new Promise((resolve,reject)=>{
    const worker=new Worker('import('+JSON.stringify(url)+').then(({Efference})=>{'+code+'})', {eval:true});
    const timer=setTimeout(()=>{worker.terminate();reject(new Error('actual comparator failed to finish within two seconds'));},2000);
    worker.on('message',value=>{clearTimeout(timer);worker.terminate();resolve(value);});
    worker.on('error',error=>{clearTimeout(timer);worker.terminate();reject(error);});
  });
}

test('nonfinite and enormous headings cannot freeze the actual comparator', async()=>{
  const result=await isolated('const {parentPort}=require("node:worker_threads"); const e=new Efference(); e.step(.02,{}, {yaw:0}); e.step(.02,{}, {yaw:Infinity}); e.step(.02,{}, {yaw:1e308}); e.step(.02,{}, {yaw:-1e308}); parentPort.postMessage(Number.isFinite(e.t));');
  assert.equal(result,true);
});

test('restoring unknown model keys cannot overwrite JavaScript object prototypes', async()=>{
  const result=await isolated('const {parentPort}=require("node:worker_threads"); const original=Object.prototype.toString; const e=new Efference(); e.restore(JSON.parse("{\\\"w\\\":{\\\"__proto__\\\":{\\\"toString\\\":3}}}")); parentPort.postMessage(Object.prototype.toString===original);');
  assert.equal(result,true);
});
