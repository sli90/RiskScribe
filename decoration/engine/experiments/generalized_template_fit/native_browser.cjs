#!/usr/bin/env node
/* Native surface-reflow SVG export verification in an isolated headless Chromium. */
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');
const {spawnSync} = require('node:child_process');
const {pathToFileURL} = require('node:url');
const crypto = require('node:crypto');

function unionArea(rectangles, canvas) {
  const rects = rectangles.map(r => {
    const a = Array.isArray(r) ? r : [r.x,r.y,r.width,r.height];
    if (a.length !== 4 || !a.every(Number.isFinite) || a[2] < 0 || a[3] < 0) throw new Error('Invalid union rectangle.');
    let [x,y,w,h] = a, right=x+w, bottom=y+h;
    if (canvas) { x=Math.max(0,x); y=Math.max(0,y); right=Math.min(canvas[0],right); bottom=Math.min(canvas[1],bottom); }
    return [x,y,right,bottom];
  }).filter(r => r[2]>r[0] && r[3]>r[1]);
  const xs=[...new Set(rects.flatMap(r=>[r[0],r[2]]))].sort((a,b)=>a-b);
  let area=0;
  for(let i=1;i<xs.length;i++) {
    const left=xs[i-1],right=xs[i];
    const ys=rects.filter(r=>r[0]<right && r[2]>left).map(r=>[r[1],r[3]]).sort((a,b)=>a[0]-b[0]);
    let start=0,end=0,total=0,started=false;
    for(const [a,b] of ys) {
      if(!started){start=a;end=b;started=true;}
      else if(a<=end){end=Math.max(end,b);}
      else {total+=end-start;start=a;end=b;}
    }
    if(started) total+=end-start;
    area+=(right-left)*total;
  }
  return area;
}

function parse(argv) {
  const out={minimumFree:.25,glyphs:true,timeout:60000,maxDimension:6000,maxSvgMb:20};
  for(let i=0;i<argv.length;i++) {
    const k=argv[i];
    if(k==='--no-glyphs') out.glyphs=false;
    else if(k==='--help') out.help=true;
    else if(['--source','--output','--raster','--browser','--components','--registry'].includes(k)) {
      if(!argv[i+1]) throw new Error('Missing argument for '+k);
      out[k.slice(2)]=argv[++i];
    } else if(k==='--minimum-free') out.minimumFree=Number(argv[++i]);
    else if(k==='--max-dimension') out.maxDimension=Number(argv[++i]);
    else if(k==='--max-svg-mb') out.maxSvgMb=Number(argv[++i]);
    else throw new Error('Unknown argument: '+k);
  }
  if(!out.help && (!out.source || !out.output)) throw new Error('--source and --output are required.');
  if(!Number.isFinite(out.minimumFree) || out.minimumFree<0 || out.minimumFree>=1) throw new Error('minimum-free must be in [0,1).');
  if(!Number.isInteger(out.maxDimension)||out.maxDimension<1||out.maxDimension>32000)throw new Error('max-dimension must be an integer in [1,32000].');
  if(!Number.isInteger(out.maxSvgMb)||out.maxSvgMb<1||out.maxSvgMb>256)throw new Error('max-svg-mb must be an integer in [1,256].');
  return out;
}

function browserPath(explicit) {
  const candidates=[explicit,process.env.CHROME_PATH,
    'C:/Program Files/Google/Chrome/Application/chrome.exe',
    'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
    'C:/Program Files/Microsoft/Edge/Application/msedge.exe'];
  if(process.platform!=='win32') candidates.push('/usr/bin/chromium','/usr/bin/chromium-browser','/usr/bin/google-chrome');
  const found=candidates.find(v=>v && fs.existsSync(v));
  if(!found) throw new Error('No installed Chromium browser found; specify --browser.');
  return path.resolve(found);
}

