"""Shared measured scene builder and self-contained SVG vector renderer."""
import hashlib
import html
import json
import math
from collections import defaultdict
from xml.etree import ElementTree as ET
from .typography import FONTS

PALETTE = ['#06786f', '#dc7842', '#5268b4', '#a55f8b', '#88a347', '#b48a30', '#5597ad', '#8f7468']
INK = '#173d45'
MUTED = '#52686c'


PRESENTATION_POLICY = {
    'version': 'title-and-content-only-v1',
    'visible_header': 'title_only',
    'geography_time_scope': 'metadata_only',
    'source_footer': 'metadata_only',
}

def canonical_hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def fmt(value):
    if isinstance(value, str):
        return value
    if abs(value) >= 1e9:
        return f'{value / 1e9:.2f}B'
    if abs(value) >= 1e6:
        return f'{value / 1e6:.2f}M'
    if abs(value) >= 10000:
        return f'{value:,.0f}'
    if float(value).is_integer():
        return str(int(value))
    return f'{value:.2f}'.rstrip('0').rstrip('.')


def add_text(plan, text, x, top, width, size=20, style='regular', color=INK, align='left', tag=None):
    lines = FONTS.wrap(str(text), width, size, style)
    line_height = math.ceil(size * 1.35)
    for i, line in enumerate(lines):
        m = FONTS.metrics(line, size, style)
        dx = (width - m['width']) * ({'left': 0, 'center': .5, 'right': 1}[align])
        baseline = top + size + i * line_height
        px = x + dx - m['left']
        plan['runs'].append({'text': line, 'x': px, 'baseline': baseline, 'font_size': size,
                             'style': style, 'color': color, 'tag': tag,
                             'bbox': [px + m['left'], baseline - m['top'],
                                      m['right'] - m['left'], m['top'] - m['bottom']]})
    return len(lines) * line_height


def line(plan, x1, y1, x2, y2, color='#d9e3e2', width=1):
    plan['primitives'].append({'type': 'line', 'x1': x1, 'y1': y1, 'x2': x2, 'y2': y2,
                               'stroke': color, 'stroke_width': width})


def rectangle(plan, x, y, width, height, color, radius=0):
    plan['primitives'].append({'type': 'rect', 'x': x, 'y': y, 'width': width,
                               'height': height, 'fill': color, 'radius': radius})


def header_plan(case):
    """Measure the visible main title; scope labels remain in manifest metadata."""
    w = case['canvas']['width']
    m = case['canvas'].get('margin', 48)
    p = {'runs': [], 'primitives': [], 'width': w - 2*m}
    p['height'] = add_text(p, case['title'], 0, 0, p['width'], 40, 'bold')
    return p


def footer_plan(case):
    """Compatibility measurement: provenance has no visible reserved footer."""
    w = case['canvas']['width'] - 2*case['canvas'].get('margin', 48)
    return {'runs': [], 'primitives': [], 'width': w, 'height': 0}


def place_x_tick_labels(plan, ticks, labels, sx, left, right, width, padding, bottom, minimum_gap=6.0):
    """Thin tick labels until their actual glyph bounds have a readable gap.

    Data marks and rows are untouched. The largest valid evenly sampled subset
    is selected deterministically, retaining both endpoint ticks when possible.
    """
    if not ticks or len(ticks) != len(labels):
        raise ValueError('Axis ticks and labels must be nonempty and aligned')
    minimum_count = min(2, len(ticks))
    for count in range(len(ticks), minimum_count-1, -1):
        indices = [0] if count == 1 else [round(i*(len(ticks)-1)/(count-1)) for i in range(count)]
        trial = {'runs': []}
        bounds = []
        height = 0
        cell_width = (right-left)/max(1, count-1)
        for index in indices:
            tick, label = ticks[index], labels[index]
            label_width = min(cell_width-4, 110)
            label_x = min(max(sx(tick)-label_width/2, padding), width-padding-label_width)
            start = len(trial['runs'])
            height = max(height, add_text(trial, label, label_x, bottom+12, label_width, 18, align='center', tag='x_tick'))
            glyphs = trial['runs'][start:]
            bounds.append((min(run['bbox'][0] for run in glyphs),
                           max(run['bbox'][0]+run['bbox'][2] for run in glyphs)))
        gaps = [b[0]-a[1] for a, b in zip(bounds, bounds[1:])]
        if all(gap >= minimum_gap-1e-9 for gap in gaps):
            plan['runs'].extend(trial['runs'])
            plan['x_axis_ticks'] = {
                'candidate_count': len(ticks), 'visible_count': count,
                'values': [ticks[index] for index in indices],
                'labels': [labels[index] for index in indices],
                'minimum_required_gap': minimum_gap,
                'minimum_observed_gap': min(gaps) if gaps else None,
                'glyph_bounds': [list(bound) for bound in bounds],
            }
            return height
    raise ValueError('Insufficient horizontal space for x-axis labels with a six-unit glyph gap')


