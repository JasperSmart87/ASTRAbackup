const {chromium}=require('playwright');
const fs=require('node:fs');
const path=require('node:path');
const prefix=process.argv[2]||'attend-before';
const initialYaw=Number(process.argv[3]||0);
const recallTest=process.argv[4]||'';
(async()=>{
 const browser=await chromium.launch({executablePath:'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',headless:true,args:['--enable-unsafe-swiftshader']});
 try {
  const page=await browser.newPage({viewport:{width:480,height:640}});
  await page.addInitScript(()=>{let n=7301;Math.random=()=>{n=(Math.imul(n,1664525)+1013904223)>>>0;return n/4294967296;};});
  const errors=[];page.on('pageerror',e=>errors.push(e.message));
  await page.goto('http://127.0.0.1:8099/vessel?lab=1',{waitUntil:'domcontentloaded'});
  await page.waitForFunction(()=>window.__astraVessel?.vrm()?.proprio?.ready,{},{timeout:90000});
  const result=await page.evaluate(({initialYaw,recallTest})=>{
   const v=window.__astraVessel;v.lab.drive(true);v.clearQueue();v.loco.autoWander=false;
   const rows=[];
   v.loco.pos.set(0,0,0);v.loco.target.copy(v.loco.pos);v.loco.state='idle';v.loco.speed=0;v.loco.yaw=initialYaw;
   if(recallTest==='near'){v.loco.pos.set(1,0,0.65);v.loco.target.copy(v.loco.pos);}
   for(let i=0;i<1200;i++){v.lab.step(1/60);if(v.sees().candidates?.some(c=>c.id==='ball'))break;}
   if(recallTest && recallTest!=='near'){
    v.attend('ball',2);for(let i=0;i<120;i++)v.lab.step(1/60);
    if(recallTest==='turn-away'){
      v.loco.yaw+=Math.PI;for(let i=0;i<3;i++)v.lab.step(1/60);
    } else {v.attend('viewer',3);for(let i=0;i<181;i++)v.lab.step(1/60);}
   }
   const start=v.sees();const admitted=v.attend('ball',15);
   for(let i=0;i<960;i++){
    v.lab.step(1/60);
    if(i%6===0){const s=v.sees();rows.push({t:(i+1)/60,pos:v.loco.pos.toArray(),yaw:v.loco.yaw,state:v.loco.state,target:v.loco.target.toArray(),sight:s});}
   }
   v.lab.camera('threeQuarter',2.5);
   const png=v.lab.snapshot();
   return {start,admitted,rows,png};
  },{initialYaw,recallTest});
  fs.writeFileSync(path.join(__dirname,prefix+'.png'),Buffer.from(result.png.split(',')[1],'base64'));
  delete result.png;
  fs.writeFileSync(path.join(__dirname,prefix+'.json'),JSON.stringify({...result,errors},null,2));
  console.log(JSON.stringify({admitted:result.admitted,startBall:result.start.candidates.find(c=>c.id==='ball'),final:result.rows.at(-1).sight.did,changes:result.rows.filter((r,i,a)=>!i||r.state!==a[i-1].state||r.sight.did?.outcome!==a[i-1].sight.did?.outcome).map(r=>({t:r.t,state:r.state,pos:r.pos,yaw:r.yaw,on:r.sight.on,automatic:r.sight.attention.holding,ball:r.sight.candidates.find(c=>c.id==='ball'),doing:r.sight.doing,did:r.sight.did})),errors}));
 } finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
