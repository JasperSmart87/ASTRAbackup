const {chromium}=require('playwright');
const assert=require('node:assert/strict');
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
    const result=await page.evaluate(()=>{
      const v=window.__astraVessel;v.lab.drive(true);v.loco.autoWander=false;v.clearQueue();v.setPose('idle');
      for(let i=0;i<300;i++)v.lab.step(1/60);
      const d=v.vrm(),l=v.loco;
      // Controlled policy inputs. Bone geometry and policy code are real.
      d.schema.cost.walk.effort=1;d.schema.cost.walk.risk=.05;
      d.ns.intero.energy=0;
      const from=[l.target.x,l.target.z];
      const low=d.schema.affords('walk',d.proprio,d.ns);
      l.wander(.75,{x:l.pos.x+.2,z:l.pos.z});
      const blocked={target:[l.target.x,l.target.z],flag:l.wanderBlocked};
      d.ns.intero.energy=.9;
      const high=d.schema.affords('walk',d.proprio,d.ns);
      l.wander(.75,{x:l.pos.x+.2,z:l.pos.z});
      const allowed={target:[l.target.x,l.target.z],flag:l.wanderBlocked};
      d.ns.intero.energy=0;
      l.goTo(l.pos.x+.4,l.pos.z,{source:'astra_choice',reason:'controlled explicit target'});
      return {from,low,blocked,high,allowed,explicit:[l.target.x,l.target.z],position:[l.pos.x,l.pos.z]};
    });
    assert.equal(result.low.possible,false);
    assert.equal(result.blocked.flag,true);
    assert.deepEqual(result.blocked.target,result.from);
    assert.equal(result.high.possible,true);
    assert.equal(result.allowed.flag,false);
    assert.ok(Math.abs(result.allowed.target[0]-result.position[0]-.2)<1e-6);
    assert.ok(Math.abs(result.explicit[0]-result.position[0]-.4)<1e-6);
    assert.deepEqual(errors,[]);
    const record={passed:true,result,errors,kind:'Production renderer policy with controlled learned cost and energy inputs; no native choice and no claim of completed movement.'};
    fs.writeFileSync(path.join(__dirname,'wander-policy-browser.json'),JSON.stringify(record,null,2));
    console.log(JSON.stringify(record));
  } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
