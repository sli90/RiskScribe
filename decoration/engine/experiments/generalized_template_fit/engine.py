"""Template-independent measured composition; no inference or template-ID rules."""
from __future__ import annotations

import base64
from collections import Counter
from copy import deepcopy
from dataclasses import dataclass, field
from functools import lru_cache
import hashlib
import io
import json
import math
from pathlib import Path
import re
import xml.etree.ElementTree as ET

import cairosvg
from defusedxml import ElementTree as SafeET
import numpy as np
from PIL import Image, ImageFont
from scipy.optimize import Bounds, LinearConstraint, milp
from scipy.sparse import coo_matrix
from scipy.ndimage import uniform_filter, maximum_filter

NS='http://www.w3.org/2000/svg'
ET.register_namespace('',NS)


def el(name,attrs=None,text=None):
    n=ET.Element('{'+NS+'}'+name,{k:str(v) for k,v in (attrs or {}).items()})
    n.text=text
    return n


def tag(n): return n.tag.split('}')[-1]
def norm(s): return ' '.join(s.split())
def raw(n): return ET.tostring(n,encoding='utf-8')
def sha(b): return hashlib.sha256(b).hexdigest()
def canonical(v): return json.dumps(v,sort_keys=True,ensure_ascii=False,allow_nan=False).encode()
def write(p,v): Path(p).write_text(json.dumps(v,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
def read(p): return json.loads(Path(p).read_text(encoding='utf-8'))


def raster(n,w,h):
    return Image.open(io.BytesIO(cairosvg.svg2png(bytestring=raw(n),output_width=w,output_height=h))).convert('RGBA')


def canvas(w,h): return el('svg',dict(width=w,height=h,viewBox=f'0 0 {w} {h}'))


def canvas_with(node,w,h):
    root=canvas(w,h);root.append(node);return root


@lru_cache(maxsize=512)
def font(family,size,bold=False):
    names={'Georgia':('georgia.ttf','georgiab.ttf'),'Segoe UI':('segoeui.ttf','segoeuib.ttf'),
           'Palatino Linotype':('pala.ttf','palab.ttf'),'Trebuchet MS':('trebuc.ttf','trebucbd.ttf')}
    if family not in names: raise ValueError('Unmeasured font family.')
    return ImageFont.truetype(str(Path('C:/Windows/Fonts')/names[family][bool(bold)]),int(size))


def wrap(s,face,width):
    lines=[]; line=''
    for word in s.split():
        if face.getlength(word)>width: return None
        candidate=(line+' '+word).strip()
        if line and face.getlength(candidate)>width:
            lines.append(line); line=word
        else: line=candidate
    return lines+[line] if line else lines


def rich_ranges(text,phrases):
    result=[]
    for phrase in phrases:
        start=text.find(phrase)
        if start>=0: result.append([start,start+len(phrase)])
    merged=[]
    for start,end in sorted(result):
        if merged and start<=merged[-1][1]: merged[-1][1]=max(end,merged[-1][1])
        else: merged.append([start,end])
    return merged


def rich_wrap(text,face,bold_face,width,ranges):
    lines=[]; line=''; used=0.
    for match in re.finditer(r'\S+',text):
        cuts=sorted({match.start(),match.end(),*[v for pair in ranges for v in pair if match.start()<v<match.end()]})
        advance=sum((bold_face if any(a<=left<b for a,b in ranges) else face).getlength(text[left:right]) for left,right in zip(cuts,cuts[1:]))
        if advance>width: return None
        gap=face.getlength(' ') if line else 0
        if line and used+gap+advance>width: lines.append(line); line=''; used=0.; gap=0
        line+=((' ' if line else '')+match.group()); used+=gap+advance
    return lines+[line] if line else lines


def rich_span(parent,line,start,ranges,suffix):
    parent.text=''; consumed=0
    for a,b in ranges:
        left,right=max(0,a-start),min(len(line),b-start)
        if left>=right: continue
        if len(parent): parent[-1].tail=(parent[-1].tail or '')+line[consumed:left]
        else: parent.text+=line[consumed:left]
        parent.append(el('tspan',{'font-weight':700},line[left:right])); consumed=right
    tail=line[consumed:]+suffix
    if len(parent): parent[-1].tail=tail
    else: parent.text+=tail


def light(rgb):
    a=np.asarray(rgb,dtype=float)/255
    a=np.where(a<=.04045,a/12.92,((a+.055)/1.055)**2.4)
    return a@np.array([.2126,.7152,.0722])


@dataclass
class Component:
    id: str
    role: str
    box: list
    paragraphs: list
    native: ET.Element
    chart: dict|None=None
    native_box: list|None=None


@dataclass
class Source:
    path: Path
    digest: str
    width: int
    height: int
    components: list
    registry_hash: str|None
    scaffold_hash: str|None=None
    source_checks: list=field(default_factory=list)


def isolate(root,owner,child):
    result=el('svg',dict(root.attrib))
    for n in root.iter():
        if tag(n) in {'defs','style'}: result.append(deepcopy(n))
    parents={c:p for p in root.iter() for c in p}; chain=[]; p=owner
    while p is not root: chain.append(p); p=parents[p]
    dest=result
    for p in reversed(chain):
        attrs=dict(p.attrib); attrs.pop('id',None)
        dest=ET.SubElement(dest,p.tag,attrs)
    payload=deepcopy(child)
    def strip(n):
        for c in list(n):
            if c.get('data-authority')=='mutable-decoration': n.remove(c)
            else: strip(c)
    strip(payload); dest.append(payload)
    return result


def visible_payload(node):
    """Definitions describe clipping/paint, not informative media in a block."""
    if tag(node) in {'defs','style','clipPath','mask','pattern','title','desc','metadata'}: return
    yield node
    for child in node: yield from visible_payload(child)


def protect_backed_labels(native,width,height):
    """Native data marks, unlike artwork, own the background of these labels."""
    texts=[n for n in native.iter() if tag(n)=='text']
    if not texts: return
    ground=np.asarray(raster(no_text(native),width,height))
    luminance=light(ground[...,:3]);opaque=ground[...,3]>250
    parents={child:parent for parent in native.iter() for child in parent}
    for node in texts:
        isolated=isolate(native,parents[node],node)
        mask=np.asarray(raster(isolated,width,height).getchannel('A'))>180
        if not mask.any() or np.mean(opaque[mask]&(luminance[mask]<.8))<.99: continue
        samples=luminance[mask];choices=[]
        for ink in ('#000000','#FFFFFF','#132126','#F7FAF8'):
            value=float(light([int(ink[i:i+2],16) for i in (1,3,5)]))
            ratio=(np.maximum(samples,value)+.05)/(np.minimum(samples,value)+.05)
            choices.append((float(np.mean(ratio>=4.5)),ink))
        fraction,ink=max(choices)
        if fraction<.99: continue
        node.set('data-fixed-ink','true');node.set('data-backed-label','true');node.set('fill',ink)


def load_source(path,registry=None,scaffold=None):
    path=Path(path).resolve(); data=path.read_bytes()
    if len(data)>20_000_000: raise ValueError('Source exceeds 20 MB.')
    root=SafeET.fromstring(data)
    for n in root.iter():
        if tag(n) in {'script','foreignObject','use','animate','set'}: raise ValueError('Active SVG rejected.')
        if tag(n)=='style' and re.search(r'@import|url\(',n.text or '',re.I): raise ValueError('External stylesheet rejected.')
        for k,v in n.attrib.items():
            if k.lower().startswith('on') or (k.split('}')[-1]=='href' and not (v.startswith('#') or re.match(r'^data:image/(png|jpeg|webp);base64,',v))):
                raise ValueError('External SVG resource rejected.')
            if re.search(r'url\(\s*[\'\"]?(?!#)',v,re.I): raise ValueError('External SVG style rejected.')
    vb=list(map(float,root.get('viewBox','').split()))
    if len(vb)!=4 or not all(math.isfinite(v) for v in vb) or min(vb[2:])<=0: raise ValueError('Invalid viewBox.')
    w,h=round(vb[2]),round(vb[3])
    if max(w,h)>2400: raise ValueError('Explicit canvas scaling is needed above 2400 pixels.')
    owners=[n for n in root.iter() if n.get('id')=='renderer-owned-content']
    if len(owners)!=1: raise ValueError('One renderer-owned content layer is required.')
    owner=owners[0]; reg=read(registry) if registry else {}; scaffold_data=read(scaffold) if scaffold else {}
    bindings={b['binding_id']:b for b in reg.get('content_bindings',scaffold_data.get('content_bindings',[]))}
    anchor_bindings={b['binding_id']:b for b in scaffold_data.get('content_bindings',[])}
    components=[]; source_checks=[]
    for index,child in enumerate(owner):
        if tag(child) in {'defs','title','desc','metadata'}: continue
        if child.get('data-authority')=='mutable-decoration': continue
        native=isolate(root,owner,child)
        bounds=raster(native,w,h).getchannel('A').getbbox()
        if not bounds: continue
        charts=[n for n in child.iter() if n.get('data-chart')]
        binding_id=child.get('data-binding-id')
        if charts and not binding_id:
            target=charts[0].get('data-target')
            matches=[b for b in bindings.values() if isinstance(b.get('content_payload'),dict)
                     and target in b['content_payload'].get('source_targets',[])] if bindings else []
            binding_id=matches[0]['binding_id'] if len(matches)==1 else f'chart_{index}'
        identity=binding_id or f'component_{index}'
        meta=bindings.get(identity,{})
        block=meta.get('block_type','')
        if charts: role='chart'
        elif block=='headline' or 'headline' in identity: role='title'
        elif block=='kpi' or 'kpi' in identity: role='kpi'
        elif block in {'checklist','action'} or any(v in identity for v in ('guidance','action','checklist')): role='guidance'
        elif block=='footer' or any(v in identity for v in ('source','footer')): role='source'
        else: role='body'
        paragraphs=[dict(id=f'{identity}:p{i}',text=norm(' '.join(n.itertext())),bold=n.get('font-weight') in {'700','800','bold'})
            for i,n in enumerate(n for n in native.iter() if tag(n)=='text') if norm(' '.join(n.itertext()))]
        if not charts and isinstance(meta.get('content_payload'),str):
            if norm(' '.join(row['text'] for row in paragraphs))!=norm(meta['content_payload']):
                raise ValueError('Source wording differs from its canonical binding: '+identity)
            source_checks.append(dict(component_id=identity,check='canonical_text_binding',passed=True))
        chart=None
        if charts:
            node=charts[0]; texts=[norm(' '.join(n.itertext())) for n in child.iter() if tag(n)=='text']
            records=reg.get('data_targets',{}).get(node.get('data-target'),{}).get('records',[])
            chart=dict(kind=node.get('data-chart') if len(charts)==1 else 'native-composite',target=node.get('data-target'),records=records,
                       records_sha256=sha(canonical(records)),strings=texts)
            if chart['kind']=='treemap':
                for chart_node in (n for n in native.iter() if n.get('data-chart')=='treemap'):
                    first=next((n for n in chart_node if tag(n)=='rect'),None)
                    if first is not None and not first.get('data-chart-style') and first.get('data-record-index') is None:
                        first.set('data-native-surface','chart-container')
            if chart['kind'] not in {'line','bubble','horizontal-bar'}: protect_backed_labels(native,w,h)
            if chart['kind'] in {'line','bubble'} and records:
                from chart_reflow import archived_context
                chart['reflow_context']=archived_context(path,identity,meta,chart)
            marks=[n for n in node if n.get('data-record-index') is not None]
            if chart['kind']=='horizontal-bar':
                count=len(marks)
                if not count or len(texts)!=6+2*count or records and len(records)!=count:
                    raise ValueError('Unrecognized native Horizontal Bar structure; no data is guessed.')
                labels,values=texts[6::2],texts[7::2]
                chart.update(headers=texts[:3],ticks=texts[3:6],labels=labels,values=values,colors=[m.get('fill') for m in marks])
                # Reuse the existing chart pipeline's field selection, not a template/topic rule.
                import sys
                core=Path(__file__).resolve().parents[2]/'vendor'
                if str(core) not in sys.path: sys.path.insert(0,str(core))
                from clearvis.phase4_charts import value_key, label_key, format_number, unit_for_field
                if not records: raise ValueError('Bar reflow requires the canonical records.')
                value_field=value_key(records,'horizontal bar')
                chart['value_field']=value_field
                numbers=[float(r[value_field]) for r in records]
                label_field=label_key(records)
                expected_labels=[]
                for i,row in enumerate(records):
                    label=row.get(label_field)
                    if label is None or not str(label).strip():
                        label=next((row.get(k) for k in ('theme','category','series','county') if row.get(k) is not None and str(row.get(k)).strip()),f'Record {i+1}')
                    expected_labels.append(str(label))
                if labels!=expected_labels: raise ValueError('Displayed bar labels differ from canonical records.')
                unit='' if value_field=='percentile' else unit_for_field(value_field)
                if values != [f'{format_number(v,4)}{unit}' for v in numbers]:
                    raise ValueError('Displayed bar values differ from canonical records/formatting.')
                domain=[float(v.replace(',','')) for v in chart['ticks']]
                if any(not math.isfinite(v) or v<min(domain) or v>max(domain) for v in numbers): raise ValueError('A bar value is outside its original domain.')
                chart['numbers']=numbers; chart['domain']=[min(domain),max(domain)]
                source_checks.append(dict(component_id=identity,check='canonical_bar_values_labels_and_record_count',passed=True))
        if not chart and any(tag(n) not in {'svg','g','text','tspan'} for n in visible_payload(native)):
            role='media'
        native_box=[bounds[0],bounds[1],bounds[2]-bounds[0],bounds[3]-bounds[1]]
        anchor=native_box
        if scaffold:
            region=(anchor_bindings.get(identity,{}).get('region') or {}).get('bbox_norm')
            if not region: raise ValueError('Scaffold is missing a bound region for '+identity)
            coords=[float(region[k]) for k in ('x1','y1','x2','y2')]
            if not all(math.isfinite(v) and 0<=v<=1 for v in coords) or coords[2]<=coords[0] or coords[3]<=coords[1]: raise ValueError('Invalid normalized scaffold region.')
            anchor=[coords[0]*w,coords[1]*h,(coords[2]-coords[0])*w,(coords[3]-coords[1])*h]
        components.append(Component(identity,role,anchor,paragraphs,native,chart,native_box))
    # The renderer keeps selected-layout illustration slots outside its text
    # owner. Preserve those exact assets, but never copy the old design plate.
    parents={c:n for n in root.iter() for c in n}
    for index,node in enumerate(n for n in root.iter() if n.get('data-generated-asset')=='layoutbank-image-slot'):
        ancestor=parents.get(node); inside=False
        while ancestor is not None:
            if ancestor is owner: inside=True; break
            ancestor=parents.get(ancestor)
        if inside: continue
        native=isolate(root,parents[node],node)
        bounds=raster(native,w,h).getchannel('A').getbbox()
        if not bounds: continue
        box=[bounds[0],bounds[1],bounds[2]-bounds[0],bounds[3]-bounds[1]]
        components.append(Component(f'layout_media_{index}','media',box,[],native,None,box))
    if not components or len({c.id for c in components})!=len(components): raise ValueError('Empty or duplicate components.')
    return Source(path,sha(data),w,h,components,sha(Path(registry).read_bytes()) if registry else None,
                  sha(Path(scaffold).read_bytes()) if scaffold else None,source_checks)


def envelope(c,s,p):
    x,y,w,h=c.box; e=p['envelope_fraction']
    a,b=max(0,x-e*s.width),max(0,y-e*s.height)
    return [a,b,min(s.width,x+w+e*s.width)-a,min(s.height,y+h+e*s.height)-b]


def relation(a,b):
    x,y,w,h=a.box; u,v,j,k=b.box
    col=max(0,min(x+w,u+j)-max(x,u))/min(w,j)
    row=max(0,min(y+h,v+k)-max(y,v))/min(h,k)
    if col>=.35:
        if y+h<=v+1: return 'above'
        if v+k<=y+1: return 'below'
    if row>=.35:
        if x+w<=u+1: return 'left'
        if u+j<=x+1: return 'right'
    return None


def text_block(c,width,p,scale=1.,styles=None):
    styles=styles or {}; display=styles.get('display_font',p['preferred_fonts']['display']); body=styles.get('body_font',p['preferred_fonts']['body'])
    group=el('g',{'data-component':c.id}); cursor=3.; minimum=p['font_minimums']; preferred=p['font_preferred']
    paired={}
    if c.role=='guidance':
        for i,row in enumerate(c.paragraphs[:-1]):
            if re.fullmatch(r'\d{1,3}',row['text']) and len(c.paragraphs[i+1]['text'])>20: paired[i+1]=i
    numbers=set(paired.values()); sizes=[]
    numeric_kpi=next((i for i,row in enumerate(c.paragraphs)
        if re.match(r'^[+-]?\d[\d,.]*(?:\s|%|[A-Za-z]|$)',row['text']) and len(row['text'].split())<=5),0)
    for i,row in enumerate(c.paragraphs):
        if i in numbers: continue
        role='title' if c.role=='title' else 'kpi' if c.role=='kpi' and i==numeric_kpi else 'source' if c.role=='source' else 'body'
        size=max(minimum[role],round(preferred[role]*scale*styles.get('scale',1.)))
        heading=(c.role=='title' and i==0) or (c.role=='kpi' and i==numeric_kpi) or (c.role=='guidance' and i==0)
        family=display if heading else body
        face=font(family,size,heading or row['bold']); gutter=18 if i in paired else 0
        phrases=[r['phrase'] for r in styles.get('emphasis',[]) if r['paragraph_id']==row['id']]
        ranges=rich_ranges(row['text'],phrases)
        lines=rich_wrap(row['text'],face,font(family,size,True),width-6-gutter,ranges) if ranges else wrap(row['text'],face,width-6-gutter)
        if not lines: return None
        bounds=[face.getbbox(line,anchor='ls') for line in lines]
        asc=-min(b[1] for b in bounds); step=max(size*p['line_height'],max(b[3]-b[1] for b in bounds)+2)
        if i in paired:
            number=c.paragraphs[paired[i]]
            group.append(el('text',{'data-source-text-id':number['id'],'font-family':body,'font-size':size,'font-weight':400,'x':3,'y':cursor+asc},number['text']))
        text=el('text',{'data-source-text-id':row['id'],'font-family':family,'font-size':size,'font-weight':700 if heading or row['bold'] else 400})
        offset=0
        for j,line in enumerate(lines):
            span=el('tspan',dict(x=3+gutter,y=cursor+asc+j*step))
            rich_span(span,line,offset,ranges,' ' if j<len(lines)-1 else '')
            text.append(span); offset+=len(line)+1
        group.append(text)
        cursor+=asc+(len(lines)-1)*step+max(b[3] for b in bounds)+p['paragraph_gap']
        sizes.append(size)
    height=math.ceil(cursor-p['paragraph_gap']+3)
    motif=styles.get('motif','none')
    if motif!='none' and c.role!='source':
        color=styles.get('accent','#47665d'); y=height+5; length=min(width*.32,110)
        if motif=='swoosh': node=el('path',{'d':f'M 3 {y} Q {length*.45} {y-4} {length} {y}', 'stroke':color,'fill':'none','stroke-width':1.6})
        else: node=el('line',dict(x1=3,x2=length,y1=y,y2=y,stroke=color,**{'stroke-width':1.6}))
        node.set('data-authority','mutable-decoration'); group.append(node); height+=11
    return group,height,sum(sizes)/max(1,len(sizes))


def bar_block(c,width,p,scale=1.,styles=None):
    q=c.chart; group=el('g',{'data-component':c.id,'data-chart':q['kind'],'data-target':q['target'],
        'data-records-sha256':q['records_sha256']})
    body=(styles or {}).get('body_font',p['preferred_fonts']['body']); display=(styles or {}).get('display_font',p['preferred_fonts']['display'])
    size=max(p['font_minimums']['chart'],round(p['font_preferred']['chart']*scale)); cursor=5.
    def block(text,sz,family,bold=False):
        nonlocal cursor
        face=font(family,sz,bold); lines=wrap(text,face,width-12)
        if not lines: return False
        top=-min(face.getbbox(l,anchor='ls')[1] for l in lines); step=sz*1.17
        node=el('text',{'font-family':family,'font-size':sz,'font-weight':700 if bold else 400})
        for i,line in enumerate(lines): node.append(el('tspan',dict(x=6,y=cursor+top+i*step),line+(' ' if i<len(lines)-1 else '')))
        group.append(node); cursor+=top+(len(lines)-1)*step+max(face.getbbox(l,anchor='ls')[3] for l in lines)+5
        return True
    for i,text in enumerate(q['headers']):
        if not block(text,18 if i==0 else 10,display if i==0 else body,i==0): return None
    face=font(body,size); label_width=max(face.getlength(v) for v in q['labels'])+8
    value_width=max(font(body,10).getlength(v) for v in q['values'])+8
    plot_x=label_width+10; plot_w=width-plot_x-value_width-12
    if plot_w<90: return None
    row_h=max(size*1.2,max(face.getbbox(l,anchor='ls')[3]-face.getbbox(l,anchor='ls')[1] for l in q['labels'])+3)
    plot_top=cursor+3; plot_bottom=plot_top+len(q['labels'])*row_h; lo,hi=q['domain']
    for key,value in zip(('x','y','width','height'),(plot_x,plot_top,plot_w,plot_bottom-plot_top)):
        group.set('data-plot-'+key,str(value))
    for tick in q['ticks']:
        px=plot_x+(float(tick)-lo)/(hi-lo)*plot_w
        group.append(el('line',dict(x1=px,x2=px,y1=plot_top,y2=plot_bottom,stroke='#82958c',**{'stroke-width':.7,'stroke-opacity':.4})))
        group.append(el('text',{'font-family':body,'font-size':10,'x':px,'y':plot_bottom+13,'text-anchor':'middle'},tick))
    for i,(label,value,number,color,record) in enumerate(zip(q['labels'],q['values'],q['numbers'],q['colors'],q['records'])):
        cy=plot_top+(i+.5)*row_h
        group.append(el('text',{'font-family':body,'font-size':size,'x':plot_x-7,'y':cy+size*.32,'text-anchor':'end'},label))
        zero=plot_x+(0-lo)/(hi-lo)*plot_w; end=plot_x+(number-lo)/(hi-lo)*plot_w
        mark=el('rect',{'x':min(zero,end),'y':cy-row_h*.31,'width':abs(end-zero),'height':row_h*.62,
            'rx':1,'fill':color,'data-record-index':i,'data-record-sha256':sha(canonical(record)),
            'data-immutable-value':repr(number),'data-domain-min':lo,'data-domain-max':hi,'data-plot-width':plot_w})
        mark.append(el('title',text=json.dumps(record,ensure_ascii=False,sort_keys=True))); group.append(mark)
        group.append(el('text',{'font-family':body,'font-size':10,'x':plot_x+plot_w+8,'y':cy+3.2},value))
    return group,math.ceil(plot_bottom+20),float(size)


def native_block(c,width,s,p,styles=None):
    original=c.native_box or c.box
    scale=width/original[2]; height=original[3]*scale
    texts=[n for n in c.native.iter() if tag(n)=='text']
    sizes=[size*scale for size in native_font_sizes(raw(c.native),s.width,s.height)] if texts else []
    if sizes and min(sizes)<p['font_minimums']['chart']-.1: return None
    native=deepcopy(c.native); vb=list(map(float,native.get('viewBox').split()))
    if c.role=='media':
        for node,row in zip((n for n in native.iter() if tag(n)=='text'),c.paragraphs):
            node.set('data-source-text-id',row['id'])
    for node in native.iter():
        if node.get('data-chart-style') in {'plot-tinted','plot-paper'} and node.get('data-record-index') is None:
            node.set('fill','none'); node.set('stroke','none')
        if node.get('data-native-surface')=='chart-container':
            node.set('fill','none');node.set('stroke','none')
    x,y,w,h=original
    native.set('viewBox',f'{vb[0]+x} {vb[1]+y} {w} {h}')
    native.set('x','0'); native.set('y','0'); native.set('width',str(width)); native.set('height',str(height))
    group=el('g',{'data-component':c.id}); group.append(native)
    return group,math.ceil(height),min(sizes or [12])


@lru_cache(maxsize=64)
def native_font_sizes(data,width,height):
    """Measure physical font sizes with CairoSVG's viewport/transform engine."""
    from cairosvg.parser import Tree
    from cairosvg.surface import PNGSurface
    from cairosvg.helpers import size,transform
    measured_sizes=[]
    class MeasuredSurface(PNGSurface):
        def draw(self,node):
            if node.tag=='text':
                old_size=self.font_size
                resolved=size(self,node.get('font-size','12pt'))
                self.context.save();self.font_size=resolved
                try:
                    transform(self,node.get('transform'),transform_origin=node.get('transform-origin'))
                    matrix=self.context.get_matrix()
                    smallest=np.linalg.svd(np.array([[matrix.xx,matrix.xy],[matrix.yx,matrix.yy]]),compute_uv=False)[-1]
                    measured_sizes.append(float(resolved*smallest))
                finally:
                    self.context.restore();self.font_size=old_size
            return super().draw(node)
    surface=MeasuredSurface(Tree(bytestring=data),None,96,output_width=width,output_height=height)
    surface.finish()
    return tuple(measured_sizes)


def apply_ink(group,ink):
    group.set('fill',ink)
    # Data marks keep their colors; only type and non-data plot paint adapt.
    def visit(node,fixed=False):
        fixed=fixed or bool(node.get('data-fixed-ink'))
        if tag(node) in {'text','tspan'} and not fixed: node.set('fill',ink)
        for child in node:visit(child,fixed)
    visit(group)


def measured(c,width,s,p,scale=1.,styles=None):
    if c.chart and c.chart['kind']=='horizontal-bar': return bar_block(c,width,p,scale,styles)
    if p.get('canonical_chart_reflow') and c.chart and c.chart['kind'] in {'line','bubble'}:
        if not c.chart.get('reflow_context'): raise ValueError('Canonical chart reflow requires an archived encoding and style contract.')
        from chart_reflow import block
        return block(c,width,p,scale,styles)
    if c.chart or c.role=='media': return native_block(c,width,s,p,styles)
    return text_block(c,width,p,scale,styles)


def valid_pair(a,box,b,target,gap):
    x,y,w,h=box; u,v,j,k=target
    if min(x+w,u+j)+gap>max(x,u) and min(y+h,v+k)+gap>max(y,v): return False
    direction=relation(a,b)
    return not ((direction=='above' and y+h+gap>v) or (direction=='below' and v+k+gap>y)
        or (direction=='left' and x+w+gap>u) or (direction=='right' and u+j+gap>x))


def solve(source,variants,p,positions=False,preferred=None,observed_surfaces=False):
    """HiGHS mixed-integer packing: one measured variant per component."""
    cost=[]; low=[]; high=[]; integer=[]; rows=[]; lb=[]; ub=[]
    def var(c=0,l=0,h=np.inf,i=0):
        n=len(cost); cost.append(c); low.append(l); high.append(h); integer.append(i); return n
    def constraint(terms,l=-np.inf,h=np.inf): rows.append(terms); lb.append(l); ub.append(h)
    dimensions=[]; selectors=[]
    for c,options in zip(source.components,variants):
        if not options: return {'status':'infeasible','reason':'no_measured_candidates','component':c.id},None
        env=envelope(c,source,p); ex,ey,ew,eh=env
        x=var(l=ex,h=ex+ew,i=int(observed_surfaces)); y=var(l=ey,h=ey+eh,i=int(observed_surfaces)); w=var(l=1,h=ew); h=var(l=1,h=eh)
        z=[var(c=o['score'],h=1,i=1) for o in options]
        constraint({j:1 for j in z},1,1)
        constraint({w:1,**{j:-o['width'] for j,o in zip(z,options)}},0,0)
        constraint({h:1,**{j:-o['height'] for j,o in zip(z,options)}},0,0)
        if positions:
            constraint({x:1,**{j:-o['x'] for j,o in zip(z,options)}},0,0)
            constraint({y:1,**{j:-o['y'] for j,o in zip(z,options)}},0,0)
        if observed_surfaces:
            # Native candidates can move within their own observed quiet
            # rectangle. These constraints preserve that surface as well as
            # the original structural envelope and all reading relationships.
            if any(not o.get('surface_box') for o in options):raise ValueError('Observed-surface packing requires a surface for every candidate.')
            inset=2
            constraint({x:1,**{j:-(o['surface_box'][0]+inset) for j,o in zip(z,options)}},l=0)
            constraint({y:1,**{j:-(o['surface_box'][1]+inset) for j,o in zip(z,options)}},l=0)
            constraint({x:1,w:1,**{j:-(o['surface_box'][0]+o['surface_box'][2]-inset) for j,o in zip(z,options)}},h=0)
            constraint({y:1,h:1,**{j:-(o['surface_box'][1]+o['surface_box'][3]-inset) for j,o in zip(z,options)}},h=0)
        constraint({x:1,w:1},h=ex+ew); constraint({y:1,h:1},h=ey+eh)
        target=(preferred or {}).get(c.id,c.box)
        for axis,value,normal in ((x,target[0],source.width),(y,target[1],source.height)):
            distance=var(c=.25/normal)
            constraint({axis:1,distance:-1},h=value); constraint({axis:-1,distance:-1},h=-value)
        dimensions.append((x,y,w,h)); selectors.append(z)
    big=2*max(source.width,source.height); gap=p['component_gap']
    for a in range(len(dimensions)):
        for b in range(a+1,len(dimensions)):
            x,y,w,h=dimensions[a]; u,v,j,k=dimensions[b]
            choices=[{x:1,w:1,u:-1},{u:1,j:1,x:-1},{y:1,h:1,v:-1},{v:1,k:1,y:-1}]
            direction=relation(source.components[a],source.components[b])
            if direction:
                constraint(choices[{'left':0,'right':1,'above':2,'below':3}[direction]],h=-gap)
            else:
                sides=[]
                for choice in choices:
                    active=var(h=1,i=1); sides.append(active)
                    constraint({**choice,active:big},h=big-gap)
                constraint({v:1 for v in sides},l=1)
    rr=[]; cc=[]; vv=[]
    for i,terms in enumerate(rows):
        for j,value in terms.items(): rr.append(i); cc.append(j); vv.append(value)
    matrix=coo_matrix((vv,(rr,cc)),shape=(len(rows),len(cost))).tocsc()
    result=milp(np.asarray(cost),integrality=np.asarray(integer),bounds=Bounds(low,high),
        constraints=LinearConstraint(matrix,np.asarray(lb),np.asarray(ub)),
        options={'time_limit':p['solver_seconds'],'mip_rel_gap':.03})
    presolve_retry=None
    if result.status==2 and result.x is None:
        # Some HiGHS presolve reductions falsely reject this mixed discrete
        # size/continuous placement model. Retry the identical constraints.
        first_message=result.message
        result=milp(np.asarray(cost),integrality=np.asarray(integer),bounds=Bounds(low,high),
            constraints=LinearConstraint(matrix,np.asarray(lb),np.asarray(ub)),
            options={'time_limit':p['solver_seconds'],'mip_rel_gap':.03,'presolve':False})
        presolve_retry=dict(first_status=2,first_message=first_message,
            identical_constraints=True,presolve_disabled=True)
    audit={'status':'feasible' if result.x is not None else 'infeasible' if result.status==2 else 'search_incomplete',
        'solver':'scipy.optimize.milp / HiGHS','solver_status':int(result.status),'message':result.message,
        'presolve_retry':presolve_retry,
        'component_candidate_counts':{c.id:len(v) for c,v in zip(source.components,variants)},
        'variables':len(cost),'constraints':len(rows),'template_specific_rules':False,
        'observed_surface_placement':bool(observed_surfaces),'observed_surface_coordinates_integer':bool(observed_surfaces),
        'candidate_geometry':{c.id:[{k:v for k,v in row.items() if k in {'x','y','width','height','size','score'}} for row in options]
            for c,options in zip(source.components,variants)}}
    if result.x is None: return audit,None
    chosen=[]
    for c,dim,z,options in zip(source.components,dimensions,selectors,variants):
        index=int(np.argmax(result.x[z])); option=options[index]
        box=[float(result.x[v]) for v in dim]
        chosen.append({**option,'component_id':c.id,'box':box})
    if any(not valid_pair(source.components[a],chosen[a]['box'],source.components[b],chosen[b]['box'],gap-.1)
           for a in range(len(chosen)) for b in range(a+1,len(chosen))):
        raise ValueError('Solver geometry failed independent validation.')
    return audit,chosen


def preflight(source,p):
    variants=[]
    for c in source.components:
        env=envelope(c,source,p); available=env[2]-4
        widths=sorted({round(min(available,v)) for v in [c.box[2],*[available*f for f in (.45,.6,.75,.9,1.)]] if v>40})
        options=[]; seen=set()
        for width in widths:
            for scale in p['font_scales']:
                result=measured(c,width,source,p,scale)
                if result is None: continue
                group,height,size=result
                if height>env[3]-4: continue
                key=(width,height,round(size,1))
                if key in seen: continue
                seen.add(key)
                role='chart' if c.chart else 'title' if c.role=='title' else 'kpi' if c.role=='kpi' else 'body'
                score=max(0,1-size/p['font_preferred'][role])*.7+abs(width-c.box[2])/source.width*.04
                options.append(dict(width=width,height=height,size=size,scale=scale,score=score,svg=raw(group).decode()))
        variants.append(options)
    return solve(source,variants,p)


def masks(group,width,height):
    text=deepcopy(group)
    def strip(n):
        for child in list(n):
            if child.get('data-backed-label') or tag(child) not in {'g','text','tspan','svg','defs','style'}: n.remove(child)
            else: strip(child)
    strip(text)
    root=canvas(width,height); root.append(text)
    return np.asarray(raster(root,width,height).getchannel('A'))


def text_only(group):
    result=deepcopy(group)
    def visit(n):
        for child in list(n):
            if tag(child) not in {'svg','g','text','tspan','defs','style'}: n.remove(child)
            else: visit(child)
    visit(result)
    return result


def no_text(group):
    result=deepcopy(group)
    def visit(n):
        for child in list(n):
            if tag(child) in {'text','tspan','title','desc'}: n.remove(child)
            else: visit(child)
    visit(result)
    return result


def art_fit(source,p,artwork,plan,styles=None,fixed=None):
    art_rgb=np.asarray(artwork.convert('RGB'),dtype=float)
    background=light(art_rgb)
    texture=np.sqrt(np.maximum(0,uniform_filter(background**2,9)-uniform_filter(background,9)**2))
    variants=[]; neutral=['#132126','#F7FAF8']; preferred={r['component_id']:r['box'] for r in plan}
    reserved=[(c,(fixed or {}).get(c.id,r)['box']) for c,r in zip(source.components,plan)
        if c.id in (fixed or {}) or c.role=='media' and not c.paragraphs]
    for c in source.components:
        if fixed and c.id in fixed:
            row=deepcopy(fixed[c.id]); row.update(x=row['box'][0],y=row['box'][1],width=row['box'][2],height=row['box'][3],score=0.)
            variants.append([row]); continue
        env=envelope(c,source,p); ex,ey,ew,eh=env; anchor=preferred[c.id]
        if c.role=='media' and not c.paragraphs:
            row=deepcopy(next(r for r in plan if r['component_id']==c.id))
            row.update(x=row['box'][0],y=row['box'][1],width=row['box'][2],height=row['box'][3],
                       score=0.,contrast=1.)
            variants.append([row]); continue
        widths=sorted({round(min(ew-4,v)) for v in (anchor[2],c.box[2],ew*.6,ew*.8,ew-4) if v>40})
        candidates=[]; seen=set()
        for width in widths:
            for scale in p['font_scales']:
                result=measured(c,width,source,p,scale,(styles or {}).get(c.id))
                if result is None: continue
                group,height,size=result
                if height>eh-4: continue
                variant=(width,height,round(size,1))
                if variant in seen: continue
                seen.add(variant)
                alpha=masks(contrast_text(group),width,height)>180
                if not alpha.any(): continue
                own_ground=np.asarray(raster(canvas_with(no_text(group),width,height),width,height)) if c.chart or c.role=='media' else None
                ys,xs=np.nonzero(alpha)
                breathing=maximum_filter(alpha,size=1+2*p.get('glyph_breathing_pixels',0))
                by,bx=np.nonzero(breathing)
                for y in sorted({round(v) for v in [anchor[1],c.box[1],*np.linspace(ey+2,ey+eh-height-2,15)] if ey<=round(v)<=ey+eh-height}):
                    for x in sorted({round(v) for v in [anchor[0],c.box[0],*np.linspace(ex+2,ex+ew-width-2,13)] if ex<=round(v)<=ex+ew-width}):
                        if any(other.id!=c.id and not valid_pair(c,[x,y,width,height],other,box,p['component_gap']-.1)
                                for other,box in reserved): continue
                        plot_fraction=1.
                        if group.get('data-plot-x'):
                            px,py,pw,ph=[float(group.get('data-plot-'+key)) for key in ('x','y','width','height')]
                            area=texture[y+math.floor(py):y+math.ceil(py+ph),x+math.floor(px):x+math.ceil(px+pw)]
                            plot_fraction=float(np.mean(area<=p['plot_max_texture'])) if area.size else 0.
                            if plot_fraction<p['plot_quiet_fraction']: continue
                        def sampled_luma(sy,sx):
                            if own_ground is None:return background[y+sy,x+sx]
                            rgba=own_ground[sy,sx].astype(float);opacity=rgba[:,3:4]/255
                            return light(rgba[:,:3]*opacity+art_rgb[y+sy,x+sx]*(1-opacity))
                        samples=sampled_luma(ys,xs)
                        choices=[]
                        for ink in list(dict.fromkeys([(styles or {}).get(c.id,{}).get('ink'),*neutral])):
                            if ink is None: continue
                            value=float(light([int(ink[i:i+2],16) for i in (1,3,5)]))
                            ratio=(np.maximum(samples,value)+.05)/(np.minimum(samples,value)+.05)
                            fraction=float(np.mean(ratio>=p['contrast_ratio']))
                            buffer_samples=sampled_luma(by,bx)
                            buffer_ratio=(np.maximum(buffer_samples,value)+.05)/(np.minimum(buffer_samples,value)+.05)
                            breathing_fraction=float(np.mean(buffer_ratio>=p['contrast_ratio']))
                            choices.append((fraction,ink,breathing_fraction))
                        if not choices: continue
                        fraction,ink,breathing_fraction=max(choices)
                        if fraction<p['contrast_fraction']: continue
                        # Native chart/media fallback keeps its existing text/mark
                        # colors; final validation checks it against the artwork.
                        quiet=float(texture[y:y+height,x:x+width].mean())
                        motion=((x-anchor[0])/source.width)**2+((y-anchor[1])/source.height)**2
                        score=quiet*3+motion*.4+max(0,1-scale)*.1+(1-breathing_fraction)*.5
                        candidates.append(dict(x=x,y=y,width=width,height=height,size=size,scale=scale,
                            ink=ink,score=score,contrast=fraction,plot_quiet_fraction=plot_fraction,svg=raw(group).decode()))
        candidates.sort(key=lambda r:r['score'])
        # Retain small-font/alternate-width options even when many preferred
        # variants have similar local scores. Packing feasibility is global.
        strata={}; bins=set()
        for row in candidates:
            key=(round(row['x']/35),round(row['y']/25),round(row['width']/60),row['size'])
            if key in bins: continue
            bins.add(key)
            strata.setdefault((row['width'],row['height'],row['size'],row['ink']),[]).append(row)
        kept=[]; depth=0
        while len(kept)<p['candidate_limit']:
            layer=[rows[depth] for rows in strata.values() if len(rows)>depth]
            if not layer: break
            kept.extend(sorted(layer,key=lambda r:r['score'])[:p['candidate_limit']-len(kept)])
            depth+=1
        variants.append(kept)
    return solve(source,variants,p,positions=True,preferred=preferred)


def compose(source,plan,p,artwork=None):
    root=canvas(source.width,source.height)
    if artwork is not None:
        buffer=io.BytesIO(); artwork.save(buffer,format='PNG')
        root.append(el('image',dict(width=source.width,height=source.height,href='data:image/png;base64,'+base64.b64encode(buffer.getvalue()).decode())))
    else: root.append(el('rect',dict(width=source.width,height=source.height,fill='#F4F1E7')))
    owner=el('g',{'id':'native-verified-content'})
    for row in plan:
        group=ET.fromstring(row['svg']); group.set('transform',f"translate({row['box'][0]} {row['box'][1]})")
        apply_ink(group,row.get('ink','#132126'))
        if artwork is not None and group.get('data-plot-x'):
            # Contrast-only presentation repair retains each category's source
            # color identity and never changes a value, label or bar length.
            rgb=np.asarray(artwork.convert('RGB')); ink=row.get('ink','#132126')
            target=np.array([int(ink[i:i+2],16) for i in (1,3,5)])
            colors={n.get('fill') for n in group.iter() if n.get('data-record-index') is not None}
            for color in colors:
                marks=[n for n in group.iter() if n.get('data-record-index') is not None and n.get('fill')==color]
                samples=[]
                for mark in marks:
                    x=row['box'][0]+float(mark.get('x')); y=row['box'][1]+float(mark.get('y'))
                    w=float(mark.get('width')); h=float(mark.get('height'))
                    area=rgb[max(0,math.ceil(y)):min(source.height,math.floor(y+h)),max(0,math.ceil(x)):min(source.width,math.floor(x+w))]
                    if area.size: samples.extend(light(area).flatten())
                if not samples: continue
                samples=np.asarray(samples); original=np.array([int(color[i:i+2],16) for i in (1,3,5)])
                for strength in np.linspace(0,.65,14):
                    shade=np.round(original*(1-strength)+target*strength).astype(int)
                    value=float(light(shade)); ratio=(np.maximum(samples,value)+.05)/(np.minimum(samples,value)+.05)
                    if float(np.mean(ratio>=3.))>=.99:
                        for mark in marks:
                            mark.set('data-source-color',color); mark.set('fill','#%02x%02x%02x'%tuple(shade))
                        break
        owner.append(group)
    root.append(owner)
    reink_fixed_labels(root,source.width,source.height)
    return root


def reink_fixed_labels(root,width,height):
    labels=[n for n in root.iter() if tag(n)=='text' and n.get('data-fixed-ink')]
    if not labels:return
    ground=light(np.asarray(raster(no_text(root),width,height).convert('RGB')))
    parents={child:parent for parent in root.iter() for child in parent}
    for node in labels:
        isolated=isolate(root,parents[node],node)
        mask=np.asarray(raster(isolated,width,height).getchannel('A'))>180
        if not mask.any():continue
        samples=ground[mask];options=[]
        for ink,value in (('#000000',0.),('#FFFFFF',1.)):
            ratios=(np.maximum(samples,value)+.05)/(np.minimum(samples,value)+.05)
            options.append((float(np.mean(ratios>=4.5)),float(np.min(ratios)),ink))
        _,_,ink=max(options)
        for span in node.iter():
            if tag(span) in {'text','tspan'}:span.set('fill',ink)


def contrast_text(page):
    # WCAG contrast evaluates the specified ink, not font-smoothing fringes.
    # Geometry/overlap validation continues using the original smooth render.
    measured=deepcopy(page)
    for node in measured.iter():
        if tag(node) in {'text','tspan'}:
            node.set('text-rendering','crispEdges')
            node.set('style',node.get('style','')+';text-rendering:crispEdges')
    return measured


def text_contrast(page,ground,width,height,minimum):
    rgba=np.asarray(raster(contrast_text(page),width,height));mask=rgba[...,3]>180
    if not mask.any():return 1.
    foreground=light(rgba[...,:3][mask]);background=ground[mask]
    ratio=(np.maximum(foreground,background)+.05)/(np.minimum(foreground,background)+.05)
    return float(np.mean(ratio>=minimum))


def audit(source,plan,root,p,artwork=None):
    original=[q['text'] for c in source.components if not c.chart for q in c.paragraphs]
    actual=[norm(''.join(n.itertext())) for n in root.iter() if n.get('data-source-text-id')]
    expected_charts=[v for c in source.components if c.chart for v in c.chart['strings']]
    actual_charts=[]
    for c in source.components:
        if c.chart:
            group=next(n for n in root.iter() if n.get('data-component')==c.id)
            actual_charts.extend(norm(''.join(n.itertext())) for n in group.iter() if tag(n)=='text')
    values=[]
    for c in source.components:
        if not c.chart or c.chart['kind']!='horizontal-bar': continue
        group=next(n for n in root.iter() if n.get('data-component')==c.id)
        ticks=[n for n in group if tag(n)=='text'][3:6]
        q=c.chart; lo,hi=q['domain']; tick_x=[float(n.get('x')) for n in ticks]
        width=max(tick_x)-min(tick_x); zero=min(tick_x)+(0-lo)/(hi-lo)*width
        marks=[n for n in group.iter() if n.get('data-record-sha256')]
        if len(marks)!=len(q['records']): values.append(False)
        for n,record in zip(marks,q['records']):
            value=float(record[q['value_field']]); endpoint=min(tick_x)+(value-lo)/(hi-lo)*width
            correct=(abs(float(n.get('width'))-abs(endpoint-zero))<1e-6
                and abs(float(n.get('x'))-min(zero,endpoint))<1e-6
                and float(n.get('data-immutable-value'))==value)
            payload=json.loads(next(child.text for child in n if tag(child)=='title'))
            values.append(correct and payload==record and sha(canonical(payload))==n.get('data-record-sha256'))
    missing=Counter(original)-Counter(actual); added=Counter(actual)-Counter(original)
    expected_records=[r for c in source.components if c.chart and c.chart['kind']=='horizontal-bar' for r in c.chart['records']]
    bounds=[]
    for c,row in zip(source.components,plan):
        env=envelope(c,source,p); x,y,w,h=row['box']
        bounds.append(x>=env[0]-.1 and y>=env[1]-.1 and x+w<=env[0]+env[2]+.1 and y+h<=env[1]+env[3]+.1)
    contrast=[]; glyph_bounds=[]; overlap_pixels=0; plots=[]; mark_contrast=[]; decoration_count=0; decoration_overlap=0; decoration_bounds=[]
    if artwork is not None:
        ground=raster(no_text(root),source.width,source.height).convert('RGB')
        ground_luma=light(np.asarray(ground)); occupied=np.zeros((source.height,source.width),bool)
        owner=next(n for n in root.iter() if n.get('id')=='native-verified-content')
        for group,row in zip(owner,plan):
            if group.get('data-canonical-reflow'):
                from chart_reflow import mark_contrast as reflow_contrast
                mark_contrast.extend(dict(component_id=row['component_id'],**check) for check in reflow_contrast(group,row,artwork))
            if group.get('data-plot-x'):
                x0,y0=row['box'][:2]
                px,py,pw,ph=[float(group.get('data-plot-'+key)) for key in ('x','y','width','height')]
                original_luma=light(np.asarray(artwork.convert('RGB')))
                texture=np.sqrt(np.maximum(0,uniform_filter(original_luma**2,9)-uniform_filter(original_luma,9)**2))
                area=texture[math.floor(y0+py):math.ceil(y0+py+ph),math.floor(x0+px):math.ceil(x0+px+pw)]
                fraction=float(np.mean(area<=p['plot_max_texture'])) if area.size else 0.
                plots.append(dict(component_id=row['component_id'],quiet_fraction=fraction,passed=fraction>=p['plot_quiet_fraction']))
                for mark in group.iter():
                    if mark.get('data-record-index') is None: continue
                    x=x0+float(mark.get('x')); y=y0+float(mark.get('y')); w=float(mark.get('width')); h=float(mark.get('height'))
                    area=original_luma[max(0,math.ceil(y)):min(source.height,math.floor(y+h)),max(0,math.ceil(x)):min(source.width,math.floor(x+w))]
                    fill=mark.get('fill'); foreground=float(light([int(fill[i:i+2],16) for i in (1,3,5)]))
                    ratio=(np.maximum(area,foreground)+.05)/(np.minimum(area,foreground)+.05)
                    fraction=float(np.mean(ratio>=3.)) if area.size else 1.
                    mark_contrast.append(dict(record=mark.get('data-record-index'),fraction=fraction,passed=fraction>=.99))
            page=canvas(source.width,source.height); page.append(text_only(group))
            rgba=np.asarray(raster(page,source.width,source.height)); mask=rgba[...,3]>180
            fraction=text_contrast(page,ground_luma,source.width,source.height,p['contrast_ratio'])
            contrast.append(dict(component_id=row['component_id'],fraction=fraction,passed=fraction>=p['contrast_fraction']))
            overlap_pixels+=int(np.count_nonzero(occupied&mask)); occupied|=mask
            box=Image.fromarray(rgba[...,3]).getbbox()
            x,y,w,h=row['box']
            glyph_bounds.append(box is None or box[0]>=x-1 and box[1]>=y-1 and box[2]<=x+w+1 and box[3]<=y+h+1)
        for group,row in zip(owner,plan):
            decorations=deepcopy(group)
            for child in list(decorations):
                if child.get('data-authority')!='mutable-decoration': decorations.remove(child)
            decoration_count+=len(decorations)
            if not len(decorations): continue
            page=canvas(source.width,source.height); page.append(decorations)
            alpha=np.asarray(raster(page,source.width,source.height).getchannel('A'))
            decoration_overlap+=int(np.count_nonzero((alpha>0)&occupied))
            box=Image.fromarray(alpha).getbbox(); x,y,w,h=row['box']
            decoration_bounds.append(box is not None and box[0]>=x-1 and box[1]>=y-1 and box[2]<=x+w+1 and box[3]<=y+h+1)
    expected_hashes=[sha(canonical(r)) for r in expected_records]
    actual_hashes=[n.get('data-record-sha256') for n in root.iter() if n.get('data-immutable-value') is not None]
    def evidence_signature(node):
        clone=deepcopy(node)
        for n in clone.iter():
            if tag(n) in {'text','tspan'}:
                for key in ('fill','data-fixed-ink','data-backed-label'): n.attrib.pop(key,None)
            if n.get('data-chart-style') in {'plot-tinted','plot-paper'} and n.get('data-record-index') is None:
                n.attrib.pop('fill',None); n.attrib.pop('stroke',None)
            if n.get('data-native-surface')=='chart-container':
                n.attrib.pop('fill',None);n.attrib.pop('stroke',None)
        return sha(raw(clone))
    retained=[]; reflow_checks=[]
    for c in source.components:
        if c.chart and c.chart['kind']!='horizontal-bar':
            before=[n for n in c.native.iter() if n.get('data-chart')]
            owner=next(n for n in root.iter() if n.get('data-component')==c.id)
            after=[n for n in owner.iter() if n.get('data-chart')]
            if owner.get('data-canonical-reflow'):
                from chart_reflow import verify
                reflow_checks.append(dict(component_id=c.id,**verify(c,owner)))
            else:
                retained.append([evidence_signature(n) for n in before]==[evidence_signature(n) for n in after])
    images=[]
    for c in source.components:
        if c.role!='media': continue
        before=[raw(n) for n in c.native.iter() if tag(n)=='image']
        group=next(n for n in root.iter() if n.get('data-component')==c.id)
        after=[raw(n) for n in group.iter() if tag(n)=='image']
        images.append(before==after)
    passed=original==actual and Counter(expected_charts)==Counter(actual_charts) and all(values) and actual_hashes==expected_hashes and all(retained) and all(r['passed'] for r in reflow_checks) and all(images) and all(bounds) and sha(source.path.read_bytes())==source.digest and all(r['passed'] for r in contrast+plots+mark_contrast) and all(glyph_bounds) and overlap_pixels==0 and decoration_overlap==0 and all(decoration_bounds)
    return dict(status='passed' if passed else 'failed',source_sha256=source.digest,
        canonical_source_checks=source.source_checks,
        source_unchanged=sha(source.path.read_bytes())==source.digest,prose_strings_unchanged=not missing and not added,
        chart_display_strings_unchanged=Counter(expected_charts)==Counter(actual_charts),
        record_count=len(expected_records),data_geometry_verified=all(values),record_mark_count=len(values),
        retained_native_chart_payloads_unchanged=all(retained),retained_native_chart_count=len(retained),
        canonical_chart_reflow_checks=reflow_checks,
        retained_native_media_payloads_unchanged=all(images),retained_native_media_count=len(images),
        canonical_record_count=sum(len(c.chart['records']) for c in source.components if c.chart),
        all_components_inside_original_envelopes=all(bounds),canvas=[source.width,source.height],
        prose_order_unchanged=original==actual,contrast_by_component=contrast,glyph_overlap_pixels=overlap_pixels,
        text_contrast_method='specified_ink_without_font_antialiasing_over_actual_rendered_backdrop',
        text_contrast_reference='https://www.w3.org/WAI/WCAG21/Understanding/contrast-minimum.html',
        glyph_geometry_uses_original_antialiased_rendering=True,
        plot_reading_surface_checks=plots,data_mark_contrast_checks=mark_contrast,
        decoration_objects=decoration_count,decoration_glyph_overlap_pixels=decoration_overlap,
        all_decorations_inside_allocated_boxes=all(decoration_bounds),
        all_actual_glyphs_inside_allocated_boxes=all(glyph_bounds),
        missing_prose=dict(missing),added_prose=dict(added),aesthetic_quality_certified=False,
        contrast_verified_on_artwork=artwork is not None and all(r.get('contrast',0)>=p['contrast_fraction'] for r in plan))