def item_plan(item, width, body_font, chart_scale=1.0):
    """Exact content measurement and drawing commands, in local coordinates."""
    p = {'runs': [], 'primitives': [], 'width': width, 'item_id': item['id'], 'chart_marks': []}
    padding = 20
    usable = width - 2*padding
    if usable < 100:
        raise ValueError('Content region too narrow')
    y = padding
    y += add_text(p, item.get('title', ''), padding, y, usable, body_font+2, 'bold', tag='title') + 12
    if item['kind'] == 'text':
        y += add_text(p, item['text'], padding, y, usable, body_font, tag='body')
        p['height'] = y + padding
        return p
    if width < 340:
        raise ValueError('Chart outer width below supported minimum 340')
    rows, enc = item['table']['rows'], item['encoding']
    xkey, ykey = enc['x'], enc['y']
    if not rows:
        raise ValueError('Empty chart')
    ys = [float(r[ykey]) for r in rows]
    if not all(math.isfinite(v) for v in ys):
        raise ValueError('Non-finite chart value')
    unit = next((c.get('unit', '') for c in item['table']['columns'] if c['name'] == ykey), '')
    if unit:
        y += add_text(p, str(unit), padding, y, usable, 18, color=MUTED) + 8
    chart_type = item['chart_type']
    if chart_type == 'bar':
        if enc.get('series'):
            raise ValueError('Grouped bars are not supported by v1; keep selected chart type explicit')
        labels = [str(r[xkey]) for r in rows]
        label_width = min(usable*.36, max(FONTS.metrics(t,18)['width'] for t in labels))
        label_width = max(label_width, 58)
        rh = max(32, max(len(FONTS.wrap(t,label_width,18)) for t in labels)*25 + 10)
        left = padding + label_width + 14
        value_width = max(FONTS.metrics(fmt(v),18)['width'] for v in ys)+2
        right = width - padding - value_width - 8
        if right-left < 100:
            raise ValueError('Insufficient bar plot width after labels')
        lo, hi = min(0, min(ys)), max(0, max(ys))
        if hi == lo:
            hi = lo+1
        sx = lambda v: left + (v-lo)/(hi-lo)*(right-left)
        zero = sx(0)
        for j,(r,v) in enumerate(zip(rows,ys)):
            cy = y+j*rh
            add_text(p, labels[j], padding, cy+2, label_width,18)
            x0,x1 = sorted([zero,sx(v)])
            rectangle(p,x0,cy+7,max(.1,x1-x0),20,PALETTE[j%len(PALETTE)])
            add_text(p,fmt(v),right+8,cy+2,value_width,18)
            p['chart_marks'].append({'row':j,'value':r[ykey],'x':r[xkey],'geometry':[x0,cy+7,x1-x0,20]})
        line(p,zero,y,zero,y+rh*len(rows),MUTED)
        y += rh*len(rows)+10
        add_text(p,'0 baseline' if lo==0 else f'Range {fmt(lo)} to {fmt(hi)}',left,y,right-left,18,color=MUTED)
        y += 26
    elif chart_type in ('line','scatter'):
        series_key=enc.get('series')
        series=defaultdict(list)
        for j,r in enumerate(rows):
            series[str(r.get(series_key,'')) if series_key else ''].append((j,r))
        if len(series)>1:
            for j,name in enumerate(series):
                rectangle(p,padding,y+7,12,12,PALETTE[j%len(PALETTE)])
                y += add_text(p,name,padding+22,y,usable-22,18,color=INK)+3
        values=[r[xkey] for r in rows]
        declared_order = item.get('field_semantics', {}).get(xkey, {}).get('order') if chart_type == 'line' else None
        numeric = declared_order is None and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in values)
        cats = list(declared_order) if declared_order is not None else list(dict.fromkeys(values))
        if declared_order is not None and (len(set(cats)) != len(cats) or any(v not in cats for v in values)):
            raise ValueError('Line values must belong to one unique declared x order')
        # A declared temporal/ordinal domain is shared across sparse series.
        # Keep raw rows unchanged; only map each mark to its declared position.
        xs=[float(v) if numeric else cats.index(v) for v in values]
        xmin, xmax = (0, len(cats)-1) if declared_order is not None else (min(xs), max(xs))
        if xmin==xmax:
            xmax=xmin+1
        ymin,ymax=min(ys),max(ys)
        span=ymax-ymin or max(abs(ymax)*.1,1.)
        ymin-=span*.08
        ymax+=span*.08
        tickvals=[ymin+(ymax-ymin)*i/4 for i in range(5)]
        label_width=max(FONTS.metrics(fmt(v),18)['width'] for v in tickvals)+12
        left,right=padding+label_width,width-padding-16
        ph=max(180, min(390, (right-left)*.62))*chart_scale
        top,bottom=y+8,y+8+ph
        if right-left<160:
            raise ValueError('Plot width too narrow after axis labels')
        sx=lambda v:left+(v-xmin)/(xmax-xmin)*(right-left)
        sy=lambda v:bottom-(v-ymin)/(ymax-ymin)*ph
        for v in tickvals:
            py=sy(v)
            line(p,left,py,right,py)
            add_text(p,fmt(v),padding,py-11,label_width-8,18,align='right')
        for k,(name,group) in enumerate(series.items()):
            if chart_type=='line' and numeric and any(float(a[1][xkey])>float(b[1][xkey]) for a,b in zip(group,group[1:])):
                raise ValueError('Numeric line x values must be ordered in the frozen table')
            if chart_type == 'line' and declared_order is not None and any(cats.index(a[1][xkey]) >= cats.index(b[1][xkey]) for a, b in zip(group, group[1:])):
                raise ValueError('Line rows must increase strictly in the declared x order')
            points=[]
            for j,r in group:
                xv=float(r[xkey]) if numeric else cats.index(r[xkey])
                px,py=sx(xv),sy(float(r[ykey]))
                points.append((px,py))
                p['primitives'].append({'type':'circle','cx':px,'cy':py,'r':4,'fill':PALETTE[k%len(PALETTE)]})
                p['chart_marks'].append({'row':j,'value':r[ykey],'x':r[xkey],'geometry':[px,py]})
            if chart_type=='line':
                for a,b in zip(points,points[1:]):
                    line(p,*a,*b,PALETTE[k%len(PALETTE)],2.5)
        if numeric:
            ticks=sorted(set(xs))
            if len(ticks)>5:
                ticks=[ticks[round(i*(len(ticks)-1)/4)] for i in range(5)]
            labels=[fmt(v) for v in ticks]
        else:
            ticks=list(range(len(cats)))
            labels=[str(v) for v in cats]
        # Tick count may be reduced for a time axis, never data rows/marks.
        if not numeric and len(ticks)>6:
            inds=list(dict.fromkeys(round(i*(len(ticks)-1)/5) for i in range(6)))
            ticks=[ticks[i] for i in inds]
            labels=[labels[i] for i in inds]
        label_h = place_x_tick_labels(p, ticks, labels, sx, left, right, width, padding, bottom)
        y=bottom+12+label_h+8
        xunit=next((c.get('unit','') for c in item['table']['columns'] if c['name']==xkey),'')
        axis_label=item.get('x_label',xkey.replace('_',' '))
        if xunit and xunit not in axis_label:
            axis_label+=f' ({xunit})'
        y+=add_text(p,axis_label,padding,y,usable,18,color=MUTED,align='center')
    elif chart_type=='donut':
        if any(v<0 for v in ys) or sum(ys)<=0:
            raise ValueError('Donut requires nonnegative parts and positive total')
        r=min(usable*.33,150)
        cx,cy=width/2,y+r*1.17+12
        angle=-math.pi/2
        for j,(row,value) in enumerate(zip(rows,ys)):
            span=value/sum(ys)*2*math.pi
            # Segment <= pi pieces also handles a 100% single-category donut.
            for part in range(max(1,math.ceil(span/math.pi))):
                n=max(1,math.ceil(span/math.pi))
                a,b=angle+span*part/n,angle+span*(part+1)/n
                d=(f'M {cx+r*math.cos(a):.4f},{cy+r*math.sin(a):.4f} '
                   f'A {r},{r} 0 0 1 {cx+r*math.cos(b):.4f},{cy+r*math.sin(b):.4f}')
                p['primitives'].append({'type':'path','d':d,'fill':'none','stroke':PALETTE[j%len(PALETTE)],'stroke_width':r*.34})
            p['chart_marks'].append({'row':j,'value':row[ykey],'x':row[xkey],'fraction':value/sum(ys)})
            angle+=span
        add_text(p,'Selected total',cx-r*.7,cy-24,r*1.4,18,align='center',color=MUTED)
        add_text(p,fmt(sum(ys)),cx-r*.7,cy,r*1.4,24,'bold',align='center')
        y=cy+r*1.18+18
        for j,row in enumerate(rows):
            label=(f"{row[xkey]}: {fmt(row[ykey])}%" if unit.startswith('%') else
                   f"{row[xkey]}: {fmt(row[ykey])} ({100*ys[j]/sum(ys):.1f}%)")
            rectangle(p,padding,y+7,12,12,PALETTE[j%len(PALETTE)])
            y+=add_text(p,label,padding+20,y,usable-20,18,color=INK)+6
    else:
        raise ValueError(f'Unsupported locked chart type: {chart_type}')
    p['height']=math.ceil(y+padding)
    return p