function outputPath(value) {
  const resolved=path.resolve(value),allowed=[path.resolve(__dirname,'../../..')];
  if(!allowed.some(root=>{const relative=path.relative(root,resolved);return relative!== '..'&&!relative.startsWith('..'+path.sep)&&!path.isAbsolute(relative);}))throw new Error('Outputs must stay inside the infographic workspace.');
  fs.mkdirSync(path.dirname(resolved),{recursive:true});
  return resolved;
}

function makeHTML(source,bindings,settings) {
  const encoded=Buffer.from(source,'utf8').toString('base64');
  const payload=JSON.stringify({encoded,bindings,glyphs:settings.glyphs,maxDimension:settings.maxDimension||6000}).replaceAll('<','\\u003c').replaceAll('>','\\u003e');
  return String.raw`<!doctype html><html><meta charset="utf-8"><style>html,body{margin:0;padding:0;overflow:hidden;background:transparent}svg{display:block}#measurement-status{display:none}</style><body><script>
  const input=${payload};
  const emit=result=>{const node=document.createElement('meta');node.name='riskscribe-measurement';node.content=btoa(unescape(encodeURIComponent(JSON.stringify(result))));document.head.appendChild(node);document.title='measurement-ready';document.querySelectorAll('body > script').forEach(script=>script.remove());};
  (async()=>{try {
    const source=new TextDecoder().decode(Uint8Array.from(atob(input.encoded),c=>c.charCodeAt(0)));
    const parsed=new DOMParser().parseFromString(source,'image/svg+xml');
    if(parsed.querySelector('parsererror')) throw Error('SVG XML parser error');
    const svg=parsed.documentElement;
    if(svg.localName!=='svg'||svg.namespaceURI!=='http://www.w3.org/2000/svg')throw Error('Expected SVG namespace root');
    for(const n of [svg,...svg.querySelectorAll('*')]) {
      if(['script','foreignObject','use','animate','animateMotion','animateTransform','set','iframe','audio','video'].includes(n.localName))throw Error('Active SVG element rejected: '+n.localName);
      for(const a of n.attributes) {
        if(/^on/i.test(a.name))throw Error('SVG event rejected');
        if(a.localName==='href' && !a.value.startsWith('#') && !/^data:image\/(png|jpeg|webp);base64,/i.test(a.value))throw Error('External SVG reference rejected');
        for(const m of a.value.matchAll(/url\(\s*['"]?([^)'"\s]+)['"]?\s*\)/gi))if(!m[1].startsWith('#'))throw Error('External SVG style rejected');
      }
      if(n.localName==='style' && /@import|@font-face|url\(/i.test(n.textContent))throw Error('External or unmeasured stylesheet rejected');
    }
    const vb=svg.viewBox.baseVal;
    const width=Number(svg.getAttribute('width')?.replace(/px$/,''))||vb.width;
    const height=Number(svg.getAttribute('height')?.replace(/px$/,''))||vb.height;
    if(!Number.isFinite(width)||!Number.isFinite(height)||width<=0||height<=0||width>input.maxDimension||height>input.maxDimension)throw Error('Invalid or excessive native canvas');
    document.body.style.width=width+'px';document.body.style.height=height+'px';
    svg.setAttribute('width',width);svg.setAttribute('height',height);
    svg.style.width=width+'px';svg.style.height=height+'px';
    document.body.appendChild(document.importNode(svg,true));
    const live=document.body.querySelector('svg');
    await document.fonts.ready;
    await new Promise(resolve=>setTimeout(resolve,75));
    const rootRect=live.getBoundingClientRect();
    const rect=r=>({x:r.x-rootRect.x,y:r.y-rootRect.y,width:r.width,height:r.height});
    const local=n=>{const b=n.getBBox();return {x:b.x,y:b.y,width:b.width,height:b.height};};
    const projected=(n,b)=>{const m=n.getScreenCTM();const points=[[b.x,b.y],[b.x+b.width,b.y],[b.x,b.y+b.height],[b.x+b.width,b.y+b.height]].map(([x,y])=>new DOMPoint(x,y).matrixTransform(m));const xs=points.map(p=>p.x-rootRect.x),ys=points.map(p=>p.y-rootRect.y);return {x:Math.min(...xs),y:Math.min(...ys),width:Math.max(...xs)-Math.min(...xs),height:Math.max(...ys)-Math.min(...ys)};};
    const inside=b=>b.x>=-.5&&b.y>=-.5&&b.x+b.width<=width+.5&&b.y+b.height<=height+.5;
    const fontAvailable=family=>{
      family=family.trim().replace(/^['"]|['"]$/g,'');
      if(/^(serif|sans-serif|monospace|system-ui|cursive|fantasy)$/i.test(family))return true;
      const c=document.createElement('canvas').getContext('2d'),sample='mmmmmmmmlliiWW012345';
      return ['monospace','serif','sans-serif'].some(base=>{c.font='32px '+base;const a=c.measureText(sample).width;c.font='32px "'+family.replaceAll('"','')+'",'+base;return Math.abs(c.measureText(sample).width-a)>.01;});
    };
    // DOM/getBBox text rectangles include font em metrics.  They cannot prove
    // whether actual glyph ink crosses an irregular painted reading surface.
    // Rasterize the complete text node (never letter-shaped sampling holes)
    // with Chromium's own SVG renderer, computed typography and exact CTM.
    const inkStyleProperties=['font-family','font-size','font-weight','font-style','font-stretch','font-variant',
      'font-kerning','font-feature-settings','font-variation-settings','font-optical-sizing','letter-spacing',
      'word-spacing','line-height','text-anchor','dominant-baseline','alignment-baseline','baseline-shift',
      'text-decoration','text-rendering','white-space','direction','unicode-bidi','fill','fill-opacity',
      'fill-rule','stroke','stroke-width','stroke-opacity','stroke-linecap','stroke-linejoin','stroke-miterlimit',
      'stroke-dasharray','stroke-dashoffset','paint-order','vector-effect','opacity','visibility','display'];
    const pixelInkBounds=async(n,bounds)=>{
      const computed=getComputedStyle(n),matrix=n.getScreenCTM();
      const scale=Math.max(Math.hypot(matrix.a,matrix.b),Math.hypot(matrix.c,matrix.d));
      const margin=Math.ceil(Math.max(4,Number.parseFloat(computed.fontSize)*scale+
        (Number.parseFloat(computed.strokeWidth)||0)*scale+4));
      const originX=Math.floor(bounds.x-margin),originY=Math.floor(bounds.y-margin);
      const rasterWidth=Math.ceil(bounds.x+bounds.width+margin)-originX;
      const rasterHeight=Math.ceil(bounds.y+bounds.height+margin)-originY;
      if(rasterWidth<=0||rasterHeight<=0||rasterWidth*rasterHeight>64000000)throw Error('Excessive isolated text raster');
      const ns='http://www.w3.org/2000/svg',isolated=document.createElementNS(ns,'svg');
      isolated.setAttribute('xmlns',ns);isolated.setAttribute('width',rasterWidth);isolated.setAttribute('height',rasterHeight);
      isolated.setAttribute('viewBox',[originX,originY,rasterWidth,rasterHeight].join(' '));
      for(const defs of live.querySelectorAll('defs'))isolated.appendChild(defs.cloneNode(true));
      const wrapper=document.createElementNS(ns,'g');
      wrapper.setAttribute('transform','matrix('+[matrix.a,matrix.b,matrix.c,matrix.d,matrix.e-rootRect.x,matrix.f-rootRect.y].join(' ')+')');
      let ancestorOpacity=1;for(let p=n.parentElement;p&&p!==document;p=p.parentElement)ancestorOpacity*=Number(getComputedStyle(p).opacity)||0;
      wrapper.setAttribute('opacity',ancestorOpacity);
      const clone=n.cloneNode(true),originals=[n,...n.querySelectorAll('*')],copies=[clone,...clone.querySelectorAll('*')];
      for(let index=0;index<originals.length;index++){
        const style=getComputedStyle(originals[index]),copy=copies[index];
        for(const property of inkStyleProperties){const value=style.getPropertyValue(property);if(value)copy.style.setProperty(property,value,'important');}
        // Blend modes change RGB against the page, never glyph alpha coverage.
        copy.style.setProperty('mix-blend-mode','normal','important');
        if(index===0){copy.removeAttribute('transform');copy.style.setProperty('transform','none','important');}
        else for(const property of ['transform','transform-origin','transform-box']){
          const value=style.getPropertyValue(property);if(value)copy.style.setProperty(property,value,'important');
        }
      }
      wrapper.appendChild(clone);isolated.appendChild(wrapper);
      const serialized=new XMLSerializer().serializeToString(isolated),image=new Image();
      image.src='data:image/svg+xml;base64,'+btoa(unescape(encodeURIComponent(serialized)));
      await image.decode();
      const canvas=document.createElement('canvas');canvas.width=rasterWidth;canvas.height=rasterHeight;
      const context=canvas.getContext('2d',{willReadFrequently:true});context.drawImage(image,0,0);
      const pixels=context.getImageData(0,0,rasterWidth,rasterHeight).data;
      let left=rasterWidth,top=rasterHeight,right=-1,bottom=-1,count=0;
      for(let y=0;y<rasterHeight;y++)for(let x=0;x<rasterWidth;x++)if(pixels[(y*rasterWidth+x)*4+3]>0){
        left=Math.min(left,x);top=Math.min(top,y);right=Math.max(right,x);bottom=Math.max(bottom,y);count++;
      }
      if(!count)return {pixel_ink_bounds:null,pixel_ink_pixel_count:0,pixel_ink_error:'Nonempty text has no rendered glyph alpha.'};
      if(left===0||top===0||right===rasterWidth-1||bottom===rasterHeight-1)throw Error('Isolated text ink touches raster guard; bounds could be clipped');
      return {pixel_ink_bounds:{x:originX+left,y:originY+top,width:right-left+1,height:bottom-top+1},
        pixel_ink_pixel_count:count,pixel_ink_alpha_threshold:0,pixel_ink_measurement:'Chromium isolated SVG Image to Canvas; complete text node; exact screen CTM'};
    };
    let glyphBudget=12000;
    const textInfo=async n=>{const s=getComputedStyle(n),m=n.getScreenCTM();let opacity=1;for(let p=n;p&&p!==document;p=p.parentElement)opacity*=Number(getComputedStyle(p).opacity)||0;
      const chars=n.getNumberOfChars();let glyphs=[];const take=input.glyphs?Math.min(chars,glyphBudget):0;glyphBudget-=take;
      for(let i=0;i<take;i++){try{const b=n.getExtentOfChar(i);glyphs.push({index:i,bounds:projected(n,b)});}catch(e){glyphs.push({index:i,error:String(e)});}}
      const family=s.fontFamily.split(',')[0].trim();const bounds=rect(n.getBoundingClientRect());
      let ink;try{ink=await pixelInkBounds(n,bounds);}catch(error){ink={pixel_ink_bounds:null,pixel_ink_error:String(error)};}
      return {text:n.textContent.replace(/\s+/g,' ').trim(),local_bbox:local(n),canvas_bounds:bounds,within_canvas:inside(bounds),
        dom_canvas_bounds:bounds,dom_within_canvas:inside(bounds),...ink,pixel_ink_within_canvas:ink.pixel_ink_bounds?inside(ink.pixel_ink_bounds):false,
        normal_alpha_backed_label:n.getAttribute('data-backed-label')==='true'&&n.getAttribute('data-fixed-ink')==='true',
        font_family:s.fontFamily,font_size_css:Number.parseFloat(s.fontSize),font_weight:s.fontWeight,
        font_check:document.fonts.check(s.fontWeight+' '+s.fontSize+' '+s.fontFamily,n.textContent),declared_primary_font_available:fontAvailable(family),
        effective_font_pixels_x:Number.parseFloat(s.fontSize)*Math.hypot(m.a,m.b),effective_font_pixels_y:Number.parseFloat(s.fontSize)*Math.hypot(m.c,m.d),
        fill:s.fill,fill_opacity:Number(s.fillOpacity),combined_opacity:opacity,stroke:s.stroke,stroke_width:s.strokeWidth,
        character_count:chars,glyph_extents:glyphs,glyph_extents_truncated:input.glyphs&&take<chars};};
    const owner=live.querySelector('#renderer-owned-content')||live.querySelector('#native-verified-content');
    if(!owner)throw Error('No renderer-owned content group');
    const leafBounds=n=>{
      const leaves=[...(n.matches('text,path,rect,circle,ellipse,line,polyline,polygon,image')?[n]:[]),...n.querySelectorAll('text,path,rect,circle,ellipse,line,polyline,polygon,image')]
        .filter(v=>!v.closest('defs,clipPath,mask,pattern,marker') && getComputedStyle(v).display!=='none' && getComputedStyle(v).visibility!=='hidden');
      const boxes=leaves.map(v=>rect(v.getBoundingClientRect())).filter(b=>b.width>0||b.height>0);
      if(!boxes.length)return rect(n.getBoundingClientRect());
      const left=Math.min(...boxes.map(b=>b.x)),top=Math.min(...boxes.map(b=>b.y)),right=Math.max(...boxes.map(b=>b.x+b.width)),bottom=Math.max(...boxes.map(b=>b.y+b.height));
      return {x:left,y:top,width:right-left,height:bottom-top};
    };
    const components=[];
    for(const [index,n] of [...owner.children].entries()){
      if(['defs','style','metadata','title','desc'].includes(n.localName)||!n.getBBox)continue;
      const chart=n.hasAttribute('data-chart')?n:n.querySelector('[data-chart]');
      const target=chart?.getAttribute('data-target')||null;
      const mapped=input.bindings.byIndex[String(index)]||input.bindings.byTarget[target];
      const id=n.getAttribute('data-binding-id')||n.getAttribute('data-component')||mapped||n.id||(target?'target:'+target:'fragment_'+index);
      const rawClient=rect(n.getBoundingClientRect()),bounds=leafBounds(n),bbox=local(n),style=getComputedStyle(n);
      if(bounds.width===0&&bounds.height===0)continue;
      const textNodes=[];
      // Bound isolated raster memory even for templates with many labels.
      for(const text of [...n.querySelectorAll('text'),...(n.localName==='text'?[n]:[])])textNodes.push(await textInfo(text));
      components.push({id,native_fragment_index:index,tag:n.localName,local_bbox:bbox,transformed_bbox:projected(n,bbox),raw_group_client_bounds:rawClient,canvas_bounds:bounds,within_canvas:inside(bounds),
        primitive_counts:Object.fromEntries(['path','rect','circle','ellipse','line','polyline','polygon','image'].map(tag=>[tag,n.querySelectorAll(tag).length+(n.localName===tag?1:0)])),
        visible:style.display!=='none'&&style.visibility!=='hidden'&&Number(style.opacity)>0,
        chart_type:chart?.getAttribute('data-chart')||null,data_target:target,
        text_nodes:textNodes,
        marks:[...n.querySelectorAll('[data-record-index],[data-observation-index]'),...((n.hasAttribute('data-record-index')||n.hasAttribute('data-observation-index'))?[n]:[])].map(mark=>{const s=getComputedStyle(mark);return {record_index:mark.getAttribute('data-record-index')??mark.getAttribute('data-observation-index'),immutable_value:mark.getAttribute('data-immutable-value')??mark.getAttribute('data-observation-sha256'),canvas_bounds:rect(mark.getBoundingClientRect()),tag:mark.localName,fill:s.fill,stroke:s.stroke,fill_opacity:Number(s.fillOpacity),opacity:Number(s.opacity)};})});
    }
    const texts=components.flatMap(c=>c.text_nodes);
    emit({schema:'riskscribe.headless_svg_geometry.v1',status:'measured',canvas:[width,height],viewbox:[vb.x,vb.y,vb.width,vb.height],
      browser_user_agent:navigator.userAgent,document_fonts_status:document.fonts.status,viewport_css:[innerWidth,innerHeight],root_client_bounds:rect(rootRect),
      owner_canvas_matrix:(()=>{const m=owner.getScreenCTM();return [m.a,m.b,m.c,m.d,m.e-rootRect.x,m.f-rootRect.y];})(),
      components,text_node_count:texts.length,native_mark_count:components.reduce((v,c)=>v+c.marks.length,0),
      font_warnings:texts.filter(t=>!t.declared_primary_font_available||!t.font_check).map(t=>({text:t.text,font_family:t.font_family,font_check:t.font_check,declared_primary_font_available:t.declared_primary_font_available})),
      out_of_canvas_components:components.filter(c=>!c.within_canvas).map(c=>c.id),
      out_of_canvas_text:texts.filter(t=>!t.within_canvas).map(t=>t.text),
      geometry_note:'DOM bounds and character extents retain font em metrics. pixel_ink_bounds independently rasterize each complete text node through Chromium SVG Image/Canvas with exact computed fonts and CTM; actual ink, not em overhang, drives painted-surface text boundary validation. Whole-component regions remain the density/support authority, never glyph holes.'});
  }catch(error){emit({status:'error',error:String(error),stack:error.stack});}})();
  </script></body></html>`;
}

