const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
(async()=>{
  const browser=await chromium.launch({executablePath:'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
    headless:true,args:['--enable-unsafe-swiftshader']});
  try {
    const page=await browser.newPage(); const errors=[];
    page.on('pageerror',e=>errors.push(e.message));
    let resting=null;
    await page.route('**/vessel/interoception',route=>route.fulfill({json:{ok:true,resting}}));
    async function ready(){
      await page.waitForFunction(()=>window.__astraVessel?.vrm()?.proprio?.ready,{},{timeout:90000});
      await page.evaluate(()=>{const v=window.__astraVessel;v.lab.drive(true);v.lab.resize(300,400);v.loco.autoWander=false;v.clearQueue();});
    }
    await page.goto('http://127.0.0.1:8099/vessel?lab=1');await ready();
    const before=await page.evaluate(()=>{
      const v=window.__astraVessel;v.setPose('wave');
      for(let i=0;i<1200;i++)v.lab.step(1/60);
      return {body:v.vrm().proprio.snapshot(),energy:v.vrm().ns.intero.energy};
    });
    resting={reason:'chosen_rest',source:'astra_choice',since:Date.now()/1000,until:Date.now()/1000+120};
    await page.evaluate(()=>window.__astraVessel.ns.report());
    await page.waitForFunction(()=>window.__astraVessel.vrm().ns.resting?.reason==='chosen_rest');
    const after=await page.evaluate(()=>{
      const v=window.__astraVessel;
      v.enqueue([{op:'step',x:1},{op:'say',text:'I will rest now.',lipsync:true}]);
      const rows=[];
      for(let i=0;i<3600;i++) {
        v.lab.step(1/60);
        if(i%60===59)rows.push({pose:v.vrm().gait.poseId,mode:v.vrm().bodyMode,
          body:v.vrm().proprio.snapshot(),energy:v.vrm().ns.intero.energy});
      }
      return {rows,queued:v.queue.debug(),pos:{x:v.loco.pos.x,z:v.loco.pos.z},
        resting:v.vrm().ns.resting};
    });
    assert.equal(after.rows.at(-1).pose,'lay');
    assert.ok(after.rows.at(-1).energy > before.energy, 'Timed rest did not restore energy');
    assert.ok(Math.max(0,...Object.values(after.rows.at(-1).body.fatigue)) < .02, 'Joint fatigue did not recover');
    assert.equal(after.queued.lastSpeech,'I will rest now.');
    assert.equal(after.queued.queued.some(x=>x.startsWith('step')),false);
    await page.evaluate(()=>window.__astraVessel.lab.camera('topClose',2.4));
    const png=await page.evaluate(()=>window.__astraVessel.lab.snapshot());
    fs.writeFileSync(path.join(__dirname,'rest-renderer.png'),Buffer.from(png.split(',')[1],'base64'));
    await page.reload();await ready();
    await page.evaluate(()=>window.__astraVessel.ns.report());
    await page.waitForFunction(()=>window.__astraVessel.vrm().ns.resting?.reason==='chosen_rest');
    const resumed=await page.evaluate(()=>{const v=window.__astraVessel;for(let i=0;i<300;i++)v.lab.step(1/60);return v.vrm().gait.poseId;});
    assert.equal(resumed,'lay');
    resting=null;
    await page.evaluate(()=>window.__astraVessel.ns.report());
    await page.waitForFunction(()=>!window.__astraVessel.vrm().ns.resting);
    const awake=await page.evaluate(()=>{const v=window.__astraVessel;for(let i=0;i<300;i++)v.lab.step(1/60);return {pose:v.vrm().gait.poseId,forced:v.vrm().forcePose};});
    assert.notEqual(awake.forced,'lay');
    assert.deepEqual(errors,[]);
    const result={passed:true,before,after,resumed,awake,errors,kind:'Actual renderer with controlled rest endpoint, not a native-model choice.'};
    fs.writeFileSync(path.join(__dirname,'rest-renderer.json'),JSON.stringify(result,null,2));
    console.log(JSON.stringify({passed:true,before_energy:before.energy,after:after.rows.at(-1),resumed,awake,errors}));
  } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
