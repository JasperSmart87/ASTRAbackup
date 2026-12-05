import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {runInNewContext} from 'node:vm';
import test from 'node:test';
import * as THREE from '../static/js/vendor/three.module.min.js';

const source = await readFile(new URL('../static/js/astra_room.mjs', import.meta.url), 'utf8');
const start = source.indexOf('function makeMirror(w, h) {');
const end = source.indexOf('\nfunction buildWardrobe(', start);
assert.ok(start >= 0 && end > start);
const makeMirror = runInNewContext(source.slice(start,end) + '\nmakeMirror;', {THREE});

function fixture(failure = null) {
  const mirror = makeMirror(1,2);
  mirror.updateMatrixWorld(true);
  const camera = new THREE.PerspectiveCamera();
  camera.position.z = 2;
  camera.updateMatrixWorld(true);
  const prior = {name:'main target'};
  const renderer = {
    target:prior, xr:{enabled:true}, shadowMap:{autoUpdate:true}, autoClear:false,
    state:{buffers:{depth:{setMask(){}}}},
    getRenderTarget(){return this.target;}, setRenderTarget(target){this.target=target;},
    clear(){if(failure==='clear') throw new Error('clear failed');},
    render(){if(failure==='render') throw new Error('render failed');},
  };
  return {mirror,camera,renderer,prior};
}

for (const failure of ['clear','render']) {
  test('mirror '+failure+' failure restores the main renderer and mirror visibility', () => {
    const f = fixture(failure);
    assert.throws(() => f.mirror.userData.render(f.renderer, {}, f.camera));
    assert.ok(f.renderer.target === f.prior);
    assert.equal(f.renderer.xr.enabled,true);
    assert.equal(f.renderer.shadowMap.autoUpdate,true);
    assert.equal(f.mirror.visible,true);
  });
}

test('a successful reflection preserves the renderer settings', () => {
  const f = fixture();
  f.mirror.userData.render(f.renderer, {}, f.camera);
  assert.ok(f.renderer.target === f.prior);
  assert.equal(f.renderer.xr.enabled,true);
  assert.equal(f.renderer.shadowMap.autoUpdate,true);
});

test('reflection restores an already hidden mirror instead of making it visible', () => {
  const f = fixture();
  f.mirror.visible = false;
  f.mirror.userData.render(f.renderer, {}, f.camera);
  assert.equal(f.mirror.visible,false);
});
