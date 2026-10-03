const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
(async()=>{
  const browser=await chromium.launch({executablePath:'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
    headless:true,args:['--enable-unsafe-swiftshader']});
  try {
    const page=await browser.newPage();
    const errors=[];
    page.on('pageerror',e=>errors.push(e.message));
    await page.addInitScript(()=>{
      window.__streams=[];
      window.EventSource=class {constructor(){window.__streams.push(this);}close(){}};
    });
    let intents=[{id:'viprobe-1',op:'pose',pose:'wave',source:'astra_choice',issued_at:Date.now()/1000-60}];
    let polls=0;
    await page.route('**/state',route=>{polls++;return route.fulfill({json:{vessel:{intents}}});});
    async function ready(){
      await page.waitForFunction(()=>window.__astraVessel?.vrm()?.proprio?.ready,{},{timeout:90000});
      await page.evaluate(()=>{const v=window.__astraVessel;v.lab.drive(true);v.loco.autoWander=false;});
    }
    await page.goto('http://127.0.0.1:8099/vessel?lab=1');await ready();
    assert.equal(await page.evaluate(()=>window.__astraVessel.queue.q.filter(x=>x.id==='viprobe-1').length),0);
    const fresh={id:'viprobe-2',op:'pose',pose:'wave',source:'astra_choice',issued_at:Date.now()/1000};
    const beforePoll=polls;
    intents.push(fresh);
    await page.evaluate(op=>{
      const event={type:'astra-intent',data:{ops:[op]}};
      for(const stream of window.__streams)stream.onmessage?.({data:JSON.stringify(event)});
      window.postMessage({type:'astra-intent',ops:[op]},location.origin);
    },fresh);
    await page.waitForFunction(()=>window.__astraVessel.queue.q.some(x=>x.id==='viprobe-2'));
    while(polls===beforePoll)await new Promise(resolve=>setTimeout(resolve,100));
    await page.waitForTimeout(200);
    const admissions=await page.evaluate(()=>window.__astraVessel.queue.q.filter(x=>x.id==='viprobe-2').length);
    assert.equal(admissions,1);
    await page.reload();await ready();
    const replay=await page.evaluate(()=>window.__astraVessel.queue.q.filter(x=>/^viprobe-/.test(x.id||'')).length);
    assert.equal(replay,0);
    const retry={...fresh,id:'viprobe-3',issued_at:Date.now()/1000};
    intents.push(retry);
    await page.waitForFunction(()=>window.__astraVessel.queue.q.some(x=>x.id==='viprobe-3'),{},{timeout:10000});
    assert.deepEqual(errors,[]);
    const result={passed:true,transports:['SSE','iframe message','state poll'],admissions,replayed_after_reload:replay,
      explicit_new_command_admitted:true,errors};
    fs.writeFileSync(path.join(__dirname,'intent-delivery-browser.json'),JSON.stringify(result,null,2));
    console.log(JSON.stringify(result));
  } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
