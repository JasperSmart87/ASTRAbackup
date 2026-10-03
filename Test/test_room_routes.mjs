import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';

const source=readFileSync(new URL('../static/js/astra_room.mjs',import.meta.url),'utf8');
const start=source.indexOf('function makeGround(ROOM) {');
const end=source.indexOf('/* ---------- entry ---------- */',start);
const makeGround=new Function(`${source.slice(start,end)}; return makeGround;`)();
const ground=makeGround(6);
const bed={x:-6/2+.09+2.05/2+.05,z:1.2-1.35};
ground.obstacles.push({x:bed.x-.775,z:.1,r:.42},{x:bed.x-.775,z:2.3,r:.42});
for(const from of [{x:-2,z:2.5},{x:1,z:2.5},{x:3,z:-6},{x:-2.5,z:-2.5},{x:1.5,z:2.5},{x:-5,z:-8}]) {
  const points=[from,...ground.route(from,bed),bed];
  for(let i=1;i<points.length;i++) {
    const a=points[i-1],b=points[i];
    for(let j=0;j<=100;j++) {
      const x=a.x+(b.x-a.x)*j/100,z=a.z+(b.z-a.z)*j/100;
      assert.ok(ground.region(x,z),`Route crosses blocked floor at ${x},${z}`);
      assert.ok(ground.obstacles.every(o=>Math.hypot(x-o.x,z-o.z)>=o.r-1e-8),'Route crosses furniture');
    }
  }
}
console.log('Room routes remain on permitted floor and clear of furniture.');

const threeURL=new URL('../static/js/vendor/three.module.min.js',import.meta.url);
const actionsSource=readFileSync(new URL('../static/js/astra_vessel_actions.mjs',import.meta.url),'utf8')
  .replace('from "/static/js/astra_mood_core.mjs"',`from ${JSON.stringify(new URL('../static/js/astra_mood_core.mjs',import.meta.url).href)}`);
const actionsURL={href:'data:text/javascript;base64,'+Buffer.from(actionsSource).toString('base64')};
const locoSource=readFileSync(new URL('../static/js/astra_locomotion.mjs',import.meta.url),'utf8')
  .replace('from "three"',`from ${JSON.stringify(threeURL.href)}`)
  .replace('from "/static/js/astra_vessel_actions.mjs"',`from ${JSON.stringify(actionsURL.href)}`);
const {Locomotion}=await import('data:text/javascript;base64,'+Buffer.from(locoSource).toString('base64'));
for(const from of [{x:-2,z:2.5},{x:1,z:2.5},{x:3,z:-6},{x:-2.5,z:-2.5},{x:1.5,z:2.5},{x:-5,z:-8}]) {
  const loco=new Locomotion({ground}); loco.autoWander=false;
  loco.pos.set(from.x,0,from.z); loco.target.copy(loco.pos);
  assert.equal(loco.goTo(bed.x,bed.z),true);
  let seconds=0;
  for(;seconds<90;seconds+=1/60) {
    loco.update(1/60,{moveSpeed:1},{arousal:.5});
    if(Math.hypot(loco.pos.x-bed.x,loco.pos.z-bed.z)<.35 && loco.speed<.05) break;
  }
  assert.ok(seconds<90,`Body failed to arrive from ${JSON.stringify(from)}: ${JSON.stringify(loco.pos)}`);
  console.log('Arrived at bed',from,'seconds',seconds.toFixed(2));
}
const stopped=new Locomotion({ground:{clamp:(x,z)=>({x,z}),route:()=>null}});
assert.equal(stopped.goTo(1,1),false);
assert.deepEqual(stopped.target,stopped.pos);
