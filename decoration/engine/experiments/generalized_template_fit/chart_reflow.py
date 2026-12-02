"""Measured line/bubble adapters using the existing RiskScribe chart renderer.

Values and field mappings come from the saved registry/encoding audit. Geometry
is rebuilt, not uniformly scaled. No topic or template identifiers are used.
"""
from collections import Counter
from copy import deepcopy
import json
import math
from pathlib import Path
import re
import sys

import engine as e

CORE=Path(__file__).resolve().parents[2]/'vendor'
if str(CORE) not in sys.path: sys.path.insert(0,str(CORE))
from clearvis import phase4_charts as charts
from clearvis.phase4_decoration_llm import renderer_style


def archived_context(path,identity,binding,chart):
    manifest=Path(path).with_name('render_manifest.json')
    design=Path(path).with_name('llm_decoration_plan.json')
    if not manifest.exists() or not design.exists(): return None
    audits=e.read(manifest).get('visualization_audit',[])
    matches=[a for a in audits if a.get('binding_id')==identity and a.get('renderer')==chart['kind']]
    if len(matches)!=1: return None
    audit=matches[0]
    if audit.get('record_count')!=len(chart['records']) or audit.get('target_id')!=chart['target']:
        raise ValueError('Archived chart encoding does not match canonical target/count.')
    fields={key:audit.get(key) for key in ('x_field','value_field','group_field','size_field')}
    required=[value for key,value in fields.items() if value and key!='group_field']
    if any(any(key not in r for key in required) for r in chart['records']):
        raise ValueError('Archived chart fields are unavailable in canonical rows.')
    return dict(binding=deepcopy(binding),fields=fields,style=renderer_style(e.read(design)),
        audit_sha256=e.sha(e.canonical(audit)),design_sha256=e.sha(design.read_bytes()))


def ordered_records(c):
    q=c.chart; fields=q['reflow_context']['fields']; x=fields['x_field']
    rows=sorted(q['records'],key=lambda r:str(r.get(x) or ''))
    if q['kind']=='line' and fields.get('group_field'):
        field=fields['group_field']; names=list(dict.fromkeys(str(r.get(field) or 'Series') for r in q['records']))
        return [r for name in names for r in rows if str(r.get(field) or 'Series')==name]
    return rows


