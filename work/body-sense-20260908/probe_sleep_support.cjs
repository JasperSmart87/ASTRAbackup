const {chromium}=require('playwright');
const fs=require('node:fs');
const path=require('node:path');
(async()=>{
  const browser=await chromium.launch({executablePath:'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
    headless:true,args:['--enable-unsafe-swiftshader']});
  try {
    const page=await browser.newPage();const errors=[];
    page.on('pageerror',e=>errors.push(e.message));
    await page.goto('http://127.0.0.1:8099/vessel?lab=1');
    await page.waitForFunction(()=>window.__astraVessel?.vrm()?.proprio?.ready,{},{timeout:90000});
    const data=await page.evaluate(()=>{
      const v=window.__astraVessel;v.lab.drive(true);v.lab.resize(400,300);v.loco.autoWander=false;v.clearQueue();v.setPose('sleep');
      const rows=[];
      for(let i=0;i<3600;i++) {
        v.lab.step(1/60);
        if(i%60===59) {const d=v.vrm(),p=d.proprio;
          rows.push({t:(i+1)/60,body:p.snapshot(),positions:Object.fromEntries(Object.entries(p.P).map(([k,v])=>[k,v.toArray()])),
            dof:{...p.dof},strain:{...p.strain},sleep:d.sleep.debug(),energy:d.ns.intero.energy});}
      }
      return rows;
    });
    const prefix=process.argv[2]||'sleep-support-probe';
    fs.writeFileSync(path.join(__dirname,prefix+'.json'),JSON.stringify({rows:data,errors},null,2));
    for(const view of ['side','front','topClose']) {
      await page.evaluate(view=>window.__astraVessel.lab.camera(view,2.4),view);
      const png=await page.evaluate(()=>window.__astraVessel.lab.snapshot());
      fs.writeFileSync(path.join(__dirname,prefix+'-'+view+'.png'),Buffer.from(png.split(',')[1],'base64'));
    }
    console.log(JSON.stringify({errors,last:data.at(-1)}));
  } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
