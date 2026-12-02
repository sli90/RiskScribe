/* Real browser upload/Generate/download smoke. No model calls outside the app. */
'use strict';
const fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto');
const {spawn}=require('node:child_process');
const args={};for(let i=2;i<process.argv.length;i+=2)args[process.argv[i].replace(/^--/,'')]=process.argv[i+1];
const base=args.url||'http://127.0.0.1:8765',input=path.resolve(args.input),out=path.resolve(args.output);
fs.mkdirSync(out,{recursive:true});
const hash=data=>crypto.createHash('sha256').update(data).digest('hex');
const receiptPath=path.join(out,'browser_smoke.json');
const receipt=fs.existsSync(receiptPath)?JSON.parse(fs.readFileSync(receiptPath,'utf8')):{status:'started',input_sha256:hash(fs.readFileSync(input)),url:base,history:[]};
if(receipt.input_sha256!==hash(fs.readFileSync(input))||receipt.url!==base)throw Error('Smoke inputs changed; preserve the previous receipt.');
const save=()=>fs.writeFileSync(receiptPath,JSON.stringify(receipt,null,2)+'\n');save();
const sleep=ms=>new Promise(resolve=>setTimeout(resolve,ms));
const candidates=[process.env.CHROME_PATH,'C:/Program Files/Google/Chrome/Application/chrome.exe','C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe','/usr/bin/chromium','/usr/bin/google-chrome'];
const chrome=candidates.find(p=>p&&fs.existsSync(p));if(!chrome)throw Error('Chromium is unavailable.');
const profile=path.join(out,'profile_'+crypto.randomUUID());fs.mkdirSync(profile);
const child=spawn(chrome,['--headless=new','--disable-gpu','--no-first-run','--no-default-browser-check','--disable-extensions','--disable-sync','--disable-background-networking','--hide-scrollbars','--force-device-scale-factor=1','--remote-debugging-port=0','--remote-debugging-address=127.0.0.1','--user-data-dir='+profile,'about:blank'],{stdio:'ignore',windowsHide:true});
let ws;const pending=new Map();let serial=0;
async function main(){
  const active=path.join(profile,'DevToolsActivePort');
  for(let n=0;n<200&&!fs.existsSync(active);n++)await sleep(100);
  if(!fs.existsSync(active))throw Error('Browser debugging endpoint did not start.');
  const port=Number(fs.readFileSync(active,'utf8').split(/\r?\n/)[0]);
  const targets=await(await fetch('http://127.0.0.1:'+port+'/json/list')).json();
  const target=targets.find(t=>t.type==='page');if(!target)throw Error('No isolated browser page.');
  ws=new WebSocket(target.webSocketDebuggerUrl);
  ws.addEventListener('message',event=>{const msg=JSON.parse(String(event.data));if(msg.id&&pending.has(msg.id)){const p=pending.get(msg.id);pending.delete(msg.id);clearTimeout(p.timer);msg.error?p.reject(Error(JSON.stringify(msg.error))):p.resolve(msg.result);}});
  await new Promise((resolve,reject)=>{ws.addEventListener('open',resolve,{once:true});ws.addEventListener('error',reject,{once:true});});
  function send(method,params={}){return new Promise((resolve,reject)=>{const id=++serial;const timer=setTimeout(()=>{pending.delete(id);reject(Error('CDP timeout: '+method));},30000);pending.set(id,{resolve,reject,timer});ws.send(JSON.stringify({id,method,params}));});}
  async function value(expression){const r=await send('Runtime.evaluate',{expression,returnByValue:true});if(r.exceptionDetails)throw Error(r.exceptionDetails.text);return r.result?.value;}
  async function screenshot(name,width,height,mobile=false){await send('Emulation.setDeviceMetricsOverride',{width,height,deviceScaleFactor:1,mobile});await sleep(200);const r=await send('Page.captureScreenshot',{format:'png',captureBeyondViewport:true});const p=path.join(out,name);fs.writeFileSync(p,Buffer.from(r.data,'base64'));return hash(fs.readFileSync(p));}
  await send('Page.enable');await send('Runtime.enable');await send('Page.navigate',{url:base});
  for(let n=0;n<200;n++){if(await value("Boolean(document.querySelector('#generate')&&!document.querySelector('#generate').disabled)"))break;await sleep(100);}
  if(!await value("Boolean(document.querySelector('#generate')&&!document.querySelector('#generate').disabled)"))throw Error('Generate button is not ready.');
  receipt.upload_desktop_sha256=await screenshot('upload_desktop.png',1366,1000);
  receipt.upload_mobile_sha256=await screenshot('upload_mobile.png',390,844,true);
  await send('Emulation.setDeviceMetricsOverride',{width:1366,height:1100,deviceScaleFactor:1,mobile:false});
  if(!receipt.job_id){
    const doc=await send('DOM.getDocument');const node=await send('DOM.querySelector',{nodeId:doc.root.nodeId,selector:'#file'});
    await send('DOM.setFileInputFiles',{nodeId:node.nodeId,files:[input]});
    await value("document.querySelector('#upload-form').requestSubmit();true");
    for(let n=0;n<200;n++){const id=await value("localStorage.getItem('riskscribe-decoration-job')");if(id){receipt.job_id=id;break;}await sleep(100);}
    if(!receipt.job_id)throw Error('The browser did not submit an upload job.');
    receipt.submitted_through_browser=true;save();
  }else{await value('localStorage.setItem("riskscribe-decoration-job",'+JSON.stringify(receipt.job_id)+');true');await send('Page.reload');}
  let job,previous='';
  for(let n=0;n<1200;n++){
    job=await(await fetch(base+'/api/jobs/'+receipt.job_id)).json();
    if(job.state!==previous){previous=job.state;receipt.history.push({state:job.state,stage:job.stage,time:new Date().toISOString()});save();console.log(JSON.stringify({job_id:receipt.job_id,state:job.state,stage:job.stage}));}
    if(['completed','failed','unsupported'].includes(job.state))break;
    await sleep(1000);
  }
  receipt.terminal_state=job.state;receipt.final_message=job.message;
  await sleep(2000);
  receipt.result_desktop_sha256=await screenshot('result_desktop.png',1366,1100);
  receipt.result_mobile_sha256=await screenshot('result_mobile.png',390,844,true);
  receipt.page_horizontal_overflow=await value('document.documentElement.scrollWidth>window.innerWidth');
  receipt.downloads=[];
  for(const entry of job.downloads||[]){
    if(!['final/final_infographic.png','final/final_infographic.svg','report.json','result_bundle.zip'].includes(entry.path))continue;
    const response=await fetch(base+entry.href);if(!response.ok)throw Error('Download failed: '+entry.path);
    const bytes=Buffer.from(await response.arrayBuffer());fs.writeFileSync(path.join(out,'downloaded_'+path.basename(entry.path)),bytes);
    receipt.downloads.push({path:entry.path,bytes:bytes.length,sha256:hash(bytes)});
  }
  receipt.status=job.state==='completed'&&receipt.downloads.length===4&&!receipt.page_horizontal_overflow?'passed':'failed';
  receipt.generations_resubmitted_by_test=false;save();console.log(JSON.stringify(receipt,null,2));
  if(receipt.status!=='passed')process.exitCode=2;
}
main().catch(error=>{receipt.status='failed';receipt.error=String(error);save();console.error(String(error));process.exitCode=1;}).finally(()=>{if(ws)ws.close();child.kill();});