function main(argv=process.argv.slice(2)) {
  const args=parse(argv);
  if(args.help){console.log('node measure_svg.cjs --source source.svg --output geometry.json [--components components.json] [--registry immutable_registry.json] [--raster foreground.png] [--browser chrome.exe] [--minimum-free .25] [--max-dimension 6000] [--max-svg-mb 20] [--no-glyphs]');return;}
  const output=outputPath(args.output),sourcePath=path.resolve(args.source);
  if(fs.existsSync(output))throw new Error('Measurement output exists; use a new output path.');
  const source=fs.readFileSync(sourcePath,'utf8');
  if(Buffer.byteLength(source)>args.maxSvgMb*1000000)throw new Error('SVG exceeds '+args.maxSvgMb+' MB.');
  if(/<!DOCTYPE|<!ENTITY|<\?xml-stylesheet/i.test(source))throw new Error('DTD, entities and external stylesheets are rejected.');
  const bindings={byIndex:{},byTarget:{}};
  if(args.components){const value=JSON.parse(fs.readFileSync(args.components,'utf8'));for(const c of value.components||[]){if(Number.isInteger(c.native_fragment_index))bindings.byIndex[String(c.native_fragment_index)]=c.id;}}
  if(args.registry){const value=JSON.parse(fs.readFileSync(args.registry,'utf8'));for(const b of value.content_bindings||[]){for(const target of (b.content_payload&&b.content_payload.source_targets)||[])bindings.byTarget[target]=b.binding_id;}}
  const tmpRoot=path.join(__dirname,'tmp');fs.mkdirSync(tmpRoot,{recursive:true});
  const temp=fs.mkdtempSync(path.join(tmpRoot,'measure-'));
  const profile=path.join(temp,'profile');const htmlPath=path.join(temp,'measure.html');
  fs.writeFileSync(htmlPath,makeHTML(source,bindings,args),'utf8');
  const vb=source.match(/viewBox\s*=\s*['"]([^'"]+)['"]/i)?.[1]?.trim().split(/[\s,]+/).map(Number);
  if(!vb||vb.length!==4||vb.some(v=>!Number.isFinite(v)))throw new Error('Native SVG viewBox required.');
  const w=Math.ceil(vb[2]),h=Math.ceil(vb[3]);
  const exe=browserPath(args.browser);
  const command=['--headless=new','--disable-gpu','--no-first-run','--no-default-browser-check','--disable-extensions','--disable-sync','--disable-background-networking','--disable-component-update','--disable-breakpad','--hide-scrollbars','--force-device-scale-factor=1','--default-background-color=00000000','--run-all-compositor-stages-before-draw','--virtual-time-budget=2500','--user-data-dir='+profile,'--window-size='+w+','+h];
  let raster=null;
  if(args.raster){raster=outputPath(args.raster);if(fs.existsSync(raster))throw new Error('Raster output exists; use a new path.');command.push('--screenshot='+raster);}
  command.push('--dump-dom',pathToFileURL(htmlPath).href);
  const proc=spawnSync(exe,command,{encoding:'utf8',timeout:args.timeout,windowsHide:true,maxBuffer:50*1024*1024});
  fs.writeFileSync(path.join(temp,'browser.stderr.log'),proc.stderr||'','utf8');
  fs.writeFileSync(path.join(temp,'browser.stdout.html'),proc.stdout||'','utf8');
  if(proc.error)throw new Error('Headless browser failed: '+proc.error.message+'. Diagnostics retained in '+temp);
  const match=(proc.stdout||'').match(/<meta name="riskscribe-measurement" content="([A-Za-z0-9+/=]+)"/);
  if(!match)throw new Error('Headless measurement did not complete: '+(proc.error?.message||'browser exit '+proc.status)+'. Diagnostics retained in '+temp);
  const result=JSON.parse(Buffer.from(match[1],'base64').toString('utf8'));
  result.browser_binary=exe;result.source_svg=sourcePath;result.diagnostic_directory=temp;
  result.source_svg_sha256=crypto.createHash('sha256').update(fs.readFileSync(sourcePath)).digest('hex');
  result.measurement_implementation_sha256=crypto.createHash('sha256').update(fs.readFileSync(__filename)).digest('hex');
  if(result.status==='error'){fs.writeFileSync(output,JSON.stringify(result,null,2)+'\n');throw new Error(result.error);}
  const rectangles=result.components.filter(c=>c.visible).map(c=>c.canvas_bounds);
  result.occupied_component_union_area=unionArea(rectangles,result.canvas);
  result.empty_canvas_fraction=1-result.occupied_component_union_area/(result.canvas[0]*result.canvas[1]);
  result.minimum_empty_canvas_fraction=args.minimumFree;
  result.breathing_capacity_status=result.empty_canvas_fraction+1e-9>=args.minimumFree?'passed':'infeasible';
  result.empty_area_note='Unoccupied area outside the union of measured complete component bounds; not a claim that the generated artwork is visually empty there.';
  result.geometry_status=result.out_of_canvas_components.length||result.out_of_canvas_text.length?'out_of_canvas':'within_canvas';
  result.raster_path=raster;result.user_browser_profile_used=false;result.chrome_started_headless=true;
  if(raster){
    const header=fs.readFileSync(raster);
    if(header.toString('hex',0,8)!=='89504e470d0a1a0a')throw new Error('Browser screenshot is not PNG.');
    result.raster_canvas_pixels=[header.readUInt32BE(16),header.readUInt32BE(20)];
    result.raster_has_alpha=[4,6].includes(header[25]);
    result.raster_matches_native_canvas=result.raster_canvas_pixels.every((v,i)=>v===result.canvas[i]);
    if(!result.raster_matches_native_canvas)throw new Error('Browser screenshot did not preserve the native canvas.');
  }
  fs.writeFileSync(output,JSON.stringify(result,null,2)+'\n','utf8');
  console.log(JSON.stringify({status:result.status,canvas:result.canvas,components:result.components.length,text_nodes:result.text_node_count,marks:result.native_mark_count,empty_canvas_fraction:result.empty_canvas_fraction,breathing_capacity_status:result.breathing_capacity_status,geometry_status:result.geometry_status,font_warnings:result.font_warnings.length,output,raster}));
}

module.exports={unionArea,parse,makeHTML};
if(require.main===module){try{main();}catch(error){console.error(JSON.stringify({status:'failed',error:String(error)}));process.exitCode=1;}}
