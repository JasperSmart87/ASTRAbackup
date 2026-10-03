const {chromium}=require('playwright');
const fs=require('node:fs');
const path=require('node:path');
const prefix=process.argv[2] || 'posture-before';
(async()=>{
  const browser=await chromium.launch({executablePath:'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
    headless:true,args:['--enable-unsafe-swiftshader']});
  try {
    const page=await browser.newPage({viewport:{width:480,height:640}});
    await page.addInitScript(()=>{let n=7301;Math.random=()=>{n=(Math.imul(n,1664525)+1013904223)>>>0;return n/4294967296;};});
    const errors=[];page.on('pageerror',e=>errors.push(e.message));
    await page.goto('http://127.0.0.1:8099/vessel?lab=1',{waitUntil:'domcontentloaded'});
    await page.waitForFunction(()=>window.__astraVessel?.vrm()?.proprio?.ready,{},{timeout:90000});
    await page.evaluate(()=>{const v=window.__astraVessel;v.lab.drive(true);v.lab.resize(360,480);
      v.loco.autoWander=false;v.clearQueue();});
    const rows=[];
    for(const pose of ['lay','kneel','sit','sleep']) {
      await page.evaluate(()=>{const v=window.__astraVessel;v.clearQueue();v.setPose('idle');for(let i=0;i<600;i++)v.lab.step(1/60);});
      for(const target of [pose,'idle']) {
        await page.evaluate(target=>window.__astraVessel.setPose(target),target);
        for(const frame of [1,15,60,180,480]) {
          const prev=frame===1?0:frame===15?1:frame===60?15:frame===180?60:180;
          const row=await page.evaluate(({steps,frame,target,pose})=>{
            const v=window.__astraVessel,d=v.vrm();for(let i=0;i<steps;i++)v.lab.step(1/60);
            const p=d.proprio;
            return {from:target===pose?'idle':pose,to:target,t:frame/60,
              pose:d.gait.poseId,blend:d.gait.poseBlend,mode:d.bodyMode,grounded:d.grounded,
              body:p.snapshot(),positions:Object.fromEntries(Object.entries(p.P).map(([k,v])=>[k,v.toArray()])),
              dof:{...p.dof},energy:d.ns.intero.energy};
          },{steps:frame-prev,frame,target,pose});
          rows.push(row);
          if(target===pose && [1,60,480].includes(frame)) {
            await page.evaluate(()=>window.__astraVessel.lab.camera('side',2.4));
            const png=await page.evaluate(()=>window.__astraVessel.lab.snapshot());
            fs.writeFileSync(path.join(__dirname,`${prefix}-${pose}-${frame}.png`),Buffer.from(png.split(',')[1],'base64'));
          }
        }
      }
      fs.writeFileSync(path.join(__dirname,prefix+'.json'),JSON.stringify({rows,errors},null,2));
      console.log(JSON.stringify(rows.filter(r=>r.from===pose||r.to===pose).map(r=>({from:r.from,to:r.to,t:r.t,
        name:r.body.posture.name,support:r.body.support.on,head:r.positions.head[1],hips:r.positions.hips[1],
        knees:[r.positions.leftLeg[1],r.positions.rightLeg[1]],blend:r.blend}))));
    }
    console.log(JSON.stringify({errors}));
  } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