def overlaps(a,b,tolerance=.1):
    return min(a[0]+a[2],b[0]+b[2])-max(a[0],b[0])>tolerance and min(a[1]+a[3],b[1]+b[3])-max(a[1],b[1])>tolerance


def validate_item(plan):
    errors=[]
    for r in plan['runs']:
        x,y,w,h=r['bbox']
        if x<-.01 or y<-.01 or x+w>plan['width']+.01 or y+h>plan['height']+.01:
            errors.append('text_outside_item')
    for j,a in enumerate(plan['runs']):
        for b in plan['runs'][j+1:]:
            if overlaps(a['bbox'],b['bbox']):
                errors.append('text_collision')
    return sorted(set(errors))


def primitive_xml(p):
    typ=p['type']
    attrs={k.replace('_','-'):v for k,v in p.items() if k not in ('type','radius')}
    if typ=='rect' and p.get('radius'):
        attrs['rx']=p['radius']
    return '<'+typ+' '+ ' '.join(f'{k}="{html.escape(str(v),quote=True)}"' for k,v in sorted(attrs.items()))+'/>'


def render_svg(case,layout,plans):
    """Visible glyph paths and original exact content are both preserved."""
    w,h=case['canvas']['width'],case['canvas']['height']
    glyph_defs={}
    def text_xml(run):
        style,size=run['style'],run['font_size']
        upem=FONTS.fonts[style][3]
        out=[f'<g data-text="{html.escape(run["text"],quote=True)}" aria-label="{html.escape(run["text"],quote=True)}" fill="{run["color"]}" transform="translate({run["x"]:.6f} {run["baseline"]:.6f}) scale({size/upem:.10f} {-size/upem:.10f})">']
        advance=0
        for c in run['text']:
            a,box,path,_=FONTS.glyph(c,style)
            key=f'g-{style}-{ord(c)}'
            if path:
                glyph_defs[key]=f'<path id="{key}" d="{path}"/>'
                out.append(f'<use href="#{key}" x="{advance}"/>')
            advance+=a
        out.append('</g>')
        return ''.join(out)
    content=[]
    margin=case['canvas'].get('margin',48)
    rectangle_bg=f'<rect width="{w}" height="{h}" fill="#f2f6f3"/>'
    for key in ['title']+[i['id'] for i in case['content']]:
        plan=plans[key]
        box=layout['boxes'][key]
        safe_key=html.escape(key,quote=True)
        content.append(f'<g id="item-{safe_key}" data-content-id="{safe_key}" transform="translate({box[0]} {box[1]})">')
        if key != 'title':
            content.append(f'<rect width="{box[2]}" height="{box[3]}" rx="12" fill="#ffffff" stroke="#dbe5df"/>')
        content.extend(primitive_xml(p) for p in plan['primitives'])
        content.extend(text_xml(r) for r in plan['runs'])
        content.append('</g>')
    metadata=html.escape(json.dumps({'manifest':case,'layout':layout,'content_hash':canonical_hash(case)},ensure_ascii=False,sort_keys=True))
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-labelledby="svg-title svg-desc">'
            f'<title id="svg-title">{html.escape(case["title"])}</title>'
            '<desc id="svg-desc">Historical evidence infographic. Exact original text and tabular data are included in metadata. Visible text uses embedded font outlines.</desc>'
            f'<metadata id="riskscribe-manifest">{metadata}</metadata><defs>'+''.join(glyph_defs[k] for k in sorted(glyph_defs))+'</defs>'+rectangle_bg+''.join(content)+'</svg>')


