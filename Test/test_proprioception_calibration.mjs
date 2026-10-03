import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';

// Node has no browser import map. Resolve only the existing bare Three import;
// all calibration code below is the actual production module.
const threeURL=new URL('../static/js/vendor/three.module.min.js',import.meta.url);
const source=await readFile(new URL('../static/js/astra_proprioception.mjs',import.meta.url),'utf8');
assert.equal(source.split('from "three"').length,2);
const {Proprioception,jointPlaneAngle}=await import('data:text/javascript;base64,'+
  Buffer.from(source.replace('from "three"',`from ${JSON.stringify(threeURL.href)}`)).toString('base64'));
const {Vector3,Quaternion}=await import(threeURL);
function armLoad(elbowX, horizontal=false, yaw=0, offset=0) {
  const p=new Proprioception();
  const coords=horizontal ? [[0,0,0],[.3,0,0],[.6,0,0]] : [[0,0,0],[elbowX,-.3,0],[0,-.6,0]];
  const q=new Quaternion().setFromAxisAngle(new Vector3(0,1,0),yaw);
  for(const [i,name] of ['rightArm','rightForeArm','rightHand'].entries()) {
    p.have[name]=true;p.P[name].set(...coords[i]).applyQuaternion(q).addScalar(offset);
  }
  p.support.on='her feet';p._effort(.01);
  return p.hold.rightShoulder;
}
assert.equal(armLoad(0),0,'a straight hanging arm has no horizontal gravity moment');
assert.equal(armLoad(0,true),1,'a straight horizontal arm defines the reference load');
const bentLoad=armLoad(.3);
const length=Math.hypot(.3,.3),handExtension=.35*.09;
const moment=.028*.436*.3 + .016*(1-.430)*.3 - .006*handExtension*.3/length;
const maxMoment=.028*.436*length + .016*(length+.430*length) + .006*(2*length+handExtension);
assert.equal(bentLoad,+((moment/maxMoment).toFixed(3)),'bent-arm load matches the independent mass moment');
assert.ok(bentLoad>0,'hand position alone must not erase elbow load');
assert.equal(armLoad(.3,false,1.7,4),bentLoad,'yaw and world translation preserve gravity load');
const axis=new Vector3(0,0,1),ref=new Vector3(0,-1,.25);
assert.ok(Math.abs(jointPlaneAngle(new Vector3(1e-8,-1,0),ref,axis))<1e-6);
assert.ok(Math.abs(jointPlaneAngle(new Vector3(-1e-8,-1,0),ref,axis))<1e-6);
const bent=new Vector3(.5,-Math.sqrt(.75),.8);
assert.ok(Math.abs(jointPlaneAngle(bent,ref,axis)-Math.PI/6)<1e-10);
const q=new Quaternion().setFromAxisAngle(new Vector3(1,2,3).normalize(),1.2);
assert.ok(Math.abs(jointPlaneAngle(bent.clone().applyQuaternion(q),ref.clone().applyQuaternion(q),
  axis.clone().applyQuaternion(q))-Math.PI/6)<1e-10);
assert.equal(jointPlaneAngle(axis,ref,axis),0);

function body(handY,on='the floor',elevation=handY>.3 ? Math.PI/2 : 0) {
  const p=new Proprioception();
  const coords={hips:[0,.15,0],neck:[0,.2,.4],rightArm:[.2,.2,.4],
    rightForeArm:[.2,.15,.1],rightHand:[.2,handY,-.1]};
  for(const [name,xyz] of Object.entries(coords)){p.have[name]=true;p.P[name].set(...xyz);}
  p.support.on=on;p._pelvisUp.set(0,0,1);p.fatigue.rightShoulder=.8;
  p.dof.rightArmElev=elevation;p.dof.rightElbow=.2;
  p._effort(.1);return p;
}
const supported=body(.02),raised=body(.6),unsupported=body(.02,'her feet');
assert.ok(supported.hold.rightShoulder>.5,'the raw horizontal lever must remain visible');
assert.ok(supported.holdLoad.rightShoulder<.1);
assert.ok(supported.fatigue.rightShoulder<.8,'floor support must allow recovery');
assert.ok(raised.holdLoad.rightShoulder>.2);
assert.ok(raised.fatigue.rightShoulder>.8,'a raised limb must retain its load');
assert.equal(unsupported.holdLoad.rightShoulder,unsupported.hold.rightShoulder);
const bentOnFloor=body(.02,'the floor',Math.PI/2);
assert.ok(bentOnFloor.holdLoad.rightShoulder<.1,'a bent arm resting on its hand has floor support');
const liftedBent=body(.2,'the floor',Math.PI/2);
assert.equal(liftedBent.holdLoad.rightShoulder,liftedBent.hold.rightShoulder);
const floorLow=body(.06,'the floor',Math.PI/2),floorHigh=body(.061,'the floor',Math.PI/2);
assert.ok(Math.abs(floorHigh.holdLoad.rightShoulder-floorLow.holdLoad.rightShoulder)<.03,
  'losing floor contact must not toggle the whole load');
