#!/usr/bin/env node
/* Local gallery checks using a new, isolated, headless Chromium profile. */
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const {spawn} = require('node:child_process');
const {pathToFileURL} = require('node:url');
const crypto = require('node:crypto');

const delay = ms => new Promise(resolve => setTimeout(resolve,ms));
function underWorkspace(value) {
  const result=path.resolve(value),allowed=[path.resolve(__dirname,'../..')];
  if(!allowed.some(root=>{const relative=path.relative(root,result);return relative!== '..'&&!relative.startsWith('..'+path.sep)&&!path.isAbsolute(relative);}))throw Error('Paths must stay under the Clearvis_pipeline workspace.');
  return result;
}
function browserPath(explicit) {
  const choices=[explicit,process.env.CHROME_PATH,'C:/Program Files/Google/Chrome/Application/chrome.exe',
    'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe','C:/Program Files/Microsoft/Edge/Application/msedge.exe',
    '/usr/bin/chromium','/usr/bin/chromium-browser','/usr/bin/google-chrome'];
  const found=choices.find(value=>value&&fs.existsSync(value));
  if(!found) throw Error('No Chromium browser found; supply --browser.');
  return path.resolve(found);
}
function parse(argv) {
  const args={};
  for(let i=0;i<argv.length;i++) {
    if(argv[i]==='--help') args.help=true;
    else if(['--gallery','--output','--browser'].includes(argv[i])&&argv[i+1]) args[argv[i].slice(2)]=argv[++i];
    else throw Error('Unknown or incomplete argument: '+argv[i]);
  }
  if(!args.help&&(!args.gallery||!args.output)) throw Error('--gallery and --output are required.');
  return args;
}
async function connect(endpoint) {
  if(typeof WebSocket!=='function') throw Error('Node with built-in WebSocket is required (Node 22+).');
  const socket=new WebSocket(endpoint),pending=new Map();let sequence=0;
  await new Promise((resolve,reject)=>{socket.addEventListener('open',resolve,{once:true});socket.addEventListener('error',reject,{once:true});});
  socket.addEventListener('message',event=>{
    const message=JSON.parse(String(event.data)),entry=pending.get(message.id);
    if(!entry)return;pending.delete(message.id);clearTimeout(entry.timer);
    if(message.error)entry.reject(Error(message.error.message));else entry.resolve(message.result);
  });
  socket.addEventListener('close',()=>{for(const entry of pending.values()){clearTimeout(entry.timer);entry.reject(Error('Browser connection closed.'));}pending.clear();});
  return {
    send(method,params={},sessionId){return new Promise((resolve,reject)=>{
      const id=++sequence,timer=setTimeout(()=>{pending.delete(id);reject(Error('CDP timeout: '+method));},45000);
      pending.set(id,{resolve,reject,timer});socket.send(JSON.stringify({id,method,params,...(sessionId?{sessionId}:{})}));
    });},
    close(){socket.close();}
  };
}
async function main(argv=process.argv.slice(2)) {
  const args=parse(argv);
  if(args.help){console.log('node engine/experiments/generalized_template_fit/standard_gallery_qa.cjs --gallery <index.html> --output <new QA directory> [--browser chrome.exe]');return;}
  const gallery=underWorkspace(args.gallery),output=underWorkspace(args.output);
  if(!fs.statSync(gallery).isFile()||!gallery.toLowerCase().endsWith('.html'))throw Error('Gallery must be an existing HTML file.');
  if(fs.existsSync(output))throw Error('QA output already exists; use a new directory.');
  fs.mkdirSync(output,{recursive:true});
  const tmp=path.join(__dirname,'tmp');fs.mkdirSync(tmp,{recursive:true});
  const diagnostics=fs.mkdtempSync(path.join(tmp,'gallery-qa-')),profile=path.join(diagnostics,'profile');
  const exe=browserPath(args.browser),stderr=fs.createWriteStream(path.join(diagnostics,'browser.stderr.log'));
  const child=spawn(exe,['--headless=new','--disable-gpu','--no-first-run','--no-default-browser-check','--disable-extensions',
    '--disable-sync','--disable-background-networking','--disable-component-update','--disable-breakpad',
    '--hide-scrollbars','--force-device-scale-factor=1','--remote-debugging-port=0','--remote-debugging-address=127.0.0.1',
    '--user-data-dir='+profile,'about:blank'],{windowsHide:true,stdio:['ignore','ignore','pipe']});
  child.stderr.pipe(stderr);let launchError=null;child.on('error',error=>{launchError=error;});
  let client=null;const results=[];
  const report={schema:'riskscribe.standard_gallery_headless_qa.v1',gallery,gallery_sha256:crypto.createHash('sha256').update(fs.readFileSync(gallery)).digest('hex'),
    browser_binary:exe,diagnostic_directory:diagnostics,user_browser_profile_used:false,chrome_started_headless:true,
    viewports:results,aesthetic_approval:false,scope:'Viewport overflow, image loading and font readiness; screenshots require visual inspection.'};
  try {
    const portFile=path.join(profile,'DevToolsActivePort'),deadline=Date.now()+20000;
    while(!fs.existsSync(portFile)){
      if(launchError)throw launchError;if(child.exitCode!==null)throw Error('Headless browser exited before CDP was ready.');
      if(Date.now()>deadline)throw Error('Timed out starting isolated Chromium.');await delay(75);
    }
    const [port,endpoint]=fs.readFileSync(portFile,'utf8').trim().split(/\r?\n/);
    client=await connect('ws://127.0.0.1:'+port+endpoint);
    const target=await client.send('Target.createTarget',{url:'about:blank'});
    const {sessionId}=await client.send('Target.attachToTarget',{targetId:target.targetId,flatten:true});
    const send=(method,params)=>client.send(method,params,sessionId);
    await send('Page.enable');await send('Runtime.enable');await send('Network.enable');
    await send('Network.setBlockedURLs',{urls:['http://*','https://*']});
    for(const viewport of [{name:'desktop',width:1440,height:1000,mobile:false},{name:'mobile',width:390,height:844,mobile:true}]) {
      await send('Emulation.setDeviceMetricsOverride',{width:viewport.width,height:viewport.height,deviceScaleFactor:1,mobile:viewport.mobile});
      const navigation=await send('Page.navigate',{url:pathToFileURL(gallery).href});
      if(navigation.errorText)throw Error('Gallery navigation failed: '+navigation.errorText);
      let ready=false;
      for(let i=0;i<100;i++){
        const value=await send('Runtime.evaluate',{expression:'document.readyState === "complete" && location.href === '+JSON.stringify(pathToFileURL(gallery).href),returnByValue:true});
        if(value.result.value){ready=true;break;}await delay(50);
      }
      if(!ready)throw Error('Gallery document did not finish loading.');
      const evaluation=await send('Runtime.evaluate',{awaitPromise:true,returnByValue:true,expression:`(async()=>{
        for(const image of document.images)image.loading='eager';
        const settled=await Promise.race([Promise.all([document.fonts.ready,...[...document.images].map(image=>image.decode().catch(()=>null))]).then(()=>true),new Promise(resolve=>setTimeout(()=>resolve(false),20000))]);
        await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
        const images=[...document.images].map(image=>({source:image.getAttribute('src'),complete:image.complete,naturalWidth:image.naturalWidth,naturalHeight:image.naturalHeight}));
        const scrollWidth=Math.max(document.documentElement.scrollWidth,document.body.scrollWidth);
        return {innerWidth,innerHeight,scrollWidth,scrollHeight:Math.max(document.documentElement.scrollHeight,document.body.scrollHeight),no_horizontal_overflow:scrollWidth<=innerWidth,
          images_settled:settled,image_count:images.length,all_images_loaded:images.length>0&&images.every(image=>image.complete&&image.naturalWidth>0),
          failed_images:images.filter(image=>!image.complete||image.naturalWidth<=0),document_fonts_status:document.fonts.status};
      })()`});
      if(evaluation.exceptionDetails)throw Error('Gallery measurement failed: '+evaluation.exceptionDetails.text);
      const measured=evaluation.result.value;
      const screenshot=path.join(output,'QA_'+viewport.name+'.png');
      const pixels=await send('Page.captureScreenshot',{format:'png',captureBeyondViewport:false,fromSurface:true});
      fs.writeFileSync(screenshot,Buffer.from(pixels.data,'base64'));
      results.push({...viewport,...measured,screenshot,screenshot_coverage:'initial viewport only',
        passed:measured.no_horizontal_overflow&&measured.all_images_loaded&&measured.images_settled&&measured.document_fonts_status==='loaded'});
    }
    report.passed=results.every(row=>row.passed);report.status=report.passed?'headless_checks_passed':'headless_checks_failed';
  } catch(error) {report.passed=false;report.status='headless_check_error';report.error=String(error);}
  finally {
    if(client){try{await client.send('Browser.close');}catch{}client.close();}
    if(child.exitCode===null)child.kill();stderr.end();
    fs.writeFileSync(path.join(output,'GALLERY_HEADLESS_QA.json'),JSON.stringify(report,null,2)+'\n');
  }
  console.log(JSON.stringify(report,null,2));if(!report.passed)process.exitCode=1;return report;
}
module.exports={parse,underWorkspace,main};
if(require.main===module)main().catch(error=>{console.error(JSON.stringify({status:'failed',error:String(error)}));process.exitCode=1;});