def verify_svg(svg,case,layout):
    if layout.get('presentation_policy') != PRESENTATION_POLICY:
        raise ValueError('SVG presentation policy is stale; rerun measurement and fitting')
    root=ET.fromstring(svg)
    ns={'s':'http://www.w3.org/2000/svg'}
    data=json.loads(root.find('s:metadata',ns).text)
    if data['content_hash']!=canonical_hash(case) or data['manifest']!=case or data['layout']!=layout:
        raise ValueError('SVG immutable metadata mismatch')
    ids=[g.attrib['data-content-id'] for g in root.iter() if 'data-content-id' in g.attrib]
    expected=['title']+[i['id'] for i in case['content']]
    if sorted(ids)!=sorted(expected):
        raise ValueError('SVG required content missing or duplicated')
    # Verify visible glyph-run text separately from metadata.
    for item in [{'id':'title','title':case['title']},*case['content']]:
        group=next(g for g in root.iter() if g.attrib.get('data-content-id')==item['id'])
        visible=''.join(g.attrib.get('data-text','') for g in group.iter())
        normalized=''.join(visible.split())
        for field in ['title','text']:
            if field in item and ''.join(item[field].split()) not in normalized:
                raise ValueError(f'Visible {field} changed for {item["id"]}')
    # Compare serialized glyphs AND chart primitives with a fresh measured scene.
    # This detects missing glyph uses, changed paths, transforms, or chart marks;
    # merely preserving aria/data-text attributes is insufficient.
    expected_plans={'title':header_plan(case)}
    for item in case['content']:
        expected_plans[item['id']]=item_plan(item,layout['boxes'][item['id']][2],layout['body_font_size'],layout['chart_scale'])
    trusted=render_svg(case,layout,expected_plans)
    # XML attributes have no semantic order; persisted sorted-key plan JSON
    # must compare identically to the same freshly measured SVG scene.
    canonical_scene=ET.canonicalize(svg,rewrite_prefixes=True)
    canonical_trusted=ET.canonicalize(trusted,rewrite_prefixes=True)
    if canonical_scene!=canonical_trusted:
        raise ValueError('Serialized SVG differs from the verified glyph and chart scene')
    return {'metadata_hash_valid':True,'all_required_items_present_once':True,
            'visible_text_preserved':True,'serialized_scene_matches_measured_geometry':True,
            'presentation_policy':dict(PRESENTATION_POLICY),
            'scope_and_sources_preserved_in_metadata':True,
            'geography_time_subtitle_absent':True,'visible_source_footer_absent':True}