def block(c,width,p,scale=1.,styles=None):
    q=c.chart; ctx=q['reflow_context']; styles=styles or {}
    ratios=p.get('chart_aspect_ratios',[1.35,1.65,1.95,1.15])
    index=p['font_scales'].index(scale) if scale in p['font_scales'] else 0
    height=math.ceil(max(260,width/ratios[index%len(ratios)]))
    if width<360: return None
    style=deepcopy(ctx['style']); style['_suppress_chart_container']=True
    style['font_family']=styles.get('body_font',p['preferred_fonts']['body'])
    style['headline_font_family']=styles.get('display_font',p['preferred_fonts']['display'])
    style['body_font_family']=style['font_family']
    style['visual_language']='structured'; style['chart_treatment']='open_plot'
    style['chart_style'].update(series_label_mode='legend',line_marker='circle',frame_accent='none',mark_opacity=1.)
    binding=deepcopy(ctx['binding']); binding['content_payload']['chart_title']=q['strings'][0]
    if q['kind']=='line': binding['content_payload']['chart_subtitle']=q['strings'][2]
    renderer=charts.render_line if q['kind']=='line' else charts.render_bubble
    x_values=sorted({str(r[ctx['fields']['x_field']]) for r in q['records']})
    face=e.font(style['font_family'],max(11,p['font_minimums']['chart']))
    end_label=max((face.getlength(value) for value in x_values),default=0)/2
    reserve=max(0.,end_label+6-22) if q['kind']=='line' else 0.
    fragment,audit=renderer(binding,q['records'],q['target'],{},dict(x=0,y=0,width=width-reserve,height=height),style)
    for field,value in ctx['fields'].items():
        if value!=audit.get(field): raise ValueError('Chart reflow changed a locked field mapping: '+field)
    node=e.SafeET.fromstring('<svg xmlns="http://www.w3.org/2000/svg">'+fragment+'</svg>')[0]
    strings=[e.norm(' '.join(n.itertext())) for n in node.iter() if e.tag(n)=='text']
    if Counter(strings)!=Counter(q['strings']): raise ValueError('Chart reflow changed original display strings.')
    for n in node.iter():
        if e.tag(n)=='text':
            n.set('font-size',str(max(float(n.get('font-size','10'))*p.get('chart_text_scale',1.),p['font_minimums']['chart'])))
            if q['kind']=='bubble' and any(abs(float(n.get('x','0'))-float(m.get('cx')))<.02
                    and abs(float(n.get('y','0'))-float(m.get('cy')))<float(m.get('r'))/2
                    for m in node.iter() if e.tag(m)=='circle'):
                n.set('data-backed-label','true'); n.set('data-fixed-ink','true')
            else: n.set('fill',style['ink'])
        if n.get('data-chart-style','').startswith('plot-') and e.tag(n)=='rect':
            plot=[float(n.get(k)) for k in ('x','y','width','height')]
            n.set('fill','none'); n.set('stroke','none')
    group=e.el('g',{'data-component':c.id,'data-canonical-reflow':q['kind'],
        'data-encoding-sha256':ctx['audit_sha256'],'data-records-sha256':q['records_sha256']})
    for key,value in zip(('x','y','width','height'),plot): group.set('data-plot-'+key,str(value))
    group.set('data-marker-scale',str(charts.marker_scale(style)))
    group.append(node)
    marks=[n for n in node.iter() if e.tag(n)=='circle']
    rows=ordered_records(c)
    if len(marks)!=len(rows): raise ValueError('Chart must retain one inspectable mark for every record.')
    for i,(mark,row) in enumerate(zip(marks,rows)):
        mark.set('data-observation-index',str(i)); mark.set('data-observation-sha256',e.sha(e.canonical(row)))
        mark.append(e.el('metadata',text=json.dumps(row,ensure_ascii=False,sort_keys=True)))
    check=verify(c,group)
    if not check['passed']: raise ValueError('Independent chart geometry check failed: '+str(check))
    # Reject clipped/overlapping labels before any artwork request.
    if not labels_readable(group,width,height): return None
    return group,height,float(p['font_minimums']['chart'])


def labels_readable(group,width,height):
    occupied=None
    import numpy as np
    for n in group.iter():
        if e.tag(n)!='text': continue
        page=e.canvas(width,height); page.append(deepcopy(n))
        alpha=np.asarray(e.raster(page,width,height).getchannel('A'))>150
        if not alpha.any(): return False
        if occupied is not None and np.count_nonzero(occupied&alpha): return False
        occupied=alpha if occupied is None else occupied|alpha
        # Include a small outside border to detect glyph clipping.
        larger=e.canvas(width+40,height+40); shift=e.el('g',{'transform':'translate(20 20)'})
        shift.append(deepcopy(n)); larger.append(shift)
        b=e.raster(larger,width+40,height+40).getchannel('A').getbbox()
        if b and (b[0]<20 or b[1]<20 or b[2]>width+20 or b[3]>height+20): return False
    return True