const loadedLimit=body(.2,'the floor',Math.PI/2);
loadedLimit.strain.rightArmElev=1;
loadedLimit._emit(.1,{});
assert.ok(loadedLimit._pending.some(e=>e.kind==='proprio_limit'));
const supportedLimit=body(.02,'the floor',Math.PI/2);
supportedLimit.strain.rightArmElev=1;
supportedLimit._emit(.1,{});
assert.ok(!supportedLimit._pending.some(e=>e.kind==='proprio_limit'),
  'a supported joint must not use raw leverage for a loaded-limit event');
const low=body(.4,'the floor',.6),high=body(.4,'the floor',.601);
assert.ok(Math.abs(high.holdLoad.rightShoulder-low.holdLoad.rightShoulder)<.1,
  'a small angular change must not toggle the whole load');
console.log('Proprioception calibration: geometry, rotation, support, raised load and smooth boundary passed.');

function measuredShape(coords,requestedGrounded,scale=1,floor=0) {
  const p=new Proprioception();p.rig={legLength:.867*scale,ankleRestY:.12*scale};
  const positions={leftFoot:[-.1,.12,0],rightFoot:[.1,.12,0],
    leftToe:[-.1,.04,.15],rightToe:[.1,.04,.15],
    leftLeg:[-.1,.52,0],rightLeg:[.1,.52,0],...coords};
  for(const [name,xyz] of Object.entries(positions)) {
    p.have[name]=true;p.P[name].set(xyz[0]*scale,xyz[1]*scale+floor,xyz[2]*scale);
  }
  const ctx={grounded:requestedGrounded,floorY:floor,bodyMode:'pose'};
  p._measureFloorGeometry(ctx);p._supportBase(ctx);p._describePosture(ctx);
  return p;
}
const standing={hips:[0,.97,0],head:[0,1.47,0]};
const lying={hips:[0,.17,0],head:[0,.20,.5]};
for(const requested of [true,false]) {
  const upright=measuredShape(standing,requested);
  assert.equal(upright.posture.name,'standing');
  assert.equal(upright.support.on,'her feet','requesting a floor pose does not supply floor support');
  const reclined=measuredShape(lying,requested);
  assert.equal(reclined.posture.name,'lying');
  assert.equal(reclined.support.on,'the floor','requesting standing does not remove measured floor support');
  assert.equal(measuredShape({hips:[0,.45,0],head:[0,.94,0]},requested).posture.name,'crouching');
  assert.equal(measuredShape({hips:[0,.55,0],head:[0,1.05,0],leftLeg:[-.1,.06,0]},requested).posture.name,'kneeling');
  assert.equal(measuredShape({hips:[0,.19,0],head:[0,.69,0]},requested).posture.name,'sitting');
}
assert.equal(measuredShape(lying,false,2,3).posture.name,'lying','scale and floor translation preserve the shape');
assert.equal(measuredShape(standing,true,2,3).posture.name,'standing');
const unavailable=new Proprioception();
unavailable._measureFloorGeometry({grounded:true});unavailable._describePosture({grounded:true});
assert.equal(unavailable.posture.name,'unknown','a request cannot replace missing bone measurements');
console.log('Posture geometry: command independence, floor translation, scale, contact and missing bones passed.');

// Exercise the production driver-to-sensor call. A bed changes the support
// plane, not the measured posture of the same translated skeleton.
const driverSource=await readFile(new URL('../static/js/astra_vrm_driver.mjs',import.meta.url),'utf8');
const sensorCall=driverSource.match(/this\.proprio\.measure\(clamped, \{[\s\S]*?\}\);/);
assert.ok(sensorCall,'production sensor call must exist');
const send=new Function('clamped',sensorCall[0]);
for(const surfaceY of [0,.5,1.2,undefined,NaN]) {
  let measured;
  send.call({surfaceY,bodyMode:'pose',grounded:true,
    proprio:{measure(dt,ctx){assert.equal(dt,.016);measured=ctx;}}},.016);
  const expected=Number.isFinite(surfaceY)?surfaceY:0;
  assert.equal(measured.floorY,expected);
  const p=measuredShape(lying,true,1,expected);
  assert.equal(p.posture.name,'lying');
  // Reproduce the observed fault: bed-height geometry measured from room floor.
  if(expected===.5){p._measureFloorGeometry({...measured,floorY:0});p._describePosture({...measured,floorY:0});assert.equal(p.posture.name,'crouching');}
}
console.log('Driver support-plane wiring preserves lying posture on furniture.');
