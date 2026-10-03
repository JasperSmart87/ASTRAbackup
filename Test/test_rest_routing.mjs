import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
const source=await readFile(new URL('../static/js/astra_vessel_glb.mjs',import.meta.url),'utf8');
const start=source.indexOf('      const _night = vrmDriver.ns.resting;');
const end=source.indexOf('      /* Anticipation runs BEFORE',start);
assert.ok(start>0 && end>start);
const step=new Function('s',`
let {_wasDown=false,_restSessionKey=null,_wanderBeforeNight=true,_useHeld=null,_intended=null}=s;
const Date={now:()=>s.now*1000};
const loco=s.loco;
const vrmDriver={ns:{resting:s.rest},gait:{poseId:s.pose},setPose:p=>s.poses.push(p)};
const homeWorld={thingById:()=>s.hasBed};
const _intentDone=why=>{s.ends.push(why);_intended=null;};
const _endUse=()=>{s.released++;_useHeld=null;};
const _useThing=(verb,id,hold,origin)=>{s.uses.push({verb,id,hold,origin});_intended={id,use:true};return true;};
const actionSources={add:(pose,origin)=>s.sources.push({pose,origin})};
const showCaption=()=>{};
${source.slice(start,end)}
Object.assign(s,{_wasDown,_restSessionKey,_wanderBeforeNight,_useHeld,_intended});
`);
function state(rest){return {now:100,rest,hasBed:true,pose:'idle',poses:[],uses:[],ends:[],sources:[],released:0,
 loco:{autoWander:true,speed:1,pos:{x:1},target:{copy(p){this.x=p.x;}}}};}
const timed=state({reason:'chosen_rest',since:90,until:160,source:'astra_choice'});
step(timed);
assert.deepEqual(timed.uses,[{verb:'lie',id:'bed',hold:60,origin:{source:'astra_choice'}}]);
step(timed);assert.equal(timed.uses.length,1,'polling must not restart the rest');
timed.rest=null;step(timed);
assert.equal(timed._intended,null);assert.equal(timed.loco.speed,0);assert.equal(timed.loco.target.x,1);
assert.equal(timed.loco.autoWander,true);
const night=state({reason:'bed',since:90,source:'body_automatic'});step(night);
assert.equal(night.uses[0].verb,'sleep');assert.equal(night.uses[0].hold,28800);
night._useHeld={id:'bed',pose:'sleep'};night._intended={id:'bed',use:true};
night.rest={reason:'chosen_rest',since:100,until:220,source:'astra_choice'};step(night);
assert.equal(night._useHeld.pose,'lay');assert.equal(night._intended,null);
assert.equal(night.sources.at(-1).origin.source,'astra_choice');
night.rest=null;step(night);assert.equal(night.released,1);assert.equal(night.loco.autoWander,true);
const floor=state({reason:'chosen_rest',since:90,until:160});floor.hasBed=false;step(floor);
assert.deepEqual(floor.poses,['lay']);assert.equal(floor.uses.length,0);
console.log('Production rest route: timed lie, overnight sleep, session changes, expiry and floor fallback passed.');