def verify(c,group):
    """Recompute coordinates and record membership without trusting data attrs."""
    q=c.chart; fields=q['reflow_context']['fields']; rows=ordered_records(c)
    x,y,w,h=[float(group.get('data-plot-'+k)) for k in ('x','y','width','height')]
    marks=[n for n in group.iter() if n.get('data-observation-index') is not None]
    all_values=[float(r[fields['value_field']]) for r in q['records']]
    lo=min(0.,min(all_values)); hi=max(all_values)
    if hi<=lo: hi=lo+1
    x_values=sorted({str(r[fields['x_field']]) for r in rows})
    factor=float(group.get('data-marker-scale')); checks=[]; points=[]
    for i,(mark,row) in enumerate(zip(marks,rows)):
        payload=json.loads(next(n.text for n in mark if e.tag(n)=='metadata'))
        value=float(row[fields['value_field']])
        if q['kind']=='line':
            px=x+x_values.index(str(row[fields['x_field']]))/max(1,len(x_values)-1)*w
            py=y+h-(value-lo)/(hi-lo)*h
        else:
            px=x+(i+.5)/len(rows)*w
            padding=min(h*.22,max(4.,26.*factor))
            py=y+padding+(1-(value-lo)/(hi-lo))*max(1.,h-2*padding)
            max_size=max(float(r[fields['size_field']]) for r in rows) or 1.
            radius=(7+17*math.sqrt(max(0,float(row[fields['size_field']]))/max_size))*factor
            checks.append(abs(float(mark.get('r'))-radius)<.015)
        checks.append(abs(float(mark.get('cx'))-px)<.015 and abs(float(mark.get('cy'))-py)<.015
            and payload==row and mark.get('data-observation-sha256')==e.sha(e.canonical(row)))
        points.append((px,py))
    path_checks=[]
    if q['kind']=='line':
        field=fields.get('group_field'); offset=0
        names=list(dict.fromkeys(str(r.get(field) or 'Series') for r in rows)) if field else ['single']
        paths=[n for n in group.iter() if e.tag(n)=='path' and n.get('data-chart-style','').startswith('line-')]
        for name,path in zip(names,paths):
            count=sum(str(r.get(field) or 'Series')==name for r in rows) if field else len(rows)
            data=path.get('d','')
            if re.sub(r'[ML\d\s.,+eE-]','',data): path_checks.append(False); continue
            values=list(map(float,re.findall(r'[-+]?(?:\d*\.\d+|\d+)(?:[eE][-+]?\d+)?',data)))
            actual=list(zip(values[::2],values[1::2])); expected=points[offset:offset+count]; offset+=count
            path_checks.append(len(actual)==len(expected) and all(abs(a-x)<.015 and abs(b-y)<.015 for (a,b),(x,y) in zip(actual,expected)))
        path_checks.append(len(paths)==len(names))
    return dict(passed=len(marks)==len(rows) and all(checks) and all(path_checks)
        and group.get('data-records-sha256')==q['records_sha256']
        and group.get('data-encoding-sha256')==q['reflow_context']['audit_sha256'],
        records=len(rows),coordinates_verified=all(checks),line_paths_verified=all(path_checks),
        field_mappings=fields)


def mark_contrast(group,row,artwork):
    import numpy as np
    background=e.light(np.asarray(artwork.convert('RGB'))); ox,oy=row['box'][:2]; checks=[]
    for node in group.iter():
        points=[]; color=None
        if node.get('data-observation-index') is not None:
            points=[(float(node.get('cx')),float(node.get('cy')))];color=node.get('fill')
        elif e.tag(node)=='path' and node.get('data-chart-style','').startswith('line-'):
            values=list(map(float,re.findall(r'[-+]?(?:\d*\.\d+|\d+)(?:[eE][-+]?\d+)?',node.get('d',''))))
            vertices=list(zip(values[::2],values[1::2]));color=node.get('stroke')
            for (x,y),(u,v) in zip(vertices,vertices[1:]):
                count=max(2,math.ceil(math.hypot(u-x,v-y)/2))
                points.extend((x+(u-x)*t,y+(v-y)*t) for t in np.linspace(0,1,count))
        if not points: continue
        luma=float(e.light([int(color[i:i+2],16) for i in (1,3,5)]))
        xs=np.clip(np.rint([x+ox for x,y in points]).astype(int),0,background.shape[1]-1)
        ys=np.clip(np.rint([y+oy for x,y in points]).astype(int),0,background.shape[0]-1)
        samples=background[ys,xs]; ratios=(np.maximum(samples,luma)+.05)/(np.minimum(samples,luma)+.05)
        fraction=float(np.mean(ratios>=3.))
        checks.append(dict(mark=node.get('data-observation-index','line'),fraction=fraction,passed=fraction>=.99))
    return checks
