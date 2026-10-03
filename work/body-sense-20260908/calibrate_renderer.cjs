const {chromium}=require('playwright');
const fs=require('node:fs');
const path=require('node:path');
const folder=__dirname;
(async()=>{
  const browser=await chromium.launch({executablePath:'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
    headless:true,args:['--enable-unsafe-swiftshader','--autoplay-policy=no-user-gesture-required']});
  try {
    const page=await browser.newPage({viewport:{width:480,height:640}});
    const seedArg=process.argv.find(x=>x.startsWith('--seed='));
    if(seedArg) await page.addInitScript(seed=>{
      let n=seed>>>0;Math.random=()=>{n=(Math.imul(n,1664525)+1013904223)>>>0;return n/4294967296;};
    },Number(seedArg.split('=')[1]));
    const errors=[];
    page.on('pageerror',e=>errors.push(e.message));
    await page.goto('http://127.0.0.1:8099/vessel?lab=1',{waitUntil:'domcontentloaded'});
    await page.waitForFunction(()=>window.__astraVessel?.vrm()?.proprio?.ready,{},{timeout:90000});
    console.log('renderer ready');
    if(process.argv.includes('--check-plane')) {
      const tests=await page.evaluate(async()=>{
        const {Vector3,Quaternion}=await import('three');
        const {jointPlaneAngle}=await import('/static/js/astra_proprioception.mjs');
        const axis=new Vector3(0,0,1), ref=new Vector3(0,-1,.25);
        const near=new Vector3(1e-8,-1,0), other=new Vector3(-1e-8,-1,0);
        const angle=jointPlaneAngle(near,ref,axis);
        const symmetric=jointPlaneAngle(other,ref,axis);
        if(Math.abs(angle)>1e-6 || Math.abs(symmetric)>1e-6)throw Error('forward tilt leaked into abduction');
        const bent=new Vector3(.5,-Math.sqrt(.75),.8);
        const expected=Math.PI/6;
        if(Math.abs(jointPlaneAngle(bent,ref,axis)-expected)>1e-10)throw Error('abduction angle incorrect');
        const q=new Quaternion().setFromAxisAngle(new Vector3(1,2,3).normalize(),1.2);
        if(Math.abs(jointPlaneAngle(bent.clone().applyQuaternion(q),ref.clone().applyQuaternion(q),axis.clone().applyQuaternion(q))-expected)>1e-10)throw Error('body rotation changed joint angle');
        if(jointPlaneAngle(axis,ref,axis)!==0)throw Error('degenerate plane');
        return {passed:true,midline_positive:angle,midline_negative:symmetric,known_abduction:expected};
      });console.log(JSON.stringify({plane_tests:tests}));
      fs.writeFileSync(path.join(folder,'joint-plane-tests.json'),JSON.stringify(tests,null,2));
    }
    if(process.argv.includes('--check-tracking')) {
      const tests=await page.evaluate(()=>{
        const track=window.__astraVessel.vrm()._trackSchemaPose;
        const ends=[];const stub={bodyMode:'pose',gait:{poseId:'wave',poseBlend:1},
          proprio:{},schema:{begin(){},end(x){ends.push(x);}}};
        track.call(stub);track.call(stub);
        stub.gait={poseId:'rest',poseBlend:0};track.call(stub);
        if(ends[0]!==true)throw Error('completed old pose read new pose blend');
        stub.gait={poseId:'idle',poseBlend:.1};track.call(stub);
        if(ends[1]!==false)throw Error('unfinished pose counted as complete');
        return {passed:true,completed_then_interrupted:ends};
      });console.log(JSON.stringify({tracking_tests:tests}));
      fs.writeFileSync(path.join(folder,'episode-tracking-tests.json'),JSON.stringify(tests,null,2));
    }
    await page.evaluate(()=>{const v=window.__astraVessel; v.lab.drive(true);v.lab.resize(240,320);
      v.loco.autoWander=false;v.clearQueue();v.setPose('idle');});
    const rows=[];
    for(const pose of ['idle','wave','rest','lay']) {
      const data=await page.evaluate(({pose,longRest})=>{
        const v=window.__astraVessel;v.clearQueue();v.setPose(pose);const d=v.vrm();
        const samples=[];
        const frameCount=pose==='lay'&&longRest ? 3600 : 900;
        for(let i=0;i<frameCount;i++) {
          v.lab.step(1/60);
          if(i%30===29) {const p=d.proprio;
            samples.push({t:(i+1)/60,pose:d.gait.poseId,mode:d.bodyMode,
              body:p.snapshot(),hold:{...p.hold},strain:{...p.strain},dof:{...p.dof},
              neutral:{...p._neutral},positions:Object.fromEntries(Object.entries(p.P).map(([k,v])=>[k,v.toArray()])),
              energy:d.ns.intero.energy,spend:p.drive().spend,
              sympathetic:d.ns.sympathetic,parasympathetic:d.ns.parasympathetic,
              cognitiveLoad:d.ns.cognitiveLoad});}
        }
        return {requested:pose,samples,schema:d.schema.snapshot(),
          controller_wave_option:d.schema.affords('wave',d.proprio,d.ns)};
      },{pose,longRest:process.argv.includes('--long-rest')});
      rows.push(data);
      fs.writeFileSync(path.join(folder,(process.argv[2]||'calibration-before')+'.json'),JSON.stringify({rows,errors},null,2));
      const samples=data.samples.slice(10);const mean=k=>samples.reduce((sum,s)=>sum+s.body[k],0)/samples.length;
      console.log(JSON.stringify({pose,actual:data.samples.at(-1).body.posture.name,
        effort:mean('effort'),raw:mean('effortRaw'),unclamped:mean('effortUnclamped'),
        unstable:samples.filter(s=>!s.body.support.stable).length/samples.length,
        fatigue:data.samples.at(-1).body.fatigue,energy:data.samples.at(-1).energy}));
      await page.evaluate(pose=>window.__astraVessel.lab.camera(pose==='lay'?'topClose':'threeQuarter',2.4),pose);
      const png=await page.evaluate(()=>window.__astraVessel.lab.snapshot());
      fs.writeFileSync(path.join(folder,(process.argv[2]||'calibration-before')+'-'+pose+'.png'),Buffer.from(png.split(',')[1],'base64'));
    }
    console.log(JSON.stringify({errors}));
  } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
